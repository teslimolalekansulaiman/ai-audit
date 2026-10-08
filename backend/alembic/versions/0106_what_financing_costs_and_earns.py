"""What financing costs and earns.

A project company drew a billion riyals of financing and earned interest on
the deposits it held, and the taxonomy had nowhere to put either side of that:
an interest expense was an operating cost or work in progress, interest income
was other income with rent and disposals, and interest owed was an accrual.
So a comparison of the financing taken against what it cost, or of the
interest earned against what the bank paid, had no accounts to read.

Three roles, two of them kinds of an existing one so every rule reading the
parent reads them too: finance income is other income, and interest payable is
an accrual.

Revision ID: 7d41c2e9b850
Revises: 0b32069f6679
"""

from alembic import op

revision = "7d41c2e9b850"
down_revision = "0b32069f6679"
branch_labels = None
depends_on = None

_VALUES: tuple[tuple[str, str], ...] = (
    ("account_role", "FINANCE_INCOME"),
    ("account_role", "FINANCE_COSTS"),
    ("account_role", "INTEREST_PAYABLE"),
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
    rewriting every column that uses it, and a role nothing is confirmed as is
    inert.
    """
