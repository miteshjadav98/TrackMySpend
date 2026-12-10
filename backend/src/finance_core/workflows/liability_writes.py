"""Prepare, confirm, and save a single bill or debt plan through its domain service."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any, Literal, get_args
from uuid import UUID

from pydantic import BaseModel, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from finance_core.accounts.bill_schemas import (
    CreditCardBillCreate,
    CreditCardBillUpdate,
    CreditCardBillView,
)
from finance_core.accounts.bills import CreditCardBillService
from finance_core.accounts.debt_plans import DebtPlanService
from finance_core.accounts.debt_schemas import DebtCadence, DebtPlanInput, DebtPlanView
from finance_core.accounts.names import resolve_account_name
from finance_core.accounts.schemas import AccountView
from finance_core.accounts.service import AccountService
from finance_core.clock import Clock
from finance_core.dates import parse_iso_date
from finance_core.errors import ConflictError, NotFoundError, ValidationFailedError
from finance_core.ids import derived_id
from finance_core.interactions import (
    ClarifiableField,
    ClarificationInteraction,
    ConfirmationInteraction,
    InputKind,
    Interaction,
    Option,
    PendingInteraction,
)
from finance_core.llm.liabilities import read_liability, resolve_liability_date
from finance_core.llm.rules import classify
from finance_core.llm.schemas import LiabilitySpec
from finance_core.money import (
    MoneyError,
    format_money,
    normalize_currency,
    parse_amount_with_currency,
    to_minor,
)
from finance_core.workflows.answers import is_a_non_answer
from finance_core.workflows.liability_copy import CADENCES, CANCEL_WORDS, liability_copy
from finance_core.workflows.liability_reads import liability_receipt
from finance_core.workflows.state import TurnContext

LiabilityWriteIntent = Literal["record_card_bill", "update_card_bill", "record_debt_plan"]
_CADENCES = frozenset(get_args(DebtCadence))
_DATE_FIELDS: dict[str, str] = {
    "statement_period_start": "period_start",
    "statement_period_end": "period_end",
    "statement_date": "statement_date",
    "due_date": "due_date",
}
_MAX_BILL_OPTIONS = 20


class LiabilityDraft(BaseModel):
    """A JSON-checkpointed proposal containing the reviewed values and chosen record ids."""

    intent: LiabilityWriteIntent
    origin_message_id: str
    account: str | None = None
    account_id: UUID | None = None
    account_name: str | None = None
    bill_id: UUID | None = None
    expected_bill: CreditCardBillUpdate | None = None
    expected_plan: DebtPlanInput | None = None
    plan_selected: bool = False
    target_statement_date: date | None = None
    period_start: date | None = None
    period_end: date | None = None
    statement_date: date | None = None
    due_date: date | None = None
    amount: Decimal | None = None
    currency: str | None = None
    minimum_due: Decimal | None = None
    minimum_currency: str | None = None
    lender: str | None = None
    cadence: DebtCadence | None = None
    note: str | None = None

    @classmethod
    def from_spec(
        cls, intent: LiabilityWriteIntent, spec: LiabilitySpec, *, origin_message_id: str
    ) -> LiabilityDraft:
        amount = parse_amount_with_currency(spec.amount or "")
        minimum = parse_amount_with_currency(spec.minimum_due or "")
        return cls(
            intent=intent,
            origin_message_id=origin_message_id,
            account=spec.account,
            amount=amount[0] if amount else None,
            currency=normalize_currency(spec.currency) or (amount[1] if amount else None),
            minimum_due=minimum[0] if minimum else None,
            minimum_currency=normalize_currency(spec.minimum_currency)
            or (minimum[1] if minimum else None),
            period_start=parse_iso_date(spec.period_start),
            period_end=parse_iso_date(spec.period_end),
            statement_date=parse_iso_date(spec.statement_date),
            target_statement_date=parse_iso_date(spec.target_statement_date),
            due_date=parse_iso_date(spec.due_date),
            lender=(spec.lender or "").strip() or None,
            cadence=spec.cadence,
            note=spec.note,
        )

    @property
    def is_loan(self) -> bool:
        return self.intent == "record_debt_plan"

    @property
    def operation_id(self) -> UUID:
        return derived_id(self.origin_message_id, "liability-write")

    def bill_input(self) -> CreditCardBillUpdate:
        return CreditCardBillUpdate.model_validate(
            {
                "period_start": self.period_start,
                "period_end": self.period_end,
                "statement_date": self.statement_date,
                "due_date": self.due_date,
                "total_due": self.amount,
                "minimum_due": self.minimum_due,
            }
        )

    def plan_input(self) -> DebtPlanInput:
        return DebtPlanInput.model_validate(
            {
                "lender": self.lender,
                "cadence": self.cadence,
                "next_due_date": self.due_date,
                "installment": self.amount,
                "note": self.note,
            }
        )


@dataclass(frozen=True, slots=True)
class LiabilityPreparation:
    """An updated draft ready for review or a localized terminal reply."""

    draft: LiabilityDraft
    pending: PendingInteraction | None = None
    text: str | None = None


@dataclass(frozen=True, slots=True)
class LiabilityAnswer:
    """A validated response to the exact pending draft question."""

    kind: Literal["applied", "invalid", "cancel_all", "not_an_answer", "confirmed"]
    draft: LiabilityDraft


@dataclass(frozen=True, slots=True)
class LiabilitySaveResult:
    """An obligation receipt or localized explanation that the save was rejected."""

    text: str
    ui: list[Interaction] = field(default_factory=list)
    saved: bool = False


def _question(
    ctx: TurnContext,
    draft: LiabilityDraft,
    rounds: int,
    field_name: ClarifiableField,
    kind: InputKind,
    message_key: str,
    *,
    options: list[Option] | None = None,
    currency: str | None = None,
    allow_skip: bool = False,
) -> LiabilityPreparation:
    message = liability_copy(ctx.assistant_language, message_key, currency=currency or "")
    pending = ClarificationInteraction(
        id=str(derived_id(draft.operation_id, field_name, rounds)),
        message=message,
        field=field_name,
        input_kind=kind,
        options=options or [],
        currency=currency,
        allow_skip=allow_skip,
        max_date=ctx.today if kind == "date" and field_name != "due_date" else None,
    )
    return LiabilityPreparation(draft, pending=pending)


def _reply(ctx: TurnContext, draft: LiabilityDraft, key: str) -> LiabilityPreparation:
    return LiabilityPreparation(draft, text=liability_copy(ctx.assistant_language, key))


def _amount_minor(amount: Decimal | None, currency: str) -> int | None:
    if amount is None or amount <= 0:
        return None
    try:
        return to_minor(amount, currency)
    except MoneyError:
        return None


def _bill_input(view: CreditCardBillView) -> CreditCardBillUpdate:
    return CreditCardBillUpdate(
        period_start=view.period_start,
        period_end=view.period_end,
        statement_date=view.statement_date,
        due_date=view.due_date,
        total_due=view.total_due.amount,
        minimum_due=view.minimum_due.amount if view.minimum_due else None,
    )


def _select_bill(draft: LiabilityDraft, view: CreditCardBillView) -> LiabilityDraft:
    original = _bill_input(view)
    return draft.model_copy(
        update={
            "bill_id": view.id,
            "expected_bill": original,
            "period_start": draft.period_start or original.period_start,
            "period_end": draft.period_end or original.period_end,
            "statement_date": draft.statement_date or original.statement_date,
            "due_date": draft.due_date or original.due_date,
            "amount": draft.amount if draft.amount is not None else original.total_due,
            "minimum_due": draft.minimum_due
            if draft.minimum_due is not None
            else original.minimum_due,
        }
    )


def _select_plan(draft: LiabilityDraft, view: DebtPlanView | None) -> LiabilityDraft:
    if view is None:
        return draft.model_copy(update={"plan_selected": True})
    original = DebtPlanInput(
        lender=view.lender,
        cadence=view.cadence,
        next_due_date=view.next_due_date,
        installment=view.installment.amount if view.installment else None,
        note=view.note,
    )
    return draft.model_copy(
        update={
            "plan_selected": True,
            "expected_plan": original,
            "lender": draft.lender or original.lender,
            "cadence": draft.cadence or original.cadence,
            "due_date": draft.due_date or original.next_due_date,
            "amount": draft.amount if draft.amount is not None else original.installment,
            "note": draft.note if draft.note is not None else original.note,
        }
    )


def _confirmation(
    ctx: TurnContext, draft: LiabilityDraft, rounds: int, account: AccountView
) -> LiabilityPreparation:
    language = ctx.assistant_language
    assert draft.due_date is not None
    amount = _amount_minor(draft.amount, account.currency)
    amount_text = (
        format_money(amount, account.currency, ctx.locale)
        if amount is not None
        else liability_copy(language, "none")
    )
    if draft.is_loan:
        assert draft.cadence and draft.lender
        message = liability_copy(
            language,
            "plan_update" if draft.expected_plan else "plan_create",
            account=account.name,
            lender=draft.lender,
            amount=amount_text,
            cadence=liability_copy(language, draft.cadence),
            due=draft.due_date.isoformat(),
        )
        if draft.note:
            message += " " + liability_copy(language, "note", note=draft.note)
    else:
        minimum = _amount_minor(draft.minimum_due, account.currency)
        assert draft.period_start and draft.period_end and draft.statement_date
        message = liability_copy(
            language,
            "bill_update" if draft.bill_id else "bill_create",
            account=account.name,
            amount=amount_text,
            minimum=format_money(minimum, account.currency, ctx.locale)
            if minimum is not None
            else liability_copy(language, "none"),
            start=draft.period_start.isoformat(),
            end=draft.period_end.isoformat(),
            statement=draft.statement_date.isoformat(),
            previous_statement=draft.expected_bill.statement_date.isoformat()
            if draft.expected_bill
            else "",
            due=draft.due_date.isoformat(),
        )
    return LiabilityPreparation(
        draft,
        pending=ConfirmationInteraction(
            id=str(derived_id(draft.operation_id, "confirm", rounds)),
            reason="liability_write",
            message=message,
            confirm_label=liability_copy(language, "save"),
            cancel_label=liability_copy(language, "cancel"),
        ),
    )


class LiabilityWrites:
    """Resolve a proposal from user-owned accounts and persist it once confirmed."""

    def __init__(self, session: AsyncSession, clock: Clock) -> None:
        self._accounts = AccountService(session)
        self._bills = CreditCardBillService(session, clock)
        self._plans = DebtPlanService(session, clock)

    async def prepare(
        self, ctx: TurnContext, draft: LiabilityDraft, *, rounds: int
    ) -> LiabilityPreparation:
        accounts = await self._accounts.list_accounts(ctx.user)
        candidates = [a for a in accounts if a.kind == ("loan" if draft.is_loan else "credit_card")]
        if draft.account_id is not None:
            account = next((a for a in candidates if a.id == draft.account_id), None)
            if account is None or (draft.account_name and account.name != draft.account_name):
                return _reply(ctx, draft, "stale")
        else:
            if not candidates:
                return _reply(ctx, draft, "no_loan" if draft.is_loan else "no_card")
            account = resolve_account_name(draft.account, candidates) if draft.account else None
            if draft.account and any(
                a.name.casefold() == draft.account.casefold()
                for a in accounts
                if a not in candidates
            ):
                account = None
            if account is None:
                return _question(
                    ctx,
                    draft,
                    rounds,
                    "account",
                    "single_select",
                    "choose_loan" if draft.is_loan else "choose_card",
                    options=[
                        Option(label=a.name, value=str(a.id), description=a.currency)
                        for a in candidates
                    ],
                )
        draft = draft.model_copy(
            update={
                "account_id": account.id,
                "account_name": account.name,
            }
        )
        if draft.is_loan and not draft.plan_selected:
            draft = _select_plan(draft, (await self._plans.overview(ctx.user, account.id)).plan)
        if draft.intent == "update_card_bill" and draft.expected_bill is None:
            return await self._prepare_bill_update(ctx, draft, rounds, account)
        return self._prepare_details(ctx, draft, rounds, account)

    async def _prepare_bill_update(
        self, ctx: TurnContext, draft: LiabilityDraft, rounds: int, account: AccountView
    ) -> LiabilityPreparation:
        bills = [b for b in await self._bills.list_bills(ctx.user) if b.account_id == account.id]
        if not bills:
            return _reply(ctx, draft, "no_bill")
        wanted = next((b for b in bills if b.id == draft.bill_id), None)
        if draft.bill_id is not None and wanted is None:
            return _reply(ctx, draft, "stale")
        if wanted is None and draft.target_statement_date is not None:
            wanted = next(
                (b for b in bills if b.statement_date == draft.target_statement_date), None
            )
        if wanted is None and len(bills) == 1 and draft.target_statement_date is None:
            wanted = bills[0]
        if wanted is None:
            latest_bills = sorted(bills, key=lambda b: b.statement_date, reverse=True)[
                :_MAX_BILL_OPTIONS
            ]
            return _question(
                ctx,
                draft,
                rounds,
                "bill",
                "single_select",
                "choose_bill",
                options=[
                    Option(
                        label=b.statement_date.isoformat(),
                        value=str(b.id),
                        description=f"{b.total_due.formatted} · {b.due_date.isoformat()}",
                    )
                    for b in latest_bills
                ],
            )
        return self._prepare_details(ctx, _select_bill(draft, wanted), rounds, account)

    @staticmethod
    def _prepare_details(
        ctx: TurnContext, draft: LiabilityDraft, rounds: int, account: AccountView
    ) -> LiabilityPreparation:
        currency = account.currency
        total = _amount_minor(draft.amount, currency)
        needs_amount = not draft.is_loan or draft.amount is not None
        if (needs_amount and total is None) or draft.currency not in (None, currency):
            return _question(
                ctx,
                draft,
                rounds,
                "amount",
                "amount",
                "installment" if draft.is_loan else "total",
                currency=currency,
                allow_skip=draft.is_loan,
            )
        if draft.is_loan:
            if not draft.lender or len(draft.lender) > 120:
                return _question(ctx, draft, rounds, "lender", "text", "lender")
            if draft.cadence is None:
                return _question(
                    ctx,
                    draft,
                    rounds,
                    "cadence",
                    "single_select",
                    "cadence",
                    options=[
                        Option(label=liability_copy(ctx.assistant_language, value), value=value)
                        for value in CADENCES
                    ],
                )
            if draft.due_date is None:
                return _question(ctx, draft, rounds, "due_date", "date", "next_due")
        else:
            if issue := _bill_date_issue(draft):
                field_name, message_key = issue
                return _question(ctx, draft, rounds, field_name, "date", message_key)
            if draft.minimum_due is not None:
                minimum = _amount_minor(draft.minimum_due, currency)
                if (
                    draft.minimum_currency not in (None, currency)
                    or minimum is None
                    or total is None
                    or minimum > total
                ):
                    return _question(
                        ctx,
                        draft,
                        rounds,
                        "minimum_due",
                        "amount",
                        "minimum",
                        currency=currency,
                        allow_skip=True,
                    )
        return _confirmation(ctx, draft, rounds, account)

    async def save(self, ctx: TurnContext, draft: LiabilityDraft) -> LiabilitySaveResult:
        account = next(
            (
                a
                for a in await self._accounts.list_accounts(ctx.user, include_archived=True)
                if a.id == draft.account_id
            ),
            None,
        )
        if account is None or draft.account_name is None:
            return LiabilitySaveResult(liability_copy(ctx.assistant_language, "stale"))
        try:
            saved: CreditCardBillView | DebtPlanView | None
            if draft.is_loan and draft.plan_selected:
                plan, _ = await self._plans.replace(
                    ctx.user,
                    account.id,
                    draft.plan_input(),
                    request_id=ctx.request_id,
                    expected=draft.expected_plan,
                    expected_account_name=draft.account_name,
                    operation_id=draft.operation_id,
                )
                saved = plan.plan
            elif draft.intent == "update_card_bill" and draft.bill_id and draft.expected_bill:
                saved, _ = await self._bills.update(
                    ctx.user,
                    draft.bill_id,
                    draft.bill_input(),
                    request_id=ctx.request_id,
                    expected=draft.expected_bill,
                    expected_account_name=draft.account_name,
                    operation_id=draft.operation_id,
                )
            elif draft.intent == "record_card_bill":
                saved, _ = await self._bills.create(
                    ctx.user,
                    CreditCardBillCreate(account_id=account.id, **draft.bill_input().model_dump()),
                    request_id=ctx.request_id,
                    idempotency_key=f"chat:{draft.operation_id}",
                    expected_account_name=draft.account_name,
                )
            else:
                return LiabilitySaveResult(liability_copy(ctx.assistant_language, "stale"))
        except ConflictError as error:
            key = "overlap" if error.code == "credit_card_bill_overlap" else "stale"
            return LiabilitySaveResult(liability_copy(ctx.assistant_language, key))
        except NotFoundError:
            return LiabilitySaveResult(liability_copy(ctx.assistant_language, "stale"))
        except (ValidationError, ValidationFailedError):
            return LiabilitySaveResult(liability_copy(ctx.assistant_language, "failed"))
        if saved is None:
            return LiabilitySaveResult(liability_copy(ctx.assistant_language, "stale"))
        receipt = liability_receipt(ctx.user, str(draft.operation_id), account, saved)
        return LiabilitySaveResult(receipt.message, [receipt.interaction], saved=True)


def _bill_date_issue(draft: LiabilityDraft) -> tuple[ClarifiableField, str] | None:
    if draft.period_start is None:
        return "statement_period_start", "period_start"
    if draft.period_end is None:
        return "statement_period_end", "period_end"
    if draft.period_end < draft.period_start:
        return "statement_period_end", "period_order"
    if draft.statement_date is None:
        return "statement_date", "statement"
    if draft.statement_date < draft.period_end:
        return "statement_date", "statement_order"
    if draft.due_date is None:
        return "due_date", "bill_due"
    if draft.due_date < draft.statement_date:
        return "due_date", "due_order"
    return None


def _new_request(ctx: TurnContext, text: str) -> bool:
    return classify(text) not in ("help", "smalltalk", "out_of_scope") or (
        read_liability(text, today=ctx.today, locale=ctx.locale) is not None
    )


def apply_liability_answer(
    ctx: TurnContext, draft: LiabilityDraft, pending: dict[str, Any], payload: dict[str, Any]
) -> LiabilityAnswer:
    """Read one answer and accept a write only through its current confirmation action."""
    explicit = payload.get("kind") == "response"
    if explicit and payload.get("interactionId") != pending.get("id"):
        return LiabilityAnswer("invalid", draft)
    raw = payload.get("value") if explicit else payload.get("text")
    value = raw.strip() if isinstance(raw, str) else ""
    if payload.get("action") == "cancel" or (not explicit and value.casefold() in CANCEL_WORDS):
        return LiabilityAnswer("cancel_all", draft)
    if pending.get("type") == "confirmation":
        if explicit and payload.get("action") == "submit":
            return LiabilityAnswer("confirmed", draft)
        if not explicit and _new_request(ctx, value):
            return LiabilityAnswer("not_an_answer", draft)
        return LiabilityAnswer("invalid", draft)
    answer = _apply_field_answer(ctx, draft, pending, payload, value, explicit)
    if answer is not None:
        return LiabilityAnswer("applied", answer)
    if not explicit and _new_request(ctx, value):
        return LiabilityAnswer("not_an_answer", draft)
    return LiabilityAnswer("invalid", draft)


def _apply_field_answer(
    ctx: TurnContext,
    draft: LiabilityDraft,
    pending: dict[str, Any],
    payload: dict[str, Any],
    value: str,
    explicit: bool,
) -> LiabilityDraft | None:
    field_name = pending.get("field")
    if payload.get("action") == "skip":
        if pending.get("allowSkip") and field_name == "minimum_due":
            return draft.model_copy(update={"minimum_due": None, "minimum_currency": None})
        if pending.get("allowSkip") and field_name == "amount":
            return draft.model_copy(update={"amount": None, "currency": None})
        return None
    if not value:
        return None
    if field_name in ("account", "bill", "cadence"):
        key = "label" if not explicit else "value"
        selected = [
            o["value"] for o in pending.get("options", []) if o[key].casefold() == value.casefold()
        ]
        if len(selected) != 1:
            return None
        if field_name == "cadence":
            return (
                draft.model_copy(update={"cadence": selected[0]})
                if selected[0] in _CADENCES
                else None
            )
        return draft.model_copy(
            update={("account_id" if field_name == "account" else "bill_id"): UUID(selected[0])}
        )
    if field_name in ("amount", "minimum_due"):
        parsed = parse_amount_with_currency(value)
        if parsed is None or parsed[0] <= 0:
            return None
        amount, currency = parsed
        return draft.model_copy(
            update={
                field_name: amount,
                ("currency" if field_name == "amount" else "minimum_currency"): currency,
            }
        )
    if field_name in _DATE_FIELDS:
        parsed_date = resolve_liability_date(
            value, ctx.today, ctx.locale, due=field_name == "due_date"
        )
        return (
            draft.model_copy(update={_DATE_FIELDS[field_name]: parsed_date})
            if parsed_date
            else None
        )
    if (
        field_name == "lender"
        and len(value) <= 120
        and not is_a_non_answer(value)
        and (explicit or not _new_request(ctx, value))
    ):
        return draft.model_copy(update={"lender": value})
    return None
