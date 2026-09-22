"""A model declared able to return JSON, and the round that completes with nothing in it.

A deployment declared ``json_output`` for a model that does not honour it.
Every check the platform makes passed: readiness reported the investigation as
available, because a model *was* configured, and nothing had asked it anything.
The first sign was an audit screen carrying no hypotheses, no business profile
and no reading of the registers - and beneath it one sentence, "the model
configured for audit reasoning did not return a JSON object", which is a symptom
four steps from its cause and not something an operator can act on.

Capabilities being a declaration is right: a deployment cannot be interrogated
for its feature set. Believing the declaration without ever testing it is a check
reporting a pass without looking, which is the one thing this engine exists never
to do to an auditor. It should not do it to an operator either.

Two halves, and the second is the one that bit hardest.

**Asking.** :func:`probe_json` puts one small question with a known answer to the
model a role actually resolves to, and says what came back - including the first
of what it said, because "did not return JSON" is not actionable and "returned
``Sure! Here is the JSON:``" is. It uses the reader the agents use, so it cannot
report a failure the platform would have coped with.

**Not guessing.** Pulling the reader apart to test it turned up two answers it
was getting silently wrong. A model that restated the shape it had been asked
for and then answered had written two objects, and the reader took the first -
the example, not the answer. A model that returned a top-level array had its
first element lifted out and returned as though it were the whole reply. Neither
refused; both put a value nobody produced into an audit file, which is the one
thing the module's own docstring promises it will never do.
"""

import pytest

from app.ai.parsing import parse_object as parse_via_ai_layer
from app.llm import (
    InMemoryTraceSink,
    LLMService,
    LLMSettings,
    ModelRole,
    probe_all,
    probe_json,
)
from app.llm.adapters.base import LLMAdapter
from app.llm.adapters.echo import EchoAdapter
from app.llm.errors import LLMRequestError
from app.llm.reading import parse_object
from app.llm.types import CompletionResult, EmbeddingResult, TokenUsage


class SaysAdapter(LLMAdapter):
    """Answers with whatever it was constructed with, however un-JSON."""

    name = "says"

    def __init__(self, text: str, finish_reason: str = "stop") -> None:
        self.text = text
        self.finish_reason = finish_reason

    async def complete(self, request) -> CompletionResult:
        return CompletionResult(
            text=self.text,
            model=request.model,
            usage=TokenUsage(),
            finish_reason=self.finish_reason,
        )

    async def embed(self, request) -> EmbeddingResult:  # pragma: no cover - unused
        raise NotImplementedError


class RefusesAdapter(LLMAdapter):
    """Cannot be reached at all."""

    name = "refuses"

    async def complete(self, request):
        raise LLMRequestError("simulated upstream failure")

    async def embed(self, request):  # pragma: no cover - unused
        raise NotImplementedError


def service(adapter=None, **settings) -> LLMService:
    base = {
        "llm_target": "echo",
        "llm_default_model": "test-model",
        "llm_capabilities": "json_output,temperature",
    }
    return LLMService(
        LLMSettings(**{**base, **settings}),
        adapter=adapter or EchoAdapter(),
        trace_sink=InMemoryTraceSink(),
    )


class TestTheReaderNoLongerGuesses:
    """Both of these used to return a value, and the value was wrong."""

    def test_an_example_before_the_answer_is_not_the_answer(self):
        said = 'You asked for {"x": 1}. Here is mine: {"hypotheses": [{"explanation": "a"}]}'
        assert parse_object(said) is None, "it used to return the model's own example"

    def test_a_top_level_array_is_not_reached_into(self):
        """Asked for an object, given a list. Lifting its first entry out returns
        a fragment of an answer as though it were the whole of one."""
        assert parse_object('[{"explanation": "a"}, {"explanation": "b"}]') is None

    @pytest.mark.parametrize(
        "said,expected",
        [
            ('{"ok": true}', {"ok": True}),
            ('```json\n{"ok": true}\n```', {"ok": True}),
            ('Here is the JSON:\n```json\n{"ok": true}\n```', {"ok": True}),
            ('Sure! {"ok": true}', {"ok": True}),
            ('{"a": {"b": {"c": 1}}}', {"a": {"b": {"c": 1}}}),
            ('{"note": "a } brace in a string"}', {"note": "a } brace in a string"}),
        ],
    )
    def test_it_is_still_tolerant_of_formatting(self, said, expected):
        """The leniency that lets smaller models work at all is untouched. Only
        the guessing went."""
        assert parse_object(said) == expected

    def test_a_truncated_object_is_never_repaired(self):
        assert parse_object('{"hypotheses": [{"explanation": "cut off mid') is None

    def test_the_ai_layer_reads_through_the_same_function(self):
        """It moved down a layer so the probe could share it. If the re-export
        ever became a second implementation the two would drift, and the probe
        would start reporting failures the platform copes with."""
        assert parse_via_ai_layer is parse_object


