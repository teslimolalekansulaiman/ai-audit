"""Reading and working the investigation from the workspace.

Kept apart from :mod:`app.investigation.service` for the reason that module's
sibling gives: everything in there is measured, and most of what an
investigation produces is read. One module holding both would make the two look
interchangeable to whoever edits it next.

The one thing worth stating plainly here, because it is where an auditor's
click meets the guarantee: :func:`decide` is the only function in the codebase
that passes ``by_auditor=True``. Nothing on a model-driven path can reach it,
which is what makes "the AI does not decide" a property of the call graph
rather than a sentence in a prompt. And confirming a hypothesis writes a
Finding with its own origin - INVESTIGATION_CONFIRMED - because what stands
behind it is an explanation that was tested and challenged, not a rule firing
on a population, and a report is entitled to say which.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Awaitable, Callable, Mapping
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..ai import context as case_context
from ..ai.investigator import StandInError
from ..ai.regulation import RegulationSource, null_source
from ..domain.documents import DocumentKind
from ..domain.money import MaterialityPolicy
from ..llm import LLMService
from ..rules.triangle import triangle
from . import (
    business_service,
    case_investigation,
    coordinator,
    deductibility_service,
    discovery,
    enquiry,
    progress,
    receipts_service,
    regulatory_signals,
    sweep_service,
)
from . import schemas as S
from .enums import (
    MEASURED_ORIGINS,
    EventType,
    FindingOrigin,
    FindingStatus,
    HypothesisState,
    ReconciliationSide,
)
from .hypothesis import Move, advance
from .models import (
    AgentRun,
    AuditFlag,
    CaseProbe,
    EvidenceObservation,
    Finding,
    Hypothesis,
    HypothesisAssessment,
    InvestigationEvent,
    InvestigationRound,
)
from .orchestrator import build_rule_context
from .ref_names import readable
from .signals import Signal, Signals, cause_for_key, collect, raised_by_auditor
from .stages import NOTHING_IN_PLANNING, PLANNING_ROUND


async def _hypotheses(session: AsyncSession, case_id: uuid.UUID) -> list[Hypothesis]:
    return list(
        (
            await session.execute(
                select(Hypothesis).where(Hypothesis.case_id == case_id).order_by(Hypothesis.created_at)
            )
        )
        .scalars()
        .all()
    )


async def _observations(
    session: AsyncSession, case_id: uuid.UUID
) -> dict[uuid.UUID, list[EvidenceObservation]]:
    rows = (
        (
            await session.execute(
                select(EvidenceObservation)
                .where(EvidenceObservation.case_id == case_id)
                .order_by(EvidenceObservation.created_at)
            )
        )
        .scalars()
        .all()
    )
    found: dict[uuid.UUID, list[EvidenceObservation]] = {}
    for row in rows:
        if row.hypothesis_id is not None:
            found.setdefault(row.hypothesis_id, []).append(row)
    return found


async def signals_for(session: AsyncSession, case_id: uuid.UUID, round_number: int | None) -> Signals:
    """Every signal on this case, without calling a model.

    Three of the sources are arithmetic: the round's own observations, and the
    triangles - the only place in this codebase where two independent sources
    are compared against each other rather than a population being checked
    against itself.

    The other two are read rather than computed, and reach here only because
    they were already read and stored: a business profile that does not match
    the registration, and the provisions the last corpus sweep found reaching
    this file. Reading those rows is not a model call, so this function still
    answers with no model configured - it just answers with fewer signals,
    which is the degradation the whole arrangement is built around.

    The materiality policy is the platform default and is told nothing about
    turnover, which is deliberate: :func:`app.investigation.service
    .assessment_view` tests findings against exactly that threshold, and a case
    whose questions and whose findings disagreed about what is worth an
    auditor's time would be one screen arguing with the next.
    """
    snapshot = await case_context.build(session, case_id, round_number=round_number)
    if snapshot is None:
        return Signals()

    triangles = []
    try:
        ctx = await build_rule_context(session, case_id, round_number=round_number or 0)
        for side in (ReconciliationSide.SALES, ReconciliationSide.PURCHASES):
            found = triangle(ctx, side)
            if found is not None:
                triangles.append(found)
    except Exception:  # noqa: BLE001 - a case with no register has no triangle
        triangles = []

    raised: list[Signal] = []
    divergence = business_service.divergence_signal(await business_service.read(session, case_id))
    if divergence is not None:
        raised.append(divergence)

    # What the corpus has to say about this file. The sweep runs in the round
    # now rather than waiting behind an endpoint nobody called: screening is a
    # handful of calls, every verdict that still stands is carried forward
    # rather than paid for again, and the work inside each stage runs at the
    # same time. What used to be minutes is the reason it was never automatic.
    raised.extend(await regulatory_signals.signals_from_sweep(session, case_id))

    found = collect(
        observations=snapshot.observations,
        triangles=triangles,
        raised=raised,
        materiality=MaterialityPolicy(),
    )
    return found.excluding(await _already_an_issue(session, case_id))


def _only_outside_the_checks(
    records: list[Hypothesis], issues: frozenset[str], causes: dict[str, str] | None = None
) -> list[Hypothesis]:
    """What belongs on this panel, read against the causes the case now carries.

    Applied here rather than only where questions are opened, because a case
    that ran before causes existed already holds the duplicates: one purchase
    gap as a rule, as a bridge and as a triangle, beside the single issue about
    all three. Filtering only new signals would leave that screen wrong for as
    long as the case lives, and an auditor is not going to re-run a round to
    fix a list.

    Two things survive whatever their cause. A question the auditor has already
    settled stays, because it is the record of a decision and hiding it would
    lose what they concluded and why. And where two unsettled questions share a
    cause the first is kept rather than both, which is the same collapse
    :func:`collect` does, applied to what was stored before it did.
    """
    kept: list[Hypothesis] = []
    seen: set[str] = set()
    for record in records:
        if record.state in (HypothesisState.CONFIRMED, HypothesisState.DISMISSED):
            kept.append(record)
            continue
        # An investigator's question whose figure a measured question on the
        # case states is that question. The measured one stays - it stands up
        # with no model, and it carries the reasoning (see `_folded`) -
        # whichever was opened first. A case opened before the two were folded
        # where they are raised holds both, and this is where it stops showing
        # them as two.
        if coordinator.restated(record, records) is not None:
            continue
        # The cause the round counted it under where the round read it - which
        # is the only place a figure shared with another signal is known - and
        # the key reasoned about afresh where it did not.
        cause = (causes or {}).get(record.signal_key or "") or cause_for_key(record.signal_key or "")
        if cause in issues:
            continue
        if cause in seen:
            continue
        seen.add(cause)
        kept.append(record)
    return kept


def _folded(records: list[Hypothesis], shown: list[Hypothesis]) -> dict[uuid.UUID, dict]:
    """The investigator's reasoning, for a measured question that carries none of its own.

    Where the investigator's question was folded into a measured one, what it
    found - the evidence, the explanations that would also fit, what would
    tell them apart - is shown on the question that stayed rather than lost
    with the one that did not.
    """
    showing = {record.id for record in shown}
    found: dict[uuid.UUID, dict] = {}
    for record in records:
        if record.id in showing or record.state in (HypothesisState.CONFIRMED, HypothesisState.DISMISSED):
            continue
        measured = coordinator.restated(record, records)
        investigated = (record.signal_detail or {}).get(_INVESTIGATED)
        if measured is None or not isinstance(investigated, dict):
            continue
        if not isinstance((measured.signal_detail or {}).get(_INVESTIGATED), dict):
            found.setdefault(measured.id, investigated)
    return found


async def _already_an_issue(session: AsyncSession, case_id: uuid.UUID) -> frozenset[str]:
    """The causes this case already carries as a consolidated issue.

    A signal resolving to one of these is not a separate question. It is what
    the issue is made of, and it reaches the auditor there - with its own
    sentence, beside the other checks that found the same thing.

    Without this the two lists overlapped on exactly the cases that matter
    most: the purchase gap was an issue *and* three questions, and an auditor
    working down the screen met it four times before deciding anything once.
    What is left here is the honest remainder - what no rule looks for, which
    is the only thing the second list should ever have held.
    """
    codes = (await session.execute(select(AuditFlag.flag_code).where(AuditFlag.case_id == case_id))).scalars()
    return frozenset(f"flag:{code}" for code in codes)


async def view(session: AsyncSession, case_id: uuid.UUID, round_number: int | None) -> S.InvestigationView:
    """The panel: everything no check covers, worst first."""
    signals = await signals_for(session, case_id, round_number)
    stored = await _hypotheses(session, case_id)
    records = _only_outside_the_checks(stored, await _already_an_issue(session, case_id), signals.causes)
    folded = _folded(stored, records)
    observations = await _observations(session, case_id)

    counts: dict[str, int] = {}
    for record in records:
        counts[record.state.value] = counts.get(record.state.value, 0) + 1

    known = {record.signal_key for record in records}
    open_signals = sum(1 for signal in signals if signal.key not in known)
    # Counted against the same list. A signal that is below materiality *and*
    # already has a question open is not something the threshold took away.
    immaterial = sum(1 for signal in signals.immaterial if signal.key not in known)

    unavailable = None
    if not records and not signals and not signals.immaterial:
        snapshot = await case_context.build(session, case_id, round_number=round_number)
        unavailable = (
            "Run an investigation round first - there is nothing measured to investigate yet."
            if snapshot is None or snapshot.round is None
            else NOTHING_IN_PLANNING
            if snapshot.round.round_number == PLANNING_ROUND
            else "Nothing in this round fell outside its expected band, so there is nothing to explain."
        )

    # Whether the reading beyond the checks has ever completed on this case, as
    # a fact rather than an inference from an empty list. An empty panel means
    # one of two opposite things - nothing has read the file yet, or it was read
    # and raised nothing - and the panel cannot say which without this. The
    # event is written at the end of a pass and cleared with the analysis, so it
    # tracks the reading rather than the attempt.
    read = (
        (
            await session.execute(
                select(InvestigationEvent)
                .where(
                    InvestigationEvent.case_id == case_id,
                    InvestigationEvent.event_type == EventType.INVESTIGATION_RUN,
                )
                .order_by(InvestigationEvent.occurred_at.desc())
                .limit(1)
            )
        )
        .scalars()
        .first()
    )

    probes = await probe_titles(session, case_id)
    return S.InvestigationView(
        hypotheses=[
            _out(
                record,
                observations.get(record.id, []),
                list(record.assessments),
                folded.get(record.id),
                probes,
            )
            for record in _worst_first(records)
        ],
        counts=counts,
        signals_open=open_signals,
        signals_immaterial=immaterial,
        materiality_threshold=str(signals.threshold) if signals.threshold is not None else "",
        unavailable_reason=unavailable,
        read_beyond_the_checks=read is not None,
        note=str((read.detail or {}).get("note", "")) if read is not None else "",
        investigator=await _investigator(session, case_id, probes),
    )


#: Where a question the investigator opened keeps what it found.
_INVESTIGATED = "investigated"


def _investigated(record: Hypothesis, folded: dict | None = None) -> S.InvestigatedOut | None:
    found = (record.signal_detail or {}).get(_INVESTIGATED) or folded
    if not isinstance(found, dict):
        return None
    try:
        return S.InvestigatedOut.model_validate(found)
    except ValueError:
        return None


async def _investigator(
    session: AsyncSession, case_id: uuid.UUID, probes: Mapping[str, str] | None = None
) -> S.InvestigatorReportOut | None:
    """The latest report the investigator made on this case, whatever it said.

    Its prose is served with the platform's keys put back as names, the
    requests above all: what the auditor adds from here is what the taxpayer
    reads, and "amount_excl_vat 1,347,826.09" is the database talking.
    """
    from ..ai.case_investigator import AGENT

    run = (
        (
            await session.execute(
                select(AgentRun)
                .where(AgentRun.case_id == case_id, AgentRun.report["kind"].astext == AGENT)
                .order_by(AgentRun.started_at.desc())
                .limit(1)
            )
        )
        .scalars()
        .first()
    )
    if run is None:
        return None
    return report_out(run, probes)


def report_out(run: AgentRun, probes: Mapping[str, str] | None = None) -> S.InvestigatorReportOut:
    """One investigator run's report as the panel shows it."""
    report = run.report or {}

    def named(text: str) -> str:
        return readable(text, probes)

    context = [_framing(item) for item in report.get("context") or []]
    for fact in context:
        fact.fact = named(fact.fact)
        for evidence in fact.evidence:
            evidence.shows = named(evidence.shows)
    relationships = [
        S.ProposedRelationshipOut.model_validate(item)
        for item in report.get("relationships") or []
        if isinstance(item, dict)
    ]
    for relationship in relationships:
        relationship.title, relationship.question, relationship.why = (
            named(relationship.title),
            named(relationship.question),
            named(relationship.why),
        )
    requests = [S.ProposedAskOut.model_validate(item) for item in report.get("requests") or []]
    for request in requests:
        request.ask, request.why = named(request.ask), named(request.why)
    return S.InvestigatorReportOut(
        round_number=run.round_number,
        status=run.status.value,
        summary=named(str(report.get("summary") or "")),
        context=context,
        relationships=relationships,
        requests=requests,
        hypotheses=len(report.get("hypotheses") or []),
        looks=int(report.get("looks") or 0),
        declined=str(report.get("declined") or ""),
        stand_in=bool(report.get("stand_in")),
        withheld=int(report.get("withheld") or 0),
        withheld_because=str(report.get("withheld_because") or ""),
        model=run.model or "",
        finished_at=run.finished_at,
    )


