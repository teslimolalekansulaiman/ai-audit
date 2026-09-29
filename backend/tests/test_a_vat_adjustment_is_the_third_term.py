"""The net VAT the books carry is output less input less adjustments.

The audit rule for the VAT control accounts names three populations, not two:
output tax, input tax, and the accounts holding corrections to either. A credit
note, bad debt relief, an apportionment, a prior-period correction - each of
them changes the tax the books say is owed, and none of them is a supply or a
purchase.

Until now the taxonomy had two, so an account holding those corrections had
nowhere to be confirmed as what it is. Left unsettled, it holds the whole
comparison at the roles gate. Confirmed as output or input tax, it lands inside
the population it corrects and the net comes out wrong by its whole movement.
Either way the comparison against the return reports a difference that the
books themselves explain - and a difference nothing explains is the shape of a
finding, so this is a manufactured one.

The other half of the design is where the subtraction does *not* happen, and
why. Where the taxpayer keeps a net VAT account, that account is already the
net position they posted; whether an adjustment reached it is a question about
its own postings, which a trial balance does not answer. Subtracting a figure
that may already be inside it would manufacture the same difference in the
other direction. So on that basis the adjustment accounts are named beside the
figure instead, with what they moved by, and the auditor decides.
"""

from decimal import Decimal

from app.domain.accounts import AccountRole
from app.investigation.enums import ReconciliationKind, ReconciliationStatus
from app.rules.recon_runner import run

from .spec_fixtures import account, case, ledger, vat_return

D = Decimal


def _result(results, kind: ReconciliationKind):
    return next(r for r in results if r.kind is kind)


def _net_vat(books, net: str):
    return _result(
        run(case(returned=vat_return(vats={"net_vat_due": D(net)}), books=books)),
        ReconciliationKind.BOOKS_NET_VAT,
    )


#: 1,500 charged, 650 deducted, 200 of it corrected away afterwards. The books
#: say 650 is owed; a comparison that cannot see the correction says 850.
CONTROLS_AND_A_CORRECTION = [
    account("2410", "Output VAT", credit=D("1500.00"), role=AccountRole.VAT_OUTPUT),
    account("1440", "Input VAT", debit=D("650.00"), role=AccountRole.VAT_INPUT),
    account("2415", "VAT on credit notes issued", debit=D("200.00"), role=AccountRole.VAT_ADJUSTMENTS),
]


class TestTheRoleExists:
    def test_an_adjustment_account_can_be_confirmed_as_one(self):
        """The whole of the gap. An auditor looking at an account called "VAT on
        credit notes issued" had output, input, payable, receivable and suspense
        to choose from, and none of them is what it is."""
        from app.domain.accounts import VAT_CONTROL_ROLES, spec_for

        assert AccountRole.VAT_ADJUSTMENTS in VAT_CONTROL_ROLES
        assert spec_for(AccountRole.VAT_ADJUSTMENTS).label == "VAT adjustments"

    def test_and_says_what_it_is_for_in_an_auditor_s_words(self):
        from app.domain.accounts import spec_for

        describes = spec_for(AccountRole.VAT_ADJUSTMENTS).describes
        assert "credit note" in describes
        assert "bad debt relief" in describes


class TestTheAssembledNetSubtractsIt:
    def test_the_correction_comes_off_the_net(self):
        found = _net_vat(ledger(CONTROLS_AND_A_CORRECTION), "650.00")
        assert found.bridge.reconstructed == D("650.00"), "1,500 charged, 650 deducted, 200 corrected"
        assert found.status is ReconciliationStatus.MATCHED

    def test_without_it_the_same_books_would_report_a_difference(self):
        """Stated as its own test because this is the defect, not the feature.
        The engine used to read these three accounts as 850 against a return of
        650 and call the 200 unexplained."""
        found = _net_vat(ledger(CONTROLS_AND_A_CORRECTION[:2]), "650.00")
        assert found.bridge.reconstructed == D("850.00")
        # Declared less reconstructed, so the books reading 200 above the
        # return comes out negative. The point is that it is not nothing.
        assert found.bridge.unexplained == D("-200.00")

    def test_the_source_names_how_many_accounts_it_took_off(self):
        found = _net_vat(ledger(CONTROLS_AND_A_CORRECTION), "650.00")
        assert "less 1 adjustment account(s)" in found.bridge.reconstructed_source

    def test_and_says_so_when_none_was_confirmed(self):
        """Working rule 1: a population that might be incomplete says it might
        be. A file with no adjustment account and a file whose adjustment
        account nobody classified produce the same figure, and only the second
        is a reason to look again."""
        found = _net_vat(ledger(CONTROLS_AND_A_CORRECTION[:2]), "850.00")
        assert "less no adjustment account confirmed" in found.bridge.reconstructed_source

    def test_an_adjustment_increasing_the_tax_increases_the_net(self):
        """Nothing here assumes a correction reduces anything. The account moves
        the other way and the arithmetic follows it."""
        books = ledger(
            [
                account("2410", "Output VAT", credit=D("1500.00"), role=AccountRole.VAT_OUTPUT),
                account("1440", "Input VAT", debit=D("650.00"), role=AccountRole.VAT_INPUT),
                account(
                    "2415",
                    "VAT on prior period corrections",
                    credit=D("300.00"),
                    role=AccountRole.VAT_ADJUSTMENTS,
                ),
            ]
        )
        assert _net_vat(books, "1150.00").bridge.reconstructed == D("1150.00")


class TestAStatedNetAccountIsLeftAlone:
    """The taxpayer's own net account is the position they posted. What reached
    it is decided by its postings, which live in the ledger and not here."""

    BOOKS = ledger(
        [
            account("2400", "VAT payable", credit=D("650.00"), role=AccountRole.VAT_PAYABLE),
            account(
                "2415", "VAT on credit notes issued", debit=D("200.00"), role=AccountRole.VAT_ADJUSTMENTS
            ),
        ]
    )

    def test_the_adjustment_is_not_taken_off_a_second_time(self):
        found = _net_vat(self.BOOKS, "650.00")
        assert found.bridge.reconstructed == D("650.00")
        assert found.status is ReconciliationStatus.MATCHED

    def test_but_the_figure_that_might_explain_a_difference_is_named(self):
        """Not subtracting is not the same as not mentioning. An auditor
        reading a 200 difference should not have to go looking for the account
        that moved by 200."""
        source = _net_vat(self.BOOKS, "850.00").bridge.reconstructed_source
        assert "1 adjustment account(s) moved by SAR 200.00" in source
        assert "not taken off this figure" in source

    def test_and_says_why_it_was_left_where_it_was(self):
        source = _net_vat(self.BOOKS, "650.00").bridge.reconstructed_source
        assert "a question for the ledger and not for a trial balance" in source

    def test_a_file_with_no_adjustment_account_says_nothing_extra(self):
        books = ledger([account("2400", "VAT payable", credit=D("650.00"), role=AccountRole.VAT_PAYABLE)])
        assert "adjustment" not in _net_vat(books, "650.00").bridge.reconstructed_source
