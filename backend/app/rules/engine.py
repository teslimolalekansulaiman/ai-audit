"""Running the spec's rules, and recording what each one found.

A rule implementation is a pure function from the case's parsed data to a list
of failures. Every failure is one thing wrong - one invoice, one account, one
bank line - carrying the amount and a pointer back to the row, because "12
invoices breach this" is not something an auditor can act on and "INV-0412 was
charged 5% where 15% applies" is.

Three states, and the difference between two of them is what makes the whole
thing trustworthy:

**Passed** - the rule ran over the data and found nothing.
**Exceptions** - the rule ran and found these.
**Not run** - the rule could not run, and here is exactly why.

A rule that cannot run must never report a pass. That is the failure mode this
module is arranged to prevent: a validation screen showing green because the
document was missing looks identical to one showing green because the data is
clean, and only one of those means the taxpayer is compliant.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from datetime import datetime
from decimal import Decimal
from enum import StrEnum

from ..domain.documents import DocumentKind
from ..investigation.enums import DatasetKind, RuleStatus, Severity
from .profile import DocumentObservation, profile, qualifying
from .registry import RuleContext, examined_nothing
from .rulebook import Phase, SpecRule, implementation, rulebook
from .unsettled import Trusted

#: How a document kind maps to the dataset a rule reads.
#:
#: Wider than the spec's five documents on purpose. The spec's rulebook names
#: five, and eligibility for those rules is decided by what they require, so a
#: sixth entry here cannot make one of them run. What it does do is put the
#: document into what the case is reported to hold - which is what the coverage
#: report is drawn from, and a population nothing reports on is a population
#: whose gaps nobody sees.
_DATASET_FOR: dict[DocumentKind, DatasetKind] = {
    DocumentKind.VAT_RETURN: DatasetKind.VAT_RETURN,
    DocumentKind.SALES_REGISTER: DatasetKind.SALES_REGISTER,
    DocumentKind.PURCHASE_REGISTER: DatasetKind.PURCHASE_REGISTER,
    DocumentKind.BANK_STATEMENT: DatasetKind.BANK_STATEMENT,
    DocumentKind.TRIAL_BALANCE: DatasetKind.TRIAL_BALANCE,
    DocumentKind.CUSTOMS_IMPORT: DatasetKind.CUSTOMS_IMPORT,
    DocumentKind.CUSTOMS_EXPORT: DatasetKind.CUSTOMS_EXPORT,
    DocumentKind.TAXPAYER_IMPORTS: DatasetKind.TAXPAYER_IMPORTS,
    DocumentKind.TAXPAYER_EXPORTS: DatasetKind.TAXPAYER_EXPORTS,
    DocumentKind.EXEMPT_PURCHASES: DatasetKind.EXEMPT_PURCHASES,
    DocumentKind.REVERSE_CHARGE_PURCHASES: DatasetKind.REVERSE_CHARGE_PURCHASES,
}


class ExceptionStatus(StrEnum):
    """The spec's exception log states."""

    OPEN = "OPEN"
    IN_PROGRESS = "IN_PROGRESS"
    RESOLVED = "RESOLVED"
    ACCEPTED = "ACCEPTED"


@dataclass(frozen=True, slots=True)
class Failure:
    """One breach of one rule, in the exception log's own shape.

    ``evidence_ref`` is the pointer back to the offending row. Without it a
    failure is a statistic, and an auditor cannot open a statistic.
    """

    description: str
    evidence_ref: str
    amount_sar: Decimal | None = None
    #: The figures behind the finding, so the working can be shown.
    detail: dict[str, str] = field(default_factory=dict)
    #: The database id of the row, when the failure came from a stored one.
    row_id: object = None
    #: Which document this row came from, where the rule read more than one.
    #:
    #: A rule reading one document does not set it - the rule already names
    #: that document and the engine fills it in. This is for the rules that
    #: apply the same test to the sales register and the purchase register:
    #: without it their findings consolidate into a single issue spanning two
    #: files, which is one signal the auditor cannot act on in one place and a
    #: request to the taxpayer that names rows from two documents at once.
    #:
    #: Empty on a comparison, and correctly so. A reconciliation between the
    #: return and a register is not *about* either of them on its own, and
    #: picking one would file it under a document it only half concerns.
    document: str = ""
    #: The severity this finding is logged at, where the rule re-casts it below
    #: its own (working rule 5). The spec says what a rule checks and how
    #: serious a breach of it is; it does not get to say what a finding is.
    #: Where what the rule found is an observation - a reading that a provision
    #: may reach a line, not a figure proved wrong - the finding is logged as
    #: one, and only the rule knows which of its findings those are. None takes
    #: the rule's.
    severity: Severity | None = None
    #: What to do about it, where a re-cast finding needs a different next step
    #: from the rule's. Empty takes the rule's.
    remediation: str = ""

    def as_dict(self) -> dict:
        return {
            "description": self.description,
            "evidence_ref": self.evidence_ref,
            "amount_sar": str(self.amount_sar) if self.amount_sar is not None else None,
            "detail": dict(self.detail),
        }


