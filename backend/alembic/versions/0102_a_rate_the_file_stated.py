"""A rate the file stated.

A register exported from a system holding a foreign currency carries, beside
each riyal figure, the currency it was invoiced in, the rate it was converted
at, and the figures before conversion. All of it was read past: the columns
landed among those nothing reads, and a line converted at a rate other than
the one it should have been - or not converted at the rate it states at all -
was a riyal figure like any other.

Revision ID: 0c393f6bf609
Revises: 7d5634b5b975
"""

import sqlalchemy as sa

from alembic import op

revision = "0c393f6bf609"
down_revision = "7d5634b5b975"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("register_rows", sa.Column("invoice_currency", sa.Text(), nullable=True))
    op.add_column("register_rows", sa.Column("exchange_rate", sa.Numeric(20, 6), nullable=True))
    op.add_column("register_rows", sa.Column("foreign_net_amount", sa.Numeric(18, 2), nullable=True))
    op.add_column("register_rows", sa.Column("foreign_vat", sa.Numeric(18, 2), nullable=True))


def downgrade() -> None:
    op.drop_column("register_rows", "foreign_vat")
    op.drop_column("register_rows", "foreign_net_amount")
    op.drop_column("register_rows", "exchange_rate")
    op.drop_column("register_rows", "invoice_currency")