def _framing(item: object) -> S.FramingFactOut:
    """One framing fact as stored, including the plain sentences an earlier run kept."""
    if isinstance(item, dict):
        return S.FramingFactOut.model_validate(item)
    return S.FramingFactOut(fact=str(item))


def _worst_first(records: list[Hypothesis]) -> list[Hypothesis]:
    """Open questions before settled ones, then by priority, then by exposure.

    Settled last rather than hidden: what was dismissed and why is part of the
    file, and a panel that drops its rejects cannot be reviewed afterwards.
    """
    rank = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}
    order = {
        HypothesisState.SUPPORTED: 0,
        HypothesisState.UNRESOLVED: 1,
        HypothesisState.TESTING: 2,
        HypothesisState.PROPOSED: 3,
        HypothesisState.REFUTED: 4,
        HypothesisState.CONFIRMED: 5,
        HypothesisState.DISMISSED: 6,
    }
    return sorted(
        records,
        key=lambda record: (
            order.get(record.state, 9),
            rank.get(record.priority.value if record.priority else "", 4),
            -(record.amount_at_stake or 0),
            record.created_at,
        ),
    )


def _out(
    record: Hypothesis,
    observations: list[EvidenceObservation],
    assessments: list[HypothesisAssessment] | None = None,
    investigated: dict | None = None,
    probes: Mapping[str, str] | None = None,
) -> S.HypothesisOut:
    """The hypothesis as the panel sees it.

    Both collections are passed in rather than read off the relationship. A row
    that was just created has never loaded either, and touching one after the
    request has committed asks the async session for IO from a context that
    cannot do it - which surfaces as a greenlet error rather than as anything
    resembling the missing data it actually is.

    What a model wrote is served with the platform's own keys put back as names
    - see :mod:`app.investigation.ref_names` - and stored as it was written.
    ``probes`` names the case's measurements; without it they stay as cited.
    """

    def named(text: str) -> str:
        return readable(text, probes)

    return S.HypothesisOut(
        id=record.id,
        origin=record.origin,
        signal_key=record.signal_key,
        signal_statement=record.signal_statement,
        signal_refs=[str(ref) for ref in (record.signal_refs or [])],
        detail={str(k): str(v) for k, v in (record.signal_detail or {}).items() if k != _INVESTIGATED},
        investigated=_investigated(record, investigated),
        flag_id=record.flag_id,
        opened_round=record.opened_round,
        statement=named(record.statement),
        prediction=named(record.prediction),
        state=record.state,
        state_reason=named(record.state_reason),
        evidence_grade=record.evidence_grade,
        grade_reason=record.grade_reason,
        would_settle_it=list(record.would_settle_it or []),
        amount_at_stake=record.amount_at_stake,
        priority=record.priority,
        priority_reason=record.priority_reason,
        measured=record.origin in MEASURED_ORIGINS,
        history=[_move(entry, probes) for entry in (record.history or [])],
        assessments=[_assessment(item, probes) for item in (assessments or [])],
        observations=[S.EvidenceObservationOut.model_validate(item) for item in observations],
        created_by=record.created_by,
        created_at=record.created_at,
        settled_at=record.settled_at,
        settled_by=record.settled_by,
    )


