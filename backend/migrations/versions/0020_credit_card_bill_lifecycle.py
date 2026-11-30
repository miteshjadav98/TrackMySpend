"""Keep bill creation replayable after edits and soft deletion."""

import sqlalchemy as sa
from alembic import op

revision = "0020"
down_revision = "0019"
branch_labels = None
depends_on = None

TABLE = "credit_card_bills"
SCHEMA = "ledger"
STATEMENT_CONSTRAINT = "uq_credit_card_bills_account_id_statement_date"
ACTIVE_STATEMENT_INDEX = "uq_credit_card_bills_active_statement"


def upgrade() -> None:
    op.add_column(TABLE, sa.Column("create_request_hash", sa.String(64)), schema=SCHEMA)
    op.add_column(TABLE, sa.Column("deleted_at", sa.DateTime(timezone=True)), schema=SCHEMA)
    op.drop_constraint(STATEMENT_CONSTRAINT, TABLE, type_="unique", schema=SCHEMA)
    op.create_index(
        ACTIVE_STATEMENT_INDEX,
        TABLE,
        ["account_id", "statement_date"],
        unique=True,
        schema=SCHEMA,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )


def downgrade() -> None:
    # The previous schema has no representation for deleted bills.
    op.execute(sa.text("DELETE FROM ledger.credit_card_bills WHERE deleted_at IS NOT NULL"))
    op.drop_index(ACTIVE_STATEMENT_INDEX, table_name=TABLE, schema=SCHEMA)
    op.create_unique_constraint(
        STATEMENT_CONSTRAINT, TABLE, ["account_id", "statement_date"], schema=SCHEMA
    )
    op.drop_column(TABLE, "deleted_at", schema=SCHEMA)
    op.drop_column(TABLE, "create_request_hash", schema=SCHEMA)
