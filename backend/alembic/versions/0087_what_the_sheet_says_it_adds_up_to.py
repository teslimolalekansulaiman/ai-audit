"""What the sheet says its columns add up to, kept so it can be tested.

A trial balance states its own totals on a line at the bottom, and that line is
the one assertion the file makes about its own completeness. The parser already
found it - it has to, because read as an account it double-counts the whole
population - and then threw the figures away with the rest of the row.

So the claim could never be tested. A sheet whose totals line reads 450,652
over rows adding to 400,000 parsed as a clean register of 400,000: the rows are
internally consistent, every balance check passes, and the file is short by
50,652 with nothing anywhere to say so. That is the shape of a filtered export,
a hidden row, or a transfer that dropped lines - and it understates every figure
drawn from the file while looking sound.

One column, holding what each money column was claimed to come to. Written only
where every sheet of the document stated its totals: a partial claim compared
against the whole population would manufacture a shortfall out of a file that
states nothing wrong.

Revision ID: c5a8e2f71b94
Revises: f8d41b6e2c07
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "c5a8e2f71b94"
down_revision = "f8d41b6e2c07"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "datasets",
        sa.Column(
            "stated_totals",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default="{}",
        ),
    )


def downgrade() -> None:
    op.drop_column("datasets", "stated_totals")
