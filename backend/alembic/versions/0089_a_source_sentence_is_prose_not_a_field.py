"""The sentence saying where a figure came from is prose, not a short field.

``declared_source`` and ``reconstructed_source`` held 160 characters. What goes
in them is composed: a books comparison names how many accounts it read, on
what basis it read them, and how much of the chart nobody has classified; the
net VAT comparison adds what the adjustment accounts moved by and why it did
not subtract them. Those run past 160 easily - a single VAT payable account on
a chart of ten unclassified ones composes 196.

It did not truncate. Postgres refuses the write, so the round that drew the
comparison failed outright, and an auditor with enough unplaced accounts got a
500 from the investigation rather than a shortened sentence. The cap protected
nothing and cost the whole round.

Revision ID: b2e6c4f08d71
Revises: a7f3d9c2e815
"""

import sqlalchemy as sa
from alembic import op

revision = "b2e6c4f08d71"
down_revision = "a7f3d9c2e815"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for column in ("declared_source", "reconstructed_source"):
        op.alter_column(
            "reconciliations",
            column,
            existing_type=sa.String(length=160),
            type_=sa.Text(),
            existing_nullable=False,
        )


def downgrade() -> None:
    # Truncating on the way back, because the rows written since may be longer
    # than the column is about to become and a failed downgrade is worse than a
    # shortened sentence.
    for column in ("declared_source", "reconstructed_source"):
        op.execute(f"UPDATE reconciliations SET {column} = LEFT({column}, 160)")
        op.alter_column(
            "reconciliations",
            column,
            existing_type=sa.Text(),
            type_=sa.String(length=160),
            existing_nullable=False,
        )
