"""Store user corrections to automatic credit-card bill payments."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0021"
down_revision = "0020"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "bill_payment_overrides",
        sa.Column("transaction_id", sa.Uuid(), primary_key=True),
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("amounts", JSONB(), nullable=False),
        sa.ForeignKeyConstraint(["transaction_id"], ["ledger.transactions.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["account_id"], ["ledger.accounts.id"], ondelete="CASCADE"),
        schema="ledger",
    )


def downgrade() -> None:
    op.drop_table("bill_payment_overrides", schema="ledger")
