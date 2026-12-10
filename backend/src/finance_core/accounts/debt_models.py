"""Persist one repayment plan per loan account."""

from datetime import date
from uuid import UUID

from sqlalchemy import BigInteger, CheckConstraint, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from finance_core.database.base import SCHEMA_LEDGER, Base


class DebtPlan(Base):
    """A lender reminder in the loan account's currency."""

    __tablename__ = "debt_plans"
    __table_args__ = (
        CheckConstraint("installment_minor > 0", name="installment"),
        CheckConstraint(
            "cadence IN ('weekly', 'fortnightly', 'monthly', 'quarterly', 'yearly')", name="cadence"
        ),
        {"schema": SCHEMA_LEDGER},
    )

    account_id: Mapped[UUID] = mapped_column(
        ForeignKey(f"{SCHEMA_LEDGER}.accounts.id", ondelete="CASCADE"), primary_key=True
    )
    lender: Mapped[str] = mapped_column(String(120))
    installment_minor: Mapped[int | None] = mapped_column(BigInteger)
    cadence: Mapped[str] = mapped_column(String(16))
    next_due_date: Mapped[date]
    due_day: Mapped[int]
    note: Mapped[str | None] = mapped_column(String(500))
