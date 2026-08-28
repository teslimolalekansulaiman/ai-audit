"""Bank statements and trial balances, read as data.

Both were untyped rows until now, which is why twenty-six of the spec's rules
could not run. The tests that matter are about the conventions real files use
and get wrong quietly: a statement that writes one amount column with the
direction beside it, a trial balance that carries movements but no closing
balances, a summary line that would double-count the population it summarises.
"""

from decimal import Decimal

import pytest

from app.ingest.statements import parse_bank_statement, parse_trial_balance


def _csv(text: str) -> bytes:
    return text.strip().encode()


class TestBankStatements:
    def test_two_amount_columns(self):
        statement = parse_bank_statement(
            _csv("""
Value Date,Narrative,Money In,Money Out,Balance
2025-01-05,Deposit from Acme,11500,,61500
2025-01-09,Supplier payment,,5750,55750
""")
        )
        assert statement.error is None
        assert statement.total_deposits == Decimal("11500.00")
        assert statement.total_withdrawals == Decimal("5750.00")

    def test_one_amount_column_with_a_direction_beside_it(self):
        """Read naively every movement lands as a deposit.

        The reconciliation is then wrong in one direction while looking
        perfectly well-formed, which is the worst shape a defect can take.
        """
        statement = parse_bank_statement(
            _csv("""
Date,Description,Type,Amount
2025-01-05,Acme receipt,Cr,11500
2025-01-09,Supplier payment,Dr,5750
""")
        )
        assert statement.total_deposits == Decimal("11500.00")
        assert statement.total_withdrawals == Decimal("5750.00")

    def test_a_negative_amount_states_its_own_direction(self):
        statement = parse_bank_statement(
            _csv("""
Date,Description,Amount
2025-01-05,Acme receipt,11500
2025-01-12,Refund issued,-2300
""")
        )
        assert statement.total_deposits == Decimal("11500.00")
        assert statement.total_withdrawals == Decimal("2300.00")

    def test_a_description_saying_paid_out_is_not_a_direction_marker(self):
        """Only the direction column decides direction.

        Scanning the row for the words would flip a receipt whose narrative
        happens to mention a payment.
        """
        statement = parse_bank_statement(
            _csv("""
Date,Narrative,Money In,Money Out
2025-01-05,Reversal of amount paid out in error,11500,
""")
        )
        assert statement.total_deposits == Decimal("11500.00")
        assert statement.total_withdrawals == Decimal("0.00")

    def test_a_summary_line_is_not_a_transaction(self):
        statement = parse_bank_statement(
            _csv("""
Value Date,Narrative,Money In,Money Out
2025-01-05,Deposit,11500,
2025-01-09,Payment,,5750
TOTAL,,11500,5750
""")
        )
        assert len(statement.lines) == 2, "a kept subtotal doubles the population"
        assert statement.skipped

    def test_the_period_comes_from_the_transactions(self):
        statement = parse_bank_statement(
            _csv("""
Value Date,Narrative,Money In,Money Out
2025-03-31,Late one,100,
2025-01-05,Early one,200,
""")
        )
        first, last = statement.period
        assert (first.isoformat(), last.isoformat()) == ("2025-01-05", "2025-03-31")

    def test_a_stated_opening_and_close_are_checked_against_the_movements(self):
        statement = parse_bank_statement(
            _csv("""
Value Date,Narrative,Money In,Money Out,Opening Balance,Closing Balance
2025-01-05,Deposit,11500,,50000,
2025-01-09,Payment,,5750,,55750
""")
        )
        assert statement.balance_walks() is True

    def test_a_statement_that_does_not_walk_says_so(self):
        """Either lines are missing or something in it is not a movement, and
        every reconciliation built on it inherits that."""
        statement = parse_bank_statement(
            _csv("""
Value Date,Narrative,Money In,Money Out,Opening Balance,Closing Balance
2025-01-05,Deposit,11500,,50000,
2025-01-09,Payment,,5750,,99999
""")
        )
        assert statement.balance_walks() is False

    def test_not_stating_both_ends_is_not_a_failure(self):
        statement = parse_bank_statement(
            _csv("""
Value Date,Narrative,Money In,Money Out
2025-01-05,Deposit,11500,
""")
        )
        assert statement.balance_walks() is None

    def test_an_unreadable_sheet_reports_rather_than_raises(self):
        statement = parse_bank_statement(_csv("just some prose\nand more of it"))
        assert statement.error
        assert statement.lines == []


class TestTrialBalances:
    def test_closing_columns(self):
        balance = parse_trial_balance(
            _csv("""
Account Code,Account Name,Closing Debit,Closing Credit
1100,Trade receivables,250000,
2100,VAT control,,44050.50
4000,Revenue,,205949.50
""")
        )
        assert balance.error is None
        assert balance.balances()
        assert balance.difference == Decimal("0.00")

    def test_movement_columns_when_that_is_all_the_export_carries(self):
        """DATA-004 asks whether it balances; it balances on whichever pair the
        file actually provides."""
        balance = parse_trial_balance(
            _csv("""
Account Code,Account Name,Debit,Credit
1100,Trade receivables,250000,
4000,Revenue,,250000
""")
        )
        assert balance.total_debits == Decimal("250000.00")
        assert balance.balances()

    def test_an_unbalanced_trial_balance_is_reported_with_the_difference(self):
        balance = parse_trial_balance(
            _csv("""
Account Code,Account Name,Debit,Credit
1100,Trade receivables,250000,
4000,Revenue,,249000
""")
        )
        assert not balance.balances()
        assert balance.difference == Decimal("1000.00")

    def test_an_account_carries_its_own_period_movement(self):
        balance = parse_trial_balance(
            _csv("""
Account Code,Account Name,Debit,Credit
2100,VAT control,10000,54050.50
""")
        )
        assert balance.accounts[0].period_movement == Decimal("-44050.50")

    def test_a_totals_row_is_not_an_account(self):
        balance = parse_trial_balance(
            _csv("""
Account Code,Account Name,Debit,Credit
1100,Trade receivables,250000,
4000,Revenue,,250000
,TOTAL,250000,250000
""")
        )
        assert len(balance.accounts) == 2
        assert balance.balances(), "counting the totals row would double everything"


class TestDelimitedFiles:
    """CSV is how accounting systems export a large register."""

    @pytest.mark.parametrize("separator", [",", ";", "\t"])
    def test_the_delimiter_is_detected(self, separator):
        header = separator.join(["Account Code", "Account Name", "Debit", "Credit"])
        row = separator.join(["1100", "Receivables", "250000", ""])
        balance = parse_trial_balance(f"{header}\n{row}".encode())
        assert balance.error is None
        assert len(balance.accounts) == 1

    def test_a_utf8_bom_does_not_corrupt_the_first_header(self):
        """Excel writes one on every CSV it saves, and it lands on column A."""
        text = "Account Code,Account Name,Debit,Credit\n1100,Receivables,250000,"
        balance = parse_trial_balance(b"\xef\xbb\xbf" + text.encode())
        assert balance.error is None
        assert balance.accounts[0].gl_account_code == "1100"
