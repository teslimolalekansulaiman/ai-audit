"""Reading a sheet whose headings are in Arabic.

Four things had to be true before a real bank statement in Arabic could be read
at all, and none of them was about that bank.

The normaliser lowercased and stripped accents, which is this operation for
Latin text and nothing at all for Arabic - so فتره and فترة, العمليه and
العملية, الاجمالي and الإجمالي were three pairs of different strings, and the
second of each went unmapped.

Containment counted a single character as evidence. A serial column headed م is
inside مدين, inside العملية, and inside most of the vocabulary; it scored 0.88
for the transaction date and 0.88 for the debit column, tied with the real debit
column, and left both unbound.

The vocabulary knew one spelling of "date" and one of "description". A statement
that heads them تاريخها and وصف العملية had neither.

And the mapper never looked at a value. A bank that declares a description
column and fills it on none of its rows, while the narrative sits in the column
beside it, got a population of blank narratives that every semantic check would
then read and find nothing in.
"""

from decimal import Decimal
from io import BytesIO

import pytest
from openpyxl import Workbook

from app.domain.documents import DocumentKind
from app.ingest.mapper import (
    CONFIDENT,
    SHORTEST_CONTAINMENT,
    fold,
    map_headers,
    normalise_header,
    score,
)
from app.ingest.statements import parse_bank_statement

#: The header row of a real statement, as one worked example. Nothing below is
#: keyed to this bank: the vocabulary it exercises is generated from head nouns
#: and the two scorer fixes are about string length and orthography.
ARABIC_STATEMENT_HEADER = [
    "م",
    "وصف العملية",
    "مرجعها",
    "تاريخها",
    "تاريخ الاستحقاق",
    "العملة",
    "المدين",
    "الدائن",
    "الرصيد",
    "معلومات العملية",
    "Transaction code",
]


def _statement_book(opening: Decimal, movements: list[tuple[str, Decimal, Decimal]]) -> bytes:
    """A statement in the shape Arabic bank exports actually arrive in.

    A title block of its own above the headings, the headings partway down the
    sheet, an opening-balance line that is not a transaction, and a description
    column the bank declares and never fills.
    """
    book = Workbook()
    book.remove(book.active)
    sheet = book.create_sheet("Sheet1")
    for _ in range(6):
        sheet.append([])
    sheet.append(["", "أسم البنك", "BANK EXAMPLE"])
    sheet.append(["", "رقم الحساب", "-"])
    sheet.append(["", "فتره الكشف", "من", "2024/01/01", "إلى", "2024/03/31"])
    sheet.append([])
    sheet.append(["", *ARABIC_STATEMENT_HEADER])
    sheet.append(["", "الرصيد بدايه فتره الكشف", "", "", "", "", "", str(opening)])

    balance = opening
    for index, (day, out, into) in enumerate(movements, start=1):
        balance = balance - out + into
        sheet.append(
            [
                "",
                str(index),
                "",  # the declared description column, left empty as the bank leaves it
                f"REF{index:04d}",
                day,
                day,
                "SAR",
                f"-{out}" if out else "",
                str(into) if into else "",
                str(balance),
                f"تحويل داخلي لغرض سداد فواتير رقم {index}",
                "TRF",
            ]
        )
    buffer = BytesIO()
    book.save(buffer)
    return buffer.getvalue()


MOVEMENTS = [
    ("01/01/2024", Decimal("0"), Decimal("5000000")),
    ("01/01/2024", Decimal("3761121"), Decimal("0")),
    ("03/01/2024", Decimal("0"), Decimal("2949000")),
    ("15/02/2024", Decimal("1238879"), Decimal("0")),
    ("26/03/2024", Decimal("0"), Decimal("2000000")),
]


