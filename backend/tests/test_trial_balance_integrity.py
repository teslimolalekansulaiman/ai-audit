"""Whether the trial balance file itself holds together.

Its companion is ``test_trial_balance_checks``, which tests the trial balance
*against the VAT return* - a comparison between two documents. Everything here
is a question the file answers about itself, asked before that comparison is
worth making: a file whose accounts do not walk supports no reconciliation, and
a difference computed from it is a property of the export.

Two things these guard, and the second is the reason the module is short.

The first is arithmetic the file can answer about itself: does each account walk
from its opening to its closing balance, do the closing debits equal the closing
credits, is an account on the file twice. Those are decidable in Python and are
decided there.

The second is everything this module deliberately does not do. What an account
is *for* - revenue, VAT control, a fixed asset, a clearing account - is not
decided here and must not be: there is no standard chart of accounts, an account
called "Sales" may be a clearing account, and a keyword list guessing between
them would put a taxpayer's liabilities into their revenue without saying so.
The checks that need that mapping wait for an auditor to confirm it, and the
test that matters most in this file is the one asserting no check here guesses.
"""

from decimal import Decimal

import pytest

from app.investigation.enums import RuleStatus
from app.rules.registry import get_rule

from .spec_fixtures import account, case, ledger

CODES = ["TB-STR-001", "TB-BAL-001", "TB-BAL-002", "TB-ACC-001", "TB-DUP-001", "TB-MOV-001", "TB-ACT-001"]


def _outcome(ctx, code: str):
    rule = get_rule(code)
    assert rule is not None, f"{code} is not registered"
    return rule.evaluate(ctx)


def _account(code, name, *, opening=None, debit=None, credit=None, closing=None, row=2):
    """One account, stated the way a trial balance states one.

    Debits positive and credits positive in their own columns, which is how the
    file writes them; the sign is the engine's to derive, not the fixture's.
    """
    return account(
        code,
        name,
        row_number=row,
        opening_debit=Decimal(opening) if opening is not None else None,
        opening_credit=None,
        period_debit=Decimal(debit) if debit is not None else None,
        period_credit=Decimal(credit) if credit is not None else None,
        closing_debit=Decimal(closing) if closing is not None else None,
        closing_credit=None,
    )


def _balanced():
    """A small trial balance that walks and balances on both sides."""
    return ledger(
        [
            account(
                "1000",
                "Bank",
                row_number=2,
                opening_debit=Decimal("1000.00"),
                period_debit=Decimal("500.00"),
                closing_debit=Decimal("1500.00"),
            ),
            account(
                "2000",
                "Trade payables",
                row_number=3,
                opening_credit=Decimal("1000.00"),
                period_credit=Decimal("500.00"),
                closing_credit=Decimal("1500.00"),
            ),
        ]
    )


class TestWhenThereIsNothingToRead:
    @pytest.mark.parametrize("code", CODES)
    def test_no_trial_balance_means_not_run_with_a_reason(self, code):
        outcome = _outcome(case(sales=[]), code)
        assert outcome.status is RuleStatus.NOT_RUN
        assert outcome.skipped_reason

    @pytest.mark.parametrize("code", CODES)
    def test_an_empty_trial_balance_is_not_a_clean_one(self, code):
        assert _outcome(case(books=[]), code).status is RuleStatus.NOT_RUN


class TestTheShapeOfTheFile:
    def test_a_complete_export_passes(self):
        outcome = _outcome(case(books=_balanced()), "TB-STR-001")
        assert outcome.status is RuleStatus.PASSED
        assert outcome.metrics["accounts"] == "2"

    def test_an_absent_column_is_reported_as_a_fact_about_the_file(self):
        books = ledger(_balanced().accounts, missing=["period_debit", "period_credit"])
        outcome = _outcome(case(books=books), "TB-STR-001")
        assert outcome.status is RuleStatus.WARNING
        assert "period debit" in outcome.summary


