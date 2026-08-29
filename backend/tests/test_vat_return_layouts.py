"""A return is read by what its columns mean, never by where they are.

No two returns are laid out alike. The label starts in whatever column the
preparer began typing in, a blank spacer sits between the amount and the VAT on
one form and not on the next, and the whole thing may be written in Arabic. The
box number is the one identifier that survives all of it.

The failure these guard against is not a parse error. It is a return read from
the wrong column, which produces figures that are confident, wrong, and
reconciled against the registers as if they were declared.
"""

from decimal import Decimal
from io import BytesIO

import pytest
from openpyxl import Workbook

from app.ingest.returns import parse_vat_return

#: The Arabic wordings a return filed in Arabic carries, box by box. Written
#: out rather than transliterated: matching them is the point.
AR = {
    "1.1": "المبيعات الخاضعة للنسبة الأساسية (15%)",
    "1": "المبيعات المتعلقة بمنصة اعتماد (جهات حكومية)",
    "1.2": "المبيعات الخاضعة للنسبة الأساسية (5%)",
    "6": "إجمالي المبيعات",
    "7.1": "المشتريات الخاضعة للنسبة الأساسية (15%)",
    "12": "إجمالي المشتريات",
    "16": "صافي الضريبة المستحقة (أو المستردة)"
}


def build(rows, *, label_col, number_col, amount_col, vat_col, adjustment_col=None, header=True):
    """A return laid out at the column positions asked for.

    Columns are 0-based. Everything between them is left empty, which is what a
    real return does and what makes reading by position unsafe.
    """
    workbook = Workbook()
    sheet = workbook.active
    if header:
        sheet.cell(1, amount_col + 1, "Applied Amount")
        if adjustment_col is not None:
            sheet.cell(1, adjustment_col + 1, "Adjustment")
        sheet.cell(1, vat_col + 1, "VAT amount")
    for index, (code, label, amount, vat) in enumerate(rows, start=3):
        sheet.cell(index, label_col + 1, label)
        sheet.cell(index, number_col + 1, code)
        if amount is not None:
            sheet.cell(index, amount_col + 1, amount)
        if adjustment_col is not None:
            sheet.cell(index, adjustment_col + 1, 0)
        if vat is not None:
            sheet.cell(index, vat_col + 1, vat)
    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


ENGLISH_ROWS = [
    ("1.1", "Standard rate sales %15", 1565217.4, 234782.61),
    ("1.2", "Standard rate sales %5", 0, 0),
    ("1.3", "Government Supplies Sales Subject to VAT standard rate (15%)", 0, 0),
    ("2", "Private Healthcare / Private Education", 0, None),
    ("3", "Zero rated sales", 0, None),
    ("4", "Exports", 0, None),
    ("5", "Exempt Sales", 0, None),
    ("6", "Total sales", 1565217.4, 234782.61),
    ("7.1", "Standard rate Domestic Purchase %15", 3024997.04, 453749.56),
    ("10", "zero rated purchases", 0, None),
    ("11", "exempted purchases", 0, None),
    ("12", "Total purchases", 3024997.04, 453749.56),
    ("16", "Net VAT due (or reclaimed)", None, -218966.95),
]


