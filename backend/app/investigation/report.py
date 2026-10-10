"""Audit report drafting from a finalized investigation outcome.

The report is populated into a *template*, never invented. A template is a list
of sections, each a list of fields, and each field names the thing in the case
it draws from. Supplying a different template - the real ZATCA one, when it
arrives - is a matter of registering its sections; no code here changes.

Two rules the population obeys:

Nothing is fabricated. A field whose source the case does not hold is emitted
with an empty value and marked as needing auditor input, so a gap in the case
reads as a gap in the draft rather than as a plausible sentence.

Nothing comes from the analysis directly. Every finding in the report comes
from the finalized outcome the auditor approved, so a flag raised in round 1
and resolved in round 2 cannot reappear as a finding because it once existed.
"""

from __future__ import annotations

import asyncio
import logging
import re
import uuid
from copy import deepcopy
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import flag_modified

from ..domain.money import money
from ..models import AuditCase
from . import citing, docx_template
from . import schemas as S
from .enums import (
    PENALTY_POSITION_LABELS,
    FieldSource,
    FieldType,
    PenaltyPosition,
    ReconciliationStatus,
    ReportStatus,
)
from .models import AuditReport, InvestigationOutcome, ReportTemplate

logger = logging.getLogger(__name__)

#: The supplied ZATCA template, read from the .docx rather than transcribed.
DEFAULT_TEMPLATE_KEY = "zatca-audit-report"
TEMPLATE_FILE = Path(__file__).parent / "templates" / "audit_report_template.docx"

#: Which template label draws from what, keyed by the normalised label. A
#: template that names a field the same way populates without a change here;
#: anything unrecognised is left for the auditor rather than guessed at.
FIELD_SOURCES: dict[str, str] = {
    # Taxpayer information
    "taxpayer name": "case.taxpayer_name",
    "taxpayer tin": "case.tin",
    "taxpayer contact details": "case.contact",
    # Audit case information
    "audit case id": "case.case_number",
    "audit creation date": "case.created_at",
    "case creation reason": "case.creation_reason",
    "tax type": "case.tax_type",
    "audit case tax period": "case.period",
    "place of conduct of audit": "case.place_of_audit",
    # Assigned audit team
    "audit manager": "case.manager",
    "audit supervisor": "case.supervisor",
    "audit officer": "case.officer",
    # Taxpayer documentation
    "documents required obtained": "outcome.documents",
    # Audit outcome
    #
    # "Penalties imposed" is the supplied template's own field, in a section
    # that always renders. The penalty was written into "penalty consideration"
    # first, which was wrong twice over: that label exists only in the fallback
    # sections, so on the real document it reached nothing at all, and where it
    # does exist it sits under a heading that asserts a non-response, which most
    # audits do not have. The client's document already had the right field.
    "penalties imposed": "report.penalty",
    "description of audit activities": "outcome.procedures",
    "audit findings": "outcome.findings",
    "assessment": "outcome.assessment",
    "future audits": "outcome.unresolved",
    # Risk feedback
    "indicators": "outcome.indicators",
    "indicator response description": "outcome.indicator_outcomes",
    "primary source of evidence": "outcome.evidence_reviewed",
    # What was asked for and never came, what the absence cost, and what the
    # auditor decided about it. Registered here like every other field, so a
    # department whose template calls these sections something else needs no
    # code change - only a heading the parser can bind.
    "information requested": "outcome.information_requested",
    "information not provided": "outcome.information_not_provided",
    "reminders issued": "outcome.reminders_issued",
    "effect of information not provided": "outcome.non_response_effect",
    "basis for proceeding": "outcome.basis_for_proceeding",
    "treatment adopted": "outcome.treatment_adopted",
    "penalty consideration": "outcome.penalty_consideration",
    "cooperation references": "outcome.cooperation_references",
}

#: The fields a model may draft: the ones whose answer is prose.
#:
#: Every field the case record could not fill used to get its own model call,
#: which is two separate faults. A report with thirty-four fields on a sparse
#: case made thirty-four calls one after another, minutes of an auditor's time
#: for work that has no order to it. And most of those fields are not prose at
#: all - asking a model to write "Place of audit" or "Tax identification
#: number" from a list of findings invites it to invent one, which rule 3
#: forbids and no guard downstream would catch, because an invented place of
#: audit reads exactly like a real one.
#:
#: Declared by source rather than by asking the template, because the sources
#: are this module's own closed set while a template is a file a department
#: replaces. A source not named here is a gap for the auditor to fill, never
#: one to generate over.
#:
#: Only the outcome's own prose. Two kinds of field are deliberately absent.
#: A fact - a TIN, a period, a place of audit - has an answer the findings
#: cannot contain, so a model asked for one produces a plausible invention and
#: no guard downstream can tell it from the truth. And everything the template
#: binds to ``auditor``, which the supplied one uses for "Audit objectives" and
#: for "Meeting date" alike: the template says those are the auditor's to
#: write, and the platform has no way to tell which of them are prose. Reading
#: the label to decide would be tuning to the .docx in front of us, and that
#: file is the client's to replace.
#:
#: What is left is where the confirmed findings really are the material: what
#: the audit did, what it rested on, and what it decided to do about a gap.
NARRATIVE_SOURCES: frozenset[str] = frozenset(
    {
        "outcome.investigation_performed",
        "outcome.procedures",
        "outcome.evidence_reviewed",
        "outcome.correspondence",
        "outcome.non_response_effect",
        "outcome.basis_for_proceeding",
        "outcome.treatment_adopted",
        "outcome.penalty_consideration",
        "outcome.unresolved",
        "outcome.indicator_outcomes",
    }
)

