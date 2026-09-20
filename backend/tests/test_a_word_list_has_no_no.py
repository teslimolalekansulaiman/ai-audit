"""A list of words that matched nothing has read nothing rather than found nothing.

The check that exists to put restricted expenditure in front of an auditor was
a regular expression of seven English words. Run over a school's purchase
register written in Arabic it reported:

    PR-BLK-001   No descriptions suggesting non-deductible input VAT.
                 - evaluated over 78 rows

Thirty-nine of those seventy-eight lines carried SAR 19,542.25 of input tax,
25.9% of the refund claimed, on gifts, an Eid ice-cream cart, an end-of-year
cake, kindergarten trip tickets, water coupons and coffee-machine refills. The
rule had read none of them and said it had read all of them.

Two things are being asserted here and they are separable.

The first is the sentence in the working rules: a closed vocabulary must
declare itself incomplete. A word list can contribute a cheap yes and has no
no - a hit is an indicator, a miss is silence - so the number of rows it
"evaluated" is the number it matched, never the number it was handed. That much
is arithmetic and needs no model at all, and it is what turns the false pass
into a visible limitation.

The second is that the judgement itself belongs to the classifier, asked once
per description and settled by an auditor, exactly as a bank deposit's is. The
fix for an Arabic register full of parties was never ten Arabic words for
parties: a list fails in the language it was written for too. The one written
by hand while investigating that case missed a SAR 63,218.25 medical-insurance
line because Arabic prefixes attach to the definite article - the line reads
للتأمين where the search term was التأمين.
"""

from decimal import Decimal

import pytest

from app.ai.criteria import Label
from app.investigation.deductibility import DEDUCTIBILITY_QUESTION_KEY
from app.investigation.enums import RuleStatus
from app.investigation.receipts import Reading, fingerprint
from app.rules.registry import get_rule

from .spec_fixtures import case, row

#: Descriptions from the register that exposed this, as it writes them. Test
#: data, not vocabulary: nothing in the engine has ever seen these words, and
#: the parametrised test below says the same thing in four more languages.
CAKE = "كيكة احتفال المدرسة بنهاية العام"
CART = "عربة الايسكريم و بانكيك في احتفال العيد"
TRIP = "قيمة تذاكر رحلة قسم رياض الأطفال"
BRICKS = "توريد طوب اسمنتي لمبنى المستودع الجديد"


def _outcome(ctx, code: str = "PR-BLK-001"):
    rule = get_rule(code)
    assert rule is not None, f"{code} is not registered"
    return rule.evaluate(ctx)


def _line(description: str, number: str = "MISC/0001", amount: str = "1000.00"):
    value = Decimal(amount)
    return row(
        number,
        description=description,
        amount_excl_vat=value,
        vat_charged=value * Decimal("0.15"),
        total_incl_vat=value * Decimal("1.15"),
    )


def _read(*verdicts: tuple[str, Label], confirmed: bool = True) -> dict:
    """Readings as the store holds them: per question, per description."""
    return {
        DEDUCTIBILITY_QUESTION_KEY: {
            fingerprint(text): Reading(
                wording=text,
                key=fingerprint(text),
                label=label,
                reason="read against the criteria",
                confirmed=confirmed,
            )
            for text, label in verdicts
        }
    }


