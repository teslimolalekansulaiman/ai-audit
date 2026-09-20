"""AI execution traceability.

Every model call leaves a record, because an audit finding that cites AI output
has to be reconstructable: which role was asked, which platform and model
actually answered, when, on whose case, and at what cost.

What is deliberately absent from :class:`LLMTrace`: API keys, authentication
headers, prompt bodies and document/taxpayer content. The dataclass has no
fields for them, so they cannot leak through this path by accident.

Observability is kept out of business logic - agents never build a trace, they
pass a :class:`~app.llm.types.CallContext` and the service records it.
"""

import json
import logging
from dataclasses import asdict, dataclass, field
from typing import Protocol

logger = logging.getLogger("app.llm.trace")


@dataclass(frozen=True, slots=True)
class LLMTrace:
    #: What the application asked for.
    role: str
    #: What actually served it.
    target: str
    adapter: str
    model: str
    model_version: str | None
    timestamp: str
    latency_ms: int
    #: Business provenance.
    agent: str | None = None
    case_id: str | None = None
    prompt_version: str | None = None
    retrieval_sources: tuple[str, ...] = ()
    #: Cost and outcome.
    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None
    fallback_used: bool = False
    #: Why the model stopped, as the provider reported it. "length" means the
    #: budget ran out - the answer is truncated or, against a reasoning model
    #: that spent the budget thinking, absent entirely. Every adapter already
    #: returned this and nothing read it, so a call that failed for want of
    #: room was indistinguishable afterwards from one that answered in prose.
    finish_reason: str | None = None
    #: How many characters came back. Not the text - a count. Zero is the
    #: signal that matters: the call succeeded, was billed, and wrote nothing.
    response_chars: int | None = None
    #: Parameters dropped because the configured model does not support them.
    omitted_parameters: tuple[str, ...] = ()
    error: str | None = None

    def as_dict(self) -> dict[str, object]:
        return asdict(self)


class TraceSink(Protocol):
    """Recording is async so a sink can durably persist the trace."""

    async def record(self, trace: LLMTrace) -> None: ...


class LoggingTraceSink:
    """Writes one structured JSON line per call."""

    async def record(self, trace: LLMTrace) -> None:
        payload = {k: list(v) if isinstance(v, tuple) else v for k, v in trace.as_dict().items()}
        logger.info("llm_call %s", json.dumps(payload, default=str, sort_keys=True))


@dataclass
class InMemoryTraceSink:
    """Collects traces for tests and for inspecting a PoC run."""

    traces: list[LLMTrace] = field(default_factory=list)

    async def record(self, trace: LLMTrace) -> None:
        self.traces.append(trace)

    def clear(self) -> None:
        self.traces.clear()
