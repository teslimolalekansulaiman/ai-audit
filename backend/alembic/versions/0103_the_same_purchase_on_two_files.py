"""The same purchase on more than one purchase file.

Each purchase file - the register, the exempt listing, the reverse-charge
listing, the import listing - was compared with its own box and with nothing
else, so a purchase on two of them was supported twice and no comparison said
so. One comparison now puts every file against every other, and what it finds
is neither a difference nor an inability to compare, so it concludes under a
status of its own.

Revision ID: f089ef90e604
Revises: 0c393f6bf609
"""

from alembic import op

revision = "f089ef90e604"
down_revision = "0c393f6bf609"
branch_labels = None
depends_on = None

#: Postgres enums: a kind or a status that exists only in Python raises the
#: first time a row carrying it is stored. Named here because the test
#: comparing the code's kinds and statuses with the database's reads this.
_VALUES: tuple[tuple[str, str], ...] = (
    ("reconciliation_kind", "PURCHASE_POPULATION_OVERLAP"),
    ("reconciliation_status", "OVERLAPPING"),
)
_STATUSES: tuple[str, ...] = tuple(
    value for enum_name, value in _VALUES if enum_name == "reconciliation_status"
)


def upgrade() -> None:
    # ADD VALUE is not transactional, so it goes on its own connection with
    # autocommit. IF NOT EXISTS makes a partially applied migration safe to
    # re-run, which a non-transactional statement has to be.
    with op.get_context().autocommit_block():
        for enum_name, value in _VALUES:
            op.execute(f"ALTER TYPE {enum_name} ADD VALUE IF NOT EXISTS '{value}'")


def downgrade() -> None:
    """Nothing to take off.

    Postgres cannot drop a value from an enum without rebuilding the type and
    rewriting every column that uses it, and a value no row carries is inert.
    """
