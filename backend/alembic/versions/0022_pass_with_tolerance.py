"""a pass the tolerance absorbed is not the same claim as a pass that is exact

Revision ID: e2a94c1b5f70
Revises: d7b3f0a2c914
Create Date: 2026-08-28 17:50:00.000000
"""

from collections.abc import Sequence

from alembic import op

revision: str = "e2a94c1b5f70"
down_revision: str | None = "d7b3f0a2c914"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # A register where every line is a halala out and a register that agrees
    # exactly are different files. The spec allows the variance - neither is an
    # exception - but reporting both as PASSED loses the only signal that would
    # tell an auditor which of the two they are reading, and a population
    # rounding consistently in one direction is worth a second look.
    #
    # ALTER TYPE ... ADD VALUE cannot run inside a transaction block on older
    # servers, and alembic wraps migrations in one.
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE rule_status ADD VALUE IF NOT EXISTS 'PASS_WITH_TOLERANCE'")


def downgrade() -> None:
    # Postgres cannot drop a value from an enum without rebuilding the type and
    # every column using it, which would discard stored results. The rows fold
    # back into the plain pass they were before this distinction existed.
    op.execute("UPDATE rule_results SET status = 'PASSED' WHERE status = 'PASS_WITH_TOLERANCE'")
