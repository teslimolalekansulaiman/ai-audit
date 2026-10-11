"""A JSON object asked for, and a JSON object required, are different promises.

``json_output`` appends a sentence to the system prompt. It worked for as long
as something upstream turned it into a constraint - an OpenAI-shaped gateway
sending ``response_format`` to a model that enforced it. On Anthropic's own API
there is no such mode, so the sentence is all there was, and the one call long
enough to drift drifted: the whole-case investigator answered with 1854
characters of prose, was told by name which format was wanted, and did it again.

A schema is enforced by the provider. Two things about it are worth testing.

The first is that it constrains the envelope and nothing else. A schema
enumerating every field of a finding would trade prose for silent truncation -
the worse failure, because an auditor can see that an answer is not JSON and
cannot see that a hypothesis was dropped for not fitting a shape.

The second is the fallback. The shape a provider accepts is the provider's to
decide, and nothing here can verify it before sending. So a refused schema costs
one call rather than the round, and what the second call falls back to is the
contract that was in force before.
"""

from typing import Any

import pytest
from anthropic import APIStatusError

from app.ai.case_investigator import REPLY_SCHEMA, _is_reply
from app.llm.adapters.anthropic_adapter import AnthropicAdapter
from app.llm.config import EndpointConfig
from app.llm.errors import LLMRequestError
from app.llm.types import CompletionRequest, Message, Role


class _Block:
    type = "text"
    text = '{"looks": []}'


class _Message:
    content = [_Block()]
    model = "claude-opus-5-5"
    usage = None
    stop_reason = "end_turn"


class _Stream:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return False

    async def get_final_message(self):
        return _Message()


class _Refused(APIStatusError):
    """A 400 the way the provider sends one for a shape it will not take.

    Subclassed rather than constructed: the SDK's own initialiser wants a real
    httpx response, and what the adapter branches on is the type and the status
    code. Building a transport round-trip to carry two attributes would test the
    SDK rather than the fallback.
    """

    def __init__(self, message: str = "output_config.format: unsupported schema"):
        self.status_code = 400
        Exception.__init__(self, message)


class _Client:
    """Records each attempt, and may refuse the ones carrying a schema."""

    def __init__(self, refuse_schema: bool = False, refuse_all: bool = False):
        self.attempts: list[dict[str, Any]] = []
        outer = self

        class _Messages:
            def stream(self, **kwargs):
                outer.attempts.append(kwargs)
                config = kwargs.get("output_config") or {}
                if refuse_all or (refuse_schema and "format" in config):
                    raise _Refused()
                return _Stream()

        class _Beta:
            messages = _Messages()

        self.beta = _Beta()

    def with_options(self, **_):
        return self


def adapter_and_client(**kw) -> tuple[AnthropicAdapter, _Client]:
    adapter = AnthropicAdapter(EndpointConfig(base_url=None, api_key="test-key-not-a-real-one", headers={}))
    client = _Client(**kw)
    adapter._client = client  # type: ignore[assignment]
    return adapter, client


def request(**kw) -> CompletionRequest:
    base: dict[str, Any] = {
        "model": "claude-opus-5-5",
        "messages": [Message(role=Role.USER, content="Investigate this case.")],
        "max_output_tokens": 4096,
        "json_output": True,
    }
    return CompletionRequest(**{**base, **kw})


class TestTheEnvelopeAndNothingInside:
    def test_it_constrains_what_is_reply_tests_and_no_more(self):
        assert set(REPLY_SCHEMA["properties"]) == {"looks", "report"}

    def test_the_contents_of_a_report_are_left_free(self):
        """Where the engine judges a finding, and can say why it rejected one."""
        assert REPLY_SCHEMA["properties"]["report"] == {"type": "object"}
        assert "properties" not in REPLY_SCHEMA["properties"]["report"]

    def test_both_shapes_the_loop_accepts_are_expressible(self):
        assert _is_reply({"looks": []}) and _is_reply({"report": {}})

    def test_prose_is_not_a_reply(self):
        assert not _is_reply({"analysis": "The taxpayer appears to have..."})


class TestWhatTheAdapterSends:
    async def test_a_schema_is_sent_as_output_config_format(self):
        adapter, client = adapter_and_client()

        await adapter.complete(request(json_schema=REPLY_SCHEMA))

        sent = client.attempts[0]["output_config"]["format"]
        assert sent == {"type": "json_schema", "schema": dict(REPLY_SCHEMA)}

    async def test_it_shares_output_config_with_effort(self):
        """Both live under one key, so building them apart would drop one."""
        adapter, client = adapter_and_client()

        await adapter.complete(request(json_schema=REPLY_SCHEMA, reasoning_effort="low"))

        config = client.attempts[0]["output_config"]
        assert config["effort"] == "low" and "format" in config

    async def test_no_schema_sends_no_format(self):
        adapter, client = adapter_and_client()

        await adapter.complete(request())

        assert "output_config" not in client.attempts[0]

    async def test_a_turn_carrying_tools_is_never_constrained(self):
        """Constraining the answer to an object would forbid the one other
        thing the model is allowed to do, which is ask for a tool."""
        adapter, client = adapter_and_client()

        await adapter.complete(
            request(json_schema=REPLY_SCHEMA, tools=({"name": "measure", "input_schema": {}},))
        )

        assert "output_config" not in client.attempts[0]


class TestWhenTheProviderRefusesTheSchema:
    async def test_it_asks_again_without_it_rather_than_failing_the_round(self):
        adapter, client = adapter_and_client(refuse_schema=True)

        result = await adapter.complete(request(json_schema=REPLY_SCHEMA))

        assert result.text == '{"looks": []}'
        assert len(client.attempts) == 2
        assert "format" not in (client.attempts[1].get("output_config") or {})

    async def test_the_effort_beside_it_is_kept(self):
        """It was not what was refused."""
        adapter, client = adapter_and_client(refuse_schema=True)

        await adapter.complete(request(json_schema=REPLY_SCHEMA, reasoning_effort="low"))

        assert client.attempts[1]["output_config"] == {"effort": "low"}

    async def test_output_config_goes_away_entirely_when_nothing_else_was_in_it(self):
        adapter, client = adapter_and_client(refuse_schema=True)

        await adapter.complete(request(json_schema=REPLY_SCHEMA))

        assert "output_config" not in client.attempts[1]

    async def test_it_is_tried_once_and_not_in_a_loop(self):
        adapter, client = adapter_and_client(refuse_all=True)

        with pytest.raises(LLMRequestError):
            await adapter.complete(request(json_schema=REPLY_SCHEMA))

        assert len(client.attempts) == 2

    async def test_a_400_on_a_request_with_no_schema_is_raised_not_retried(self):
        """The fallback exists for a refused shape, not as a general retry."""
        adapter, client = adapter_and_client(refuse_all=True)

        with pytest.raises(LLMRequestError):
            await adapter.complete(request())

        assert len(client.attempts) == 1
