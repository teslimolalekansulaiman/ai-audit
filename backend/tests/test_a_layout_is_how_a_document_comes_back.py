"""A schedule sent with a request is how a document should come back.

An auditor emailed a taxpayer for four documents - the sales register, the
purchase register, the trial balance and the bank statement - and attached the
layout to return each in. The completeness screen counted eight things asked
for and six outstanding: the four documents read out of the email, and the four
attachments as four more asks of their own, each "filled in and returned".
Every missing document was counted twice, and every layout read "never came
back" on the row beside the document that had.

A layout was only ever joined to its document where the same returned file
answered both, which meant the taxpayer had to return our schedule with our
headings on it. The ordinary answer to a request is the taxpayer's own export,
in their own headings and their own language, and that broke the join both
ways: the document arrived, the layout "never came back", and the file's shape
was measured against the columns the analysis reads instead of against the
layout that was sent.

What is locked in here:

    a layout is part of its ask    a sheet that reads as a kind somebody asked
                                   for is that ask's layout, never an ask of
                                   its own
    read by the upload's reader    which document a layout is of is read off
                                   its headings by the classifier every
                                   returned sheet goes through - never a model,
                                   never its filename
    compared by what it holds      an export in other headings is matched to
                                   the layout column by column on the field
                                   each column reads as, so a register carrying
                                   every column asked for is not reported as
                                   all of them removed
    one gap per cause              a missing document is chased once, with its
                                   layout named, not twice

Every workbook is built here. None of them is a taxpayer's.
"""

from __future__ import annotations

import pathlib
from io import BytesIO

import pytest
from openpyxl import Workbook

from app.domain.documents import DocumentKind
from app.investigation import completeness
from app.investigation.completeness import (
    AskSource,
    AskState,
    GapCode,
    Layout,
    Returned,
    ShapeBasis,
    SheetShape,
    compare_by_field,
)

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

SALES = [
    "Invoice Number",
    "Invoice Date",
    "Customer VAT Number",
    "Customer Name",
    "Net Amount",
    "VAT Amount",
    "Total Amount",
]
PURCHASES = [
    "Invoice Number",
    "Invoice Date",
    "Supplier VAT Number",
    "Supplier Name",
    "Net Amount",
    "VAT Amount",
    "Total Amount",
]
TRIAL_BALANCE = [
    "Account Code",
    "Account Name",
    "Opening Debit",
    "Opening Credit",
    "Period Debit",
    "Period Credit",
    "Closing Debit",
    "Closing Credit",
]
#: A statement layout as banks print one: the bank, the account and the period
#: above the table, and the headings on row 13.
BANK_TITLE: list[list[object]] = [
    ["Statement of account"],
    [],
    ["Bank", "Example Bank"],
    ["Account", "000-111"],
    ["Period", "from", "2025-01-01", "to", "2025-03-31"],
    *([[]] * 7),
]
BANK = ["Date", "Description", "Reference", "Debit", "Credit", "Balance"]

#: The purchase register as an accounting system exports it: every column the
#: layout asks for, under the system's own headings, in its own order, with one
#: column of its own besides.
OWN_EXPORT = ["Doc Date", "Inv No", "Vendor", "Vendor VAT No", "Net", "Input VAT", "Gross", "Batch"]

EMAIL = """Dear Taxpayer,

Please provide the following documents for the period under audit:
Sales Register
Purchase Register
Trial Balance
Bank Statement

The layout for each is attached.
"""

ASKED = [
    {"what": "Sales Register", "quote": "Sales Register", "document_kind": "SALES_REGISTER"},
    {"what": "Purchase Register", "quote": "Purchase Register", "document_kind": "PURCHASE_REGISTER"},
    {"what": "Trial Balance", "quote": "Trial Balance", "document_kind": "TRIAL_BALANCE"},
    {"what": "Bank Statement", "quote": "Bank Statement", "document_kind": "BANK_STATEMENT"},
]


def _book(sheet: str, rows: list[list[object]]) -> bytes:
    book = Workbook()
    book.remove(book.active)
    page = book.create_sheet(sheet)
    for row in rows:
        page.append(row)
    buffer = BytesIO()
    book.save(buffer)
    return buffer.getvalue()


