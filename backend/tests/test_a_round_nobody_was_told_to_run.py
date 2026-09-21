"""Six decisions made, and the screen that took them said nothing back.

An auditor works the Readings tab, settles what six purchase descriptions
mean, and is shown exactly the screen they were shown before. Nothing says the
decisions were recorded. Nothing says a round has to run before any check takes
them up. The button that runs one is under Received documents, two tabs away,
beside the file uploads.

So the auditor asks what they just did - which is the question this exists to
answer, and the one the reconciliation screen already answers for its own
figures. This is the same answer for the checks, on the screens that hold the
decisions rather than the comparisons.

What the preview may claim is the whole of the difficulty. It cannot say "your
readings are worth SAR n": it has no way to attribute one difference to one
cause, and a register re-uploaded since the round moves figures too. What it
can say, and does, is what a round run now would report - which is true
whatever the reason, and is the thing the auditor is about to do.

The rest is rule 2 applied to a preview rather than to a check. An empty list
of changes and a preview that could not run are the same screen and opposite
facts, so they are different fields; a list cut for length says it was cut; and
a check the live pass could not run is never drawn as a change, because "your
readings un-ran a check" is the one thing agreeing a reading cannot do.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest

from app.domain.documents import DocumentKind
from app.investigation import pending_round
from app.investigation.enums import (
    DatasetKind,
    ParseStatus,
    RoundStatus,
    RoundTrigger,
    RuleCategory,
    RuleStatus,
    Severity,
)
from app.investigation.models import (
    Dataset,
    InvestigationRound,
    ReceiptReading,
    RegisterRow,
    RuleResult,
)
from app.investigation.questions import DEDUCTIBILITY_QUESTION_KEY
from app.investigation.receipts import fingerprint
from app.models import AuditCase, CaseDocument, Taxpayer

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

#: A description in the language the register that found this was written in,
#: and deliberately one no word list matches. The point is a line only a person
#: can settle - a fast path that already classified it would prove nothing
#: about what settling it does.
WORDING = "سداد الدفعة الثالثة من عقد للتأمين الطبي"

WHEN_THE_ROUND_RAN = datetime(2025, 7, 1, tzinfo=UTC)
AFTER = WHEN_THE_ROUND_RAN + timedelta(hours=2)
BEFORE = WHEN_THE_ROUND_RAN - timedelta(hours=2)


async def a_case_with_a_round(session, number: str) -> tuple[AuditCase, InvestigationRound]:
    """A purchase register of one described line, and a round that read it."""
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
        case_number=number,
        taxpayer_id=taxpayer.id,
        creation_reason="Pending-round preview test",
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
        document_kind=DocumentKind.PURCHASE_REGISTER,
        filename="purchases.xlsx",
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
        kind=DatasetKind.PURCHASE_REGISTER,
        version=1,
        checksum=uuid.uuid4().hex,
        parse_status=ParseStatus.PARSED,
        is_current=True,
    )
    session.add(dataset)
    await session.flush()
    session.add(
        RegisterRow(
            dataset_id=dataset.id,
            row_number=2,
            invoice_number="PI-0001",
            invoice_date=date(2025, 5, 1),
            counterparty_tax_id="300111222333003",
            counterparty_name="Riyadh Trading Company",
            description=WORDING,
            amount_excl_vat=Decimal("63218.25"),
            vat_charged=Decimal("9482.74"),
            total_incl_vat=Decimal("72700.99"),
        )
    )

    round_ = InvestigationRound(
        case_id=case.id,
        round_number=1,
        trigger=RoundTrigger.INITIAL,
        status=RoundStatus.COMPLETED,
        started_at=WHEN_THE_ROUND_RAN,
        finished_at=WHEN_THE_ROUND_RAN,
    )
    session.add(round_)
    await session.flush()
    return case, round_


async def recorded(
    session,
    round_,
    *,
    code: str = "PR-BLK-001",
    status: RuleStatus = RuleStatus.NOT_RUN,
    records: int = 0,
    vat: str | None = None,
) -> None:
    """What the round wrote down for one check."""
    session.add(
        RuleResult(
            round_id=round_.id,
            rule_code=code,
            rule_name="Purchases suggesting non-deductible input VAT",
            category=RuleCategory.PURCHASE,
            status=status,
            severity=Severity.MEDIUM,
            records_evaluated=0,
            records_affected=records,
            amount_affected=None,
            vat_impact=None if vat is None else Decimal(vat),
            metrics={},
            skipped_reason="Nothing could classify any of the description(s) on this register.",
            summary="Nothing could classify any of the description(s) on this register.",
        )
    )
    await session.flush()


async def settled(
    session,
    case,
    *,
    when: datetime = AFTER,
    label: str = "ENGAGES",
    confirmed: bool = True,
    wording: str = WORDING,
) -> None:
    """An auditor settling one description, at a moment of the test's choosing."""
    session.add(
        ReceiptReading(
            taxpayer_id=case.taxpayer_id,
            question=DEDUCTIBILITY_QUESTION_KEY,
            fingerprint=fingerprint(wording),
            wording=wording,
            label=label,
            reason="Read against the criteria and found to engage them.",
            confirmed=confirmed,
            confirmed_by="A. Officer" if confirmed else None,
            confirmed_at=when if confirmed else None,
        )
    )
    await session.flush()


