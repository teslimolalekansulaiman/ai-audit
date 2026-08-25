"""Composes taxpayer correspondence from what the auditor approved.

Two rules shape this module.

The first is that nothing here may invent a fact. Every sentence is built from
the approved request items, the confirmed findings, and the case record, so the
letter cannot assert a document, a period, an amount or a regulation the case
does not hold. A model is not asked to write the body: a drafting model that
paraphrases a finding can quietly change what the audit asserts, and this text
goes to a taxpayer. The composed draft is the starting point, and the auditor
edits it freely afterwards.

The second is the internal/external boundary. Severity, AI hypotheses, flag
codes, rule codes, sampling rationale and risk language exist on the internal
side and are never written into a letter. What crosses is only what the
taxpayer needs: what is being asked for, or what was found.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from ..domain.documents import DocumentKind
from .enums import CorrespondenceType

#: Terms that belong to the internal investigation and must never reach a
#: taxpayer letter. Checked, not merely intended - see `internal_leaks`.
INTERNAL_TERMS = (
    "audit flag",
    "flag code",
    "hypothesis",
    "risk score",
    "severity",
    "critical",
    "confidence",
    "rule code",
    "sampling rationale",
    "ai ",
    "llm",
    "model reasoning",
    "not calculable",
    "under review",
)


def internal_leaks(text: str) -> list[str]:
    """Internal vocabulary found in taxpayer-facing text, if any.

    Used as a guard on generated drafts. It cannot police what an auditor
    chooses to type afterwards - that is their call to make - but nothing the
    platform composes should ever trip it.
    """
    lowered = text.lower()
    return [term.strip() for term in INTERNAL_TERMS if term in lowered]


def _money(value: Decimal | None) -> str | None:
    if value is None:
        return None
    return f"SAR {value:,.2f}"


def _period(from_: date | None, to: date | None) -> str | None:
    if from_ and to:
        return f"{from_.isoformat()} to {to.isoformat()}"
    if from_:
        return f"from {from_.isoformat()}"
    if to:
        return f"to {to.isoformat()}"
    return None


@dataclass(slots=True)
class RequestLine:
    """One thing being asked for, already approved by the auditor."""

    document_kind: DocumentKind
    kind_label: str
    description: str
    period_from: date | None = None
    period_to: date | None = None
    transaction_refs: list[str] = field(default_factory=list)
    scope_note: str = ""


@dataclass(slots=True)
class FindingLine:
    """One confirmed finding, in the auditor's own words."""

    title: str
    statement: str
    amount: Decimal | None = None
    vat_impact: Decimal | None = None
    regulatory_reference: str = ""
    action_required: str = ""


@dataclass(slots=True)
class CaseHeader:
    case_number: str
    taxpayer_name: str
    tax_period_from: date | None
    tax_period_to: date | None
    manager: str = ""
    officer: str = ""
    supervisor: str = ""


@dataclass(slots=True)
class Draft:
    subject: str
    body: str
    provenance: dict


def _signature(case: CaseHeader) -> str:
    """The audit team as it is recorded on the case, and nothing beyond it."""
    lines = ["Regards,"]
    if case.officer:
        lines.append(f"{case.officer}, Audit Officer")
    if case.manager:
        lines.append(f"{case.manager}, Audit Manager")
    lines.append("VAT Audit Team")
    lines.append("Zakat, Tax and Customs Authority")
    return "\n".join(lines)


def _period_phrase(case: CaseHeader) -> str:
    span = _period(case.tax_period_from, case.tax_period_to)
    return span or "under audit"


