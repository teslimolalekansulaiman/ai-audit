"""Regulatory retrieval for audit flags.

Passages are retrieved from an ingested corpus through the RAG pipeline. When no
corpus is loaded, the tab says so - the assistant is never asked to recall
regulation from memory, because a fabricated article number is worse than none.
"""

from ..ai.rag import Document, InMemoryVectorStore, RagPipeline
from ..demo.corpus import CORPUS_NAME, DEMO_PASSAGES
from ..llm import LLMService
from .enums import Applicability

_store: InMemoryVectorStore | None = None
_corpus_name: str | None = None


def corpus_loaded() -> bool:
    return _store is not None and len(_store) > 0


def corpus_name() -> str | None:
    return _corpus_name


async def load_demo_corpus(llm: LLMService) -> int:
    """Ingests the demo corpus. Replace with the real corpus loader."""
    global _store, _corpus_name
    store = InMemoryVectorStore()
    pipeline = RagPipeline(llm, store)
    documents = [
        Document(
            id=f"demo-{index}",
            text=f"{passage['article']}. {passage['tags']}. {passage['text']}",
            source=f"{passage['document']} — {passage['article']}",
        )
        for index, passage in enumerate(DEMO_PASSAGES)
    ]
    chunks = await pipeline.ingest(documents)
    _store, _corpus_name = store, CORPUS_NAME
    return chunks


async def retrieve_for_tags(llm: LLMService, tags: tuple[str, ...], *, limit: int = 2) -> list[dict]:
    """Passages relevant to a flag's regulatory tags, or nothing if no corpus."""
    if not corpus_loaded() or not tags:
        return []
    pipeline = RagPipeline(llm, _store)
    retrieved = await pipeline.retrieve(" ".join(tags), limit=limit)
    return [
        {
            "source_document": item.chunk.source.split(" — ")[0],
            "article": item.chunk.source.split(" — ")[-1],
            "extract": item.chunk.text[:400],
            "score": item.score,
            # Retrieval establishes relevance, never that a condition is met.
            "applicability": Applicability.POTENTIALLY_APPLICABLE,
        }
        for item in retrieved
    ]
