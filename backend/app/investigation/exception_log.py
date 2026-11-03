"""The exception log: what the rulebook found, and what the auditor did about it.

The spec asks for one table of exceptions carrying rule_id, description,
amount, severity, required documents, status, owner, evidence reference and
resolution. This builds it, and keeps it correct across re-runs.

Re-running is the whole problem. An auditor works through a case over days,
marking exceptions resolved and accepted, while files get replaced and the
rules get re-run. A naive rebuild would wipe every disposition; a naive
skip-if-exists would leave stale amounts on screen after a corrected file was
uploaded. So the two halves are separated: the finding is refreshed from the
rules on every run, the disposition is never touched, and an exception that
stops firing is marked absent rather than deleted.

A finding that has stopped firing is deliberately kept. "This was a Critical
exception on Monday and is not one now" is a question an auditor should be
made to answer, not a row that quietly vanishes when a file is swapped.
"""

from __future__ import annotations

import uuid
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..domain.documents import DocumentKind
from ..rules import spec_rules  # noqa: F401 - registers every implementation
from ..rules.coverage import DocumentCoverage, coverage
from ..rules.engine import Run, available_documents, document_of, run
from ..rules.profile import DocumentObservation, profile
from ..rules.registry import RuleContext
from ..rules.rulebook import Phase, blocking_severities, rulebook
from .enums import RAN_STATUSES, ExceptionStatus, RuleStatus, Severity
from .models import SpecException

#: Statuses that no longer hold up a sign-off.
SETTLED = (ExceptionStatus.RESOLVED, ExceptionStatus.ACCEPTED)


@dataclass(slots=True)
class Ledger:
    """The exception log for one case, after a run."""

    exceptions: list[SpecException]
    result: Run
    documents: set[DocumentKind]
    #: What kind of file this is, established before anything judged its contents.
    observations: list[DocumentObservation] = field(default_factory=list)
    #: What each attached document supplied, field by field. The population the
    #: verdicts below are a statement about, which is not the same as the
    #: population the auditor assumes they are reading.
    coverage: list[DocumentCoverage] = field(default_factory=list)

    @property
    def blocking(self) -> list[SpecException]:
        """Open exceptions that stop the return being submitted.

        Severity from the spec, status from the auditor. An accepted Critical
        does not block - accepting it is exactly the decision that unblocks -
        but the acceptance is recorded against the auditor who made it.
        """
        severities = blocking_severities()
        return [
            found
            for found in self.exceptions
            if found.still_present and found.severity in severities and found.status not in SETTLED
        ]

    @property
    def unconfirmed(self) -> list[SpecException]:
        """Standing findings the rule behind them could not re-confirm this run."""
        return [found for found in self.exceptions if found.still_present and found.unconfirmed_reason]

    def counts(self) -> dict[str, int]:
        live = [found for found in self.exceptions if found.still_present]
        by_severity = Counter(found.severity.value for found in live)
        by_status = Counter(found.status.value for found in live)
        return {
            "total": len(live),
            "blocking": len(self.blocking),
            "unconfirmed": len(self.unconfirmed),
            "withdrawn": len(self.exceptions) - len(live),
            **{f"severity_{key}": value for key, value in by_severity.items()},
            **{f"status_{key}": value for key, value in by_status.items()},
        }


async def rebuild(
    session: AsyncSession,
    case_id: uuid.UUID,
    ctx: RuleContext,
    *,
    phase: Phase | None = None,
) -> Ledger:
    """Runs the rules and reconciles what they found against what is stored.

    Scoped by phase where a caller asks for one, so re-running validation on a
    new upload cannot withdraw a reconciliation exception that simply was not
    re-tested. Withdrawing a finding because nobody looked for it would be the
    same lie as passing a rule that never ran.
    """
    result = run(ctx, phase=phase)
    stored = await _stored(session, case_id, phase)
    now = datetime.now(UTC)

    seen: set[tuple[str, str, int]] = set()
    book = rulebook()

    for outcome in result.outcomes:
        if outcome.status is not RuleStatus.EXCEPTION:
            continue
        rule = book.get(outcome.rule_id)
        if rule is None:
            continue
        ordinals: dict[str, int] = defaultdict(int)
        for failure in outcome.failures:
            ref = (failure.evidence_ref or "")[:255]
            ordinal = ordinals[ref]
            ordinals[ref] += 1
            key = (rule.id, ref, ordinal)
            seen.add(key)

            found = stored.get(key)
            if found is None:
                found = SpecException(
                    case_id=case_id,
                    rule_id=rule.id,
                    evidence_ref=ref,
                    ordinal=ordinal,
                    first_seen_at=now,
                )
                session.add(found)
                stored[key] = found

            # The finding, refreshed. Never the auditor's columns.
            found.phase = int(rule.phase.value)
            found.domain = rule.domain
            found.description = failure.description
            found.amount_sar = failure.amount_sar
            # The finding's own where its rule re-cast it (working rule 5).
            found.severity = failure.severity or rule.severity
            found.required_documents = sorted(k.value for k in rule.required_documents)
            found.document_kind = document_of(rule, failure)
            found.remediation = failure.remediation or rule.remediation
            found.detail = dict(failure.detail)
            found.row_id = failure.row_id if isinstance(failure.row_id, uuid.UUID) else None
            found.still_present = True
            found.last_seen_at = now

    _withdraw(stored, seen, result, now)
    await session.flush()

    held = available_documents(ctx)
    return Ledger(
        exceptions=_ordered(stored.values()),
        result=result,
        documents=held,
        observations=profile(ctx),
        coverage=coverage(ctx, held, {o.rule_id: o for o in result.outcomes}),
    )


