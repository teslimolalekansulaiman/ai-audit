"""The project-owned model interface.

Application code - VAT audit agents, investigation workflows, RAG orchestration,
report generation - depends on this class and nothing below it. It never sees a
provider, an SDK, LiteLLM, a base URL or a model name.

    Agents / RAG  ->  LLMService  ->  LLMAdapter  ->  (LiteLLM | HUMAIN native)

Responsibilities kept here, because they are the same whichever platform serves
the call: resolving a logical role to a configured model, enforcing capability
requirements, applying a fallback model, and recording the audit trace.
Provider-specific behaviour belongs in the adapter.
"""

import logging
import time
from collections.abc import Mapping
from dataclasses import replace
from datetime import UTC, datetime
from functools import lru_cache
from typing import Any

from .adapters import LLMAdapter, build_adapter, build_embedding_adapter
from .capabilities import Capability, CapabilityRequirement
from .config import LLMSettings, ModelSpec, get_llm_settings
from .errors import LLMRequestError, UnsupportedCapabilityError
from .reading import TRUNCATED
from .roles import ModelRole
from .tracing import LLMTrace, LoggingTraceSink, TraceSink
from .types import (
    CallContext,
    CompletionRequest,
    CompletionResult,
    EmbeddingRequest,
    EmbeddingResult,
    Message,
)

logger = logging.getLogger("app.llm.service")

#: How much more room a truncated call is given when it is asked again.
#:
#: Doubling rather than a fixed number, because the budget that ran out is the
#: only evidence of how much was needed and a flat ceiling here would be a
#: second setting to keep in step with the first.
TRUNCATION_HEADROOM = 2

#: How many times. One: a call that ran out of room twice, at twice the
#: budget, has a prompt that does not fit rather than a budget that is tight,
#: and asking a third time spends money to reach the same answer.
TRUNCATION_RETRIES = 1


