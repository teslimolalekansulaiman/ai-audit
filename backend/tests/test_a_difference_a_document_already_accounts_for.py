"""Three comparisons that reported a difference nothing was wrong with.

Each is the same mistake in a different place: the engine had what it needed to
account for part of a difference and reported the whole of it instead. Read
together they are why the investigation screen on a real case opened with
1.5 million, 583 thousand and 225 thousand of "unexplained", and why the two
figures that were genuinely wrong - 1,244.85 of output tax and 620.70 of input
tax - were nowhere on it.

**The register is still asked to account for the total.** Narrowing the sales
comparison to the standard-rated box would make it reconcile and would answer a
question nobody asked: a register that does not cover the supplies the return
declares is the finding. So the comparison is unchanged and the exports are
named as a reconciling item, resting on the taxpayer's own export listing -
never on the return's own export box, which would explain the return with the
return and reconcile a case that supplied nothing at all.

**A reconciling item has a direction.** Sales returns close the gap between
books kept gross and boxes stated net. Carried with the sign `_movement`
returns - credits less debits, which is the direction revenue moves and the
opposite of the direction returns move - the item was subtracted from a
difference it was meant to close and doubled it.

**A control account that was swept moved by nothing.** Equal debits and credits
are what a tidy ledger leaves behind, and reading the net reported the books as
carrying no output tax at all. The tax is on the side it was raised on.
"""

from datetime import date
from decimal import Decimal

from app.domain.accounts import AccountRole
from app.investigation.enums import DatasetKind, ExplanationCategory
from app.rules.recon_bridges import books_input_vat, books_output_vat, books_revenue_vs_return
from app.rules.reconciliation import sales_bridge
from app.rules.registry import LedgerAccountView

from .spec_fixtures import context, ledger, register, row, vat_return

D = Decimal
PERIOD = (date(2025, 10, 1), date(2025, 12, 31))


def account(
    code: str,
    name: str,
    role: AccountRole,
    *,
    debit: str | None = None,
    credit: str | None = None,
    row_number: int = 2,
) -> LedgerAccountView:
    return LedgerAccountView(
        row_id=row_number,
        row_number=row_number,
        gl_account_code=code,
        account_name=name,
        account_type=None,
        opening_debit=None,
        opening_credit=None,
        period_debit=D(debit) if debit is not None else None,
        period_credit=D(credit) if credit is not None else None,
        closing_debit=None,
        closing_credit=None,
        period_net=None,
        role=role,
    )


def sale(number: str, amount: str, vat: str) -> object:
    return row(
        number,
        amount_excl_vat=D(amount),
        vat_charged=D(vat),
        total_incl_vat=D(amount) + D(vat),
        invoice_date=date(2025, 11, 1),
    )


def untaxed_sale(number: str, amount: str) -> object:
    return row(
        number,
        amount_excl_vat=D(amount),
        vat_charged=D("0.00"),
        total_incl_vat=D(amount),
        vat_rate=D("0.00"),
        supply_category="Zero rated",
        invoice_date=date(2025, 11, 1),
    )


# ------------------------------------------------------- the sales comparison
#: The case this was written from, in four numbers: a return declaring
#: 1,720,861.98 of supplies, a register carrying the 186,116.02 of them that
#: bore tax, and an export listing of its own holding the other 1,534,745.98.
RETURN = {"total_sales": D("1720861.98"), "exports": D("1534745.98")}


def listing(total: str, lines: int = 8):
    """A taxpayer export listing of ``lines`` lines coming to ``total``."""
    each = (D(total) / lines).quantize(D("0.01"))
    rows = [untaxed_sale(f"EXP-{i:04d}", str(each)) for i in range(lines - 1)]
    rows.append(untaxed_sale(f"EXP-{lines:04d}", str(D(total) - each * (lines - 1))))
    return register(rows, kind=DatasetKind.TAXPAYER_EXPORTS)


def sales(*, exports_listed: str | None, register_rows=None):
    datasets = {
        DatasetKind.VAT_RETURN: vat_return(amounts=RETURN, period=PERIOD),
        DatasetKind.SALES_REGISTER: register(
            register_rows if register_rows is not None else [sale("INV-1", "186116.02", "27917.34")]
        ),
    }
    if exports_listed is not None:
        datasets[DatasetKind.TAXPAYER_EXPORTS] = listing(exports_listed)
    return sales_bridge(context(period=PERIOD, **datasets))


