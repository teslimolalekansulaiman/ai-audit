"""The columns of a books comparison are headed by the documents they came from.

Every comparison was drawn as four columns: Declared, Reconstructed, Explained,
Unexplained. On the two registers against the return that is what the figures
are. On a books comparison it is not: case 8's "Purchases vs. Inventory / Cost
of Sales" headed its trial balance figure "Declared" - the books are not a
declaration - and its input VAT comparison headed the trial balance
"Reconstructed", which nothing had rebuilt.

So the catalogue names the two sides where they are not a declaration and a
reconstruction, and the screen heads the columns with those names. The names
are only worth having if they are the documents the figures were actually read
from, which is what the bridges' own source sentences say - so that is what is
checked here.
"""

from decimal import Decimal

from app.domain.accounts import AccountRole
from app.investigation.enums import DatasetKind, ReconciliationKind
from app.investigation.service import _guidance
from app.rules.recon_catalogue import CATALOGUE, spec_for
from app.rules.recon_runner import builder_for
from app.rules.registry import LedgerAccountView

from .spec_fixtures import PERIOD, context, ledger, register, row, vat_return

D = Decimal

BOOKS = [spec.kind for spec in CATALOGUE if spec.kind.value.startswith("BOOKS_")]


def account(number: int, name: str, role: AccountRole, *, debit: str, credit: str) -> LedgerAccountView:
    return LedgerAccountView(
        row_id=number,
        row_number=number,
        gl_account_code=str(1000 + number),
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
    )


#: One account in each role the books comparisons read, each moving.
CHART = [
    account(2, "Sales", AccountRole.REVENUE_TRADING, debit="0.00", credit="100000.00"),
    account(3, "Other income", AccountRole.REVENUE_OTHER, debit="0.00", credit="5000.00"),
    account(4, "Output VAT", AccountRole.VAT_OUTPUT, debit="0.00", credit="15000.00"),
    account(5, "Input VAT", AccountRole.VAT_INPUT, debit="9000.00", credit="0.00"),
    account(6, "Cost of sales", AccountRole.COST_OF_SALES, debit="60000.00", credit="0.00"),
    account(7, "Inventory", AccountRole.INVENTORY, debit="10000.00", credit="55000.00"),
    account(8, "Customers", AccountRole.RECEIVABLES, debit="115000.00", credit="90000.00"),
]


def every_document():
    return context(
        period=PERIOD,
        **{
            DatasetKind.TRIAL_BALANCE: ledger(CHART),
            DatasetKind.VAT_RETURN: vat_return(
                amounts={"standard_rated_sales": D("100000.00"), "standard_rated_purchases": D("60000.00")},
                vats={
                    "standard_rated_sales": D("15000.00"),
                    "standard_rated_purchases": D("9000.00"),
                    "net_vat_due": D("6000.00"),
                },
            ),
            DatasetKind.SALES_REGISTER: register([row("INV-1", amount_excl_vat=D("100000.00"))]),
            DatasetKind.PURCHASE_REGISTER: register(
                [row("PINV-1", amount_excl_vat=D("60000.00"))], kind=DatasetKind.PURCHASE_REGISTER
            ),
        },
    )


class TestTheCatalogueNamesBothSides:
    def test_every_books_comparison_names_them(self):
        unnamed = [
            kind.value for kind in BOOKS if not (spec_for(kind).sides and len(spec_for(kind).sides) == 2)
        ]
        assert BOOKS and unnamed == []

    def test_the_comparisons_that_are_a_declaration_and_a_reconstruction_are_left_alone(self):
        """The return against the registers keeps the headings it was always given."""
        for kind in (ReconciliationKind.SALES, ReconciliationKind.INPUT_VAT, ReconciliationKind.NET_VAT):
            assert spec_for(kind).sides is None

    def test_they_reach_the_screen_with_the_comparisons_reading(self):
        assert _guidance(ReconciliationKind.BOOKS_INVENTORY).sides == ["Trial balance", "Purchase register"]
        assert _guidance(ReconciliationKind.BOOKS_INPUT_VAT).sides == ["VAT return", "Trial balance"]
        assert _guidance(ReconciliationKind.SALES).sides == []


class TestTheNamesAreTheDocumentsTheFiguresCameFrom:
    """Checked against each bridge's own account of where its figures came from."""

    def test_each_side_is_the_document_its_source_names(self):
        ctx = every_document()
        checked = []
        for kind in BOOKS:
            builder = builder_for(kind)
            bridge = builder(ctx) if builder is not None else None
            if bridge is None:
                continue
            first, second = spec_for(kind).sides
            assert bridge.declared_source.startswith(first), (kind.value, bridge.declared_source)
            assert bridge.reconstructed_source.startswith(second), (kind.value, bridge.reconstructed_source)
            checked.append(kind)
        # Not a test that passes because nothing was drawn: most of the books
        # comparisons run on this chart and each was held to its names.
        assert len(checked) >= 9, [kind.value for kind in checked]

    def test_case_8s_purchases_against_cost_of_sales(self):
        """The comparison the screenshot showed headed "Declared" over the books."""
        bridge = builder_for(ReconciliationKind.BOOKS_INVENTORY)(every_document())
        assert bridge.declared_source.startswith("Trial balance")
        assert spec_for(ReconciliationKind.BOOKS_INVENTORY).sides[0] == "Trial balance"
