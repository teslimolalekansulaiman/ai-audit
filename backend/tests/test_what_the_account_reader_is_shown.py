"""What the model proposing account roles is shown, and what its reasons may say.

A code and a name were all it had. On a case whose own documents said what its
accounts were - an interest line on a listing naming a lender, a commitment fee
to the same lender on the purchase register, a tax account that only ever moved
on the debit side beside a return declaring input tax and no output tax - the
two accounts the books comparisons needed were left unclassified, and every one
of those comparisons was held.

So each account now goes with what the trial balance states about it, the return
goes once, and under an account go the lines elsewhere on the case that use a
rare word of its name. "Rare" is counted from the case and never from a list,
and these tests hold it to that with shapes no real file has: the point is the
class of evidence, not the file it was first seen in.

A reason may cite what it was given and nothing else. A figure a model arrived
at by subtracting two of ours is arithmetic nobody checked, and it reads exactly
like one that was quoted.
"""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

import pytest

from app.ai.account_roles import (
    REMOVED,
    AccountToClassify,
    accounts_as_text,
    only_given_figures,
    read_account_roles,
    return_as_text,
)
from app.domain.documents import DocumentKind
from app.investigation import account_roles, elsewhere
from app.investigation.elsewhere import CaseLine, CaseWords, words
from app.investigation.enums import DatasetKind, ParseStatus
from app.investigation.models import BankLine, Dataset, LedgerAccount, RegisterRow, VatReturnBox
from app.models import AuditCase, CaseDocument, Taxpayer

pytestmark = pytest.mark.anyio


def _lines(source: str, *texts: str) -> list[CaseLine]:
    return [CaseLine(source=source, text=text) for text in texts]


# ------------------------------------------------------- rare, from the case
class TestRareIsCountedFromTheCase:
    def test_a_word_few_lines_use_is_quoted_with_how_many_use_it(self):
        case = CaseWords(
            _lines("Register", *(f"Office supplies batch {n}" for n in range(9)), "Arrangement fee QZT")
        )
        quoted = case.quoting("QZT facility")
        assert [entry.word for entry in quoted] == ["qzt"]
        assert quoted[0].used_by == 1 and quoted[0].of == 10
        assert quoted[0].lines[0].text == "Arrangement fee QZT"

    def test_a_word_the_case_uses_about_itself_is_not(self):
        """More than one line in five, and the lines it would pull in describe
        the case rather than the account."""
        case = CaseWords(_lines("Register", *(f"Invoice {n} for parts" for n in range(10))))
        assert case.quoting("Invoice clearing") == ()

    def test_a_small_case_still_has_rare_words(self):
        case = CaseWords(_lines("Register", "Rent Q1", "Rent Q2", "Fuel", "Fuel card"))
        assert case.rare("rent"), "four lines, two of them - and a fifth of four is nothing"

    def test_a_code_is_one_word(self):
        """Splitting AA16 into AA and 16 would make every line naming a supplier
        AA-something a line about an account called AA Company."""
        case = CaseWords(_lines("Register", "AA16 | Consulting", "AA17 | Travel", "Fuel"))
        assert case.quoting("AA Company") == ()

    def test_any_script(self):
        case = CaseWords(_lines("Bank", "تمويل مرابحة", "رواتب", "رواتب", "إيجار", "إيجار"))
        quoted = case.quoting("حساب مرابحة")
        assert [entry.word for entry in quoted] == ["مرابحة"]

    def test_digits_and_single_characters_are_not_words(self):
        assert words("Loan 2 / 12345 - A") == ["loan"]

    def test_the_lines_come_from_as_many_documents_as_hold_one(self):
        case = CaseWords(
            _lines("Bank", "ZQX drawdown", "ZQX drawdown", "ZQX drawdown")
            + _lines("Listing", "ZQX interest")
            + _lines("Register", *(f"Line {n}" for n in range(16)))
        )
        quoted = case.quoting("ZQX")
        sources = [line.source for line in quoted[0].lines]
        assert "Listing" in sources, "three lines from one statement crowded out the only other document"
        assert len(sources) == elsewhere.PER_ACCOUNT

    def test_the_rarest_word_comes_first(self):
        case = CaseWords(
            _lines("Register", "Kappa one", "Kappa two", "Kappa three", "Sigma one")
            + _lines("Register", *(f"Line {n}" for n in range(16)))
        )
        assert [entry.word for entry in case.quoting("Kappa Sigma")] == ["sigma", "kappa"]

    def test_a_spent_budget_is_said_and_not_left_as_an_absence(self, monkeypatch):
        monkeypatch.setattr(elsewhere, "BUDGET", 2)
        case = CaseWords(
            _lines("Register", "Alpha", "Beta", "Gamma")
            + _lines("Register", *(f"Row {n}" for n in range(12)))
        )
        assert case.quoting("Alpha") and case.quoting("Beta")
        assert case.quoting("Gamma") is None
        text = accounts_as_text([AccountToClassify(code="3", name="Gamma", elsewhere=None)])
        assert "not looked up" in text


