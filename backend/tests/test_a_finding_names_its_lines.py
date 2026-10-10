"""A finding names its lines, and says what is wrong on each.

The validation panel of a check said "1 line(s) have no readable invoice date"
and stopped, and a rate check said three lines converted at a rate other than
the official one and gave the tax it moved. Neither said which line, whose
invoice, or - for the rate - what rate was used against what it should have
been, and the platform had every one of those facts in front of it. Three
things kept them off the screen:

- The panel never asked for a check's lines at all.
- An exception could point at a register row and nothing else, so a bank
  line, a customs declaration or a trial balance account was named only in a
  reference, and the figures a rule wrote came back in JSONB's key order -
  the difference before the rates it is the difference of.
- Several checks recorded nothing about a line but its row number: an
  undated invoice did not say what its date cell held, and an empty cell, a
  cell holding "31/02/2025" and a column no line fills are three different
  findings.

Constructed data throughout. Nothing here is any taxpayer's file.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from io import BytesIO

import pytest
from openpyxl import Workbook

from app.domain.documents import DocumentKind
from app.ingest.canonical import cells_by_column
from app.investigation.enums import RuleStatus
from app.rules.cells import EMPTY, NOWHERE, Cells
from app.rules.registry import ExceptionRecord, all_rules, execute

from .conftest import attach
from .spec_fixtures import account, bank, bank_line, case, declaration, ledger, row

D = Decimal


def _outcome(ctx, code):
    [found] = [e.outcome for e in execute(ctx, rules=[r for r in all_rules() if r.spec.code == code])]
    return found


# ------------------------------------------------------------- what a cell held
class TestACellIsQuotedAsTheFileWroteIt:
    def test_the_reader_s_field_names_become_the_columns_a_line_is_read_by(self):
        """A purchase's supplier is a field of its own, stored as the counterparty."""
        cells = cells_by_column(
            DocumentKind.PURCHASE_REGISTER,
            {"vendor_name": "Gulf Steel", "invoice_date": "31/02/2025", "_source_file": "a.xlsx", "x": " "},
        )
        assert cells == {"counterparty_name": "Gulf Steel", "invoice_date": "31/02/2025"}

    def test_an_empty_cell_and_an_absent_column_are_told_apart(self):
        held = row("A", cells={"invoice_date": "2025-01-05"})
        empty = row("B", invoice_date=None)
        assert Cells([held, empty]).of(empty, "invoice_date") == EMPTY
        assert Cells([empty]).of(empty, "invoice_date") == NOWHERE
        unreadable = row("C", invoice_date=None, cells={"invoice_date": "31/02/2025"})
        assert Cells([unreadable]).of(unreadable, "invoice_date") == "31/02/2025"

    def test_a_value_a_rule_did_not_have_is_never_the_word_none(self):
        record = ExceptionRecord("x", {"vat_charged": None, "deposit": "None", "net": "1.00"})
        assert record.computed == {"vat_charged": "not stated", "deposit": "not stated", "net": "1.00"}


class TestAnUndatedInvoiceSaysWhatItsDateCellHeld:
    def test_each_line_carries_its_own_cell(self):
        lines = [
            row("P-1", cells={"invoice_date": "2025-01-15"}),
            row("P-2", row_number=3, invoice_date=None, cells={"invoice_date": "31/02/2025"}),
            row("P-3", row_number=4, invoice_date=None),
        ]
        outcome = _outcome(case(purchases=lines), "PR-CMP-002")
        assert outcome.status is RuleStatus.EXCEPTION
        cells = {e.reference: e.computed["invoice_date_cell"] for e in outcome.exceptions}
        assert cells == {"P-2": "31/02/2025", "P-3": EMPTY}
        assert outcome.summary == (
            "2 line(s) have no readable invoice date. 1 of them holds something that does not read as "
            "a date; the other is empty."
        )

    def test_a_file_with_no_date_column_says_so_on_the_line(self):
        outcome = _outcome(case(purchases=[row("P-9", invoice_date=None)]), "PR-CMP-002")
        assert outcome.exceptions[0].computed["invoice_date_cell"] == NOWHERE
        assert outcome.summary == "1 line(s) have no readable invoice date."

    def test_a_missing_invoice_number_and_tax_id_say_what_the_cell_held(self):
        unnumbered = row(None, row_number=5, cells={"counterparty_name": "Gulf Steel"})
        outcome = _outcome(
            case(purchases=[row("P-1", cells={"invoice_number": "P-1"}), unnumbered]), "PR-CMP-001"
        )
        assert outcome.exceptions[0].computed["invoice_number_cell"] == EMPTY

        untaxed = row("P-7", counterparty_tax_id=None)
        outcome = _outcome(case(purchases=[untaxed]), "PR-CMP-003")
        assert outcome.exceptions[0].computed["tax_id_cell"] == NOWHERE
        assert outcome.exceptions[0].computed["vat_charged"] == "150.00"