class TestTheFalsePassThatStartedIt:
    def test_a_register_nothing_could_classify_does_not_report_a_pass(self):
        ctx = case(purchases=[_line(CAKE, "MISC/0001"), _line(CART, "MISC/0002")])
        outcome = _outcome(ctx)
        assert outcome.status is RuleStatus.NOT_RUN
        assert "read nothing rather than found nothing" in outcome.skipped_reason

    def test_it_says_how_many_it_could_not_read(self):
        ctx = case(purchases=[_line(CAKE, "MISC/0001"), _line(CART, "MISC/0002")])
        assert "2 description(s)" in _outcome(ctx).skipped_reason

    @pytest.mark.parametrize(
        "description",
        [
            pytest.param(CART, id="arabic"),
            pytest.param("Chariot à glace pour la fête de fin d'année", id="french"),
            pytest.param("年末のお祝いのケーキ", id="japanese"),
            pytest.param("Torta per la festa di fine anno", id="italian"),
            pytest.param("Тележка с мороженым для праздника", id="russian"),
        ],
    )
    def test_the_same_holds_in_every_language_the_list_was_not_written_for(self, description):
        """The class of defect, not the file. Arabic is where it was found; a
        list written for Arabic would fail the next four the same way."""
        assert _outcome(case(purchases=[_line(description)])).status is RuleStatus.NOT_RUN


class TestWhatTheWordListStillDoes:
    def test_a_hit_is_still_an_indicator(self):
        ctx = case(purchases=[_line("Staff meal at a restaurant", "MISC/0001")])
        outcome = _outcome(ctx)
        assert outcome.status is RuleStatus.WARNING
        assert len(outcome.exceptions) == 1

    def test_the_finding_says_a_word_put_it_there_rather_than_a_verdict(self):
        """A word that happened to appear and a judgement against the criteria
        are not the same quality of evidence, and an auditor deciding which
        lines to spend an afternoon on needs to know which they are reading."""
        ctx = case(purchases=[_line("Client entertainment", "MISC/0001")])
        computed = _outcome(ctx).exceptions[0].computed
        assert computed["why_it_is_here"] == "matched this check's word list"

    def test_a_hit_counts_only_itself_as_classified(self):
        """One match in a register of five is one row read, not five."""
        rows = [_line("Catering for the board", "MISC/0001")] + [
            _line(CAKE, f"MISC/{n:04d}") for n in range(2, 6)
        ]
        outcome = _outcome(case(purchases=rows))
        assert outcome.records_evaluated == 1
        assert outcome.metrics["not_classified"] == "4"
        assert "4 of the 5 description(s) here could not be classified" in outcome.summary


class TestWhenTheDescriptionsHaveBeenRead:
    def test_a_reading_puts_a_line_in_front_of_the_auditor(self):
        ctx = case(
            purchases=[_line(CART, "MISC/0001"), _line(BRICKS, "MISC/0002")],
            readings=_read((CART, Label.ENGAGES), (BRICKS, Label.NOT_ENGAGED)),
        )
        outcome = _outcome(ctx)
        assert outcome.status is RuleStatus.WARNING
        assert [e.reference for e in outcome.exceptions] == ["MISC/0001"]
        assert outcome.records_evaluated == 2
        assert outcome.metrics["not_classified"] == "0"

    def test_a_register_read_and_found_clean_is_a_pass_over_all_of_it(self):
        ctx = case(
            purchases=[_line(BRICKS, "MISC/0001"), _line(BRICKS, "MISC/0002")],
            readings=_read((BRICKS, Label.NOT_ENGAGED)),
        )
        outcome = _outcome(ctx)
        assert outcome.status is RuleStatus.PASSED
        assert outcome.records_evaluated == 2
        assert "sign" not in outcome.summary
        assert "could not be classified" not in outcome.summary

    def test_a_register_half_read_and_clean_is_a_pass_over_half_of_it(self):
        """The distinction rule 2 is built on: a clean verdict over part of a
        population and one over all of it look identical, and only one of them
        means what an auditor takes it to mean."""
        ctx = case(
            purchases=[_line(BRICKS, "MISC/0001"), _line(CAKE, "MISC/0002")],
            readings=_read((BRICKS, Label.NOT_ENGAGED)),
        )
        outcome = _outcome(ctx)
        assert outcome.status is RuleStatus.PASSED
        assert outcome.records_evaluated == 1
        assert "1 of the 2 description(s) here could not be classified" in outcome.summary

    def test_an_unclear_reading_is_not_a_classification(self):
        """Reported, never guessed. A description the model could not settle is
        exactly as unassessed as one nothing has looked at."""
        ctx = case(
            purchases=[_line(CAKE, "MISC/0001")],
            readings=_read((CAKE, Label.UNCLEAR)),
        )
        assert _outcome(ctx).status is RuleStatus.NOT_RUN

    def test_an_exception_the_criteria_take_back_out_is_clean(self):
        ctx = case(
            purchases=[_line(TRIP, "MISC/0001")],
            readings=_read((TRIP, Label.EXCLUDED)),
        )
        outcome = _outcome(ctx)
        assert outcome.status is RuleStatus.PASSED
        assert outcome.records_evaluated == 1


