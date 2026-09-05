"""the taxpayer's written reply, and the two halves of the completeness answer

Three changes, and they belong in one migration because they are one screen.

The reply is the substantial one. Correspondence held only what went *out* -
the case file could say what a taxpayer had been told and never what they said
back - so an ask like "explain the movement in output tax" could never be
settled by anything. No file arriving proves it and no file missing disproves
it. A reply is recorded as correspondence of a fourth kind, and what a model
reads it as answering stands behind the same auditor gate the outbound reading
already stands behind: correspondence_reply_readings.

The cache is the cheap one. Completeness needs the columns of every blank
schedule that ever went out, and was opening and parsing every outbound workbook
on the case on each request. Headers cannot change after a file is sent, so they
are read once at attach time. Nullable-by-default rather than backfilled: an
empty map means "not cached", and the comparison falls back to reading the file,
so no existing case behaves differently until its next upload.

Revision ID: c3b71e4d92aa
Revises: a815d3f0c672
Create Date: 2026-09-05 09:40:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "c3b71e4d92aa"
down_revision: str | None = "a815d3f0c672"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # A fourth kind of correspondence, travelling the other way.
    op.execute("ALTER TYPE correspondence_type ADD VALUE IF NOT EXISTS 'TAXPAYER_REPLY'")

    op.add_column(
        "case_documents",
        sa.Column(
            "sheet_headers",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
    )

    op.create_table(
        "correspondence_reply_readings",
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
        sa.Column("read", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("reason", sa.Text(), nullable=False, server_default=""),
        sa.Column(
            "proposed_items",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column("discarded", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("unmatched", sa.Integer(), nullable=False, server_default="0"),
        # Null until an auditor confirms. The comparison reads this and nothing
        # else - reading the unconfirmed proposal would be the gate not existing.
        sa.Column("confirmed_items", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("confirmed_by", sa.String(length=120), nullable=False, server_default=""),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("correspondence_id", name="uq_correspondence_reply_reading"),
    )
    op.create_index("ix_correspondence_reply_readings_case_id", "correspondence_reply_readings", ["case_id"])
    op.create_index(
        "ix_correspondence_reply_readings_correspondence_id",
        "correspondence_reply_readings",
        ["correspondence_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_correspondence_reply_readings_correspondence_id", "correspondence_reply_readings")
    op.drop_index("ix_correspondence_reply_readings_case_id", "correspondence_reply_readings")
    op.drop_table("correspondence_reply_readings")
    op.drop_column("case_documents", "sheet_headers")
    # The enum value is deliberately left. Removing a value from a Postgres enum
    # means rebuilding the type and every column using it, and a downgrade that
    # rewrites the correspondence table to retract a label nothing reads is a
    # worse risk than the label remaining.