def _move(entry: dict, probes: Mapping[str, str] | None = None) -> S.HypothesisMove:
    return S.HypothesisMove(
        at=str(entry.get("at") or ""),
        actor=str(entry.get("actor") or ""),
        from_state=str(entry.get("from") or ""),
        to_state=str(entry.get("to") or ""),
        applied=bool(entry.get("applied")),
        reason=readable(str(entry.get("reason") or ""), probes),
    )


#: What a specialist wrote that the panel shows as prose. Named rather than
#: every string in the answer, because the answer also carries the tool call it
#: made - and a machine field respelled for reading is a field no longer read.
_PROSE = ("alternative_explanation", "exclusion_withheld", "unstated_assumptions")


def _assessment(item: HypothesisAssessment, probes: Mapping[str, str] | None) -> S.AssessmentOut:
    out = S.AssessmentOut.model_validate(item)
    content = dict(out.content or {})
    for key in _PROSE:
        value = content.get(key)
        if isinstance(value, str):
            content[key] = readable(value, probes)
        elif isinstance(value, list):
            content[key] = [readable(entry, probes) if isinstance(entry, str) else entry for entry in value]
    out.content = content
    out.disposition = readable(out.disposition, probes)
    return out


async def probe_titles(session: AsyncSession, case_id: uuid.UUID) -> dict[str, str]:
    """Each measurement the case holds, by the key a model cites it with."""
    rows = await session.execute(select(CaseProbe.key, CaseProbe.title).where(CaseProbe.case_id == case_id))
    return {key: title for key, title in rows.all() if key and title}


