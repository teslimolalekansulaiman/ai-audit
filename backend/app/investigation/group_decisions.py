"""Recording what an auditor decided about a population, and asking for it.

Three decisions, and the third is the one with a consequence outside this
module. Confirming a finding and disregarding a group are recorded and read
back; requesting information has to become a request the taxpayer actually
receives, and that request already has a home.

**One row, and therefore one state.** The request lives in the central evidence
plan - the same table the round's own proposals live in, consolidated by the
same pass, approved through the same route - and the group decision points at
it. Nothing about the request is copied here. A copy would be a second approval
state, and the two would disagree the first time either screen approved
anything, which is precisely what the brief asks to avoid.

**And the request is scoped to what the auditor selected.** A group of eighteen
where they excluded one asks about seventeen, by reference, so the letter names
the transactions the decision covered rather than the population it came from.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..domain.documents import DocumentKind
from . import group_store
from . import schemas as S
from .citing import schedule_article
from .enums import EventType, GroupDecision, Priority
from .models import EvidenceRecommendation, ReadingGroupDecision
from .reading_groups import Group


class NoRoundYet(RuntimeError):
    """Raised where a request is asked for on a case that has had no round.

    Its own type so the route can answer with something an auditor can act on
    rather than a five-hundred: the state is ordinary and the remedy is one
    button away.
    """


async def decide(
    session: AsyncSession,
    case_id: uuid.UUID,
    question: str,
    group: Group,
    *,
    decision: GroupDecision,
    note: str = "",
    actor: str = "",
    document_kind: DocumentKind | None = None,
    rule_number: str = "",
) -> tuple[ReadingGroupDecision, EvidenceRecommendation | None]:
    """Records the decision, and raises the request where it asks for one.

    The rows it covers are the ones still selected: a group of eighteen where
    the auditor excluded one is a decision about seventeen, and freezing all
    eighteen would have the letter name a transaction they took out.
    """
    from .service import record_event

    members = [m.row_id for m in group.selected if m.row_id is not None]
    recommendation: EvidenceRecommendation | None = None

    if decision is GroupDecision.REQUEST_INFORMATION:
        recommendation = await _request(
            session,
            case_id,
            question=question,
            group=group,
            note=note,
            actor=actor,
            document_kind=document_kind,
            rule_number=rule_number,
        )
        if recommendation is None:
            # Nothing is recorded. A decision saying "information requested"
            # with no request behind it is worse than a refusal: the auditor
            # believes they have asked, the taxpayer is never written to, and
            # the screen agrees with them.
            #
            # The cause is always the same one, and it is a state rather than a
            # fault: an evidence request belongs to a round, and this case has
            # not had one. Said out loud so the auditor knows what to do.
            raise NoRoundYet(
                "An evidence request belongs to an investigation round, and this case has not "
                "had one yet. Run a round, and the request will join the plan with the rest. "
                "Nothing has been recorded."
            )

    held = await group_store.decide(
        session,
        case_id,
        question,
        group.key,
        decision=decision,
        members=members,
        note=note,
        actor=actor,
        recommendation_id=recommendation.id if recommendation is not None else None,
    )

    await record_event(
        session,
        case_id=case_id,
        event_type=EventType.RECOMMENDATION_EDITED
        if decision is GroupDecision.REQUEST_INFORMATION
        else EventType.EXCEPTION_DECIDED,
        title=f"{_TITLES[decision]}: {group.label}",
        detail={
            "question": question,
            "group": group.key,
            "decision": decision.value,
            # The three counts the brief asks to be traceable, on the timeline
            # as well as on the row: identified, selected, excluded.
            "identified": str(group.total),
            "selected": str(len(group.selected)),
            "excluded": str(len(group.excluded)),
            "note": note,
        },
        actor=actor or "Auditor",
    )
    return held, recommendation


_TITLES: dict[GroupDecision, str] = {
    GroupDecision.CONFIRM_FINDING: "Finding confirmed",
    GroupDecision.REQUEST_INFORMATION: "Information requested",
    GroupDecision.DISREGARD: "Disregarded",
}

#: What answering would settle, per decision. Stated rather than left to the
#: auditor to type, because it is the same sentence every time and the one an
#: evidence plan needs in order to consolidate two asks into one.
_PROVES = (
    "what each of these transactions actually was, so the classification can be "
    "settled on the evidence rather than on the description"
)


async def _request(
    session: AsyncSession,
    case_id: uuid.UUID,
    *,
    question: str,
    group: Group,
    note: str,
    actor: str,
    document_kind: DocumentKind | None,
    rule_number: str,
) -> EvidenceRecommendation | None:
    """One evidence request in the central plan, scoped to the selected rows.

    Replaces the one this group raised before, where it raised one. An auditor
    who asks again after excluding two more rows means the narrower request, and
    leaving the first standing would send two letters about one population.
    """
    from .service import create_recommendation, delete_recommendation

    held = await group_store.decisions_for(session, case_id, question)
    previous = held.get(group.key)
    if previous is not None and previous.recommendation_id is not None:
        await delete_recommendation(session, previous.recommendation_id)

    scope = _scope_note(group, rule_number, note)
    created = await create_recommendation(
        session,
        case_id,
        S.RecommendationCreate(
            document_kind=document_kind or _default_kind(question),
            proves=_PROVES,
            priority=Priority.MEDIUM,
            scope_note=scope,
            sample_references=[m.reference for m in group.selected if m.reference],
            auditor_comment=note,
        ),
    )
    if created is not None:
        # Where it came from, so the plan's consolidation and the report can
        # trace a request back to the population it was raised over.
        created.scope = {
            **(created.scope or {}),
            "reading_question": question,
            "reading_group": group.key,
            "reading_group_label": group.label,
            "rule": rule_number,
            "citation": group.citation,
            "identified": group.total,
            "selected": len(group.selected),
            "excluded": len(group.excluded),
        }
        await session.flush()
    return created


def _scope_note(group: Group, rule_number: str, note: str) -> str:
    """What the request is about, in one line the taxpayer reads too.

    The letter prints it under the document it asks for, so it names the
    population and the article it falls under - never the rule. It used to open
    "Rule 15, ...", which put a line of the audit's working schedule into a
    letter to the taxpayer in place of the provision of the law. The
    population's own citation where it has one, being the narrower; the
    article the schedule records against its rule where it does not; nothing
    where neither is recorded.
    """
    counted = (
        f"{len(group.selected)} of {group.total} transaction(s)"
        if group.excluded
        else f"{group.total} transaction(s)"
    )
    said = f"{group.label}: {counted}"
    cited = group.citation or schedule_article(rule_number)
    if cited:
        said += f" ({cited})"
    return f"{said}. {note}".strip()


def _default_kind(question: str) -> DocumentKind:
    """What settles a population of this question, where the caller names none.

    A purchase is settled by its invoice and a bank receipt by the statement's
    own evidence of what it was. Neither is a guess about the taxpayer - it is
    which document answers the question being asked.
    """
    from .counterparty import COUNTERPARTY_QUESTION_KEY
    from .questions import RECEIPT_QUESTION_KEY

    if question in (RECEIPT_QUESTION_KEY, COUNTERPARTY_QUESTION_KEY):
        return DocumentKind.PAYMENT_EVIDENCE
    return DocumentKind.PURCHASE_INVOICE


async def state_of(session: AsyncSession, case_id: uuid.UUID, question: str) -> dict[str, dict]:
    """What has been decided about each group, with the request's own state.

    The request's status is **read from the recommendation**, never stored here.
    That is the whole of the synchronisation: approve it in the central plan and
    this reads approved; raise it here and the plan holds the same row. Two
    copies would be two states, and they would disagree the first time either
    screen touched one.
    """
    held = await group_store.decisions_for(session, case_id, question)
    found: dict[str, dict] = {}
    for key, row in held.items():
        request = (
            await session.get(EvidenceRecommendation, row.recommendation_id)
            if row.recommendation_id is not None
            else None
        )
        found[key] = {
            "decision": row.decision.value,
            "note": row.note,
            "actor": row.actor,
            "decided_at": row.decided_at.isoformat() if row.decided_at else "",
            "members": list(row.members or []),
            "recommendation_id": str(row.recommendation_id) if row.recommendation_id else "",
            "request_status": request.status.value if request is not None else "",
            # A request the auditor deleted from the central plan. Shown as
            # withdrawn rather than as nothing, because the decision that raised
            # it still stands and somebody should see the two disagree.
            "request_withdrawn": bool(row.recommendation_id and request is None),
        }
    return found


__all__ = ["NoRoundYet", "decide", "state_of"]


async def reflect_in_findings(
    session: AsyncSession,
    case_id: uuid.UUID,
    question: str,
    group: Group,
    *,
    decision: GroupDecision,
    rule_title: str,
    note: str = "",
    actor: str = "",
) -> None:
    """Makes "confirm finding" on a group a finding, and withdraws it when that changes.

    Confirming a finding over a population used to be recorded here and read by
    nothing - not the Findings section, not the issues, not the report - so an
    auditor who confirmed seventeen catering lines under Article 50 saw no
    finding anywhere. The decision now writes one, over the rows still selected,
    naming the group as the check it came from so the register files it under
    the cause the group belongs to.

    The tax on the rows is carried only where the question is Article 50's,
    because there the tax on the line *is* what the provision disallows. On any
    other question what is at stake is not the line's tax, and inventing a
    figure would be the model-free arithmetic rule 3 asks for done wrongly; the
    finding states the amount and the auditor adds the impact.

    A later decision other than "confirm" withdraws the finding this wrote,
    unless the auditor has since edited it - then it is theirs, and stays.
    """
    from . import register, service
    from .enums import FindingOrigin, FindingStatus
    from .models import Finding

    check = register.group_check(question, group.key)
    existing = await session.scalar(
        select(Finding).where(Finding.case_id == case_id, Finding.source_check == check)
    )
    if decision is not GroupDecision.CONFIRM_FINDING:
        if (
            existing is not None
            and existing.origin is FindingOrigin.AUDITOR_ADDED
            and not existing.auditor_edited
        ):
            await session.delete(existing)
            await session.flush()
        return

    article_50 = question in register.ARTICLE_50_CAUSE
    selected = group.selected
    references = [member.reference for member in selected if member.reference]
    statement = f"{len(selected)} transaction(s) under {group.label}: SAR {group.amount:,.2f} before VAT" + (
        f", carrying SAR {group.tax:,.2f} of input VAT." if article_50 else "."
    )
    if existing is not None:
        existing.status = FindingStatus.CONFIRMED
        if not existing.auditor_edited:
            existing.statement = statement
            existing.amount = group.amount
            existing.vat_impact = group.tax if article_50 else existing.vat_impact
            existing.supporting_evidence = references[:40]
        await session.flush()
        return
    await service.create_finding(
        session,
        case_id,
        S.FindingCreate(
            title=f"{rule_title}: {group.label}"[:300],
            statement=statement,
            status=FindingStatus.CONFIRMED,
            rationale=note or "Confirmed as a finding on the readings screen.",
            amount=group.amount,
            vat_impact=group.tax if article_50 else None,
            regulatory_reference=group.citation or "",
            supporting_evidence=references[:40],
            check_code=check,
            created_by=actor or "Auditor",
        ),
    )
