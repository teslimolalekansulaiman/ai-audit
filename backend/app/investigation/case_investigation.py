"""Running the investigator over a round, and opening what it found.

The orchestration half of :mod:`app.ai.case_investigator`: the brief it starts
from, the run it is recorded on, and the questions its report opens.

    brief       the case as Python counted it, built by :mod:`.case_brief`
    explore     the investigator's looks, each one a recorded tool call
    report      kept whole on the run - summary, framing facts, requests and
                what the guard withheld - and each hypothesis becomes a signal
    relate      each relationship it proposed is filed for the auditor to
                confirm, where the case does not already measure it

A hypothesis opens at PROPOSED, like every other question. From there it meets
the coordinator: an explanation committed to a direction before its probe
runs, a challenger given only the claim and the evidence, and an auditor. The
investigator raising it is a reason to look and nothing more.

Where the investigator could not report - a model that would not follow the
protocol, or one that failed outright - the round falls back to asking why the
totals sit where they do, which is the narrower enquiry this replaced. Where
no model is configured at all neither runs, and the run says so.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from ..ai import case_investigator, prompts
from ..ai.case_investigator import NATURE_LABELS, Inquiry, Lead
from ..ai.context import CaseContext
from ..ai.regulation import RegulationSource, null_source
from ..ai.tools import ToolContext
from ..llm import LLMService, ModelRole
from . import case_brief, return_evidence
from . import relationships as relationships_module
from .enums import AgentRunStatus, Severity, SignalOrigin
from .models import AgentRun, InvestigationRound
from .orchestrator import build_rule_context
from .signals import Signal, same_figure


@dataclass(slots=True)
class Outcome:
    """What one investigation opened, and what the round should say about it."""

    signals: list[Signal] = field(default_factory=list)
    #: Whether a report came back. False sends the round to the narrower
    #: enquiry, which costs nothing where the stand-in answers both.
    reported: bool = False
    stand_in: bool = False
    note: str = ""


async def run(
    session: AsyncSession,
    *,
    case_id: uuid.UUID,
    round_: InvestigationRound,
    context: CaseContext,
    raised: list[Signal],
    llm: LLMService,
    regulation: RegulationSource | None = None,
) -> Outcome:
    """Investigates the case as a whole. Never raises: the round goes on without it."""
    try:
        rules = await build_rule_context(session, case_id, round_number=round_.round_number)
    except Exception:  # noqa: BLE001 - a case with nothing parsed has nothing to explore
        return Outcome(note="")

    asked = [signal.statement for signal in raised] + [
        signal.statement for signal in getattr(raised, "immaterial", [])
    ]
    brief = await case_brief.build(
        session, case_id, round_=round_, context=context, rules=rules, raised=asked
    )
    if not brief.usable:
        return Outcome(note="")

    record = AgentRun(
        case_id=case_id,
        round_id=round_.id,
        round_number=round_.round_number,
        status=AgentRunStatus.RUNNING,
        model=llm.model_for(ModelRole.AUDIT_REASONING).model,
        adapter=llm.adapter_name,
        prompt_versions={case_investigator.AGENT: prompts.CASE_INVESTIGATION.version},
    )
    session.add(record)
    await session.flush()

    tools = ToolContext(
        session=session,
        case_id=case_id,
        round_id=round_.id,
        round_number=round_.round_number,
        regulation=regulation or null_source(),
        asking="case investigator",
    )
    try:
        inquiry = await case_investigator.investigate(
            llm,
            tools,
            context=context,
            brief=brief.text,
            case_ref=context.case.case_number,
            round_number=round_.round_number,
            candidates=brief.candidates,
            populations=brief.populations,
        )
    except Exception as error:  # noqa: BLE001 - recorded on the run, not swallowed
        inquiry = Inquiry(declined=f"{type(error).__name__}: {error}")

    # The documents the return's lines call for, weighed - or said not to be.
    await return_evidence.weigh(
        session,
        round_,
        inquiry.weighing if inquiry.reported else None,
        unweighed=_unweighed(inquiry),
    )

    record.tool_calls = [look.as_dict() for look in inquiry.looks]
    record.report = {**inquiry.as_dict(), "relationships": await _relate(session, case_id, inquiry)}
    record.anomalies_considered = len(asked)
    record.hypotheses = len(inquiry.leads)
    record.stand_in = inquiry.stand_in
    record.status = AgentRunStatus.COMPLETED if inquiry.reported else AgentRunStatus.FAILED
    record.error = inquiry.declined or None
    record.finished_at = datetime.now(UTC)
    await session.flush()

    return Outcome(
        signals=to_signals(
            inquiry,
            already=case_investigator.already(asked),
            raised=[*raised, *getattr(raised, "immaterial", [])],
        ),
        reported=inquiry.reported,
        stand_in=inquiry.stand_in,
        note=_note(inquiry),
    )


async def _relate(session: AsyncSession, case_id: uuid.UUID, inquiry: Inquiry) -> list[dict]:
    """Each relationship the investigator proposed, filed for the auditor - or found already filed.

    Filed as a proposal and never as a confirmation: the comparison is the
    investigator's reasoning, and it counts once the auditor agrees the two
    sides belong together. One the case already measures is not filed again,
    whatever it is called, and one the auditor set aside stays set aside.
    """
    filed: list[dict] = []
    for relationship in inquiry.relationships:
        record, new = await relationships_module.file_proposed(
            session, case_id, relationship.probe, asking="case investigator"
        )
        filed.append({**relationship.as_dict(), "key": record.key, "state": record.status.value, "new": new})
    return filed


def to_signals(
    inquiry: Inquiry, *, already: frozenset[str] = frozenset(), raised: Sequence[Signal] = ()
) -> list[Signal]:
    """One signal per hypothesis the report carried, less any already raised.

    Already raised in words, or by its figure. A hypothesis whose amount at
    stake is the figure a rule or a comparison already put on the case - to the
    riyal, the test the signals put to each other - is that question again in
    the investigator's words, and an auditor would read the same difference
    twice. It is not opened. Its reasoning joins the question already raised
    instead: the evidence, the explanations that would also fit and what would
    tell them apart are worth as much beside a measured figure as beside a
    reasoned one.

    The amount is the figure the investigator named as at stake, and only
    where a look returned it; otherwise none. The structured record of what it
    found travels whole under ``investigated``, so the question shows the
    evidence it was raised on, the explanations that would also fit, and what
    would tell them apart - the three things that make it arguable.
    """
    looks = {look.ref: look for look in inquiry.looks}
    out: list[Signal] = []
    for lead in inquiry.leads:
        if case_investigator.raised(lead.title, already) or case_investigator.raised(lead.statement, already):
            continue
        restated = next((signal for signal in raised if same_figure(signal.amount, lead.at_stake)), None)
        if restated is not None:
            restated.detail.setdefault("investigated", _investigated(lead, looks))
            continue
        out.append(
            Signal(
                origin=SignalOrigin.CASE_INVESTIGATION,
                key=lead.key,
                statement=f"{lead.title}. {lead.statement}",
                severity=Severity.MEDIUM,
                amount=lead.at_stake,
                needs=lead.documents,
                detail={
                    "why": lead.statement,
                    "nature": NATURE_LABELS[lead.nature],
                    "would_settle_it": lead.would_settle_it,
                    "alternatives": " / ".join(lead.alternatives),
                    "raised_by": "the investigator, exploring the case with the platform's own measurements",
                    "investigated": _investigated(lead, looks),
                },
            )
        )
    return out


def _investigated(lead: Lead, looks: dict) -> dict:
    cited = [ref for ref, _ in lead.evidence if ref in looks]
    return {
        **lead.as_dict(),
        "looks": [
            {
                "ref": ref,
                "tool": looks[ref].tool,
                "arguments": dict(looks[ref].arguments),
                "why": looks[ref].why,
            }
            for ref in dict.fromkeys(cited)
        ],
    }


def _unweighed(inquiry: Inquiry) -> str:
    """Why the documents the return calls for stand as the platform proposed them."""
    if inquiry.stand_in:
        return (
            "Not weighed by the investigation: no model is configured, so these are the documents "
            "the return's lines call for, as the platform proposed them."
        )
    if inquiry.declined:
        return f"Not weighed by the investigation, which did not report: {inquiry.declined}"
    return ""


def _note(inquiry: Inquiry) -> str:
    """What the round should say about the investigation, where it says anything."""
    if inquiry.stand_in:
        return ""
    if inquiry.declined:
        return f"The investigator did not report: {inquiry.declined}"
    if inquiry.withheld:
        return inquiry.withheld_because
    return ""
