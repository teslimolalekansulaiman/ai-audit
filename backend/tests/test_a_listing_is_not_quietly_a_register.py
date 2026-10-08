"""A listing filed beside its register is not quietly read as more of it.

A project company sent its purchases on three tabs: the purchase register, the
exempt purchases and a tab called RCM - the reverse-charge listing, one line
whose treatment read "Imports subject to VAT accounted for through reverse
charge mechanism (15%)". The classifier read RCM confidently as a second
purchase register, and the two were merged into one population without a word:
the box-9 listing was never on the case, and its line sat among the input-tax
lines it is not one of.

Four things were wrong, and none of them is a word list:

- a three-letter title was not a title at all, and could not safely be one
  while short words matched inside longer ones - "pos" was in "deposits";
- "exempt purchase" contained "purchase", so the tab the taxpayer had named
  for exactly what it holds argued as hard for the register as for itself, and
  the two tied at the ceiling;
- what a treatment column says on every line was not read, though it is the
  one thing in the sheet that says which population it is;
- and once two sheets were under one kind, nothing said that they shared no
  treatment at all - which is what a register with a listing beside it looks
  like, and what a quarter sent a month to a tab never does.

The same pack's trial balance tied as a bank statement, because its first
account was "Bank Balances" and the rows under a heading row were read as its
title. And every Arabic word in the classifier carrying ة or a hamza had never
matched anything, because the sheet's text was folded and the vocabulary was
not.
"""

from __future__ import annotations

from io import BytesIO

import pytest
from openpyxl import Workbook

from app.domain.documents import DocumentKind
from app.ingest.classify import _own_title, _score_sheet, _title_text, classify_sheet
from app.ingest.mapping import normalise_header
from app.investigation.ingestion import treatments_apart

HEADER = [
    "Application Name",
    "TAX Rate Code",
    "Supplier Name",
    "Description of the service",
    "Invoice No.",
    "Invoice Date",
    "Country",
    "VAT Number",
    "Tax Rate",
    "Invoice CCY",
    "Exchange rate",
    "Line Amount (CCY)",
    "VAT (CCY)",
    "Invoice Amount (CCY)",
    "Line Amount (SAR)",
    "VAT (SAR)",
    "Invoice Amount (SAR)",
]
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
REVERSE_CHARGE = "Imports subject to VAT accounted for through reverse charge mechanism (15%)"
STANDARD = "15% VAT inputs"


def sheet(*codes: str) -> list[list[object]]:
    rows: list[list[object]] = [list(HEADER)]
    for index, code in enumerate(codes):
        rows.append(
            [
                "Payable",
                code,
                f"Supplier {index}",
                "Report submission charges",
                f"HR{index:05d}",
                "2025-03-26",
                "UK",
                "GB 570039752",
                0,
                "USD",
                3.75,
                76500.0,
                0,
                76500.0,
                286875.0,
                0,
                286875.0,
            ]
        )
    return rows


class TestTheTabIsReadAsTheListing:
    def test_a_tab_called_rcm_is_the_reverse_charge_listing(self):
        found = classify_sheet("RCM", sheet(REVERSE_CHARGE))
        assert found.kind is DocumentKind.REVERSE_CHARGE_PURCHASES, found.reason
        assert found.confident

    def test_a_tab_named_for_its_population_is_that_population(self):
        found = classify_sheet("Exempt purchase", sheet("Exempt", "Exempt", "Exempt"))
        assert found.kind is DocumentKind.EXEMPT_PURCHASES, found.reason
        assert found.confident

    def test_the_register_s_word_inside_the_listing_s_name_is_the_listing_s(self):
        assert not _own_title("exempt purchase", "purchase", DocumentKind.PURCHASE_REGISTER)
        assert not _own_title("purchases rcm", "purchases", DocumentKind.PURCHASE_REGISTER)

    def test_where_the_register_is_also_named_on_its_own_both_are_read(self):
        title = "purchases and exempt purchases"
        assert _own_title(title, "purchases", DocumentKind.PURCHASE_REGISTER)

    def test_a_short_title_is_a_word_of_its_own(self):
        """Three letters inside a longer word are a coincidence."""
        found = classify_sheet("Arcmont purchases", sheet(STANDARD, STANDARD))
        assert found.kind is DocumentKind.PURCHASE_REGISTER, found.reason

    def test_a_deposits_tab_is_not_a_little_bit_point_of_sale(self):
        rows = [["Date", "Description", "Amount"], ["2025-04-01", "Transfer", 100]]
        assert DocumentKind.POS_REPORT not in _score_sheet("Bank Deposits", rows)

    def test_a_short_title_against_a_number_is_still_a_title(self):
        rows = [["Account Code", "Account Name", "Debit", "Credit"], ["1100", "Bank", 100, 0]]
        assert 'titled "tb"' in _score_sheet("TB2025", rows)[DocumentKind.TRIAL_BALANCE][1]


class TestWhatTheColumnSaysOnEveryLine:
    def test_an_unnamed_sheet_of_one_listing_s_treatment_is_put_to_the_auditor(self):
        found = classify_sheet("Sheet1", sheet(REVERSE_CHARGE, REVERSE_CHARGE))
        assert found.kind is None
        offered = {kind for kind, _ in found.alternatives}
        assert {DocumentKind.REVERSE_CHARGE_PURCHASES, DocumentKind.PURCHASE_REGISTER} <= offered
        assert REVERSE_CHARGE in found.reason

    def test_a_few_lines_of_it_move_nothing(self):
        found = classify_sheet("Sheet1", sheet(STANDARD, REVERSE_CHARGE, STANDARD, STANDARD))
        assert found.kind is DocumentKind.PURCHASE_REGISTER, found.reason

    def test_a_treatment_that_reverses_the_word_is_not_it(self):
        scores = _score_sheet("Sheet1", sheet("Non-exempt", "Non-exempt"))
        assert DocumentKind.EXEMPT_PURCHASES not in scores

    def test_a_column_most_lines_leave_empty_does_not_speak_for_the_sheet(self):
        scores = _score_sheet("Sheet1", sheet("Exempt", "", "", ""))
        assert DocumentKind.EXEMPT_PURCHASES not in scores

    def test_the_arabic_treatment_is_read_as_well(self):
        scores = _score_sheet("Sheet1", sheet("مشتريات معفاة", "مشتريات معفاة"))
        assert DocumentKind.EXEMPT_PURCHASES in scores