@pytest.mark.asyncio
class TestWhatCountsAsOwedToARound:
    """The count is the reason the banner exists, so what it counts matters."""

    async def test_a_reading_agreed_since_the_round_is_owed_to_one(self, session):
        case, round_ = await a_case_with_a_round(session, "VAT-2026-09960")
        await settled(session, case)

        found = await pending_round.preview(session, case.id, round_)
        assert found.readings_since == 1
        assert found.waiting is True

    async def test_a_reading_agreed_before_it_ran_is_not(self, session):
        """The round already took that one up. Counting it would have the
        auditor run a round to take up work a round has taken up."""
        case, round_ = await a_case_with_a_round(session, "VAT-2026-09961")
        await settled(session, case, when=BEFORE)

        found = await pending_round.preview(session, case.id, round_)
        assert found.readings_since == 0
        assert found.waiting is False

    async def test_a_proposal_nobody_agreed_is_not(self, session):
        """The confirm gate is what makes a reading count anywhere else, and it
        counts here for the same reason: a proposal nobody has looked at is not
        work a round has failed to take up."""
        case, round_ = await a_case_with_a_round(session, "VAT-2026-09962")
        await settled(session, case, confirmed=False)

        found = await pending_round.preview(session, case.id, round_)
        assert found.readings_since == 0

    async def test_a_case_that_has_never_run_a_round_is_owed_nothing(self, session):
        """There is no round for the work to be missing from. The screen that
        says so is the one offering the first round, not this banner."""
        case, _ = await a_case_with_a_round(session, "VAT-2026-09963")
        await settled(session, case)

        found = await pending_round.preview(session, case.id, None)
        assert found.readings_since == 0
        assert found.previewed is False


