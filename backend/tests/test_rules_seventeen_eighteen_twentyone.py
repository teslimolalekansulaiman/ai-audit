"""Three comparisons the books could answer and nobody was asking for.

All three read a trial balance an auditor has already classified, and all three
are about the same failure: a figure the books hold that no register was
compiled from, so the comparison is independent of the population the return
came out of.

What is tested here is mostly the refusal. Two of the three need one side of the
period's movement on its own - what customers were billed, what stock went out -
and a trial balance stating only balances cannot answer either, because a
balance change is the two sides already netted against each other. Producing a
number from it anyway would be the worst outcome available: an answer that looks
like the others and measures something else.
"""

from decimal import Decimal

from app.domain.accounts import AccountRole
from app.domain.money import ZERO
from app.investigation.enums import ReconciliationKind, ReconciliationStatus
from app.rules.recon_catalogue import Blocker
from app.rules.recon_runner import run

from .spec_fixtures import account, case, ledger, row, vat_return

D = Decimal


def _result(results, kind: ReconciliationKind):
    return next(r for r in results if r.kind is kind)


def _balances_only(code, name, *, debit=None, credit=None, **kwargs):
    """An account whose file states closing and opening balances and no movement.

    The shape most trial balance exports have, and the one the two one-sided
    comparisons cannot be drawn from.
    """
    return account(
        code,
        name,
        period_debit=None,
        period_credit=None,
        opening_debit=None,
        opening_credit=None,
        closing_debit=debit,
        closing_credit=credit,
        **kwargs,
    )


def _filed(**amounts):
    """A return declaring 1,000 of standard-rated sales carrying 150 of tax."""
    return vat_return(amounts={"total_sales": D("1000.00"), **amounts})


# ------------------------------------------------------- 17: advances received
class TestMoneyTakenBeforeTheSupply:
    """Rule 17. Revenue, advances and other income against what was sold.

    An advance is a liability rather than revenue, and the tax point can fall on
    the payment - so it is billed in a period the books have not recognised it
    in. Before this it was simply missing from the left-hand side, and every
    taxpayer taking deposits read as a revenue shortfall.
    """

    def _books(self, *, advance=None):
        accounts = [account("4000", "Sales revenue", credit=D("1000.00"), role=AccountRole.REVENUE_TRADING)]
        if advance is not None:
            accounts.append(
                account(
                    "2300",
                    "Customer deposits",
                    credit=advance,
                    role=AccountRole.ADVANCES_RECEIVED,
                )
            )
        return ledger(accounts)

    def test_an_advance_taken_is_named_and_closes_the_difference(self):
        """The register bills it, the books have not earned it. Without the item
        the whole deposit reads as revenue the register failed to carry."""
        results = run(
            case(
                sales=[
                    row(
                        amount_excl_vat=D("1300.00"),
                        vat_charged=D("195.00"),
                        total_incl_vat=D("1495.00"),
                    )
                ],
                books=self._books(advance=D("300.00")),
            )
        )
        found = _result(results, ReconciliationKind.BOOKS_REVENUE)
        assert found.ran
        labels = [item.label for item in found.bridge.items]
        assert any("advance account" in label for label in labels), labels
        assert found.bridge.unexplained == D("0.00")
        assert found.status is ReconciliationStatus.EXPLAINED

    def test_an_advance_released_into_revenue_moves_the_other_way(self):
        """A deposit earned this period is revenue the books hold and the
        register billed earlier. The net movement carries that case too, which
        is why it is the net and not the credits alone."""
        books = ledger(
            [
                account("4000", "Sales revenue", credit=D("1000.00"), role=AccountRole.REVENUE_TRADING),
                account(
                    "2300",
                    "Customer deposits",
                    debit=D("200.00"),
                    role=AccountRole.ADVANCES_RECEIVED,
                ),
            ]
        )
        results = run(
            case(
                sales=[row(amount_excl_vat=D("800.00"), vat_charged=D("120.00"), total_incl_vat=D("920.00"))],
                books=books,
            )
        )
        found = _result(results, ReconciliationKind.BOOKS_REVENUE)
        advance = next(i for i in found.bridge.items if "advance account" in i.label)
        assert advance.amount == D("200.00"), "released, so it sits on the books' side"
        assert found.bridge.unexplained == D("0.00")

    def test_a_taxpayer_with_no_advance_accounts_gets_no_such_item(self):
        """A comparison that names a reconciling item worth nothing has told an
        auditor about an account the taxpayer does not keep."""
        results = run(
            case(sales=[row(amount_excl_vat=D("1000.00"), vat_charged=D("150.00"))], books=self._books())
        )
        found = _result(results, ReconciliationKind.BOOKS_REVENUE)
        assert found.ran
        assert not any("advance" in item.label for item in found.bridge.items)


