"""Three trial balance layouts the headings could not read, and the file could.

**Three bare pairs.** مدين | دائن | مدين | دائن | مدين | دائن with no group row
says nothing about which pair is the opening balance, the movement or the
closing balance. The auditor was asked, and an answer remembered for those
headings was applied to the next file that shared them. The file's arithmetic
says which: opening plus movement is closing on every account, and only a
movement is posted on both sides of one.

**Every level of the chart.** An export listing assets, current assets, cash,
banks and the bank account each with the sum beneath it counted every riyal once
per level: 12.9 million a side for a business holding 2.7 million. A row whose
code heads other codes and whose figures are their sum is read through them.

**No codes.** A trial balance identifying its accounts by description and name
could not be read at all: the code was required, "not in this file" was the
true answer, and it was refused. The account's own words now identify it.
"""

from __future__ import annotations

from decimal import Decimal
from io import BytesIO

from openpyxl import Workbook

from app.domain.documents import DocumentKind
from app.ingest.mapper import Resolution, apply_confirmation, as_profile
from app.ingest.statements import parse_trial_balance
from app.ingest.tabular import parse_rows
from app.ingest.tiers import adds_up, prove, repeated_pairs

D = Decimal
TB = DocumentKind.TRIAL_BALANCE
BARE = ["Code", "Account Name", "مدين", "دائن", "مدين", "دائن", "مدين", "دائن"]


def _book(rows: list[list]) -> bytes:
    book = Workbook()
    book.remove(book.active)
    sheet = book.create_sheet("TB")
    for row in rows:
        sheet.append(row)
    buffer = BytesIO()
    book.save(buffer)
    return buffer.getvalue()


#: Opening, movement, closing - the bank posted on both sides in the period.
ACCOUNTS = [
    ["1100", "Bank", 50000, None, 120000, 80000, 90000, None],
    ["2100", "Payables", None, 30000, None, 10000, None, 40000],
    ["4000", "Sales", None, 20000, None, 30000, None, 50000],
]


def _tiers(mapping) -> dict[str, int]:
    return {b.field: b.column_index for b in mapping.bindings if b.resolution is Resolution.PROVED}


class TestThePairsAreReadFromTheSums:
    def test_the_arithmetic_places_all_six(self):
        table = parse_rows([BARE, *ACCOUNTS], TB)
        assert _tiers(table.mapping) == {
            "opening_debit": 2,
            "opening_credit": 3,
            "period_debit": 4,
            "period_credit": 5,
            "closing_debit": 6,
            "closing_credit": 7,
        }
        note = table.mapping.by_field()["closing_debit"].note
        assert "on every one of 3 account(s)" in note
        assert "posted on both sides" in note

    def test_a_movement_written_first_is_found_by_its_two_sided_rows(self):
        """The arithmetic cannot tell opening from movement; the sides can."""
        swapped = [[r[0], r[1], r[4], r[5], r[2], r[3], r[6], r[7]] for r in ACCOUNTS]
        tiers = _tiers(parse_rows([BARE, *swapped], TB).mapping)
        assert (tiers["period_debit"], tiers["opening_debit"]) == (2, 4)

    def test_where_no_account_shows_both_sides_the_order_rests_on_position_and_says_so(self):
        one_sided = [
            ["1100", "Bank", 50000, None, 40000, None, 90000, None],
            ["4000", "Sales", None, 50000, None, 40000, None, 90000],
        ]
        table = parse_rows([BARE, *one_sided], TB)
        assert _tiers(table.mapping)["opening_debit"] == 2
        assert "taken to be the first" in table.mapping.by_field()["opening_debit"].note

    def test_a_sheet_whose_sums_do_not_hold_is_left_to_the_auditor(self):
        broken = [*ACCOUNTS, ["5000", "Rent", 1000, None, 500, None, 9999, None]]
        table = parse_rows([BARE, *broken], TB)
        assert _tiers(table.mapping) == {}
        assert table.mapping.by_field()["period_debit"].resolution is Resolution.AMBIGUOUS

    def test_a_sheet_of_zeros_proves_nothing(self):
        zeros = [["1100", "Bank", 0, 0, 0, 0, 0, 0], ["4000", "Sales", 0, 0, 0, 0, 0, 0]]
        assert prove(repeated_pairs(parse_rows([BARE, *zeros], TB).mapping), zeros) is None

    def test_a_remembered_layout_the_sums_contradict_is_not_applied(self):
        """The memory was keyed on headings every bare-pair export shares."""
        wrong = {
            "gl_account_code": 0,
            "account_name": 1,
            "opening_debit": 6,
            "opening_credit": 7,
            "period_debit": 4,
            "period_credit": 5,
            "closing_debit": 2,
            "closing_credit": 3,
        }
        assert not adds_up([(6, 7), (4, 5), (2, 3)], ACCOUNTS)
        table = parse_rows([BARE, *ACCOUNTS], TB, profile=wrong)
        assert _tiers(table.mapping)["closing_debit"] == 6
        assert table.mapping.by_field()["account_name"].resolution is Resolution.PROFILE

    def test_a_remembered_layout_the_sums_bear_out_is_kept(self):
        right = {
            "gl_account_code": 0,
            "account_name": 1,
            "opening_debit": 2,
            "opening_credit": 3,
            "period_debit": 4,
            "period_credit": 5,
            "closing_debit": 6,
            "closing_credit": 7,
        }
        table = parse_rows([BARE, *ACCOUNTS], TB, profile=right)
        assert table.mapping.by_field()["closing_debit"].resolution is Resolution.PROFILE


