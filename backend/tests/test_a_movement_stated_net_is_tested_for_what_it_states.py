"""A trial balance whose movement is one signed column, put to the checks.

The parser keeps such a movement out of the debit and credit columns on purpose:
it is the two sides already cancelled against each other, and an account billed
a million and settled a million moved by nothing. What is tested here is the
consequence, which is a pair of opposite mistakes this engine must not make.

**Declining everything** would be the safe-looking one, and it is the failure
working rule 2 calls declining as a last resort. What the account moved by is
what most of these checks ask for, and a net column is that figure. A file
stating it is not a file stating nothing, and treating it as one would turn a
readable trial balance into a screen of NOT RUN.

**Reading it as a gross figure** is the other, and it is worse, because it
reports a difference that is an artefact of the file as a finding about the
taxpayer. The comparisons that need one side alone - what customers were
billed, what stock went out - must find nothing and say why.

So each check below is asked which of the two it is, and the ones that can run
say on what basis they ran.
"""

from datetime import date
from decimal import Decimal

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
    opening: str | None = None,
    net: str | None = None,
    closing: str | None = None,
) -> LedgerAccountView:
    """One line of the shape this file has: balances split, movement net.

    The balances arrive split because the parser splits a signed balance by its
    sign and loses nothing doing it. The movement does not, which is the whole
    subject here.
    """

    def side(value):
        if value is None:
            return None, None
        amount = D(value)
        return (None, -amount) if amount < 0 else (amount, None)

    opening_debit, opening_credit = side(opening)
    closing_debit, closing_credit = side(closing)
    return LedgerAccountView(
        row_id=row,
        row_number=row,
        gl_account_code=code,
        account_name=name,
        account_type=None,
        opening_debit=opening_debit,
        opening_credit=opening_credit,
        period_debit=None,
        period_credit=None,
        closing_debit=closing_debit,
        closing_credit=closing_credit,
        period_net=D(net) if net is not None else None,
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


#: Two accounts, each walking, and netting against each other as a complete
#: ledger's movements must.
NETTED = [
    account(2, "1100", "Receivables", opening="1000", net="300", closing="1300"),
    account(3, "4000", "Revenue", opening="-1000", net="-300", closing="-1300"),
]


class TestTheChecksThatOnlyNeedTheNetting:
    def test_each_account_still_walks_from_one_end_to_the_other(self):
        """TB-BAL-001. Opening plus movement against closing is a question
        about the netting, and a net column answers it exactly."""
        got = outcome("TB-BAL-001", NETTED)
        assert got.status is RuleStatus.PASSED
        assert got.metrics["accounts_tested"] == "2"

    def test_and_an_account_that_does_not_walk_is_still_caught(self):
        books = [
            account(2, "1100", "Receivables", opening="1000", net="300", closing="1900"),
            account(3, "4000", "Revenue", opening="-1000", net="-300", closing="-1300"),
        ]
        got = outcome("TB-BAL-001", books)
        assert got.status is RuleStatus.EXCEPTION
        assert got.metrics["accounts_out"] == "1"

    def test_activity_is_measured_against_the_closing_balance(self):
        """TB-ACT-001 asks whether accounts hold a balance and no movement.
        That comparison is about the netting too."""
        assert outcome("TB-ACT-001", NETTED).status is RuleStatus.PASSED


class TestTheControlDegradesRatherThanDeclining:
    """TB-BAL-004. There are no two columns to put against each other, and the
    statement double entry makes about a complete ledger survives anyway: its
    net movements add to nothing. That tests strictly less - two errors
    cancelling inside one account are invisible to it - and far more than a
    NOT RUN on a file that did state its movement."""

    def test_a_ledger_whose_movements_net_to_nothing_passes(self):
        got = outcome("TB-BAL-004", NETTED)
        assert got.status is RuleStatus.PASSED
        assert got.metrics["accounts_tested"] == "2"

    def test_and_says_it_tested_the_weaker_question(self):
        got = outcome("TB-BAL-004", NETTED)
        assert got.metrics["basis"] == "movement stated net of its two sides"
        assert "what was posted each way is not tested" in got.summary

    def test_movements_that_do_not_net_to_nothing_are_an_exception(self):
        books = [
            account(2, "1100", "Receivables", opening="1000", net="300", closing="1300"),
            account(3, "4000", "Revenue", opening="-1000", net="-250", closing="-1250"),
        ]
        got = outcome("TB-BAL-004", books)
        assert got.status is RuleStatus.EXCEPTION
        assert got.metrics["difference"] == "50.00"

    def test_a_file_stating_no_movement_at_all_still_declines(self):
        """The degradation reaches as far as a stated figure and no further."""
        books = [
            account(2, "1100", "Receivables", opening="1000", closing="1300"),
            account(3, "4000", "Revenue", opening="-1000", closing="-1300"),
        ]
        got = outcome("TB-BAL-004", books)
        assert got.status is RuleStatus.NOT_RUN
        assert "nor a movement for it in any other form" in got.summary


class TestWhatTheFileCannotAnswerIsSaidOutLoud:
    """TB-MOV-001, which exists so the answer is on the screen once instead of
    being repeated as a decline inside every comparison below it."""

    def test_a_net_movement_is_reported_as_neither_a_pass_nor_a_file_of_balances(self):
        got = outcome("TB-MOV-001", NETTED)
        assert got.status is RuleStatus.WARNING
        assert got.metrics["basis"] == "period movement, stated net of its two sides"

    def test_it_names_what_cannot_run_on_this_extract(self):
        got = outcome("TB-MOV-001", NETTED)
        assert "what was posted each way is not" in got.summary
        assert "billed a million and settled a million" in got.summary

    def test_and_counts_how_much_of_the_file_states_each(self):
        got = outcome("TB-MOV-001", NETTED)
        assert got.metrics["stating_a_movement"] == "2"
        assert got.metrics["stating_both_sides"] == "0"

    def test_a_file_stating_both_sides_still_passes(self):
        both = [
            LedgerAccountView(
                row_id=2,
                row_number=2,
                gl_account_code="1100",
                account_name="Receivables",
                account_type=None,
                opening_debit=None,
                opening_credit=None,
                period_debit=D("500"),
                period_credit=D("200"),
                closing_debit=None,
                closing_credit=None,
            )
        ]
        got = outcome("TB-MOV-001", both)
        assert got.status is RuleStatus.PASSED
        assert got.metrics["basis"] == "period movement, as stated"


class TestTheComparisonsNeedingOneSideFindNothing:
    """The other half, and the reason ``period_net`` is a column of its own.

    ``_one_side`` is what the receivables and inventory reconciliations are
    built on, and it reads the two movement columns because a figure there was
    stated by the taxpayer's system rather than inferred by us. A net movement
    written into them would be read as a gross one.
    """

    def test_the_view_separates_stating_a_movement_from_stating_its_sides(self):
        ledger = LedgerView(dataset_id="tb", accounts=NETTED)
        assert ledger.states_movement is True
        assert ledger.states_both_sides is False

    def test_one_side_declines_on_a_net_movement(self):
        from app.rules.recon_bridges import _one_side

        assert _one_side(NETTED, debit=True) is None
        assert _one_side(NETTED, debit=False) is None

    def test_but_the_netting_is_available_to_the_bridges_that_want_it(self):
        from app.rules.recon_bridges import _movement

        # Credits less debits, which is how a revenue account moves.
        assert _movement([NETTED[1]]) == D("300.00")

    def test_and_the_bridge_says_which_basis_it_used(self):
        from app.rules.recon_bridges import _basis

        ledger = LedgerView(dataset_id="tb", accounts=NETTED)
        # The prefix, because the sentence now also says how much of the chart
        # the figure saw and these accounts carry no confirmed role. Which basis
        # was chosen is what this asserts, and it leads.
        assert _basis(ledger, NETTED).startswith("the period's movement, stated net of its two sides")

    def test_a_file_stating_neither_is_still_the_balances_basis(self):
        from app.rules.recon_bridges import _basis

        books = [account(2, "1100", "Receivables", opening="1000", closing="1300")]
        ledger = LedgerView(dataset_id="tb", accounts=books)
        assert _basis(ledger, books).startswith("the difference between opening and closing balances")
