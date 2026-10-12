"""What a check's figure rests on, and what each side of a comparison is

A check that finds the same amount billed by two suppliers states the tax at
stake if the lines are one piece of work - SAR 9,641,250.00 on case 7 - and the
screen headed it "VAT in question: none calculable", because only a measured
figure was kept. The figure that holds only if the question is answered one way
is now kept beside it.

And a comparison records what each of its two figures is. The import
declarations against the purchase records put the purchase register in the
column headed "Declared" - nothing about it is a declaration - and which
document stands on which side depends on whether the declarations could be
matched, so the names are the builder's to state, not the catalogue's.

Revision ID: 9c4e2a7b1d35
Revises: 7b3e9d1f2a64
"""

import sqlalchemy as sa

from alembic import op

revision = "9c4e2a7b1d35"
down_revision = "7b3e9d1f2a64"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("rule_results", sa.Column("conditional_vat", sa.Numeric(18, 2), nullable=True))
    op.add_column(
        "reconciliations",
        sa.Column("sides", sa.JSON(), nullable=False, server_default="[]"),
    )


def downgrade() -> None:
    op.drop_column("reconciliations", "sides")
    op.drop_column("rule_results", "conditional_vat")