class TestTheRegisterIsStillAskedToAccountForTheTotal:
    def test_the_comparison_is_against_the_return_s_total(self):
        """Not against the standard-rated box. A register short of the supplies
        declared is the finding, and narrowing the question hides it."""
        bridge = sales(exports_listed="1534745.98")

        assert bridge.declared == D("1720861.98")
        assert bridge.reconstructed == D("186116.02")

    def test_the_exports_are_accounted_for_rather_than_removed(self):
        bridge = sales(exports_listed="1534745.98")

        assert bridge.explained == D("1534745.98")
        assert bridge.unexplained == D("-0.02")

    def test_the_item_says_which_document_accounts_for_it(self):
        bridge = sales(exports_listed="1534745.98")
        item = bridge.items[0]

        assert item.category is ExplanationCategory.CLASSIFICATION
        assert "export listing" in item.source
        assert "8 line(s)" in item.source

    def test_with_no_listing_the_whole_difference_stands(self):
        """The case that makes this safe. A taxpayer declaring 1.5 million of
        exports and supplying nothing for them has not reconciled, and an item
        drawn from the return's own box would have said they had."""
        bridge = sales(exports_listed=None)

        assert bridge.items == []
        assert bridge.unexplained == D("1534745.96")

    def test_an_empty_listing_is_not_a_document(self):
        empty = register([], kind=DatasetKind.TAXPAYER_EXPORTS)
        bridge = sales_bridge(
            context(
                period=PERIOD,
                **{
                    DatasetKind.VAT_RETURN: vat_return(amounts=RETURN, period=PERIOD),
                    DatasetKind.SALES_REGISTER: register([sale("INV-1", "186116.02", "27917.34")]),
                    DatasetKind.TAXPAYER_EXPORTS: empty,
                },
            )
        )

        assert bridge.items == []

    def test_a_return_declaring_no_exports_gets_no_item(self):
        bridge = sales_bridge(
            context(
                period=PERIOD,
                **{
                    DatasetKind.VAT_RETURN: vat_return(
                        amounts={"total_sales": D("186116.02"), "exports": D("0.00")}, period=PERIOD
                    ),
                    DatasetKind.SALES_REGISTER: register([sale("INV-1", "186116.02", "27917.34")]),
                    DatasetKind.TAXPAYER_EXPORTS: listing("1534745.98"),
                },
            )
        )

        assert bridge.items == []


class TestARegisterThatAlreadyCarriesTheExports:
    """The case an item would have broken. Where the register holds the exports
    its total already covers them, and naming them again would subtract them
    twice and report a reconciled file as 1.5 million over."""

    def test_nothing_is_subtracted_twice(self):
        whole = [sale("INV-1", "186116.02", "27917.34"), untaxed_sale("EXP-1", "1534745.98")]
        bridge = sales(exports_listed="1534745.98", register_rows=whole)

        assert bridge.items == []
        assert bridge.unexplained == D("-0.02")

    def test_a_register_carrying_part_of_them_is_netted_rather_than_skipped(self):
        half = [sale("INV-1", "186116.02", "27917.34"), untaxed_sale("EXP-1", "534745.98")]
        bridge = sales(exports_listed="1534745.98", register_rows=half)

        assert bridge.explained == D("1000000.00")
        assert bridge.unexplained == D("-0.02")

    def test_and_says_what_it_netted(self):
        half = [sale("INV-1", "186116.02", "27917.34"), untaxed_sale("EXP-1", "534745.98")]
        bridge = sales(exports_listed="1534745.98", register_rows=half)

        assert "534745.98" in bridge.items[0].source


