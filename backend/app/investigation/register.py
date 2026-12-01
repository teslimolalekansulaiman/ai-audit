"""The Findings register: everything a case raised, one item per cause, in one list.

The Findings section used to list two things: the issues a round raised, and
the findings an auditor typed in. Everything else stayed on the screen that
produced it - a platform check with no issue behind it, the rulebook's
exceptions below Critical, a comparison under the materiality threshold, the
investigator's observations, a reading group the auditor had confirmed - and
the case had to be assembled by visiting five screens. On the seven use cases a
third of the headline items were nowhere in Findings.

This module is the one place they meet. Each output any part of the platform
produced resolves to a cause (:mod:`~app.investigation.register_causes`), and
everything that resolves to the same cause is one :class:`Item`: the strongest
part leads, the rest travel with it, named. Nothing is dropped by being merged
and nothing is listed twice - working rule 4.

**Where an item stands** is one of five :class:`Bucket` s. Two are the engine's
reading of the evidence (to decide, to investigate) and three are decisions
(confirmed, not a finding) or the evidence answering the question (cleared). A
decision is always a person's: nothing here confirms anything. An untested
observation is *to investigate*, never a finding.

**What is not a finding is still on the page.** A property of the file, a check
that could not run and a comparison that could not be drawn are the
:attr:`Register.limits` band - never graded, never about the taxpayer (working
rule 2b). Differences under the materiality threshold are their own group,
each its own item, rather than mixed in with what is material or hidden.

**Nothing is computed by a model.** Every figure is read from the service that
measured it. The rulebook is re-run as the Validation section re-runs it, so an
Article 50 reading the auditor settles changes the figure here at once rather
than at the next round.

**And the register accounts for itself.** :attr:`Register.ledger` records, for
every output it read, where it went: an item, a part of one, the below-threshold
group, the limits band, or set aside with the reason. The completeness test
reads the database independently and fails on any output the ledger does not
place - so a new check or a new engine cannot fall outside Findings unseen.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..domain.money import MaterialityPolicy, quantise
from ..rules.recon_catalogue import spec_for
from ..rules.registry import get_rule
from . import coordinator, hypothesis_service, outcome, service
from . import readings as readings_service
from . import register_causes as C
from .enums import (
    ExceptionStatus,
    FindingOrigin,
    FindingStatus,
    GroupDecision,
    HypothesisState,
    IssueOutcome,
    ProbeOutcome,
    ReconciliationAvailability,
    ReconciliationStatus,
    RuleStatus,
    Severity,
)
from .findings_page import TAX, _reads_as, net_vat_declared
from .grading import Certainty, grade
from .models import (
    AgentFinding,
    AuditFlag,
    CaseProbe,
    Finding,
    FlagState,
    ProbeResult,
    ReadingGroupDecision,
    RegisterDecision,
    RuleResult,
)
from .questions import DEDUCTIBILITY_QUESTION_KEY

ZERO = Decimal("0.00")

#: The reading question behind Article 50 on imports. The purchases' key is
#: :data:`~app.investigation.questions.DEDUCTIBILITY_QUESTION_KEY`.
IMPORT_DEDUCTIBILITY_KEY = "IMP-BLK"

#: The two issues a settled Article 50 reading feeds, by the question it answers.
ARTICLE_50_CAUSE: dict[str, str] = {
    DEDUCTIBILITY_QUESTION_KEY: C.flag_cause("INPUT-VAT-DEDUCTIBILITY"),
    IMPORT_DEDUCTIBILITY_KEY: C.flag_cause("IMPORT-VAT-DEDUCTIBILITY"),
}
ARTICLE_50_CAUSES = frozenset(ARTICLE_50_CAUSE.values())

#: Issues whose figure is the return's own position, not an amount in question.
#: The refund a period claims is shown on its item and never added to the tax
#: to decide: the refund is what the case is about, and counting it as
#: exposure beside the issues that put parts of it in question would count
#: those parts twice.
POSITION_CAUSES = frozenset({C.flag_cause("REFUND-POSITION")})


class Bucket(StrEnum):
    """Where an item stands, in the order the page reads them."""

    #: The engine's reading of the evidence supports a decision now.
    TO_DECIDE = "TO_DECIDE"
    #: Something has to be tested, settled or asked before it can be decided.
    TO_INVESTIGATE = "TO_INVESTIGATE"
    #: An auditor confirmed it. Only these reach the report.
    CONFIRMED = "CONFIRMED"
    #: An auditor decided it is not a finding, and said why.
    NOT_A_FINDING = "NOT_A_FINDING"
    #: The evidence answered it: a test contradicted it, the population fell
    #: to nothing, or the exception was resolved.
    CLEARED = "CLEARED"


BUCKET_ORDER: dict[Bucket, int] = {bucket: i for i, bucket in enumerate(Bucket)}

BUCKET_LABELS: dict[Bucket, str] = {
    Bucket.TO_DECIDE: "To decide",
    Bucket.TO_INVESTIGATE: "To investigate",
    Bucket.CONFIRMED: "Confirmed findings",
    Bucket.NOT_A_FINDING: "Not a finding",
    Bucket.CLEARED: "Cleared",
}


class Source(StrEnum):
    """Which part of the platform noticed. An item may have several."""

    VALIDATION = "VALIDATION"
    RECONCILIATION = "RECONCILIATION"
    INVESTIGATION = "INVESTIGATION"
    ARTICLE_50 = "ARTICLE_50"
    READINGS = "READINGS"
    AUDITOR = "AUDITOR"


SOURCE_LABELS: dict[Source, str] = {
    Source.VALIDATION: "Validation",
    Source.RECONCILIATION: "Reconciliation",
    Source.INVESTIGATION: "Investigator",
    Source.ARTICLE_50: "Article 50",
    Source.READINGS: "Readings",
    Source.AUDITOR: "Added by auditor",
}


class Kind(StrEnum):
    """What a part is, which decides how it is decided."""

    ISSUE = "ISSUE"
    CHECK = "CHECK"
    RULEBOOK = "RULEBOOK"
    DIFFERENCE = "DIFFERENCE"
    PROBE = "PROBE"
    OBSERVATION = "OBSERVATION"
    AGENT = "AGENT"
    READING = "READING"
    FINDING = "FINDING"
    LIMIT = "LIMIT"


#: Which part leads an item, strongest first. A measurement leads the
#: explanations of it; an issue leads the checks it consolidates.
_LEAD: dict[Kind, int] = {
    Kind.ISSUE: 0,
    Kind.DIFFERENCE: 1,
    Kind.CHECK: 2,
    Kind.RULEBOOK: 3,
    Kind.PROBE: 4,
    Kind.OBSERVATION: 5,
    Kind.AGENT: 6,
    Kind.READING: 7,
    Kind.FINDING: 8,
    Kind.LIMIT: 9,
}


class Action(StrEnum):
    CONFIRM = "CONFIRM"
    NOT_A_FINDING = "NOT_A_FINDING"
    REOPEN = "REOPEN"


#: Worst first; ungraded last, because outside the scale is not "mild".
_RANK: dict[Severity | None, int] = {
    Severity.CRITICAL: 0,
    Severity.HIGH: 1,
    Severity.MEDIUM: 2,
    Severity.LOW: 3,
    Severity.INFO: 4,
    None: 5,
}


@dataclass(slots=True)
class Part:
    """One output, as the register holds it."""

    kind: Kind
    key: str
    cause: str
    source: Source
    title: str
    summary: str = ""
    reference: str = ""
    severity: Severity | None = None
    amount: Decimal | None = None
    #: Tax, where the figure is tax. A base and a tax are never added.
    vat: Decimal | None = None
    #: The part's own state, in words.
    state: str = ""
    #: Where this part alone would stand. The item's bucket is derived from all.
    bucket: Bucket = Bucket.TO_INVESTIGATE
    #: An auditor decided it - either way. A decided part is never re-bucketed
    #: by the engine's reading.
    decided: bool = False
    below: bool = False
    #: Re-measured now rather than read from the last round.
    live: bool = False
    #: Its figure is made of other comparisons' figures, so it never adds to a total.
    derived: bool = False
    note: str = ""
    ids: dict[str, str] = field(default_factory=dict)
    actions: tuple[Action, ...] = ()
    #: Which Analysis section shows it in full.
    workbench: str = ""


@dataclass(slots=True)
class Item:
    """One cause, and everything that found it."""

    key: str
    lead: Part
    parts: list[Part]
    bucket: Bucket
    why: str
    below: bool = False

    @property
    def kind(self) -> Kind:
        return self.lead.kind

    @property
    def sources(self) -> tuple[Source, ...]:
        seen: list[Source] = []
        for part in self.parts:
            if part.source not in seen:
                seen.append(part.source)
        return tuple(seen)

    @property
    def severity(self) -> Severity | None:
        graded = [p.severity for p in self.parts if p.severity is not None and p.kind is not Kind.FINDING]
        return min(graded, key=lambda s: _RANK[s]) if graded else None

    @property
    def figure(self) -> tuple[Decimal | None, Decimal | None, bool]:
        """Amount and tax for the item, and whether they are live.

        A live part measuring the same cause beats the round's figure: the
        rulebook re-runs on every view, so on an Article 50 item it is the
        readings as they stand now, not as they stood when the round ran.
        """
        live = next((p for p in self.parts if p.live and p.vat is not None and p.kind is Kind.RULEBOOK), None)
        if live is not None and self.lead.kind is Kind.ISSUE and self.key in ARTICLE_50_CAUSES:
            return live.amount, live.vat, True
        return self.lead.amount, self.lead.vat, self.lead.live


@dataclass(frozen=True, slots=True)
class Entry:
    """Where one output went. The register's account of itself."""

    output: str
    ref: str
    placed: str
    item: str = ""
    reason: str = ""


