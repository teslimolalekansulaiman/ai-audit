"""The regulatory corpus over HTTP.

Two surfaces, deliberately separate.

``/regulations`` is administration: load an instrument, see what the extraction
made of it, read the articles back one at a time. The ingestion report is
returned in full on upload and kept on the version, because "it loaded" is not
the same as "it loaded correctly" and only one of those is worth acting on.

``/rag`` is retrieval. ``/rag/search`` runs the pipeline and returns everything
it did - the normalised query, the version resolution, the filters, every
candidate each arm produced with its rank and score, the fusion arithmetic, and
the passages that came out - and calls no reasoning model at all. That endpoint
exists so retrieval can be debugged on its own: when the wrong article comes
back, the question is which stage put it there, and no amount of reading a
generated answer will say.

``/rag/query`` adds the generation on top of exactly that, and ``/rag/assess``
is the shape the investigation uses: an observation the deterministic layer
measured, assessed against the provisions retrieved for it.
"""

from datetime import date
from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import get_session
from ..llm import LLMService
from ..observability import build_traced_llm_service
from ..rag import answering, context, conversation, evaluation, indexing, ingestion, retrieval
from ..rag.config import get_rag_settings
from ..rag.models import (
    RagEvaluationRun,
    RegulationChatMessage,
    RegulatoryChunk,
    RegulatoryDocument,
    RegulatoryDocumentVersion,
    RegulatoryProvision,
)

router = APIRouter(tags=["regulations"])


def _llm() -> LLMService:
    service, _ = build_traced_llm_service()
    return service