# ----------------------------------------------------- figures and the return
class TestTheFiguresGoWithTheAccount:
    def test_balances_on_their_side_and_movements_as_stated(self):
        account = LedgerAccount(
            gl_account_code="L1",
            account_name="Facility",
            opening_debit=None,
            opening_credit=Decimal("900.00"),
            period_debit=Decimal("-40.00"),
            period_credit=Decimal("1000.00"),
            closing_debit=None,
            closing_credit=Decimal("1940.00"),
        )
        assert account_roles.figures_of(account) == (
            "opening 900.00 Cr",
            "debits in the period -40.00",
            "credits in the period 1,000.00",
            "closing 1,940.00 Cr",
        )

    def test_a_net_movement_is_given_as_one(self):
        account = LedgerAccount(gl_account_code="7", account_name="X", period_net=Decimal("-25.50"))
        assert account_roles.figures_of(account) == (
            "net movement in the period, debits less credits, -25.50",
        )

    def test_nothing_is_said_where_the_file_said_nothing(self):
        assert account_roles.figures_of(LedgerAccount(gl_account_code="7", account_name="X")) == ()

    def test_the_account_line_is_unchanged_and_what_goes_with_it_follows(self):
        text = accounts_as_text(
            [
                AccountToClassify(
                    code="2200",
                    name="Tax control",
                    stated_type="LIABILITY",
                    figures=("opening 10.00 Dr", "closing 30.00 Dr"),
                    elsewhere=CaseWords(
                        _lines("Register", "Control fee", "Rent", "Rent", "Fuel", "Fuel")
                    ).quoting("Tax control"),
                )
            ]
        )
        first, *rest = text.splitlines()
        assert first == "2200 | Tax control | stated type: LIABILITY"
        assert rest[0] == "    trial balance: opening 10.00 Dr; closing 30.00 Dr"
        assert rest[1] == '    "control" is used by 1 of the case\'s 5 lines:'
        assert rest[2] == "        Register: Control fee"

    def test_the_return_is_given_as_filed_and_an_empty_box_is_left_out(self):
        text = return_as_text(
            [
                ("1", "Standard rated sales", Decimal("0.00"), Decimal("0.00")),
                ("7", "Standard rated domestic purchases", Decimal("1000.00"), Decimal("150.00")),
                ("10", "Zero rated purchases", None, None),
                ("16", "Net VAT due (or reclaimed)", None, Decimal("-150.00")),
            ]
        )
        assert text.splitlines() == [
            "Box 1 Standard rated sales: value 0.00; VAT 0.00",
            "Box 7 Standard rated domestic purchases: value 1,000.00; VAT 150.00",
            "Box 16 Net VAT due (or reclaimed): VAT -150.00",
        ]

    def test_no_return_is_said(self):
        assert return_as_text([]) == "No VAT return is on this case."


# ------------------------------------------------- a reason cites what it got
GIVEN = frozenset({"21,768,278.98", "21768278.98", "27,807,725.14", "27807725.14"})


class TestAReasonCitesOnlyWhatItWasGiven:
    def test_a_computed_figure_takes_its_sentence_with_it(self):
        reason, removed = only_given_figures(
            "Only the debit side moved, by 21,768,278.98. The return declares 27,807,725.14, "
            "a difference of 6,039,446.16. It reads as input tax.",
            GIVEN,
        )
        assert removed == 1
        assert "6,039,446.16" not in reason
        assert reason.startswith("Only the debit side moved, by 21,768,278.98. It reads as input tax.")
        assert reason.endswith(REMOVED)

    def test_a_given_figure_may_be_written_without_separators(self):
        assert only_given_figures("Debits of 21768278.98 only.", GIVEN) == ("Debits of 21768278.98 only.", 0)

    def test_dates_years_and_counts_are_prose(self):
        reason = "Two lines from 2025-04-08 and the 2025 period name it, across 3 documents."
        assert only_given_figures(reason, GIVEN) == (reason, 0)

    async def test_the_reader_applies_it_and_counts_it(self):
        class _Agent:
            async def run(self, **_kwargs) -> str:
                return (
                    '{"accounts": [{"code": "V", "role": "VAT_INPUT", "reason": '
                    '"Debits of 21,768,278.98 and nothing else. About 6,039,446.16 short of the return."}]}'
                )

        reading = await read_account_roles(
            _Agent(),
            case_id="c",
            accounts=[
                AccountToClassify(code="V", name="Tax", figures=("debits in the period 21,768,278.98",))
            ],
            declared="Box 7 Standard rated domestic purchases: value 1.00; VAT 27,807,725.14",
        )
        proposal = reading.proposals[0]
        assert proposal.reason == f"Debits of 21,768,278.98 and nothing else. {REMOVED}"
        assert reading.unsourced == 1


