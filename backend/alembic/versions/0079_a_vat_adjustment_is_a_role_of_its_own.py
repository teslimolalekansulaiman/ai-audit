"""A VAT adjustment account is a role of its own.

The audit rule for the VAT control accounts constructs the books' net position
as the output tax, less the input tax, less the adjustments - and until now the
taxonomy had no third term. An account holding credit notes, bad debt relief,
an apportionment or a prior-period correction had nowhere to be confirmed as
what it is, so it was either left unsettled, which holds the whole comparison
at a gate, or confirmed as output or input tax, which puts a correction into
the population it corrects.

Either way the comparison against the return carries a difference that the
books do explain and this engine cannot, and a difference nothing explains is
the shape of a finding. So the role exists, the auditor confirms it like any
other, and the check subtracts it and names the accounts it subtracted.

The natural side is the debit, which is where a reduction of output tax falls;
an adjustment increasing the tax is the same account moving the other way, and
nothing here depends on which way it went.

Revision ID: d8b1c3e5a07f
Revises: c4f7a2d81b93
"""

from alembic import op

revision = "d8b1c3e5a07f"
down_revision = "c4f7a2d81b93"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE account_role ADD VALUE IF NOT EXISTS 'VAT_ADJUSTMENTS'")


def downgrade() -> None:
    # Postgres cannot remove a value from an enum type, and rewriting the type
    # would take a lock on every column that uses it. A role nothing is
    # confirmed as is inert, so the value is left in place.
    pass