class TestOrthographyIsNotMeaning:
    """Arabic spells one word several ways, and a heading distinguishes none of them."""

    @pytest.mark.parametrize(
        ("one", "other"),
        (
            ("فتره", "فترة"),  # ta marbuta written as ha
            ("العمليه", "العملية"),
            ("الاجمالي", "الإجمالي"),  # hamza on the alif, or not
            ("إجمالي", "اجمالي"),
            ("مصطفى", "مصطفي"),  # alif maqsura
            ("الـرصيد", "الرصيد"),  # tatweel, used to stretch a word in print
            ("الرَصيد", "الرصيد"),  # short vowels
        ),
    )
    def test_two_spellings_of_one_heading_are_one_heading(self, one, other):
        assert normalise_header(one) == normalise_header(other)

    def test_the_alias_is_folded_too(self):
        """Folding one side and not the other is what made the spellings miss.

        The schemas are literals an author types in ordinary orthography; the
        header has been through the normaliser. They have to meet in the same
        shape or the fold achieves nothing.
        """
        assert score(normalise_header("فتره الكشف"), "فترة الكشف") == 1.0

    def test_latin_text_is_untouched(self):
        assert fold("net amount") == "net amount"
        assert normalise_header("3. Net Amount (SAR)") == "net amount"


class TestOverlapNeedsEnoughOfIt:
    """One or two characters shared with a longer word is a coincidence."""

    def test_a_one_letter_column_does_not_claim_a_field(self):
        assert score(normalise_header("م"), "مدين") < CONFIDENT
        assert score(normalise_header("م"), "تاريخ العملية") < CONFIDENT

    def test_the_containment_this_branch_exists_for_still_works(self):
        assert score(normalise_header("المدين"), "مدين") >= CONFIDENT
        assert score(normalise_header("الدائن"), "دائن") >= CONFIDENT
        assert score(normalise_header("Total Amount"), "total") >= CONFIDENT

    def test_the_floor_is_about_length_and_not_about_arabic(self):
        assert SHORTEST_CONTAINMENT >= 3
        assert score(normalise_header("S"), "sales") < CONFIDENT
        assert score(normalise_header("#"), "invoice number") < CONFIDENT


class TestTheWordsForADateAndADescription:
    def test_a_statement_that_names_them_its_own_way_is_read(self):
        # Column 1 is the description the bank declares and never fills, so the
        # body is what separates it from the column holding the narrative.
        mapping = map_headers(
            ARABIC_STATEMENT_HEADER,
            DocumentKind.BANK_STATEMENT,
            filled=frozenset({0, 2, 3, 4, 5, 6, 7, 8, 9, 10}),
        )
        assert not mapping.unresolved_required
        bound = {b.field: b.header for b in mapping.bindings if b.bound}
        assert bound["description"] == "معلومات العملية"
        assert bound["transaction_date"] == "تاريخها"
        assert bound["withdrawal_amount"] == "المدين"
        assert bound["deposit_amount"] == "الدائن"
        assert bound["running_balance"] == "الرصيد"

    @pytest.mark.parametrize("heading", ("تاريخها", "تاريخ العملية", "التاريخ", "تاريخ القيد"))
    def test_a_register_reads_the_same_words(self, heading):
        """The vocabulary is the schema's, not one document type's."""
        headers = [
            heading,
            "رقم الفاتورة",
            "اسم العميل",
            "المبلغ قبل الضريبة",
            "ضريبة القيمة المضافة",
            "الإجمالي شامل الضريبة",
        ]
        mapping = map_headers(headers, DocumentKind.SALES_REGISTER)
        bound = {b.field: b.header for b in mapping.bindings if b.bound}
        assert bound.get("invoice_date") == heading


class TestTheWordForNet:
    """The English half of the vocabulary had "net" from the start; Arabic did not.

    A purchase register headed its net column الصافى and the column went
    unmapped. The spelling was never the gap - ى already folds to ي - the word
    itself was missing, so every register writing "net" in Arabic was asked
    about a column it had named plainly.
    """

    @pytest.mark.parametrize(
        "heading", ("الصافى", "الصافي", "صافي", "صافي المبلغ", "المبلغ الصافي", "القيمة الصافية")
    )
    @pytest.mark.parametrize("kind", (DocumentKind.PURCHASE_REGISTER, DocumentKind.SALES_REGISTER))
    def test_a_net_column_named_in_arabic_is_the_net(self, heading, kind):
        headers = ["رقم الفاتورة", "التاريخ", "الاسم", heading, "الضريبة", "الإجمالي"]
        bound = {b.field: b.header for b in map_headers(headers, kind).bindings if b.bound}
        assert bound.get("net_consideration") == heading

    def test_net_of_the_tax_is_still_the_tax_when_the_net_has_its_own_column(self):
        """Adding the word does not let it take a column that names the VAT.

        "صافي الضريبة" carries both words. Beside a column that is the net
        exactly, the net is placed first and the tax keeps its own column - the
        same order English has always had for "Net" beside "Net VAT".
        """
        headers = ["رقم الفاتورة", "التاريخ", "المورد", "صافي المبلغ", "صافي الضريبة", "الإجمالي"]
        mapping = map_headers(headers, DocumentKind.PURCHASE_REGISTER)
        bound = {b.field: b.header for b in mapping.bindings if b.bound}
        assert bound["net_consideration"] == "صافي المبلغ"
        assert bound["input_vat"] == "صافي الضريبة"


