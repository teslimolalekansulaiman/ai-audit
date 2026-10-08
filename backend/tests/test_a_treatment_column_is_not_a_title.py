"""A column that quotes the return is still a column.

Accounting systems name their tax-rate codes after the boxes those codes feed.
A purchase listing arrived whose every line read "Imports subject to VAT
accounted for through reverse charge mechanism (15%)" in a column headed TAX
Rate Code, which is the wording of box 9, and the classifier read that column
twice over - once as the sheet's title and once as a form's box labels.

As a title, because the title was taken to be the sheet name plus whatever was
written in the first six rows, and the second row of a table is inside six. The
word "imports" in one data cell is worth a quarter of the score, which is
exactly the margin at which two readings are declared to be in conflict: the
file read as the taxpayer's own import listing at 0.97, and dropped on the slot
an auditor had chosen for it, it was held as contradicting them and never
reached a dataset.

As a form, because a return is recognised by box labels running down a column
and the density test that was meant to separate a return from a register
counted any row with a box label in its first two cells. Every row of this file
has one, so the share was total and the register scored 0.95 as a VAT return.
An ordinary purchase register from the same system was already unclassifiable
before any of this was added.

Neither is a vocabulary problem, and no list of words fixes either: the cells
contain the right words. A title is written once and a column repeats; a box is
a label with a figure or two beside it and an invoice line is seventeen
columns. Both tests are shape, and shape is what a taxpayer cannot word their
way around.

What a column says on every line is a different matter, and is now read as
what it is - content, not a title. A sheet whose every line is reverse-charged
is a population of reverse charges; it may be the listing, or a purchase
register for a period in which every purchase came from abroad, and the sheet
cannot say which. So it is no longer read confidently as the register: both
readings are put to the auditor. A few marked lines among standard ones still
move nothing.
"""

from __future__ import annotations

import pytest

from app.domain.documents import DocumentKind
from app.ingest.classify import classify_sheet

#: The listing that exposed it, as the shape rather than the file: identifying
#: columns, a treatment code, then every money column twice.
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

#: Three tax-rate codes, each written the way the return writes the box it
#: feeds. Quoted because that is the point: they are not approximations of the
#: box wording, they are the box wording.
REVERSE_CHARGE = "Imports subject to VAT accounted for through reverse charge mechanism (15%)"
EXEMPT = "Exempt purchases (0%)"
STANDARD = "Standard rated domestic purchases (15%)"


def sheet(code: str, lines: int, *, marked: dict[int, str] | None = None) -> list[list[object]]:
    rows: list[list[object]] = [list(HEADER)]
    for index in range(lines):
        rows.append(
            [
                "Payable",
                (marked or {}).get(index, code),
                f"Supplier {index}",
                "Report submission",
                f"HR0786{index:03d}",
                "2025-03-26",
                "UK",
                "GB 570039752",
                0,
                "USD",
                3.75,
                76500.0,
                "-",
                76500.0,
                286875.0,
                "-",
                286875.0,
            ]
        )
    return rows


#: A return: box labels down a column, a figure beside each.
RETURN = [
    ["VAT Return", None],
    ["Standard rated sales", 100000.0],
    ["Zero rated domestic sales", 0.0],
    ["Exports", 50000.0],
    ["Exempt sales", 0.0],
    ["Total sales", 150000.0],
    ["Standard rated domestic purchases", 80000.0],
    ["Exempt purchases", 20000.0],
    ["Total purchases", 100000.0],
    ["Net VAT due", 7500.0],
]