async def _regulatory_pass(session: AsyncSession, case_id: uuid.UUID, llm: LLMService) -> None:
    """The corpus against the file, inside the round.

    Failure here is deliberately quiet. Everything above it - the deterministic
    checks, the reconciliations, the readings - stands on its own, and an
    investigation that refused to run because a regulatory pass could not would
    be worse on every case than one that runs and says the corpus had nothing to
    add. What it could not do is on the sweep's own record, which is where an
    auditor asking "what else did you look at" goes.
    """
    try:
        await sweep_service.run(session, llm, case_id)
    except (LookupError, StandInError):
        # No case, or no model. Both are already recorded by the service.
        return
    except Exception:  # noqa: BLE001 - see the docstring
        return


async def _receipts_pass(session: AsyncSession, case_id: uuid.UUID, llm: LLMService) -> None:
    """The bank's credit side read, inside the round, for the auditor to settle.

    It does not take the round down on failure, for the same reason the
    regulatory pass does not: the comparisons that depend on it already report
    that the credit side has not been read.

    What it no longer does is fail *silently*. A round that never ran, a round
    that ran with no model connected, and a round whose read threw all left the
    screen saying the same thing - a wording with no reading against it - and
    only one of the three is something an auditor can wait out. The service
    records every outcome now, including the ones that read nothing; what is
    left here is the throw nobody anticipated, which is recorded as itself
    rather than swallowed.
    """
    from .service import record_event

    try:
        await receipts_service.run(session, llm, case_id)
    except LookupError:
        return
    except Exception as error:  # noqa: BLE001 - see the docstring
        await record_event(
            session,
            case_id=case_id,
            event_type=EventType.DEPOSITS_READ,
            title="The deposits were not read",
            detail={
                "outcome": "FAILED",
                "read": "0",
                "reason": f"The deposits could not be read: {type(error).__name__}.",
            },
            actor="System",
        )


