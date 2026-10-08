"""Everything that belongs in box 9, and the tax it owes.

Box 9 declares two things the taxpayer accounts for themselves: services bought
from abroad, which are on the reverse-charge listing and on no customs record,
and goods imported with their tax deferred to the return, which are on the
import declarations and on no listing of services. Each was compared with the
box alone, so neither could say the box was short - a box missing the goods
matched the services exactly. And nothing put the tax against the box at all,
because the listing states none: the supplier charges nothing on a
reverse-charged supply, and the tax is the base at the rate in force.

Two comparisons, and a place for the figures a reader of them needs side by
side that are not comparisons themselves - the tax per rate, and what each
source contributed.

Revision ID: 7d5634b5b975
Revises: 4dc856b0eeb3
"""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision = "7d5634b5b975"
down_revision = "4dc856b0eeb3"
branch_labels = None
depends_on = None

#: Postgres enums: a kind that exists only in Python raises the first time a row
#: carrying it is stored. Named here because the test comparing the code's kinds
#: with the database's reads this.
_VALUES: tuple[tuple[str, str], ...] = (
    ("reconciliation_kind", "REVERSE_CHARGE_BOX_VS_SOURCES"),
    ("reconciliation_kind", "REVERSE_CHARGE_TAX_VS_RETURN"),
)


def upgrade() -> None:
    op.add_column(
        "reconciliations",
        sa.Column("position", JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
    )
    # ADD VALUE is not transactional, so it goes on its own connection with
    # autocommit. IF NOT EXISTS makes a partially applied migration safe to
    # re-run, which a non-transactional statement has to be.
    with op.get_context().autocommit_block():
        for enum_name, value in _VALUES:
            op.execute(f"ALTER TYPE {enum_name} ADD VALUE IF NOT EXISTS '{value}'")


def downgrade() -> None:
    """The column comes off; the kinds stay.

    Postgres cannot drop a value from an enum without rebuilding the type and
    rewriting every column that uses it, and a value no row carries is inert.
    """
    op.drop_column("reconciliations", "position")
