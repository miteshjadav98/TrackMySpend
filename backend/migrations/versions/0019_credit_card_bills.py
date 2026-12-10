"""Store credit-card statement obligations."""

import sqlalchemy as sa
from alembic import op

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "credit_card_bills",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("period_start", sa.Date(), nullable=False),
        sa.Column("period_end", sa.Date(), nullable=False),
        sa.Column("statement_date", sa.Date(), nullable=False),
        sa.Column("due_date", sa.Date(), nullable=False),
        sa.Column("total_minor", sa.BigInteger(), nullable=False),
        sa.Column("minimum_minor", sa.BigInteger()),
        sa.Column("idempotency_key", sa.String(80)),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.ForeignKeyConstraint(["user_id"], ["identity.users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["account_id"], ["ledger.accounts.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("account_id", "statement_date"),
        sa.UniqueConstraint("user_id", "idempotency_key"),
        sa.CheckConstraint(
            "period_start <= period_end AND period_end <= statement_date AND statement_date <= due_date",
            name="date_order",
        ),
        sa.CheckConstraint(
            "total_minor > 0 AND (minimum_minor > 0 AND minimum_minor <= total_minor OR minimum_minor IS NULL)",
            name="amounts",
        ),
        schema="ledger",
    )
    op.create_index(
        "ix_credit_card_bills_user_due",
        "credit_card_bills",
        ["user_id", "due_date", "id"],
        schema="ledger",
    )


def downgrade() -> None:
    op.drop_table("credit_card_bills", schema="ledger")