# ----------------------------------------------------------- 18: what was billed
class TestWhatCustomersWereBilled:
    """Rule 18. The debit side of receivables against sales including tax."""

    def _books(self, *, billed, collected=None, **kwargs):
        return ledger(
            [
                account(
                    "1200",
                    "Trade receivables",
                    period_debit=billed,
                    period_credit=collected or ZERO,
                    closing_debit=billed,
                    closing_credit=collected or ZERO,
                    role=AccountRole.RECEIVABLES,
                    **kwargs,
                )
            ]
        )

    def test_billings_agree_with_sales_including_tax(self):
        """A receivable is debited with the invoice total, so the return side
        carries its output tax. Against the net boxes this would be short by
        exactly the VAT on every case that reconciles."""
        results = run(case(returned=_filed(), books=self._books(billed=D("1150.00"))))
        found = _result(results, ReconciliationKind.BOOKS_RECEIVABLES)
        assert found.status is ReconciliationStatus.MATCHED
        assert found.bridge.declared == D("1150.00")
        assert found.bridge.reconstructed == D("1150.00"), "1,000 of sales and 150 of tax"

    def test_collections_do_not_reduce_what_was_billed(self):
        """The defect this rule exists to avoid. A customer billed a million and
        paid a million moved the account by nothing, and the net figure would
        report a taxpayer who invoiced a million as having invoiced none."""
        results = run(
            case(
                returned=_filed(),
                books=self._books(billed=D("1150.00"), collected=D("1150.00")),
            )
        )
        found = _result(results, ReconciliationKind.BOOKS_RECEIVABLES)
        assert found.ran
        assert found.bridge.declared == D("1150.00")
        assert found.status is ReconciliationStatus.MATCHED

    def test_billings_short_of_declared_sales_are_measured_and_not_asked_about(self):
        """The rule states one direction: الحركة المدينة *above* the supplies
        declared. Below it is a property of how a business sells - a supply
        settled in cash, by card or by offset raises no receivable at all - so
        reporting it as an unexplained difference would put ordinary counter
        trade in front of an auditor as a question for the taxpayer.

        The figures are untouched. What changes is the conclusion drawn from
        them, and the reason travels with it."""
        results = run(case(returned=_filed(), books=self._books(billed=D("400.00"))))
        found = _result(results, ReconciliationKind.BOOKS_RECEIVABLES)
        assert found.bridge.unexplained == D("-750.00")
        assert found.status is not ReconciliationStatus.UNEXPLAINED
        assert "raises no receivable" in found.notes[0]

    def test_a_trial_balance_stating_only_balances_declines_and_says_why(self):
        """The honest answer, and the one that took a precondition to get. The
        debits cannot be recovered from a change in balance, and a comparison
        that produced a figure from one anyway would be measuring the net."""
        books = ledger(
            [_balances_only("1200", "Trade receivables", debit=D("1150.00"), role=AccountRole.RECEIVABLES)]
        )
        found = _result(run(case(returned=_filed(), books=books)), ReconciliationKind.BOOKS_RECEIVABLES)
        assert found.bridge is None
        assert found.blocked is not None
        assert "does not state the period's debits and credits separately" in found.blocked.says

    def test_an_unclassified_chart_blocks_it_on_the_auditor_not_the_taxpayer(self):
        """Nothing reads an account until somebody has said what it is for, and
        the thing in the way is a confirmation rather than an upload."""
        books = ledger([account("1200", "Trade receivables", debit=D("1150.00"))])
        found = _result(run(case(returned=_filed(), books=books)), ReconciliationKind.BOOKS_RECEIVABLES)
        assert found.status is ReconciliationStatus.NOT_COMPARABLE
        assert found.blocked.blocker is Blocker.MAPPING

    def test_a_case_with_no_receivable_accounts_draws_nothing(self):
        books = ledger([account("4000", "Sales", credit=D("1000.00"), role=AccountRole.REVENUE_TRADING)])
        found = _result(run(case(returned=_filed(), books=books)), ReconciliationKind.BOOKS_RECEIVABLES)
        assert found.status is ReconciliationStatus.NOT_RUN