#: How an output can be placed.
ITEM, PART, BELOW, LIMIT, SET_ASIDE = "item", "part", "below", "limit", "set_aside"


@dataclass(slots=True)
class Register:
    round_number: int | None
    net_vat: Decimal | None
    threshold: Decimal
    items: list[Item] = field(default_factory=list)
    below: list[Item] = field(default_factory=list)
    limits: list[Part] = field(default_factory=list)
    determinations: list[dict] = field(default_factory=list)
    ledger: list[Entry] = field(default_factory=list)

    @property
    def counts(self) -> dict[str, int]:
        found = {bucket.value: 0 for bucket in Bucket}
        for item in self.items:
            found[item.bucket.value] += 1
        found["BELOW"] = len(self.below)
        found["LIMITS"] = len(self.limits)
        return found

    @property
    def totals(self) -> dict[str, Decimal]:
        """Tax only, and each cause once. A derived comparison never adds."""
        sums = {"to_decide": ZERO, "to_investigate": ZERO, "confirmed": ZERO}
        for item in [*self.items, *self.below]:
            _, vat, _ = item.figure
            if vat is None or item.lead.derived or item.key in POSITION_CAUSES:
                continue
            if item.bucket is Bucket.TO_DECIDE:
                sums["to_decide"] += abs(vat)
            elif item.bucket is Bucket.TO_INVESTIGATE:
                sums["to_investigate"] += abs(vat)
        for item in self.items:
            for part in item.parts:
                if part.kind is Kind.FINDING and part.ids.get("confirmed") == "1" and part.vat is not None:
                    sums["confirmed"] += abs(part.vat)
        return {key: quantise(value) for key, value in sums.items()}


