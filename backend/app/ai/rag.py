"""Regulatory RAG.

The stages - ingestion, chunking, embedding, storage, retrieval, generation -
are separated so none of them is tied to a provider. Embedding and generation
resolve through two independent roles:

    ModelRole.EMBEDDING       builds and queries the corpus
    ModelRole.RAG_GENERATION  writes the answer

so the generation model can be repointed freely without touching the knowledge
base. The embedding model cannot: the stored vectors only mean anything under
the model that produced them. That dependency is made explicit rather than left
to fail silently - the corpus records its embedding binding and
:class:`EmbeddingConfigurationChanged` is raised if the configuration moves
underneath it.

The in-memory store here is the PoC implementation. Swapping it for pgvector
means implementing :class:`VectorStore`; nothing else changes.
"""

from dataclasses import dataclass, field
from typing import Protocol

from ..llm import CallContext, LLMService, ModelRole
from . import prompts


class EmbeddingConfigurationChanged(RuntimeError):
    """The corpus was embedded with a different model than is now configured."""


@dataclass(frozen=True, slots=True)
class Document:
    id: str
    text: str
    #: Citable origin, e.g. "VAT Implementing Regulation Art. 47".
    source: str


@dataclass(frozen=True, slots=True)
class Chunk:
    id: str
    document_id: str
    source: str
    text: str
    position: int


@dataclass(frozen=True, slots=True)
class RetrievedChunk:
    chunk: Chunk
    score: float


@dataclass(frozen=True, slots=True)
class EmbeddingBinding:
    """Identifies the embedding configuration a corpus was built under."""

    model: str
    dimensions: int


@dataclass(frozen=True, slots=True)
class RagAnswer:
    text: str
    sources: tuple[str, ...]


def chunk_text(text: str, *, size: int = 800, overlap: int = 100) -> list[str]:
    """Splits on a character window with overlap, so a rule spanning a boundary
    still appears whole in at least one chunk."""
    if size <= 0:
        raise ValueError("chunk size must be positive")
    if overlap >= size:
        raise ValueError("chunk overlap must be smaller than the chunk size")

    cleaned = " ".join(text.split())
    if not cleaned:
        return []

    chunks: list[str] = []
    start = 0
    while start < len(cleaned):
        chunks.append(cleaned[start : start + size])
        if start + size >= len(cleaned):
            break
        start += size - overlap
    return chunks


class VectorStore(Protocol):
    def binding(self) -> EmbeddingBinding | None: ...
    def bind(self, binding: EmbeddingBinding) -> None: ...
    def add(self, chunks: list[Chunk], vectors: list[tuple[float, ...]]) -> None: ...
    def search(self, vector: tuple[float, ...], limit: int) -> list[RetrievedChunk]: ...
    def clear(self) -> None: ...


@dataclass
class InMemoryVectorStore:
    """PoC store. Production target is pgvector in the same database."""

    _binding: EmbeddingBinding | None = None
    _rows: list[tuple[Chunk, tuple[float, ...]]] = field(default_factory=list)

    def binding(self) -> EmbeddingBinding | None:
        return self._binding

    def bind(self, binding: EmbeddingBinding) -> None:
        self._binding = binding

    def add(self, chunks: list[Chunk], vectors: list[tuple[float, ...]]) -> None:
        self._rows.extend(zip(chunks, vectors, strict=True))

    def search(self, vector: tuple[float, ...], limit: int) -> list[RetrievedChunk]:
        scored = [RetrievedChunk(chunk, _cosine(vector, stored)) for chunk, stored in self._rows]
        scored.sort(key=lambda item: item.score, reverse=True)
        return scored[:limit]

    def clear(self) -> None:
        self._rows.clear()
        self._binding = None

    def __len__(self) -> int:
        return len(self._rows)


def _cosine(left: tuple[float, ...], right: tuple[float, ...]) -> float:
    if len(left) != len(right):
        return 0.0
    dot = sum(a * b for a, b in zip(left, right, strict=True))
    left_norm = sum(a * a for a in left) ** 0.5
    right_norm = sum(b * b for b in right) ** 0.5
    return dot / (left_norm * right_norm) if left_norm and right_norm else 0.0


