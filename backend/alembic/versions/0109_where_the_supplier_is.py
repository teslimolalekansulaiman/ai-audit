"""Where the supplier is

A register exported from a system that records its suppliers' countries
carries one column for it, and it was read past: the column landed among those
nothing reads. Whether a purchase crossed the border is read from that column
beside the currency and the VAT charged, so it is carried to the row.

Revision ID: 5d1e7a90c3b2
Revises: 8c2f61d4a9e7
"""

import sqlalchemy as sa

from alembic import op

revision = "5d1e7a90c3b2"
down_revision = "8c2f61d4a9e7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("register_rows", sa.Column("counterparty_country", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("register_rows", "counterparty_country")