#: An all-levels export: 1 heads 11, which heads 1101 and 1102.
ALL_LEVELS = [
    BARE,
    ["1", "Assets", 70000, None, 30000, 10000, 90000, None],
    ["11", "Current assets", 70000, None, 30000, 10000, 90000, None],
    ["1101", "Bank", 50000, None, 30000, None, 80000, None],
    ["1102", "Cash", 20000, None, None, 10000, 10000, None],
    ["3", "Equity", None, 70000, None, 20000, None, 90000],
    ["3001", "Capital", None, 70000, None, 20000, None, 90000],
]


class TestEveryLevelOfTheChart:
    def test_the_totals_are_read_through_their_accounts(self):
        parsed = parse_trial_balance(_book(ALL_LEVELS), "TB")
        assert [a.gl_account_code for a in parsed.accounts] == ["1101", "1102", "3001"]
        assert sum(a.closing_debit or 0 for a in parsed.accounts) == D("90000")
        assert sum(a.closing_credit or 0 for a in parsed.accounts) == D("90000")

    def test_each_total_set_aside_says_what_it_totals(self):
        parsed = parse_trial_balance(_book(ALL_LEVELS), "TB")
        reasons = {s.row_number: s.reason for s in parsed.skipped}
        # Sheet rows: the header is row 1, so "1" is row 2 and "11" row 3.
        assert "1101, 1102" in reasons[3], "11 is the total of 1101 and 1102"
        assert "account(s) 11 beneath it" in reasons[2]
        assert "3001" in reasons[6]

    def test_a_code_that_heads_others_without_being_their_sum_is_read_as_written(self):
        """A chart numbering 10 and 100 as siblings is not a tree."""
        flat = [
            BARE,
            ["10", "Rent", 5000, None, 1000, None, 6000, None],
            ["100", "Bank", 9000, None, None, 1000, 8000, None],
            ["200", "Capital", None, 14000, None, None, None, 14000],
        ]
        parsed = parse_trial_balance(_book(flat), "TB")
        assert [a.gl_account_code for a in parsed.accounts] == ["10", "100", "200"]


NO_CODES = [
    ["Description", "Account Name", "Currency", "Opening Balance", "Debit", "Credit", "Closing Balance"],
    ["Bank Balances", "Current Account", "SAR", 1000, 500, 200, 1300],
    ["Project cost", "CWIP", "SAR", 5000, 800, 0, 5800],
    ["Interest expense", "CWIP", "SAR", 300, 100, 0, 400],
    ["Shareholders Loan", "Loan 1", "SAR", -6300, 0, 1200, -7500],
]


def _answered(rows) -> dict[str, int | None]:
    table = parse_rows(rows, TB)
    settled = apply_confirmation(
        table.mapping, {"gl_account_code": None, "account_name": 1, "account_type": None}
    )
    assert settled.complete, [b.field for b in settled.unresolved_required]
    return as_profile(settled)


class TestNoCodes:
    def test_saying_the_file_has_no_codes_completes_the_layout(self):
        assert _answered(NO_CODES)["gl_account_code"] is None, "remembered as an answer, not a column"

    def test_the_name_taking_the_only_code_like_column_leaves_nothing_to_ask(self):
        """ "Account Name" reads a little like a code, and it is the name.

        It used to be offered as the code as well, so a chart with no codes
        stopped on a question with one honest answer - not in this file - which
        the file's own headings already gave. With the name placed, nothing
        else reads as a code, and the code is derived from the names.
        """
        table = parse_rows(NO_CODES, TB)
        code = table.mapping.by_field()["gl_account_code"]
        assert code.resolution is Resolution.UNRESOLVED
        assert table.mapping.complete

    def test_an_offered_code_column_is_still_asked_about(self):
        """Only "not in this file" lets the code be derived where a column is offered as one."""
        offered = [
            [*row[:2], cell, *row[2:]]
            for row, cell in zip(NO_CODES, ["Acct Ref", "BB-1", "PC-1", "IE-1", "SL-1"], strict=True)
        ]
        table = parse_rows(offered, TB)
        code = table.mapping.by_field()["gl_account_code"]
        assert code.resolution is Resolution.AMBIGUOUS, "the premise: 'Acct Ref' reads a little like one"
        assert not table.mapping.complete
        assert "gl_account_code" in [b.field for b in table.mapping.unresolved_required]

    def test_accounts_of_one_name_are_told_apart_by_the_file_s_own_words(self):
        parsed = parse_trial_balance(_book(NO_CODES), "TB", profile=_answered(NO_CODES))
        assert parsed.error is None
        assert [a.gl_account_code for a in parsed.accounts] == [
            "Bank Balances / Current Account",
            "Project cost / CWIP",
            "Interest expense / CWIP",
            "Shareholders Loan / Loan 1",
        ]

    def test_the_absence_is_still_reported(self):
        parsed = parse_trial_balance(_book(NO_CODES), "TB", profile=_answered(NO_CODES))
        assert "gl_account_code" in parsed.missing_fields

    def test_unique_names_are_the_identity_on_their_own(self):
        unique = [row for row in NO_CODES if row[1] != "CWIP"]
        parsed = parse_trial_balance(_book(unique), "TB", profile=_answered(unique))
        assert [a.gl_account_code for a in parsed.accounts] == ["Current Account", "Loan 1"]
