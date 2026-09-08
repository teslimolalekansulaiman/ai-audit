"""Getting a regulation into the corpus.

The stages are the ones in the pipeline and they are separated for a reason
beyond tidiness: :func:`parse` takes bytes and returns a parsed document with
its validation report, touching no database and no model. That is what makes it
possible to check what an extraction did to a file before deciding whether to
keep it, and it is what the tests exercise.

:func:`ingest` then persists what :func:`parse` produced and embeds it. It
refuses two things outright: a file already ingested under this document, and a
document whose validation failed. The second is the important one - an
extraction that lost half its articles produces a corpus that answers
confidently and wrongly, and letting it through with a warning means someone
eventually relies on it.
"""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass, field
from datetime import date

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..llm import LLMService
from . import chunking, embeddings, indexing, validation
from .config import RagSettings, get_rag_settings
from .models import (
    RegulatoryChunk,
    RegulatoryCrossReference,
    RegulatoryDocument,
    RegulatoryDocumentVersion,
    RegulatoryEmbedding,
    RegulatoryProvision,
)
from .parsing import docx, noise, ocr, pdf
from .parsing.pdf import Extraction, Line, Page
from .structure import hierarchy, toc
from .structure.hierarchy import Level, Tree
from .text import detect_language, search_text


class IngestionRefused(RuntimeError):
    """The document was not ingested, and the message says what to do."""


#: Where a source sits in the hierarchy of authority. Lower binds harder.
#: Guidance explaining a regulation is not the regulation, and a retrieval
#: layer that ranks them equally will sooner or later present one as the other.
AUTHORITY_RANK = {
    "AGREEMENT": 5,
    "LAW": 10,
    "REGULATION": 20,
    "RULING": 40,
    "CIRCULAR": 50,
    "GUIDELINE": 60,
    "GUIDANCE": 60,
    "OTHER": 80,
}


@dataclass(slots=True)
class Metadata:
    """What the operator says about the document, alongside what is extracted.

    Almost everything is optional, and what is not supplied stays null rather
    than being guessed. A null effective date is a fact the version resolver
    can report; an invented one is a wrong answer about which law applied.
    """

    code: str
    title: str
    document_type: str = "REGULATION"
    short_title: str = ""
    authority: str = ""
    jurisdiction: str = ""
    authority_rank: int | None = None
    source_url: str = ""
    notes: str = ""

    language: str = ""
    version: str = "1"
    status: str = "ACTIVE"
    authoritative_language: bool = False
    publication_date: date | None = None
    effective_from: date | None = None
    effective_to: date | None = None
    #: Version label of the version this one replaces, in the same document.
    supersedes_version: str = ""

    def rank(self) -> int:
        if self.authority_rank is not None:
            return self.authority_rank
        return AUTHORITY_RANK.get(self.document_type.upper(), 80)


@dataclass(slots=True)
class Parsed:
    """Everything :func:`parse` worked out, before anything is stored."""

    extraction: Extraction
    contents: toc.Contents
    tree: Tree
    chunks: list[chunking.Chunk]
    report: validation.Report
    language: str
    checksum: str
    furniture: list[str] = field(default_factory=list)


