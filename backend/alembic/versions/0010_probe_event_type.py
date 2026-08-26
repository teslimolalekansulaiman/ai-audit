"""a timeline event for accepting or setting aside a probe

Revision ID: b62f8c05d719
Revises: 7d3b9e14a852
Create Date: 2026-08-26 03:40:00.000000
"""

from collections.abc import Sequence

from alembic import op

revision: str = "b62f8c05d719"
down_revision: str | None = "7d3b9e14a852"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE event_type ADD VALUE IF NOT EXISTS 'PROBE_UPDATED'")


def downgrade() -> None:
    # Postgres cannot drop an enum value in use, and rewriting the type would
    # rewrite every timeline row. The value is inert once the code is rolled back.
    pass