def document_of(rule: SpecRule, failure: Failure) -> str:
    """Which document one finding is about, or nothing where it spans several.

    Three answers and they are different facts, which is why this is not a
    guess with a default.

    The finding's own, where the rule set one: a rule applying the same test to
    the sales register and the purchase register knows which it was reading,
    and that is the only place the information exists.

    Otherwise the rule's, where the rule reads exactly one document. Nothing to
    carry there - the rule names it, so every finding it raises is about it.

    And nothing at all for a comparison. A reconciliation between the return
    and a register is not about either of them on its own, and choosing one
    would file it under a document it half concerns. Empty is the honest answer
    and the screen groups those together under their own heading.
    """
    if failure.document:
        return failure.document
    if len(rule.required_documents) == 1:
        return next(iter(rule.required_documents)).value
    return ""


@dataclass(slots=True)
class Outcome:
    """What one rule found, or why it could not look."""

    rule_id: str
    status: RuleStatus
    failures: list[Failure] = field(default_factory=list)
    evaluated: int = 0
    metrics: dict[str, str] = field(default_factory=dict)
    #: Set only when the status is NOT_RUN. Names what was missing.
    skipped_reason: str | None = None
    #: The canonical field(s) whose absence stopped this rule, where the rule
    #: knows. Prose says why to a reader; this says it to the coverage report,
    #: which turns it round and shows each missing column with the checks it
    #: cost. A rule that declines for another reason leaves it empty.
    blocked_fields: tuple[str, ...] = ()
    #: NOT_RUN because the data positively cannot answer this rule, rather than
    #: because nobody looked. The two are opposite for a finding raised earlier:
    #: a rule that could not look leaves it standing, and a rule that has
    #: established the rows are not assessable withdraws it, because the file
    #: will never confirm it and a Critical that can never be confirmed should
    #: not go on blocking sign-off.
    not_assessable: bool = False
    #: What a limitation of the file says about this finding, where one does and
    #: does not silence it. A limitation that withholds a finding already
    #: explains itself through ``not_assessable``; most limitations withhold
    #: nothing and had no way to reach the findings they explain at all.
    qualified_by: tuple[str, ...] = ()
    #: What this rule read that nobody had settled, where it read any. The same
    #: record the registry's outcome carries, and it has to be on both: the
    #: Critical half of the blocked-expense pair is ``VAT-MATH-011``, which is
    #: here, and the Medium half is a registry rule, which is there.
    rested_on: tuple[Trusted, ...] = ()

    @property
    def count(self) -> int:
        return len(self.failures)

    @property
    def reports_a_figure(self) -> bool:
        """Whether this outcome puts a money figure in front of an auditor."""
        return any(f.amount_sar is not None for f in self.failures)

    @property
    def total_amount(self) -> Decimal | None:
        amounts = [f.amount_sar for f in self.failures if f.amount_sar is not None]
        return sum(amounts, Decimal("0.00")) if amounts else None


def passed(evaluated: int = 0, **metrics: str) -> Outcome:
    """Ran over a population and found nothing wrong in it.

    A pass is a statement about rows that were examined. Where none were, this
    returns NOT_RUN instead - see :func:`app.rules.registry.examined_nothing`.
    """
    if evaluated <= 0:
        return not_run(examined_nothing(metrics))
    return Outcome(rule_id="", status=RuleStatus.PASSED, evaluated=evaluated, metrics=metrics)


