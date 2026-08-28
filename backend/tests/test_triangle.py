"""Three sources for one side, and the conclusion two sources cannot reach.

A two-way reconciliation says the numbers differ. With two figures and one
difference there is nothing to break the tie, so it cannot say which is wrong.
Three independent sources can: when two agree and one does not, the odd one out
is where the error is.

The three edges mean different things, which is why all three are drawn rather
than one being derived from the other two:

    register vs return      how the return was prepared
    register vs e-invoices  completeness - cleared but not booked, or the reverse
    e-invoices vs return    declared against the authority's own record

The e-invoice source has no defined extract format yet, so every test that needs
it constructs one. That is the point of the framework being built ahead of the
mapping: the shape above is settled and only the parser is outstanding.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

import pytest

from app.investigation.enums import DatasetKind, ReconciliationSide
from app.rules.triangle import EDGES, SourceKey, triangle

from .spec_fixtures import context, register, row, vat_return


@dataclass
class Extract:
    """Stands in for a cleared-invoice extract, whatever shape it finally takes."""

    total_amount: Decimal
    total_vat: Decimal
    rows: list = None

    def __post_init__(self):
        if self.rows is None:
            self.rows = []


def sales_case(*, register_vat="150.00", return_vat="150.00", invoice_vat=None, invoices=True):
    """A sales side whose three sources say whatever the test needs them to say."""
    datasets = {
        DatasetKind.SALES_REGISTER: register(
            [row(vat_charged=Decimal(register_vat), amount_excl_vat=Decimal("1000.00"))]
        ),
        DatasetKind.VAT_RETURN: vat_return(
            amounts={"total_sales": Decimal("1000.00")},
            vats={"standard_rated_sales": Decimal(return_vat)},
        ),
    }
    if invoices:
        datasets[DatasetKind.SALES_INVOICE] = Extract(
            total_amount=Decimal("1000.00"),
            total_vat=Decimal(invoice_vat if invoice_vat is not None else register_vat),
        )
    return context(**datasets)


def drawn(found):
    return [leg for leg in found.legs if leg.drawn]


class TestTheShapeOfIt:
    def test_a_side_has_three_sources(self):
        found = triangle(sales_case(), ReconciliationSide.SALES)
        assert {source.key for source in found.sources} == set(SourceKey)

    def test_and_three_edges_between_them(self):
        found = triangle(sales_case(), ReconciliationSide.SALES)
        assert [(leg.left, leg.right) for leg in found.legs] == list(EDGES)

    def test_each_edge_says_what_a_difference_on_it_would_mean(self):
        """The reason for drawing three rather than one. Each is a different question."""
        found = triangle(sales_case(), ReconciliationSide.SALES)
        meanings = {leg.meaning for leg in found.legs}
        assert len(meanings) == 3, "three edges that mean the same thing are one edge"

    def test_the_overview_has_no_triangle(self):
        """It is a net position, not a population three sources can speak to."""
        assert triangle(sales_case(), ReconciliationSide.OVERVIEW) is None

    @pytest.mark.parametrize(
        "side", [ReconciliationSide.SALES, ReconciliationSide.PURCHASES]
    )
    def test_both_sides_are_built_the_same_way(self, side):
        found = triangle(context(), side)
        assert found is not None
        assert len(found.legs) == 3


class TestWhatThreeSourcesBuy:
    """The conclusion a pair of two-way comparisons cannot reach."""

    def test_all_three_agreeing_is_the_strongest_clean_result(self):
        found = triangle(sales_case(), ReconciliationSide.SALES)
        assert found.odd_one_out() is None
        assert "All three sources agree" in found.reading()

    def test_a_return_that_disagrees_with_both_others_is_named(self):
        """Books and cleared invoices agree; the declaration does not."""
        found = triangle(
            sales_case(register_vat="150.00", return_vat="900.00", invoice_vat="150.00"),
            ReconciliationSide.SALES,
        )
        assert found.odd_one_out() is SourceKey.RETURN

    def test_a_register_that_disagrees_with_both_others_is_named(self):
        """The declaration matches what was cleared; the books do not."""
        found = triangle(
            sales_case(register_vat="900.00", return_vat="150.00", invoice_vat="150.00"),
            ReconciliationSide.SALES,
        )
        assert found.odd_one_out() is SourceKey.REGISTER

    def test_the_e_invoices_can_be_the_odd_one_out_too(self):
        found = triangle(
            sales_case(register_vat="150.00", return_vat="150.00", invoice_vat="900.00"),
            ReconciliationSide.SALES,
        )
        assert found.odd_one_out() is SourceKey.E_INVOICE

    def test_the_reading_says_why_that_matters(self):
        found = triangle(
            sales_case(register_vat="150.00", return_vat="900.00", invoice_vat="150.00"),
            ReconciliationSide.SALES,
        )
        assert "disagrees with both of the others" in found.reading()

    def test_three_sources_all_differing_names_nobody(self):
        """A real state, and one that means more than one of them is wrong."""
        found = triangle(
            sales_case(register_vat="100.00", return_vat="200.00", invoice_vat="300.00"),
            ReconciliationSide.SALES,
        )
        assert found.odd_one_out() is None
        assert "no single one of them can be treated as the reference" in found.reading()


class TestWhenTheThirdSourceIsNotThere:
    """The state every real case is in until the extract format arrives."""

    def test_the_source_reports_itself_absent_rather_than_guessed(self):
        found = triangle(sales_case(invoices=False), ReconciliationSide.SALES)
        missing = next(s for s in found.sources if s.key is SourceKey.E_INVOICE)
        assert not missing.available
        assert "No cleared sales e-invoice extract is attached" in missing.absent

    def test_the_two_legs_that_need_it_are_not_drawn(self):
        found = triangle(sales_case(invoices=False), ReconciliationSide.SALES)
        assert len(drawn(found)) == 1

    def test_a_leg_that_was_not_drawn_says_which_source_was_missing(self):
        """Never omitted. A missing comparison an auditor cannot see is a false clean."""
        found = triangle(sales_case(invoices=False), ReconciliationSide.SALES)
        for leg in found.legs:
            if not leg.drawn:
                assert "e-invoice extract" in leg.blocked

    def test_the_one_leg_that_can_be_drawn_still_is(self):
        found = triangle(
            sales_case(register_vat="150.00", return_vat="900.00", invoices=False),
            ReconciliationSide.SALES,
        )
        leg = drawn(found)[0]
        assert (leg.left, leg.right) == (SourceKey.REGISTER, SourceKey.RETURN)
        assert leg.vat_difference == Decimal("-750.00")

    def test_no_odd_one_out_is_claimed_from_an_open_triangle(self):
        """Two sources cannot break a tie, and the reading says so rather than guessing."""
        found = triangle(
            sales_case(register_vat="150.00", return_vat="900.00", invoices=False),
            ReconciliationSide.SALES,
        )
        assert found.odd_one_out() is None
        assert "cannot say which of the two figures is the wrong one" in found.reading()

    def test_a_case_with_nothing_attached_reports_three_absent_sources(self):
        found = triangle(context(), ReconciliationSide.SALES)
        assert all(not source.available for source in found.sources)
        assert drawn(found) == []


class TestTolerance:
    def test_a_riyal_between_two_sources_is_rounding_not_a_discrepancy(self):
        found = triangle(
            sales_case(register_vat="150.00", return_vat="150.40", invoice_vat="150.00"),
            ReconciliationSide.SALES,
        )
        assert found.odd_one_out() is None
        assert "All three sources agree" in found.reading()


class TestNeutrality:
    def test_the_framework_names_no_column_and_no_file(self):
        """It compares totals three sources assert. What produced them is theirs."""
        import inspect

        from app.rules import triangle as module

        source = inspect.getsource(module)
        for banned in ("invoice_number", "supplier", "customer_name", ".xlsx"):
            assert banned not in source

    def test_the_e_invoice_reader_is_the_only_place_the_format_lands(self):
        """So that supplying the extract is one change, not a change everywhere."""
        import inspect

        from app.rules import triangle as module

        source = inspect.getsource(module._from_invoices)
        assert "total_amount" in source and "total_vat" in source
