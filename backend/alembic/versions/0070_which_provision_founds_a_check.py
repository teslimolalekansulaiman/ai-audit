"""Which provision founds a check, established once rather than retrieved again

A flag's regulatory basis was the top two hits of a vector search over its topic
words, recomputed every round. Nothing judged them, so a passage that merely
shared vocabulary with the check was cited as well as the article that governs
it - and two runs over identical evidence could cite differently.

The answer now comes from the same corpus through the same retrieval pipeline,
with the step that was missing: something reads the retrieved provision against
the check and says whether it founds it. What that produces is stored here.

Keyed on the check and the corpus versions the answer was reached against,
because which article founds a check is a fact about the check and not about the
case. Two periods resolving to the same versions share a row; one that resolves
differently gets its own, since the law may have changed between them.

A row is written whichever way it went. "No provision founds this" is an answer
an auditor needs, and a table holding only the successes would make it
indistinguishable from nobody having looked.

Revision ID: e3a91c5d7b42
Revises: c1b74f2e8a05
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "e3a91c5d7b42"
down_revision: str | None = "c1b74f2e8a05"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "check_bases",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("surface", sa.String(length=32), nullable=False),
        sa.Column("version_key", sa.String(length=64), nullable=False),
        sa.Column("verdict", sa.String(length=24), nullable=False),
        sa.Column("detail", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("model", sa.String(length=120), nullable=False, server_default=""),
        sa.Column("prompt_version", sa.String(length=32), nullable=False, server_default=""),
        sa.Column("established_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("overridden_articles", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("overridden_reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("overridden_by", sa.String(length=120), nullable=False, server_default=""),
        sa.Column("overridden_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("code", "version_key", name="uq_check_basis"),
    )
    op.create_index("ix_check_bases_code", "check_bases", ["code"])
    op.create_index("ix_check_bases_version_key", "check_bases", ["version_key"])

    # Every citation on a flag was produced by the path this replaces: a
    # similarity search whose results nobody read against the finding. They are
    # removed rather than migrated, because there is nothing to migrate them
    # into - an article nobody chose does not become a reviewed one by being
    # copied into a new table, and leaving them would leave the wrong articles
    # on screen under a shape that now promises they were judged.
    op.execute("DELETE FROM regulatory_citations")


def downgrade() -> None:
    op.drop_table("check_bases")
