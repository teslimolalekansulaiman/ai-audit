"""A pack sent one file at a time, each a single sheet called Sheet1.

A pack arrived as four files - a return, a purchase register, a trial balance
and a listing of deposits - each exported on its own, each one tab named
"Sheet1" with its table a few rows down. Dropped on their own cards, three of
the four were refused, and none of the three for anything in the taxpayer's
figures:

- The purchase register read as having no lines. The lines under a heading
  were counted by subtracting the heading's position from a count that skipped
  blank rows, so the blank rows above the heading were taken off the register.
- The trial balance's names column was headed الحساب, "the account". The
  English list had "account"; the Arabic one did not.
- The deposits listing was headed المبلغ and الوصف, "the amount" and "the
  description". Nothing in that is only ever on a statement, so the classifier
  was silent - and silence on a checkable kind was a refusal, though the
  statement's own parser reads exactly those two headings.

Underneath them, the card a file is dropped on was judged by a different rule
from the confirmation check: any confident reading of something else held it,
where the check asks for a decisive lead. Making the two one judgement exposed
the last gap - the words that say which way a register runs were English only,
so an Arabic register naming its customer was never decisively a sales
register, and the same file was held in English and filed in Arabic.
"""

import io

import pytest
from openpyxl import Workbook

from app.domain.documents import DocumentKind
from app.ingest.classify import (
    Consistency,
    check_consistency,
    classify_sheet,
    classify_workbook,
    judge,
    read_by_its_columns,
)
from app.ingest.mapper import map_headers
from app.investigation.ingestion import _against_the_card

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

BLANK = [None, None, None, None, None, None, None]

#: The same register twice, in each language, its counterparty heading left to
#: the test. Nothing else on it says which way it runs.
REGISTER_EN = ["Invoice No", "Date", "VAT No", None, "Net", "VAT", "Total"]
REGISTER_AR = ["رقم الفاتورة", "التاريخ", "الرقم الضريبي", None, "الصافي", "الضريبة", "الإجمالي"]
LINES = [
    [1, "2025-01-04", "300000000000003", "A", 1000, 150, 1150],
    [2, "2025-01-05", "300000000000003", "A", 2000, 300, 2300],
    [3, "2025-01-06", "311111111100003", "B", 3000, 450, 3450],
]

#: A listing of money received: an amount and what it was, under a heading a
#: few rows down, with its total on the last line.
DEPOSITS_AR = [
    [None, None, None, None],
    [None, None, None, None],
    [None, None, "المبلغ ", "الوصف "],
    [None, None, 88695.65, "استرداد ضريبة"],
    [None, None, 50000, "حوالة"],
    [None, None, 75000, "حوالة"],
    [None, None, 213695.65, None],
]
DEPOSITS_EN = [
    ["Amount", "Description"],
    [88695.65, "Tax refund"],
    [50000, "Transfer"],
    [75000, "Transfer"],
]

#: A chart whose names column is headed "the account", beside its number.
CHART_AR = [
    [None, None, None, None, None],
    [None, "رقم الحساب", "الحساب", "مدين", "دائن"],
    [None, 1101, "النقدية", 50000, None],
    [None, 2101, "الموردون", None, 30000],
    [None, 3101, "رأس المال", None, 20000],
]

RETURN_ROWS = [
    ["Box", "Description", "Amount"],
    ["1", "Standard rated sales", 1500000],
    ["2", "Zero rated domestic sales", 0],
    ["7", "Standard rated purchases", 674530],
    ["11", "Total VAT due", 225000],
]


def register(header: list, counterparty: str) -> list[list]:
    return [[counterparty if cell is None else cell for cell in header], *[list(line) for line in LINES]]


def book(rows: list[list], tab: str = "Sheet1") -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = tab
    for row in rows:
        sheet.append(row)
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def on_the_card(rows: list[list], stated: DocumentKind) -> tuple[bool, bool, str]:
    """What the upload makes of a sheet dropped on a card: (contradicted, unsupported, why)."""
    data = book(rows)
    return _against_the_card(data, classify_workbook(data)[0], stated)


def held(rows: list[list], stated: DocumentKind) -> bool:
    contradicted, unsupported, _ = on_the_card(rows, stated)
    return contradicted or unsupported