class TestTheCriticalTwinOnTheSameQuestion:
    """VAT-MATH-011 asks the same thing and could not be taught the answer.

    Two rules ask whether input tax was claimed on expenditure the regulations
    restrict, because the platform grew two rule registries. Only the Medium
    one was given the seam to the confirmed readings. The Critical one held the
    word list alone, which meant an auditor could work through every
    description on a register, agree what each of them was, and this check
    would go on declining over all of it - a Critical that no amount of the
    auditor's own work could ever make run.

    The list is not a reliable fast path even in the language it was written
    for. Arabic attaches its article and its prepositions to the front of a
    word, so the listed term ضيافة is absent from الضيافة and from للضيافة,
    which are how anybody actually writes it.
    """

    @staticmethod
    def _spec(ctx):
        import app.rules.spec_rules  # noqa: F401
        from app.rules.engine import run

        return next(o for o in run(ctx, only=["VAT-MATH-011"]).outcomes)

    def test_a_confirmed_reading_reaches_it(self):
        """The defect, stated as the behaviour that was missing."""
        ctx = case(
            purchases=[_line(CART, "MISC/0001"), _line(BRICKS, "MISC/0002")],
            readings=_read((CART, Label.ENGAGES), (BRICKS, Label.NOT_ENGAGED)),
        )
        outcome = self._spec(ctx)
        assert outcome.status is RuleStatus.EXCEPTION
        assert [f.evidence_ref for f in outcome.failures] == ["MISC/0001"]
        assert outcome.evaluated == 2
        assert "not_classified" not in outcome.metrics

    def test_the_two_rules_agree_about_one_line(self):
        """Whatever else they differ on, they cannot disagree about a line an
        auditor has settled - which is the point of both reading the same
        answer rather than each holding an opinion."""
        ctx = case(
            purchases=[_line(CART, "MISC/0001")],
            readings=_read((CART, Label.ENGAGES)),
        )
        assert _outcome(ctx).status is RuleStatus.WARNING
        assert self._spec(ctx).status is RuleStatus.EXCEPTION

    def test_a_reading_beats_a_word_that_happened_to_appear(self):
        ctx = case(
            purchases=[_line("Catering equipment resold to customers", "MISC/0001")],
            readings=_read(("Catering equipment resold to customers", Label.NOT_ENGAGED)),
        )
        outcome = self._spec(ctx)
        assert outcome.status is RuleStatus.PASSED
        assert outcome.evaluated == 1

    def test_an_unclear_reading_is_not_a_classification(self):
        ctx = case(purchases=[_line(CAKE, "MISC/0001")], readings=_read((CAKE, Label.UNCLEAR)))
        assert self._spec(ctx).status is RuleStatus.NOT_RUN

    def test_only_confirmed_readings_ever_reach_a_rule(self):
        """Where the confirm gate is, given that it is not in the rule.

        A rule trusts its context: ``receipt_readings`` holds confirmed
        readings only, because the round builds it from ``Held.confirmed``.
        Asserted here rather than left to another file, for two reasons. This
        is the most expensive place for that filter to be wrong - a Critical
        raised against a taxpayer on a proposal nobody agreed - and a reader of
        this file would otherwise go looking for the check inside the rule,
        where it deliberately is not: putting it in one of the two rules that
        ask this question is how they drift apart again.
        """
        from app.investigation.receipts import Held

        proposal = Reading(CART, fingerprint(CART), Label.ENGAGES, "read", confirmed=False)
        agreed = Reading(BRICKS, fingerprint(BRICKS), Label.ENGAGES, "read", confirmed=True)
        held = Held({proposal.key: proposal, agreed.key: agreed})

        assert list(held.confirmed) == [agreed.key]
        assert held.awaiting == (proposal,)

    def test_the_finding_says_which_of_the_two_put_it_there(self):
        read = case(purchases=[_line(CART, "MISC/0001")], readings=_read((CART, Label.ENGAGES)))
        listed = case(purchases=[_line("Client entertainment", "MISC/0001")])
        assert "confirmed by an auditor" in self._spec(read).failures[0].detail["read from"]
        assert "word list" in self._spec(listed).failures[0].detail["read from"]

    def test_what_the_list_still_matched_is_counted_apart(self):
        """A word that happened to appear and a judgement against the criteria
        are not the same quality of evidence, so the count of each is on the
        rule rather than left to whoever reads the findings one by one."""
        ctx = case(purchases=[_line("Client entertainment", "MISC/0001")])
        assert self._spec(ctx).metrics["matched_by_word_list"] == "1"

    @pytest.mark.parametrize(
        "description",
        [
            pytest.param("ضيافة", id="the-listed-term-itself"),
            pytest.param("الضيافة", id="with-the-definite-article"),
            pytest.param("للضيافة", id="with-a-preposition"),
            pytest.param("مصاريف الضيافة", id="in-a-phrase"),
        ],
    )
    def test_the_reading_settles_what_the_list_cannot(self, description):
        """Only the first of these four is in the list, and all four are the
        same word. Adding the other three would be tuning the rule to the file
        it was shown; reading the description is what covers the class."""
        ctx = case(
            purchases=[_line(description, "MISC/0001")],
            readings=_read((description, Label.ENGAGES)),
        )
        assert self._spec(ctx).status is RuleStatus.EXCEPTION


