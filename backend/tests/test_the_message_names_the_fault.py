"""Four faults, one sentence, and the sentence guessed.

"The model configured for audit reasoning did not return a JSON object at the
hypothesis stage ... Smaller models often need json_output declared in
LLM_CAPABILITIES."

That last clause is advice rather than a finding, and on the deployment where
it mattered it was wrong twice over: the model was not small, and json_output
was declared. Acting on it meant examining a configuration that was correct
while the actual cause - a reasoning budget spent before a single token was
written - went unexamined for an afternoon.

parse_object returns None for four different things. Two are fixed by raising
the budget and two by changing what is asked of the model, so a message that
cannot tell them apart points half its readers in the wrong direction. The
provider's own reason for stopping and the length of what it wrote separate
them, and both were in scope at every call site the whole time.
"""

import pytest

from app.llm.reading import TRUNCATED, why_not_an_object


class TestTheBudgetFaults:
    """Both say raise the budget, and say which shape of running out it was."""

    def test_nothing_written_names_the_reasoning_budget(self):
        said = why_not_an_object("", "length")
        assert "LLM_MAX_OUTPUT_TOKENS" in said
        assert "reasoning" in said
        assert "billed" in said, "a call that cost money and returned nothing should say so"

    def test_it_offers_the_control_that_fixes_the_cause(self):
        assert "LLM_REASONING_EFFORT" in why_not_an_object("", "length")

    def test_a_cut_off_answer_is_distinguished_from_an_absent_one(self):
        cut = why_not_an_object('{"hypotheses": [{"explanation": "the regis', "length")
        assert "cut off" in cut
        assert "LLM_MAX_OUTPUT_TOKENS" in cut
        assert "reasoning" not in cut, "this one did write; do not blame the thinking"

    def test_the_length_written_is_reported(self):
        assert "41 characters" in why_not_an_object("x" * 41, "length")

    @pytest.mark.parametrize("spelling", sorted(TRUNCATED))
    def test_every_spelling_a_provider_uses(self, spelling):
        """One counter knew only "length"; a gateway saying max_tokens would
        have read as a model answering in prose."""
        assert "LLM_MAX_OUTPUT_TOKENS" in why_not_an_object("", spelling)

    def test_the_reason_is_read_however_it_is_cased(self):
        assert "LLM_MAX_OUTPUT_TOKENS" in why_not_an_object("", "LENGTH")


class TestTheShapeFaults:
    """These are the ones the old message was written for, and it still says so."""

    def test_prose_suggests_the_capability(self):
        said = why_not_an_object("Here is what I think about this flag.", "stop")
        assert "prose" in said
        assert "json_output" in said
        assert "LLM_MAX_OUTPUT_TOKENS" not in said, "raising the budget fixes nothing here"

    def test_an_array_is_named_as_an_array(self):
        said = why_not_an_object('[{"explanation": "a"}]', "stop")
        assert "a JSON array" in said
        assert "fragment" in said, "why the reader will not reach into it"

    def test_a_bare_string_is_not_called_an_array(self):
        assert "a JSON string" in why_not_an_object('"just a sentence"', "stop")

    def test_a_number_is_named_too(self):
        assert "JSON" in why_not_an_object("42", "stop")


class TestNothingAtAll:
    def test_an_empty_answer_with_no_reason_blames_neither(self):
        """Not the budget - nothing said it ran out - and not the model's
        shape, because there was nothing to be the wrong shape."""
        said = why_not_an_object("", None)
        assert "gateway" in said
        assert "LLM_MAX_OUTPUT_TOKENS" not in said
        assert "json_output" not in said


class TestItReachesTheAgents:
    """The two places that raise, and the clause that is gone from both."""

    @pytest.mark.parametrize(
        "module", ["app.ai.investigator", "app.investigation.coordinator"]
    )
    def test_the_guess_is_no_longer_in_the_source(self, module):
        import importlib
        import inspect

        source = inspect.getsource(importlib.import_module(module))
        assert "Smaller models often need json_output" not in source
        assert "why_not_an_object" in source