def failures(items: Iterable[Failure], evaluated: int = 0, **metrics: str) -> Outcome:
    """What a rule found, or - where it examined nothing - that it did not look.

    Most rules narrow the population before testing it: only standard-rated
    lines, only credit notes, only purchases carrying input VAT. When that
    filter matches nothing the rule has tested nothing, and reporting a pass
    puts "Input VAT is charged at the standard rate - passed" on the screen for
    a register that never said how a single supply was treated. That is the one
    thing this engine exists to prevent, and it was reachable from every rule
    that counts as it goes.
    """
    found = list(items)
    if found:
        return Outcome(
            rule_id="",
            status=RuleStatus.EXCEPTION,
            failures=found,
            evaluated=evaluated,
            metrics=metrics,
        )
    if evaluated <= 0:
        return not_run(examined_nothing(metrics))
    return Outcome(rule_id="", status=RuleStatus.PASSED, evaluated=evaluated, metrics=metrics)


def not_run(reason: str, *fields: str) -> Outcome:
    """Could not run, and why. Never a pass.

    Naming the canonical field that stopped it is optional and worth doing where
    one did: it lets the coverage report state the absence once, with every
    check it cost listed under it, instead of the auditor reading the same
    missing column out of five separate sentences.
    """
    return Outcome(rule_id="", status=RuleStatus.NOT_RUN, skipped_reason=reason, blocked_fields=fields)


@dataclass(frozen=True, slots=True)
class ExceptionRow:
    """One row of the exception log, as the spec defines it."""

    rule_id: str
    description: str
    amount_sar: Decimal | None
    severity: Severity
    required_documents: tuple[str, ...]
    status: ExceptionStatus
    owner: str
    evidence_ref: str
    resolved_at: datetime | None
    #: Not in the spec's field list, and needed for every one of them: what the
    #: taxpayer is asked to do about it.
    remediation: str = ""
    #: Which document the row is from, where that is known. See
    #: :func:`document_of`.
    document: str = ""

    def as_dict(self) -> dict:
        return {
            "rule_id": self.rule_id,
            "description": self.description,
            "amount_sar": str(self.amount_sar) if self.amount_sar is not None else None,
            "severity": self.severity.value,
            "required_documents": list(self.required_documents),
            "status": self.status.value,
            "owner": self.owner,
            "evidence_ref": self.evidence_ref,
            "resolved_at": self.resolved_at.isoformat() if self.resolved_at else None,
            "remediation": self.remediation,
        }


@dataclass(frozen=True, slots=True)
class Pending:
    """A rule that cannot run yet, and what would unblock it."""

    rule_id: str
    domain: str
    severity: Severity
    waiting_for: tuple[DocumentKind, ...]
    #: Whether every document in ``waiting_for`` is needed, or any one of them
    #: would start the rule. Telling an auditor to produce four documents when
    #: one would do is the difference between a useful prompt and a wall.
    needs_all: bool = True
    #: Those of ``waiting_for`` that are attached and could not be read, with
    #: what the reading said. Waiting on a document the auditor already gave is
    #: waiting on a reason, not an upload, and the screen said "upload it".
    unreadable: tuple[tuple[DocumentKind, str], ...] = ()

    def as_dict(self) -> dict:
        return {
            "rule_id": self.rule_id,
            "domain": self.domain,
            "severity": self.severity.value,
            "waiting_for": [kind.value for kind in self.waiting_for],
            "needs_all": self.needs_all,
            "unreadable": {kind.value: reason for kind, reason in self.unreadable},
        }


@dataclass(slots=True)
class Run:
    """Everything one execution produced."""

    outcomes: list[Outcome] = field(default_factory=list)
    pending: list[Pending] = field(default_factory=list)

    def exceptions(self, *, owner: str = "") -> list[ExceptionRow]:
        """The exception log, ordered by severity then by rule.

        Ordered here rather than in the UI: what an auditor should look at
        first is a property of the finding, not of how a table happens to be
        sorted when it loads.
        """
        book = rulebook()
        rows = []
        for outcome in self.outcomes:
            if outcome.status is not RuleStatus.EXCEPTION:
                continue
            rule = book.get(outcome.rule_id)
            if rule is None:
                continue
            for failure in outcome.failures:
                rows.append(
                    ExceptionRow(
                        rule_id=rule.id,
                        description=failure.description,
                        amount_sar=failure.amount_sar,
                        severity=failure.severity or rule.severity,
                        required_documents=tuple(sorted(k.value for k in rule.required_documents)),
                        status=ExceptionStatus.OPEN,
                        owner=owner,
                        evidence_ref=failure.evidence_ref,
                        resolved_at=None,
                        remediation=failure.remediation or rule.remediation,
                        document=document_of(rule, failure),
                    )
                )
        order = {
            Severity.CRITICAL: 0,
            Severity.HIGH: 1,
            Severity.MEDIUM: 2,
            Severity.LOW: 3,
            Severity.INFO: 4,
        }
        rows.sort(key=lambda row: (order.get(row.severity, 9), row.rule_id, row.evidence_ref))
        return rows

    def blocking(self) -> list[ExceptionRow]:
        """Open exceptions that stop a return being submitted."""
        from .rulebook import blocking_severities

        severities = blocking_severities()
        return [row for row in self.exceptions() if row.severity in severities]

    def by_status(self, status: RuleStatus) -> list[Outcome]:
        return [outcome for outcome in self.outcomes if outcome.status is status]


