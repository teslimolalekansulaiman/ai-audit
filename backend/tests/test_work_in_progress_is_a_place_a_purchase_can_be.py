"""The third place a purchase can be sitting when it is not a cost of sale.

`BOOKS_INVENTORY` tests the taxpayer's likeliest explanation for heavy
purchases and light sales: the goods were bought and have not been sold yet. It
named one place they could be - stock - and the catalogue entry beside it has
always listed "goods in production or work in progress" among what the
comparison explains.

A manufacturer holds most of it in the second. Goods that went into production
are no longer stock and are not yet a cost of sale, so until this was named the
whole work-in-progress movement landed in the unexplained residual - and the
explanation the taxpayer would have given was the one the comparison had left
out.

`WORK_IN_PROGRESS` has been in the account taxonomy since it was written. An
auditor could confirm an account into it and nothing on the platform read the
answer.
"""

from datetime import date
from decimal import Decimal

from app.domain.accounts import AccountRole
from app.domain.money import MaterialityPolicy, TolerancePolicy
from app.investigation.enums import DatasetKind, ReconciliationKind
from app.rules.recon_bridges import books_inventory
from app.rules.registry import (
    LedgerAccountView,
    LedgerView,
    RegisterView,
    RuleContext,
)

D = Decimal


def account(row: int, code: str, name: str, role: AccountRole, period: tuple[str, str]):
    return LedgerAccountView(
        row_id=row,
        row_number=row,
        gl_account_code=code,
        account_name=name,
        account_type=None,
        opening_debit=None,
        opening_credit=None,
        period_debit=D(period[0]),
        period_credit=D(period[1]),
        closing_debit=None,
        closing_credit=None,
        role=role,
    )


def context(accounts, *, purchases="1000000.00"):
    return RuleContext(
        datasets={
            DatasetKind.TRIAL_BALANCE: LedgerView(dataset_id="tb", accounts=accounts),
            DatasetKind.PURCHASE_REGISTER: RegisterView(
                dataset_id="pr",
                kind=DatasetKind.PURCHASE_REGISTER,
                rows=[],
                total_amount=D(purchases),
            ),
        },
        tolerance=TolerancePolicy(),
        materiality=MaterialityPolicy(),
        round_number=1,
        period_from=date(2025, 10, 1),
        period_to=date(2025, 12, 31),
    )


COST = account(2, "5000", "Cost of sales", AccountRole.COST_OF_SALES, ("600000.00", "0.00"))
STOCK = account(3, "1400", "Inventory", AccountRole.INVENTORY, ("150000.00", "0.00"))
WIP = account(4, "1450", "Work in progress", AccountRole.WORK_IN_PROGRESS, ("250000.00", "0.00"))


class TestWorkInProgressIsNamed:
    def test_the_bridge_carries_an_item_for_it(self):
        bridge = books_inventory(context([COST, STOCK, WIP]))

        assert bridge is not None
        assert any("work in progress" in item.label.lower() for item in bridge.items)

    def test_it_is_read_from_confirmed_accounts_only(self):
        """The role is the auditor's answer, and the money follows it."""
        bridge = books_inventory(context([COST, STOCK, WIP]))
        wip = next(item for item in bridge.items if "work in progress" in item.label.lower())

        assert "confirmed as work in progress" in wip.source

    def test_a_ledger_with_none_names_none(self):
        bridge = books_inventory(context([COST, STOCK]))

        assert not any("work in progress" in item.label.lower() for item in bridge.items)

    def test_an_account_that_did_not_move_is_not_an_explanation(self):
        still = account(4, "1450", "Work in progress", AccountRole.WORK_IN_PROGRESS, ("0.00", "0.00"))
        bridge = books_inventory(context([COST, STOCK, still]))

        assert not any("work in progress" in item.label.lower() for item in bridge.items)


class TestItClosesTheGapItShould:
    def test_a_build_in_production_explains_its_own_movement(self):
        """Purchases of 1,000,000 against 600,000 charged to cost, with 150,000
        still in stock and 250,000 in production, is fully explained. Without
        the second the comparison leaves 250,000 unexplained and the taxpayer's
        true answer is the one it did not carry."""
        with_wip = books_inventory(context([COST, STOCK, WIP]))
        without = books_inventory(context([COST, STOCK]))

        assert abs(with_wip.unexplained) < abs(without.unexplained)

    def test_it_lands_on_the_purchases_side(self):
        """A build debits the account, so the money went out and belongs beside
        the purchases rather than beside what was charged to cost."""
        bridge = books_inventory(context([COST, STOCK, WIP]))
        wip = next(item for item in bridge.items if "work in progress" in item.label.lower())

        assert wip.amount < 0, "a build is money spent, and sits on the side the spending did"

    def test_the_comparison_is_still_the_same_one(self):
        bridge = books_inventory(context([COST, STOCK, WIP]))

        assert bridge.kind is ReconciliationKind.BOOKS_INVENTORY
        assert bridge.reconstructed == D("1000000.00")
