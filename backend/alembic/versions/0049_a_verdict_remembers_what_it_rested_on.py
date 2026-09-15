"""The regulatory pass remembers what it saw, and what it measured.

Two things the sweep could not previously carry.

A screening verdict now records a digest of exactly what the screener was shown
when it reached that verdict. A later round that would show it the same thing
carries the answer forward instead of paying to be told the same again - and
says it carried it forward, because "we decided this again today" and "we
decided this in round one and nothing has changed" are different claims.

And a candidate can now carry a measurement. A provision that turns on a
quantity used to be identified, planned, and then dropped by one line; it now
reaches the probe engine, and what came back has somewhere to live.

Revision ID: b6e02d5a91c4
Revises: a4f7c2e81b63
"""

import sqlalchemy as sa
from alembic import op

revision = "b6e02d5a91c4"
down_revision = "a4f7c2e81b63"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "regulatory_article_coverage",
        sa.Column("evidence_fingerprint", sa.String(64), nullable=False, server_default=""),
    )
    op.add_column(
        "regulatory_article_coverage",
        sa.Column("carried_forward", sa.Boolean(), nullable=False, server_default="false"),
    )
    # Rows written before this migration were screened against evidence nobody
    # recorded, so they carry no fingerprint and will be re-screened once. That
    # is the right answer: a verdict cannot be reused when what it rested on is
    # unknown.
    op.create_index(
        "ix_article_coverage_reuse",
        "regulatory_article_coverage",
        ["case_id", "citation_id"],
    )

    op.add_column(
        "regulatory_candidates",
        sa.Column("measurement", sa.Text(), nullable=False, server_default=""),
    )
    op.add_column(
        "regulatory_candidates",
        sa.Column("measured", sa.Numeric(18, 2), nullable=True),
    )
    op.add_column(
        "regulatory_candidates",
        sa.Column("probe_key", sa.String(64), nullable=False, server_default=""),
    )


def downgrade() -> None:
    op.drop_column("regulatory_candidates", "probe_key")
    op.drop_column("regulatory_candidates", "measured")
    op.drop_column("regulatory_candidates", "measurement")
    op.drop_index("ix_article_coverage_reuse", table_name="regulatory_article_coverage")
    op.drop_column("regulatory_article_coverage", "carried_forward")
    op.drop_column("regulatory_article_coverage", "evidence_fingerprint")