async def _purchases_pass(session: AsyncSession, case_id: uuid.UUID, llm: LLMService) -> None:
    """A purchase register's descriptions read, inside the round.

    Same posture as the deposits: not fatal, and not silent. The check that
    needs these readings already reports how much of the register it could not
    classify, so a round that could not read them costs an auditor a figure and
    never a false pass - which is the whole of what this was built to end.
    """
    from .service import record_event

    try:
        await deductibility_service.run(session, llm, case_id)
    except LookupError:
        return
    except Exception as error:  # noqa: BLE001 - see _receipts_pass
        await record_event(
            session,
            case_id=case_id,
            event_type=EventType.PURCHASES_READ,
            title="The purchases were not read",
            detail={
                "outcome": "FAILED",
                "read": "0",
                "reason": f"The purchase descriptions could not be read: {type(error).__name__}.",
            },
            actor="System",
        )


#: The reading passes that do not depend on one another, each with the label it
#: contributes to the one progress step they share.
#:
#: A list rather than three call sites, so a pass added here cannot be added to
#: the work and left out of what the screen says is happening.
_APART: tuple[tuple[Callable[[AsyncSession, uuid.UUID, LLMService], Awaitable[None]], str], ...] = (
    (_regulatory_pass, "the regulations"),
    (_receipts_pass, "the bank deposits"),
    (_purchases_pass, "the purchase descriptions"),
)


async def read_deposits(case_id: uuid.UUID, llm: LLMService) -> None:
    """The bank's credit side read before the checks run, on a session of its own.

    Before rather than inside the investigation, because rule 22's comparison
    is drawn by the checks and reads the deposits' readings. Read after it, a
    first round's comparison found every credit unread and could say nothing
    at all - not even what the readings, once proposed, would show. Nothing
    here is confirmed: the checks still conclude only on what an auditor
    agreed, and the proposals are what the comparison can report beside that.
    """
    await _apart(case_id, llm, _receipts_pass)


