"""a finalized outcome records the blockers that were cleared to reach it

Revision ID: d7b3f0a2c914
Revises: c5e1a9d73b62
Create Date: 2026-08-28 17:30:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "d7b3f0a2c914"
down_revision: str | None = "c5e1a9d73b62"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # A finalized outcome carrying no blockers is either a return that was clean
    # or a return whose Critical exceptions somebody accepted one by one. Those
    # are not the same audit, and only one of them needs defending later.
    #
    # The acceptances are already attributable - each carries the auditor and a
    # mandatory reason - but they live in the exception log, and a report built
    # from this outcome should not have to go and reassemble them. Written in
    # the same transaction as the finalize, so the record of what was overridden
    # cannot drift from the outcome it justifies.
    op.add_column(
        "investigation_outcomes",
        sa.Column(
            "overrides",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default="[]",
        ),
    )


def downgrade() -> None:
    op.drop_column("investigation_outcomes", "overrides")
