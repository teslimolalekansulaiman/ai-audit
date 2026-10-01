"""Sixty-seven readings agreed, and the screen said exactly what it said before.

A confirmed reading does not reach a finding until a round runs. That is the
right design - the round is the record, and a figure nobody can point at a round
for is a figure nobody can cite. But it means an auditor who works through
sixty-seven descriptions, agrees every one, and opens the reconciliation screen
sees the numbers they saw an hour ago, with nothing anywhere saying why.

The conclusion they draw is that the platform threw the work away. The
conclusion the next auditor draws is not to do the work.

So the screen says what the next round would find. It is free: the view already
builds a live rule context on every request, and that context reads confirmed
readings, so running the catalogue against it is exactly the next round's
answer. Nothing is stored, nothing becomes a finding, and it is attached only
where it differs - a preview equal to the stored figure is noise on every row.

What "differs" means cost a second pass. The preview asked for a *concluded*
status as well as figures, which reads as caution and is not: a comparison that
was drawn and had its conclusion withheld - the figures stand, and the answer
turns on value nobody has placed - has more to say than almost any other row,
and it said nothing. That is the case this file was written about. Seventy
deposits reading "تحويل داخلي" and naming no account do not leave the
comparison, because the exclusion rule 22 states for them is the one of its
three that has to be established; what agreeing them does is move the
comparison from a difference of SAR 366m to a conclusion nobody can draw yet.
An auditor who is told that goes and establishes the accounts. An auditor shown
stale figures concludes the platform threw the work away, which is where this
started.

So the discriminator is the bridge and not the status, and the sentence shown
depends on which: a figure where there is one to act on, and plainly no figure
where the next round would withhold it.
"""

import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import delete, select

from app.domain.documents import DocumentKind
from app.investigation import service
from app.investigation.enums import (
    DatasetKind,
    ParseStatus,
    ReconciliationKind,
    ReconciliationStatus,
    RoundStatus,
    RoundTrigger,
)
from app.investigation.models import (
    BankLine,
    Dataset,
    InvestigationRound,
    ReceiptReading,
    Reconciliation,
    VatReturnBox,
)
from app.investigation.questions import INTERNAL_TRANSFER, RECEIPT_QUESTION_KEY
from app.investigation.receipts import fingerprint
from app.models import AuditCase, CaseDocument, Taxpayer

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

#: The wording seventy deposits and SAR 368,543,500 carried on the case that
#: found this, in the language the statement is written in.
TRANSFER = "تحويل داخلي"


async def case_with_a_round(session) -> tuple[AuditCase, InvestigationRound]:
    taxpayer = Taxpayer(
        name="Any Taxpayer",
        tin="3007778889",
        vat_number="300777888900003",
        contact_phone="+966500000004",
        contact_address="Riyadh",
        email="finance@example.test",
    )
    session.add(taxpayer)
    await session.flush()
    case = AuditCase(
        case_number="VAT-2026-09950",
        taxpayer_id=taxpayer.id,
        creation_reason="Provisional preview test",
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
        filename="bank.xlsx",
        content_type=XLSX,
        size_bytes=1024,
        sha256=uuid.uuid4().hex,
        data=b"not a real workbook",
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
            transaction_date=date(2025, 5, 1),
            description=TRANSFER,
            deposit_amount=Decimal("368543500.00"),
        )
    )

    # A return too, because the comparison this previews is the bank against
    # what the return declares. Without one the live run produces nothing for
    # it, and a preview on a comparison that cannot be drawn is not a preview.
    returned = CaseDocument(
        case_id=case.id,
        document_kind=DocumentKind.VAT_RETURN,
        filename="return.xlsx",
        content_type=XLSX,
        size_bytes=1024,
        sha256=uuid.uuid4().hex,
        data=b"not a real workbook",
    )
    session.add(returned)
    await session.flush()
    return_set = Dataset(
        case_id=case.id,
        document_id=returned.id,
        kind=DatasetKind.VAT_RETURN,
        version=1,
        checksum=uuid.uuid4().hex,
        parse_status=ParseStatus.PARSED,
        is_current=True,
    )
    session.add(return_set)
    await session.flush()
    session.add_all(
        [
            VatReturnBox(
                dataset_id=return_set.id,
                box_code="1",
                box_key="standard_rated_sales",
                label="Standard rated sales",
                section="sales",
                amount=Decimal("2398931.61"),
                vat=Decimal("359839.74"),
            ),
        ]
    )
    await session.flush()

    round_ = InvestigationRound(
        case_id=case.id,
        round_number=1,
        trigger=RoundTrigger.INITIAL,
        status=RoundStatus.COMPLETED,
        started_at=datetime(2025, 7, 1, tzinfo=UTC),
        finished_at=datetime(2025, 7, 1, tzinfo=UTC),
    )
    session.add(round_)
    await session.flush()
    return case, round_


