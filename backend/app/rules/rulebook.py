"""The rule spec, read as the registry it is.

``audit_rules_spec.json`` owns everything about a rule that is data: its
identity, which phase it fires in, which documents it needs, how much difference
is tolerable, how serious a breach is, and what the taxpayer is asked to do
about it. Changing a tolerance or a severity is an edit to that file and nothing
else, which is what the spec asks for.

What the JSON cannot own is the check itself. ``"expected_output_vat =
taxable_consideration * 0.15"`` is a sentence describing an intent, not
something that executes - and the gap between the two is exactly where the
judgement lives: which rows are in scope, what to do with a credit note, whether
a null is a zero or an absence. So each rule id is bound to a Python function,
and :func:`coverage` reports any drift in either direction. A test fails the
build when the two sets disagree, which is the property that actually keeps the
spec authoritative: a rule added to the JSON and never implemented would
otherwise look like a rule that passes.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from functools import lru_cache

from ..domain.documents import DocumentKind
from ..ingest.canonical import SPEC_DOCUMENTS, spec_document
from ..investigation.enums import Severity

#: The spec's severity words, in our vocabulary.
_SEVERITY: dict[str, Severity] = {
    "Critical": Severity.CRITICAL,
    "High": Severity.HIGH,
    "Medium": Severity.MEDIUM,
    "Low": Severity.LOW,
}


class Phase(StrEnum):
    """When a rule becomes eligible.

    Phase 1 runs the moment any one of the documents it applies to is mapped,
    over whichever of them are present. Phase 2 waits until every document it
    names is there - which is what makes reconciliation depend on what was
    uploaded first rather than on a fixed order. See :meth:`SpecRule.eligible`
    for why the same field is read two ways.
    """

    STANDALONE = "1"
    CROSS_DOCUMENT = "2"


class ToleranceKind(StrEnum):
    #: No difference at all is acceptable.
    EXACT = "EXACT"
    #: A fixed amount, per line or per comparison.
    ABSOLUTE = "ABSOLUTE"
    #: A percentage of the figure being tested, capped at an amount.
    CAPPED_RELATIVE = "CAPPED_RELATIVE"
    #: A count of occurrences, always zero in this spec.
    COUNT = "COUNT"


@dataclass(frozen=True, slots=True)
class Tolerance:
    """How much difference a rule accepts before it reports one.

    Parsed from the spec's own wording rather than restated, so the number an
    auditor reads in the rulebook is the number the check applies.
    """

    kind: ToleranceKind
    #: The absolute allowance, and the cap on a relative one.
    amount: Decimal = Decimal("0")
    #: The relative allowance, as a fraction.
    percentage: Decimal = Decimal("0")
    #: True when the allowance is per line rather than per comparison.
    per_item: bool = False
    #: The spec's text, kept so the UI can quote it.
    raw: str = ""

    def limit(self, reference: Decimal | None = None) -> Decimal:
        """The largest difference this tolerance permits.

        ``reference`` is the figure the percentage applies to - the reported
        amount in a reconciliation. Without one a capped-relative tolerance
        falls back to its cap, which is the stricter of the two readings.
        """
        if self.kind is ToleranceKind.CAPPED_RELATIVE:
            if reference is None:
                return self.amount
            return min(self.amount, (abs(reference) * self.percentage))
        return self.amount

    def allows(self, difference: Decimal | None, reference: Decimal | None = None) -> bool:
        if difference is None:
            return True
        return abs(difference) <= self.limit(reference)

    def describe(self) -> str:
        return self.raw or self.kind.value


@dataclass(frozen=True, slots=True)
class SpecRule:
    """One rule, exactly as the spec states it."""

    id: str
    domain: str
    phase: Phase
    required_documents: frozenset[DocumentKind]
    formula: str
    tolerance: Tolerance
    severity: Severity
    remediation: str

    def applies_to(self, available: Iterable[DocumentKind]) -> tuple[DocumentKind, ...]:
        """The rule's documents that this case actually holds."""
        held = self.required_documents & set(available)
        return tuple(sorted(held, key=lambda k: k.value))

    def eligible(self, available: Iterable[DocumentKind]) -> bool:
        """Whether this rule can run against what has been uploaded so far.

        The two phases read ``required_documents`` differently, because the spec
        uses it for two different things.

        A phase-2 rule names the documents it compares, and needs all of them:
        there is no half of a reconciliation between a return and a register.

        A phase-1 rule names the documents it *applies to*. DATA-011 lists all
        four documents that carry dates; DATA-001 lists both registers. Reading
        those as a conjunction would mean an auditor who uploads a sales
        register alone gets no completeness check and no date check on it, which
        contradicts the spec's own "validate on upload" and would show a clean
        validation screen for a file nothing had examined. So a phase-1 rule
        runs over whichever of its documents are present, and each
        implementation iterates that set rather than assuming any single one.
        """
        held = set(available)
        if self.phase is Phase.STANDALONE:
            return bool(self.required_documents & held)
        return self.required_documents <= held

    def blocked_by(self, available: Iterable[DocumentKind]) -> tuple[DocumentKind, ...]:
        """What would unblock this rule, read the same way as :meth:`eligible`.

        For a phase-1 rule any one of these would do; for a phase-2 rule all of
        them are needed. :attr:`needs_all` says which, so the auditor is not
        told to produce four documents when one would start the check.
        """
        if self.eligible(available):
            return ()
        if self.phase is Phase.STANDALONE:
            return tuple(sorted(self.required_documents, key=lambda k: k.value))
        return tuple(sorted(self.required_documents - set(available), key=lambda k: k.value))

    @property
    def needs_all(self) -> bool:
        """Whether :meth:`blocked_by` lists a conjunction or a choice."""
        return self.phase is Phase.CROSS_DOCUMENT

    @property
    def critical(self) -> bool:
        return self.severity is Severity.CRITICAL

    def as_dict(self) -> dict:
        return {
            "id": self.id,
            "domain": self.domain,
            "phase": int(self.phase.value),
            "required_documents": sorted(k.value for k in self.required_documents),
            "formula": self.formula,
            "tolerance": self.tolerance.describe(),
            "severity": self.severity.value,
            "remediation": self.remediation,
        }


