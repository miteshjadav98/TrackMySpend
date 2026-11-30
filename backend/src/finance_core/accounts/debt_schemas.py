"""API payloads for loan plans and actual repayments."""

from datetime import date
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import Field

from finance_core.schemas import ApiInput, ApiModel, MoneyAmount

DebtCadence = Literal["weekly", "fortnightly", "monthly", "quarterly", "yearly"]


class DebtPlanInput(ApiInput):
    """The complete editable details of a debt plan."""

    lender: str = Field(min_length=1, max_length=120)
    installment: Decimal | None = Field(default=None, gt=0, max_digits=18)
    cadence: DebtCadence
    next_due_date: date
    note: str | None = Field(default=None, max_length=500)


class DebtDueAction(ApiInput):
    """Advance or skip the specific due date the user reviewed."""

    action: Literal["advance", "skip"]
    expected_next_due_date: date


class LoanRepayment(ApiModel):
    """A transfer received into the loan account."""

    transaction_id: UUID
    occurred_on: date
    amount: MoneyAmount


class DebtPlanView(ApiModel):
    """A loan reminder and the latest recorded repayment progress."""

    account_id: UUID
    lender: str
    installment: MoneyAmount | None
    cadence: DebtCadence
    next_due_date: date
    note: str | None
    due_state: Literal["upcoming", "due", "overdue", "paid"]
    paid_this_cycle: MoneyAmount


class LoanPlanOverview(ApiModel):
    """The optional plan and recent repayments for a loan."""

    plan: DebtPlanView | None
    recent_repayments: list[LoanRepayment]