async def _apart(
    case_id: uuid.UUID,
    llm: LLMService,
    run: Callable[[AsyncSession, uuid.UUID, LLMService], Awaitable[None]],
) -> None:
    """One pass, on a session of its own, committed the moment it finishes.

    Two separate reasons, and conflating them is how this gets undone later.

    **A session serves one operation at a time.** Three passes sharing the
    round's session would interleave their statements on one connection. That
    is not slow, it is wrong, and it is wrong in the way that shows up under
    load and never in a test that runs them one after another.

    **A pass that has finished has finished.** The round used to commit once,
    at the very end, so a request killed before then discarded every model call
    it had paid for. On a first round that is eight minutes of regulatory
    screening - and among what it discarded was the sweep's own coverage
    record, which is the thing that would have made the next attempt cost
    nothing. A round that loses the work that would have made its retry cheap
    cannot converge, and that is what a request timeout turned into: not a slow
    round, a round that could never finish however many times it was run.

    Failure is contained the same way it already was. Each pass records what it
    could not do and returns; a session that throws before its commit takes
    only its own work with it, and the other two still land.
    """
    from ..db import SessionLocal

    async with SessionLocal() as apart:
        await run(apart, case_id, llm)
        await apart.commit()


async def _enquire(
    session: AsyncSession,
    case_id: uuid.UUID,
    round_number: int | None,
    case_ref: str,
    raised: Signals,
    llm: LLMService,
) -> list[Signal]:
    """Questions the figures raise, minus anything already raised another way.

    Silent on a case whose documents cannot be read into a rule context - the
    same degradation every model-facing path here takes, because a question
    drawn from figures nobody could count is not a question about this case.

    What counts as already raised includes what materiality held back. A signal
    below the threshold was still asked of the file, and an enquiry that did not
    know it had been asked would raise it again in vaguer words - and the vaguer
    version, carrying no figure of its own, would survive the threshold that
    removed the precise one. Suppression that manufactures the noise it was
    added to remove is worse than no suppression.
    """
    try:
        ctx = await build_rule_context(session, case_id, round_number=round_number or 0)
    except Exception:  # noqa: BLE001 - a case with nothing parsed has no figures
        return []

    asked = tuple(signal.statement for signal in (*raised, *raised.immaterial))
    found = enquiry.picture(ctx, already_asked=asked)
    return enquiry.to_signals(
        await enquiry.ask(llm, case_ref=case_ref, found=found, period=enquiry.period_of(ctx))
    )


