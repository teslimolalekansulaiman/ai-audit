"""A word in a narrative is not evidence of who owns the account it went to.

Rule 22 excludes inter-account transfers from the comparison against declared
sales. A description reading "internal transfer", or "تحويل داخلي", is the
taxpayer's own word about the taxpayer's own money, and for a while it was the
whole of the evidence: anyone could take a deposit out of the test by typing it.

The accounts list closed half the gap - a narrative naming account 800008 can be
checked. The other half stayed open for longer, because a narrative reading
"TRANSFER TO ABC TRADING CO" names no account at all, and nothing compared ABC
Trading with who the taxpayer actually is.

"Internal" does not mean "ours" either. A transfer inside one bank is internal to
that bank when it goes to a stranger's account there, which is exactly the case
the word covers and the evidence does not.

So the word is never read. What is read is the account or the party the line
names, and what decides is whether that is on a list somebody established.
"""

from __future__ import annotations

import uuid

import pytest

from app.domain import identity
from app.investigation import bank_accounts, ownership, taxpayer_names
from app.investigation.enums import AccountSource, AliasSource, OwnershipVerdict


class TestTheNamesAreCompared:
    """What a registry, a bank and an invoice disagree about while meaning one company."""

    def test_the_legal_form_is_not_part_of_who_the_party_is(self):
        assert identity.same("XYZ Trading Company", "XYZ Trading Co.")
        assert identity.same("XYZ Trading Co. LLC", "XYZ Trading")

    def test_a_different_company_is_a_different_company(self):
        assert not identity.same("ABC Trading Co.", "XYZ Trading Co.")

    def test_arabic_orthography_is_folded(self):
        """Alef and ya variants, the ta marbuta, the definite article."""
        assert identity.same("شركة إكس واي زد للتجارة", "شركه اكس واي زد للتجاره")

    def test_nothing_is_transliterated(self):
        """An entity writing itself in two scripts is two names, both recorded.

        A romanisation chosen here would be imposed on every name that followed,
        and the ones it got wrong would fail silently as non-matches.
        """
        assert not identity.same("شركة إكس واي زد للتجارة", "XYZ Trading Co.")

    def test_a_name_that_is_only_a_legal_form_names_nobody(self):
        """And must never match, or it would match every company at once."""
        assert identity.normalise("شركة") == ""
        assert identity.normalise("LLC") == ""
        assert not identity.same("LLC", "شركة")
        assert not identity.same("Co.", "Co.")

    def test_a_close_name_is_not_the_same_name(self):
        """The single most important guard in the whole design."""
        assert not identity.same("Mohammed Trading Est.", "Mohammad Trading Establishment")
        assert identity.resembles("Mohammed Trading Est.", "Mohammad Trading Establishment").close

    def test_resemblance_carries_facts_and_not_a_confidence(self):
        found = identity.resembles("Al Faisaliah Retail Group", "Al Faisaliah Retail")
        assert found.shared and found.of
        assert 0.0 <= found.ratio <= 1.0