#: Used only if the supplied template file cannot be read, so a case is never
#: left without a report shape at all.
FALLBACK_SECTIONS: list[dict] = [
    {
        "key": "case",
        "title": "Taxpayer and case information",
        "guidance": "Identifying details of the taxpayer and the audit case.",
        "fields": [
            {"key": "taxpayer_name", "label": "Taxpayer name", "source": "case.taxpayer_name"},
            {"key": "tin", "label": "Tax identification number", "source": "case.tin"},
            {"key": "vat_number", "label": "VAT registration number", "source": "case.vat_number"},
            {"key": "case_number", "label": "Audit case number", "source": "case.case_number"},
            {"key": "tax_type", "label": "Tax type", "source": "case.tax_type"},
            {"key": "place_of_audit", "label": "Place of audit", "source": "case.place_of_audit"},
            {"key": "audit_period", "label": "Audit period", "source": "case.period"},
            {"key": "audit_team", "label": "Audit team", "source": "case.team"},
            {"key": "report_date", "label": "Report date", "source": "report.date"},
        ],
    },
    {
        "key": "scope",
        "title": "Scope of review",
        "guidance": "What the audit covered and why the case was raised.",
        "fields": [
            {"key": "creation_reason", "label": "Reason for audit", "source": "case.creation_reason"},
            {"key": "period_covered", "label": "Period covered", "source": "case.period"},
            {"key": "prior_audit", "label": "Previous audit history", "source": "case.previous_findings"},
        ],
    },
    {
        "key": "information",
        "title": "Information reviewed",
        "guidance": "The records and evidence the conclusions rest on.",
        "fields": [
            {
                "key": "records_reviewed",
                "label": "Records reviewed",
                "source": "outcome.investigation_performed",
            },
            {
                "key": "evidence_reviewed",
                "label": "Supporting evidence",
                "source": "outcome.evidence_reviewed",
            },
            {"key": "correspondence", "label": "Correspondence issued", "source": "outcome.correspondence"},
        ],
    },
    {
        "key": "non_response",
        "title": "Information requested and not provided",
        # The one section whose heading is itself an assertion. See populate().
        "omit_when_empty": True,
        "guidance": (
            "What was asked for and did not arrive, what that cost the audit, and the position "
            "the auditor took. Omitted entirely where no such position was recorded."
        ),
        "fields": [
            {"key": "requested", "label": "Requested", "source": "outcome.information_requested"},
            {
                "key": "not_provided",
                "label": "Not provided",
                "source": "outcome.information_not_provided",
            },
            {"key": "reminders", "label": "Reminders issued", "source": "outcome.reminders_issued"},
            {
                "key": "effect",
                "label": "Effect on the audit",
                "source": "outcome.non_response_effect",
            },
            {
                "key": "basis",
                "label": "Basis for proceeding",
                "source": "outcome.basis_for_proceeding",
            },
            {"key": "treatment", "label": "Treatment adopted", "source": "outcome.treatment_adopted"},
            {
                "key": "penalty",
                "label": "Penalty consideration",
                "source": "outcome.penalty_consideration",
            },
            {
                "key": "references",
                "label": "References",
                "source": "outcome.cooperation_references",
            },
        ],
    },
    {
        "key": "procedures",
        "title": "Audit procedures performed",
        "guidance": "The checks and analysis carried out.",
        "fields": [
            {"key": "procedures", "label": "Procedures performed", "source": "outcome.procedures"},
            {"key": "rounds", "label": "Investigation rounds", "source": "outcome.rounds"},
        ],
    },
    {
        "key": "reconciliation",
        "title": "Reconciliation results",
        "guidance": "Declared amounts against the records, with differences.",
        "fields": [
            {"key": "reconciliation", "label": "Reconciliation summary", "source": "outcome.reconciliation"},
        ],
    },
    {
        "key": "findings",
        "title": "Findings",
        "guidance": "Confirmed findings only. Resolved issues are not findings.",
        "fields": [
            {"key": "findings", "label": "Confirmed findings", "source": "outcome.findings"},
            {"key": "vat_impact", "label": "Total VAT impact", "source": "outcome.confirmed_vat_impact"},
            {"key": "resolved", "label": "Matters resolved during the audit", "source": "outcome.resolved"},
            {
                "key": "unresolved",
                "label": "Matters outstanding at finalization",
                "source": "outcome.unresolved",
            },
        ],
    },
    {
        "key": "regulatory",
        "title": "Applicable VAT requirements",
        "guidance": "Regulatory references associated with the findings.",
        "fields": [
            {"key": "references", "label": "References", "source": "outcome.regulatory"},
        ],
    },
    {
        "key": "conclusion",
        "title": "Conclusion",
        "guidance": "The auditor's conclusion. Written by the auditor.",
        "fields": [
            {"key": "conclusion", "label": "Conclusion", "source": "auditor"},
            {"key": "recommendations", "label": "Recommendations", "source": "auditor"},
            {"key": "signed_by", "label": "Signed by", "source": "case.team_officer"},
        ],
    },
]


def load_supplied_template() -> tuple[str, list[dict], str]:
    """Reads the supplied .docx. Falls back only if the file is unreadable."""
    try:
        title, sections = docx_template.parse(TEMPLATE_FILE.read_bytes(), sources=FIELD_SOURCES)
        return title, sections, TEMPLATE_FILE.name
    except (OSError, docx_template.TemplateError):
        logger.exception("The supplied report template could not be read.")
        return "VAT desk audit report (fallback structure)", FALLBACK_SECTIONS, ""


async def ensure_default_template(session: AsyncSession) -> ReportTemplate:
    """Registers the supplied template, so a report always has a shape.

    Re-read on every call, so replacing the .docx takes effect without a
    migration - the report format is the client's to change, not ours.
    """
    title, sections, filename = load_supplied_template()
    record = await session.scalar(select(ReportTemplate).where(ReportTemplate.key == DEFAULT_TEMPLATE_KEY))
    if record is None:
        record = ReportTemplate(key=DEFAULT_TEMPLATE_KEY, is_default=True)
        session.add(record)
    record.name = title
    record.sections = sections
    record.source_filename = filename
    await session.flush()
    return record


async def templates(session: AsyncSession) -> list[S.TemplateOut]:
    await ensure_default_template(session)
    records = (await session.execute(select(ReportTemplate).order_by(ReportTemplate.created_at))).scalars()
    return [
        S.TemplateOut(
            key=r.key,
            name=r.name,
            source_filename=r.source_filename,
            is_default=r.is_default,
            section_count=len(r.sections or []),
        )
        for r in records
    ]


