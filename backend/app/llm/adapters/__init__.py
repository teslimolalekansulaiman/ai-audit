"""Adapter selection.

This function holds the *only* branch on target platform in the codebase.
Everything above :class:`~app.llm.service.LLMService` works against the
:class:`~app.llm.adapters.base.LLMAdapter` contract and cannot tell which
adapter is in use.
"""

from ..config import HumainProtocol, LLMSettings, LLMTarget
from .base import LLMAdapter
from .echo import EchoAdapter
from .humain import HumainNativeAdapter
from .litellm_adapter import LiteLLMAdapter

__all__ = ["LLMAdapter", "build_adapter"]


def build_adapter(settings: LLMSettings) -> LLMAdapter:
    if settings.llm_target is LLMTarget.ECHO:
        return EchoAdapter()

    endpoint = settings.endpoint()

    if settings.llm_target is LLMTarget.HUMAIN:
        # Path A: HUMAIN behind an OpenAI-compatible API, driven by LiteLLM with
        # a configured base URL and model id.
        if settings.humain_protocol is HumainProtocol.OPENAI:
            return LiteLLMAdapter(endpoint, name="humain-openai")
        # Path B: HUMAIN's own contract, isolated in its own adapter.
        return HumainNativeAdapter(endpoint)

    return LiteLLMAdapter(endpoint, name="openai-compatible")