@pytest.mark.asyncio
class TestWhatTheBannerMayClaim:
    async def test_a_settled_reading_shows_the_check_it_would_move(self, session):
        """The whole point. The round could classify nothing and said so; the
        auditor settled the line; a round run now reports it."""
        case, round_ = await a_case_with_a_round(session, "VAT-2026-09964")
        await recorded(session, round_, status=RuleStatus.NOT_RUN, records=0)
        await settled(session, case)

        found = await pending_round.preview(session, case.id, round_)
        assert found.previewed is True
        moved = {change.rule_code: change for change in found.changes}
        assert "PR-BLK-001" in moved, sorted(moved)
        assert moved["PR-BLK-001"].was_status is RuleStatus.NOT_RUN
        assert moved["PR-BLK-001"].status is not RuleStatus.NOT_RUN
        assert moved["PR-BLK-001"].records == 1

    async def test_it_carries_what_the_round_recorded_as_well(self, session):
        """Both sides, so the reader is not made to find the current figure
        elsewhere on the page and compare by eye. That is how a provisional
        number gets mistaken for a recorded one."""
        case, round_ = await a_case_with_a_round(session, "VAT-2026-09965")
        await recorded(session, round_, status=RuleStatus.NOT_RUN, records=0)
        await settled(session, case)

        change = next(
            c
            for c in (await pending_round.preview(session, case.id, round_)).changes
            if c.rule_code == "PR-BLK-001"
        )
        assert change.was_records == 0
        assert change.rule_name

    async def test_a_check_that_would_say_the_same_is_not_a_change(self, session):
        """A preview equal to the stored figure is noise on every row of a
        screen that has nothing to say."""
        case, round_ = await a_case_with_a_round(session, "VAT-2026-09966")
        # Recorded exactly as the live pass finds it - status, rows and tax.
        # All three, because a comparison that read two of them would call a
        # check unchanged while its figure moved.
        await recorded(session, round_, status=RuleStatus.WARNING, records=1, vat="9482.74")
        await settled(session, case)

        found = await pending_round.preview(session, case.id, round_)
        assert found.previewed is True
        assert "PR-BLK-001" not in {change.rule_code for change in found.changes}

    async def test_agreeing_a_reading_is_never_shown_as_un_running_a_check(self, session):
        """A rule the live pass cannot run has not established that a round
        would withdraw the finding - only that this context cannot speak to it.
        Drawn as a change it would read as "your decisions are about to delete
        a Critical", which is the one thing agreeing a reading cannot do."""
        case, round_ = await a_case_with_a_round(session, "VAT-2026-09967")
        # A check the register cannot support, recorded as though it had run.
        await recorded(session, round_, code="TB-BAL-001", status=RuleStatus.WARNING, records=4)
        await settled(session, case)

        found = await pending_round.preview(session, case.id, round_)
        assert "TB-BAL-001" not in {change.rule_code for change in found.changes}


@pytest.mark.asyncio
class TestAPreviewThatCouldNotLookSaysSo:
    """Rule 2, applied to the preview rather than to a check. "A round would
    change nothing" and "we did not look" are the same empty list and opposite
    facts, so they are not the same field."""

    async def test_nothing_agreed_means_nothing_was_previewed(self, session):
        case, round_ = await a_case_with_a_round(session, "VAT-2026-09968")
        await recorded(session, round_)

        found = await pending_round.preview(session, case.id, round_)
        assert found.previewed is False
        assert found.changes == ()

    async def test_a_round_that_recorded_no_check_is_not_previewed_against(self, session):
        """Every check would read as a change against a round that recorded
        none, which is a screen claiming the auditor's six decisions moved
        sixty checks."""
        case, round_ = await a_case_with_a_round(session, "VAT-2026-09969")
        await settled(session, case)

        found = await pending_round.preview(session, case.id, round_)
        assert found.readings_since == 1
        assert found.previewed is False
        assert found.changes == ()

    async def test_a_live_pass_that_raises_leaves_the_screen_standing(self, session, monkeypatch):
        """The stored round is the record and it is already on the page. A
        preview that fails is a preview nobody sees, not a screen that fails -
        and `previewed` stays false, so its silence is not read as "nothing
        would change"."""
        case, round_ = await a_case_with_a_round(session, "VAT-2026-09970")
        await recorded(session, round_)
        await settled(session, case)

        def explode(_ctx):  # pragma: no cover - the point is that it is caught
            raise RuntimeError("the live pass fell over")

        monkeypatch.setattr(pending_round, "_live", explode)
        found = await pending_round.preview(session, case.id, round_)
        assert found.readings_since == 1
        assert found.previewed is False
        assert found.changes == ()