async def register_template(
    session: AsyncSession, *, key: str, name: str, sections: list[dict], source_filename: str = ""
) -> ReportTemplate:
    """Stores a supplied template. Replaces one already registered under the key."""
    record = await session.scalar(select(ReportTemplate).where(ReportTemplate.key == key))
    if record is None:
        record = ReportTemplate(key=key, name=name, is_default=False)
        session.add(record)
    record.name = name
    record.sections = sections
    record.source_filename = source_filename
    await session.flush()
    return record


# --------------------------------------------------------------- population
def _money(value) -> str:
    if value in (None, ""):
        return ""
    return f"SAR {Decimal(str(value)):,.2f}"


def _period(case: AuditCase) -> str:
    if case.tax_period_from and case.tax_period_to:
        return f"{case.tax_period_from.isoformat()} to {case.tax_period_to.isoformat()}"
    return ""


def _bullets(items) -> str:
    return "\n".join(f"- {item}" for item in items if item)


def _penalty_text(penalty: dict) -> str:
    """What the report's "Penalties imposed" field says. Empty unless one is.

    The field asks what was *imposed*, and only a referral is that. "Not
    applicable" and "to be determined" are the audit saying no penalty has been
    imposed - and writing either of them into that field states something the
    auditor did not: on an ordinary audit where nothing about a penalty arose,
    the document would come back carrying a sentence about one.

    So on those two the field is left exactly as it was before any of this
    existed: the auditor's to write, or to leave. The position is still
    recorded on the report row and on the event log, so nothing is lost from
    the audit trail - it simply asserts nothing in a document that goes out.

    This is the field the export writes out, and for a while nothing wrote to
    it at all. The three columns were stored on the row, shown on the screen
    and put on the event log, and reached no block; a report exports its
    blocks, so an auditor could set a referral and download a document silent
    about it. Every part worked and the feature did not.

    ``withheld`` is the third way this comes back empty, and it is the one that
    used to be a 409. A referral with no amount, or an amount beside a position
    that is not one, is a penalty that cannot be *stated* - but it is not a
    reason to withhold the whole report, and the auditor's answer is still
    theirs. So it is recorded on the row and on the event log, kept off the
    document, and the field says which half does not hold.
    """
    if penalty.get("withheld"):
        return ""
    if not penalty.get("imposed"):
        return ""

    headline = penalty.get("position_label", "")
    if penalty.get("amount"):
        headline += f" - {penalty['amount']}"

    lines = [headline]
    if penalty.get("reason"):
        lines.append(penalty["reason"])
    return "\n\n".join(lines)


def _carried_open_text(overrides: list[dict]) -> list[str]:
    """The Critical exceptions still open when this outcome was signed off.

    Read off the overrides the finalize recorded, not recomputed: this is a
    report about the version that was actually signed, and the exceptions
    standing against the case today may already have moved on from it.

    Only ``CARRIED_OPEN`` entries are used. An ``ACCEPTED`` one was a decision
    an auditor made and recorded with a reason - that decision belongs beside
    the exception itself, on the Validation and Reconciliation tabs, not
    repeated here as though it were still open. Repeating it would say a
    resolved matter is unresolved, which is the wrong direction to be wrong in
    a report.
    """
    lines = []
    for entry in overrides:
        if entry.get("basis") != "CARRIED_OPEN":
            continue
        amount = _money(entry.get("amount_sar"))
        rule = entry.get("rule_id", "")
        ref = entry.get("evidence_ref", "")
        where = f" ({ref})" if ref else ""
        figure = f" - {amount}" if amount else ""
        lines.append(f"Critical exception {rule}{where}{figure} - open and undecided at sign-off.")
    return lines


def _findings_text(findings: list[dict]) -> str:
    """One block per confirmed finding, in the auditor's recorded wording."""
    blocks = []
    for index, finding in enumerate(findings, start=1):
        lines = [f"Finding {index} - {finding.get('title') or finding.get('flag_code', '')}"]
        # Where it came from is part of the finding. One confirmed from a check
        # has a rule, a population and a measured figure behind it; one the
        # auditor raised themselves has their judgement, and letting the two
        # read identically would overstate the second.
        if finding.get("origin") == "AUDITOR_ADDED":
            lines.append("Raised by the auditor during the audit, not by an automated check.")
        if finding.get("statement"):
            lines.append(finding["statement"])
        period = _finding_period(finding)
        if period:
            lines.append(f"Period concerned: {period}")
        amount, impact = _money(finding.get("amount")), _money(finding.get("vat_impact"))
        if amount:
            lines.append(f"Amount concerned: {amount}")
        if impact:
            lines.append(f"VAT impact: {impact}")
        # A check's code is not a document or a transaction, and a finding is
        # never named by the check that raised it. Snapshots taken before the
        # two were recorded apart carry it here, so it is read as what it is.
        related = str(finding.get("related_reference") or "")
        if related and not citing.is_check_code(related):
            lines.append(f"Related document or transaction: {related}")
        if finding.get("regulatory_reference"):
            lines.append(f"Relevant requirement: {finding['regulatory_reference']}")
        evidence = list(finding.get("supporting_evidence") or [])
        evidence += [
            attachment["filename"]
            for attachment in (finding.get("attachments") or [])
            if attachment.get("filename")
        ]
        if evidence:
            lines.append("Supporting evidence: " + ", ".join(dict.fromkeys(evidence)))
        if finding.get("auditor_comment"):
            lines.append(f"Auditor comment: {finding['auditor_comment']}")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


def _finding_period(finding: dict) -> str:
    """The months a finding is about, where the auditor narrowed them.

    Silent where they did not: an audit covering a year and a finding covering
    all of it are the same statement, and repeating the case period against
    every finding says nothing while looking like it does.
    """
    start, end = finding.get("period_from"), finding.get("period_to")
    if start and end:
        return f"{start} to {end}"
    return start or end or ""