class TestTheLinesUnderAHeadingWrittenFurtherDown:
    def test_blank_rows_above_the_heading_are_not_taken_off_the_lines(self):
        rows = [BLANK] * 5 + register(REGISTER_EN, "Supplier Name")

        assert classify_sheet("Sheet1", rows).data_rows == 3

    def test_a_heading_on_the_first_row_counts_as_it_always_did(self):
        assert classify_sheet("Sheet1", register(REGISTER_EN, "Supplier Name")).data_rows == 3

    def test_a_blank_row_between_lines_is_not_a_line(self):
        head, *lines = register(REGISTER_EN, "Supplier Name")
        rows = [head, lines[0], BLANK, lines[1], lines[2]]

        assert classify_sheet("Sheet1", rows).data_rows == 3

    def test_so_the_register_is_filed_on_its_card(self):
        rows = [BLANK] * 5 + register(REGISTER_AR, "اسم المورد")

        assert not held(rows, DocumentKind.PURCHASE_REGISTER)


class TestTheCardAndTheConfirmationAreOneJudgement:
    """The card a file is dropped on, and the kind confirmed for it later."""

    def test_a_lead_of_a_column_is_not_an_objection(self):
        """Two registers share every invoice column; a few hundredths is a heading."""
        scores = {
            DocumentKind.SALES_REGISTER: (0.70, "7 invoice column(s) matched"),
            DocumentKind.PURCHASE_REGISTER: (0.62, "6 invoice column(s) matched"),
        }

        assert judge(scores, DocumentKind.PURCHASE_REGISTER).verdict is Consistency.CONSISTENT

    def test_a_decisive_lead_is_one(self):
        scores = {
            DocumentKind.SALES_REGISTER: (0.90, "7 invoice column(s) matched"),
            DocumentKind.PURCHASE_REGISTER: (0.60, "6 invoice column(s) matched"),
        }
        report = judge(scores, DocumentKind.PURCHASE_REGISTER)

        assert report.verdict is Consistency.CONTRADICTED
        assert report.suggests is DocumentKind.SALES_REGISTER

    @pytest.mark.parametrize(
        "rows",
        [
            register(REGISTER_EN, "Supplier Name"),
            register(REGISTER_EN, "Customer Name"),
            register(REGISTER_AR, "اسم المورد"),
            register(REGISTER_AR, "اسم العميل"),
            [BLANK] * 5 + register(REGISTER_AR, "اسم العميل"),
            DEPOSITS_AR,
            DEPOSITS_EN,
            CHART_AR,
            RETURN_ROWS,
        ],
        ids=[
            "supplier",
            "customer",
            "supplier-ar",
            "customer-ar",
            "customer-ar-lower",
            "deposits-ar",
            "deposits-en",
            "chart-ar",
            "return",
        ],
    )
    @pytest.mark.parametrize(
        "stated",
        [
            DocumentKind.SALES_REGISTER,
            DocumentKind.PURCHASE_REGISTER,
            DocumentKind.BANK_STATEMENT,
            DocumentKind.TRIAL_BALANCE,
            DocumentKind.VAT_RETURN,
        ],
        ids=lambda kind: kind.value,
    )
    def test_the_upload_holds_exactly_what_the_confirmation_would(self, rows, stated):
        assert held(rows, stated) == check_consistency("Sheet1", rows, stated).blocks


