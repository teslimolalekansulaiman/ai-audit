"""Adapter selection.

This function holds the *only* branch on target platform in the codebase.
Everything above :class:`~app.llm.service.LLMService` works against the
:class:`~app.llm.adapters.base.LLMAdapter` contract and cannot tell which
adapter is in use.
"""

from ..config import HumainProtocol, LLMSettings, LLMTarget
from .anthropic_adapter import AnthropicAdapter
from .base import LLMAdapter
from .echo import EchoAdapter
from .humain import HumainNativeAdapter
from .litellm_adapter import LiteLLMAdapter

__all__ = ["LLMAdapter", "build_adapter", "build_embedding_adapter"]


def build_adapter(settings: LLMSettings) -> LLMAdapter:
    if settings.llm_target is LLMTarget.ECHO:
        return EchoAdapter()

    endpoint = settings.endpoint()

    if settings.llm_target is LLMTarget.ANTHROPIC:
        return AnthropicAdapter(endpoint)

    if settings.llm_target is LLMTarget.HUMAIN:
        # Path A: HUMAIN behind an OpenAI-compatible API, driven by LiteLLM with
        # a configured base URL and model id.
        if settings.humain_protocol is HumainProtocol.OPENAI:
            return LiteLLMAdapter(endpoint, name="humain-openai")
        # Path B: HUMAIN's own contract, isolated in its own adapter.
        return HumainNativeAdapter(endpoint)

    return LiteLLMAdapter(endpoint, name="openai-compatible")


def build_embedding_adapter(settings: LLMSettings) -> LLMAdapter | None:
    """The adapter serving embeddings, or ``None`` to use the generation one.

    Embeddings and generation are separate deployment decisions: the corpus is
    bound to whichever model produced its vectors and cannot be re-pointed
    without re-ingestion, while the reasoning model can be changed at any time.
    Keeping the two selections apart is what makes that difference expressible.
    """
    if settings.embedding_target is None:
        return None
    if settings.embedding_target is LLMTarget.ECHO:
        return EchoAdapter()
    return LiteLLMAdapter(settings.embedding_endpoint(), name="embedding-openai-compatible")