def available_documents(ctx: RuleContext) -> set[DocumentKind]:
    """Which of the documents the engine reads this case actually holds, parsed.

    A dataset that failed to parse is not available: a rule reading it would be
    reading an empty population and reporting a clean result, which is the
    single most misleading thing this engine could do.
    """
    held = set()
    for document, dataset in _DATASET_FOR.items():
        view = ctx.datasets.get(dataset)
        if view is not None:
            held.add(document)
    return held


def run(ctx: RuleContext, *, phase: Phase | None = None, only: Iterable[str] | None = None) -> Run:
    """Executes every eligible rule, and records what the rest are waiting for.

    Eligibility is the spec's: a rule runs when all of its required documents
    are present. Anything not eligible is reported as pending with the document
    that would unblock it, rather than being silently absent - the auditor needs
    to know what one more upload would buy them.
    """
    book = rulebook()
    held = available_documents(ctx)
    wanted = set(only) if only is not None else None
    # Established before any rule looks at a row, because a limitation decides
    # which rows a rule may speak about at all.
    limitations = profile(ctx)

    outcomes: list[Outcome] = []
    pending: list[Pending] = []

    for rule in book.rules:
        if wanted is not None and rule.id not in wanted:
            continue
        if phase is not None and rule.phase is not phase:
            continue

        if not rule.eligible(held):
            waiting_for = rule.blocked_by(held)
            pending.append(
                Pending(
                    rule_id=rule.id,
                    domain=rule.domain,
                    severity=rule.severity,
                    waiting_for=waiting_for,
                    needs_all=rule.needs_all,
                    unreadable=tuple(
                        (kind, ctx.unreadable[_DATASET_FOR[kind]])
                        for kind in waiting_for
                        if _DATASET_FOR.get(kind) in ctx.unreadable
                    ),
                )
            )
            continue

        # Cleared before the rule and read after it, so a reading nobody
        # settled is attributed to the check that actually asked for it. The
        # rulebook has sixty-three rules and one of them reads a reading; the
        # other sixty-two are arithmetic and must not be made to look qualified.
        ctx.unsettled.clear()
        outcome = _explain(_limit(_execute(rule, ctx), rule, limitations), rule, limitations)
        outcome.rested_on = ctx.unsettled.trusted()
        outcomes.append(outcome)

    return Run(outcomes=outcomes, pending=pending)


def _explain(outcome: Outcome, rule: SpecRule, limitations: list[DocumentObservation]) -> Outcome:
    """Attaches what a limitation says about a finding it does not silence.

    The other half of :func:`_limit`, and the half that was missing. Suppression
    handles a limitation that makes a finding meaningless. Most do not: an
    all-negative register is either a sign convention or a quarter of reversals,
    and deciding which would be inventing an accounting convention - so the
    figures pass through unchanged and the auditor decides.

    Nothing carried the explanation to them. On a real case the observation
    said every amount on this register has an unexamined sign, and two
    Criticals elsewhere on the screen claimed a million riyals of over-declared
    input tax that were nothing but that sign, with no link between them.
    """
    said = qualifying(
        limitations,
        rule_id=rule.id,
        documents=frozenset(rule.required_documents),
        reports_a_figure=outcome.reports_a_figure,
    )
    if said:
        outcome.qualified_by = said
    return outcome


