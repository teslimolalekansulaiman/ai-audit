"""Consolidating rule results into audit flags.

The engine can produce hundreds of rule exceptions. An auditor cannot work a
list of hundreds, so related results are consolidated into a small number of
flags - the difference between a screen that gets used and one that does not.

A flag is not a finding. It is an issue worth attention, supported by named
rule results, carrying its evidence gap and a recommended next step. Only an
auditor decision turns one into a finding.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from decimal import Decimal

from ..domain.documents import DocumentKind
from ..domain.money import MaterialityPolicy, quantise
from ..rules.recon_catalogue import CATALOGUE, ReconSpec, spec_for
from ..rules.registry import ExecutedRule
from .enums import (
    SEVERITY_ORDER,
    DatasetKind,
    EvidenceStatus,
    FlagStatus,
    LifecycleTransition,
    ReconciliationAvailability,
    ReconciliationKind,
    ReconciliationSide,
    ReconciliationStatus,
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
    #: What would have to be true for this flag's figure to be tax, where a
    #: figure can be computed but is not owed. Written to complete the sentence
    #: "SAR 44,559.41 if ..." on the card, and declared here rather than in the
    #: rule so that one flag says it one way however many rules feed it. Empty
    #: means the flag carries no conditional figure, which is most of them.
    conditional_vat_condition: str = ""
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
    #: Which reconciliations this flag *is* the issue for, in the order the
    #: side is diagnosed from them: the consideration first, the tax on it
    #: second.
    #:
    #: Narrower than ``covers_sides``, and it has to be. A side is a tab on the
    #: screen and holds every comparison that reads the same register; the flag
    #: is one disagreement, between that register and the return, and only the
    #: comparisons that measure it are that disagreement seen again. While the
    #: two were the same thing, the listing comparisons that joined the
    #: purchases tab - exempt purchases against their listing, reverse-charge
    #: purchases against theirs - resolved to this flag's cause, and a question
    #: about a listing the register never carried reached the auditor as "the
    #: purchase register adds up to a different figure from the return".
    covers_reconciliations: tuple[ReconciliationKind, ...] = ()


_CRITICAL = "CRITICAL"
_HIGH = "HIGH"
_MEDIUM = "MEDIUM"
_LOW = "LOW"

FLAG_DEFINITIONS: tuple[FlagDefinition, ...] = (
    FlagDefinition(
        code="SALES-RECON",
        covers_sides=(ReconciliationSide.SALES,),
        covers_reconciliations=(ReconciliationKind.SALES, ReconciliationKind.OUTPUT_VAT),
        title="The sales register adds up to a different figure from the one declared on the return",
        base_severity=Severity.CRITICAL,
        contributing_rules=("RC-SAL-001", "RC-SAL-002", "EV-TB-001", "EV-TB-002"),
        context_rules=("EV-TB-001", "EV-TB-002"),
        observation="The sales lines in the register were added together, and the totals do not "
        "agree with the sales value and output VAT declared on the return for the same period. The "
        "difference is larger than the rounding the comparison allows for.",
        why_flagged="The return and the register should describe the same supplies for the period, so "
        "a gap of this size means supplies are missing from one of them, they fall in different "
        "periods, or the output VAT was declared on a figure the register does not support. Until it "
        "is explained, the output tax for the period is not demonstrated.",
        recommended_step="Obtain the general ledger and trial balance for the period. Establish which "
        "figure the accounting records support, and whether the difference is timing or something "
        "left out.",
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
        title="Some sales lines carry VAT that does not follow from the amount on the line",
        base_severity=Severity.HIGH,
        # VR-CAL-001 was here and recomputed the return's own output VAT from
        # its own amount. The return is the authority's record of what was
        # filed, so that comparison asked whether ZATCA's figure agreed with
        # itself and reported the answer against the taxpayer.
        contributing_rules=("SR-RAT-001", "SR-ARI-001"),
        observation="On lines in the sales register, the net amount and the VAT do not add up to "
        "the total shown, or the VAT charged is neither the standard rate of the net amount nor nil. "
        "The differences are larger than rounding.",
        why_flagged="Each line was checked on its own figures - net plus VAT against the total, and "
        "the VAT against the rates a supply may lawfully carry. A rate between the two is as "
        "consistent with one line covering a standard-rated and a zero-rated supply as it is with an "
        "error, so what was found is VAT that is unaccounted for rather than tax that is owed. The "
        "invoice settles which it is.",
        recommended_step="Obtain the sales invoices for these lines and compare the VAT actually "
        "charged with the register.",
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
        title="Sales were made with no VAT charged and nothing in the file establishes why",
        base_severity=Severity.HIGH,
        contributing_rules=("SR-ZRO-001", "AN-ZRO-001", "EV-INV-001"),
        observation="The sales register has lines carrying a sale value and no VAT. Nothing supplied "
        "evidences how those supplies were treated - whether they are zero rated, exempt, exports or "
        "outside the scope of VAT.",
        why_flagged="Lines with a non-zero value and no VAT were counted and valued. Each of those "
        "treatments is lawful and each has its own conditions, so the treatment of these lines is a "
        "question and not a conclusion: nothing here says VAT was due. If it was due on any of them, "
        "the output tax declared for the period is short by that much.",
        recommended_step="Obtain a sample of the invoices behind these lines, with any export "
        "evidence, and establish how each supply was treated.",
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
        conditional_vat_condition="these supplies turn out to have been taxable",
        regulatory_tags=("zero rated", "exempt", "export", "evidence"),
    ),
    FlagDefinition(
        code="TREATMENT-SPLIT",
        title="The same description is taxed two ways and the register does not say why",
        base_severity=Severity.HIGH,
        contributing_rules=("SR-TRT-001", "PR-TRT-001"),
        observation="Lines describing the same thing were grouped by their description, and some "
        "groups carry more than one VAT treatment - the same words charged the standard rate on "
        "one line and nothing on another.",
        why_flagged="Where the register states a treatment that is what was compared; where it "
        "does not, each line was confined to what its own VAT shows. Every rate check tests a "
        "line against itself, so a register can tax one description both ways and pass all of "
        "them. The same words can lawfully cover two supplies - one sold at home and one "
        "exported, a period either side of a change - so this is not an error until the invoice "
        "says which it is. If the untaxed side should have been taxed like the rest, the output "
        "tax declared is short by the difference.",
        recommended_step="Obtain the invoices behind both sides of each split description, and "
        "establish what distinguishes them.",
        evidence_missing=(
            "Invoices for both treatments of each affected description",
            "Evidence supporting the treatment claimed, such as proof of export",
        ),
        strategies=(
            EvidenceStrategy(
                DocumentKind.SALES_INVOICE,
                "what distinguishes the lines taxed one way from the lines taxed the other",
                _HIGH,
                SamplingPolicy("RISK_RANKED", 10, ("VALUE",)),
                population_rules=("SR-TRT-001",),
            ),
            EvidenceStrategy(
                DocumentKind.CONTRACT,
                "the terms of supply behind the treatment claimed",
                _MEDIUM,
                SamplingPolicy("RISK_RANKED", 6, ("VALUE",)),
            ),
        ),
        # Which side of a split is wrong is exactly what has not been
        # established, so there is no tax to report until it has been.
        vat_impact_calculable=False,
        conditional_vat_condition="the untaxed lines should have been taxed like the rest",
        regulatory_tags=("tax rate", "zero rated", "exempt", "standard rate"),
    ),
    FlagDefinition(
        code="PURCHASE-RECON",
        covers_sides=(ReconciliationSide.PURCHASES,),
        covers_reconciliations=(ReconciliationKind.PURCHASE, ReconciliationKind.INPUT_VAT),
        title="The purchase register adds up to a different figure from the one on the return",
        base_severity=Severity.HIGH,
        contributing_rules=("RC-PUR-001", "RC-PUR-002"),
        observation="The purchase lines were added together, and the totals do not agree with the "
        "purchases and input VAT declared on the return. Import VAT and reverse-charge VAT declared "
        "on the return were added in first, since neither appears as a line in the register. The "
        "difference is larger than the rounding the comparison allows for.",
        why_flagged="The input VAT on the return is what the taxpayer has deducted, and the register "
        "is meant to be the record standing behind it. Where the two do not meet, either the return "
        "claims more than the register accounts for, or the register holds purchases the return did "
        "not take up. Neither figure is demonstrated until the difference is explained.",
        recommended_step="Obtain the general ledger, and the customs records where imports are "
        "involved, then trace the difference.",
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
    # Article 50 on its own card, and the arithmetic on another.
    #
    # These were one definition, titled "Purchases that may not be deductible,
    # *and* lines whose VAT does not follow from the amount". The "and" was the
    # defect: a line can fail its own arithmetic with nothing to do with
    # Article 50, so the card held two causes, summed their exposure into one
    # figure, and read as neither. Rule 4 cuts both ways - one issue per cause
    # means three causes under one heading hides all three - and the evidence
    # differs too: an invoice settles what was bought, and nothing needs to be
    # asked for to re-add a column of figures.
    FlagDefinition(
        code="INPUT-VAT-DEDUCTIBILITY",
        title="Purchases whose input tax Article 50 may block",
        base_severity=Severity.MEDIUM,
        contributing_rules=("PR-BLK-001",),
        observation="The purchase register carries lines whose description points to the categories "
        "of spending Article 50 restricts - entertainment, hospitality, catering, restricted motor "
        "vehicles and the rest. The register records nothing about whether the input tax on those "
        "lines was deducted.",
        why_flagged="Each distinct description was read against Article 50 and the auditor settled "
        "what it meant. Input tax on the categories the article restricts is not recoverable even "
        "where the spending was genuinely for the business, so if these lines are what they say and "
        "their input tax was deducted, it is overstated. A description is an indicator and no more: "
        "the invoice settles what was bought.",
        recommended_step="Obtain the purchase invoices for the affected lines and establish what was "
        "bought, for whom, and what VAT was charged.",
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
                population_rules=("PR-BLK-001",),
            ),
        ),
        regulatory_tags=("input tax", "non-deductible", "blocked expenses"),
    ),
    FlagDefinition(
        code="IMPORT-VAT-DEDUCTIBILITY",
        title="Imports whose input tax Article 50 may block",
        base_severity=Severity.MEDIUM,
        contributing_rules=("IMP-BLK-001",),
        observation="The import declarations carry goods whose description may fall under Article "
        "50, however they were cleared: with VAT paid at the border, with it deferred, or in a way "
        "the file does not say because it states no VAT figure.",
        why_flagged="Each distinct description was read against Article 50 and the auditor settled "
        "what it meant. Where the article reaches the goods, the tax charged at the border is not "
        "recoverable however it was cleared - so if these declarations are what they say and their "
        "import VAT was claimed, the input tax is overstated. The declaration and the supplier "
        "invoice together settle what actually crossed.",
        recommended_step="Obtain the customs declarations and supplier invoices for the affected "
        "lines and establish what was imported and for whose use.",
        evidence_missing=(
            "Customs declarations for the affected imports",
            "Supplier invoices establishing what was imported",
        ),
        strategies=(
            EvidenceStrategy(
                DocumentKind.CUSTOMS_IMPORT,
                "what crossed the border on each affected declaration",
                _HIGH,
                SamplingPolicy("RISK_RANKED", 10, ("VAT_IMPACT", "VALUE")),
                population_rules=("IMP-BLK-001",),
            ),
        ),
        regulatory_tags=("import", "input tax", "non-deductible", "blocked expenses"),
    ),
    FlagDefinition(
        code="INPUT-VAT-ARITHMETIC",
        title="Purchase lines whose VAT does not follow from the amount",
        base_severity=Severity.MEDIUM,
        contributing_rules=("PR-ARI-001", "PR-RAT-001"),
        observation="The purchase register carries lines where the VAT shown does not follow from "
        "the amount charged, or sits at no rate in use for the period.",
        why_flagged="Each line's own arithmetic was checked - net plus tax against gross - and the "
        "rate each line implies was compared with the rates the period allows. A rate matching none "
        "of them is reported as unaccounted for rather than as tax: one row aggregating two supplies "
        "produces the same arithmetic as an error, and only the invoice tells the two apart.",
        recommended_step="Establish whether the affected lines are single supplies mis-stated or "
        "aggregations of several, and correct the register or the claim accordingly.",
        evidence_missing=(
            "Purchase invoices for the affected transactions",
            "The working behind any line that aggregates more than one supply",
        ),
        strategies=(
            EvidenceStrategy(
                DocumentKind.PURCHASE_INVOICE,
                "what was charged on each affected line, and at what rate",
                _HIGH,
                SamplingPolicy("RISK_RANKED", 10, ("VAT_IMPACT", "VALUE")),
                population_rules=("PR-ARI-001", "PR-RAT-001"),
            ),
        ),
        regulatory_tags=("input tax", "tax calculation"),
    ),
    FlagDefinition(
        code="DUP-PURCHASE",
        title="The same invoice number, supplier and amount appear on more than one purchase line",
        base_severity=Severity.HIGH,
        contributing_rules=("PR-DUP-001",),
        observation="Lines in the purchase register repeat another line's invoice number, supplier "
        "and amount, all three together.",
        why_flagged="Lines were grouped on all three keys at once, because the invoice number alone "
        "produces false matches where numbering restarts per supplier. If these are one invoice "
        "entered twice, its input VAT has been deducted twice and the period's deduction is "
        "overstated by that much. They may instead be two real invoices sharing a reference, or one "
        "invoice a line-level export has spread over several lines.",
        recommended_step="Obtain the invoices behind each repeated set and establish whether they are "
        "one purchase or two.",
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
        title="The same invoice number and amount appear on more than one sales line",
        base_severity=Severity.MEDIUM,
        contributing_rules=("SR-DUP-001",),
        observation="Lines in the sales register repeat: the same invoice number and the same "
        "amount, and the same customer where the register names one.",
        why_flagged="Lines were grouped on those keys together. This may be a slip in how the register "
        "was put together rather than a supply declared twice, but the sales and output VAT totals "
        "are built from these lines, so a repeated line overstates any comparison that rests on them.",
        recommended_step="Establish whether the repeated lines are one supply entered twice or two "
        "separate supplies.",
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
        # The comparison that measures purchases dated outside the period is
        # this flag's population seen from the reconciliation screen, so a
        # question raised there is this issue again rather than one of its own.
        covers_reconciliations=(ReconciliationKind.OUT_OF_PERIOD_PURCHASES,),
        title="Invoices dated outside the period appear in this period's register",
        base_severity=Severity.MEDIUM,
        contributing_rules=("SR-PER-001", "PR-PER-001"),
        observation="The register supplied for the period under audit contains lines whose invoice "
        "dates fall before the period begins or after it ends.",
        why_flagged="Invoice dates were compared with the period the case is being audited for. VAT is "
        "declared one period at a time, so a supply belongs in one return and not another, and moving "
        "it across the boundary changes what was due in each. An invoice date does not on its own "
        "settle when the supply took place, so this may be a timing difference rather than an error.",
        recommended_step="Obtain the invoices, and any contracts or delivery evidence, and establish "
        "when each supply took place.",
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
        title="This return corrects an earlier period by more than may be corrected this way",
        base_severity=Severity.HIGH,
        contributing_rules=("VR-ADJ-001",),
        observation="The return declares a correction relating to an earlier period, and the amount "
        "of that correction is above the limit for putting an error right on a later return rather "
        "than on the return it belongs to.",
        why_flagged="The declared correction was compared with that limit. A correction of this size "
        "moves tax between two periods, so the amount due for the earlier period and the amount due "
        "for this one both turn on it being right. The return shows the figure and nothing about what "
        "it is for.",
        recommended_step="Obtain the adjustment schedule and the earlier return. Establish what the "
        "correction covers, and whether the earlier return should have been amended instead.",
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
        title="The registers arrived with fields missing or left blank",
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
        observation="Fields the checks read are absent from the registers as supplied, or are "
        "present but left empty on some lines. Those lines could not be tested.",
        why_flagged="The columns supplied were mapped against the register structure expected, and "
        "each line was counted for the fields it was missing. This is a limitation of the file rather "
        "than anything known about the taxpayer: every check that depended on those fields is "
        "untested rather than passed, and a clean result elsewhere says nothing about the lines they "
        "would have covered.",
        recommended_step="Request the affected register again with those fields filled in, and treat "
        "every check that depended on them as untested until it arrives.",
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
        code="BANK-PERIOD",
        title="Evidence completeness: the bank statement does not cover the whole period under audit",
        base_severity=Severity.MEDIUM,
        contributing_rules=("BNK-PER-001",),
        observation="The bank statement's first and last transactions leave part of the period under "
        "audit with no statement lines at all, or the statement and the period do not meet.",
        why_flagged="This is about the evidence, not the taxpayer. A statement short at either end "
        "makes every comparison against it measure a shorter period than the return declares: money "
        "received in the missing days reads as undeclared nowhere and money paid out reads as never "
        "having left. Until the missing days are supplied, nothing compared with the statement covers "
        "the period.",
        recommended_step="Obtain the statement for the days it does not cover, for every account the "
        "taxpayer holds, before relying on any comparison drawn from it.",
        evidence_missing=("The bank statement for the days not covered",),
        strategies=(
            EvidenceStrategy(
                DocumentKind.BANK_STATEMENT,
                "the transactions on the days the statement does not cover",
                _HIGH,
                SamplingPolicy("FULL_POPULATION", 1, ("PERIOD",)),
            ),
        ),
        vat_impact_calculable=False,
        regulatory_tags=("records", "bank statement"),
    ),
    FlagDefinition(
        code="CREDIT-NOTES",
        title="Some lines reduce a supply the file does not show",
        base_severity=Severity.LOW,
        contributing_rules=("SR-NEG-001", "PR-NEG-001", "SR-CRN-001", "PR-CRN-001"),
        observation="The registers carry credit notes naming invoices that are not in the file, or "
        "negative lines that name no invoice at all.",
        why_flagged="Two things are gathered here. A credit note reduces tax already declared, so it "
        "has to be matched to the supply it corrects and to the period that supply falls in, and "
        "where it names an invoice the file does not hold there is nothing here to match it to. A "
        "negative line naming no invoice at all is most likely a credit note, but the register "
        "carries no document type to confirm that it is one.",
        recommended_step="Obtain the credit notes, and an explanation of the negative lines that name "
        "no invoice, and match each one to the supply it reduces and the period it falls in.",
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
        title="The return shows a credit for the period rather than an amount payable",
        base_severity=Severity.MEDIUM,
        contributing_rules=("AN-REF-001",),
        # The credit is the position the taxpayer declared, not tax anything
        # found wrong, so it is this issue's amount and never its VAT impact.
        # Carried as VAT it was the largest figure on every refund case, added
        # into the VAT under review beside the very input tax it is made of -
        # a case whose refund was its one car purchase counted that car's tax
        # twice - and the total measured how big the claim was rather than how
        # much of it was in question.
        vat_impact_calculable=False,
        observation="Net VAT due on the return is negative, so the period ends in a credit rather "
        "than tax to pay.",
        why_flagged="The net VAT declared for the period was read from the return. Where that credit "
        "is claimed as a repayment rather than carried forward, it is money leaving, and it rests on "
        "the input VAT claimed being real and properly supported: anything overstated or unsupported "
        "on the purchase side is paid out as cash rather than simply reducing what is owed.",
        recommended_step="Sample the input VAT behind the credit and confirm each item is supported - "
        "a purchase invoice, or customs documentation where the VAT was paid at import.",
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
    FlagDefinition(
        code="FX-CONVERSION",
        title="Foreign-currency lines state riyal figures their own amounts and rates do not give",
        base_severity=Severity.MEDIUM,
        contributing_rules=("PR-FX-001", "SR-FX-001"),
        observation="Each line invoiced in another currency was converted at the rate it states, and "
        "the result was compared with the riyal figure the register carries for it.",
        why_flagged="Every other check reads the riyal figure. Where it is not the invoice's amount at "
        "the rate the register states, either the rate or one of the two amounts is not the one the "
        "invoice supports - and the arithmetic cannot say which, so no tax is computed here.",
        recommended_step="Obtain the invoices for the lines named and the basis of each conversion, and "
        "establish which of the three figures the register carries in error.",
        evidence_missing=("The invoices in their own currency", "The basis of each conversion"),
        strategies=(
            EvidenceStrategy(
                DocumentKind.PURCHASE_INVOICE,
                "the amount and currency each invoice states, against the register's conversion",
                _MEDIUM,
                SamplingPolicy("RISK_RANKED", 12, ("VALUE",)),
            ),
        ),
        vat_impact_calculable=False,
        regulatory_tags=("foreign currency", "record keeping"),
    ),
    FlagDefinition(
        code="FX-RATE",
        title="Foreign-currency lines converted at a rate other than the official one",
        base_severity=Severity.MEDIUM,
        contributing_rules=("PR-FX-002", "SR-FX-002"),
        observation="Lines invoiced in a currency the riyal is fixed to state a rate other than the "
        "fixed one, and the tax in riyals was recomputed at it.",
        why_flagged="The riyal figure on the return is the foreign figure at the rate used. A rate of "
        "the day rather than the fixed one moves the tax in riyals by the difference, on a figure "
        "the invoice states in another currency - and on purchases, more input tax is claimed than "
        "the fixed rate gives.",
        recommended_step="Ask which rate each line was converted at and why, and recompute the tax at "
        "the official rate for the lines named.",
        evidence_missing=("The basis of the rate used on each line",),
        strategies=(
            EvidenceStrategy(
                DocumentKind.PURCHASE_INVOICE,
                "the currency, amount and tax each invoice states, and the rate applied to it",
                _MEDIUM,
                SamplingPolicy("RISK_RANKED", 12, ("VAT_IMPACT", "VALUE")),
            ),
        ),
        regulatory_tags=("foreign currency", "input tax", "output tax"),
    ),
    FlagDefinition(
        code="SAME-AMOUNT-TWO-SUPPLIERS",
        title="The same amount billed by more than one supplier",
        base_severity=Severity.HIGH,
        contributing_rules=("PR-XSP-001",),
        observation="Purchase lines of identical amount and tax were billed by different suppliers "
        "within a month of each other, above materiality.",
        why_flagged="If two suppliers' lines describe one piece of work, the input tax on one of them "
        "is claimed twice. Whether they do is a question about the work, not the figures - two jobs "
        "can be priced alike and share a stage name - so nothing here decides it.",
        recommended_step="Obtain the contract behind each supplier's line and the payment trail, and "
        "record whether the lines describe one piece of work or two.",
        evidence_missing=(
            "The contracts and what each supplier was engaged to do",
            "Evidence of payment to each supplier",
        ),
        strategies=(
            EvidenceStrategy(
                DocumentKind.CONTRACT,
                "what each supplier was engaged to do, and whether the work billed is one job or two",
                _HIGH,
                SamplingPolicy("FULL_POPULATION", 12, ("VALUE",)),
            ),
            EvidenceStrategy(
                DocumentKind.PAYMENT_EVIDENCE,
                "that each supplier was paid for its own line, and by whom",
                _HIGH,
                SamplingPolicy("FULL_POPULATION", 12, ("VALUE",)),
            ),
        ),
        # The figure is tax only if the lines are one piece of work, which
        # nothing here establishes - so it is conditional and never an impact.
        vat_impact_calculable=False,
        conditional_vat_condition="the lines describe one piece of work billed twice",
        regulatory_tags=("input tax", "duplicate claim"),
    ),
    FlagDefinition(
        code="EXEMPT-SUPPLIES",
        title="Income outside the trade, on a return that declares no exempt supply",
        base_severity=Severity.MEDIUM,
        contributing_rules=("EV-EXM-001",),
        observation="The return declares no exempt supply and deducts its input tax in full, while "
        "the books or the bank show income from something other than the trade - interest, rent, "
        "the proceeds of an asset, or anything else besides what the business sells.",
        why_flagged="A supply carrying no tax is the one fact that stops input tax being deducted "
        "whole. Whether any of this income is such a supply depends on what each part of it is, "
        "which neither the books nor the bank say - so it is asked rather than decided, and no "
        "figure of tax is put on it until the method of dividing the deduction is on the case.",
        recommended_step="Ask the taxpayer what the income is and what each part of it was received "
        "for, and whether any of it was treated as a supply carrying no tax. Where any was, obtain "
        "how the input tax deducted was divided between the supplies.",
        evidence_missing=(
            "The entries behind the income, and what each was received for",
            "How the input tax deducted was divided, where any supply carries no tax",
        ),
        strategies=(
            EvidenceStrategy(
                DocumentKind.GENERAL_LEDGER,
                "what each part of the income was received for",
                _MEDIUM,
                SamplingPolicy("FULL_POPULATION", 12, ("VALUE",)),
            ),
            EvidenceStrategy(
                DocumentKind.SUPPORTING_SCHEDULE,
                "how the input tax deducted was divided between the supplies, where any carries no tax",
                _MEDIUM,
                SamplingPolicy("FULL_POPULATION", 1, ("VALUE",)),
            ),
        ),
        # Detected, never priced. How a deduction is divided once a supply is
        # exempt is a method the regulation states and the corpus does not yet
        # hold, so the figure is the income and never an impact.
        vat_impact_calculable=False,
        regulatory_tags=("exempt supplies", "input tax"),
    ),
)

# ------------------------------------------------- what only a comparison saw
#
# A material difference between two of the taxpayer's own documents that no
# rule measures - the input tax the books carry against the input tax the return
# declares - reached the auditor as a question on one panel and never as an
# issue to decide. A question may be answered or left; an issue is decided
# before the report, and a difference of millions nobody decided is the larger
# hole of the two.
#
# One definition per comparison no rule's flag already speaks for, in the
# catalogue's own words, so the issue says what the comparison means and what
# to do about it in the sentences reviewed for it. Never a figure of tax: which
# of the two documents is wrong is exactly what has not been established, and
# the figure is carried as the difference it is.

#: How a flag raised by a comparison is named, so it can be told from a rule's.
RESIDUAL_PREFIX = "RECON-"


def _from_the_comparison(spec: ReconSpec) -> FlagDefinition:
    return FlagDefinition(
        code=f"{RESIDUAL_PREFIX}{spec.kind.value}",
        title=spec.title,
        base_severity=Severity.MEDIUM,
        contributing_rules=(),
        observation=(
            f"{spec.title}: the two sides differ by more than materiality, and nothing on the case "
            "accounts for the difference."
        ),
        why_flagged=f"{spec.why} {spec.means}",
        recommended_step=spec.next_step,
        evidence_missing=(spec.request_if_unresolved,) if spec.request_if_unresolved else (),
        vat_impact_calculable=False,
        covers_reconciliations=(spec.kind,),
    )


_SPOKEN_FOR = frozenset(kind for definition in FLAG_DEFINITIONS for kind in definition.covers_reconciliations)

#: One for each comparison that can conclude with a residual and that no
#: rule's flag covers. An overlap is not among them: it concludes as a question
#: with four answers, and is worked as one. Nor is a comparison that runs only
#: in part: what it cannot yet separate is inside its residual, and a figure
#: made partly of what the platform could not read is a question for the panel
#: rather than an issue to decide. Nor one whose figures are made of others' -
#: a net position's residual is its components' again, and an issue for it
#: beside theirs would be one cause raised twice.
RESIDUAL_DEFINITIONS: tuple[FlagDefinition, ...] = tuple(
    _from_the_comparison(spec)
    for spec in CATALOGUE
    if spec.kind not in _SPOKEN_FOR
    and spec.differs_as is ReconciliationStatus.UNEXPLAINED
    and spec.availability is ReconciliationAvailability.READY
    and not spec.derived_from
)

#: Every flag a round can raise: the rules' first, then the comparisons'.
FLAG_DEFINITIONS = (*FLAG_DEFINITIONS, *RESIDUAL_DEFINITIONS)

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

#: Which flag is the issue for one reconciliation. The same collapse at the
#: grain it is true at: a comparison the flag names resolves to the flag, and a
#: comparison on the same side the flag does not name keeps a cause of its own.
FLAG_OF_RECONCILIATION: dict[ReconciliationKind, str] = {
    kind: definition.code for definition in FLAG_DEFINITIONS for kind in definition.covers_reconciliations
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
    #: Tax if the flag's stated condition holds. Never added to vat_impact -
    #: the two answer different questions and a screen that summed them would
    #: report a figure nobody could defend.
    conditional_vat: Decimal | None
    evidence_status: EvidenceStatus
    status: FlagStatus
    #: What the flag rests on where no rule supports it - the comparison that
    #: raised it, in its own figures. Recorded beside the rules' summaries.
    evidence: tuple[str, ...] = ()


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

        # A corroborating rule reaches the same conclusion from another angle,
        # and the flag's title is a claim about the rules it is named for.
        #
        # SALES-RECON says the sales register adds up to a different figure from
        # the one on the return. Its corroboration is two trial balance checks,
        # and neither of them reads the register. On a case where the register
        # agreed with the return to the riyal and the *books* did not, they
        # raised the flag by themselves - so the screen carried a Critical
        # saying the register disagreed, over a reconciliation the same screen
        # showed closing at zero, with the books' difference as its amount.
        #
        # So corroboration strengthens a flag that was raised and never raises
        # one. What it corroborates stays visible either way: the rules are
        # exceptions in their own right, and the difference they found is on the
        # reconciliation beside them.
        own = [r for r in supporting if r.rule.spec.code not in definition.context_rules]
        if not own:
            continue

        # Analytical rules summarise figures the primary rules already reported,
        # so they support the flag without contributing to its amounts.
        primary = [r for r in own if r.rule.spec.category is not RuleCategory.ANALYTICAL]
        superseding = [r for r in primary if r.rule.spec.code in definition.superseding_rules]
        # Once a superseding rule has fired, it measures what is still
        # outstanding. The last fallback is `own` rather than `supporting`,
        # which is what let a corroborating rule set the amounts the comment on
        # `context_rules` says it never does: a flag whose only firing rule is
        # analytical still takes its figures from that rule, and one whose only
        # firing rules corroborate no longer exists to take figures at all.
        contributing = superseding or primary or own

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

        # Only where the flag has said what the figure would be conditional on.
        # A number on a card with no sentence explaining what it turns on is
        # read as tax owed, which is the thing this exists not to claim.
        conditional = None
        if definition.conditional_vat_condition:
            possible = [
                abs(r.outcome.conditional_vat) for r in contributing if r.outcome.conditional_vat is not None
            ]
            conditional = quantise(sum(possible, start=Decimal(0))) if possible else None

        flags.append(
            ConsolidatedFlag(
                definition=definition,
                supporting=supporting,
                severity=_worst_severity(supporting, definition.base_severity),
                records_affected=records,
                amount_affected=amount,
                vat_impact=vat_impact,
                conditional_vat=conditional,
                evidence_status=EvidenceStatus.ADDITIONAL_REQUIRED
                if definition.strategies
                else EvidenceStatus.AVAILABLE,
                status=FlagStatus.OPEN,
            )
        )
    return flags


def consolidate_residuals(
    results: Sequence,
    *,
    raised: Sequence[ConsolidatedFlag],
    materiality: MaterialityPolicy,
) -> list[ConsolidatedFlag]:
    """An issue for each material difference no rule measured, one per figure.

    ``results`` are the round's reconciliation results. A comparison raises its
    flag where it concluded with a residual nothing on the case explains, above
    materiality, and where that figure is not already an issue - stated, to the
    riyal, by a flag the rules raised, or by another comparison raising one. Two
    comparisons stating one residual are one cause: the input tax residual is
    the net residual again when there is no output tax under it, and the issue
    is raised once, under the name the questions it gathers are counted under.
    """
    from .signals import SAME_FIGURE

    by_kind = {definition.covers_reconciliations[0]: definition for definition in RESIDUAL_DEFINITIONS}
    taken = [
        abs(figure)
        for flag in raised
        for figure in (flag.amount_affected, flag.vat_impact)
        if figure is not None
    ]

    candidates: dict[ReconciliationKind, tuple[FlagDefinition, Decimal, object]] = {}
    for result in results:
        definition = by_kind.get(result.kind)
        bridge = getattr(result, "bridge", None)
        if definition is None or result.status is not ReconciliationStatus.UNEXPLAINED or bridge is None:
            continue
        residual = bridge.unexplained
        if residual is None or not materiality.is_material(abs(residual)):
            continue
        candidates[result.kind] = (definition, residual, result)

    material: list[tuple[FlagDefinition, Decimal, object]] = []
    for definition, residual, result in candidates.values():
        # Part of this residual is another comparison's gap, where that one is
        # raised too: box 9's tax short by the tax on goods its value leaves
        # out is the missing goods again. The issue is this comparison's own
        # part; the screen still shows the whole difference it measured.
        own = residual - sum(
            (share for kind, share in _same_cause(result).items() if kind in candidates), Decimal(0)
        )
        if not materiality.is_material(abs(own)):
            continue
        if any(abs(abs(own) - figure) <= SAME_FIGURE for figure in taken):
            continue
        material.append((definition, abs(own), result))

    found: list[ConsolidatedFlag] = []
    placed: set[int] = set()
    for at, (_, figure, _) in enumerate(material):
        if at in placed:
            continue
        group = [
            index
            for index, (_, other, _) in enumerate(material)
            if index not in placed and abs(other - figure) <= SAME_FIGURE
        ]
        placed.update(group)
        members = sorted((material[index] for index in group), key=_leads)
        definition, residual, result = members[0]
        said = [_said_by(member_result, raised=candidates) for _, _, member_result in members]
        # And what other comparisons put down to this gap, so the issue carries
        # the tax its missing value took with it rather than leaving that only
        # on a card whose own issue may be the remainder, or nothing.
        for _, _, member_result in members:
            for _, _, other in candidates.values():
                share = _same_cause(other).get(member_result.kind)
                if share is None or other is member_result:
                    continue
                said.append(f"{other.spec.title} puts {abs(share):,} of its own difference down to this gap.")
        found.append(
            ConsolidatedFlag(
                definition=definition,
                supporting=[],
                severity=definition.base_severity,
                records_affected=0,
                amount_affected=quantise(residual),
                vat_impact=None,
                conditional_vat=None,
                # A difference between two of the taxpayer's own documents is
                # theirs to account for, so the issue starts out waiting on them.
                evidence_status=EvidenceStatus.ADDITIONAL_REQUIRED,
                status=FlagStatus.OPEN,
                evidence=tuple(said),
            )
        )
    return found


def _leads(member) -> tuple:
    """Which of several comparisons stating one figure names the issue they share.

    One against the return first. A residual against what the taxpayer declared
    is the tax question, and the same figure between two of their own documents
    is the evidence for it: a deferred import missing from box 9 and missing
    from the purchase records is one import nobody accounted for, and the box is
    where the tax went unaccounted. Then by code, so the choice is the same
    every round - an issue renamed between rounds reads as one resolved and
    another opened, over a gap nobody closed.
    """
    definition, _, result = member
    spec = getattr(result, "spec", None)
    against_the_return = spec is not None and DatasetKind.VAT_RETURN in spec.requires
    return (not against_the_return, definition.code)


def _said_by(result, raised=None) -> str:
    """What one comparison found, in its own figures.

    With where part of it went, where part of it is another raised issue's gap,
    and the comparison's own sentence about what the figures are made of, where
    it has one: the issue is read without the screen beside it.
    """
    bridge = result.bridge
    said = (
        f"{result.spec.title}: {bridge.declared_source} {bridge.declared:,} against "
        f"{bridge.reconstructed_source} {bridge.reconstructed:,}, leaving {bridge.unexplained:,} "
        "that nothing on the case accounts for."
    )
    reading = (getattr(bridge, "position", None) or {}).get("reading")
    if reading:
        said += f" {reading}"
    shared = {kind: share for kind, share in _same_cause(result).items() if raised is None or kind in raised}
    if shared and raised is not None:
        named = "; ".join(
            f"{abs(share):,} of it with {spec.title if (spec := spec_for(kind)) else kind.value}"
            for kind, share in shared.items()
        )
        said += f" Raised separately: {named}, which is the same gap."
    return said


def _same_cause(result) -> dict:
    return dict(getattr(getattr(result, "bridge", None), "same_cause", None) or {})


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
