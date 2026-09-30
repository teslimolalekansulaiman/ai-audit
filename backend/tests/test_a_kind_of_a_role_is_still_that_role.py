"""The taxonomy grows a second level, and nothing written against the first breaks.

A hundred and nineteen accounts from a live chart went through the
classification and twelve had no honest answer. Employee advances, a zakat
charge, gifts and samples, landed costs in transit, provisions apart from
accruals: ordinary things for a set of books to hold, each of which had to be
left unsettled - holding every rule that reads the books at a gate - or
confirmed as the nearest thing, which is worse because the figure then comes out
wrong and says nothing about being wrong. Employee advances confirmed as trade
receivables overstated what that taxpayer was taken to have invoiced by 3.9%.

Five of the new roles are kinds of roles that already existed, and that is the
part with teeth. A rule asks for what it means - every trade receivable, every
kind of stock - and the moment an auditor confirms the finer role, a rule
matching on the role alone reads nothing at all and reports a clean pass over an
empty population. So asking for a role asks for its kinds with it, and the two
comparisons that needed the distinction use it where the file offers it and are
unchanged where it does not.
"""

from decimal import Decimal

from app.domain.accounts import ROLES, AccountRole, class_of, family, natural_side, parent_of
from app.investigation.enums import ReconciliationKind
from app.rules.recon_runner import run

from .spec_fixtures import account, case, ledger, vat_return

D = Decimal


def _result(results, kind: ReconciliationKind):
    return next(r for r in results if r.kind is kind)


class TestTheShapeOfTheTaxonomy:
    def test_it_is_two_deep_and_no_deeper(self):
        """A grandchild would make family() a graph walk and a rule's population
        depend on how far down the chart went. Every level costs a reader the
        question of which one a figure was summed at, and one level buys
        everything the comparisons needed."""
        for spec in ROLES:
            if spec.parent is not None:
                assert parent_of(spec.parent) is None, (
                    f"{spec.role.value} is a kind of {spec.parent.value}, which is itself a kind of "
                    "something - the taxonomy is two deep"
                )

    def test_a_kind_of_a_role_sits_on_the_same_side_of_the_same_section(self):
        """Otherwise a rule summing a parent's family adds a debit to a credit.

        A finer receivable is still an asset carried on the debit side; a finer
        kind of stock likewise. A child that disagreed with its parent about
        either would be a different role wearing its name.
        """
        for spec in ROLES:
            if spec.parent is not None:
                assert class_of(spec.role) is class_of(spec.parent)
                assert natural_side(spec.role) is natural_side(spec.parent)

    def test_asking_for_a_role_asks_for_its_kinds(self):
        assert family(AccountRole.RECEIVABLES) == {
            AccountRole.RECEIVABLES,
            AccountRole.RECEIVABLES_DOMESTIC,
            AccountRole.RECEIVABLES_EXPORT,
        }
        assert family(AccountRole.INVENTORY) == {
            AccountRole.INVENTORY,
            AccountRole.INVENTORY_RAW_MATERIALS,
            AccountRole.INVENTORY_FINISHED_GOODS,
        }

    def test_asking_for_a_kind_asks_for_that_kind_alone(self):
        """The direction that must not widen. A rule wanting the half of a
        receivables balance that carries tax asks for the domestic role and gets
        the accounts an auditor confirmed as domestic - not the ones still at the
        parent, which are the ones nobody has separated yet."""
        assert family(AccountRole.RECEIVABLES_DOMESTIC) == {AccountRole.RECEIVABLES_DOMESTIC}

    def test_a_role_with_no_kinds_is_itself(self):
        assert family(AccountRole.VAT_OUTPUT) == {AccountRole.VAT_OUTPUT}
        assert family() == set()


class TestARuleWrittenBeforeTheKindExisted:
    """The defect the family expansion exists to prevent, stated as a rule run."""

    @staticmethod
    def _billed(role: AccountRole):
        return ledger(
            [account("1200", "Trade receivables", debit=D("2000.00"), credit=D("0.00"), role=role)]
        )

    def test_the_finer_role_is_read_by_the_rule_that_asks_for_the_parent(self):
        """Confirming an account as a domestic receivable rather than a
        receivable must not quietly empty the population a comparison reads. It
        did, and the comparison would have reported the same numbers as a file
        with no receivables at all."""
        coarse = _result(
            run(case(returned=vat_return(), books=self._billed(AccountRole.RECEIVABLES))),
            ReconciliationKind.BOOKS_RECEIVABLES,
        )
        fine = _result(
            run(case(returned=vat_return(), books=self._billed(AccountRole.RECEIVABLES_DOMESTIC))),
            ReconciliationKind.BOOKS_RECEIVABLES,
        )
        assert fine.status is coarse.status
        assert fine.bridge.declared == coarse.bridge.declared == D("2000.00")
        assert fine.bridge.unexplained == coarse.bridge.unexplained


