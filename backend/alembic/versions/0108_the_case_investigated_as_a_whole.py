"""The case investigated as a whole

A sixth way a question opens: the investigator reading the case as a whole
and exploring it with the platform's own measurements - who the money came
from and went to, whether it stays, what the documents together imply - and
reporting the patterns it found, the explanations that would fit each, and
what to ask the taxpayer for. Its questions carry their own origin, so a
reader can tell a pattern a model reasoned its way to from a rule that fired.

What it reported is kept on its run: the summary, the facts that frame the
case, the requests it proposed and what the guard withheld. Kept rather than
recomputed, because the report is what the auditor was shown.

Revision ID: 8c2f61d4a9e7
Revises: 3e9b5c71d0a4
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "8c2f61d4a9e7"
down_revision = "3e9b5c71d0a4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ADD VALUE is not transactional, so it runs on its own autocommit block;
    # IF NOT EXISTS makes a partially applied migration safe to re-run.
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE signal_origin ADD VALUE IF NOT EXISTS 'CASE_INVESTIGATION'")
    op.add_column(
        "agent_runs",
        sa.Column(
            "report",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
    )


def downgrade() -> None:
    """The column goes; the enum value stays.

    Postgres cannot drop a value from an enum without rebuilding the type, and
    a value no row carries is inert. Rows that do carry it would have to be
    reassigned first, and there is no honest origin to reassign them to.
    """
    op.drop_column("agent_runs", "report")
