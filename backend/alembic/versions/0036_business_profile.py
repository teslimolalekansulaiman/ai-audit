"""what the taxpayer appears to do, read off their own register

A registered activity code is what the taxpayer told the authority years ago,
coarse, often one division of several, and silent about what the business
became. It is also the only statement about them the file cannot fake. Both
facts matter, so the profile is read from the sales register and the
registration becomes a cross-check rather than the answer - and the gap between
the two is itself worth an auditor's attention.

Stored rather than recomputed for each question, because it is the premise
every description-derived observation stands on. An auditor who disagrees with
"this business installs air conditioning" should correct it once here, not
reject fourteen observations that each restate it. auditor_activity supersedes
the reading when they do.

Derived from sales, never purchases. The profile exists to test purchases
against, and one built from purchases absorbs whatever is unusual in them - a
block of entertainment invoices becomes "this business does hospitality", and
then nothing in it looks out of place.

Revision ID: e63b0f7d2a95
Revises: d52a9e6c1b84
Create Date: 2026-09-04 14:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "e63b0f7d2a95"
down_revision: str | None = "d52a9e6c1b84"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Two origins a model produces. Kept out of MEASURED_ORIGINS on the Python
    # side: a quotation proves the words exist, but that a description does not
    # fit this business, or that a provision reaches this file, is a judgement
    # and must never reach an auditor labelled as a measurement.
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE signal_origin ADD VALUE IF NOT EXISTS 'DOCUMENT_READING'")
        op.execute("ALTER TYPE signal_origin ADD VALUE IF NOT EXISTS 'REGULATORY_CONDITION'")

    op.create_table(
        "business_profiles",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "case_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("audit_cases.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("read", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("activity", sa.Text(), nullable=False, server_default=""),
        sa.Column("sells", postgresql.ARRAY(sa.Text()), nullable=False, server_default="{}"),
        sa.Column("customers", postgresql.ARRAY(sa.Text()), nullable=False, server_default="{}"),
        sa.Column("support", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("lines_read", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("basis", sa.Text(), nullable=False, server_default=""),
        sa.Column("unquoted", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("registered_activities", postgresql.ARRAY(sa.Text()), nullable=False, server_default="{}"),
        sa.Column("consistent", sa.Boolean(), nullable=True),
        sa.Column("divergence", sa.Text(), nullable=False, server_default=""),
        sa.Column("unregistered_activity", sa.Text(), nullable=False, server_default=""),
        sa.Column("divergence_reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("auditor_activity", sa.Text(), nullable=False, server_default=""),
        sa.Column("confirmed_by", sa.String(120), nullable=False, server_default=""),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("model_role", sa.String(64), nullable=False, server_default=""),
        sa.Column("adapter", sa.String(64), nullable=False, server_default=""),
        sa.Column("model", sa.String(128), nullable=False, server_default=""),
        sa.Column("prompt_version", sa.String(32), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("case_id", name="uq_business_profile_case"),
    )
    op.create_index("ix_business_profiles_case_id", "business_profiles", ["case_id"])


def downgrade() -> None:
    op.drop_index("ix_business_profiles_case_id", table_name="business_profiles")
    op.drop_table("business_profiles")
    # signal_origin keeps both values: Postgres cannot remove one from an enum,
    # and recreating the type would rewrite every hypothesis row to drop values
    # no row can be using if this migration is reversible.