# ======================================================================= build
async def build(session: AsyncSession, case_id: uuid.UUID, round_number: int | None = None) -> Register:
    """Everything the case raised, read from the services that measured it."""
    threshold = MaterialityPolicy().threshold(None)
    round_ = await service.resolve_round(session, case_id, round_number)
    register = Register(
        round_number=round_.round_number if round_ else None,
        net_vat=await net_vat_declared(session, case_id),
        threshold=threshold,
    )
    ledger = register.ledger
    parts: list[Part] = []

    decisions = {
        row.item_key: row
        for row in (
            await session.execute(select(RegisterDecision).where(RegisterDecision.case_id == case_id))
        ).scalars()
    }

    # ------------------------------------------------------------- issues
    flag_codes: dict[uuid.UUID, str] = {}
    if round_ is not None:
        states = {
            state.flag_id: state
            for state in (
                await session.execute(select(FlagState).where(FlagState.round_id == round_.id))
            ).scalars()
        }
        for row in await service._reassessments(session, case_id, round_.id):
            flag_codes[row.flag_id] = row.flag_code
            parts.append(_issue_part(row, states.get(row.flag_id)))
    for flag in (await session.execute(select(AuditFlag).where(AuditFlag.case_id == case_id))).scalars():
        flag_codes.setdefault(flag.id, flag.flag_code)

    # ------------------------------------------------------ platform checks
    # Read from the round's own results, not from the Validation section's
    # view of them: that view files some checks under other screens (the
    # reconciliation rules, the return's compliance checks), and reading it
    # dropped them here - which is exactly the kind of gap this list exists to
    # close, and the completeness test caught.
    if round_ is not None:
        results = (
            (await session.execute(select(RuleResult).where(RuleResult.round_id == round_.id)))
            .scalars()
            .all()
        )
        for result in results:
            ref = f"{result.rule_code}"
            if result.status in (RuleStatus.WARNING, RuleStatus.EXCEPTION):
                if _about_the_file(result.rule_code):
                    # Working rule 2b: a check declared to judge the document
                    # says something true about the export and nothing about
                    # the taxpayer.
                    register.limits.append(_file_check_limit(result))
                    ledger.append(Entry("check", ref, LIMIT, f"limit:check:{result.rule_code}"))
                    continue
                parts.append(_check_part(result, decisions, register.net_vat))
            elif result.status is RuleStatus.NOT_RUN:
                ledger.append(
                    Entry(
                        "check",
                        ref,
                        LIMIT,
                        "",
                        result.skipped_reason or result.summary or "The check could not run.",
                    )
                )
        validation = await service.validation(session, case_id, round_number)
        register.limits.extend(_gaps_by_reason(validation.completeness.gaps))

    # --------------------------------------------------------- the rulebook
    log = await service.exception_log(session, case_id, phase=None, rerun=True)
    for issue in log.issues:
        if not issue.still_present:
            ledger.append(
                Entry("rulebook", issue.rule_id + ":" + C.digest(issue.key), SET_ASIDE, "", "No longer found")
            )
            continue
        parts.append(_rulebook_part(issue, decisions))
    for observation in log.observations:
        register.limits.append(
            Part(
                kind=Kind.LIMIT,
                key=f"limit:file:{observation.document}:{observation.kind}",
                cause=f"limit:file:{observation.document}:{observation.kind}",
                source=Source.VALIDATION,
                title=observation.statement,
                summary=observation.consequence,
                reference=str(observation.document),
                state="Limit of the file",
                workbench="validation",
            )
        )

    # ----------------------------------------------------- reconciliations
    reconciliation = await service.reconciliation_view(session, case_id, round_number)
    uncompared: dict[str, list] = {}
    for recon in reconciliation.reconciliations:
        kind = str(recon.kind)
        if recon.status in (ReconciliationStatus.MATCHED, ReconciliationStatus.EXPLAINED):
            ledger.append(Entry("difference", kind, SET_ASIDE, "", str(recon.status).lower()))
            continue
        if (
            recon.status is ReconciliationStatus.NOT_COMPARABLE
            and recon.declared is not None
            and recon.reconstructed is not None
        ):
            # Both figures are on the file and what keeps them apart is a
            # reading nobody has settled - work for the auditor, not a property
            # of the export. The gap between them is the most it can be, and
            # it is said that way.
            parts.append(_unsettled_difference_part(recon, decisions, threshold))
            continue
        if recon.status in (
            ReconciliationStatus.NOT_RUN,
            ReconciliationStatus.NOT_COMPARABLE,
            ReconciliationStatus.OVERLAPPING,
        ):
            reason = (recon.blocked_by or recon.blocker or recon.note or str(recon.status)).strip()
            uncompared.setdefault(reason, []).append(recon)
            ledger.append(Entry("difference", kind, LIMIT, f"limit:recon:{C.digest(reason)}"))
            continue
        parts.append(_difference_part(recon, decisions, threshold, register.net_vat))
    register.limits.extend(_comparison_limit(reason, members) for reason, members in uncompared.items())

    # ---------------------------------------------------------- observations
    stored = await hypothesis_service._hypotheses(session, case_id)
    signals = await hypothesis_service.signals_for(session, case_id, round_number)
    probes = await hypothesis_service.probe_titles(session, case_id)
    for record in stored:
        restated = coordinator.restated(record, stored) if record.state not in _SETTLED_STATES else None
        out = hypothesis_service._out(record, [], list(record.assessments), None, probes)
        parts.append(_observation_part(out, flag_codes, getattr(signals, "causes", None), restated))

    # --------------------------------------------------------------- probes
    if round_ is not None:
        observed = {(record.signal_key or "") for record in stored}
        rows = (
            await session.execute(
                select(ProbeResult, CaseProbe)
                .join(CaseProbe, CaseProbe.id == ProbeResult.probe_id)
                .where(ProbeResult.round_id == round_.id, ProbeResult.status == ProbeOutcome.FLAGGED)
            )
        ).all()
        for result, probe in rows:
            key = f"probe:{probe.key}"
            if key in observed:
                ledger.append(Entry("probe", probe.key, PART, key, "Its observation leads"))
                continue
            parts.append(_probe_part(result, probe, decisions, threshold))

    # ---------------------------------------------------------- agent runs
    for found in (
        await session.execute(select(AgentFinding).where(AgentFinding.case_id == case_id))
    ).scalars():
        parts.append(_agent_part(found, decisions))

    # ------------------------------------------------------------- readings
    readings = await readings_service.view(session, case_id)
    unstated = await readings_service.unstated_imports_view(session, case_id)
    if unstated is not None:
        readings = [*readings, unstated]
    for rule in readings:
        for question in rule.questions:
            ref = f"{rule.number}:{question.key}"
            if not question.available:
                ledger.append(
                    Entry("reading", ref, LIMIT, "", question.unavailable_reason or "Not on this case")
                )
                continue
            if not question.awaiting:
                ledger.append(Entry("reading", ref, SET_ASIDE, "", "Settled; it feeds the check behind it"))
                continue
            parts.append(_reading_part(rule, question))

    # ------------------------------------------------------------- findings
    # The served finding does not carry the observation it was confirmed from,
    # so the link is read from the table itself.
    links = dict(
        (
            await session.execute(
                select(Finding.id, Finding.hypothesis_id).where(
                    Finding.case_id == case_id, Finding.hypothesis_id.is_not(None)
                )
            )
        ).all()
    )
    written: set[str] = set()
    for finding in await outcome.findings_for(session, case_id):
        written.add((finding.source_check or "").strip())
        parts.append(_finding_part(finding, flag_codes, stored, links.get(finding.id)))

    # ----------------------------------------------------- reading groups
    # A group confirmed on the readings screen writes a finding naming it, and
    # that finding is what the register lists. One confirmed before that wrote
    # nothing; it is listed too, saying so, rather than left where only the
    # readings screen can see it.
    for decided in (
        await session.execute(
            select(ReadingGroupDecision).where(
                ReadingGroupDecision.case_id == case_id,
                ReadingGroupDecision.decision == GroupDecision.CONFIRM_FINDING,
            )
        )
    ).scalars():
        cause = group_cause(decided.question, decided.group_key)
        ref = f"{decided.question}:{decided.group_key}"
        if group_check(decided.question, decided.group_key) in written:
            ledger.append(Entry("group", ref, PART, cause, "Its finding is listed"))
            continue
        parts.append(
            Part(
                kind=Kind.READING,
                key=f"group:{ref}",
                cause=cause,
                source=Source.ARTICLE_50 if cause in ARTICLE_50_CAUSES else Source.READINGS,
                title=f"Confirmed on the readings screen: {decided.group_key}",
                summary=decided.note,
                reference=decided.question,
                state="Confirmed there; no finding written",
                bucket=Bucket.TO_DECIDE,
                note="Confirm it again on the readings screen to write the finding.",
                ids={"rule_number": decided.question, "question": decided.group_key},
                workbench="readings",
            )
        )

    register.determinations = await outcome._determinations(session, case_id)
    _assemble(register, parts)
    return register


