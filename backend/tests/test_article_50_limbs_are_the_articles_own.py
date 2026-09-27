"""Seven limbs, transcribed from the article, and nothing else allowed to be one.

Rule 15 asked one question and got one answer, and the answer was a population
no auditor could work: "fourteen purchases may be restricted under Article 50"
is fourteen arguments about different provisions with different exceptions,
presented as one heading.

The article states seven. What rescues a catering line is a statutory obligation
to feed staff at the workplace; what rescues a motor policy is that the vehicle
carries eleven people, or is a fire engine, or is never available for private
use. Grouping by limb is what makes each of those a question that can be put to
a taxpayer in a sentence.

The whole risk of doing it is that the limbs stop being the article's. So these
tests hold the taxonomy to its source: seven, in the article's order, none
invented, none dropped, and anything a model returns that is not one of them
discarded rather than stored.
"""

from __future__ import annotations

import pytest

from app.ai.criteria import Criteria, Engager, Label
from app.domain import article_50, rule_schedule
from app.investigation import receipts
from app.investigation.deductibility import DEDUCTIBILITY_QUESTION, LIMB_QUESTION


class TestTheTranscription:
    """The limbs are Article 50's, and the file they were copied from says so."""

    def test_it_names_the_document_and_where_in_it(self):
        assert "Implementing Regulations" in article_50.SOURCE
        assert "Article 50" in article_50.SOURCE
        assert "docs/regulations/" in article_50.SOURCE
        # The article was replaced in full by a Board resolution, so the
        # transcription has to say which text it is - the amended one.
        assert "24-06-01" in article_50.SOURCE

    def test_seven_limbs_in_the_articles_order(self):
        assert [limb.paragraph for limb in article_50.LIMBS] == list("abcdefg")

    def test_the_limb_the_old_taxonomy_lost(self):
        """Employee insurance and healthcare is 50(1)(c) and its own limb.

        It is also the limb behind the line that created this whole layer: a
        keyword list read a school's register and missed SAR 63,218.25 of
        medical insurance. Folding it into hospitality or into vehicle cover
        would lose both the finding and the argument against it, since
        employer-provided cover is often compulsory and the exception says so.
        """
        found = article_50.limb("A50_EMPLOYEE_COVER")
        assert found is not None
        assert found.paragraph == "c"
        assert "healthcare" in found.text.lower()
        assert "employees" in found.text.lower()
        assert "obliges" in found.exception

    def test_insurance_appears_on_two_limbs_and_they_are_not_the_same_one(self):
        """On employees in (c), on restricted vehicles in (e).

        A motor policy filed under (c) and an employee policy filed under (e)
        both cite a provision that does not reach them.
        """
        cover = article_50.limb("A50_EMPLOYEE_COVER")
        upkeep = article_50.limb("A50_VEHICLE_UPKEEP")
        assert cover is not None and upkeep is not None
        assert "Insurance" in upkeep.text
        assert "restricted vehicle" in upkeep.text.lower()
        assert cover.key != upkeep.key

    def test_every_limb_states_what_would_take_it_back_out(self):
        """No limb is a conclusion, and each says so in its own terms."""
        for limb in article_50.LIMBS:
            assert limb.exception.strip(), limb.key
            assert limb.exception.startswith("unless"), limb.key

    def test_the_three_vehicle_limbs_turn_on_the_articles_own_definition(self):
        for key in ("A50_VEHICLE_ACQUISITION", "A50_VEHICLE_UPKEEP", "A50_VEHICLE_FUEL"):
            assert "restricted vehicle" in article_50.limb(key).exception
        assert "ten persons" in article_50.RESTRICTED_VEHICLE
        for carve_out in ("ambulances", "heavy equipment", "re-supplying", "private use"):
            assert carve_out in article_50.RESTRICTED_VEHICLE

    def test_the_chapeau_exception_is_carried_apart_from_the_limbs(self):
        """It qualifies all seven, so it cannot live on one of them."""
        assert "re-supplies" in article_50.CHAPEAU
        assert "re-supplies" in article_50.RESUPPLY_EXCEPTION

    def test_every_limb_cites_its_own_paragraph(self):
        assert article_50.limb("A50_HOSPITALITY").citation == ("Implementing Regulations, Article 50(1)(b)")

    def test_the_residual_is_not_a_limb(self):
        assert article_50.UNPLACED not in article_50.keys()
        assert article_50.label_for(article_50.UNPLACED) == article_50.UNPLACED_LABEL

    def test_a_key_that_is_not_a_limb_gets_no_label(self):
        assert article_50.label_for("A50_GIFTS") == ""
        assert article_50.limb("A50_GIFTS") is None

    def test_no_limb_names_a_taxpayer_a_sector_or_a_language(self):
        """CLAUDE.md rule 1, on a taxonomy that goes into a letter."""
        banned = ("school", "restaurant", "arabic", "english", "saudi", "retail")
        for limb in article_50.LIMBS:
            blob = f"{limb.label} {limb.text} {limb.exception}".lower()
            assert not any(word in blob for word in banned), limb.key

    def test_the_schedule_still_says_article_50_is_rule_15s(self):
        """The limbs are a decomposition of the article the schedule names."""
        assert rule_schedule.row("15").articles == ("Article 50",)