# ---------------------------------------------------------- through the case
_SERIAL = [0]


async def _case(session) -> AuditCase:
    _SERIAL[0] += 1
    serial = _SERIAL[0]
    taxpayer = Taxpayer(
        name=f"Reader {serial}",
        tin=f"30088{serial:05d}",
        vat_number=f"30088{serial:05d}00003",
        contact_phone="+966500000005",
        contact_address="Jeddah",
        email=f"reader{serial}@example.test",
    )
    session.add(taxpayer)
    await session.flush()
    case = AuditCase(
        case_number=f"VAT-2029-{serial:05d}",
        taxpayer_id=taxpayer.id,
        creation_reason="What the account reader is shown",
        tax_period_from=date(2025, 1, 1),
        tax_period_to=date(2025, 3, 31),
        audit_manager="B. Manager",
        audit_supervisor="C. Supervisor",
        audit_officer="A. Officer",
    )
    session.add(case)
    await session.flush()
    return case


async def _dataset(session, case: AuditCase, kind: DatasetKind) -> Dataset:
    document = CaseDocument(
        case_id=case.id,
        document_kind=DocumentKind(kind.value),
        filename=f"{kind.value.lower()}.xlsx",
        content_type="application/octet-stream",
        size_bytes=1,
        sha256=uuid.uuid4().hex,
        data=b"x",
    )
    session.add(document)
    await session.flush()
    dataset = Dataset(
        case_id=case.id,
        document_id=document.id,
        kind=kind,
        version=1,
        checksum=uuid.uuid4().hex,
        parse_status=ParseStatus.PARSED,
        is_current=True,
        row_count=1,
    )
    session.add(dataset)
    await session.flush()
    return dataset


class _Recording:
    def __init__(self):
        self.accounts = ""
        self.declared = ""

    async def run(self, *, case_id: str, roles: str, accounts: str, declared: str) -> str:
        self.accounts, self.declared = accounts, declared
        return '{"accounts": []}'


class TestTheReaderSeesTheCase:
    async def test_figures_the_return_and_the_lines_elsewhere_reach_it(self, session):
        case = await _case(session)
        ledger = await _dataset(session, case, DatasetKind.TRIAL_BALANCE)
        session.add_all(
            [
                LedgerAccount(
                    dataset_id=ledger.id,
                    row_number=1,
                    gl_account_code="L9 / QRV",
                    account_name="QRV",
                    opening_credit=Decimal("5000.00"),
                    period_debit=Decimal("0.00"),
                    period_credit=Decimal("7000.00"),
                    closing_credit=Decimal("12000.00"),
                    raw={},
                )
            ]
        )
        register = await _dataset(session, case, DatasetKind.PURCHASE_REGISTER)
        session.add_all(
            [
                RegisterRow(
                    dataset_id=register.id,
                    row_number=n,
                    counterparty_name=f"Supplier {n}",
                    description=text,
                    amount_excl_vat=Decimal("100.00"),
                    vat_charged=Decimal("15.00"),
                    raw={},
                )
                for n, text in enumerate(
                    ["Commitment fee QRV", "Stationery", "Stationery", "Cleaning", "Cleaning"], start=1
                )
            ]
        )
        bank = await _dataset(session, case, DatasetKind.BANK_STATEMENT)
        session.add(
            BankLine(
                dataset_id=bank.id,
                row_number=1,
                transaction_date=date(2025, 2, 3),
                description="QRV drawdown",
                deposit_amount=Decimal("7000.00"),
                raw={},
            )
        )
        filed = await _dataset(session, case, DatasetKind.VAT_RETURN)
        session.add(
            VatReturnBox(
                dataset_id=filed.id,
                box_code="7",
                box_key="standard_rated_purchases",
                label="Standard rated domestic purchases",
                section="PURCHASES",
                amount=Decimal("500.00"),
                vat=Decimal("75.00"),
            )
        )
        await session.flush()

        agent = _Recording()
        await account_roles.propose(session, case.id, agent=agent)

        assert (
            "    trial balance: opening 5,000.00 Cr; debits in the period 0.00; "
            "credits in the period 7,000.00; closing 12,000.00 Cr"
        ) in agent.accounts
        assert '"qrv" is used by 2 of the case\'s 6 lines:' in agent.accounts
        assert "Bank statement, 2025-02-03, deposit 7,000.00: QRV drawdown" in agent.accounts
        assert "Purchase Register, net 100.00, VAT 15.00: Supplier 1 | Commitment fee QRV" in agent.accounts
        assert "Box 7 Standard rated domestic purchases: value 500.00; VAT 75.00" in agent.declared