class TestTheWalk:
    def test_an_account_that_walks_passes(self):
        outcome = _outcome(case(books=_balanced()), "TB-BAL-001")
        assert outcome.status is RuleStatus.PASSED
        assert outcome.metrics["accounts_tested"] == "2"

    def test_an_account_that_does_not_walk_is_an_exception(self):
        books = ledger([_account("4000", "Revenue", opening="1000", debit="500", closing="9000")])
        outcome = _outcome(case(books=books), "TB-BAL-001")
        assert outcome.status is RuleStatus.EXCEPTION
        assert outcome.amount_affected == Decimal("7500.00")
        assert outcome.exceptions[0].computed["closing_computed"] == "1500.00"

    def test_a_file_of_closing_balances_only_declines_rather_than_passing(self):
        """The common export. Declining is the honest answer."""
        books = ledger([_account("4000", "Revenue", closing="9000")])
        outcome = _outcome(case(books=books), "TB-BAL-001")
        assert outcome.status is RuleStatus.NOT_RUN
        assert "opening balance, a period movement and a closing balance" in outcome.skipped_reason

    def test_one_account_out_among_many_is_still_found(self):
        """A trial balance can balance overall and still hold a row that does
        not walk, and that row is where a column was read backwards."""
        good = _balanced().accounts
        bad = _account("3000", "Suspense", opening="0", debit="100", closing="900", row=4)
        outcome = _outcome(case(books=ledger([*good, bad])), "TB-BAL-001")
        assert outcome.status is RuleStatus.EXCEPTION
        assert outcome.metrics["accounts_out"] == "1"
        assert outcome.metrics["accounts_tested"] == "3"


class TestTheControl:
    def test_a_balanced_closing_position_passes(self):
        outcome = _outcome(case(books=_balanced()), "TB-BAL-002")
        assert outcome.status is RuleStatus.PASSED
        assert outcome.metrics["closing_debits"] == "1500.00"

    def test_an_unbalanced_closing_position_is_an_exception(self):
        books = ledger(
            [
                account("1000", "Bank", closing_debit=Decimal("1500.00"), closing_credit=None),
                account("2000", "Payables", closing_debit=None, closing_credit=Decimal("900.00")),
            ]
        )
        outcome = _outcome(case(books=books), "TB-BAL-002")
        assert outcome.status is RuleStatus.EXCEPTION
        assert outcome.amount_affected == Decimal("600.00")
        assert "missing" in outcome.summary

    def test_a_file_stating_no_closing_balance_declines(self):
        books = ledger([account("4000", "Revenue", closing_debit=None, closing_credit=None)])
        assert _outcome(case(books=books), "TB-BAL-002").status is RuleStatus.NOT_RUN


class TestTheIdentity:
    def test_a_file_that_names_its_accounts_passes(self):
        assert _outcome(case(books=_balanced()), "TB-ACC-001").status is RuleStatus.PASSED

    def test_a_row_naming_no_account_cannot_be_mapped(self):
        books = ledger([*_balanced().accounts, account(None, None, row_number=9)])
        outcome = _outcome(case(books=books), "TB-ACC-001")
        assert outcome.status is RuleStatus.WARNING
        assert outcome.metrics["without_identity"] == "1"

    def test_one_code_under_two_names_cannot_be_mapped_either(self):
        books = ledger(
            [
                account("4000", "Sales revenue", row_number=2),
                account("4000", "Other income", row_number=3),
            ]
        )
        outcome = _outcome(case(books=books), "TB-ACC-001")
        assert outcome.status is RuleStatus.WARNING
        assert outcome.metrics["codes_with_more_than_one_name"] == "1"
        assert "Sales revenue" in outcome.exceptions[0].computed["names"]


class TestDuplicates:
    def test_a_clean_file_passes(self):
        assert _outcome(case(books=_balanced()), "TB-DUP-001").status is RuleStatus.PASSED

    def test_a_file_appended_to_itself_is_found(self):
        accounts = _balanced().accounts
        outcome = _outcome(case(books=ledger([*accounts, *accounts])), "TB-DUP-001")
        assert outcome.status is RuleStatus.WARNING
        assert outcome.metrics["value_repeated"] == "3000.00"

    def test_a_repeated_code_with_different_figures_is_not_reported(self):
        """A cost centre the schema does not read looks exactly like this."""
        books = ledger(
            [
                account("4000", "Revenue", row_number=2, closing_debit=Decimal("100.00")),
                account("4000", "Revenue", row_number=3, closing_debit=Decimal("250.00")),
            ]
        )
        assert _outcome(case(books=books), "TB-DUP-001").status is RuleStatus.PASSED


