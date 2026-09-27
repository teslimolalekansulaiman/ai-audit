"""The grouping was built by making the model's question harder.

An auditor asked for the Article 50 findings to be put into groups. What that
became, over two commits, was a classifier that had to name which of the
article's seven limbs a line engaged *in the same reply* that said whether it
engaged at all - plus two further keys added alongside. On the register that
prompted the request, written in Arabic, the model deployed on dev answered none
of it: sixty-seven of sixty-seven descriptions came back unusable, at forty lines
a call, then at ten, then at two.

A batch of two failing is not a reply that overran. It is a contract the model
cannot meet. And because the engagement verdict rode in the same reply, nothing
was classified at all - so rule 15 reported NOT_RUN over a purchase register
whose lines describe an Eid ice-cream cart, a coffee-machine refill, kindergarten
trip tickets and an employee's phone bill, and the screen showed an empty set of
groups under "reading the descriptions now".

Two properties come out of that, and they are what this file holds.

**Grouping cannot decide whether something is found.** Whether a line needs
looking at is the finding; which limb it engages is how the findings are
arranged. They are separate readings now, in the order they can be answered, and
everything the second one cannot do leaves the first one standing.

**A pass that answered for nothing says so.** It used to return READ with nothing
read, which the screen drew as work still in progress - so a check that had
finished and failed sat behind a banner promising the groups would fill in when
it finished. An unread register must never be able to look like a clean one.
"""

from __future__ import annotations

import inspect
import re

from app.ai.criteria import Label
from app.domain import article_50
from app.investigation import reading_service
from app.investigation.deductibility import (
    DEDUCTIBILITY_QUESTION,
    LIMB_QUESTION,
)
from app.investigation.questions import (
    DEDUCTIBILITY_QUESTION_KEY,
    LIMB_QUESTION_KEY,
    NON_BUSINESS_QUESTION_KEY,
)
from app.investigation.receipts import Held, Reading, with_limbs


def _read(key: str, label: Label, *, limb: str = "", confirmed: bool = True) -> Reading:
    return Reading(
        wording=f"wording {key}",
        key=key,
        label=label,
        reason="",
        engaged_under=limb,
        confirmed=confirmed,
    )


class TestTheTwoQuestionsAreSeparate:
    def test_the_engagement_question_asks_one_thing(self):
        """Monday's contract: a label, a reason, and the two copied names. No
        seven-way statutory choice riding on the same reply."""
        assert DEDUCTIBILITY_QUESTION.limbs == ()

    def test_the_limb_question_asks_the_other(self):
        assert LIMB_QUESTION.limb_keys == article_50.keys()

    def test_they_are_filed_under_different_keys(self):
        """Or one would answer the other, and a wording read for engagement
        would be taken as a wording already placed under a limb."""
        assert len({DEDUCTIBILITY_QUESTION_KEY, LIMB_QUESTION_KEY, NON_BUSINESS_QUESTION_KEY}) == 3

    def test_the_limb_is_asked_of_the_lines_that_engaged(self):
        """Not of the register. The population that has earned the harder
        question is the one the first reading already found."""
        source = inspect.getsource(reading_service._place_limbs)

        assert "read.engages" in source

    def test_the_kinds_are_asked_of_the_lines_the_limb_placed_under_g(self):
        """Three readings, each over what the one before it found. (g) used to
        be filtered on the engagement reading's limb, which no longer holds one."""
        source = inspect.getsource(reading_service.sub_read)

        assert "limbs.readings.get(wording.key)" in source
        assert "article_50.NON_BUSINESS_LIMB" in source


