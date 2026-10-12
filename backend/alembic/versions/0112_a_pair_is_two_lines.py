"""A pair is two lines

A check that finds two invoices billing the same amount to the same customer a
few days apart raised one exception, pointed at the later invoice, with the
earlier one reduced to its date among the figures. Six pairs read as six
unrelated invoices of six different amounts. An exception now records the
other lines it is about beside its own, so a pair is shown as its two lines.

And a check's count of what it took issue with says what it counted. A check
on the file's columns raised one exception per missing column, and the screen
called them rows: seven rows out of six examined.

Revision ID: 7b3e9d1f2a64
Revises: 4f8a1c2e9b37
"""

import sqlalchemy as sa

from alembic import op

revision = "7b3e9d1f2a64"
down_revision = "4f8a1c2e9b37"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "rule_exceptions",
        sa.Column("with_lines", sa.JSON(), nullable=False, server_default="[]"),
    )
    op.add_column(
        "rule_results",
        sa.Column("unit", sa.String(length=16), nullable=False, server_default="row"),
    )


def downgrade() -> None:
    op.drop_column("rule_results", "unit")
    op.drop_column("rule_exceptions", "with_lines")
