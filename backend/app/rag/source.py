"""The corpus, seen through the port the investigation already had.

:mod:`app.ai.regulation` defines what a regulation source is, and until now the
only implementation returned nothing - which was the correct answer while no
corpus existed, and had a designed consequence: findings carried no citation,
the guard rejected any the model produced anyway, and the report printed a
prompt for the auditor to fill.

This is the other implementation. Nothing above it changes: the investigator
still calls one tool, the guard still rejects a citation that was not returned,
the letter and the report still read the same fields. What changes is that the
tool now returns provisions from an ingested corpus instead of nothing.

The audit context travels into the search, because the investigator knows
things the query does not say - the period under audit above all. A provision
that was repealed before the period began is not the rule that governed it, and
the version resolver can only apply that if it is told the dates.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from sqlalchemy.ext.asyncio import AsyncSession

from ..ai.regulation import RegulationHit
from ..llm import LLMService
from . import indexing, retrieval
from .config import RagSettings, get_rag_settings


@dataclass(slots=True)
class CorpusRegulationSource:
    """A regulation source backed by the ingested corpus."""

    session: AsyncSession
    llm: LLMService
    #: Established when the source is built, because callers ask whether a
    #: source is configured synchronously and before any search.
    loaded: bool
    corpus: dict
    period_start: date | None = None
    period_end: date | None = None
    language: str = ""
    case_id: str | None = None
    settings: RagSettings | None = None

    @property
    def configured(self) -> bool:
        return self.loaded

    def describe(self) -> str:
        """A clause, for standing on its own or after "but"."""
        if not self.loaded:
            return "No regulatory corpus is loaded"
        return f"The regulatory corpus {self._holdings()}"

    def subject(self) -> str:
        """A noun phrase, for taking a verb - "... returned nothing".

        Separate from :meth:`describe` because that one is a clause when
        nothing is loaded, and a caller putting a verb after it produced "No
        regulatory corpus is loaded returned nothing for the questions this
        screen asks" on the one screen where an auditor reads it: the decision
        on a taxpayer who did not answer, on an installation with no corpus,
        which is every installation until somebody loads one.
        """
        if not self.loaded:
            return "No regulatory corpus"
        return f"The regulatory corpus {self._holdings()}"

    def _holdings(self) -> str:
        documents = self.corpus.get("documents", 0)
        articles = self.corpus.get("articles", 0)
        languages = ", ".join(self.corpus.get("languages", ())) or "unknown"
        return f"({documents} document(s), {articles} article(s), {languages})"

    async def search(self, query: str, *, top_k: int = 3) -> list[RegulationHit]:
        """Provisions relevant to ``query``, best first. May be empty."""
        if not self.loaded:
            return []

        result = await retrieval.search(
            self.session,
            self.llm,
            retrieval.Request(
                query=query,
                tax_period_start=self.period_start,
                tax_period_end=self.period_end,
                preferred_language=self.language,
                case_id=self.case_id,
                top_k=top_k,
            ),
            settings=self.settings or get_rag_settings(),
        )
        return [
            RegulationHit(
                # The reference an auditor reads, and the identifier a finding
                # must cite. Both come from the retrieval layer; neither is
                # composed by anything that could get it wrong.
                reference=item.reference,
                title=item.article_title or item.chapter_title,
                excerpt=item.text,
                source=item.document_title,
                score=item.retrieval_score,
                citation_id=item.citation_id,
                document_code=item.document_code,
                document_type=item.document_type,
                article=item.article_label,
                paragraph=item.paragraph_number,
                language=item.language,
                version=item.version,
                effective_from=item.effective_from.isoformat() if item.effective_from else "",
                effective_to=item.effective_to.isoformat() if item.effective_to else "",
                page_start=item.page_start,
                page_end=item.page_end,
            )
            for item in result.evidence
        ]


async def build(
    session: AsyncSession,
    llm: LLMService,
    *,
    period_start: date | None = None,
    period_end: date | None = None,
    language: str = "",
    case_id: str | None = None,
) -> CorpusRegulationSource:
    """A source bound to the corpus as it currently stands.

    Reports itself as unconfigured when nothing retrievable is loaded, which is
    what makes every capability above degrade to stating an issue without a
    citation rather than inventing one.
    """
    corpus = await indexing.corpus_summary(session)
    loaded = bool(corpus.get("retrievable_chunks"))
    return CorpusRegulationSource(
        session=session,
        llm=llm,
        loaded=loaded,
        corpus=corpus,
        period_start=period_start,
        period_end=period_end,
        language=language,
        case_id=case_id,
    )
