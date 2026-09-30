"""Ten roles the taxonomy had nowhere to put, and two of them are distinctions
the arithmetic depends on.

A hundred and nineteen accounts from a live chart went through the
classification and twelve of them had no honest answer. Employee advances, a
zakat and income tax charge, gifts and samples, landed costs sitting in transit,
provisions kept apart from accruals: each is an ordinary thing for a set of
books to hold, and each had to be either left unsettled - which holds every rule
that reads the books at a gate - or confirmed as the nearest thing, which is the
worse of the two because the figure then comes out wrong and says nothing about
being wrong. Employee advances confirmed as trade receivables overstated what
the taxpayer was taken to have invoiced by 3.9%.

Five of the ten are kinds of a role that already existed, and they are here
because the parent is not precise enough to compute with:

- A receivable raised on an export carries no tax and a domestic one carries it
  in the balance. Comparing every receivable against sales plus output tax
  charges the export half with tax it never carried.
- Crediting raw materials moves them into production; crediting finished goods
  moves them out of the door. A rule reading goods that left the warehouse off
  both sums overstated it by 23% on that same chart.

Nothing has to use the finer role. A chart that does not separate them is
answered at the parent, every rule asking for the parent gets the kinds with it,
and the precision is the file's to offer.

Revision ID: b93e4c6f2a05
Revises: a7c05e3f9d42
"""

from alembic import op

revision = "b93e4c6f2a05"
down_revision = "a7c05e3f9d42"
branch_labels = None
depends_on = None

#: Named rather than written inline, because the test that compares the
#: database's vocabulary with the code's taxonomy reads this.
_VALUES: tuple[tuple[str, str], ...] = (
    ("account_role", "SALES_RETURNS_INVENTORY"),
    ("account_role", "ZAKAT_AND_INCOME_TAX"),
    ("account_role", "GIFTS_AND_SAMPLES"),
    ("account_role", "RECEIVABLES_DOMESTIC"),
    ("account_role", "RECEIVABLES_EXPORT"),
    ("account_role", "EMPLOYEE_RECEIVABLES"),
    ("account_role", "INVENTORY_RAW_MATERIALS"),
    ("account_role", "INVENTORY_FINISHED_GOODS"),
    ("account_role", "GOODS_IN_TRANSIT"),
    ("account_role", "PROVISIONS"),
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
    rewriting every column that uses it. A role no row is confirmed as is inert,
    so the values are left in place.
    """
