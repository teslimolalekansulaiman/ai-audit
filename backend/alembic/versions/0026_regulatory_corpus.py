"""the regulatory corpus: documents, versions, provisions, chunks, vectors

Revision ID: e4a7c92f10b3
Revises: c93b6f21ae47
Create Date: 2026-08-29 08:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "e4a7c92f10b3"
down_revision: str | None = "c93b6f21ae47"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Vector similarity and metadata filtering have to happen in one query
    # against one index, or retrieval degrades to "nearest vector, hope it is
    # in the right period". pgvector puts both in the database that already
    # holds the case.
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    # Trigram similarity, for matching a question against an article's title.
    # Arabic forms its plurals by changing the word rather than suffixing it -
    # فاتورة becomes فواتير - so exact token matching misses the article headed
    # "Tax Invoices" for a question about "the tax invoice", and no amount of
    # stemming recovers it.
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")

    op.create_table(
        "regulatory_documents",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("code", sa.String(32), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("short_title", sa.String(160), nullable=False, server_default=""),
        sa.Column("document_type", sa.String(32), nullable=False),
        sa.Column("authority", sa.String(160), nullable=False, server_default=""),
        sa.Column("jurisdiction", sa.String(64), nullable=False, server_default=""),
        sa.Column("authority_rank", sa.Integer(), nullable=False, server_default="50"),
        sa.Column("source_url", sa.Text(), nullable=False, server_default=""),
        sa.Column("notes", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("code", name="uq_regulatory_document_code"),
    )
    op.create_index("ix_regulatory_documents_code", "regulatory_documents", ["code"])
    op.create_index("ix_regulatory_documents_document_type", "regulatory_documents", ["document_type"])

    op.create_table(
        "regulatory_document_versions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("document_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("regulatory_documents.id", ondelete="CASCADE"), nullable=False),
        sa.Column("version", sa.String(64), nullable=False),
        sa.Column("language", sa.String(8), nullable=False),
        sa.Column("authoritative_language", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("status", sa.String(16), nullable=False, server_default="ACTIVE"),
        sa.Column("publication_date", sa.Date(), nullable=True),
        sa.Column("effective_from", sa.Date(), nullable=True),
        sa.Column("effective_to", sa.Date(), nullable=True),
        sa.Column("supersedes_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("regulatory_document_versions.id", ondelete="SET NULL"), nullable=True),
        sa.Column("superseded_by_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("regulatory_document_versions.id", ondelete="SET NULL"), nullable=True),
        sa.Column("source_filename", sa.String(255), nullable=False),
        sa.Column("content_type", sa.String(128), nullable=False, server_default=""),
        sa.Column("size_bytes", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("data", sa.LargeBinary(), nullable=True),
        sa.Column("page_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("ingested_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("report", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.UniqueConstraint("document_id", "version", "language", name="uq_regulatory_version"),
        # The same file twice is a mistake, not a second version: two copies of
        # one regulation double every retrieval it appears in.
        sa.UniqueConstraint("document_id", "sha256", name="uq_regulatory_version_checksum"),
    )
    op.create_index("ix_regulatory_document_versions_document_id", "regulatory_document_versions", ["document_id"])
    op.create_index("ix_regulatory_document_versions_language", "regulatory_document_versions", ["language"])
    op.create_index("ix_regulatory_document_versions_status", "regulatory_document_versions", ["status"])
    op.create_index("ix_regulatory_document_versions_sha256", "regulatory_document_versions", ["sha256"])
    op.create_index("ix_regulatory_version_effective", "regulatory_document_versions", ["effective_from", "effective_to"])

    op.create_table(
        "regulatory_provisions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("version_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("regulatory_document_versions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("parent_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("regulatory_provisions.id", ondelete="CASCADE"), nullable=True),
        sa.Column("level", sa.String(16), nullable=False),
        sa.Column("number", sa.Integer(), nullable=True),
        sa.Column("number_label", sa.String(120), nullable=False, server_default=""),
        sa.Column("title", sa.Text(), nullable=False, server_default=""),
        sa.Column("depth", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("article_number", sa.Integer(), nullable=True),
        sa.Column("canonical_provision_id", sa.String(160), nullable=False, server_default=""),
        sa.Column("page_start", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("page_end", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("text", sa.Text(), nullable=False, server_default=""),
        sa.Column("in_annex", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.create_index("ix_regulatory_provisions_version_id", "regulatory_provisions", ["version_id"])
    op.create_index("ix_regulatory_provisions_parent_id", "regulatory_provisions", ["parent_id"])
    op.create_index("ix_regulatory_provisions_level", "regulatory_provisions", ["level"])
    op.create_index("ix_regulatory_provisions_in_annex", "regulatory_provisions", ["in_annex"])
    op.create_index("ix_provision_article", "regulatory_provisions", ["version_id", "article_number"])
    op.create_index("ix_provision_canonical", "regulatory_provisions", ["canonical_provision_id"])

    op.create_table(
        "regulatory_chunks",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("version_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("regulatory_document_versions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("provision_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("regulatory_provisions.id", ondelete="SET NULL"), nullable=True),
        sa.Column("chunk_key", sa.String(200), nullable=False),
        sa.Column("citation_id", sa.String(200), nullable=False),
        sa.Column("canonical_provision_id", sa.String(160), nullable=False),
        sa.Column("chunk_type", sa.String(24), nullable=False, server_default="ARTICLE"),
        sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("chapter_number", sa.Integer(), nullable=True),
        sa.Column("chapter_title", sa.Text(), nullable=False, server_default=""),
        sa.Column("section_number", sa.Integer(), nullable=True),
        sa.Column("section_title", sa.Text(), nullable=False, server_default=""),
        sa.Column("article_number", sa.Integer(), nullable=True),
        sa.Column("article_label", sa.String(120), nullable=False, server_default=""),
        sa.Column("article_title", sa.Text(), nullable=False, server_default=""),
        sa.Column("paragraph_number", sa.String(24), nullable=False, server_default=""),
        sa.Column("subparagraph_number", sa.String(24), nullable=False, server_default=""),
        sa.Column("page_start", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("page_end", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("search_text", sa.Text(), nullable=False, server_default=""),
        sa.Column("search_heading", sa.Text(), nullable=False, server_default=""),
        sa.Column("search_title", sa.Text(), nullable=False, server_default=""),
        sa.Column("indexed", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("in_annex", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("parent_chunk_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("regulatory_chunks.id", ondelete="SET NULL"), nullable=True),
        sa.Column("previous_chunk_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("regulatory_chunks.id", ondelete="SET NULL"), nullable=True),
        sa.Column("next_chunk_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("regulatory_chunks.id", ondelete="SET NULL"), nullable=True),
        sa.UniqueConstraint("version_id", "chunk_key", name="uq_regulatory_chunk_key"),
        # A citation that resolves to two passages is not a citation.
        sa.UniqueConstraint("citation_id", name="uq_regulatory_chunk_citation"),
    )
    # Generated by the database rather than written by the application, so the
    # lexical index cannot drift from the text it indexes. The 'simple'
    # configuration is deliberate: Postgres ships no Arabic stemmer, and an
    # English one applied to Arabic would mangle it. The folding that makes
    # Arabic searchable happens in app.rag.text before the text gets here.
    #
    # The heading is indexed at weight A and the body at D. An article's title
    # is the drafter's own summary of what it governs, and without the weight a
    # question about tax invoices reaches the article that mentions an invoice
    # most often rather than the one headed "Tax Invoices".
    op.execute(
        "ALTER TABLE regulatory_chunks ADD COLUMN search_vector tsvector "
        "GENERATED ALWAYS AS ("
        "  setweight(to_tsvector('simple', coalesce(search_heading, '')), 'A') || "
        "  setweight(to_tsvector('simple', coalesce(search_text, '')), 'D')"
        ") STORED"
    )
    op.create_index("ix_regulatory_chunks_version_id", "regulatory_chunks", ["version_id"])
    op.create_index("ix_regulatory_chunks_citation_id", "regulatory_chunks", ["citation_id"])
    op.create_index("ix_regulatory_chunks_canonical", "regulatory_chunks", ["canonical_provision_id"])
    op.create_index("ix_regulatory_chunks_article_number", "regulatory_chunks", ["article_number"])
    op.create_index("ix_chunk_article", "regulatory_chunks", ["version_id", "article_number"])
    op.create_index("ix_chunk_indexed", "regulatory_chunks", ["indexed", "in_annex"])
    op.create_index("ix_regulatory_chunks_search", "regulatory_chunks", ["search_vector"], postgresql_using="gin")
    op.execute(
        "CREATE INDEX ix_regulatory_chunks_title_trgm ON regulatory_chunks "
        "USING gin (search_title gin_trgm_ops)"
    )

    op.create_table(
        "regulatory_embeddings",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("chunk_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("regulatory_chunks.id", ondelete="CASCADE"), nullable=False),
        sa.Column("model", sa.String(128), nullable=False),
        sa.Column("dimensions", sa.Integer(), nullable=False),
        # No declared dimension: the column accepts whatever the configured
        # model produces, and two models can be indexed side by side to be
        # compared. An approximate index needs a fixed dimension and is worth
        # adding once a model has been settled on; at corpus scale the exact
        # scan is fast.
        sa.Column("embedding", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("chunk_id", "model", name="uq_regulatory_embedding_model"),
    )
    op.execute("ALTER TABLE regulatory_embeddings ALTER COLUMN embedding TYPE vector USING embedding::vector")
    op.create_index("ix_regulatory_embeddings_chunk_id", "regulatory_embeddings", ["chunk_id"])
    op.create_index("ix_embedding_model", "regulatory_embeddings", ["model"])

    op.create_table(
        "regulatory_cross_references",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("version_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("regulatory_document_versions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("chunk_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("regulatory_chunks.id", ondelete="CASCADE"), nullable=False),
        sa.Column("target_level", sa.String(16), nullable=False),
        sa.Column("target_number", sa.Integer(), nullable=False),
        sa.Column("target_document", sa.String(160), nullable=False, server_default=""),
        sa.Column("snippet", sa.Text(), nullable=False, server_default=""),
    )
    op.create_index("ix_regulatory_cross_references_version_id", "regulatory_cross_references", ["version_id"])
    op.create_index("ix_regulatory_cross_references_chunk_id", "regulatory_cross_references", ["chunk_id"])
    op.create_index("ix_crossref_target", "regulatory_cross_references", ["version_id", "target_level", "target_number"])

    op.create_table(
        "rag_evaluation_runs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("embedding_model", sa.String(128), nullable=False, server_default=""),
        sa.Column("corpus_summary", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("configuration", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("metrics", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("cases", postgresql.JSONB(), nullable=False, server_default="[]"),
    )


def downgrade() -> None:
    op.drop_table("rag_evaluation_runs")
    op.drop_table("regulatory_cross_references")
    op.drop_table("regulatory_embeddings")
    op.drop_table("regulatory_chunks")
    op.drop_table("regulatory_provisions")
    op.drop_table("regulatory_document_versions")
    op.drop_table("regulatory_documents")
    # The extension is left in place: another table may rely on it, and
    # dropping it would take their columns with it.
