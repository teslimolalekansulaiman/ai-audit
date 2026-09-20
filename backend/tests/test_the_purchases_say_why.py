"""A purchase description with no reading against it says which of four things happened.

The same guarantee the deposits got, on the register where the false pass
actually cost something. The check that looks for expenditure whose
deductibility has to be established now reports how much of a register nothing
could classify - which is honest, and which an auditor can only act on if they
can tell why it is unclassified.

    nothing has asked yet           resolved by opening the screen
    there is no purchase register   resolved by attaching one
    every description has one       nothing to do, and not a problem
    no model is connected           nothing will read them, and the check stays
                                    on a word list that reports its own reach

Only the first two are the auditor's to fix, and the last is not about this
case at all.
"""

from __future__ import annotations

import uuid
from datetime import date

import pytest
from sqlalchemy import select

from app.ai.investigator import StandInError
from app.investigation import deductibility_service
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
        case_number="VAT-2025-00998",
        taxpayer_id=taxpayer.id,
        creation_reason="Validation",
        tax_period_from=date(2025, 4, 1),
        tax_period_to=date(2025, 6, 30),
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
            InvestigationEvent.event_type == EventType.PURCHASES_READ,
        )
    )
    return list(rows.scalars().all())


class Row:
    """One purchase line, in the shape the wording reader takes."""

    def __init__(self, description: str) -> None:
        self.description = description
        self.amount_excl_vat = None
        self.vat_charged = None


async def _one_purchase_row(session, case_id):
    return [Row("عربة الايسكريم و بانكيك في احتفال العيد")]


class TestEveryOutcomeIsNamed:
    async def test_a_case_with_no_register_says_so_rather_than_failing(self, session, case):
        outcome = await deductibility_service.run(session, Raises(), case.id)
        assert outcome["outcome"] == deductibility_service.Outcome.NO_REGISTER
        assert "No purchase register" in outcome["reason"]

    async def test_a_missing_model_is_an_outcome_and_not_an_exception(self, session, case, monkeypatch):
        async def _no_model(*args, **kwargs):
            raise StandInError("no adapter configured", stand_in=True)

        monkeypatch.setattr(deductibility_service, "apply_criteria", _no_model)
        monkeypatch.setattr(deductibility_service, "_purchase_rows", _one_purchase_row, raising=True)
        outcome = await deductibility_service.run(session, Raises(), case.id)
        assert outcome["outcome"] == deductibility_service.Outcome.NO_MODEL
        assert outcome["read"] == 0
        assert "No model is connected" in outcome["reason"]

    async def test_the_missing_model_says_what_the_check_falls_back_to(self, session, case, monkeypatch):
        """Not a dead end. The check still runs and still reports its reach -
        the auditor needs to know that the reach is a word list, not a reading."""

        async def _no_model(*args, **kwargs):
            raise StandInError("no adapter configured", stand_in=True)

        monkeypatch.setattr(deductibility_service, "apply_criteria", _no_model)
        monkeypatch.setattr(deductibility_service, "_purchase_rows", _one_purchase_row, raising=True)
        outcome = await deductibility_service.run(session, Raises(), case.id)
        assert "could not classify" in outcome["reason"]


class TestTheOutcomeReachesTheTimeline:
    async def test_reading_nothing_is_recorded_exactly_like_reading_something(self, session, case):
        await deductibility_service.run(session, Raises(), case.id)
        written = await _events(session, case.id)
        assert len(written) == 1
        assert written[0].detail["outcome"] == deductibility_service.Outcome.NO_REGISTER
        assert written[0].title == "The purchases were not read"

    async def test_the_view_carries_the_last_attempt(self, session, case):
        await deductibility_service.run(session, Raises(), case.id)
        view = await deductibility_service.view(session, case.id)
        assert view["last_read"] is not None
        assert view["last_read"]["outcome"] == deductibility_service.Outcome.NO_REGISTER

    async def test_a_case_nothing_has_asked_about_carries_no_attempt(self, session, case):
        view = await deductibility_service.view(session, case.id)
        assert view["last_read"] is None


class TestItIsAQuestionOfItsOwn:
    async def test_the_deposits_and_the_purchases_are_not_one_silence(self, session, case):
        """Two questions, two records. A case whose deposits were read and whose
        purchases were not is a real state, and one event type for both would
        have reported the second as the first."""
        from app.investigation import receipts_service

        await deductibility_service.run(session, Raises(), case.id)
        await receipts_service.run(session, Raises(), case.id)
        purchases = await _events(session, case.id)
        deposits = await session.execute(
            select(InvestigationEvent).where(
                InvestigationEvent.case_id == case.id,
                InvestigationEvent.event_type == EventType.DEPOSITS_READ,
            )
        )
        assert len(purchases) == 1
        assert len(list(deposits.scalars().all())) == 1
