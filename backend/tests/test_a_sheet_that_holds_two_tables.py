"""A taxpayer answered the schedule and added their own working underneath it.

The sales register came back as it was sent: the same sheet, the same eight
columns, a hundred and twenty-five rows filled in. Then two blank lines, then a
second header row in Arabic with eleven columns of the taxpayer's own, and
seven rows under it setting out the credit notes in detail.

The reading went straight through all of it. The blank rows were skipped as
blank rows always are, the Arabic header became a transaction - invoice number
"رقم الفاتورة", customer name "الرقم الضريبي", which are the words "invoice
number" and "tax number" - and the seven rows beneath were bound to the first
table's columns, which they do not share. Three of the money columns happen to
sit in the same places, so the figures parsed cleanly and nothing looked wrong.

What it cost was a finding against a taxpayer who had done nothing. Their
register summed to 186,116.02 and their return declared 186,116: it reconciled
to two fils. Read with the appended block folded in, it summed to 194,415.45,
and the platform reported 8,299 of sales and 1,244 of output tax that the
return had not declared. The credit notes appeared twice, once negative in the
register and once positive in the taxpayer's working, and summing both
cancelled them.

So the reading stops where the table does. A row that reads as a header row is
either this table's own header repeated down the page - an export's page break,
and the rows after it are still this table - or a different table, and the rows
after it are not. The two are told apart by what the row says rather than by
where it sits.

And stopping is not enough on its own. Rows this did not read are rows somebody
has to be told about: the lines are recorded with the reason, because an
absence that is visible is a limitation of the file and a silent one is a
register reported as complete over a sheet half of which was never read.
"""

from __future__ import annotations

from decimal import Decimal

from app.domain.documents import DocumentKind
from app.ingest.mapper import HEADER_FLOOR, find_header_row, header_score
from app.ingest.tabular import parse_rows

SENT = [
    "invoice_number",
    "invoice_date",
    "customer_tax_id",
    "customer_name",
    "description",
    "amount_excl_vat",
    "vat_charged",
    "total_incl_vat",
]

#: The taxpayer's own columns, in their own language, as they arrived.
THEIRS = [
    "رقم الفاتورة",
    "اسم العميل",
    "اسم العميل 1",
    "الرقم الضريبي",
    "الرقم الضريبي 1",
    "الإجمالي غير شامل للضريبة",
    "ضريبة القيمة المضافة",
    "الاجمالي شامل الضريبة",
    "الكمية",
    "الوحدة",
    "النوع",
]


def _sale(number: str, amount: str, vat: str) -> list[object]:
    return [number, "2025-10-14", "31139", "Customer 17", "goods", amount, vat, "0"]


def _theirs(number: str, amount: str, vat: str) -> list[object]:
    return [
        number,
        "مؤسسة جوهرة",
        "Customer 22",
        "311201730500003",
        "31144",
        amount,
        vat,
        "0",
        "280",
        "كيلو",
        "أكياس",
    ]


def _one_table() -> list[list[object]]:
    return [SENT, _sale("INV-1", "100.00", "15.00"), _sale("INV-2", "200.00", "30.00")]


def _two_tables() -> list[list[object]]:
    return [
        *_one_table(),
        [],
        [],
        THEIRS,
        _theirs("INV-9", "960.87", "144.13"),
        _theirs("INV-8", "567.00", "85.05"),
    ]


def _parsed(rows):
    return parse_rows(rows, DocumentKind.SALES_REGISTER, sheet_name="SALES_REGISTER")


class TestTheReadingStopsWhereTheTableDoes:
    def test_the_appended_table_is_not_part_of_the_population(self):
        table = _parsed(_two_tables())

        assert len(table.rows) == 2
        assert [row.get("invoice_number") for row in table.rows] == ["INV-1", "INV-2"]

    def test_its_header_row_is_not_a_transaction(self):
        """The failure that made this findable: the words "invoice number", in
        Arabic, parsed as an invoice number."""
        table = _parsed(_two_tables())

        assert all(row.get("invoice_number") not in THEIRS for row in table.rows)

    def test_the_figures_are_the_register_s_own(self):
        table = _parsed(_two_tables())
        total = sum((row.get("amount_excl_vat") or Decimal("0")) for row in table.rows)

        assert total == Decimal("300.00")

    def test_where_the_second_table_begins_is_recorded(self):
        table = _parsed(_two_tables())

        assert table.second_table_row == 6

    def test_a_sheet_with_one_table_records_nothing(self):
        table = _parsed(_one_table())

        assert table.second_table_row is None
        assert len(table.rows) == 2


