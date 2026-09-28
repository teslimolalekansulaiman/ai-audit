"""The regulatory corpus, as tables.

The corpus is queryable and auditable rather than a blob of vectors, because
what it holds is the basis a finding cites. Four questions have to be
answerable in SQL, and the shape follows from them:

*What is loaded?* ``regulatory_documents`` and ``regulatory_document_versions``
- one row per instrument, one per version of it in one language, with the
original file kept alongside so a citation can be resolved back to the page it
came from.

*What does Article 53 say?* ``regulatory_provisions`` - the legal tree as a
tree, so an article can be read on its own and its paragraphs listed under it.

*What should be retrieved?* ``regulatory_chunks`` - the retrieval units, each
carrying the metadata a filter needs and the identifier a citation needs.

*Under which model?* ``regulatory_embeddings`` - one row per chunk per
embedding model. Keyed by model rather than overwritten, so the corpus can hold
vectors from two models at once and be benchmarked against both. Changing the
embedding model does not silently invalidate the index; it produces an index
the new model has no rows in, which retrieval reports rather than guesses at.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    BigInteger,
    Boolean,
    Computed,
    Date,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.dialects.postgresql import UUID as PgUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ..db import Base


def _pk() -> Mapped[uuid.UUID]:
    return mapped_column(PgUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)


def _now() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class RegulatoryDocument(Base):
    """One instrument, across all its versions and languages."""

    __tablename__ = "regulatory_documents"

    id: Mapped[uuid.UUID] = _pk()
    #: Short stable code, chosen at ingestion. Every identifier derived from
    #: this document starts with it, so it must not change once anything cites
    #: it - which is why it is asked for rather than generated from the title.
    code: Mapped[str] = mapped_column(String(32), nullable=False, unique=True, index=True)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    short_title: Mapped[str] = mapped_column(String(160), nullable=False, default="")

    #: LAW, REGULATION, AGREEMENT, GUIDELINE, GUIDANCE, CIRCULAR, RULING, OTHER.
    document_type: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    authority: Mapped[str] = mapped_column(String(160), nullable=False, default="")
    jurisdiction: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    #: Where this sits in the hierarchy of sources. Lower binds harder: primary
    #: legislation outranks a regulation made under it, which outranks guidance
    #: explaining the regulation. Guidance is not the law and must not be
    #: presented as though it were.
    authority_rank: Mapped[int] = mapped_column(Integer, nullable=False, default=50)
    source_url: Mapped[str] = mapped_column(Text, nullable=False, default="")
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = _now()

    versions: Mapped[list[RegulatoryDocumentVersion]] = relationship(
        back_populates="document", cascade="all, delete-orphan", order_by="RegulatoryDocumentVersion.version"
    )


class RegulatoryDocumentVersion(Base):
    """One language's text of one version of an instrument.

    Language is part of the identity, not an attribute: both the Arabic and the
    English texts of the KSA VAT law are published, they can be read
    differently, and a citation that does not say which one was read is not
    checkable. Where one text is the authoritative one, that is recorded.
    """

    __tablename__ = "regulatory_document_versions"
    __table_args__ = (
        UniqueConstraint("document_id", "version", "language", name="uq_regulatory_version"),
        UniqueConstraint("document_id", "sha256", name="uq_regulatory_version_checksum"),
        Index("ix_regulatory_version_effective", "effective_from", "effective_to"),
    )

    id: Mapped[uuid.UUID] = _pk()
    document_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("regulatory_documents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    version: Mapped[str] = mapped_column(String(64), nullable=False)
    language: Mapped[str] = mapped_column(String(8), nullable=False, index=True)
    #: True where this language's text is the one that governs.
    authoritative_language: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    #: DRAFT, ACTIVE, SUPERSEDED, REPEALED.
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="ACTIVE", index=True)
    publication_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    #: The window this text governed. ``effective_to`` null means "still in
    #: force"; ``effective_from`` null means the operator did not know, and the
    #: version resolver reports that rather than assuming the earliest date.
    effective_from: Mapped[date | None] = mapped_column(Date, nullable=True)
    effective_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    supersedes_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("regulatory_document_versions.id", ondelete="SET NULL"), nullable=True
    )
    superseded_by_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("regulatory_document_versions.id", ondelete="SET NULL"), nullable=True
    )

    source_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    content_type: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    #: Of the source bytes. Re-ingesting the same file is a conflict, not a
    #: second copy: two copies of one regulation double every retrieval.
    sha256: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    #: The file itself, so a citation resolves to a page of a document that is
    #: still here rather than to a path on someone's laptop.
    data: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    page_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    ingested_at: Mapped[datetime] = _now()
    #: What extraction found, what it could not, and what it warned about.
    #: Stored rather than logged: an ingestion nobody can inspect afterwards is
    #: an ingestion nobody can trust.
    report: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)

    document: Mapped[RegulatoryDocument] = relationship(back_populates="versions", lazy="selectin")


class RegulatoryProvision(Base):
    """One node of the legal tree, as extracted."""

    __tablename__ = "regulatory_provisions"
    __table_args__ = (
        Index("ix_provision_article", "version_id", "article_number"),
        Index("ix_provision_canonical", "canonical_provision_id"),
    )

    id: Mapped[uuid.UUID] = _pk()
    version_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("regulatory_document_versions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("regulatory_provisions.id", ondelete="CASCADE"), nullable=True, index=True
    )

    level: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    #: Null where the number could not be read. Never inferred.
    number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    number_label: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    title: Mapped[str] = mapped_column(Text, nullable=False, default="")
    depth: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    #: The article this node belongs to, denormalised so "show me Article 53"
    #: is one indexed predicate rather than a recursive walk.
    article_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    canonical_provision_id: Mapped[str] = mapped_column(String(160), nullable=False, default="")

    page_start: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    page_end: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    in_annex: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)


class RegulatoryChunk(Base):
    """One retrieval unit.

    Metadata is columns rather than a JSON blob because every one of them is
    something retrieval filters or sorts on, and a filter over a blob is a
    filter nobody can index or explain.
    """

    __tablename__ = "regulatory_chunks"
    __table_args__ = (
        UniqueConstraint("version_id", "chunk_key", name="uq_regulatory_chunk_key"),
        UniqueConstraint("citation_id", name="uq_regulatory_chunk_citation"),
        Index("ix_chunk_article", "version_id", "article_number"),
        Index("ix_chunk_indexed", "indexed", "in_annex"),
    )

    id: Mapped[uuid.UUID] = _pk()
    version_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("regulatory_document_versions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    provision_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("regulatory_provisions.id", ondelete="SET NULL"), nullable=True
    )

    chunk_key: Mapped[str] = mapped_column(String(200), nullable=False)
    #: What a finding cites. Unique across the corpus by construction.
    citation_id: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    #: The same provision in another language or version carries this same value.
    canonical_provision_id: Mapped[str] = mapped_column(String(160), nullable=False, index=True)

    chunk_type: Mapped[str] = mapped_column(String(24), nullable=False, default="ARTICLE")
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    chapter_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    chapter_title: Mapped[str] = mapped_column(Text, nullable=False, default="")
    section_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    section_title: Mapped[str] = mapped_column(Text, nullable=False, default="")
    article_number: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    article_label: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    article_title: Mapped[str] = mapped_column(Text, nullable=False, default="")
    paragraph_number: Mapped[str] = mapped_column(String(24), nullable=False, default="")
    subparagraph_number: Mapped[str] = mapped_column(String(24), nullable=False, default="")

    page_start: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    page_end: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    #: Verbatim, as the document has it. What a citation resolves to.
    text: Mapped[str] = mapped_column(Text, nullable=False)
    #: Normalised for lexical matching. Never displayed - it has had the
    #: diacritics, the alef forms and the punctuation folded out of it.
    search_text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    #: The heading, indexed at weight A against the body's D.
    search_heading: Mapped[str] = mapped_column(Text, nullable=False, default="")
    #: The article's own title, for fuzzy subject matching.
    search_title: Mapped[str] = mapped_column(Text, nullable=False, default="")
    #: Generated by the database, so it cannot drift from the text it indexes
    #: and cannot be written by anything above it.
    search_vector: Mapped[str | None] = mapped_column(
        TSVECTOR,
        Computed(
            "setweight(to_tsvector('simple', coalesce(search_heading, '')), 'A') || "
            "setweight(to_tsvector('simple', coalesce(search_text, '')), 'D')",
            persisted=True,
        ),
        nullable=True,
    )

    #: False for the whole-article row kept behind a split article: it is what
    #: the reasoning model is given once a part of it is found, not a candidate.
    indexed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    in_annex: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    parent_chunk_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("regulatory_chunks.id", ondelete="SET NULL"), nullable=True
    )
    previous_chunk_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("regulatory_chunks.id", ondelete="SET NULL"), nullable=True
    )
    next_chunk_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("regulatory_chunks.id", ondelete="SET NULL"), nullable=True
    )

    version: Mapped[RegulatoryDocumentVersion] = relationship(lazy="joined")

    @property
    def document_code(self) -> str:
        """The instrument this chunk belongs to.

        Derived rather than stored: the code lives on the document and copying
        it here would let the two disagree. Both relationships on the path load
        eagerly, so reading it does not emit a query.
        """
        return self.version.document.code


class RegulatoryEmbedding(Base):
    """One chunk's vector under one embedding model.

    The model is part of the key. Vectors from two models are not comparable,
    and the failure when they are mixed is silent - retrieval simply returns
    the wrong passages, with plausible scores.
    """

    __tablename__ = "regulatory_embeddings"
    __table_args__ = (
        UniqueConstraint("chunk_id", "model", name="uq_regulatory_embedding_model"),
        Index("ix_embedding_model", "model"),
    )

    id: Mapped[uuid.UUID] = _pk()
    chunk_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("regulatory_chunks.id", ondelete="CASCADE"), nullable=False, index=True
    )
    model: Mapped[str] = mapped_column(String(128), nullable=False)
    dimensions: Mapped[int] = mapped_column(Integer, nullable=False)
    #: Dimension deliberately undeclared: the column has to accept whatever the
    #: configured model produces. Exact search at corpus scale is fast enough;
    #: an approximate index needs a fixed dimension and is a later step, taken
    #: once a model is settled on.
    embedding: Mapped[list[float]] = mapped_column(Vector(), nullable=False)
    created_at: Mapped[datetime] = _now()


class RegulatoryCrossReference(Base):
    """An edge from one provision to another it names."""

    __tablename__ = "regulatory_cross_references"
    __table_args__ = (Index("ix_crossref_target", "version_id", "target_level", "target_number"),)

    id: Mapped[uuid.UUID] = _pk()
    version_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("regulatory_document_versions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    chunk_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("regulatory_chunks.id", ondelete="CASCADE"), nullable=False, index=True
    )
    target_level: Mapped[str] = mapped_column(String(16), nullable=False)
    target_number: Mapped[int] = mapped_column(Integer, nullable=False)
    #: Empty when the reference is to this same instrument, which is the common
    #: case. Otherwise the words used, unresolved - deciding which loaded
    #: document "the Agreement" means would be a guess.
    target_document: Mapped[str] = mapped_column(String(160), nullable=False, default="")
    snippet: Mapped[str] = mapped_column(Text, nullable=False, default="")


class RagEvaluationRun(Base):
    """One benchmark run, kept so retrieval quality has a history.

    The cases themselves live in the repository as a JSON file, under review
    like any other code. What varies between runs is the configuration and the
    result, and that is what is stored here.
    """

    __tablename__ = "rag_evaluation_runs"

    id: Mapped[uuid.UUID] = _pk()
    started_at: Mapped[datetime] = _now()
    #: Which corpus and which embedding model produced these numbers. A metric
    #: without them is not comparable to any other run.
    embedding_model: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    corpus_summary: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    configuration: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    metrics: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    #: Per-case outcomes, so a regression can be traced to the question it broke.
    cases: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)


class RegulationChatMessage(Base):
    """One turn of a conversation with the corpus.

    Kept in the database rather than the browser, and for a different reason
    than the case chat's turns are. Those are part of how one audit was
    conducted. These are part of how the regulatory layer itself was checked: an
    answer that turns out to be wrong about what an article says is a defect in
    retrieval, in the extraction, or in the corpus, and finding out which needs
    the question, the passages it reached and the version they came from - six
    months later, after the text has been reloaded twice.

    Not bound to a case, which is the whole point of the screen it serves. A
    question about what the law says has no taxpayer in it, and giving it one
    would put the answer behind a case nobody is working.
    """

    __tablename__ = "regulation_chat_messages"

    id: Mapped[uuid.UUID] = _pk()
    #: Turn order. ``created_at`` cannot give it: both halves of an exchange are
    #: written in one transaction and now() returns the transaction's own time,
    #: so the two rows carry an identical timestamp.
    seq: Mapped[int] = mapped_column(BigInteger, Identity(always=True), nullable=False)
    #: "auditor" or "platform".
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)

    # ------------------------------------------- what was actually searched for
    #: The standalone question the corpus was searched with, where it differs
    #: from what was typed. Stored beside the question rather than instead of it:
    #: the thread has to read back as the conversation that happened, and the
    #: rewrite is how to tell a bad answer from a good answer to the wrong
    #: question.
    asked_as: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    #: What the rewrite says it carried across from earlier turns.
    carried: Mapped[str] = mapped_column(Text, nullable=False, server_default="")

    # ------------------------------------------------- what the answer rests on
    answered: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    #: The identifiers the answer cited, exactly as retrieval minted them. What
    #: resolves back to the passage, and what the citation gate admitted.
    citations: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    #: The same provisions as an auditor refers to them - "VAT Implementing
    #: Regulations — Article 3(1)" - carried beside the identifiers rather than
    #: derived from them when the thread is read. An instrument can be reloaded
    #: and an article renumbered by an amendment, and a reference resolved later
    #: would then describe a passage this answer never saw.
    cited: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    #: Identifiers the model produced that were not retrieved, kept because a
    #: model reaching for one is a defect worth seeing rather than an error to
    #: swallow.
    rejected_citations: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    stated_versus_inferred: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    #: How well the corpus answered, derived in Python from the retrieval
    #: record. Never the model's own impression of itself.
    retrieval_confidence: Mapped[str] = mapped_column(String(16), nullable=False, server_default="NONE")
    retrieval_basis: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    #: Which version of each instrument was searched, and on what basis. The one
    #: thing about a corpus answer that is not recoverable from the answer.
    versions: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    notes: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)

    model: Mapped[str] = mapped_column(String(120), nullable=False, server_default="")
    prompt_version: Mapped[str] = mapped_column(String(32), nullable=False, server_default="")
    actor: Mapped[str] = mapped_column(String(120), nullable=False, server_default="Auditor")
    created_at: Mapped[datetime] = _now()
