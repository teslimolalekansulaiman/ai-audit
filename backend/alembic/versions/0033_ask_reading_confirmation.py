"""the gate a model's reading of an email stands behind before it counts

A model reading an email for what it asks the taxpayer to send is a proposal,
not a fact about the case. Verifying its quotation against the email catches
the model inventing a request that is not there; it does nothing about the
model misreading a real one, and no amount of matching against the source text
closes that gap. The solution design settles this the same way it settles the
column mapper and the sheet-kind detector: a model proposes, an auditor
confirms, and only the confirmed answer feeds anything downstream.

Revision ID: a956c956f140
Revises: f7a3d0b41c56
Create Date: 2026-09-03 15:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "a956c956f140"
down_revision: str | None = "f7a3d0b41c56"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "correspondence_ask_readings",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "case_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("audit_cases.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "correspondence_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("correspondence.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("read", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("proposed_items", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("discarded", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("unclassified", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("confirmed_items", postgresql.JSONB(), nullable=True),
        sa.Column("confirmed_by", sa.String(120), nullable=False, server_default=""),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("correspondence_id", name="uq_correspondence_ask_reading"),
    )
    op.create_index("ix_correspondence_ask_readings_case_id", "correspondence_ask_readings", ["case_id"])
    op.create_index(
        "ix_correspondence_ask_readings_correspondence_id",
        "correspondence_ask_readings",
        ["correspondence_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_correspondence_ask_readings_correspondence_id",
        table_name="correspondence_ask_readings",
    )
    op.drop_index("ix_correspondence_ask_readings_case_id", table_name="correspondence_ask_readings")
    op.drop_table("correspondence_ask_readings")