class TestTheVerdict:
    """Established, not established, and the honest third state."""

    def _names(self, *held):
        rows = []
        for name in held:
            alias = taxpayer_names.TaxpayerAlias(
                taxpayer_id=uuid.uuid4(),
                name=name,
                normalised=identity.normalise(name),
                source=AliasSource.REGISTRATION,
            )
            rows.append(alias)
        return taxpayer_names.Known({row.normalised: row for row in rows})

    def _accounts(self, *held):
        from app.investigation.models import TaxpayerBankAccount

        rows = [
            TaxpayerBankAccount(
                taxpayer_id=uuid.uuid4(),
                reference=ref,
                normalised=bank_accounts.normalise(ref),
                source=AccountSource.STATEMENT,
            )
            for ref in held
        ]
        return bank_accounts.Known({row.normalised: row for row in rows})

    def test_example_one_the_counterparty_is_somebody_else(self):
        """TRANSFER TO ABC TRADING CO, on XYZ Trading Co.'s account.

        There is no evidence that ABC Trading belongs to XYZ Trading, and the
        system must not classify it as an inter-account transfer.
        """
        found = ownership.of(
            counterparty_name="ABC Trading Co.",
            names=self._names("XYZ Trading Co."),
            accounts=self._accounts(),
        )
        assert found.verdict is OwnershipVerdict.NOT_ESTABLISHED
        assert not found.supports_exclusion
        assert "ABC Trading Co." in found.basis
        assert "Nothing on this case establishes" in found.basis

    def test_example_two_the_counterparty_is_the_taxpayer(self):
        """Transfer to XYZ Trading Company, on XYZ Trading Co.'s account."""
        found = ownership.of(
            counterparty_name="XYZ Trading Company",
            names=self._names("XYZ Trading Co."),
            accounts=self._accounts(),
        )
        assert found.verdict is OwnershipVerdict.ESTABLISHED
        assert found.supports_exclusion
        assert "established to trade under" in found.basis

    def test_the_destination_account_settles_it_too(self):
        found = ownership.of(
            account_reference="SA03 8000 0000 6080 1016 7519",
            accounts=self._accounts("SA0380000000608010167519"),
            names=self._names(),
        )
        assert found.verdict is OwnershipVerdict.ESTABLISHED

    def test_an_account_nobody_established_is_not_established(self):
        found = ownership.of(
            account_reference="800008",
            accounts=self._accounts("999999"),
            names=self._names(),
        )
        assert found.verdict is OwnershipVerdict.NOT_ESTABLISHED
        assert not found.supports_exclusion

    def test_a_line_naming_nobody_is_unknown_and_not_excluded(self):
        """ "تحويل داخلي" with no account and no party.

        Not established, not refuted - and a deposit excluded on it is a deposit
        excluded on the taxpayer's own say-so.
        """
        found = ownership.of(names=self._names("XYZ Trading Co."), accounts=self._accounts())
        assert found.verdict is OwnershipVerdict.UNKNOWN
        assert not found.supports_exclusion
        assert "does not say whose account" in found.basis

    def test_an_arabic_name_matching_an_arabic_alias_is_established(self):
        found = ownership.of(
            counterparty_name="تحويل إلى شركة اكس واي زد للتجاره".replace("تحويل إلى ", ""),
            names=self._names("شركة إكس واي زد للتجارة"),
            accounts=self._accounts(),
        )
        assert found.verdict is OwnershipVerdict.ESTABLISHED

    def test_a_close_name_is_offered_and_never_accepted(self):
        found = ownership.of(
            counterparty_name="Mohammad Trading Establishment",
            names=self._names("Mohammed Trading Est."),
            accounts=self._accounts(),
        )
        assert found.verdict is OwnershipVerdict.NOT_ESTABLISHED
        assert not found.supports_exclusion
        assert found.resembles == "Mohammed Trading Est."
        assert "resembles" in found.basis

    def test_the_account_is_tried_before_the_name(self):
        """An account number on the list came off a statement the auditor holds;
        a name matching the taxpayer's is a name matching a name."""
        found = ownership.of(
            account_reference="800008",
            counterparty_name="Somebody Else Co.",
            accounts=self._accounts("800008"),
            names=self._names("XYZ Trading Co."),
        )
        assert found.verdict is OwnershipVerdict.ESTABLISHED
        assert found.named == "800008"


