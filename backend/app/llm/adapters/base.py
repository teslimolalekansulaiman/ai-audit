"""The contract every adapter implements.

An adapter's whole job is to turn transport-neutral requests into whatever the
platform beneath it wants, and to turn failures into :class:`LLMRequestError`.
Nothing above this layer may see a provider type, SDK object or exception.
"""

from abc import ABC, abstractmethod

from ..types import CompletionRequest, CompletionResult, EmbeddingRequest, EmbeddingResult


class LLMAdapter(ABC):
    #: Stable identifier recorded in the audit trail.
    name: str = "adapter"

    @abstractmethod
    async def complete(self, request: CompletionRequest) -> CompletionResult: ...

    @abstractmethod
    async def embed(self, request: EmbeddingRequest) -> EmbeddingResult: ...
