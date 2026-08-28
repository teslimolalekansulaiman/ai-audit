"""a request item records what came back, what it is, and what it does not reach

Revision ID: a71c3e5b8d04
Revises: f4c8e1d09a35
Create Date: 2026-08-28 19:05:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a71c3e5b8d04"
down_revision: str | None = "f4c8e1d09a35"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # An item carried one status derived from arrival alone, so a bank
    # statement sent against a request for purchase invoices closed it. Three
    # states, because three different things settle them: what arrived is
    # counted, what it is comes from the file, and whether it answers the
    # question stays a person's.
    op.add_column(
        "request_items",
        sa.Column("response_state", sa.String(32), nullable=False, server_default="NOT_RECEIVED"),
    )
    op.add_column(
        "request_items",
        sa.Column("validation_state", sa.String(32), nullable=False, server_default="PENDING"),
    )
    # What makes PARTIAL actionable rather than a label: the references the
    # request named that nothing received reaches.
    op.add_column(
        "request_items",
        sa.Column(
            "missing_components",
            sa.ARRAY(sa.Text()),
            nullable=False,
            server_default="{}",
        ),
    )
    op.add_column(
        "request_items",
        sa.Column("match_reason", sa.Text(), nullable=False, server_default=""),
    )
    op.add_column(
        "request_items",
        sa.Column("matched_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "request_items",
        sa.Column(
            "requires_auditor_review", sa.Boolean(), nullable=False, server_default="false"
        ),
    )

    # A document that arrives against no request item is still evidence. Filing
    # it with the opening pack loses the one thing that makes it interesting -
    # that the taxpayer sent it in answer to something.
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE document_pack ADD VALUE IF NOT EXISTS 'UNSOLICITED'")


def downgrade() -> None:
    for column in (
        "requires_auditor_review",
        "matched_at",
        "match_reason",
        "missing_components",
        "validation_state",
        "response_state",
    ):
        op.drop_column("request_items", column)
    # The enum value is left in place: Postgres cannot drop one, and a document
    # already filed as UNSOLICITED would have nowhere to go.