@pytest.mark.asyncio
class TestTheScreenAnAuditorOpens:
    """Through the summary, because a preview that is right in Python and
    absent from the response is a preview nobody is shown."""

    async def test_the_summary_carries_it(self, client, case_id):
        got = await client.get(f"/api/cases/{case_id}/investigation/summary")
        assert got.status_code == 200, got.text
        body = got.json()["pending_round"]
        assert body["readings_since"] == 0
        assert body["previewed"] is False
        assert body["changes"] == []

    async def test_it_reaches_the_route_with_work_outstanding(self, client, session):
        """The zero case proves the field is served; this proves the live pass
        survives the round trip. They are different code paths - the cheap one
        returns before building a rule context at all."""
        case, round_ = await a_case_with_a_round(session, "VAT-2026-09973")
        await recorded(session, round_)
        await settled(session, case)
        await session.commit()

        got = await client.get(f"/api/cases/{case.id}/investigation/summary")
        assert got.status_code == 200, got.text
        body = got.json()["pending_round"]
        assert body["readings_since"] == 1
        assert body["previewed"] is True
        assert {row["rule_code"] for row in body["changes"]} >= {"PR-BLK-001"}
        moved = next(row for row in body["changes"] if row["rule_code"] == "PR-BLK-001")
        # snake_case on the wire; the frontend camelizes on the way in.
        assert moved["was_status"] == "NOT_RUN"
        assert moved["rule_name"]

    async def test_a_truncated_list_says_it_was_truncated(self):
        """Silence about a cut reads as the whole list, which on this banner is
        an auditor concluding four checks move when nine do."""
        from app.investigation import service

        many = pending_round.Pending(
            readings_since=9,
            previewed=True,
            changes=tuple(
                pending_round.Change(
                    rule_code=f"RULE-{n:03d}",
                    rule_name=f"Check {n}",
                    was_status=RuleStatus.PASSED,
                    status=RuleStatus.WARNING,
                    records=n,
                )
                for n in range(pending_round.SHOWN + 3)
            ),
        )
        out = service._pending_round_out(many)
        assert len(out.changes) == pending_round.SHOWN
        assert out.more == 3

    async def test_a_list_that_fits_claims_no_remainder(self):
        from app.investigation import service

        out = service._pending_round_out(pending_round.Pending(readings_since=1, previewed=True, changes=()))
        assert out.changes == []
        assert out.more == 0
        assert out.previewed is True


@pytest.mark.asyncio
class TestItCostsWhatItSaysItCosts:
    async def test_a_case_with_nothing_agreed_runs_no_rules(self, session, monkeypatch):
        """The live pass is paid for only where an auditor has done work no
        check has taken up. A banner that ran the whole rulebook on every load
        of a case nobody has touched would be a tax on opening the screen."""
        case, round_ = await a_case_with_a_round(session, "VAT-2026-09971")
        await recorded(session, round_)

        def refuse(_ctx):  # pragma: no cover - must not run
            raise AssertionError("the preview ran the rulebook with nothing to preview")

        monkeypatch.setattr(pending_round, "_live", refuse)
        assert (await pending_round.preview(session, case.id, round_)).previewed is False

    async def test_it_calls_no_model(self, session, monkeypatch):
        """It is drawn on every load of the workspace. A banner that cost a
        model call would be a banner nobody could afford to show - and rule 3:
        the arithmetic of what a round would find is Python's."""
        import app.llm.service as llm_service

        async def refuse(*args, **kwargs):  # pragma: no cover - must not run
            raise AssertionError("the pending-round preview reached a model")

        monkeypatch.setattr(llm_service.LLMService, "complete", refuse)
        case, round_ = await a_case_with_a_round(session, "VAT-2026-09972")
        await recorded(session, round_)
        await settled(session, case)

        assert (await pending_round.preview(session, case.id, round_)).readings_since == 1
