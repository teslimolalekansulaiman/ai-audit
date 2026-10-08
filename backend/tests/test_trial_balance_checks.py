"""The two checks that read the taxpayer's own books against their return.

EV-TB-001 and EV-TB-002 test the VAT return against the trial balance rather
than against the registers it was compiled from - an independent third source,
which is what makes them worth having. Both were unreachable.

The rules read ``getattr(trial, "rows", [])``. The engine builds a
:class:`LedgerView`, which has ``.accounts``. The default swallowed the
mismatch, the loop never ran, and every case with a trial balance was told:

    EV-TB-001  NOT_RUN  "No revenue accounts were identified in the trial balance."
    EV-TB-002  NOT_RUN  "No output VAT control account was identified in the trial balance."

Which is worse than a silent skip. Those statements are about the document, and
they were false: the file said REVENUE on two accounts and OUTPUT_VAT on a
third. An auditor reading that goes back to the taxpayer for a trial balance
they already hold, correctly parsed.

The tests that should have caught it drove the rule through a hand-built object
with a ``.rows`` list of ``{"category", "credit", "debit"}`` dicts - a shape the
application builds nowhere. They passed against a fixture, not against the
engine. Everything below is built from the view the orchestrator actually
constructs.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.domain.accounts import AccountRole
from app.domain.money import MaterialityPolicy, TolerancePolicy
from app.investigation.enums import DatasetKind, RuleStatus
from app.rules.registry import (
    LedgerAccountView,
    LedgerView,
    ReturnView,
    RuleContext,
    execute,
    get_rule,
)

D = Decimal


#: How the file's own type column maps onto a confirmed role, for the fixtures
#: below. Not a mapping the engine performs: the classification screen proposes
#: the file's stated type and an auditor confirms it, and these tests stand
#: downstream of that having happened.
_CONFIRMED = {
    "REVENUE": AccountRole.REVENUE_TRADING,
    "OUTPUT_VAT": AccountRole.VAT_OUTPUT,
    "INPUT_VAT": AccountRole.VAT_INPUT,
    "EXPENSE": AccountRole.EXPENSE_OPERATING,
    "ASSET": AccountRole.RECEIVABLES,
}


def account(
    row: int,
    code: str,
    name: str,
    kind: str | None,
    *,
    period: tuple[str, str] | None = None,
    closing: tuple[str, str] | None = None,
    role: AccountRole | None = _CONFIRMED,
) -> LedgerAccountView:
    """One trial balance line, in the shape orchestrator.py builds.

    ``role`` defaults to the role an auditor would have confirmed for an account
    the file typed this way, because these tests are about the arithmetic that
    runs after the classification is settled. Pass ``role=None`` for an account
    nobody has confirmed - which is what the gate declines on.
    """
    period_debit, period_credit = (D(period[0]), D(period[1])) if period else (None, None)
    closing_debit, closing_credit = (D(closing[0]), D(closing[1])) if closing else (None, None)
    settled = _CONFIRMED.get((kind or "").strip().upper()) if role is _CONFIRMED else role
    return LedgerAccountView(
        row_id=row,
        row_number=row,
        gl_account_code=code,
        account_name=name,
        account_type=kind,
        opening_debit=None,
        opening_credit=None,
        period_debit=period_debit,
        period_credit=period_credit,
        closing_debit=closing_debit,
        closing_credit=closing_credit,
        role=settled,
    )


#: The trial balance from the seeded case, as it is actually stored: typed
#: accounts, period columns stated, opening and closing absent.
CASE_SIX = [
    account(2, "4000", "Revenue - goods", "REVENUE", period=("0.00", "35104969.22")),
    account(3, "4010", "Revenue - services", "REVENUE", period=("0.00", "7705968.85")),
    account(4, "2100", "Output VAT control", "OUTPUT_VAT", period=("0.00", "6062614.75")),
    account(5, "1300", "Input VAT control", "INPUT_VAT", period=("2843531.18", "0.00")),
    account(6, "5000", "Cost of sales", "EXPENSE", period=("20425069.79", "0.00")),
    account(7, "1100", "Trade receivables", "ASSET", period=("25604951.85", "0.00")),
]


def context(accounts: list[LedgerAccountView], *, declared_sales="42810938.07", output_vat="5986665.25"):
    return RuleContext(
        datasets={
            DatasetKind.VAT_RETURN: ReturnView(
                "return",
                {"total_sales": D(declared_sales)},
                {"standard_rated_sales": D(output_vat)},
                date(2025, 1, 1),
                date(2025, 3, 31),
            ),
            DatasetKind.TRIAL_BALANCE: LedgerView(dataset_id="tb", accounts=accounts),
        },
        tolerance=TolerancePolicy(),
        materiality=MaterialityPolicy(),
        round_number=1,
        period_from=date(2025, 1, 1),
        period_to=date(2025, 3, 31),
    )


def outcome(code: str, ctx: RuleContext):
    return execute(ctx, [get_rule(code)])[0].outcome


class TestTheChecksReachTheAccounts:
    """The defect itself: the view the engine builds, read by the rule."""

    def test_revenue_is_read_from_a_real_ledger_view(self):
        """35,104,969.22 + 7,705,968.85 against 42,810,938.07 declared."""
        result = outcome("EV-TB-001", context(CASE_SIX))
        assert result.status is RuleStatus.PASSED
        assert result.metrics["trial_balance_revenue"] == "42810938.07"
        assert result.metrics["revenue_accounts"] == "2"

    def test_the_output_vat_difference_is_found(self):
        """6,062,614.75 in the books against 5,986,665.25 on the return.

        The signal this rule exists for, and the one the case screen has never
        shown: the register, the return and the books give three different
        figures, and only two of them were ever compared.
        """
        result = outcome("EV-TB-002", context(CASE_SIX))
        assert result.status is RuleStatus.EXCEPTION
        assert result.metrics["control_account"] == "6062614.75"
        assert result.metrics["difference"] == "-75949.50"
        assert "75,949.50" in result.summary

    def test_only_the_accounts_the_file_typed_are_counted(self):
        """Input VAT is not output VAT, and cost of sales is not revenue."""
        result = outcome("EV-TB-001", context(CASE_SIX))
        assert result.metrics["revenue_accounts"] == "2"
        assert outcome("EV-TB-002", context(CASE_SIX)).metrics["control_accounts"] == "1"


class TestWhatItSaysWhenItCannot:
    """Declining is a last resort, and never silent about which."""

    def test_no_trial_balance_at_all(self):
        ctx = context([])
        ctx.datasets.pop(DatasetKind.TRIAL_BALANCE)
        assert outcome("EV-TB-001", ctx).status is RuleStatus.NOT_RUN

    def test_a_trial_balance_still_being_read_with_no_revenue_account_says_so(self):
        """And says it about the confirmed roles, not about the file being absent.

        An account nobody has placed may be the revenue, so the absence is not
        yet a statement about the books.
        """
        without = [a for a in CASE_SIX if a.account_type != "REVENUE"]
        unread = [*without, account(8, "9000", "Sundry", None, period=("0.00", "1.00"), role=None)]
        result = outcome("EV-TB-001", context(unread))
        assert result.status is RuleStatus.NOT_RUN
        assert "confirmed as" in result.summary

    def test_a_settled_trial_balance_with_no_revenue_account_records_none(self):
        """Every account confirmed and none of them revenue: the books state that
        they record none, and declared sales are compared against nil (D17)."""
        without = [a for a in CASE_SIX if a.account_type != "REVENUE"]
        result = outcome("EV-TB-001", context(without))
        assert result.status is RuleStatus.EXCEPTION
        assert result.metrics["trial_balance_revenue"] == "0.00"
        assert "every account on it has been confirmed" in result.metrics["basis"]

    def test_accounts_that_state_no_figures_are_not_read_as_zero(self):
        """A column the file never carried is absent, not nil.

        Reading it as zero would report the whole of the taxpayer's declared
        revenue as a difference against the books.
        """
        blank = [account(2, "4000", "Revenue - goods", "REVENUE")]
        result = outcome("EV-TB-001", context(blank))
        assert result.status is RuleStatus.NOT_RUN
        assert "neither a period movement nor a closing balance" in result.summary


class TestTheBasisIsStated:
    """The strongest test the columns support, and which one it was."""

    def test_period_columns_are_preferred(self):
        result = outcome("EV-TB-001", context(CASE_SIX))
        assert result.metrics["basis"] == "period movement"

    def test_a_closing_only_trial_balance_is_still_tested(self):
        """Weaker than the movement, far stronger than declining."""
        closing_only = [
            account(2, "4000", "Revenue - goods", "REVENUE", closing=("0.00", "35104969.22")),
            account(3, "4010", "Revenue - services", "REVENUE", closing=("0.00", "7705968.85")),
        ]
        result = outcome("EV-TB-001", context(closing_only))
        assert result.status is RuleStatus.PASSED
        assert result.metrics["basis"] == "closing balance"
        assert result.metrics["trial_balance_revenue"] == "42810938.07"

    @pytest.mark.parametrize("code", ["EV-TB-001", "EV-TB-002"])
    def test_every_answer_names_the_basis_it_used(self, code):
        assert outcome(code, context(CASE_SIX)).metrics["basis"]


class TestTheArithmetic:
    def test_credits_less_debits_for_a_credit_natured_account(self):
        """A revenue account carrying a debit correction nets against it."""
        corrected = [
            account(2, "4000", "Revenue - goods", "REVENUE", period=("1000.00", "35105969.22")),
            account(3, "4010", "Revenue - services", "REVENUE", period=("0.00", "7705968.85")),
        ]
        result = outcome("EV-TB-001", context(corrected))
        assert result.metrics["trial_balance_revenue"] == "42810938.07"

    def test_a_difference_inside_tolerance_passes_and_still_reports_both(self):
        result = outcome("EV-TB-001", context(CASE_SIX, declared_sales="42810938.08"))
        assert result.status is RuleStatus.PASSED
        assert result.metrics["declared_sales"] == "42810938.08"
        assert result.metrics["trial_balance_revenue"] == "42810938.07"

    def test_the_account_type_is_read_however_it_is_cased(self):
        """The file's own type still reaches the classification as a proposal.

        It is no longer what the rule reads - see the gate below - but a file
        that types its own accounts must still be recognised as having done so,
        whatever case and spacing it used, or an auditor confirms a hundred
        accounts by hand that the file already answered.
        """
        from app.domain.accounts import parse_role

        assert parse_role(" revenue_trading ") is AccountRole.REVENUE_TRADING
        assert parse_role("Revenue Trading") is AccountRole.REVENUE_TRADING
        assert parse_role("P&L") is None


class TestNothingRunsOnAnUnconfirmedRole:
    """The gate. A model's reading of a chart of accounts is not a mapping.

    An account called `Sales` is sometimes a clearing account, and there is no
    way to tell from the file. So until an auditor has said what each account
    is, the checks that read the books decline and say what is outstanding -
    rather than analysing on a reading nobody signed and producing a figure
    that is arithmetically perfect and about nothing.
    """

    def test_an_unconfirmed_chart_declines_and_says_how_much_is_open(self):
        unsettled = [
            account(2, "4000", "Revenue - goods", "REVENUE", period=("0.00", "35104969.22"), role=None),
            account(3, "2100", "Output VAT", "OUTPUT_VAT", period=("0.00", "6062614.75"), role=None),
        ]
        result = outcome("EV-TB-001", context(unsettled))
        assert result.status is RuleStatus.NOT_RUN
        assert "2 of 2 account(s)" in result.summary
        assert "Settle the account roles" in result.summary

    def test_a_file_that_states_its_own_types_does_not_bypass_the_gate(self):
        """The taxpayer's assertion about their own books is evidence, and is
        not somebody at the authority having looked at it."""
        stated_only = [account(2, "4000", "Revenue", "REVENUE", period=("0.00", "42810938.07"), role=None)]
        assert outcome("EV-TB-001", context(stated_only)).status is RuleStatus.NOT_RUN

    def test_confirming_the_accounts_is_what_makes_it_run(self):
        settled = [account(2, "4000", "Revenue", "REVENUE", period=("0.00", "42810938.07"))]
        assert outcome("EV-TB-001", context(settled)).status is RuleStatus.PASSED

    def test_a_partly_settled_chart_still_runs_on_what_was_settled(self):
        """Declining is a last resort. Two revenue accounts confirmed and a
        suspense account left open is a weaker answer than a fully settled
        chart and a far stronger one than silence - and the outstanding count
        is on the record either way."""
        mixed = [
            *[a for a in CASE_SIX if a.account_type == "REVENUE"],
            account(9, "9999", "Suspense", None, period=("0.00", "100.00"), role=None),
        ]
        result = outcome("EV-TB-001", context(mixed))
        assert result.status is RuleStatus.PASSED
        assert result.metrics["revenue_accounts"] == "2"
