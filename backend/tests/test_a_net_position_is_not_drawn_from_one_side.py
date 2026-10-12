"""The books' net VAT position is the two controls set against each other, or nothing.

Case 8's trial balance held three accounts: a bank, an input VAT control and a
payable. Nothing on it was output tax - nobody had settled whether something
was - and the net position was assembled anyway, from the input side alone:
"0 output and 1 input control account(s) set against each other". The return's
net included 90,130.44 of output tax, so all of it arrived as a difference, and
the comparison concluded that the taxpayer had declared more tax than their own
books carry. That is a property of the reading, not of the taxpayer.

An account nobody has placed is not an account the books lack. Only a settled
chart says the books hold no output tax, and then the missing side is nil and
the source says so.
"""

from decimal import Decimal

from app.domain.accounts import AccountRole
from app.investigation.enums import DatasetKind, ReconciliationKind, ReconciliationStatus
from app.rules.recon_bridges import books_net_vat
from app.rules.recon_catalogue import Blocker, spec_for
from app.rules.recon_runner import run
from app.rules.registry import LedgerAccountView

from .spec_fixtures import PERIOD, context, ledger, vat_return

D = Decimal


def account(number: int, name: str, role: AccountRole, *, debit="0.00", credit="0.00", settled=True):
    return LedgerAccountView(
        row_id=number,
        row_number=number,
        gl_account_code=str(10200000000 + number),
        account_name=name,
        account_type=None,
        opening_debit=None,
        opening_credit=None,
        period_debit=D(debit),
        period_credit=D(credit),
        closing_debit=None,
        closing_credit=None,
        period_net=None,
        role=role,
        settled=settled,
    )


BANK = account(1, "Bank", AccountRole.CASH_AND_BANK, debit="1550000.00", credit="0.00")
PAYABLE = account(3, "Credit purchases", AccountRole.PAYABLES, debit="0.00", credit="1347826.09")


def input_vat(*, settled=True):
    return account(2, "VAT on purchases", AccountRole.VAT_INPUT, debit="202173.91", settled=settled)


def books(accounts):
    return context(
        period=PERIOD,
        **{
            DatasetKind.TRIAL_BALANCE: ledger(accounts),
            DatasetKind.VAT_RETURN: vat_return(
                vats={
                    "standard_rated_sales": D("90130.44"),
                    "standard_rated_purchases": D("202174.02"),
                    "net_vat_due": D("-112043.58"),
                }
            ),
        },
    )


class TestOneControlOnAChartNobodySettled:
    def test_the_net_is_not_drawn(self):
        bridge = books_net_vat(books([BANK, input_vat(settled=False), PAYABLE]))
        assert bridge.reconstructed is None

    def test_it_says_which_side_is_missing_and_whose_it_is_to_settle(self):
        bridge = books_net_vat(books([BANK, input_vat(settled=False), PAYABLE]))
        assert "no output VAT account is identified" in bridge.withheld
        assert bridge.withheld_as is Blocker.MAPPING

    def test_the_round_reports_it_undrawn_rather_than_as_a_difference(self):
        """Not "not a question in this direction" over 90,130.33 of output tax."""
        ctx = books([BANK, input_vat(settled=False), PAYABLE])
        [result] = run(ctx, (spec_for(ReconciliationKind.BOOKS_NET_VAT),))
        assert result.status is ReconciliationStatus.NOT_RUN
        assert "no output VAT account is identified" in result.blocked.says

    def test_an_account_still_waiting_for_a_role_is_not_an_absence_either(self):
        unread = account(4, "Sundry", None, credit="90130.44")
        bridge = books_net_vat(books([BANK, input_vat(), PAYABLE, unread]))
        assert bridge.reconstructed is None


class TestOneControlOnASettledChart:
    """Every account confirmed and none of them output tax: the books record none."""

    def test_the_missing_side_is_nil(self):
        bridge = books_net_vat(books([BANK, input_vat(), PAYABLE]))
        assert bridge.reconstructed == D("-202173.91")

    def test_the_source_says_why_it_is_nil(self):
        source = books_net_vat(books([BANK, input_vat(), PAYABLE])).reconstructed_source
        assert (
            "no output VAT account - every account on it has been confirmed, so the books record none"
            in source
        )
        assert "0 output" not in source


class TestBothControls:
    def test_they_are_set_against_each_other_as_before(self):
        output = account(5, "VAT on sales", AccountRole.VAT_OUTPUT, credit="90130.44")
        bridge = books_net_vat(books([BANK, input_vat(), PAYABLE, output]))
        assert bridge.reconstructed == D("-112043.47")
        assert "1 output and 1 input control account(s) set against each other" in bridge.reconstructed_source