class TestTwoInvoicesUnderOneNumberShowWhatEachSays:
    def test_the_dates_they_disagree_about_are_on_the_finding(self):
        first = row("P-1", row_number=2, invoice_date=date(2025, 1, 5))
        second = row("P-1", row_number=7, invoice_date=date(2025, 2, 11), amount_excl_vat=D("400.00"))
        outcome = _outcome(case(purchases=[first, second]), "PR-DUP-001")
        [found] = outcome.exceptions
        assert found.computed["date_on_each_row"] == "row 2: 2025-01-05; row 7: 2025-02-11"
        assert found.computed["net_on_each_row"] == "row 2: 1000.00; row 7: 400.00"


# ------------------------------------------------------------- the rate used
def _usd(number, rate, net_usd, vat_usd, net_sar, vat_sar, n=2):
    return row(
        number,
        row_number=n,
        invoice_currency="USD",
        exchange_rate=D(rate),
        foreign_net_amount=D(net_usd),
        foreign_vat=D(vat_usd),
        amount_excl_vat=D(net_sar),
        vat_charged=D(vat_sar),
        total_incl_vat=D(net_sar) + D(vat_sar),
    )


class TestALineOffTheOfficialRateShowsBothRates:
    def test_the_rate_used_the_official_rate_and_what_each_gives(self):
        line = _usd("630603444", "3.7514", "5000000", "750000", "18757000", "2813550")
        [found] = _outcome(case(purchases=[line]), "PR-FX-002").exceptions
        assert found.computed == {
            "currency": "USD",
            "rate_used": "3.7514",
            "official_rate": "3.75",
            "net_as_invoiced": "5000000",
            "net_stated_in_riyals": "18757000",
            "net_at_the_official_rate": "18750000.00",
            "vat_as_invoiced": "750000",
            "vat_stated_in_riyals": "2813550",
            "vat_at_the_official_rate": "2812500.00",
            "difference": "1050.00",
        }
        # In that order: what was invoiced and the two rates, then what each
        # rate makes of it, then the difference those make.
        assert list(found.computed)[:3] == ["currency", "rate_used", "official_rate"]
        assert list(found.computed)[-1] == "difference"

    def test_the_conversion_check_shows_the_amount_before_conversion(self):
        typed = _usd("X-1", "3.75", "1000", "150", "4000", "562.50")
        [found] = _outcome(case(purchases=[typed]), "PR-FX-001").exceptions
        assert found.computed["net_as_invoiced"] == "1000"
        assert found.computed["net_converted_at_the_stated_rate"] == "3750.00"
        assert found.computed["net_stated_in_riyals"] == "4000"


# ------------------------------------------------------- lines that are not rows
class TestABankLineWithoutADateSaysWhatItHeld:
    LINES = [
        bank_line(row_number=2, transaction_date=date(2025, 1, 5), cells={"transaction_date": "2025-01-05"}),
        bank_line(
            row_number=9,
            transaction_date=None,
            deposit_amount=D("250.00"),
            cells={"transaction_date": "5th Jan"},
        ),
    ]

    def test_the_completeness_check_quotes_the_cell(self):
        [found] = _outcome(case(statement=bank(self.LINES)), "BNK-CMP-001").exceptions
        assert found.computed["absent"] == "date"
        assert found.computed["date_cell"] == "5th Jan"

    def test_the_period_check_names_the_lines_it_counted(self):
        outcome = _outcome(case(statement=bank(self.LINES)), "BNK-PER-001")
        found = next(e for e in outcome.exceptions if e.reference.startswith("Transactions"))
        assert found.computed["rows"] == "9"
        assert found.computed["date_cells"] == "5th Jan"
        assert found.computed["value_moved"] == "250.00"