async def stored(session, round_, *, unexplained: str | None, status: ReconciliationStatus):
    """What the round recorded for the deposits comparison."""
    session.add(
        Reconciliation(
            round_id=round_.id,
            kind=ReconciliationKind.BANK_RECEIPTS_VS_RETURN,
            label="Customer receipts against declared sales including VAT",
            declared=Decimal("2398931.61"),
            reconstructed=Decimal("368543500.00"),
            unexplained=None if unexplained is None else Decimal(unexplained),
            status=status,
            declared_source="VAT return",
            reconstructed_source="Bank statement",
        )
    )
    await session.flush()


async def agree(session, case, *, when: datetime, under: str = INTERNAL_TRANSFER, account: str = ""):
    """An auditor settling the wording, after the round ran.

    ``account`` is what corroborates it, and is deliberately empty by default.
    "تحويل داخلي" and no more is the taxpayer's own word about the taxpayer's
    own money: the exclusion rule 22 states for it is the one of the three that
    has to be established before it is applied, so agreeing this reading alone
    does not take the money out of the comparison. It moves the comparison from
    a difference to a conclusion withheld, which is a change worth showing and
    the one most of this file is now about.
    """
    session.add(
        ReceiptReading(
            taxpayer_id=case.taxpayer_id,
            question=RECEIPT_QUESTION_KEY,
            fingerprint=fingerprint(TRANSFER),
            wording=TRANSFER,
            label="NOT_ENGAGED",
            reason="A movement between the taxpayer's own accounts",
            disqualifier=under,
            account_reference=account,
            confirmed=True,
            confirmed_by="A. Officer",
            confirmed_at=when,
        )
    )
    await session.flush()


async def establish(session, case, reference: str = "9988") -> None:
    """The account the claim names, recorded as the taxpayer's own.

    What turns the claim into the exclusion. Written through the store rather
    than inserted, so the test establishes an account the way a case does.
    """
    from app.investigation import bank_accounts
    from app.investigation.enums import AccountSource

    await bank_accounts.remember(session, case.taxpayer_id, reference, source=AccountSource.STATEMENT)
    await session.flush()


def deposits(view):
    return next(
        entry for entry in view.reconciliations if entry.kind is ReconciliationKind.BANK_RECEIPTS_VS_RETURN
    )


@pytest.mark.asyncio
class TestAgreeingAReadingShowsWhatItWouldChange:
    async def test_nothing_agreed_since_the_round_shows_no_preview(self, session):
        """A screen that previews on every load is a screen with a second set
        of numbers on every row, and an auditor with no way to tell which is
        the record."""
        case, round_ = await case_with_a_round(session)
        await stored(session, round_, unexplained="366144568.39", status=ReconciliationStatus.UNEXPLAINED)
        view = await service.reconciliation_view(session, case.id, None)
        assert all(entry.would_become is None for entry in view.reconciliations)

    async def test_a_reading_agreed_after_the_round_is_counted(self, session):
        case, round_ = await case_with_a_round(session)
        await stored(session, round_, unexplained="366144568.39", status=ReconciliationStatus.UNEXPLAINED)
        await agree(session, case, when=round_.started_at + timedelta(hours=1))

        view = await service.reconciliation_view(session, case.id, None)
        assert deposits(view).would_become is not None
        assert deposits(view).would_become.readings_since == 1

    async def test_a_reading_agreed_before_the_round_is_not(self, session):
        """The round already took it up. Counting it would report a change the
        figures on screen have already had."""
        case, round_ = await case_with_a_round(session)
        await stored(session, round_, unexplained="366144568.39", status=ReconciliationStatus.UNEXPLAINED)
        await agree(session, case, when=round_.started_at - timedelta(hours=1))

        view = await service.reconciliation_view(session, case.id, None)
        assert all(entry.would_become is None for entry in view.reconciliations)

    async def test_an_unconfirmed_reading_is_not_counted(self, session):
        """Nothing counts until the auditor agrees it - the whole point of the
        confirm gate, and it holds here too.

        Two wordings, because one cannot show this. With nothing agreed the
        comparison cannot be drawn at all, so a screen with no preview on it
        proves only that the comparison did not run - not that the gate was
        checked. One agreed reading makes it drawable and the preview fire; the
        unagreed one beside it must not be in the count that preview reports.
        """
        case, round_ = await case_with_a_round(session)
        await stored(session, round_, unexplained="366144568.39", status=ReconciliationStatus.UNEXPLAINED)
        await agree(session, case, when=round_.started_at + timedelta(hours=1))
        session.add(
            ReceiptReading(
                taxpayer_id=case.taxpayer_id,
                question=RECEIPT_QUESTION_KEY,
                fingerprint="a-second-wording",
                wording="إيداع نقدي",
                label="NOT_ENGAGED",
                reason="proposed, not agreed",
                confirmed=False,
                # Set deliberately. In practice an unagreed reading has none,
                # so without this the test passes whether the gate is checked
                # or only the timestamp is.
                confirmed_at=round_.started_at + timedelta(hours=2),
            )
        )
        await session.flush()

        would = deposits(await service.reconciliation_view(session, case.id, None)).would_become
        assert would is not None, "the preview never fired, so this proves nothing"
        assert would.readings_since == 1, "an unagreed reading was counted as work done"


