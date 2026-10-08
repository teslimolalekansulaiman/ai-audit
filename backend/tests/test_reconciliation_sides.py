"""Grouping the bridges the way an auditor reads them, and what the pairs say.

Four sibling panels - sales value, output VAT, purchase value, input VAT - are
four subtotals and no money. None of them is the figure the taxpayer pays, and
none of them says whether a difference is in the population, the classification
or the rate. Both of those come from reading two levels together, so both are
tested here.
"""

from __future__ import annotations

from decimal import Decimal

from app.investigation import schemas as S
from app.investigation.enums import ReconciliationKind, ReconciliationSide
from app.investigation.service import _reading, _sides


def entry(kind: ReconciliationKind, measures: str, unexplained: str | None) -> S.ReconciliationOut:
    return S.ReconciliationOut(
        kind=kind,
        label=kind.value,
        declared=Decimal("100.00"),
        reconstructed=Decimal("100.00"),
        explained=Decimal("0.00"),
        unexplained=None if unexplained is None else Decimal(unexplained),
        declared_source="",
        reconstructed_source="",
        items=[],
        measures=measures,
    )


SALES_BASE = ReconciliationKind.SALES
SALES_TAX = ReconciliationKind.OUTPUT_VAT


def sales(base: str | None, tax: str | None) -> list[S.ReconciliationOut]:
    return [entry(SALES_BASE, "base", base), entry(SALES_TAX, "tax", tax)]


class TestGrouping:
    def test_the_net_position_comes_first(self):
        """It is the only figure on the screen that is tax rather than a subtotal."""
        built = _sides(
            [
                *sales("0.00", "0.00"),
                entry(ReconciliationKind.NET_VAT, "tax", "0.00"),
            ]
        )
        assert built[0].side is ReconciliationSide.OVERVIEW

    def test_sales_precedes_purchases(self):
        built = _sides(
            [
                entry(ReconciliationKind.PURCHASE, "base", "0.00"),
                *sales("0.00", "0.00"),
            ]
        )
        assert [s.side for s in built] == [ReconciliationSide.SALES, ReconciliationSide.PURCHASES]

    def test_the_consideration_is_shown_before_the_tax_on_it(self):
        """The order the return is written in, whatever order they were computed."""
        built = _sides(list(reversed(sales("0.00", "0.00"))))
        assert [e.measures for e in built[0].entries] == ["base", "tax"]

    def test_a_side_carries_the_gap_at_the_tax_level(self):
        """The base gap is context. The tax gap is the money."""
        built = _sides(sales("292170.00", "44050.50"))
        assert built[0].unexplained_vat == Decimal("44050.50")

    def test_a_side_with_nothing_in_it_is_not_rendered_empty(self):
        assert _sides([entry(ReconciliationKind.NET_VAT, "tax", "0.00")])[0].entries


class TestWhatTheTwoLevelsSayTogether:
    """The reason for putting them on one panel at all."""

    def test_both_agreeing_says_so_plainly(self):
        assert "both agree" in _reading(ReconciliationSide.SALES, sales("0.00", "0.00"))

    def test_a_base_that_differs_alone_reads_as_classification(self):
        """The same money, sorted into different boxes - not money missing."""
        assert "classification" in _reading(ReconciliationSide.SALES, sales("50000.00", "0.00"))

    def test_a_tax_that_differs_alone_reads_as_a_rate_question(self):
        """The same supplies, taxed differently."""
        assert "rate applied" in _reading(ReconciliationSide.SALES, sales("0.00", "7500.00"))

    def test_both_differing_reads_as_a_population_question(self):
        reading = _reading(ReconciliationSide.SALES, sales("292170.00", "44050.50"))
        assert "population" in reading

    def test_rounding_is_not_a_discrepancy(self):
        """A riyal either way is arithmetic, not a finding."""
        assert "both agree" in _reading(ReconciliationSide.SALES, sales("0.40", "0.30"))

    def test_it_stays_silent_when_only_one_level_could_be_reconciled(self):
        """A diagnosis drawn from one figure would be a guess dressed as one."""
        reading = _reading(ReconciliationSide.SALES, sales(None, "44050.50"))
        assert "neither explains the other" in reading

    def test_the_overview_states_the_direction_and_the_amount(self):
        entries = [entry(ReconciliationKind.NET_VAT, "tax", "44050.50")]
        reading = _reading(ReconciliationSide.OVERVIEW, entries)
        assert "44,050.50" in reading and "more" in reading

    def test_the_overview_names_the_other_direction_too(self):
        entries = [entry(ReconciliationKind.NET_VAT, "tax", "-44050.50")]
        assert "less" in _reading(ReconciliationSide.OVERVIEW, entries)

    def test_a_net_position_that_reconciles_says_it_without_a_number(self):
        entries = [entry(ReconciliationKind.NET_VAT, "tax", "0.00")]
        assert "is what the two registers support" in _reading(ReconciliationSide.OVERVIEW, entries)

    def test_an_overview_that_cannot_be_stated_says_so(self):
        entries = [entry(ReconciliationKind.NET_VAT, "tax", None)]
        assert "cannot be stated" in _reading(ReconciliationSide.OVERVIEW, entries)