class TestAnUndatedDeclarationSaysWhatItsDateCellHeld:
    def test_not_stated_is_said_only_where_nothing_was(self):
        lines = [
            declaration("D-2", row_number=2, cells={"declaration_date": "2025-01-05"}),
            declaration("D-3", row_number=3, declaration_date=None, cells={"declaration_date": "1446/07/45"}),
            declaration("D-4", row_number=4, declaration_date=None, hijri_date=None),
        ]
        outcome = _outcome(case(declarations=lines), "IMP-PER-001")
        undated = {
            e.reference: e.computed["declaration_date_cell"]
            for e in outcome.exceptions
            if "declaration_date_cell" in e.computed
        }
        assert undated == {"D-3": "1446/07/45", "D-4": EMPTY}


class TestATrialBalanceRowWithNoNameSaysWhatElseItStates:
    def test_its_figures_tell_a_subtotal_from_an_account(self):
        books = ledger(
            [
                account("1000", "Cash", debit=D("500.00"), row_number=2),
                account("1000", "Cash at bank", debit=D("50.00"), row_number=3),
                account(
                    None,
                    None,
                    debit=D("550.00"),
                    row_number=4,
                    cells={"closing_debit": "550", "account_type": "Total"},
                ),
            ]
        )
        found = {e.reference: e.computed for e in _outcome(case(books=books), "TB-ACC-001").exceptions}
        assert found["row 4"]["what_the_row_states"] == "closing debit: 550; account type: Total"
        assert found["1000"]["names"] == "Cash (row 2) | Cash at bank (row 3)"


# --------------------------------------------------- the lines, from the screen
def _register() -> bytes:
    book = Workbook()
    sheet = book.active
    sheet.title = "Purchases"
    sheet.append(
        [
            "Invoice Number",
            "Invoice Date",
            "Supplier Name",
            "Supplier VAT Number",
            "Description",
            "Amount Excl VAT",
            "VAT Amount",
            "Total Incl VAT",
            "Currency",
            "Exchange Rate",
            "Foreign Amount",
            "Foreign VAT",
        ]
    )
    sheet.append(
        [
            "P-1",
            date(2025, 1, 10),
            "Gulf Steel",
            "300000000000003",
            "Steel beams",
            18757000,
            2813550,
            21570550,
            "USD",
            3.7514,
            5000000,
            750000,
        ]
    )
    sheet.append(
        ["P-2", "31/02/2025", "Gulf Steel", "300000000000003", "Bolts", 1000, 150, 1150, "SAR", 1, 1000, 150]
    )
    sheet.append(
        ["P-3", None, "Najd Trading", "300000000000011", "Paint", 2000, 300, 2300, "SAR", 1, 2000, 300]
    )
    sheet.append(
        [
            "P-4",
            date(2025, 1, 20),
            "Najd Trading",
            "300000000000011",
            "Cement",
            4000,
            600,
            4600,
            "SAR",
            1,
            4000,
            600,
        ]
    )
    buffer = BytesIO()
    book.save(buffer)
    return buffer.getvalue()


def _statement() -> bytes:
    book = Workbook()
    sheet = book.active
    sheet.title = "Sheet1"
    sheet.append(["Date", "Description", "Debit", "Credit", "Balance"])
    sheet.append(["2025-01-05", "Customer receipt", None, 1150, 1150])
    sheet.append(["5th Jan", "Customer receipt", None, 2300, 3450])
    buffer = BytesIO()
    book.save(buffer)
    return buffer.getvalue()


def _fields(line: dict) -> dict[str, dict]:
    return {field["key"]: field for field in line["fields"]}


