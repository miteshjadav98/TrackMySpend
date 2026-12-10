"""Store repayment reminders for loan accounts."""

import sqlalchemy as sa
from alembic import op

revision = "0022"
down_revision = "0021"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "debt_plans",
        sa.Column("account_id", sa.Uuid(), primary_key=True),
        sa.Column("lender", sa.String(120), nullable=False),
        sa.Column("installment_minor", sa.BigInteger()),
        sa.Column("cadence", sa.String(16), nullable=False),
        sa.Column("next_due_date", sa.Date(), nullable=False),
        sa.Column("due_day", sa.Integer(), nullable=False),
        sa.Column("note", sa.String(500)),
        sa.CheckConstraint("installment_minor > 0", name=op.f("ck_debt_plans_installment")),
        sa.CheckConstraint(
            "cadence IN ('weekly', 'fortnightly', 'monthly', 'quarterly', 'yearly')",
            name=op.f("ck_debt_plans_cadence"),
        ),
        sa.ForeignKeyConstraint(["account_id"], ["ledger.accounts.id"], ondelete="CASCADE"),
        schema="ledger",
    )


def downgrade() -> None:
    op.drop_table("debt_plans", schema="ledger")
