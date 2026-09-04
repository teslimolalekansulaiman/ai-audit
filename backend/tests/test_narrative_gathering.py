"""Gathering the text a case actually carries, from every document that has any.

The user-visible point of this module is that it is not only invoices. A
register's description column, a ledger account name, a bank narration and a
customs goods description are all the same kind of evidence - the only place on
the file that says what a transaction was for - and the deterministic layer
cannot read any of them.

What is tested here is the deterministic half: what gets selected, how it is
located, and whether what was *not* read is reported. The reading itself is a
model's and is tested in test_evidence_reviewer.py.
"""

import uuid
from datetime import date

import pytest

from app.domain.documents import DocumentKind
from app.investigation import narrative
from app.investigation.enums import DatasetKind, ParseStatus
from app.investigation.models import (
    BankLine,
    CustomsDeclarationLine,
    Dataset,
    LedgerAccount,
    RegisterRow,
)
from app.models import AuditCase, CaseDocument, Taxpayer

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@pytest.fixture
async def case(session):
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
        case_number="VAT-2026-09200",
        taxpayer_id=taxpayer.id,
        creation_reason="Narrative gathering test",
        tax_period_from=date(2025, 1, 1),
        tax_period_to=date(2025, 3, 31),
        audit_manager="B. Manager",
        audit_supervisor="C. Supervisor",
        audit_officer="A. Officer",
    )
    session.add(record)
    await session.flush()
    return record


async def _dataset(session, case, kind: DatasetKind) -> Dataset:
    document = CaseDocument(
        case_id=case.id,
        document_kind=DocumentKind.PURCHASE_REGISTER,
        filename="supplied.xlsx",
        content_type=XLSX,
        size_bytes=1024,
        sha256=uuid.uuid4().hex,
        data=b"not a real workbook; the gatherer reads the dataset, not the bytes",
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
    )
    session.add(dataset)
    await session.flush()
    return dataset


pytestmark = pytest.mark.asyncio


class TestReadingTheRegisters:
    async def test_a_description_becomes_a_passage_with_a_locator(self, session, case):
        """The locator is built here rather than asked of the model.

        A reading nobody can trace back to a row is a reading nobody can check.
        """
        dataset = await _dataset(session, case, DatasetKind.PURCHASE_REGISTER)
        session.add(
            RegisterRow(
                dataset_id=dataset.id,
                row_number=412,
                description="60% دفعة مقدمة, Riyadh fit-out, contract 2024-118",
                counterparty_name="Al Faisaliah Contracting",
            )
        )
        await session.flush()

        gathering = await narrative.gather(session, case.id)

        assert len(gathering.passages) == 1
        passage = gathering.passages[0]
        assert passage.locator == "purchase-register#row-412"
        assert "دفعة مقدمة" in passage.text
        assert passage.parts["counterparty_name"] == "Al Faisaliah Contracting"

    async def test_a_row_carrying_no_text_is_not_a_passage(self, session, case):
        """There is nothing to read, so there is nothing to send."""
        dataset = await _dataset(session, case, DatasetKind.PURCHASE_REGISTER)
        session.add(RegisterRow(dataset_id=dataset.id, row_number=1, invoice_number="INV-1"))
        await session.flush()

        gathering = await narrative.gather(session, case.id)
        assert gathering.passages == ()

    async def test_arabic_is_read_as_written(self, session, case):
        """Rule 1 at its most concrete.

        The engine's blocked-expense matching was once a closed list of eight
        English words, which on an Arabic register matched nothing and reported
        a pass. Nothing here inspects the language.
        """
        dataset = await _dataset(session, case, DatasetKind.SALES_REGISTER)
        session.add(RegisterRow(dataset_id=dataset.id, row_number=7, description="ضيافة وهدايا للعملاء"))
        await session.flush()

        gathering = await narrative.gather(session, case.id)
        assert "ضيافة وهدايا للعملاء" in gathering.passages[0].text

    async def test_specific_rows_can_be_asked_for(self, session, case):
        """What an investigation into eighteen flagged lines actually wants,
        rather than sixty arbitrary ones."""
        dataset = await _dataset(session, case, DatasetKind.PURCHASE_REGISTER)
        for number in range(1, 6):
            session.add(RegisterRow(dataset_id=dataset.id, row_number=number, description=f"line {number}"))
        await session.flush()

        gathering = await narrative.gather(session, case.id, row_numbers=[2, 4])

        assert {passage.locator for passage in gathering.passages} == {
            "purchase-register#row-2",
            "purchase-register#row-4",
        }

    async def test_narrowing_to_rows_still_counts_the_whole_population(self, session, case):
        """So a reading of two rows is never presented as a reading of the register."""
        dataset = await _dataset(session, case, DatasetKind.PURCHASE_REGISTER)
        for number in range(1, 6):
            session.add(RegisterRow(dataset_id=dataset.id, row_number=number, description=f"line {number}"))
        await session.flush()

        gathering = await narrative.gather(session, case.id, row_numbers=[2, 4])

        assert gathering.coverage["PURCHASE_REGISTER"] == (2, 5)
        assert gathering.incomplete
        assert "2 of 5" in gathering.limitation()