class TestTheStore:
    async def test_the_case_name_is_adopted_without_asking(self, session, case_id):
        from app.models import AuditCase

        case = await session.get(AuditCase, uuid.UUID(str(case_id)))
        added = await taxpayer_names.adopt_from_registration(session, case.taxpayer_id)
        assert added

        held = await taxpayer_names.known(session, case.taxpayer_id)
        assert held.holds(added[0])
        assert held.basis(added[0]) is AliasSource.REGISTRATION
        # A document, not somebody's word.
        assert added[0] in held.evidenced

    async def test_adopting_twice_adds_nothing(self, session, case_id):
        from app.models import AuditCase

        case = await session.get(AuditCase, uuid.UUID(str(case_id)))
        await taxpayer_names.adopt_from_registration(session, case.taxpayer_id)
        assert await taxpayer_names.adopt_from_registration(session, case.taxpayer_id) == ()

    async def test_an_auditor_name_is_marked_as_a_judgement(self, session, case_id):
        from app.models import AuditCase

        case = await session.get(AuditCase, uuid.UUID(str(case_id)))
        await taxpayer_names.remember(
            session, case.taxpayer_id, "Al Faisaliah Retail", source=AliasSource.AUDITOR, by="a@b.c"
        )
        held = await taxpayer_names.known(session, case.taxpayer_id)
        assert held.holds("AL FAISALIAH RETAIL CO")
        # Not evidenced: a reader checking a clean result is entitled to know
        # which exclusions rest on a document and which on somebody's word.
        assert "Al Faisaliah Retail" not in held.evidenced

    async def test_a_name_that_names_nobody_is_refused(self, session, case_id):
        from app.models import AuditCase

        case = await session.get(AuditCase, uuid.UUID(str(case_id)))
        assert (
            await taxpayer_names.remember(session, case.taxpayer_id, "شركة", source=AliasSource.AUDITOR)
            is None
        )

    async def test_a_second_claim_never_overwrites_the_first(self, session, case_id):
        from app.models import AuditCase

        case = await session.get(AuditCase, uuid.UUID(str(case_id)))
        first = await taxpayer_names.remember(
            session, case.taxpayer_id, "Tabuk Cold Storage", source=AliasSource.REGISTRATION
        )
        assert first is not None
        assert (
            await taxpayer_names.remember(
                session, case.taxpayer_id, "Tabuk Cold Storage Co.", source=AliasSource.AUDITOR
            )
            is None
        )
        held = await taxpayer_names.known(session, case.taxpayer_id)
        assert held.basis("Tabuk Cold Storage") is AliasSource.REGISTRATION

    async def test_a_counterparty_nobody_established_is_a_question(self, session, case_id):
        from app.models import AuditCase

        case = await session.get(AuditCase, uuid.UUID(str(case_id)))
        await taxpayer_names.adopt_from_registration(session, case.taxpayer_id)
        held = await taxpayer_names.known(session, case.taxpayer_id)

        unknown = held.unknown(["ABC Trading Co.", "ABC Trading Company", "", None])
        # One question about one party, not one per line that named it.
        assert len(unknown) == 1
        assert unknown[0] == "ABC Trading Co."


class TestTheQuestionIsToldWhoTheTaxpayerIs:
    def test_the_names_reach_the_established_facts(self):
        from app.investigation import receipts

        asked = receipts.question_for(("800008",), ("XYZ Trading Co.",))
        blob = " ".join(asked.established)
        assert "800008" in blob
        assert "XYZ Trading Co." in blob
        assert "is not the taxpayer, whatever the line calls the movement" in blob

    def test_with_neither_it_says_so_rather_than_implying_nothing_applies(self):
        from app.investigation import receipts

        assert receipts.question_for().established == ()

    def test_the_storage_key_does_not_move_with_the_facts(self):
        """A reading keyed on a list that grows would lose every answer given."""
        from app.investigation import receipts

        assert receipts.question_for(("1",), ("A",)).label == receipts.RECEIPT_QUESTION.label


@pytest.mark.parametrize(
    "described",
    ["internal transfer", "تحويل داخلي", "INTERNAL TRANSFER - OWN ACCOUNT"],
)
def test_the_word_itself_decides_nothing(described):
    """Whatever the line calls the movement, the verdict comes from the lists.

    This is the whole rule in one assertion: a narrative that says it is
    internal and names nobody is UNKNOWN, and a deposit is not excluded on it.
    """
    found = ownership.of(counterparty_name="", account_reference="")
    assert found.verdict is OwnershipVerdict.UNKNOWN
    assert not found.supports_exclusion
    assert described  # the wording played no part in reaching that answer