def _layouts() -> list[tuple[str, tuple[str, bytes, str]]]:
    return [
        ("files", ("sales_layout.xlsx", _book("Sales", [SALES]), XLSX)),
        ("files", ("purchases_layout.xlsx", _book("Purchases", [PURCHASES]), XLSX)),
        ("files", ("tb_layout.xlsx", _book("TB", [TRIAL_BALANCE]), XLSX)),
        ("files", ("bank_layout.xlsx", _book("Statement", [*BANK_TITLE, BANK]), XLSX)),
    ]


def _asked(kind: DocumentKind, what: str, origin: str = "a") -> completeness.Asked:
    return completeness.Asked(source=AskSource.EMAIL, document_kind=kind, what=what, origin=origin)


def _returned(filename: str, headers: list[str], kind: DocumentKind, sheet: str = "Sheet1") -> Returned:
    return Returned(filename=filename, shape=SheetShape(sheet_name=sheet, headers=tuple(headers)), kind=kind)


# ------------------------------------------------------------------ the reading
class TestWhatALayoutIsTheLayoutOf:
    """Read off the layout's own headings by the reader every upload uses."""

    def test_each_layout_reads_as_its_document(self):
        for name, rows, kind in (
            ("Sales", [SALES], DocumentKind.SALES_REGISTER),
            ("Purchases", [PURCHASES], DocumentKind.PURCHASE_REGISTER),
            ("TB", [TRIAL_BALANCE], DocumentKind.TRIAL_BALANCE),
            ("Statement", [*BANK_TITLE, BANK], DocumentKind.BANK_STATEMENT),
        ):
            assert completeness._read_layout(name, rows).kinds == (kind,), name

    def test_a_heading_row_below_a_title_block_is_found(self):
        """Twelve rows read a statement's period line as its columns. The
        layout is read to the depth a returned sheet is read to."""
        layout = completeness._read_layout("Statement", [*BANK_TITLE, BANK])

        assert layout.headers_for(DocumentKind.BANK_STATEMENT) == tuple(BANK)

    def test_a_register_naming_neither_party_reads_as_both(self):
        """Which of the two it is, the sheet does not say. It is not guessed."""
        rows = [
            [
                "Invoice Number",
                "Invoice Date",
                "VAT Number",
                "Name",
                "Net Amount",
                "VAT Amount",
                "Total Amount",
            ]
        ]

        kinds = completeness._read_layout("Register", rows).kinds

        assert set(kinds) == {DocumentKind.SALES_REGISTER, DocumentKind.PURCHASE_REGISTER}

    def test_a_sheet_that_reads_as_nothing_is_the_layout_of_nothing(self):
        assert completeness._read_layout("Notes", [["Please return by the end of the month"]]).kinds == ()

    def test_the_reading_survives_the_cache(self):
        layout = completeness._read_layout("Purchases", [PURCHASES])

        assert Layout.from_dict("Purchases", layout.as_dict()) == layout


class TestALayoutBelongsToItsAsk:
    def test_it_is_joined_to_the_document_of_its_kind(self):
        sales, purchases = (
            _asked(DocumentKind.SALES_REGISTER, "Sales"),
            _asked(DocumentKind.PURCHASE_REGISTER, "Purchases"),
        )
        layout = Layout(sheet_name="Purchases", kinds=(DocumentKind.PURCHASE_REGISTER,))

        assert completeness._layout_for(layout, [sales, purchases], "a") is purchases

    def test_two_equal_readings_are_settled_by_what_was_asked(self):
        purchases = _asked(DocumentKind.PURCHASE_REGISTER, "Purchases")
        layout = Layout(
            sheet_name="Register", kinds=(DocumentKind.SALES_REGISTER, DocumentKind.PURCHASE_REGISTER)
        )

        assert completeness._layout_for(layout, [purchases], "a") is purchases

    def test_and_left_alone_where_both_were_asked(self):
        """A coin toss between output and input tax is not a join."""
        both = [
            _asked(DocumentKind.SALES_REGISTER, "Sales"),
            _asked(DocumentKind.PURCHASE_REGISTER, "Purchases"),
        ]
        layout = Layout(
            sheet_name="Register", kinds=(DocumentKind.SALES_REGISTER, DocumentKind.PURCHASE_REGISTER)
        )

        assert completeness._layout_for(layout, both, "a") is None

    def test_a_layout_of_nothing_asked_for_keeps_its_own_row(self):
        layout = Layout(sheet_name="Imports", kinds=(DocumentKind.CUSTOMS_IMPORT,))

        assert completeness._layout_for(layout, [_asked(DocumentKind.SALES_REGISTER, "Sales")], "a") is None

    def test_the_ask_on_the_same_letter_is_preferred(self):
        on_request = completeness.Asked(
            source=AskSource.REQUEST_ITEM,
            document_kind=DocumentKind.BANK_STATEMENT,
            what="Bank",
            origin="REQ-1",
        )
        in_email = _asked(DocumentKind.BANK_STATEMENT, "Bank statement", origin="Documents required")
        layout = Layout(sheet_name="Statement", kinds=(DocumentKind.BANK_STATEMENT,))

        assert completeness._layout_for(layout, [on_request, in_email], "Documents required") is in_email