@pytest.mark.anyio
class TestTheScreenIsGivenEachLine:
    async def _round(self, client, case_id) -> None:
        await attach(client, case_id, "PURCHASE_REGISTER", "purchases.xlsx", _register())
        await attach(client, case_id, "BANK_STATEMENT", "statement.xlsx", _statement())
        response = await client.post(
            f"/api/cases/{case_id}/investigation/rounds", json={"trigger": "INITIAL"}
        )
        assert response.status_code == 201, response.text

    async def _lines(self, client, case_id, code, **query) -> list[dict]:
        response = await client.get(
            f"/api/cases/{case_id}/investigation/validation/{code}/exceptions", params=query
        )
        assert response.status_code == 200, response.text
        return response.json()

    async def test_an_undated_invoice_is_shown_as_its_line(self, client, case_id):
        await self._round(client, case_id)
        lines = await self._lines(client, case_id, "PR-CMP-002")
        assert [found["reference"] for found in lines] == ["P-2", "P-3"]

        bolts, paint = (found["line"] for found in lines)
        assert bolts["document"] == "Purchase Register"
        assert bolts["source"] == "purchases.xlsx / Purchases"
        assert bolts["row_number"] == 3
        stated = _fields(bolts)
        assert stated["invoice_number"]["value"] == "P-2"
        assert stated["counterparty"]["label"] == "Supplier"
        assert stated["counterparty"]["value"] == "Gulf Steel"
        assert stated["net"] == {
            "key": "net",
            "label": "Net (SAR)",
            "value": "1000.00",
            "written": None,
            "money": True,
            "lead": False,
        }
        assert stated["invoice_number"]["lead"] is True
        # The date did not read, so it is shown as the file wrote it.
        assert stated["date"]["value"] is None
        assert stated["date"]["written"] == "31/02/2025"
        assert lines[0]["computed"]["invoice_date_cell"] == "31/02/2025"

        # An empty cell has nothing to quote, and says which kind of nothing.
        assert _fields(paint)["date"]["written"] is None
        assert lines[1]["computed"]["invoice_date_cell"] == EMPTY

    async def test_the_rate_check_s_figures_arrive_in_the_order_it_wrote_them(self, client, case_id):
        await self._round(client, case_id)
        [found] = await self._lines(client, case_id, "PR-FX-002")
        assert list(found["computed"]) == [
            "currency",
            "rate_used",
            "official_rate",
            "net_as_invoiced",
            "net_stated_in_riyals",
            "net_at_the_official_rate",
            "vat_as_invoiced",
            "vat_stated_in_riyals",
            "vat_at_the_official_rate",
            "difference",
        ]
        assert found["computed"]["rate_used"] == "3.7514"
        assert found["computed"]["official_rate"] == "3.75"
        assert _fields(found["line"])["currency"]["value"] == "USD"
        assert found["line"]["row_number"] == 2

    async def test_a_bank_line_is_shown_as_its_line(self, client, case_id):
        await self._round(client, case_id)
        [found] = await self._lines(client, case_id, "BNK-CMP-001")
        assert found["line"]["document"] == "Bank statement"
        assert found["line"]["row_number"] == 3
        stated = _fields(found["line"])
        assert stated["date"]["written"] == "5th Jan"
        assert stated["in"]["value"] == "2300.00"
        assert found["computed"]["date_cell"] == "5th Jan"

    async def test_a_long_list_is_read_in_the_rule_s_order_and_cut_where_asked(self, client, case_id):
        await self._round(client, case_id)
        assert [
            found["reference"] for found in await self._lines(client, case_id, "PR-CMP-002", limit=1)
        ] == ["P-2"]

    async def test_an_exception_about_no_line_carries_none(self, client, case_id):
        """A finding about the file as a whole is not dressed up as one of its lines."""
        await self._round(client, case_id)
        response = await client.get(f"/api/cases/{case_id}/investigation/validation")
        results = [r for section in response.json()["sections"] for r in section["results"]]
        period = next(r for r in results if r["rule_code"] == "BNK-PER-001")
        assert period["status"] != "NOT_RUN"
        lines = await self._lines(client, case_id, "BNK-PER-001")
        assert lines and all(found["line"] is None for found in lines)
