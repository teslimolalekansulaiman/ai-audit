"""Three hundred and sixty-eight million riyals of "internal transfer", read as sales.

A bank statement's credit side carried seventy-eight deposits under five
wordings. Seventy of them - SAR 368,543,500, ninety-five per cent of all money
in - said this:

    لغرض سداد فواتير تحويل داخلي من ABC رقم حساب المرسل 800008 لغرض سداد فواتير
    for paying invoices - INTERNAL TRANSFER from ABC - sender account 800008

They came back labelled *payment for a supply*, and were compared against
declared sales of SAR 2,398,931.61. A hundred and sixty-two times the declared
turnover, on a line whose own words say what it is.

The reading is not the fault. The question is. Its first disqualifying fact is
"a movement between accounts the taxpayer itself holds" - and the list of
accounts the taxpayer holds was never in the prompt. A reader asked to apply a
test against a fact nobody gave it can only answer by ignoring the test, so
every such deposit came back engaging the criteria. It was asked something it
had not been equipped to answer, and it answered anyway.

Two halves, and the second one holds even when the first fails.

**Equip it.** :func:`receipts.question_for` puts the established accounts in
the criteria, and the prompt says what to do when a line turns on one of them
and the account is not in the list: that is not knowing, which is UNCLEAR.

**And do not rely on it.** The bridge already refused to take a deposit *out*
of the comparison on an account nobody had established - a claim of "internal"
that nothing supports stays in. It did not refuse to put one *in* on the same
unverified account, because the branch that counts consideration was reached
first. Both directions rest on the identical missing fact and both are now
unplaced: not counted as sales, not excluded from the comparison, and reported
as neither until somebody says whose account it is.
"""

import uuid
from datetime import date
from decimal import Decimal

import pytest

from app.ai.criteria import Label
from app.domain.documents import DocumentKind
from app.domain.money import MaterialityPolicy, TolerancePolicy
from app.investigation import receipts, receipts_service
from app.investigation.enums import DatasetKind, ParseStatus
from app.investigation.models import BankLine, Dataset, ReceiptReading
from app.models import AuditCase, CaseDocument, Taxpayer
from app.rules.recon_bridges import _receipts  # noqa: PLC2701 - the thing under test
from app.rules.registry import BankLineView, BankView, RuleContext

#: The wording, as the statement writes it.
TRANSFER = "لغرض سداد فواتير تحويل داخلي من ABC رقم حساب المرسل 800008 لغرض سداد فواتير"
CUSTOMER = "تحصيل من عميل مقابل فاتورة مبيعات"


def line(description: str, amount: str) -> BankLineView:
    return BankLineView(
        row_id=uuid.uuid4(),
        row_number=1,
        transaction_date=None,
        description=description,
        counterparty_ref=None,
        deposit_amount=Decimal(amount),
        withdrawal_amount=None,
        running_balance=None,
    )


class Read:
    """A stored reading, as the context hands one to a rule."""

    def __init__(self, label: Label, account: str = "", reason: str = "") -> None:
        self.label = label
        self.reason = reason
        self.account_reference = account

    @property
    def is_unclear(self) -> bool:
        return self.label is Label.UNCLEAR

    @property
    def is_consideration(self) -> bool:
        return self.label is Label.ENGAGES


def context(*, readings: dict[str, Read], accounts: frozenset[str] = frozenset()) -> RuleContext:
    return RuleContext(
        datasets={},
        tolerance=TolerancePolicy(),
        materiality=MaterialityPolicy(),
        round_number=1,
        taxpayer_accounts=accounts,
        receipt_readings={
            receipts.RECEIPT_QUESTION_KEY: {
                receipts.fingerprint(text): read for text, read in readings.items()
            }
        },
    )


def statement(*lines: BankLineView) -> BankView:
    return BankView(dataset_id=uuid.uuid4(), lines=list(lines))


class TestTheBridgeGuardsBothDirections:
    QUESTION = receipts.RECEIPT_QUESTION_KEY

    def test_consideration_on_an_account_nobody_established_is_not_counted(self):
        """The case, at the scale it happened."""
        found = _receipts(
            context(readings={TRANSFER: Read(Label.ENGAGES, account="800008")}),
            statement(line(TRANSFER, "368543500.00")),
            self.QUESTION,
        )
        assert found.comparable == Decimal("0.00"), "it used to be all of it"
        assert found.unplaced == Decimal("368543500.00")

    def test_and_it_is_not_excluded_either(self):
        """Neither half. Excluding it would be the same unverified fact used
        the other way, which is the mistake that favours the taxpayer."""
        found = _receipts(
            context(readings={TRANSFER: Read(Label.ENGAGES, account="800008")}),
            statement(line(TRANSFER, "368543500.00")),
            self.QUESTION,
        )
        assert found.total == Decimal("368543500.00")
        assert found.excluded == {}, "nor is it named as an exclusion"

    def test_once_the_account_is_established_it_is_excluded_as_a_transfer(self):
        """The auditor answering the question is what moves it, and it moves to
        the side the wording always said."""
        found = _receipts(
            context(
                readings={TRANSFER: Read(Label.NOT_ENGAGED, account="800008", reason="internal")},
                accounts=frozenset({"800008"}),
            ),
            statement(line(TRANSFER, "368543500.00")),
            self.QUESTION,
        )
        assert found.comparable == Decimal("0.00")
        assert found.unplaced == Decimal("0.00")
        assert found.excluded == {
            # Counted as an exclusion rule 22 states, because this is the one
            # group the file itself proves rather than a reading claiming it.
            "Movements between accounts the taxpayer holds": (Decimal("368543500.00"), 1, True)
        }
        assert found.excluded_beyond_the_rule == Decimal("0.00")

    def test_a_reading_that_names_no_account_is_untouched(self):
        """Narrowing this must not blunt it: an ordinary customer collection
        names no account and is consideration, which is the whole point of the
        comparison."""
        found = _receipts(
            context(readings={CUSTOMER: Read(Label.ENGAGES)}),
            statement(line(CUSTOMER, "20898200.00")),
            self.QUESTION,
        )
        assert found.comparable == Decimal("20898200.00")
        assert found.unplaced == Decimal("0.00")

    def test_consideration_on_an_account_that_is_established_still_counts(self):
        """A customer whose account the taxpayer happens to hold a record of is
        still a customer. The guard is about the account being unverified, not
        about an account being named."""
        found = _receipts(
            context(
                readings={CUSTOMER: Read(Label.ENGAGES, account="500500")},
                accounts=frozenset({"500500"}),
            ),
            statement(line(CUSTOMER, "20898200.00")),
            self.QUESTION,
        )
        assert found.comparable == Decimal("20898200.00")


