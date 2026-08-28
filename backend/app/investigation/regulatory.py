"""Regulatory retrieval for audit flags.

Passages are retrieved from an ingested corpus through the RAG pipeline. When no
corpus is loaded, the tab says so - the assistant is never asked to recall
regulation from memory, because a fabricated article number is worse than none.
"""

from ..ai.rag import Document, InMemoryVectorStore, RagPipeline
from ..demo.corpus import CORPUS_LANGUAGE, CORPUS_NAME, CORPUS_VERSION, DEMO_PASSAGES
from ..llm import LLMService
from .enums import Applicability

_store: InMemoryVectorStore | None = None
_corpus_name: str | None = None
_corpus_version: str = ""
_corpus_language: str = ""


def corpus_loaded() -> bool:
    return _store is not None and len(_store) > 0


def corpus_name() -> str | None:
    return _corpus_name


def corpus_version() -> str:
    """Which version of the corpus is bound. Empty when none is."""
    return _corpus_version


def corpus_language() -> str:
    """Which language of the text is bound. Empty when none is."""
    return _corpus_language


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
    global _corpus_version, _corpus_language
    _store, _corpus_name = store, CORPUS_NAME
    _corpus_version, _corpus_language = CORPUS_VERSION, CORPUS_LANGUAGE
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
            # §12's provenance. Carried from what was actually bound, so a
            # citation names the version and language it came from rather than
            # leaving a reader to assume the current one.
            "corpus_version": _corpus_version,
            "language": _corpus_language,
            # This corpus has no paragraph structure. Left empty rather than
            # numbered, because a paragraph reference nobody can follow is
            # worse than none.
            "paragraph": "",
        }
        for item in retrieved
    ]
