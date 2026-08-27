"""pack sheets: nothing is analysed until the auditor says what it is

Revision ID: 9c1e4a76bd30
Revises: c93a71f4e2b8
Create Date: 2026-08-27 09:10:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "9c1e4a76bd30"
down_revision: str | None = "c93a71f4e2b8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "pack_sheets",
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "pack_sheets",
        sa.Column("confirmed_by", sa.String(length=120), server_default="", nullable=False),
    )
    # What the structural check said when the kind was confirmed. Held rather
    # than recomputed so the record shows what the auditor was told at the time.
    op.add_column(
        "pack_sheets",
        sa.Column(
            "consistency", postgresql.JSONB(astext_type=sa.Text()), server_default="{}", nullable=False
        ),
    )
    op.add_column(
        "pack_sheets",
        sa.Column("override_reason", sa.Text(), server_default="", nullable=False),
    )

    # Existing sheets that already carry a kind were assigned under the previous
    # behaviour, where a detection was acted on directly. Confirming them here
    # keeps their datasets intact; the alternative is silently emptying every
    # case in the system on deploy.
    op.execute(
        """
        UPDATE pack_sheets
           SET confirmed_at = created_at,
               confirmed_by = CASE
                   WHEN assigned_by = 'AUDITOR_CONFIRMED' THEN 'Auditor'
                   ELSE 'Migrated: assigned before confirmation was required'
               END
         WHERE document_kind IS NOT NULL
        """
    )
    op.create_index(
        "ix_pack_sheets_awaiting", "pack_sheets", ["case_id"], postgresql_where=sa.text("confirmed_at IS NULL")
    )


def downgrade() -> None:
    op.drop_index("ix_pack_sheets_awaiting", table_name="pack_sheets")
    for column in ("override_reason", "consistency", "confirmed_by", "confirmed_at"):
        op.drop_column("pack_sheets", column)
