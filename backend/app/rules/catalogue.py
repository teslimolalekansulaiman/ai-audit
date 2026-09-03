"""Every deterministic check the platform can run, grouped by the document it reads.

This is a reference view, not a run. Nothing here evaluates anything or touches
a case - it reads the two registries the engine already runs from and reports
what they declare, so a reader asking "what does this platform actually check on
a purchase register" gets the answer from the same source the engine executes
rather than from a document maintained beside it.

Two registries, because the platform runs two sets of checks:

``rulebook``
    The rules in ``app/spec/audit_rules_spec.json``, which is authoritative over
    rule identity, phase, required documents, tolerance and severity. Each one
    states a formula and the difference it tolerates, which is what makes an
    exception arguable - an auditor can disagree with the threshold.
``platform``
    The checks registered in :mod:`app.rules.registry`, which state what they
    examine in prose rather than as a formula. The analytical, pattern and
    evidence checks live here: "is this share of zero-VAT sales worth a
    question" has no threshold to state, and inventing one to fill the column
    would be inventing the rule.

Both are reported, and neither is presented as the whole. A catalogue that
showed one and called itself complete would misstate coverage in the direction
that looks thorough.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..domain.documents import DOCUMENT_KIND_LABELS, DocumentKind
from ..investigation.enums import DatasetKind
from .registry import all_rules
from .rulebook import Phase, rulebook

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
)

#: How the spec's domains and the registry's categories read to an auditor. Both
#: vocabularies are the platform's own; this is only capitalisation and spacing.
_CATEGORY_LABELS: dict[str, str] = {
    "VAT_RETURN": "VAT return",
    "SALES": "Sales",
    "PURCHASE": "Purchase",
    "RECONCILIATION": "Reconciliation",
    "ANALYTICAL": "Analytical",
    "EVIDENCE": "Evidence",
    "PATTERN": "Pattern",
    "IMPORTS": "Imports",
    "EXPORTS": "Exports",
}

_SEVERITY_LABELS: dict[str, str] = {
    "CRITICAL": "Critical",
    "HIGH": "High",
    "MEDIUM": "Medium",
    "LOW": "Low",
    "INFO": "Informational",
}


@dataclass(frozen=True, slots=True)
class CatalogueRule:
    """One check, as the platform declares it."""

    code: str
    name: str
    what_is_checked: str
    #: The condition that must hold, where the rule states one. Empty for a
    #: check whose question has no threshold - reported as absent rather than
    #: filled in with a number nobody wrote.
    expected_condition: str
    #: The difference the rule accepts before reporting one, in the spec's own
    #: wording. Empty where the rule states none.
    tolerance: str
    severity: str
    category: str
    source: str
    #: The rule's other documents. A reconciliation appears under both sides and
    #: names the other on each.
    also_requires: tuple[str, ...]
    #: Whether those others are needed before the rule runs at all. A
    #: reconciliation has no half, so it waits for both. A rule that merely
    #: applies to several documents runs over whichever are present, and saying
    #: it "needs" the rest would describe a check as blocked when it is running.
    requires_all: bool


@dataclass(frozen=True, slots=True)
class CatalogueGroup:
    document_kind: str
    label: str
    rules: tuple[CatalogueRule, ...]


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


def _rulebook_rules(kind: DatasetKind) -> list[CatalogueRule]:
    found: list[CatalogueRule] = []
    for rule in rulebook().rules:
        if kind.value not in {document.value for document in rule.required_documents}:
            continue
        others = tuple(
            sorted(_label(document) for document in rule.required_documents if document.value != kind.value)
        )
        tolerance = rule.tolerance.describe()
        found.append(
            CatalogueRule(
                code=rule.id,
                # The rulebook gives every rule an id and a domain and no
                # separate name. The id is what an auditor cites and what the
                # exception log prints, so the code stands as the name and this
                # is left empty rather than filled with a sentence nobody wrote.
                name="",
                what_is_checked=rule.domain,
                expected_condition=rule.formula,
                tolerance="" if tolerance == "EXACT" else tolerance,
                severity=_SEVERITY_LABELS.get(rule.severity.value, rule.severity.value),
                category=rule.domain,
                source="rulebook",
                also_requires=others,
                requires_all=rule.phase is not Phase.STANDALONE,
            )
        )
    return found


def _platform_rules(kind: DatasetKind) -> list[CatalogueRule]:
    found: list[CatalogueRule] = []
    for rule in all_rules():
        spec = rule.spec
        if kind not in spec.requires:
            continue
        others = tuple(sorted(_label(other) for other in spec.requires if other is not kind))
        found.append(
            CatalogueRule(
                code=spec.code,
                name=spec.name,
                what_is_checked=spec.what_is_checked,
                expected_condition="",
                tolerance="",
                severity=_SEVERITY_LABELS.get(spec.severity.value, spec.severity.value),
                category=_CATEGORY_LABELS.get(spec.category.value, spec.category.value),
                source="platform",
                also_requires=others,
                # The executor drops a check whose every dataset is not present,
                # so these are always needed together.
                requires_all=True,
            )
        )
    return found


def catalogue() -> list[CatalogueGroup]:
    """Every check the platform can run, by the document it reads.

    A document with no rule is still listed. "Nothing deterministic examines a
    purchase invoice" is the answer to a question a reader of this page is
    entitled to ask, and a group quietly omitted reads as a group that does not
    exist rather than one that is empty.
    """
    groups: list[CatalogueGroup] = []
    for kind in READ_AS_DATA:
        rules = _rulebook_rules(kind) + _platform_rules(kind)
        groups.append(
            CatalogueGroup(
                document_kind=kind.value,
                label=_label(kind),
                rules=tuple(rules),
            )
        )
    return groups
