"""Anthropic (Claude) adapter.

Everything Anthropic-specific lives here and nowhere else: the agents, the RAG
layer, the rules and the report drafting are unaware that this file exists.
Selecting it is a configuration change, exactly as the HUMAIN and
OpenAI-compatible paths are.

Three things differ from an OpenAI-shaped API and are handled here rather than
leaked upwards:

    system      Claude takes the system prompt as a top-level parameter, not as
                a message with a system role. The messages are split on the way
                in and recombined in the order the caller wrote them.
    thinking    Adaptive thinking is on, so a response carries thinking blocks
                beside the text ones. Only the text is returned; the reasoning
                is never surfaced as if it were the answer.
    embeddings  Anthropic serves no embedding endpoint. Rather than substitute
                a different provider silently - which would bind the regulatory
                corpus to vectors nobody chose - this raises and says what to
                configure.
"""

import logging
from typing import Any

from anthropic import (
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    AsyncAnthropic,
)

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

logger = logging.getLogger(__name__)

#: Claude requires a ceiling on every request. Used when the role declares none.
#: Generous because the audit narratives are long and a truncated finding is
#: worse than a slow one; the request is streamed, so a high ceiling costs
#: nothing until it is used.
_DEFAULT_MAX_TOKENS = 16000

#: Server-side fallback: when a safety classifier declines a request, the API
#: routes it to another model by refusal category rather than returning nothing.
#: An audit run that stops because one narrative was declined is an outage.
_FALLBACK_BETA = "server-side-fallback-2026-07-01"

#: Asked for in the system prompt rather than through a schema: the callers here
#: describe the object they want in prose, and the platform parses defensively
#: either way. A stricter contract would mean a JSON schema per agent.
_JSON_INSTRUCTION = (
    "Reply with a single JSON object and nothing else. No prose before or after "
    "it, and no code fence around it."
)

#: The same contract for a call that also carries tools, where "nothing else"
#: would be read as forbidding the one other thing the model is allowed to do.
#:
#: Both are wanted at once and they pull against each other: a caller looping
#: over tool calls needs a parseable object *when the model answers*, and needs
#: the model to feel free to ask for a tool instead. Sent the stricter wording,
#: a model asked to look something up tends to write the answer object anyway -
#: from the summary it already has, which is the invention every guard
#: downstream exists to catch, arriving without a single quoted figure.
_JSON_INSTRUCTION_WITH_TOOLS = (
    "When you answer, reply with a single JSON object and nothing else: no prose "
    "before or after it, and no code fence around it. Calling a tool instead of "
    "answering is not an answer and is not subject to that - ask for what you "
    "need, and give the object once you have it."
)


def _split_system(request: CompletionRequest) -> tuple[str, list[dict[str, Any]]]:
    """Separates the system prompt from the conversation.

    Claude carries the system prompt outside the message list. Consecutive
    system messages are joined in order, so a caller that wrote two of them gets
    both, in the order they wrote them.
    """
    system_parts: list[str] = []
    messages: list[dict[str, Any]] = []
    for message in request.messages:
        if message.role is Role.SYSTEM:
            system_parts.append(message.content)
            continue
        messages.append(_as_claude(message))

    if request.json_output:
        system_parts.append(_JSON_INSTRUCTION_WITH_TOOLS if request.tools else _JSON_INSTRUCTION)

    return "\n\n".join(part for part in system_parts if part.strip()), messages


def _as_claude(message: Message) -> dict[str, Any]:
    """One neutral message in Claude's own shape.

    Three shapes, not one. A plain turn is a string. An assistant turn that
    asked for tools carries its request blocks, and has to go back verbatim or
    the model asks again. A tool result travels as a *user* turn here, which is
    Claude's convention and exactly the kind of thing this function exists to
    keep out of the application.
    """
    if message.role is Role.TOOL:
        return {
            "role": "user",
            "content": [
                {
                    "type": "tool_result",
                    "tool_use_id": message.tool_call_id,
                    "content": message.content,
                }
            ],
        }
    if message.tool_calls:
        blocks: list[dict[str, Any]] = []
        if message.content.strip():
            blocks.append({"type": "text", "text": message.content})
        blocks.extend(
            {"type": "tool_use", "id": call.id, "name": call.name, "input": call.arguments}
            for call in message.tool_calls
        )
        return {"role": "assistant", "content": blocks}
    return {"role": message.role.value, "content": message.content}