class TestTheColumnsAreFound:
    def test_a_leading_blank_column_does_not_hide_the_labels(self):
        """The label is in B, not A. Assuming A reads an empty return."""
        data = build(ENGLISH_ROWS, label_col=1, number_col=2, amount_col=3, vat_col=6, adjustment_col=4)

        parsed = parse_vat_return(data)

        assert parsed.error is None
        assert parsed.label_column == 1
        assert parsed.amount("total_sales") == Decimal("1565217.40")

    def test_a_blank_column_between_the_amount_and_the_vat_is_stepped_over(self):
        """F is empty and the VAT is in G. Counting figures would read F."""
        data = build(ENGLISH_ROWS, label_col=1, number_col=2, amount_col=3, vat_col=6, adjustment_col=4)

        parsed = parse_vat_return(data)

        assert parsed.header_columns.get("vat") == 6
        assert parsed.vat("total_sales") == Decimal("234782.61")

    def test_the_same_return_moved_across_the_sheet_reads_identically(self):
        """The layout is what changes; the figures are not."""
        left = parse_vat_return(
            build(ENGLISH_ROWS, label_col=1, number_col=2, amount_col=3, vat_col=6, adjustment_col=4)
        )
        right = parse_vat_return(
            build(ENGLISH_ROWS, label_col=4, number_col=5, amount_col=8, vat_col=11, adjustment_col=9)
        )

        assert right.error is None
        assert right.label_column == 4
        for key in ("total_sales", "total_purchases", "standard_rated_sales"):
            assert left.amount(key) == right.amount(key)
            assert left.vat(key) == right.vat(key)

    def test_the_adjustment_column_is_not_read_as_the_amount(self):
        """It is a correction to the value, and sits before it on some forms."""
        data = build(ENGLISH_ROWS, label_col=1, number_col=2, amount_col=5, vat_col=7, adjustment_col=3)

        parsed = parse_vat_return(data)

        assert parsed.amount("total_sales") == Decimal("1565217.40")

    def test_the_box_number_column_is_not_read_as_a_figure(self):
        """1.1 beside 1565217.4 is a box number, not the amount."""
        data = build(ENGLISH_ROWS, label_col=1, number_col=2, amount_col=3, vat_col=6, adjustment_col=4)

        parsed = parse_vat_return(data)

        assert parsed.number_column == 2
        assert parsed.amount("standard_rated_sales") != Decimal("1.1")


class TestHowABoxIsWritten:
    @pytest.mark.parametrize(
        "label",
        [
            "Standard rate sales %15",  # rate, not rated
            "Standard rated sales",
            "STANDARD RATED SALES",
            "Standard  rated   sales",
        ],
    )
    def test_a_wording_is_matched_however_it_was_typed(self, label):
        data = build([("1", label, 100, 15)], label_col=1, number_col=9, amount_col=3, vat_col=5)

        parsed = parse_vat_return(data)

        assert "standard_rated_sales" in parsed.boxes

    def test_a_row_with_no_number_still_matches_on_its_wording(self):
        """Not every return carries the numbering column."""
        rows = [(None, label, amount, vat) for _, label, amount, vat in ENGLISH_ROWS]
        workbook = Workbook()
        sheet = workbook.active
        sheet.cell(1, 4, "Applied Amount")
        sheet.cell(1, 7, "VAT amount")
        for index, (_, label, amount, vat) in enumerate(rows, start=3):
            sheet.cell(index, 2, label)
            if amount is not None:
                sheet.cell(index, 4, amount)
            if vat is not None:
                sheet.cell(index, 7, vat)
        buffer = BytesIO()
        workbook.save(buffer)

        parsed = parse_vat_return(buffer.getvalue())

        assert parsed.number_column is None
        assert parsed.amount("total_sales") == Decimal("1565217.40")


class TestAReturnFiledInArabic:
    ARABIC_ROWS = [
        ("1.1", AR["1.1"], 2398931.61, 359839.74),
        ("1", AR["1"], 0, 0),
        ("1.2", AR["1.2"], 0, 0),
        ("6", AR["6"], 2398931.61, 359839.74),
        ("7.1", AR["7.1"], 2342337.18, 351350.58),
        ("12", AR["12"], 2342337.18, 351350.58),
        ("16", AR["16"], None, 8489.16),
    ]

    def test_it_is_read_the_same_as_an_english_one(self):
        data = build(self.ARABIC_ROWS, label_col=2, number_col=3, amount_col=5, vat_col=8, adjustment_col=7)

        parsed = parse_vat_return(data)

        assert parsed.error is None
        assert parsed.amount("total_sales") == Decimal("2398931.61")
        assert parsed.vat("total_purchases") == Decimal("351350.58")
        assert parsed.vat("net_vat_due") == Decimal("8489.16")

    def test_the_arabic_labels_are_not_taken_for_the_numbering_column(self):
        """The label column is the one holding words, in either script."""
        data = build(self.ARABIC_ROWS, label_col=2, number_col=3, amount_col=5, vat_col=8, adjustment_col=7)

        parsed = parse_vat_return(data)

        assert parsed.label_column == 2
        assert parsed.number_column == 3

    def test_arabic_indic_digits_name_the_same_boxes(self):
        """A form typed with ١.١ is numbered exactly as one typed with 1.1."""
        rows = [
            ("١.١", AR["1.1"], 2398931.61, 359839.74),
            ("٦", AR["6"], 2398931.61, 359839.74),
        ]
        data = build(rows, label_col=1, number_col=2, amount_col=4, vat_col=6)

        parsed = parse_vat_return(data)

        assert parsed.amount("standard_rated_sales") == Decimal("2398931.61")
        assert parsed.amount("total_sales") == Decimal("2398931.61")


