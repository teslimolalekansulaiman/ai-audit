"""The Investigation Outcome: the bridge between analysis and reporting.

The outcome consolidates where the investigation actually landed, which is not
the same as the list of flags ever raised. A flag opened in round 1 and
resolved in round 2 belongs under resolved issues, not under findings, and the
audit report is built from this consolidated position rather than from the
analysis directly.

Finalizing is an explicit auditor act. The checks below inform that act - they
warn, they do not decide. An auditor may professionally conclude an audit while
evidence is still outstanding, and the platform records that they did so rather
than preventing it.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..domain.money import MaterialityPolicy, quantise
from ..models import CaseDocument
from ..rules.rulebook import blocking_severities
from . import citing, service, stages
from . import schemas as S
from .enums import (
    FINDING_STATUS_LABELS,
    NON_RESPONSE_TREATMENT_LABELS,
    PENALTY_LIMB_LABELS,
    PENALTY_POSITION_LABELS,
    AuditorDecision,
    EventType,
    EvidenceStatus,
    ExceptionStatus,
    FindingStatus,
    FlagStatus,
    IssueOutcome,
    OutcomeStatus,
    ReconciliationStatus,
    RequestStatus,
    Severity,
)
from .models import (
    AuditFlag,
    Dataset,
    Finding,
    FlagDecision,
    FlagState,
    InvestigationOutcome,
    InvestigationRound,
    RequestItem,
    SpecException,
    TaxpayerRequest,
)

#: Severities that warrant a warning if still open at finalization.
_ESCALATED = (Severity.CRITICAL, Severity.HIGH)

STATUS_LABELS = {
    OutcomeStatus.IN_PROGRESS: "Investigation in progress",
    OutcomeStatus.READY_FOR_FINALIZATION: "Ready for auditor finalization",
    OutcomeStatus.FINALIZED: "Investigation finalized",
    OutcomeStatus.SUPERSEDED: "Superseded by a later version",
}

#: Decisions that leave an issue settled without becoming a finding.
_RESOLVING = (
    AuditorDecision.ACCEPT_EXPLANATION,
    AuditorDecision.RESOLVE,
    AuditorDecision.NOT_APPLICABLE,
    AuditorDecision.CLOSE_WITHOUT_FINDING,
)


async def current_outcome(session: AsyncSession, case_id: uuid.UUID) -> InvestigationOutcome | None:
    """The live finalized outcome, if the investigation has not been reopened."""
    return await session.scalar(
        select(InvestigationOutcome)
        .where(
            InvestigationOutcome.case_id == case_id,
            InvestigationOutcome.status == OutcomeStatus.FINALIZED,
        )
        .order_by(InvestigationOutcome.version.desc())
        .limit(1)
    )


async def _history(session: AsyncSession, case_id: uuid.UUID) -> list[dict]:
    records = (
        await session.execute(
            select(InvestigationOutcome)
            .where(InvestigationOutcome.case_id == case_id)
            .order_by(InvestigationOutcome.version.desc())
        )
    ).scalars()
    return [
        {
            "version": r.version,
            "status": r.status.value,
            "round_number": r.round_number,
            "finalized_by": r.finalized_by,
            "finalized_at": r.finalized_at.isoformat() if r.finalized_at else None,
            "reopened_at": r.reopened_at.isoformat() if r.reopened_at else None,
            "reopened_reason": r.reopened_reason,
            "unresolved_count": len(r.unresolved or []),
            "findings": (r.snapshot or {}).get("finding_count", 0),
        }
        for r in records
    ]


async def findings_for(session: AsyncSession, case_id: uuid.UUID) -> list[S.FindingOut]:
    """Every finding on the case, with the flag code each traces back to.

    Outer-joined, because an auditor-added finding has no flag. An inner join
    here would drop exactly the findings the checks did not raise - the ones
    the auditor had to write themselves - and drop them silently, which is the
    worst way for a findings screen to be wrong.
    """
    rows = (
        await session.execute(
            select(Finding, AuditFlag.flag_code)
            .outerjoin(AuditFlag, AuditFlag.id == Finding.flag_id)
            .where(Finding.case_id == case_id)
            .order_by(Finding.created_at)
        )
    ).all()
    attachments = await service.finding_attachments_for(session, [f.id for f, _ in rows])

    # What each finding rests on, named by its article and never by the rule.
    # The check it came from is provenance - kept, and shown as that - and a
    # finding recorded before checks were named apart carries its code in the
    # related reference, where it is read as the check rather than printed as a
    # document. A finding with no citation of its own cites the article recorded
    # for its check or its issue, so one confirmed before a round established
    # the basis is not left citing nothing once it has.
    def _source(finding: Finding) -> str:
        if finding.source_check:
            return finding.source_check
        return finding.related_reference.strip() if citing.is_check_code(finding.related_reference) else ""

    cited = await citing.articles_for(
        session,
        case_id,
        [
            _source(f) or code or ""
            for f, code in rows
            if not f.regulatory_reference.strip() and (_source(f) or code)
        ],
    )
    return [
        S.FindingOut(
            id=f.id,
            flag_id=f.flag_id,
            flag_code=code or "",
            origin=f.origin,
            status=f.status,
            status_label=FINDING_STATUS_LABELS[f.status],
            round_number=f.round_number,
            title=f.title or code or "",
            statement=f.statement,
            rationale=f.rationale,
            category=f.category,
            period_from=f.period_from,
            period_to=f.period_to,
            related_reference="" if citing.is_check_code(f.related_reference) else f.related_reference,
            related_document_id=f.related_document_id,
            source_check=_source(f),
            amount=f.amount,
            vat_impact=f.vat_impact,
            regulatory_reference=f.regulatory_reference.strip() or cited.get(_source(f) or code or "", ""),
            regulation_version_id=f.regulation_version_id,
            regulation_article=f.regulation_article,
            supporting_evidence=list(f.supporting_evidence or []),
            attachments=attachments.get(f.id, []),
            auditor_comment=f.auditor_comment,
            auditor_edited=f.auditor_edited,
            created_by=f.created_by,
            updated_at=f.updated_at,
        )
        for f, code in rows
    ]


def _confirmed_impact(findings: list[S.FindingOut]) -> Decimal | None:
    """What has actually been concluded against the taxpayer, and nothing else.

    Only a CONFIRMED finding counts. A finding the auditor recorded as a
    potential issue carries a figure because they had one to hand, not because
    they concluded it, and summing the whole table would put that figure into a
    proposed assessment nobody made. None where nothing was quantified, which is
    a different answer from zero.
    """
    reportable = [
        f.vat_impact for f in findings if f.status is FindingStatus.CONFIRMED and f.vat_impact is not None
    ]
    if not reportable:
        return None
    return quantise(sum((abs(value) for value in reportable), start=Decimal(0)))


async def _investigation_performed(
    session: AsyncSession, case_id: uuid.UUID, rounds: int, *, planned: bool = False
) -> tuple[list[str], list[str]]:
    """What was reviewed, and the evidence it was reviewed against."""
    datasets = (
        await session.execute(
            select(Dataset.kind, func.count(Dataset.id), func.sum(Dataset.row_count))
            .join(CaseDocument, CaseDocument.id == Dataset.document_id)
            .where(CaseDocument.case_id == case_id)
            .group_by(Dataset.kind)
        )
    ).all()
    performed = [
        *(
            ["Planning performed: the VAT return assessed and the evidence it calls for proposed."]
            if planned
            else []
        ),
        f"{rounds} investigation round(s) executed over the data on file.",
    ]
    for kind, count, rows in sorted(datasets, key=lambda d: d[0].value):
        label = kind.value.replace("_", " ").title()
        detail = f"{rows:,} row(s)" if rows else f"{count} document(s)"
        performed.append(f"{label} reviewed - {detail}.")

    evidence = (
        await session.execute(
            select(CaseDocument.filename, RequestItem.description)
            .join(Dataset, Dataset.document_id == CaseDocument.id, isouter=True)
            .join(RequestItem, RequestItem.id.isnot(None), isouter=True)
            .where(CaseDocument.case_id == case_id)
            .distinct()
        )
    ).all()
    reviewed = sorted({name for name, _ in evidence if name})
    return performed, reviewed


async def _reconciliation_summary(
    session: AsyncSession, case_id: uuid.UUID, round_number: int
) -> list[S.ReconciliationSummaryRow]:
    view = await service.reconciliation_view(session, case_id, round_number)
    rows: list[S.ReconciliationSummaryRow] = []
    for item in view.reconciliations:
        rows.append(
            S.ReconciliationSummaryRow(
                kind=item.kind,
                label=item.label,
                declared=item.declared,
                reconstructed=item.reconstructed,
                unexplained=item.unexplained,
                # The engine's own verdict, and only a verdict. The residual
                # used to be read with None as nothing, which put a comparison
                # nobody could draw inside the tolerance.
                reconciles=item.status in _RECONCILED,
                status=item.status,
                blocked_by=item.blocked_by or "",
            )
        )
    return rows


#: The conclusions under which nothing is left open on a comparison.
_RECONCILED = frozenset({ReconciliationStatus.MATCHED, ReconciliationStatus.EXPLAINED})


async def _settled_flag_ids(session: AsyncSession, case_id: uuid.UUID) -> set[uuid.UUID]:
    """Flags the auditor has settled, by their most recent decision.

    A later decision replaces an earlier one, so only the last one counts -
    an issue reopened with "keep under review" is open again.
    """
    rows = (
        await session.execute(
            select(FlagDecision.flag_id, FlagDecision.decision, FlagDecision.decided_at)
            .join(AuditFlag, AuditFlag.id == FlagDecision.flag_id)
            .where(AuditFlag.case_id == case_id)
            .order_by(FlagDecision.flag_id, FlagDecision.decided_at.desc())
        )
    ).all()
    latest: dict[uuid.UUID, AuditorDecision] = {}
    for flag_id, decision, _ in rows:
        latest.setdefault(flag_id, decision)
    settling = {*_RESOLVING, AuditorDecision.CONFIRM_FINDING}
    return {flag_id for flag_id, decision in latest.items() if decision in settling}


async def _outstanding_evidence(session: AsyncSession, case_id: uuid.UUID) -> int:
    """Requests sent to the taxpayer that have not come back in full."""
    return (
        await session.scalar(
            select(func.count(TaxpayerRequest.id)).where(
                TaxpayerRequest.case_id == case_id,
                TaxpayerRequest.status.in_(
                    (RequestStatus.SENT, RequestStatus.PARTIALLY_RECEIVED, RequestStatus.APPROVED)
                ),
            )
        )
    ) or 0


def _override_row(found: SpecException, basis: str) -> dict:
    """One blocking exception, as the finalized version records it."""
    return {
        "rule_id": found.rule_id,
        "evidence_ref": found.evidence_ref,
        "severity": found.severity.value,
        "amount_sar": str(found.amount_sar) if found.amount_sar is not None else None,
        "basis": basis,
        "accepted_by": found.resolved_by or found.owner,
        "reason": found.note,
        "accepted_at": found.resolved_at.isoformat() if found.resolved_at else None,
    }


async def _overrides(
    session: AsyncSession,
    case_id: uuid.UUID,
    carried: list[SpecException],
) -> list[dict]:
    """Every blocking exception that did not stop this finalize, and how it did not.

    A finalized outcome with no blockers is either a clean return or a return
    whose blockers somebody concluded around, and those are not the same audit.
    Two routes leave an exception in that position, and the record keeps them
    apart because they carry different weight:

    - ``ACCEPTED`` - the auditor accepted it, one at a time, with a mandatory
      reason recorded against whoever accepted it. Those acceptances are
      already attributable in the exception log; they are copied here so a
      report built from this outcome does not have to go and reassemble them.
    - ``CARRIED_OPEN`` - it was still open, and the investigation concluded on
      the findings that were confirmed. Nobody decided this one, which is
      exactly why it is written down: it is the difference between an audit
      that answered every Critical and an audit that answered some of them.

    The snapshot is taken in the same transaction as the finalize, so it holds
    the position that was actually signed rather than the position today.
    """
    accepted = (
        (
            await session.execute(
                select(SpecException).where(
                    SpecException.case_id == case_id,
                    SpecException.severity.in_(blocking_severities()),
                    SpecException.status == ExceptionStatus.ACCEPTED,
                )
            )
        )
        .scalars()
        .all()
    )
    return [_override_row(found, "ACCEPTED") for found in accepted] + [
        _override_row(found, "CARRIED_OPEN") for found in carried
    ]


async def _open_criticals(session: AsyncSession, case_id: uuid.UUID) -> list[SpecException]:
    """The Critical exceptions standing against this case right now.

    The rules are re-run rather than read from store, because the gate has to
    reflect the documents as they stand now. Reading a stored log would let a
    return be signed off against exceptions computed before the last upload -
    which is the one moment where being out of date actually costs something.

    An exception the auditor accepted is not open. Accepting one is exactly the
    decision that settles it, and it carries a mandatory reason recorded
    against whoever made it, so the override is on the record where it belongs
    rather than as an unattributed checkbox at the end.
    """
    from .exception_log import rebuild
    from .orchestrator import build_rule_context

    ctx = await build_rule_context(session, case_id)
    ledger = await rebuild(session, case_id, ctx)
    return list(ledger.blocking)


def _carried(open_criticals: list[SpecException]) -> Decimal:
    """What the open Criticals carry, each difference once.

    A comparison of the return with a register is about neither document on
    its own, and the rulebook asks it more than once: the declared input VAT
    against the register's, and the recoverable input VAT against the
    register's recoverable - two rules computing one figure from one pair of
    documents. Summed, that figure was counted for each rule that found it, and
    the sign-off message put a total in front of an auditor that the findings
    behind it did not add up to.

    So a figure is counted once however many rules state it from the same
    pair of documents, to the halala. A different pair is a different
    difference even at the same amount - output tax against the sales register
    and input tax against the purchase register can agree by coincidence - and
    two findings about one document's lines are each their own: the same
    amount on two invoices is two invoices.
    """
    seen: set[tuple[Decimal, tuple[str, ...]]] = set()
    total = Decimal("0.00")
    for found in open_criticals:
        if found.amount_sar is None:
            continue
        if not found.document_kind:
            key = (found.amount_sar, tuple(sorted(found.required_documents or ())))
            if key in seen:
                continue
            seen.add(key)
        total += found.amount_sar
    return total


def _critical_gate(
    open_criticals: list[SpecException], *, confirmed: int
) -> tuple[list[S.FinalizeBlocker], list[S.FinalizeWarning]]:
    """Whether the open Criticals refuse sign-off or only ask.

    They refuse while the investigation has concluded nothing. Before a finding
    is confirmed there is no audit result to sign: there are exceptions the
    engine raised and nobody has read, and freezing that as a version would put
    an auditor's name behind a screen rather than behind a conclusion.

    A confirmed finding changes what is being signed. It is the auditor stating
    a conclusion, reached from the evidence, that the report will carry - and
    from that point the Criticals still standing are theirs to weigh rather
    than a wall. An audit may professionally conclude on what it established
    and record what it left open, which is the position this whole module takes
    about outstanding evidence, and there is no reason for a Critical to be the
    one thing that overrides the auditor's judgement about their own audit. So
    they move from the gate to the warnings.

    Moving is not dropping, and every guarantee that made them a blocker holds
    where they land. They are counted with their amount and named on screen;
    finalizing puts them back to the auditor by name and does not go through
    until they answer; the version that results lists them under what was
    outstanding, and writes each one into its overrides with the rule, the
    reference and the figure it carries, marked as carried open rather than
    decided. What changes is who decides, not whether anybody is told.
    """
    if not open_criticals:
        return [], []

    count = len(open_criticals)
    rule_ids = sorted({found.rule_id for found in open_criticals})
    total = _carried(open_criticals)
    amount = f" carrying SAR {total:,.2f}" if total else ""

    if not confirmed:
        return [
            S.FinalizeBlocker(
                code="OPEN_CRITICAL_EXCEPTIONS",
                message=(
                    f"{count} Critical exception(s){amount} are open against this case and "
                    "nothing has been concluded. Confirm a finding to sign off on what this "
                    "investigation established, or correct each exception and mark it resolved, "
                    "or accept it with a reason on the Validation and Reconciliation tabs."
                ),
                count=count,
                rule_ids=rule_ids,
            )
        ], []

    return [], [
        S.FinalizeWarning(
            code="OPEN_CRITICAL_EXCEPTIONS",
            message=(
                f"{count} Critical exception(s){amount} are still open against this case. "
                "Finalizing concludes on the finding(s) confirmed so far and records these as "
                "open at sign-off, undecided."
            ),
            count=count,
        )
    ]


def _warnings(
    issues: list[S.AssessmentIssue],
    open_flags: list[tuple[FlagState, AuditFlag]],
    outstanding: int,
    unresolved_reconciliations: int,
    unconcluded_findings: int = 0,
    *,
    overlapping_reconciliations: int = 0,
) -> list[S.FinalizeWarning]:
    """Reasons to pause. Every one is advisory."""
    warnings: list[S.FinalizeWarning] = []

    escalated = [s for s, _ in open_flags if s.severity in _ESCALATED and s.status is FlagStatus.OPEN]
    if escalated:
        warnings.append(
            S.FinalizeWarning(
                code="OPEN_HIGH_PRIORITY_FLAGS",
                message=f"{len(escalated)} high-priority audit flag(s) are still open.",
                count=len(escalated),
            )
        )

    if outstanding:
        warnings.append(
            S.FinalizeWarning(
                code="OUTSTANDING_EVIDENCE_REQUESTS",
                message=f"{outstanding} evidence request(s) have been sent but not fully received.",
                count=outstanding,
            )
        )

    awaiting = [s for s, _ in open_flags if s.evidence_status is EvidenceStatus.ADDITIONAL_REQUIRED]
    if awaiting:
        warnings.append(
            S.FinalizeWarning(
                code="EVIDENCE_REQUIRED",
                message=f"{len(awaiting)} issue(s) are still marked as requiring further evidence.",
                count=len(awaiting),
            )
        )

    undecided = [i for i in issues if i.decision is None]
    if undecided:
        warnings.append(
            S.FinalizeWarning(
                code="MATERIAL_ISSUES_UNDECIDED",
                message=f"{len(undecided)} material issue(s) have no auditor decision recorded.",
                count=len(undecided),
            )
        )

    if unresolved_reconciliations:
        warnings.append(
            S.FinalizeWarning(
                code="UNRESOLVED_RECONCILIATIONS",
                message=(
                    f"{unresolved_reconciliations} reconciliation(s) still carry an unexplained difference."
                ),
                count=unresolved_reconciliations,
            )
        )

    # Its own warning rather than one more unexplained difference: nothing is
    # short, and what is open is which of four readings the overlap is.
    if overlapping_reconciliations:
        warnings.append(
            S.FinalizeWarning(
                code="OVERLAPPING_PURCHASE_FILES",
                message=(
                    "The same purchase is on more than one purchase file, and what that means is not "
                    "yet settled."
                ),
                count=overlapping_reconciliations,
            )
        )

    # A finding the auditor wrote and left as a question does not reach the
    # report, and finalizing without being told so would drop their own work
    # out of the conclusion without a word.
    if unconcluded_findings:
        warnings.append(
            S.FinalizeWarning(
                code="FINDINGS_NOT_CONCLUDED",
                message=(
                    f"{unconcluded_findings} finding(s) are recorded as a potential issue or as "
                    "requiring further investigation, and will not appear in the report."
                ),
                count=unconcluded_findings,
            )
        )
    return warnings


async def _outcomes(session: AsyncSession, case_id: uuid.UUID, round_id) -> list[S.ReassessmentOut]:
    """Every issue under §8's five states, worst first.

    Ordered so the auditor's own work sits at the top: what the engine wants a
    decision on, then what is still open, then what is already settled either
    way. A screen that sorts by severity buries the two proposed findings under
    forty cleared ones.
    """
    order = {
        IssueOutcome.PROPOSED_FINDING: 0,
        IssueOutcome.CONFIRMED_FINDING: 1,
        IssueOutcome.OUTSTANDING_ISSUE: 2,
        IssueOutcome.CLEARED_ISSUE: 3,
        IssueOutcome.NO_FINDING: 4,
    }
    rows = await service._reassessments(session, case_id, round_id)
    return sorted(rows, key=lambda row: (order.get(row.outcome, 9), row.flag_code))


async def build(session: AsyncSession, case_id: uuid.UUID) -> S.OutcomeView:
    """The consolidated position, live or as finalized."""
    materiality = MaterialityPolicy()
    finalized = await current_outcome(session, case_id)
    history = await _history(session, case_id)
    # The two rounds, not planning: planning tests nothing the taxpayer was
    # asked about, and a report counting it would claim a round of testing that
    # never happened.
    rounds = await stages.numbered_rounds(session, case_id)
    planned = await session.scalar(
        select(func.count(InvestigationRound.id)).where(
            InvestigationRound.case_id == case_id, InvestigationRound.round_number == stages.PLANNING_ROUND
        )
    )

    round_ = await service.resolve_round(session, case_id, None)
    if round_ is None:
        # No round yet, so nothing to finalize - but the rulebook may already
        # have Criticals against the uploaded documents, and an auditor asking
        # "what stands between me and sign-off" should be told about those now
        # rather than after running a round.
        #
        # And the findings are loaded here too. Nothing the *engine* produced
        # can exist before a round, but an auditor can write one the moment
        # they open the file, and returning an empty list would have this view
        # report zero findings on a case that has some - the exact shape of
        # false pass the rest of the engine is arranged to prevent.
        early = await findings_for(session, case_id)
        early_confirmed = sum(1 for f in early if f.status is FindingStatus.CONFIRMED)
        early_blockers, early_criticals = _critical_gate(
            await _open_criticals(session, case_id), confirmed=early_confirmed
        )
        return S.OutcomeView(
            blockers=early_blockers,
            status=OutcomeStatus.IN_PROGRESS,
            status_label=STATUS_LABELS[OutcomeStatus.IN_PROGRESS],
            version=len(history),
            round_number=None,
            materiality=materiality.describe(),
            counters=S.OutcomeCounters(
                open_flags=0,
                resolved_flags=0,
                findings=early_confirmed,
                outstanding_evidence=0,
                potential_vat_impact=None,
                confirmed_vat_impact=_confirmed_impact(early),
                investigation_rounds=0,
            ),
            investigation_performed=["No investigation round has been run yet."],
            reconciliation_summary=[],
            issues=[],
            resolved_issues=[],
            unresolved_issues=[],
            findings=early,
            regulatory_summary=[],
            evidence_reviewed=[],
            warnings=[
                *early_criticals,
                S.FinalizeWarning(
                    code="NO_INVESTIGATION",
                    message="No investigation round has been run on this case.",
                    count=1,
                ),
            ],
            can_finalize=False,
            finalized_by="",
            finalized_at=None,
            history=history,
        )

    assessment = await service.assessment_view(session, case_id, round_.round_number)
    flag_rows = await service._flag_rows(session, round_)

    # Where the investigation left each material issue. The auditor's decision
    # governs; the engine's lifecycle only fills in where none was recorded.
    # `issues` stays the full table of material issues - the report and the
    # summary both need it whole - and resolved/unresolved are views onto it.
    findings = await findings_for(session, case_id)
    # Only the flag-backed ones settle an issue. An auditor-added finding
    # settles nothing on the flag table, because there is no flag it answers.
    confirmed_ids = {f.flag_id for f in findings if f.flag_id is not None}
    reportable = [f for f in findings if f.status is FindingStatus.CONFIRMED]
    settled = {d.value for d in _RESOLVING}
    resolved, unresolved = [], []
    for issue in assessment.issues:
        if issue.flag_id in confirmed_ids:
            continue  # A confirmed issue is a finding, not an open question.
        decision = (issue.decision or {}).get("decision")
        if decision in settled or issue.status in (FlagStatus.RESOLVED, FlagStatus.NOT_APPLICABLE):
            resolved.append(issue)
        else:
            # No decision, or one that defers: the investigation has not closed it.
            unresolved.append(issue)
    reconciliations = await _reconciliation_summary(session, case_id, round_.round_number)
    performed, reviewed = await _investigation_performed(session, case_id, rounds, planned=bool(planned))
    outstanding = await _outstanding_evidence(session, case_id)

    # The auditor's decision is authoritative: a flag they have resolved or
    # accepted is not open, whatever lifecycle the engine last assigned it.
    settled_flags = await _settled_flag_ids(session, case_id)
    open_flags = [
        (s, f)
        for s, f in flag_rows
        if s.status not in (FlagStatus.RESOLVED, FlagStatus.NOT_APPLICABLE) and f.id not in settled_flags
    ]
    still_open = {f.id for _, f in open_flags}
    resolved_flags = [(s, f) for s, f in flag_rows if f.id not in still_open]

    # Potential impact is the sum of what can be quantified, and nothing else.
    quantifiable = [s.vat_impact for s, _ in open_flags if s.vat_impact is not None]
    potential = quantise(sum((abs(v) for v in quantifiable), start=Decimal(0))) if quantifiable else None
    confirmed = _confirmed_impact(findings)

    regulatory = sorted(
        {
            citation.article
            for issue in assessment.issues
            for citation in (issue.regulatory or [])
            if citation.article
        }
    )

    # The gate before the advisories, and the criticals ahead of both when they
    # are only advisory: a warning list that buries them under four softer ones
    # is a screen the auditor reads past.
    blockers, criticals = _critical_gate(
        await _open_criticals(session, case_id),
        confirmed=len(reportable),
    )
    warnings = [
        *criticals,
        *_warnings(
            assessment.issues,
            open_flags,
            outstanding,
            sum(1 for r in reconciliations if r.status is ReconciliationStatus.UNEXPLAINED),
            len(findings) - len(reportable),
            overlapping_reconciliations=sum(
                1 for r in reconciliations if r.status is ReconciliationStatus.OVERLAPPING
            ),
        ),
        # A warning, not a stop: a case can close on planning - the taxpayer
        # sent nothing, say - and that is the auditor's call. But nothing the
        # taxpayer was asked for has been tested, and the outcome says so.
        *(
            [
                S.FinalizeWarning(
                    code="PLANNING_ONLY",
                    message=(
                        "Only planning has run. The checks covered what the documents on the case "
                        "support; no investigation round has tested what the taxpayer was asked for."
                    ),
                    count=1,
                )
            ]
            if rounds == 0
            else []
        ),
    ]

    if finalized is not None:
        status = OutcomeStatus.FINALIZED
    elif blockers:
        status = OutcomeStatus.IN_PROGRESS
    elif not warnings:
        status = OutcomeStatus.READY_FOR_FINALIZATION
    else:
        status = OutcomeStatus.IN_PROGRESS

    return S.OutcomeView(
        status=status,
        status_label=STATUS_LABELS[status],
        version=finalized.version if finalized else len(history) + 1,
        round_number=round_.round_number,
        materiality=materiality.describe(),
        counters=S.OutcomeCounters(
            open_flags=len(open_flags),
            resolved_flags=len(resolved_flags),
            findings=len(reportable),
            outstanding_evidence=outstanding,
            potential_vat_impact=potential,
            confirmed_vat_impact=confirmed,
            investigation_rounds=rounds,
        ),
        investigation_performed=performed,
        reconciliation_summary=reconciliations,
        issues=assessment.issues,
        resolved_issues=resolved,
        unresolved_issues=unresolved,
        findings=findings,
        outcomes=await _outcomes(session, case_id, round_.id),
        regulatory_summary=regulatory,
        evidence_reviewed=reviewed,
        warnings=warnings,
        blockers=blockers,
        # Warnings are the auditor's call and never remove the button. A
        # blocker does, and until a finding is confirmed an open Critical is
        # one: there is nothing concluded to sign off, so the way past it is a
        # confirmed finding, or dealing with the exception itself.
        can_finalize=finalized is None and not blockers,
        finalized_by=finalized.finalized_by if finalized else "",
        finalized_at=finalized.finalized_at if finalized else None,
        history=history,
    )


async def _determinations(session: AsyncSession, case_id: uuid.UUID) -> list[dict]:
    """Every position taken on a request nobody answered, frozen for the report."""
    from . import determination

    rows = await determination.for_case(session, case_id)
    return [
        {
            "request_id": str(row.request_id),
            "days_elapsed": row.days_elapsed,
            "outstanding": row.outstanding or [],
            "reminders": row.reminders or [],
            "coverage": row.coverage or {},
            "effect": row.effect,
            "basis": row.basis,
            "treatment": row.treatment.value,
            "treatment_label": NON_RESPONSE_TREATMENT_LABELS[row.treatment],
            "treatment_note": row.treatment_note,
            "penalty_position": row.penalty_position.value,
            "penalty_position_label": PENALTY_POSITION_LABELS[row.penalty_position],
            "penalty_limb_label": (PENALTY_LIMB_LABELS[row.penalty_limb] if row.penalty_limb else ""),
            "penalty_note": row.penalty_note,
            # Only what the auditor ticked, and only what was retrieved. A
            # reference in a report is a thing somebody will look up.
            "citations": row.citations or [],
            "decided_by": row.decided_by,
            "decided_at": row.decided_at.isoformat(),
        }
        for row in rows
    ]


async def _undecided_items(session: AsyncSession, case_id: uuid.UUID) -> list[dict]:
    """What the Findings list still held open when the outcome was frozen."""
    from . import register

    built = await register.build(session, case_id)
    open_buckets = (register.Bucket.TO_DECIDE, register.Bucket.TO_INVESTIGATE)
    return [
        {
            "key": item.key,
            "title": item.lead.title,
            "bucket": item.bucket.value,
            "sources": [source.value for source in item.sources],
            "below_threshold": item in built.below,
        }
        for item in [*built.items, *built.below]
        if item.bucket in open_buckets
    ]


async def finalize(
    session: AsyncSession, case_id: uuid.UUID, payload: S.FinalizeBody
) -> tuple[InvestigationOutcome | None, list[S.FinalizeWarning]]:
    """Freezes the current position as a new version.

    Returns (None, warnings) when warnings stand and the auditor has not
    acknowledged them, so the caller can put the question to them.
    """
    view = await build(session, case_id)
    # Blockers first: acknowledging warnings must never get past one.
    if view.blockers:
        return None, []
    if view.warnings and not payload.acknowledge_warnings:
        return None, view.warnings
    if not view.can_finalize:
        return None, []

    version = (
        await session.scalar(
            select(func.max(InvestigationOutcome.version)).where(InvestigationOutcome.case_id == case_id)
        )
    ) or 0
    undecided = await _undecided_items(session, case_id)

    record = InvestigationOutcome(
        case_id=case_id,
        version=version + 1,
        status=OutcomeStatus.FINALIZED,
        round_number=view.round_number,
        snapshot={
            "counters": view.counters.model_dump(mode="json"),
            "issues": [i.model_dump(mode="json") for i in view.issues],
            "resolved_issues": [i.model_dump(mode="json") for i in view.resolved_issues],
            "unresolved_issues": [i.model_dump(mode="json") for i in view.unresolved_issues],
            # Confirmed findings only. A finding still recorded as a potential
            # issue or as requiring further investigation is the auditor's open
            # note; putting it in the report would state as concluded something
            # they explicitly did not conclude. It stays on the file and on the
            # findings screen, and it is not in the snapshot the report reads.
            "findings": [
                f.model_dump(mode="json") for f in view.findings if f.status is FindingStatus.CONFIRMED
            ],
            "finding_count": view.counters.findings,
            "unconcluded_findings": [
                {"title": f.title, "status": f.status.value, "status_label": f.status_label}
                for f in view.findings
                if f.status is not FindingStatus.CONFIRMED
            ],
            # Everything on the Findings list still to decide or investigate
            # when the auditor signed, so the version says what was left open -
            # not only the issues, but every check, rulebook cause, difference
            # and observation the list held. None of it reaches the report.
            "undecided_items": undecided,
            "reconciliation_summary": [r.model_dump(mode="json") for r in view.reconciliation_summary],
            "investigation_performed": view.investigation_performed,
            "evidence_reviewed": view.evidence_reviewed,
            "regulatory_summary": view.regulatory_summary,
            "materiality": view.materiality,
            # What the auditor decided about information that never arrived,
            # frozen with everything else. Read live, a determination would show
            # items that arrived after the decision as though they had been
            # missing all along, and would silently rewrite the basis on which
            # somebody concluded an audit.
            #
            # Empty is a real value and the common one. The report omits the
            # section entirely rather than printing a heading with nothing
            # under it, which would read as though there had been a
            # non-response.
            "non_response": await _determinations(session, case_id),
            "note": payload.note,
        },
        unresolved=[w.model_dump(mode="json") for w in view.warnings],
        # Recomputed rather than read back off the view, because the view
        # carries the count and not the exceptions themselves, and a version
        # that says "six were carried open" without saying which six leaves the
        # next reader to go and guess at them.
        overrides=await _overrides(session, case_id, await _open_criticals(session, case_id)),
        finalized_by=payload.finalized_by,
        finalized_at=datetime.now(UTC),
    )
    session.add(record)
    await session.flush()

    await service.record_event(
        session,
        case_id=case_id,
        round_number=view.round_number,
        event_type=EventType.OUTCOME_FINALIZED,
        title=f"Investigation finalized (version {record.version})",
        detail={
            "version": record.version,
            "findings": len(view.findings),
            "outstanding": [w.code for w in view.warnings],
            "note": payload.note,
        },
        actor=payload.finalized_by,
    )
    return record, []


async def reopen(
    session: AsyncSession, case_id: uuid.UUID, payload: S.ReopenBody
) -> InvestigationOutcome | None:
    """Marks the finalized version superseded rather than editing it."""
    record = await current_outcome(session, case_id)
    if record is None:
        return None
    record.status = OutcomeStatus.SUPERSEDED
    record.reopened_at = datetime.now(UTC)
    record.reopened_reason = payload.reason
    await session.flush()

    await service.record_event(
        session,
        case_id=case_id,
        round_number=record.round_number,
        event_type=EventType.OUTCOME_REOPENED,
        title=f"Investigation reopened (version {record.version} retained)",
        detail={"version": record.version, "reason": payload.reason},
        actor=payload.reopened_by,
    )
    return record
