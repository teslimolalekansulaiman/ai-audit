"""Which outputs are one cause: the joins the Findings register merges on.

Every case runs two rule sets - the platform's checks (:mod:`app.rules.registry`)
and the rulebook (``app/spec/audit_rules_spec.json``) - beside the
reconciliations and the investigation. Several of them measure the same
population against the same condition. REC-INP-001 and the purchase
reconciliation are one difference between the return and the register;
VAT-MATH-011 and PR-BLK-001 read the same Article 50 question, line by line, in
the same order. Listing both would be one cause twice, and working rule 4 is
that a screen of identical findings hides the ones that are not identical.

So every output resolves to a **cause key**, and the register makes one item of
everything that resolves to the same key: the strongest of them leads and the
rest travel with it, named, so nothing is hidden by being merged.

**Structure, not meaning.** Nothing here reads a description. A join says that
two deterministic tests measure the same population against the same condition,
which is a fact about the tests, established by reading their formulas - the
same kind of fact as :data:`~app.investigation.flags.FLAG_OF_RULE`, which already
says which platform checks feed which issue.

**A closed table that cannot drift silently.** Every rulebook rule is either
joined here or named in :data:`RULEBOOK_STANDALONE`, and a test fails when a rule
in the spec is neither. A rule added to the spec therefore has to be placed
before the build passes - it cannot fall outside the register unseen, and it
cannot duplicate an issue unseen.
"""

from __future__ import annotations

import hashlib

from .flags import FLAG_OF_RECONCILIATION, FLAG_OF_RULE

FLAG = "flag"
RULE = "rule"
RECON = "recon"
SPEC = "spec"
HYPOTHESIS = "hyp"
AGENT = "agent"
READING = "reading"
FINDING = "finding"
PROBE = "probe"


def flag_cause(code: str) -> str:
    return f"{FLAG}:{code}"


def rule_cause(code: str) -> str:
    """A platform check's cause: the issue it feeds, or the check itself."""
    flag = FLAG_OF_RULE.get(code)
    return flag_cause(flag) if flag else f"{RULE}:{code}"


_FLAG_OF_KIND: dict[str, str] = {str(kind): code for kind, code in FLAG_OF_RECONCILIATION.items()}


def reconciliation_cause(kind: str) -> str:
    """A comparison's cause: the issue that carries its figure, or the comparison."""
    flag = _FLAG_OF_KIND.get(str(kind))
    return flag_cause(flag) if flag else f"{RECON}:{kind}"


def normalise(cause: str) -> str:
    """One spelling per cause, whichever module named it.

    :func:`app.investigation.signals.cause_for_key` names a comparison by its
    side where a side owns it; the register also knows the issue a comparison's
    residual raises. Both resolve here to the issue where there is one, so an
    observation about a comparison and the comparison itself meet under one key.
    """
    head, _, rest = (cause or "").partition(":")
    if head == RULE and rest:
        return rule_cause(rest)
    if head == RECON and rest:
        return reconciliation_cause(rest)
    return cause


def signal_cause(signal_key: str, causes: dict[str, str] | None = None) -> str:
    """Where an observation's signal points, as a cause.

    An observation opened from a check that fired, or from a comparison that
    did not agree, is about that check's or that comparison's population: the
    two are one cause, and the check is the measurement while the observation
    is an explanation to test. Anything else - the case investigator's own
    patterns, a reading of the documents - is a cause of its own, keyed by what
    opened it.

    The round's own cause for the signal is used where the round recorded one,
    and the mapping :mod:`~app.investigation.signals` applies to stored
    questions otherwise - the same order the Investigation section reads them
    in, so the two screens cannot disagree about what a question is about.
    """
    from .signals import cause_for_key

    key = (signal_key or "").strip()
    if not key:
        return ""
    return normalise((causes or {}).get(key) or cause_for_key(key))


def digest(text: str) -> str:
    """Ten hex characters of a stable hash, for keys built from long text."""
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:10]


def spec_cause(rule_id: str, consolidation_key: str) -> str:
    """A rulebook cause that stands on its own.

    The consolidation key is the rule's own sentence with the row-specific parts
    removed, which can be long; the digest keeps the key short enough to store
    against a finding as the check it came from, and stable across re-runs
    because the sentence is.
    """
    return f"{SPEC}:{rule_id}:{digest(consolidation_key)}"