class TestAskingTheModelRatherThanBelievingTheDeclaration:
    @pytest.mark.asyncio
    async def test_a_model_that_answers_in_json_is_reported_usable(self):
        probe = await probe_json(service(), ModelRole.AUDIT_REASONING)
        assert probe.usable
        assert probe.returned_json
        assert probe.declared

    @pytest.mark.asyncio
    async def test_a_model_that_answers_in_prose_is_caught(self):
        """The case that shipped. It is declared, it is reachable, it answers -
        and every stage that needs JSON comes back empty."""
        probe = await probe_json(
            service(adapter=SaysAdapter("Sure! I can help with that.")), ModelRole.AUDIT_REASONING
        )
        assert probe.reached
        assert not probe.returned_json
        assert not probe.usable
        assert "does not honour it" in probe.diagnosis

    @pytest.mark.asyncio
    async def test_it_quotes_what_the_model_actually_said(self):
        """The whole value of the call. The prompt carries no case content, so
        there is nothing here to withhold."""
        probe = await probe_json(
            service(adapter=SaysAdapter("I'm afraid I can't do that.")), ModelRole.AUDIT_REASONING
        )
        assert "I'm afraid I can't do that." in probe.excerpt

    @pytest.mark.asyncio
    async def test_running_out_of_room_is_not_blamed_on_the_model(self):
        """A different fault with the same symptom, and a different fix. Telling
        an operator their model cannot do JSON when the ceiling is too low sends
        them to replace a model that was working."""
        probe = await probe_json(
            service(adapter=SaysAdapter('{"hypotheses": [{"expl', finish_reason="length")),
            ModelRole.AUDIT_REASONING,
        )
        assert not probe.usable
        assert "LLM_MAX_OUTPUT_TOKENS" in probe.diagnosis
        assert "never" in probe.diagnosis, "and it still does not repair the object"

    @pytest.mark.asyncio
    async def test_an_empty_answer_says_so_rather_than_blaming_the_format(self):
        probe = await probe_json(service(adapter=SaysAdapter("")), ModelRole.AUDIT_REASONING)
        assert not probe.usable
        assert "nothing at all" in probe.diagnosis

    @pytest.mark.asyncio
    async def test_a_model_that_cannot_be_reached_is_not_a_format_problem(self):
        probe = await probe_json(service(adapter=RefusesAdapter()), ModelRole.AUDIT_REASONING)
        assert not probe.reached
        assert not probe.usable
        assert "could not be reached" in probe.diagnosis

    @pytest.mark.asyncio
    async def test_an_undeclared_capability_is_reported_without_a_call(self):
        """Nothing is asked, because nothing would ask: the stages refuse before
        reaching the model. The operator still gets told which knob to turn."""
        probe = await probe_json(
            service(llm_capabilities="temperature"), ModelRole.AUDIT_REASONING
        )
        assert not probe.declared
        assert not probe.reached
        assert "LLM_CAPABILITIES" in probe.diagnosis

    @pytest.mark.asyncio
    async def test_every_generating_role_is_asked_separately(self):
        """A per-role override can point one workload at a different model, so a
        verdict on one role is not a verdict on the others."""
        from app.llm.roles import GENERATION_ROLES

        probes = await probe_all(service())
        # Read from the tuple rather than listed here: a role added to the
        # platform and not to the probe is a model nobody finds out is
        # missing, and a list written out by hand cannot catch that - it just
        # goes stale, which is what it did when SAMPLE_DRAFTING arrived.
        assert {p.role for p in probes} == {role.value for role in GENERATION_ROLES}
        assert ModelRole.EMBEDDING.value not in {p.role for p in probes}

    @pytest.mark.asyncio
    async def test_the_probe_reads_with_the_platform_s_own_tolerance(self):
        """A model that fences its JSON works everywhere in the platform. A probe
        that parsed strictly would send the operator to replace it."""
        probe = await probe_json(
            service(adapter=SaysAdapter('```json\n{"ok": true}\n```')), ModelRole.AUDIT_REASONING
        )
        assert probe.usable


class TestWhatReadinessMayClaim:
    """It reported the investigation available because a model was configured."""

    def test_a_declared_capability_is_not_reported_as_verified(self):
        from app.routers.llm import investigation_availability

        said = investigation_availability(live=True, blocked=None, declared_json=True)
        assert said["available"] is True
        assert said["verified"] is False, "nothing above has asked the model anything"
        assert said["verify_with"] == "POST /api/llm/probe"

    def test_an_undeclared_capability_is_not_reported_available(self):
        from app.routers.llm import investigation_availability

        said = investigation_availability(live=True, blocked=None, declared_json=False)
        assert said["available"] is False
        assert "json_output is not declared" in said["blocked_by"]

    def test_no_model_at_all_still_reports_its_own_reason(self):
        from app.routers.llm import investigation_availability

        said = investigation_availability(live=False, blocked="No model is configured.", declared_json=True)
        assert said["available"] is False
        assert said["blocked_by"] == "No model is configured."
