"""Consolidating rule results into audit flags.

The engine can produce hundreds of rule exceptions. An auditor cannot work a
list of hundreds, so related results are consolidated into a small number of
flags - the difference between a screen that gets used and one that does not.

A flag is not a finding. It is an issue worth attention, supported by named
rule results, carrying its evidence gap and a recommended next step. Only an
auditor decision turns one into a finding.
"""

from dataclasses import dataclass, field
from decimal import Decimal

from ..domain.documents import DocumentKind
from ..domain.money import quantise
from ..rules.registry import ExecutedRule
from .enums import (
    SEVERITY_ORDER,
    EvidenceStatus,
    FlagStatus,
    LifecycleTransition,
    ReconciliationSide,
    RuleCategory,
    RuleStatus,
    Severity,
)


@dataclass(frozen=True, slots=True)
class SamplingPolicy:
    """How a targeted sample is chosen. Recorded so it can be reproduced."""

    method: str = "RISK_RANKED"
    max_items: int = 12
    criteria: tuple[str, ...] = ("VAT_IMPACT", "VALUE")


@dataclass(frozen=True, slots=True)
class EvidenceStrategy:
    """What to ask for, and the audit question it must answer."""

    document_kind: DocumentKind
    proves: str
    priority: str
    sampling: SamplingPolicy = field(default_factory=SamplingPolicy)
    #: Rules whose exceptions form the population. Empty means the whole flag.
    population_rules: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class FlagDefinition:
    code: str
    title: str
    base_severity: Severity
    #: Rule codes whose exceptions or warnings raise this flag.
    contributing_rules: tuple[str, ...]
    observation: str
    why_flagged: str
    recommended_step: str
    evidence_missing: tuple[str, ...] = ()
    strategies: tuple[EvidenceStrategy, ...] = ()
    #: Rules that corroborate the flag from another angle. They raise it and are
    #: listed against it, but never add to its amounts: the same difference
    #: measured a second way is one problem, not two.
    context_rules: tuple[str, ...] = ()
    #: Rules that, once they fire, replace the base rules for measuring what is
    #: still outstanding. This is how a flag partially resolves: the original
    #: population stays visible, but the amount reflects what evidence has not
    #: yet settled.
    superseding_rules: tuple[str, ...] = ()
    #: When False the flag reports no VAT impact rather than a misleading zero.
    vat_impact_calculable: bool = True
    regulatory_tags: tuple[str, ...] = ()
    #: Which reconciliation sides this flag *is* the issue for.
    #:
    #: Declared rather than inferred, and it exists to stop one disagreement
    #: reaching an auditor several times. A purchase gap is noticed by a rule,
    #: by the bridge that would not close, and by the triangle that names which
    #: of the three sources is the odd one out. Those are three keys for one
    #: economic fact, so nothing collapsed them and the screen showed the same
    #: gap as three separate questions beside the issue that is also about it.
    #: Naming the side here is what lets all of them resolve to this flag.
    covers_sides: tuple[ReconciliationSide, ...] = ()


_CRITICAL = "CRITICAL"
_HIGH = "HIGH"
_MEDIUM = "MEDIUM"
_LOW = "LOW"

