"""Public payloads for credit-card statement obligations."""

import uuid
from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import Field

from finance_core.schemas import ApiInput, ApiModel, MoneyAmount


class CreditCardBillUpdate(ApiInput):
    period_start: date
    period_end: date
    statement_date: date
    due_date: date
    total_due: Decimal = Field(gt=0, max_digits=18)
    minimum_due: Decimal | None = Field(default=None, gt=0, max_digits=18)


class CreditCardBillCreate(CreditCardBillUpdate):
    account_id: uuid.UUID


class CreditCardBillView(ApiModel):
    id: uuid.UUID
    account_id: uuid.UUID
    period_start: date
    period_end: date
    statement_date: date
    due_date: date
    total_due: MoneyAmount
    minimum_due: MoneyAmount | None
    paid_amount: MoneyAmount
    remaining_due: MoneyAmount
    minimum_remaining: MoneyAmount | None
    status: Literal["open", "partially_paid", "paid", "overdue"]
