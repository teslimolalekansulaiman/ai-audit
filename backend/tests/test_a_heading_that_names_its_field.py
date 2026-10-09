"""What a heading has to say before it is read as a field.

A pack sent one file per sheet put two questions to the auditor that its own
headings answered, and five that nobody needed asking.

The trial balance was headed "Description" and "Account Name". Both are words
for the account's name, and both read as it exactly, so the file stopped on the
question of which - though one of the two is headed with the field's own name
and the other with the word every register and statement also heads its
narrative with. Behind that question stood two more: "Account Name" reads
loosely as an account code and an account type, so both were asked about too,
where the name taking its column would have left neither anything to ask.

And every purchase listing carrying the supplier's country was asked whether
"Country" was the ledger account, because the two words share five letters; a
customs extract was asked whether "import Type" was the importer's VAT number
and "TIN Cont" the country of origin. Each card had read its file correctly,
and each showed it was waiting on the auditor.

Two rules, neither about these files nor any language. Of two headings that
read as a field exactly, one that only this field answers to wins over one that
every kind of document uses for something - unless one heading is the other
with a word added, which may name a different thing. And letters in common
between words that are not the same word are not a match: below a typo's
similarity, a heading has to share a word with the alias to be offered at all.
"""

import io

import pytest
from openpyxl import Workbook

from app.domain.documents import DocumentKind
from app.ingest.mapper import TYPO, map_headers, score
from app.ingest.statements import parse_trial_balance

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

#: A chart with no codes, its account named twice: what it is, and the ledger
#: account it sits under - eight lines under one of them.
CHART = [
    ["AA Company", None, None, None, None, None, None],
    ["Trial Balance for the period", None, None, None, None, None, None],
    ["Description", "Account Name", "Currency", "Opening Balance", "Debit", "Credit", "Closing Balance"],
    ["Bank Balances", "Current Account", "SAR", 5000, -1000, 0, 4000],
    ["Project cost", "CWIP", "SAR", 9000, 3000, 0, 12000],
    ["Interest expense", "CWIP", "SAR", 1000, 500, 0, 1500],
    ["Bank Charges", "CWIP", "SAR", 0, 100, 0, 100],
    ["Loan", "Shareholders Loan", "SAR", -15000, 0, 2600, -17600],
]

#: A purchase listing's headings, as one ERP writes them.
LISTING = [
    "Application Name",
    "TAX Rate Code",
    "Supplier Name",
    "Description of the service",
    "Invoice No.",
    "Invoice Date",
    "Country",
    "VAT Number",
    "Tax Rate",
    "Line Amount (SAR)",
    "VAT (SAR)",
    "Invoice Amount (SAR)",
]

#: The authority's customs VAT extract.
EXTRACT = [
    "DEC TN Number",
    "DEC Type code",
    "TIN Cont",
    "import Type",
    "IMPORT BUSS ID",
    "Import Branch ID",
    "Import Name",
    "Currency",
    "Hijri Paydate",
    "Gregorian Date",
    "VAT Amount",
    "Total Expected VAT amount",
]


def book(rows: list[list]) -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Sheet1"
    for row in rows:
        sheet.append(row)
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def asked(mapping) -> list[str]:
    return [binding.field for binding in mapping.bindings if binding.resolution.value == "AMBIGUOUS"]


def bound(mapping) -> dict[str, str]:
    return {binding.field: binding.header for binding in mapping.bindings if binding.bound}


class TestAHeadingOnlyTheFieldAnswersTo:
    def test_wins_an_exact_tie_with_one_every_document_uses(self):
        mapping = map_headers(CHART[2], DocumentKind.TRIAL_BALANCE)

        assert bound(mapping)["account_name"] == "Account Name"

    def test_and_leaves_nothing_behind_it_to_ask(self):
        """The code and the type read only "Account Name", which the name took."""
        mapping = map_headers(CHART[2], DocumentKind.TRIAL_BALANCE)

        assert asked(mapping) == []
        assert mapping.unresolved_required == ()

    def test_a_heading_with_a_word_added_is_still_asked_about(self):
        """A value date is not the date of the transaction: the word added can
        name another thing, and only the auditor can say whether it does."""
        headers = ["Date", "Value Date", "Narrative", "Debit", "Credit", "Balance"]
        mapping = map_headers(headers, DocumentKind.BANK_STATEMENT)

        assert "transaction_date" in asked(mapping)

    def test_two_headings_every_document_uses_are_still_asked_about(self):
        headers = ["Invoice No", "Date", "Supplier Name", "Net", "VAT", "Tax Amount", "Total"]
        mapping = map_headers(headers, DocumentKind.PURCHASE_REGISTER)

        assert "input_vat" in asked(mapping)

    def test_the_same_in_arabic(self):
        headers = ["البيان", "اسم الحساب", "مدين", "دائن"]
        mapping = map_headers(headers, DocumentKind.TRIAL_BALANCE)

        assert bound(mapping)["account_name"] == "اسم الحساب"


class TestTheChartWithoutCodes:
    def test_reads_every_account(self):
        parsed = parse_trial_balance(book(CHART), "Sheet1")

        assert parsed.error is None
        assert len(parsed.accounts) == 5

    def test_and_tells_the_accounts_of_one_name_apart_by_the_other_column(self):
        parsed = parse_trial_balance(book(CHART), "Sheet1")
        identities = [account.gl_account_code for account in parsed.accounts]

        assert "Interest expense / CWIP" in identities
        assert "Bank Charges / CWIP" in identities
        assert len(set(identities)) == len(identities)

    @pytest.mark.asyncio
    async def test_through_the_upload_it_is_filed_and_read(self, client, case_id):
        response = await client.post(
            f"/api/cases/{case_id}/investigation/documents",
            data={"document_kind": "TRIAL_BALANCE"},
            files=[("files", ("tb.xlsx", book(CHART), XLSX))],
        )
        assert response.status_code == 201, response.text
        summary = (await client.get(f"/api/cases/{case_id}/investigation/summary")).json()
        card = next(slot for slot in summary["pack"] if slot["document_kind"] == "TRIAL_BALANCE")

        assert card["status"] == "VALIDATED"
        assert card["invoice_count"] == 5
        assert [sheet["columns_open"] for sheet in card["sheets"]] == [False]


class TestLettersInCommonAreNotAMatch:
    @pytest.mark.parametrize(
        ("heading", "alias"),
        [("country", "account"), ("import type", "importer trn"), ("tin cont", "origin country")],
    )
    def test_two_different_words_do_not_read_as_each_other(self, heading, alias):
        assert score(heading, alias) == 0.0

    def test_a_misspelling_of_the_same_word_still_reads(self):
        assert score("desciption", "description") >= TYPO

    def test_a_heading_sharing_a_word_with_the_alias_is_unaffected(self):
        """ "VAT Amt" says "vat"; what it abbreviates is left to the score."""
        assert score("vat amt", "vat amount") > 0.6

    def test_a_listing_is_not_asked_about_its_country_column(self):
        mapping = map_headers(LISTING, DocumentKind.PURCHASE_REGISTER)

        assert asked(mapping) == []
        assert mapping.complete

    def test_nor_a_customs_extract_about_its_codes(self):
        mapping = map_headers(EXTRACT, DocumentKind.CUSTOMS_IMPORT)

        assert "trader_vatin" not in asked(mapping)
        assert "origin_country" not in asked(mapping)