class TestTheRowsItDidNotReadAreNamed:
    def test_every_unread_line_is_recorded(self):
        """A count cannot answer "which rows", and that is the question."""
        table = _parsed(_two_tables())
        unread = [s for s in table.skipped if "second header" in s.reason]

        assert [s.row_number for s in unread] == [6, 7, 8]

    def test_the_reason_says_what_the_sheet_holds(self):
        table = _parsed(_two_tables())
        unread = next(s for s in table.skipped if "second header" in s.reason)

        assert "more than one table" in unread.reason
        assert "line 6" in unread.reason


class TestAHeaderRepeatedIsNotASecondTable:
    """An export that repeats its header every page must not be truncated."""

    def _repeated(self) -> list[list[object]]:
        return [
            SENT,
            _sale("INV-1", "100.00", "15.00"),
            SENT,
            _sale("INV-2", "200.00", "30.00"),
            _sale("INV-3", "350.00", "52.50"),
        ]

    def test_the_rows_after_it_are_still_read(self):
        table = _parsed(self._repeated())

        assert [row.get("invoice_number") for row in table.rows] == ["INV-1", "INV-2", "INV-3"]

    def test_it_is_not_treated_as_the_end_of_the_table(self):
        table = _parsed(self._repeated())

        assert table.second_table_row is None

    def test_the_repeat_itself_is_not_a_transaction(self):
        table = _parsed(self._repeated())
        repeat = next(s for s in table.skipped if "repeated" in s.reason)

        assert repeat.row_number == 3


class TestAnOrdinaryRowIsNeverMistakenForAHeader:
    """The risk the stop introduces: a register truncated at a data row."""

    def test_a_row_carrying_money_is_never_tested_at_all(self):
        """The guard, put directly. This row's text columns are the schema's
        own field names, so it scores as a header - and it states amounts, so
        it is a transaction and the question is never asked of it."""
        looks_like_a_header = [
            "invoice_number",
            "invoice_date",
            "customer_tax_id",
            "customer_name",
            "description",
            "120.00",
            "18.00",
            "138.00",
        ]
        rows = [
            SENT,
            _sale("INV-1", "100.00", "15.00"),
            looks_like_a_header,
            _sale("INV-2", "250.00", "37.50"),
        ]

        assert header_score(rows, 2, DocumentKind.SALES_REGISTER) >= HEADER_FLOOR
        table = _parsed(rows)
        assert table.second_table_row is None
        assert len(table.rows) == 3

    def test_a_long_register_is_read_to_the_end(self):
        rows = [SENT] + [_sale(f"INV-{n}", "100.00", "15.00") for n in range(200)]
        table = _parsed(rows)

        assert len(table.rows) == 200
        assert table.second_table_row is None

    def test_the_two_headers_both_read_as_headers(self):
        """Which is why they cannot be told apart by score, and are told apart
        by what they say."""
        rows = _two_tables()

        assert header_score(rows, 0, DocumentKind.SALES_REGISTER) >= HEADER_FLOOR
        assert header_score(rows, 5, DocumentKind.SALES_REGISTER) >= HEADER_FLOOR


class TestTheHeaderSearchIsUnchanged:
    """The scorer was lifted out of the search so both rest on one judgement.
    The search's own behaviour must not have moved with it."""

    def test_it_still_finds_the_header_on_an_ordinary_sheet(self):
        assert find_header_row(_one_table(), DocumentKind.SALES_REGISTER) == 0

    def test_it_still_skips_a_title_line_above_the_header(self):
        rows = [["Sales register for the quarter"], [], *_one_table()]

        assert find_header_row(rows, DocumentKind.SALES_REGISTER) == 2

    def test_a_sheet_of_figures_with_no_header_is_still_refused(self):
        rows = [
            ["250200392", "2025-10-14", "31139", "556.52", "83.48", "640.00"],
            ["250200417", "2025-11-16", "31139", "69.57", "10.43", "80.00"],
        ]

        assert find_header_row(rows, DocumentKind.SALES_REGISTER) is None
