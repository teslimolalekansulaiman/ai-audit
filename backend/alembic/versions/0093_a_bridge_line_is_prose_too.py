"""A bridge line is prose too, like the sources beside it

Revision ID: c8d2f91a4e67
Revises: a7c4e8b1d35f
"""

import sqlalchemy as sa
from alembic import op

revision = "c8d2f91a4e67"
down_revision = "a7c4e8b1d35f"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column("reconciliation_items", "label", type_=sa.Text(), existing_nullable=False)
    op.alter_column("reconciliation_items", "source", type_=sa.Text(), existing_nullable=False)


def downgrade() -> None:
    op.alter_column("reconciliation_items", "label", type_=sa.String(255), existing_nullable=False)
    op.alter_column("reconciliation_items", "source", type_=sa.String(160), existing_nullable=False)
