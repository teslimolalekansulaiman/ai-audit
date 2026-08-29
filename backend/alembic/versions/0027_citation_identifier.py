"""a stored citation carries the corpus identifier it was retrieved by

Revision ID: f1d20a83c657
Revises: e4a7c92f10b3
Create Date: 2026-08-29 09:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f1d20a83c657"
down_revision: str | None = "e4a7c92f10b3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # A reference in words - "VAT Implementing Regulations - Article 53(5)" -
    # is what an auditor reads, and it is not what a machine can resolve: the
    # title can be retyped and the article renumbered by an amendment. The
    # corpus mints a stable identifier at ingestion, and storing it here is what
    # lets a citation recorded today be resolved back to the exact passage
    # after the corpus has been re-ingested.
    op.add_column(
        "regulatory_citations",
        sa.Column("citation_id", sa.String(200), nullable=False, server_default=""),
    )


def downgrade() -> None:
    op.drop_column("regulatory_citations", "citation_id")