_SETTLED_STATES = (HypothesisState.CONFIRMED, HypothesisState.DISMISSED)


def group_cause(question: str, group_key: str) -> str:
    """Where a confirmed reading group belongs: Article 50's issue, or its own."""
    return ARTICLE_50_CAUSE.get(question) or f"group:{question}:{group_key}"


def group_check(question: str, group_key: str) -> str:
    """The check a finding confirmed from a reading group names as its source."""
    return f"group:{question}:{group_key}"[:64]


# ============================================================== the parts
_ISSUE_BUCKET: dict[IssueOutcome, Bucket] = {
    IssueOutcome.PROPOSED_FINDING: Bucket.TO_DECIDE,
    IssueOutcome.OUTSTANDING_ISSUE: Bucket.TO_INVESTIGATE,
    IssueOutcome.CONFIRMED_FINDING: Bucket.CONFIRMED,
    IssueOutcome.NO_FINDING: Bucket.NOT_A_FINDING,
    IssueOutcome.CLEARED_ISSUE: Bucket.CLEARED,
}

_ISSUE_LABELS: dict[IssueOutcome, str] = {
    IssueOutcome.PROPOSED_FINDING: "Proposed finding",
    IssueOutcome.OUTSTANDING_ISSUE: "Outstanding",
    IssueOutcome.CONFIRMED_FINDING: "Confirmed finding",
    IssueOutcome.NO_FINDING: "No finding",
    IssueOutcome.CLEARED_ISSUE: "Cleared",
}


def _issue_part(row, state: FlagState | None) -> Part:
    bucket = _ISSUE_BUCKET.get(row.outcome, Bucket.TO_INVESTIGATE)
    decided = bool(row.settled_by_auditor) or row.outcome in (
        IssueOutcome.CONFIRMED_FINDING,
        IssueOutcome.NO_FINDING,
    )
    open_ = bucket in (Bucket.TO_DECIDE, Bucket.TO_INVESTIGATE)
    return Part(
        kind=Kind.ISSUE,
        key=f"issue:{row.flag_id}",
        cause=C.flag_cause(row.flag_code),
        source=_issue_source(row.flag_code),
        title=row.title,
        summary=(state.observation if state is not None else "") or row.what_changed,
        reference=row.flag_code,
        severity=state.severity if state is not None else None,
        amount=row.amount_after
        if row.amount_after is not None
        else (state.amount_affected if state else None),
        vat=state.vat_impact if state is not None else None,
        state=_ISSUE_LABELS.get(row.outcome, str(row.outcome)),
        bucket=bucket,
        decided=decided,
        note="; ".join(row.still_missing) if row.still_missing else "",
        ids={"flag_id": str(row.flag_id)},
        # A decision can be taken back: reopening records "keep under review",
        # which withdraws the finding a confirmation wrote. What the evidence
        # cleared is the engine's, and is not reopened from here.
        actions=(Action.CONFIRM, Action.NOT_A_FINDING)
        if open_
        else ((Action.REOPEN,) if bucket in (Bucket.CONFIRMED, Bucket.NOT_A_FINDING) else ()),
        workbench="investigation",
    )


def _issue_source(code: str) -> Source:
    if C.flag_cause(code) in ARTICLE_50_CAUSES:
        return Source.ARTICLE_50
    if code.startswith("RECON-") or code in ("SALES-RECON", "PURCHASE-RECON"):
        return Source.RECONCILIATION
    return Source.VALIDATION


def _register_decided(decisions: dict, key: str) -> RegisterDecision | None:
    return decisions.get(key)


