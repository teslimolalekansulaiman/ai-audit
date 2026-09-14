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

The e-invoice source is read from the extract's own lines, under the canonical
names the ingestion layer maps headers onto. The stand-in below builds rows in
that shape rather than asserting totals directly, so these tests exercise the
same path a real extract takes - including the part that matters most, which is
that a column the extract does not carry produces nothing rather than a zero.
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
    """A cleared-invoice extract, in the shape the ingestion layer produces.

    Rows carrying the canonical field names, because that is what the source
    reads. `total_vat=None` builds rows with no VAT column at all, which is the
    case the totals must report as unknown rather than as zero.
    """

    total_amount: Decimal
    total_vat: Decimal | None = None
    rows: list = None

    def __post_init__(self):
        if self.rows is not None:
            return
        line = {"invoice_number": "SI-0001", "amount_excl_vat": str(self.total_amount)}
        if self.total_vat is not None:
            line["vat_amount"] = str(self.total_vat)
        self.rows = [line]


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
        """Its own three. The vocabulary of sources grew when the catalogue put
        customs, the books and the bank on the case, and this loop is still the
        register against the return against the cleared invoices."""
        found = triangle(sales_case(), ReconciliationSide.SALES)
        assert {source.key for source in found.sources} == {
            SourceKey.REGISTER,
            SourceKey.RETURN,
            SourceKey.E_INVOICE,
        }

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

    @pytest.mark.parametrize("side", [ReconciliationSide.SALES, ReconciliationSide.PURCHASES])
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
    def test_no_header_wording_and_no_file_name_appears(self):
        """The canonical names are this engine's; the headers are the file's.

        Reading `invoice_number` is reading the schema every rule reads, and
        the ingestion layer is what maps a taxpayer's actual column titles onto
        it. A header alias appearing here would mean the triangle had opinions
        about how one accounting package writes its exports.
        """
        import inspect

        from app.rules import triangle as module

        source = inspect.getsource(module)
        for banned in ("invoice no", "customer name", "supplier name", ".xlsx", ".csv"):
            assert banned not in source.lower()

    def test_the_extract_lands_in_one_place(self):
        """So that a change of shape is one change, not a change everywhere.

        Pinned on how the extract is read - a mapping of loose keys - rather
        than on the names themselves. The register is read too, and through the
        same canonical row model every other rule uses; it is the extract whose
        shape is newest and most likely to move.
        """
        import inspect

        from app.rules import triangle as module

        elsewhere = inspect.getsource(module).replace(inspect.getsource(module.invoice_lines), "")
        assert "data.get(" not in elsewhere, "the extract is unpacked outside invoice_lines"

    def test_the_reader_takes_what_it_is_given_rather_than_naming_a_side(self):
        """One reader for sales and purchases. Two would drift."""
        import inspect

        source = inspect.getsource(__import__("app.rules.triangle", fromlist=["x"]).invoice_lines)
        assert "SALES" not in source and "PURCHASE" not in source


class TestTheExtractIsReadRatherThanAsserted:
    """The source used to ask the dataset for totals it does not carry."""

    def test_totals_are_summed_from_the_lines(self):
        found = triangle(
            context(
                **{
                    DatasetKind.SALES_REGISTER: register(
                        [row(vat_charged=Decimal("150.00"), amount_excl_vat=Decimal("1000.00"))]
                    ),
                    DatasetKind.SALES_INVOICE: Extract(
                        total_amount=Decimal("0"),
                        rows=[
                            {"invoice_number": "A", "amount_excl_vat": "600.00", "vat_amount": "90.00"},
                            {"invoice_number": "B", "amount_excl_vat": "400.00", "vat_amount": "60.00"},
                        ],
                    ),
                }
            ),
            ReconciliationSide.SALES,
        )
        invoices = next(s for s in found.sources if s.key is SourceKey.E_INVOICE)
        assert invoices.available
        assert invoices.net == Decimal("1000.00")
        assert invoices.vat == Decimal("150.00")
        assert invoices.lines == 2

    def test_a_column_the_extract_lacks_is_unknown_rather_than_zero(self):
        """A zero here would report the taxpayer's whole output tax as missing."""
        found = triangle(
            context(
                **{
                    DatasetKind.SALES_REGISTER: register([row(vat_charged=Decimal("150.00"))]),
                    DatasetKind.SALES_INVOICE: Extract(
                        total_amount=Decimal("0"),
                        rows=[{"invoice_number": "A", "amount_excl_vat": "1000.00"}],
                    ),
                }
            ),
            ReconciliationSide.SALES,
        )
        invoices = next(s for s in found.sources if s.key is SourceKey.E_INVOICE)
        assert invoices.net == Decimal("1000.00")
        assert invoices.vat is None

    def test_an_extract_with_no_readable_line_reports_itself_absent(self):
        found = triangle(
            context(
                **{
                    DatasetKind.SALES_REGISTER: register([row()]),
                    DatasetKind.SALES_INVOICE: Extract(total_amount=Decimal("0"), rows=[]),
                }
            ),
            ReconciliationSide.SALES,
        )
        invoices = next(s for s in found.sources if s.key is SourceKey.E_INVOICE)
        assert not invoices.available
        assert "no readable lines" in invoices.absent


class TestTheRegisterAgainstTheInvoicesLineByLine:
    """§11: the one edge where totals are not the question."""

    def _case(self, invoice_rows):
        return triangle(
            context(
                **{
                    DatasetKind.SALES_REGISTER: register(
                        [
                            row(invoice_number="SI-1", amount_excl_vat=Decimal("100.00")),
                            row(invoice_number="SI-2", amount_excl_vat=Decimal("200.00")),
                        ]
                    ),
                    DatasetKind.SALES_INVOICE: Extract(total_amount=Decimal("0"), rows=invoice_rows),
                }
            ),
            ReconciliationSide.SALES,
        )

    def test_the_leg_carries_a_transaction_comparison(self):
        found = self._case([{"invoice_number": "SI-1", "amount_excl_vat": "100.00"}])
        assert found.lines is not None

    def test_a_booked_line_absent_from_the_invoices_is_named(self):
        found = self._case([{"invoice_number": "SI-1", "amount_excl_vat": "100.00"}])
        assert [p.reference for p in found.lines.only_left] == ["SI-2"]

    def test_a_cleared_line_never_booked_is_named_the_other_way(self):
        found = self._case(
            [
                {"invoice_number": "SI-1", "amount_excl_vat": "100.00"},
                {"invoice_number": "SI-2", "amount_excl_vat": "200.00"},
                {"invoice_number": "SI-9", "amount_excl_vat": "900.00"},
            ]
        )
        assert [p.reference for p in found.lines.only_right] == ["SI-9"]

    def test_two_populations_agreeing_in_total_can_still_differ_by_line(self):
        """The whole reason a line-level comparison exists beside the bridges."""
        found = self._case(
            [
                {"invoice_number": "SI-1", "amount_excl_vat": "150.00"},
                {"invoice_number": "SI-2", "amount_excl_vat": "150.00"},
            ]
        )
        assert sum(len(p.differences) for p in found.lines.matched) == 2

    def test_no_comparison_is_drawn_against_an_absent_extract(self):
        """It would report every booked line as missing from a file nobody sent."""
        found = triangle(
            context(**{DatasetKind.SALES_REGISTER: register([row()])}),
            ReconciliationSide.SALES,
        )
        assert found.lines is None
