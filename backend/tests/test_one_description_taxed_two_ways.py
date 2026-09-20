"""The same work, taxed two ways, and nothing that looked at the pair.

Every rate check in the engine tests a line against itself: does the VAT on it
follow from the amount on it. So a register can charge the standard rate on one
line and nothing on another, under the same description, and pass all of them -
each line is internally consistent and nothing compared the two.

On the register that exposed this, three identical Arabic descriptions carried
SAR 277,767.00 with no VAT against SAR 67,750.01 at the standard rate. Both
halves passed every check that ran, and the largest question on the case
reached no screen.

What is asserted here is deliberately narrower than "this is wrong". The same
words can cover a domestic supply and an export, a period either side of a rate
change, a part-exempt activity. The register does not say which, and neither
does this rule: it reports that the file treats one description two ways and
does not explain it, names both sides with their values, and leaves the answer
to the invoice. What it must never do is pick a side.
"""

from decimal import Decimal

import pytest

from app.investigation.enums import RuleStatus
from app.rules.registry import get_rule

from .spec_fixtures import case, row

#: As the register writes it. Test data, not vocabulary.
TUITION = "رسوم دراسية للفصل الدراسي الأول"
BUS = "رسوم النقل المدرسي"


def _outcome(ctx, code: str = "SR-TRT-001"):
    rule = get_rule(code)
    assert rule is not None, f"{code} is not registered"
    return rule.evaluate(ctx)


def _line(description, ref, amount, *, vat=None, category=None):
    """One register line, with its implied rate derived rather than assumed.

    The shared fixture defaults both `implied_vat_rate` and `supply_category`
    to a standard-rated line, so a helper that passed only the amounts would
    hand every row a 15% rate whatever VAT it carried - and the tests below
    would pass without the rule ever reading the figures.
    """
    value = Decimal(amount)
    charged = Decimal(vat) if vat is not None else value * Decimal("0.15")
    return row(
        ref,
        description=description,
        amount_excl_vat=value,
        vat_charged=charged,
        total_incl_vat=value + charged,
        implied_vat_rate=(charged / value) if value else None,
        supply_category=category,
    )


class TestTheSplitItWasBuiltFor:
    def test_one_description_taxed_both_ways_is_reported(self):
        ctx = case(
            sales=[
                _line(TUITION, "INV-1", "277767.00", vat="0.00"),
                _line(TUITION, "INV-2", "67750.01"),
            ]
        )
        outcome = _outcome(ctx)
        assert outcome.status is RuleStatus.WARNING
        assert len(outcome.exceptions) == 1
        assert "taxed more than one way" in outcome.summary

    def test_it_names_both_sides_with_their_values(self):
        """An auditor deciding whether to spend an afternoon on this needs the
        two figures, not the fact that they differ."""
        ctx = case(
            sales=[
                _line(TUITION, "INV-1", "277767.00", vat="0.00"),
                _line(TUITION, "INV-2", "67750.01"),
            ]
        )
        computed = _outcome(ctx).exceptions[0].computed
        assert computed["no VAT: value"] == "277767.00"
        assert computed["the standard rate: value"] == "67750.01"
        assert computed["compared_on"] == "the VAT each line carries"
        assert "INV-1" in computed["no VAT: invoices"]

    def test_it_claims_no_tax(self):
        """Which side is wrong is what has not been established. The figure is
        carried as what it would come to if the untaxed side should have been
        taxed - a metric an auditor can argue with, not an assessment."""
        ctx = case(
            sales=[
                _line(TUITION, "INV-1", "277767.00", vat="0.00"),
                _line(TUITION, "INV-2", "67750.01"),
            ]
        )
        outcome = _outcome(ctx)
        assert outcome.vat_impact is None
        assert outcome.metrics["untaxed_value_in_split_groups"] == "277767.00"
        assert outcome.metrics["value_at_standard_rate_if_taxable"] == "41665.05"


class TestWhatItRefusesToCallASplit:
    def test_a_description_appearing_once_says_nothing(self):
        ctx = case(sales=[_line(TUITION, "INV-1", "100.00"), _line(BUS, "INV-2", "200.00")])
        assert _outcome(ctx).status is RuleStatus.NOT_RUN

    def test_a_consistent_register_passes_over_what_it_compared(self):
        ctx = case(
            sales=[
                _line(TUITION, "INV-1", "100.00"),
                _line(TUITION, "INV-2", "200.00"),
                _line(BUS, "INV-3", "50.00", vat="0.00"),
                _line(BUS, "INV-4", "70.00", vat="0.00"),
            ]
        )
        outcome = _outcome(ctx)
        assert outcome.status is RuleStatus.PASSED
        assert outcome.records_evaluated == 4

    def test_the_same_rate_written_two_ways_is_one_treatment(self):
        """Rounding is not a disagreement about treatment."""
        ctx = case(
            sales=[
                _line(TUITION, "INV-1", "100.00", vat="15.00"),
                _line(TUITION, "INV-2", "100.00", vat="15.01"),
            ]
        )
        assert _outcome(ctx).status is RuleStatus.PASSED


