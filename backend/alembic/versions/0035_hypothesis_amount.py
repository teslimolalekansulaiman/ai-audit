"""what a question puts at stake, so the open ones can be ordered by it

A hypothesis was carrying its priority band but nothing to compute it from. The
band that matters most - a tested explanation with real VAT behind it, which is
a decision waiting to be made - cannot be told from one with nothing behind it
unless the figure is on the row.

Nullable and never defaulted to zero. A question whose exposure cannot be
worked out is not a question worth nothing, and a zero here would sort it to
the bottom of exactly the list an auditor uses to decide what to look at first.

Revision ID: d52a9e6c1b84
Revises: c41f8a2b90d7
Create Date: 2026-09-04 11:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d52a9e6c1b84"
down_revision: str | None = "c41f8a2b90d7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("hypotheses", sa.Column("amount_at_stake", sa.Numeric(18, 2), nullable=True))


def downgrade() -> None:
    op.drop_column("hypotheses", "amount_at_stake")
