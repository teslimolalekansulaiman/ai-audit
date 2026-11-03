"""Stock released is drawn on the smaller of the two measures a chart gives it.

A manufacturer's finished goods account was credited 4,199,628.18 over a quarter
whose cost of sales was 1,578,885.57. Drawn on the credits, the comparison of
stock released with supplies declared reported 2,186,006.77 of stock that went
out with nothing declared behind it. But a finished goods account also carries
stock moving within itself and between the stock accounts, and a trial balance
states only the period's totals: nothing on it separates that from goods
leaving. The cost of sales carries only what the books charge as sold.

Each measure can overstate the release in its own way and neither can
understate it, so the comparison is drawn on the smaller - and the other is
named beside it, where the gap between them can be read without being called a
finding.
"""

from __future__ import annotations

from decimal import Decimal

from app.domain.accounts import AccountRole
from app.rules import recon_bridges

from .spec_fixtures import account, case, vat_return

D = Decimal


def _ctx(*, credited: str, charged: str | None, sales: str = "1700000.00"):
    books = [
        account(
            "1141",
            "Finished goods",
            debit=D("0.00"),
            credit=D(credited),
            role=AccountRole.INVENTORY_FINISHED_GOODS,
        ),
    ]
    if charged is not None:
        books.append(
            account(
                "5000", "Cost of sales", debit=D(charged), credit=D("0.00"), role=AccountRole.COST_OF_SALES
            )
        )
    returned = vat_return(amounts={"total_sales": D(sales)}, vats={})
    return case(books=books, returned=returned)


class TestTheSmallerMeasure:
    def test_stock_moving_within_the_account_is_not_read_as_stock_released(self):
        """The defect: the credits read whole, 2.19 million called released."""
        bridge = recon_bridges.books_inventory_vs_sales(_ctx(credited="4000000.00", charged="1500000.00"))

        assert bridge.declared == D("1500000.00")
        assert "the smaller of two measures" in bridge.declared_source
        assert "credited 4,000,000.00" in bridge.declared_source
        assert "2,500,000.00 more than the books charge to cost of sales" in bridge.declared_source
        assert bridge.unexplained == D("0.00")

    def test_a_cost_of_sales_above_the_credits_leaves_the_credits_as_the_bound(self):
        """Cost of sales can carry what never was stock. The smaller still wins."""
        bridge = recon_bridges.books_inventory_vs_sales(_ctx(credited="1500000.00", charged="2000000.00"))

        assert bridge.declared == D("1500000.00")
        assert "credits for the period" in bridge.declared_source

    def test_a_chart_with_no_cost_of_sales_reads_the_credits(self):
        bridge = recon_bridges.books_inventory_vs_sales(_ctx(credited="1500000.00", charged=None))

        assert bridge.declared == D("1500000.00")

    def test_stock_released_above_both_measures_is_still_a_difference(self):
        """What the comparison is for survives: released above every supply declared."""
        bridge = recon_bridges.books_inventory_vs_sales(
            _ctx(credited="3000000.00", charged="2500000.00", sales="1700000.00")
        )

        assert bridge.declared == D("2500000.00")
        assert bridge.unexplained == D("800000.00")