FLAG_DEFINITIONS: tuple[FlagDefinition, ...] = (
    FlagDefinition(
        code="SALES-RECON",
        covers_sides=(ReconciliationSide.SALES,),
        title="Sales register does not reconcile to VAT Return",
        base_severity=Severity.CRITICAL,
        contributing_rules=("RC-SAL-001", "RC-SAL-002", "EV-TB-001", "EV-TB-002"),
        context_rules=("EV-TB-001", "EV-TB-002"),
        observation="The sales value and output VAT declared on the return do not agree with the "
        "totals reconstructed from the sales register.",
        why_flagged="Total sales and output VAT were reconstructed by summing the register and compared "
        "with the declared boxes. The remaining difference is beyond the aggregate tolerance.",
        recommended_step="Obtain the general ledger and trial balance to establish which figure the "
        "accounting records support, and whether the difference is timing or omission.",
        evidence_missing=(
            "Accounting records supporting the declared figure",
            "Explanation of any adjustment made outside the register",
        ),
        strategies=(
            EvidenceStrategy(
                DocumentKind.TRIAL_BALANCE,
                "which figure the accounting records support for the period",
                _CRITICAL,
                SamplingPolicy("FULL_POPULATION", 1, ("PERIOD",)),
            ),
            EvidenceStrategy(
                DocumentKind.GENERAL_LEDGER,
                "the entries making up declared sales, and any posted outside the register",
                _HIGH,
                SamplingPolicy("FULL_POPULATION", 1, ("PERIOD",)),
            ),
        ),
        regulatory_tags=("taxable supplies", "output vat", "record keeping"),
    ),
    FlagDefinition(
        code="OUTPUT-VAT-CALC",
        title="Potential output VAT calculation difference",
        base_severity=Severity.HIGH,
        # VR-CAL-001 was here and recomputed the return's own output VAT from
        # its own amount. The return is the authority's record of what was
        # filed, so that comparison asked whether ZATCA's figure agreed with
        # itself and reported the answer against the taxpayer.
        contributing_rules=("SR-RAT-001", "SR-ARI-001"),
        observation="Output VAT does not follow from the amounts it is charged on in the register.",
        why_flagged="Each register line was checked for base + VAT = total within the line "
        "tolerance, and against the standard rate for the period.",
        recommended_step="Obtain the affected sales invoices to establish the amount actually charged.",
        evidence_missing=("Sales invoices for the affected transactions",),
        strategies=(
            EvidenceStrategy(
                DocumentKind.SALES_INVOICE,
                "the VAT actually charged on each affected invoice",
                _HIGH,
                SamplingPolicy("RISK_RANKED", 12, ("VAT_IMPACT", "VALUE", "UNUSUAL_RATE")),
                population_rules=("SR-RAT-001", "SR-ARI-001"),
            ),
        ),
        regulatory_tags=("output vat", "tax rate", "tax invoice"),
    ),
    FlagDefinition(
        code="ZERO-VAT-TREATMENT",
        title="Zero-VAT sales require tax-treatment validation",
        base_severity=Severity.HIGH,
        contributing_rules=("SR-ZRO-001", "AN-ZRO-001", "EV-INV-001"),
        observation="Sales lines carry no VAT. The register has no tax-treatment field, so they cannot "
        "be classified as zero-rated, exempt, export or out of scope.",
        why_flagged="Lines with VAT of zero and a non-zero base were counted and valued. No conclusion "
        "about their treatment has been drawn.",
        recommended_step="Obtain a sample of the underlying invoices and any export evidence to establish "
        "the treatment actually applied.",
        evidence_missing=(
            "Sales invoices for the zero-VAT transactions",
            "Evidence supporting the treatment claimed, such as proof of export",
        ),
        strategies=(
            EvidenceStrategy(
                DocumentKind.SALES_INVOICE,
                "whether each supply meets a zero-rating, exemption or export condition",
                _HIGH,
                SamplingPolicy("RISK_RANKED", 12, ("VALUE", "ZERO_VAT", "UNUSUAL_COUNTERPARTY")),
                population_rules=("SR-ZRO-001", "EV-INV-001"),
            ),
            EvidenceStrategy(
                DocumentKind.EXPORT_DOCUMENTATION,
                "that the goods left the Kingdom where export treatment is claimed",
                _HIGH,
                SamplingPolicy("RISK_RANKED", 8, ("VALUE",)),
                population_rules=("SR-ZRO-001",),
            ),
        ),
        # An impact exists only if the treatment turns out to be wrong, which no
        # evidence has yet shown. Reporting one now would be an invention.
        # Once invoices arrive, what remains unevidenced is the live figure.
        superseding_rules=("EV-INV-001",),
        vat_impact_calculable=False,
        regulatory_tags=("zero rated", "exempt", "export", "evidence"),
    ),
    FlagDefinition(
        code="PURCHASE-RECON",
        covers_sides=(ReconciliationSide.PURCHASES,),
        title="Material purchase reconciliation difference",
        base_severity=Severity.HIGH,
        contributing_rules=("RC-PUR-001", "RC-PUR-002"),
        observation="Declared purchases or input VAT do not agree with the purchase register after "
        "import and reverse-charge VAT have been added as reconciling items.",
        why_flagged="Purchases and input VAT were reconstructed from the register; import VAT and "
        "reverse-charge VAT declared on the return were added, since neither appears on a "
        "purchase-register line.",
        recommended_step="Obtain the general ledger and, where imports are involved, the customs records.",
        evidence_missing=(
            "Accounting records supporting declared purchases",
            "Customs documentation for imports",
        ),
        strategies=(
            EvidenceStrategy(
                DocumentKind.GENERAL_LEDGER,
                "the entries making up declared purchases and input VAT",
                _HIGH,
                SamplingPolicy("FULL_POPULATION", 1, ("PERIOD",)),
            ),
            EvidenceStrategy(
                DocumentKind.CUSTOMS_IMPORT,
                "the import values and VAT accounted for at customs",
                _MEDIUM,
                SamplingPolicy("RISK_RANKED", 10, ("VALUE",)),
            ),
        ),
        regulatory_tags=("input tax", "import", "reverse charge"),
    ),
    FlagDefinition(
        code="INPUT-VAT-DEDUCTIBILITY",
        title="Input VAT deductibility requires confirmation",
        base_severity=Severity.MEDIUM,
        contributing_rules=("PR-BLK-001", "PR-ARI-001", "PR-RAT-001"),
        observation="Purchases described in terms often associated with non-deductible input VAT, or "
        "carrying VAT that does not follow from the amount.",
        why_flagged="Descriptions were screened for entertainment and similar categories, and invoice "
        "arithmetic and rate bands were checked. The register carries no field confirming "
        "deductibility, so this is an indicator only.",
        recommended_step="Obtain the affected purchase invoices to establish the nature of the expense.",
        evidence_missing=(
            "Purchase invoices for the affected transactions",
            "Confirmation of the business purpose of the expense",
        ),
        strategies=(
            EvidenceStrategy(
                DocumentKind.PURCHASE_INVOICE,
                "the nature of each expense and whether its input VAT is deductible",
                _HIGH,
                SamplingPolicy("RISK_RANKED", 10, ("VAT_IMPACT", "VALUE")),
                population_rules=("PR-BLK-001", "PR-ARI-001", "PR-RAT-001"),
            ),
        ),
        regulatory_tags=("input tax", "non-deductible", "blocked expenses"),
    ),
    FlagDefinition(
        code="DUP-PURCHASE",
        title="Duplicate purchase invoices identified",
        base_severity=Severity.HIGH,
        contributing_rules=("PR-DUP-001",),
        observation="Purchase lines matching on invoice number, supplier and amount.",
        why_flagged="Lines were grouped on all three keys together; matching on the invoice number alone "
        "produces false matches where numbering restarts per supplier.",
        recommended_step="Obtain the underlying invoices to confirm whether input VAT was claimed twice.",
        evidence_missing=(
            "Purchase invoices for the duplicated references",
            "Payment evidence showing whether both were settled",
        ),
        strategies=(
            EvidenceStrategy(
                DocumentKind.PURCHASE_INVOICE,
                "whether the duplicated entries represent one supply or two",
                _HIGH,
                SamplingPolicy("RISK_RANKED", 10, ("VAT_IMPACT", "VALUE")),
            ),
            EvidenceStrategy(
                DocumentKind.PAYMENT_EVIDENCE,
                "whether both entries were paid",
                _MEDIUM,
                SamplingPolicy("RISK_RANKED", 6, ("VALUE",)),
            ),
        ),
        regulatory_tags=("input tax", "duplicate claim"),
    ),
    FlagDefinition(
        code="DUP-SALES",
        title="Duplicate sales invoices identified",
        base_severity=Severity.MEDIUM,
        contributing_rules=("SR-DUP-001",),
        observation="Sales lines matching on invoice number, customer and amount.",
        why_flagged="Duplicated sales may indicate a register error rather than a VAT error, but they "
        "distort the reconstruction the reconciliation depends on.",
        recommended_step="Confirm whether the duplicated lines are a register artefact or genuine supplies.",
        evidence_missing=("Sales invoices for the duplicated references",),
        strategies=(
            EvidenceStrategy(
                DocumentKind.SALES_INVOICE,
                "whether the duplicated entries represent one supply or two",
                _MEDIUM,
                SamplingPolicy("RISK_RANKED", 8, ("VALUE",)),
            ),
        ),
        regulatory_tags=("tax invoice",),
    ),
    FlagDefinition(
        code="PERIOD-ALLOCATION",
        title="Transactions potentially reported in the incorrect period",
        base_severity=Severity.MEDIUM,
        contributing_rules=("SR-PER-001", "PR-PER-001"),
        observation="Invoices dated outside the period under audit appear in the register for it.",
        why_flagged="Invoice dates were compared with the return period. The register carries only an "
        "invoice date, so the tax point cannot be determined from it - this may be a timing "
        "difference rather than an error.",
        recommended_step="Obtain the invoices and any contracts to establish the time of supply.",
        evidence_missing=(
            "Invoices for the transactions outside the period",
            "Contracts or delivery evidence establishing the time of supply",
        ),
        strategies=(
            EvidenceStrategy(
                DocumentKind.SALES_INVOICE,
                "the time of supply for each transaction near the period boundary",
                _MEDIUM,
                SamplingPolicy("RISK_RANKED", 8, ("PERIOD_BOUNDARY", "VALUE")),
                population_rules=("SR-PER-001",),
            ),
        ),
        regulatory_tags=("tax point", "time of supply"),
    ),
    FlagDefinition(
        code="PRIOR-PERIOD-ADJUSTMENT",
        title="Unusual previous-period adjustment",
        base_severity=Severity.HIGH,
        contributing_rules=("VR-ADJ-001",),
        observation="The correction claimed for a previous period exceeds the limit for correcting an "
        "error in a subsequent return.",
        why_flagged="The declared correction was compared with the permitted limit.",
        recommended_step="Obtain the adjustment schedule and the previous return to establish what the "
        "correction relates to and whether an amended return was required.",
        evidence_missing=(
            "Adjustment schedule and its calculation",
            "The previous VAT return being corrected",
        ),
        strategies=(
            EvidenceStrategy(
                DocumentKind.ADJUSTMENT_SCHEDULE,
                "what the correction relates to and how it was calculated",
                _HIGH,
                SamplingPolicy("FULL_POPULATION", 1, ("PERIOD",)),
            ),
            EvidenceStrategy(
                DocumentKind.PREVIOUS_VAT_RETURN,
                "the figures originally declared for the corrected period",
                _MEDIUM,
                SamplingPolicy("FULL_POPULATION", 1, ("PERIOD",)),
            ),
        ),
        regulatory_tags=("correction", "amended return"),
    ),
    FlagDefinition(
        code="DATA-QUALITY",
        title="Register data quality limits the analysis",
        base_severity=Severity.MEDIUM,
        contributing_rules=(
            "SR-STR-001",
            "PR-STR-001",
            "SR-CMP-001",
            "SR-CMP-002",
            "PR-CMP-001",
            "PR-CMP-002",
            "PR-CMP-003",
        ),
        observation="Required fields are missing from the registers, which limits what can be concluded.",
        why_flagged="Column mapping and per-row completeness were checked against the expected register "
        "structure.",
        recommended_step="Request a complete register before drawing conclusions from the reconciliation.",
        evidence_missing=("A complete register with all required fields populated",),
        strategies=(
            EvidenceStrategy(
                DocumentKind.SUPPORTING_SCHEDULE,
                "the missing register fields",
                _MEDIUM,
                SamplingPolicy("FULL_POPULATION", 1, ("PERIOD",)),
            ),
        ),
        vat_impact_calculable=False,
        regulatory_tags=("record keeping",),
    ),
    FlagDefinition(
        code="CREDIT-NOTES",
        title="Adjustments to earlier supplies require confirmation",
        base_severity=Severity.LOW,
        contributing_rules=("SR-NEG-001", "PR-NEG-001", "SR-CRN-001", "PR-CRN-001"),
        observation="The registers carry adjustments to supplies, or negative lines the register does "
        "not explain.",
        why_flagged="Two things are gathered here. A credit note naming an invoice that is not in the "
        "register reduces a supply this period cannot show. A negative line naming no invoice at all is "
        "most likely a credit note, but the register carries nothing to confirm it.",
        recommended_step="Obtain the credit notes to confirm the adjustment and its period.",
        evidence_missing=("Credit notes for the lines identified",),
        strategies=(
            EvidenceStrategy(
                DocumentKind.CREDIT_NOTE,
                "that each negative line is a valid credit note in the right period",
                _LOW,
                SamplingPolicy("RISK_RANKED", 6, ("VALUE",)),
            ),
        ),
        regulatory_tags=("credit note", "adjustment"),
    ),
    FlagDefinition(
        code="REFUND-POSITION",
        title="Period is a net refund position",
        base_severity=Severity.MEDIUM,
        contributing_rules=("AN-REF-001",),
        observation="The return claims a net refund for the period.",
        why_flagged="Net VAT due is negative.",
        recommended_step="Confirm the input VAT giving rise to the refund is properly supported.",
        evidence_missing=("Support for the input VAT claimed",),
        strategies=(
            EvidenceStrategy(
                DocumentKind.PURCHASE_INVOICE,
                "that the input VAT claimed is supported by valid tax invoices",
                "MEDIUM",
                SamplingPolicy("RISK_RANKED", 12, ("VAT_IMPACT", "VALUE")),
            ),
        ),
        regulatory_tags=("refund", "input tax"),
    ),
)

