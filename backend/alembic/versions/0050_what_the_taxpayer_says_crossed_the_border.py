"""Two listings the pack had no slot for, and three columns no register could keep.

The customs registers are the declarations the customs system holds. What the
taxpayer's own books say about the same movements is a different document and
was arriving with nowhere to go - attached as "other evidence", parsed by
nothing, read by no rule. Merging it into the sales or purchase register would
have been worse than losing it: every export would then have been counted twice
against the return, and the reconciliation would have reported a difference the
taxpayer never made. So they are populations of their own.

The three columns are the other half. Quantity, unit and a line's stated type
are things a register has always been able to carry and no schema declared, so
every file that had them threw them away on the way in. A line of ten units at
a hundred and a line of one at a thousand are the same money and different
transactions, and until now they were the same row.

Revision ID: c3f1b7d64a28
Revises: b6e02d5a91c4
"""

import sqlalchemy as sa
from alembic import op

revision = "c3f1b7d64a28"
down_revision = "b6e02d5a91c4"
branch_labels = None
depends_on = None

#: Each new member, and the enum it belongs to. Both are Postgres enums, so a
#: kind that exists only in Python is a kind that raises on the first insert.
_VALUES: tuple[tuple[str, str], ...] = (
    ("document_kind", "TAXPAYER_IMPORTS"),
    ("document_kind", "TAXPAYER_EXPORTS"),
    ("dataset_kind", "TAXPAYER_IMPORTS"),
    ("dataset_kind", "TAXPAYER_EXPORTS"),
)


def upgrade() -> None:
    # ADD VALUE is not transactional, so it goes on its own connection with
    # autocommit. IF NOT EXISTS makes a partially applied migration safe to
    # re-run, which a non-transactional statement has to be.
    with op.get_context().autocommit_block():
        for enum_name, value in _VALUES:
            op.execute(f"ALTER TYPE {enum_name} ADD VALUE IF NOT EXISTS '{value}'")

    # Not money, and so not quantised to the halala: a weight rounded to two
    # places is a weight the file did not state.
    op.add_column("register_rows", sa.Column("quantity", sa.Numeric(20, 6), nullable=True))
    op.add_column("register_rows", sa.Column("unit_of_measure", sa.String(32), nullable=True))
    # Stored under its own name rather than as the supply category. A column
    # headed "type" may be the VAT treatment or it may be what kind of thing
    # was supplied, and reading it as the first when it is the second would put
    # a product class into every rate check on the file.
    op.add_column("register_rows", sa.Column("line_type", sa.String(64), nullable=True))


def downgrade() -> None:
    """The columns come back off; the enum values stay.

    Postgres cannot drop a value from an enum without rebuilding the type and
    rewriting every column that uses it, which risks the data to undo something
    that costs nothing left in place: a value no row carries is inert.
    """
    op.drop_column("register_rows", "line_type")
    op.drop_column("register_rows", "unit_of_measure")
    op.drop_column("register_rows", "quantity")
