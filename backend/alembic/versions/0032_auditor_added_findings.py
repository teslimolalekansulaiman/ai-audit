"""findings an auditor writes themselves, against no flag

An audit finds things the rulebook does not look for. Until now the only route
into the findings table was a CONFIRM_FINDING decision on a flag, so anything
the checks did not raise had nowhere to go: it was either lost, or forced onto
whichever rule half fitted, which is worse - it puts a measured population
behind a conclusion that was reached by judgement.

So the two columns that tied a finding to a flag become nullable, and an
``origin`` says which route was taken. What the distinction protects is the
report: a system-confirmed finding has a rule and a measured figure standing
behind it and an auditor-added one has the auditor's judgement, and a reader is
entitled to know which they are reading.

Revision ID: f7a3d0b41c56
Revises: e6f4a1c92d38
Create Date: 2026-09-03 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "f7a3d0b41c56"
down_revision: str | None = "e6f4a1c92d38"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    finding_origin = sa.Enum("SYSTEM_CONFIRMED", "AUDITOR_ADDED", name="finding_origin")
    finding_status = sa.Enum(
        "POTENTIAL_ISSUE", "CONFIRMED", "REQUIRES_FURTHER_INVESTIGATION", name="finding_status"
    )
    finding_origin.create(op.get_bind(), checkfirst=True)
    finding_status.create(op.get_bind(), checkfirst=True)

    # Postgres does not consider two nulls equal, so the unique constraint on
    # flag_id keeps doing its job - one finding per flag - while any number of
    # findings carry no flag at all.
    op.alter_column("findings", "flag_id", existing_type=sa.UUID(), nullable=True)
    op.alter_column("findings", "decision_id", existing_type=sa.UUID(), nullable=True)

    # Every row that exists got here by a confirmation, so both defaults state
    # what is already true of the data rather than assuming anything about it.
    op.add_column(
        "findings",
        sa.Column("origin", finding_origin, nullable=False, server_default="SYSTEM_CONFIRMED"),
    )
    op.add_column("findings", sa.Column("status", finding_status, nullable=False, server_default="CONFIRMED"))
    op.create_index("ix_findings_origin", "findings", ["origin"])

    # rule_category already exists; adding a column must not try to create it.
    op.add_column(
        "findings",
        sa.Column("category", postgresql.ENUM(name="rule_category", create_type=False), nullable=True),
    )
    op.add_column("findings", sa.Column("period_from", sa.Date(), nullable=True))
    op.add_column("findings", sa.Column("period_to", sa.Date(), nullable=True))
    op.add_column("findings", sa.Column("related_reference", sa.Text(), nullable=False, server_default=""))
    op.add_column(
        "findings",
        sa.Column(
            "related_document_id",
            sa.UUID(),
            sa.ForeignKey("case_documents.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.add_column("findings", sa.Column("regulation_version_id", sa.UUID(), nullable=True))
    op.add_column(
        "findings",
        sa.Column("regulation_article", sa.String(80), nullable=False, server_default=""),
    )
    op.add_column("findings", sa.Column("created_by", sa.String(120), nullable=False, server_default=""))

    op.create_table(
        "finding_attachments",
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column(
            "finding_id",
            sa.UUID(),
            sa.ForeignKey("findings.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "document_id",
            sa.UUID(),
            sa.ForeignKey("case_documents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("note", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.UniqueConstraint("finding_id", "document_id", name="uq_finding_attachment"),
    )
    op.create_index("ix_finding_attachments_finding_id", "finding_attachments", ["finding_id"])
    op.create_index("ix_finding_attachments_document_id", "finding_attachments", ["document_id"])

    # The auditor's own paper - a screenshot, a workpaper extract - is neither
    # sent nor received, so it is neither correspondence nor evidence, and it
    # stays out of the pack for the reason OUTBOUND does: a file the taxpayer
    # never produced must not be counted among the files they did.
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE document_pack ADD VALUE IF NOT EXISTS 'WORKING_PAPER'")


def downgrade() -> None:
    op.drop_index("ix_finding_attachments_document_id", table_name="finding_attachments")
    op.drop_index("ix_finding_attachments_finding_id", table_name="finding_attachments")
    op.drop_table("finding_attachments")

    # A finding with no flag cannot survive columns that require one, and
    # deleting the auditor's own work to make a downgrade succeed would be
    # worse than refusing it.
    orphans = op.get_bind().scalar(sa.text("SELECT count(*) FROM findings WHERE flag_id IS NULL"))
    if orphans:
        raise RuntimeError(
            f"{orphans} auditor-added finding(s) have no flag and would be lost. "
            "Export or remove them before downgrading."
        )

    for column in (
        "created_by",
        "regulation_article",
        "regulation_version_id",
        "related_document_id",
        "related_reference",
        "period_to",
        "period_from",
        "category",
    ):
        op.drop_column("findings", column)
    op.drop_index("ix_findings_origin", table_name="findings")
    op.drop_column("findings", "status")
    op.drop_column("findings", "origin")
    op.alter_column("findings", "decision_id", existing_type=sa.UUID(), nullable=False)
    op.alter_column("findings", "flag_id", existing_type=sa.UUID(), nullable=False)

    sa.Enum(name="finding_status").drop(op.get_bind(), checkfirst=True)
    sa.Enum(name="finding_origin").drop(op.get_bind(), checkfirst=True)
