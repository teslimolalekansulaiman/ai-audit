"""LiteLLM-backed adapter.

Drives any host that speaks the OpenAI protocol, with the base URL, model id,
credentials, API version and headers all supplied by configuration. That covers
HUMAIN Path A (an OpenAI-compatible HUMAIN endpoint) and equally covers the
other providers used during development.

LiteLLM is imported lazily and referenced nowhere else in the codebase, so it
stays an implementation detail: swapping it out means editing this file only.
"""

import json
from typing import Any

from ..config import EndpointConfig
from ..errors import LLMConfigurationError, LLMRequestError
from ..types import (
    CompletionRequest,
    CompletionResult,
    EmbeddingRequest,
    EmbeddingResult,
    Message,
    Role,
    TokenUsage,
    ToolRequest,
)
from .base import LLMAdapter


def _as_openai(message: Message) -> dict[str, Any]:
    """One neutral message in the OpenAI protocol's shape.

    Two conventions differ from the neutral form and both live here. A tool
    result is its own role, keyed by the identifier of the request it answers.
    And the arguments of a call travel as a *JSON string* rather than an object,
    which is the kind of detail that would otherwise end up in the caller.
    """
    if message.role is Role.TOOL:
        return {
            "role": "tool",
            "tool_call_id": message.tool_call_id,
            "content": message.content,
        }
    if message.tool_calls:
        return {
            "role": "assistant",
            "content": message.content or None,
            "tool_calls": [
                {
                    "id": call.id,
                    "type": "function",
                    "function": {
                        "name": call.name,
                        "arguments": json.dumps(call.arguments, ensure_ascii=False),
                    },
                }
                for call in message.tool_calls
            ],
        }
    return message.as_dict()


def _declared(tools: tuple[dict[str, Any], ...]) -> list[dict[str, Any]]:
    """The tool declarations in the OpenAI protocol's shape.

    The neutral declaration is ``{name, description, parameters}``; this wraps
    each one in the ``function`` envelope the protocol wants. Kept here for the
    same reason the message translation is: the tool registry says what a tool
    does, and the wire format for saying so is nobody's business above this
    layer.
    """
    return [
        {
            "type": "function",
            "function": {
                "name": str(tool.get("name", "")),
                "description": str(tool.get("description", "")),
                "parameters": dict(tool.get("parameters") or {"type": "object", "properties": {}}),
            },
        }
        for tool in tools
    ]


def _requested(message: Any) -> tuple[ToolRequest, ...]:
    """What the model asked to have run, out of an OpenAI-shaped reply.

    The arguments come back as text, and a model that writes malformed JSON into
    them is a fact of the protocol rather than an error here: the call is kept
    with no arguments, so the tool layer refuses it for what it is missing and
    the refusal reaches the model, instead of the whole turn failing.
    """
    calls = []
    for call in getattr(message, "tool_calls", None) or ():
        function = getattr(call, "function", None)
        try:
            arguments = json.loads(getattr(function, "arguments", None) or "{}")
        except (TypeError, ValueError):
            arguments = {}
        calls.append(
            ToolRequest(
                id=str(getattr(call, "id", "") or ""),
                name=str(getattr(function, "name", "") or ""),
                arguments=arguments if isinstance(arguments, dict) else {},
            )
        )
    return tuple(calls)


def _load_litellm():
    try:
        import litellm
    except ImportError as error:  # pragma: no cover - exercised only without the extra
        raise LLMConfigurationError(
            "litellm is not installed. Install it with: pip install -e '.[llm]'"
        ) from error
    # LiteLLM otherwise probes provider endpoints to price calls, which is
    # noise we do not want from an audit service.
    litellm.telemetry = False
    litellm.drop_params = False
    return litellm


class LiteLLMAdapter(LLMAdapter):
    def __init__(self, endpoint: EndpointConfig, *, name: str = "litellm") -> None:
        self.name = name
        self._endpoint = endpoint

    def _qualified(self, model: str) -> str:
        """Routes through LiteLLM's OpenAI-protocol handler.

        A model id that already names a LiteLLM provider (``anthropic/...``) is
        passed through untouched, which is how development against other
        providers works without changing anything above this layer.
        """
        return model if "/" in model else f"openai/{model}"

    def _common_kwargs(self, timeout: float, retries: int) -> dict[str, Any]:
        kwargs: dict[str, Any] = {"timeout": timeout, "num_retries": retries}
        if self._endpoint.base_url:
            kwargs["api_base"] = self._endpoint.base_url
        if self._endpoint.api_key:
            kwargs["api_key"] = self._endpoint.api_key
        if self._endpoint.api_version:
            kwargs["api_version"] = self._endpoint.api_version
        if self._endpoint.headers:
            kwargs["extra_headers"] = dict(self._endpoint.headers)
        return kwargs

    async def complete(self, request: CompletionRequest) -> CompletionResult:
        litellm = _load_litellm()

        kwargs = self._common_kwargs(request.timeout_seconds, request.max_retries)
        kwargs["model"] = self._qualified(request.model)
        kwargs["messages"] = [_as_openai(message) for message in request.messages]
        if request.temperature is not None:
            kwargs["temperature"] = request.temperature
        if request.max_output_tokens is not None:
            kwargs["max_tokens"] = request.max_output_tokens
        if request.reasoning_effort is not None:
            kwargs["reasoning_effort"] = request.reasoning_effort
        if request.json_output:
            kwargs["response_format"] = {"type": "json_object"}
        if request.tools:
            kwargs["tools"] = _declared(request.tools)

        try:
            response = await litellm.acompletion(**kwargs)
        except Exception as error:  # noqa: BLE001 - provider errors must not escape this layer
            raise LLMRequestError(
                f"{self.name} completion failed: {type(error).__name__}: {error}"
            ) from error

        return self._to_result(response, request.model)

    async def embed(self, request: EmbeddingRequest) -> EmbeddingResult:
        litellm = _load_litellm()

        kwargs = self._common_kwargs(request.timeout_seconds, request.max_retries)
        kwargs["model"] = self._qualified(request.model)
        kwargs["input"] = list(request.inputs)
        if request.dimensions is not None:
            kwargs["dimensions"] = request.dimensions

        try:
            response = await litellm.aembedding(**kwargs)
        except Exception as error:  # noqa: BLE001
            raise LLMRequestError(f"{self.name} embedding failed: {type(error).__name__}: {error}") from error

        try:
            vectors = tuple(tuple(float(v) for v in item["embedding"]) for item in response.data)
        except (AttributeError, KeyError, TypeError) as error:
            raise LLMRequestError(f"{self.name} returned an unreadable embedding response.") from error

        return EmbeddingResult(vectors=vectors, model=request.model, usage=_usage(response))

    def _to_result(self, response: Any, requested_model: str) -> CompletionResult:
        try:
            choice = response.choices[0]
            text = choice.message.content or ""
        except (AttributeError, IndexError, TypeError) as error:
            raise LLMRequestError(f"{self.name} returned an unreadable completion response.") from error

        return CompletionResult(
            text=text,
            tool_calls=_requested(choice.message),
            model=requested_model,
            model_version=getattr(response, "model", None),
            usage=_usage(response),
            finish_reason=getattr(choice, "finish_reason", None),
        )


def _usage(response: Any) -> TokenUsage:
    usage = getattr(response, "usage", None)
    if usage is None:
        return TokenUsage()
    return TokenUsage(
        input_tokens=getattr(usage, "prompt_tokens", None),
        output_tokens=getattr(usage, "completion_tokens", None),
    )
