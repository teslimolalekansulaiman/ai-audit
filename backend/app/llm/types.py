"""Transport-neutral request and result types.

These are the only shapes application code sees. They deliberately resemble no
particular provider's schema.
"""

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class Role(StrEnum):
    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"


@dataclass(frozen=True, slots=True)
class Message:
    role: Role
    content: str

    def as_dict(self) -> dict[str, str]:
        return {"role": self.role.value, "content": self.content}


def system(content: str) -> Message:
    return Message(Role.SYSTEM, content)


def user(content: str) -> Message:
    return Message(Role.USER, content)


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
    tools: tuple[dict[str, Any], ...] = ()

    def messages_as_dicts(self) -> list[dict[str, str]]:
        return [message.as_dict() for message in self.messages]


@dataclass(frozen=True, slots=True)
class CompletionResult:
    text: str
    model: str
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
