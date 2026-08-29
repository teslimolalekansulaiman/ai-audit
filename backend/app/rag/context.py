"""Building the package the reasoning model is given.

Two failures sit either side of this, and both produce answers that look fine:

*Too little.* A single retrieved sentence, stripped of the article it qualifies,
reads as a complete rule. "A tax invoice must be issued within fifteen days" is
not the rule if the paragraph above it says which supplies that applies to.

*Too much.* The whole regulation in the prompt buries the provision that
matters, costs tokens on every call, and makes the answer impossible to check -
nobody can tell which of eighty articles the model actually used.

So a retrieved part is expanded to the article it belongs to, the number of
articles is capped, and a long article is sent as the retrieved part plus its
heading rather than in full. Every block carries the identifier it must be
cited by, and the effective dates it applied between, because a model that is
handed an identifier does not need to compose one.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy.ext.asyncio import AsyncSession

from . import indexing
from .config import RagSettings, get_rag_settings
from .models import RegulatoryChunk
from .retrieval import Evidence, Result


@dataclass(slots=True)
class Block:
    """One passage as it appears in the prompt."""

    citation_id: str
    reference: str
    document_type: str
    language: str
    version: str
    effective: str
    text: str
    #: True when the article was expanded around the retrieved part.
    expanded: bool

    def render(self) -> str:
        return (
            f"[{self.citation_id}]\n"
            f"Source: {self.reference} ({self.document_type}, {self.language}, "
            f"version {self.version}, in force {self.effective})\n"
            f"{self.text}"
        )


@dataclass(slots=True)
class Package:
    blocks: list[Block] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def citation_ids(self) -> tuple[str, ...]:
        """The only identifiers an answer may use."""
        return tuple(block.citation_id for block in self.blocks)

    def render(self) -> str:
        return "\n\n---\n\n".join(block.render() for block in self.blocks)

    @property
    def characters(self) -> int:
        return sum(len(block.text) for block in self.blocks)

    def as_dict(self) -> dict:
        return {
            "citation_ids": list(self.citation_ids),
            "characters": self.characters,
            "notes": self.notes,
            "blocks": [
                {
                    "citation_id": block.citation_id,
                    "reference": block.reference,
                    "expanded": block.expanded,
                    "characters": len(block.text),
                }
                for block in self.blocks
            ],
        }


def _effective(evidence: Evidence) -> str:
    start = evidence.effective_from.isoformat() if evidence.effective_from else "date unrecorded"
    end = evidence.effective_to.isoformat() if evidence.effective_to else "the present"
    return f"{start} to {end}"


async def build(session: AsyncSession, result: Result, *, settings: RagSettings | None = None) -> Package:
    """Expands the retrieved passages into the context the model receives."""
    settings = settings or get_rag_settings()
    package = Package()
    seen_articles: set[tuple[str, int | None]] = set()

    for evidence in result.evidence:
        key = (evidence.document_code, evidence.article_number)
        if key in seen_articles:
            # The same article reached twice through two of its paragraphs. It
            # goes in once; sending it twice spends the budget on a repeat and
            # makes the model look at one provision as though it were two.
            continue
        if len(seen_articles) >= settings.rag_max_context_articles:
            package.notes.append(
                f"Retrieval returned more than {settings.rag_max_context_articles} articles; the "
                "rest are in the evidence list but were not put in front of the model."
            )
            break
        seen_articles.add(key)

        text, expanded = await _expand(session, evidence, settings)
        evidence.article_text = text if expanded else ""
        package.blocks.append(
            Block(
                citation_id=evidence.citation_id,
                reference=evidence.reference,
                document_type=evidence.document_type,
                language=evidence.language,
                version=evidence.version,
                effective=_effective(evidence),
                text=text,
                expanded=expanded,
            )
        )

    if not package.blocks:
        package.notes.append("Nothing was retrieved, so no regulatory context was assembled.")
    return package


async def _expand(session: AsyncSession, evidence: Evidence, settings: RagSettings) -> tuple[str, bool]:
    """The retrieved part, widened to its article where that fits."""
    chunks = await indexing.by_citation_ids(session, [evidence.citation_id])
    if not chunks:
        return evidence.text, False

    chunk = chunks[0]
    if chunk.parent_chunk_id is None:
        return evidence.text, False

    parent = await indexing.parent_of(session, chunk)
    if parent is None:
        return evidence.text, False

    if len(parent.text) <= settings.rag_max_article_chars:
        return parent.text, True

    # The article is longer than the budget. The retrieved part is sent with
    # the neighbouring parts around it, so the passage keeps the sentences that
    # qualify it without the whole article coming along.
    around = [chunk.text]
    if chunk.previous_chunk_id is not None:
        previous = await session.get(RegulatoryChunk, chunk.previous_chunk_id)
        if previous is not None:
            around.insert(0, previous.text)
    if chunk.next_chunk_id is not None:
        following = await session.get(RegulatoryChunk, chunk.next_chunk_id)
        if following is not None:
            around.append(following.text)
    return "\n\n".join(around), True
