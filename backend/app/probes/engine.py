"""Executing a probe.

The other half of the split the whole platform rests on: a probe says what to
look at, and this says what the answer is. Everything here is exact arithmetic
over rows the parser produced, so the same spec run against the same pinned
dataset gives the same number every time - with or without a model reachable,
today or at a tribunal in two years.

A probe result is never a finding. It is a measure, its threshold, and the rows
behind it, for an auditor to decide about.
"""

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from ..domain.money import ZERO, quantise, total
from ..rules.registry import RegisterView, RowView, RuleContext
from .spec import (
    NUMERIC_FIELDS,
    CompareOp,
    Condition,
    Probe,
    ProbeField,
    ProbeShape,
    ProbeStatus,
)

#: Rows kept against a result, so a measure can be traced to its lines. A probe
#: is a lead, and a lead nobody can open is not one.
DETAIL_LIMIT = 50


@dataclass(frozen=True, slots=True)
class ProbeRow:
    """One line, or one group, behind a measure."""

    reference: str
    values: dict[str, str]
    amount: Decimal | None = None


@dataclass(slots=True)
class ProbeResult:
    probe: Probe
    status: ProbeStatus
    summary: str
    measured: Decimal | None = None
    rows_matched: int = 0
    rows_evaluated: int = 0
    amount_matched: Decimal | None = None
    detail: list[ProbeRow] = field(default_factory=list)
    metrics: dict[str, str] = field(default_factory=dict)
    skipped_reason: str | None = None

    @property
    def flagged(self) -> bool:
        return self.status is ProbeStatus.FLAGGED


def _value(row: RowView, probe_field: ProbeField) -> object:
    return getattr(row, probe_field.value, None)


def _matches(row: RowView, condition: Condition) -> bool:
    held = _value(row, condition.field)
    if condition.op is CompareOp.IS_NULL:
        return held is None or (isinstance(held, str) and not held.strip())
    if condition.op is CompareOp.NOT_NULL:
        return held is not None and (not isinstance(held, str) or bool(held.strip()))
    if held is None:
        return False

    if condition.field in NUMERIC_FIELDS and condition.op is not CompareOp.CONTAINS:
        if not isinstance(held, Decimal):
            return False
        wanted = condition.value
        if not isinstance(wanted, Decimal):
            return False
        return {
            CompareOp.EQ: held == wanted,
            CompareOp.NE: held != wanted,
            CompareOp.GT: held > wanted,
            CompareOp.GTE: held >= wanted,
            CompareOp.LT: held < wanted,
            CompareOp.LTE: held <= wanted,
            CompareOp.BETWEEN: condition.upper is not None and wanted <= held <= condition.upper,
        }[condition.op]

    text = held.isoformat() if isinstance(held, date) else str(held)
    wanted_text = str(condition.value)
    if condition.op is CompareOp.CONTAINS:
        return wanted_text.lower() in text.lower()
    return {
        CompareOp.EQ: text == wanted_text,
        CompareOp.NE: text != wanted_text,
        CompareOp.GT: text > wanted_text,
        CompareOp.GTE: text >= wanted_text,
        CompareOp.LT: text < wanted_text,
        CompareOp.LTE: text <= wanted_text,
        CompareOp.BETWEEN: wanted_text <= text <= str(condition.upper),
    }[condition.op]


def _group_key(row: RowView, probe_field: ProbeField) -> str:
    held = _value(row, probe_field)
    if held is None:
        return "(not stated)"
    return held.isoformat() if isinstance(held, date) else str(held)


def _share(part: Decimal, whole: Decimal) -> Decimal:
    return (part / whole).quantize(Decimal("0.0001")) if whole else ZERO


def execute(probe: Probe, ctx: RuleContext) -> ProbeResult:
    """Answers one probe against the round's data.

    A probe whose dataset is not on the case is recorded as not run, naming what
    it wanted - the same treatment a rule gets, and for the same reason: an
    unanswered question must never read as a clean answer.
    """
    register = ctx.register(probe.dataset)
    if register is None:
        wanted = probe.dataset.value.replace("_", " ").title()
        return ProbeResult(
            probe=probe,
            status=ProbeStatus.NOT_RUN,
            summary=f"Needs the {wanted}, which is not on the case.",
            skipped_reason=f"Requires {wanted}, which has not been provided.",
        )
    return _measure(probe, register)


def _measure(probe: Probe, register: RegisterView) -> ProbeResult:
    rows = register.rows
    matched = [row for row in rows if all(_matches(row, condition) for condition in probe.where)]
    metrics: dict[str, str] = {
        "population": str(len(rows)),
        "matched": str(len(matched)),
        "filter": ", and ".join(c.describe() for c in probe.where) or "(the whole register)",
    }

    measured, detail, amount_matched = _apply(probe, register, matched, metrics)
    if probe.threshold is not None:
        metrics["threshold"] = probe.threshold.describe(as_share=probe.unit == "share")

    status = ProbeStatus.MEASURED
    if probe.threshold is not None and measured is not None:
        status = ProbeStatus.FLAGGED if probe.threshold.breached(measured) else ProbeStatus.WITHIN

    return ProbeResult(
        probe=probe,
        status=status,
        summary=_summarise(probe, measured, len(matched), status),
        measured=measured,
        rows_matched=len(matched),
        rows_evaluated=len(rows),
        amount_matched=amount_matched,
        detail=detail,
        metrics=metrics,
    )