class TestTheQuestionCarriesWhatItNeedsAnswering:
    def test_the_established_accounts_reach_the_criteria(self):
        asked = receipts.question_for(["800008", "222222"])
        assert asked.established == ("Accounts the taxpayer is established to hold: 800008, 222222.",)

    def test_nothing_established_is_stated_as_nothing(self):
        """An absent list and an empty one read differently: the first leaves
        the reader to assume, the second tells them they cannot decide."""
        assert receipts.question_for([]).established == ()

    def test_the_storage_key_does_not_move_with_the_accounts(self):
        """A reading keyed on a list that grows every time an auditor confirms
        an account would lose every answer already given."""
        assert receipts.question_for(["800008"]).label == receipts.RECEIPT_QUESTION_KEY

    def test_the_question_itself_is_not_mutated(self):
        receipts.question_for(["800008"])
        assert receipts.RECEIPT_QUESTION.established == ()


# ------------------------------------------------ the account is a decision too
@pytest.mark.asyncio
class TestAnUnestablishedAccountIsSomebodysDecision:
    """ "All settled", over five accounts nobody had established.

    The panel counted readings, and every reading was agreed - so it said the
    work was done. Beneath the chip saying so, its own warning box said those
    five accounts "stay in the comparison": the deposits naming them sit in
    neither half of it, and the bridge reports a range instead of a figure.
    That is not settled. It is one question away from settled, and the question
    is the auditor's.
    """

    WORDING = TRANSFER

    async def _case(self, session, *, account: str) -> AuditCase:
        taxpayer = Taxpayer(
            name="Statement Holder",
            tin="3001234567",
            vat_number="300123456700003",
            contact_phone="+966500000000",
            contact_address="Riyadh",
            email="finance@example.test",
        )
        session.add(taxpayer)
        await session.flush()
        case = AuditCase(
            case_number="VAT-2026-09700",
            taxpayer_id=taxpayer.id,
            creation_reason="Unestablished account test",
            tax_period_from=date(2025, 4, 1),
            tax_period_to=date(2025, 6, 30),
            audit_manager="B. Manager",
            audit_supervisor="C. Supervisor",
            audit_officer="A. Officer",
        )
        session.add(case)
        await session.flush()
        document = CaseDocument(
            case_id=case.id,
            document_kind=DocumentKind.BANK_STATEMENT,
            filename="statement.xlsx",
            content_type="application/vnd.ms-excel",
            size_bytes=1,
            sha256=uuid.uuid4().hex,
            data=b"x",
        )
        session.add(document)
        await session.flush()
        dataset = Dataset(
            case_id=case.id,
            document_id=document.id,
            kind=DatasetKind.BANK_STATEMENT,
            version=1,
            checksum=uuid.uuid4().hex,
            parse_status=ParseStatus.PARSED,
            is_current=True,
        )
        session.add(dataset)
        await session.flush()
        session.add(
            BankLine(
                dataset_id=dataset.id,
                row_number=1,
                description=self.WORDING,
                deposit_amount=Decimal("368543500.00"),
            )
        )
        session.add(
            ReceiptReading(
                taxpayer_id=taxpayer.id,
                question=receipts.RECEIPT_QUESTION_KEY,
                fingerprint=receipts.fingerprint(self.WORDING),
                wording=self.WORDING,
                label=Label.ENGAGES.value,
                reason="سداد فواتير",
                account_reference=account,
                confirmed=True,
            )
        )
        await session.flush()
        return case

    async def test_an_agreed_reading_naming_an_unestablished_account_still_waits(self, session):
        """Every reading confirmed, and one decision outstanding: whose account
        is 800008. The count used to be zero here."""
        case = await self._case(session, account="800008")
        assert await receipts_service.pending(session, case.id) == 1

    async def test_a_reading_that_names_no_account_is_finished(self, session):
        """Narrowing it must not blunt it: an agreed reading with nothing left
        hanging on it is settled, and the panel should say so."""
        case = await self._case(session, account="")
        assert await receipts_service.pending(session, case.id) == 0