class TestWhetherThePeriodCanBeMeasured:
    def test_a_file_stating_movements_says_so(self):
        outcome = _outcome(case(books=_balanced()), "TB-MOV-001")
        assert outcome.status is RuleStatus.PASSED
        assert outcome.metrics["basis"] == "period movement, as stated"

    def test_a_file_of_balances_only_says_what_it_would_have_to_infer(self):
        """A closing balance is not a period's revenue unless the account was
        reset, and comparing one with a quarter's return reports an artefact."""
        books = ledger(
            [
                account(
                    "4000",
                    "Revenue",
                    period_debit=None,
                    period_credit=None,
                    opening_debit=Decimal("0.00"),
                    closing_debit=Decimal("9000.00"),
                )
            ]
        )
        outcome = _outcome(case(books=books), "TB-MOV-001")
        assert outcome.status is RuleStatus.WARNING
        assert outcome.metrics["basis"] == "the difference between two balances"
        assert "reset" in outcome.summary

    def test_a_file_stating_neither_says_nothing_can_be_taken_from_it(self):
        books = ledger(
            [
                account(
                    "4000",
                    "Revenue",
                    period_debit=None,
                    period_credit=None,
                    closing_debit=None,
                    closing_credit=None,
                )
            ]
        )
        outcome = _outcome(case(books=books), "TB-MOV-001")
        assert outcome.status is RuleStatus.WARNING
        assert outcome.metrics["basis"] == "none"


class TestTheActivitySignal:
    def test_a_file_where_every_account_moved_passes(self):
        assert _outcome(case(books=_balanced()), "TB-ACT-001").status is RuleStatus.PASSED

    def test_a_balance_with_no_movement_is_measured_not_judged(self):
        books = ledger(
            [
                account(
                    "1500",
                    "Dormant account",
                    period_debit=Decimal("0.00"),
                    period_credit=Decimal("0.00"),
                    closing_debit=Decimal("4000.00"),
                )
            ]
        )
        outcome = _outcome(case(books=books), "TB-ACT-001")
        assert outcome.status is RuleStatus.WARNING
        assert outcome.metrics["balance_without_movement"] == "1"
        assert "ordinary" in outcome.summary


class TestWhatIsDeliberatelyNotDecidedHere:
    """The mapping gates. Every one of them waits for an auditor.

    This is the assertion that matters most in the file: the checks here are
    allowed to be fewer than an auditor might want, and are not allowed to guess
    what an account is for in order to be more. A chart of accounts calls the
    same account a dozen things, an account named "Sales" may be a clearing
    account, and a vocabulary guessing between them puts a taxpayer's
    liabilities into their revenue without saying so.
    """

    #: The words a guess would have to match on. Their absence from the module's
    #: literals is what says no guess is being made.
    ROLES = ("revenue", "sales", "vat control", "output vat", "input vat", "fixed asset")

    def test_no_check_here_decides_what_an_account_is_for(self):
        from .test_engine_neutrality import APP, _literals

        literals = [value.lower() for value in _literals(APP / "rules" / "trial_balance.py")]
        for word in self.ROLES:
            assert not any(word in literal for literal in literals), (
                f"a trial balance check matches on {word!r}. What an account is for is the "
                "auditor's to confirm; no chart of accounts is standard enough to guess from."
            )

    def test_nothing_here_reaches_for_the_keyword_account_matcher(self):
        """``LedgerAccountView.matches`` exists and nothing in the application
        calls it. A check here calling it would be the first, and the first use
        of a keyword matcher over account names is the defect."""
        from pathlib import Path as _Path

        source = (
            _Path(__file__).resolve().parents[1] / "app" / "rules" / "trial_balance.py"
        ).read_text(encoding="utf-8")
        assert ".matches(" not in source and ".find(" not in source, (
            "a check here reached for the keyword account matcher. It exists for the "
            "reconciliations an auditor has already mapped, not for deciding the mapping."
        )
