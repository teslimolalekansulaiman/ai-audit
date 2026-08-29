"""Persistence and the three ways the index is queried.

Everything that touches the corpus tables is here, so the retrieval pipeline
above reads as stages rather than as SQL. The three query shapes correspond to
the three ways a legal question can be answered from an index, and they are
kept separate because they fail differently:

*Exact* - "what does Article 50 say". Not a similarity problem. The index knows
the answer, and returning the nearest vector to the word "fifty" instead would
be a bug dressed as a ranking.

*Lexical* - the terms the regulation itself uses. Full-text search over the
folded Arabic, which is what finds a provision by the phrase a drafter wrote
rather than by what a model thinks it means.

*Dense* - the meaning. What finds the provision about supporting documentation
when the question said "receipts".

None of them is trusted alone, and all three run under the same metadata
filters, so a version restriction is not something one arm can quietly ignore.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field

from sqlalchemy import Select, and_, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from .models import (
    RegulatoryChunk,
    RegulatoryCrossReference,
    RegulatoryDocument,
    RegulatoryDocumentVersion,
    RegulatoryEmbedding,
    RegulatoryProvision,
)


@dataclass(frozen=True, slots=True)
class Filters:
    """What a query is allowed to see.

    Applied identically to every arm. A filter one arm honours and another does
    not is worse than no filter: the result set looks restricted and is not.
    """

    version_ids: tuple[uuid.UUID, ...] = ()
    languages: tuple[str, ...] = ()
    document_codes: tuple[str, ...] = ()
    document_types: tuple[str, ...] = ()
    article_numbers: tuple[int, ...] = ()
    include_annex: bool = False

    def describe(self) -> dict[str, object]:
        return {
            "version_ids": [str(v) for v in self.version_ids],
            "languages": list(self.languages),
            "document_codes": list(self.document_codes),
            "document_types": list(self.document_types),
            "article_numbers": list(self.article_numbers),
            "include_annex": self.include_annex,
        }


@dataclass(slots=True)
class Candidate:
    """One chunk a retrieval arm returned, with that arm's own score."""

    chunk: RegulatoryChunk
    arm: str
    #: The arm's raw score, on that arm's own scale. Never compared across arms
    #: directly - fusion works on ranks, because a cosine similarity and a
    #: ts_rank_cd have no common unit.
    score: float
    rank: int
    #: Why this arm returned it, in words an auditor can read.
    reason: str = ""
    extra: dict = field(default_factory=dict)


def _scope(query: Select, filters: Filters) -> Select:
    query = query.join(
        RegulatoryDocumentVersion, RegulatoryChunk.version_id == RegulatoryDocumentVersion.id
    ).join(RegulatoryDocument, RegulatoryDocumentVersion.document_id == RegulatoryDocument.id)

    query = query.where(RegulatoryChunk.indexed.is_(True))
    if not filters.include_annex:
        query = query.where(RegulatoryChunk.in_annex.is_(False))
    if filters.version_ids:
        query = query.where(RegulatoryChunk.version_id.in_(filters.version_ids))
    if filters.languages:
        query = query.where(RegulatoryDocumentVersion.language.in_(filters.languages))
    if filters.document_codes:
        query = query.where(RegulatoryDocument.code.in_(filters.document_codes))
    if filters.document_types:
        query = query.where(RegulatoryDocument.document_type.in_(filters.document_types))
    if filters.article_numbers:
        query = query.where(RegulatoryChunk.article_number.in_(filters.article_numbers))
    return query


# --------------------------------------------------------------------- exact
async def exact_article(
    session: AsyncSession, filters: Filters, articles: tuple[int, ...], limit: int
) -> list[Candidate]:
    """Every indexed piece of the named articles, in document order.

    "What does Article 50 say" has an answer the index holds. Answering it by
    similarity would be a category error - and the one an auditor would notice
    first, because they can check it.
    """
    if not articles:
        return []
    query = _scope(select(RegulatoryChunk), filters).where(RegulatoryChunk.article_number.in_(articles))
    query = query.order_by(RegulatoryChunk.article_number, RegulatoryChunk.position).limit(limit)
    rows = (await session.execute(query)).scalars().unique().all()
    return [
        Candidate(
            chunk=chunk,
            arm="exact",
            score=1.0,
            rank=index + 1,
            reason=f"The query names Article {chunk.article_number}.",
        )
        for index, chunk in enumerate(rows)
    ]


async def by_citation_ids(session: AsyncSession, citation_ids: list[str]) -> list[RegulatoryChunk]:
    if not citation_ids:
        return []
    query = select(RegulatoryChunk).where(RegulatoryChunk.citation_id.in_(citation_ids))
    return list((await session.execute(query)).scalars().unique().all())