def _check_part(result, decisions: dict, net_vat: Decimal | None) -> Part:
    cause = C.rule_cause(result.rule_code)
    key = f"check:{result.rule_code}"
    dismissed = _register_decided(decisions, cause)
    exception = result.status is RuleStatus.EXCEPTION
    found = get_rule(result.rule_code)
    category = found.spec.category if found is not None else None
    certainty, measures = _reads_as(result.rule_code)
    vat = result.vat_impact
    built = grade(tax_at_risk=vat, net_vat=net_vat, certainty=certainty)
    return Part(
        kind=Kind.CHECK,
        key=key,
        cause=cause,
        source=Source.ARTICLE_50 if cause in ARTICLE_50_CAUSES else Source.VALIDATION,
        title=headline(result.summary) or result.rule_name,
        summary=_rest(result.summary) or result.rule_name,
        reference=f"{result.rule_code} · {result.rule_name}",
        severity=result.severity or built.severity,
        amount=result.amount_affected,
        vat=vat,
        state="Exception" if exception else "Warning",
        bucket=Bucket.NOT_A_FINDING
        if dismissed
        else (Bucket.TO_DECIDE if exception else Bucket.TO_INVESTIGATE),
        decided=dismissed is not None,
        note=dismissed.reason if dismissed else "",
        ids={"rule_code": result.rule_code, "category": str(category or "")},
        actions=(Action.REOPEN,) if dismissed else (Action.CONFIRM, Action.NOT_A_FINDING),
        workbench="validation",
    )


_RULEBOOK_LABELS: dict[ExceptionStatus, str] = {
    ExceptionStatus.OPEN: "Open",
    ExceptionStatus.IN_PROGRESS: "In progress",
    ExceptionStatus.RESOLVED: "Resolved",
    ExceptionStatus.ACCEPTED: "Accepted",
}


def _rulebook_part(issue, decisions: dict) -> Part:
    own = C.spec_cause(issue.rule_id, issue.key)
    status = issue.status
    if status is ExceptionStatus.ACCEPTED:
        bucket, decided = Bucket.NOT_A_FINDING, True
    elif status is ExceptionStatus.RESOLVED:
        bucket, decided = Bucket.CLEARED, True
    elif status is ExceptionStatus.IN_PROGRESS:
        bucket, decided = Bucket.TO_INVESTIGATE, False
    else:
        bucket, decided = Bucket.TO_DECIDE, False
    _, measures = _reads_as(issue.rule_id)
    exposure = issue.exposure
    targets = C.rulebook_targets(issue.rule_id)
    return Part(
        kind=Kind.RULEBOOK,
        key=f"rulebook:{issue.rule_id}:{C.digest(issue.key)}",
        # Provisional: joined to the first target present once every part is in.
        cause=own,
        source=Source.ARTICLE_50
        if any(t in ARTICLE_50_CAUSES for t in targets)
        else (Source.RECONCILIATION if issue.phase == 2 else Source.VALIDATION),
        title=issue.headline or issue.fault or issue.description,
        summary=issue.example or issue.description,
        reference=issue.rule_id,
        severity=issue.severity,
        amount=exposure,
        vat=exposure if measures == TAX else None,
        state=_RULEBOOK_LABELS.get(status, str(status)),
        bucket=bucket,
        decided=decided,
        live=True,
        note=issue.unconfirmed_reason or ("; ".join(issue.qualified_by) if issue.qualified_by else ""),
        ids={
            "rule_id": issue.rule_id,
            "exception_ids": ",".join(str(m) for m in issue.member_ids),
            "targets": ",".join(targets),
            "count": str(issue.count),
        },
        actions=(Action.REOPEN,) if decided else (Action.CONFIRM, Action.NOT_A_FINDING),
        workbench="reconciliation" if issue.phase == 2 else "validation",
    )


def _difference_part(recon, decisions: dict, threshold: Decimal, net_vat: Decimal | None) -> Part:
    kind = str(recon.kind)
    cause = C.reconciliation_cause(kind)
    catalogued = spec_for(recon.kind)
    derived = bool(catalogued and catalogued.derived_from)
    partial = bool(catalogued and catalogued.availability is ReconciliationAvailability.PARTIAL)
    residual = recon.unexplained
    below = residual is not None and abs(residual) < threshold
    dismissed = _register_decided(decisions, cause)
    vat = residual if recon.measures == TAX else None
    built = grade(tax_at_risk=vat, net_vat=net_vat, certainty=Certainty.INDICATED)
    notes = []
    if partial:
        notes.append("Compared in part: some of this difference may be documents the file does not hold.")
    if derived:
        notes.append("A net position: its difference is made of the comparisons it is built from.")
    if recon.note:
        notes.append(recon.note)
    return Part(
        kind=Kind.DIFFERENCE,
        key=f"difference:{kind}",
        cause=cause,
        source=Source.RECONCILIATION,
        title=recon.label,
        summary=_difference_sentence(recon),
        reference=kind,
        severity=built.severity,
        amount=residual,
        vat=vat,
        state="Unexplained" + (" (partial comparison)" if partial else ""),
        bucket=Bucket.NOT_A_FINDING
        if dismissed
        else (Bucket.TO_INVESTIGATE if (partial or derived) else Bucket.TO_DECIDE),
        decided=dismissed is not None,
        below=below,
        derived=derived,
        note=" ".join(notes) if not dismissed else dismissed.reason,
        ids={"kind": kind},
        actions=(Action.REOPEN,) if dismissed else (Action.CONFIRM, Action.NOT_A_FINDING),
        workbench="reconciliation",
    )


def _unsettled_difference_part(recon, decisions: dict, threshold: Decimal) -> Part:
    kind = str(recon.kind)
    cause = C.reconciliation_cause(kind)
    band = abs(recon.reconstructed - recon.declared)
    dismissed = _register_decided(decisions, cause)
    return Part(
        kind=Kind.DIFFERENCE,
        key=f"difference:{kind}",
        cause=cause,
        source=Source.RECONCILIATION,
        title=recon.label,
        summary=_difference_sentence(recon).replace("unexplained -", f"up to SAR {band:,.2f} apart"),
        reference=kind,
        amount=band,
        state="Waiting on a reading",
        bucket=Bucket.NOT_A_FINDING if dismissed else Bucket.TO_INVESTIGATE,
        decided=dismissed is not None,
        below=band < threshold,
        note=dismissed.reason if dismissed else (recon.blocked_by or recon.blocker),
        ids={"kind": kind},
        actions=(Action.REOPEN,) if dismissed else (Action.CONFIRM, Action.NOT_A_FINDING),
        workbench="reconciliation",
    )