class TestWhichWayARegisterRunsInEitherLanguage:
    """The words that tell sales from purchases, in both languages a register is written in."""

    @pytest.mark.parametrize(
        ("english", "arabic", "runs"),
        [
            ("Customer Name", "اسم العميل", DocumentKind.SALES_REGISTER),
            ("Supplier Name", "اسم المورد", DocumentKind.PURCHASE_REGISTER),
        ],
    )
    def test_the_same_register_reads_the_same_way(self, english, arabic, runs):
        for rows in (register(REGISTER_EN, english), register(REGISTER_AR, arabic)):
            assert classify_sheet("Sheet1", rows).kind is runs

    @pytest.mark.parametrize(
        ("english", "arabic", "dropped_on"),
        [
            ("Customer Name", "اسم العميل", DocumentKind.PURCHASE_REGISTER),
            ("Supplier Name", "اسم المورد", DocumentKind.SALES_REGISTER),
        ],
    )
    def test_and_is_held_on_the_other_card_in_both(self, english, arabic, dropped_on):
        """The mis-click the card check exists for: input VAT on the output side."""
        assert held(register(REGISTER_EN, english), dropped_on)
        assert held(register(REGISTER_AR, arabic), dropped_on)

    def test_the_reason_quotes_the_heading_it_read(self):
        """Not "names the عميل": what the word names, and the heading as written."""
        contradicted, _, reason = on_the_card(
            register(REGISTER_AR, "اسم العميل"), DocumentKind.PURCHASE_REGISTER
        )

        assert contradicted
        assert "names the customer (اسم العميل)" in reason
        assert "Choose which it is" in reason

    def test_an_english_heading_is_not_quoted_back(self):
        _, _, reason = on_the_card(register(REGISTER_EN, "Customer Name"), DocumentKind.PURCHASE_REGISTER)

        assert "names the customer" in reason
        assert "(Customer Name)" not in reason

    def test_purchases_are_not_read_as_naming_a_buyer(self):
        """المشتري, the buyer, is the first letters of المشتريات, purchases.

        A register naming neither party, in a tab called purchases, is a purchase
        register - and would be a tie if the buyer were read into the word.
        """
        rows = register(REGISTER_AR, "الاسم")

        assert classify_sheet("المشتريات", rows).kind is DocumentKind.PURCHASE_REGISTER

    def test_a_register_naming_neither_is_filed_on_either_card(self):
        for header in (REGISTER_EN, REGISTER_AR):
            rows = register(header, "Name" if header is REGISTER_EN else "الاسم")
            assert not held(rows, DocumentKind.SALES_REGISTER)
            assert not held(rows, DocumentKind.PURCHASE_REGISTER)


class TestAListingTheHeadingsCannotPlace:
    def test_the_vocabulary_is_silent_about_it(self):
        assert classify_sheet("Sheet1", DEPOSITS_AR).kind is None

    @pytest.mark.parametrize("rows", [DEPOSITS_AR, DEPOSITS_EN], ids=["arabic", "english"])
    def test_on_the_statement_card_it_is_read_by_its_columns(self, rows):
        contradicted, unsupported, reason = on_the_card(rows, DocumentKind.BANK_STATEMENT)

        assert not contradicted and not unsupported
        assert reason.startswith("Filed as bank statement.")
        assert "its columns read as one" in reason
        assert "3 line(s)" in reason, "the total on the last line is not a deposit"

    def test_and_confirming_it_as_one_agrees(self):
        report = check_consistency("Sheet1", DEPOSITS_AR, DocumentKind.BANK_STATEMENT)

        assert report.verdict is Consistency.CONSISTENT
        assert "its columns read as one" in report.reason

    def test_on_a_card_whose_columns_it_lacks_it_is_still_held(self):
        """A register needs an invoice, a date and a tax; an amount and a word are not one."""
        assert held(DEPOSITS_AR, DocumentKind.SALES_REGISTER)
        assert held(DEPOSITS_AR, DocumentKind.PURCHASE_REGISTER)

    def test_a_sheet_that_reads_as_anything_else_is_not_read_by_its_columns(self):
        """However weakly: the auditor answers that, not the parser."""
        weakly = {DocumentKind.TRIAL_BALANCE: (0.40, "2 of 5 expected column(s) present")}

        assert read_by_its_columns("Sheet1", DEPOSITS_AR, weakly, DocumentKind.BANK_STATEMENT) is None

    def test_a_return_is_never_read_by_its_columns(self):
        """A return is a form, recognised by its boxes or not at all."""
        assert read_by_its_columns("Sheet1", RETURN_ROWS, {}, DocumentKind.VAT_RETURN) is None

    def test_a_return_on_a_register_card_is_still_held(self):
        assert held(RETURN_ROWS, DocumentKind.SALES_REGISTER)
        assert held(RETURN_ROWS, DocumentKind.PURCHASE_REGISTER)


class TestTheArabicForTheAccount:
    """The bare words the English list carries - "account", "description" - in Arabic."""

    @pytest.mark.parametrize(
        ("code", "name"),
        [("رقم الحساب", "الحساب"), ("رقم الحساب", "الوصف"), ("Account No", "Account")],
    )
    def test_the_names_column_is_bound(self, code, name):
        mapping = map_headers([code, name, "مدين", "دائن"], DocumentKind.TRIAL_BALANCE)
        bound = {b.field: b.header for b in mapping.bindings if b.bound}

        assert bound.get("account_name") == name
        assert bound.get("gl_account_code") == code

    def test_so_the_chart_is_filed_on_its_card(self):
        assert not held(CHART_AR, DocumentKind.TRIAL_BALANCE)


