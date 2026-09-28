"""The demo database carries a case at each rung of the response standard.

The three rungs are 20, 40 and 60 days apart, so a platform seeded only with
fresh cases can demonstrate the first one and nothing else: seeing the decision
screen means waiting two months, and in practice means never seeing it. Three
demo cases exist for exactly that, and these tests hold them to the states they
are named for.

Nothing here asserts a stored state, because there is none. The seed writes
dates; the clock derives the rung on every read. So a test that passes today
passes next month too - which is the property that makes these cases usable as
a demo at all, and the one that would break first if anything started storing
the answer.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session as SyncSession

from app.config import get_settings
from app.investigation import clocks
from app.investigation.enums import CorrespondenceStatus, RequestStatus
from app.investigation.models import Correspondence, TaxpayerRequest
from app.investigation.sla import ResponseState
from app.models import AuditCase, Taxpayer
from app.seed import seed
from app.seed_data import SEED_CASES

#: What each named case is seeded to demonstrate.
RUNGS: dict[str, ResponseState] = {
    "First reminder test case": ResponseState.RUNG_DUE,
    "Second reminder test case": ResponseState.RUNG_DUE,
    "Decision due test case": ResponseState.DECISION_DUE,
}


def _seed_once(**kwargs) -> list[str]:
    """Runs the seed exactly as ``python -m app.seed`` does."""
    engine = create_engine(get_settings().sync_database_url)
    try:
        with SyncSession(engine) as handle:
            return seed(handle, **kwargs)
    finally:
        engine.dispose()


@pytest.fixture
def seeded(clean_tables) -> list[str]:
    return _seed_once()


class TestTheThreeNamedCases:
    def test_the_specs_exist_and_carry_a_response(self):
        """Before any database is involved: the data says what it must say."""
        by_name = {spec["name"]: spec for spec in SEED_CASES}
        for name in RUNGS:
            assert name in by_name, f"{name} is missing from the demo dataset"
            assert by_name[name].get("response"), f"{name} seeds no request, so it has no clock"

    async def test_each_one_lands_on_the_rung_it_is_named_for(self, seeded, session):
        cases = (await session.execute(select(AuditCase, Taxpayer).join(Taxpayer))).all()
        by_name = {taxpayer.name: case for case, taxpayer in cases}

        headline = await clocks.headline(session, [case.id for case, _ in cases])

        for name, expected in RUNGS.items():
            case = by_name[name]
            found = headline.get(case.id)
            assert found is not None, f"{name} has no clock at all"
            assert found.state is expected, f"{name} is at {found.state}, not {expected}"

    async def test_every_rung_is_actionable_and_says_which_day_it_is_on(self, seeded, session):
        """A demo case that shows a state without the days behind it teaches nothing."""
        cases = (await session.execute(select(AuditCase, Taxpayer).join(Taxpayer))).all()
        by_name = {taxpayer.name: case for case, taxpayer in cases}
        headline = await clocks.headline(session, [case.id for case, _ in cases])

        for name in RUNGS:
            found = headline[by_name[name].id]
            assert found.actionable, f"{name} is seeded at a rung that asks for nothing"
            assert found.days is not None and found.days > 0
            assert found.sent_on is not None

    async def test_the_decision_case_carries_every_rung(self, seeded, session):
        """The fairness rule, from the other side.

        The decision rung is unreachable until both reminders have gone out, so
        a decision case seeded without them would sit at the first reminder and
        demonstrate the wrong thing entirely - and would do it quietly, because
        the badge would still say something plausible.
        """
        case_id = await self._case_id(session, "Decision due test case")
        request = (
            await session.execute(select(TaxpayerRequest).where(TaxpayerRequest.case_id == case_id))
        ).scalar_one()

        numbers = (
            (
                await session.execute(
                    select(Correspondence.reminder_number)
                    .where(
                        Correspondence.request_id == request.id,
                        Correspondence.status == CorrespondenceStatus.SENT,
                    )
                    .order_by(Correspondence.reminder_number)
                )
            )
            .scalars()
            .all()
        )
        # Every rung, not two. The decision is unreachable until the ladder has
        # been climbed to the end, so a seed that stopped short would quietly go
        # back to demonstrating an overdue escalation the moment the department
        # added a rung - which is the fairness rule, not the decision.
        assert list(numbers) == [1, 2, 3, 4, 5]

    async def test_the_first_reminder_case_has_been_chased_by_nothing(self, seeded, session):
        case_id = await self._case_id(session, "First reminder test case")
        request = (
            await session.execute(select(TaxpayerRequest).where(TaxpayerRequest.case_id == case_id))
        ).scalar_one()
        found = (
            (await session.execute(select(Correspondence).where(Correspondence.request_id == request.id)))
            .scalars()
            .all()
        )
        assert found == []

    async def test_a_part_answered_request_still_shows_its_rung(self, seeded, session):
        """Two of the six items came back, and the clock has not stopped."""
        case_id = await self._case_id(session, "Second reminder test case")
        found = (await clocks.for_case(session, case_id))[0]

        assert found.state is ResponseState.RUNG_DUE
        assert found.rung == 2
        assert 0 < found.outstanding < found.total

    async def test_every_seeded_request_was_actually_sent(self, seeded, session):
        """A request with no sent date has no clock, whatever the offsets say."""
        requests = (await session.execute(select(TaxpayerRequest))).scalars().all()
        assert requests, "the demo seeds no requests at all"
        for request in requests:
            assert request.status is RequestStatus.SENT
            assert request.sent_at is not None
            assert request.sent_at < datetime.now(UTC)

    @staticmethod
    async def _case_id(session, name: str) -> uuid.UUID:
        return (
            await session.execute(select(AuditCase.id).join(Taxpayer).where(Taxpayer.name == name))
        ).scalar_one()


class TestTheSeededLettersInventNothing:
    """Rule 3, where it is easiest to break by accident.

    The composer quotes provisions it retrieved from the corpus at the moment
    it drafted. A seeded letter retrieved nothing, so it may state the position
    and must cite no article - a number pasted in here would be a citation with
    nothing behind it, sitting in the case file of a demo an auditor is being
    shown.
    """

    async def test_no_reminder_cites_an_article(self, seeded, session):
        letters = (await session.execute(select(Correspondence))).scalars().all()
        assert letters, "the demo seeds no reminders at all"
        for letter in letters:
            text = f"{letter.subject}\n{letter.body}".lower()
            assert "article" not in text, f"{letter.subject} cites an article"
            assert "المادة" not in text

    async def test_the_second_reminder_leaves_the_decision_to_the_auditor(self, seeded, session):
        """It may say what could follow. It may not say what will."""
        second = (
            (await session.execute(select(Correspondence).where(Correspondence.reminder_number == 2)))
            .scalars()
            .first()
        )
        assert second is not None
        assert "auditor to decide" in second.body


class TestSeedingTwice:
    def test_a_second_run_adds_nothing(self, clean_tables):
        assert len(_seed_once()) == len(SEED_CASES)
        assert _seed_once() == []

    def test_a_missing_case_is_added_without_touching_the_others(self, clean_tables):
        """The reason the seed became additive.

        A new demo case reaching a database somebody is already working in used
        to require wiping it. The uploads, investigations and letters on the
        cases already there are worth more than the new row, so nobody wiped -
        and nobody saw the new case either.
        """
        _seed_once()

        engine = create_engine(get_settings().sync_database_url)
        try:
            with SyncSession(engine) as handle:
                case = handle.execute(
                    select(AuditCase).join(Taxpayer).where(Taxpayer.name == "Decision due test case")
                ).scalar_one()
                taxpayer_id = case.taxpayer_id
                marker = case.creation_reason
                handle.delete(case)
                handle.delete(handle.get(Taxpayer, taxpayer_id))
                handle.commit()

            assert _seed_once() == ["Decision due test case"]

            with SyncSession(engine) as handle:
                reseeded = handle.scalar(
                    select(AuditCase).join(Taxpayer).where(Taxpayer.name == "Decision due test case")
                )
                assert reseeded.creation_reason == marker
                names = handle.scalars(select(Taxpayer.name)).all()
                assert len(names) == len(set(names)) == len(SEED_CASES)
        finally:
            engine.dispose()

    def test_two_demo_cases_never_share_a_case_number(self, clean_tables):
        _seed_once()
        engine = create_engine(get_settings().sync_database_url)
        try:
            with SyncSession(engine) as handle:
                numbers = handle.scalars(select(AuditCase.case_number)).all()
        finally:
            engine.dispose()
        assert len(numbers) == len(set(numbers)) == len(SEED_CASES)

    def test_a_case_number_already_taken_is_stepped_over(self, clean_tables):
        """A hand-made case holding the number a demo spec wants.

        The seed used to build the number from the spec's position and insert
        it, which on a database with any case of its own is an insert that
        fails on the unique constraint and takes every later case down with it.
        """
        engine = create_engine(get_settings().sync_database_url)
        try:
            with SyncSession(engine) as handle:
                taxpayer = Taxpayer(
                    name="A taxpayer somebody entered by hand",
                    tin="3099887766",
                    vat_number="309988776600103",
                    contact_phone="+966500000000",
                    contact_address="Somewhere, Riyadh",
                    email="hand@entered.example",
                )
                handle.add(taxpayer)
                handle.flush()
                year = (datetime.now(UTC) - timedelta(days=SEED_CASES[0]["created_days_ago"])).year
                handle.add(
                    AuditCase(
                        case_number=f"VAT-{year}-00001",
                        taxpayer_id=taxpayer.id,
                        tax_period_from=datetime(2024, 1, 1).date(),
                        tax_period_to=datetime(2024, 12, 31).date(),
                        creation_reason="Entered by hand, before the seed ever ran.",
                        audit_manager="Maha Al-Shehri",
                        audit_supervisor="Yousef Al-Anazi",
                        audit_officer="Omar Al-Sudairi",
                    )
                )
                handle.commit()

            assert len(_seed_once()) == len(SEED_CASES)

            with SyncSession(engine) as handle:
                numbers = handle.scalars(select(AuditCase.case_number)).all()
        finally:
            engine.dispose()
        assert len(numbers) == len(set(numbers)) == len(SEED_CASES) + 1


class TestSeedingOnlyWhatWasAskedFor:
    """``--only``, which is how these three reach a database somebody uses.

    A caseload being worked on is not a demo. Somebody who wants to see the
    three rungs on it wants three rows, not thirteen, and a seed that can only
    load the whole dataset means the three either arrive buried in ten
    unrelated companies or do not arrive at all.
    """

    def test_a_filter_takes_the_three_and_leaves_the_rest(self, clean_tables):
        created = _seed_once(only=["test case"])
        assert sorted(created) == sorted(RUNGS)

    def test_the_match_ignores_case(self, clean_tables):
        assert sorted(_seed_once(only=["DECISION DUE"])) == ["Decision due test case"]

    def test_a_filter_matching_nothing_seeds_nothing(self, clean_tables):
        assert _seed_once(only=["no demo case is called this"]) == []

    async def test_the_three_still_land_on_their_rungs_when_seeded_alone(self, clean_tables, session):
        """The states come from each case's own dates, not from the dataset around them."""
        _seed_once(only=["test case"])

        cases = (await session.execute(select(AuditCase, Taxpayer).join(Taxpayer))).all()
        assert len(cases) == 3
        headline = await clocks.headline(session, [case.id for case, _ in cases])
        found = {taxpayer.name: headline[case.id].state for case, taxpayer in cases}
        assert found == RUNGS
