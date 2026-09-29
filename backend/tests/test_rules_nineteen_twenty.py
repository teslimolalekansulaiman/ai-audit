"""The net VAT position, and what a figure is worth when the population is not a register.

Two rules from the audit team's list, and the second turned out not to be a rule
at all.

19 is the net VAT account against the net the return declares. It was built, and
it declined on a charting convention: a taxpayer who keeps output and input
control accounts and works the net out at period end - which is most of them -
has no account for it to read, and the comparison said nothing. It also took the
magnitude of a figure whose sign is its meaning, so a period ending in a reclaim
read as differing by twice the reclaim.

20 is gifts and samples, which is Article 15 deemed supplies. A keyword list is
the wrong tool for it and the regulatory pass already screens Article 15 - the
corpus carries it as VAT_IR Article 15, التوريد المفترض. What was missing was
underneath: a provision engaged against the books or the bank was valued by a
query written for the register table, matched none of its rows, and recorded its
exposure as zero. Silently. The article was read, the accounts were named, and
the money came back nil on every population that was not a register.
"""

import uuid
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.ai import sweep
from app.ai.sweep import Candidate, Label, LineVerdict
from app.domain.accounts import AccountRole
from app.domain.documents import DocumentKind
from app.investigation.enums import (
    DatasetKind,
    ParseStatus,
    ReconciliationKind,
    ReconciliationStatus,
)
from app.investigation.models import Dataset, LedgerAccount
from app.models import AuditCase, CaseDocument, Taxpayer
from app.rules.recon_runner import run

from .spec_fixtures import account, case, ledger, vat_return

D = Decimal
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@pytest.fixture
async def books_in_the_database(session):
    """One trial balance account holding 40,000 of goods given away.

    Written to the database rather than built as a view, because what is being
    tested is the query: the valuation used to read the register table for rows
    that are not register rows, and only a real one of each can show that.
    """
    taxpayer = Taxpayer(
        name="Example Trading Co",
        tin="3001234567",
        vat_number="300123456700003",
        contact_phone="+966500000000",
        contact_address="Riyadh",
        email="finance@example.test",
    )
    session.add(taxpayer)
    await session.flush()
    record = AuditCase(
        case_number="VAT-2026-09520",
        taxpayer_id=taxpayer.id,
        creation_reason="Deemed supply valuation",
        tax_period_from=date(2025, 1, 1),
        tax_period_to=date(2025, 3, 31),
        audit_manager="B. Manager",
        audit_supervisor="C. Supervisor",
        audit_officer="A. Officer",
    )
    session.add(record)
    await session.flush()
    document = CaseDocument(
        case_id=record.id,
        document_kind=DocumentKind.TRIAL_BALANCE,
        filename="tb.xlsx",
        content_type=XLSX,
        size_bytes=1024,
        sha256=uuid.uuid4().hex,
        data=b"not a real workbook; the valuation reads the rows, not the bytes",
    )
    session.add(document)
    await session.flush()
    dataset = Dataset(
        case_id=record.id,
        document_id=document.id,
        kind=DatasetKind.TRIAL_BALANCE,
        version=1,
        checksum=uuid.uuid4().hex,
        parse_status=ParseStatus.PARSED,
    )
    session.add(dataset)
    await session.flush()
    gifts = LedgerAccount(
        dataset_id=dataset.id,
        row_number=12,
        gl_account_code="5800",
        account_name="Gifts and samples to customers",
        account_type="EXPENSE",
        period_debit=D("40000.00"),
    )
    session.add(gifts)
    await session.flush()
    return [gifts]


def _result(results, kind: ReconciliationKind):
    return next(r for r in results if r.kind is kind)


