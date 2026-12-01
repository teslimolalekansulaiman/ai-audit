"""One Findings register: a place for "not a finding" on items that keep no decision

The Findings section now lists everything a case raised, from every source.
Most items already have a home for the auditor's decision; a platform check
with no issue behind it, a comparison no issue carries, an agent's finding and
a probe did not, so they could be confirmed but never set aside. This adds
that one record, keyed by the register item rather than by a row a round
re-creates.

Revision ID: 9e2c41a7d0b3
Revises: 4d8b2f6a9e13
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "9e2c41a7d0b3"
down_revision = "4d8b2f6a9e13"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "register_decisions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "case_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("audit_cases.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("item_key", sa.String(160), nullable=False),
        sa.Column("decision", sa.String(32), nullable=False, server_default="NOT_A_FINDING"),
        sa.Column("reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("actor", sa.String(120), nullable=False, server_default=""),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("case_id", "item_key", name="uq_register_decision"),
    )
    op.create_index("ix_register_decisions_case_id", "register_decisions", ["case_id"])


def downgrade() -> None:
    op.drop_index("ix_register_decisions_case_id", table_name="register_decisions")
    op.drop_table("register_decisions")
