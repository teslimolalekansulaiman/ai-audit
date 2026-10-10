"""The check a finding came from

A finding confirmed from a validation check recorded the check's code as its
"related document or transaction", because there was nowhere else to put it -
so the findings screen and the report named the platform's own registry key
where a finding is meant to name what it rests on, which is the article of the
law. The code now has a column of its own: kept, because which check raised a
finding is part of how it can be traced, and kept off everything a finding is
read from.

Revision ID: 4f8a1c2e9b37
Revises: 9e4b2c7d1a60
"""

import sqlalchemy as sa

from alembic import op

revision = "4f8a1c2e9b37"
down_revision = "9e4b2c7d1a60"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "findings",
        sa.Column("source_check", sa.String(length=64), nullable=False, server_default=""),
    )


def downgrade() -> None:
    op.drop_column("findings", "source_check")
