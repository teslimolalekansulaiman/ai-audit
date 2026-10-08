"""A total the workbook dropped is summed from the boxes beneath it.

The two register comparisons read the return's total box and nothing else. A
workbook that dropped the total row and carried every box beneath it was
compared against nothing: the comparison reported a side the return never
stated, on a return that had stated every part of it. The total is the form's
own arithmetic over those boxes, so summing them invents nothing.

Only where every one of them states a figure. A sum over whichever boxes the
workbook happened to carry reads the rest as nil, which is the reading working
rule 2 forbids: a return showing standard-rated sales and nothing else would be
compared as though it had declared no exports, and the register would carry
the difference.
"""

from decimal import Decimal

from app.domain.vat_return import TOTAL_COMPONENTS
from app.rules.reconciliation import purchase_bridge, sales_bridge

from .spec_fixtures import case, row, vat_return

D = Decimal


def _every_box(key: str, **figures: str) -> dict[str, Decimal]:
    """Every box beneath a total, nil unless the test names a figure for it."""
    return {box: D(figures.get(box, "0.00")) for box in TOTAL_COMPONENTS[key]}


class TestPurchases:
    def test_a_dropped_total_is_summed_from_its_boxes(self):
        boxes = _every_box(
            "total_purchases", standard_rated_purchases="600.00", imports_vat_at_customs="400.00"
        )
        bridge = purchase_bridge(case(purchases=[row("PI-1")], returned=vat_return(amounts=boxes)))
        assert bridge.declared == D("1000.00")
        assert "summed from the 5 boxes that make it up" in bridge.declared_source
        assert bridge.unexplained == D("0.00")

    def test_a_stated_total_is_read_as_stated(self):
        """Even where it disagrees with its parts. Which of the two the return
        got wrong is a finding, and summing would hide it."""
        boxes = _every_box("total_purchases", standard_rated_purchases="600.00")
        returned = vat_return(amounts={**boxes, "total_purchases": D("1200.00")})
        bridge = purchase_bridge(case(purchases=[row("PI-1")], returned=returned))
        assert bridge.declared == D("1200.00")
        assert bridge.declared_source == "VAT return, total purchases"

    def test_nothing_stated_is_still_nothing(self):
        bridge = purchase_bridge(case(purchases=[row("PI-1")], returned=vat_return()))
        assert bridge.declared is None
        assert bridge.declared_source == "VAT return, total purchases"

    def test_a_box_the_workbook_does_not_carry_is_not_read_as_nil(self):
        boxes = _every_box("total_purchases", standard_rated_purchases="600.00")
        del boxes["exempt_purchases"]
        bridge = purchase_bridge(case(purchases=[row("PI-1")], returned=vat_return(amounts=boxes)))
        assert bridge.declared is None
        assert "1 of the 5 boxes that make it up state none" in bridge.declared_source

    def test_nor_is_one_it_carries_blank(self):
        boxes = {
            **_every_box("total_purchases", standard_rated_purchases="600.00"),
            "zero_rated_purchases": None,
        }
        bridge = purchase_bridge(case(purchases=[row("PI-1")], returned=vat_return(amounts=boxes)))
        assert bridge.declared is None


class TestSalesGetTheSameTreatment:
    def test_a_dropped_total_is_summed_from_its_boxes(self):
        boxes = _every_box("total_sales", standard_rated_sales="1000.00", exports="250.00")
        bridge = sales_bridge(case(sales=[row("SI-1")], returned=vat_return(amounts=boxes)))
        assert bridge.declared == D("1250.00")
        assert "summed from the 5 boxes" in bridge.declared_source

    def test_standard_rated_sales_alone_are_not_a_total(self):
        """The shape that exposed the partial sum: one box stated and four not."""
        bridge = sales_bridge(case(sales=[row("SI-1")], returned=vat_return()))
        assert bridge.declared is None
        assert "4 of the 5 boxes" in bridge.declared_source

    def test_a_stated_total_wins(self):
        boxes = _every_box("total_sales", standard_rated_sales="1000.00", exports="250.00")
        returned = vat_return(amounts={**boxes, "total_sales": D("1000.00")})
        bridge = sales_bridge(case(sales=[row("SI-1")], returned=returned))
        assert bridge.declared == D("1000.00")
        assert bridge.declared_source == "VAT return, total sales"
