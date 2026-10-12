"""Centralized LLM configuration.

This module is the *only* place in the codebase that knows about model names,
endpoints, credentials or providers. Everything above it works in terms of
logical roles (see :mod:`app.llm.roles`) and capabilities.

Resolution order for the model behind a role:

1. an explicit per-role override
2. the target platform's model (e.g. ``HUMAIN_MODEL``)
3. ``LLM_DEFAULT_MODEL``

so every role can point at one HUMAIN model today and at separate deployments
later, with no application change.
"""

import json
import os
from dataclasses import dataclass, field
from enum import StrEnum
from functools import lru_cache
from pathlib import Path
from typing import Any, ClassVar

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from .capabilities import Capability, parse_capabilities
from .errors import LLMConfigurationError
from .roles import DEFAULT_EFFORT, ModelRole

_BACKEND_DIR = Path(__file__).resolve().parent.parent.parent
#: Anchored to this file so every entry point reads the same settings. Later files win.
_ENV_FILES = (_BACKEND_DIR.parent / ".env", _BACKEND_DIR / ".env", Path(".env"))

#: What the offline echo adapter genuinely emulates. Declared here rather than
#: asked of the adapter, so the rule that capabilities are configuration holds:
#: this is simply the configuration that ships for our own stand-in.
ECHO_CAPABILITIES = "json_output,embeddings,temperature"


class LLMTarget(StrEnum):
    """Where inference runs."""

    #: The mandatory production target.
    HUMAIN = "humain"
    #: Anthropic's Claude models, through Anthropic's own API.
    ANTHROPIC = "anthropic"
    #: Any host speaking the OpenAI protocol - used for development and testing.
    OPENAI_COMPATIBLE = "openai_compatible"
    #: Offline deterministic stand-in. Default so tests and CI need no credentials.
    ECHO = "echo"


class HumainProtocol(StrEnum):
    """Which interface the HUMAIN deployment exposes.

    ``openai`` is Path A: HUMAIN fronts the model with an OpenAI-compatible API,
    which the LiteLLM adapter drives with a configured base URL and model id.

    ``native`` is Path B: HUMAIN exposes its own contract, handled entirely
    inside the HUMAIN adapter.
    """

    OPENAI = "openai"
    NATIVE = "native"


@dataclass(frozen=True, slots=True)
class EndpointConfig:
    """Where and how to reach the configured platform."""

    base_url: str | None = None
    api_key: str | None = None
    api_version: str | None = None
    headers: dict[str, str] = field(default_factory=dict)
    #: Path B only; taken from HUMAIN's specification, never guessed.
    auth_header: str | None = None
    auth_scheme: str | None = None
    completions_path: str | None = None
    embeddings_path: str | None = None

    def redacted(self) -> dict[str, Any]:
        """Safe for logs and the config endpoint: names only, never the secret."""
        return {
            "base_url": self.base_url,
            "api_key": "set" if self.api_key else "not set",
            "api_version": self.api_version,
            "custom_headers": sorted(self.headers),
        }


@dataclass(frozen=True, slots=True)
class ModelSpec:
    """Everything needed to serve one logical role."""

    role: ModelRole
    model: str
    capabilities: frozenset[Capability] = field(default_factory=frozenset)
    temperature: float | None = None
    #: How much the model may spend thinking before it answers, where the model
    #: takes direction on that. Named by the operator and passed through, not
    #: chosen from a list here: the values a platform accepts are its own, and a
    #: closed set written down in this file would reject a valid one the day a
    #: provider adds it. An unusable value fails at the adapter, loudly.
    reasoning_effort: str | None = None
    max_output_tokens: int | None = None
    timeout_seconds: float = 60.0
    max_retries: int = 2
    fallback_model: str | None = None
    context_window: int | None = None
    #: Embedding roles only.
    dimensions: int | None = None

    def describe(self) -> dict[str, Any]:
        return {
            "role": self.role.value,
            "model": self.model,
            "capabilities": sorted(c.value for c in self.capabilities),
            "temperature": self.temperature,
            "reasoning_effort": self.reasoning_effort,
            "max_output_tokens": self.max_output_tokens,
            "timeout_seconds": self.timeout_seconds,
            "max_retries": self.max_retries,
            "fallback_model": self.fallback_model,
            "context_window": self.context_window,
        }


