"""Revenue, advances and other income against the return rather than the register.

The books were already compared with the sales register, and that is a
different question from the one the audit rule asks. A register can be complete
against the books and still not be what was filed, and plenty of returns are
prepared from something other than the register - so the comparison that closes
the triangle is the books against the return, and it did not exist.

Three populations on the books' side, because the return should carry all
three. Revenue is the obvious one. Money taken before the supply is not: its
tax point can fall on the payment, so the return declares it, while the
accounts hold it as a liability until the supply happens - and a books side
without it reads low against a return that included it, which looks like the
return over-declaring and is the taxpayer doing it right. Income the books call
other is the third, because a label is not a VAT treatment: it is put on the
screen beside the difference rather than left out on a guess about what is in
it.

Revision ID: f2a6d90c51b8
Revises: d8b1c3e5a07f
"""

from alembic import op

revision = "f2a6d90c51b8"
down_revision = "d8b1c3e5a07f"
branch_labels = None
depends_on = None

#: The reconciliation kind is a Postgres enum, so a comparison that exists only
#: in Python is one that raises the first time a round tries to store it. Named
#: here rather than written inline, because the test that compares the code's
#: kinds with the database's reads this.
_VALUES: tuple[tuple[str, str], ...] = (("reconciliation_kind", "BOOKS_REVENUE_VS_RETURN"),)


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
