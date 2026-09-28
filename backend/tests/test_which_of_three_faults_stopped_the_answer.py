"""Three faults stopped sharing one sentence.

Reported from the panel: "what are the findings and analysis for this case?"
answered with *there is no model configured to talk about it* - directly above a
line saying it had looked up four things. A model that answers four rounds of
tool calls is configured. The sentence was false, and it was false in the worst
direction: it sent whoever read it to a setting that was already correct.

One `except Exception: return None` in the completion call, and a caller that
read None as "no model". So a gateway timeout, a capability the model does not
have, an answer cut off for want of room, a budget spent entirely on reasoning,
and a genuinely unconfigured deployment all printed the same thing.

`why_not_an_object` was built for exactly this and separates the last few by
reading `finish_reason` against what was written. The round's own hypotheses used
it from the day it was written. The chat never did.

What each of the three must now say is what to do about it, because that is the
whole difference between them: change a setting, wait and retry, or raise a
budget.
"""

from __future__ import annotations

from app.ai.chat import _NO_MODEL, _call_failed, _Failed, _not_an_object, _payload
from app.llm.types import CompletionResult


def _result(text: str, finish_reason: str | None = None) -> CompletionResult:
    return CompletionResult(text=text, model="a-model", finish_reason=finish_reason)


class TestTheThreeReadDifferently:
    def test_no_model_is_the_only_one_that_blames_configuration(self) -> None:
        assert "no model configured" in _NO_MODEL

    def test_a_call_that_raised_says_one_is_configured(self) -> None:
        """The reported failure. It looked four things up, so one is configured.

        "Configured" rather than "reached": a gateway that refused the request was
        reached and one that is not listening was not, and this covers both. What
        holds either way is that something is set up, which is the opposite of
        what the old sentence said.
        """
        body = _call_failed("APIConnectionError")
        assert "no model configured" not in body
        assert "A model is configured" in body
        assert "APIConnectionError" in body

    def test_an_unreadable_answer_says_a_model_answered(self) -> None:
        body = _not_an_object(_result("not an object", "stop"))
        assert "no model configured" not in body
        assert "A model answered" in body

    def test_every_one_of_them_says_where_the_case_data_is(self) -> None:
        """An auditor who cannot get an answer still has a case to work, and
        none of this platform's trouble changes that."""
        for body in (_NO_MODEL, _call_failed("Timeout"), _not_an_object(_result("x", "stop"))):
            assert "validation, reconciliation and flags tabs" in body


class TestTheReasonIsSpecificEnoughToActOn:
    def test_a_budget_spent_thinking_says_to_raise_it(self) -> None:
        """Nothing written at all, which reads as a model that would not answer."""
        body = _not_an_object(_result("", "length"))
        assert "reasoning" in body
        assert "LLM_MAX_OUTPUT_TOKENS" in body

    def test_an_answer_cut_off_says_it_ran_out_of_room(self) -> None:
        """Distinct from the above, and fixed in the same direction - but it
        matters that the auditor is not told the model cannot return JSON."""
        body = _not_an_object(_result('{"answer": "The case is und', "length"))
        assert "cut off" in body
        assert "cannot return JSON" in body

    def test_prose_says_to_declare_json_output(self) -> None:
        body = _not_an_object(_result("Here is what I found.", "stop"))
        assert "prose rather than JSON" in body


class TestTheStandInNoLongerHidesBehindTheSameReturn:
    def test_a_stand_in_answer_parses_rather_than_vanishing(self) -> None:
        """It was collapsed into None beside an unparseable answer, which is how
        a model that had answered came to be reported as absent."""
        payload = _payload(_result('{"stand_in": true, "answer": ""}', "stop"))
        assert payload is not None
        assert payload.get("stand_in") is True

    def test_an_answer_that_is_not_an_object_is_still_none(self) -> None:
        assert _payload(_result("plain prose", "stop")) is None


class TestTheFailureCarriesNoMessage:
    def test_only_the_exception_type_is_kept(self) -> None:
        """A gateway's error text quotes the request back, and a question about a
        case carries the taxpayer's figures with it."""
        failed = _Failed("APIStatusError")
        assert failed.kind == "APIStatusError"
        assert not hasattr(failed, "message")
        assert not hasattr(failed, "detail")