class TestATreatmentColumnIsNotATitle:
    @pytest.mark.parametrize("lines", [1, 20], ids=["one line", "twenty lines"])
    def test_a_listing_reads_as_the_register_it_is_shaped_like(self, lines):
        """Whatever box its tax-rate code quotes, and however few lines it has."""
        found = classify_sheet("Sheet1", sheet(STANDARD, lines))

        assert found.kind is DocumentKind.PURCHASE_REGISTER, found.reason

    @pytest.mark.parametrize(
        ("code", "listing"),
        [(REVERSE_CHARGE, DocumentKind.REVERSE_CHARGE_PURCHASES), (EXEMPT, DocumentKind.EXEMPT_PURCHASES)],
        ids=["reverse", "exempt"],
    )
    @pytest.mark.parametrize("lines", [1, 20], ids=["one line", "twenty lines"])
    def test_one_listing_s_treatment_on_every_line_is_put_to_the_auditor(self, code, listing, lines):
        """Not the register on its own any more, and not the listing either: the
        sheet cannot say which, so the auditor is asked, and told why."""
        found = classify_sheet("Sheet1", sheet(code, lines))

        assert found.kind is None, found.reason
        assert listing in {kind for kind, _ in found.alternatives}
        assert f'every line\'s treatment reads "{code}"' in found.reason

    def test_the_word_in_a_data_cell_no_longer_names_the_direction(self):
        """ "Imports subject to VAT..." is a treatment, not a sheet called
        imports, and the import listing was claiming it."""
        found = classify_sheet("Sheet1", sheet(REVERSE_CHARGE, 20))

        assert found.kind is not DocumentKind.TAXPAYER_IMPORTS
        assert DocumentKind.TAXPAYER_IMPORTS not in {kind for kind, _ in found.alternatives}
        assert 'titled "imports"' not in (found.reason or "")

    @pytest.mark.parametrize("code", [REVERSE_CHARGE, EXEMPT], ids=["reverse", "exempt"])
    def test_a_few_marked_lines_do_not_reclassify_the_register_they_sit_in(self, code):
        """The input-tax population is the one place these lines also live, and
        three of them among fifty used to make the whole file unclassifiable -
        or, on an unnamed tab, confidently the listing."""
        found = classify_sheet("Sheet1", sheet(STANDARD, 50, marked={2: code, 16: code, 32: code}))

        assert found.kind is DocumentKind.PURCHASE_REGISTER, found.reason

    def test_a_tab_somebody_named_is_still_read(self):
        """What a title always was. Removing the data rows from it does not
        remove the sheet name, and a sheet called by its population is read as
        that population - its name and every line of it say the same thing."""
        found = classify_sheet("Exempt Purchases", sheet(EXEMPT, 20))

        assert found.kind is DocumentKind.EXEMPT_PURCHASES, found.reason
        assert "exempt purchases" in (found.reason or "")

    def test_a_block_above_the_table_is_still_a_title(self):
        """The rows a title really sits in, and the reason the scan is not
        simply deleted. A statement writes its bank and its account number
        above its table, and those rows are read exactly as before."""
        from app.ingest.classify import _score_sheet

        above = [["Bank Statement - Al Rajhi"], ["Account number 123456"], []]
        rows = [*above, *sheet(STANDARD, 5)]

        with_title = _score_sheet("Sheet1", rows)[DocumentKind.BANK_STATEMENT][0]
        without = _score_sheet("Sheet1", sheet(STANDARD, 5))[DocumentKind.BANK_STATEMENT][0]

        assert with_title > without


class TestAReturnIsAFormNotATable:
    @pytest.mark.parametrize(
        "code", [REVERSE_CHARGE, EXEMPT, STANDARD], ids=["reverse", "exempt", "standard"]
    )
    def test_a_register_quoting_box_labels_does_not_read_as_a_return(self, code):
        """Seventeen columns is a table whatever one of its cells says."""
        from app.ingest.classify import _score_sheet

        assert DocumentKind.VAT_RETURN not in _score_sheet("Sheet1", sheet(code, 20))

    def test_a_return_still_reads_as_one(self):
        """The shape test has to leave the thing it is about alone."""
        found = classify_sheet("Return", RETURN)

        assert found.kind is DocumentKind.VAT_RETURN

    def test_a_row_is_counted_by_how_wide_it_is_before_what_it_says(self):
        """Stated directly, because the density test cannot do it: once every
        row carries a box label the share is one, and a share of one passes."""
        from app.ingest.classify import FORM_WIDTH

        assert FORM_WIDTH < len(HEADER)


class TestTheHeaderRowIsFoundForAListingToo:
    @pytest.mark.parametrize(
        "kind",
        [DocumentKind.TAXPAYER_EXPORTS, DocumentKind.EXEMPT_PURCHASES],
        ids=lambda k: k.value,
    )
    def test_a_listing_does_not_count_its_header_as_a_line(self, kind):
        """A listing is a register with a filter applied and its header row is
        found the same way. Searched for header concepts instead, it had none,
        and a sheet with no header row has every row counted as data - so a
        listing of eight invoices reported nine lines on its card."""
        from app.ingest.classify import _TRADE_LISTINGS
        from app.ingest.mapping import find_header_row

        rows = sheet(STANDARD, 8)

        assert find_header_row(rows, _TRADE_LISTINGS[kind]) == 0

    def test_the_count_on_the_card_is_the_count_of_invoices(self):
        found = classify_sheet("Sheet1", sheet(REVERSE_CHARGE, 8))

        assert found.header_row == 0
        assert found.data_rows == 8