class TestTheFileBreaksTheTie:
    """The mapper sees headings and never values, which is usually right."""

    def _headers(self):
        return ["تاريخها", "وصف العملية", "معلومات العملية", "المدين", "الدائن"]

    def test_a_column_the_file_never_fills_loses_to_one_it_does(self):
        # Column 1 is declared and empty; column 2 carries the narrative.
        filled = frozenset({0, 2, 3, 4})
        mapping = map_headers(self._headers(), DocumentKind.BANK_STATEMENT, filled=filled)
        bound = {b.field: b.header for b in mapping.bindings if b.bound}
        assert bound["description"] == "معلومات العملية"
        assert not mapping.ambiguous, "the file settled it, so nobody needed to be asked"

    def test_without_the_body_the_headings_decide_as_they_always_did(self):
        mapping = map_headers(self._headers(), DocumentKind.BANK_STATEMENT)
        assert [b.field for b in mapping.ambiguous] == ["description"]

    def test_a_stronger_heading_is_not_overturned_by_a_weaker_filled_column(self):
        """Being populated is weaker evidence than being named. Only a tie.

        A register may carry a supply-category column that is legitimately
        blank all the way down, beside some column that reads faintly as one.
        Moving the field onto the faint one would be worse than reading a blank.
        """
        headers = [
            "invoice number",
            "invoice date",
            "customer name",
            "net amount",
            "vat amount",
            "total",
            "supply category",
            "type",
        ]
        mapping = map_headers(headers, DocumentKind.SALES_REGISTER, filled=frozenset({0, 1, 2, 3, 4, 5, 7}))
        bound = {b.field: b.header for b in mapping.bindings if b.bound}
        assert bound["supply_category"] == "supply category"

    def test_an_empty_column_still_binds_when_nothing_else_reads_as_the_field(self):
        headers = [
            "invoice number",
            "invoice date",
            "customer name",
            "net amount",
            "vat amount",
            "total",
            "supply category",
        ]
        mapping = map_headers(headers, DocumentKind.SALES_REGISTER, filled=frozenset({0, 1, 2, 3, 4, 5}))
        bound = {b.field: b.header for b in mapping.bindings if b.bound}
        assert bound["supply_category"] == "supply category"


class TestTheWholeStatement:
    def test_it_parses_and_the_balance_walks(self):
        opening = Decimal("383.25")
        data = _statement_book(opening, MOVEMENTS)
        parsed = parse_bank_statement(data, "Sheet1")

        assert parsed.error is None
        assert len(parsed.lines) == len(MOVEMENTS)
        walk = opening + parsed.total_deposits - parsed.total_withdrawals
        assert walk == parsed.lines[-1].running_balance

    def test_the_narrative_the_bank_actually_wrote_is_the_one_that_is_read(self):
        parsed = parse_bank_statement(_statement_book(Decimal("383.25"), MOVEMENTS), "Sheet1")
        assert all((line.description or "").strip() for line in parsed.lines)
        assert "تحويل داخلي" in parsed.lines[0].description

    def test_the_opening_balance_line_is_not_a_transaction(self):
        parsed = parse_bank_statement(_statement_book(Decimal("383.25"), MOVEMENTS), "Sheet1")
        assert parsed.skipped, "the balance line was recorded as skipped, not read as a movement"
        assert len(parsed.lines) == len(MOVEMENTS)