class TestTheGateBitesOnTheScreen:
    """The verdict is not a label beside a row - it decides what the row does.

    Everything above is the arithmetic. This is the half that matters: a claimed
    inter-account transfer whose counterparty nobody established does not leave
    the comparison against declared sales, and the screen says why.
    """

    WORDING = "TRANSFER TO ABC TRADING CO"

    async def _case(self, session, *, counterparty, taxpayer_name="XYZ Trading Co."):
        from datetime import date
        from decimal import Decimal

        from app.ai.criteria import Label
        from app.domain.documents import DocumentKind
        from app.investigation import receipts
        from app.investigation.enums import DatasetKind, ParseStatus
        from app.investigation.models import BankLine, Dataset, ReceiptReading
        from app.investigation.questions import INTERNAL_TRANSFER
        from app.models import AuditCase, CaseDocument, Taxpayer

        taxpayer = Taxpayer(
            name=taxpayer_name,
            tin="3011223344",
            vat_number="301122334400103",
            contact_phone="+966500000000",
            contact_address="Riyadh",
            email="t@example.invalid",
        )
        session.add(taxpayer)
        await session.flush()
        case = AuditCase(
            case_number=f"VAT-2026-{uuid.uuid4().int % 100000:05d}",
            taxpayer_id=taxpayer.id,
            creation_reason="Ownership gate test",
            tax_period_from=date(2025, 1, 1),
            tax_period_to=date(2025, 12, 31),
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
                deposit_amount=Decimal("42500.00"),
            )
        )
        session.add(
            ReceiptReading(
                taxpayer_id=taxpayer.id,
                question=receipts.RECEIPT_QUESTION_KEY,
                fingerprint=receipts.fingerprint(self.WORDING),
                wording=self.WORDING,
                label=Label.NOT_ENGAGED.value,
                reason="Described as a transfer.",
                disqualifier=INTERNAL_TRANSFER,
                counterparty_name=counterparty,
                confirmed=True,
            )
        )
        await taxpayer_names.adopt_from_registration(session, taxpayer.id)
        await session.flush()
        return case

    async def test_a_transfer_to_somebody_else_does_not_leave_the_comparison(self, session):
        """Your first example, end to end."""
        from app.investigation import receipts_service

        case = await self._case(session, counterparty="ABC Trading Co.")
        view = await receipts_service.view(session, case.id)
        [row] = view["wordings"]

        assert row["excluded_under"] == "INTERNAL_TRANSFER"
        assert row["ownership"] == OwnershipVerdict.NOT_ESTABLISHED.value
        assert row["exclusion_supported"] is False
        assert "ABC Trading Co." in row["ownership_basis"]
        assert view["unknown_counterparties"] == ["ABC Trading Co."]

    async def test_a_transfer_to_the_taxpayer_itself_does(self, session):
        """Your second example, end to end."""
        from app.investigation import receipts_service

        case = await self._case(session, counterparty="XYZ Trading Company")
        view = await receipts_service.view(session, case.id)
        [row] = view["wordings"]

        assert row["ownership"] == OwnershipVerdict.ESTABLISHED.value
        assert row["exclusion_supported"] is True
        assert view["unknown_counterparties"] == []

    async def test_an_unestablished_counterparty_is_an_outstanding_decision(self, session):
        """Every reading agreed, and one decision left: whose company is ABC Trading.

        The count used to be zero here, exactly as it used to be zero over five
        unestablished accounts and three hundred and sixty-eight million riyals.
        """
        from app.investigation import receipts_service

        case = await self._case(session, counterparty="ABC Trading Co.")
        assert await receipts_service.pending(session, case.id) == 1

    async def test_an_established_one_is_not(self, session):
        from app.investigation import receipts_service

        case = await self._case(session, counterparty="XYZ Trading Company")
        assert await receipts_service.pending(session, case.id) == 0

    async def test_another_exclusion_is_not_asked_who_it_came_from(self, session):
        """Only the transfer claim turns on ownership. Asking who a loan came
        from would be asking a question nothing turns on."""
        from sqlalchemy import select

        from app.ai.criteria import Label
        from app.investigation import receipts, receipts_service
        from app.investigation.models import ReceiptReading
        from app.investigation.questions import FINANCING

        case = await self._case(session, counterparty="ABC Trading Co.")
        held = (
            await session.execute(
                select(ReceiptReading).where(ReceiptReading.fingerprint == receipts.fingerprint(self.WORDING))
            )
        ).scalar_one()
        held.disqualifier = FINANCING
        held.label = Label.NOT_ENGAGED.value
        await session.flush()

        view = await receipts_service.view(session, case.id)
        [row] = view["wordings"]
        assert row["ownership"] == ""
        assert row["exclusion_supported"] is True