def _assessment_text(findings: list[dict]) -> str:
    """The proposed measures, one per confirmed finding, with its justification.

    Silent where a finding could not be quantified rather than stating a figure
    the investigation does not support.
    """
    if not findings:
        return ""
    lines = []
    total = Decimal("0")
    quantified = 0
    for finding in findings:
        impact = finding.get("vat_impact")
        title = finding.get("title") or finding.get("flag_code", "")
        if impact in (None, ""):
            lines.append(
                f"- {title}: no measure proposed - the VAT effect could not be reliably "
                "calculated from the evidence held."
            )
            continue
        total += Decimal(str(impact))
        quantified += 1
        justification = finding.get("rationale") or finding.get("statement") or ""
        lines.append(f"- {title}: {_money(impact)}. {justification}".rstrip())
    if quantified:
        lines.append("")
        lines.append(f"Total proposed VAT assessment: {_money(total)}.")
    return "\n".join(lines)


def _indicator_outcomes(snapshot: dict) -> list[str]:
    """Each risk indicator and where the investigation left it."""
    # Only the flag-backed findings say anything about an indicator. An
    # auditor-added one answers no flag, and letting its empty flag_id into the
    # set would match any issue whose own flag_id was missing.
    confirmed = {f.get("flag_id") for f in snapshot.get("findings", []) if f.get("flag_id")}
    resolved = {i.get("flag_id") for i in snapshot.get("resolved_issues", [])}
    out = []
    for issue in snapshot.get("issues", []):
        flag_id = issue.get("flag_id")
        if flag_id in confirmed:
            state = "confirmed as a finding"
        elif flag_id in resolved:
            state = "resolved during the investigation"
        else:
            state = "remained open at finalization"
        out.append(f"{issue.get('flag_code')}: {state}")
    return out


def _reconciliation_text(rows: list[dict]) -> str:
    """One line per comparison: what it concluded, or why it could not.

    A comparison never drawn used to print as "reconciles" - its residual was
    None, None was read as nothing, and nothing was within tolerance - so a
    report over a case holding no bank statement said the bank receipts
    reconciled. Outcomes finalized before the status was stored carry none,
    and for those the stored verdict is all there is to print.
    """
    lines = []
    for row in rows:
        name = row.get("label", row.get("kind", ""))
        if row.get("status") in _NOT_DRAWN:
            why = str(row.get("blocked_by") or "").strip()
            lines.append(f"- {name}: not compared" + (f" - {why}" if why else ""))
            continue
        if row.get("status") == ReconciliationStatus.OVERLAPPING.value:
            # Not a residual, and not printed as one: the files as filed against
            # each purchase counted once, and what lies between is stated twice.
            lines.append(
                f"- {name}: as filed {_money(row.get('declared'))}, each purchase once "
                f"{_money(row.get('reconstructed'))} - {_money(row.get('unexplained'))} stated on more than "
                "one file"
            )
            continue
        state = "reconciles" if row.get("reconciles") else f"unexplained {_money(row.get('unexplained'))}"
        lines.append(
            f"- {name}: declared {_money(row.get('declared'))}, "
            f"per records {_money(row.get('reconstructed'))} - {state}"
        )
    return "\n".join(lines)


#: Stored as the enum's value, because the snapshot is JSON.
_NOT_DRAWN = frozenset({ReconciliationStatus.NOT_RUN.value, ReconciliationStatus.NOT_COMPARABLE.value})


def _requested_text(determinations: list[dict]) -> str:
    """What was asked for, when, and how long it has been outstanding."""
    lines = []
    for entry in determinations:
        outstanding = len(entry.get("outstanding", []))
        lines.append(
            f"{outstanding} item(s) requested and not provided, {entry.get('days_elapsed', 0)} "
            "calendar days after the request was issued."
        )
    return _bullets(lines)


def _reminders_text(determinations: list[dict]) -> str:
    """The reminders that went out, by date."""
    lines = []
    for entry in determinations:
        sent = entry.get("reminders", [])
        if not sent:
            # Recorded rather than omitted. A determination reached without a
            # reminder having gone out is a different audit from one reached
            # after two, and the report must not read the same for both.
            lines.append("No reminder is recorded as having been issued.")
            continue
        lines.extend(f"Reminder {r['number']} issued {r['sent_on']}." for r in sent)
    return _bullets(lines)


