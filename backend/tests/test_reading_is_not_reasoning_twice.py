"""How much thinking a role is worth is a property of the role.

Pointing the reading role at its own model is half of "reading is not
reasoning". The other half is depth, and it was missing in a way that looked
like nothing: the setting existed, the settings resolved it per role and put it
on the request, and the Anthropic adapter dropped it - so every call thought at
the model's own default however the deployment was configured.

Which is the expensive kind of silence. A reader deliberating over each
purchase description is latency the round pays per line and gets nothing back:
whether a line is hospitality does not improve with deliberation, and every
figure that follows is summed in Python from the rows the model named.

So: the roles that read declare low, the roles that produce findings are left
alone, an operator who names an effort outranks both, and the adapter sends
what it was given.
"""

import json

from app.llm.adapters.anthropic_adapter import AnthropicAdapter
from app.llm.config import EndpointConfig, LLMSettings
from app.llm.roles import DEFAULT_EFFORT, GENERATION_ROLES, ModelRole
from app.llm.types import CompletionRequest, Message, Role

#: Roles whose answer is a label, a reading or a reply someone is waiting for.
READS = (
    ModelRole.DOCUMENT_ANALYSIS,
    ModelRole.CLASSIFICATION,
    ModelRole.SAMPLE_DRAFTING,
    ModelRole.CASE_CHAT,
    ModelRole.TRANSLATION,
)
#: Roles whose answer is the judgement an auditor signs.
REASONS = (
    ModelRole.AUDIT_REASONING,
    ModelRole.RAG_GENERATION,
    ModelRole.REPORT_GENERATION,
)


def settings(**extra) -> LLMSettings:
    base = {
        "llm_target": "anthropic",
        "anthropic_api_key": "test-key-not-a-real-one",
        "llm_capabilities": "json_output,document_understanding,reasoning_controls",
    }
    return LLMSettings(**{**base, **extra})


class TestWhatEachRoleAsksFor:
    def test_the_roles_that_read_ask_for_less(self):
        for role in READS:
            assert settings().resolve_model(role).reasoning_effort == "low", role.value

    def test_the_roles_that_produce_findings_are_left_at_the_models_own_depth(self):
        """Absent, not "high": the default is the model's to choose, and
        naming a level here would go stale the next time one changes."""
        for role in REASONS:
            assert settings().resolve_model(role).reasoning_effort is None, role.value

    def test_every_default_names_a_role_that_generates(self):
        """A default against the embedding role would never be read."""
        for role in DEFAULT_EFFORT:
            assert role in GENERATION_ROLES, f"{role.value} produces no text"


class TestWhoOutranksWhom:
    def test_a_deployment_wide_effort_wins_over_the_roles_floor(self):
        """An operator who names one means it, for every role."""
        resolved = settings(llm_reasoning_effort="high")

        for role in READS:
            assert resolved.resolve_model(role).reasoning_effort == "high", role.value

    def test_a_role_override_wins_over_both(self):
        resolved = settings(
            llm_reasoning_effort="high",
            llm_role_overrides=json.dumps({ModelRole.DOCUMENT_ANALYSIS.value: {"reasoning_effort": "max"}}),
        )

        assert resolved.resolve_model(ModelRole.DOCUMENT_ANALYSIS).reasoning_effort == "max"
        # And the roles it did not name still follow the deployment.
        assert resolved.resolve_model(ModelRole.CLASSIFICATION).reasoning_effort == "high"

    def test_an_undeclared_capability_still_drops_it(self):
        """The service drops what the model was not declared able to take, and
        records the omission. Checked here because the role default must not
        become a way around that gate."""
        resolved = settings(llm_capabilities="json_output")

        # Resolution still reports what the role wants...
        assert resolved.resolve_model(ModelRole.DOCUMENT_ANALYSIS).reasoning_effort == "low"
        # ...and the capability that would let it be sent is absent.
        assert "reasoning_controls" not in resolved.resolve_model(ModelRole.DOCUMENT_ANALYSIS).capabilities


class _Stream:
    """Stands in for the streaming context manager, recording nothing."""

    def __init__(self, message):
        self._message = message

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return False

    async def get_final_message(self):
        return self._message


class _Message:
    """The shape the adapter reads back: text blocks, usage, stop reason."""

    class _Block:
        type = "text"
        text = '{"kind": "hospitality"}'

    content = [_Block()]
    model = "claude-sonnet-4-6"
    usage = None
    stop_reason = "end_turn"


class _Client:
    """Records the kwargs the adapter sends, through with_options()."""

    def __init__(self, sink: dict):
        self.sink = sink
        outer = self

        class _Messages:
            def stream(self, **kwargs):
                outer.sink.update(kwargs)
                return _Stream(_Message())

        class _Beta:
            messages = _Messages()

        self.beta = _Beta()

    def with_options(self, **_):
        return self


class TestTheAdapterSendsIt:
    async def _sent(self, effort: str | None) -> dict:
        sink: dict = {}
        adapter = AnthropicAdapter(
            EndpointConfig(base_url=None, api_key="test-key-not-a-real-one", headers={})
        )
        adapter._client = _Client(sink)

        await adapter.complete(
            CompletionRequest(
                model="claude-sonnet-4-6",
                messages=[Message(role=Role.USER, content="Is this line hospitality?")],
                max_output_tokens=256,
                reasoning_effort=effort,
            )
        )
        return sink

    async def test_an_effort_reaches_the_request_as_output_config(self):
        assert (await self._sent("low")).get("output_config") == {"effort": "low"}

    async def test_no_effort_sends_no_output_config(self):
        """The roles that produce findings send nothing, which leaves the depth
        to the model rather than to a constant written here."""
        assert "output_config" not in await self._sent(None)

    async def test_adaptive_thinking_is_still_asked_for(self):
        """Effort directs the thinking; it does not replace it."""
        assert (await self._sent("low")).get("thinking") == {"type": "adaptive"}
