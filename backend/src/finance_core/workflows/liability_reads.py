"""Build chat snapshots from the user's authoritative account and obligation services."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from finance_core.accounts.balances import AccountBalanceService
from finance_core.accounts.bill_schemas import CreditCardBillView
from finance_core.accounts.bills import CreditCardBillService
from finance_core.accounts.debt_plans import DebtPlanService
from finance_core.accounts.debt_schemas import DebtPlanView
from finance_core.accounts.models import LIABILITY_KINDS
from finance_core.accounts.names import (
    could_mean_an_account,
    resolve_account_name,
    same_account_name,
)
from finance_core.accounts.schemas import AccountOverview, AccountRef, AccountView
from finance_core.accounts.service import AccountService
from finance_core.clock import Clock
from finance_core.interactions import (
    ClarificationInteraction,
    LiabilityDue,
    LiabilityInteraction,
    LiabilityPosition,
    Option,
)
from finance_core.users.context import AssistantLanguage, UserContext
from finance_core.workflows.liability_copy import CANCEL_WORDS

LiabilityReadKind = Literal["account_balance", "account_position", "next_due"]
_PREVIEW_LIMIT = 10

_MESSAGES = {
    "english": {
        "account_balance": "Here are your account balances.",
        "account_position": "Here is your known position by currency.",
        "next_due": "Here are your next payments, including overdue ones.",
        "bill_saved": "I saved the credit card bill.",
        "plan_saved": "I saved the loan plan.",
        "empty_account": "I couldn't find a matching active account.",
        "empty_position": "I couldn't find active accounts for that currency.",
        "no_known_balances": "I couldn't calculate a position yet. These account balances are unknown.",
        "empty_due": "I couldn't find an unpaid card bill or loan installment for that request.",
        "choose": "Which account did you mean?",
        "invalid": "Choose one of the listed accounts.",
        "stale": "That account is no longer available for this request.",
        "cancel": "I cancelled the account lookup.",
    },
    "hinglish": {
        "account_balance": "Yeh rahe aapke account balances.",
        "account_position": "Yeh rahi har currency mein aapki known position.",
        "next_due": "Yeh rahe agle payments aur jo overdue hain.",
        "bill_saved": "Credit card bill save kar diya.",
        "plan_saved": "Loan plan save kar diya.",
        "empty_account": "Koi matching active account nahi mila.",
        "empty_position": "Is currency mein koi active account nahi mila.",
        "no_known_balances": "In accounts ke balance abhi maloom nahi hain, isliye position calculate nahi hui.",
        "empty_due": "Is request ke liye koi unpaid card bill ya loan installment nahi mila.",
        "choose": "Aap kis account ki baat kar rahe hain?",
        "invalid": "List mein se ek account chunein.",
        "stale": "Yeh account ab is request ke liye available nahi hai.",
        "cancel": "Account dekhna cancel kar diya.",
    },
    "gujarati": {
        "account_balance": "આ રહ્યાં તમારાં ખાતાંનાં બેલેન્સ.",
        "account_position": "આ રહી દરેક ચલણ પ્રમાણે તમારી જાણીતી સ્થિતિ.",
        "next_due": "આ રહેલી બાકી અને આગામી ચુકવણીઓ.",
        "bill_saved": "ક્રેડિટ કાર્ડનું બિલ સાચવ્યું.",
        "plan_saved": "લોનની યોજના સાચવી.",
        "empty_account": "મેળ ખાતું કોઈ સક્રિય ખાતું મળ્યું નહીં.",
        "empty_position": "આ ચલણમાં કોઈ સક્રિય ખાતું મળ્યું નહીં.",
        "no_known_balances": "આ ખાતાંનાં બેલેન્સ અજાણ હોવાથી સ્થિતિ ગણાવી શકી નથી.",
        "empty_due": "આ વિનંતી માટે કોઈ બાકી કાર્ડ બિલ કે લોનનો હપ્તો મળ્યો નહીં.",
        "choose": "તમે કયા ખાતાની વાત કરી રહ્યા છો?",
        "invalid": "યાદીમાંથી એક ખાતું પસંદ કરો.",
        "stale": "આ ખાતું હવે આ વિનંતી માટે ઉપલબ્ધ નથી.",
        "cancel": "ખાતું જોવાની વિનંતી રદ કરી.",
    },
}


@dataclass(frozen=True)
class LiabilityReadResult:
    """Localized reply and the fixed result or next question."""

    message: str
    interaction: LiabilityInteraction | ClarificationInteraction


@dataclass(frozen=True)
class LiabilityReadAnswer:
    """A choice from the pending options, cancellation, invalid answer, or fresh request."""

    kind: Literal["picked", "invalid", "cancelled", "new_request"]
    account_id: str | None = None
    message: str | None = None


def _copy(language: AssistantLanguage, key: str) -> str:
    return _MESSAGES[language][key]


def _account_href(account: AccountView | None) -> str:
    return f"/accounts?account={account.id}" if account else "/accounts"


def _ask_account(
    interaction_id: str,
    ctx: UserContext,
    accounts: list[AccountView],
    notice: str | None,
) -> LiabilityReadResult:
    question = _copy(ctx.assistant_language, "choose")
    message = f"{notice}\n\n{question}" if notice else question
    return LiabilityReadResult(
        message,
        ClarificationInteraction(
            id=interaction_id,
            message=message,
            field="account",
            input_kind="single_select",
            options=[
                Option(label=account.name, value=str(account.id), description=account.currency)
                for account in accounts
            ],
        ),
    )


def answer_liability_read(
    ctx: UserContext, pending: dict[str, Any], payload: dict[str, Any]
) -> LiabilityReadAnswer:
    """Accept only a current offered option. Unrelated free text starts a new request."""
    options = pending.get("options") or []
    language = ctx.assistant_language
    if payload.get("kind") == "response" and payload.get("interactionId") == pending.get("id"):
        if payload.get("action") == "cancel":
            return LiabilityReadAnswer("cancelled", message=_copy(language, "cancel"))
        value = payload.get("value")
        if (
            payload.get("action") == "submit"
            and isinstance(value, str)
            and any(option.get("value") == value for option in options)
        ):
            return LiabilityReadAnswer("picked", account_id=value)
    if payload.get("kind") == "text":
        text = str(payload.get("text") or "").strip()
        if text.rstrip(".!").casefold() in CANCEL_WORDS:
            return LiabilityReadAnswer("cancelled", message=_copy(language, "cancel"))
        exact = [option for option in options if text.casefold() == option["label"].casefold()]
        matching = exact or [
            option for option in options if same_account_name(text, option["label"])
        ]
        if len(matching) == 1:
            return LiabilityReadAnswer("picked", account_id=str(matching[0]["value"]))
        if matching:
            return LiabilityReadAnswer("invalid", message=_copy(language, "invalid"))
        return LiabilityReadAnswer("new_request")
    return LiabilityReadAnswer("invalid", message=_copy(language, "invalid"))


def _position_snapshots(overview: AccountOverview, currency: str | None) -> list[LiabilityPosition]:
    known_currencies = {
        account.currency for account in overview.accounts if account.balance is not None
    }
    return [
        LiabilityPosition(
            currency=position.currency,
            assets=position.assets if position.currency in known_currencies else None,
            liabilities=position.liabilities if position.currency in known_currencies else None,
            net=position.net if position.currency in known_currencies else None,
            excluded_accounts=position.excluded_accounts,
        )
        for position in overview.positions
        if currency is None or currency == position.currency
    ]


def _obligation(account: AccountView, source: CreditCardBillView | DebtPlanView) -> LiabilityDue:
    reference = AccountRef.model_validate(account)
    if isinstance(source, CreditCardBillView):
        return LiabilityDue(
            id=source.id,
            account=reference,
            due_on=source.due_date,
            amount=source.remaining_due,
            paid=source.paid_amount,
            status=source.status,
        )
    return LiabilityDue(
        id=source.account_id,
        account=reference,
        due_on=source.next_due_date,
        amount=source.installment,
        paid=source.paid_this_cycle,
        status=source.due_state,
    )


async def _next_obligations(
    session: AsyncSession, clock: Clock, ctx: UserContext, accounts: list[AccountView]
) -> list[LiabilityDue]:
    cards = {account.id: account for account in accounts if account.kind == "credit_card"}
    rows: list[LiabilityDue] = []
    if cards:
        bills = await CreditCardBillService(session, clock).list_bills(ctx)
        rows.extend(
            _obligation(cards[bill.account_id], bill)
            for bill in bills
            if bill.account_id in cards and bill.status != "paid"
        )
    plans = DebtPlanService(session, clock)
    for account in accounts:
        if account.kind == "loan":
            overview = await plans.overview(ctx, account.id)
            if overview.plan is not None and overview.plan.due_state != "paid":
                rows.append(_obligation(account, overview.plan))
    return sorted(
        rows, key=lambda item: (item.due_on, item.account.name.casefold(), item.account.id, item.id)
    )


async def read_liabilities(
    session: AsyncSession,
    ctx: UserContext,
    clock: Clock,
    *,
    kind: LiabilityReadKind,
    interaction_id: str,
    account: str | None = None,
    account_id: str | None = None,
    account_kind: Literal["credit_card", "loan"] | None = None,
    currency: str | None = None,
    notice: str | None = None,
) -> LiabilityReadResult:
    """Resolve only active, user-owned accounts and render server-computed balances."""
    currency = currency.upper() if currency else None
    balances = AccountBalanceService(session, clock)
    card = LiabilityInteraction(
        id=interaction_id, kind=kind, language=ctx.assistant_language, account_href="/accounts"
    )
    key: str = kind
    if kind == "account_position":
        positions = _position_snapshots(await balances.overview(ctx), currency)
        card.positions = positions[:_PREVIEW_LIMIT]
        card.has_more = len(positions) > _PREVIEW_LIMIT
        if not positions:
            key = "empty_position" if currency else "empty_account"
        elif all(position.net is None for position in positions):
            key = "no_known_balances"
        return LiabilityReadResult(_copy(ctx.assistant_language, key), card)

    accounts = [
        item
        for item in await AccountService(session).list_accounts(ctx)
        if (currency is None or item.currency == currency)
        and (account_kind is None or item.kind == account_kind)
        and (kind != "next_due" or item.kind in LIABILITY_KINDS)
    ]
    selected = _select_account(accounts, account, account_id)
    if (account is not None or account_id is not None or notice) and selected is None and accounts:
        matches = [
            item for item in accounts if account and could_mean_an_account(account, [item.name])
        ]
        if account_id is not None:
            notice = _copy(ctx.assistant_language, "stale")
        return _ask_account(interaction_id, ctx, matches or accounts, notice)
    candidates = [selected] if selected is not None else accounts
    card.account_href = _account_href(selected)
    if kind == "next_due":
        obligations = await _next_obligations(session, clock, ctx, candidates)
        card.obligations = obligations[:_PREVIEW_LIMIT]
        card.has_more = len(obligations) > _PREVIEW_LIMIT
        if not obligations:
            key = "empty_due"
    else:
        ids = {item.id for item in candidates}
        rows = [
            item
            for item in await balances.accounts(ctx, account_id=selected.id if selected else None)
            if item.id in ids and not item.is_archived
        ]
        card.accounts = rows[:_PREVIEW_LIMIT]
        card.has_more = len(rows) > _PREVIEW_LIMIT
        if not rows:
            key = "empty_account"
    return LiabilityReadResult(_copy(ctx.assistant_language, key), card)


def _select_account(
    accounts: list[AccountView], account: str | None, account_id: str | None
) -> AccountView | None:
    if account_id is not None:
        try:
            selected = UUID(account_id)
        except ValueError:
            return None
        return next((item for item in accounts if item.id == selected), None)
    return resolve_account_name(account, accounts) if account else None


def liability_receipt(
    ctx: UserContext,
    interaction_id: str,
    account: AccountView,
    saved: CreditCardBillView | DebtPlanView,
) -> LiabilityReadResult:
    """Render a saved bill or loan plan directly from its post-write service result."""
    kind = "bill_saved" if isinstance(saved, CreditCardBillView) else "plan_saved"
    card = LiabilityInteraction(
        id=interaction_id,
        kind=kind,
        language=ctx.assistant_language,
        obligations=[_obligation(account, saved)],
        account_href=_account_href(account),
    )
    return LiabilityReadResult(_copy(ctx.assistant_language, kind), card)