# ---------------------------------------------------------------- the comparison
class TestTheirOwnLayoutIsComparedByWhatItHolds:
    def _compare(self, headers: list[str], kind=DocumentKind.PURCHASE_REGISTER, layout=PURCHASES):
        return compare_by_field(
            SheetShape(sheet_name="Purchases", headers=tuple(layout)),
            "purchases_layout.xlsx",
            kind,
            _returned("export.xlsx", headers, kind),
        )

    def test_every_column_under_other_headings_is_found(self):
        gaps = self._compare(OWN_EXPORT)
        codes = [gap.code for gap in gaps]

        assert GapCode.OWN_LAYOUT in codes
        assert GapCode.COLUMNS_REMOVED not in codes, "a column the export carries was reported missing"
        own = next(gap for gap in gaps if gap.code is GapCode.OWN_LAYOUT)
        assert len(own.evidence) == len(PURCHASES)
        assert "Invoice Number → Inv No" in own.evidence

    def test_the_export_s_own_column_is_reported_and_is_not_a_shortfall(self):
        added = next(gap for gap in self._compare(OWN_EXPORT) if gap.code is GapCode.COLUMNS_ADDED)

        assert added.evidence == ("Batch",)
        assert GapCode.COLUMNS_ADDED not in completeness._INCOMPLETE_CODES

    def test_a_column_the_export_does_not_carry_is_named_in_the_layout_s_words(self):
        """The letter asks the taxpayer for the column we sent, under the
        heading we sent it under - not for a field name they never saw."""
        without_vat_number = [header for header in OWN_EXPORT if header != "Vendor VAT No"]

        removed = next(
            gap for gap in self._compare(without_vat_number) if gap.code is GapCode.COLUMNS_REMOVED
        )

        assert removed.evidence == ("Supplier VAT Number",)
        assert GapCode.COLUMNS_REMOVED in completeness._INCOMPLETE_CODES

    def test_headings_in_another_language_are_read_the_same_way(self):
        arabic = ["رقم الفاتورة", "التاريخ", "الرقم الضريبي", "اسم المورد", "الصافي", "الضريبة", "الإجمالي"]

        gaps = self._compare(arabic)

        assert GapCode.COLUMNS_REMOVED not in [gap.code for gap in gaps]

    def test_the_mapping_the_analysis_ran_on_is_what_is_read(self):
        """A column the auditor settled is that field, whatever it is called."""
        back = Returned(
            filename="export.xlsx",
            shape=SheetShape(
                sheet_name="Sheet1", headers=("Ref", "When", "Party", "Tax No", "Base", "Tax", "All")
            ),
            kind=DocumentKind.PURCHASE_REGISTER,
            fields=(
                ("vendor_invoice_number", "Ref"),
                ("invoice_date", "When"),
                ("vendor_name", "Party"),
                ("vendor_vatin", "Tax No"),
                ("net_consideration", "Base"),
                ("input_vat", "Tax"),
                ("gross_amount", "All"),
            ),
        )
        gaps = compare_by_field(
            SheetShape(sheet_name="Purchases", headers=tuple(PURCHASES)),
            "purchases_layout.xlsx",
            DocumentKind.PURCHASE_REGISTER,
            back,
        )

        assert [gap.code for gap in gaps] == [GapCode.OWN_LAYOUT]

    def test_a_layout_column_two_fields_could_be_is_still_looked_for(self):
        """A statement layout with two narrative columns binds neither until
        somebody says which; the comparison takes the first, and either answer
        finds one and misses one."""
        layout = ["Date", "Description", "Details", "Debit", "Credit", "Balance"]
        back = ["Value Date", "Narrative", "Withdrawals", "Deposits", "Balance"]

        gaps = self._compare(back, kind=DocumentKind.BANK_STATEMENT, layout=layout)
        own = next(gap for gap in gaps if gap.code is GapCode.OWN_LAYOUT)
        removed = [gap for gap in gaps if gap.code is GapCode.COLUMNS_REMOVED]

        assert len(own.evidence) + sum(len(gap.evidence) for gap in removed) == len(layout)
        assert len(own.evidence) == 5


