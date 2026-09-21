"""Severity, and the fact that it is computed rather than asserted.

Before this, a grade came from a line in a JSON file. It ordered a list
correctly and it could not answer the only question an auditor actually asks
about one, which is *why is this High and that one Medium*. "Because the spec
says so" has the same shape as a model's confidence score: a number nobody can
disagree with, which is worse than a number nobody believes.

So the grade is three measurements crossed, and what is tested here is mostly
the shape of the grid rather than individual cells. One property matters more
than all the rest: **Critical is reachable from exactly one cell**. It is the
grade that refuses sign-off, and a screen where questions can reach it is a
screen where the sign-off gate stops meaning anything.
"""

from decimal import Decimal

import pytest

from app.investigation.enums import RuleCategory, Severity
from app.investigation.grading import (
    FULL_ENOUGH,
    Band,
    Certainty,
    band_for,
    certainty_of,
    grade,
)

NET = Decimal("1000000.00")


def graded(tax: str | None, certainty: Certainty, coverage: str | None = None):
    return grade(
        tax_at_risk=None if tax is None else Decimal(tax),
        net_vat=NET,
        certainty=certainty,
        coverage=None if coverage is None else Decimal(coverage),
    )


class TestTheBand:
    """Exposure as a share, never as a figure."""

    @pytest.mark.parametrize(
        ("tax", "expected"),
        [
            ("150000.00", Band.MATERIAL),
            ("100000.00", Band.MATERIAL),
            ("99999.00", Band.MODERATE),
            ("20000.00", Band.MODERATE),
            ("19999.00", Band.MINOR),
            ("1.00", Band.MINOR),
        ],
    )
    def test_the_thresholds_are_where_they_are_stated(self, tax, expected):
        band, _ = band_for(Decimal(tax), NET)
        assert band is expected

    def test_a_share_is_of_the_case_not_of_a_fixed_number_of_riyals(self):
        """The reason it is a share at all. The same SAR 60,000 is a material
        question on a small taxpayer and a minor one on a large taxpayer, and a
        threshold in riyals would make the engine harsher on the small one with
        no rule anywhere saying that is what it does."""
        small, _ = band_for(Decimal("60000.00"), Decimal("200000.00"))
        large, _ = band_for(Decimal("60000.00"), Decimal("9000000.00"))

        assert small is Band.MATERIAL
        assert large is Band.MINOR

    def test_the_sign_of_the_position_does_not_change_the_size_of_the_question(self):
        """A refund position of SAR 400,000 is the same size of question as a
        liability of SAR 400,000, and reading the share off a signed figure
        would grade every refund case as though nothing were at stake."""
        payable, share = band_for(Decimal("120000.00"), Decimal("1000000.00"))
        refund, refund_share = band_for(Decimal("-120000.00"), Decimal("-1000000.00"))

        assert (payable, share) == (refund, refund_share)

    def test_nothing_priced_is_not_the_same_as_priced_small(self):
        """The distinction the whole band rests on. A check that could not put
        a figure on what it found has not said the figure is small, and
        rounding that to MINOR is the engine deciding that what it failed to
        measure does not matter."""
        assert band_for(None, NET)[0] is Band.UNPRICED
        assert band_for(Decimal("1.00"), NET)[0] is Band.MINOR

    def test_no_denominator_is_also_unpriced(self):
        """A case with no VAT return has no net VAT, so there is no share to
        read. Defaulting to minor would be the same false comfort."""
        assert band_for(Decimal("500000.00"), None)[0] is Band.UNPRICED
        assert band_for(Decimal("500000.00"), Decimal("0.00"))[0] is Band.UNPRICED


class TestCertainty:
    """A property of what the check does, not of how anybody feels about it."""

    def test_line_checks_establish_and_comparisons_only_indicate(self):
        assert certainty_of(RuleCategory.SALES) is Certainty.ESTABLISHED
        assert certainty_of(RuleCategory.PURCHASE) is Certainty.ESTABLISHED
        assert certainty_of(RuleCategory.RECONCILIATION) is Certainty.INDICATED
        assert certainty_of(RuleCategory.ANALYTICAL) is Certainty.RAISED

    def test_a_family_nobody_mapped_cannot_reach_critical(self):
        """The safe default, and the reason it is the middle one rather than
        the lowest. A new rule family inheriting ESTABLISHED could block
        sign-off on nobody's authority; one inheriting RAISED would quietly
        demote real arithmetic. INDICATED overstates least in both directions."""
        assert certainty_of(None) is Certainty.INDICATED
        assert certainty_of(RuleCategory.EVIDENCE) is Certainty.INDICATED


class TestTheGrid:
    """The shape, which is the argument."""

    def test_critical_is_reachable_from_exactly_one_cell(self):
        """The property the sign-off gate rests on. Established *and* material,
        and nothing else, however large the figure beside it."""
        reached = [
            (certainty, tax)
            for certainty in Certainty
            for tax in ("900000.00", "150000.00", "50000.00", "1000.00", None)
            if graded(tax, certainty).severity is Severity.CRITICAL
        ]

        assert reached == [(Certainty.ESTABLISHED, "900000.00"), (Certainty.ESTABLISHED, "150000.00")]

    def test_a_signal_cannot_be_critical_however_big_the_number(self):
        """Nine-tenths of the period's tax, and still not a Critical, because
        what is large is the question rather than the error. A screen where a
        question can block sign-off is a screen where the gate is ignored."""
        huge = graded("900000.00", Certainty.RAISED)

        assert huge.severity is Severity.MEDIUM
        assert huge.band is Band.MATERIAL

    def test_the_same_money_grades_differently_by_what_was_proven(self):
        """The whole point of crossing two axes rather than ranking on one."""
        money = "150000.00"

        assert graded(money, Certainty.ESTABLISHED).severity is Severity.CRITICAL
        assert graded(money, Certainty.INDICATED).severity is Severity.HIGH
        assert graded(money, Certainty.RAISED).severity is Severity.MEDIUM

    def test_an_unpriced_item_is_graded_on_certainty_alone(self):
        """It cannot be banded, so the grid's UNPRICED column is what it is
        read off - and that column never reaches Critical either, because a
        Critical asserts a figure and there is no figure."""
        assert graded(None, Certainty.ESTABLISHED).severity is Severity.MEDIUM
        assert graded(None, Certainty.RAISED).severity is Severity.LOW


