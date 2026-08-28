"""the net position the return declares, as a reconciliation of its own

Revision ID: c5e1a9d73b62
Revises: b4c8e02f7a15
Create Date: 2026-08-28 16:00:00.000000
"""

from collections.abc import Sequence

from alembic import op

revision: str = "c5e1a9d73b62"
down_revision: str | None = "b4c8e02f7a15"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Sales value, output VAT, purchase value and input VAT are four subtotals.
    # None of them is the money. Output overstated and input overstated by the
    # same amount is two large differences and no tax effect; output understated
    # with input overstated is two differences pointing the same way and is an
    # assessment. Only the net says which, so it is reconciled in its own right
    # rather than left for the reader to subtract.
    #
    # ALTER TYPE ... ADD VALUE cannot run inside a transaction block on older
    # servers, and alembic wraps migrations in one. IF NOT EXISTS makes the
    # statement idempotent so a re-run after a partial failure is safe.
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE reconciliation_kind ADD VALUE IF NOT EXISTS 'NET_VAT'")


def downgrade() -> None:
    # Postgres cannot drop a value from an enum. Removing it would mean
    # rebuilding the type and every column using it, which would discard stored
    # reconciliations - a worse outcome than an unused label, so the value
    # stays and the rows that use it go.
    op.execute("DELETE FROM reconciliations WHERE kind = 'NET_VAT'")