class TestTheLayoutsAgainstWhatCameBack:
    """`_template_gaps` with the asks in hand."""

    class _Sent:
        def __init__(self, filename: str, sheet: str, rows: list[list[object]]):
            self.filename = filename
            self.sheet_names = [sheet]
            self.data = _book(sheet, rows)
            self.sheet_headers: dict = {}

    def _sent(self):
        return [
            (self._Sent("sales_layout.xlsx", "Sales", [SALES]), "a"),
            (self._Sent("purchases_layout.xlsx", "Purchases", [PURCHASES]), "a"),
            (self._Sent("tb_layout.xlsx", "TB", [TRIAL_BALANCE]), "a"),
            (self._Sent("bank_layout.xlsx", "Statement", [*BANK_TITLE, BANK]), "a"),
        ]

    def _asks(self):
        return [
            _asked(DocumentKind.SALES_REGISTER, "Sales Register"),
            _asked(DocumentKind.PURCHASE_REGISTER, "Purchase Register"),
            _asked(DocumentKind.TRIAL_BALANCE, "Trial Balance"),
            _asked(DocumentKind.BANK_STATEMENT, "Bank Statement"),
        ]

    def test_four_documents_with_a_layout_each_are_four_asks(self):
        asks = self._asks()
        gaps, schedules, read, unreadable, laid = completeness._template_gaps(self._sent(), [], asks)

        assert schedules == [], "a layout was counted as a second thing asked for"
        assert read == 4 and unreadable == []
        assert {key for key in laid} == {item.key for item in asks}
        assert not any(gap.code is GapCode.TEMPLATE_NOT_RETURNED for gap in gaps), (
            "a layout reported as never returned beside the document it is the layout of"
        )

    def test_nothing_is_compared_until_the_document_arrives(self):
        _, _, _, _, laid = completeness._template_gaps(self._sent(), [], self._asks())

        assert not any(entry.compared for entry in laid.values())

    def test_an_export_is_compared_with_the_layout_of_its_document(self):
        asks = self._asks()
        back = [_returned("purchases.xlsx", OWN_EXPORT, DocumentKind.PURCHASE_REGISTER)]

        gaps, _, _, _, laid = completeness._template_gaps(self._sent(), back, asks)
        purchases = next(item for item in asks if item.document_kind is DocumentKind.PURCHASE_REGISTER)

        assert laid[purchases.key].compared
        assert not laid[purchases.key].short
        assert {gap.ask_key for gap in gaps} == {purchases.key}
        assert GapCode.OWN_LAYOUT in [gap.code for gap in gaps]

    def test_our_layout_filled_in_is_compared_heading_by_heading(self):
        asks = self._asks()
        back = [_returned("purchases.xlsx", PURCHASES, DocumentKind.PURCHASE_REGISTER, sheet="Purchases")]

        gaps, _, _, _, laid = completeness._template_gaps(self._sent(), back, asks)

        assert gaps == [], "a layout returned exactly as it went out is unchanged"
        assert all(entry.compared for key, entry in laid.items() if "purchase" in key)

    def test_a_file_of_another_kind_is_not_compared_with_the_layout(self):
        """The sales layout and a purchase register share most of their
        headings. Joined by kind first, neither is mistaken for the other."""
        asks = self._asks()
        back = [_returned("purchases.xlsx", PURCHASES, DocumentKind.PURCHASE_REGISTER, sheet="Purchases")]

        _, _, _, _, laid = completeness._template_gaps(self._sent(), back, asks)
        sales = next(item for item in asks if item.document_kind is DocumentKind.SALES_REGISTER)

        assert not laid[sales.key].compared

    def test_twelve_months_in_one_layout_are_one_difference(self):
        asks = self._asks()
        back = [
            _returned(f"purchases-{month:02d}.xlsx", OWN_EXPORT, DocumentKind.PURCHASE_REGISTER)
            for month in range(1, 13)
        ]

        gaps, _, _, _, _ = completeness._template_gaps(self._sent(), back, asks)
        own = [gap for gap in gaps if gap.code is GapCode.OWN_LAYOUT]

        assert len(own) == 1
        assert "11 other file(s)" in own[0].detail

    def test_a_schedule_nobody_asked_for_in_words_keeps_its_own_row(self):
        """Nothing links it, so the honest answer is its own row - as before."""
        sent = [
            (self._Sent("adjustments.xlsx", "Adjustments", [["Journal", "Narrative", "Approved by"]]), "a")
        ]

        _, schedules, _, _, laid = completeness._template_gaps(sent, [], self._asks())

        assert laid == {}
        assert [item.source for item in schedules] == [AskSource.TEMPLATE]


