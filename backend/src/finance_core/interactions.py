"""Typed UI contract between the assistant and the frontend.

The backend never sends HTML, JavaScript, or component code. It sends one of these
payloads; the frontend renders each `type` with an approved React component. Option lists
and labels are data-driven, but the set of component types is fixed and versioned.

Changing a payload shape is a breaking change for in-flight conversations (pending
interactions are stored in workflow checkpoints): add optional fields freely, and bump
`version` plus keep the old reader for anything else.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field

from finance_core.accounts.schemas import AccountBalanceView, AccountRef
from finance_core.friends.schemas import SharedExpenseView
from finance_core.reports.schemas import CurrencyReport, PeriodView, SpendingSummary
from finance_core.schemas import ApiInput, ApiModel, MoneyAmount
from finance_core.transactions.schemas import TransactionView
from finance_core.users.context import AssistantLanguage

INTERACTION_VERSION = 1

ClarifiableField = Literal[
    "type", "amount", "currency", "category", "date", "description", "payment_method",
    "account", "to_account", "friend", "payer", "split", "statement_period_start",
    "statement_period_end", "statement_date", "due_date", "lender", "cadence",
    "bill", "minimum_due",
]  # fmt: skip
InputKind = Literal["single_select", "multi_select", "text", "amount", "date"]


class Option(ApiModel):
    label: str = Field(max_length=80)
    value: str = Field(max_length=120)
    description: str | None = Field(default=None, max_length=160)
    icon: str | None = Field(default=None, max_length=32)


class SuggestedPrompt(ApiModel):
    label: str = Field(max_length=60)
    prompt: str = Field(max_length=200)
    # "send" submits the prompt as-is; "prefill" puts it in the composer to be finished
    # (used for "Add an expense" so a tap never records a made-up transaction).
    mode: Literal["send", "prefill"] = "send"
    icon: str | None = None


class DraftPreview(ApiModel):
    """What the assistant has understood so far, shown next to a question."""

    type: Literal["expense", "income", "transfer"] | None = None
    amount: MoneyAmount | None = None
    category: str | None = None
    account: str | None = None  # a transfer's ends, by name
    to_account: str | None = None
    shared_with: list[str] = Field(default_factory=list)  # friends a shared expense is split with
    paid_by: str | None = None  # the friend who paid a shared expense, when it was not the user
    occurred_on: date | None = None
    occurred_on_label: str | None = None
    description: str | None = None
    merchant: str | None = None
    payment_method: str | None = None


class ClarificationInteraction(ApiModel):
    type: Literal["clarification"] = "clarification"
    id: str
    version: int = INTERACTION_VERSION
    message: str
    field: ClarifiableField
    input_kind: InputKind
    options: list[Option] = Field(default_factory=list)
    allow_custom_input: bool = False
    allow_skip: bool = False
    placeholder: str | None = None
    currency: str | None = None  # for amount inputs
    max_date: date | None = None  # for date inputs (no future dates)
    draft: DraftPreview | None = None
    draft_index: int = 0
    draft_count: int = 1


class ConfirmationInteraction(ApiModel):
    type: Literal["confirmation"] = "confirmation"
    id: str
    version: int = INTERACTION_VERSION
    message: str
    reason: Literal[
        "amount_unverified",
        "possible_duplicate",
        "bulk_save",
        "liability_write",
        "liability_transfer",
    ]
    confirm_label: str = "Save"
    cancel_label: str = "Cancel"
    drafts: list[DraftPreview] = Field(default_factory=list)
    destructive: bool = False


class TransactionsSavedInteraction(ApiModel):
    type: Literal["transactions_saved"] = "transactions_saved"
    id: str
    transactions: list[TransactionView]
    totals: list[MoneyAmount]  # one per currency
    # The shared expenses among the saved transactions: the total, the payer and every share.
    shared: list[SharedExpenseView] = Field(default_factory=list)


class SummaryInteraction(ApiModel):
    type: Literal["summary"] = "summary"
    id: str
    summary: SpendingSummary


class ReportInteraction(ApiModel):
    """Versioned, bounded snapshot of one currency; the full report remains linked."""

    type: Literal["report"] = "report"
    id: str
    version: Literal[1] = 1
    kind: Literal["trend", "breakdown", "insights"]
    period: PeriodView
    comparison_period: PeriodView
    currency: str
    available_currencies: list[str] = Field(max_length=32)
    preview: CurrencyReport | None
    transaction_count: int
    generated_at: datetime
    report_href: str = Field(pattern=r"^/reports\?")


class LiabilityPosition(ApiModel):
    """Known balances from one currency, or empty totals when all accounts are unknown."""

    currency: str
    assets: MoneyAmount | None
    liabilities: MoneyAmount | None
    net: MoneyAmount | None
    excluded_accounts: list[AccountRef]


class LiabilityDue(ApiModel):
    """A card bill's remaining due or a loan's scheduled installment and recorded progress."""

    id: UUID
    account: AccountRef
    due_on: date
    amount: MoneyAmount | None
    paid: MoneyAmount
    status: Literal["open", "partially_paid", "overdue", "paid", "upcoming", "due"]


class LiabilityInteraction(ApiModel):
    """Versioned snapshot of account balances, per-currency position, or obligations."""

    type: Literal["liability"] = "liability"
    version: Literal[1] = 1
    id: str
    kind: Literal["account_balance", "account_position", "next_due", "bill_saved", "plan_saved"]
    language: AssistantLanguage
    accounts: list[AccountBalanceView] = Field(default_factory=list, max_length=10)
    positions: list[LiabilityPosition] = Field(default_factory=list, max_length=10)
    obligations: list[LiabilityDue] = Field(default_factory=list, max_length=10)
    has_more: bool = False
    account_href: str = Field(pattern=r"^/accounts(?:\?account=[0-9a-f-]{36})?$")


class TransactionListInteraction(ApiModel):
    type: Literal["transaction_list"] = "transaction_list"
    id: str
    title: str
    period: PeriodView | None = None
    transactions: list[TransactionView]
    has_more: bool = False


class SuggestionsInteraction(ApiModel):
    type: Literal["suggestions"] = "suggestions"
    id: str
    prompts: list[SuggestedPrompt]


Interaction = Annotated[
    ClarificationInteraction
    | ConfirmationInteraction
    | TransactionsSavedInteraction
    | SummaryInteraction
    | ReportInteraction
    | LiabilityInteraction
    | TransactionListInteraction
    | SuggestionsInteraction,
    Field(discriminator="type"),
]

PendingInteraction = Annotated[
    ClarificationInteraction | ConfirmationInteraction, Field(discriminator="type")
]


class InteractionResponse(ApiInput):
    """The user's answer to a pending clarification or confirmation."""

    type: Literal["interaction_response"] = "interaction_response"
    interaction_id: str = Field(max_length=64)
    action: Literal["submit", "skip", "cancel"]
    value: (
        Annotated[str, Field(max_length=500)]
        | Annotated[list[Annotated[str, Field(max_length=120)]], Field(max_length=20)]
        | None
    ) = None

    def first_value(self) -> str | None:
        if isinstance(self.value, list):
            return self.value[0] if self.value else None
        return self.value


class TextInput(ApiInput):
    type: Literal["text"] = "text"
    text: str = Field(min_length=1, max_length=4000)


TurnInput = Annotated[TextInput | InteractionResponse, Field(discriminator="type")]
