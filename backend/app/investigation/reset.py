"""Clearing a case's analysis so it can be investigated again from scratch.

What this removes is everything the platform concluded: the rounds, the flags
they raised, the findings drawn from those flags, the outcome, the report, the
requests made of the taxpayer and the model's own runs and answers.

What it keeps is everything the taxpayer supplied and everything a person did
about it - the attached workbooks, which sheet each was taken to be, the parsed
rows, the correspondence the auditor actually sent, the findings the auditor
wrote themselves, and the case's status history. Deleting those would mean
re-uploading the pack to re-run an analysis, and would erase a record of who
changed what, which is not a thing an audit platform should offer to do
casually.

The two are separable because the parsed pack is derived from the files and the
analysis is derived from the pack: throwing away the second leaves the first
intact and a new round rebuilds from it.
"""

import uuid
from dataclasses import dataclass

from sqlalchemy import and_, delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..domain.status import CaseStatus
from ..models import AuditCase, CaseStatusEvent
from .enums import CorrespondenceOrigin, CorrespondenceStatus, FindingOrigin
from .models import (
    AgentFinding,
    AuditFlag,
    CaseProbe,
    ChatMessage,
    Correspondence,
    Finding,
    InvestigationEvent,
    InvestigationOutcome,
    InvestigationRound,
    SpecException,
    TaxpayerRequest,
)

#: Deleted in this order, and only these. Everything else that belongs to the
#: analysis hangs off one of them by a cascading foreign key - flags carry their
#: findings and citations, rounds carry their rule results and reconciliations -
#: so naming the parents is both shorter and harder to get wrong than listing
#: forty tables and discovering later that one was missed.
_CLEARED = (
    # Named ahead of the flags that would cascade to it, because not all of it
    # cascades: a finding the auditor wrote has no flag to hang off.
    Finding,
    InvestigationRound,
    AuditFlag,
    InvestigationOutcome,
    TaxpayerRequest,
    Correspondence,
    ChatMessage,
    InvestigationEvent,
    CaseProbe,
    SpecException,
    AgentFinding,
)

#: Rows that survive a reset even though their table is cleared - given here as
#: the predicate for the rows that do *not* survive.
#:
#: One entry so far, and it is the distinction this whole module is about. A
#: composed draft is a conclusion: the platform wrote it from the items an
#: analysis produced, and re-running the analysis produces it again. An email
#: the auditor sent is not - it went to the taxpayer, they have it, and no
#: amount of re-analysis un-sends it. Clearing the case's own workings must not
#: erase what a person did outside the platform.
#:
#: So the send date decides, not the wording's author. A draft composed here,
#: edited by the auditor and then sent keeps its COMPOSED origin, because that
#: is where the words came from - and deleting it on a reset would un-file a
#: letter the taxpayer is holding.
_KEPT: dict[type, object] = {
    Correspondence: and_(
        Correspondence.origin == CorrespondenceOrigin.COMPOSED,
        Correspondence.status != CorrespondenceStatus.SENT,
    ),
    # The same distinction, in the findings table. A finding confirmed from a
    # flag is a conclusion about an analysis that is being thrown away, and it
    # goes with it. One the auditor wrote themselves came from the audit and
    # not from the engine, and re-running the engine will never produce it
    # again - clearing the platform's workings must not erase their work.
    Finding: Finding.origin == FindingOrigin.SYSTEM_CONFIRMED,
}

#: Where a cleared case sits. The pack is still attached, so the case is back at
#: the point where the documents are in and nothing has been concluded from them.
_STATUS_AFTER_RESET = CaseStatus.DOCUMENTS_RECEIVED_ANALYSIS


@dataclass(frozen=True, slots=True)
class ResetSummary:
    """What was removed, so the auditor is told rather than left to assume."""

    rounds: int
    flags: int
    findings_cleared: bool

    def as_dict(self) -> dict[str, object]:
        return {
            "rounds": self.rounds,
            "flags": self.flags,
            "findings_cleared": self.findings_cleared,
        }


async def clear_analysis(session: AsyncSession, case: AuditCase) -> ResetSummary:
    """Removes every conclusion drawn about this case, keeping the pack.

    Counted before deleting: the auditor is told what was discarded, and a
    reset that removed nothing should say so rather than imply it worked.
    """
    rounds = (
        await session.execute(
            select(func.count()).select_from(InvestigationRound).where(InvestigationRound.case_id == case.id)
        )
    ).scalar_one()
    flags = (
        await session.execute(select(func.count()).select_from(AuditFlag).where(AuditFlag.case_id == case.id))
    ).scalar_one()

    for model in _CLEARED:
        statement = delete(model).where(model.case_id == case.id)
        kept = _KEPT.get(model)
        if kept is not None:
            statement = statement.where(kept)
        await session.execute(statement)

    # Recorded rather than done quietly. Clearing an analysis is a real act in
    # the life of a case, and the status trail is where the case says what
    # happened to it - a reset that left no trace would make the round numbering
    # restart with nothing explaining why.
    if case.status is not _STATUS_AFTER_RESET:
        session.add(
            CaseStatusEvent(
                case_id=case.id,
                from_status=case.status,
                to_status=_STATUS_AFTER_RESET,
                changed_at=func.now(),
                note="Analysis cleared. The attached documents were kept.",
            )
        )
        case.status = _STATUS_AFTER_RESET

    # And on the investigation's own timeline, which is where somebody
    # reconstructing the case looks. The status trail above records that the
    # case moved backwards; this records why the round numbering restarts, and
    # the two are read on different screens.
    from .enums import EventType
    from .service import record_event

    await record_event(
        session,
        case_id=case.id,
        round_number=None,
        event_type=EventType.ANALYSIS_CLEARED,
        title=f"Analysis cleared: {rounds} round(s) and {flags} flag(s) discarded",
        detail={
            "rounds": rounds,
            "flags": flags,
            "kept": "the attached documents, and every letter that was sent",
        },
    )

    await session.flush()
    return ResetSummary(rounds=int(rounds), flags=int(flags), findings_cleared=bool(flags))


async def reset_case_id(session: AsyncSession, case_id: uuid.UUID) -> ResetSummary | None:
    """Clears the analysis for a case, or ``None`` when there is no such case."""
    case = await session.get(AuditCase, case_id)
    if case is None:
        return None
    return await clear_analysis(session, case)
