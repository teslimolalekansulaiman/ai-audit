"""A rate the file stated, and the one the riyal is fixed at.

A project company's register carried each line three times over: in dollars,
at a rate, in riyals. All of it but the riyals was read past. Three invoices
from one contractor were converted at 3.7514, 3.75211 and 3.75174 - a bank's
rates of the day - where the riyal is fixed to the dollar at 3.75, and the
input tax claimed in riyals was 3,937.50 more than the fixed rate gives.

The columns are now read where the file carries them, and two checks use them:
whether each line's riyal figure is its own foreign figure at its own rate, and
whether a line in a currency the riyal is fixed to was converted at the fixed
rate. Every other currency's rate moves and needs a published series the engine
does not hold, so those lines are counted, named and not compared with a guess.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from io import BytesIO

import pytest
from openpyxl import Workbook

from app.domain.documents import DocumentKind
from app.domain.exchange import official_rate
from app.ingest.registers import parse_register
from app.investigation.enums import RuleStatus
from app.rules.registry import all_rules, execute

from .spec_fixtures import case, row

D = Decimal


def _line(number, rate, net_ccy, vat_ccy, net_sar, vat_sar, currency="USD", n=2):
    return row(
        number,
        row_number=n,
        invoice_currency=currency,
        exchange_rate=D(rate),
        foreign_net_amount=D(net_ccy),
        foreign_vat=D(vat_ccy),
        amount_excl_vat=D(net_sar),
        vat_charged=D(vat_sar),
        total_incl_vat=D(net_sar) + D(vat_sar),
    )


#: The contractor's three, as the register stated them.
OFF_THE_PEG = [
    _line("630603444", "3.7514", "5000000", "750000", "18757000", "2813550", n=2),
    _line("630650464", "3.75211", "5000000", "750000", "18760550", "2814082.50", n=3),
    _line("630603579", "3.75174", "5000000", "750000", "18758700", "2813805", n=4),
]
ON_THE_PEG = _line("2049", "3.75", "3875000", "581250", "14531250", "2179687.50", n=5)


def _outcome(ctx, code):
    [found] = [e.outcome for e in execute(ctx, rules=[r for r in all_rules() if r.spec.code == code])]
    return found


class TestTheRateIsTheOfficialOne:
    def test_the_three_moved_the_tax_by_what_the_case_found(self):
        outcome = _outcome(case(purchases=[*OFF_THE_PEG, ON_THE_PEG]), "PR-FX-002")
        assert outcome.status is RuleStatus.EXCEPTION
        assert outcome.vat_impact == D("3937.50")
        assert [e.reference for e in outcome.exceptions] == ["630603444", "630650464", "630603579"]

    def test_a_line_at_the_peg_passes(self):
        outcome = _outcome(case(purchases=[ON_THE_PEG]), "PR-FX-002")
        assert outcome.status is RuleStatus.PASSED

    def test_a_peg_written_to_more_places_is_the_peg(self):
        written = _line("2050", "3.750000", "1000", "150", "3750", "562.50")
        assert _outcome(case(purchases=[written]), "PR-FX-002").status is RuleStatus.PASSED

    def test_a_currency_with_no_official_rate_is_named_and_not_compared(self):
        euro = _line("E-1", "4.10", "1000", "150", "4100", "615", currency="EUR")
        outcome = _outcome(case(purchases=[euro]), "PR-FX-002")
        assert outcome.status is RuleStatus.NOT_RUN
        assert "EUR" in outcome.skipped_reason

    def test_only_the_dollar_has_one(self):
        assert official_rate("usd") == D("3.75")
        assert official_rate("EUR") is None
        assert official_rate(None) is None

    def test_on_sales_a_lower_rate_is_tax_not_declared(self):
        low = _line("S-1", "3.70", "1000", "150", "3700", "555")
        outcome = _outcome(case(sales=[low]), "SR-FX-002")
        assert outcome.status is RuleStatus.EXCEPTION
        assert outcome.vat_impact == D("7.50")  # 562.50 at the peg, 555.00 declared


class TestTheConversionHolds:
    def test_the_case_s_lines_are_their_own_figures_at_their_own_rates(self):
        outcome = _outcome(case(purchases=[*OFF_THE_PEG, ON_THE_PEG]), "PR-FX-001")
        assert outcome.status is RuleStatus.PASSED

    def test_a_riyal_figure_its_own_rate_does_not_give_is_a_difference_not_tax(self):
        typed = _line("X-1", "3.75", "1000", "150", "4000", "562.50")
        outcome = _outcome(case(purchases=[typed]), "PR-FX-001")
        assert outcome.status is RuleStatus.EXCEPTION
        assert outcome.vat_impact is None
        assert outcome.exceptions[0].computed["net_difference"] == "250.00"

    def test_a_register_with_no_foreign_figures_tests_nothing_and_says_so(self):
        outcome = _outcome(case(purchases=[row()]), "PR-FX-001")
        assert outcome.status is RuleStatus.NOT_RUN


HEADERS = [
    "TAX Rate Code",
    "Supplier Name",
    "Description of the service",
    "Invoice No.",
    "Invoice Date",
    "Invoice CCY",
    "Exchange rate",
    "Line Amount (CCY)",
    "VAT (CCY)",
    "Invoice Amount (CCY)",
    "Line Amount (SAR)",
    "VAT (SAR)",
    "Invoice Amount (SAR)",
]


class TestTheColumnsAreRead:
    def _parsed(self):
        book = Workbook()
        sheet = book.active
        sheet.title = "Purchases"
        sheet.append(HEADERS)
        sheet.append(
            [
                "15% VAT inputs",
                "AA14",
                "M2",
                "630603444",
                date(2025, 3, 25),
                "USD",
                3.7514,
                5000000,
                750000,
                5750000,
                18757000,
                2813550,
                21570550,
            ]
        )
        buffer = BytesIO()
        book.save(buffer)
        return parse_register(buffer.getvalue(), DocumentKind.PURCHASE_REGISTER, "Purchases")

    def test_the_foreign_side_is_bound_by_headings_that_say_so(self):
        bound = {b.field: b.header for b in self._parsed().mapping.bindings if b.bound}
        assert bound["invoice_currency"] == "Invoice CCY"
        assert bound["exchange_rate"] == "Exchange rate"
        assert bound["foreign_net_amount"] == "Line Amount (CCY)"
        assert bound["foreign_vat"] == "VAT (CCY)"
        assert bound["net_consideration"] == "Line Amount (SAR)", "the riyal column is still the riyal figure"

    def test_the_rate_is_kept_as_stated_not_read_as_a_percentage(self):
        [line] = self._parsed().rows
        assert line.exchange_rate == D("3.7514")
        assert (line.invoice_currency, line.foreign_net_amount, line.foreign_vat) == (
            "USD",
            D("5000000.00"),
            D("750000.00"),
        )

    @pytest.mark.parametrize(
        "headings",
        [
            ["Line Amount (USD)", "VAT", "Total"],
            ["Line Amount", "VAT", "Total"],
            ["Line Amount (SAR)", "VAT (SAR)", "Invoice Amount (SAR)"],
            ["Total", "VAT", "Amount Due"],
            ["Net", "Tax Rate", "VAT", "Total"],
        ],
    )
    def test_a_heading_that_does_not_say_it_is_foreign_is_neither_read_nor_asked_about(self, headings):
        """Not bound, and not put to the auditor either. "Amount Due" reads as
        "amount ccy" by similarity and "Tax Rate" as "fx rate", and each was a
        question on every register carrying one - about a column it never had."""
        from app.ingest.mapper import map_headers

        mapping = map_headers([*headings, "Invoice No.", "Date"], DocumentKind.PURCHASE_REGISTER)
        for field in ("invoice_currency", "exchange_rate", "foreign_net_amount", "foreign_vat"):
            binding = mapping.by_field()[field]
            assert not binding.bound, f"{field} read {binding.header!r}"
            assert not binding.candidates, f"{field} was offered {binding.candidates}"