async def read(
    session: AsyncSession, case_id: uuid.UUID, *, phase: Phase | None = None
) -> list[SpecException]:
    """The stored log, without re-running anything."""
    return _ordered((await _stored(session, case_id, phase)).values())


def for_display(rows: list[SpecException]) -> list[SpecException]:
    """What belongs on a screen, out of everything on file.

    Standing findings, always. Withdrawn ones only where an auditor touched
    them - their work must not disappear - because a run that fixes a
    misfiring rule can withdraw thousands of rows at once, and shipping those
    to a browser buries the findings that matter under the ones that stopped
    mattering. The count of the rest is reported instead, so nothing is hidden
    without being counted.
    """
    return [
        found
        for found in rows
        if found.still_present or found.status is not ExceptionStatus.OPEN or found.note
    ]


async def set_status(
    session: AsyncSession,
    exception_id: uuid.UUID,
    *,
    status: ExceptionStatus,
    owner: str = "",
    note: str = "",
    actor: str = "",
) -> SpecException | None:
    """Records what the auditor decided about one exception.

    An accepted exception requires a note. Accepting a Critical finding is a
    decision to file a return that the rulebook says is wrong, and a decision
    of that kind with no reason recorded is not a decision anyone can stand
    behind later.
    """
    found = await session.get(SpecException, exception_id)
    if found is None:
        return None

    found.status = status
    if owner:
        found.owner = owner
    if note:
        found.note = note
    if status in SETTLED:
        found.resolved_at = datetime.now(UTC)
        found.resolved_by = actor or found.owner
    else:
        found.resolved_at = None
        found.resolved_by = ""
    await session.flush()
    return found


# --------------------------------------------------------------------- helpers
async def _stored(
    session: AsyncSession, case_id: uuid.UUID, phase: Phase | None
) -> dict[tuple[str, str, int], SpecException]:
    query = select(SpecException).where(SpecException.case_id == case_id)
    if phase is not None:
        query = query.where(SpecException.phase == int(phase.value))
    rows = (await session.execute(query)).scalars()
    return {(row.rule_id, row.evidence_ref, row.ordinal): row for row in rows}


def _withdraw(
    stored: dict[tuple[str, str, int], SpecException],
    seen: set[tuple[str, str, int]],
    result: Run,
    now: datetime,
) -> None:
    """Settles what this run says about each finding it did not raise.

    Three outcomes, and the middle one is the reason this is not a one-liner.

    A rule that ran and did not raise it has withdrawn it: marked absent, kept
    on file, shown under "no longer raised".

    A rule that could not look has said nothing about it - whether it reported
    NOT_RUN or never became eligible because a document was removed. Both are
    the same thing from the finding's point of view, and both are the dangerous
    case: withdrawing on that basis would let a file replaced with an
    unparseable one clear a Critical exception and open the sign-off gate. So
    the finding stands and keeps blocking, carrying the reason, and the screen
    can say the check behind it could not re-confirm it rather than leaving a
    stale Critical looking freshly proven.

    A rule that has established the rows are *not assessable* is the opposite of
    that, and withdraws. "Nobody looked" and "the file carries a substituted
    value where this rule reads" are different facts: the first may be answered
    by the next upload, while the second says this file will never confirm the
    finding. Leaving it standing would keep a Critical blocking sign-off over a
    property of the export, which is the thing the suppression exists to stop.

    A rule outside this run's scope - a phase the caller did not ask for - is
    never loaded here in the first place.
    """
    ran, declined = set(), {}
    for outcome in result.outcomes:
        if outcome.status in RAN_STATUSES:
            ran.add(outcome.rule_id)
        elif outcome.status is RuleStatus.NOT_RUN and outcome.not_assessable:
            ran.add(outcome.rule_id)
        elif outcome.status is RuleStatus.NOT_RUN:
            declined[outcome.rule_id] = outcome.skipped_reason or "The rule could not run."
    for waiting in result.pending:
        wanted = ", ".join(kind.value.replace("_", " ").lower() for kind in waiting.waiting_for)
        joined = "all of" if waiting.needs_all else "any of"
        # Attached and unreadable is not "no longer holds": the file is there,
        # and what stopped the rule is that it did not read.
        held = (
            "which is attached but could not be read"
            if waiting.unreadable and len(waiting.unreadable) == len(waiting.waiting_for)
            else "which this case no longer holds"
        )
        declined.setdefault(
            waiting.rule_id,
            f"{waiting.rule_id} could not run: it needs {joined} {wanted}, {held}. "
            "The finding below stands from when it could.",
        )

    for key, found in stored.items():
        if key in seen:
            continue
        if found.rule_id in ran:
            if found.still_present:
                found.still_present = False
                found.last_seen_at = now
            found.unconfirmed_reason = ""
        elif found.rule_id in declined:
            found.unconfirmed_reason = declined[found.rule_id]


_ORDER = {
    Severity.CRITICAL: 0,
    Severity.HIGH: 1,
    Severity.MEDIUM: 2,
    Severity.LOW: 3,
    Severity.INFO: 4,
}


def _ordered(rows) -> list[SpecException]:
    """Worst first, and anything withdrawn last.

    What an auditor should look at first is a property of the finding, not of
    how a table happens to be sorted when it loads.
    """
    return sorted(
        rows,
        key=lambda row: (
            not row.still_present,
            row.status in SETTLED,
            _ORDER.get(row.severity, 9),
            row.rule_id,
            row.evidence_ref,
            row.ordinal,
        ),
    )