class TestTheQuestionCarriesThem:
    def test_the_limb_question_declares_the_seven(self):
        assert LIMB_QUESTION.limb_keys == article_50.keys()

    def test_each_limb_reaches_the_prompt_as_the_article_wrote_it(self):
        by_key = {limb.key: limb for limb in LIMB_QUESTION.limbs}
        for limb in article_50.LIMBS:
            assert by_key[limb.key].fact == limb.text

    def test_the_engagement_question_carries_none_of_them(self):
        """The limb is asked after the finding, never in the same breath.

        They were one question for four days and it cost the check entirely: a
        reply had to carry a label, a reason, two copied names, a named
        exclusion and one of these seven, and the model deployed on dev answered
        none of it - sixty-seven of sixty-seven descriptions, at forty lines a
        call and at ten and at two. Nothing was classified, so a register of
        gifts and an Eid ice-cream cart reported as a check that had not run.

        Grouping must not be able to decide whether something is found. That is
        what this asserts, and it is the whole of why the two are separate.
        """
        assert DEDUCTIBILITY_QUESTION.limb_keys == ()
        assert DEDUCTIBILITY_QUESTION.limbs == ()

    def test_the_positive_question_is_unchanged(self):
        """The limbs are asked after it, never in place of it.

        A line that engages nothing is never asked which limb it engaged, which
        is what keeps this from becoming the category list the criteria refuse.
        """
        assert "categories" not in DEDUCTIBILITY_QUESTION.criteria.lower()
        assert "whose deductibility an auditor would want to establish" in (DEDUCTIBILITY_QUESTION.criteria)
        # And it still says what it is not: the reading settles neither whether
        # the expenditure was for the business nor whether the tax is allowed.
        assert "settles neither question" in DEDUCTIBILITY_QUESTION.obligation

    def test_a_question_with_no_limbs_still_works(self):
        """Most questions have one test and nothing to group by."""
        plain = Criteria(label="X", obligation="o", criteria="c")
        assert plain.limbs == ()
        assert plain.limb_keys == ()