class TestCoverage:
    """It holds a grade down. It never lifts one."""

    def test_a_critical_over_part_of_a_file_is_held_at_high(self):
        capped = graded("150000.00", Certainty.ESTABLISHED, coverage="62")

        assert capped.severity is Severity.HIGH
        assert capped.capped is True
        assert any("claims more than was tested" in line for line in capped.because)

    def test_full_coverage_leaves_the_grid_alone(self):
        full = graded("150000.00", Certainty.ESTABLISHED, coverage=str(FULL_ENOUGH))

        assert full.severity is Severity.CRITICAL
        assert full.capped is False

    def test_it_never_reaches_above_what_the_grid_gave(self):
        """The direction that matters. Coverage is a cap, so whatever it does
        the result is never more severe than the two axes alone said - a
        reading over every line of a register must not outrank arithmetic,
        which is what "coverage only holds down" means."""
        order = list(Severity)
        for certainty in Certainty:
            for tax in ("900000.00", "50000.00", "100.00", None):
                uncapped = graded(tax, certainty)
                for share in ("0", "20", "62", "100"):
                    with_coverage = graded(tax, certainty, coverage=share)

                    assert order.index(with_coverage.severity) >= order.index(uncapped.severity)

    def test_more_coverage_is_never_a_lighter_grade(self):
        """The other direction, and the one a bug would invert silently: a
        check that saw more of the file cannot come out softer than the same
        check that saw less of it."""
        order = list(Severity)
        for certainty in Certainty:
            for tax in ("900000.00", "50000.00", "100.00", None):
                less = graded(tax, certainty, coverage="20")
                more = graded(tax, certainty, coverage="100")

                assert order.index(more.severity) <= order.index(less.severity)


class TestTheThingsThatAreNotGraded:
    """Two of them, and neither is LOW."""

    def test_a_limit_of_the_file_carries_no_severity_at_all(self):
        """Working rule 2b. Sixty of seventy-eight supplier identifiers were
        replaced before the register was sent: correct about the export, silent
        about the taxpayer, and a screen of Criticals if graded."""
        limited = grade(
            tax_at_risk=Decimal("400000.00"),
            net_vat=NET,
            certainty=Certainty.ESTABLISHED,
            limitation="Supplier identifiers were substituted before the file was sent.",
        )

        assert limited.severity is None
        assert limited.graded is False
        assert limited.blocks_sign_off is False
        assert "substituted" in limited.ungraded_because

    def test_a_check_that_did_not_run_carries_no_severity_either(self):
        """Working rule 2. It has a reason and the field that stopped it;
        grading it would turn an absence into a verdict in one direction."""
        declined = grade(
            tax_at_risk=None,
            net_vat=NET,
            certainty=Certainty.ESTABLISHED,
            did_not_run="The purchase register has not been provided.",
        )

        assert declined.severity is None
        assert "not been provided" in declined.ungraded_because

    def test_ungraded_is_not_low(self):
        """Said as a test because it is the mistake a screen makes: rendering
        `severity or 'LOW'` puts a property of the export at the bottom of a
        severity list, where it reads as "we looked and it was fine"."""
        ungraded = grade(
            tax_at_risk=Decimal("1.00"),
            net_vat=NET,
            certainty=Certainty.RAISED,
            limitation="All figures on this register are negative.",
        )
        lowest = graded("1.00", Certainty.RAISED)

        assert lowest.severity is Severity.LOW
        assert ungraded.severity is not Severity.LOW
        assert ungraded.severity is None


class TestWhatItSaysForItself:
    """The grade has to explain itself, or it is the spec's number again."""

    def test_every_graded_item_carries_one_line_per_input(self):
        reasons = graded("150000.00", Certainty.ESTABLISHED, coverage="95").because

        assert len(reasons) == 3
        assert reasons[0].startswith("Exposure")
        assert reasons[1].startswith("Certainty")
        assert reasons[2].startswith("Coverage")

    def test_the_share_is_in_the_sentence_where_there_is_one(self):
        assert "15.0% of net VAT" in graded("150000.00", Certainty.ESTABLISHED).because[0]

    def test_an_unmeasured_coverage_says_so_rather_than_claiming_full(self):
        """A check that did not report its coverage is not a check that saw
        everything, and a sentence reading "Coverage - 100%" would be inventing
        the one number this whole module exists to stop being invented."""
        silent = graded("150000.00", Certainty.ESTABLISHED, coverage=None)

        assert "did not report how much it reached" in silent.because[2]

    def test_no_confidence_number_anywhere_on_a_grade(self):
        """Working rule 3. The grade carries measurements and words; anything
        shaped like a score is the thing this replaced."""
        built = graded("150000.00", Certainty.ESTABLISHED, coverage="95")

        assert not hasattr(built, "confidence")
        assert not any("confiden" in line.lower() for line in built.because)