def checksum(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _extract(data: bytes, filename: str) -> Extraction:
    if filename.lower().endswith((".docx", ".doc")):
        return docx.extract(data)
    return pdf.extract(data)


def _apply_ocr(extraction: Extraction, data: bytes) -> None:
    """Fills in pages with no text layer, when a recogniser is installed."""
    if not extraction.scanned_pages:
        return
    recognised = ocr.recognise(data, list(extraction.scanned_pages))
    if not recognised:
        extraction.warnings.append(
            f"The pages without a text layer were not recovered because {ocr.describe()}."
        )
        return

    by_page = {item.page_number: item.text for item in recognised}
    for index, page in enumerate(extraction.pages):
        text = by_page.get(page.number)
        if not text:
            continue
        lines = tuple(
            Line(
                text=line.strip(),
                page_number=page.number,
                top=float(order),
                bottom=float(order),
                x0=0.0,
                x1=0.0,
                size=0.0,
                direction="rtl" if detect_language(line) == "ar" else "ltr",
            )
            for order, line in enumerate(text.splitlines())
            if line.strip()
        )
        extraction.pages[index] = Page(page.number, lines, page.width, page.height, False)
    extraction.scanned_pages = [number for number in extraction.scanned_pages if number not in by_page]
    extraction.warnings.append(
        f"{len(by_page)} page(s) with no text layer were read by {ocr.describe()}. Recognised text "
        "is an approximation of what the page shows; passages from these pages should be checked "
        "against the source before they are relied on."
    )


def parse(
    data: bytes,
    *,
    filename: str,
    metadata: Metadata,
    settings: RagSettings | None = None,
) -> Parsed:
    """Reads a document into provisions and chunks, and checks the result.

    No database, no model. Everything this function decides is decided from the
    bytes it was handed, which is what makes an ingestion reproducible and its
    report worth reading.
    """
    settings = settings or get_rag_settings()

    extraction = _extract(data, filename)
    _apply_ocr(extraction, data)

    contents = toc.detect(extraction.pages)
    detected = noise.furniture(extraction.pages, hierarchy.is_heading)
    pages, detected = noise.strip(extraction.pages, detected, hierarchy.is_heading)

    body = [
        (line.text, page.number) for page in pages if page.number not in contents.pages for line in page.lines
    ]
    tree = hierarchy.build(body)

    language = metadata.language or detect_language(" ".join(text for text, _ in body[:400]))
    chunks = chunking.build(
        tree,
        code=metadata.code,
        language=language,
        version=metadata.version,
        document_title=metadata.short_title or metadata.title,
        max_chars=settings.rag_chunk_max_chars,
    )

    report = validation.validate(
        document=metadata.title,
        extraction=extraction,
        contents=contents,
        tree=tree,
        chunks=chunks,
        furniture_notes=detected.describe(),
    )
    return Parsed(
        extraction=extraction,
        contents=contents,
        tree=tree,
        chunks=chunks,
        report=report,
        language=language,
        checksum=checksum(data),
        furniture=detected.describe(),
    )


async def ingest(
    session: AsyncSession,
    llm: LLMService,
    *,
    data: bytes,
    filename: str,
    content_type: str,
    metadata: Metadata,
    accept_failed_validation: bool = False,
    settings: RagSettings | None = None,
) -> tuple[RegulatoryDocumentVersion, validation.Report]:
    """Parses, validates, stores and embeds one regulatory document."""
    parsed = parse(data, filename=filename, metadata=metadata, settings=settings)

    if parsed.report.failed and not accept_failed_validation:
        failures = [
            f"{check.name}: {check.detail}"
            for check in parsed.report.checks
            if check.verdict is validation.Verdict.FAILED
        ]
        raise IngestionRefused(
            "The document was not ingested because its extraction did not pass validation. "
            + " ".join(failures)
            + " A corpus built from a bad extraction answers questions confidently and wrongly, "
            "which is worse than having no corpus. Fix the source or re-ingest with the override "
            "if you have inspected the report and accept it."
        )

    document = await _upsert_document(session, metadata)
    # The detected language, not the declared one: it is usually left blank, and
    # the version label has to be unique against the language actually stored or
    # the clash surfaces as a database error instead of a sentence.
    await _reject_duplicate(session, document, parsed.checksum, metadata, parsed.language)

    version = RegulatoryDocumentVersion(
        document_id=document.id,
        version=metadata.version,
        language=parsed.language,
        authoritative_language=metadata.authoritative_language,
        status=metadata.status,
        publication_date=metadata.publication_date,
        effective_from=metadata.effective_from,
        effective_to=metadata.effective_to,
        source_filename=filename,
        content_type=content_type,
        size_bytes=len(data),
        sha256=parsed.checksum,
        data=data,
        page_count=parsed.extraction.page_count,
        report=parsed.report.as_dict(),
    )
    session.add(version)
    await session.flush()

    await _link_supersession(session, document, version, metadata)
    provisions = await _store_provisions(session, version, parsed.tree, metadata)
    await _store_chunks(session, version, parsed.chunks, provisions)
    await session.flush()

    await embed_corpus(session, llm)
    return version, parsed.report


async def _upsert_document(session: AsyncSession, metadata: Metadata) -> RegulatoryDocument:
    existing = (
        (await session.execute(select(RegulatoryDocument).where(RegulatoryDocument.code == metadata.code)))
        .scalars()
        .first()
    )
    if existing is not None:
        return existing

    document = RegulatoryDocument(
        code=metadata.code,
        title=metadata.title,
        short_title=metadata.short_title,
        document_type=metadata.document_type.upper(),
        authority=metadata.authority,
        jurisdiction=metadata.jurisdiction,
        authority_rank=metadata.rank(),
        source_url=metadata.source_url,
        notes=metadata.notes,
    )
    session.add(document)
    await session.flush()
    return document


async def _reject_duplicate(
    session: AsyncSession,
    document: RegulatoryDocument,
    digest: str,
    metadata: Metadata,
    language: str,
) -> None:
    clash = (
        (
            await session.execute(
                select(RegulatoryDocumentVersion)
                .where(RegulatoryDocumentVersion.document_id == document.id)
                .where(RegulatoryDocumentVersion.sha256 == digest)
            )
        )
        .scalars()
        .first()
    )
    if clash is not None:
        raise IngestionRefused(
            f"This exact file is already loaded as {document.code} version '{clash.version}' "
            f"({clash.language}), ingested {clash.ingested_at:%Y-%m-%d}. Loading it again would "
            "put two identical copies of every provision in the index, and every search would "
            "return both."
        )

    same_label = (
        (
            await session.execute(
                select(RegulatoryDocumentVersion)
                .where(RegulatoryDocumentVersion.document_id == document.id)
                .where(RegulatoryDocumentVersion.version == metadata.version)
                .where(RegulatoryDocumentVersion.language == language)
            )
        )
        .scalars()
        .first()
    )
    if same_label is not None:
        raise IngestionRefused(
            f"{document.code} already has a version '{metadata.version}' in {language}. Give this "
            "one its own version label: two different texts under one version label cannot be "
            "told apart by a citation, and every citation carries the version."
        )


async def _link_supersession(
    session: AsyncSession,
    document: RegulatoryDocument,
    version: RegulatoryDocumentVersion,
    metadata: Metadata,
) -> None:
    if not metadata.supersedes_version:
        return
    previous = (
        (
            await session.execute(
                select(RegulatoryDocumentVersion)
                .where(RegulatoryDocumentVersion.document_id == document.id)
                .where(RegulatoryDocumentVersion.version == metadata.supersedes_version)
                .where(RegulatoryDocumentVersion.language == version.language)
            )
        )
        .scalars()
        .first()
    )
    if previous is None:
        raise IngestionRefused(
            f"This version says it supersedes '{metadata.supersedes_version}', but no such version "
            f"of {document.code} in {version.language} is loaded. A supersession chain with a gap "
            "in it cannot resolve which text applied to a past period."
        )
    version.supersedes_id = previous.id
    previous.superseded_by_id = version.id
    # A superseded version keeps its text and stops being current. It is still
    # retrievable for an audit period it governed - that is the whole point of
    # keeping it.
    previous.status = "SUPERSEDED"
    if previous.effective_to is None and version.effective_from is not None:
        previous.effective_to = version.effective_from


async def _store_provisions(
    session: AsyncSession,
    version: RegulatoryDocumentVersion,
    tree: Tree,
    metadata: Metadata,
) -> dict[int, uuid.UUID]:
    from . import citations

    ids: dict[int, uuid.UUID] = {}
    article_for: dict[int, int | None] = {}

    for index, provision in enumerate(tree.provisions):
        parent = provision.parent
        if provision.level is Level.ARTICLE:
            article_for[index] = provision.number
        else:
            article_for[index] = article_for.get(parent) if parent is not None else None

        scope = f"{metadata.code}_ANNEX" if provision.in_annex else metadata.code
        row = RegulatoryProvision(
            version_id=version.id,
            parent_id=ids.get(parent) if parent is not None else None,
            level=provision.level.value,
            number=provision.number,
            number_label=provision.number_label,
            title=provision.title,
            depth=provision.depth,
            position=index,
            article_number=article_for[index],
            canonical_provision_id=(
                citations.canonical_id(
                    scope,
                    article=citations.article_token(provision.number, provision.number_label),
                )
                if provision.level is Level.ARTICLE
                else ""
            ),
            page_start=provision.page_start,
            page_end=provision.page_end,
            text=provision.text,
            in_annex=provision.in_annex,
        )
        session.add(row)
        await session.flush()
        ids[index] = row.id

    return ids


async def _store_chunks(
    session: AsyncSession,
    version: RegulatoryDocumentVersion,
    chunks: list[chunking.Chunk],
    provisions: dict[int, uuid.UUID],
) -> None:
    del provisions  # Chunks are located by article number, not by node identity.

    rows: dict[str, RegulatoryChunk] = {}
    for chunk in chunks:
        row = RegulatoryChunk(
            version_id=version.id,
            chunk_key=chunk.key,
            citation_id=chunk.citation_id,
            canonical_provision_id=chunk.canonical_provision_id,
            chunk_type=chunk.chunk_type,
            position=chunk.position,
            chapter_number=chunk.chapter_number,
            chapter_title=chunk.chapter_title,
            section_number=chunk.section_number,
            section_title=chunk.section_title,
            article_number=chunk.article_number,
            article_label=chunk.article_label,
            article_title=chunk.article_title,
            paragraph_number=chunk.paragraph_number,
            subparagraph_number=chunk.subparagraph_number,
            page_start=chunk.page_start,
            page_end=chunk.page_end,
            text=chunk.text,
            search_text=chunk.search or search_text(chunk.text),
            search_heading=chunk.search_heading,
            search_title=chunk.search_title,
            indexed=bool(chunk.embed),
            in_annex=chunk.in_annex,
        )
        session.add(row)
        rows[chunk.key] = row
    await session.flush()

    for chunk in chunks:
        row = rows[chunk.key]
        row.parent_chunk_id = rows[chunk.parent_key].id if chunk.parent_key in rows else None
        row.previous_chunk_id = rows[chunk.previous_key].id if chunk.previous_key in rows else None
        row.next_chunk_id = rows[chunk.next_key].id if chunk.next_key in rows else None
        for level, number in chunk.references:
            session.add(
                RegulatoryCrossReference(
                    version_id=version.id,
                    chunk_id=row.id,
                    target_level=level,
                    target_number=number,
                    snippet=chunk.text[:160],
                )
            )


async def embed_corpus(
    session: AsyncSession, llm: LLMService, *, batch_limit: int | None = None
) -> dict[str, int]:
    """Embeds every indexed chunk that has no vector under the current model.

    Idempotent, and safe to run after changing ``EMBEDDING_MODEL``: it adds
    vectors for the new model beside the old ones rather than replacing them,
    so the two can be benchmarked against each other and a rollback needs no
    re-ingestion.
    """
    model = embeddings.configured_model(llm)

    # Retrieval refuses to use stand-in vectors - they are a hash of the words
    # and measure nothing - so writing them would leave the corpus carrying a
    # row per chunk that nothing ever reads, and an operator reading
    # "340 embedded" as a warm index. Say it instead.
    if not llm.embeddings_are_representative:
        return {
            "model": model,
            "embedded": 0,
            "skipped": len(await indexing.chunks_missing_embeddings(session, model)),
            "reason": (
                "The configured embedding model is the offline stand-in, whose vectors are "
                "derived from a hash of the words rather than their meaning. Nothing was "
                "embedded: the corpus is searchable by article number and by wording, and "
                "meaning-based search needs a real embedding model configured."
            ),
        }

    pending = await indexing.chunks_missing_embeddings(session, model, limit=batch_limit)
    if not pending:
        return {"model": model, "embedded": 0, "already_embedded": 0}

    texts = [
        f"{chunk.article_title or chunk.chapter_title}\n{chunk.text}".strip() or chunk.text
        for chunk in pending
    ]
    result = await embeddings.embed(llm, texts, purpose="rag_ingest")

    for chunk, vector in zip(pending, result.vectors, strict=True):
        session.add(
            RegulatoryEmbedding(
                chunk_id=chunk.id,
                model=result.binding.model,
                dimensions=len(vector),
                embedding=list(vector),
            )
        )
    await session.flush()
    return {
        "model": result.binding.model,
        "dimensions": result.binding.dimensions,
        "embedded": len(pending),
    }