class TestOntoItsAsk:
    def test_a_layout_not_back_has_measured_nothing(self):
        laid = completeness._Laid(layouts=["sales_layout.xlsx"])

        item = completeness._onto_its_layouts(_asked(DocumentKind.SALES_REGISTER, "Sales"), laid)

        assert item.layouts == ("sales_layout.xlsx",)
        assert item.shape_basis is ShapeBasis.TEMPLATE
        assert item.shape_checked is False, "a layout that has not come back must not read as unchanged"

    def test_a_short_return_makes_the_ask_incomplete(self):
        laid = completeness._Laid(layouts=["bank_layout.xlsx"], compared=True, short=True)
        asked = completeness._onto_its_layouts(
            completeness.Asked(
                source=AskSource.EMAIL,
                document_kind=DocumentKind.BANK_STATEMENT,
                what="Bank",
                answered_by=("deposits.xlsx",),
            ),
            laid,
        )

        assert asked.state is AskState.INCOMPLETE


class TestAStaleReadingIsMadeOnceAndKept:
    def test_a_workbook_read_under_an_earlier_reading_is_read_again_and_kept(self):
        sent = TestTheLayoutsAgainstWhatCameBack._Sent("purchases_layout.xlsx", "Purchases", [PURCHASES])
        sent.sheet_headers = {"Purchases": ["01.10.2025"], completeness._HEADER_VERSION_KEY: ["2"]}

        layouts = completeness._layouts(sent)

        assert layouts["Purchases"].kinds == (DocumentKind.PURCHASE_REGISTER,)
        assert sent.sheet_headers[completeness._HEADER_VERSION_KEY] == [completeness._HEADER_VERSION], (
            "the fresh reading was not kept, so the file would be opened on every request"
        )
        assert sent.sheet_headers["Purchases"] == PURCHASES


# ------------------------------------------------------------------- end to end
async def _record(client, case_id) -> dict:
    response = await client.post(
        f"/api/cases/{case_id}/investigation/correspondence/sent",
        data={"subject": "a", "body": EMAIL, "recipient": "finance@taxpayer.example"},
        files=_layouts(),
    )
    assert response.status_code == 201, response.text
    return response.json()["correspondence"]


async def _confirm_asks(client, case_id, letter_id) -> None:
    await client.get(f"/api/cases/{case_id}/investigation/completeness/asked-for")
    response = await client.post(
        f"/api/cases/{case_id}/investigation/completeness/asked-for/{letter_id}/confirm",
        json={"items": ASKED, "confirmed_by": "Auditor"},
    )
    assert response.status_code == 200, response.text


async def _upload(client, case_id, kind: str, name: str, data: bytes) -> None:
    response = await client.post(
        f"/api/cases/{case_id}/investigation/documents",
        data={"document_kind": kind},
        files=[("files", (name, data, XLSX))],
    )
    assert response.status_code == 201, response.text
    await client.post(f"/api/cases/{case_id}/investigation/documents/sheets/confirm", json={})