# ------------------------------------------------------ 19: the net position
class TestTheNetVatPositionInTheBooks:
    def _returned(self, net):
        return vat_return(vats={"net_vat_due": D(net)})

    def test_a_stated_net_account_is_read_directly(self):
        books = ledger([account("2400", "VAT payable", credit=D("850.00"), role=AccountRole.VAT_PAYABLE)])
        found = _result(
            run(case(returned=self._returned("850.00"), books=books)),
            ReconciliationKind.BOOKS_NET_VAT,
        )
        assert found.status is ReconciliationStatus.MATCHED
        assert found.bridge.reconstructed == D("850.00")
        assert "VAT payable or receivable account" in found.bridge.reconstructed_source

    def test_the_control_accounts_answer_where_no_net_account_exists(self):
        """The degradation rule 19 needed. Most charts post output and input and
        work the net out at period end, so declining for want of a net account
        declined on a convention rather than on the evidence."""
        books = ledger(
            [
                account("2410", "Output VAT", credit=D("1500.00"), role=AccountRole.VAT_OUTPUT),
                account("1440", "Input VAT", debit=D("650.00"), role=AccountRole.VAT_INPUT),
            ]
        )
        found = _result(
            run(case(returned=self._returned("850.00"), books=books)),
            ReconciliationKind.BOOKS_NET_VAT,
        )
        assert found.status is ReconciliationStatus.MATCHED
        assert found.bridge.reconstructed == D("850.00"), "1,500 charged less 650 deducted"

    def test_the_weaker_basis_says_that_it_is_the_weaker_basis(self):
        """Two figures that agree are not equally strong evidence. One is what
        the taxpayer stated and one is this comparison assembling it, and an
        auditor reading a difference has to know which they are looking at."""
        books = ledger(
            [
                account("2410", "Output VAT", credit=D("1500.00"), role=AccountRole.VAT_OUTPUT),
                account("1440", "Input VAT", debit=D("650.00"), role=AccountRole.VAT_INPUT),
            ]
        )
        found = _result(
            run(case(returned=self._returned("850.00"), books=books)),
            ReconciliationKind.BOOKS_NET_VAT,
        )
        assert "no net VAT account" in found.bridge.reconstructed_source

    def test_a_reclaim_period_is_not_reported_as_differing_by_twice_the_reclaim(self):
        """The sign is the meaning here and nowhere else in this family. Output
        tax and input tax are magnitudes against boxes stating magnitudes; the
        net is a direction, and taking its magnitude turned a taxpayer in a
        reclaim position into a 1,600 discrepancy against their own books."""
        books = ledger(
            [
                account(
                    "1450",
                    "VAT recoverable",
                    debit=D("800.00"),
                    role=AccountRole.VAT_RECEIVABLE,
                )
            ]
        )
        found = _result(
            run(case(returned=self._returned("-800.00"), books=books)),
            ReconciliationKind.BOOKS_NET_VAT,
        )
        assert found.bridge.reconstructed == D("-800.00")
        assert found.bridge.unexplained == D("0.00")
        assert found.status is ReconciliationStatus.MATCHED

    def test_a_chart_with_no_vat_accounts_at_all_draws_nothing(self):
        books = ledger([account("4000", "Sales", credit=D("1000.00"), role=AccountRole.REVENUE_TRADING)])
        found = _result(
            run(case(returned=self._returned("850.00"), books=books)),
            ReconciliationKind.BOOKS_NET_VAT,
        )
        assert found.status is ReconciliationStatus.NOT_RUN

    def test_a_return_stating_no_net_figure_declines_rather_than_reading_zero(self):
        books = ledger([account("2400", "VAT payable", credit=D("850.00"), role=AccountRole.VAT_PAYABLE)])
        found = _result(run(case(returned=vat_return(), books=books)), ReconciliationKind.BOOKS_NET_VAT)
        assert found.status is ReconciliationStatus.NOT_RUN


# ------------------------------------- 20: a figure says which column it is
def _ledger_row(*, debit=None, credit=None, net=None, opening=None, closing=None):
    """One account, as the valuation receives it.

    The real thing rather than a stand-in for it, because the valuation reads
    the model's own answer to whether a movement was stated - and a file
    writing that movement as one signed column states it in a place a
    hand-built namespace would have to know about to imitate.
    """
    return LedgerAccount(
        row_number=1,
        period_debit=debit,
        period_credit=credit,
        period_net=net,
        opening_debit=opening,
        opening_credit=None,
        closing_debit=closing,
        closing_credit=None,
    )


