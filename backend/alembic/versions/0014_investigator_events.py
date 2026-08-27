"""timeline events for the investigative agent

Revision ID: a41d7b58c206
Revises: 5f2a8c93e174
Create Date: 2026-08-27 11:30:00.000000
"""

from collections.abc import Sequence

from alembic import op

revision: str = "a41d7b58c206"
down_revision: str | None = "5f2a8c93e174"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Running the investigation and reviewing what it produced are both audit
    # acts, so they belong on the same timeline as every other one.
    op.execute("ALTER TYPE event_type ADD VALUE IF NOT EXISTS 'INVESTIGATION_RUN'")
    op.execute("ALTER TYPE event_type ADD VALUE IF NOT EXISTS 'AGENT_FINDING_REVIEWED'")


def downgrade() -> None:
    # PostgreSQL cannot drop a value from an enum in place, and rebuilding the
    # type would rewrite every event row. The values are harmless if unused.
    pass