# ------------------------------------------------------------------- lexical
#: Tokens this short carry no lexical signal in either language and match
#: everything, so they are dropped before the query is built.
_MIN_TOKEN = 2

#: Only word characters reach the tsquery. The terms have already been folded
#: by app.rag.text; this is what keeps a question mark or a stray bracket from
#: becoming tsquery syntax.
_TOKEN = re.compile(r"\w+", re.UNICODE)


def tsquery_terms(terms: str) -> str:
    """The query string, as an OR of the question's terms.

    Any term, not every term. ``plainto_tsquery`` joins with AND, which for a
    natural-language question means one word the drafter did not happen to use
    - "ما هي متطلبات الفاتورة الضريبية" contains two - reduces the result set
    to nothing. Ranking is what separates the passage that matches four terms
    from the one that matches one, and it can only do that if both are
    returned.
    """
    tokens = [token for token in _TOKEN.findall(terms) if len(token) >= _MIN_TOKEN]
    return " | ".join(dict.fromkeys(tokens))


#: However common everything is, this many of the rarest terms are kept, so a
#: question made entirely of common words still searches for something.
_MIN_TERMS_KEPT = 2


async def selective_terms(
    session: AsyncSession, tokens: list[str], ceiling_share: float
) -> tuple[list[str], list[str]]:
    """Splits the query's terms into the discriminating ones and the rest.

    Returns ``(kept, dropped)``. The dropped ones are reported rather than
    silently removed: a question that lost most of its words to this is a
    question the corpus could not narrow, and the person reading a thin result
    set should be able to see that is why.
    """
    if not tokens:
        return [], []

    total = (
        await session.execute(
            select(func.count()).select_from(RegulatoryChunk).where(RegulatoryChunk.indexed.is_(True))
        )
    ).scalar_one()
    if not total:
        return tokens, []

    counts = (
        await session.execute(
            text(
                "SELECT t.token, count(c.id) AS df "
                "FROM unnest(CAST(:tokens AS text[])) AS t(token) "
                "LEFT JOIN regulatory_chunks c "
                "  ON c.indexed AND c.search_vector @@ to_tsquery('simple', t.token) "
                "GROUP BY t.token"
            ),
            {"tokens": tokens},
        )
    ).all()

    frequency = {token: int(df) for token, df in counts}
    ceiling = total * ceiling_share
    kept = [token for token in tokens if frequency.get(token, 0) <= ceiling]
    dropped = [token for token in tokens if token not in kept]

    if not kept:
        rarest = sorted(tokens, key=lambda token: frequency.get(token, 0))[:_MIN_TERMS_KEPT]
        kept = [token for token in tokens if token in rarest]
        dropped = [token for token in tokens if token not in kept]
    return kept, dropped


async def lexical(
    session: AsyncSession, filters: Filters, terms: str, limit: int, ceiling_share: float
) -> list[Candidate]:
    """Full-text search over the folded text.

    ``ts_rank_cd`` rather than ``ts_rank``: cover density rewards a passage
    where the query's terms appear near each other, which in legal text is the
    difference between the provision about a thing and a provision that
    mentions it in passing.
    """
    tokens = [token for token in _TOKEN.findall(terms) if len(token) >= _MIN_TOKEN]
    kept, dropped = await selective_terms(session, list(dict.fromkeys(tokens)), ceiling_share)
    expression = " | ".join(kept)
    if not expression:
        return []
    query_expression = func.to_tsquery("simple", expression)
    # {D, C, B, A}: a term in the article's heading counts for ten times what
    # the same term counts for in its body.
    rank = func.ts_rank_cd(
        text("'{0.1, 0.2, 0.4, 1.0}'::float4[]"),
        text("regulatory_chunks.search_vector"),
        query_expression,
    )

    query = _scope(select(RegulatoryChunk, rank.label("rank")), filters).where(
        text("regulatory_chunks.search_vector @@ to_tsquery('simple', :terms)")
    )
    query = query.params(terms=expression).order_by(rank.desc()).limit(limit)

    rows = (await session.execute(query)).unique().all()
    note = f" Terms too common in this corpus to narrow anything were dropped: {dropped}." if dropped else ""
    return [
        Candidate(
            chunk=chunk,
            arm="lexical",
            score=float(score or 0.0),
            rank=index + 1,
            reason=f"Matches the wording of the query ({', '.join(kept)}).{note}",
        )
        for index, (chunk, score) in enumerate(rows)
    ]


