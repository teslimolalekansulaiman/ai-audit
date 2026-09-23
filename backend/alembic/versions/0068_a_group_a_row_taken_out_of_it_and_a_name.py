"""A group, a row taken out of it, and a name the taxpayer trades under

Three tables for the three things a grouped Readings screen has to remember and
could not.

What the auditor decided about a population, which is not the same act as
agreeing what a description means. Agreeing that a wording means catering is a
statement about words; deciding to raise a finding over seventeen catering
transactions is a statement about the taxpayer. The second was never recorded,
so a case with every reading settled still could not say what anybody had
decided to do about any of them.

Which row they took out of it. A reading is keyed on the wording and applies to
every row carrying it - which is what stops two identical descriptions being
answered differently, and exactly why one row of eighteen cannot be argued with
by changing the reading.

And which names are the taxpayer's own. The accounts table answers the
ownership question when a narrative names an account. "Transfer to ABC Trading
Co." names none, and the deposit left the comparison against declared sales on
the strength of the word "transfer".

Revision ID: 8e5a2d41c9b6
Revises: 4c6b1f90a2d7
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "8e5a2d41c9b6"
down_revision: str | None = "4c6b1f90a2d7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_READING_SOURCE = postgresql.ENUM("REGISTER_ROW", "BANK_LINE", name="reading_source")
_OVERRIDE_ACTION = postgresql.ENUM("EXCLUDE", "MOVE", name="override_action")
_GROUP_DECISION = postgresql.ENUM(
    "CONFIRM_FINDING", "REQUEST_INFORMATION", "DISREGARD", name="group_decision"
)
_ALIAS_SOURCE = postgresql.ENUM(
    "REGISTRATION", "STATEMENT_HOLDER", "AUDITOR", name="alias_source"
)


def upgrade() -> None:
    # Created before the tables that use them, and referenced with
    # create_type=False below: a postgresql.ENUM passed as a column type creates
    # itself a second time, which fails on the duplicate.
    bind = op.get_bind()
    for enum in (_READING_SOURCE, _OVERRIDE_ACTION, _GROUP_DECISION, _ALIAS_SOURCE):
        enum.create(bind, checkfirst=True)

    op.create_table(
        "reading_row_overrides",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "case_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("audit_cases.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("question", sa.String(length=64), nullable=False),
        sa.Column(
            "source_kind",
            postgresql.ENUM("REGISTER_ROW", "BANK_LINE", name="reading_source", create_type=False),
            nullable=False,
        ),
        sa.Column("source_row_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "action",
            postgresql.ENUM("EXCLUDE", "MOVE", name="override_action", create_type=False),
            nullable=False,
        ),
        sa.Column("to_group", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("actor", sa.String(length=120), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("case_id", "question", "source_row_id", name="uq_reading_row_override"),
    )
    op.create_index("ix_reading_row_overrides_case_id", "reading_row_overrides", ["case_id"])
    op.create_index("ix_reading_row_overrides_source_row_id", "reading_row_overrides", ["source_row_id"])

    op.create_table(
        "reading_group_decisions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "case_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("audit_cases.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("question", sa.String(length=64), nullable=False),
        sa.Column("group_key", sa.String(length=64), nullable=False),
        sa.Column(
            "decision",
            postgresql.ENUM(
                "CONFIRM_FINDING",
                "REQUEST_INFORMATION",
                "DISREGARD",
                name="group_decision",
                create_type=False,
            ),
            nullable=False,
        ),
        sa.Column("note", sa.Text(), nullable=False, server_default=""),
        sa.Column(
            "members", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="[]"
        ),
        sa.Column(
            "recommendation_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("evidence_recommendations.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("actor", sa.String(length=120), nullable=False, server_default=""),
        sa.Column("decided_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("case_id", "question", "group_key", name="uq_reading_group_decision"),
    )
    op.create_index("ix_reading_group_decisions_case_id", "reading_group_decisions", ["case_id"])
    op.create_index(
        "ix_reading_group_decisions_recommendation_id",
        "reading_group_decisions",
        ["recommendation_id"],
    )

    op.create_table(
        "taxpayer_aliases",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "taxpayer_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("taxpayers.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("normalised", sa.String(length=255), nullable=False),
        sa.Column(
            "source",
            postgresql.ENUM(
                "REGISTRATION", "STATEMENT_HOLDER", "AUDITOR", name="alias_source", create_type=False
            ),
            nullable=False,
        ),
        sa.Column("confirmed_by", sa.String(length=120), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("taxpayer_id", "normalised", name="uq_taxpayer_alias"),
    )
    op.create_index("ix_taxpayer_aliases_taxpayer_id", "taxpayer_aliases", ["taxpayer_id"])
    op.create_index("ix_taxpayer_aliases_normalised", "taxpayer_aliases", ["normalised"])


def downgrade() -> None:
    op.drop_table("taxpayer_aliases")
    op.drop_table("reading_group_decisions")
    op.drop_table("reading_row_overrides")
    bind = op.get_bind()
    for enum in (_ALIAS_SOURCE, _GROUP_DECISION, _OVERRIDE_ACTION, _READING_SOURCE):
        enum.drop(bind, checkfirst=True)
