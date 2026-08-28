"""an evidence request states what it would settle, what is already held, and every issue it serves

Revision ID: f4c8e1d09a35
Revises: e2a94c1b5f70
Create Date: 2026-08-28 18:40:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "f4c8e1d09a35"
down_revision: str | None = "e2a94c1b5f70"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # A request carried what it would prove and nothing about what answering it
    # would settle, what the case already holds that bears on it, or how it had
    # been narrowed since it was proposed. All three are what stop a request
    # plan reading as a shopping list.
    op.add_column(
        "evidence_recommendations",
        sa.Column("expected_resolution", sa.Text(), nullable=False, server_default=""),
    )
    op.add_column(
        "evidence_recommendations",
        sa.Column("evidence_held", sa.Text(), nullable=False, server_default=""),
    )
    op.add_column(
        "evidence_recommendations",
        sa.Column(
            "scope",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default="{}",
        ),
    )
    op.add_column(
        "evidence_recommendations",
        sa.Column(
            "edits",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default="[]",
        ),
    )

    # A request serves several issues once overlapping ones are consolidated,
    # and the trace back to each has to survive the merge - otherwise the
    # auditor cannot see what answering it would settle.
    op.create_table(
        "recommendation_issues",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "recommendation_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("evidence_recommendations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "flag_state_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("flag_states.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("covers", sa.Integer(), nullable=False, server_default="0"),
        sa.UniqueConstraint("recommendation_id", "flag_state_id", name="uq_recommendation_issue"),
    )
    op.create_index(
        "ix_recommendation_issues_recommendation_id",
        "recommendation_issues",
        ["recommendation_id"],
    )
    op.create_index(
        "ix_recommendation_issues_flag_state_id", "recommendation_issues", ["flag_state_id"]
    )


def downgrade() -> None:
    op.drop_table("recommendation_issues")
    for column in ("edits", "scope", "evidence_held", "expected_resolution"):
        op.drop_column("evidence_recommendations", column)