class TestEveryPopulationIsValuedByItsOwnColumns:
    """What rule 20 actually needed, and it was not a keyword list.

    Article 15 is in the corpus and the sweep already screens it. The failure
    was one layer down and it was silent: the valuation queried the register
    table for rows that were never register rows.
    """

    def test_the_register_sums_its_net_and_its_stated_vat(self):
        rows = [
            SimpleNamespace(amount_excl_vat=D("1000.00"), vat_charged=D("150.00")),
            SimpleNamespace(amount_excl_vat=D("400.00"), vat_charged=D("60.00")),
        ]
        amount, tax, says = sweep._register_money(rows)
        assert (amount, tax) == (D("1400.00"), D("210.00"))
        assert "excluding VAT" in says

    def test_a_customs_declaration_is_valued_at_what_customs_assessed(self):
        rows = [SimpleNamespace(customs_value=D("9000.00"), import_vat=D("1350.00"))]
        amount, tax, says = sweep._customs_money(rows)
        assert (amount, tax) == (D("9000.00"), D("1350.00"))
        assert "customs assessed" in says

    def test_a_bank_line_is_valued_at_what_moved_and_claims_no_tax(self):
        rows = [
            SimpleNamespace(deposit_amount=D("1150.00"), withdrawal_amount=None),
            SimpleNamespace(deposit_amount=None, withdrawal_amount=D("300.00")),
        ]
        amount, tax, says = sweep._bank_money(rows)
        assert amount == D("1450.00"), "both directions counted as money that moved"
        assert tax == D("0.00")
        assert "states no VAT" in says, says

    def test_accounts_are_valued_on_the_period_movement_where_the_file_states_one(self):
        amount, tax, says = sweep._account_money(
            [_ledger_row(debit=D("5000.00")), _ledger_row(credit=D("2000.00"))]
        )
        assert amount == D("7000.00"), "magnitudes, so a debit and a credit do not cancel"
        assert tax == D("0.00")
        assert "period's movement" in says

    def test_accounts_fall_back_to_the_change_in_balance_and_say_so(self):
        amount, _, says = sweep._account_money([_ledger_row(opening=D("1000.00"), closing=D("4000.00"))])
        assert amount == D("3000.00")
        assert "change in each account's balance" in says

    def test_a_movement_stated_net_is_a_stated_movement(self):
        """A file writing one signed movement column has said what the account
        moved by, which is what this values. Reading it as a file of balances
        would fall back to a difference of balances that is not there, and
        value the population at nothing."""
        amount, _, says = sweep._account_money([_ledger_row(net=D("-2000.00"))])
        assert amount == D("2000.00"), "a magnitude, as on every other basis here"
        assert "period's movement" in says

    def test_a_population_with_no_vat_column_does_not_claim_tax_of_zero(self):
        """A zero on a list ordered by tax at stake reads as tax that was looked
        for and found to be nil. On a trial balance it means the file has no
        such column, which is a different statement entirely."""
        for money in (sweep._bank_money, sweep._account_money):
            _, tax, says = money(
                [_ledger_row(debit=D("1.00"))]
                if money is sweep._account_money
                else [SimpleNamespace(deposit_amount=D("1.00"), withdrawal_amount=None)]
            )
            assert tax == D("0.00")
            assert "not a measurement" in says, says


class TestQuantifyReadsTheRightTable:
    @pytest.mark.asyncio
    async def test_an_article_engaging_the_books_is_valued_from_the_books(
        self, session, books_in_the_database
    ):
        """Before this the query was written for the register table, matched
        none of these rows, and the candidate reported 0.00 - on an article
        that had read the accounts and named them."""
        accounts = books_in_the_database
        candidate = Candidate(
            citation_id="VAT_IR_ART15_AR_V1",
            article_number=15,
            article_title="التوريد المفترض",
            document_code="VAT_IR",
            obligation="A deemed supply is a supply for consideration.",
            criteria="accounts recording goods given away",
            dataset=DatasetKind.TRIAL_BALANCE.value,
        )
        verdicts = [LineVerdict(row_id=accounts[0].id, ref="5800", label=Label.ENGAGES, reason="gifts")]
        measured = await sweep.quantify(session, candidate, verdicts)
        assert measured.amount == D("40000.00")
        assert measured.valued_on, "a figure with no stated basis is a figure nobody can read"
        assert "no VAT of its own" in measured.valued_on

    @pytest.mark.asyncio
    async def test_a_dataset_with_no_valuation_claims_no_amount(self, session):
        """Never a silent zero. A population this engine cannot value says so,
        and the amount stays where it started."""
        candidate = Candidate(
            citation_id="X",
            article_number=1,
            article_title="",
            document_code="X",
            obligation="",
            criteria="",
            dataset="SOMETHING_ELSE",
        )
        verdicts = [LineVerdict(row_id=None, ref="r1", label=Label.ENGAGES, reason="")]
        measured = await sweep.quantify(session, candidate, verdicts)
        assert measured.amount == D("0.00")
        assert "no way to value its rows" in measured.valued_on
