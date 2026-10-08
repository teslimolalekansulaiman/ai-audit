"""A bank line in parts.

A reading is about words, and one credit can be two things its words do not
separate: a deposit maturing comes back with its interest in one line, and the
principal is the taxpayer's own money returning while the interest is
consideration for a supply. No reading of the wording can put one line on both
sides of rule 22's comparison, so the line stayed on neither - and the interest
could not be asked about at all.

The auditor now divides such a line, part by part, and the comparison places
each part as it would a line. The parts add to the credit exactly, which is
checked when they are written.

Revision ID: 0b32069f6679
Revises: f9f8dad5e97f
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID as PgUUID

revision = "0b32069f6679"
down_revision = "f9f8dad5e97f"
branch_labels = None
depends_on = None

_TABLE = "bank_line_parts"


def upgrade() -> None:
    op.create_table(
        _TABLE,
        sa.Column("id", PgUUID(as_uuid=True), primary_key=True),
        sa.Column(
            "case_id",
            PgUUID(as_uuid=True),
            sa.ForeignKey("audit_cases.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "bank_line_id",
            PgUUID(as_uuid=True),
            sa.ForeignKey("bank_lines.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("amount", sa.Numeric(18, 2), nullable=False),
        sa.Column("label", sa.String(16), nullable=False),
        sa.Column("disqualifier", sa.String(32), nullable=False, server_default=""),
        sa.Column("engaged_under", sa.String(32), nullable=False, server_default=""),
        sa.Column("account_reference", sa.Text(), nullable=False, server_default=""),
        sa.Column("reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("actor", sa.String(255), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("bank_line_id", "position", name="uq_bank_line_part"),
    )
    op.create_index("ix_bank_line_parts_case_id", _TABLE, ["case_id"])
    op.create_index("ix_bank_line_parts_bank_line_id", _TABLE, ["bank_line_id"])


def downgrade() -> None:
    op.drop_index("ix_bank_line_parts_bank_line_id", table_name=_TABLE)
    op.drop_index("ix_bank_line_parts_case_id", table_name=_TABLE)
    op.drop_table(_TABLE)