class TestAFormThatSplitsABox:
    def test_sub_rows_are_summed_into_the_box_the_schema_holds(self):
        """1.1 at 15% and 1.2 at 5% are both box 1, and box 1 is their sum."""
        rows = [
            ("1.1", "Standard rate sales %15", 1000, 150),
            ("1.2", "Standard rate sales %5", 400, 20),
            ("1.3", "Government Supplies Sales", 600, 90),
        ]
        data = build(rows, label_col=1, number_col=2, amount_col=4, vat_col=6)

        parsed = parse_vat_return(data)

        assert parsed.amount("standard_rated_sales") == Decimal("2000")
        assert parsed.vat("standard_rated_sales") == Decimal("260")

    def test_the_summed_rows_are_recorded(self):
        """A figure built from three lines must say which three."""
        rows = [
            ("1.1", "Standard rate sales %15", 1000, 150),
            ("1.2", "Standard rate sales %5", 400, 20),
        ]
        data = build(rows, label_col=1, number_col=2, amount_col=4, vat_col=6)

        parsed = parse_vat_return(data)

        assert parsed.boxes["standard_rated_sales"].component_rows == [4]

    def test_the_government_row_is_box_one_whichever_number_it_carries(self):
        """It is 1.3 on one return and 1 on another; both are box 1."""
        as_one_three = parse_vat_return(
            build(
                [
                    ("1.1", "Standard rate sales %15", 1000, 150),
                    ("1.3", "Government Supplies Sales", 500, 75),
                ],
                label_col=1,
                number_col=2,
                amount_col=4,
                vat_col=6,
            )
        )
        as_one = parse_vat_return(
            build(
                [("1.1", "Standard rate sales %15", 1000, 150), ("1", "Government Supplies Sales", 500, 75)],
                label_col=1,
                number_col=2,
                amount_col=4,
                vat_col=6,
            )
        )

        assert as_one_three.amount("standard_rated_sales") == Decimal("1500")
        assert as_one.amount("standard_rated_sales") == Decimal("1500")


class TestTheSampleReturnOnFile:
    """The workbook in docs/samples, which is what the platform was given."""

    @pytest.fixture
    def sample(self) -> bytes:
        from pathlib import Path

        path = Path(__file__).resolve().parents[2] / "docs" / "samples" / "case-20250003-vat-return.xlsx"
        if not path.exists():
            pytest.skip("sample workbook not present")
        return path.read_bytes()

    def test_every_box_is_recognised(self, sample):
        parsed = parse_vat_return(sample)

        assert parsed.error is None
        assert len(parsed.boxes) == 16
        assert parsed.unmatched_rows == []

    def test_the_figures_are_the_ones_on_the_form(self, sample):
        parsed = parse_vat_return(sample)

        assert parsed.amount("total_sales") == Decimal("1565217.40")
        assert parsed.vat("total_sales") == Decimal("234782.61")
        assert parsed.amount("total_purchases") == Decimal("3024997.04")
        assert parsed.vat("total_purchases") == Decimal("453749.56")
        assert parsed.vat("net_vat_due") == Decimal("-218966.95")

    def test_the_declared_total_equals_the_sub_rows_it_was_built_from(self, sample):
        """Box 6 is the form's own total; box 1 is what we summed. They agree."""
        parsed = parse_vat_return(sample)

        assert parsed.amount("standard_rated_sales") == parsed.amount("total_sales")
        assert parsed.vat("standard_rated_sales") == parsed.vat("total_sales")
