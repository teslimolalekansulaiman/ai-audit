"""Where a difference sits, on the comparisons with rows on both sides

Revision ID: a7c4e8b1d35f
Revises: e3f7a21c9b64
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "a7c4e8b1d35f"
down_revision = "e3f7a21c9b64"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "reconciliations",
        sa.Column(
            "located",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default="{}",
        ),
    )


def downgrade() -> None:
    op.drop_column("reconciliations", "located")
