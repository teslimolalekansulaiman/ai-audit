"""the exception log the spec asks for, with the auditor's disposition kept apart

Revision ID: a7d3f1b04e29
Revises: e2a94c17b658
Create Date: 2026-08-28 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "a7d3f1b04e29"
down_revision: str | None = "e2a94c17b658"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    postgresql.ENUM("OPEN", "IN_PROGRESS", "RESOLVED", "ACCEPTED", name="exception_status").create(
        op.get_bind(), checkfirst=True
    )
    # create_type=False on the column: the type is made once above, and letting
    # create_table make it again fails with DuplicateObject.
    exception_status = postgresql.ENUM(name="exception_status", create_type=False)

    op.create_table(
        "spec_exceptions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "case_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("audit_cases.id", ondelete="CASCADE"),
            nullable=False,
        ),
        # --- the finding, recomputed on every run
        sa.Column("rule_id", sa.String(32), nullable=False),
        sa.Column("phase", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("domain", sa.String(60), nullable=False, server_default=""),
        sa.Column("evidence_ref", sa.String(255), nullable=False, server_default=""),
        sa.Column("ordinal", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("amount_sar", sa.Numeric(18, 2), nullable=True),
        sa.Column(
            "severity",
            postgresql.ENUM(name="severity", create_type=False),
            nullable=False,
        ),
        sa.Column(
            "required_documents",
            postgresql.ARRAY(sa.Text()),
            nullable=False,
            server_default="{}",
        ),
        sa.Column("remediation", sa.Text(), nullable=False, server_default=""),
        sa.Column("detail", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("row_id", postgresql.UUID(as_uuid=True), nullable=True),
        # --- the auditor's, never touched by a re-run
        sa.Column("status", exception_status, nullable=False, server_default="OPEN"),
        sa.Column("owner", sa.String(120), nullable=False, server_default=""),
        sa.Column("note", sa.Text(), nullable=False, server_default=""),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("resolved_by", sa.String(120), nullable=False, server_default=""),
        # --- provenance
        sa.Column("still_present", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        # The identity that survives a re-run: same case, same rule, same row,
        # same position among that rule's findings against that row. Without it
        # every re-run would either duplicate the log or wipe the auditor's
        # work, and the ordinal is what keeps two distinct findings on one
        # invoice from colliding.
        sa.UniqueConstraint("case_id", "rule_id", "evidence_ref", "ordinal", name="uq_spec_exception"),
    )
    op.create_index("ix_spec_exceptions_case_id", "spec_exceptions", ["case_id"])
    op.create_index("ix_spec_exceptions_rule_id", "spec_exceptions", ["rule_id"])


def downgrade() -> None:
    op.drop_index("ix_spec_exceptions_rule_id", table_name="spec_exceptions")
    op.drop_index("ix_spec_exceptions_case_id", table_name="spec_exceptions")
    op.drop_table("spec_exceptions")
    postgresql.ENUM(name="exception_status").drop(op.get_bind(), checkfirst=True)
