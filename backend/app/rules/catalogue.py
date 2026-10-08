"""Every check the platform can run, by the family of question it asks.

This is a reference view, not a run. Nothing here evaluates anything or touches
a case - it reads the registries the engine already runs from and reports what
they declare, so a reader asking "what does this platform actually examine on a
purchase register" gets the answer from the same source the engine executes
rather than from a document maintained beside it.

Four families, because there are four kinds of question and an auditor reads
the answers differently:

``VALIDATION``
    Is this row right in itself? Arithmetic, format, range, dates, duplicates.
    Answerable from one document, and the only family where a failure is about
    the row it names.
``COMPLETENESS``
    Is anything missing? Fields the schema declares and the file did not carry,
    gaps in an invoice series, a schedule asked for and never returned. Every
    answer here is a fact about the *file*, and the second working rule turns on
    keeping it that way: a register that arrived with two columns removed has
    told us something about an export, not about a taxpayer.
``RECONCILIATION``
    Do two independent sources agree? A register against the return, the books
    against both, the bank against declared sales, customs against the register.
    A residual is never a finding by itself, which is why every entry here
    carries what ordinarily explains one.
``INVESTIGATION``
    Questions with no answer written in advance. The probes the engine executes
    and the flags that group findings by cause. This family is the one that must
    never be read as a list of everything the investigation can find: it is
    reasoning, and what it reaches is not bounded by what is printed here.

And five registries beneath them, because the platform runs five sets of checks:

``rulebook``
    The rules in ``app/spec/audit_rules_spec.json``, authoritative over rule
    identity, phase, required documents, tolerance and severity. Each states a
    formula and the difference it tolerates, which is what makes an exception
    arguable - an auditor can disagree with the threshold.
``platform``
    The checks registered in :mod:`app.rules.registry`, which state what they
    examine in prose rather than as a formula. The analytical, pattern and
    evidence checks live here: "is this share of zero-VAT sales worth a
    question" has no threshold to state, and inventing one to fill the column
    would be inventing the rule.
``reconciliation``
    The bridges in :mod:`app.rules.recon_catalogue`, which are deliberately
    wider than what executes: a comparison declared and reported as waiting on
    a document is an honest statement of coverage, and one quietly absent is a
    claim nobody can check.
``investigation``
    The probes in :mod:`app.probes.catalogue` and the flag definitions in
    :mod:`app.investigation.flags`.
``module``
    Checks performed by a module rather than by an entry in a registry - see
    :mod:`app.rules.declared`, which is how those modules declare themselves so
    that no sentence on this page is written for this page.

Nothing here is a complete account of what the platform can find, and the page
says so rather than implying otherwise. A catalogue that showed one registry and
called itself the whole would misstate coverage in the direction that looks
thorough; a catalogue that showed all five and implied the investigation cannot
exceed them would do the same thing one level up.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from enum import StrEnum

from ..domain.documents import DOCUMENT_KIND_LABELS, DocumentKind
from ..investigation.completeness import DECLARES as COMPLETENESS_DECLARES
from ..investigation.enums import DatasetKind, ReconciliationAvailability
from ..investigation.flags import FLAG_DEFINITIONS
from ..probes.catalogue import catalogue as probe_catalogue
from ..probes.spec import ProbeShape
from .coverage import DECLARES as COVERAGE_DECLARES
from .declared import DeclaredCheck
from .recon_catalogue import CATALOGUE as RECONCILIATIONS
from .registry import SwitchedOff, all_rules
from .rulebook import Phase, rulebook, what_it_checks

#: Documents the platform parses into rows and can therefore run a rule over.
#: Everything else an auditor attaches is held as evidence and read by a person,
#: which is a different thing from being unchecked and is said so on the page.
READ_AS_DATA: tuple[DatasetKind, ...] = (
    DatasetKind.VAT_RETURN,
    DatasetKind.SALES_REGISTER,
    DatasetKind.PURCHASE_REGISTER,
    DatasetKind.SALES_INVOICE,
    DatasetKind.PURCHASE_INVOICE,
    DatasetKind.BANK_STATEMENT,
    DatasetKind.TRIAL_BALANCE,
    DatasetKind.GENERAL_LEDGER,
    DatasetKind.POS_REPORT,
    DatasetKind.CUSTOMS_IMPORT,
    DatasetKind.CUSTOMS_EXPORT,
    # The taxpayer's own listings, which this page said nothing about for as
    # long as they have existed. Parsed into rows, bound to the register
    # schema, reachable by a probe - and absent here, so the one screen built
    # to say "this document is read and nothing in this family checks it"
    # omitted the group entirely, which reads as a document the platform does
    # not handle. The rule form refused them for the same reason, telling an
    # auditor the platform does not parse a file it had just parsed.
    DatasetKind.TAXPAYER_IMPORTS,
    DatasetKind.TAXPAYER_EXPORTS,
    DatasetKind.EXEMPT_PURCHASES,
    DatasetKind.REVERSE_CHARGE_PURCHASES,
)

#: The group a check belongs to when it reads no single document. A flag groups
#: findings from several rules across several files; a request that never came
#: back is not about any document the case holds. Filing either under a document
#: would be choosing one arbitrarily.
ACROSS_THE_CASE = ""


class CheckFamily(StrEnum):
    """The kind of question a check asks. See the module docstring."""

    VALIDATION = "VALIDATION"
    COMPLETENESS = "COMPLETENESS"
    RECONCILIATION = "RECONCILIATION"
    INVESTIGATION = "INVESTIGATION"


class Execution(StrEnum):
    """How the answer is arrived at.

    The distinction an auditor defending a finding needs first, and the one the
    screen used not to carry at all: whether a number was computed or a
    judgement was made. Kept to what something on this platform actually is -
    a vocabulary with members nothing uses would describe capabilities the
    engine does not have.
    """

    #: Computed in Python from parsed rows. Counting, summing, comparing,
    #: dates, rates, percentages.
    ARITHMETIC = "ARITHMETIC"
    #: Two populations put against each other, and what is left between them.
    MATCHING = "MATCHING"
    #: A judgement, reached by the investigation rather than by a formula. The
    #: figures underneath it are still Python's.
    REASONING = "REASONING"


FAMILY_LABELS: dict[CheckFamily, str] = {
    CheckFamily.VALIDATION: "Validation rules",
    CheckFamily.COMPLETENESS: "Completeness rules",
    CheckFamily.RECONCILIATION: "Reconciliation rules",
    CheckFamily.INVESTIGATION: "Investigation checks",
}

#: What the reader should know before reading the rows beneath. One sentence
#: about the family, never about any rule in it.
FAMILY_NOTES: dict[CheckFamily, str] = {
    CheckFamily.VALIDATION: (
        "Deterministic checks on one document at a time: arithmetic, format, dates, duplicates "
        "and ranges. They identify data and calculation problems and are not audit findings."
    ),
    CheckFamily.COMPLETENESS: (
        "What the file did not supply, and what was asked for and did not come back. Every "
        "answer in this family is a fact about the file rather than about the taxpayer, and a "
        "register exported without a column is not evidence of anything the taxpayer did."
    ),
    CheckFamily.RECONCILIATION: (
        "Whether two independent pieces of evidence tell a coherent story. A difference is not "
        "a finding: each entry names what ordinarily explains one, and what to do with a "
        "residual that survives them."
    ),
    CheckFamily.INVESTIGATION: (
        "Questions the platform asks that no single rule answers, and the causes findings are "
        "grouped under. This list is not the limit of what the investigation can find - it "
        "reasons over the whole case and regularly opens issues nobody predefined as a rule."
    ),
}

#: Which family each rulebook domain belongs to. Declared rather than guessed
#: from the code prefix, because the prefix is not reliable: DATA-011 is a
#: format check and DATA-020 is a completeness one.
_FAMILY_OF_DOMAIN: dict[str, CheckFamily] = {
    "Bank rec": CheckFamily.RECONCILIATION,
    "Bank vs sales": CheckFamily.RECONCILIATION,
    "GL reconciliation": CheckFamily.RECONCILIATION,
    "Reconciliation": CheckFamily.RECONCILIATION,
    # The return's boxes against the registers they were compiled from. Named
    # for the direction it reads in rather than for what it does, which is put
    # two documents against each other.
    "Return roll-up": CheckFamily.RECONCILIATION,
    "Data completeness": CheckFamily.COMPLETENESS,
    "Invoice completeness": CheckFamily.COMPLETENESS,
    # A gap in an invoice series is a missing invoice, which is the completeness
    # question asked of a population rather than of a row.
    "Sequence": CheckFamily.COMPLETENESS,
}

#: Which family each registry category belongs to. Everything not named here is
#: a validation check.
#:
#: ``EVIDENCE`` is here because all four of its rules put a declared figure
#: against an independent document - sampled invoices against the register, the
#: trial balance against the return. That is a reconciliation whatever the
#: category calls it, and filing them under completeness would put comparisons
#: on the tab that answers "what is missing".
_FAMILY_OF_CATEGORY: dict[str, CheckFamily] = {
    "RECONCILIATION": CheckFamily.RECONCILIATION,
    "EVIDENCE": CheckFamily.RECONCILIATION,
}

#: How the spec's domains and the registry's categories read to an auditor. Both
#: vocabularies are the platform's own; this is only capitalisation and spacing.
_CATEGORY_LABELS: dict[str, str] = {
    "VAT_RETURN": "VAT return",
    "SALES": "Sales",
    "PURCHASE": "Purchase",
    "RECONCILIATION": "Reconciliation",
    "ANALYTICAL": "Analytical",
    "COMPLIANCE": "Compliance",
    "EVIDENCE": "Evidence",
    "PATTERN": "Pattern",
    "IMPORTS": "Imports",
    "EXPORTS": "Exports",
    "BANK": "Bank",
    "LEDGER": "Ledger",
}

_SEVERITY_LABELS: dict[str, str] = {
    "CRITICAL": "Critical",
    "HIGH": "High",
    "MEDIUM": "Medium",
    "LOW": "Low",
    "INFO": "Informational",
}

_AVAILABILITY_LABELS: dict[ReconciliationAvailability, str] = {
    ReconciliationAvailability.READY: "Runs today",
    ReconciliationAvailability.PARTIAL: "Runs in part",
    ReconciliationAvailability.FUTURE: "Declared, not executed",
}


@dataclass(frozen=True, slots=True)
class CatalogueCheck:
    """One check, as the platform declares it."""

    code: str
    name: str
    family: CheckFamily
    what_is_checked: str
    #: The condition that must hold, where the check states one. Empty for one
    #: whose question has no threshold - reported as absent rather than filled
    #: in with a number nobody wrote.
    expected_condition: str
    #: The difference it accepts before reporting one, in its own wording.
    #: Empty where it states none.
    tolerance: str
    severity: str
    category: str
    source: str
    execution: Execution
    #: The check's other documents. A reconciliation appears under both sides
    #: and names the other on each.
    also_requires: tuple[str, ...]
    #: Whether those others are needed before it runs at all. A reconciliation
    #: has no half, so it waits for both. A check that merely applies to several
    #: documents runs over whichever are present, and saying it "needs" the rest
    #: would describe a check as blocked when it is running.
    requires_all: bool
    #: Documents whose arrival would settle an exception from this check. Taken
    #: from what the check itself declares; empty where it declares none, never
    #: guessed from the subject matter.
    settled_by: tuple[str, ...] = ()
    #: Tags the regulatory layer retrieves on. Never a citation: an article
    #: attached to a numerical difference would be a fabricated basis, and this
    #: page must not be the place that invents one.
    regulatory_tags: tuple[str, ...] = ()
    #: Whether this comparison runs today, in part, or is declared and waiting.
    #: Empty outside the reconciliation family, where everything listed runs.
    availability: str = ""
    #: Prose the check declares that has no column of its own, as label and
    #: text. Labelled pairs rather than five more fields, because the five
    #: sentences a reconciliation carries would be empty on the other 163.
    detail: tuple[tuple[str, str], ...] = ()
    #: Set when somebody turned this check off. The reason travels with it.
    switched_off: SwitchedOff | None = None
    #: Whether it *can* be turned off. False for everything the platform ships:
    #: an office that can switch off the checks it finds inconvenient still
    #: signs the case off green, and nothing on the screen would say why.
    switchable: bool = False

    @property
    def active(self) -> bool:
        return self.switched_off is None


@dataclass(frozen=True, slots=True)
class CatalogueGroup:
    document_kind: str
    label: str
    rules: tuple[CatalogueCheck, ...]


@dataclass(frozen=True, slots=True)
class CatalogueFamily:
    family: CheckFamily
    label: str
    note: str
    groups: tuple[CatalogueGroup, ...]

    @property
    def total(self) -> int:
        return sum(len(group.rules) for group in self.groups)


def _label(kind: DocumentKind | DatasetKind) -> str:
    """The display name for a document, from either of the two taxonomies.

    They overlap but are not the same set: ``DocumentKind`` covers everything an
    auditor may attach, ``DatasetKind`` only what is parsed into rows. Taking
    either avoids converting between them, which would raise the day a rulebook
    rule names a document the parser has no kind for - and take the whole page
    down to report a rule it could not label.
    """
    try:
        return DOCUMENT_KIND_LABELS[DocumentKind(kind.value)]
    except (ValueError, KeyError):
        return kind.value.replace("_", " ").capitalize()


def _others(reads: set[str], here: str) -> tuple[str, ...]:
    return tuple(sorted(_label(DatasetKind(value)) for value in reads if value != here))


# ------------------------------------------------------------------ rulebook
def _rulebook_checks() -> list[tuple[set[str], CatalogueCheck]]:
    found: list[tuple[set[str], CatalogueCheck]] = []
    for rule in rulebook().rules:
        reads = {document.value for document in rule.required_documents}
        family = _FAMILY_OF_DOMAIN.get(rule.domain, CheckFamily.VALIDATION)
        tolerance = rule.tolerance.describe()
        found.append(
            (
                reads,
                CatalogueCheck(
                    code=rule.id,
                    # The rulebook gives every rule an id and a domain and no
                    # separate name. The id is what an auditor cites and what
                    # the exception log prints, so the code stands as the name
                    # and this is left empty rather than filled with a sentence
                    # nobody wrote.
                    name="",
                    family=family,
                    # What the check says it checks, falling back to its
                    # category where nothing implements it.
                    #
                    # The domain alone was the whole of this column, and a
                    # domain is shared: every trial balance integrity rule read
                    # "Trial balance integrity", every format rule "Format/
                    # range". A reader scanning for the check that compares a
                    # sheet's totals with its rows found two identical rows and
                    # could not tell which was which - on the page whose entire
                    # job is to say what this engine examines.
                    what_is_checked=what_it_checks(rule.id) or rule.domain,
                    expected_condition=rule.formula,
                    tolerance="" if tolerance == "EXACT" else tolerance,
                    severity=_SEVERITY_LABELS.get(rule.severity.value, rule.severity.value),
                    category=rule.domain,
                    source="rulebook",
                    execution=(
                        Execution.MATCHING if family is CheckFamily.RECONCILIATION else Execution.ARITHMETIC
                    ),
                    also_requires=(),
                    requires_all=rule.phase is not Phase.STANDALONE,
                ),
            )
        )
    return found


# ------------------------------------------------------------------ platform
def _platform_checks() -> list[tuple[set[str], CatalogueCheck]]:
    found: list[tuple[set[str], CatalogueCheck]] = []
    for rule in all_rules():
        spec = rule.spec
        reads = {kind.value for kind in spec.requires}
        family = _FAMILY_OF_CATEGORY.get(spec.category.value, CheckFamily.VALIDATION)
        found.append(
            (
                reads,
                CatalogueCheck(
                    code=spec.code,
                    name=spec.name,
                    family=family,
                    what_is_checked=spec.what_is_checked,
                    expected_condition="",
                    tolerance="",
                    severity=_SEVERITY_LABELS.get(spec.severity.value, spec.severity.value),
                    category=_CATEGORY_LABELS.get(spec.category.value, spec.category.value),
                    source="platform",
                    execution=(
                        Execution.MATCHING if family is CheckFamily.RECONCILIATION else Execution.ARITHMETIC
                    ),
                    also_requires=(),
                    # The executor drops a check whose every dataset is not
                    # present, so these are always needed together.
                    requires_all=True,
                    settled_by=tuple(_label(kind) for kind in spec.evidence_hints),
                    regulatory_tags=spec.regulatory_tags,
                ),
            )
        )
    return found


# ------------------------------------------------------------ reconciliations
def _reconciliation_checks() -> list[tuple[set[str], CatalogueCheck]]:
    found: list[tuple[set[str], CatalogueCheck]] = []
    for spec in RECONCILIATIONS:
        detail: list[tuple[str, str]] = [("Why it is drawn", spec.why), ("What it proves", spec.means)]
        if spec.explains:
            detail.append(("What ordinarily explains a difference", "; ".join(spec.explains)))
        if spec.next_step:
            detail.append(("What to do with what is left", spec.next_step))
        if spec.request_if_unresolved:
            detail.append(("Ask for, only if still open", spec.request_if_unresolved))
        for precondition in spec.needs:
            detail.append((f"Waits on ({precondition.blocker.value.lower()})", precondition.says))
        found.append(
            (
                {kind.value for kind in spec.requires},
                CatalogueCheck(
                    code=spec.kind.value,
                    name=spec.title,
                    family=CheckFamily.RECONCILIATION,
                    what_is_checked=spec.why,
                    expected_condition="",
                    tolerance="",
                    # A bridge has no severity of its own. What a residual means
                    # is decided when there is one, against what explains it.
                    severity="",
                    category="Reconciliation",
                    source="reconciliation",
                    execution=Execution.MATCHING,
                    also_requires=(),
                    # A comparison has no half.
                    requires_all=True,
                    settled_by=tuple(_label(kind) for kind in spec.unlocked_by),
                    regulatory_tags=spec.legal,
                    availability=_AVAILABILITY_LABELS[spec.availability],
                    detail=tuple(detail),
                ),
            )
        )
    return found


# ------------------------------------------------------------- investigation
def _probe_checks() -> list[tuple[set[str], CatalogueCheck]]:
    found: list[tuple[set[str], CatalogueCheck]] = []
    for probe in probe_catalogue():
        detail = [("Why it is asked", probe.rationale)]
        if probe.question:
            detail.insert(0, ("The question", probe.question))
        reads = {probe.dataset.value}
        if probe.against is not None:
            reads.add(probe.against.dataset.value)
        found.append(
            (
                reads,
                CatalogueCheck(
                    code=probe.key,
                    name=probe.title,
                    family=CheckFamily.INVESTIGATION,
                    what_is_checked=probe.describe(),
                    expected_condition=(
                        probe.threshold.describe(as_share=probe.shape is ProbeShape.SHARE)
                        if probe.threshold is not None
                        else ""
                    ),
                    tolerance="",
                    # A probe measures. Whether what it measured matters is the
                    # investigation's to decide, and a severity printed here
                    # would decide it in advance.
                    severity="",
                    category="Probe",
                    source="investigation",
                    execution=(
                        Execution.MATCHING if probe.shape is ProbeShape.COMPARE else Execution.ARITHMETIC
                    ),
                    also_requires=(),
                    requires_all=probe.against is not None,
                    settled_by=tuple(_label(kind) for kind in probe.needs),
                    detail=tuple(detail),
                ),
            )
        )
    return found


def _flag_checks() -> list[tuple[set[str], CatalogueCheck]]:
    """The causes findings are grouped under.

    Listed because leaving them out would present consolidation as something
    that happens invisibly. A flag reads no document of its own - it is the
    cause several checks turn out to be about - so it groups across the case.
    """
    found: list[tuple[set[str], CatalogueCheck]] = []
    for definition in FLAG_DEFINITIONS:
        detail = [("Why it is flagged", definition.why_flagged)]
        if definition.recommended_step:
            detail.append(("Recommended step", definition.recommended_step))
        raised_by = (*definition.contributing_rules, *definition.context_rules)
        if raised_by:
            detail.append(("Raised by", ", ".join(raised_by)))
        elif definition.covers_reconciliations:
            # No rule measures it: the comparison does, and raises it where a
            # material difference nothing on the case accounts for remains.
            detail.append(
                (
                    "Raised by",
                    "A material residual on the comparison of the same name, which no rule measures",
                )
            )
        if definition.superseding_rules:
            detail.append(("Measured instead by, once they fire", ", ".join(definition.superseding_rules)))
        if not definition.vat_impact_calculable:
            detail.append(
                (
                    "VAT effect",
                    "Not calculable from this flag. Reported as unknown rather than as a zero.",
                )
            )
        found.append(
            (
                set(),
                CatalogueCheck(
                    code=definition.code,
                    name=definition.title,
                    family=CheckFamily.INVESTIGATION,
                    what_is_checked=definition.observation,
                    expected_condition="",
                    tolerance="",
                    severity=_SEVERITY_LABELS.get(
                        definition.base_severity.value, definition.base_severity.value
                    ),
                    category="Flag",
                    source="investigation",
                    execution=Execution.REASONING,
                    also_requires=(),
                    requires_all=False,
                    settled_by=definition.evidence_missing,
                    regulatory_tags=definition.regulatory_tags,
                    detail=tuple(detail),
                ),
            )
        )
    return found


# ------------------------------------------------------------------- modules
def _module_checks(
    declared: tuple[DeclaredCheck, ...], family: CheckFamily, execution: Execution
) -> list[tuple[set[str], CatalogueCheck]]:
    return [
        (
            set(),
            CatalogueCheck(
                code=check.code,
                name=check.name,
                family=family,
                what_is_checked=check.what_is_checked,
                expected_condition="",
                tolerance="",
                severity="",
                category="File",
                source="module",
                execution=execution,
                also_requires=(),
                requires_all=False,
                settled_by=check.settled_by,
                detail=(("What it means", check.means),) if check.means else (),
            ),
        )
        for check in declared
    ]


def _everything() -> list[tuple[set[str], CatalogueCheck]]:
    return [
        *_rulebook_checks(),
        *_platform_checks(),
        *_reconciliation_checks(),
        *_probe_checks(),
        *_flag_checks(),
        *_module_checks(COMPLETENESS_DECLARES, CheckFamily.COMPLETENESS, Execution.MATCHING),
        *_module_checks(COVERAGE_DECLARES, CheckFamily.COMPLETENESS, Execution.ARITHMETIC),
    ]


def _grouped(entries: list[tuple[set[str], CatalogueCheck]]) -> tuple[CatalogueGroup, ...]:
    """One group per readable document, plus one for what reads no document.

    A readable document with no check in this family is still a group. "Nothing
    in this family examines a purchase invoice" is the answer a transparency
    page exists to give, and a group quietly omitted reads as a document the
    platform does not handle rather than one it checks nothing on.
    """
    groups: list[CatalogueGroup] = []
    for kind in READ_AS_DATA:
        here = [
            replace(check, also_requires=_others(reads, kind.value)) if len(reads) > 1 else check
            for reads, check in entries
            if kind.value in reads
        ]
        groups.append(CatalogueGroup(document_kind=kind.value, label=_label(kind), rules=tuple(here)))
    across = tuple(check for reads, check in entries if not reads)
    if across:
        groups.append(
            CatalogueGroup(
                document_kind=ACROSS_THE_CASE,
                label="Across the whole case",
                rules=across,
            )
        )
    return tuple(groups)


def every_check() -> tuple[CatalogueCheck, ...]:
    """Every check the platform declares, each once, whatever family it is in.

    :func:`catalogue` groups by document and repeats a check that reads two;
    :func:`families` splits by family. This is the flat set, which is what a
    caller asking "does each of these rest on a provision?" needs - a question
    that must not be answerable for one family and silent for another, because
    that is how the wrong articles went unnoticed on one screen while another
    had none at all.
    """
    found: dict[str, CatalogueCheck] = {}
    for _, check in _everything():
        found.setdefault(check.code, check)
    return tuple(found.values())


def families() -> list[CatalogueFamily]:
    """Every check the platform can run, by family and then by document."""
    entries = _everything()
    return [
        CatalogueFamily(
            family=family,
            label=FAMILY_LABELS[family],
            note=FAMILY_NOTES[family],
            groups=_grouped([entry for entry in entries if entry[1].family is family]),
        )
        for family in CheckFamily
    ]


def catalogue() -> list[CatalogueGroup]:
    """The validation family, by the document each check reads.

    Kept as its own entrance because it is the question the page was built to
    answer and the one most often asked of it. The comparisons that used to
    appear here now answer under reconciliation, where what explains a
    difference is printed beside the difference.
    """
    entries = _everything()
    return list(_grouped([entry for entry in entries if entry[1].family is CheckFamily.VALIDATION]))