DEFINITIONS_BY_CODE: dict[str, FlagDefinition] = {d.code: d for d in FLAG_DEFINITIONS}

#: Which flag a rule belongs to. Every way a rule can reach a flag counts:
#: contributing, corroborating from another angle, or superseding the base
#: rules once evidence arrives. A rule in none of them raises no flag, and the
#: signals layer leaves its question standing rather than attaching it to
#: nothing.
FLAG_OF_RULE: dict[str, str] = {
    rule: definition.code
    for definition in FLAG_DEFINITIONS
    for rule in (
        *definition.contributing_rules,
        *definition.context_rules,
        *definition.superseding_rules,
    )
}

#: Which flag is the issue for one reconciliation side. The other half of the
#: same collapse: a bridge that would not close and a triangle naming the odd
#: source out are the same disagreement the rules raised, seen from two more
#: angles.
FLAG_OF_SIDE: dict[ReconciliationSide, str] = {
    side: definition.code for definition in FLAG_DEFINITIONS for side in definition.covers_sides
}


# --------------------------------------------------------------- consolidation
@dataclass(slots=True)
class ConsolidatedFlag:
    """A flag as computed for one round, before it is persisted."""

    definition: FlagDefinition
    supporting: list[ExecutedRule]
    severity: Severity
    records_affected: int
    amount_affected: Decimal | None
    vat_impact: Decimal | None
    evidence_status: EvidenceStatus
    status: FlagStatus