#: Tax amount and tax value, with and without the tax's full name.
TAX_AMOUNT_AR = ("مبلغ الضريبة", "قيمة الضريبة", "مبلغ ضريبة القيمة المضافة", "قيمة ضريبة القيمة المضافة")


class TestTheArabicForTheTaxOnALine:
    """Tax amount and VAT value, and the tax named for its side, as English has them."""

    @pytest.mark.parametrize("heading", [*TAX_AMOUNT_AR, "ضريبة المدخلات", "ضريبة المشتريات"])
    def test_on_a_purchase_register(self, heading):
        headers = ["رقم الفاتورة", "التاريخ", "اسم المورد", "الصافي", heading, "الإجمالي"]
        bound = {
            b.field: b.header
            for b in map_headers(headers, DocumentKind.PURCHASE_REGISTER).bindings
            if b.bound
        }

        assert bound.get("input_vat") == heading

    @pytest.mark.parametrize("heading", [*TAX_AMOUNT_AR, "ضريبة المخرجات", "ضريبة المبيعات"])
    def test_on_a_sales_register(self, heading):
        headers = ["رقم الفاتورة", "التاريخ", "اسم العميل", "الصافي", heading, "الإجمالي"]
        bound = {
            b.field: b.header for b in map_headers(headers, DocumentKind.SALES_REGISTER).bindings if b.bound
        }

        assert bound.get("output_vat") == heading


@pytest.mark.asyncio
class TestThroughTheRealUpload:
    async def _drop(self, client, case_id, kind: str, name: str, rows: list[list]) -> dict:
        response = await client.post(
            f"/api/cases/{case_id}/investigation/documents",
            data={"document_kind": kind},
            files=[("files", (name, book(rows), XLSX))],
        )
        assert response.status_code == 201, response.text
        return response.json()

    async def _slot(self, client, case_id, kind: str) -> dict:
        summary = (await client.get(f"/api/cases/{case_id}/investigation/summary")).json()
        return next(slot for slot in summary["pack"] if slot["document_kind"] == kind)

    async def test_the_listing_and_the_chart_land_on_their_cards(self, client, case_id):
        deposits = await self._drop(client, case_id, "BANK_STATEMENT", "Deposit.xlsx", DEPOSITS_AR)
        chart = await self._drop(client, case_id, "TRIAL_BALANCE", "TB.xlsx", CHART_AR)

        assert [sheet["document_kind"] for sheet in deposits["detected"]] == ["BANK_STATEMENT"]
        assert [sheet["document_kind"] for sheet in chart["detected"]] == ["TRIAL_BALANCE"]
        assert (await self._slot(client, case_id, "BANK_STATEMENT"))["status"] == "VALIDATED"
        assert (await self._slot(client, case_id, "TRIAL_BALANCE"))["status"] == "VALIDATED"

    async def test_a_card_says_when_its_columns_are_waiting_on_an_answer(self, client, case_id):
        """The error on the card, and the question that clears it, joined."""
        # A tax column headed in a word no vocabulary has, so the tax is asked.
        rows = [["Invoice No", "Date", "Supplier VAT No", "Supplier Name", "Net", "Levy", "Total"], *LINES]
        await self._drop(client, case_id, "PURCHASE_REGISTER", "purchases.xlsx", rows)

        slot = await self._slot(client, case_id, "PURCHASE_REGISTER")
        assert slot["status"] == "ERROR"
        assert [sheet["columns_open"] for sheet in slot["sheets"]] == [True]

        work = (await client.get(f"/api/cases/{case_id}/investigation/documents/mappings")).json()
        (sheet,) = work["sheets"]
        assert sheet["sheet_id"] == slot["sheets"][0]["id"]
        choices = {binding["field"]: None for binding in sheet["needs_confirmation"]}
        choices["input_vat"] = rows[0].index("Levy")
        answered = await client.post(
            f"/api/cases/{case_id}/investigation/documents/mappings/{sheet['sheet_id']}",
            json={"choices": choices},
        )
        assert answered.status_code == 200, answered.text

        slot = await self._slot(client, case_id, "PURCHASE_REGISTER")
        assert [sheet["columns_open"] for sheet in slot["sheets"]] == [False]

    async def test_a_sheet_whose_columns_all_bound_has_nothing_open(self, client, case_id):
        await self._drop(client, case_id, "TRIAL_BALANCE", "TB.xlsx", CHART_AR)

        slot = await self._slot(client, case_id, "TRIAL_BALANCE")
        assert [sheet["columns_open"] for sheet in slot["sheets"]] == [False]
