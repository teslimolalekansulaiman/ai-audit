"""timeline events for reviewing evidence and closing a request

Revision ID: e91c5a3d7b48
Revises: c4e1b7d92f30
Create Date: 2026-08-26 01:40:00.000000
"""

from collections.abc import Sequence

from alembic import op

revision: str = "e91c5a3d7b48"
down_revision: str | None = "c4e1b7d92f30"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Autogenerate does not notice values added to an existing enum. Each runs
    # outside the transaction because Postgres will not let a value be added
    # and used within the same one.
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE event_type ADD VALUE IF NOT EXISTS 'EVIDENCE_REVIEWED'")
        op.execute("ALTER TYPE event_type ADD VALUE IF NOT EXISTS 'REQUEST_CLOSED'")


def downgrade() -> None:
    # Postgres cannot drop a value from an enum in use. The values are additive
    # and harmless to leave behind; nothing reads them once the code is rolled
    # back, and rewriting the type would rewrite every timeline row.
    pass