class TestNothingInventedSurvives:
    """The same guarantee the exclusions have, on the other side of the answer."""

    def _verdicts(self, monkeypatch, payload):
        """Runs the sweep's parser over a payload without calling a model."""
        import asyncio

        from app.ai import sweep

        async def fake(*args, **kwargs):
            return payload

        monkeypatch.setattr(sweep, "_complete", fake)
        asking = Criteria(
            label="TEST",
            obligation="o",
            criteria="c",
            engaging=(Engager("first limb", "LIMB_A"), Engager("second limb", "LIMB_B")),
        )
        # One line, so it is sent as L1 and answered as L1 - and its verdict is
        # still found under "r1", the reference this caller asked with.
        lines = [sweep.Line(row_id=None, ref="r1", counterparty="", description="d")]
        return asyncio.run(sweep._one_pass(None, "CASE", asking, lines, "trade", 10))

    def test_a_limb_the_question_never_declared_is_dropped(self, monkeypatch):
        got = self._verdicts(
            monkeypatch,
            {"lines": [{"ref": "L1", "label": "ENGAGES", "reason": "r", "engaged_under": "LIMB_Z"}]},
        )
        assert got["r1"].label is Label.ENGAGES
        assert got["r1"].engaged_under == ""

    def test_a_declared_limb_is_kept(self, monkeypatch):
        got = self._verdicts(
            monkeypatch,
            {"lines": [{"ref": "L1", "label": "ENGAGES", "reason": "r", "engaged_under": "LIMB_B"}]},
        )
        assert got["r1"].engaged_under == "LIMB_B"

    @pytest.mark.parametrize("label", ["NOT_ENGAGED", "UNCLEAR", "EXCLUDED"])
    def test_a_limb_beside_an_answer_that_does_not_engage_is_dropped(self, monkeypatch, label):
        """A contradiction the model made, and storing it puts a row into an
        Article 50 group that the same verdict says Article 50 does not reach."""
        got = self._verdicts(
            monkeypatch,
            {"lines": [{"ref": "L1", "label": label, "reason": "r", "engaged_under": "LIMB_A"}]},
        )
        assert got["r1"].engaged_under == ""

    def test_the_counterparty_is_copied_not_parsed(self, monkeypatch):
        got = self._verdicts(
            monkeypatch,
            {
                "lines": [
                    {
                        "ref": "L1",
                        "label": "NOT_ENGAGED",
                        "reason": "r",
                        "names_counterparty": "ABC Trading Co.",
                    }
                ]
            },
        )
        assert got["r1"].counterparty_name == "ABC Trading Co."

    def test_a_line_that_names_nobody_carries_nothing(self, monkeypatch):
        got = self._verdicts(monkeypatch, {"lines": [{"ref": "L1", "label": "NOT_ENGAGED", "reason": "r"}]})
        assert got["r1"].counterparty_name == ""
        assert got["r1"].engaged_under == ""


class TestAReadingCarriesItsLimb:
    def test_a_reading_that_engages_reports_its_limb(self):
        read = receipts.Reading(
            wording="w", key="k", label=Label.ENGAGES, reason="r", engaged_under="A50_HOSPITALITY"
        )
        assert read.engaged_limb == "A50_HOSPITALITY"

    def test_a_reading_that_does_not_engage_reports_none(self):
        """So a caller cannot file a row under a limb by reading a stale value."""
        read = receipts.Reading(
            wording="w", key="k", label=Label.NOT_ENGAGED, reason="r", engaged_under="A50_HOSPITALITY"
        )
        assert read.engaged_limb == ""

    def test_reached_with_an_exception_is_not_the_same_as_never_reached(self):
        """The fold that had to be undone.

        ``is_excluded`` puts both under one answer, which is right when the only
        question is whether a line stays in a comparison. It is wrong the moment
        the answers are grouped for somebody to read: "hospitality, but the
        employer is obliged to provide it" and "raw materials" are opposite
        arguments under one heading.
        """
        rescued = receipts.Reading(wording="w", key="k", label=Label.EXCLUDED, reason="r")
        ordinary = receipts.Reading(wording="w", key="k", label=Label.NOT_ENGAGED, reason="r")

        assert rescued.is_excluded and ordinary.is_excluded
        assert rescued.reached_with_exception
        assert not ordinary.reached_with_exception
