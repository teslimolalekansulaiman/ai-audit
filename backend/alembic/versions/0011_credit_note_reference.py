"""the invoice a credit note adjusts

A credit note was recognisable only by a negative amount. Both conventions for
writing one are in use, so a note recorded positively was read as a supply and
added to the tax due instead of reducing it. What identifies one is that it
references an earlier invoice, and nothing else on a register does.

Revision ID: c93a71f4e2b8
Revises: b62f8c05d719
Create Date: 2026-08-27 16:20:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c93a71f4e2b8"
down_revision: str | None = "b62f8c05d719"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "register_rows",
        sa.Column("original_invoice_number", sa.String(length=120), nullable=True),
    )
    # Indexed because the check for a note adjusting an invoice that is not in
    # the population joins the register against itself on this.
    op.create_index(
        "ix_register_rows_original_invoice_number",
        "register_rows",
        ["original_invoice_number"],
    )


def downgrade() -> None:
    op.drop_index("ix_register_rows_original_invoice_number", table_name="register_rows")
    op.drop_column("register_rows", "original_invoice_number")