class TestEveryOtherDocumentKind:
    """The point of the module: not only invoices."""

    async def test_a_ledger_account_name_is_read(self, session, case):
        dataset = await _dataset(session, case, DatasetKind.GENERAL_LEDGER)
        session.add(
            LedgerAccount(
                dataset_id=dataset.id,
                row_number=9,
                gl_account_code="5410",
                account_name="Entertainment and staff welfare",
                account_type="EXPENSE",
            )
        )
        await session.flush()

        gathering = await narrative.gather(session, case.id)
        passage = gathering.passages[0]
        assert "Entertainment and staff welfare" in passage.text
        # The locator says where in the file it is; the account code travels in
        # the passage. A locator reading "row-5410" would send an auditor
        # looking for a row that is not there.
        assert passage.locator == "general-ledger#row-9"
        assert passage.parts["gl_account_code"] == "5410"

    async def test_a_bank_narration_is_read(self, session, case):
        dataset = await _dataset(session, case, DatasetKind.BANK_STATEMENT)
        session.add(
            BankLine(
                dataset_id=dataset.id,
                row_number=88,
                description="TRF TO AL RAJHI - CONTRACTOR RETENTION",
                counterparty_ref="AR-4417",
            )
        )
        await session.flush()

        gathering = await narrative.gather(session, case.id)
        assert "CONTRACTOR RETENTION" in gathering.passages[0].text

    async def test_a_customs_goods_description_is_read(self, session, case):
        dataset = await _dataset(session, case, DatasetKind.CUSTOMS_IMPORT)
        session.add(
            CustomsDeclarationLine(
                dataset_id=dataset.id,
                row_number=3,
                declaration_number="D-90112",
                description="Refrigeration units, industrial",
                hs_code="8418.69",
                trader_name="Gulf Cold Chain LLC",
            )
        )
        await session.flush()

        gathering = await narrative.gather(session, case.id)
        passage = gathering.passages[0]
        assert "Refrigeration units" in passage.text
        assert passage.parts["hs_code"] == "8418.69"

    async def test_several_kinds_are_gathered_together(self, session, case):
        """One question is put to one reader over everything the case holds."""
        registers = await _dataset(session, case, DatasetKind.PURCHASE_REGISTER)
        bank = await _dataset(session, case, DatasetKind.BANK_STATEMENT)
        session.add(RegisterRow(dataset_id=registers.id, row_number=1, description="fit-out"))
        session.add(BankLine(dataset_id=bank.id, row_number=1, description="transfer"))
        await session.flush()

        gathering = await narrative.gather(session, case.id)

        assert len(gathering.passages) == 2
        assert set(gathering.coverage) == {"PURCHASE_REGISTER", "BANK_STATEMENT"}


class TestSayingWhatItCouldNotRead:
    async def test_a_truncated_read_reports_the_gap(self, session, case):
        """A closed selection must declare itself incomplete.

        Sixty rows of a four-thousand-row register silently presented as "the
        register" is the false pass rule 1 exists to prevent.
        """
        dataset = await _dataset(session, case, DatasetKind.PURCHASE_REGISTER)
        for number in range(1, 12):
            session.add(RegisterRow(dataset_id=dataset.id, row_number=number, description=f"line {number}"))
        await session.flush()

        gathering = await narrative.gather(session, case.id, limit=4)

        assert gathering.coverage["PURCHASE_REGISTER"] == (4, 11)
        assert gathering.incomplete
        assert "4 of 11" in gathering.limitation()
        assert "limited to the rows above" in gathering.limitation()

    async def test_a_complete_read_claims_nothing(self, session, case):
        dataset = await _dataset(session, case, DatasetKind.PURCHASE_REGISTER)
        session.add(RegisterRow(dataset_id=dataset.id, row_number=1, description="fit-out"))
        await session.flush()

        gathering = await narrative.gather(session, case.id)
        assert not gathering.incomplete
        assert gathering.limitation() == ""

    async def test_a_case_with_nothing_readable_gathers_nothing(self, session, case):
        gathering = await narrative.gather(session, case.id)
        assert gathering.passages == ()
        assert gathering.coverage == {}
        assert gathering.limitation() == ""

    async def test_a_superseded_dataset_is_not_read(self, session, case):
        """Only the current version. Reading a replaced file would put figures
        the case no longer stands on in front of the model."""
        dataset = await _dataset(session, case, DatasetKind.PURCHASE_REGISTER)
        dataset.is_current = False
        session.add(RegisterRow(dataset_id=dataset.id, row_number=1, description="old line"))
        await session.flush()

        gathering = await narrative.gather(session, case.id)
        assert gathering.passages == ()


class TestBounds:
    async def test_a_long_narration_is_clipped(self, session, case):
        """Sixty of these have to stay a readable prompt."""
        dataset = await _dataset(session, case, DatasetKind.PURCHASE_REGISTER)
        session.add(RegisterRow(dataset_id=dataset.id, row_number=1, description="x" * 900))
        await session.flush()

        gathering = await narrative.gather(session, case.id)
        assert len(gathering.passages[0].parts["description"]) == narrative.MAX_PASSAGE
