"""A totals line held to more places than its cells is still the totals line.

A trial balance's footer read "عدد السجلات 120" - number of records - with the
column totals beside it: its system's own sums, taken over balances held to more
places than the cells it exported. The 119 accounts above, each rounded to the
halala, came to 39,960,702.80 of closing debits against a footer stating
39,960,702.794920154. Held to exact agreement, two of its six columns were a
halala out, the footer was read as a 120th account, and every total the trial
balance checks quoted was twice the file's own - while the footer itself was
reported as an account stating a balance on both sides.

Rounding each figure to the halala moves a sum by at most half a halala, so the
drift the arithmetic allows is that much per figure summed, and a halala for the
total's own rounding. Arithmetic, not a tolerance: a line outside it is not this
column's total, and the file's own totals line, kept, is still tested against
the rows to that same allowance and no further.
"""

from __future__ import annotations

import io
from decimal import Decimal

from openpyxl import Workbook

import app.rules.spec_rules  # noqa: F401 - registers the spec implementations
from app.domain.money import rounding_drift
from app.ingest.statements import parse_trial_balance
from app.investigation.enums import RuleStatus
from app.rules.engine import run
from app.rules.registry import LedgerView

from .spec_fixtures import account, case

D = Decimal

_GROUP = [None, None, "الرصيد الافتتاحي", None, "الحركة", None, "الرصيد النهائي", None]
_HEADER = ["رقم الحساب", "اسم الحساب", "مدين", "دائن", "مدين", "دائن", "مدين", "دائن"]

#: Three accounts as a system holding three decimal places exports them.
_ACCOUNTS = [
    ["1010", "النقدية", 100.004, 0, 200_000.004, 150_000.003, 300.004, 0],
    ["2010", "الدائنون", 0, 100.004, 250_652.004, 300_652.004, 0, 300.004],
    ["3010", "رأس المال", 0, 0, 0, 0, 0, 0],
]


def _sheet(footer) -> bytes:
    book = Workbook()
    for row in [_GROUP, _HEADER, *_ACCOUNTS, footer]:
        book.active.append(row)
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()


class TestTheParser:
    def test_a_footer_summing_the_unrounded_balances_is_kept_out_of_the_accounts(self):
        """The defect. The movement columns are a halala out once each cell is
        rounded on its own, and the footer names no word this engine knows."""
        footer = ["عدد السجلات", 3, 100.004, 100.004, 450_652.008, 450_652.007, 300.004, 300.004]
        parsed = parse_trial_balance(_sheet(footer))

        assert [a.gl_account_code for a in parsed.accounts] == ["1010", "2010", "3010"]

    def test_a_last_line_that_is_not_the_sum_is_still_an_account(self):
        """The allowance is rounding's and no wider: a line a riyal out is a line."""
        last = ["4010", "ايرادات", 101.00, 101.00, 450_653.00, 450_653.00, 301.00, 301.00]
        parsed = parse_trial_balance(_sheet(last))

        assert [a.gl_account_code for a in parsed.accounts] == ["1010", "2010", "3010", "4010"]

    def test_the_allowance_is_half_a_halala_a_figure_and_one_for_the_total(self):
        assert rounding_drift(0) == D("0.01")
        assert rounding_drift(119) == D("0.605")


class TestTheFilesOwnTotalsAreTestedToTheSameAllowance:
    @staticmethod
    def _books(stated: str) -> LedgerView:
        accounts = [
            account("1010", "Cash", debit=D("200000.00"), credit=D("150000.00")),
            account("2010", "Creditors", debit=D("250652.00"), credit=D("300652.00")),
            account("3010", "Capital", debit=D("0.00"), credit=D("0.00")),
        ]
        return LedgerView(
            dataset_id=None,
            accounts=accounts,
            total_debits=D("450652.00"),
            total_credits=D("450652.00"),
            stated_totals={"period_debit": D(stated)},
        )

    @staticmethod
    def _outcome(books: LedgerView):
        return next(o for o in run(case(books=books), only=["DATA-024"]).outcomes)

    def test_a_halala_of_rounding_is_not_a_missing_row(self):
        assert self._outcome(self._books("450652.01")).status is RuleStatus.PASSED

    def test_a_missing_row_still_is(self):
        outcome = self._outcome(self._books("500000.00"))

        assert outcome.status is RuleStatus.EXCEPTION
        assert outcome.failures[0].amount_sar == D("49348.00")