def _worst_severity(rules: list[ExecutedRule], base: Severity) -> Severity:
    severities = [r.rule.spec.severity for r in rules] + [base]
    return min(severities, key=SEVERITY_ORDER.index)


def consolidate(results: list[ExecutedRule]) -> list[ConsolidatedFlag]:
    """Groups rule results into flags. Only rules that actually fired count."""
    by_code = {r.rule.spec.code: r for r in results}
    flags: list[ConsolidatedFlag] = []

    for definition in FLAG_DEFINITIONS:
        supporting = [
            by_code[code]
            for code in definition.contributing_rules
            if code in by_code and by_code[code].outcome.status in (RuleStatus.EXCEPTION, RuleStatus.WARNING)
        ]
        if not supporting:
            continue

        # Analytical rules summarise figures the primary rules already reported,
        # so they support the flag without contributing to its amounts.
        primary = [
            r
            for r in supporting
            if r.rule.spec.category is not RuleCategory.ANALYTICAL
            and r.rule.spec.code not in definition.context_rules
        ]
        superseding = [r for r in primary if r.rule.spec.code in definition.superseding_rules]
        # Once a superseding rule has fired, it measures what is still outstanding.
        contributing = superseding or primary or supporting

        records = sum(r.outcome.records_affected for r in contributing)
        # Magnitude, not net, for the same reason the VAT below is: an
        # understatement and an overstatement are two problems and not one
        # smaller one, and on a register written on the credit side a signed sum
        # of two differences cancels them towards nothing.
        amounts = [
            abs(r.outcome.amount_affected) for r in contributing if r.outcome.amount_affected is not None
        ]
        amount = quantise(sum(amounts, start=Decimal(0))) if amounts else None

        if definition.vat_impact_calculable:
            # Magnitude, not net: an understatement and an overstatement are two
            # problems, not one smaller one.
            impacts = [abs(r.outcome.vat_impact) for r in contributing if r.outcome.vat_impact is not None]
            vat_impact = quantise(sum(impacts, start=Decimal(0))) if impacts else None
        else:
            vat_impact = None

        flags.append(
            ConsolidatedFlag(
                definition=definition,
                supporting=supporting,
                severity=_worst_severity(supporting, definition.base_severity),
                records_affected=records,
                amount_affected=amount,
                vat_impact=vat_impact,
                evidence_status=EvidenceStatus.ADDITIONAL_REQUIRED
                if definition.strategies
                else EvidenceStatus.AVAILABLE,
                status=FlagStatus.OPEN,
            )
        )
    return flags


def transition_for(
    previous, current: ConsolidatedFlag | None, evidence_received: bool
) -> LifecycleTransition:
    """How a flag moved between rounds.

    ``previous`` is the flag's state in the prior round, or None if it is new.
    """
    if previous is None:
        return LifecycleTransition.NEW
    if current is None:
        return LifecycleTransition.RESOLVED

    before = previous.amount_affected
    after = current.amount_affected
    if before is not None and after is not None:
        if after == 0:
            return LifecycleTransition.RESOLVED
        if after < before:
            return LifecycleTransition.PARTIALLY_RESOLVED
    # Reaching here means the outstanding amount did not fall. If evidence was
    # received for this flag, it did not settle the question.
    if evidence_received:
        return LifecycleTransition.EVIDENCE_INSUFFICIENT
    return LifecycleTransition.UNCHANGED
