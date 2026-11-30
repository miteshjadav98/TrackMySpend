"""The accounts table."""

from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from finance_core.database.base import (
    SCHEMA_IDENTITY,
    SCHEMA_LEDGER,
    Base,
    created_at_column,
    updated_at_column,
    uuid_pk,
)

ACCOUNT_KINDS = ("bank", "credit_card", "wallet", "cash", "other", "loan")
LIABILITY_KINDS = {"credit_card", "loan"}
ACTIVE_NAME_INDEX = "uq_accounts_user_active_name"


class Account(Base):
    """A place where the user's money is held. Never deleted: retired accounts are archived."""

    __tablename__ = "accounts"
    __table_args__ = (
        CheckConstraint(
            f"kind IN ({', '.join(repr(kind) for kind in ACCOUNT_KINDS)})", name="kind"
        ),
        CheckConstraint("currency ~ '^[A-Z]{3}$'", name="currency"),
        CheckConstraint("(anchor_minor IS NULL) = (anchor_date IS NULL)", name="anchor_pair"),
        # Active names are unique per user, ignoring case. Archived accounts keep their names,
        # so a retired "HDFC" does not block a new one.
        Index(
            ACTIVE_NAME_INDEX,
            "user_id",
            text("lower(name)"),
            unique=True,
            postgresql_where=text("NOT is_archived"),
        ),
        {"schema": SCHEMA_LEDGER},
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(f"{SCHEMA_IDENTITY}.users.id", ondelete="CASCADE")
    )
    name: Mapped[str] = mapped_column(String(60))
    kind: Mapped[str] = mapped_column(String(16))
    currency: Mapped[str] = mapped_column(String(3))
    anchor_minor: Mapped[int | None] = mapped_column(BigInteger)
    anchor_date: Mapped[date | None]
    is_archived: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = created_at_column()
    updated_at: Mapped[datetime] = updated_at_column()


class CreditCardBill(Base):
    """A statement obligation denominated in the card account's currency."""

    __tablename__ = "credit_card_bills"
    __table_args__ = (
        Index(
            "uq_credit_card_bills_active_statement",
            "account_id",
            "statement_date",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        UniqueConstraint("user_id", "idempotency_key"),
        CheckConstraint(
            "period_start <= period_end AND period_end <= statement_date AND statement_date <= due_date",
            name="date_order",
        ),
        CheckConstraint(
            "total_minor > 0 AND (minimum_minor > 0 AND minimum_minor <= total_minor OR minimum_minor IS NULL)",
            name="amounts",
        ),
        Index("ix_credit_card_bills_user_due", "user_id", "due_date", "id"),
        {"schema": SCHEMA_LEDGER},
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(f"{SCHEMA_IDENTITY}.users.id", ondelete="CASCADE")
    )
    account_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(f"{SCHEMA_LEDGER}.accounts.id", ondelete="CASCADE")
    )
    period_start: Mapped[date]
    period_end: Mapped[date]
    statement_date: Mapped[date]
    due_date: Mapped[date]
    total_minor: Mapped[int] = mapped_column(BigInteger)
    minimum_minor: Mapped[int | None] = mapped_column(BigInteger)
    idempotency_key: Mapped[str | None] = mapped_column(String(80))
    create_request_hash: Mapped[str | None] = mapped_column(String(64))
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = created_at_column()
