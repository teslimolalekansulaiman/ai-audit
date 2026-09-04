"""which of an article's rules a candidate is about

An article is rarely one rule. It commonly states several requirements, each
turning on different facts and each carrying its own exceptions, and the
examination now works them one at a time - so two candidates can share a
citation and be two entirely different questions.

Without this column they arrive on the findings screen as one article listed
twice, with no way to tell which requirement each is about. The article number
identifies the text; this identifies the obligation.

Revision ID: f74c1a8e3b06
Revises: e63b0f7d2a95
Create Date: 2026-09-04 16:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f74c1a8e3b06"
down_revision: str | None = "e63b0f7d2a95"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "regulatory_candidates",
        sa.Column("rule", sa.Text(), nullable=False, server_default=""),
    )


def downgrade() -> None:
    op.drop_column("regulatory_candidates", "rule")
