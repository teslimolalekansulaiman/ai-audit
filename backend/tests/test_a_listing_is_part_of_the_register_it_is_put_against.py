"""A listing the taxpayer files is a part of the register, not its equal.

The export listing was put against the sales register by subtracting one
total from the other, and the import listing against the purchase register the
same way. A listing is a subset: the exports among the sales, the imports among
the purchases. Subtracting the totals reported every domestic sale the
taxpayer made as a difference between two of their own files - on the case
that exposed it the whole sales register less the exports arrived as
unexplained, with "reconcile line by line" as the next step for a comparison
that had never looked at a line.

So the comparison is drawn on the invoice number both files state. What the
listing says those invoices come to is put against what the register says
under the same numbers, and a residual is a listed invoice the register does
not carry, or carries at a different value, and nothing else. The partition
names which, and the request a comparison drafts names the invoices.
"""

from decimal import Decimal

import pytest

from app.investigation.enums import DatasetKind, ReconciliationKind
from app.rules.recon_bridges import (
    NAMED_INVOICES,
    exempt_purchases_vs_return,
    reverse_charge_listing_vs_return,
)
from app.rules.recon_runner import builder_for

from .spec_fixtures import context, register, row, vat_return

PAIRS = [
    pytest.param(
        DatasetKind.TAXPAYER_EXPORTS,
        DatasetKind.SALES_REGISTER,
        ReconciliationKind.TAXPAYER_EXPORTS_VS_SALES,
        id="exports-in-sales",
    ),
    pytest.param(
        DatasetKind.TAXPAYER_IMPORTS,
        DatasetKind.PURCHASE_REGISTER,
        ReconciliationKind.TAXPAYER_IMPORTS_VS_PURCHASES,
        id="imports-in-purchases",
    ),
]


def _line(number, amount):
    value = Decimal(amount)
    return row(number, amount_excl_vat=value, vat_charged=Decimal("0.00"), total_incl_vat=value)


def _bridge(listing_kind, register_kind, kind, listing, lines):
    ctx = context(
        **{listing_kind: register(listing, listing_kind), register_kind: register(lines, register_kind)}
    )
    return builder_for(kind)(ctx)


@pytest.mark.parametrize("listing_kind,register_kind,kind", PAIRS)
class TestContainment:
    def test_the_rest_of_the_register_is_not_a_difference(self, listing_kind, register_kind, kind):
        """Two listed invoices in a register of three. The third is a domestic
        supply and not a disagreement between the files."""
        listing = [_line("E-1", "100.00"), _line("E-2", "200.00")]
        lines = [_line("E-1", "100.00"), _line("E-2", "200.00"), _line("D-1", "5000.00")]
        bridge = _bridge(listing_kind, register_kind, kind, listing, lines)
        assert bridge.declared == Decimal("300.00")
        assert bridge.reconstructed == Decimal("300.00")
        assert bridge.unexplained == Decimal("0.00")

    def test_a_listed_invoice_the_register_lacks_is_the_difference(self, listing_kind, register_kind, kind):
        listing = [_line("E-1", "100.00"), _line("E-2", "200.00")]
        lines = [_line("E-1", "100.00"), _line("D-1", "5000.00")]
        bridge = _bridge(listing_kind, register_kind, kind, listing, lines)
        assert bridge.unexplained == Decimal("200.00")
        assert [group.key for group in bridge.partition.only_left] == ["E-2"]
        assert bridge.partition.total == bridge.raw_difference

    def test_a_listed_invoice_at_another_value_is_located(self, listing_kind, register_kind, kind):
        listing = [_line("E-1", "100.00"), _line("E-2", "200.00")]
        lines = [_line("E-1", "100.00"), _line("E-2", "150.00")]
        bridge = _bridge(listing_kind, register_kind, kind, listing, lines)
        assert bridge.unexplained == Decimal("50.00")
        assert [group.key for group in bridge.partition.disagreeing] == ["E-2"]
        assert bridge.partition.key_label == "invoice number"

    def test_several_register_lines_under_one_number_are_all_counted(self, listing_kind, register_kind, kind):
        listing = [_line("E-1", "100.00")]
        lines = [_line("E-1", "60.00"), _line("E-1", "40.00"), _line("D-1", "5000.00")]
        bridge = _bridge(listing_kind, register_kind, kind, listing, lines)
        assert bridge.unexplained == Decimal("0.00")

    def test_numbers_are_compared_as_written_apart_from_case_and_space(
        self, listing_kind, register_kind, kind
    ):
        listing = [_line("  e-1 ", "100.00")]
        lines = [_line("E-1", "100.00")]
        bridge = _bridge(listing_kind, register_kind, kind, listing, lines)
        assert bridge.unexplained == Decimal("0.00")

    def test_a_listing_stating_no_numbers_cannot_be_placed(self, listing_kind, register_kind, kind):
        """Not a difference the size of the listing: a side that is not stated."""
        listing = [_line(None, "100.00"), _line("", "200.00")]
        lines = [_line("E-1", "100.00")]
        bridge = _bridge(listing_kind, register_kind, kind, listing, lines)
        assert bridge.reconstructed is None
        assert bridge.partition is None
        assert "states no invoice numbers" in bridge.reconstructed_source

    def test_the_sources_say_what_was_summed(self, listing_kind, register_kind, kind):
        listing = [_line("E-1", "100.00"), _line("E-2", "200.00")]
        lines = [_line("E-1", "100.00"), _line("D-1", "5000.00")]
        bridge = _bridge(listing_kind, register_kind, kind, listing, lines)
        assert "2 line(s)" in bridge.declared_source
        assert "the 1 line(s) carrying an invoice number the listing states" in bridge.reconstructed_source

    def test_the_request_names_the_listed_invoices_largest_first(self, listing_kind, register_kind, kind):
        listing = [_line("E-1", "100.00"), _line("E-2", "200.00"), _line("E-3", "150.00")]
        bridge = _bridge(listing_kind, register_kind, kind, listing, [_line("D-1", "10.00")])
        assert bridge.references == ("E-2", "E-3", "E-1")

    def test_a_long_listing_names_a_sample(self, listing_kind, register_kind, kind):
        listing = [_line(f"E-{n:03d}", str(1000 - n)) for n in range(NAMED_INVOICES + 5)]
        bridge = _bridge(listing_kind, register_kind, kind, listing, [_line("D-1", "10.00")])
        assert len(bridge.references) == NAMED_INVOICES
        assert bridge.references[0] == "E-000"


class TestTheBoxListingsNameTheirInvoicesToo:
    """A request about a listing against its box names the lines as well."""

    def test_exempt(self):
        listing = [_line("X-1", "100.00"), _line("X-2", "300.00")]
        ctx = context(
            **{
                DatasetKind.EXEMPT_PURCHASES: register(listing, DatasetKind.EXEMPT_PURCHASES),
                DatasetKind.VAT_RETURN: vat_return(amounts={"exempt_purchases": Decimal("400.00")}),
            }
        )
        assert exempt_purchases_vs_return(ctx).references == ("X-2", "X-1")

    def test_reverse_charge(self):
        listing = [_line("R-1", "100.00"), _line("R-2", "300.00")]
        ctx = context(
            **{
                DatasetKind.REVERSE_CHARGE_PURCHASES: register(listing, DatasetKind.REVERSE_CHARGE_PURCHASES),
                DatasetKind.VAT_RETURN: vat_return(amounts={"imports_reverse_charge": Decimal("400.00")}),
            }
        )
        assert reverse_charge_listing_vs_return(ctx).references == ("R-2", "R-1")