def _apply(
    probe: Probe, register: RegisterView, matched: list[RowView], metrics: dict[str, str]
) -> tuple[Decimal | None, list[ProbeRow], Decimal | None]:
    """The arithmetic for one shape, and the rows worth keeping behind it."""
    if probe.shape is ProbeShape.COUNT:
        return Decimal(len(matched)), _rows(matched, probe), None

    if probe.shape is ProbeShape.DISTINCT:
        groups = _grouped(matched, probe.group_by)
        metrics["groups"] = str(len(groups))
        return Decimal(len(groups)), _group_rows(groups, probe), None

    measured_total = total(_value(row, probe.measure) for row in matched)

    if probe.shape is ProbeShape.SUM:
        return measured_total, _rows(matched, probe), measured_total

    if probe.shape is ProbeShape.SHARE:
        population = total(_value(row, probe.measure) for row in register.rows)
        metrics["population_value"] = str(population)
        metrics["matched_value"] = str(measured_total)
        return _share(measured_total, population), _rows(matched, probe), measured_total

    # CONCENTRATION: the largest group's share of what matched.
    groups = _grouped(matched, probe.group_by)
    metrics["groups"] = str(len(groups))
    metrics["matched_value"] = str(measured_total)
    if not groups:
        return ZERO, [], measured_total
    ranked = sorted(groups.items(), key=lambda entry: _sum_rows(entry[1], probe.measure), reverse=True)
    largest = _sum_rows(ranked[0][1], probe.measure)
    metrics["largest_group"] = ranked[0][0]
    metrics["largest_group_value"] = str(largest)
    return _share(largest, measured_total), _group_rows(dict(ranked), probe), measured_total


def _sum_rows(rows: list[RowView], measure: ProbeField | None) -> Decimal:
    return total(_value(row, measure) for row in rows) if measure else ZERO


def _grouped(rows: list[RowView], probe_field: ProbeField | None) -> dict[str, list[RowView]]:
    groups: dict[str, list[RowView]] = {}
    if probe_field is None:
        return groups
    for row in rows:
        groups.setdefault(_group_key(row, probe_field), []).append(row)
    return groups


def _rows(matched: list[RowView], probe: Probe) -> list[ProbeRow]:
    """The largest matching lines, so the biggest numbers are the ones on show."""
    if probe.measure is not None:
        matched = sorted(matched, key=lambda row: _value(row, probe.measure) or ZERO, reverse=True)
    return [
        ProbeRow(
            reference=row.reference,
            values={
                "invoice_date": row.invoice_date.isoformat() if row.invoice_date else "",
                "counterparty": row.counterparty_name or row.counterparty_tax_id or "",
                "amount_excl_vat": str(row.amount_excl_vat) if row.amount_excl_vat is not None else "",
                "vat_charged": str(row.vat_charged) if row.vat_charged is not None else "",
            },
            amount=row.amount_excl_vat,
        )
        for row in matched[:DETAIL_LIMIT]
    ]


def _group_rows(groups: dict[str, list[RowView]], probe: Probe) -> list[ProbeRow]:
    entries = [
        ProbeRow(
            reference=key,
            values={
                "invoices": str(len(rows)),
                "value": str(quantise(_sum_rows(rows, probe.measure))) if probe.measure else "",
            },
            amount=_sum_rows(rows, probe.measure) if probe.measure else None,
        )
        for key, rows in groups.items()
    ]
    if probe.measure is not None:
        entries.sort(key=lambda entry: entry.amount or ZERO, reverse=True)
    return entries[:DETAIL_LIMIT]


def _summarise(probe: Probe, measured: Decimal | None, matched: int, status: ProbeStatus) -> str:
    """States the measure. Never an opinion about what it means."""
    if measured is None:
        return "Nothing to measure."
    if probe.shape is ProbeShape.COUNT:
        body = f"{int(measured)} row(s) match."
    elif probe.shape is ProbeShape.DISTINCT:
        name = probe.group_by.value.replace("_", " ")
        body = f"{int(measured)} distinct {name} value(s) across {matched} row(s)."
    elif probe.shape is ProbeShape.SUM:
        body = f"SAR {quantise(measured)} across {matched} row(s)."
    elif probe.shape is ProbeShape.SHARE:
        body = f"{measured:.2%} of the register's value, across {matched} row(s)."
    else:
        name = probe.group_by.value.replace("_", " ")
        body = f"The largest {name} takes {measured:.2%} of the value across {matched} row(s)."

    if probe.threshold is None:
        return body
    threshold = probe.threshold.describe(as_share=probe.unit == "share")
    if status is ProbeStatus.FLAGGED:
        return f"{body} Past the {threshold} threshold, so worth an explanation."
    if status is ProbeStatus.WITHIN:
        return f"{body} Within the {threshold} threshold."
    return body