class RagPipeline:
    def __init__(
        self,
        llm: LLMService,
        store: VectorStore | None = None,
        *,
        chunk_size: int = 800,
        chunk_overlap: int = 100,
    ) -> None:
        self._llm = llm
        # `is None`, not `or`: InMemoryVectorStore defines __len__, so an empty
        # store is falsy and `or` would silently discard the caller's store.
        self._store = InMemoryVectorStore() if store is None else store
        self._chunk_size = chunk_size
        self._chunk_overlap = chunk_overlap

    @property
    def store(self) -> VectorStore:
        return self._store

    def _current_binding(self, dimensions: int) -> EmbeddingBinding:
        return EmbeddingBinding(self._llm.model_for(ModelRole.EMBEDDING).model, dimensions)

    def _ensure_binding(self, dimensions: int) -> None:
        """Refuses to mix vectors from two different embedding models."""
        current = self._current_binding(dimensions)
        existing = self._store.binding()
        if existing is None:
            self._store.bind(current)
            return
        if existing != current:
            raise EmbeddingConfigurationChanged(
                f"The knowledge base was embedded with '{existing.model}' at {existing.dimensions} "
                f"dimensions, but EMBEDDING_MODEL now resolves to '{current.model}' at "
                f"{current.dimensions}. Embeddings are not comparable across models: re-ingest the "
                "corpus, or restore the previous embedding configuration. Changing "
                "RAG_GENERATION_MODEL alone does not require this."
            )

    async def ingest(self, documents: list[Document], *, case_id: str | None = None) -> int:
        """Chunks, embeds and stores documents. Returns the chunk count."""
        chunks: list[Chunk] = []
        for document in documents:
            for position, piece in enumerate(
                chunk_text(document.text, size=self._chunk_size, overlap=self._chunk_overlap)
            ):
                chunks.append(
                    Chunk(
                        id=f"{document.id}#{position}",
                        document_id=document.id,
                        source=document.source,
                        text=piece,
                        position=position,
                    )
                )
        if not chunks:
            return 0

        embeddings = await self._llm.embed(
            texts=[chunk.text for chunk in chunks],
            context=CallContext(agent="rag_ingest", case_id=case_id),
        )
        self._ensure_binding(embeddings.dimensions)
        self._store.add(chunks, list(embeddings.vectors))
        return len(chunks)

    async def retrieve(
        self, query: str, *, limit: int = 4, case_id: str | None = None
    ) -> list[RetrievedChunk]:
        embeddings = await self._llm.embed(
            texts=[query], context=CallContext(agent="rag_retrieve", case_id=case_id)
        )
        self._ensure_binding(embeddings.dimensions)
        return self._store.search(embeddings.vectors[0], limit)

    async def generate(self, question: str, *, limit: int = 4, case_id: str | None = None) -> RagAnswer:
        """Retrieves, then answers with the generation model, citing sources."""
        retrieved = await self.retrieve(question, limit=limit, case_id=case_id)
        context_block = "\n\n".join(f"[{item.chunk.source}] {item.chunk.text}" for item in retrieved)
        sources = tuple(dict.fromkeys(item.chunk.source for item in retrieved))

        result = await self._llm.complete(
            role=ModelRole.RAG_GENERATION,
            messages=prompts.REGULATORY_RAG.render(question=question, context=context_block),
            context=CallContext(
                agent="regulatory_rag",
                case_id=case_id,
                prompt_version=prompts.REGULATORY_RAG.version,
                retrieval_sources=sources,
            ),
        )
        return RagAnswer(text=result.text, sources=sources)


class RegulatoryRagAgent:
    """Answers regulatory questions from the ingested corpus, with citations.

    Thin by design: :class:`RagPipeline` already owns the role selection and the
    tracing, so this is the named entry point audit workflows call.
    """

    name = "regulatory_rag"
    role = ModelRole.RAG_GENERATION

    def __init__(self, pipeline: RagPipeline) -> None:
        self._pipeline = pipeline

    async def run(self, *, question: str, case_id: str | None = None, limit: int = 4) -> RagAnswer:
        return await self._pipeline.generate(question, limit=limit, case_id=case_id)