class TestTheNetBridge:
    """Built from both registers, so it needs both."""

    def test_it_is_absent_when_only_one_register_is_held(self):
        from app.rules.reconciliation import net_vat_bridge

        from .spec_fixtures import case, row

        assert net_vat_bridge(case(purchases=[row()])) is None

    def test_it_never_disagrees_with_the_sides_it_is_built_from(self):
        """It adds direction and scale, not a fifth opinion.

        A net figure computed some other way than output less input would put a
        fifth number on the screen that the four below it cannot account for.
        """
        from app.rules.reconciliation import input_vat_bridge, net_vat_bridge, output_vat_bridge

        from .spec_fixtures import case, row, vat_return

        ctx = case(
            sales=[row()],
            purchases=[row(vat_charged=Decimal("30.00"), amount_excl_vat=Decimal("200.00"))],
            returned=vat_return(
                amounts={"standard_rated_purchases": Decimal("200.00")},
                vats={"standard_rated_purchases": Decimal("30.00")},
            ),
        )
        net = net_vat_bridge(ctx)
        output = output_vat_bridge(ctx)
        recoverable = input_vat_bridge(ctx)
        assert net is not None and output is not None and recoverable is not None
        assert net.reconstructed == output.reconstructed - recoverable.reconstructed

    def test_it_subtracts_the_halves_itself_when_the_return_states_no_net(self):
        """The return states the two halves even where it omits the net.

        Doing the subtraction here is not trusting the taxpayer's arithmetic;
        it is refusing to abandon the reconciliation over a blank box.
        """
        from app.rules.reconciliation import net_vat_bridge

        from .spec_fixtures import case, row, vat_return

        ctx = case(
            sales=[row()],
            purchases=[row(vat_charged=Decimal("30.00"), amount_excl_vat=Decimal("200.00"))],
            returned=vat_return(vats={"standard_rated_purchases": Decimal("30.00")}),
        )
        bridge = net_vat_bridge(ctx)
        assert bridge is not None
        assert bridge.declared == Decimal("120.00")


class TestThePairIsNamedRatherThanGuessed:
    """Which two comparisons a side is diagnosed from, when it carries more.

    The purchases side held exactly one base-measure comparison for as long as
    there was one register behind box 12. A population the taxpayer can file as
    a document of its own makes two, and the diagnosis stopped being about the
    register: on a return leaving box 12 blank, the first base comparison
    carrying a figure was the exempt listing, and the panel offered a declared
    rate for a population the return says bears no tax - under a sentence
    saying no diagnosis was possible, because the two selectors were not even
    reading the same row.
    """

    @staticmethod
    def _purchases(register: str | None, listing: str | None, tax: str | None):
        """The purchases side with a second base-measure comparison on it."""
        return [
            entry(ReconciliationKind.PURCHASE, "base", register),
            entry(ReconciliationKind.INPUT_VAT, "tax", tax),
            entry(ReconciliationKind.EXEMPT_PURCHASES_VS_RETURN, "base", listing),
        ]

    def test_the_register_is_the_base_even_when_it_is_the_one_without_a_figure(self):
        """The defect, stated as the rule that prevents it. The listing is a
        comparison on this side and it is not the consideration the input tax
        was charged on, so no rate is read against it."""
        from app.investigation.service import _verdict

        verdict = _verdict(
            ReconciliationSide.PURCHASES, self._purchases(register=None, listing="0.00", tax="15000.00")
        )

        assert verdict.question == ""
        assert verdict.declared_rate is None
        assert verdict.reconstructed_rate is None

    def test_the_verdict_and_the_sentence_read_the_same_two_rows(self):
        """Two selectors are two chances to pick different ones, and they did:
        one skipped a comparison with nothing on one side and the other took
        it, so the verdict diagnosed a side the sentence said it could not."""
        from app.investigation.service import _verdict

        entries = self._purchases(register=None, listing="0.00", tax="15000.00")
        reading = _reading(ReconciliationSide.PURCHASES, entries)
        verdict = _verdict(ReconciliationSide.PURCHASES, entries)

        assert "neither explains the other" in reading
        assert verdict.question == ""

    def test_a_second_base_comparison_does_not_move_the_diagnosis(self):
        """The register and the input tax still answer the four questions
        between them, whatever else the side carries."""
        from app.investigation.service import _verdict

        verdict = _verdict(
            ReconciliationSide.PURCHASES,
            self._purchases(register="50000.00", listing="900000.00", tax="0.00"),
        )

        assert verdict.question == "CLASSIFICATION"

    def test_every_paired_side_names_its_two_levels(self):
        """A side read as a pair without naming which two comparisons the pair
        is would be back to taking whichever the catalogue declared first."""
        from app.investigation.service import _DIAGNOSED_FROM, _MEASURES, _PAIRED_SIDES

        assert set(_PAIRED_SIDES) == set(_DIAGNOSED_FROM)
        for side, (base, tax) in _DIAGNOSED_FROM.items():
            assert _MEASURES[base] == "base", side
            assert _MEASURES[tax] == "tax", side
