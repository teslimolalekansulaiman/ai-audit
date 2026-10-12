"""A spec a model wrote in the wrong shape is refused, not raised.

Two cases ended their investigation with "The investigator did not report on
round 1: TypeError: string indices must be integers, not 'str'", and a third
filed three of its relationships under the same words. A model asked to measure
something had written a condition as a sentence - "description mentions car" -
or a comparison side as the name of a document, where the spec takes an object.
The parser indexed the string by key. The relationship reader happened to catch
the TypeError; the measuring look did not, the error left the tool that promises
never to raise at its caller, and the whole report went with it.

So the parser says what it expected wherever a part arrives in another shape,
as the SpecError every other unusable spec already is, and the model is shown
the reason and can write the spec again. And a look that fails on the shape of
its arguments is a refused look, whatever raised it.
"""

from __future__ import annotations

import json
from dataclasses import replace

import pytest

import app.llm.service as llm_service
from app.ai import case_investigator as ci
from app.ai import tools as tool_registry
from app.ai.tools import Capability, ToolContext, invoke
from app.llm import LLMService
from app.llm.types import CompletionResult
from app.probes.spec import Probe, SpecError

from .test_the_investigator_reads_the_books import BRIEF, _context, _relationship, _spec


def _sum(**overrides) -> dict:
    spec = {
        "key": "asked",
        "title": "Asked",
        "question": "",
        "dataset": "PURCHASE_REGISTER",
        "shape": "SUM",
        "measure": "amount_excl_vat",
    }
    return {**spec, **overrides}


#: Each part of a spec in a shape a model has written it in, and what the parser
#: says it expected instead.
MISSHAPEN = [
    ("a condition written as a sentence", _sum(where=["description mentions car"]), "condition"),
    ("the conditions written as one sentence", _sum(where="amount above 5000"), "'where'"),
    ("a side named rather than described", _spec(against="PURCHASE_REGISTER"), "side"),
    ("an added population named", _spec(plus=["CUSTOMS_IMPORT"]), "side"),
    (
        "a population added inside a side, named",
        _spec(against={"dataset": "PURCHASE_REGISTER", "measure": "amount_excl_vat", "plus": ["X"]}),
        "side",
    ),
    ("a threshold given as a bare number", _sum(threshold=0.4), "threshold"),
    ("the documents it needs given as one word", _sum(needs="BANK_STATEMENT"), "'needs'"),
    ("metadata given as a list", _sum(metadata=["a note"]), "metadata"),
]


class TestTheParserSaysWhatItExpected:
    @pytest.mark.parametrize(("_", "spec", "named"), MISSHAPEN, ids=[case[0] for case in MISSHAPEN])
    def test_a_part_in_another_shape_is_a_spec_error_naming_it(self, _, spec, named):
        with pytest.raises(SpecError) as refused:
            Probe.from_json({"key": "asked", **spec})
        assert named in str(refused.value)
        assert "string indices" not in str(refused.value)

    def test_a_spec_that_is_not_an_object_at_all(self):
        with pytest.raises(SpecError, match="must be an object"):
            Probe.from_json("sum the purchase register")  # type: ignore[arg-type]

    def test_what_it_was_given_is_quoted_back(self):
        """The model has to recognise its own words to correct them."""
        with pytest.raises(SpecError) as refused:
            Probe.from_json(_sum(where=["description mentions car"]))
        assert "description mentions car" in str(refused.value)

    def test_a_spec_in_the_right_shape_still_reads(self):
        probe = Probe.from_json({"key": "asked", **_spec()})
        assert len(probe.against.populations) == 2


@pytest.mark.asyncio
class TestALookNeverRaisesAtItsCaller:
    async def test_measuring_with_a_sentence_for_a_condition_is_a_refused_look(self):
        call = await invoke(
            ToolContext(session=None, case_id=None),
            Capability.INVESTIGATOR,
            "measure",
            {"spec": _sum(where=["description mentions car"])},
        )
        assert call.ok is False
        assert "condition" in call.error
        assert "string indices" not in call.error

    @pytest.mark.parametrize("error", [TypeError("x"), KeyError("x"), AttributeError("x")])
    async def test_a_handler_failing_on_the_shape_of_its_arguments_is_refused(self, monkeypatch, error):
        async def misreads(ctx, args):
            raise error

        tool = tool_registry._BY_NAME["check_arithmetic"]
        monkeypatch.setitem(tool_registry._BY_NAME, "check_arithmetic", replace(tool, handler=misreads))
        context = ToolContext(session=None, case_id=None)

        call = await invoke(context, Capability.INVESTIGATOR, "check_arithmetic", {"expression": "1 + 1"})

        assert call.ok is False
        assert type(error).__name__ in call.error
        assert context.calls == [call], "refused, and recorded as asked"


def _scripted(monkeypatch, replies: list[dict]) -> None:
    queue = list(replies)

    async def complete(self, *, role, messages, context=None, **kwargs):
        agent = context.agent if context else ""
        payload = queue.pop(0) if agent == ci.AGENT and queue else {"stand_in": True}
        return CompletionResult(text=json.dumps(payload), model="scripted")

    monkeypatch.setattr(llm_service.LLMService, "complete", complete)


async def _investigate(monkeypatch, replies: list[dict]) -> ci.Inquiry:
    _scripted(monkeypatch, replies)
    return await ci.investigate(
        LLMService(),
        ToolContext(session=None, case_id=None),
        context=_context(),
        brief=BRIEF,
        case_ref="VAT-2031-00001",
        round_number=1,
    )


@pytest.mark.asyncio
class TestTheInvestigationGoesOn:
    async def test_a_misshapen_measure_costs_that_look_and_not_the_report(self, monkeypatch):
        """The case that ended with the TypeError, end to end."""
        asked = {
            "looks": [
                {
                    "tool": "measure",
                    "arguments": {"spec": _sum(where=["description mentions car"])},
                    "why": "How much of the register is vehicles?",
                }
            ]
        }
        report = {"report": {"summary": "", "hypotheses": [], "requests": []}}

        inquiry = await _investigate(monkeypatch, [asked, report])

        assert inquiry.declined == ""
        assert inquiry.reported
        (look,) = inquiry.looks
        assert look.call.ok is False
        assert "condition" in look.call.error

    async def test_a_misshapen_relationship_is_withheld_with_a_reason_a_person_can_read(self, monkeypatch):
        look = {
            "looks": [
                {"tool": "check_arithmetic", "arguments": {"expression": "900.00 - 400.00"}, "why": "-"}
            ]
        }
        misshapen = _relationship(spec=_spec(against="PURCHASE_REGISTER"))
        report = {"report": {"summary": "", "relationships": [misshapen]}}

        inquiry = await _investigate(monkeypatch, [look, report])

        assert inquiry.relationships == []
        assert "could not be run as written" in inquiry.withheld_because
        assert "string indices" not in inquiry.withheld_because
        assert "side" in inquiry.withheld_because