@pytest.mark.asyncio
class TestThePreviewCarriesBothFigures:
    async def test_it_says_what_the_round_recorded(self, session):
        """So the move is on one line rather than something the reader works
        out by comparing two parts of the page by eye."""
        case, round_ = await case_with_a_round(session)
        await stored(session, round_, unexplained="366144568.39", status=ReconciliationStatus.UNEXPLAINED)
        await agree(session, case, when=round_.started_at + timedelta(hours=1))

        would = deposits(await service.reconciliation_view(session, case.id, None)).would_become
        assert would.was_unexplained == Decimal("366144568.39")
        assert would.was_status is ReconciliationStatus.UNEXPLAINED

    async def test_agreeing_the_reading_withholds_the_conclusion(self, session):
        """SAR 368,543,500 claimed as a movement between the taxpayer's own
        accounts, with nothing naming whose account it came from. Agreeing that
        reading does not take the money out of the comparison - the exclusion
        rule 22 states for it is the one that has to be established - but it
        does change the answer, from a difference of SAR 366m to a conclusion
        withheld. That is the move the preview exists to show, and showing it
        is what sends the auditor to the question rather than to the taxpayer.
        """
        case, round_ = await case_with_a_round(session)
        await stored(session, round_, unexplained="366144568.39", status=ReconciliationStatus.UNEXPLAINED)
        await agree(session, case, when=round_.started_at + timedelta(hours=1))

        would = deposits(await service.reconciliation_view(session, case.id, None)).would_become
        assert would is not None, "the preview never fired, so this proves nothing"
        assert would.status is ReconciliationStatus.NOT_COMPARABLE
        assert would.unexplained != Decimal("366144568.39")

    async def test_and_establishing_the_account_takes_the_money_out(self, session):
        """The other half, and the case the rule is written for. Once the
        account the claim names is established as the taxpayer's, the exclusion
        applies and the comparison concludes - and the preview says so with a
        figure, because now there is one to act on."""
        case, round_ = await case_with_a_round(session)
        await stored(session, round_, unexplained="366144568.39", status=ReconciliationStatus.UNEXPLAINED)
        await establish(session, case)
        await agree(session, case, when=round_.started_at + timedelta(hours=1), account="9988")

        would = deposits(await service.reconciliation_view(session, case.id, None)).would_become
        assert would is not None, "the preview never fired, so this proves nothing"
        assert would.status is not ReconciliationStatus.NOT_COMPARABLE
        assert would.unexplained != Decimal("366144568.39")

    async def test_nothing_is_written(self, session):
        """The round stays the record. A preview that quietly rewrote it would
        be a finding nobody ran and nobody can reproduce."""
        case, round_ = await case_with_a_round(session)
        await stored(session, round_, unexplained="366144568.39", status=ReconciliationStatus.UNEXPLAINED)
        await agree(session, case, when=round_.started_at + timedelta(hours=1))
        await service.reconciliation_view(session, case.id, None)

        row = await session.scalar(select(Reconciliation).where(Reconciliation.round_id == round_.id))
        assert row.unexplained == Decimal("366144568.39")
        assert row.status is ReconciliationStatus.UNEXPLAINED

    async def test_a_comparison_that_would_not_move_carries_no_preview(self, session):
        """Attached only where it differs. Every other row keeps one set of
        numbers, which is the only way the previewed row reads as special.

        Two ways a row can have nothing to say, and both have to hold:

        The sales comparison this case cannot draw at all - no register is
        attached - has no opinion about what agreeing a deposit would do, and
        previewing it as NOT_RUN would say the agreement is about to un-run it.

        The deposits comparison *can* be drawn, and here it comes out exactly
        where the round left it. That is the guard this test is really for: it
        is the only one that distinguishes "nothing moved" from "nothing ran",
        and without a row in that state the check passes on the wrong one.
        """
        case, round_ = await case_with_a_round(session)
        await stored(session, round_, unexplained="366144568.39", status=ReconciliationStatus.UNEXPLAINED)
        await agree(session, case, when=round_.started_at + timedelta(hours=1))

        # Ask once with a stored figure that is deliberately stale, to learn
        # what the live run actually produces, then store that instead - a
        # round that has already taken the reading up.
        moved = deposits(await service.reconciliation_view(session, case.id, None)).would_become
        assert moved is not None, "the preview never fired, so this proves nothing"
        await session.execute(delete(Reconciliation).where(Reconciliation.round_id == round_.id))
        session.add(
            Reconciliation(
                round_id=round_.id,
                kind=ReconciliationKind.BANK_RECEIPTS_VS_RETURN,
                label="Customer receipts against declared sales including VAT",
                declared=Decimal("2398931.61"),
                reconstructed=Decimal("368543500.00"),
                unexplained=moved.unexplained,
                status=moved.status,
                declared_source="VAT return",
                reconstructed_source="Bank statement",
            )
        )
        session.add(
            Reconciliation(
                round_id=round_.id,
                kind=ReconciliationKind.SALES,
                label="Sales value against the register",
                declared=Decimal("2398931.61"),
                reconstructed=Decimal("2398931.61"),
                unexplained=Decimal("0.00"),
                status=ReconciliationStatus.MATCHED,
                declared_source="VAT return",
                reconstructed_source="Sales register",
            )
        )
        await session.flush()

        view = await service.reconciliation_view(session, case.id, None)
        by_kind = {entry.kind: entry for entry in view.reconciliations}
        # Drawn, unchanged, so no second figure on it.
        assert by_kind[ReconciliationKind.BANK_RECEIPTS_VS_RETURN].would_become is None
        # Not drawable at all, so no opinion either.
        assert by_kind[ReconciliationKind.SALES].would_become is None


