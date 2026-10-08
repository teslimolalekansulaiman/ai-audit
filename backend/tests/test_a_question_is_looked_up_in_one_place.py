"""A question is looked up in one place.

Four surfaces turn a question key into the criteria it is asked under: the tabs'
counts, the question route, the groups route and the assistant's tool. Each had
its own chain of conditions ending in rule 15's criteria for any key it did not
name, and the imported-goods question was named in one of the four. Its card
counted rule 15's readings, its groups were rule 15's groups, and the assistant
asked about its goods answered with restricted-purchase readings - while the
question route, the one that named it, read the right ones.
"""

from __future__ import annotations

import inspect

import pytest

from app.ai import tools
from app.investigation import readings
from app.routers import investigation as routes


def _asked() -> list[tuple[str, str]]:
    cards = (*readings.rules(), readings.classification())
    return [
        (rule.number, question.key)
        for rule in cards
        for question in rule.questions
        if question.population is not None
    ]


class TestEveryQuestionIsItsOwn:
    @pytest.mark.parametrize(("number", "key"), _asked())
    def test_its_criteria_are_stored_under_its_own_key(self, number, key):
        from app.investigation.questions import COHERENCE_QUESTION_KEY

        if key == COHERENCE_QUESTION_KEY:
            pytest.skip("built per case from the taxpayer's sales; covered where it is built")
        assert readings.fixed_criteria(key).label == key, f"rule {number}"

    def test_the_imported_goods_are_asked_about_as_goods(self):
        from app.investigation.goods import GOODS_QUESTION
        from app.investigation.questions import GOODS_QUESTION_KEY

        assert readings.fixed_criteria(GOODS_QUESTION_KEY) is GOODS_QUESTION

    def test_a_key_nothing_declares_is_an_error_not_somebody_else_s_question(self):
        with pytest.raises(LookupError):
            readings.fixed_criteria("NOT-A-QUESTION")


class TestEverySurfaceAsksTheSameLookup:
    @pytest.mark.parametrize(
        "function",
        [
            readings.outstanding_for,
            readings._cards,
            routes._asking,
            routes._groups_of,
            tools._reading_answers,
        ],
        ids=lambda f: f.__name__,
    )
    def test_it_goes_through_the_registry(self, function):
        source = inspect.getsource(function)
        assert "criteria_for(" in source
        assert "DEDUCTIBILITY_QUESTION" not in source, "a fall-through to rule 15's criteria"