# ------------------------------------------------------------------ the work
async def investigate(
    session: AsyncSession,
    case_id: uuid.UUID,
    round_number: int | None,
    llm: LLMService,
    *,
    regulation: RegulationSource | None = None,
    actor: str = "Auditor",
    deposits_read: bool = False,
) -> tuple[S.InvestigationView | None, str | None]:
    """Opens every question the arithmetic raises, then works what it can.

    ``deposits_read`` says the round already read the bank deposits before its
    checks, so the pass does not read them a second time.
    """
    snapshot = await case_context.build(session, case_id, round_number=round_number)
    if snapshot is None or snapshot.round is None:
        return None, "There is no completed round to investigate."

    round_ = await session.get(InvestigationRound, snapshot.round.round_id)
    if round_ is None:
        return None, "There is no completed round to investigate."

    # What this business does, before anything is asked about it. The profile
    # is the premise a description-derived observation stands on, and building
    # it first is what lets the same pass both raise those observations and
    # show the auditor what they were drawn against.
    progress.step(case_id, "profile", "Working out what this business does")
    profile = await business_service.build(session, case_id=case_id, context=snapshot, llm=llm)

    # Committed before anything below starts, and not as tidiness. The
    # regulatory pass reads this profile back out of the database rather than
    # re-deriving it - `app.ai.sweep._trades_in` - and it is about to run on a
    # session of its own, which cannot see a row still sitting in this one's
    # transaction. An uncommitted profile here is a sweep screening every
    # article against a taxpayer it has been told nothing about.
    await session.commit()

    # Then the three passes that read rather than measure. None of them depends
    # on the other two: the corpus is worked against the file, the credit side
    # of the bank statement is read once per distinct wording, and the purchase
    # descriptions are classified. They ran one after another for no better
    # reason than that they were written one after another, and on a real case
    # that was eight minutes of regulatory screening followed by two more of
    # reading - ten minutes of wall clock for what is almost entirely waiting
    # on a model to answer.
    #
    # The label names all three because one step now covers all three, and
    # `progress.seconds` attributes a phase's whole duration to its key: three
    # keys starting at the same moment would report two of them as having taken
    # no time, which is a worse answer than one honest number.
    passes = [(run, label) for run, label in _APART if not (deposits_read and run is _receipts_pass)]
    named = [label for _, label in passes]
    progress.step(
        case_id,
        "reading",
        "Reading " + (f"{', '.join(named[:-1])} and {named[-1]}" if len(named) > 1 else named[0]),
    )
    await asyncio.gather(*(_apart(case_id, llm, run) for run, _ in passes))

    # Then read the registers against it. This is the only source that can
    # raise a question on a file where every deterministic check passes, and it
    # refuses to run rather than sweep without a premise.
    progress.step(case_id, "descriptions", "Reading the registers for what no check looks for")
    found = await discovery.sweep(
        session,
        case_id=case_id,
        case_number=snapshot.case.case_number,
        profile=profile,
        llm=llm,
    )

    signals = await signals_for(session, case_id, round_number)
    signals.extend(discovery.to_signals(found))

    # And the case as a whole. Every source above needs somebody to have
    # written the question first - a rule, a bridge, an article, a description
    # worth reading. This is the investigator reading the whole case and
    # exploring it with the platform's own measurements: who the money came
    # from and went to, whether it stays, what the documents imply together.
    # Its figures are all Python's; what it reports opens questions that go
    # through the same gate as every other.
    #
    # It runs last and is told what has already been raised, so a question a
    # rule or a bridge already opened is built on rather than asked again under
    # a vaguer name. Where it could not report, the round falls back to the
    # narrower enquiry it replaced: why the totals sit where they do.
    progress.step(case_id, "totals", "Investigating the case as a whole")
    investigated = await case_investigation.run(
        session,
        case_id=case_id,
        round_=round_,
        context=snapshot,
        raised=signals,
        llm=llm,
        regulation=regulation,
    )
    signals.extend(investigated.signals)
    if not investigated.reported:
        signals.extend(
            await _enquire(session, case_id, round_number, snapshot.case.case_number, signals, llm)
        )

    progress.step(case_id, "questions", "Opening a question for each thing raised, and working it")
    outcome = await coordinator.run(
        session,
        case_id=case_id,
        round_=round_,
        context=snapshot,
        signals=signals,
        llm=llm,
        regulation=regulation or null_source(),
        actor=actor,
    )

    from .service import record_event

    # The sweep's own refusal is worth as much as the coordinator's: a pass
    # that read no descriptions and one that read them and found nothing look
    # identical on a screen, and only one of them means the register is clean.
    #
    # Carried on the event rather than only on this response. It used to be set
    # on the returned panel alone, so the one thing a pass said about what it
    # could not do vanished the moment the screen refreshed - and now that the
    # round runs the pass, there is no response for an auditor to read at all.
    #
    # The two counts beside it are the same argument. A round that raised
    # eleven signals and opened eight questions has made a judgement about the
    # other three, and an auditor who cannot see that it was made cannot
    # disagree with it.
    held = (
        f"{len(signals.immaterial)} signal(s) fell below the materiality threshold of "
        f"SAR {signals.threshold:,} and were not opened as questions."
        if signals.immaterial and signals.threshold is not None
        else ""
    )
    note = " ".join(
        part
        for part in (
            outcome.note or (outcome.run.error or ""),
            investigated.note,
            found.reason,
            found.limitations(),
            held,
        )
        if part
    ).strip()

    await record_event(
        session,
        case_id=case_id,
        round_number=round_.round_number,
        event_type=EventType.INVESTIGATION_RUN,
        title=(f"Investigation opened {len(outcome.opened)} question(s) and worked {len(outcome.worked)}"),
        detail={
            "status": outcome.run.status.value,
            "signals": len(signals),
            "signals_immaterial": len(signals.immaterial),
            "read_from_descriptions": len(found.observations),
            "crowded_out_of_the_reading": found.crowded_out,
            "opened": len(outcome.opened),
            "worked": len(outcome.worked),
            "stand_in": outcome.run.stand_in,
            "note": note,
        },
        actor=actor,
    )
    # Committed rather than flushed. Everything this round was going to write
    # is written by here, and the caller has a response to build and a status
    # to advance before its own commit - both of which are work that can fail,
    # and neither of which is a reason to lose the questions this just opened.
    await session.commit()

    panel = await view(session, case_id, round_number)
    panel.note = note
    return panel, None


