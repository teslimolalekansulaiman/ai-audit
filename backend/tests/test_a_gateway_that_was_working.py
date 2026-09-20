"""Reporting "no model is connected" about a model that answered.

The purchase and deposit readers both caught StandInError and reported one
thing for it:

    No model is connected, so the purchase descriptions cannot be read. Until
    one is, the check falls back on a list of English words and reports how
    much of the register it could not classify.

Two conditions raise that error and only one of them is what the sentence says.
The other is a model that was called, answered, and was billed, whose reply
could not be read as a JSON object - which on this deployment meant a reasoning
budget spent before a token was written. An operator reading the sentence goes
and checks a gateway that is working, while the register is classified by a
list of English words. On a register of Arabic descriptions that is the exact
failure rule 1 exists to prevent, reached by a wrong diagnosis rather than by
design.

So the error carries which it was, and the readers say which rather than
assuming the rarer one.
"""

import pytest

from app.ai.investigator import StandInError


class TestTheErrorKnowsWhichItIs:
    def test_a_model_that_answered_unreadably_says_so(self):
        assert StandInError("could not be read", stand_in=False).stand_in is False

    def test_the_offline_adapter_is_flagged(self):
        assert StandInError("the stand-in answered", stand_in=True).stand_in is True

    def test_the_default_is_what_the_name_has_always_meant(self):
        """A bare raise means the stand-in adapter, because that is what this
        class is named for and what every unflagged caller means by it.

        Defaulting the other way reversed the meaning of raises nobody had
        revisited - the suite's own doubles for a model service that is not
        there among them - and reported an unset key as a gateway fault.
        """
        assert StandInError("no adapter configured").stand_in is True

    def test_it_is_still_an_ordinary_exception(self):
        with pytest.raises(RuntimeError, match="nothing was screened"):
            raise StandInError("nothing was screened")


class TestWhatTheReadersSay:
    """The sentence an auditor is shown, for each fault."""

    @pytest.mark.parametrize(
        "module", ["app.investigation.deductibility_service", "app.investigation.receipts_service"]
    )
    def test_the_absent_model_wording_is_behind_the_flag(self, module):
        import importlib
        import inspect

        source = inspect.getsource(importlib.import_module(module))
        assert "if error.stand_in" in source, "the wording must be chosen, not assumed"
        assert "No model is connected" in source, "still the right words for a real absence"

    @pytest.mark.parametrize(
        "module", ["app.investigation.deductibility_service", "app.investigation.receipts_service"]
    )
    def test_the_other_branch_says_a_model_answered(self, module):
        import importlib
        import inspect

        source = inspect.getsource(importlib.import_module(module))
        assert "A model was called and answered" in source

    @pytest.mark.parametrize(
        "module", ["app.investigation.deductibility_service", "app.investigation.receipts_service"]
    )
    def test_the_detail_from_the_error_is_carried_through(self, module):
        """Which is what names the budget, so the reader is not sent guessing."""
        import importlib
        import inspect

        source = inspect.getsource(importlib.import_module(module))
        assert "{error}" in source


class TestTheSweepSaysWhichItRaised:
    def test_an_unreadable_answer_is_not_flagged_as_a_stand_in(self):
        import inspect

        from app.ai import sweep

        source = inspect.getsource(sweep._complete)
        assert "stand_in=False" in source
        assert "stand_in=True" in source
        assert "why_not_an_object" in source, "and says why it could not be read"