@pytest.mark.asyncio
class TestThePreviewNeverBreaksTheScreen:
    async def test_a_failing_preview_leaves_the_stored_figures(self, session, monkeypatch):
        """The round is the record and it is already on the page. A preview
        that fails is a preview nobody sees, not a screen that fails."""
        case, round_ = await case_with_a_round(session)
        await stored(session, round_, unexplained="366144568.39", status=ReconciliationStatus.UNEXPLAINED)
        await agree(session, case, when=round_.started_at + timedelta(hours=1))

        def explode(*args, **kwargs):
            raise RuntimeError("the catalogue fell over")

        monkeypatch.setattr(service, "run_reconciliations", explode)
        view = await service.reconciliation_view(session, case.id, None)
        assert deposits(view).unexplained == Decimal("366144568.39")
        assert deposits(view).would_become is None

    async def test_it_calls_no_model(self, session, monkeypatch):
        """Drawn on every open of the tab, so a preview costing a model call
        is a preview nobody can afford to show."""
        import app.llm.service as llm_service

        async def refuse(*args, **kwargs):  # pragma: no cover - must not run
            raise AssertionError("the preview reached a model")

        monkeypatch.setattr(llm_service.LLMService, "complete", refuse)
        case, round_ = await case_with_a_round(session)
        await stored(session, round_, unexplained="366144568.39", status=ReconciliationStatus.UNEXPLAINED)
        await agree(session, case, when=round_.started_at + timedelta(hours=1))
        assert await service.reconciliation_view(session, case.id, None) is not None

    async def test_a_case_with_no_round_is_unaffected(self, session):
        case, _ = await case_with_a_round(session)
        await session.execute(delete(InvestigationRound).where(InvestigationRound.case_id == case.id))
        await session.flush()
        view = await service.reconciliation_view(session, case.id, None)
        assert view.reconciliations == []
