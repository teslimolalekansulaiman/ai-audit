"""A settled chart says what it does not hold.

A construction company declared 600,869.57 of sales and 90,130.44 of output tax.
Its trial balance had no revenue account, no output tax account and no
receivable - every account on it confirmed, none of them any of those. The
strongest sign on the file after the car, and the platform said nothing: a
comparison over the books found no revenue account, read that as the books not
stating revenue, and declined.

On a chart still being read that is right - the account nobody has placed may be
the revenue. On a chart where every account has been confirmed it is wrong: the
books state that they hold no revenue, and nil is a figure to put against the
return. So the comparisons run against nil there, and say why it is nil; and a
chart with anything unsettled on it - an account unread, or one read only on a
model's proposal - declines exactly as before.
"""

from __future__ import annotations

from decimal import Decimal

from app.domain.accounts import AccountRole
from app.investigation.enums import ReconciliationKind, ReconciliationStatus, RuleStatus
from app.rules import recon_bridges, recon_runner  # noqa: F401 - registers the builders
from app.rules.registry import all_rules, execute

from .spec_fixtures import account, case, vat_return

D = Decimal

RETURN = vat_return(
    amounts={"standard_rated_sales": D("600869.57"), "total_sales": D("600869.57")},
    vats={"standard_rated_sales": D("90130.44")},
)


def _chart(*, equity_role=AccountRole.EQUITY_CAPITAL, settled=True):
    return [
        account("1100", "Bank", debit=D("2730000.00"), role=AccountRole.CASH_AND_BANK),
        account("2100", "Input VAT", debit=D("355086.95"), role=AccountRole.VAT_INPUT),
        account("3100", "Owner", credit=D("1550000.00"), role=equity_role, settled=settled),
    ]


def _results(ctx):
    return {r.spec.kind: r for r in recon_runner.run(ctx)}


def _rules(ctx, *codes):
    return {
        e.rule.spec.code: e.outcome
        for e in execute(ctx, rules=[r for r in all_rules() if r.spec.code in codes])
    }


class TestEverythingConfirmed:
    def setup_method(self):
        self.ctx = case(books=_chart(), returned=RETURN)

    def test_the_chart_is_settled(self):
        assert self.ctx.ledger().chart_settled
        assert self.ctx.ledger().none_of(AccountRole.REVENUE_TRADING, AccountRole.REVENUE_OTHER)
        assert not self.ctx.ledger().none_of(AccountRole.VAT_INPUT)

    def test_declared_sales_are_put_against_no_revenue(self):
        found = _results(self.ctx)[ReconciliationKind.BOOKS_REVENUE_VS_RETURN]
        assert found.status is ReconciliationStatus.UNEXPLAINED
        assert found.bridge.declared == D("0.00")
        assert found.bridge.reconstructed == D("600869.57")
        assert "every account on it has been confirmed - so the books record none" in (
            found.bridge.declared_source
        )

    def test_declared_output_tax_is_put_against_no_control_account(self):
        found = _results(self.ctx)[ReconciliationKind.BOOKS_OUTPUT_VAT]
        assert found.status is ReconciliationStatus.UNEXPLAINED
        assert found.bridge.reconstructed == D("0.00")
        assert "no account on it is an output VAT control account" in found.bridge.reconstructed_source

    def test_the_trial_balance_rules_fire_on_it(self):
        outcomes = _rules(self.ctx, "EV-TB-001", "EV-TB-002")
        assert outcomes["EV-TB-001"].status is RuleStatus.EXCEPTION
        assert outcomes["EV-TB-001"].metrics["trial_balance_revenue"] == "0.00"
        assert "every account on it has been confirmed" in outcomes["EV-TB-001"].metrics["basis"]
        assert outcomes["EV-TB-002"].status is RuleStatus.EXCEPTION
        assert outcomes["EV-TB-002"].vat_impact == D("90130.44")


class TestAChartStillBeingRead:
    def test_an_account_nobody_placed_keeps_the_comparison_declined(self):
        ctx = case(books=_chart(equity_role=None), returned=RETURN)
        assert not ctx.ledger().chart_settled
        found = _results(ctx)
        assert (
            found[ReconciliationKind.BOOKS_REVENUE_VS_RETURN].status is not ReconciliationStatus.UNEXPLAINED
        )
        assert found[ReconciliationKind.BOOKS_OUTPUT_VAT].status is not ReconciliationStatus.UNEXPLAINED
        for outcome in _rules(ctx, "EV-TB-001", "EV-TB-002").values():
            assert outcome.status is RuleStatus.NOT_RUN

    def test_a_role_only_a_model_proposed_is_not_a_settled_chart(self):
        """The absence would rest on a reading nobody agreed."""
        ctx = case(books=_chart(settled=False), returned=RETURN)
        assert not ctx.ledger().chart_settled
        for outcome in _rules(ctx, "EV-TB-001", "EV-TB-002").values():
            assert outcome.status is RuleStatus.NOT_RUN


class TestAChartThatHoldsIt:
    def test_a_revenue_account_is_still_read_as_itself(self):
        chart = [*_chart(), account("4000", "Sales", credit=D("600869.57"), role=AccountRole.REVENUE_TRADING)]
        ctx = case(books=chart, returned=RETURN)
        assert _rules(ctx, "EV-TB-001")["EV-TB-001"].status is RuleStatus.PASSED