# --------------------------------------------------------------- the rulebook
#: Rulebook rules that measure what a platform issue, check or comparison
#: measures. The first target present on the case is the one it joins; where
#: none is present the rule's cause stands on its own, so the join never hides
#: a rule that found something nothing else did.
RULEBOOK_JOINS: dict[str, tuple[str, ...]] = {
    # Required fields left blank on the registers.
    "DATA-001": (flag_cause("DATA-QUALITY"),),
    # Debits against credits in the trial balance, per tier.
    "DATA-004": (rule_cause("TB-BAL-002"), rule_cause("TB-BAL-004"), rule_cause("TB-BAL-003")),
    # The rate a line is charged at, and a line's own arithmetic.
    "DATA-013": (flag_cause("OUTPUT-VAT-CALC"), flag_cause("INPUT-VAT-ARITHMETIC")),
    "DATA-014": (flag_cause("OUTPUT-VAT-CALC"), flag_cause("INPUT-VAT-ARITHMETIC")),
    # The fields a tax invoice must carry.
    "DATA-020": (flag_cause("DATA-QUALITY"),),
    # The buyer's VAT number on a sale.
    "DATA-021": (rule_cause("SR-CMP-003"),),
    # Output VAT against the consideration, line and header.
    "VAT-MATH-001": (flag_cause("OUTPUT-VAT-CALC"),),
    "VAT-MATH-002": (flag_cause("OUTPUT-VAT-CALC"),),
    # Input VAT against the consideration.
    "VAT-MATH-010": (flag_cause("INPUT-VAT-ARITHMETIC"),),
    # Article 50: the same readings, in the same order, as PR-BLK-001.
    "VAT-MATH-011": (flag_cause("INPUT-VAT-DEDUCTIBILITY"),),
    # The return's tax against the registers'.
    "VAT-MATH-020": (flag_cause("SALES-RECON"),),
    "VAT-MATH-021": (flag_cause("PURCHASE-RECON"),),
    # The return's net position against its own boxes.
    "VAT-MATH-022": (rule_cause("VR-DUE-001"),),
    "REC-OUT-001": (flag_cause("SALES-RECON"),),
    "REC-OUT-002": (flag_cause("SALES-RECON"),),
    "REC-OUT-003": (flag_cause("SALES-RECON"), flag_cause("EXEMPT-SUPPLIES")),
    "REC-OUT-004": (flag_cause("CREDIT-NOTES"),),
    "REC-INP-001": (flag_cause("PURCHASE-RECON"),),
    "REC-INP-002": (flag_cause("INPUT-VAT-DEDUCTIBILITY"),),
    # The VAT control accounts in the books against the registers.
    "REC-GL-001": (flag_cause("RECON-BOOKS_OUTPUT_VAT"),),
    "REC-GL-002": (flag_cause("RECON-BOOKS_INPUT_VAT"),),
    "REC-REV-001": (flag_cause("RECON-BOOKS_REVENUE_VS_RETURN"), flag_cause("RECON-BOOKS_REVENUE")),
    # Gaps in a numbered series.
    "SEQ-001": (rule_cause("SR-SEQ-001"), rule_cause("PR-SEQ-001")),
    # The same invoice recorded twice.
    "DUP-001": (flag_cause("DUP-SALES"),),
    "DUP-002": (flag_cause("DUP-PURCHASE"),),
    # A credit note against an original the file holds.
    "CN-001": (flag_cause("CREDIT-NOTES"),),
    # Money received against the sales declared.
    "BANK-REC-001": (reconciliation_cause("BANK_RECEIPTS_VS_SALES"),),
    # An invoice dated outside the period.
    "CUT-001": (flag_cause("PERIOD-ALLOCATION"),),
}

#: Rulebook rules no platform issue, check or comparison measures. Each one's
#: causes are items of their own.
RULEBOOK_STANDALONE: frozenset[str] = frozenset(
    {
        "DATA-002",
        "DATA-024",
        "DATA-010",
        "DATA-011",
        "DATA-022",
        "DATA-023",
        "VAT-MATH-003",
        "VAT-MATH-004",
        "VAT-MATH-012",
        "VAT-MATH-013",
        "VAT-MATH-023",
        "REC-INP-003",
        "REC-INP-004",
        "REC-GL-003",
        "REC-GL-004",
        "REC-EXP-001",
        "REC-EXP-002",
        "SEQ-002",
        "SEQ-003",
        "DUP-003",
        "DUP-004",
        "CN-002",
        "CN-003",
        "BANK-REC-002",
        "BANK-REC-003",
        "BANK-REC-004",
        "BANK-REC-010",
        "BANK-REC-011",
        "BANK-REC-012",
        "BANK-GL-001",
        "BANK-GL-002",
        "BANK-GL-003",
        "CUT-002",
        "CUT-003",
        "CUT-004",
        "CUT-005",
    }
)


def rulebook_targets(rule_id: str) -> tuple[str, ...]:
    """The causes a rulebook rule may join, in the order they are preferred."""
    return RULEBOOK_JOINS.get(rule_id, ())


__all__ = [
    "AGENT",
    "FINDING",
    "FLAG",
    "HYPOTHESIS",
    "PROBE",
    "READING",
    "RECON",
    "RULE",
    "RULEBOOK_JOINS",
    "RULEBOOK_STANDALONE",
    "SPEC",
    "digest",
    "flag_cause",
    "reconciliation_cause",
    "rule_cause",
    "rulebook_targets",
    "signal_cause",
    "spec_cause",
]
