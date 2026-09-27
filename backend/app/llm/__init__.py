"""LLM infrastructure.

HUMAIN-first, provider-agnostic. Application code imports only from this
package's public surface and works in terms of roles and capabilities:

    from app.llm import LLMService, ModelRole, Capability, requires

Nothing above this package may import an adapter, LiteLLM or a provider SDK.
"""

from .capabilities import Capability, CapabilityRequirement, requires
from .config import HumainProtocol, LLMSettings, LLMTarget, ModelSpec, get_llm_settings
from .errors import (
    LLMConfigurationError,
    LLMError,
    LLMRequestError,
    PendingHumainSpecification,
    UnsupportedCapabilityError,
)
from .probe import Probe, probe_all, probe_json
from .roles import GENERATION_ROLES, ModelRole
from .service import LLMService, get_llm_service
from .tracing import InMemoryTraceSink, LLMTrace, LoggingTraceSink, TraceSink
from .types import (
    CallContext,
    CompletionResult,
    EmbeddingResult,
    Message,
    Role,
    ToolRequest,
    asked_for_tools,
    system,
    tool_result,
    user,
)

__all__ = [
    "probe_json",
    "probe_all",
    "GENERATION_ROLES",
    "CallContext",
    "Capability",
    "CapabilityRequirement",
    "CompletionResult",
    "EmbeddingResult",
    "HumainProtocol",
    "InMemoryTraceSink",
    "LLMConfigurationError",
    "LLMError",
    "LLMRequestError",
    "LLMService",
    "LLMSettings",
    "LLMTarget",
    "LLMTrace",
    "LoggingTraceSink",
    "Message",
    "ModelRole",
    "ModelSpec",
    "Probe",
    "PendingHumainSpecification",
    "Role",
    "ToolRequest",
    "TraceSink",
    "UnsupportedCapabilityError",
    "get_llm_service",
    "get_llm_settings",
    "requires",
    "asked_for_tools",
    "system",
    "tool_result",
    "user",
]