async def _view(client, case_id) -> dict:
    response = await client.get(f"/api/cases/{case_id}/investigation/completeness")
    assert response.status_code == 200, response.text
    return response.json()


class TestTheEmailWithFourLayouts:
    @pytest.fixture
    async def sent(self, client, case_id):
        letter = await _record(client, case_id)
        await _confirm_asks(client, case_id, letter["id"])
        return case_id

    async def test_four_things_were_asked_for(self, client, sent):
        view = await _view(client, sent)

        assert len(view["asked"]) == 4
        assert not any(item["source"] == "TEMPLATE" for item in view["asked"])
        assert all(item["state"] == "MISSING" for item in view["asked"])

    async def test_each_row_carries_its_layout(self, client, sent):
        view = await _view(client, sent)
        layouts = {item["document_kind"]: item["layouts"] for item in view["asked"]}

        assert layouts == {
            "SALES_REGISTER": ["sales_layout.xlsx"],
            "PURCHASE_REGISTER": ["purchases_layout.xlsx"],
            "TRIAL_BALANCE": ["tb_layout.xlsx"],
            "BANK_STATEMENT": ["bank_layout.xlsx"],
        }

    async def test_a_missing_document_is_one_gap_naming_its_layout(self, client, sent):
        view = await _view(client, sent)
        codes = [gap["code"] for gap in view["gaps"]]

        assert codes.count("NOT_RECEIVED") == 4
        assert "TEMPLATE_NOT_RETURNED" not in codes
        assert "SHEET_NOT_RETURNED" not in codes
        sales = next(gap for gap in view["gaps"] if "Sales Register" in gap["headline"])
        assert "sales_layout.xlsx" in sales["detail"]

    async def test_an_export_in_its_own_layout_is_received_and_measured_against_the_layout(
        self, client, sent
    ):
        rows = [OWN_EXPORT, ["2025-01-05", "P-1", "Supplier A", "300000000000003", 1000, 150, 1150, "B1"]]
        await _upload(client, sent, "PURCHASE_REGISTER", "purchases.xlsx", _book("Sheet1", rows))

        view = await _view(client, sent)
        row = next(item for item in view["asked"] if item["document_kind"] == "PURCHASE_REGISTER")
        mine = [gap["code"] for gap in view["gaps"] if gap["ask_key"] == row["key"]]

        assert row["state"] == "RECEIVED"
        assert row["shape_basis"] == "TEMPLATE"
        assert row["shape_checked"] is True
        assert "OWN_LAYOUT" in mine
        assert "COLUMNS_REMOVED" not in mine
        # Measured against the layout, so the analysis's own column list does
        # not speak for it a second time.
        assert "FIELDS_NOT_FOUND" not in mine

    async def test_the_chase_asks_for_each_missing_document_once(self, client, sent):
        response = await client.post(f"/api/cases/{sent}/investigation/completeness/follow-up", json={})
        assert response.status_code in (200, 201), response.text
        body = response.json()["body"]

        assert body.count("Sales Register") == 1
        assert "filled in and returned" not in body


class TestTheScreen:
    SCREEN = pathlib.Path("../frontend/src/components/investigation/CompletenessTab.tsx")

    def test_the_layout_is_shown_on_its_document_s_row(self):
        text = self.SCREEN.read_text(encoding="utf-8")

        assert "item.layouts" in text
        assert "Layout sent" in text

    def test_their_own_layout_reaches_the_shape_column(self):
        text = self.SCREEN.read_text(encoding="utf-8")

        assert "'OWN_LAYOUT'" in text
        at = text.index("const own = mine.find((gap) => gap.code === 'OWN_LAYOUT')")
        assert "Own layout" in text[at : at + 600]

    def test_the_basis_sentence_does_not_claim_a_schedule_for_the_schema(self):
        """It used to say "compared against the blank schedule that went out"
        for a file measured only against the analysis's columns."""
        text = self.SCREEN.read_text(encoding="utf-8")
        at = text.index("function shapeBasisText")

        assert "item.shapeBasis === 'TEMPLATE'" in text[at : at + 1600]
