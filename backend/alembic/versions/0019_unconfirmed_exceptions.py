"""a finding the rule could no longer confirm stands, and says why

Revision ID: b4c8e02f7a15
Revises: a7d3f1b04e29
Create Date: 2026-08-28 13:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b4c8e02f7a15"
down_revision: str | None = "a7d3f1b04e29"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # A stored finding has three states after a run, and two columns carry them.
    #
    #   still_present=True,  unconfirmed_reason=''    the rule raised it again
    #   still_present=False, unconfirmed_reason=''    the rule ran and did not
    #   still_present=True,  unconfirmed_reason='...' the rule could not look
    #
    # The third is the one this column exists for. Withdrawing on it would let a
    # replaced-and-unparseable file clear a Critical exception and open the
    # sign-off gate; dropping the reason would leave a stale Critical on screen
    # with nothing saying the rule behind it can no longer support it.
    op.add_column(
        "spec_exceptions",
        sa.Column("unconfirmed_reason", sa.Text(), nullable=False, server_default=""),
    )


def downgrade() -> None:
    op.drop_column("spec_exceptions", "unconfirmed_reason")