@dataclass(frozen=True, slots=True)
class Rulebook:
    """Every rule the spec declares, indexed for the two firing questions."""

    rules: tuple[SpecRule, ...]

    def by_id(self) -> dict[str, SpecRule]:
        return {rule.id: rule for rule in self.rules}

    def get(self, rule_id: str) -> SpecRule | None:
        return self.by_id().get(rule_id)

    def phase(self, phase: Phase) -> tuple[SpecRule, ...]:
        return tuple(rule for rule in self.rules if rule.phase is phase)

    def eligible(self, available: Iterable[DocumentKind]) -> tuple[SpecRule, ...]:
        held = set(available)
        return tuple(rule for rule in self.rules if rule.eligible(held))

    def pending(
        self, available: Iterable[DocumentKind]
    ) -> tuple[tuple[SpecRule, tuple[DocumentKind, ...]], ...]:
        """Rules that cannot run yet, and what each is waiting for.

        The list an auditor needs in order to know what asking for one more
        document would buy them - which is a different question from what is
        wrong with what they already have.
        """
        held = set(available)
        return tuple((rule, rule.blocked_by(held)) for rule in self.rules if not rule.eligible(held))

    def needs(self, document: DocumentKind) -> tuple[SpecRule, ...]:
        """Every rule this document would unblock or contribute to."""
        return tuple(rule for rule in self.rules if document in rule.required_documents)


@lru_cache(maxsize=1)
def rulebook() -> Rulebook:
    """The spec, parsed once."""
    declared = spec_document()["rules"]
    return Rulebook(tuple(_parse(entry) for entry in declared))


def standard_rate() -> Decimal:
    """The rate the spec states, rather than one restated in code."""
    return Decimal(str(spec_document()["standard_vat_rate"]))


def exception_log_fields() -> tuple[str, ...]:
    return tuple(spec_document()["exception_log_schema"]["fields"])


def blocking_severities() -> frozenset[Severity]:
    """Severities that stop a return being submitted, per the spec."""
    declared = spec_document()["exception_log_schema"]["block_submission_on"]
    return frozenset(_SEVERITY[name] for name in declared if name in _SEVERITY)


# ------------------------------------------------------------- implementations
#: Rule id to the function that performs its check. Populated by the decorator
#: as each rule module is imported.
_IMPLEMENTATIONS: dict[str, Callable] = {}

#: What each rule's finding is called, by rule id. See :func:`implements`.
_FAULTS: dict[str, str] = {}


def implements(rule_id: str, fault: str = "") -> Callable:
    """Binds a function to a rule id from the spec, and names its finding.

    Refuses an id the spec does not declare, and refuses a second
    implementation of the same one. Both are programming errors that would
    otherwise surface as a rule quietly not running.

    ``fault`` is what to call this rule's finding on a screen: a short noun
    phrase naming what went wrong - "Duplicate invoice number", "VAT number in
    the wrong format". It is not the rule's sentence about a row, and that is
    the whole point of it existing.

    The headline used to be built by taking one finding's own sentence and
    blanking out the parts that named a row, which produced "Line … gives the
    supplier's VAT number as '…'". Readable only to somebody who already knew
    what the rule was, which is the opposite of what a headline is for - and
    the single-row case kept its full sentence, so two findings of the same
    kind read nothing alike depending on how many rows they touched.

    Beside the check rather than in the spec, for the same reason the sentence
    saying what a rule checks is: the spec owns identity, phase, documents,
    tolerance and severity, and Python owns the check. What its failure is
    called is a fact about the check.
    """

    def decorator(fn: Callable) -> Callable:
        if rulebook().get(rule_id) is None:
            raise ValueError(f"{rule_id} is not a rule in the spec.")
        if rule_id in _IMPLEMENTATIONS:
            raise ValueError(f"{rule_id} already has an implementation.")
        _IMPLEMENTATIONS[rule_id] = fn
        if fault:
            _FAULTS[rule_id] = fault
        return fn

    return decorator


