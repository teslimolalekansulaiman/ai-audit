"""The purchases whose tax the buyer accounts for themselves.

The sibling of the listing before it, and the box behind it differs in the one
way that decides every comparison drawn from it. Exempt purchases state no tax
anywhere; a reverse-charged purchase states a great deal of it on the return and
none at all on the invoice, because the supplier charges none. So the listing is
evidence of what the supplies were worth and can never be evidence of the tax,
and a comparison that forgot the difference would report the whole of the
declared tax as unaccounted for on every file that was prepared correctly.

The kinds are stored, so the database has to know all three names before a sheet
carrying one can be classified, a dataset stored, or the comparison written down.

Revision ID: b6c13f9a4e82
Revises: f2a9c4e71b58
"""

from alembic import op

revision = "b6c13f9a4e82"
down_revision = "f2a9c4e71b58"
branch_labels = None
depends_on = None

#: Each of these is a Postgres enum, so a kind that exists only in Python is
#: one that raises the first time a row carrying it is stored. Named here
#: rather than written inline, because the test that compares the code's kinds
#: with the database's reads this.
_VALUES: tuple[tuple[str, str], ...] = (
    ("document_kind", "REVERSE_CHARGE_PURCHASES"),
    ("dataset_kind", "REVERSE_CHARGE_PURCHASES"),
    ("reconciliation_kind", "REVERSE_CHARGE_LISTING_VS_RETURN"),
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
