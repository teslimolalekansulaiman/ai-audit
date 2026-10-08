"""The purchases a taxpayer files apart because they carry no tax.

The exempt box on the return had nothing it could be put against. Every other
figure on the form has a population behind it - a register, a declaration
listing, a trial balance - and box 11 had the purchase register, which is the
input-tax population and so the one place those lines are not. Folded in they
are a share of a total nobody can single out again; left out they are a figure
declared and unsupported, and the platform's only answer about them was the
purchase comparison reporting the whole of them as unexplained difference.

So the listing is a document of its own, and the three enums a document travels
through have to know the name before a row carrying it can be stored.

Revision ID: f2a9c4e71b58
Revises: c8d2f91a4e67
"""

from alembic import op

revision = "f2a9c4e71b58"
down_revision = "c8d2f91a4e67"
branch_labels = None
depends_on = None

#: Each of these is a Postgres enum, so a kind that exists only in Python is
#: one that raises the first time a sheet is classified, a dataset stored or a
#: comparison written down. Named here rather than inline, because the test
#: that compares the code's kinds with the database's reads this.
_VALUES: tuple[tuple[str, str], ...] = (
    ("document_kind", "EXEMPT_PURCHASES"),
    ("dataset_kind", "EXEMPT_PURCHASES"),
    ("reconciliation_kind", "EXEMPT_PURCHASES_VS_RETURN"),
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