# ----------------------------------------------------------------- ingestion
@router.post("/regulations/ingest", status_code=status.HTTP_201_CREATED)
async def ingest_regulation(
    file: Annotated[UploadFile, File(description="The regulation, as PDF or DOCX.")],
    code: Annotated[str, Form(description="Short stable code, e.g. VAT_IR. Never changed once cited.")],
    title: Annotated[str, Form()],
    document_type: Annotated[str, Form()] = "REGULATION",
    short_title: Annotated[str, Form()] = "",
    authority: Annotated[str, Form()] = "",
    jurisdiction: Annotated[str, Form()] = "",
    source_url: Annotated[str, Form()] = "",
    language: Annotated[str, Form(description="Left blank, it is detected from the text.")] = "",
    version: Annotated[str, Form()] = "1",
    status_: Annotated[str, Form(alias="status")] = "ACTIVE",
    authoritative_language: Annotated[bool, Form()] = False,
    publication_date: Annotated[date | None, Form()] = None,
    effective_from: Annotated[date | None, Form()] = None,
    effective_to: Annotated[date | None, Form()] = None,
    supersedes_version: Annotated[str, Form()] = "",
    notes: Annotated[str, Form()] = "",
    accept_failed_validation: Annotated[bool, Form()] = False,
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Parses, validates, stores and embeds one regulatory document."""
    data = await file.read()
    if not data:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "The uploaded file is empty.")

    metadata = ingestion.Metadata(
        code=code.strip().upper(),
        title=title.strip(),
        document_type=document_type.strip().upper(),
        short_title=short_title.strip(),
        authority=authority.strip(),
        jurisdiction=jurisdiction.strip(),
        source_url=source_url.strip(),
        notes=notes.strip(),
        language=language.strip().lower(),
        version=version.strip() or "1",
        status=status_.strip().upper(),
        authoritative_language=authoritative_language,
        publication_date=publication_date,
        effective_from=effective_from,
        effective_to=effective_to,
        supersedes_version=supersedes_version.strip(),
    )

    try:
        stored, report = await ingestion.ingest(
            session,
            _llm(),
            data=data,
            filename=file.filename or "upload",
            content_type=file.content_type or "",
            metadata=metadata,
            accept_failed_validation=accept_failed_validation,
        )
    except ingestion.IngestionRefused as error:
        # 409 rather than 400: the request was well formed and the document was
        # refused on its merits, which is a different thing for a caller to act on.
        raise HTTPException(status.HTTP_409_CONFLICT, str(error)) from error

    return {
        "version_id": str(stored.id),
        "document_code": metadata.code,
        "language": stored.language,
        "version": stored.version,
        "report": report.as_dict(),
        "summary": report.summary(),
    }


@router.post("/regulations/preview")
async def preview_regulation(
    file: Annotated[UploadFile, File()],
    code: Annotated[str, Form()] = "PREVIEW",
    title: Annotated[str, Form()] = "Untitled",
    language: Annotated[str, Form()] = "",
    version: Annotated[str, Form()] = "1",
) -> dict[str, Any]:
    """What ingestion would make of a file, without storing anything.

    The point of ingesting a regulation is that its structure was recovered
    correctly, and that is worth seeing before it is in the index.
    """
    data = await file.read()
    if not data:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "The uploaded file is empty.")

    parsed = ingestion.parse(
        data,
        filename=file.filename or "upload",
        metadata=ingestion.Metadata(
            code=code.strip().upper(), title=title, language=language.strip().lower(), version=version
        ),
    )
    return {
        "report": parsed.report.as_dict(),
        "language": parsed.language,
        "checksum": parsed.checksum,
        "articles": [
            {
                "number": provision.number,
                "label": provision.number_label,
                "title": provision.title,
                "pages": [provision.page_start, provision.page_end],
                "characters": len(provision.text),
            }
            for provision in parsed.tree.articles()
            if not provision.in_annex
        ],
    }


@router.get("/regulations")
async def list_regulations(session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """Every instrument loaded, with its versions and their ingestion reports."""
    documents = (
        (await session.execute(select(RegulatoryDocument).order_by(RegulatoryDocument.code))).scalars().all()
    )
    versions = await indexing.all_versions(session)
    by_document: dict[str, list[dict]] = {}
    for version in versions:
        by_document.setdefault(str(version.document_id), []).append(
            {
                "id": str(version.id),
                "version": version.version,
                "language": version.language,
                "authoritative_language": version.authoritative_language,
                "status": version.status,
                "publication_date": version.publication_date,
                "effective_from": version.effective_from,
                "effective_to": version.effective_to,
                "supersedes_id": str(version.supersedes_id) if version.supersedes_id else None,
                "superseded_by_id": (str(version.superseded_by_id) if version.superseded_by_id else None),
                "source_filename": version.source_filename,
                "sha256": version.sha256,
                "pages": version.page_count,
                "ingested_at": version.ingested_at,
                "report": version.report,
            }
        )

    return {
        "corpus": await indexing.corpus_summary(session),
        "documents": [
            {
                "id": str(document.id),
                "code": document.code,
                "title": document.title,
                "short_title": document.short_title,
                "document_type": document.document_type,
                "authority": document.authority,
                "jurisdiction": document.jurisdiction,
                "authority_rank": document.authority_rank,
                "source_url": document.source_url,
                "versions": by_document.get(str(document.id), []),
            }
            for document in documents
        ],
    }


@router.get("/regulations/{version_id}/articles")
async def list_articles(version_id: str, session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """The articles extracted from one version, in document order."""
    version = await session.get(RegulatoryDocumentVersion, version_id)
    if version is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such regulation version.")

    provisions = await indexing.provisions_for(session, version.id)
    return {
        "version": {
            "id": str(version.id),
            "code": version.document.code,
            "title": version.document.title,
            "version": version.version,
            "language": version.language,
            "effective_from": version.effective_from,
            "effective_to": version.effective_to,
            "status": version.status,
        },
        "articles": [
            {
                "number": provision.number,
                "label": provision.number_label,
                "title": provision.title,
                "canonical_provision_id": provision.canonical_provision_id,
                "pages": [provision.page_start, provision.page_end],
                "in_annex": provision.in_annex,
            }
            for provision in provisions
            if provision.level == "ARTICLE"
        ],
    }


@router.get("/regulations/{version_id}/articles/{number}")
async def read_article(
    version_id: str, number: int, session: AsyncSession = Depends(get_session)
) -> dict[str, Any]:
    """One article in full: its own text, its paragraphs, and its chunks."""
    version = await session.get(RegulatoryDocumentVersion, version_id)
    if version is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such regulation version.")

    provisions = await indexing.provisions_for(session, version.id, article_number=number)
    if not provisions:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            f"Article {number} was not found in this version. The ingestion report lists what was "
            "extracted and what was passed over.",
        )
    chunks = await indexing.article_chunks(session, version.id, number)
    return {
        "article_number": number,
        "provisions": [
            {
                "level": provision.level,
                "number_label": provision.number_label,
                "title": provision.title,
                "depth": provision.depth,
                "text": provision.text,
                "pages": [provision.page_start, provision.page_end],
                "in_annex": provision.in_annex,
            }
            for provision in provisions
        ],
        "chunks": [
            {
                "citation_id": chunk.citation_id,
                "chunk_type": chunk.chunk_type,
                "paragraph": chunk.paragraph_number,
                "indexed": chunk.indexed,
                "pages": [chunk.page_start, chunk.page_end],
                "characters": len(chunk.text),
                "text": chunk.text,
            }
            for chunk in chunks
        ],
    }


@router.delete("/regulations/{version_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_version(version_id: str, session: AsyncSession = Depends(get_session)) -> None:
    """Removes one version and everything indexed from it."""
    version = await session.get(RegulatoryDocumentVersion, version_id)
    if version is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such regulation version.")
    await session.delete(version)


# ----------------------------------------------------------------- retrieval
class SearchRequest(BaseModel):
    """What the debug endpoint takes. Every knob is explicit and optional."""

    query: str = Field(min_length=1)
    tax_period_start: date | None = None
    tax_period_end: date | None = None
    preferred_language: str = ""
    document_codes: list[str] = []
    document_types: list[str] = []
    case_type: str = ""
    case_id: str | None = None
    top_k: int | None = Field(default=None, ge=1, le=50)
    candidates: int | None = Field(default=None, ge=1, le=200)
    include_annex: bool | None = None
    rerank: bool | None = None

    def to_request(self) -> retrieval.Request:
        return retrieval.Request(
            query=self.query,
            tax_period_start=self.tax_period_start,
            tax_period_end=self.tax_period_end,
            preferred_language=self.preferred_language,
            document_codes=tuple(self.document_codes),
            document_types=tuple(self.document_types),
            case_type=self.case_type,
            case_id=self.case_id,
            top_k=self.top_k,
            candidates=self.candidates,
            include_annex=self.include_annex,
            rerank=self.rerank,
        )


@router.post("/rag/search")
async def search(payload: SearchRequest, session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """Retrieval only. No reasoning model is called.

    Returns the evidence *and* the working: which arm found each passage, at
    what rank, with what score, under which version filter, and what the
    context package would have contained.
    """
    request = payload.to_request()
    result = await retrieval.search(session, _llm(), request)
    package = await context.build(session, result)
    grade, basis = answering.grade_retrieval(result, get_rag_settings())
    return {
        **result.as_dict(),
        "context_package": package.as_dict(),
        "context_preview": package.render(),
        "retrieval_confidence": grade.value,
        "retrieval_confidence_basis": basis,
    }


@router.post("/rag/query")
async def query(payload: SearchRequest, session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """A grounded answer, citing only what was retrieved.

    The retrieval that produced it comes back with it, including the exact text
    the model was given: an answer nobody can check against its evidence is the
    thing this whole layer is arranged to avoid.
    """
    reply = await answering.answer(session, _llm(), payload.to_request())
    return {
        **reply.as_dict(),
        "context_preview": reply.package.render() if reply.package else "",
    }


class AssessRequest(SearchRequest):
    """An observation the deterministic layer produced, to be assessed."""

    observation: str = Field(min_length=1)
    evidence_held: str = ""


@router.post("/rag/assess")
async def assess(payload: AssessRequest, session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """Assesses one measured observation against the provisions retrieved for it.

    The observation is passed through untouched and nothing here recomputes it.
    The conclusion is one of five, never a bare compliant/non-compliant, and the
    two confidences - how well the provision was found, how well the conclusion
    is evidenced - are reported separately.
    """
    outcome = await answering.assess(
        session,
        _llm(),
        payload.to_request(),
        observation=payload.observation,
        evidence_held=payload.evidence_held,
    )
    return {**outcome.as_dict(), "retrieval": outcome.result.as_dict() if outcome.result else None}


# ------------------------------------------------------------ the conversation
class ChatBody(BaseModel):
    """One question put to the corpus."""

    question: str = Field(min_length=1, max_length=2000)
    actor: str = "Auditor"


def _turn(message: RegulationChatMessage) -> dict[str, Any]:
    """One turn as the panel reads it.

    The rewrite, the confidence and the versions travel with the answer rather
    than being kept for a debug screen. An auditor deciding whether to rely on
    what they have just been told needs to know which text it came out of and
    whether the corpus really answered - and a panel that shows only the prose
    is asking them to trust it.
    """
    return {
        "id": str(message.id),
        "seq": message.seq,
        "role": message.role,
        "body": message.body,
        "asked_as": message.asked_as,
        "carried": message.carried,
        "answered": message.answered,
        "citations": list(message.citations or []),
        "cited": list(message.cited or []),
        "rejected_citations": list(message.rejected_citations or []),
        "stated_versus_inferred": list(message.stated_versus_inferred or []),
        "retrieval_confidence": message.retrieval_confidence,
        "retrieval_basis": message.retrieval_basis,
        "versions": list(message.versions or []),
        "notes": list(message.notes or []),
        "model": message.model,
        "actor": message.actor,
        "created_at": message.created_at.isoformat() if message.created_at else None,
    }


@router.get("/rag/chat")
async def read_chat(session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """The conversation so far, and whether there is a corpus to ask about."""
    messages = await conversation.history(session)
    loaded = await session.scalar(select(func.count()).select_from(RegulatoryDocumentVersion))
    return {
        "messages": [_turn(message) for message in messages],
        "documents_loaded": int(loaded or 0),
        "suggestions": conversation.SUGGESTIONS if not messages else [],
    }


@router.post("/rag/chat")
async def ask_the_corpus(payload: ChatBody, session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """Answers one question about the regulations, in the thread it belongs to.

    The follow-up is made standalone before anything is retrieved, and what it
    was turned into comes back with the answer. That is not a debug detail: a
    wrong answer to the right question and a right answer to the wrong question
    read identically, and only the rewrite separates them.
    """
    reply = await conversation.converse(
        session,
        _llm(),
        question=payload.question,
        history=await conversation.history(session),
    )
    conversation.record(session, reply, actor=payload.actor)
    await session.commit()
    messages = await conversation.history(session)
    return {
        "messages": [_turn(message) for message in messages],
        "context_preview": reply.answer.package.render() if reply.answer and reply.answer.package else "",
    }


@router.delete("/rag/chat", status_code=status.HTTP_204_NO_CONTENT)
async def clear_chat(session: AsyncSession = Depends(get_session)) -> None:
    """Empties the thread. The corpus and everything loaded into it stay."""
    await conversation.clear(session)
    await session.commit()


# ------------------------------------------------------------- configuration
@router.get("/rag/config")
async def read_config(session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """What retrieval is configured to do, and what the corpus can support."""
    from ..rag import embeddings

    service = _llm()
    model = embeddings.configured_model(service)
    summary = await indexing.corpus_summary(session)
    embedded = summary.get("embeddings", {})
    return {
        "retrieval": get_rag_settings().describe(),
        "embedding_model": model,
        "embedding_target": service.embedding_target_name,
        "embedding_adapter": service.embedding_adapter_name,
        "corpus": summary,
        "embedded_under_current_model": embedded.get(model, 0),
        "ready": bool(embedded.get(model, 0)),
        "blocked_by": (None if embedded.get(model, 0) else embeddings.unavailable_message(model, embedded)),
    }


@router.post("/rag/embed")
async def embed_corpus(session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """Embeds anything not yet embedded under the configured model.

    Run this after changing ``EMBEDDING_MODEL``. It adds vectors beside the
    existing ones rather than replacing them, so the two models can be
    benchmarked against each other and a rollback needs no re-ingestion.
    """
    return await ingestion.embed_corpus(session, _llm())


# -------------------------------------------------------------- evaluation
class EvaluationRequest(BaseModel):
    #: Restrict to one category - exact, conceptual, arabic, english, version,
    #: no_answer - when iterating on one failure mode.
    categories: list[str] = []
    top_k: int = Field(default=5, ge=1, le=20)
    rerank: bool | None = None
    store: bool = True


@router.post("/rag/evaluate")
async def evaluate(
    payload: EvaluationRequest, session: AsyncSession = Depends(get_session)
) -> dict[str, Any]:
    """Runs the retrieval benchmark and returns the metrics.

    Retrieval quality is measured against expected provisions, not against
    whether an answer reads well. A convincing answer over the wrong article is
    the failure this exists to catch.
    """
    report = await evaluation.run(
        session,
        _llm(),
        categories=tuple(payload.categories),
        top_k=payload.top_k,
        rerank=payload.rerank,
    )
    if payload.store:
        session.add(
            RagEvaluationRun(
                embedding_model=report["embedding_model"],
                corpus_summary=report["corpus"],
                configuration=report["configuration"],
                metrics=report["metrics"],
                cases=report["cases"],
            )
        )
    return report


@router.get("/rag/evaluations")
async def list_evaluations(
    limit: int = 10, session: AsyncSession = Depends(get_session)
) -> list[dict[str, Any]]:
    """Past benchmark runs, newest first."""
    rows = (
        (
            await session.execute(
                select(RagEvaluationRun).order_by(RagEvaluationRun.started_at.desc()).limit(limit)
            )
        )
        .scalars()
        .all()
    )
    return [
        {
            "id": str(row.id),
            "started_at": row.started_at,
            "embedding_model": row.embedding_model,
            "corpus": row.corpus_summary,
            "configuration": row.configuration,
            "metrics": row.metrics,
        }
        for row in rows
    ]


@router.get("/rag/chunks/{citation_id}")
async def read_chunk(citation_id: str, session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """Resolves a citation identifier back to the passage it names."""
    chunks = await indexing.by_citation_ids(session, [citation_id])
    if not chunks:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            f"'{citation_id}' does not resolve to any passage in the loaded corpus.",
        )
    chunk = chunks[0]
    version = await session.get(RegulatoryDocumentVersion, chunk.version_id)
    parent = await indexing.parent_of(session, chunk)
    references = await indexing.cross_references(session, [chunk.id])
    return {
        "citation_id": chunk.citation_id,
        "canonical_provision_id": chunk.canonical_provision_id,
        "document": version.document.title if version else "",
        "document_code": version.document.code if version else "",
        "version": version.version if version else "",
        "language": version.language if version else "",
        "effective_from": version.effective_from if version else None,
        "effective_to": version.effective_to if version else None,
        "article_number": chunk.article_number,
        "article_label": chunk.article_label,
        "article_title": chunk.article_title,
        "paragraph": chunk.paragraph_number,
        "pages": [chunk.page_start, chunk.page_end],
        "text": chunk.text,
        "article_text": parent.text if parent else chunk.text,
        "in_annex": chunk.in_annex,
        "cross_references": [
            {
                "level": reference.target_level,
                "number": reference.target_number,
                "document": reference.target_document,
                "snippet": reference.snippet,
            }
            for reference in references
        ],
    }


@router.get("/rag/provisions")
async def count_provisions(session: AsyncSession = Depends(get_session)) -> dict[str, int]:
    """Counts, for a quick sanity check after ingesting."""
    from sqlalchemy import func

    provisions = (await session.execute(select(func.count()).select_from(RegulatoryProvision))).scalar_one()
    chunks = (await session.execute(select(func.count()).select_from(RegulatoryChunk))).scalar_one()
    return {"provisions": int(provisions), "chunks": int(chunks)}