def _difference_sentence(recon) -> str:
    def money(value: Decimal | None) -> str:
        return "-" if value is None else f"SAR {value:,.2f}"

    declared = recon.declared_source or "Declared"
    rebuilt = recon.reconstructed_source or "Rebuilt from the file"
    return (
        f"{declared}: {money(recon.declared)}; {rebuilt}: {money(recon.reconstructed)}; "
        f"unexplained {money(recon.unexplained)}."
    )


def _about_the_file(code: str) -> bool:
    """Whether a platform check is declared to judge the document, not the taxpayer."""
    from ..rules.registry import Subject

    found = get_rule(code)
    return found is not None and found.spec.about is Subject.FILE


def _file_check_limit(result) -> Part:
    return Part(
        kind=Kind.LIMIT,
        key=f"limit:check:{result.rule_code}",
        cause=f"limit:check:{result.rule_code}",
        source=Source.VALIDATION,
        title=result.rule_name,
        summary=result.summary,
        reference=result.rule_code,
        state="About the file",
        workbench="validation",
    )


def _gaps_by_reason(gaps) -> list[Part]:
    """Checks that could not run, one limit per reason they share.

    Twenty-seven checks that could not run because no sales register was
    supplied are one fact about the file, not twenty-seven. The checks it cost
    are named on the limit, which is what rule 2 asks of an absence.
    """
    by_reason: dict[str, list] = {}
    for gap in gaps:
        by_reason.setdefault((gap.reason or "No reason was recorded.").strip(), []).append(gap)
    limits = []
    for reason, members in by_reason.items():
        codes = [gap.rule_code for gap in members]
        limits.append(
            Part(
                kind=Kind.LIMIT,
                key=f"limit:gap:{C.digest(reason)}",
                cause=f"limit:gap:{C.digest(reason)}",
                source=Source.VALIDATION,
                title=reason,
                summary=f"{len(codes)} check(s) could not run: " + ", ".join(codes),
                reference=", ".join(codes[:6]) + ("..." if len(codes) > 6 else ""),
                state="Could not run",
                ids={"checks": ",".join(codes)},
                workbench="validation",
            )
        )
    return limits


def _comparison_limit(reason: str, members: list) -> Part:
    """Comparisons that could not be drawn, one limit per reason they share."""
    labels = [recon.label for recon in members]
    return Part(
        kind=Kind.LIMIT,
        key=f"limit:recon:{C.digest(reason)}",
        cause=f"limit:recon:{C.digest(reason)}",
        source=Source.RECONCILIATION,
        title=reason,
        summary=f"{len(labels)} comparison(s) could not be drawn: " + "; ".join(labels),
        reference=", ".join(str(recon.kind) for recon in members[:4]) + ("..." if len(members) > 4 else ""),
        state="Could not compare",
        ids={"comparisons": ",".join(str(recon.kind) for recon in members)},
        workbench="reconciliation",
    )


_OBSERVATION_LABELS: dict[HypothesisState, str] = {
    HypothesisState.PROPOSED: "Not yet tested",
    HypothesisState.TESTING: "Being tested",
    HypothesisState.SUPPORTED: "Test held",
    HypothesisState.REFUTED: "Test contradicted it",
    HypothesisState.UNRESOLVED: "Nothing could test it",
    HypothesisState.CONFIRMED: "Confirmed by the auditor",
    HypothesisState.DISMISSED: "Dismissed by the auditor",
}

_OBSERVATION_BUCKET: dict[HypothesisState, Bucket] = {
    HypothesisState.PROPOSED: Bucket.TO_INVESTIGATE,
    HypothesisState.TESTING: Bucket.TO_INVESTIGATE,
    HypothesisState.UNRESOLVED: Bucket.TO_INVESTIGATE,
    HypothesisState.SUPPORTED: Bucket.TO_DECIDE,
    HypothesisState.REFUTED: Bucket.CLEARED,
    HypothesisState.CONFIRMED: Bucket.CONFIRMED,
    HypothesisState.DISMISSED: Bucket.NOT_A_FINDING,
}


def _observation_part(out, flag_codes: dict, causes: dict | None, restated) -> Part:
    if out.flag_id is not None and out.flag_id in flag_codes:
        cause = C.flag_cause(flag_codes[out.flag_id])
    elif restated is not None:
        cause = C.signal_cause(restated.signal_key or "", causes) or f"{C.HYPOTHESIS}:{restated.id}"
    else:
        cause = C.signal_cause(out.signal_key or "", causes) or f"{C.HYPOTHESIS}:{out.id}"
    if cause == (out.signal_key or "") and not cause.startswith(("flag:", "rule:", "recon:", "probe:")):
        # An observation nothing measured: the investigator's own pattern, or a
        # reading of the documents. Its own cause, keyed by itself, so two
        # different patterns never merge because their keys look alike.
        cause = f"{C.HYPOTHESIS}:{out.id}"
    settled = out.state in _SETTLED_STATES
    return Part(
        kind=Kind.OBSERVATION,
        key=f"observation:{out.id}",
        cause=cause,
        source=Source.INVESTIGATION,
        title=headline(out.statement or out.signal_statement) or "An observation with no statement recorded",
        summary=_rest(out.statement or out.signal_statement) or out.prediction or out.state_reason,
        reference=_origin_reference(out),
        severity=None,
        amount=out.amount_at_stake,
        vat=None,
        state=_OBSERVATION_LABELS.get(out.state, str(out.state)),
        bucket=_OBSERVATION_BUCKET.get(out.state, Bucket.TO_INVESTIGATE),
        decided=settled,
        note=f"Priority {str(out.priority).lower()}" if out.priority else "",
        ids={"hypothesis_id": str(out.id), "origin": str(out.origin)},
        # Settled either way, the other way is still open: the lifecycle allows
        # a confirmed question to be dismissed and a dismissed one confirmed.
        actions=(Action.NOT_A_FINDING,)
        if out.state is HypothesisState.CONFIRMED
        else (Action.CONFIRM,)
        if out.state is HypothesisState.DISMISSED
        else (Action.CONFIRM, Action.NOT_A_FINDING),
        workbench="investigation",
    )