def _parse_json_mapping(raw: str, label: str) -> dict[str, Any]:
    if not raw or not raw.strip():
        return {}
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as error:
        raise LLMConfigurationError(f"{label} must be valid JSON: {error}") from error
    if not isinstance(parsed, dict):
        raise LLMConfigurationError(f"{label} must be a JSON object.")
    return parsed


class LLMSettings(BaseSettings):
    """Environment-driven LLM configuration.

    Secrets are read from the environment and never written to logs, traces or
    the config endpoint.
    """

    model_config = SettingsConfigDict(env_file=_ENV_FILES, env_prefix="", extra="ignore")

    # --- platform -----------------------------------------------------------
    llm_target: LLMTarget = LLMTarget.ECHO

    # --- defaults shared by every role --------------------------------------
    llm_default_model: str = ""
    llm_capabilities: str = ""
    llm_temperature: float | None = None
    #: Blank unless the operator sets it, because most models have no such
    #: control, and sending one to a model that does not take it is an error
    #: rather than a no-op - see drop_params in the adapter.
    llm_reasoning_effort: str = ""
    llm_max_output_tokens: int | None = None
    llm_timeout_seconds: float = 60.0
    llm_max_retries: int = 2
    #: The most calls this deployment's generation endpoint will take at once,
    #: or 0 for no ceiling of its own.
    #:
    #: A ceiling and not a setting of the number: each place that runs work in
    #: parallel has its own reasoning about how much its workload wants - the
    #: sweep screens twelve batches together because they are independent, the
    #: basis lookups go four at a time because they are not - and that reasoning
    #: does not change with the endpoint. What changes is how many the endpoint
    #: can take, which is a property of the endpoint.
    #:
    #: It exists because the models served beside the application answer one
    #: request at a time. Twelve sent at once do not fail there; eleven of them
    #: queue, and the round takes as long as the queue rather than as long as
    #: the model - which reads as the local models being slow when it is the
    #: deployment asking for a parallelism they never had.
    llm_max_concurrency: int = 0
    llm_fallback_model: str = ""
    llm_context_window: int | None = None

    # --- embeddings ----------------------------------------------------------
    # Embeddings are a separate deployment decision from generation. The
    # retrieval quality of a regulatory corpus in Arabic and English rests on
    # the embedding model, and the model that reasons well is not necessarily
    # the model that embeds well - nor is it necessarily served by the same
    # platform. Left blank, embeddings follow LLM_TARGET and nothing changes.
    embedding_target: LLMTarget | None = None
    embedding_base_url: str = ""
    embedding_api_key: str = ""
    embedding_api_key_env: str = ""
    embedding_api_version: str = ""
    embedding_headers: str = ""

    # --- per-role model overrides -------------------------------------------
    llm_role_audit_reasoning_model: str = ""
    llm_role_document_analysis_model: str = ""
    llm_role_rag_generation_model: str = ""
    llm_role_report_generation_model: str = ""
    llm_role_classification_model: str = ""
    llm_role_sample_drafting_model: str = ""
    llm_role_case_chat_model: str = ""
    llm_role_hypothesis_model: str = ""
    llm_role_challenge_model: str = ""
    llm_role_translation_model: str = ""
    llm_embedding_model: str = ""
    llm_embedding_dimensions: int | None = None
    #: Texts per embedding request.
    #:
    #: A platform decision, not a preference. A local Ollama returns one vector
    #: per input for any batch; a gateway may embed only the first input and
    #: return one vector however many are sent - silently, with HTTP 200. The
    #: corpus would then hold one vector per batch of 64 and appear ingested.
    #: Set this to what the platform actually honours.
    llm_embedding_batch_size: int = 64
    #: Requests in flight at once. Only worth raising where the batch size is
    #: forced down to 1: a corpus of a few thousand chunks, one round trip
    #: each, otherwise runs past the request timeout and the ingestion is lost.
    llm_embedding_concurrency: int = 1

    #: Report sections drafted at the same time. Each is written from the same
    #: confirmed findings and reads none of the others, so they have no order
    #: to keep - drafting them one after another spent an auditor's minutes on
    #: a wait the work never needed. Bounded rather than unbounded because a
    #: long template would otherwise open a connection per section and get the
    #: whole draft rate limited, which is slower than the queue it replaced.
    llm_report_section_concurrency: int = 4

    #: JSON object keyed by role name, for overriding more than the model.
    llm_role_overrides: str = ""
    #: Named alternatives to the configured generation setup, as JSON, so a
    #: deployment can offer more than one and be switched between them without
    #: a redeploy: ``{"on this deployment": {"llm_target": "openai_compatible",
    #: "llm_default_model": "gemma3:4b", ...}}``.
    #:
    #: A profile is an overlay and never the whole configuration. Unset, or set
    #: to a name nothing defines, the settings are exactly what the environment
    #: says - which is what makes adding this change nothing until somebody
    #: chooses something.
    #:
    #: It carries no credential. Every endpoint a deployment offers is
    #: configured in the environment as it always was, keys included, and a
    #: profile selects between them; a key in here would be a secret in a
    #: database row, readable by anything that can read configuration.
    llm_profiles: str = ""

    # --- OpenAI-compatible endpoint (development / testing) -----------------
    # OpenAI compatibility is a protocol here, not a statement about who hosts
    # the model.
    openai_compatible_base_url: str = ""
    openai_compatible_api_key: str = ""
    #: Name of the environment variable holding the key, when indirection is preferred.
    openai_compatible_api_key_env: str = ""
    openai_compatible_api_version: str = ""
    openai_compatible_headers: str = ""

    # --- Anthropic (Claude) --------------------------------------------------
    anthropic_api_key: str = ""
    #: Name of the environment variable holding the key, when indirection is preferred.
    anthropic_api_key_env: str = ""
    #: Only for routing through a gateway; the SDK reaches Anthropic without it.
    #:
    #: Deliberately not ANTHROPIC_BASE_URL: developer tooling on the same
    #: machine sets that variable for its own purposes, and settings here read
    #: the bare environment. Inheriting it would silently point an audit at a
    #: host nobody chose, and the redacted config would show it as configured.
    anthropic_gateway_url: str = ""
    anthropic_model: str = ""
    anthropic_headers: str = ""

    # --- HUMAIN --------------------------------------------------------------
    humain_protocol: HumainProtocol = HumainProtocol.OPENAI
    humain_base_url: str = ""
    humain_api_key: str = ""
    humain_api_key_env: str = ""
    humain_api_version: str = ""
    humain_model: str = ""
    humain_headers: str = ""
    # Path B only. Left unset deliberately: these must come from HUMAIN's own
    # specification rather than being guessed. See docs/HUMAIN-INTEGRATION.md.
    humain_auth_header: str = ""
    humain_auth_scheme: str = ""
    humain_completions_path: str = ""
    humain_embeddings_path: str = ""

    # An unset optional setting is written as a blank line in the environment
    # file, because that is what .env.example ships and what its prose tells an
    # operator to leave behind ("leave blank for LLM_TARGET=echo", "blank means
    # follow LLM_TARGET"). The string fields above already read a blank as their
    # own empty default; the typed ones cannot, and pydantic rejects "" as a
    # float, an int and an enum member alike. Copying .env.example to .env
    # unedited - the one instruction at the top of that file - therefore failed
    # to start on five settings at once, before the database was even reached.
    # A blank is not a value, so it is read here as the absence of one.
    @field_validator(
        "llm_temperature",
        "llm_max_output_tokens",
        "llm_context_window",
        "llm_embedding_dimensions",
        "embedding_target",
        mode="before",
    )
    @classmethod
    def _blank_is_unset(cls, value: Any) -> Any:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    # ------------------------------------------------------------------ helpers
    def _resolve_secret(self, direct: str, env_name: str) -> str | None:
        """Prefers a direct value, else reads the named environment variable."""
        if direct:
            return direct
        if env_name:
            return os.environ.get(env_name) or None
        return None

    @property
    def is_humain(self) -> bool:
        return self.llm_target is LLMTarget.HUMAIN

    def endpoint(self) -> EndpointConfig:
        """Connection details for the configured target."""
        if self.llm_target is LLMTarget.ECHO:
            return EndpointConfig()

        if self.llm_target is LLMTarget.ANTHROPIC:
            return EndpointConfig(
                base_url=self.anthropic_gateway_url.rstrip("/") or None,
                api_key=self._resolve_secret(self.anthropic_api_key, self.anthropic_api_key_env),
                headers={
                    str(k): str(v)
                    for k, v in _parse_json_mapping(self.anthropic_headers, "ANTHROPIC_HEADERS").items()
                },
            )

        if self.llm_target is LLMTarget.HUMAIN:
            if not self.humain_base_url:
                raise LLMConfigurationError(
                    "HUMAIN_BASE_URL is required when LLM_TARGET=humain. "
                    "See docs/HUMAIN-INTEGRATION.md for the values to obtain."
                )
            return EndpointConfig(
                base_url=self.humain_base_url.rstrip("/"),
                api_key=self._resolve_secret(self.humain_api_key, self.humain_api_key_env),
                api_version=self.humain_api_version or None,
                headers={
                    str(k): str(v)
                    for k, v in _parse_json_mapping(self.humain_headers, "HUMAIN_HEADERS").items()
                },
                auth_header=self.humain_auth_header or None,
                auth_scheme=self.humain_auth_scheme or None,
                completions_path=self.humain_completions_path or None,
                embeddings_path=self.humain_embeddings_path or None,
            )

        if not self.openai_compatible_base_url:
            raise LLMConfigurationError(
                "OPENAI_COMPATIBLE_BASE_URL is required when LLM_TARGET=openai_compatible."
            )
        return EndpointConfig(
            base_url=self.openai_compatible_base_url.rstrip("/"),
            api_key=self._resolve_secret(self.openai_compatible_api_key, self.openai_compatible_api_key_env),
            api_version=self.openai_compatible_api_version or None,
            headers={
                str(k): str(v)
                for k, v in _parse_json_mapping(
                    self.openai_compatible_headers, "OPENAI_COMPATIBLE_HEADERS"
                ).items()
            },
        )

    @property
    def resolved_embedding_target(self) -> LLMTarget:
        """Where embeddings are computed. Follows the generation target unless
        one was set for embeddings specifically."""
        return self.embedding_target or self.llm_target

    @property
    def embeddings_are_representative(self) -> bool:
        """Whether the configured embedding model measures meaning.

        The offline stand-in derives its vectors from a hash of the words, so
        two passages are "close" when they happen to collide. That is fine for
        exercising the pipeline and useless for retrieval, and the difference
        has to be visible: a meaning-based arm that is really returning noise
        fills every result set, and a corpus that should have said "nothing
        here answers this" answers anyway.

        Stated here because this is where the stand-in is ours to describe.
        Nothing above the LLM layer knows which target is configured.
        """
        return self.resolved_embedding_target is not LLMTarget.ECHO

    def embedding_endpoint(self) -> EndpointConfig:
        """Connection details for the embedding platform.

        Falls back to the generation endpoint when no separate one is
        configured, so a single-platform deployment needs no extra settings.
        """
        if self.embedding_target is None:
            return self.endpoint()
        if self.embedding_target is LLMTarget.ECHO:
            return EndpointConfig()
        if not self.embedding_base_url:
            raise LLMConfigurationError(
                "EMBEDDING_BASE_URL is required when EMBEDDING_TARGET is set to a hosted platform."
            )
        return EndpointConfig(
            base_url=self.embedding_base_url.rstrip("/"),
            api_key=self._resolve_secret(self.embedding_api_key, self.embedding_api_key_env),
            api_version=self.embedding_api_version or None,
            headers={
                str(k): str(v)
                for k, v in _parse_json_mapping(self.embedding_headers, "EMBEDDING_HEADERS").items()
            },
        )

    # ------------------------------------------------------------- profiles
    #: What a profile may set, and nothing that is a secret.
    #:
    #: Closed rather than open: a credential does not belong in configuration a
    #: database row selects, so every ``*_api_key`` is absent and naming one is
    #: refused with the reason.
    GENERATION_FIELDS: ClassVar[frozenset[str]] = frozenset(
        {
            "llm_target",
            "llm_default_model",
            "llm_capabilities",
            "llm_reasoning_effort",
            "llm_max_output_tokens",
            "llm_max_concurrency",
            "llm_timeout_seconds",
            "llm_context_window",
            "llm_fallback_model",
            "llm_role_overrides",
        }
        | {f"llm_role_{role.name.lower()}_model" for role in ModelRole if role is not ModelRole.EMBEDDING}
    )

    #: What a profile may set about embeddings - all of it, or none of it.
    #:
    #: These were forbidden outright, because a corpus is bound to the model
    #: that produced its vectors and a profile that moved the model alone would
    #: leave retrieval returning nothing with everything reporting healthy. The
    #: ban was the wrong shape: generation served next to the application while
    #: retrieval still called out to a hosted service is not local, and the
    #: deployment that chose local is the one least able to see it.
    #:
    #: They move as a set because they are not independent. The throughput
    #: settings are properties of the endpoint, not preferences: this
    #: deployment's gateway returns exactly one vector however many texts are
    #: sent, so it embeds one at a time and sixteen at once, while the sidecar
    #: returns one per input and wants the opposite. A profile that moved the
    #: model and left the batching would either embed a sixty-fourth of the
    #: corpus looking perfectly ingested, or queue sixteen requests at a single
    #: process and call it parallelism.
    EMBEDDING_FIELDS: ClassVar[frozenset[str]] = frozenset(
        {
            "llm_embedding_model",
            "embedding_target",
            "embedding_base_url",
            "llm_embedding_dimensions",
            "llm_embedding_batch_size",
            "llm_embedding_concurrency",
        }
    )

    PROFILE_FIELDS: ClassVar[frozenset[str]] = GENERATION_FIELDS | EMBEDDING_FIELDS

    def at_most(self, wanted: int) -> int:
        """``wanted``, or what this deployment's endpoint will take.

        Called where work is about to be run in parallel, so the number the
        caller reasoned about is the one that applies unless a deployment has
        said its endpoint is narrower.
        """
        ceiling = self.llm_max_concurrency
        return wanted if ceiling <= 0 else max(1, min(wanted, ceiling))

    def profiles(self) -> dict[str, dict[str, Any]]:
        """Every alternative this deployment offers, by name."""
        found = _parse_json_mapping(self.llm_profiles, "LLM_PROFILES")
        for name, overlay in found.items():
            if not isinstance(overlay, dict):
                raise LLMConfigurationError(f"LLM_PROFILES['{name}'] must be a JSON object.")
            unknown = set(overlay) - self.PROFILE_FIELDS
            if unknown:
                raise LLMConfigurationError(
                    f"LLM_PROFILES['{name}'] sets {', '.join(sorted(unknown))}, which a profile may "
                    "not: it may name a target, the models serving each role and what they can do, "
                    "and where embeddings are produced. A credential belongs in the environment "
                    "rather than in a stored choice."
                )
            embedding = set(overlay) & self.EMBEDDING_FIELDS
            if embedding and "llm_embedding_model" not in overlay:
                raise LLMConfigurationError(
                    f"LLM_PROFILES['{name}'] moves embeddings ({', '.join(sorted(embedding))}) "
                    "without naming the model that produces them. A corpus is found only by a query "
                    "embedded under the same name, so the model is what decides whether retrieval "
                    "reaches anything - and the rest are properties of the endpoint it moves to."
                )
        return found

    def with_profile(self, name: str | None) -> "LLMSettings":
        """This configuration as the named profile would have it.

        An unknown name is refused rather than ignored. A deployment whose
        profile was renamed would otherwise go on answering on whatever the
        environment says, which is a different configuration from the one the
        screen reports - and the auditor reading a finding has no way to tell.
        """
        if not name:
            return self
        found = self.profiles()
        if name not in found:
            raise LLMConfigurationError(
                f"No profile named '{name}' is configured. "
                f"This deployment offers: {', '.join(sorted(found)) or 'none'}."
            )
        # Validated rather than copied over. model_copy writes values in
        # untouched, so a profile naming a target left llm_target a plain
        # string: every `is LLMTarget.X` comparison in the adapter factory
        # then failed and the deployment quietly built the wrong adapter.
        return type(self).model_validate({**self.model_dump(), **found[name]})

    def _role_override(self, role: ModelRole) -> dict[str, Any]:
        overrides = _parse_json_mapping(self.llm_role_overrides, "LLM_ROLE_OVERRIDES")
        value = overrides.get(role.value, {})
        if not isinstance(value, dict):
            raise LLMConfigurationError(f"LLM_ROLE_OVERRIDES['{role.value}'] must be a JSON object.")
        return value

    def _role_model_env(self, role: ModelRole) -> str:
        return {
            ModelRole.AUDIT_REASONING: self.llm_role_audit_reasoning_model,
            ModelRole.DOCUMENT_ANALYSIS: self.llm_role_document_analysis_model,
            ModelRole.RAG_GENERATION: self.llm_role_rag_generation_model,
            ModelRole.REPORT_GENERATION: self.llm_role_report_generation_model,
            ModelRole.CLASSIFICATION: self.llm_role_classification_model,
            ModelRole.SAMPLE_DRAFTING: self.llm_role_sample_drafting_model,
            ModelRole.CASE_CHAT: self.llm_role_case_chat_model,
            ModelRole.HYPOTHESIS: self.llm_role_hypothesis_model,
            ModelRole.CHALLENGE: self.llm_role_challenge_model,
            ModelRole.TRANSLATION: self.llm_role_translation_model,
            ModelRole.EMBEDDING: self.llm_embedding_model,
        }[role]

    #: The model this platform is pointed at when the operator names none. Only
    #: this module may hold a model name, and only as a default an operator can
    #: override with ANTHROPIC_MODEL or LLM_DEFAULT_MODEL.
    #: Claude Opus 5 - the reasoning here is a tax audit, and the cheaper models
    #: are a decision for whoever runs it rather than a default.
    _DEFAULT_ANTHROPIC_MODEL = "claude-opus-5"

    def _platform_model(self) -> str:
        """What the operator named on the target itself. Never a default.

        The built-in default moved out of here to :meth:`_platform_default`,
        because this is read before LLM_DEFAULT_MODEL and a default that
        outranks a setting is not a default - it is an override nobody asked
        for. On the Anthropic target it silently shadowed every deployment's
        GENERATION_MODEL: the value was rendered into the service, read by the
        settings, and lost to a constant two lines further down.
        """
        if self.llm_target is LLMTarget.ANTHROPIC:
            return self.anthropic_model
        if self.llm_target is LLMTarget.HUMAIN:
            return self.humain_model
        if self.llm_target is LLMTarget.ECHO:
            return self.llm_default_model or "echo-model"
        return ""

    def _platform_default(self) -> str:
        """The last resort, so a key alone is still enough to start."""
        if self.llm_target is LLMTarget.ANTHROPIC:
            return self._DEFAULT_ANTHROPIC_MODEL
        return ""

    def _platform_capabilities(self) -> str:
        """What the target is known to provide when nothing has been declared.

        Only the echo adapter answers here, because it is our own code and we
        know exactly what it emulates. A real platform stays undeclared: we
        cannot interrogate a HUMAIN deployment, so the operator must say.
        """
        if self.llm_target is LLMTarget.ECHO:
            return ECHO_CAPABILITIES
        return ""

    def resolve_model(self, role: ModelRole) -> ModelSpec:
        """Builds the :class:`ModelSpec` serving ``role``."""
        override = self._role_override(role)

        model = str(
            override.get("model")
            or self._role_model_env(role)
            or self._platform_model()
            or self.llm_default_model
            or self._platform_default()
            or ""
        )
        if not model:
            raise LLMConfigurationError(
                f"No model configured for role {role.value}. Set one of: "
                f"LLM_ROLE_OVERRIDES['{role.value}'].model, {role.value} via its own variable, "
                f"the platform model (e.g. HUMAIN_MODEL), or LLM_DEFAULT_MODEL."
            )

        raw_capabilities = override.get(
            "capabilities", self.llm_capabilities or self._platform_capabilities()
        )
        try:
            capabilities = parse_capabilities(
                raw_capabilities if isinstance(raw_capabilities, str) else ",".join(raw_capabilities)
            )
        except ValueError as error:
            raise LLMConfigurationError(f"Invalid capabilities for role {role.value}: {error}") from error

        fallback = override.get("fallback_model", self.llm_fallback_model) or None
        if fallback == model:
            fallback = None  # A fallback identical to the primary buys nothing.

        return ModelSpec(
            role=role,
            model=model,
            capabilities=capabilities,
            temperature=override.get("temperature", self.llm_temperature),
            # Blank is absence, not an empty value to send.
            # Blank is absence, not an empty value to send. Resolved in the
            # order the deployment would expect: this role's own override, then
            # the deployment-wide setting, then what the role itself asks for.
            # The role is last because it is a floor, not a policy - an
            # operator who names an effort means it.
            reasoning_effort=(
                str(
                    override.get("reasoning_effort")
                    or self.llm_reasoning_effort
                    or DEFAULT_EFFORT.get(role, "")
                    or ""
                )
                or None
            ),
            max_output_tokens=override.get("max_output_tokens", self.llm_max_output_tokens),
            timeout_seconds=float(override.get("timeout_seconds", self.llm_timeout_seconds)),
            max_retries=int(override.get("max_retries", self.llm_max_retries)),
            fallback_model=fallback,
            context_window=override.get("context_window", self.llm_context_window),
            dimensions=override.get("dimensions", self.llm_embedding_dimensions),
        )

    def describe(self) -> dict[str, Any]:
        """Redacted snapshot of the active configuration, safe to expose."""
        roles: dict[str, Any] = {}
        for role in ModelRole:
            try:
                roles[role.value] = self.resolve_model(role).describe()
            except LLMConfigurationError as error:
                roles[role.value] = {"role": role.value, "error": str(error)}

        try:
            endpoint = self.endpoint().redacted()
        except LLMConfigurationError as error:
            endpoint = {"error": str(error)}

        try:
            embedding_endpoint = self.embedding_endpoint().redacted()
        except LLMConfigurationError as error:
            embedding_endpoint = {"error": str(error)}

        return {
            "target": self.llm_target.value,
            "humain_protocol": self.humain_protocol.value if self.is_humain else None,
            "endpoint": endpoint,
            "embedding_target": self.resolved_embedding_target.value,
            "embedding_endpoint": embedding_endpoint,
            "roles": roles,
        }


@lru_cache
def get_llm_settings() -> LLMSettings:
    return LLMSettings()
