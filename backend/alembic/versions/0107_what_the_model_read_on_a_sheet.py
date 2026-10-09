"""What the model read on a sheet, and whether it counted

A sheet whose headings could not settle what it is, or which column is which,
is read by a model, and the reading is checked before it binds anything. Both
the reading and the outcome of the checks are kept on the sheet: what it was
read as and the cells quoted for it, the columns placed and how each was
checked, and the answers refused with the check that refused them. Kept rather
than recomputed, so the record shows what the auditor was shown, and so a
sheet is not read twice for the same layout.

Revision ID: 3e9b5c71d0a4
Revises: 7d41c2e9b850
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "3e9b5c71d0a4"
down_revision = "7d41c2e9b850"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "pack_sheets",
        sa.Column(
            "reading",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default="{}",
        ),
    )


def downgrade() -> None:
    op.drop_column("pack_sheets", "reading")
