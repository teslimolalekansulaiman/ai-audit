"""a citation carries what is needed to go and check it, and may be unassessed

Revision ID: c93b6f21ae47
Revises: a71c3e5b8d04
Create Date: 2026-08-28 23:40:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c93b6f21ae47"
down_revision: str | None = "a71c3e5b8d04"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # §12 wants corpus, version, language, source, article and paragraph on
    # every citation. Four of the six were stored. The law is amended, the
    # Arabic and English texts are both authoritative, and an article without
    # its paragraph sends the reader to several pages - so a citation missing
    # these is one an auditor cannot actually go and verify.
    op.add_column(
        "regulatory_citations",
        sa.Column("corpus_version", sa.String(80), nullable=False, server_default=""),
    )
    op.add_column(
        "regulatory_citations",
        sa.Column("language", sa.String(16), nullable=False, server_default=""),
    )
    op.add_column(
        "regulatory_citations",
        sa.Column("paragraph", sa.String(80), nullable=False, server_default=""),
    )

    # NOT_ASSESSED is the state the platform is in whenever no corpus is bound,
    # and it had no word. Reporting that as INSUFFICIENT_EVIDENCE would say the
    # law had been consulted and had not settled the question, when nothing was
    # consulted at all. NOT_APPLICABLE completes the specification's list.
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE applicability ADD VALUE IF NOT EXISTS 'NOT_ASSESSED'")
        op.execute("ALTER TYPE applicability ADD VALUE IF NOT EXISTS 'NOT_APPLICABLE'")


def downgrade() -> None:
    for column in ("paragraph", "language", "corpus_version"):
        op.drop_column("regulatory_citations", column)
    # The enum values stay: Postgres cannot drop one, and a citation already
    # recorded as unassessed would have nowhere to go.
