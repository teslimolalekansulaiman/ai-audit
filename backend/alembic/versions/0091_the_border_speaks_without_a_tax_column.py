"""A comparison for the files whose customs extract states no tax.

The two import regimes are told apart by whether the border collected tax on
each declaration, and a customs extract need not carry that column. The one in
front of us names the importer, the declaration, the goods, the weights and the
value assessed, and no tax at all - so both regime comparisons decline, each
correctly, because neither can say which of the two boxes a declaration belongs
in.

What they decline to say is that goods crossed the border. A taxpayer declaring
nothing under either import box, while the customs system holds ten
declarations against its own name, is the plainest finding this side has, and
answering it needs no split: whichever regime the goods were under, the return
declares nothing for either. The triangle's third edge went undrawn and
reported "one side of this comparison is not stated" - over a return that
stated both boxes, as nil.

So there is a comparison that nets the two boxes against the whole population,
drawn only where the split cannot be made. Netting is what the regime
comparisons deliberately refuse, and their reason is good wherever the regimes
can be told apart: a shortfall in one would hide an excess in the other. Where
no column tells them apart there are not two figures for one to hide behind.

Revision ID: e3f7a21c9b64
Revises: d4b19e7c6a23
"""

from alembic import op

revision = "e3f7a21c9b64"
down_revision = "d4b19e7c6a23"
branch_labels = None
depends_on = None

#: The reconciliation kind is a Postgres enum, so a comparison that exists only
#: in Python is one that raises the first time a round tries to store it. Named
#: here rather than written inline, because the test that compares the code's
#: kinds with the database's reads this.
_VALUES: tuple[tuple[str, str], ...] = (("reconciliation_kind", "IMPORTS_VALUE_VS_RETURN"),)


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