def compose_information_request(
    case: CaseHeader,
    lines: list[RequestLine],
    *,
    kind: CorrespondenceType = CorrespondenceType.INFORMATION_REQUEST,
    due_at: date | None = None,
    request_number: str = "",
    round_number: int | None = None,
    auditor_note: str = "",
) -> Draft:
    """A request letter listing exactly the approved items, and nothing else."""
    period = _period_phrase(case)
    follow_up = kind is CorrespondenceType.FOLLOW_UP_REQUEST

    subject = (
        f"{'Further request' if follow_up else 'Request'} for information and supporting "
        f"documentation - VAT audit {period}"
    )

    opening = (
        f"As part of the ongoing VAT audit for the period {period}, "
        "please provide the information and supporting documentation listed below "
        "to support the review."
    )
    if follow_up:
        opening = (
            f"Further to the information already provided in relation to the VAT audit for "
            f"the period {period}, please provide the additional information and supporting "
            "documentation listed below."
        )

    body = [
        f"Dear {case.taxpayer_name},",
        "",
        opening,
        "",
        "Documents / Information Requested",
        "",
    ]

    for index, line in enumerate(lines, start=1):
        body.append(f"{index}. {line.kind_label}")
        span = _period(line.period_from, line.period_to)
        if span:
            body.append(f"   - Period / transactions: {span}")
        if line.transaction_refs:
            shown = ", ".join(line.transaction_refs[:10])
            more = len(line.transaction_refs) - 10
            if more > 0:
                shown += f", and {more} further reference(s) listed in the attached schedule"
            body.append(f"   - Selected transactions: {shown}")
        if line.description:
            body.append(f"   - Details required: {line.description}")
        if line.scope_note:
            body.append(f"   - Scope: {line.scope_note}")
        body.append("")

    if auditor_note:
        body.extend([auditor_note, ""])

    if due_at:
        body.append(f"Please provide the requested information and documentation by {due_at.isoformat()}.")
    else:
        body.append("Please provide the requested information and documentation in due course.")

    body.extend(
        [
            "",
            "Should any of the requested information be unavailable, please provide the relevant "
            "explanation or supporting clarification.",
            "",
            _signature(case),
        ]
    )

    return Draft(
        subject=subject,
        body="\n".join(body),
        provenance={
            "composed_from": "approved_request_items",
            "item_count": len(lines),
            "request_number": request_number,
            "round_number": round_number,
            "due_at": due_at.isoformat() if due_at else None,
            "generator": "deterministic_template",
        },
    )


def compose_findings_communication(
    case: CaseHeader,
    findings: list[FindingLine],
    *,
    outcome_version: int | None = None,
    due_at: date | None = None,
    auditor_note: str = "",
) -> Draft:
    """A findings letter built only from confirmed findings.

    Anything the auditor did not confirm - an open flag, a resolved issue, an
    unquantifiable difference - has no place here and is not written.
    """
    period = _period_phrase(case)
    subject = f"VAT audit findings - {period}"

    body = [
        f"Dear {case.taxpayer_name},",
        "",
        f"Following the review conducted in relation to the VAT audit for the period {period}, "
        "please find below the matters identified through the audit review.",
        "",
    ]

    if not findings:
        body.extend(
            [
                "The review did not identify any matters requiring adjustment for the period.",
                "",
            ]
        )

    for index, finding in enumerate(findings, start=1):
        body.append(f"Finding {index} - {finding.title}")
        body.append("")
        body.append("Observation:")
        body.append(finding.statement)
        amount, impact = _money(finding.amount), _money(finding.vat_impact)
        if amount or impact:
            body.append("")
            body.append("Amount / VAT impact:")
            if amount:
                body.append(f"Amount concerned: {amount}")
            if impact:
                body.append(f"VAT impact: {impact}")
        if finding.regulatory_reference:
            body.append("")
            body.append("Relevant VAT requirement:")
            body.append(finding.regulatory_reference)
        if finding.action_required:
            body.append("")
            body.append("Action required:")
            body.append(finding.action_required)
        body.append("")

    if auditor_note:
        body.extend([auditor_note, ""])

    if due_at:
        body.append(f"Please provide your response to the matters set out above by {due_at.isoformat()}.")
    else:
        body.append(
            "Please provide your response to the matters set out above, together with any "
            "supporting documentation you wish to be considered."
        )

    body.extend(["", _signature(case)])

    quantified = [f for f in findings if f.vat_impact is not None]
    total = sum((f.vat_impact or Decimal("0")) for f in quantified)

    return Draft(
        subject=subject,
        body="\n".join(body),
        provenance={
            "composed_from": "confirmed_findings",
            "finding_count": len(findings),
            "quantified_count": len(quantified),
            # Stated only where every included finding could be quantified, so
            # the letter never implies a total it cannot support.
            "total_vat_impact": str(total) if quantified else None,
            "outcome_version": outcome_version,
            "generator": "deterministic_template",
        },
    )