def _resolve(source: str, case: AuditCase, snapshot: dict, extras: dict, overrides: list[dict]) -> str:
    """The value for one template field, or "" when the case does not hold it."""
    counters = snapshot.get("counters") or {}
    resolvers = {
        "case.taxpayer_name": lambda: case.taxpayer.name if case.taxpayer else "",
        "case.tin": lambda: case.taxpayer.tin if case.taxpayer else "",
        "case.vat_number": lambda: case.taxpayer.vat_number if case.taxpayer else "",
        "case.case_number": lambda: case.case_number,
        "case.tax_type": lambda: case.tax_type,
        "case.place_of_audit": lambda: str(case.place_of_audit).replace("_", " ").title(),
        "case.period": lambda: _period(case),
        "case.creation_reason": lambda: case.creation_reason or "",
        "case.previous_findings": lambda: case.previous_findings or "",
        "case.team": lambda: ", ".join(
            part
            for part in (
                f"{case.audit_manager} (Manager)" if case.audit_manager else "",
                f"{case.audit_supervisor} (Supervisor)" if case.audit_supervisor else "",
                f"{case.audit_officer} (Officer)" if case.audit_officer else "",
            )
            if part
        ),
        "case.team_officer": lambda: case.audit_officer or "",
        "case.manager": lambda: case.audit_manager or "",
        "case.supervisor": lambda: case.audit_supervisor or "",
        "case.officer": lambda: case.audit_officer or "",
        "case.created_at": lambda: case.created_at.date().isoformat() if case.created_at else "",
        "case.contact": lambda: "\n".join(
            part
            for part in (
                f"Telephone: {case.taxpayer.contact_phone}" if case.taxpayer else "",
                f"Address: {case.taxpayer.contact_address}" if case.taxpayer else "",
                f"E-mail: {case.taxpayer.email}" if case.taxpayer else "",
            )
            if part and not part.endswith(": ")
        ),
        "report.date": lambda: date.today().isoformat(),
        "outcome.investigation_performed": lambda: _bullets(snapshot.get("investigation_performed", [])),
        "outcome.evidence_reviewed": lambda: _bullets(snapshot.get("evidence_reviewed", [])),
        "outcome.correspondence": lambda: _bullets(extras.get("correspondence", [])),
        "outcome.procedures": lambda: _bullets(extras.get("procedures", [])),
        "outcome.rounds": lambda: (
            f"{counters.get('investigation_rounds', 0)} round(s) executed."
            if counters.get("investigation_rounds")
            else ""
        ),
        "outcome.reconciliation": lambda: _reconciliation_text(snapshot.get("reconciliation_summary", [])),
        "outcome.findings": lambda: _findings_text(snapshot.get("findings", [])),
        "outcome.confirmed_vat_impact": lambda: _money(counters.get("confirmed_vat_impact")),
        "outcome.resolved": lambda: _bullets(
            f"{i.get('title')} - resolved during the investigation."
            for i in snapshot.get("resolved_issues", [])
        ),
        # Two different kinds of "left open at sign-off", both real and kept
        # apart in the wording: a material issue nobody decided, and a Critical
        # exception the auditor concluded around rather than resolved or
        # accepted. Combined here because this is the one field a reader looks
        # to for what still needs attention, and splitting it across two
        # sections would let one half go unread.
        "outcome.unresolved": lambda: _bullets(
            [
                f"{i.get('title')} - evidence remained insufficient at finalization."
                for i in snapshot.get("unresolved_issues", [])
            ]
            + _carried_open_text(overrides)
        ),
        "outcome.regulatory": lambda: _bullets(snapshot.get("regulatory_summary", [])),
        "outcome.information_requested": lambda: _requested_text(snapshot.get("non_response", [])),
        "outcome.information_not_provided": lambda: _bullets(
            [item for d in snapshot.get("non_response", []) for item in d.get("outstanding", [])]
        ),
        "outcome.reminders_issued": lambda: _reminders_text(snapshot.get("non_response", [])),
        "outcome.non_response_effect": lambda: "\n\n".join(
            d["effect"] for d in snapshot.get("non_response", []) if d.get("effect")
        ),
        "outcome.basis_for_proceeding": lambda: "\n\n".join(
            d["basis"] for d in snapshot.get("non_response", []) if d.get("basis")
        ),
        "outcome.treatment_adopted": lambda: _bullets(
            [
                " - ".join(filter(None, (d.get("treatment_label"), d.get("treatment_note"))))
                for d in snapshot.get("non_response", [])
            ]
        ),
        # What the auditor settled on for this audit, which is the figure the
        # report exists to state. Read from the extras rather than the outcome:
        # it is taken on the way to pressing generate, not a fact the case held
        # beforehand.
        "report.penalty": lambda: _penalty_text(extras.get("penalty") or {}),
        # And, separately, the position taken on each unanswered request. A
        # different question at a different scope - one silence, not the audit -
        # so it keeps its own field.
        "outcome.penalty_consideration": lambda: _bullets(
            [
                " - ".join(
                    filter(
                        None,
                        (
                            d.get("penalty_position_label"),
                            d.get("penalty_limb_label"),
                            d.get("penalty_note"),
                        ),
                    )
                )
                for d in snapshot.get("non_response", [])
            ]
        ),
        "outcome.cooperation_references": lambda: _bullets(
            [
                " - ".join(filter(None, (c.get("reference"), c.get("title"))))
                for d in snapshot.get("non_response", [])
                for c in d.get("citations", [])
            ]
        ),
        # What was asked for and what came back, in one place.
        "outcome.documents": lambda: _bullets(extras.get("documents", [])),
        # The proposed measures, from the confirmed findings and nothing else.
        "outcome.assessment": lambda: _assessment_text(snapshot.get("findings", [])),
        # The risk indicators the investigation raised, and how each resolved.
        "outcome.indicators": lambda: _bullets(
            f"{issue.get('flag_code')}: {issue.get('title')}" for issue in snapshot.get("issues", [])
        ),
        "outcome.indicator_outcomes": lambda: _bullets(_indicator_outcomes(snapshot)),
        # Sections the template expects the auditor to write themselves.
        "auditor": lambda: "",
    }
    resolver = resolvers.get(source)
    return (resolver() if resolver else "") or ""


