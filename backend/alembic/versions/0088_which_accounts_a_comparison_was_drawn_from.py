"""Which accounts a comparison was drawn from, so a request can name them.

A bridge said "Trial balance, 4 revenue account(s), the period's movement" -
how many, and on what basis. That is what a reader of the comparison needs, and
it is not what the taxpayer being asked to explain the difference needs: they
have to know which four, and go and look at them.

The engine knew all along. The accounts are in hand at the moment the figure is
drawn, and only their count survived into the record - so a request drafted from
the comparison could say nothing more specific than its title, and an auditor
either typed the account numbers themselves or sent a question nobody could act
on without a phone call first.

Revision ID: a7f3d9c2e815
Revises: c5a8e2f71b94
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "a7f3d9c2e815"
down_revision = "c5a8e2f71b94"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "reconciliations",
        sa.Column(
            "references",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default="[]",
        ),
    )


def downgrade() -> None:
    op.drop_column("reconciliations", "references")
