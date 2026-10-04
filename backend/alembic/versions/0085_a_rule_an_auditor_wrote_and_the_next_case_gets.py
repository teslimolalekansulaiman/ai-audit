"""A check an auditor wrote, kept for every case after the one it was tried on.

The rule builder could read a draft into a plan, compile the measurement into a
spec its own parser validates, and run it against a real file so what the
auditor approved was a result rather than a sentence. Then the plan died with
the request. ``app/routers/rules.py`` said so in its first line - "Nothing here
stores anything" - and the spec the planner built carried ``key:
"awaiting-approval"``, shaped for a row that did not exist.

So an auditor could author a check, watch it work on their own file, approve
it, and have nothing at all: not in the case, not in a catalogue, not for the
next audit. This is the row.

One table, and three of its columns are the design:

``definition``  the executable half, as ordered steps - each naming the
                capability that runs it, what it reads, what it depends on, and
                what has to be confirmed before the next one. Every workflow
                has one step today because one is what the planner can compile;
                storing the single shape instead would mean migrating every
                live rule the day the second arrives, and a rule whose stored
                form changed underneath it is what versioning exists to prevent
``version``     a row, never an edit. A case materialises a step under a key
                carrying the version, so a case that ran v1 goes on asking v1's
                question and v2 reaches the cases that had not seen the rule
``trial``       the run that justified publishing it. A rule approved having
                never run is the false pass this engine refuses everywhere
                else, one layer up from where it usually refuses it

Revision ID: e3c9f17a4d82
Revises: d7b2e4a91c63
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "e3c9f17a4d82"
down_revision = "d7b2e4a91c63"
branch_labels = None
depends_on = None

_TABLE = "published_rules"


def upgrade() -> None:
    op.create_table(
        _TABLE,
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("code", sa.String(64), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("question", sa.Text(), nullable=False, server_default=""),
        sa.Column("understood", sa.Text(), nullable=False, server_default=""),
        sa.Column("regulation", sa.Text(), nullable=False, server_default=""),
        sa.Column("family", sa.String(64), nullable=False, server_default=""),
        sa.Column("outcome", sa.String(64), nullable=False, server_default=""),
        sa.Column("definition", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("documents", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("trial", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("published_by", sa.String(120), nullable=False, server_default=""),
        sa.Column(
            "published_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")
        ),
        # Null while live. A retired version still executes on the cases that
        # already hold it; it simply reaches no new ones.
        sa.Column("retired_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("code", "version", name="uq_published_rule_version"),
    )
    op.create_index("ix_published_rules_code", _TABLE, ["code"])
    # The question every round asks: which rules are live. Partial, because the
    # retired ones are never in the answer and there will be more of them.
    op.create_index(
        "ix_published_rules_live",
        _TABLE,
        ["code", "version"],
        postgresql_where=sa.text("retired_at IS NULL"),
    )


def downgrade() -> None:
    op.drop_index("ix_published_rules_live", table_name=_TABLE)
    op.drop_index("ix_published_rules_code", table_name=_TABLE)
    op.drop_table(_TABLE)