class TestATableReadByItsHeadingsHasATitleAboveIt:
    TB = [
        ["AA Company"],
        ["Trial Balance for the period from April 25 to June 25"],
        ["Description", "Account Name", "Currency", "Opening Balance", "Debit", "Credit", "Closing Balance"],
        ["Bank Balances", "Current Account", "SAR", 47288320.17, -37949412.20, 0, 9338907.97],
        ["Project cost", "CWIP", "SAR", 1811677789.74, 289998022.36, 0, 2101675812.10],
    ]

    def test_an_account_name_is_not_the_title(self):
        title = _title_text("TB", self.TB)
        assert "trial balance" in title
        assert "bank" not in title

    def test_the_trial_balance_is_read_as_one(self):
        found = classify_sheet("TB", self.TB)
        assert found.kind is DocumentKind.TRIAL_BALANCE, found.reason

    def test_a_title_naming_two_headings_in_one_cell_is_still_a_title(self):
        rows = [
            ["Trial balance - opening balance and closing balance"],
            ["Account Code", "Account Name", "Debit", "Credit"],
            ["1100", "Bank", 100, 0],
        ]
        assert "trial balance" in _title_text("Sheet1", rows)


class TestTheArabicVocabularyIsFoldedLikeTheSheet:
    ROWS = [["رقم الحساب", "اسم الحساب", "مدين", "دائن"], ["1100", "البنك", 100, 0]]

    @pytest.mark.parametrize("word", ["ميزان المراجعة", "دائن", "الحركة"])
    def test_a_word_carrying_a_folded_letter_matches_itself(self, word):
        from app.ingest.classify import _spans

        assert _spans(normalise_header(word), word)

    def test_a_trial_balance_titled_in_arabic_is_titled(self):
        reason = _score_sheet("ميزان المراجعة", self.ROWS)[DocumentKind.TRIAL_BALANCE][1]
        assert "titled" in reason

    def test_its_credit_column_counts(self):
        reason = _score_sheet("Sheet1", self.ROWS)[DocumentKind.TRIAL_BALANCE][1]
        assert reason.startswith("4 of 5")


class TestSheetsThatShareNoTreatment:
    def test_months_of_one_register_share_their_rate(self):
        months = [{"standard": "Standard"}, {"standard": "Standard", "exempt": "Exempt"}]
        assert treatments_apart(months) == {}

    def test_a_listing_beside_its_register_stands_apart(self):
        sources = [{"standard": "Standard"}, {"standard": "Standard"}, {"rc": REVERSE_CHARGE}]
        assert treatments_apart(sources) == {2: (REVERSE_CHARGE,)}

    def test_two_sheets_with_nothing_in_common_are_both_named(self):
        assert treatments_apart([{"standard": "Standard"}, {"exempt": "Exempt"}]) == {
            0: ("Standard",),
            1: ("Exempt",),
        }

    def test_a_sheet_with_no_treatment_says_nothing_either_way(self):
        assert treatments_apart([{"standard": "Standard"}, {}]) == {}
        assert treatments_apart([{"standard": "Standard"}, {}, {"exempt": "Exempt"}]) == {
            0: ("Standard",),
            2: ("Exempt",),
        }


def _book(**sheets: list[list[object]]) -> bytes:
    book = Workbook()
    book.remove(book.active)
    for title, rows in sheets.items():
        tab = book.create_sheet(title)
        for row in rows:
            tab.append(row)
    buffer = BytesIO()
    book.save(buffer)
    return buffer.getvalue()


@pytest.mark.anyio
async def test_the_sheet_says_so_on_the_case(client, case_id):
    """Both sheets filed as the purchase register: read as one, and said."""
    data = _book(Purchases=sheet(STANDARD, STANDARD, STANDARD), Services=sheet(REVERSE_CHARGE))
    response = await client.post(
        f"/api/cases/{case_id}/investigation/documents",
        data={"document_kind": "PURCHASE_REGISTER"},
        files=[("files", ("purchases.xlsx", data, XLSX))],
    )
    assert response.status_code == 201, response.text
    swept = (
        await client.post(f"/api/cases/{case_id}/investigation/documents/sheets/confirm", json={})
    ).json()
    for held in swept["needs_attention"]:
        named = await client.patch(
            f"/api/cases/{case_id}/investigation/documents/sheets/{held['id']}",
            json={"document_kind": "PURCHASE_REGISTER", "override_reason": "Sent as one register."},
        )
        assert named.status_code == 200, named.text

    summary = (await client.get(f"/api/cases/{case_id}/investigation/summary")).json()
    slot = next(s for s in summary["pack"] if s["document_kind"] == "PURCHASE_REGISTER")
    by_name = {s["sheet_name"]: s for s in slot["sheets"]}
    assert set(by_name) == {"Purchases", "Services"}
    assert by_name["Services"]["treatments_apart"] == [REVERSE_CHARGE]
    assert by_name["Purchases"]["treatments_apart"] == [STANDARD]
    assert slot["invoice_count"] == 4, "read into one population all the same"