class LLMService:
    def __init__(
        self,
        settings: LLMSettings | None = None,
        adapter: LLMAdapter | None = None,
        trace_sink: TraceSink | None = None,
    ) -> None:
        self._settings = get_llm_settings() if settings is None else settings
        self._adapter = build_adapter(self._settings) if adapter is None else adapter
        # An explicitly supplied adapter serves both paths: a caller passing one
        # in is testing against it and must not silently get a second one.
        self._embedding_adapter = (
            adapter if adapter is not None else (build_embedding_adapter(self._settings) or self._adapter)
        )
        self._traces = LoggingTraceSink() if trace_sink is None else trace_sink

    # ----------------------------------------------------------- introspection
    @property
    def adapter_name(self) -> str:
        return self._adapter.name

    @property
    def target_name(self) -> str:
        return self._settings.llm_target.value

    @property
    def embedding_adapter_name(self) -> str:
        return self._embedding_adapter.name

    @property
    def embedding_target_name(self) -> str:
        return self._settings.resolved_embedding_target.value

    @property
    def embeddings_are_representative(self) -> bool:
        """False when embeddings come from the offline stand-in. See
        :attr:`LLMSettings.embeddings_are_representative`."""
        return self._settings.embeddings_are_representative

    @property
    def embedding_batch_size(self) -> int:
        """Texts one embedding request may carry, as the operator declared."""
        return max(1, self._settings.llm_embedding_batch_size)

    @property
    def embedding_concurrency(self) -> int:
        """Embedding requests in flight at once."""
        return max(1, self._settings.llm_embedding_concurrency)

    def model_for(self, role: ModelRole) -> ModelSpec:
        """The model currently serving ``role``. Used by RAG to bind a corpus."""
        return self._settings.resolve_model(role)

    def describe(self) -> dict[str, Any]:
        return {
            **self._settings.describe(),
            "adapter": self._adapter.name,
            "embedding_adapter": self._embedding_adapter.name,
        }

    # ------------------------------------------------------------- validation
    @staticmethod
    def _check_capabilities(spec: ModelSpec, requirement: CapabilityRequirement) -> None:
        """Fails explicitly rather than downgrading what the agent asked for."""
        missing = requirement.capabilities - spec.capabilities
        if missing:
            raise UnsupportedCapabilityError(
                f"Model '{spec.model}' configured for role {spec.role.value} does not provide "
                f"required capability/capabilities: {', '.join(sorted(missing))}. "
                f"Declared capabilities: {', '.join(sorted(spec.capabilities)) or 'none'}. "
                "Set LLM_CAPABILITIES (or the per-role override) to match the deployed model, "
                "or configure a model that supports them."
            )

        needed = requirement.min_context_window
        if needed is not None and (spec.context_window is None or spec.context_window < needed):
            have = spec.context_window if spec.context_window is not None else "unknown"
            raise UnsupportedCapabilityError(
                f"Role {spec.role.value} requires a context window of at least {needed} tokens; "
                f"model '{spec.model}' declares {have}. Set LLM_CONTEXT_WINDOW to the deployed "
                "model's limit, or configure a larger model."
            )

    # ------------------------------------------------------------- completion
    async def complete(
        self,
        *,
        role: ModelRole,
        messages: list[Message],
        requires: CapabilityRequirement | None = None,
        json_output: bool = False,
        json_schema: Mapping[str, Any] | None = None,
        tools: tuple[dict[str, Any], ...] = (),
        temperature: float | None = None,
        reasoning_effort: str | None = None,
        max_output_tokens: int | None = None,
        context: CallContext | None = None,
        _retries: int = TRUNCATION_RETRIES,
    ) -> CompletionResult:
        spec = self._settings.resolve_model(role)
        context = context or CallContext()

        # What the call itself implies, on top of what the agent declared.
        implied: set[Capability] = set()
        if tools:
            implied.add(Capability.TOOL_CALLING)
        if json_output:
            implied.add(Capability.JSON_OUTPUT)
        if temperature is not None:
            implied.add(Capability.TEMPERATURE)
        if reasoning_effort is not None:
            implied.add(Capability.REASONING_CONTROLS)

        requirement = CapabilityRequirement(frozenset(implied)).merge(requires)
        self._check_capabilities(spec, requirement)

        # A configured default temperature is dropped when unsupported, and the
        # omission is traced. An explicitly requested one is a hard requirement
        # and has already failed above.
        omitted: list[str] = []
        effective_temperature = temperature if temperature is not None else spec.temperature
        if effective_temperature is not None and Capability.TEMPERATURE not in spec.capabilities:
            effective_temperature = None
            omitted.append("temperature")

        # The same rule for the thinking budget, and it matters more here. The
        # adapter does not drop unsupported parameters, so a configured effort
        # sent to a model that takes no direction on it is a failed call rather
        # than an ignored setting - every agent dark because one variable was
        # set for a model that has since been swapped. Dropped and traced, so
        # the omission is on the record rather than inferred from behaviour.
        effective_effort = reasoning_effort if reasoning_effort is not None else spec.reasoning_effort
        if effective_effort is not None and Capability.REASONING_CONTROLS not in spec.capabilities:
            effective_effort = None
            omitted.append("reasoning_effort")

        request = CompletionRequest(
            model=spec.model,
            messages=tuple(messages),
            temperature=effective_temperature,
            reasoning_effort=effective_effort,
            max_output_tokens=max_output_tokens if max_output_tokens is not None else spec.max_output_tokens,
            timeout_seconds=spec.timeout_seconds,
            max_retries=spec.max_retries,
            json_output=json_output,
            json_schema=json_schema,
            tools=tools,
        )

        started = time.perf_counter()
        fallback_used = False
        try:
            try:
                result = await self._adapter.complete(request)
            except LLMRequestError:
                if not spec.fallback_model:
                    raise
                fallback_used = True
                result = await self._adapter.complete(replace(request, model=spec.fallback_model))
        except Exception as error:
            await self._record(
                spec, context, started, error=error, fallback_used=fallback_used, omitted=omitted
            )
            raise

        # A truncated answer is asked for again with more room, once.
        #
        # This is the fault that took a deployment down for an afternoon: on a
        # reasoning model the thinking is spent from the same budget as the
        # reply, so a ceiling that is generous for a paragraph can be consumed
        # entirely before a visible token is written. The call succeeds - HTTP
        # 200, no error, tokens billed - and returns an empty string, which
        # every agent asking for JSON reports as a model that would not answer.
        #
        # Retried here rather than left to each caller, because every caller
        # was handling it the same way: badly, by reporting a configuration
        # problem it could not see. One retry, doubled, and only when a budget
        # was set to double - it turns a silent empty answer into an answer, or
        # into a truncation that happened twice and is worth reporting.
        #
        # Deliberately not "raise the ceiling for everyone": the room is only
        # needed by the calls that ran out, and paying for it on every call is
        # how the ceiling got lowered in the first place.
        if (
            (result.finish_reason or "").strip().lower() in TRUNCATED
            and request.max_output_tokens
            and _retries
        ):
            await self._record(
                spec,
                context,
                started,
                result_model=result.model,
                model_version=result.model_version,
                input_tokens=result.usage.input_tokens,
                output_tokens=result.usage.output_tokens,
                fallback_used=fallback_used,
                finish_reason=result.finish_reason,
                response_chars=len(result.text or ""),
                omitted=omitted,
            )
            return await self.complete(
                role=role,
                messages=messages,
                requires=requires,
                json_output=json_output,
                json_schema=json_schema,
                tools=tools,
                temperature=temperature,
                reasoning_effort=reasoning_effort,
                max_output_tokens=request.max_output_tokens * TRUNCATION_HEADROOM,
                context=context,
                _retries=_retries - 1,
            )

        await self._record(
            spec,
            context,
            started,
            result_model=result.model,
            model_version=result.model_version,
            input_tokens=result.usage.input_tokens,
            output_tokens=result.usage.output_tokens,
            fallback_used=fallback_used,
            finish_reason=result.finish_reason,
            # The length, never the text. A trace carries no model output by
            # construction, and this is the one measure of it that says whether
            # there was any.
            response_chars=len(result.text or ""),
            omitted=omitted,
        )
        return result

    # -------------------------------------------------------------- embedding
    async def embed(
        self,
        *,
        texts: list[str],
        role: ModelRole = ModelRole.EMBEDDING,
        context: CallContext | None = None,
    ) -> EmbeddingResult:
        spec = self._settings.resolve_model(role)
        context = context or CallContext()

        request = EmbeddingRequest(
            model=spec.model,
            inputs=tuple(texts),
            timeout_seconds=spec.timeout_seconds,
            max_retries=spec.max_retries,
            dimensions=spec.dimensions,
        )

        started = time.perf_counter()
        try:
            result = await self._embedding_adapter.embed(request)
        except Exception as error:
            await self._record(spec, context, started, error=error, embedding=True)
            raise

        await self._record(
            spec,
            context,
            started,
            result_model=result.model,
            input_tokens=result.usage.input_tokens,
            embedding=True,
        )
        return result

    # ---------------------------------------------------------------- tracing
    async def _record(
        self,
        spec: ModelSpec,
        context: CallContext,
        started: float,
        *,
        result_model: str | None = None,
        model_version: str | None = None,
        input_tokens: int | None = None,
        output_tokens: int | None = None,
        fallback_used: bool = False,
        omitted: list[str] | None = None,
        embedding: bool = False,
        finish_reason: str | None = None,
        response_chars: int | None = None,
        error: Exception | None = None,
    ) -> None:
        total = (
            None
            if input_tokens is None and output_tokens is None
            else (input_tokens or 0) + (output_tokens or 0)
        )
        trace = LLMTrace(
            role=spec.role.value,
            target=(
                self._settings.resolved_embedding_target.value
                if embedding
                else self._settings.llm_target.value
            ),
            adapter=self._embedding_adapter.name if embedding else self._adapter.name,
            model=result_model or spec.model,
            model_version=model_version,
            timestamp=datetime.now(UTC).isoformat(),
            latency_ms=int((time.perf_counter() - started) * 1000),
            agent=context.agent,
            case_id=context.case_id,
            prompt_version=context.prompt_version,
            retrieval_sources=context.retrieval_sources,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            total_tokens=total,
            fallback_used=fallback_used,
            finish_reason=finish_reason,
            response_chars=response_chars,
            omitted_parameters=tuple(omitted or ()),
            # Type and message only: never the prompt or the payload.
            error=f"{type(error).__name__}: {error}" if error else None,
        )
        try:
            await self._traces.record(trace)
        except Exception as sink_failure:  # noqa: BLE001 - see below
            # Recording a call must never be able to destroy the call.
            #
            # The answer is already in hand and has already been paid for. A
            # sink that cannot write leaves a gap in the audit trail, which is
            # recoverable; raising here is not. The exception unwinds out of
            # the completion, past the agent, and into the caller's own "the
            # model did not answer" handler, which discards the content - an
            # observability failure wearing the costume of a model with
            # nothing to say, and indistinguishable from one.
            #
            # That path opened when enrichment went concurrent: twelve
            # hypotheses and their retrievals can want more connections at
            # once than the pool holds, and a pool timeout raises here.
            #
            # The type only, never the message: a database error can quote the
            # connection it failed on, and that string carries a password.
            logger.warning(
                "llm_trace_unrecorded role=%s agent=%s failure=%s",
                spec.role.value,
                context.agent,
                type(sink_failure).__name__,
            )


@lru_cache
def get_llm_service() -> LLMService:
    """Process-wide service built from the environment."""
    return LLMService()
