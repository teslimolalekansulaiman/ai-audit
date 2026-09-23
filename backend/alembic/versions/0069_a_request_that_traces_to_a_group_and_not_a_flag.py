"""A request that traces to a group, and the shape of a register

An evidence request had to belong to a flag state. Not every request does: one
raised from a Readings group belongs to a population under a rule, and the code
forced it onto whichever flag state the round happened to hold first - which
corrupted the trace the column exists to preserve.

Worse on a round holding none. The request could not be created at all and the
call returned nothing, so an auditor pressing "request information" on a clean
case got silence.

Nothing is migrated: every row already has a flag state, and they keep it.

And a table for rule 16's other half. The reading beside it says which lines an
auditor would have to ask about; this says what the register looks like, which
is what they want first - twelve lines flagged out of four hundred tells nobody
whether the four hundred look like a retailer or a contractor. One row per
distinct description per register per case, with no share stored: every figure
is summed from the rows on read, so the grouping and the money cannot drift.

Revision ID: c1b74f2e8a05
Revises: 8e5a2d41c9b6
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "c1b74f2e8a05"
down_revision: str | None = "8e5a2d41c9b6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column(
        "evidence_recommendations",
        "flag_state_id",
        existing_type=sa.dialects.postgresql.UUID(as_uuid=True),
        nullable=True,
    )

    op.create_table(
        "activity_profile_entries",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "case_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("audit_cases.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("side", sa.String(length=16), nullable=False),
        sa.Column("fingerprint", sa.String(length=512), nullable=False),
        sa.Column("wording", sa.Text(), nullable=False, server_default=""),
        sa.Column("group_label", sa.String(length=120), nullable=False, server_default=""),
        sa.Column("reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("model", sa.String(length=120), nullable=False, server_default=""),
        sa.Column("prompt_version", sa.String(length=32), nullable=False, server_default=""),
        sa.Column("trace_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("case_id", "side", "fingerprint", name="uq_activity_profile_entry"),
    )
    op.create_index("ix_activity_profile_entries_case_id", "activity_profile_entries", ["case_id"])


def downgrade() -> None:
    op.drop_table("activity_profile_entries")

    # A request that traces to a group has no flag state, and there is nothing
    # to put in the column. Removing them is the only way back, and it is the
    # honest one: the alternative is attaching them to an unrelated finding.
    op.execute("DELETE FROM evidence_recommendations WHERE flag_state_id IS NULL")
    op.alter_column(
        "evidence_recommendations",
        "flag_state_id",
        existing_type=sa.dialects.postgresql.UUID(as_uuid=True),
        nullable=False,
    )