def _requested(message: Any) -> tuple[ToolRequest, ...]:
    """What the model asked to have run, out of the blocks it came back in.

    The half that was missing. `_text_of` keeps the text blocks and drops
    everything else, which is right for an answer and silently discards a
    request - so tools could be sent and nothing could ever come back.
    """
    return tuple(
        ToolRequest(
            id=str(getattr(block, "id", "") or ""),
            name=str(getattr(block, "name", "") or ""),
            arguments=dict(getattr(block, "input", None) or {}),
        )
        for block in getattr(message, "content", [])
        if getattr(block, "type", "") == "tool_use"
    )


def _declared(tools: tuple[dict[str, Any], ...]) -> list[dict[str, Any]]:
    """The tool declarations in Claude's own shape.

    The neutral declaration is ``{name, description, parameters}`` - the plainest
    statement of what a tool is called and what it takes. Claude calls the last
    of those ``input_schema``, OpenAI wraps the whole thing in a ``function``
    envelope, and neither belongs in the tool registry: what a tool does is the
    application's, and what the wire calls it is this layer's.
    """
    return [
        {
            "name": str(tool.get("name", "")),
            "description": str(tool.get("description", "")),
            "input_schema": dict(tool.get("parameters") or {"type": "object", "properties": {}}),
        }
        for tool in tools
    ]


def _text_of(message: Any) -> str:
    """The answer, without the reasoning that produced it.

    A response carries thinking blocks beside the text ones. Returning them
    concatenated would put the model's working into an audit finding as though
    it were the finding.
    """
    return "".join(
        block.text for block in getattr(message, "content", []) if getattr(block, "type", "") == "text"
    ).strip()


