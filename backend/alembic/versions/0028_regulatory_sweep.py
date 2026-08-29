"""the corpus as an origin of findings: sweeps, article coverage and candidates

Revision ID: b8c34e57d902
Revises: f1d20a83c657
Create Date: 2026-08-29 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "b8c34e57d902"
down_revision: str | None = "f1d20a83c657"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Until now the corpus could only decorate a finding a rule had already
    # made: a rule fired, its tags retrieved an article, the article was
    # attached. That direction can never surface what no rule was written to
    # look for - and most of what the regulations restrict is the *nature* of a
    # transaction, which no arithmetic reaches.
    #
    # These three tables hold the other direction. A sweep reads each article,
    # asks what it demands of this file, and where the answer is "look at what
    # these lines actually are", goes and looks. Coverage is written for every
    # article including the silent ones, because an article never screened and
    # an article screened and found to impose nothing look identical on an empty
    # findings screen, and only one of them means it was considered.
    op.create_table(
        "regulatory_sweeps",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "case_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("audit_cases.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "round_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("investigation_rounds.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("round_number", sa.Integer(), nullable=False, server_default="0"),
        # The resolver's own output, uncertainties included. A sweep whose
        # period could not be tied to a version says so here rather than
        # presenting its coverage as settled.
        sa.Column(
            "version_resolution", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")
        ),
        sa.Column("articles_in_scope", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("articles_screened", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("notes", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column(
            "prompt_versions", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_regulatory_sweeps_case_id", "regulatory_sweeps", ["case_id"])
    op.create_index("ix_regulatory_sweeps_round_id", "regulatory_sweeps", ["round_id"])

    op.create_table(
        "regulatory_article_coverage",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "sweep_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("regulatory_sweeps.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "case_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("audit_cases.id", ondelete="CASCADE"),
            nullable=False,
        ),
        # Minted at ingestion from the document's own structure, never composed
        # here: it is what lets this row be resolved back to the passage.
        sa.Column("citation_id", sa.String(200), nullable=False),
        sa.Column("document_code", sa.String(32), nullable=False, server_default=""),
        sa.Column("article_number", sa.Integer(), nullable=True),
        sa.Column("article_title", sa.Text(), nullable=False, server_default=""),
        sa.Column("verdict", sa.String(16), nullable=False, server_default="NOT_SCREENED"),
        sa.Column("obligation", sa.Text(), nullable=False, server_default=""),
        sa.Column("reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("method", sa.String(16), nullable=True),
        sa.Column("lines_examined", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("lines_unclear", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("produced_candidate", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("text_truncated", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.UniqueConstraint("sweep_id", "citation_id", name="uq_article_coverage"),
    )
    op.create_index("ix_regulatory_article_coverage_sweep_id", "regulatory_article_coverage", ["sweep_id"])
    op.create_index("ix_regulatory_article_coverage_case_id", "regulatory_article_coverage", ["case_id"])
    op.create_index(
        "ix_regulatory_article_coverage_citation_id", "regulatory_article_coverage", ["citation_id"]
    )
    # The auditor's question - "did you look at Article 50 on this case?" - is
    # one predicate, not a scan.
    op.create_index(
        "ix_article_coverage_lookup", "regulatory_article_coverage", ["case_id", "article_number"]
    )

    op.create_table(
        "regulatory_candidates",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "sweep_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("regulatory_sweeps.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "case_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("audit_cases.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("citation_id", sa.String(200), nullable=False),
        sa.Column("document_code", sa.String(32), nullable=False, server_default=""),
        sa.Column("article_number", sa.Integer(), nullable=True),
        sa.Column("article_title", sa.Text(), nullable=False, server_default=""),
        sa.Column("obligation", sa.Text(), nullable=False, server_default=""),
        sa.Column("criteria", sa.Text(), nullable=False, server_default=""),
        sa.Column("dataset", sa.String(32), nullable=False, server_default=""),
        # The article's own exceptions travel with the candidate. An article
        # applied without them produces findings that are wrong, and an auditor
        # cannot weigh what they were not shown.
        sa.Column(
            "disqualifying_facts",
            postgresql.ARRAY(sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::text[]"),
        ),
        sa.Column("what_would_settle_it", sa.Text(), nullable=False, server_default=""),
        sa.Column(
            "engaged_rows", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")
        ),
        sa.Column(
            "excluded_rows", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")
        ),
        sa.Column(
            "unclear_rows", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")
        ),
        sa.Column("lines_examined", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("population", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("amount", sa.Numeric(18, 2), nullable=False, server_default="0"),
        # VAT *recorded on* the engaged lines, not an assessment: one line may
        # aggregate two supplies, and whether the deduction falls away turns on
        # evidence the register does not hold.
        sa.Column("vat_at_risk", sa.Numeric(18, 2), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_regulatory_candidates_sweep_id", "regulatory_candidates", ["sweep_id"])
    op.create_index("ix_regulatory_candidates_case_id", "regulatory_candidates", ["case_id"])
    op.create_index("ix_regulatory_candidates_citation_id", "regulatory_candidates", ["citation_id"])


def downgrade() -> None:
    op.drop_table("regulatory_candidates")
    op.drop_table("regulatory_article_coverage")
    op.drop_table("regulatory_sweeps")