class TestNothingTheLimbCannotDoCostsAFinding:
    def test_a_wording_with_no_limb_reading_keeps_its_verdict(self):
        """The line is flagged and unplaced, which is a division that did not
        happen rather than a finding that did not."""
        engagement = Held({"w1": _read("w1", Label.ENGAGES)})

        merged = with_limbs(engagement, Held({}))

        assert merged.readings["w1"].engages
        assert merged.readings["w1"].engaged_limb == ""

    def test_a_limb_that_was_established_is_read_onto_it(self):
        engagement = Held({"w1": _read("w1", Label.ENGAGES)})
        limbs = Held({"w1": _read("w1", Label.ENGAGES, limb="A50_ENTERTAINMENT")})

        assert with_limbs(engagement, limbs).readings["w1"].engaged_limb == "A50_ENTERTAINMENT"

    def test_a_limb_is_never_read_onto_a_line_that_does_not_engage(self):
        """A limb beside NOT_ENGAGED would file a row into an Article 50 group
        the same verdict says Article 50 does not reach."""
        engagement = Held({"w1": _read("w1", Label.NOT_ENGAGED)})
        limbs = Held({"w1": _read("w1", Label.ENGAGES, limb="A50_ENTERTAINMENT")})

        assert with_limbs(engagement, limbs).readings["w1"].engaged_limb == ""

    def test_a_limb_reading_that_placed_nothing_changes_nothing(self):
        engagement = Held({"w1": _read("w1", Label.ENGAGES)})
        limbs = Held({"w1": _read("w1", Label.UNCLEAR)})

        merged = with_limbs(engagement, limbs)

        assert merged.readings["w1"].engages
        assert merged.readings["w1"].engaged_limb == ""

    def test_no_model_for_the_limb_leaves_the_findings_alone(self):
        """The StandInError branch returns rather than raising, so a deployment
        with no model gets the findings and no grouping - which is the answer the
        screen gave before the limbs existed, and a coherent one."""
        source = inspect.getsource(reading_service._place_limbs)

        assert "except StandInError:" in source
        assert "return 0" in source


def _prose(source: str) -> str:
    """Source with adjacent string literals joined, as Python joins them.

    ``"a sentence that " "ran over two lines"`` is one string to the program and
    two to a grep. Every assertion here is about the sentence.
    """
    return re.sub(r'"\s*"', "", source)


class TestAPassThatAnsweredNothingSaysSo:
    def test_it_is_its_own_outcome(self):
        """READ with nothing read drew as work in progress, so a failed check
        sat behind "the groups below fill in when it finishes"."""
        assert reading_service.Outcome.ANSWERED_NOTHING.value == "ANSWERED_NOTHING"

    def test_it_is_not_the_same_as_no_model(self):
        """A model that is not there is a deployment nobody configured; one that
        answers nothing is one that cannot do what it was asked. Different
        places, different fixes."""
        assert reading_service.Outcome.ANSWERED_NOTHING is not reading_service.Outcome.NO_MODEL

    def test_the_run_reports_it_when_every_line_came_back_unanswered(self):
        source = inspect.getsource(reading_service.run)

        assert "nothing_answered = written == 0 and unanswered == len(outstanding)" in source
        assert "Outcome.ANSWERED_NOTHING if nothing_answered else Outcome.READ" in source

    def test_the_reason_says_the_check_did_not_run_rather_than_that_it_passed(self):
        """The distinction the whole screen turns on: an unread register and a
        clean one look identical, and only one of them means the taxpayer is
        compliant.

        Read across the string concatenations rather than inside one of them: a
        sentence in the source is broken wherever the line ran out, and a test
        that greps the raw text passes or fails on where a formatter wrapped it
        rather than on what the sentence says.
        """
        source = _prose(inspect.getsource(reading_service.run))

        assert "has not run over this" in source
        assert "has not found the register clean" in source

    def test_a_partial_shortfall_is_still_a_read(self):
        """Some answers is not no answers. The loud outcome is for the total
        failure, or it stops meaning anything."""
        source = inspect.getsource(reading_service.run)

        assert "came back with no answer even after asking again" in source


class TestTheScreenDoesNotDrawAFailureAsAShortfall:
    PANEL = None

    def _panel(self) -> str:
        import pathlib

        return (
            pathlib.Path(__file__).resolve().parents[2]
            / "frontend"
            / "src"
            / "components"
            / "investigation"
            / "ReadingGroups.tsx"
        ).read_text()

    def test_it_leads_with_the_check_not_having_run(self):
        assert "This check has not run." in self._panel()

    def test_a_total_failure_is_not_drawn_in_the_same_colour_as_a_shortfall(self):
        """An amber note under an empty set of groups reads as "some are still
        coming"."""
        panel = self._panel()

        assert "ANSWERED_NOTHING" in panel
        assert "border-rose-300" in panel