async def heading_similarity(
    session: AsyncSession, filters: Filters, terms: str, limit: int, floor: float
) -> list[Candidate]:
    """Matches the question against the article's own title, fuzzily.

    The arm that answers "which provision is this question *about*". Arabic
    forms plurals by reshaping the word - فاتورة becomes فواتير - so a question
    about "the tax invoice" shares no token with the article headed "Tax
    Invoices", and both the lexical arm and any stemmer light enough to be safe
    will miss it. Trigram similarity does not care.

    Scoped to the heading rather than the body on purpose: run over the text it
    would match everything that mentions the subject in passing, which is what
    the lexical arm is for.
    """
    if not terms.strip():
        return []
    # word_similarity, not similarity: the question is whether the title turns
    # up somewhere in the question, not whether the two strings are alike. A
    # six-word question and a two-word title are never alike, and the title is
    # still what the question is about.
    similarity = func.word_similarity(RegulatoryChunk.search_title, terms)
    query = (
        _scope(select(RegulatoryChunk, similarity.label("similarity")), filters)
        .where(RegulatoryChunk.search_title != "")
        .where(similarity >= floor)
        .order_by(similarity.desc())
        .limit(limit)
    )
    rows = (await session.execute(query)).unique().all()
    return [
        Candidate(
            chunk=chunk,
            arm="title",
            score=float(score or 0.0),
            rank=index + 1,
            reason=f"The article's title is close to the question ({float(score or 0):.2f}).",
        )
        for index, (chunk, score) in enumerate(rows)
    ]


# --------------------------------------------------------------------- dense
async def dense(
    session: AsyncSession,
    filters: Filters,
    vector: tuple[float, ...],
    model: str,
    limit: int,
    floor: float,
) -> list[Candidate]:
    """Vector similarity, restricted to the configured embedding model.

    The floor is what lets the corpus say nothing. Without it this arm returns
    its quota for every query - the nearest vectors always exist - and a
    question the instruments do not answer comes back with five passages that
    are merely less far away than the others.
    """
    if not vector:
        return []
    distance = RegulatoryEmbedding.embedding.cosine_distance(list(vector))
    query = (
        _scope(select(RegulatoryChunk, distance.label("distance")), filters)
        .join(RegulatoryEmbedding, RegulatoryEmbedding.chunk_id == RegulatoryChunk.id)
        .where(RegulatoryEmbedding.model == model)
        .where(distance <= 1.0 - floor)
        .order_by(distance)
        .limit(limit)
    )
    rows = (await session.execute(query)).unique().all()
    return [
        Candidate(
            chunk=chunk,
            arm="dense",
            score=1.0 - float(value),
            rank=index + 1,
            reason="Close in meaning to the query.",
        )
        for index, (chunk, value) in enumerate(rows)
    ]


async def embedded_counts(session: AsyncSession) -> dict[str, int]:
    """How many chunks are embedded under each model the corpus has seen."""
    rows = (
        await session.execute(
            select(RegulatoryEmbedding.model, func.count()).group_by(RegulatoryEmbedding.model)
        )
    ).all()
    return {model: int(count) for model, count in rows}


async def chunks_missing_embeddings(
    session: AsyncSession, model: str, *, limit: int | None = None
) -> list[RegulatoryChunk]:
    """Indexed chunks with no vector under ``model``."""
    embedded = select(RegulatoryEmbedding.chunk_id).where(RegulatoryEmbedding.model == model)
    query = (
        select(RegulatoryChunk)
        .where(RegulatoryChunk.indexed.is_(True))
        .where(RegulatoryChunk.id.not_in(embedded))
        .order_by(RegulatoryChunk.version_id, RegulatoryChunk.position)
    )
    if limit is not None:
        query = query.limit(limit)
    return list((await session.execute(query)).scalars().unique().all())


# -------------------------------------------------------------------- lookup
async def parent_of(session: AsyncSession, chunk: RegulatoryChunk) -> RegulatoryChunk | None:
    if chunk.parent_chunk_id is None:
        return None
    return await session.get(RegulatoryChunk, chunk.parent_chunk_id)


async def whole_articles(
    session: AsyncSession, version_ids: Sequence[uuid.UUID], *, include_annex: bool = False
) -> list[RegulatoryChunk]:
    """Every article of the named versions, one chunk each, in reading order.

    The sweep needs the corpus as a *list to work through* rather than as
    something to search, which is the opposite of every other query here. An
    article the retriever would never surface for any question the case raises
    is exactly the one worth screening deliberately: nobody thought to ask.

    Annex material is excluded by default. It is the amendment-history tables,
    where a superseded wording sits beside the one that replaced it, and
    screening a repealed clause as though it were in force is the version error
    this whole layer exists to prevent.
    """
    if not version_ids:
        return []
    query = (
        select(RegulatoryChunk)
        .where(RegulatoryChunk.version_id.in_(list(version_ids)))
        .where(RegulatoryChunk.chunk_type == "ARTICLE")
        .where(RegulatoryChunk.article_number.isnot(None))
        .order_by(RegulatoryChunk.version_id, RegulatoryChunk.position)
    )
    if not include_annex:
        query = query.where(RegulatoryChunk.in_annex.is_(False))
    return list((await session.execute(query)).scalars().unique().all())


