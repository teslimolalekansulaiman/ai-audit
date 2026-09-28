"""HUMAIN native adapter - integration Path B.

Used when the HUMAIN environment exposes its own API contract rather than an
OpenAI-compatible one. Everything HUMAIN-specific lives here and nowhere else:
agents, RAG, prompts, regulatory logic and report generation are unaware that
this file exists.

Status: the transport below (URL, authentication header, timeout, retries) is
already configuration-driven, but the two request/response mapping functions
raise :class:`PendingHumainSpecification` because HUMAIN's payload schema has
not been supplied. Nothing is guessed - inventing a schema would produce code
that silently fails against the real service. When the specification arrives,
only ``_build_completion_payload``, ``_parse_completion_response`` and their
embedding counterparts change; no other file in the repository does.

See docs/HUMAIN-INTEGRATION.md for the exact items still required.
"""

from typing import Any

from ..config import EndpointConfig
from ..errors import LLMConfigurationError, LLMRequestError, PendingHumainSpecification
from ..types import CompletionRequest, CompletionResult, EmbeddingRequest, EmbeddingResult
from .base import LLMAdapter

_PENDING = (
    "HUMAIN native protocol is selected (HUMAIN_PROTOCOL=native) but its {kind} "
    "schema has not been supplied, so it cannot be implemented without guessing. "
    "Either set HUMAIN_PROTOCOL=openai if the endpoint is OpenAI-compatible, or "
    "complete the mapping in app/llm/adapters/humain.py using HUMAIN's published "
    "specification. See docs/HUMAIN-INTEGRATION.md."
)


def _build_completion_payload(request: CompletionRequest) -> dict[str, Any]:
    raise PendingHumainSpecification(_PENDING.format(kind="completion request"))


def _parse_completion_response(payload: Any, requested_model: str) -> CompletionResult:
    raise PendingHumainSpecification(_PENDING.format(kind="completion response"))


def _build_embedding_payload(request: EmbeddingRequest) -> dict[str, Any]:
    raise PendingHumainSpecification(_PENDING.format(kind="embedding request"))


def _parse_embedding_response(payload: Any, requested_model: str) -> EmbeddingResult:
    raise PendingHumainSpecification(_PENDING.format(kind="embedding response"))


#: The first wait between attempts, doubling after that: 0.5s, then 1s. Short
#: enough that an auditor watching the panel does not notice it against a call
#: that takes tens of seconds, long enough to be on the other side of the blip
#: that a gateway restarting produces.
RETRY_BACKOFF_SECONDS = 0.5

#: Rejections that mean "later" rather than "no", and so are worth asking again.
_RETRYABLE_STATUSES = frozenset({408, 409, 425, 429, 500, 502, 503, 504})


def _worth_retrying(error: Exception) -> bool:
    """Whether asking again could plausibly get a different answer.

    A reply the gateway sent is its judgement on this request, and a judgement
    does not change for being asked twice - except where it says the request
    arrived at a bad moment. Anything that never reached a reply (a refused
    connection, a timeout, a dropped socket) is the case retrying exists for.
    """
    import httpx

    if isinstance(error, httpx.HTTPStatusError):
        return error.response.status_code in _RETRYABLE_STATUSES
    # No reply at all: connection refused, DNS, TLS, timeout, a socket closed
    # mid-response. Every one of them can be a different answer a second later.
    return isinstance(error, httpx.TransportError)


def _tried(error: Exception | None, attempts: int) -> str:
    """How many attempts were actually spent, for the error to say so.

    A rejection breaks out of the loop on the first reply, so reporting the
    configured ceiling would claim work nobody did - and an operator reading
    "failed after 3 attempts" about a 400 goes looking for a flaky network.
    """
    spent = attempts if _worth_retrying(error) else 1 if error is not None else attempts
    return "1 attempt" if spent == 1 else f"{spent} attempts"


class HumainNativeAdapter(LLMAdapter):
    name = "humain-native"

    def __init__(self, endpoint: EndpointConfig) -> None:
        self._endpoint = endpoint

    def _headers(self) -> dict[str, str]:
        """Authentication exactly as HUMAIN specifies it, from configuration."""
        headers = {"Content-Type": "application/json", **self._endpoint.headers}
        if self._endpoint.api_key:
            if not self._endpoint.auth_header:
                raise LLMConfigurationError(
                    "HUMAIN_AUTH_HEADER must name the header HUMAIN expects the credential in. "
                    "It is intentionally unset by default rather than assumed."
                )
            scheme = f"{self._endpoint.auth_scheme} " if self._endpoint.auth_scheme else ""
            headers[self._endpoint.auth_header] = f"{scheme}{self._endpoint.api_key}"
        return headers

    def _url(self, path: str | None, kind: str) -> str:
        if not path:
            raise LLMConfigurationError(
                f"HUMAIN_{kind.upper()}_PATH is required for the native protocol and is not set. "
                "See docs/HUMAIN-INTEGRATION.md."
            )
        return f"{self._endpoint.base_url}/{path.lstrip('/')}"

    async def _post(self, url: str, payload: dict[str, Any], timeout: float, retries: int) -> Any:
        """One request, retried where a retry could plausibly succeed.

        Two things were wrong with retrying everything immediately.

        A retry with no pause is barely a retry: a gateway briefly unavailable is
        unavailable for longer than the microseconds it takes to ask three times,
        so all three failed and the attempts bought nothing but the appearance of
        resilience. There is a wait between them now, doubling.

        And a request the gateway rejected on its merits cannot pass on the
        second attempt. A malformed payload, an unsupported parameter, a bad key:
        asking again is the same rejection twice more, and it delays the real
        answer - the one naming what is wrong - reaching the auditor by however
        long the waits take. Those fail on the first reply. A timeout and a
        rate limit are the exceptions, being the two rejections that say
        *later*, not *no*.
        """
        import asyncio

        import httpx

        last_error: Exception | None = None
        attempts = max(1, retries + 1)
        for attempt in range(attempts):
            try:
                async with httpx.AsyncClient(timeout=timeout) as client:
                    response = await client.post(url, json=payload, headers=self._headers())
                    response.raise_for_status()
                    return response.json()
            except Exception as error:  # noqa: BLE001 - normalised below
                last_error = error
                if not _worth_retrying(error) or attempt == attempts - 1:
                    break
                await asyncio.sleep(RETRY_BACKOFF_SECONDS * (2**attempt))
        raise LLMRequestError(
            f"{self.name} request failed after "
            f"{_tried(last_error, attempts)}: {type(last_error).__name__}: {last_error}"
        ) from last_error

    async def complete(self, request: CompletionRequest) -> CompletionResult:
        payload = _build_completion_payload(request)
        raw = await self._post(
            self._url(self._endpoint.completions_path, "completions"),
            payload,
            request.timeout_seconds,
            request.max_retries,
        )
        return _parse_completion_response(raw, request.model)

    async def embed(self, request: EmbeddingRequest) -> EmbeddingResult:
        payload = _build_embedding_payload(request)
        raw = await self._post(
            self._url(self._endpoint.embeddings_path, "embeddings"),
            payload,
            request.timeout_seconds,
            request.max_retries,
        )
        return _parse_embedding_response(raw, request.model)
