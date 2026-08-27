"""case-aware conversation, kept as part of the case file

Revision ID: b73e9d04f815
Revises: a41d7b58c206
Create Date: 2026-08-27 13:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "b73e9d04f815"
down_revision: str | None = "a41d7b58c206"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Kept rather than held in the browser: what an auditor asked about a case
    # and what they were told is part of how the audit was conducted, and a
    # question answered wrongly needs to be findable afterwards.
    op.create_table(
        "chat_messages",
        sa.Column("id", sa.UUID(), nullable=False),
        # Turn order, which created_at cannot give: both halves of one
        # exchange are written in the same transaction and now() returns the
        # transaction time, so they carry an identical timestamp.
        sa.Column("seq", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("case_id", sa.UUID(), nullable=False),
        sa.Column("role", sa.String(length=16), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("round_number", sa.Integer(), nullable=True),
        # References resolved against the case snapshot, so an answer can be
        # opened rather than taken on trust.
        sa.Column("citations", postgresql.JSONB(astext_type=sa.Text()), server_default="[]", nullable=False),
        # What the answer was computed from, in order.
        sa.Column("tool_calls", postgresql.JSONB(astext_type=sa.Text()), server_default="[]", nullable=False),
        # True when the platform declined because the case does not hold the
        # answer. A refusal is a result, and is recorded as one.
        sa.Column("unanswered", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("model", sa.String(length=120), server_default="", nullable=False),
        sa.Column("prompt_version", sa.String(length=32), server_default="", nullable=False),
        sa.Column("actor", sa.String(length=120), server_default="Auditor", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["case_id"], ["audit_cases.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_chat_messages_case_id"), "chat_messages", ["case_id"])


def downgrade() -> None:
    op.drop_index(op.f("ix_chat_messages_case_id"), table_name="chat_messages")
    op.drop_table("chat_messages")
