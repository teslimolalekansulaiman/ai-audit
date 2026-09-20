"""A deposit with no reading against it says which of four things happened.

Rule 22 waits on somebody having said what each bank credit is, and a model
reads them once per distinct wording. When nothing came back, the screen said
the wording was "not read" - and that one phrase covered four states:

    nothing has asked yet          resolved by opening the screen
    there is no statement to read  resolved by attaching one
    every wording already has one  nothing to do, and not a problem
    no model is connected          nothing will ever read them

Only the first two are the auditor's to fix, and the last is not about this
case at all. They were indistinguishable because the pass that reads them
caught its own failure and returned in silence, which is the false pass of
CLAUDE.md rule 2 moved one layer up: a screen that could not look, reporting
the same thing as one that looked and found nothing.
"""

from __future__ import annotations

import uuid
from datetime import date

import pytest
from sqlalchemy import select

from app.ai.investigator import StandInError
from app.investigation import receipts_service
from app.investigation.enums import EventType
from app.investigation.models import InvestigationEvent
from app.models import AuditCase, Taxpayer


class Raises:
    """A model service that is not there, which is what an unset key looks like."""

    async def complete(self, *args, **kwargs):
        raise StandInError("no adapter configured", stand_in=True)

    def __getattr__(self, name):
        async def _stand_in(*args, **kwargs):
            raise StandInError("no adapter configured", stand_in=True)

        return _stand_in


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
        case_number="VAT-2025-00999",
        taxpayer_id=taxpayer.id,
        creation_reason="Validation",
        tax_period_from=date(2025, 1, 1),
        tax_period_to=date(2025, 3, 31),
        audit_manager="Manager",
        audit_supervisor="Supervisor",
        audit_officer="Officer",
    )
    session.add(record)
    await session.flush()
    return record


async def _events(session, case_id: uuid.UUID) -> list[InvestigationEvent]:
    rows = await session.execute(
        select(InvestigationEvent).where(
            InvestigationEvent.case_id == case_id,
            InvestigationEvent.event_type == EventType.DEPOSITS_READ,
        )
    )
    return list(rows.scalars().all())


class TestEveryOutcomeIsNamed:
    async def test_a_case_with_no_statement_says_so_rather_than_failing(self, session, case):
        outcome = await receipts_service.run(session, Raises(), case.id)
        assert outcome["outcome"] == receipts_service.Outcome.NO_STATEMENT
        assert "No bank statement" in outcome["reason"]

    async def test_a_missing_model_is_an_outcome_and_not_an_exception(self, session, case, monkeypatch):
        """The reason this is caught rather than allowed to propagate: the round
        already swallowed it, so raising here only ever reached a silent except."""

        async def _no_model(*args, **kwargs):
            raise StandInError("no adapter configured", stand_in=True)

        monkeypatch.setattr(receipts_service, "apply_criteria", _no_model)
        monkeypatch.setattr(receipts_service, "_deposit_lines", _one_deposit_line, raising=True)
        outcome = await receipts_service.run(session, Raises(), case.id)
        assert outcome["outcome"] == receipts_service.Outcome.NO_MODEL
        assert outcome["read"] == 0
        assert "No model is connected" in outcome["reason"]


class TestTheOutcomeReachesTheTimeline:
    async def test_reading_nothing_is_recorded_exactly_like_reading_something(self, session, case):
        """The half that makes the rest usable. An outcome that read nothing and
        one that read twelve are both written, because the screen's question is
        'why is this blank' and an absent event answers it with another blank."""
        await receipts_service.run(session, Raises(), case.id)
        written = await _events(session, case.id)
        assert len(written) == 1
        assert written[0].detail["outcome"] == receipts_service.Outcome.NO_STATEMENT
        assert written[0].title == "The deposits were not read"

    async def test_the_view_carries_the_last_attempt(self, session, case):
        await receipts_service.run(session, Raises(), case.id)
        view = await receipts_service.view(session, case.id)
        assert view["last_read"] is not None
        assert view["last_read"]["outcome"] == receipts_service.Outcome.NO_STATEMENT

    async def test_a_case_nothing_has_asked_about_carries_no_attempt(self, session, case):
        """None is its own answer, and the only one that resolves by looking."""
        view = await receipts_service.view(session, case.id)
        assert view["last_read"] is None


class Line:
    """One credit, in the shape the wording reader takes."""

    def __init__(self, description: str) -> None:
        self.description = description
        self.deposit_amount = 1000


async def _one_deposit_line(session, case_id):
    return [Line("تحويل من ABC 800008")]
