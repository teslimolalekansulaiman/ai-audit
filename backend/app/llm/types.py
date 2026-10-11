"""Transport-neutral request and result types.

These are the only shapes application code sees. They deliberately resemble no
particular provider's schema.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class Role(StrEnum):
    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"
    #: What a tool returned, answering one request the assistant made.
    TOOL = "tool"


@dataclass(frozen=True, slots=True)
class ToolRequest:
    """One tool the model asked to have run, in nobody's schema in particular.

    Providers disagree about almost everything here - where the call sits in the
    response, whether the arguments arrive as an object or as a JSON string,
    what the identifier is called. This is the shape the application sees, and
    each adapter translates into and out of it.

    It existed nowhere before. ``CompletionRequest`` could carry tools out and
    ``CompletionResult`` had no field to carry a request back, so the whole
    direction was missing: the request went to the provider, the model asked for
    a tool, and the adapter kept only the text blocks and dropped it. Tool
    calling was half a feature that read, from the outside, like a decision not
    to have one.
    """

    id: str
    name: str
    arguments: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class Message:
    role: Role
    content: str = ""
    #: Set on an assistant turn that asked for tools rather than answering.
    tool_calls: tuple[ToolRequest, ...] = ()
    #: Set on a TOOL turn: which request this one answers.
    tool_call_id: str = ""

    def as_dict(self) -> dict[str, str]:
        """The plain shape, for a message that carries nothing but words.

        Deliberately lossy, and there is no whole-conversation version of it on
        purpose. A message carrying tool calls cannot be rendered as one string
        without inventing a convention, and inventing one here would put provider
        knowledge in a module whose point is having none - so an adapter has to
        translate each message itself and decide, per role, what its own protocol
        calls things. ``CompletionRequest`` used to offer a ``messages_as_dicts``
        that mapped this over the whole list, and the OpenAI-shaped adapter
        called it: every tool call and every tool result went to the provider as
        an empty string, silently, for as long as nobody sent one.
        """
        return {"role": self.role.value, "content": self.content}


def system(content: str) -> Message:
    return Message(Role.SYSTEM, content)


def user(content: str) -> Message:
    return Message(Role.USER, content)


def asked_for_tools(calls: tuple[ToolRequest, ...], content: str = "") -> Message:
    """The assistant turn in which the model asked for something.

    Put back into the conversation verbatim, because a model that cannot see
    what it asked for asks for it again.
    """
    return Message(Role.ASSISTANT, content, tool_calls=calls)


def tool_result(call_id: str, content: str) -> Message:
    """What one tool returned, tied to the request that produced it."""
    return Message(Role.TOOL, content, tool_call_id=call_id)


@dataclass(frozen=True, slots=True)
class TokenUsage:
    input_tokens: int | None = None
    output_tokens: int | None = None

    @property
    def total_tokens(self) -> int | None:
        if self.input_tokens is None and self.output_tokens is None:
            return None
        return (self.input_tokens or 0) + (self.output_tokens or 0)


@dataclass(frozen=True, slots=True)
class CallContext:
    """Business metadata attached to a call, for the audit trail.

    Carries no prompt text and no taxpayer payload - only identifiers.
    """

    agent: str | None = None
    case_id: str | None = None
    prompt_version: str | None = None
    retrieval_sources: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class CompletionRequest:
    """What an adapter receives. Built by LLMService, never by application code."""

    model: str
    messages: tuple[Message, ...]
    temperature: float | None = None
    #: How much the model may spend thinking before it answers, where the model
    #: takes direction on that. Distinct from max_output_tokens on purpose: on a
    #: reasoning model the thinking is spent from the same budget as the reply,
    #: so a ceiling that looks generous for an answer can be gone before a
    #: visible token is written - and the only lever for that was to raise the
    #: ceiling, which buys the room by paying for it in latency.
    reasoning_effort: str | None = None
    max_output_tokens: int | None = None
    timeout_seconds: float = 60.0
    max_retries: int = 0
    #: True when the caller asked for a JSON object back.
    json_output: bool = False
    #: The shape that object must take, where the caller can state one and the
    #: provider can enforce it. Distinct from ``json_output`` because the two
    #: are different promises: json_output is a request, and a model is free to
    #: write prose instead - which is what it did, twice, on the one call in
    #: this engine long enough to drift. A schema is a constraint.
    #:
    #: Callers state the envelope and leave its contents free. A schema
    #: enumerating every field of a finding would trade prose for silent
    #: truncation, which is the worse failure: an auditor can see that an answer
    #: is not JSON, and cannot see that a hypothesis was dropped for not fitting
    #: a shape written months earlier.
    json_schema: Mapping[str, Any] | None = None
    tools: tuple[dict[str, Any], ...] = ()


@dataclass(frozen=True, slots=True)
class CompletionResult:
    text: str
    model: str
    #: What the model asked to have run before it answers. Empty on a turn that
    #: answered, which is how a caller tells the two apart.
    tool_calls: tuple[ToolRequest, ...] = ()
    usage: TokenUsage = field(default_factory=TokenUsage)
    #: Provider-reported model/version identifier, when it returns one.
    model_version: str | None = None
    finish_reason: str | None = None


@dataclass(frozen=True, slots=True)
class EmbeddingRequest:
    model: str
    inputs: tuple[str, ...]
    timeout_seconds: float = 60.0
    max_retries: int = 0
    dimensions: int | None = None


@dataclass(frozen=True, slots=True)
class EmbeddingResult:
    vectors: tuple[tuple[float, ...], ...]
    model: str
    usage: TokenUsage = field(default_factory=TokenUsage)

    @property
    def dimensions(self) -> int:
        return len(self.vectors[0]) if self.vectors else 0