#: Where an observation came from, in the words the Investigation section uses.
ORIGIN_LABELS: dict[str, str] = {
    "DETERMINISTIC_EXCEPTION": "Rule",
    "CROSS_DOCUMENT_OBSERVATION": "Cross-check",
    "RECONCILIATION_DIFFERENCE": "Reconciliation",
    "DOCUMENT_READING": "Read in the file",
    "REGULATORY_CONDITION": "Regulation",
    "ANALYTICAL_ENQUIRY": "Analytical",
    "CASE_INVESTIGATION": "AI-identified",
    "AUDITOR_RAISED": "You raised it",
}


def _origin_reference(out) -> str:
    label = ORIGIN_LABELS.get(str(out.origin), str(out.origin).replace("_", " ").capitalize())
    key = (out.signal_key or "").strip()
    if key.startswith(("rule:", "probe:", "recon:")) and len(key) <= 48:
        return f"{label} · {key.split(':', 1)[1]}"
    return label


#: A headline is one sentence an auditor can scan, not the paragraph behind it.
_HEADLINE = 200


def headline(text: str | None) -> str:
    """The first sentence of a statement, kept short enough to scan."""
    words = " ".join((text or "").split())
    if not words:
        return ""
    cut = words.find(". ")
    first = words if cut < 0 else words[: cut + 1]
    if len(first) <= _HEADLINE:
        return first
    trimmed = first[:_HEADLINE].rsplit(" ", 1)[0]
    return trimmed.rstrip(",;:") + "…"


def _rest(text: str | None) -> str:
    """What the headline left out, so nothing the statement said is lost."""
    words = " ".join((text or "").split())
    head = headline(words)
    if not words or head == words:
        return ""
    if head.endswith("…"):
        return words
    return words[len(head) :].strip()


def _probe_part(result: ProbeResult, probe: CaseProbe, decisions: dict, threshold: Decimal) -> Part:
    cause = f"{C.PROBE}:{probe.key}"
    dismissed = _register_decided(decisions, cause)
    amount = result.amount_matched
    return Part(
        kind=Kind.PROBE,
        key=f"probe:{probe.key}",
        cause=cause,
        source=Source.VALIDATION,
        title=probe.title,
        summary=result.summary,
        reference=probe.key,
        amount=amount,
        state="Flagged",
        bucket=Bucket.NOT_A_FINDING if dismissed else Bucket.TO_INVESTIGATE,
        decided=dismissed is not None,
        below=amount is not None and abs(amount) < threshold,
        note=dismissed.reason if dismissed else "",
        ids={"probe_id": str(probe.id)},
        actions=(Action.REOPEN,) if dismissed else (Action.CONFIRM, Action.NOT_A_FINDING),
        workbench="validation",
    )


def _agent_part(found: AgentFinding, decisions: dict) -> Part:
    cause = f"{C.AGENT}:{found.id}"
    dismissed = found.dismissed_at is not None or _register_decided(decisions, cause) is not None
    return Part(
        kind=Kind.AGENT,
        key=cause,
        cause=cause,
        source=Source.INVESTIGATION,
        title=found.title,
        summary=found.statement,
        reference=found.cluster or "Agent",
        state="Dismissed" if dismissed else "Raised by the agent",
        bucket=Bucket.NOT_A_FINDING if dismissed else Bucket.TO_INVESTIGATE,
        decided=dismissed,
        ids={"agent_finding_id": str(found.id)},
        actions=(Action.REOPEN,) if dismissed else (Action.CONFIRM, Action.NOT_A_FINDING),
        workbench="investigation",
    )


def _reading_part(rule, question) -> Part:
    cause = ARTICLE_50_CAUSE.get(question.key) or f"{C.READING}:{rule.number}:{question.key}"
    return Part(
        kind=Kind.READING,
        key=f"reading:{rule.number}:{question.key}",
        cause=cause,
        source=Source.ARTICLE_50 if cause in ARTICLE_50_CAUSES else Source.READINGS,
        title=f"{rule.title}: {question.awaiting} wording(s) to settle",
        summary=question.asking,
        reference=f"Rule {rule.number}" if getattr(rule, "numbered", True) else "",
        state="Awaiting your reading",
        bucket=Bucket.TO_INVESTIGATE,
        note=f"Settling them feeds {question.feeds}." if question.feeds else "",
        ids={"rule_number": str(rule.number), "question": question.key},
        workbench="readings",
    )


def _finding_part(finding, flag_codes: dict, stored, hypothesis_id) -> Part:
    confirmed = finding.status is FindingStatus.CONFIRMED
    source_check = (finding.source_check or "").strip()
    if finding.flag_id is not None:
        cause = C.flag_cause(finding.flag_code or flag_codes.get(finding.flag_id, ""))
        source = _issue_source(finding.flag_code or flag_codes.get(finding.flag_id, ""))
    elif finding.origin is FindingOrigin.INVESTIGATION_CONFIRMED or hypothesis_id:
        cause = _cause_of_hypothesis(hypothesis_id, stored, finding)
        source = Source.INVESTIGATION
    elif source_check:
        cause = cause_of_check(source_check)
        source = (
            Source.ARTICLE_50
            if cause in ARTICLE_50_CAUSES
            else Source.RECONCILIATION
            if cause.startswith(f"{C.RECON}:")
            else Source.VALIDATION
        )
    else:
        cause = f"{C.FINDING}:{finding.id}"
        source = Source.AUDITOR
    return Part(
        kind=Kind.FINDING,
        key=f"finding:{finding.id}",
        cause=cause,
        source=source,
        title=finding.title,
        summary=finding.statement,
        reference=finding.regulatory_reference or source_check,
        amount=finding.amount,
        vat=finding.vat_impact,
        state=finding.status_label or str(finding.status),
        bucket=Bucket.CONFIRMED if confirmed else Bucket.TO_INVESTIGATE,
        decided=confirmed,
        ids={
            "finding_id": str(finding.id),
            "origin": str(finding.origin),
            "confirmed": "1" if confirmed else "0",
        },
        workbench="findings",
    )