class AnthropicAdapter(LLMAdapter):
    """Drives Claude through Anthropic's own SDK."""

    name = "anthropic"

    def __init__(self, endpoint: EndpointConfig) -> None:
        if not endpoint.api_key:
            raise LLMConfigurationError(
                "ANTHROPIC_API_KEY is required when LLM_TARGET=anthropic. "
                "Set it in the .env file beside docker-compose.yml, or point "
                "ANTHROPIC_API_KEY_ENV at the variable that holds it."
            )
        self._endpoint = endpoint
        self._client = AsyncAnthropic(
            api_key=endpoint.api_key,
            # Set only when an operator is routing through a gateway; the SDK's
            # own default is correct otherwise.
            **({"base_url": endpoint.base_url} if endpoint.base_url else {}),
            **({"default_headers": endpoint.headers} if endpoint.headers else {}),
        )

    async def _send(self, client: Any, kwargs: dict[str, Any], timeout: float) -> Any:
        """One streamed call, and a second without the schema if it was refused.

        A schema is the strongest contract available here and also the only
        thing in the request this platform cannot verify before sending: the
        shape a provider accepts is the provider's to decide, and a schema it
        will not take comes back as a 400 on a request that was otherwise
        correct.

        So a rejected schema costs one call rather than the round. The retry
        drops only the format - the effort beside it is kept, because it was not
        what was refused - and what comes back is the system-prompt contract
        that was in force before, which the caller already parses defensively.
        A 400 for any other reason fails again here and is raised.
        """
        try:
            # Streamed for the ceiling above: a long narrative on a
            # non-streaming request runs into the HTTP timeout before the model
            # runs out of things to say.
            async with client.beta.messages.stream(**kwargs) as stream:
                return await stream.get_final_message()
        except APITimeoutError as error:
            raise LLMRequestError(f"Claude timed out after {timeout}s.") from error
        except APIConnectionError as error:
            raise LLMRequestError("Could not reach the Anthropic API.") from error
        except APIStatusError as error:
            config = kwargs.get("output_config") or {}
            if error.status_code != 400 or "format" not in config:
                raise LLMRequestError(f"Anthropic API returned {error.status_code}.") from error
            logger.warning("The response schema was refused; asking again without it.")
            retry = dict(kwargs)
            remaining = {key: value for key, value in config.items() if key != "format"}
            if remaining:
                retry["output_config"] = remaining
            else:
                retry.pop("output_config", None)
            try:
                async with client.beta.messages.stream(**retry) as stream:
                    return await stream.get_final_message()
            except Exception as second:  # noqa: BLE001 - nothing above may see an SDK type
                raise LLMRequestError("Anthropic request failed without the schema too.") from second
        except Exception as error:  # noqa: BLE001 - nothing above may see an SDK type
            raise LLMRequestError("Anthropic request failed.") from error

    async def complete(self, request: CompletionRequest) -> CompletionResult:
        system_prompt, messages = _split_system(request)
        if not messages:
            raise LLMRequestError("A completion needs at least one user message.")

        kwargs: dict[str, Any] = {
            "model": request.model,
            "max_tokens": request.max_output_tokens or _DEFAULT_MAX_TOKENS,
            "messages": messages,
            # Adaptive rather than a fixed budget: the work here ranges from a
            # one-line classification to reasoning over a whole case, and the
            # model is better placed than a constant to tell them apart.
            "thinking": {"type": "adaptive"},
            "betas": [_FALLBACK_BETA],
            "fallbacks": "default",
        }
        if system_prompt:
            kwargs["system"] = system_prompt
        if request.tools:
            kwargs["tools"] = _declared(request.tools)
        # Sent only when the role declared the capability; the service has
        # already dropped it otherwise. Claude 5 models reject it outright, so a
        # declaration that does not match the model surfaces as an API error
        # rather than being quietly ignored here.
        if request.temperature is not None:
            kwargs["temperature"] = request.temperature
        # Effort, where the role asked for one and the deployment declared
        # reasoning_controls. This was the half that was missing: the setting
        # existed, the service resolved it per role and passed it down, and
        # this adapter dropped it - so every call thought at the model's own
        # default no matter what was configured. Reading a register at the same
        # depth as reasoning about a finding is latency the round pays per line
        # and gets nothing for.
        output_config: dict[str, Any] = {}
        if request.reasoning_effort:
            output_config["effort"] = request.reasoning_effort
        if request.json_schema is not None and not request.tools:
            # The constraint, where json_output is only the request. A model is
            # free to ignore a sentence asking for an object, and the whole-case
            # investigator did - twice, including after being told by name. A
            # schema is enforced by the provider, so prose stops being possible
            # rather than merely discouraged.
            #
            # Never on a turn carrying tools: constraining the answer to an
            # object would forbid the one other thing the model is allowed to
            # do, which is ask for a tool instead of answering.
            output_config["format"] = {"type": "json_schema", "schema": dict(request.json_schema)}
        if output_config:
            kwargs["output_config"] = output_config

        client = self._client.with_options(timeout=request.timeout_seconds, max_retries=request.max_retries)
        message = await self._send(client, kwargs, request.timeout_seconds)

        if message.stop_reason == "refusal":
            # Reported rather than returned as an empty answer: a finding drawn
            # from a declined request would be a finding with nothing behind it.
            details = getattr(message, "stop_details", None)
            category = getattr(details, "category", None) or "unspecified"
            raise LLMRequestError(f"Claude declined the request ({category}).")

        usage = getattr(message, "usage", None)
        return CompletionResult(
            text=_text_of(message),
            tool_calls=_requested(message),
            model=getattr(message, "model", request.model),
            model_version=getattr(message, "model", None),
            usage=TokenUsage(
                input_tokens=getattr(usage, "input_tokens", None),
                output_tokens=getattr(usage, "output_tokens", None),
            ),
            finish_reason=message.stop_reason,
        )

    async def embed(self, request: EmbeddingRequest) -> EmbeddingResult:
        raise LLMConfigurationError(
            "Anthropic serves no embedding endpoint, so LLM_TARGET=anthropic cannot "
            "produce the vectors the regulatory corpus is retrieved by. Set "
            "EMBEDDING_TARGET (with EMBEDDING_BASE_URL and EMBEDDING_API_KEY) to the "
            "service that embeds, or EMBEDDING_TARGET=echo to run retrieval on the "
            "offline stand-in. A corpus is bound to the model that embedded it and "
            "cannot be re-pointed without re-ingestion."
        )
