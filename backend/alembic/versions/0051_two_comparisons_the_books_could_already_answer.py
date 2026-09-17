"""Two comparisons the trial balance could already answer, and nobody asked.

Both read accounts an auditor has already classified, and both need one side of
the period's movement rather than the net of it.

The first counts what customers were billed, off the debit side of receivables,
and puts it against the supplies the return declares with the tax on them. It is
an independent count: a credit sale lands in receivables whatever the sales
register was compiled from.

The second counts what left the warehouse, off the credit side of inventory, and
puts it against the same supplies. Stock is credited at cost and a supply is
declared at its selling price, so it is a bound rather than an equality and can
only fail in one direction - stock released above everything declared is stock
that went out with no supply behind it.

Revision ID: 9d4c2ae70f16
Revises: c3f1b7d64a28
"""

from alembic import op

revision = "9d4c2ae70f16"
down_revision = "c3f1b7d64a28"
branch_labels = None
depends_on = None

#: The reconciliation kind is a Postgres enum, so a comparison that exists only
#: in Python is one that raises the first time a round tries to store it.
_VALUES: tuple[tuple[str, str], ...] = (
    ("reconciliation_kind", "BOOKS_RECEIVABLES"),
    ("reconciliation_kind", "BOOKS_INVENTORY_VS_SALES"),
)


def upgrade() -> None:
    # ADD VALUE is not transactional, so it goes on its own connection with
    # autocommit. IF NOT EXISTS makes a partially applied migration safe to
    # re-run, which a non-transactional statement has to be.
    with op.get_context().autocommit_block():
        for enum_name, value in _VALUES:
            op.execute(f"ALTER TYPE {enum_name} ADD VALUE IF NOT EXISTS '{value}'")


def downgrade() -> None:
    """Nothing comes off.

    Postgres cannot drop a value from an enum without rebuilding the type and
    rewriting every column that uses it, which risks the stored rounds to undo
    something that costs nothing left in place: a value no row carries is inert.
    """
