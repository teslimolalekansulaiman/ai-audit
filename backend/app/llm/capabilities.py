"""Model capabilities.

Agents declare what they need; the infrastructure layer checks that against what
the configured model is declared to support. A shortfall fails loudly rather
than silently degrading the audit behaviour.

Capabilities are configuration, not introspection: we cannot interrogate a
HUMAIN deployment for its feature set, so the operator declares it.
"""

from dataclasses import dataclass, field
from enum import StrEnum


class Capability(StrEnum):
    TOOL_CALLING = "tool_calling"
    JSON_OUTPUT = "json_output"
    VISION = "vision"
    DOCUMENT_UNDERSTANDING = "document_understanding"
    STREAMING = "streaming"
    REASONING_CONTROLS = "reasoning_controls"
    TEMPERATURE = "temperature"
    EMBEDDINGS = "embeddings"


def parse_capabilities(raw: str) -> frozenset[Capability]:
    """Parses a comma-separated capability list, rejecting unknown names."""
    if not raw or not raw.strip():
        return frozenset()

    parsed: set[Capability] = set()
    unknown: list[str] = []
    for item in raw.split(","):
        name = item.strip().lower()
        if not name:
            continue
        try:
            parsed.add(Capability(name))
        except ValueError:
            unknown.append(name)

    if unknown:
        supported = ", ".join(sorted(c.value for c in Capability))
        raise ValueError(
            f"Unknown model capability/capabilities: {', '.join(unknown)}. Supported: {supported}."
        )
    return frozenset(parsed)


@dataclass(frozen=True, slots=True)
class CapabilityRequirement:
    """What an agent needs from whichever model is configured for its role."""

    capabilities: frozenset[Capability] = field(default_factory=frozenset)
    #: Minimum usable context window in tokens, when the agent depends on one.
    min_context_window: int | None = None

    def merge(self, other: "CapabilityRequirement | None") -> "CapabilityRequirement":
        if other is None:
            return self
        windows = [w for w in (self.min_context_window, other.min_context_window) if w is not None]
        return CapabilityRequirement(
            capabilities=self.capabilities | other.capabilities,
            min_context_window=max(windows) if windows else None,
        )


def requires(*capabilities: Capability, min_context_window: int | None = None) -> CapabilityRequirement:
    """Convenience constructor so agent declarations read cleanly."""
    return CapabilityRequirement(frozenset(capabilities), min_context_window)