def fault_of(rule_id: str) -> str:
    """What to call this rule's finding, or empty where it names none.

    Empty is a real answer and the caller falls back to what it did before,
    which is a generalised sentence. Thinner than a title and never blank.
    """
    return _FAULTS.get(rule_id, "")


def implementation(rule_id: str) -> Callable | None:
    return _IMPLEMENTATIONS.get(rule_id)


def implemented() -> frozenset[str]:
    return frozenset(_IMPLEMENTATIONS)


def what_it_checks(rule_id: str) -> str:
    """What one rule checks, in the words written on the check itself.

    The first line of the implementation's docstring, and nothing invented: it
    is already a sentence for an auditor - "The trial balance balances, at every
    tier the file states", "Every stated VATIN has the KSA structure" - written
    where the check is, by whoever wrote the check.

    It belongs here rather than in the spec, and that is rule 5 rather than an
    exception to it. The spec owns identity, phase, documents, tolerance and
    severity; Python owns the check. A sentence saying what the check does is a
    fact about the check, so it lives with the code that runs - where it cannot
    drift, because a second copy in the registry is a second copy to forget.

    Empty where a rule has no implementation, which the caller reads as "no
    better sentence than the category" rather than as a description.
    """
    found = _IMPLEMENTATIONS.get(rule_id)
    summary = (getattr(found, "__doc__", None) or "").strip().split("\n", 1)[0].strip()
    return summary


@dataclass(frozen=True, slots=True)
class Coverage:
    """How far the implementations and the spec agree."""

    #: Declared in the spec, no function bound. These look like passing rules.
    unimplemented: tuple[str, ...]
    #: Bound to a function, not in the spec. Runs but is not in the rulebook.
    orphaned: tuple[str, ...]

    @property
    def aligned(self) -> bool:
        return not self.unimplemented and not self.orphaned

    def describe(self) -> str:
        parts = []
        if self.unimplemented:
            parts.append(f"declared but not implemented: {', '.join(self.unimplemented)}")
        if self.orphaned:
            parts.append(f"implemented but not declared: {', '.join(self.orphaned)}")
        return "; ".join(parts) or "the spec and the implementations agree"


def coverage() -> Coverage:
    """Drift between the spec and the code, in both directions."""
    declared = set(rulebook().by_id())
    built = set(_IMPLEMENTATIONS)
    return Coverage(
        unimplemented=tuple(sorted(declared - built)),
        orphaned=tuple(sorted(built - declared)),
    )


# --------------------------------------------------------------------- parsing
_MIN_TOLERANCE = re.compile(r"min\(\s*([\d.]+)\s*,\s*([\d.]+)\s*%\s*\)", re.IGNORECASE)
_SAR_TOLERANCE = re.compile(r"SAR\s*([\d.]+)\s*(/\s*inv)?", re.IGNORECASE)
_COUNT_TOLERANCE = re.compile(r"^\s*0\s+\S", re.IGNORECASE)


def parse_tolerance(text: str) -> Tolerance:
    """Reads the spec's tolerance wording into something applicable.

    Parsed rather than transcribed into a table: a transcription is a second
    copy that drifts, and the whole point of the spec being the source of truth
    is that there is one number.
    """
    raw = (text or "").strip()

    capped = _MIN_TOLERANCE.search(raw)
    if capped:
        return Tolerance(
            kind=ToleranceKind.CAPPED_RELATIVE,
            amount=Decimal(capped.group(1)),
            percentage=Decimal(capped.group(2)) / Decimal("100"),
            raw=raw,
        )

    sar = _SAR_TOLERANCE.search(raw)
    if sar:
        amount = Decimal(sar.group(1))
        if amount == 0:
            return Tolerance(kind=ToleranceKind.EXACT, raw=raw)
        return Tolerance(
            kind=ToleranceKind.ABSOLUTE,
            amount=amount,
            per_item=bool(sar.group(2)),
            raw=raw,
        )

    # "0 dups", "0 gaps", "0 out-of-range" - a count, always zero in this spec.
    if _COUNT_TOLERANCE.match(raw):
        return Tolerance(kind=ToleranceKind.COUNT, raw=raw)

    # A bare number, e.g. "0.0000" for a rate.
    try:
        value = Decimal(raw)
    except (ArithmeticError, ValueError):
        return Tolerance(kind=ToleranceKind.EXACT, raw=raw)
    if value == 0:
        return Tolerance(kind=ToleranceKind.EXACT, raw=raw)
    return Tolerance(kind=ToleranceKind.ABSOLUTE, amount=value, raw=raw)


def _parse(entry: dict) -> SpecRule:
    documents = frozenset(
        SPEC_DOCUMENTS[name] for name in entry.get("required_documents", []) if name in SPEC_DOCUMENTS
    )
    severity = _SEVERITY.get(entry.get("severity", ""), Severity.MEDIUM)
    return SpecRule(
        id=entry["id"],
        domain=entry.get("domain", ""),
        phase=Phase(str(entry.get("phase", 1))),
        required_documents=documents,
        formula=entry.get("formula", ""),
        tolerance=parse_tolerance(entry.get("tolerance", "")),
        severity=severity,
        remediation=entry.get("remediation", ""),
    )
