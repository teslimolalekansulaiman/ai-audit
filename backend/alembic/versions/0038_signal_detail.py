"""what the signal carried, kept on the question it raised

A signal arrives with named figures and facts - a rule's population and amount,
a description sweep's quoted words and the rows they were read on, and, for a
provision the corpus sweep found reaching this file, the article, its criteria
and the exceptions the provision itself states.

All of it was being dropped when the hypothesis was created. The exceptions are
the part that matters most: a provision applied without the conditions it states
produces findings that are wrong, and the challenger arguing against a
hypothesis is exactly who needs to see them. Left on the screen that produced
them, they reach nobody who is deciding.

An open map rather than columns, because what a rule records is not what a
provision records and neither is what a reading records.

Revision ID: a815d3f0c672
Revises: f74c1a8e3b06
Create Date: 2026-09-04 17:30:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "a815d3f0c672"
down_revision: str | None = "f74c1a8e3b06"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "hypotheses",
        sa.Column("signal_detail", postgresql.JSONB(), nullable=False, server_default="{}"),
    )


def downgrade() -> None:
    op.drop_column("hypotheses", "signal_detail")
