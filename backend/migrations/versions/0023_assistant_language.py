"""Store the assistant language separately from formatting locale."""

import sqlalchemy as sa
from alembic import op

revision = "0023"
down_revision = "0022"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "financial_profiles",
        sa.Column("assistant_language", sa.String(10), nullable=False, server_default="english"),
        schema="identity",
    )
    op.create_check_constraint(
        op.f("ck_financial_profiles_assistant_language"),
        "financial_profiles",
        "assistant_language IN ('english', 'hinglish', 'gujarati')",
        schema="identity",
    )


def downgrade() -> None:
    op.drop_column("financial_profiles", "assistant_language", schema="identity")
