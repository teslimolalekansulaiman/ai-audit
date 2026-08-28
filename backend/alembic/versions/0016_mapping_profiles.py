"""column mappings, remembered per layout

Revision ID: c58f1e2a9d47
Revises: b73e9d04f815
Create Date: 2026-08-28 09:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "c58f1e2a9d47"
down_revision: str | None = "b73e9d04f815"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Keyed on a hash of the header row rather than on the taxpayer: the same
    # accounting system exports the same layout for every client that uses it,
    # so a confirmation made once resolves the next firm's file too. A layout
    # that changes misses the hash and comes back for confirmation, which is
    # exactly when a column has moved under you.
    op.create_table(
        "mapping_profiles",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("fingerprint", sa.String(length=32), nullable=False),
        sa.Column(
            "document_kind", postgresql.ENUM(name="document_kind", create_type=False), nullable=False
        ),
        # field name -> column index, as the auditor settled it.
        sa.Column("bindings", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        # The header row itself, so a person can see what layout this is for.
        sa.Column("headers", postgresql.ARRAY(sa.Text()), server_default="{}", nullable=False),
        # Free text: "Client X quarterly export", so the list is readable.
        sa.Column("label", sa.String(length=200), server_default="", nullable=False),
        sa.Column("confirmed_by", sa.String(length=120), server_default="", nullable=False),
        sa.Column("times_used", sa.Integer(), server_default="0", nullable=False),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("fingerprint", "document_kind", name="uq_mapping_profile"),
    )
    op.create_index(op.f("ix_mapping_profiles_fingerprint"), "mapping_profiles", ["fingerprint"])

    # What the mapper decided for one sheet, kept so a validation result can be
    # read back against the binding it was computed on. Without this a column
    # confirmed differently later would silently change what an old round meant.
    op.add_column(
        "pack_sheets",
        sa.Column("mapping", postgresql.JSONB(astext_type=sa.Text()), server_default="{}", nullable=False),
    )
    op.add_column(
        "pack_sheets",
        sa.Column("mapping_fingerprint", sa.String(length=32), server_default="", nullable=False),
    )


def downgrade() -> None:
    op.drop_column("pack_sheets", "mapping_fingerprint")
    op.drop_column("pack_sheets", "mapping")
    op.drop_index(op.f("ix_mapping_profiles_fingerprint"), table_name="mapping_profiles")
    op.drop_table("mapping_profiles")
