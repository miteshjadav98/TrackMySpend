"""Validate and confirm transfers involving a credit-card bill or a loan."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any, Literal

from finance_core.accounts.models import LIABILITY_KINDS
from finance_core.accounts.names import resolve_account_name
from finance_core.accounts.schemas import AccountView
from finance_core.accounts.service import AccountService
from finance_core.errors import NotFoundError, ValidationFailedError
from finance_core.interactions import ClarificationInteraction, ConfirmationInteraction, Option
from finance_core.money import find_amounts, normalize_currency, parse_amount_with_currency
from finance_core.workflows.answers import AnswerApplier, AnswerOutcome, is_a_non_answer
from finance_core.workflows.drafts import TransactionDraft, first_issue
from finance_core.workflows.questions import build_question, preview
from finance_core.workflows.state import TurnContext

_Text = {
    "english": {
        "card_payment": "Record this credit-card payment? It applies to the oldest unpaid issued bill first.",
        "borrowing": "Record this borrowing from your loan account?",
        "repayment": "Record this repayment to your loan account?",
        "account": "Which account did the money leave?",
        "to_account": "Which account received the money?",
        "missing": "I couldn't find an eligible account in that currency. Check your accounts and try again.",
        "currency": "Both accounts use {code}. Which currency was the amount in?",
        "invalid": "Choose a listed account or enter its name.",
        "amount": "Enter one exact amount.",
        "date": "Enter the date the transfer happened.",
        "confirm": "Confirm transfer",
        "cancel": "Cancel",
        "stale": "An account changed since you reviewed the transfer. Please start the transfer again.",
    },
    "hinglish": {
        "card_payment": "Yeh credit card payment record karein? Pehle sabse purane unpaid statement par lagegi.",
        "borrowing": "Loan account se yeh borrowing record karein?",
        "repayment": "Loan account mein yeh repayment record karein?",
        "account": "Paise kis account se nikle?",
        "to_account": "Paise kis account mein aaye?",
        "missing": "Is currency mein eligible account nahi mila. Apne accounts check karke phir try karein.",
        "currency": "Dono accounts {code} mein hain. Amount kis currency mein tha?",
        "invalid": "List se account chunein ya uska naam likhein.",
        "amount": "Ek exact amount likhein.",
        "date": "Transfer ki date likhein.",
        "confirm": "Transfer confirm karein",
        "cancel": "Cancel karein",
        "stale": "Review ke baad ek account badal gaya. Transfer dobara shuru karein.",
    },
    "gujarati": {
        "card_payment": "આ ક્રેડિટ કાર્ડ ચુકવણી નોંધીએ? તે પહેલાં સૌથી જૂના બાકી સ્ટેટમેન્ટમાં જશે.",
        "borrowing": "લોન ખાતામાંથી લીધેલી આ રકમ નોંધીએ?",
        "repayment": "લોન ખાતામાં કરેલી આ ચુકવણી નોંધીએ?",
        "account": "કયા ખાતામાંથી પૈસા ગયા?",
        "to_account": "કયા ખાતામાં પૈસા આવ્યા?",
        "missing": "આ ચલણમાં યોગ્ય ખાતું મળ્યું નહીં. ખાતાં તપાસીને ફરી પ્રયાસ કરો.",
        "currency": "બંને ખાતાં {code} માં છે. રકમ કયા ચલણમાં હતી?",
        "invalid": "યાદીમાંથી ખાતું પસંદ કરો અથવા તેનું નામ લખો.",
        "amount": "એક ચોક્કસ રકમ લખો.",
        "date": "ટ્રાન્સફરની તારીખ લખો.",
        "confirm": "ટ્રાન્સફરની પુષ્ટિ કરો",
        "cancel": "રદ કરો",
        "stale": "પુષ્ટિ માટે બતાવ્યા પછી એક ખાતું બદલાયું છે. ટ્રાન્સફર ફરી શરૂ કરો.",
    },
}
_CANCEL_WORDS = {"cancel", "no", "nahi", "nahin", "रद्द", "नहीं", "ના", "રદ કરો"}

End = Literal["account", "to_account"]
_ENDS: tuple[End, End] = ("account", "to_account")


@dataclass(frozen=True, slots=True)
class TransferPreparation:
    """The reviewed draft, with a question or a terminal message when appropriate."""

    draft: TransactionDraft
    pending: ClarificationInteraction | ConfirmationInteraction | None = None
    text: str | None = None


def _eligible(draft: TransactionDraft, end: End, account: AccountView) -> bool:
    liability_end = "account" if draft.liability_kind == "borrowing" else "to_account"
    if end == liability_end:
        return account.kind == ("credit_card" if draft.liability_kind == "card_payment" else "loan")
    return account.kind not in LIABILITY_KINDS


def _choices(draft: TransactionDraft, end: End, accounts: list[AccountView]) -> list[AccountView]:
    other_id = draft.to_account_id if end == "account" else draft.account_id
    other = next((account for account in accounts if str(account.id) == other_id), None)
    return [
        account
        for account in accounts
        if _eligible(draft, end, account) and (not other or account.currency == other.currency)
    ]


def _choose(draft: TransactionDraft, end: End, account: AccountView | None) -> TransactionDraft:
    return draft.model_copy(
        update={
            f"{end}_id": str(account.id) if account else None,
            f"{end}_name": account.name if account else None,
            f"{end}_new": False,
            "liability_confirmed": False,
        }
    )


def prepare_liability_transfer(
    ctx: TurnContext,
    draft: TransactionDraft,
    accounts: list[AccountView],
    *,
    rounds: int,
    notice: str | None,
) -> TransferPreparation:
    kind = draft.liability_kind
    assert kind
    copy = _Text[ctx.assistant_language]
    prefix = f"{notice} " if notice else ""
    for end in _ENDS:
        options = _choices(draft, end, accounts)
        picked_id = getattr(draft, f"{end}_id")
        if picked_id:
            if any(str(account.id) == picked_id for account in options):
                continue
            draft = _choose(draft, end, None)
        if not options:
            return TransferPreparation(draft, text=copy["missing"])
        typed = getattr(draft, end)
        picked = resolve_account_name(typed, options) if typed else None
        if (
            not typed
            and end == "to_account"
            and draft.liability_kind == "card_payment"
            and len(options) == 1
        ):
            picked = options[0]
        if picked is not None:
            draft = _choose(draft, end, picked)
        else:
            return TransferPreparation(
                draft,
                pending=ClarificationInteraction(
                    id=f"q-{draft.id}-{end}-{rounds}",
                    message=prefix + copy[end],
                    field=end,
                    input_kind="single_select",
                    options=[
                        Option(
                            label=account.name, value=str(account.id), description=account.currency
                        )
                        for account in options[:8]
                    ],
                    allow_custom_input=True,
                ),
            )
    source = next(account for account in accounts if str(account.id) == draft.account_id)
    code = source.currency
    if draft.currency is not None and draft.currency != code:
        return TransferPreparation(
            draft,
            pending=ClarificationInteraction(
                id=f"q-{draft.id}-currency-{rounds}",
                message=prefix + copy["currency"].format(code=code),
                field="currency",
                input_kind="single_select",
                options=[Option(label=code, value=code)],
            ),
        )
    draft = draft.model_copy(update={"currency": code})
    issue = first_issue(draft, base_currency=code, today=ctx.today)
    if issue is not None and issue.field != "amount_confirm":
        return TransferPreparation(
            draft,
            pending=build_question(
                issue,
                draft,
                draft_index=0,
                draft_count=1,
                round_number=rounds,
                base_currency=code,
                locale=ctx.locale,
                today=ctx.today,
                category_options=[],
                language=ctx.assistant_language,
                notice=notice,
            ),
        )
    if draft.liability_confirmed:
        return TransferPreparation(draft)
    return TransferPreparation(
        draft,
        pending=ConfirmationInteraction(
            id=f"q-{draft.id}-liability-{rounds}",
            message=copy[kind],
            reason="liability_transfer",
            confirm_label=copy["confirm"],
            cancel_label=copy["cancel"],
            drafts=[preview(draft, base_currency=code, locale=ctx.locale, today=ctx.today)],
        ),
    )


async def answer_liability_transfer(
    ctx: TurnContext,
    draft: TransactionDraft,
    pending: dict[str, Any],
    payload: dict[str, Any],
    accounts: list[AccountView],
    applier: AnswerApplier,
) -> AnswerOutcome:
    copy = _Text[ctx.assistant_language]
    structured = payload.get("kind") == "response"
    raw = payload.get("value" if structured else "text")
    text = raw.strip() if isinstance(raw, str) else ""
    if payload.get("action") == "cancel" or (not structured and text.casefold() in _CANCEL_WORDS):
        return AnswerOutcome("cancel_all")
    if pending.get("reason") == "liability_transfer":
        if structured and payload.get("action") == "submit":
            return AnswerOutcome(
                "applied",
                draft=draft.model_copy(
                    update={
                        "liability_confirmed": True,
                        "amount_confirmed": True,
                    }
                ),
            )
        return AnswerOutcome("invalid" if is_a_non_answer(text) else "not_an_answer")

    field = pending.get("field")
    if field in _ENDS:
        options = _choices(draft, field, accounts)
        account = next((a for a in options if str(a.id) == text), None)
        account = account or resolve_account_name(text, options)
        if account:
            return AnswerOutcome("applied", draft=_choose(draft, field, account))
        return AnswerOutcome("invalid", notice=copy["invalid"])
    if field == "currency":
        currency = normalize_currency(text)
        if currency and any(
            option.get("value") == currency for option in pending.get("options", [])
        ):
            return AnswerOutcome("applied", draft=draft.model_copy(update={"currency": currency}))
        return AnswerOutcome(
            "invalid", notice=copy["currency"].format(code=pending["options"][0]["value"])
        )
    if field == "amount":
        if parse_amount_with_currency(text) is None and len(find_amounts(text)) != 1:
            return AnswerOutcome("invalid", notice=copy["amount"])
        return await applier.apply_value("amount", text, draft)
    if field == "date":
        outcome = await applier.apply_value("date", text, draft)
        if outcome.kind == "invalid":
            return AnswerOutcome("invalid", notice=copy["date"])
        return outcome
    return AnswerOutcome("invalid")


async def liability_transfer_is_current(
    ctx: TurnContext, draft: TransactionDraft, accounts: AccountService
) -> bool:
    """Lock both reviewed accounts in stable order until the transfer commits."""
    if (
        not draft.liability_confirmed
        or not draft.currency
        or not draft.account_id
        or not draft.to_account_id
    ):
        return False
    ends: list[tuple[str, End, str | None]] = [
        (draft.account_id, "account", draft.account_name),
        (draft.to_account_id, "to_account", draft.to_account_name),
    ]
    try:
        for id_, end, name in sorted(ends):
            current = await accounts.pick_for_transaction(
                ctx.user, uuid.UUID(id_), field=end, lock=True
            )
            if (
                not _eligible(draft, end, current)
                or current.currency != draft.currency
                or current.name != name
            ):
                return False
    except (NotFoundError, ValidationFailedError):
        return False
    return True


def stale_transfer_message(ctx: TurnContext) -> str:
    return _Text[ctx.assistant_language]["stale"]
