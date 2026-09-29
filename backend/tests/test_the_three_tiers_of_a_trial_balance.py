"""Debits against credits, at each of the three tiers a trial balance has.

A trial balance states up to three positions for every account - where it stood
at the start, what was posted during the period, and where it stood at the end -
and each of those has its own debit and credit column. They are three different
questions and they send an auditor to three different places:

    opening     a difference was carried into the period. It belongs to a
                period nobody is auditing, and every movement measured from
                this opening inherits it
    movement    what was posted does not balance. Double entry makes that
                impossible in a complete ledger, so the extract is part of one
    closing     the positions left behind do not balance

Only the closing one was asked. ``DATA-004`` reads ``LedgerView.total_debits``,
documented as *closing where the file states them and period otherwise* - so on
an export carrying both tiers, which is the ordinary shape of a trial balance,
DATA-004 asks the closing question and ``TB-BAL-002`` asks it again. Nothing
asked what the period's own postings did.

And one question about a single account rather than a column: a balance is a
position, and a position has one side.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.domain.money import MaterialityPolicy, TolerancePolicy
from app.investigation.enums import DatasetKind, RuleStatus
from app.rules.registry import (
    LedgerAccountView,
    LedgerView,
    RuleContext,
    execute,
    get_rule,
)

D = Decimal


def account(
    row: int,
    code: str,
    name: str,
    *,
    opening: tuple[str, str] | None = None,
    period: tuple[str, str] | None = None,
    closing: tuple[str, str] | None = None,
) -> LedgerAccountView:
    """One line, with whichever of the three tiers the file states."""

    def pair(value):
        return (D(value[0]), D(value[1])) if value else (None, None)

    opening_debit, opening_credit = pair(opening)
    period_debit, period_credit = pair(period)
    closing_debit, closing_credit = pair(closing)
    return LedgerAccountView(
        row_id=row,
        row_number=row,
        gl_account_code=code,
        account_name=name,
        account_type=None,
        opening_debit=opening_debit,
        opening_credit=opening_credit,
        period_debit=period_debit,
        period_credit=period_credit,
        closing_debit=closing_debit,
        closing_credit=closing_credit,
        role=None,
    )


def context(accounts: list[LedgerAccountView]) -> RuleContext:
    return RuleContext(
        datasets={DatasetKind.TRIAL_BALANCE: LedgerView(dataset_id="tb", accounts=accounts)},
        tolerance=TolerancePolicy(),
        materiality=MaterialityPolicy(),
        round_number=1,
        period_from=date(2025, 10, 1),
        period_to=date(2025, 12, 31),
    )


def outcome(code: str, accounts: list[LedgerAccountView]):
    return execute(context(accounts), [get_rule(code)])[0].outcome


#: A ledger in balance at all three tiers.
WHOLE = [
    account(2, "1100", "Receivables", opening=("1000", "0"), period=("500", "200"), closing=("1300", "0")),
    account(3, "4000", "Revenue", opening=("0", "1000"), period=("200", "500"), closing=("0", "1300")),
]


class TestTheOpeningPositionIsAsked:
    def test_an_opening_that_balances_passes(self):
        assert outcome("TB-BAL-003", WHOLE).status is RuleStatus.PASSED

    def test_an_opening_that_does_not_balance_is_an_exception(self):
        books = [
            account(2, "1100", "Receivables", opening=("1000", "0")),
            account(3, "4000", "Revenue", opening=("0", "400")),
        ]
        got = outcome("TB-BAL-003", books)

        assert got.status is RuleStatus.EXCEPTION
        assert got.metrics["difference"] == "600.00"

    def test_it_says_the_difference_was_carried_in(self):
        """Which is the whole reason this tier is asked separately: the money
        belongs to a period nobody is auditing."""
        books = [
            account(2, "1100", "A", opening=("1000", "0")),
            account(3, "4000", "B", opening=("0", "400")),
        ]

        assert "carried in" in outcome("TB-BAL-003", books).summary

    def test_a_file_stating_no_opening_declines(self):
        """Rule 2: a check with nothing to look at has not passed."""
        books = [
            account(2, "1100", "A", closing=("1000", "0")),
            account(3, "4000", "B", closing=("0", "1000")),
        ]
        got = outcome("TB-BAL-003", books)

        assert got.status is RuleStatus.NOT_RUN
        assert "opening balance" in got.summary


class TestThePeriodsOwnPostingsAreAsked:
    def test_movements_that_balance_pass(self):
        assert outcome("TB-BAL-004", WHOLE).status is RuleStatus.PASSED

    def test_movements_that_do_not_balance_are_an_exception(self):
        books = [
            account(2, "1100", "Receivables", period=("500", "0")),
            account(3, "4000", "Revenue", period=("0", "300")),
        ]
        got = outcome("TB-BAL-004", books)

        assert got.status is RuleStatus.EXCEPTION
        assert got.metrics["difference"] == "200.00"

    def test_it_says_the_extract_is_part_of_a_ledger(self):
        """Double entry makes an unbalanced period impossible in a whole ledger,
        so the conclusion is about the extract and not about the taxpayer."""
        books = [account(2, "1100", "A", period=("500", "0")), account(3, "4000", "B", period=("0", "300"))]
        summary = outcome("TB-BAL-004", books).summary

        assert "part of one" in summary or "part of a ledger" in summary

    def test_a_file_of_balances_only_declines(self):
        books = [
            account(2, "1100", "A", closing=("1000", "0")),
            account(3, "4000", "B", closing=("0", "1000")),
        ]
        got = outcome("TB-BAL-004", books)

        assert got.status is RuleStatus.NOT_RUN
        assert "not what moved them" in got.summary

    def test_it_is_not_the_closing_question_over_again(self):
        """The defect this rule exists for.

        A file whose closing balances balance and whose period postings do not
        is the case nothing caught: DATA-004 reads the closing tier whenever the
        file states one, and TB-BAL-002 reads it too.
        """
        books = [
            account(2, "1100", "A", period=("500", "0"), closing=("1000", "0")),
            account(3, "4000", "B", period=("0", "300"), closing=("0", "1000")),
        ]

        assert outcome("TB-BAL-002", books).status is RuleStatus.PASSED
        assert outcome("TB-BAL-004", books).status is RuleStatus.EXCEPTION


class TestABalanceHasOneSide:
    def test_one_side_each_passes(self):
        assert outcome("TB-SID-001", WHOLE).status is RuleStatus.PASSED

    def test_an_account_on_both_sides_is_reported(self):
        books = [
            account(2, "1100", "Receivables", closing=("1000", "250")),
            account(3, "4000", "Revenue", closing=("0", "750")),
        ]
        got = outcome("TB-SID-001", books)

        assert got.status is RuleStatus.EXCEPTION
        assert got.metrics["accounts_on_both_sides"] == "1"

    def test_the_amount_at_stake_is_the_smaller_side(self):
        """What the file is ambiguous about is the lesser of the two, not their
        sum: one of them is the balance and the other should not be there."""
        books = [
            account(2, "1100", "A", closing=("1000", "250")),
            account(3, "4000", "B", closing=("0", "750")),
        ]

        assert outcome("TB-SID-001", books).metrics["smaller_side_total"] == "250.00"

    def test_a_movement_on_both_sides_is_ordinary(self):
        """An account posted to and from during a period has debits and credits
        both. Reporting that would report every working account on a normally
        kept ledger, which is why the tiers are not treated alike."""
        books = [
            account(2, "1100", "A", period=("500", "200"), closing=("1300", "0")),
            account(3, "4000", "B", period=("200", "500"), closing=("0", "1300")),
        ]

        assert outcome("TB-SID-001", books).status is RuleStatus.PASSED

    def test_a_zero_on_one_side_is_not_a_second_balance(self):
        """Exports routinely write 0.00 rather than leaving a cell empty, and a
        zero is the absence of a balance, not one."""
        books = [
            account(2, "1100", "A", closing=("1000", "0")),
            account(3, "4000", "B", closing=("0", "1000")),
        ]

        assert outcome("TB-SID-001", books).status is RuleStatus.PASSED

    def test_a_file_with_no_balances_declines(self):
        books = [account(2, "1100", "A", period=("500", "0")), account(3, "4000", "B", period=("0", "500"))]
        got = outcome("TB-SID-001", books)

        assert got.status is RuleStatus.NOT_RUN


class TestTheThreeTiersAreThreeQuestions:
    @pytest.mark.parametrize("code", ["TB-BAL-002", "TB-BAL-003", "TB-BAL-004"])
    def test_each_tier_reports_its_own_figures(self, code):
        got = outcome(code, WHOLE)

        assert got.status is RuleStatus.PASSED
        assert got.metrics["difference"] == "0.00"

    def test_a_ledger_can_fail_one_and_pass_the_others(self):
        """The reason they are three rules and not one."""
        books = [
            account(2, "1100", "A", opening=("1000", "0"), period=("500", "500"), closing=("1500", "0")),
            account(3, "4000", "B", opening=("0", "400"), period=("500", "500"), closing=("0", "1500")),
        ]

        assert outcome("TB-BAL-003", books).status is RuleStatus.EXCEPTION
        assert outcome("TB-BAL-004", books).status is RuleStatus.PASSED