class TestStockThatWentIntoProductionIsNotStockThatLeft:
    """TB-05, on a manufacturer's chart.

    Crediting raw materials moves them into production; crediting finished goods
    moves them out of the door. Counting both as stock released overstated it by
    23% on the first real manufacturing chart this ran against, and the whole
    point of the comparison is that stock released above everything declared is
    stock that went out with no supply behind it. An overstatement on that side
    manufactures exactly that finding.
    """

    @staticmethod
    def _stock(*pairs):
        return ledger(
            [
                account(code, name, debit=D("0.00"), credit=D(credit), role=role)
                for code, name, credit, role in pairs
            ]
        )

    def test_raw_materials_are_left_out_where_the_file_separates_them(self):
        found = _result(
            run(
                case(
                    returned=vat_return(),
                    books=self._stock(
                        ("1410", "Raw materials", "986710.51", AccountRole.INVENTORY_RAW_MATERIALS),
                        (
                            "1430",
                            "Finished goods",
                            "4199628.18",
                            AccountRole.INVENTORY_FINISHED_GOODS,
                        ),
                    ),
                )
            ),
            ReconciliationKind.BOOKS_INVENTORY_VS_SALES,
        )
        assert found.bridge.declared == D("4199628.18")
        assert "raw materials account(s) left out" in found.bridge.declared_source

    def test_and_the_whole_of_the_stock_is_read_where_it_does_not(self):
        """A chart holding its stock in one account is read whole. Deciding that
        some of a single balance is raw materials would be inventing a split the
        file never made."""
        found = _result(
            run(
                case(
                    returned=vat_return(),
                    books=self._stock(("1400", "Inventory", "5186338.69", AccountRole.INVENTORY)),
                )
            ),
            ReconciliationKind.BOOKS_INVENTORY_VS_SALES,
        )
        assert found.bridge.declared == D("5186338.69")
        assert "left out" not in found.bridge.declared_source


class TestAnExportReceivableNeverCarriedTheTax:
    """TB-02, on the chart where every billed customer was abroad.

    A receivable on an export rises by the net, because the supply is zero rated.
    Put against a total carrying all of the output tax, that tax faces accounts
    which could not have held any, and it reads as a difference nobody can
    explain. Both sides stay whole - removing a population loses what it had to
    say - and the export half's own mismatch is named and taken out of the
    residual, leaving the receivables that could have carried tax against the
    supplies that bore it.
    """

    @staticmethod
    def _case(*, billed_abroad: str, exports: str | None, domestic: str = "0.00"):
        accounts = [
            account(
                "1210",
                "Export customers",
                debit=D(billed_abroad),
                credit=D("0.00"),
                role=AccountRole.RECEIVABLES_EXPORT,
            )
        ]
        if domestic != "0.00":
            accounts.append(
                account(
                    "1200",
                    "Domestic customers",
                    debit=D(domestic),
                    credit=D("0.00"),
                    role=AccountRole.RECEIVABLES_DOMESTIC,
                )
            )
        amounts = {"standard_rated_sales": D("1000.00")}
        if exports is not None:
            amounts["exports"] = D(exports)
        return case(returned=vat_return(amounts=amounts), books=ledger(accounts))

    def test_the_residual_is_the_domestic_comparison(self):
        """1,000 standard rated plus 150 of tax is 1,150 of domestic receivable;
        1,150 was billed domestically and the exports line up, so nothing is
        left over. Before the split, the 5,000 of exports and the 5,000 billed
        abroad sat inside one gross total with the tax."""
        found = _result(
            run(self._case(billed_abroad="5000.00", exports="5000.00", domestic="1150.00")),
            ReconciliationKind.BOOKS_RECEIVABLES,
        )
        assert found.bridge.declared == D("6150.00")
        assert found.bridge.unexplained == D("0.00")

    def test_an_export_half_that_lines_up_needs_no_explanation(self):
        """Where the export debits equal the exports declared, the gross
        difference already is the domestic one and nothing is added: an item of
        zero is a row on a screen that says nothing."""
        found = _result(
            run(self._case(billed_abroad="5000.00", exports="5000.00", domestic="1150.00")),
            ReconciliationKind.BOOKS_RECEIVABLES,
        )
        assert found.bridge.items == []

    def test_the_export_half_that_does_not_is_named_and_leaves_the_residual(self):
        found = _result(
            run(self._case(billed_abroad="5000.00", exports="4000.00", domestic="1150.00")),
            ReconciliationKind.BOOKS_RECEIVABLES,
        )
        assert [item.amount for item in found.bridge.items] == [D("1000.00")]
        assert "Exports" in found.bridge.items[0].label
        assert found.bridge.unexplained == D("0.00")

    def test_a_return_stating_no_exports_leaves_the_gross_comparison_alone(self):
        """The strongest test the file supports. Treating an unstated box as
        zero would turn every export receivable into an unexplained difference
        of its own size."""
        found = _result(
            run(self._case(billed_abroad="5000.00", exports=None)),
            ReconciliationKind.BOOKS_RECEIVABLES,
        )
        assert found.bridge.items == []
        assert found.bridge.declared == D("5000.00")

    def test_and_an_undivided_chart_is_compared_gross(self):
        found = _result(
            run(
                case(
                    returned=vat_return(amounts={"exports": D("4000.00")}),
                    books=ledger(
                        [
                            account(
                                "1200",
                                "Trade receivables",
                                debit=D("5000.00"),
                                credit=D("0.00"),
                                role=AccountRole.RECEIVABLES,
                            )
                        ]
                    ),
                )
            ),
            ReconciliationKind.BOOKS_RECEIVABLES,
        )
        assert found.bridge.items == []