async def raise_one(
    session: AsyncSession,
    case_id: uuid.UUID,
    round_number: int | None,
    payload: S.RaiseHypothesisBody,
) -> Hypothesis | None:
    """The auditor opening a question themselves, against no rule at all."""
    statement = payload.statement.strip()
    if not statement:
        return None

    round_ = None
    if round_number is not None:
        round_ = (
            await session.execute(
                select(InvestigationRound).where(
                    InvestigationRound.case_id == case_id,
                    InvestigationRound.round_number == round_number,
                )
            )
        ).scalar_one_or_none()

    signal = raised_by_auditor(
        statement=statement,
        needs=[DocumentKind(kind) for kind in payload.would_settle_it],
        key=f"auditor:{uuid.uuid4().hex[:12]}",
    )
    opened = await coordinator.open_from_signals(
        session, case_id=case_id, round_=round_, signals=[signal], actor=payload.actor
    )
    return opened[0] if opened else None


# ---------------------------------------------------------------- the decision
async def decide(
    session: AsyncSession,
    case_id: uuid.UUID,
    hypothesis_id: uuid.UUID,
    payload: S.HypothesisDecisionBody,
) -> tuple[Hypothesis | None, str]:
    """The auditor settling a question. The only caller that may.

    The gate still applies. An auditor may confirm something nothing tested -
    they often know what the file does not - but a move with no stated reason
    is refused whoever makes it, because a decision an auditor cannot account
    for six months later is not a decision anybody can defend.
    """
    record = await session.get(Hypothesis, hypothesis_id)
    if record is None or record.case_id != case_id:
        return None, "No such question on this case."

    verdict = advance(
        record,
        Move(
            payload.state,
            payload.reason,
            actor=payload.actor,
            # The one place in the codebase this is set.
            by_auditor=True,
        ),
    )
    if not verdict.allowed:
        await session.flush()
        return record, verdict.reason

    if payload.state is HypothesisState.CONFIRMED:
        await _confirm(session, record, payload)
    elif payload.state is HypothesisState.DISMISSED:
        await _withdraw(session, record)

    from .enums import EventType
    from .service import record_event

    # A question a person settled. The engine's own moves are on the hypothesis
    # itself; this is the one an auditor made, and the reason they gave for it.
    await record_event(
        session,
        case_id=case_id,
        round_number=record.opened_round,
        event_type=EventType.HYPOTHESIS_DECIDED,
        title=f"Question {payload.state.value.lower()}: {record.statement[:120]}",
        detail={"state": payload.state.value, "reason": payload.reason},
        actor=payload.actor or "Auditor",
    )

    await session.flush()
    return record, verdict.reason


async def _withdraw(session: AsyncSession, record: Hypothesis) -> None:
    """Takes back the finding a confirmation wrote, when the auditor dismisses it after.

    The latest decision wins, as it does on an issue. A question confirmed and
    then dismissed left its finding behind - in the count, in the Findings
    section and in the report - while the question itself read "dismissed".
    Confirming it again writes the finding afresh.
    """
    from sqlalchemy import delete

    await session.execute(
        delete(Finding).where(
            Finding.hypothesis_id == record.id,
            Finding.origin == FindingOrigin.INVESTIGATION_CONFIRMED,
        )
    )


async def _confirm(
    session: AsyncSession, record: Hypothesis, payload: S.HypothesisDecisionBody
) -> Finding | None:
    """Writes the finding a confirmed hypothesis produces.

    Its own origin, because what stands behind it differs in kind from a
    confirmed flag: a rule firing on a population has a measured figure and a
    denominator, and an investigation that survived a test and a challenge has
    a tested explanation. Presenting the second as the first would overstate
    what the report can show.

    Idempotent on the hypothesis: confirming twice does not write two findings,
    because the second would be the same conclusion counted again in the
    assessment.
    """
    existing = await session.scalar(
        select(func.count()).select_from(Finding).where(Finding.hypothesis_id == record.id)
    )
    if existing:
        return None

    finding = Finding(
        case_id=record.case_id,
        hypothesis_id=record.id,
        flag_id=None,
        decision_id=None,
        origin=FindingOrigin.INVESTIGATION_CONFIRMED,
        status=FindingStatus.CONFIRMED,
        round_number=record.opened_round,
        title=(record.statement or record.signal_statement)[:200],
        statement=record.statement or record.signal_statement,
        rationale=payload.reason,
        amount=record.amount_at_stake,
        # No VAT impact: what the hypothesis put at stake is what the signal
        # measured, and calling that a VAT assessment would be the engine
        # deciding the number. The auditor sets it on the finding.
        vat_impact=None,
        supporting_evidence=[str(ref) for ref in (record.signal_refs or [])],
        created_by=payload.actor,
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
    )
    session.add(finding)
    return finding


__all__ = ["decide", "investigate", "raise_one", "signals_for", "view"]
