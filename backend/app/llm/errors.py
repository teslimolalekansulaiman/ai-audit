"""Errors raised by the LLM infrastructure layer.

Application code catches these; it never sees a provider SDK exception, because
adapters translate what they get into one of these.
"""


class LLMError(Exception):
    """Base class for every LLM infrastructure failure."""


class LLMConfigurationError(LLMError):
    """Configuration is missing, incomplete or contradictory."""


class UnsupportedCapabilityError(LLMError):
    """The configured model cannot satisfy what the caller requires.

    Raised instead of quietly dropping tools, structured output or context.
    """


class LLMRequestError(LLMError):
    """The call to the model failed (transport, auth, rate limit, bad response)."""


class PendingHumainSpecification(LLMConfigurationError):
    """A HUMAIN-native detail is not yet known.

    Raised only from the HUMAIN native adapter, and only for the parts of the
    request/response contract that must come from HUMAIN's own API
    documentation. Nothing is invented to fill the gap; see
    docs/HUMAIN-INTEGRATION.md.
    """