class TestWhichBasisItCompared:
    def test_a_stated_treatment_is_what_is_compared_where_the_file_has_one(self):
        ctx = case(
            sales=[
                _line(TUITION, "INV-1", "100.00", vat="0.00", category="Zero-rated"),
                _line(TUITION, "INV-2", "100.00", category="Standard-rated"),
            ]
        )
        outcome = _outcome(ctx)
        assert outcome.status is RuleStatus.WARNING
        assert outcome.exceptions[0].computed["compared_on"] == "the treatment each line states"

    def test_a_stated_treatment_agreeing_across_the_group_is_not_a_split(self):
        """Two lines stating the same treatment and carrying different VAT is a
        question for the rate check, not this one. Comparing them here would
        report one arithmetic fault as two findings."""
        ctx = case(
            sales=[
                _line(TUITION, "INV-1", "100.00", vat="0.00", category="Zero-rated"),
                _line(TUITION, "INV-2", "100.00", vat="15.00", category="Zero-rated"),
            ]
        )
        assert _outcome(ctx).status is RuleStatus.PASSED

    def test_a_group_half_stated_and_half_not_is_not_compared(self):
        """Putting a stated answer against a derived one would report the
        file's own incompleteness as a disagreement about tax."""
        ctx = case(
            sales=[
                _line(TUITION, "INV-1", "100.00", vat="0.00", category="Zero-rated"),
                _line(TUITION, "INV-2", "100.00"),
            ]
        )
        outcome = _outcome(ctx)
        assert outcome.status is RuleStatus.NOT_RUN
        assert "could not be read on one footing" in outcome.skipped_reason


class TestWhatItCouldNotCompare:
    def test_it_counts_the_lines_it_could_not_read(self):
        """A check that examined a third of a register and one that examined
        all of it read the same on a screen unless it says which."""
        ctx = case(
            sales=[
                _line(TUITION, "INV-1", "277767.00", vat="0.00"),
                _line(TUITION, "INV-2", "67750.01"),
                row(
                    "INV-3",
                    description=BUS,
                    amount_excl_vat=None,
                    vat_charged=None,
                    implied_vat_rate=None,
                    supply_category=None,
                ),
                row(
                    "INV-4",
                    description=BUS,
                    amount_excl_vat=None,
                    vat_charged=None,
                    implied_vat_rate=None,
                    supply_category=None,
                ),
            ]
        )
        outcome = _outcome(ctx)
        assert outcome.metrics["lines_compared"] == "2"
        assert outcome.metrics["lines_not_compared"] == "2"
        assert "could not be read on one footing" in outcome.summary

    def test_a_register_with_no_descriptions_declines(self):
        ctx = case(sales=[row("INV-1", description=None), row("INV-2", description="  ")])
        outcome = _outcome(ctx)
        assert outcome.status is RuleStatus.NOT_RUN
        assert "no two lines could be compared" in outcome.skipped_reason


class TestItIsNotTunedToOneFile:
    @pytest.mark.parametrize(
        "description",
        [
            pytest.param(TUITION, id="arabic"),
            pytest.param("Frais de scolarité du premier trimestre", id="french"),
            pytest.param("第一学期の授業料", id="japanese"),
            pytest.param("Плата за обучение", id="russian"),
            pytest.param("Term one tuition", id="english"),
        ],
    )
    def test_the_split_is_found_whatever_the_register_is_written_in(self, description):
        """Nothing here reads the words. Two lines are the same line because
        their descriptions match, which is true in every language."""
        ctx = case(
            sales=[
                _line(description, "INV-1", "1000.00", vat="0.00"),
                _line(description, "INV-2", "1000.00"),
            ]
        )
        assert _outcome(ctx).status is RuleStatus.WARNING

    def test_spacing_and_case_do_not_make_two_descriptions(self):
        ctx = case(
            sales=[
                _line("Term one  TUITION ", "INV-1", "1000.00", vat="0.00"),
                _line("term one tuition", "INV-2", "1000.00"),
            ]
        )
        assert _outcome(ctx).status is RuleStatus.WARNING

    def test_the_purchase_side_is_the_same_check(self):
        ctx = case(
            purchases=[
                _line("Bulk cement delivery", "PI-1", "1000.00", vat="0.00"),
                _line("Bulk cement delivery", "PI-2", "1000.00"),
            ]
        )
        assert _outcome(ctx, "PR-TRT-001").status is RuleStatus.WARNING
