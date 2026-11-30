"""Persist explicit corrections to automatic card-payment allocation."""

from uuid import UUID

from sqlalchemy import ForeignKey
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from finance_core.database.base import SCHEMA_LEDGER, Base


class BillPaymentOverride(Base):
    """The requested full allocation for one transfer, including an empty override."""

    __tablename__ = "bill_payment_overrides"
    __table_args__ = {"schema": SCHEMA_LEDGER}

    transaction_id: Mapped[UUID] = mapped_column(
        ForeignKey(f"{SCHEMA_LEDGER}.transactions.id", ondelete="CASCADE"), primary_key=True
    )
    account_id: Mapped[UUID] = mapped_column(
        ForeignKey(f"{SCHEMA_LEDGER}.accounts.id", ondelete="CASCADE")
    )
    amounts: Mapped[dict[str, int]] = mapped_column(JSONB)
