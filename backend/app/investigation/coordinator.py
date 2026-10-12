"""The thing that runs the investigation. It is Python, and it does not reason.

Four specialists work on a case and **none of them talks to any other**. Each is
one prompt bound to one of the model roles the adapter layer already resolves,
asked one question, answering once into a fixed shape. This module asks each of
them separately, collects the answers, and does everything that follows.

    Investigator       what would explain this, and what would test it
    Engine             runs the test. Python. The model never supplies a figure
    Evidence Reviewer  what the records' own descriptions say about it
    Challenger         why the explanation is wrong, given only the evidence
    VAT Lawyer         what the retrieved regulation requires, if any was found

The arrangement is the design, so it is worth saying what it buys.

**A conversation between agents converges on agreement.** Two models passing
messages produce consensus quickly and it means nothing - the second is
continuing the first's text, not opposing it. Giving the challenger only the
hypothesis and the measurements, never the reasoning that produced them, is
what makes its objection real. It cannot agree with an argument it has not
been shown.

**Somebody has to be accountable for the state, and it cannot be a model.** The
specialists produce structured assessments; :mod:`app.investigation.hypothesis`
decides whether the state may change and refuses when the claim is not earned.
So the flow is always: specialist proposes → Python validates the preconditions
actually hold → allowed transition, or a recorded refusal.

**The verdict is arithmetic, not judgement.** The investigator states which way
its probe should come out *before* the probe runs, and the outcome is then a
comparison of two enum values. A model that saw the result first would explain
whatever it saw; one that committed in advance can be wrong, and being wrong is
the only thing that makes being right worth anything.

What happens with no model configured: :func:`open_from_signals` still runs.
Every question arithmetic can raise is opened, recorded and shown, and stays at
PROPOSED with the reason saying so. The investigation degrades to fewer
questions answered, never to answers without evidence.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..ai import prompts
from ..ai.agents import EvidenceReviewerAgent
from ..ai.context import CaseContext
from ..ai.evidence import Review, review
from ..ai.investigator import VOCABULARY as _VOCABULARY
from ..ai.investigator import vocabulary_prompt
from ..ai.parsing import clip, parse_object
from ..ai.regulation import RegulationSource, is_configured, null_source
from ..ai.tools import Capability as ToolCapability
from ..ai.tools import ToolCall, ToolContext, invoke
from ..domain.documents import DocumentKind
from ..llm import CallContext, Capability, LLMService, ModelRole, requires
from ..llm.reading import why_not_an_object
from . import narrative
from .enums import (
    MEASURED_ORIGINS,
    TESTED_STATES,
    AgentRunStatus,
    HypothesisState,
    Priority,
    SignalOrigin,
    SpecialistRole,
)
from .hypothesis import Measurement, Move, Verdict, advance, grade, prioritise
from .models import (
    AgentRun,
    EvidenceObservation,
    Hypothesis,
    HypothesisAssessment,
    InvestigationRound,
)
from .signals import Signal, same_figure
from .stages import in_round

#: Hypotheses worked in one pass. Bounded so a case with forty signals cannot
#: silently become two hundred model calls.
MAX_WORKED = 6

#: Explanations carried forward from one signal. A model asked for more returns
#: a list rather than an argument, and every one costs a challenge call.
MAX_EXPLANATIONS = 2

#: What the model may express a probe in. The investigator's own definition,
#: read rather than copied: a second rendering of the same enums drifted from
#: the first the moment one of them gained the grammar.
VOCABULARY = _VOCABULARY

#: The two directions a probe can be committed to in advance.
_DIRECTIONS = ("FLAGGED", "WITHIN")


class NoModel(RuntimeError):
    """No model answered - the offline stand-in did, or the shape was wrong.

    Raised rather than parsed around: a placeholder flowing through the pipeline
    would produce hypotheses that look reasoned and are not, and the whole point
    is that a reader can tell the difference.
    """


@dataclass(slots=True)
class Explanation:
    """One candidate explanation as the investigator proposed it."""

    statement: str
    prediction: str
    #: Which probe outcome the investigator committed to before running it.
    expect: str
    probe: dict[str, Any] | None
    would_need: tuple[str, ...] = ()


@dataclass(slots=True)
class Outcome:
    """What one pass produced, for the caller to report."""

    run: AgentRun
    opened: list[Hypothesis] = field(default_factory=list)
    worked: list[Hypothesis] = field(default_factory=list)
    #: Why nothing was worked, when nothing was.
    note: str = ""


# ------------------------------------------------------ opening the questions
async def open_from_signals(
    session: AsyncSession,
    *,
    case_id: uuid.UUID,
    round_: InvestigationRound | None,
    signals: Iterable[Signal],
    actor: str = "System",
) -> list[Hypothesis]:
    """Finds or opens one hypothesis per signal. No model is involved.

    Find-or-open rather than open: the signal key is stable across rounds by
    construction, so a rule that fires again in round 2 lands on the hypothesis
    round 1 opened and keeps everything that was established about it. A second
    row would present one question as two and lose the history of the first.

    A signal that reaches a hypothesis an auditor has already settled does not
    reopen it. Re-raising something a person has ruled on is how an assistant
    becomes noise, and the auditor can reopen it themselves if they want to.

    And a measured signal that states the figure an investigator's question
    put at stake is that question, measured - found by the figure where the
    key cannot find it. See :func:`_measured_now`.
    """
    existing: dict[str, Hypothesis] = {}
    for record in (
        (await session.execute(select(Hypothesis).where(Hypothesis.case_id == case_id))).scalars().all()
    ):
        existing[record.signal_key] = record
        # And under the key it was first raised with, where something measured
        # it since: the investigator raising its question again by the old key
        # is still asking this question, not a new one.
        earlier = (record.signal_detail or {}).get("first_raised_key")
        if earlier:
            existing.setdefault(earlier, record)

    opened: list[Hypothesis] = []
    for signal in signals:
        found = existing.get(signal.key)
        if found is None and signal.measured:
            restated = _restated_by(signal, existing.values())
            if restated is not None:
                _measured_now(restated, signal)
                existing[signal.key] = restated
                continue
        if (
            found is not None
            and signal.origin is SignalOrigin.CASE_INVESTIGATION
            and found.origin in MEASURED_ORIGINS
        ):
            # The investigator raising again a question something now measures.
            # Its reasoning is the newer reading and joins the question; the
            # measured statement and figure stand, because a reasoned sentence
            # replacing a measured one would be the footing moving backwards.
            if "investigated" in signal.detail:
                found.signal_detail = {
                    **(found.signal_detail or {}),
                    "investigated": signal.detail["investigated"],
                }
            continue
        if found is not None:
            # The statement is refreshed because the underlying figure moved;
            # the state is not, because that is the auditor's or the gate's.
            found.signal_statement = signal.statement
            found.signal_refs = list(signal.refs)
            found.signal_detail = {**_carried(found.signal_detail), **signal.detail}
            found.amount_at_stake = signal.amount
            continue

        record = Hypothesis(
            case_id=case_id,
            round_id=round_.id if round_ is not None else None,
            opened_round=round_.round_number if round_ is not None else 0,
            origin=signal.origin,
            signal_key=signal.key,
            signal_statement=signal.statement,
            signal_refs=list(signal.refs),
            signal_detail=dict(signal.detail),
            amount_at_stake=signal.amount,
            state=HypothesisState.PROPOSED,
            state_reason=(
                "Raised from what the deterministic layer measured. Nothing has been asked of it yet."
                if signal.measured
                else "Raised by the auditor."
            ),
            would_settle_it=[kind.value for kind in signal.needs],
            created_by=actor,
        )
        session.add(record)
        opened.append(record)
        existing[signal.key] = record

    await session.flush()
    return opened


#: What a question carries that no signal restates: the investigator's own
#: reasoning, and where the question was first raised. Kept when a later round
#: refreshes the question from its signal, because the signal is regenerated
#: from the documents each round and knows nothing about either.
_CARRIED = ("investigated", "first_raised_by", "first_raised_key")


def _carried(detail: dict | None) -> dict:
    return {key: value for key, value in (detail or {}).items() if key in _CARRIED}


def _restated_by(signal: Signal, records: Iterable[Hypothesis]) -> Hypothesis | None:
    """The investigator's question whose figure this measured signal states, if any.

    Matched on the figure, to the riyal and above what is worth matching - the
    test the signals already put to each other (:func:`signals.same_figure`),
    and for the same reason: two layers that saw one difference named it for
    themselves. The investigator put 18,238,428.65 at stake in a round where
    rule 22 could not yet conclude; agreed readings let it conclude on exactly
    that figure the next round, and the two arrived as two questions about one
    gap. Nothing about what the figures mean is matched, only the number.
    """
    candidates = [
        record
        for record in records
        if record.origin is SignalOrigin.CASE_INVESTIGATION
        and same_figure(signal.amount, record.amount_at_stake)
    ]
    if not candidates:
        return None
    return min(candidates, key=lambda record: (record.created_at is None, record.created_at or datetime.min))


def restated(record: Hypothesis, records: Iterable[Hypothesis]) -> Hypothesis | None:
    """The measured question that states this investigator's question's figure, if any.

    :func:`_restated_by`'s test, put to two questions already stored rather
    than to a signal arriving: a case opened before the two were folded where
    they are raised holds both. Only an investigator's question gives way, and
    only to a measured one - two measured questions of equal value are two
    populations, and a coincidence a figure cannot rule out.
    """
    if record.origin is not SignalOrigin.CASE_INVESTIGATION:
        return None
    return next(
        (
            other
            for other in records
            if other is not record
            and other.origin in MEASURED_ORIGINS
            and same_figure(other.amount_at_stake, record.amount_at_stake)
        ),
        None,
    )


def _measured_now(record: Hypothesis, signal: Signal) -> None:
    """The investigator's question, now that something on the case measures it.

    One question, not two. It keeps its state, its history and every test and
    challenge it has been through - a question the auditor settled stays
    settled - and the investigator's reasoning stays on it: the evidence it
    rested on, the explanations that would also fit, what would tell them
    apart. What changes is what it stands on: the measured statement, its
    references and its figure, and the origin, because from here the question
    stands up with no model configured. Where it was first raised is recorded,
    so the change of footing is on the question rather than lost.
    """
    first = {
        # The investigator runs only within a run, so its round is always one.
        "first_raised_by": f"the investigator, {in_round(record.opened_round)}",
        "first_raised_key": record.signal_key,
    }
    record.signal_detail = {**_carried(record.signal_detail), **first, **signal.detail}
    record.signal_key = signal.key
    record.origin = signal.origin
    record.signal_statement = signal.statement
    record.signal_refs = list(signal.refs)
    record.amount_at_stake = signal.amount
    if signal.needs:
        record.would_settle_it = list(
            dict.fromkeys([*(record.would_settle_it or []), *(kind.value for kind in signal.needs)])
        )


# ------------------------------------------------------- working the questions
async def run(
    session: AsyncSession,
    *,
    case_id: uuid.UUID,
    round_: InvestigationRound,
    context: CaseContext,
    signals: Sequence[Signal],
    llm: LLMService,
    regulation: RegulationSource | None = None,
    actor: str = "System",
    limit: int = MAX_WORKED,
) -> Outcome:
    """Opens every question the signals raise, then works as many as the budget allows."""
    source = regulation or null_source()
    record = AgentRun(
        case_id=case_id,
        round_id=round_.id,
        round_number=round_.round_number,
        status=AgentRunStatus.RUNNING,
        model=llm.model_for(ModelRole.AUDIT_REASONING).model,
        adapter=llm.adapter_name,
        prompt_versions={
            "hypothesis": prompts.HYPOTHESIS.version,
            "challenger": prompts.CHALLENGER.version,
            "evidence_reviewer": prompts.EVIDENCE_REVIEWER.version,
        },
    )
    session.add(record)
    await session.flush()

    # Deterministic, and first. Whatever happens to the model calls below, the
    # questions are on the file.
    opened = await open_from_signals(session, case_id=case_id, round_=round_, signals=signals, actor=actor)
    record.anomalies_considered = len(signals)

    outcome = Outcome(run=record, opened=opened)
    tools = ToolContext(
        session=session,
        case_id=case_id,
        round_id=round_.id,
        round_number=round_.round_number,
        regulation=source,
    )

    try:
        queue = await _worth_working(session, case_id, limit=limit)
        if not queue:
            outcome.note = "Every question raised has either been worked already or settled."
        gathering = await narrative.gather(session, case_id)
        # The questions are worked at once rather than in turn. Each is a chain
        # of model calls - investigator, evidence reviewer, challenger, and the
        # lawyer where a corpus is connected - and six of those one after
        # another is the round's whole cost. They are independent of each
        # other: no question reads another's answer, and the queue was already
        # ordered and capped before any of them started.
        #
        # Inside a chain nothing moves. The challenger is given the claim and
        # the evidence and never the reasoning that produced them, so it has to
        # follow both; the decision is arithmetic over what the probe measured
        # and what the challenger could not exclude. Only the order between
        # questions was ever incidental.
        #
        # One session serves them all, and the round stays one transaction,
        # because the only awaits that reach the database are the tool calls -
        # _store and _persist_readings stage objects with session.add, which is
        # synchronous and cannot interleave. Those tool calls take the lock
        # below; the model calls, which are the time, do not.
        db = asyncio.Lock()
        worked = await asyncio.gather(
            *(
                _work_one(
                    session,
                    record_,
                    context=context,
                    gathering=gathering,
                    llm=llm,
                    tools=tools,
                    run=record,
                    actor=actor,
                    db=db,
                )
                for record_ in queue
            ),
            return_exceptions=True,
        )
        # A question whose chain failed leaves the others standing. It is
        # re-raised only if every one of them failed, because that is a
        # condition of the run rather than of a question - and the handlers
        # below are written for exactly that.
        failures = [item for item in worked if isinstance(item, BaseException)]
        outcome.worked.extend(
            record_
            for record_, item in zip(queue, worked, strict=True)
            if not isinstance(item, BaseException)
        )
        if failures and not outcome.worked:
            raise failures[0]
        if failures:
            outcome.note = (
                f"{len(failures)} of {len(queue)} questions could not be worked; "
                "the rest were. The failures are on the run's record."
            )
        record.hypotheses = len(outcome.worked)
        record.status = AgentRunStatus.COMPLETED
    except NoModel as error:
        # Not a failure of the pipeline - a statement that no model was reached.
        # The hypotheses opened above stand; only the answers are missing.
        record.status = AgentRunStatus.FAILED
        record.stand_in = True
        record.error = str(error)
        outcome.note = str(error)
    except Exception as error:  # noqa: BLE001 - recorded, not swallowed
        record.status = AgentRunStatus.FAILED
        record.error = f"{type(error).__name__}: {error}"
        outcome.note = record.error

    record.tool_calls = [call.as_dict() for call in tools.calls]
    record.finished_at = datetime.now(UTC)
    await session.flush()
    return outcome


async def _worth_working(session: AsyncSession, case_id: uuid.UUID, *, limit: int) -> list[Hypothesis]:
    """The open questions, worst first, capped.

    Settled ones are excluded: an auditor has ruled and the engine does not get
    to re-open that. Tested ones are excluded too - re-testing an unchanged
    question against unchanged data produces the same answer at the cost of
    four more model calls.
    """
    every = (await session.execute(select(Hypothesis).where(Hypothesis.case_id == case_id))).scalars().all()
    rows = [
        record
        for record in every
        # TESTING as well as PROPOSED: a hypothesis left in TESTING is one a
        # previous pass died part-way through, and leaving it there would
        # strand the question forever.
        if record.state in (HypothesisState.PROPOSED, HypothesisState.TESTING)
        # Not an investigator's question a measured one already states. The
        # panel shows the measured one in its place, and working both would be
        # the same gap tested twice at the price of one of them.
        and restated(record, every) is None
    ]
    # Ordered before it is capped. "Worst first" was the docstring's claim and
    # not the code's: the rows came back in whatever order the database chose,
    # and on a case with more open questions than the cap, which ones got
    # worked was that order.
    return sorted(rows, key=_urgency)[:limit]


#: Priorities in the order an auditor works them.
_ORDER: dict[Priority, int] = {
    Priority.CRITICAL: 0,
    Priority.HIGH: 1,
    Priority.MEDIUM: 2,
    Priority.LOW: 3,
}


def _urgency(record: Hypothesis) -> tuple[int, Decimal, datetime]:
    """Worst first; among equals, the most at stake, then the one that has waited longest.

    The amount is the tie-break that matters on a first round, where nothing
    has a priority yet and every question was opened in the same transaction:
    by priority and opening time alone they all tie, and which six were worked
    was the order the database returned them in.
    """
    return (
        _ORDER.get(record.priority, len(_ORDER)),
        -(record.amount_at_stake or Decimal("0")),
        record.created_at,
    )


async def _work_one(
    session: AsyncSession,
    record: Hypothesis,
    *,
    context: CaseContext,
    gathering: narrative.Gathering,
    llm: LLMService,
    tools: ToolContext,
    run: AgentRun,
    actor: str,
    db: asyncio.Lock | None = None,
) -> None:
    """One question, put to each specialist separately, then decided in Python.

    ``db`` serialises the two awaits that reach the database - the probe and
    the regulation search, both of which query through the shared session -
    when several questions are worked at once. An ``AsyncSession`` serves one
    operation at a time, so without it two overlapping tool calls interleave on
    a single cursor. The model calls are deliberately outside it: they are the
    cost, and they have no business holding a database lock for a minute and a
    half.
    """
    db = db or asyncio.Lock()
    case_ref = context.case.case_number

    # 1 - the investigator. What would explain this, and what would test it.
    explanations = await _explain(llm, record, context)
    _store(
        session,
        record,
        run,
        SpecialistRole.INVESTIGATOR,
        llm,
        prompts.HYPOTHESIS,
        {"explanations": [_as_dict(item) for item in explanations]},
    )
    if not explanations:
        verdict = advance(
            record,
            Move(
                HypothesisState.UNRESOLVED,
                "Nothing proposed an explanation that could be tested, so this stays an open "
                "question rather than a conclusion.",
                actor=actor,
            ),
        )
        # Graded and prioritised even here. A question nothing could explain is
        # still a question an auditor has to rank against the others, and one
        # that reached the panel with an empty grade and no priority would sort
        # below everything and read as though it had been dealt with.
        _settle(record, tests=(), alternative="", context=context, verdict=verdict)
        return

    chosen = explanations[0]
    record.statement = chosen.statement
    record.prediction = chosen.prediction
    if chosen.would_need:
        record.would_settle_it = list(dict.fromkeys([*record.would_settle_it, *chosen.would_need]))

    advance(
        record,
        Move(HypothesisState.TESTING, f"Testing: {chosen.prediction or chosen.statement}", actor=actor),
    )

    # The lawyer starts here rather than at the end, because what it needs
    # exists here. It searches the corpus for `record.statement`, which was set
    # two lines above; it does not read the probe, the reading, the challenge
    # or the verdict, and it does not move the state - whether the taxpayer
    # complied is a decision, and its output is an assessment on the file.
    #
    # Sequenced last, it added its own twenty-six seconds to every chain while
    # nothing waited for it. Started here it runs beside the reviewer and the
    # challenger and is finished before they are.
    #
    # The lock covers the search and stops at it. The search reaches the corpus
    # through the tool context's session, which serves one operation at a time;
    # reading what came back is a model call, and it is held to the same rule
    # as every other model call in this chain.
    #
    # It was not, and that was the whole of this phase's cost. The lock wrapped
    # both halves, so six lawyers queued behind one another through six model
    # calls - six chains written to run at once, waiting on a lock held by
    # something that had stopped touching the database.
    #
    # The probe below takes the same lock and is not, in practice, delayed by
    # this: each chain acquires it for its own measurement before its own
    # lawyer task is ever scheduled, so the probes get in first and are over in
    # milliseconds. That is an ordering accident rather than a guarantee, which
    # is a second reason for the lock to cover no model call - the arrangement
    # that makes it harmless is not one anything here states or tests.
    async def lawyer() -> dict[str, Any] | None:
        async with db:
            retrieved = await _searched(tools, record)
        return await _read_the_law(llm, record, context, retrieved)

    law_task = asyncio.create_task(lawyer())
    # Everything the lawyer outlives is guarded, because it outlives it.
    # A chain that fails between here and the collection below would leave
    # the task running: spending a call on a question already abandoned,
    # and then logging an exception nobody retrieved. The gather above
    # records the chain's own failure and would say nothing about this one.
    try:
        # 2 - the engine. The model never supplies the figure.
        async with db:
            call = await _measure(tools, chosen)
        tests = _measurements(call)

        # 3 - the evidence reviewer, on the records' own descriptions. A separate
        # call to a separate role: this is reading a document, not judging an audit.
        reading = await _read(llm, record, gathering, case_ref)
        _persist_readings(session, record, reading, llm)
        _store(
            session,
            record,
            run,
            SpecialistRole.EVIDENCE_REVIEWER,
            llm,
            prompts.EVIDENCE_REVIEWER,
            {
                "read": reading.read,
                "reason": reading.reason,
                "readings": [
                    {
                        "reading": item.reading,
                        "quote": item.quote,
                        "locator": item.locator,
                        "bearing": item.bearing,
                    }
                    for item in reading.readings
                ],
                "unquoted": reading.unquoted,
                "misplaced": reading.misplaced,
            },
        )

        # 4 - the challenger, given only the claim and the evidence. Never the
        # reasoning that produced the claim, so it has nothing to agree with.
        challenge = await _challenge(llm, record, chosen, call, reading, context)
        # 4b - and the measurement it asked for, which is what lets its claim to
        # have excluded the alternative rest on something. Under the lock: this
        # is a tool call and reaches the session.
        async with db:
            challenge = await _put_the_alternative_to_a_test(tools, challenge, chosen)
        _store(session, record, run, SpecialistRole.CHALLENGER, llm, prompts.CHALLENGER, challenge)

        # 5 - the decision. Arithmetic over two enum values, plus the gate.
        alternative = _unexcluded(challenge)
        state, reason = _decide(expect=chosen.expect, call=call, alternative=alternative)
        verdict = advance(record, Move(state, reason, actor=actor, tests=tests))

        _settle(record, tests=tests, alternative=alternative, context=context, verdict=verdict)

        # 6 - the VAT lawyer, started above and collected here. Only where a corpus
        # is actually connected. It reads what the retrieved provisions require
        # against what is held; it does not move the state. Whether the taxpayer
        # complied is a legal question and a legal answer here would be a
        # conclusion nobody measured - so its output is an assessment on the file,
        # for the auditor, and nothing more. Which is also why it need not be
        # waited for before the verdict: nothing in the decision reads it.
    except BaseException:
        law_task.cancel()
        raise

    law = await law_task
    if law is not None:
        _store(
            session,
            record,
            run,
            SpecialistRole.VAT_LAWYER,
            llm,
            prompts.REGULATORY_ASSESSMENT,
            law,
            disposition=(
                "Recorded for the auditor. A regulatory reading does not move a hypothesis: "
                "what was measured is settled by the probe, and whether it is a breach is a "
                "decision."
            ),
        )


def _settle(
    record: Hypothesis,
    *,
    tests: tuple[Measurement, ...],
    alternative: str,
    context: CaseContext,
    verdict: Verdict,
) -> None:
    """The grade and the priority, both computed, neither stated by a model."""
    level, why = grade(
        tests=tests,
        unexcluded_alternative=alternative,
        corroborating_documents=tuple(context.documents.held),
    )
    record.evidence_grade = level
    record.grade_reason = why

    band, because = prioritise(
        state=record.state,
        grade_=level,
        amount_at_stake=record.amount_at_stake,
        would_settle_it=record.would_settle_it or [],
    )
    record.priority = band
    record.priority_reason = because
    if verdict.refused and record.state not in TESTED_STATES:
        # The gate withheld the move. The reason it gave is what the auditor
        # needs to see, so it replaces the priority note rather than sitting
        # only in the history where nobody looks.
        record.priority_reason = f"{because} {verdict.reason}"


# ------------------------------------------------------------ the decision
def _decide(*, expect: str, call: ToolCall | None, alternative: str) -> tuple[HypothesisState, str]:
    """What the measurement established, decided by comparing two enum values.

    The investigator committed to a direction before the probe ran, so this is
    a comparison rather than an interpretation. Everything that is not a clean
    match on one of the two directions lands in UNRESOLVED, and says which of
    the several reasons applied - a test that could not run, a probe with no
    threshold to judge against, and a direction the model never stated are
    three different failures and an auditor reading "unresolved" is entitled to
    know which one they have.
    """
    if call is None:
        return (
            HypothesisState.UNRESOLVED,
            "No test could be expressed for this, so nothing here confirms or excludes it.",
        )
    if not call.ok:
        return (
            HypothesisState.UNRESOLVED,
            f"The proposed test did not run: {call.error or 'no reason given'}.",
        )

    status = str((call.result or {}).get("status") or "")
    if status == "NOT_RUN":
        why = str((call.result or {}).get("skipped_reason") or "the data it needs is not on the case")
        return (HypothesisState.UNRESOLVED, f"The test could not run: {why}.")
    if status == "MEASURED":
        return (
            HypothesisState.UNRESOLVED,
            "The test produced a figure but carried no threshold to judge it against, so it "
            "does not distinguish this explanation from any other.",
        )
    if expect not in _DIRECTIONS:
        return (
            HypothesisState.UNRESOLVED,
            "The test ran, but no direction was stated for it in advance, so its result "
            "cannot be read as supporting or refuting anything.",
        )

    summary = str((call.result or {}).get("summary") or "").strip()
    if status == expect:
        contested = (
            f" An alternative the evidence does not exclude was raised: {alternative}" if alternative else ""
        )
        return (
            HypothesisState.SUPPORTED,
            f"The test came out as predicted. {summary}{contested}".strip(),
        )
    return (
        HypothesisState.REFUTED,
        f"The test came out the other way from the prediction. {summary}".strip(),
    )


def _unexcluded(challenge: dict[str, Any]) -> str:
    """The challenger's alternative, where a measurement does not rule it out.

    Read off the settled challenge, where ``excluded_by_evidence`` survives only
    if the measurement it asked for ran. Taken straight from the model this said
    "an alternative was raised and I am satisfied it is wrong", on the word of
    the side that raised it, and the auditor saw neither the alternative nor the
    fact that one existed.
    """
    if challenge.get("excluded_by_evidence"):
        return ""
    return str(challenge.get("alternative_explanation") or "").strip()


# ---------------------------------------------------------------- specialists
async def _explain(llm: LLMService, record: Hypothesis, context: CaseContext) -> list[Explanation]:
    payload = await _complete(
        llm,
        prompts.HYPOTHESIS,
        case_ref=context.case.case_number,
        agent="hypothesis",
        fields={
            "round_number": record.opened_round,
            "signal": _json(
                {
                    "origin": record.origin.value,
                    "statement": record.signal_statement,
                    "refs": list(record.signal_refs or []),
                    # What raised it recorded about it. A question the
                    # investigator opened carries the evidence it rests on, the
                    # explanations that would also fit and what would tell them
                    # apart - exactly what a test should be designed against,
                    # and a test designed from the one-line statement alone
                    # re-derives it from nothing.
                    "detail": dict(record.signal_detail or {}),
                }
            ),
            "context": _json(context.as_prompt_dict()),
            "vocabulary": vocabulary_prompt(),
        },
    )

    out: list[Explanation] = []
    for entry in payload.get("hypotheses", [])[:MAX_EXPLANATIONS]:
        if not isinstance(entry, dict) or not entry.get("explanation"):
            continue
        probe = entry.get("probe")
        out.append(
            Explanation(
                statement=str(entry["explanation"]),
                prediction=str(entry.get("prediction", "")),
                expect=str(entry.get("expect", "")).strip().upper(),
                probe=probe if isinstance(probe, dict) else None,
                would_need=_document_kinds(entry.get("would_need")),
            )
        )
    return out


async def _measure(tools: ToolContext, explanation: Explanation) -> ToolCall | None:
    """Runs the explanation's own probe, if it proposed one.

    Returning None rather than inventing a test is deliberate: an explanation
    with no way to be wrong is worth reporting as exactly that.
    """
    if not explanation.probe:
        return None
    spec = dict(explanation.probe)
    key = str(spec.pop("key", "")).strip() or "proposed-test"
    return await invoke(
        tools,
        ToolCapability.INVESTIGATOR,
        "run_probe",
        {
            "key": key,
            "spec": spec,
            "question": explanation.prediction,
            "rationale": explanation.statement,
        },
    )


async def _read(llm: LLMService, record: Hypothesis, gathering: narrative.Gathering, case_ref: str) -> Review:
    """What the records' own descriptions say, if anything.

    Never raises. The reviewer being unavailable costs the investigation a
    source; it does not cost it the question, and a case whose model is
    misconfigured should still record everything the arithmetic established.
    """
    question = record.statement or record.signal_statement
    return await review(EvidenceReviewerAgent(llm), gathering, case_number=case_ref, question=question)


async def _challenge(
    llm: LLMService,
    record: Hypothesis,
    explanation: Explanation,
    call: ToolCall | None,
    reading: Review,
    context: CaseContext,
) -> dict[str, Any]:
    """Argues the explanation is wrong, from its own context.

    Given the claim, the measurement and what the records say - never the
    reasoning that produced the claim. What the reviewer read is included
    because an ordinary explanation written on the face of the register is
    exactly the kind of thing a challenge should be built from, and withholding
    it would make the challenger argue from less than the auditor has.
    """
    payload = await _complete(
        llm,
        prompts.CHALLENGER,
        case_ref=context.case.case_number,
        agent="challenger",
        # Its own role, so a deployment can price the argument against a
        # finding separately from the finding.
        role=ModelRole.CHALLENGE,
        fields={
            "round_number": record.opened_round,
            "hypothesis": f"{explanation.statement}\nPrediction: {explanation.prediction}",
            "anomalies": _json(
                [{"statement": record.signal_statement, "refs": list(record.signal_refs or [])}]
            ),
            "results": _json(
                {
                    "probe": call.as_dict() if call else {"tested": False},
                    "descriptions_on_the_records": [
                        {"reading": item.reading, "quote": item.quote, "locator": item.locator}
                        for item in reading.readings
                    ],
                }
            ),
        },
    )
    return payload or {}


async def _put_the_alternative_to_a_test(
    tools: ToolContext, challenge: dict[str, Any], explanation: Explanation
) -> dict[str, Any]:
    """Runs the measurement the challenge asked for, and settles what it rests on.

    The challenge could always say what would settle the question and never had
    any way to settle it. So an alternative that a document already on the case
    would have killed stood as an open contest, lowering the grade of a sound
    finding; and one the same document would have confirmed was dismissed on
    the model's word, taking the contest off the screen. Both directions were
    decided by a sentence.

    The exclusion is honoured only where a measurement ran. That is the guard
    :mod:`app.ai.quoting` applies to a quotation, read across to a claim about
    evidence, and it catches the same half: an exclusion with nothing behind it
    is dropped, and one resting on a figure the model read the wrong way is
    not. The second is a reading and stays the model's; the first was never an
    argument at all.

    Dropping it leaves the alternative standing, which is the conservative
    direction - the finding stays contested and the auditor is shown what was
    raised against it, rather than a contest being closed by the side that
    raised it.
    """
    spec = challenge.get("test_to_exclude")
    call = None
    if isinstance(spec, dict) and spec:
        spec = dict(spec)
        key = str(spec.pop("key", "")).strip() or "challenge-test"
        call = await invoke(
            replace(tools, asking="challenger"),
            ToolCapability.INVESTIGATOR,
            "run_probe",
            {
                "key": key,
                "spec": spec,
                "question": clip(challenge.get("alternative_explanation"), 400),
                "rationale": clip(f"Put to the claim: {explanation.statement}", 400),
            },
        )

    tested = bool(call is not None and call.ok)
    settled = dict(challenge)
    settled["test_to_exclude"] = call.as_dict() if call is not None else None
    settled["excluded_by_evidence"] = bool(challenge.get("excluded_by_evidence")) and tested
    if challenge.get("excluded_by_evidence") and not tested:
        settled["exclusion_withheld"] = (
            "The challenge reported its alternative excluded and no measurement ran to exclude it, "
            "so the alternative is reported as standing."
        )
    return settled


async def _searched(tools: ToolContext, record: Hypothesis) -> list[dict] | None:
    """What the corpus returned for this question, or None where it cannot answer.

    The database half of the VAT lawyer, and the only half that belongs under
    the round's lock. Split from the reading below rather than kept with it
    because the two need opposite things: this one touches the shared session
    and must not overlap another question's, and the one below is a model call
    that must.

    None is "there was no search": no corpus connected, or the search itself
    did not come back. An empty list is the opposite and the distinction is
    the whole of rule 2 - the corpus was searched and had nothing to say about
    this question, which is a finding about the corpus and worth recording.
    Collapsing the two would report an unsearched question as one the law does
    not reach.
    """
    if not is_configured(tools.regulation):
        return None

    query = record.statement or record.signal_statement
    hits = await invoke(tools, ToolCapability.INVESTIGATOR, "regulation_search", {"query": query})
    if not hits.ok or not hits.result:
        return None
    return list(hits.result.get("hits", []))


async def _read_the_law(
    llm: LLMService,
    record: Hypothesis,
    context: CaseContext,
    retrieved: list[dict] | None,
) -> dict[str, Any] | None:
    """What the retrieved regulation requires, or nothing at all.

    Returns None where no corpus is connected, and that is the correct answer
    rather than a degraded one. Rule 3: an issue is allowed to have no
    regulatory basis; it is not allowed to have one we made up, and a model
    asked "which article covers this" with no extracts in front of it will
    produce a plausible article number every time.

    Nothing is hardcoded here - no article, no rate, no example. What the law
    says arrives from the corpus through retrieval or it does not arrive. That
    is why the extracts are a parameter: this cannot reach the corpus itself,
    so it cannot answer without having been given something to answer from.
    """
    if retrieved is None:
        return None
    if not retrieved:
        return {
            "answered": False,
            "reason": "Nothing in the connected corpus reached this question.",
        }

    result = await llm.complete(
        role=ModelRole.RAG_GENERATION,
        messages=prompts.REGULATORY_ASSESSMENT.render(
            case_id=context.case.case_number,
            period=_period(context),
            observation=record.signal_statement,
            evidence_held=_json(context.documents.as_dict()),
            context=_json(retrieved),
        ),
        requires=requires(Capability.JSON_OUTPUT),
        json_output=True,
        context=CallContext(
            agent="vat_lawyer",
            case_id=context.case.case_number,
            prompt_version=prompts.REGULATORY_ASSESSMENT.version,
        ),
    )
    payload = parse_object(result.text)
    if payload is None or payload.get("stand_in"):
        return None

    # Only identifiers that came back from retrieval survive. A citation the
    # model composed is dropped rather than stored, however confident it reads.
    allowed = {str(hit.get("citation_id") or hit.get("reference") or "") for hit in retrieved} - {""}
    payload["citations"] = [item for item in _strings(payload.get("citations")) if item in allowed]
    return payload


def _period(context: CaseContext) -> str:
    facts = context.case
    start, end = facts.period_from, facts.period_to
    if start and end:
        return f"{start} to {end}"
    return "not stated on the case"


# -------------------------------------------------------------------- storage
def _store(
    session: AsyncSession,
    record: Hypothesis,
    run: AgentRun,
    specialist: SpecialistRole,
    llm: LLMService,
    template: prompts.PromptTemplate,
    content: dict[str, Any],
    *,
    accepted: bool = True,
    disposition: str = "",
) -> None:
    """One specialist's answer, kept whether or not it was acted on.

    What the investigation considered is part of the audit file. An assessment
    the gate refused is exactly the thing a reviewer wants to see, and one that
    was silently dropped leaves a hypothesis whose state nobody can account for.
    """
    resolved = llm.model_for(_role_for(specialist))
    session.add(
        HypothesisAssessment(
            hypothesis_id=record.id,
            run_id=run.id,
            specialist=specialist,
            content=content,
            accepted=accepted,
            disposition=disposition,
            model_role=_role_for(specialist).value,
            adapter=llm.adapter_name,
            model=resolved.model,
            prompt_version=template.version,
        )
    )


def _role_for(specialist: SpecialistRole) -> ModelRole:
    return {
        SpecialistRole.INVESTIGATOR: ModelRole.AUDIT_REASONING,
        SpecialistRole.CHALLENGER: ModelRole.CHALLENGE,
        SpecialistRole.EVIDENCE_REVIEWER: ModelRole.DOCUMENT_ANALYSIS,
        SpecialistRole.VAT_LAWYER: ModelRole.RAG_GENERATION,
    }[specialist]


def _persist_readings(session: AsyncSession, record: Hypothesis, reading: Review, llm: LLMService) -> None:
    """Each verified reading as its own row, pointing at the row it came from."""
    resolved = llm.model_for(ModelRole.DOCUMENT_ANALYSIS)
    for item in reading.readings:
        session.add(
            EvidenceObservation(
                case_id=record.case_id,
                hypothesis_id=record.id,
                dataset_id=item.passage.dataset_id if item.passage else None,
                locator=item.locator[:160],
                reading=item.reading,
                quote=item.quote,
                # True by construction: an unverified reading never reaches
                # here, because _accept drops it. Recorded explicitly so a
                # later route that keeps them can say which is which.
                verified=True,
                bearing=item.bearing,
                model_role=ModelRole.DOCUMENT_ANALYSIS.value,
                adapter=llm.adapter_name,
                model=resolved.model,
                prompt_version=prompts.EVIDENCE_REVIEWER.version,
            )
        )


# --------------------------------------------------------------------- helpers
async def _complete(
    llm: LLMService,
    template: prompts.PromptTemplate,
    *,
    case_ref: str,
    agent: str,
    fields: dict[str, Any],
    role: ModelRole = ModelRole.AUDIT_REASONING,
) -> dict[str, Any]:
    """One model call, returning parsed JSON.

    A response that is not JSON, or that is the offline adapter's placeholder,
    is refused here rather than coerced into a shape the rest of the pipeline
    would treat as reasoning.
    """
    result = await llm.complete(
        role=role,
        messages=template.render(case_id=case_ref, **fields),
        requires=requires(Capability.JSON_OUTPUT),
        json_output=True,
        context=CallContext(agent=agent, case_id=case_ref, prompt_version=template.version),
    )
    payload = parse_object(result.text)
    if payload is None:
        raise NoModel(
            f"The model configured for audit reasoning did not return a JSON object at the "
            f"{agent} stage. Every question the arithmetic raised is still on the file; none "
            f"of them has been explained. {why_not_an_object(result.text, result.finish_reason)}"
        )
    if payload.get("stand_in"):
        raise NoModel(
            "No model was called - the offline stand-in adapter answered. Every question the "
            "arithmetic raised is on the file and none has been explained. Configure a model "
            "for audit reasoning to work them."
        )
    return payload


def _measurements(call: ToolCall | None) -> tuple[Measurement, ...]:
    """The tool call as the gate needs to see it."""
    if call is None:
        return ()
    result = call.result or {}
    ran = bool(call.ok) and str(result.get("status") or "") not in ("", "NOT_RUN")
    return (
        Measurement(
            key=str(result.get("key") or "proposed-test"),
            ran=ran,
            detail={
                name: str(value)
                for name, value in result.items()
                if isinstance(value, (str, int, float)) and str(value)
            },
            error=call.error or str(result.get("skipped_reason") or ""),
        ),
    )


def _as_dict(explanation: Explanation) -> dict:
    return {
        "explanation": explanation.statement,
        "prediction": explanation.prediction,
        "expect": explanation.expect,
        "probe": explanation.probe,
        "would_need": list(explanation.would_need),
    }


def _document_kinds(value: Any) -> tuple[str, ...]:
    """Whatever was named, reduced to kinds a request item can carry.

    Anything that is not a document kind is dropped rather than kept as prose:
    the value of this field is that it populates an ask, and text does not.
    """
    out: list[str] = []
    for name in _strings(value):
        try:
            kind = DocumentKind(str(name).strip().upper().replace(" ", "_"))
        except ValueError:
            continue
        if kind.value not in out:
            out.append(kind.value)
    return tuple(out)


def _strings(value: Any) -> tuple[str, ...]:
    if isinstance(value, str):
        return (value,)
    if isinstance(value, (list, tuple)):
        return tuple(str(item) for item in value if isinstance(item, (str, int, float)) and str(item).strip())
    return ()


def _json(value: Any) -> str:
    return json.dumps(value, default=str, ensure_ascii=False)


__all__ = ["MAX_WORKED", "NoModel", "Outcome", "open_from_signals", "run"]
