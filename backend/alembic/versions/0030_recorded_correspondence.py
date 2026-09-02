"""correspondence the auditor sent, recorded with what went out with it

Revision ID: d5b28c30e714
Revises: c4a71f9e2b03
Create Date: 2026-09-02 18:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "d5b28c30e714"
down_revision: str | None = "c4a71f9e2b03"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # The case file could say what the platform proposed to write and what the
    # taxpayer sent back, and nothing at all about the email that actually went
    # out - which is the document that says what was asked for, by when, and on
    # what template. An auditor who requested a filled-in schedule had nowhere
    # to put the schedule they sent.
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE correspondence_status ADD VALUE IF NOT EXISTS 'SENT'")
        op.execute("ALTER TYPE event_type ADD VALUE IF NOT EXISTS 'CORRESPONDENCE_RECORDED'")
        # A workbook sent *to* the taxpayer is not evidence and must never be
        # read as any: a blank template classifies as the register it templates
        # and contributes an empty population to it.
        op.execute("ALTER TYPE document_pack ADD VALUE IF NOT EXISTS 'OUTBOUND'")

    origin = postgresql.ENUM("COMPOSED", "RECORDED", name="correspondence_origin")
    origin.create(op.get_bind(), checkfirst=True)

    op.add_column(
        "correspondence",
        sa.Column(
            "origin",
            origin,
            nullable=False,
            server_default="COMPOSED",
        ),
    )
    op.add_column(
        "correspondence",
        sa.Column("recipient", sa.String(255), nullable=False, server_default=""),
    )
    op.add_column(
        "correspondence",
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_correspondence_origin", "correspondence", ["origin"])

    op.create_table(
        "correspondence_attachments",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "correspondence_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("correspondence.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "document_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("case_documents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("note", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("correspondence_id", "document_id", name="uq_correspondence_attachment"),
    )
    op.create_index(
        "ix_correspondence_attachments_correspondence_id",
        "correspondence_attachments",
        ["correspondence_id"],
    )
    op.create_index(
        "ix_correspondence_attachments_document_id", "correspondence_attachments", ["document_id"]
    )


def downgrade() -> None:
    op.drop_index("ix_correspondence_attachments_document_id", table_name="correspondence_attachments")
    op.drop_index(
        "ix_correspondence_attachments_correspondence_id", table_name="correspondence_attachments"
    )
    op.drop_table("correspondence_attachments")
    op.drop_index("ix_correspondence_origin", table_name="correspondence")
    op.drop_column("correspondence", "sent_at")
    op.drop_column("correspondence", "recipient")
    op.drop_column("correspondence", "origin")
    postgresql.ENUM(name="correspondence_origin").drop(op.get_bind(), checkfirst=True)
    # The added enum values stay: Postgres cannot drop one in use, and rewriting
    # the types would rewrite every letter, event and document on every case.