# ------------------------------------------------------- 21: stock that left
class TestStockThatLeftTheWarehouse:
    """Rule 21. Inventory credits against supplies declared.

    A bound and not an equality: stock is credited at cost and a supply is
    declared at its selling price. The margin between them is named, and what
    the comparison actually tests is the one direction margin cannot explain.
    """

    def _books(self, *, released, bought=None, extra=()):
        accounts = [
            account(
                "1400",
                "Inventory",
                period_debit=bought or ZERO,
                period_credit=released,
                closing_debit=bought or ZERO,
                closing_credit=released,
                role=AccountRole.INVENTORY,
            )
        ]
        accounts.extend(extra)
        return ledger(accounts)

    def test_a_normal_margin_is_named_and_the_comparison_closes(self):
        """600 of stock released against 1,000 declared is a 40% margin, which
        is a trading business rather than a finding."""
        found = _result(
            run(case(returned=_filed(), books=self._books(released=D("600.00")))),
            ReconciliationKind.BOOKS_INVENTORY_VS_SALES,
        )
        assert found.ran
        margin = next(i for i in found.bridge.items if "margin" in i.label)
        assert margin.amount == D("-400.00")
        assert "40.0%" in margin.label, margin.label
        assert found.bridge.unexplained == D("0.00")

    def test_stock_released_above_everything_declared_survives(self):
        """The finding. Goods left and there is no margin that explains it,
        because the cost of what went out already exceeds the selling price of
        everything the return admits to."""
        found = _result(
            run(case(returned=_filed(), books=self._books(released=D("1600.00")))),
            ReconciliationKind.BOOKS_INVENTORY_VS_SALES,
        )
        assert found.status is ReconciliationStatus.UNEXPLAINED
        assert found.bridge.unexplained == D("600.00")
        assert not any("margin" in item.label for item in found.bridge.items)

    def test_stock_bought_does_not_reduce_what_left(self):
        """Credits alone. A warehouse that took in as much as it sent out moved
        by nothing, and the net would report that nothing left it."""
        found = _result(
            run(
                case(
                    returned=_filed(),
                    books=self._books(released=D("600.00"), bought=D("600.00")),
                )
            ),
            ReconciliationKind.BOOKS_INVENTORY_VS_SALES,
        )
        assert found.bridge.declared == D("600.00")

    def test_sales_returns_are_added_back_so_both_sides_count_the_same_goods(self):
        """Goods coming back debit stock rather than reversing the credit, so
        the credits are gross of returns and the return's boxes are net."""
        contra = account(
            "4900",
            "Sales returns",
            debit=D("200.00"),
            role=AccountRole.REVENUE_CONTRA,
        )
        found = _result(
            run(
                case(
                    returned=_filed(),
                    books=self._books(released=D("600.00"), extra=[contra]),
                )
            ),
            ReconciliationKind.BOOKS_INVENTORY_VS_SALES,
        )
        returns = next(i for i in found.bridge.items if "Sales returns" in i.label)
        assert returns.amount == D("200.00")
        margin = next(i for i in found.bridge.items if "margin" in i.label)
        assert margin.amount == D("-600.00"), "1,000 declared plus 200 returned, less 600 of cost"
        assert found.bridge.unexplained == D("0.00")

    def test_a_taxpayer_holding_no_stock_draws_nothing(self):
        """How 'for trading businesses' is expressed: by what the file holds,
        never by a sector. A taxpayer with no inventory accounts has no stock
        movement, and the comparison declines rather than being withheld from
        an industry somebody listed.

        Not comparable rather than not run, because the engine did look: what
        it found was a business with no stock in its books, and it says so."""
        books = ledger([account("4000", "Sales", credit=D("1000.00"), role=AccountRole.REVENUE_TRADING)])
        found = _result(
            run(case(returned=_filed(), books=books)),
            ReconciliationKind.BOOKS_INVENTORY_VS_SALES,
        )
        assert found.status is ReconciliationStatus.NOT_COMPARABLE
        assert found.ran is False
        assert "No account confirmed as inventory was credited" in found.blocked.says

    def test_a_trial_balance_stating_only_balances_declines(self):
        books = ledger([_balances_only("1400", "Inventory", debit=D("600.00"), role=AccountRole.INVENTORY)])
        found = _result(
            run(case(returned=_filed(), books=books)),
            ReconciliationKind.BOOKS_INVENTORY_VS_SALES,
        )
        assert found.bridge is None
        assert "does not state the period's debits and credits separately" in found.blocked.says


class TestBothReadTheReturnTheSameWay:
    def test_the_sales_total_is_rebuilt_from_its_boxes_where_the_form_omits_it(self):
        """A return stating its five sales boxes and not their total has stated
        its sales. Declining on the missing total would be declining on a
        formatting choice."""
        filed = vat_return(
            amounts={
                "standard_rated_sales": D("1000.00"),
                "zero_rated_domestic_sales": D("200.00"),
                "exports": D("300.00"),
            }
        )
        books = ledger(
            [
                account(
                    "1200",
                    "Trade receivables",
                    period_debit=D("1650.00"),
                    period_credit=None,
                    closing_debit=D("1650.00"),
                    closing_credit=None,
                    role=AccountRole.RECEIVABLES,
                )
            ]
        )
        found = _result(run(case(returned=filed, books=books)), ReconciliationKind.BOOKS_RECEIVABLES)
        assert found.ran
        assert found.bridge.reconstructed == D("1650.00"), "1,500 across the boxes and 150 of tax"
        assert found.status is ReconciliationStatus.MATCHED
