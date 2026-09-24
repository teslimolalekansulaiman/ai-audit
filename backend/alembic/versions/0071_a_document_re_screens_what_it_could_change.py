"""A new document re-screens what it could change, not every article

The regulatory sweep carries a verdict forward rather than asking again, and
what it carried turned on one digest of the entire file - the documents, their
columns, their row counts, their checksums, and what the business appears to do,
all hashed together. Any upload changed it, so any upload invalidated every
verdict but the ones that impose no obligation at all.

Uploading a document and running a round is the normal workflow, so that was
close to every round: 132 articles screened again, and every testable one
examined and read against the register again, to reach the same answer about the
131 the new document had nothing to do with. Eight minutes of it, inside a
request that had ten.

What a new document can do to a verdict runs one way only. An article that was
testable against this file cannot be made untestable by another document
arriving; an article that nothing held could test is exactly what a new document
flips. So the one digest becomes two, and they are compared differently.

    evidence_premise    who the taxpayer is, and over what period. A change
                        re-asks everything: an article weighed against a
                        construction company is not evidence about a bank.

    evidence_holdings   what the file contains, as a set of per-document
                        digests rather than a hash - because the question is
                        whether the file only grew, and a hash cannot answer it.

The old column is renamed rather than dropped and refilled, so nothing is lost
and no row is silently reinterpreted: an old combined digest sitting in
`evidence_premise` matches no real premise, and `evidence_holdings` is NULL
against rows written before it existed. Both mean the same thing to
`app.ai.sweep.reusable`, which is that a verdict cannot be carried forward on
something nobody recorded. Every case re-screens once after this and then stops
paying for it.

Revision ID: b8d43f1e9c27
Revises: e3a91c5d7b42
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "b8d43f1e9c27"
down_revision: str | None = "e3a91c5d7b42"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column("regulatory_article_coverage", "evidence_fingerprint", new_column_name="evidence_premise")
    op.add_column(
        "regulatory_article_coverage",
        sa.Column("evidence_holdings", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("regulatory_article_coverage", "evidence_holdings")
    op.alter_column("regulatory_article_coverage", "evidence_premise", new_column_name="evidence_fingerprint")
