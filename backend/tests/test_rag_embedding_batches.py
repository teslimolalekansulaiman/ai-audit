"""What happens when a platform does not embed the batch it was sent.

Written after a corporate gateway answered HTTP 200 with a well-formed body
containing one vector, however many texts were sent - embedding the first input
and discarding the rest silently. The ingestion looked ordinary right up until
it stored a corpus one sixty-fourth the size it should have been.
"""

import asyncio
from dataclasses import dataclass

import pytest

from app.llm import ModelRole
from app.rag import embeddings


@dataclass
class _Result:
    vectors: tuple
    model: str = "test-embed"
    dimensions: int = 3


class _Platform:
    """An embedding platform that honours only the first `honours` inputs."""

    def __init__(self, honours: int, batch_size: int = 64, concurrency: int = 1):
        self.honours = honours
        self.embedding_batch_size = batch_size
        self.embedding_concurrency = concurrency
        self.calls: list[int] = []

    def model_for(self, role: ModelRole):
        return type("Spec", (), {"model": "test-embed"})()

    async def embed(self, *, texts, context):
        self.calls.append(len(texts))
        served = min(len(texts), self.honours)
        return _Result(tuple((0.1, 0.2, 0.3) for _ in range(served)))


class TestABatchThePlatformDoesNotHonour:
    def test_a_short_answer_stops_the_ingestion(self):
        # Not a truncated corpus, and not vectors paired with the wrong text.
        platform = _Platform(honours=1)
        with pytest.raises(embeddings.EmbeddingCountMismatch) as raised:
            asyncio.run(embeddings.embed(platform, ["a", "b", "c"], purpose="test"))
        assert "3 text(s) were sent" in str(raised.value)
        assert "LLM_EMBEDDING_BATCH_SIZE" in str(raised.value)

    def test_a_batch_size_the_platform_honours_succeeds(self):
        platform = _Platform(honours=1, batch_size=1)
        result = asyncio.run(embeddings.embed(platform, ["a", "b", "c"], purpose="test"))
        assert len(result.vectors) == 3
        assert platform.calls == [1, 1, 1]

    def test_every_text_gets_a_vector_and_the_order_holds(self):
        platform = _Platform(honours=64, batch_size=2, concurrency=4)
        texts = [f"chunk {n}" for n in range(7)]
        result = asyncio.run(embeddings.embed(platform, texts, purpose="test"))
        assert len(result.vectors) == len(texts)
        assert platform.calls == [2, 2, 2, 1]