def populate(
    template: ReportTemplate, case: AuditCase, outcome: InvestigationOutcome, extras: dict
) -> list[dict]:
    """Fills the template, marking anything the case cannot supply."""
    snapshot = outcome.snapshot or {}
    overrides = outcome.overrides or []
    # What a resolver has to say about why it produced nothing. A field left
    # empty because the case never held it and one left empty because the
    # drafter declined to state what it holds are different facts, and the
    # auditor is owed the second one. Keyed by field source, so a template that
    # points two fields at the same source gets the same sentence on both.
    notes = extras.get("field_notes") or {}
    sections = []
    for section in template.sections or []:
        blocks = []
        for field in section.get("fields", []):
            # A template is data, and it is the client's to replace. A field
            # without a key is one no block can be stored under and no edit can
            # ever reach, so it is left out rather than allowed to take the
            # report down - the same answer this engine gives a register whose
            # column it cannot bind. A missing label is survivable: the key is
            # what the auditor is shown until somebody fixes the template.
            key = str(field.get("key") or "").strip()
            if not key:
                continue
            source = field.get("source", "")
            # The template's own guidance beats our generic prompt, and is in
            # turn beaten by anything said about this particular draft - a
            # resolver that raised, or a note explaining what was withheld.
            supplied = field.get("guidance", "")
            try:
                value = _resolve(source, case, snapshot, extras, overrides)
                failed = ""
            except Exception as error:  # noqa: BLE001 - see below
                # One field the case could not answer must not cost the report.
                #
                # Every resolver reads the case, the outcome snapshot or the
                # extras, and any of them can meet a shape it was not written
                # for - a record from before a column existed, a template
                # pointing at a source that has since been renamed. Before this,
                # one such field returned a 500 and the auditor got no report at
                # all, with nothing on the screen saying which field or why.
                #
                # So the field becomes one the auditor completes, carrying what
                # went wrong. That is what NEEDS_AUDITOR_INPUT already means, and
                # it is the same rule the rest of the engine follows: a
                # limitation of the file is reported against the part it
                # actually reached, never as a refusal to produce anything.
                value = ""
                failed = f"{type(error).__name__}: {error}"
                logger.exception("report field %r could not be resolved from %r", key, source)
            if value:
                state = FieldSource.POPULATED
                guidance = supplied
            else:
                state = FieldSource.NEEDS_AUDITOR_INPUT
                guidance = (
                    f"This field could not be filled from the case record ({failed}). "
                    "Write it here, and tell whoever maintains the template."
                    if failed
                    else notes.get(source)
                    or supplied
                    or (
                        "The auditor writes this section."
                        if source == "auditor"
                        else "Not available from the case record - auditor input required."
                    )
                )
            blocks.append(
                {
                    "key": key,
                    "label": str(field.get("label") or key),
                    "value": value,
                    "source": state.value,
                    # Where the value would have come from, kept beside where it
                    # did. ``source`` above is the block's state, and the two
                    # sharing a word is why the drafter could not tell a prose
                    # section from a date: it only ever saw "needs the auditor",
                    # which "Place of audit" and "Conclusion" both are.
                    "field_source": source,
                    "guidance": guidance,
                }
            )
        if section.get("omit_when_empty") and not any(block["value"] for block in blocks):
            # Dropped entirely rather than shown with a prompt under it.
            #
            # An empty section is normally an instruction: the case has nothing
            # for "Conclusion", so the auditor writes one. A few sections are
            # not like that. A heading reading "Information requested and not
            # provided" over an auditor-input prompt states that there was a
            # non-response and we have not described it yet, on an audit where
            # everything asked for arrived on time. The heading itself is the
            # assertion, so the heading goes.
            continue
        # The same two rules the fields above follow, for the same reason. A
        # section with no key is one no block inside it can be addressed under
        # and no edit can reach, so it is left out; a missing title is
        # survivable, and the key is what the auditor is shown until somebody
        # fixes the template. Both used to be unguarded subscripts, which is a
        # supplied template taking the whole report down.
        section_key = str(section.get("key") or "").strip()
        if not section_key:
            continue
        sections.append(
            {
                "key": section_key,
                "title": str(section.get("title") or section_key),
                "guidance": section.get("guidance", ""),
                "blocks": blocks,
            }
        )
    return sections


def traceability(snapshot: dict) -> dict:
    """Finding -> the internal chain behind it, for the auditor only.

    The taxpayer-facing report never shows this; the platform keeps it so an
    auditor can walk a report line back to the transactions it came from.
    """
    chain = {}
    issues = {i.get("flag_id"): i for i in snapshot.get("issues", [])}
    for finding in snapshot.get("findings", []):
        issue = issues.get(finding.get("flag_id"), {})
        chain[str(finding.get("id"))] = {
            "flag_id": finding.get("flag_id"),
            "flag_code": finding.get("flag_code"),
            "round_number": finding.get("round_number"),
            "rules": issue.get("investigation_performed", []),
            "reconciliation": issue.get("reconciliation"),
            "evidence_requested": issue.get("evidence_requested", []),
            "evidence_received": issue.get("evidence_received", []),
            "regulatory": issue.get("regulatory", []),
        }
    return chain


def to_out(record: AuditReport, outcome_version: int) -> S.ReportOut:
    sections = [
        S.ReportSection(
            key=s["key"],
            title=s["title"],
            guidance=s.get("guidance", ""),
            blocks=[S.ReportBlock(**b) for b in s.get("blocks", [])],
        )
        for s in record.sections or []
    ]
    needing = sum(1 for s in sections for b in s.blocks if b.source == FieldSource.NEEDS_AUDITOR_INPUT.value)
    return S.ReportOut(
        id=record.id,
        outcome_id=record.outcome_id,
        outcome_version=outcome_version,
        template_key=record.template_key,
        template_name=record.template_name,
        status=record.status,
        version=record.version,
        sections=sections,
        traceability=record.traceability or {},
        penalty_position=record.penalty_position,
        penalty_amount=record.penalty_amount,
        penalty_reason=record.penalty_reason,
        fields_needing_input=needing,
        approved_by=record.approved_by,
        approved_at=record.approved_at,
        created_at=record.created_at,
        updated_at=record.updated_at,
    )


async def latest(session: AsyncSession, case_id: uuid.UUID) -> AuditReport | None:
    return await session.scalar(
        select(AuditReport)
        .where(AuditReport.case_id == case_id, AuditReport.status != ReportStatus.SUPERSEDED)
        .order_by(AuditReport.version.desc())
        .limit(1)
    )


async def _draft_narratives(case: AuditCase, outcome: InvestigationOutcome, sections: list[dict]) -> None:
    """Offers a first draft of the sections the auditor would otherwise write.

    Only the narrative ones - the fields carrying figures are populated from the
    case record and are not touched. The material is the finalized outcome's
    confirmed findings and nothing else: an open flag, an anomaly, or something
    the investigator raised that nobody decided on has no route into this
    function, which is how "not every anomaly becomes a finding" is enforced.

    Marked DRAFTED rather than POPULATED, so nothing generated is ever read as
    something the case record supplied, and a failure leaves the template's own
    prompt exactly as it was.
    """
    from ..ai import drafting
    from ..observability import build_traced_llm_service

    snapshot = outcome.snapshot or {}
    findings = snapshot.get("findings") or []
    if not findings:
        return

    pending = [
        block
        for section in sections
        for block in section.get("blocks", [])
        if block.get("source") == FieldSource.NEEDS_AUDITOR_INPUT.value
        and block.get("field_source", "") in NARRATIVE_SOURCES
    ]
    if not pending:
        return

    llm, _ = build_traced_llm_service()
    period = f"{case.tax_period_from} to {case.tax_period_to}"
    scope = snapshot.get("investigation_performed") or "Desk audit of the VAT return and registers."

    # At the same time, because no section reads another: each is written from
    # the same confirmed findings and differs only in what it is asked for.
    # Bounded, so a long template does not open thirty connections at once and
    # get itself rate limited - which would be slower than doing them in turn.
    limit = asyncio.Semaphore(_narrative_concurrency())

    async def write(block: dict) -> None:
        async with limit:
            narrative = await drafting.draft_narrative(
                case_number=case.case_number,
                tax_period=period,
                section_label=block.get("label", ""),
                guidance=block.get("guidance", ""),
                findings=findings,
                scope=str(scope),
                llm=llm,
            )
        if not narrative.drafted:
            return
        block["value"] = narrative.text
        block["source"] = FieldSource.DRAFTED.value
        block["guidance"] = "Drafted from the confirmed findings. Review and edit before approving."

    # One section failing is one section the auditor writes themselves, which
    # is the state it was already in. It is not a reason to lose the others.
    await asyncio.gather(*(write(block) for block in pending), return_exceptions=True)