def _cause_of_hypothesis(hypothesis_id, stored, finding) -> str:
    """Provisional: the observation's own key, resolved to its cause in assembly."""
    if hypothesis_id is not None and any(record.id == hypothesis_id for record in stored):
        return f"{C.HYPOTHESIS}:{hypothesis_id}"
    return f"{C.FINDING}:{finding.id}"


def cause_of_check(source_check: str) -> str:
    """The cause a finding names as its source, for one confirmed from a register item.

    A registry code is the check; anything else the register wrote is already a
    cause key (``spec:``, ``recon:``, ``probe:``, ``agent:``, ``group:``).
    """
    head, _, rest = source_check.partition(":")
    if head == "group":
        question, _, group = rest.partition(":")
        return group_cause(question, group)
    if head in (C.SPEC, C.RECON, C.PROBE, C.AGENT, C.FLAG, C.RULE):
        return C.normalise(source_check)
    return C.rule_cause(source_check)


# ============================================================ the assembly
def _assemble(register: Register, parts: list[Part]) -> None:
    """Joins the parts into items, one per cause, and records where each went."""
    ledger = register.ledger
    present = {part.cause for part in parts if part.kind is not Kind.RULEBOOK}

    # A rulebook cause joins the first cause it measures that the case holds.
    for part in parts:
        if part.kind is Kind.RULEBOOK:
            for target in C.rulebook_targets(part.ids.get("rule_id", "")):
                if target in present:
                    part.cause = target
                    break

    # An observation an auditor confirmed is folded into the cause of what it
    # was about, and so is the finding its confirmation wrote.
    hypothesis_causes = {
        part.ids["hypothesis_id"]: part.cause for part in parts if part.kind is Kind.OBSERVATION
    }
    for part in parts:
        if part.kind is Kind.FINDING and part.cause.startswith(f"{C.HYPOTHESIS}:"):
            hid = part.cause.split(":", 1)[1]
            part.cause = hypothesis_causes.get(hid, part.cause)

    grouped: dict[str, list[Part]] = {}
    for part in parts:
        grouped.setdefault(part.cause, []).append(part)

    for cause, members in grouped.items():
        members.sort(key=lambda p: (_LEAD[p.kind], _RANK[p.severity], -abs(p.vat or p.amount or ZERO)))
        lead = members[0]
        bucket, why = _bucket_of(members)
        below = lead.below and all(p.below or p.kind in (Kind.OBSERVATION, Kind.FINDING) for p in members)
        item = Item(key=cause, lead=lead, parts=members, bucket=bucket, why=why, below=below)
        (register.below if below and bucket not in (Bucket.CONFIRMED,) else register.items).append(item)
        placed = BELOW if item in register.below else ITEM
        for part in members:
            ledger.append(
                Entry(
                    part.kind.value.lower(),
                    _ledger_ref(part),
                    placed if part is lead else PART,
                    cause,
                )
            )

    def weight(limit: Part) -> tuple[int, int]:
        family = limit.key.split(":")[1]
        cost = len((limit.ids.get("checks") or limit.ids.get("comparisons") or "").split(","))
        return ({"file": 0, "check": 1, "gap": 2, "recon": 3}.get(family, 4), -cost)

    register.limits.sort(key=weight)
    for limit in register.limits:
        ledger.append(Entry("limit", limit.key, LIMIT, limit.key))

    def order(item: Item):
        amount, vat, _ = item.figure
        return (BUCKET_ORDER[item.bucket], _RANK[item.severity], -abs(vat or amount or ZERO), item.lead.title)

    register.items.sort(key=order)
    register.below.sort(key=order)


def _ledger_ref(part: Part) -> str:
    """The output's own identity, as the completeness test reads it from the database."""
    ids = part.ids
    if part.kind is Kind.ISSUE:
        return ids["flag_id"]
    if part.kind is Kind.CHECK:
        return ids["rule_code"]
    if part.kind is Kind.RULEBOOK:
        return part.key.split(":", 1)[1]
    if part.kind is Kind.DIFFERENCE:
        return ids["kind"]
    if part.kind is Kind.OBSERVATION:
        return ids["hypothesis_id"]
    if part.kind is Kind.AGENT:
        return ids["agent_finding_id"]
    if part.kind is Kind.FINDING:
        return ids["finding_id"]
    if part.kind is Kind.READING:
        return f"{ids['rule_number']}:{ids['question']}"
    if part.kind is Kind.PROBE:
        return part.reference
    return part.key


def _bucket_of(members: list[Part]) -> tuple[Bucket, str]:
    """Where a cause stands, from everything under it.

    A confirmed finding anywhere under the cause confirms it: the auditor has
    concluded on this population. Otherwise the lead's own decision governs,
    and only an undecided lead is read off the evidence - where any part says
    a decision is supported now, the cause is to decide.
    """
    if any(p.kind is Kind.FINDING and p.ids.get("confirmed") == "1" for p in members):
        return Bucket.CONFIRMED, "An auditor confirmed a finding on this."
    lead = members[0]
    if lead.decided and lead.bucket is not Bucket.TO_INVESTIGATE:
        return lead.bucket, f"{lead.state}."
    if lead.bucket is Bucket.CLEARED:
        return Bucket.CLEARED, f"{lead.state}."
    open_parts = [p for p in members if not p.decided]
    if any(p.bucket is Bucket.TO_DECIDE for p in open_parts):
        supported = next(p for p in open_parts if p.bucket is Bucket.TO_DECIDE)
        return Bucket.TO_DECIDE, f"{supported.state}: the evidence on file supports a decision now."
    if not open_parts:
        return lead.bucket, f"{lead.state}."
    return Bucket.TO_INVESTIGATE, f"{lead.state}: something has to be tested, settled or asked first."


__all__ = [
    "ARTICLE_50_CAUSE",
    "Action",
    "BUCKET_LABELS",
    "Bucket",
    "Entry",
    "Item",
    "Kind",
    "Part",
    "Register",
    "SOURCE_LABELS",
    "Source",
    "build",
    "cause_of_check",
    "group_cause",
    "group_check",
]