async def article_chunks(
    session: AsyncSession, version_id: uuid.UUID, article_number: int
) -> list[RegulatoryChunk]:
    query = (
        select(RegulatoryChunk)
        .where(RegulatoryChunk.version_id == version_id)
        .where(RegulatoryChunk.article_number == article_number)
        .order_by(RegulatoryChunk.position)
    )
    return list((await session.execute(query)).scalars().unique().all())


async def provisions_for(
    session: AsyncSession, version_id: uuid.UUID, *, article_number: int | None = None
) -> list[RegulatoryProvision]:
    query = select(RegulatoryProvision).where(RegulatoryProvision.version_id == version_id)
    if article_number is not None:
        query = query.where(RegulatoryProvision.article_number == article_number)
    return list((await session.execute(query.order_by(RegulatoryProvision.position))).scalars().all())


async def cross_references(
    session: AsyncSession, chunk_ids: list[uuid.UUID]
) -> list[RegulatoryCrossReference]:
    if not chunk_ids:
        return []
    query = select(RegulatoryCrossReference).where(RegulatoryCrossReference.chunk_id.in_(chunk_ids))
    return list((await session.execute(query)).scalars().all())


async def versions_in_force(
    session: AsyncSession,
    *,
    on_or_after=None,
    on_or_before=None,
    languages: tuple[str, ...] = (),
    document_codes: tuple[str, ...] = (),
) -> list[RegulatoryDocumentVersion]:
    """Versions whose effective window overlaps the given period.

    A null bound means unknown, not unbounded, and is treated as overlapping so
    the version resolver can see it and report the uncertainty rather than
    silently excluding a version that may well be the applicable one.
    """
    query = select(RegulatoryDocumentVersion).join(RegulatoryDocument)
    if languages:
        query = query.where(RegulatoryDocumentVersion.language.in_(languages))
    if document_codes:
        query = query.where(RegulatoryDocument.code.in_(document_codes))
    if on_or_before is not None:
        query = query.where(
            or_(
                RegulatoryDocumentVersion.effective_from.is_(None),
                RegulatoryDocumentVersion.effective_from <= on_or_before,
            )
        )
    if on_or_after is not None:
        query = query.where(
            or_(
                RegulatoryDocumentVersion.effective_to.is_(None),
                RegulatoryDocumentVersion.effective_to >= on_or_after,
            )
        )
    return list((await session.execute(query)).scalars().unique().all())


async def all_versions(session: AsyncSession) -> list[RegulatoryDocumentVersion]:
    query = (
        select(RegulatoryDocumentVersion)
        .join(RegulatoryDocument)
        .order_by(
            RegulatoryDocument.code, RegulatoryDocumentVersion.language, RegulatoryDocumentVersion.version
        )
    )
    return list((await session.execute(query)).scalars().unique().all())


async def corpus_summary(session: AsyncSession) -> dict:
    """What is loaded, for the readiness endpoint and the ingestion report."""
    documents = (await session.execute(select(func.count()).select_from(RegulatoryDocument))).scalar_one()
    versions = (
        await session.execute(select(func.count()).select_from(RegulatoryDocumentVersion))
    ).scalar_one()
    chunks = (await session.execute(select(func.count()).select_from(RegulatoryChunk))).scalar_one()
    indexed = (
        await session.execute(
            select(func.count())
            .select_from(RegulatoryChunk)
            .where(and_(RegulatoryChunk.indexed.is_(True), RegulatoryChunk.in_annex.is_(False)))
        )
    ).scalar_one()
    articles = (
        await session.execute(
            select(func.count())
            .select_from(RegulatoryProvision)
            .where(RegulatoryProvision.level == "ARTICLE")
            .where(RegulatoryProvision.in_annex.is_(False))
        )
    ).scalar_one()
    languages = (await session.execute(select(RegulatoryDocumentVersion.language).distinct())).scalars().all()
    return {
        "documents": int(documents),
        "versions": int(versions),
        "articles": int(articles),
        "chunks": int(chunks),
        "retrievable_chunks": int(indexed),
        "languages": sorted(languages),
        "embeddings": await embedded_counts(session),
    }
