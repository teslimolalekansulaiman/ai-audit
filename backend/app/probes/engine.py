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
from enum import StrEnum

from ..domain.money import ZERO, quantise, total
from ..investigation.enums import REGISTER_DATASETS, DatasetKind
from ..rules.registry import RuleContext, concentrated
from .spec import (
    NUMERIC_FIELDS,
    CompareOp,
    Condition,
    Probe,
    ProbeField,
    ProbeShape,
    ProbeStatus,
    attribute_for,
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


def population(ctx: RuleContext, dataset: DatasetKind) -> list[object] | None:
    """The rows of one document, whatever kind of document it is.

    None where the case does not hold it, which is not the same as holding an
    empty one: a question asked of a file nobody supplied has not been answered,
    and the caller reports it as not run rather than as zero.
    """
    if dataset in REGISTER_DATASETS:
        register = ctx.register(dataset)
        return None if register is None else list(register.rows)
    if dataset is DatasetKind.BANK_STATEMENT:
        bank = ctx.bank()
        return None if bank is None else list(bank.lines)
    if dataset is DatasetKind.TRIAL_BALANCE:
        ledger = ctx.ledger()
        return None if ledger is None else list(ledger.accounts)
    if dataset in (DatasetKind.CUSTOMS_IMPORT, DatasetKind.CUSTOMS_EXPORT):
        customs = ctx.customs(dataset)
        return None if customs is None else list(customs.lines)
    return None


def _value(row: object, probe_field: ProbeField) -> object:
    """One column of one row.

    Read through :func:`attribute_for` because a confirmed account role is
    called `role` on the view and `account_role` in a spec - the spec's name
    has to say which role it means when somebody reads it back in two years.
    """
    held = getattr(row, attribute_for(probe_field), None)
    # An enum answers as its value, so a condition can be written against the
    # word an auditor would use rather than against a Python repr.
    return held.value if isinstance(held, StrEnum) else held


def _matches(row: object, condition: Condition) -> bool:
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


def _group_key(row: object, probe_field: ProbeField) -> str:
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
    rows = population(ctx, probe.dataset)
    if rows is None:
        wanted = _name(probe.dataset)
        return ProbeResult(
            probe=probe,
            status=ProbeStatus.NOT_RUN,
            summary=f"Needs the {wanted}, which is not on the case.",
            skipped_reason=f"Requires {wanted}, which has not been provided.",
        )

    if probe.compares:
        other = population(ctx, probe.against.dataset)
        if other is None:
            wanted = _name(probe.against.dataset)
            return ProbeResult(
                probe=probe,
                status=ProbeStatus.NOT_RUN,
                summary=f"Needs the {wanted} to compare against, which is not on the case.",
                skipped_reason=f"Requires {wanted}, which has not been provided.",
            )
        return _compare(probe, rows, other)

    return _measure(probe, rows)


def _name(dataset: DatasetKind) -> str:
    return dataset.value.replace("_", " ").title()


def _compare(probe: Probe, rows: list[object], other: list[object]) -> ProbeResult:
    """Two populations, and what is left between them.

    Both sides are summed here. The investigator may have reasoned its way to
    this comparison, and it still never states either figure or the difference -
    which is the same split every other probe keeps, held at the one shape where
    a model is most likely to want to do the arithmetic itself.
    """
    side = probe.against
    mine = [row for row in rows if all(_matches(row, c) for c in probe.where)]
    theirs = [row for row in other if all(_matches(row, c) for c in side.where)]

    left = total(_value(row, probe.measure) for row in mine)
    right = total(_value(row, side.measure) for row in theirs)
    difference = quantise(left - right)

    metrics = {
        "population": str(len(rows)),
        "matched": str(len(mine)),
        "filter": ", and ".join(c.describe() for c in probe.where) or "(the whole document)",
        "left": str(left),
        "left_rows": str(len(mine)),
        "right": str(right),
        "right_rows": str(len(theirs)),
        "against": side.describe(),
        "against_population": str(len(other)),
    }

    status = ProbeStatus.MEASURED
    if probe.threshold is not None:
        metrics["threshold"] = probe.threshold.describe()
        status = ProbeStatus.FLAGGED if probe.threshold.breached(difference) else ProbeStatus.WITHIN

    return ProbeResult(
        probe=probe,
        status=status,
        summary=(
            f"{left:,.2f} against {right:,.2f}, leaving {difference:,.2f}"
            + ("." if status is ProbeStatus.MEASURED else f" - {status.value.lower()}.")
        ),
        measured=difference,
        rows_matched=len(mine),
        rows_evaluated=len(rows),
        amount_matched=left,
        detail=_rows(mine, probe),
        metrics=metrics,
    )


def _measure(probe: Probe, rows: list[object]) -> ProbeResult:
    matched = [row for row in rows if all(_matches(row, condition) for condition in probe.where)]
    metrics: dict[str, str] = {
        "population": str(len(rows)),
        "matched": str(len(matched)),
        "filter": ", and ".join(c.describe() for c in probe.where) or "(the whole document)",
    }

    measured, detail, amount_matched = _apply(probe, rows, matched, metrics)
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
    probe: Probe, rows: list[object], matched: list[object], metrics: dict[str, str]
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
        whole = total(_value(row, probe.measure) for row in rows)
        metrics["population_value"] = str(whole)
        metrics["matched_value"] = str(measured_total)
        return _share(measured_total, whole), _rows(matched, probe), measured_total

    # CONCENTRATION: the largest group's share of what matched, ranked by the
    # size of what each moved rather than by its sign.
    #
    # The fifth concentration in the codebase and the last to learn it. Ranked
    # by signed total it named the *least* negative group as the largest on an
    # all-negative population - the smallest contributor - and divided by a
    # denominator that netted charges against reversals, which returns shares
    # below zero or above one. A share below zero can never exceed a threshold,
    # so a genuinely concentrated file read as within it: a silent pass.
    groups = _grouped(matched, probe.group_by)
    metrics["groups"] = str(len(groups))
    metrics["matched_value"] = str(measured_total)
    if not groups:
        return ZERO, [], measured_total
    ranking = concentrated({key: _sum_rows(rows, probe.measure) for key, rows in groups.items()})
    largest, value = ranking.ranked[0]
    metrics["largest_group"] = largest
    metrics["largest_group_value"] = str(value)
    # The denominator beside the share, because a share whose denominator is not
    # on screen cannot be checked - and here it is deliberately not the netted
    # total above.
    metrics["share_of"] = str(ranking.size)
    says = ranking.says("group")
    if says:
        metrics["sign"] = says
    ordered = {key: groups[key] for key, _ in ranking.ranked}
    # Quantised like every other share this engine reports.
    return ranking.share(1).quantize(Decimal("0.0001")), _group_rows(ordered, probe), measured_total


def _sum_rows(rows: list[object], measure: ProbeField | None) -> Decimal:
    return total(_value(row, measure) for row in rows) if measure else ZERO


def _grouped(rows: list[object], probe_field: ProbeField | None) -> dict[str, list[object]]:
    groups: dict[str, list[object]] = {}
    if probe_field is None:
        return groups
    for row in rows:
        groups.setdefault(_group_key(row, probe_field), []).append(row)
    return groups


def _detail_fields(probe: Probe) -> tuple[ProbeField, ...]:
    """Which columns to show behind a measure.

    The ones the question itself named - what was summed, what was grouped on,
    what was filtered - rather than a fixed set. A fixed set was four register
    columns, which was fine while a probe could only read a register and is a
    crash on a bank line. Showing the question's own fields also answers the
    thing an auditor actually asks of a detail row, which is *why is this one
    here*.
    """
    seen: list[ProbeField] = []
    for probe_field in (probe.measure, probe.group_by, *(c.field for c in probe.where)):
        if probe_field is not None and probe_field not in seen:
            seen.append(probe_field)
    return tuple(seen[:6])


def _rows(matched: list[object], probe: Probe) -> list[ProbeRow]:
    """The largest matching lines, so the biggest numbers are the ones on show."""
    if probe.measure is not None:
        matched = sorted(matched, key=lambda row: _value(row, probe.measure) or ZERO, reverse=True)
    shown = _detail_fields(probe)
    return [
        ProbeRow(
            reference=str(getattr(row, "reference", "") or ""),
            values={
                probe_field.value: _text(_value(row, probe_field)) for probe_field in shown
            },
            amount=_value(row, probe.measure) if probe.measure is not None else None,
        )
        for row in matched[:DETAIL_LIMIT]
    ]


def _text(held: object) -> str:
    if held is None:
        return ""
    return held.isoformat() if isinstance(held, date) else str(held)


def _group_rows(groups: dict[str, list[object]], probe: Probe) -> list[ProbeRow]:
    entries = [
        ProbeRow(
            reference=key,
            values={
                "rows": str(len(rows)),
                "value": str(quantise(_sum_rows(rows, probe.measure))) if probe.measure else "",
            },
            amount=_sum_rows(rows, probe.measure) if probe.measure else None,
        )
        for key, rows in groups.items()
    ]
    if probe.measure is not None:
        # By size, not by sign - the same ordering the concentration ranking
        # uses, so the list an auditor reads agrees with the group it just
        # named as the largest. Sorted by the signed amount, a register written
        # on the credit side put its biggest contributor last.
        entries.sort(key=lambda entry: abs(entry.amount or ZERO), reverse=True)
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