def _limit(outcome: Outcome, rule: SpecRule, limitations: list[DocumentObservation]) -> Outcome:
    """Drops the findings a document limitation makes meaningless, and says so.

    A register whose supplier identifiers were replaced before it was sent fails
    every identifier check on every row. Those findings are correct about the
    file and worthless about the taxpayer, and left standing they are a screen
    of Criticals that blocks sign-off over a fact about the export.

    Narrow deliberately. The limitation names the rows the substitution actually
    reached, so a file that scrubbed sixty of its seventy-eight identifiers has
    sixty findings dropped and eighteen still tested - and those eighteen are the
    ones most worth looking at, because they are what was left real. Suppressing
    the whole rule would discard them.

    The counts are always reported. A rule that tested less than the whole
    population must say so, and a rule left with nothing to test reports NOT_RUN
    with the limitation as its reason rather than a pass over an empty set.
    """
    covered: set[object] = set()
    reasons: list[str] = []
    for limitation in limitations:
        if not limitation.suppresses or rule.id not in limitation.qualifies:
            continue
        if not limitation.covers:
            continue
        covered |= set(limitation.covers)
        reasons.append(limitation.statement)

    if not covered:
        return outcome

    kept = [f for f in outcome.failures if f.row_id not in covered]
    dropped = len(outcome.failures) - len(kept)
    if not dropped:
        return outcome

    examined = max(outcome.evaluated - dropped, 0)
    metrics = dict(outcome.metrics)
    metrics["not_assessable"] = (
        f"{dropped} row(s) were not tested because the file does not carry a real value to "
        f"test: {' '.join(reasons)}"
    )

    if examined == 0:
        return Outcome(
            rule_id=outcome.rule_id,
            status=RuleStatus.NOT_RUN,
            evaluated=0,
            metrics=metrics,
            not_assessable=True,
            skipped_reason=(
                f"Every row this rule applies to carries a substituted value, so there is nothing "
                f"here to assess. {' '.join(reasons)} This is a limitation of the file rather than "
                f"a result about the taxpayer, and it is not a pass."
            ),
        )

    return Outcome(
        rule_id=outcome.rule_id,
        status=RuleStatus.EXCEPTION if kept else RuleStatus.PASSED,
        failures=kept,
        evaluated=examined,
        metrics=metrics,
    )


class _CountingTolerance:
    """The rule's own tolerance, counting the differences it absorbs.

    Wrapped here rather than reported by each rule, for two reasons. Twenty-one
    call sites would each have to remember to count, and the twenty-second - the
    next rule anybody writes - would not. And a rule should be written to say
    what is wrong, not to keep statistics about how it decided.

    Counts comparisons rather than rows: a rule may test a line more than once,
    and claiming rows here would overstate what was seen.
    """

    __slots__ = ("_inner", "absorbed")

    def __init__(self, inner) -> None:
        self._inner = inner
        self.absorbed = 0

    def allows(self, difference: Decimal | None, reference: Decimal | None = None) -> bool:
        permitted = self._inner.allows(difference, reference)
        if permitted and difference is not None and difference != 0:
            self.absorbed += 1
        return permitted

    def __getattr__(self, name):
        return getattr(self._inner, name)


def _execute(rule: SpecRule, ctx: RuleContext) -> Outcome:
    """One rule, with its id stamped on whatever it returned.

    An unimplemented rule reports NOT_RUN naming itself, rather than passing.
    The spec is the register of what should be checked; the absence of a
    function is a gap in the platform, and a gap that reports green is worse
    than one that reports nothing.
    """
    fn = implementation(rule.id)
    if fn is None:
        outcome = not_run(
            f"{rule.id} is declared in the rulebook but not yet implemented, so nothing was checked."
        )
        outcome.rule_id = rule.id
        return outcome

    counting = _CountingTolerance(rule.tolerance)
    try:
        outcome = fn(ctx, replace(rule, tolerance=counting))
    except Exception as error:  # noqa: BLE001 - a failing rule must not stop the rest
        outcome = not_run(f"{rule.id} could not complete: {type(error).__name__}: {error}")

    outcome.rule_id = rule.id

    # A pass that only holds because the spec's tolerance absorbed a real
    # difference is not the same statement as a pass that holds exactly, and
    # reporting both as PASSED loses the one signal that separates a register
    # rounding consistently in one direction from a register that agrees.
    if outcome.status is RuleStatus.PASSED and counting.absorbed:
        outcome.status = RuleStatus.PASS_WITH_TOLERANCE
        outcome.metrics = {
            **outcome.metrics,
            "within_tolerance": (
                f"{counting.absorbed} comparison(s) differed but by no more than "
                f"{rule.tolerance.describe()}, which the spec allows"
            ),
        }
    return outcome
