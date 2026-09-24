"""Six questions worked at once, and one of them holding the lock the whole time.

The coordinator works up to six questions in parallel. Each is a chain of model
calls - investigator, evidence reviewer, challenger - and beside them the VAT
lawyer, which searches the corpus and then reads what came back.

They share the round's session, and an ``AsyncSession`` serves one operation at
a time, so the awaits that reach the database take a lock. ``_work_one``'s own
docstring states the rule that makes this cheap rather than pointless:

    The model calls are deliberately outside it: they are the cost, and they
    have no business holding a database lock for a minute and a half.

The lawyer broke it. The lock wrapped the whole of its work - the corpus search
*and* the model call that reads the result - so six lawyers queued behind one
another through six model calls. Six chains written to run at once spent most
of their time waiting on a lock held by something that had stopped touching the
database.

So the search holds the lock and the reading does not, and one property says
whether that is still true: **the lawyers overlap.** Their model calls are
independent of one another; in series they cost six pauses and at once they
cost one.

It is measured rather than read off the code, because what this replaces was a
comment describing the right shape beside a call that did not have it.

What is deliberately *not* asserted here: that the probes do not queue behind a
lawyer. They take the same lock, so it reads like a second effect - but each
chain acquires it for its own measurement before its own lawyer task is
scheduled, so the probes get in first either way. Measured at 0.31s with the
defect present and 0.31s without it. A test for it would pass in both worlds,
which makes it a guard that cannot fail, and one of those is worse than none.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from datetime import date

import pytest

from app.ai.context import CaseContext, CaseFacts
from app.investigation import coordinator
from app.investigation.enums import (
    HypothesisState,
    RoundStatus,
    RoundTrigger,
    SignalOrigin,
)
from app.investigation.models import Hypothesis, InvestigationRound
from app.models import AuditCase, Taxpayer

pytestmark = pytest.mark.asyncio

#: Questions put in flight. The coordinator's own cap, so this is the shape a
#: real round takes rather than a number chosen to make the arithmetic clear.
QUESTIONS = coordinator.MAX_WORKED

#: What one stubbed model call waits. Six in series is 1.8s and six at once is
#: 0.3s, which is a gap no amount of scheduling noise closes.
PAUSE = 0.3


@dataclass
class Watch:
    """When each stubbed call ran, so overlap can be measured rather than assumed."""

    #: Lawyers in flight at the high-water mark. Six means they overlapped;
    #: one means they queued.
    most_lawyers: int = 0
    lawyers_running: int = 0
    #: Every lawyer model call's span, so the phase's own duration is known
    #: without timing the rest of the round around it.
    first_lawyer: float = 0.0
    last_lawyer: float = 0.0
    searches: list[str] = field(default_factory=list)

    @property
    def lawyer_span(self) -> float:
        return self.last_lawyer - self.first_lawyer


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
        creation_reason="Lock discipline",
        tax_period_from=date(2025, 1, 1),
        tax_period_to=date(2025, 3, 31),
        audit_manager="B. Manager",
        audit_supervisor="C. Supervisor",
        audit_officer="A. Officer",
    )
    session.add(record)
    await session.flush()
    round_ = InvestigationRound(
        case_id=record.id,
        round_number=1,
        trigger=RoundTrigger.INITIAL,
        status=RoundStatus.COMPLETED,
    )
    session.add(round_)
    await session.flush()
    for index in range(QUESTIONS):
        session.add(
            Hypothesis(
                case_id=record.id,
                round_id=round_.id,
                opened_round=1,
                origin=SignalOrigin.DETERMINISTIC_EXCEPTION,
                signal_key=f"rule:SR-{index:03d}",
                signal_statement=f"Question {index} was raised by a rule firing.",
                state=HypothesisState.PROPOSED,
            )
        )
    await session.flush()
    return record, round_


def _context(case: AuditCase) -> CaseContext:
    return CaseContext(
        case=CaseFacts(
            case_id=case.id,
            case_number=case.case_number,
            taxpayer_name="Example Trading Co",
            tax_identification_number="3001234567",
            period_from=case.tax_period_from,
            period_to=case.tax_period_to,
            status="IN_PROGRESS",
            creation_reason="Lock discipline",
        )
    )


def _install(monkeypatch, watch: Watch) -> None:
    """Every specialist stubbed to a fixed pause, and the corpus to a fixed hit.

    Only the calls are replaced. What is under test - the lock, what it covers,
    and the order the chain takes it in - is the real thing.
    """

    async def explain(llm, record, context):
        await asyncio.sleep(PAUSE)
        return [
            coordinator.Explanation(
                statement=f"An explanation for {record.signal_key}.",
                prediction="The population is not empty.",
                expect="CONFIRMS",
                probe=None,
            )
        ]

    async def measure(tools, explanation):
        # A probe is Python over the database: no pause of its own.
        return None

    async def read(llm, record, gathering, case_ref):
        await asyncio.sleep(PAUSE)
        from app.ai.evidence import Review

        return Review.unread("Nothing to read in this test.")

    async def challenge(llm, record, chosen, call, reading, context):
        await asyncio.sleep(PAUSE)
        return {}

    async def searched(tools, record):
        # The database half. Instant, and it is the only half the lock covers.
        watch.searches.append(record.signal_key)
        return [{"citation_id": "IR-33", "text": "An article."}]

    async def read_the_law(llm, record, context, retrieved):
        watch.lawyers_running += 1
        watch.most_lawyers = max(watch.most_lawyers, watch.lawyers_running)
        watch.first_lawyer = watch.first_lawyer or time.monotonic()
        await asyncio.sleep(PAUSE)
        watch.lawyers_running -= 1
        watch.last_lawyer = time.monotonic()
        return {"answered": True, "citations": ["IR-33"]}

    monkeypatch.setattr(coordinator, "_explain", explain)
    monkeypatch.setattr(coordinator, "_measure", measure)
    monkeypatch.setattr(coordinator, "_read", read)
    monkeypatch.setattr(coordinator, "_challenge", challenge)
    monkeypatch.setattr(coordinator, "_searched", searched)
    monkeypatch.setattr(coordinator, "_read_the_law", read_the_law)
    monkeypatch.setattr(coordinator, "_store", lambda *a, **k: None)
    monkeypatch.setattr(coordinator, "_persist_readings", lambda *a, **k: None)


async def _run(session, case, round_, monkeypatch) -> Watch:
    watch = Watch()
    _install(monkeypatch, watch)
    outcome = await coordinator.run(
        session,
        case_id=case.id,
        round_=round_,
        context=_context(case),
        signals=[],
        llm=_llm(),
        actor="System",
    )
    assert not outcome.run.error, outcome.run.error
    return watch


def _llm():
    """A stand-in the coordinator only reads names off. Every call is stubbed."""
    from types import SimpleNamespace

    return SimpleNamespace(
        model_for=lambda role: SimpleNamespace(model="stub"),
        adapter_name="stub",
    )


class TestTheLawyersDoNotQueue:
    async def test_all_of_them_are_in_flight_together(self, session, case, monkeypatch):
        record, round_ = case

        watch = await _run(session, record, round_, monkeypatch)

        assert watch.most_lawyers == QUESTIONS, (
            f"only {watch.most_lawyers} of {QUESTIONS} lawyers ever overlapped"
        )

    async def test_they_cost_one_call_rather_than_six(self, session, case, monkeypatch):
        """The high-water mark alone would pass on six that merely touched.

        In series this is QUESTIONS x PAUSE. The bound sits well below that and
        comfortably above one pause, so it fails on the defect and does not
        fail on a slow machine.
        """
        record, round_ = case

        watch = await _run(session, record, round_, monkeypatch)

        assert watch.lawyer_span < 2 * PAUSE, (
            f"the lawyers spanned {watch.lawyer_span:.2f}s, near the {QUESTIONS * PAUSE:.2f}s "
            "that means they queued"
        )


class TestTheAnswerIsUnchanged:
    async def test_every_question_still_reaches_the_lawyer(self, session, case, monkeypatch):
        """Splitting the call must not drop it.

        The search and the reading are one act to an auditor - the corpus was
        put to this question and this is what it said - and a faster phase that
        asked about five of six would be a worse one.
        """
        record, round_ = case

        watch = await _run(session, record, round_, monkeypatch)

        assert len(watch.searches) == QUESTIONS
        assert len(set(watch.searches)) == QUESTIONS, "the same question was searched twice"


class TestTheSplitItself:
    """What each half does with what the other could not supply.

    Both halves are reachable on their own now, so both are put to the cases
    that used to be one function's early returns.
    """

    async def test_no_extracts_means_no_assessment(self):
        """None is "the corpus cannot answer this", and nothing is invented from it."""
        assert await coordinator._read_the_law(_llm(), None, None, None) is None

    async def test_an_empty_search_is_an_answer_rather_than_a_silence(self):
        """Searched and found nothing is a different fact from never searched.

        Rule 2 in the shape this module takes it: a pass that looked and found
        nothing says so, because on screen it is indistinguishable from one
        that never ran.
        """
        answered = await coordinator._read_the_law(_llm(), None, None, [])

        assert answered == {
            "answered": False,
            "reason": "Nothing in the connected corpus reached this question.",
        }