def _narrative_concurrency() -> int:
    """How many sections may be drafted at once, as the operator set it."""
    from ..llm.config import get_llm_settings

    return max(1, get_llm_settings().llm_report_section_concurrency)


def check_penalty(position: PenaltyPosition, amount: Decimal | None, reason: str) -> str:
    """Whether the auditor's penalty decision holds together. Empty where it does.

    Three shapes, and each would put something untrue in a report. This used to
    refuse the whole draft, which confused two questions: whether the penalty
    can be *stated on a document* - it cannot - and whether the auditor may have
    the report at all. The answer to the second is always yes, so what this
    returns now withholds the penalty from the document and is shown on the
    field, while the row and the event log keep the auditor's answer as given.

    * **Referred with no amount.** The report would say a penalty was referred
      and name none, which is a sentence the taxpayer cannot answer.
    * **Referred with no reason.** A figure with no account of where it came
      from reads as the platform's, and the platform computed nothing.
    * **An amount under any other position.** A number beside "not applicable"
      contradicts the sentence next to it, and one of the two is wrong on a
      document that goes out.

    Nothing here checks the figure itself. There is no schedule in this platform
    to check it against, and inventing a ceiling to validate against would be
    exactly the fabrication the amount is carefully not.

    Each sentence is written to be read by the auditor on the field it emptied,
    so it says what does not hold rather than what was rejected.
    """
    if position is PenaltyPosition.REFERRED:
        if amount is None:
            return (
                "A referred penalty needs the amount. The report would otherwise say one was "
                "referred and name none."
            )
        if amount <= 0:
            return "A referred penalty needs an amount above zero."
        if not reason.strip():
            return (
                "A penalty needs the reason it was set at that amount. It is your "
                "characterisation, and a figure in a report with nothing behind it reads as "
                "the platform's."
            )
        return ""
    if amount is not None:
        return (
            f"An amount was given with the position '{PENALTY_POSITION_LABELS[position]}'. "
            "Either refer the penalty or leave the amount empty - a figure beside that "
            "sentence contradicts it."
        )
    return ""


async def draft(
    session: AsyncSession,
    case: AuditCase,
    outcome: InvestigationOutcome,
    *,
    template_key: str | None = None,
    extras: dict | None = None,
    penalty_position: PenaltyPosition = PenaltyPosition.TO_BE_DETERMINED,
    penalty_amount: Decimal | None = None,
    penalty_reason: str = "",
) -> AuditReport:
    """Produces a new draft from the finalized outcome, superseding any earlier one.

    The penalty travels in rather than being looked up, because it is a decision
    the auditor takes on the way to pressing generate - not a fact the case
    already holds. It is theirs: nothing here proposes an amount, and the
    platform has no schedule to check one against.
    """
    # What the auditor said is stored as they said it; what the document states
    # is a narrower question. A referral with no amount would put a sentence on
    # a page that goes out and name no figure, and an amount beside "not
    # applicable" contradicts the words next to it - so those are withheld from
    # the document and not from the record. Refusing the draft over either was
    # the previous answer, and it made settling the penalty a precondition of
    # producing the report an auditor wanted in order to settle it.
    withheld = check_penalty(penalty_position, penalty_amount, penalty_reason)
    notes = (extras or {}).get("field_notes") or {}

    await ensure_default_template(session)
    key = template_key or DEFAULT_TEMPLATE_KEY
    template = await session.scalar(select(ReportTemplate).where(ReportTemplate.key == key))
    if template is None:
        template = await ensure_default_template(session)

    existing = await latest(session, case.id)
    if existing is not None:
        existing.status = ReportStatus.SUPERSEDED

    version = (
        await session.scalar(select(func.max(AuditReport.version)).where(AuditReport.case_id == case.id))
    ) or 0

    # Into the extras bag, which is where a fact the template asks for that does
    # not live on the outcome belongs. Without this the three columns are stored
    # and shown and reach no block - and a report exports only its blocks, so an
    # auditor could set a referral of SAR 50,000, press Download as Word, and
    # receive a document that says nothing about it.
    sections = populate(
        template,
        case,
        outcome,
        {
            **(extras or {}),
            "penalty": {
                "imposed": penalty_position is PenaltyPosition.REFERRED,
                "position_label": PENALTY_POSITION_LABELS[penalty_position],
                "amount": _money(penalty_amount),
                "reason": penalty_reason.strip(),
                "withheld": withheld,
            },
            # The field says why it is empty, in the sentence ``check_penalty``
            # already wrote, instead of the generic "auditor input required"
            # that would read as the drafter having nothing to say about it.
            "field_notes": {**notes, "report.penalty": withheld} if withheld else notes,
        },
    )
    # Offering a first draft of the prose is the one part of this that reaches
    # outside the process, and it is the one part nothing depends on: a section
    # it does not write is a section the auditor writes, which is the state it
    # was already in. ``_draft_narratives`` already tolerates a single section
    # failing; this is the same judgement applied to the step as a whole, so a
    # model that cannot be reached costs the prose and not the report.
    try:
        await _draft_narratives(case, outcome, sections)
    except Exception:  # noqa: BLE001 - see above
        logger.exception("narrative drafting failed for case %s; the sections stand as populated", case.id)

    record = AuditReport(
        case_id=case.id,
        outcome_id=outcome.id,
        template_key=template.key,
        template_name=template.name,
        status=ReportStatus.DRAFT,
        version=version + 1,
        sections=sections,
        traceability=traceability(outcome.snapshot or {}),
        penalty_position=penalty_position,
        penalty_amount=penalty_amount,
        penalty_reason=penalty_reason.strip(),
    )
    session.add(record)
    await session.flush()
    return record