# ------------------------------------------- the direction of a sales return
class TestAReconcilingItemHasADirection:
    """Books kept gross of returns against boxes stated net of them."""

    def books(self, *, returns: str | None):
        accounts = [account("4100", "Sales revenue", AccountRole.REVENUE_TRADING, credit="2013621.44")]
        if returns is not None:
            accounts.append(
                account("4200", "Sales returns", AccountRole.REVENUE_CONTRA, debit=returns, row_number=3)
            )
        return books_revenue_vs_return(
            context(
                period=PERIOD,
                **{
                    DatasetKind.VAT_RETURN: vat_return(
                        amounts={"total_sales": D("1720861.98")}, period=PERIOD
                    ),
                    DatasetKind.TRIAL_BALANCE: ledger(accounts),
                },
            )
        )

    def test_the_returns_close_the_gap_rather_than_doubling_it(self):
        bridge = self.books(returns="290686.49")

        assert bridge.raw_difference == D("292759.46")
        assert bridge.explained == D("290686.49")
        assert bridge.unexplained == D("2072.97")

    def test_the_item_is_carried_positive(self):
        """The sign `_movement` returns suits a revenue account and is the
        opposite of the way a contra account moves."""
        bridge = self.books(returns="290686.49")

        assert bridge.items[0].amount > 0
        assert bridge.items[0].category is ExplanationCategory.CREDIT_NOTE

    def test_a_ledger_with_no_returns_account_explains_nothing(self):
        bridge = self.books(returns=None)

        assert bridge.items == []
        assert bridge.unexplained == D("292759.46")


# ------------------------------------------------- the swept control account
class TestAControlAccountThatWasSwept:
    """Raised and cleared in the same period, so its net movement is nothing.

    This is what a tidy ledger looks like, and reading the net reported the
    books as carrying no tax at all - the whole declared figure unexplained, on
    every case keeping its control accounts this way.
    """

    def vat(self, *, output: tuple[str, str] | None = None, input_: tuple[str, str] | None = None):
        accounts = []
        if output is not None:
            accounts.append(
                account(
                    "2141030001",
                    "VAT on sales",
                    AccountRole.VAT_OUTPUT,
                    debit=output[0],
                    credit=output[1],
                )
            )
        if input_ is not None:
            accounts.append(
                account(
                    "1161030001",
                    "Input tax",
                    AccountRole.VAT_INPUT,
                    debit=input_[0],
                    credit=input_[1],
                    row_number=3,
                )
            )
        return context(
            period=PERIOD,
            **{
                DatasetKind.VAT_RETURN: vat_return(
                    vats={
                        "standard_rated_sales": D("27917.40"),
                        "standard_rated_purchases": D("225127.46"),
                    },
                    period=PERIOD,
                ),
                DatasetKind.TRIAL_BALANCE: ledger(accounts),
            },
        )

    def test_output_tax_is_read_on_the_side_it_was_raised(self):
        bridge = books_output_vat(self.vat(output=("29162.25", "29162.25")))

        assert bridge.reconstructed == D("29162.25")
        assert bridge.unexplained == D("-1244.85")

    def test_input_tax_is_read_on_the_other_side(self):
        """Recoverable from the authority, so it arrives as a debit."""
        bridge = books_input_vat(self.vat(input_=("224506.76", "224506.76")))

        assert bridge.reconstructed == D("224506.76")
        assert bridge.unexplained == D("620.70")

    def test_the_basis_says_which_side_was_read(self):
        got = books_output_vat(self.vat(output=("29162.25", "29162.25")))
        assert "credits for the period" in got.reconstructed_source
        assert "raised on" in got.reconstructed_source

        got = books_input_vat(self.vat(input_=("224506.76", "224506.76")))
        assert "debits for the period" in got.reconstructed_source

    def test_an_account_never_cleared_reads_the_same(self):
        """The raising side is the tax either way, which is why one rule serves
        both shapes rather than a test on whether the account was swept."""
        bridge = books_output_vat(self.vat(output=("0.00", "29162.25")))

        assert bridge.reconstructed == D("29162.25")

    def test_a_file_stating_no_movement_columns_falls_back_to_the_net(self):
        """The sides cannot be separated from balances - a balance is the
        netting already done - so the net is what the file supports."""
        held = LedgerAccountView(
            row_id=2,
            row_number=2,
            gl_account_code="2141030001",
            account_name="VAT on sales",
            account_type=None,
            opening_debit=None,
            opening_credit=D("0.00"),
            period_debit=None,
            period_credit=None,
            closing_debit=None,
            closing_credit=D("29162.25"),
            period_net=None,
            role=AccountRole.VAT_OUTPUT,
        )
        bridge = books_output_vat(
            context(
                period=PERIOD,
                **{
                    DatasetKind.VAT_RETURN: vat_return(
                        vats={"standard_rated_sales": D("27917.40")}, period=PERIOD
                    ),
                    DatasetKind.TRIAL_BALANCE: ledger([held]),
                },
            )
        )

        assert bridge.reconstructed == D("29162.25")
        assert "only basis the file states" in bridge.reconstructed_source
