"""Trial balances as accounting systems actually export them.

The layout that matters here is the grouped one: three pairs of figure columns -
what each account opened at, what moved in the period, what it closed at - with
the pair labelled once above and every column beneath it headed "debit" or
"credit". Read a row at a time that is six columns carrying two distinct labels,
and binding them in order puts the period movement where the opening balance
belongs. Nothing downstream could detect it: the figures are all real, all in
the right shape, and all about the wrong thing.

The other half is the footer. A trial balance ends with a line counting the
records and totalling every column, and it says so in whatever words its system
uses - so it is caught by its arithmetic rather than by its wording.
"""

from decimal import Decimal

from app.domain.documents import DocumentKind
from app.ingest.classify import classify_sheet
from app.ingest.mapper import compose
from app.ingest.statements import parse_trial_balance
from app.ingest.workbook import read_sheet


def _csv(rows: list[str]) -> bytes:
    return "\n".join(rows).encode()


#: The export in the auditor's hands: a period banner, the group row, the
#: debit/credit row beneath it, a spacer and a currency column the header names
#: not at all, and a footer counting the records.
GROUPED = [
    ",,,,01.10.2025 31.12.2025,,,,,",
    "الرقم,الاسم,,,الرصيد الافتتاحي,,الحركة,,الرصيد النهائي,",
    ",,,,مدين,دائن,مدين,دائن,مدين,دائن",
    "1111010001,ص ل و,,SAR,0.00,0.00,450652.00,450652.00,0.00,0.00",
    "1112010001,بنك 1 ريال,,SAR,65586.29,0.00,441660.10,507246.39,100.00,0.00",
    "1120200001,ينم,,SAR,21381.05,0.00,33617.50,54998.55,50.00,0.00",
    "السجلات,120,حساب العملة,SAR,86967.34,0.00,925929.60,1012896.94,150.00,0.00",
]


class TestAGroupedHeader:
    def test_each_pair_lands_in_the_period_it_belongs_to(self):
        """The defect this exists to prevent: an opening balance read as a
        movement is a real figure filed against the wrong period."""
        book = parse_trial_balance(_csv(GROUPED))
        assert book.error is None
        account = book.accounts[1]
        assert account.gl_account_code == "1112010001"
        assert account.opening_debit == Decimal("65586.29")
        assert account.opening_credit == Decimal("0.00")
        assert account.period_debit == Decimal("441660.10")
        assert account.period_credit == Decimal("507246.39")
        assert account.closing_debit == Decimal("100.00")
        assert account.closing_credit == Decimal("0.00")

    def test_the_arabic_headers_bind_without_a_word_of_english(self):
        book = parse_trial_balance(_csv(GROUPED))
        assert book.missing_fields == ["account_type"]
        assert book.unmapped_columns == []

    def test_an_unlabelled_column_is_not_lent_the_heading_beside_it(self):
        """The currency column sits between the name and the figures under no
        heading at all. Carrying the label to its left onto it would bind the
        account name to a column of "SAR"."""
        book = parse_trial_balance(_csv(GROUPED))
        assert [account.account_name for account in book.accounts] == ["ص ل و", "بنك 1 ريال", "ينم"]

    def test_an_ordinary_single_row_header_is_left_alone(self):
        """Composing is only ever an improvement: a flat header composes to
        something worse, and the file is read the way it always was."""
        book = parse_trial_balance(
            _csv(
                [
                    "Account Code,Account Name,Opening Debit,Opening Credit,Period Debit,Period Credit",
                    "4000,Sales revenue,0,1000,0,250000",
                    "5000,Cost of sales,500,0,180000,0",
                ]
            )
        )
        assert book.error is None
        assert [a.gl_account_code for a in book.accounts] == ["4000", "5000"]
        assert book.accounts[0].period_credit == Decimal("250000.00")

    def test_composing_carries_a_group_across_the_columns_it_spans(self):
        """The mechanics, stated on their own: a merged label reaches us in its
        first column and nowhere else."""
        group = ["الرقم", "الاسم", None, None, "الرصيد الافتتاحي", None, "الحركة", None]
        header = [None, None, None, None, "مدين", "دائن", "مدين", "دائن"]
        assert compose(group, header) == [
            "الرقم",
            "الاسم",
            "",
            "",
            "الرصيد الافتتاحي مدين",
            "الرصيد الافتتاحي دائن",
            "الحركة مدين",
            "الحركة دائن",
        ]


class TestTheFooterIsNotAnAccount:
    def test_a_line_that_sums_the_lines_above_it_is_not_a_record(self):
        book = parse_trial_balance(_csv(GROUPED))
        assert [a.gl_account_code for a in book.accounts] == [
            "1111010001",
            "1112010001",
            "1120200001",
        ]
        assert book.skipped and "sum of the lines above" in book.skipped[0].reason

    def test_it_is_caught_by_its_arithmetic_and_not_by_its_wording(self):
        """The footer here counts records. It carries no word this engine knows,
        and a vocabulary that had to know one would fail on the next system."""
        assert "السجلات" not in _csv(GROUPED).decode().split("\n")[0]
        book = parse_trial_balance(_csv(GROUPED))
        assert len(book.accounts) == 3

    def test_an_account_that_merely_looks_large_is_still_an_account(self):
        """Only an exact sum is evidence. A big last row that does not add up is
        a big account, and dropping it would delete a real balance."""
        rows = list(GROUPED)
        rows[-1] = "9999999999,Suspense,,SAR,86967.34,0.00,925929.60,999999.99,150.00,0.00"
        book = parse_trial_balance(_csv(rows))
        assert [a.gl_account_code for a in book.accounts][-1] == "9999999999"

    def test_a_two_line_file_has_no_total_to_find(self):
        """One line summing the one above it is two lines, not a total."""
        book = parse_trial_balance(
            _csv(
                [
                    "Account Code,Account Name,Period Debit,Period Credit",
                    "4000,Sales,100,200",
                    "4001,Other,100,200",
                ]
            )
        )
        assert len(book.accounts) == 2


class TestRecognisingTheSheet:
    def test_an_arabic_trial_balance_is_recognised_by_its_columns(self):
        _, rows = read_sheet(_csv(GROUPED))
        found = classify_sheet("Sheet1", rows)
        assert found.kind is DocumentKind.TRIAL_BALANCE

    def test_and_by_its_title(self):
        _, rows = read_sheet(_csv(GROUPED))
        found = classify_sheet("ميزان المراجعة", rows)
        assert found.kind is DocumentKind.TRIAL_BALANCE
        assert found.confident