class TestWhoseAnswerWins:
    def test_a_reading_beats_a_word_that_happened_to_appear(self):
        """The auditor has been through this one. A list that still has an
        opinion about it is not a second vote."""
        ctx = case(
            purchases=[_line("Catering equipment resold to customers", "MISC/0001")],
            readings=_read(("Catering equipment resold to customers", Label.NOT_ENGAGED)),
        )
        outcome = _outcome(ctx)
        assert outcome.status is RuleStatus.PASSED
        assert outcome.records_evaluated == 1

    def test_the_reading_carries_its_own_reason_onto_the_finding(self):
        ctx = case(
            purchases=[_line(CART, "MISC/0001")],
            readings=_read((CART, Label.ENGAGES)),
        )
        assert _outcome(ctx).exceptions[0].computed["why_it_is_here"] == "read against the criteria"


class TestWhenThereIsNothingToRead:
    def test_a_register_with_no_descriptions_declines_and_says_so(self):
        rows = [row("MISC/0001", description=None), row("MISC/0002", description="   ")]
        outcome = _outcome(case(purchases=rows))
        assert outcome.status is RuleStatus.NOT_RUN
        assert "carries a description" in outcome.skipped_reason


class TestTheMoneyItReports:
    def test_the_finding_carries_the_input_tax_riding_on_those_lines(self):
        """What made the miss expensive: the lines it did not raise were a
        quarter of the refund, and a finding with no figure on it is one an
        auditor cannot rank against the others."""
        ctx = case(
            purchases=[_line(CART, "MISC/0001", "1400.00"), _line(BRICKS, "MISC/0002", "9000.00")],
            readings=_read((CART, Label.ENGAGES), (BRICKS, Label.NOT_ENGAGED)),
        )
        outcome = _outcome(ctx)
        assert outcome.amount_affected == Decimal("1400.00")
        assert outcome.vat_impact == Decimal("210.00")
