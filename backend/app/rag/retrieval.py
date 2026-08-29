"""The retrieval pipeline.

Six stages, in order, each one recorded so the result can be taken apart:

1. **Understanding** - what the question says, read deterministically.
2. **Version resolution** - which text of the law governed the audit period.
3. **Filtering** - the metadata restriction every arm runs under.
4. **Candidate generation** - exact article lookup, lexical search and vector
   search, run independently.
5. **Fusion** - the three orderings combined by rank, not by score.
6. **Selection** - a threshold, an optional rerank, and the passages that come
   back.

Two things this deliberately does not do. It does not decide anything about the
taxpayer: a passage retrieved at the top of the list is a passage that matched
a question, and whether the taxpayer complied with it is a separate judgement
made elsewhere with different evidence. And it does not fail silently: an arm
that could not run says so in the notes, so a thin result set is never mistaken
for a corpus that had nothing to say.

Fusion works on ranks rather than raw scores because the arms have no common
unit - a cosine similarity of 0.61 and a ``ts_rank_cd`` of 0.08 cannot be
added, and any constant that makes them comparable on one corpus stops being
right on the next.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import date

from sqlalchemy.ext.asyncio import AsyncSession

from ..llm import LLMService
from . import embeddings, indexing, query, reranking, versioning
from .config import RagSettings, get_rag_settings
from .models import RegulatoryChunk

#: How much of the fused ordering the debug response carries. Enough to see why
#: the cut fell where it did, without returning every candidate twice.
_FUSION_REPORTED = 50


@dataclass(slots=True)
class Request:
    """What the caller is asking for.

    The audit context travels with the question rather than being applied
    afterwards, because it changes which corpus is searched, not which results
    are kept.
    """

    query: str
    tax_period_start: date | None = None
    tax_period_end: date | None = None
    preferred_language: str = ""
    document_codes: tuple[str, ...] = ()
    document_types: tuple[str, ...] = ()
    case_type: str = ""
    case_id: str | None = None
    top_k: int | None = None
    candidates: int | None = None
    include_annex: bool | None = None
    rerank: bool | None = None


@dataclass(slots=True)
class Evidence:
    """One retrieved provision, as the reasoning layer receives it.

    Structured rather than prose, and carrying its own identifier, because the
    reasoning model is not allowed to compose a citation - it may only use one
    of these.
    """

    citation_id: str
    canonical_provision_id: str
    document_code: str
    document_title: str
    document_type: str
    authority: str
    authority_rank: int
    version: str
    language: str
    effective_from: date | None
    effective_to: date | None
    status: str

    chapter_number: int | None
    chapter_title: str
    article_number: int | None
    article_label: str
    article_title: str
    paragraph_number: str
    subparagraph_number: str
    page_start: int
    page_end: int
    text: str
    reference: str

    #: How it was found and how well. Retrieval confidence only: this says the
    #: passage matched the question, and nothing about whether its conditions
    #: are met.
    retrieval_score: float
    reranking_score: float | None
    arms: tuple[str, ...]
    per_arm: dict[str, dict]
    in_annex: bool
    #: Filled in by context construction when the passage is part of a longer
    #: article and the whole article was expanded.
    article_text: str = ""

    def as_dict(self) -> dict:
        return {
            "citation_id": self.citation_id,
            "canonical_provision_id": self.canonical_provision_id,
            "document": self.document_title,
            "document_code": self.document_code,
            "document_type": self.document_type,
            "authority": self.authority,
            "authority_rank": self.authority_rank,
            "version": self.version,
            "language": self.language,
            "effective_from": self.effective_from.isoformat() if self.effective_from else None,
            "effective_to": self.effective_to.isoformat() if self.effective_to else None,
            "status": self.status,
            "chapter": self.chapter_title,
            "article": self.article_label,
            "article_number": self.article_number,
            "article_title": self.article_title,
            "paragraph": self.paragraph_number,
            "subparagraph": self.subparagraph_number,
            "pages": [self.page_start, self.page_end],
            "text": self.text,
            "reference": self.reference,
            "retrieval_score": round(self.retrieval_score, 6),
            "reranking_score": (round(self.reranking_score, 6) if self.reranking_score is not None else None),
            "matched_by": list(self.arms),
            "per_arm": self.per_arm,
            "in_annex": self.in_annex,
        }


@dataclass(slots=True)
class Result:
    understanding: query.Understanding
    versions: versioning.Resolution
    filters: indexing.Filters
    evidence: list[Evidence] = field(default_factory=list)
    #: Every candidate each arm produced, before fusion. The debug surface.
    arms: dict[str, list[dict]] = field(default_factory=dict)
    fused: list[dict] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    diagnostics: dict = field(default_factory=dict)

    @property
    def found(self) -> bool:
        return bool(self.evidence)

    def as_dict(self) -> dict:
        return {
            "query": self.understanding.text,
            "understanding": self.understanding.as_dict(),
            "version_resolution": self.versions.as_dict(),
            "filters": self.filters.describe(),
            "retrieved_provisions": [item.as_dict() for item in self.evidence],
            "candidates_by_arm": self.arms,
            "fusion": self.fused,
            "notes": self.notes,
            "diagnostics": self.diagnostics,
        }


async def search(
    session: AsyncSession,
    llm: LLMService,
    request: Request,
    *,
    settings: RagSettings | None = None,
) -> Result:
    """Runs the pipeline and returns everything it did on the way."""
    settings = settings or get_rag_settings()
    started = time.perf_counter()
    notes: list[str] = []

    # --- 1. understanding ---------------------------------------------------
    codes = tuple(version.document.code for version in await indexing.all_versions(session))
    understanding = query.understand(request.query, document_codes=tuple(dict.fromkeys(codes)))

    # --- 2. version resolution ---------------------------------------------
    languages = await _languages(session, request, notes)
    resolution = await versioning.resolve(
        session,
        period_start=request.tax_period_start,
        period_end=request.tax_period_end,
        languages=languages,
        document_codes=request.document_codes or understanding.document_hints,
    )
    notes.extend(resolution.uncertainties)

    # --- 3. filters ---------------------------------------------------------
    filters = indexing.Filters(
        version_ids=resolution.version_ids,
        languages=languages,
        document_codes=request.document_codes,
        document_types=request.document_types,
        include_annex=(
            settings.rag_include_annex if request.include_annex is None else request.include_annex
        ),
    )
    result = Result(understanding=understanding, versions=resolution, filters=filters, notes=notes)

    if not resolution.version_ids:
        result.notes.append("No regulatory version was in scope for this question, so nothing was searched.")
        result.diagnostics = _diagnostics(started, settings, "", 0)
        return result

    # --- 4. candidates ------------------------------------------------------
    limit = request.candidates or settings.rag_candidates
    exact = await indexing.exact_article(session, filters, understanding.article_numbers, limit)
    lexical = await indexing.lexical(
        session, filters, understanding.terms, limit, settings.rag_max_term_frequency
    )
    title = await indexing.heading_similarity(
        session, filters, understanding.terms, limit, settings.rag_min_title_similarity
    )
    dense, model = await _dense(session, llm, filters, understanding, limit, request, result.notes, settings)

    arms = {"exact": exact, "lexical": lexical, "title": title, "dense": dense}
    result.arms = {name: [_candidate_dict(candidate) for candidate in found] for name, found in arms.items()}

    # --- 5. fusion ----------------------------------------------------------
    fused = _fuse(arms, settings)
    # The whole fused ordering is what the selection is made from; the reported
    # slice is the part anyone reads. Four arms of forty candidates each carry
    # their own rank, score and reason, and serialising all of it makes the
    # debug response an order of magnitude larger than the answer it explains.
    result.fused = [
        {
            "citation_id": chunk.citation_id,
            "score": round(score, 6),
            "contributions": contributions,
        }
        for chunk, score, contributions in fused[:_FUSION_REPORTED]
    ]

    kept = [item for item in fused if item[1] >= settings.rag_min_score]
    if fused and not kept:
        result.notes.append(
            f"{len(fused)} passage(s) matched but none reached the minimum fused score of "
            f"{settings.rag_min_score}. Nothing is returned rather than the best of a weak field."
        )

    # --- 6. rerank and select ----------------------------------------------
    top_k = request.top_k or settings.rag_top_k
    use_rerank = settings.rag_rerank_enabled if request.rerank is None else request.rerank
    reranked: dict[str, float] = {}
    if use_rerank and kept:
        head = kept[: settings.rag_rerank_top_k]
        scores = await reranking.rerank(
            llm,
            understanding.text,
            [(chunk.citation_id, chunk.text) for chunk, _, _ in head],
            case_id=request.case_id,
        )
        reranked = {item.citation_id: item.score for item in scores}
        if not scores:
            result.notes.append("Reranking was requested but returned nothing, so the fused ordering stands.")
        else:
            kept = (
                sorted(
                    head,
                    key=lambda item: (reranked.get(item[0].citation_id, 0.0), item[1]),
                    reverse=True,
                )
                + kept[settings.rag_rerank_top_k :]
            )

    result.evidence = [
        _evidence(chunk, score, contributions, reranked.get(chunk.citation_id))
        for chunk, score, contributions in kept[:top_k]
    ]
    if not result.evidence:
        result.notes.append(
            "No sufficiently relevant regulatory provision was found for this question in the "
            "documents that were in scope."
        )
    result.diagnostics = _diagnostics(started, settings, model, len(fused))
    result.diagnostics["reranked"] = bool(reranked)
    return result


async def _languages(session: AsyncSession, request: Request, notes: list[str]) -> tuple[str, ...]:
    """Which language texts to search.

    A preference is honoured when the corpus holds that language and reported
    when it does not. Returning nothing because the question was asked in
    English about an Arabic-only corpus would be the wrong answer: the Arabic
    text is the law, and it is what the question is about.
    """
    if not request.preferred_language:
        return ()
    available = {version.language for version in await indexing.all_versions(session)}
    if request.preferred_language in available:
        return (request.preferred_language,)

    notes.append(
        f"No text in '{request.preferred_language}' is loaded; the corpus holds "
        f"{', '.join(sorted(available)) or 'nothing'}. The passages returned are in the language "
        "the instrument is published in, which is the text that governs - but they are not a "
        "translation of the question, and nothing here translates them."
    )
    return ()


async def _dense(
    session: AsyncSession,
    llm: LLMService,
    filters: indexing.Filters,
    understanding: query.Understanding,
    limit: int,
    request: Request,
    notes: list[str],
    settings: RagSettings,
) -> tuple[list[indexing.Candidate], str]:
    """The vector arm, or an explained absence."""
    model = embeddings.configured_model(llm)
    if not llm.embeddings_are_representative:
        notes.append(
            "The configured embedding model does not measure meaning - it is the offline "
            "stand-in, whose vectors are derived from a hash of the words - so the meaning-based "
            "arm was not run. Naming an article and matching the wording still work; a question "
            "phrased in words the instrument does not use, or in a language it is not written in, "
            "will not be answered. Configure a multilingual embedding model to close that gap."
        )
        return [], model
    counts = await indexing.embedded_counts(session)
    if counts.get(model, 0) == 0:
        notes.append(embeddings.unavailable_message(model, counts))
        return [], model

    try:
        embedded = await embeddings.embed(
            llm, [understanding.text], purpose="rag_retrieve", case_id=request.case_id
        )
    except Exception as error:  # noqa: BLE001 - a failed arm is reported, not fatal
        notes.append(
            f"The question could not be embedded ({type(error).__name__}), so the meaning-based "
            "arm did not run. Exact and wording-based matches below are unaffected."
        )
        return [], model

    if not embedded.vectors:
        return [], model
    return (
        await indexing.dense(
            session,
            filters,
            embedded.vectors[0],
            model,
            limit,
            settings.rag_min_dense_similarity,
        ),
        model,
    )


def _fuse(
    arms: dict[str, list[indexing.Candidate]], settings: RagSettings
) -> list[tuple[RegulatoryChunk, float, dict]]:
    """Reciprocal rank fusion, weighted per arm, with an authority tie-break.

    Rank-based because the arms have no common unit. The authority bonus is a
    tie-break and never a filter: guidance frequently answers the question, it
    just does not outrank the instrument it explains.
    """
    weights = settings.fusion_weights
    scores: dict[str, float] = {}
    chunks: dict[str, RegulatoryChunk] = {}
    contributions: dict[str, dict] = {}

    for arm, candidates in arms.items():
        weight = weights.get(arm, 1.0)
        for candidate in candidates:
            key = candidate.chunk.citation_id
            chunks[key] = candidate.chunk
            increment = weight / (settings.rag_fusion_k + candidate.rank)
            scores[key] = scores.get(key, 0.0) + increment
            contributions.setdefault(key, {})[arm] = {
                "rank": candidate.rank,
                "score": round(candidate.score, 6),
                "contribution": round(increment, 6),
                "reason": candidate.reason,
            }

    for key, chunk in chunks.items():
        rank = _authority_rank(chunk)
        # Normalised so the bonus is a nudge inside the fused scale, not a
        # second ranking laid over the first.
        scores[key] += (
            settings.rag_authority_bonus * (100 - min(rank, 100)) / 100 * (1.0 / settings.rag_fusion_k)
        )
        contributions[key]["authority"] = {"rank": rank}

    ordered = sorted(scores.items(), key=lambda item: item[1], reverse=True)
    return [(chunks[key], score, contributions[key]) for key, score in ordered]


def _authority_rank(chunk: RegulatoryChunk) -> int:
    try:
        return int(chunk.version.document.authority_rank)
    except Exception:  # noqa: BLE001 - an unloadable relation must not rank anything
        return 100


def _candidate_dict(candidate: indexing.Candidate) -> dict:
    chunk = candidate.chunk
    return {
        "citation_id": chunk.citation_id,
        "article": chunk.article_label,
        "article_number": chunk.article_number,
        "paragraph": chunk.paragraph_number,
        "rank": candidate.rank,
        "score": round(candidate.score, 6),
        "reason": candidate.reason,
        "pages": [chunk.page_start, chunk.page_end],
        "excerpt": chunk.text[:220],
    }


def _evidence(chunk: RegulatoryChunk, score: float, contributions: dict, reranked: float | None) -> Evidence:
    from . import citations

    version = chunk.version
    document = version.document
    return Evidence(
        citation_id=chunk.citation_id,
        canonical_provision_id=chunk.canonical_provision_id,
        document_code=document.code,
        document_title=document.title,
        document_type=document.document_type,
        authority=document.authority,
        authority_rank=document.authority_rank,
        version=version.version,
        language=version.language,
        effective_from=version.effective_from,
        effective_to=version.effective_to,
        status=version.status,
        chapter_number=chunk.chapter_number,
        chapter_title=chunk.chapter_title,
        article_number=chunk.article_number,
        article_label=chunk.article_label,
        article_title=chunk.article_title,
        paragraph_number=chunk.paragraph_number,
        subparagraph_number=chunk.subparagraph_number,
        page_start=chunk.page_start,
        page_end=chunk.page_end,
        text=chunk.text,
        reference=citations.reference(
            document.short_title or document.title,
            article_label=chunk.article_label,
            article_number=chunk.article_number,
            paragraph=chunk.paragraph_number,
            subparagraph=chunk.subparagraph_number,
        ),
        retrieval_score=score,
        reranking_score=reranked,
        arms=tuple(key for key in contributions if key != "authority"),
        per_arm=contributions,
        in_annex=chunk.in_annex,
    )


def _diagnostics(started: float, settings: RagSettings, model: str, fused: int) -> dict:
    return {
        "embedding_model": model,
        "fused_candidates": fused,
        "latency_ms": int((time.perf_counter() - started) * 1000),
        "configuration": settings.describe(),
    }