def export_docx(record: AuditReport) -> bytes:
    """The draft written back into the supplied template, as a Word document.

    Exports whatever the report currently holds, the auditor's edits included,
    so what is downloaded is what is on the screen.
    """
    values = {
        block["key"]: block.get("value", "")
        for section in record.sections or []
        for block in section.get("blocks", [])
        if block.get("value")
    }
    return docx_template.fill(TEMPLATE_FILE.read_bytes(), values)


def export_filename(record: AuditReport, case_number: str) -> str:
    """A name that says which case and which draft this is."""
    safe = re.sub(r"[^A-Za-z0-9._-]+", "-", case_number).strip("-") or "case"
    return f"audit-report-{safe}-v{record.version}.docx"


#: What each field will accept. Only the fields whose type is not prose are
#: listed: everything else is narrative, which accepts anything, and listing
#: those would be a table nobody maintains.
FIELD_TYPES: dict[str, FieldType] = {
    # The supplied ZATCA template's own keys, which are what a real report
    # carries. Typing only the fallback template's would have validated a
    # document nobody drafts.
    "audit_creation_date": FieldType.DATE,
    "date_audit_closed": FieldType.DATE,
    "meeting_date": FieldType.DATE,
    "field_audit_report_date": FieldType.DATE,
    "audit_case_tax_period": FieldType.DATE_RANGE,
    # The fallback template, used when the .docx cannot be read.
    "report_date": FieldType.DATE,
    "audit_period": FieldType.DATE_RANGE,
    "period_covered": FieldType.DATE_RANGE,
    "vat_impact": FieldType.MONEY,
}

#: Dates as the platform writes and reads them. A value that is not one of
#: these is not reinterpreted - deciding what "shortly after the period end"
#: means is choosing a date, and that is the auditor's to choose.
_DATE_FORMATS: tuple[str, ...] = ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d %B %Y", "%d %b %Y")


class FieldRejected(ValueError):
    """A value that will not read as the type the field declares.

    Raised rather than coerced. A report is signed, and a narrative sentence
    sitting in a date field looks on the signed page exactly like a date
    somebody established.
    """


def validate_field(key: str, value: str) -> str:
    """The value as it will be stored, or a refusal saying what was expected.

    Empty passes whatever the type: clearing a field is how an auditor says
    they do not have it, and §13 wants that blank rather than filled.
    """
    text = (value or "").strip()
    declared = FIELD_TYPES.get(key, FieldType.NARRATIVE)
    if not text or declared is FieldType.NARRATIVE or declared is FieldType.TEXT:
        return text

    if declared is FieldType.DATE:
        if _as_date(text) is None:
            raise FieldRejected(
                f"'{text}' is not a date. This field carries a date and nothing else, because a "
                f"sentence here reads on the signed report exactly like a date somebody "
                f"established. Write it as YYYY-MM-DD."
            )
        return text

    if declared is FieldType.DATE_RANGE:
        parts = [part.strip() for part in re.split(r"\s+to\s+|\s+-\s+|\s+–\s+", text) if part.strip()]
        if len(parts) != 2 or any(_as_date(part) is None for part in parts):
            raise FieldRejected(
                f"'{text}' is not a period. This field carries two dates - write them as "
                f"YYYY-MM-DD to YYYY-MM-DD."
            )
        return text

    if declared is FieldType.MONEY and money(text) is None:
        raise FieldRejected(
            f"'{text}' is not an amount. This field carries a figure, and a figure that cannot "
            f"be read is one nobody can add up."
        )
    return text


def _as_date(text: str) -> date | None:
    for pattern in _DATE_FORMATS:
        try:
            return datetime.strptime(text.strip(), pattern).date()
        except ValueError:
            continue
    return None


def apply_edit(record: AuditReport, payload: S.ReportUpdate) -> bool:
    """Writes one auditor edit into the draft. Returns whether anything changed.

    The sections are edited on a copy and assigned back, because SQLAlchemy
    compares a JSON column against the value it already holds - which is the
    very object an in-place edit would have changed, so the change would be
    invisible and the edit would be lost on the next read.
    """
    marking = payload.not_applicable is True
    if payload.section_key is None or payload.block_key is None:
        return False
    if not marking and payload.value is None:
        return False

    # §13 allows a field to be marked not applicable "only with a valid basis".
    # Without the reason stored beside it, a field somebody deliberately
    # cleared and a field somebody skipped read identically on a signed report.
    if marking and not (payload.basis or "").strip():
        raise FieldRejected(
            "Marking a field as not applicable needs a basis. Without one it cannot be told "
            "from a field nobody filled in, and the report is signed either way."
        )

    value = "" if marking else validate_field(payload.block_key, payload.value or "")

    sections = deepcopy(record.sections or [])
    for section in sections:
        if section["key"] != payload.section_key:
            continue
        for block in section.get("blocks", []):
            if block["key"] != payload.block_key:
                continue
            block["value"] = value
            block["source"] = (
                FieldSource.NOT_APPLICABLE.value if marking else FieldSource.AUDITOR_EDITED.value
            )
            block["guidance"] = (payload.basis or "").strip() if marking else ""
            record.sections = sections
            flag_modified(record, "sections")
            record.updated_at = datetime.now(UTC)
            return True
    return False


__all__ = [
    "DEFAULT_TEMPLATE_KEY",
    "FALLBACK_SECTIONS",
    "FIELD_SOURCES",
    "apply_edit",
    "draft",
    "ensure_default_template",
    "export_docx",
    "export_filename",
    "latest",
    "populate",
    "register_template",
    "templates",
    "to_out",
    "traceability",
]
