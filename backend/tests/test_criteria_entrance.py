"""A rule can ask the classifier a question, not only an article.

The regulatory sweep had the shape rule 22 needs and kept it behind a door only
an article could open: ``classify`` took a corpus chunk, a coverage record and
an examination, and nothing else could call it.

What it actually needs is smaller - something to call the question, the
obligation it serves, the criteria, the facts that take a line back out, the
lines, and what the taxpayer trades in. An article supplies those from its own
text. A rule supplies them from its own statement. Neither is privileged, and
the code between them holds no list of what a line may be: the only vocabulary
anywhere is the four verdicts, and those are about *engagement* rather than
about what something is. That is what lets the same code work on a document it
has never seen and on a question nobody wrote in advance.
"""

from __future__ import annotations

import pytest

from app.ai import sweep
from app.ai.sweep import Criteria, Label, Line, apply_criteria, classify


class _Batches(list):
    """The batches a classifier sent, indexable as before, plus their roles.

    A list subclass rather than a second fixture: every test here already reads
    ``seen[0]["lines"]``, and the role is a property of the same call.
    """

    def __init__(self) -> None:
        super().__init__()
        self.roles: list = []


@pytest.fixture
def seen(monkeypatch):
    """Every batch the classifier would have sent to a model, and to which role.

    The role is captured rather than ignored because it is now a decision. The
    three sweep stages no longer share one model: screening an article and
    decomposing it into rules are judgement about what a provision requires,
    while applying those rules to forty register lines is not, and only the
    last one moved. A batch sent to the reasoning model would be that decision
    silently undone, and nothing else here would notice.
    """
    sent = _Batches()

    async def _complete(llm, template, *, case_ref, agent, fields, role=None):
        sent.append(fields)
        sent.roles.append(role)
        return {
            "lines": [
                {"ref": ref, "label": "ENGAGES", "reason": "because"}
                for ref in fields["lines"].splitlines()
                for ref in [ref.split(" | ")[0]]
            ]
        }

    monkeypatch.setattr(sweep, "_complete", _complete)
    return sent


def line(ref: str, description: str) -> Line:
    return Line(row_id=None, ref=ref, counterparty="", description=description)


ASKING = Criteria(
    label="RULE-TEST",
    obligation="Whatever the rule is for",
    criteria="What would mark a line as engaging",
    disqualifying=("A fact that takes it back out",),
)


class TestARuleReachesTheSameCode:
    async def test_a_rule_can_classify_without_an_article(self, seen):
        found = await apply_criteria(None, "CASE-1", ASKING, [line("A", "something")], ())
        assert [v.label for v in found] == [Label.ENGAGES]

    async def test_the_rules_own_words_are_what_the_model_is_given(self, seen):
        await apply_criteria(None, "CASE-1", ASKING, [line("A", "something")], ())
        assert seen[0]["citation"] == "RULE-TEST"
        assert seen[0]["obligation"] == "Whatever the rule is for"
        assert seen[0]["criteria"] == "What would mark a line as engaging"
        assert "A fact that takes it back out" in seen[0]["disqualifying"]

    async def test_the_article_entrance_renders_the_same_fields(self, seen):
        """Same code, reached the other way, so the two cannot drift."""

        class Chunk:
            citation_id = "Art. 1"

        class Record:
            obligation = "The article's obligation"

        class Plan:
            criteria = "The article's criteria"
            disqualifying_facts = ("The article's exception",)

        class Held:
            activities = ("46900",)

        await classify(None, "CASE-1", Chunk(), Record(), Plan(), [line("A", "x")], Held())
        assert set(seen[0]) == {
            "citation",
            "obligation",
            "criteria",
            # The limbs of the criteria, where they have more than one. Both
            # entrances render it because both build a Criteria and the limbs
            # live on it - which is the point of the shared type, and the thing
            # this test exists to keep true.
            "engaging",
            "disqualifying",
            # Facts the caller already holds that the line does not state - the
            # accounts a taxpayer is known to hold, for instance. A
            # disqualifying fact the reader cannot evaluate is one it can only
            # ignore, which is how seventy deposits saying "internal transfer"
            # came back as consideration for a supply.
            "established",
            "activities",
            "lines",
        }
        assert seen[0]["citation"] == "Art. 1"
        assert seen[0]["activities"] == "46900"


class TestNothingBetweenThemKnowsWhatALineMayBe:
    def test_the_only_vocabulary_is_the_four_verdicts(self):
        """Not a taxonomy of what a purchase or a deposit can be.

        A list of categories here would be the keyword-list failure one level
        up: it would work for the rules it was written against and quietly
        mislabel everything else.
        """
        assert {label.value for label in Label} == {
            "ENGAGES",
            "EXCLUDED",
            "NOT_ENGAGED",
            "UNCLEAR",
        }

    async def test_an_absent_activity_list_says_so_rather_than_being_empty(self, seen):
        """A model told nothing about the trade would invent one."""
        await apply_criteria(None, "CASE-1", ASKING, [line("A", "x")], ())
        assert seen[0]["activities"] == "not recorded on this case"

    async def test_a_line_the_model_did_not_answer_for_is_unclear(self, monkeypatch):
        """Rule 2 at row granularity, and it must survive the new entrance."""

        async def _complete(llm, template, *, case_ref, agent, fields, role=None):
            return {"lines": []}

        monkeypatch.setattr(sweep, "_complete", _complete)
        found = await apply_criteria(None, "CASE-1", ASKING, [line("A", "x")], ())
        assert [v.label for v in found] == [Label.UNCLEAR]
        assert found[0].reason

    async def test_a_verdict_for_a_line_that_was_never_sent_is_dropped(self, monkeypatch):
        async def _complete(llm, template, *, case_ref, agent, fields, role=None):
            return {"lines": [{"ref": "GHOST", "label": "ENGAGES", "reason": "invented"}]}

        monkeypatch.setattr(sweep, "_complete", _complete)
        found = await apply_criteria(None, "CASE-1", ASKING, [line("A", "x")], ())
        assert [v.ref for v in found] == ["A"]
        assert found[0].label is Label.UNCLEAR


class TestWhichModelTheLinesGoTo:
    """The classifier's stage, and only the classifier's, is on its own role."""

    async def test_every_batch_goes_to_the_classification_role(self, seen):
        from app.llm import ModelRole

        await apply_criteria(None, "CASE-1", ASKING, [line("A", "x"), line("B", "y")], ())
        assert seen.roles
        assert set(seen.roles) == {ModelRole.CLASSIFICATION}

    async def test_the_second_pass_goes_to_the_same_one(self, seen):
        """apply_criteria asks again for the lines nobody answered. A register's
        hardest lines being classified by a different model than its easy ones
        would be a difference nothing reports."""
        from app.llm import ModelRole

        await apply_criteria(None, "CASE-1", ASKING, [line(f"L{i}", "x") for i in range(60)], ())
        assert len(seen.roles) >= 2, "more than one batch, so more than one call"
        assert set(seen.roles) == {ModelRole.CLASSIFICATION}
