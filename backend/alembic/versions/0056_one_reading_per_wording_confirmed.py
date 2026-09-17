"""What a deposit is, read once per wording and settled by an auditor.

The bank-against-sales comparison could not be drawn until the credit side had
been read, and the credit side holds transfers between the taxpayer's own
accounts, owner funding, loans, refunds, insurance proceeds and a good deal
else. Only consideration for a supply is comparable with declared sales.

Keyed on the wording rather than the row, because a statement repeats itself
and two identical descriptions must not end up on opposite sides of one
comparison. Keyed on the question as well, because the same text answers
differently depending on what is being asked. Keyed on the taxpayer, so the
next period reviews only what is new.

Nothing counts until confirmed. The comparison this feeds raises Criticals, and
a model's reading of four thousand narratives driving it unreviewed is what
every other confirm gate on this platform exists to prevent.

Revision ID: 5d9a3e81c2f4
Revises: 8c4e2f7a91b6
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

from alembic import op

revision = "5d9a3e81c2f4"
down_revision = "8c4e2f7a91b6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "receipt_readings",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "taxpayer_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("taxpayers.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("question", sa.String(64), nullable=False),
        sa.Column("fingerprint", sa.String(512), nullable=False),
        sa.Column("wording", sa.Text(), nullable=False, server_default=""),
        # The label is stored as text rather than as an enum. It is the answer
        # to whatever question was asked, and binding the column to one
        # question's vocabulary would make the next question a migration.
        sa.Column("label", sa.String(16), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("account_reference", sa.String(64), nullable=False, server_default=""),
        sa.Column("model", sa.String(120), nullable=False, server_default=""),
        sa.Column("prompt_version", sa.String(32), nullable=False, server_default=""),
        sa.Column("trace_id", pg.UUID(as_uuid=True), nullable=True),
        sa.Column("confirmed", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("confirmed_by", sa.String(120), nullable=False, server_default=""),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("taxpayer_id", "question", "fingerprint", name="uq_receipt_reading"),
    )
    op.create_index("ix_receipt_readings_taxpayer_id", "receipt_readings", ["taxpayer_id"])
    op.create_index("ix_receipt_readings_confirmed", "receipt_readings", ["confirmed"])


def downgrade() -> None:
    op.drop_index("ix_receipt_readings_confirmed", table_name="receipt_readings")
    op.drop_index("ix_receipt_readings_taxpayer_id", table_name="receipt_readings")
    op.drop_table("receipt_readings")
