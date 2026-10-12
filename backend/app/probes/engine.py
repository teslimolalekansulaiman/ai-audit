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
from ..rules import flows
from ..rules.registry import RuleContext, concentrated, not_held
from .spec import (
    FLOW_SHAPES,
    NUMERIC_FIELDS,
    CompareOp,
    Condition,
    Probe,
    ProbeField,
    ProbeShape,
    ProbeStatus,
    Side,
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
        return None if bank is None else _read(ctx, bank.lines)
    if dataset is DatasetKind.TRIAL_BALANCE:
        ledger = ctx.ledger()
        return None if ledger is None else list(ledger.accounts)
    if dataset in (DatasetKind.CUSTOMS_IMPORT, DatasetKind.CUSTOMS_EXPORT):
        customs = ctx.customs(dataset)
        return None if customs is None else list(customs.lines)
    return None


class _ReadLine:
    """A bank line with what rule 22's reading made of it.

    Everything else is the line's own, read through to it, so a probe asking
    for a date or a narrative gets the line's. A credit the auditor divided is
    one of these per part, each carrying its part's amount and answer: summed,
    the parts are the line, and filtered, each is what the auditor said it is.
    """

    __slots__ = ("_line", "read_as", "deposit_amount")

    def __init__(self, line: object, read_as: str, deposit_amount: Decimal | None) -> None:
        self._line = line
        self.read_as = read_as
        self.deposit_amount = deposit_amount

    def __getattr__(self, name: str) -> object:
        return getattr(self._line, name)


def _answer(read: object | None) -> str:
    """One reading as the word ``read_as`` answers with."""
    if read is None:
        return "UNREAD"
    label = getattr(getattr(read, "label", None), "value", getattr(read, "label", ""))
    if label == "UNCLEAR":
        return "UNCLEAR"
    if label == "ENGAGES":
        return getattr(read, "engaged_limb", "") or "SUPPLY"
    return getattr(read, "excluded_under", "") or "NOT_A_SUPPLY"


def _read(ctx: RuleContext, lines: list[object]) -> list[object]:
    """Every line of a statement, each carrying what its reading made of it."""
    from ..investigation.questions import RECEIPT_QUESTION_KEY

    found: list[object] = []
    for line in lines:
        if not getattr(line, "is_deposit", False):
            found.append(_ReadLine(line, "", getattr(line, "deposit_amount", None)))
            continue
        row_id = getattr(line, "row_id", None)
        parts = ctx.line_parts.get(row_id) if row_id is not None else None
        if parts and quantise(sum((part.amount for part in parts), ZERO)) == quantise(
            line.deposit_amount or ZERO
        ):
            found.extend(_ReadLine(line, _answer(part.reading), part.amount) for part in parts)
            continue
        found.append(
            _ReadLine(line, _answer(ctx.reading(RECEIPT_QUESTION_KEY, line.description)), line.deposit_amount)
        )
    return found


#: The column each document dates its rows by.
#:
#: The trial balance is deliberately absent and not an oversight: its rows are
#: balances as at a date, not events on one, so there is no per-row date to read
#: and its coverage cannot be established this way. Reported as unknown rather
#: than assumed to be the period, because assuming is exactly the failure this
#: whole thing exists to catch.
DATE_COLUMN: dict[DatasetKind, ProbeField] = {
    DatasetKind.SALES_REGISTER: ProbeField.INVOICE_DATE,
    DatasetKind.PURCHASE_REGISTER: ProbeField.INVOICE_DATE,
    DatasetKind.TAXPAYER_IMPORTS: ProbeField.INVOICE_DATE,
    DatasetKind.TAXPAYER_EXPORTS: ProbeField.INVOICE_DATE,
    DatasetKind.EXEMPT_PURCHASES: ProbeField.INVOICE_DATE,
    DatasetKind.REVERSE_CHARGE_PURCHASES: ProbeField.INVOICE_DATE,
    DatasetKind.CUSTOMS_IMPORT: ProbeField.DECLARATION_DATE,
    DatasetKind.CUSTOMS_EXPORT: ProbeField.DECLARATION_DATE,
    DatasetKind.BANK_STATEMENT: ProbeField.TRANSACTION_DATE,
}


@dataclass(frozen=True, slots=True)
class Coverage:
    """What period the rows actually summed belong to.

    A probe reads every row of the document it names. Nothing filters them to
    the case's period, and nothing should - a question about the file is a
    question about the file. But a figure quoted without the period it came from
    is the arithmetic this engine exists to make trustworthy, applied to the
    wrong year: a trial balance as at September 2026 put against a sales
    register covering the last quarter of 2025 produces a difference that is
    exact to the halala and about nothing at all.

    So the span travels with the figure, and whether it meets the case's period
    is settled here in Python rather than left for a reader to notice.
    """

    #: Earliest and latest row date, or None where the document dates no rows.
    earliest: date | None = None
    latest: date | None = None
    #: The case's own period, for the comparison below.
    period_from: date | None = None
    period_to: date | None = None
    #: Why the span could not be read, when it could not.
    unknown_because: str = ""

    @property
    def outside(self) -> bool:
        """Whether every row summed falls outside the audit period.

        The case worth shouting about: not a file that overruns its period at
        the edges, but one that is about a different period entirely, where the
        whole figure is answering a question nobody asked.
        """
        if self.earliest is None or self.latest is None:
            return False
        if self.period_from is None or self.period_to is None:
            return False
        return self.latest < self.period_from or self.earliest > self.period_to

    def describe(self) -> str:
        if self.earliest is None or self.latest is None:
            return self.unknown_because or "The rows carry no date, so their period is unknown."
        span = f"{self.earliest.isoformat()} to {self.latest.isoformat()}"
        if self.period_from is None or self.period_to is None:
            return f"The rows summed cover {span}. The case states no audit period."
        period = f"{self.period_from.isoformat()} to {self.period_to.isoformat()}"
        if self.outside:
            return (
                f"The rows summed cover {span}, entirely outside the audit period {period}. "
                "This figure is about a different period from the one under audit."
            )
        if self.earliest < self.period_from or self.latest > self.period_to:
            return f"The rows summed cover {span}, which runs outside the audit period {period}."
        return f"The rows summed cover {span}, inside the audit period {period}."


def coverage(ctx: RuleContext, dataset: DatasetKind, rows: list[object]) -> Coverage:
    """The span of dates across the rows of one side of a measurement."""
    bounds = Coverage(period_from=ctx.period_from, period_to=ctx.period_to)
    column = DATE_COLUMN.get(dataset)
    if column is None:
        return Coverage(
            period_from=ctx.period_from,
            period_to=ctx.period_to,
            unknown_because=(
                f"{dataset.value.replace('_', ' ').lower()} dates no rows, so which period "
                "these figures belong to cannot be read off them."
            ),
        )
    dates = [value for row in rows if isinstance(value := _value(row, column), date)]
    if not dates:
        return Coverage(
            period_from=ctx.period_from,
            period_to=ctx.period_to,
            unknown_because="No row carried a readable date, so their period is unknown.",
        )
    return Coverage(
        earliest=min(dates),
        latest=max(dates),
        period_from=bounds.period_from,
        period_to=bounds.period_to,
    )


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
            summary=f"Needs the {wanted}, which {_where(ctx, probe.dataset)}.",
            skipped_reason=not_held(ctx, (probe.dataset,), name=_name),
        )

    if probe.compares:
        own = probe.own_side
        sides: list[list[tuple[Side, list[object]]]] = []
        for side in (own, probe.against):
            held: list[tuple[Side, list[object]]] = []
            for population_ in side.populations:
                # The probe's own document is already in hand; every other
                # population is fetched, and one the case does not hold stops
                # the comparison rather than counting as nil.
                found = rows if population_ is own else population(ctx, population_.dataset)
                if found is None:
                    wanted = _name(population_.dataset)
                    return ProbeResult(
                        probe=probe,
                        status=ProbeStatus.NOT_RUN,
                        summary=f"Needs the {wanted} to compare, which {_where(ctx, population_.dataset)}.",
                        skipped_reason=not_held(ctx, (population_.dataset,), name=_name),
                    )
                held.append((population_, found))
            sides.append(held)
        return _compare(probe, sides[0], sides[1], ctx)

    return _measure(probe, rows, coverage(ctx, probe.dataset, rows))


def _name(dataset: DatasetKind) -> str:
    return dataset.value.replace("_", " ").title()


def _where(ctx: RuleContext, dataset: DatasetKind) -> str:
    """Where a document the probe needs is, when it is not in front of it."""
    return "is attached but could not be read" if dataset in ctx.unreadable else "is not on the case"


def _compare(
    probe: Probe,
    mine: list[tuple[Side, list[object]]],
    theirs: list[tuple[Side, list[object]]],
    ctx: RuleContext,
) -> ProbeResult:
    """Two sides, each one population or several, and what is left between them.

    Both sides are summed here. The investigator may have reasoned its way to
    this comparison, and it still never states either figure or the difference -
    which is the same split every other probe keeps, held at the one shape where
    a model is most likely to want to do the arithmetic itself.
    """

    def summed(
        side: list[tuple[Side, list[object]]],
    ) -> tuple[Decimal, list[object], list[str], list[Coverage]]:
        amount, matched, parts, covers = ZERO, [], [], []
        for population_, rows in side:
            kept = [row for row in rows if all(_matches(row, c) for c in population_.where)]
            figure = total(_value(row, population_.measure) for row in kept)
            amount = quantise(amount + figure)
            matched.extend(kept)
            parts.append(
                f"{population_.dataset.value.replace('_', ' ').lower()}: {figure:,.2f} ({len(kept)} row(s))"
            )
            covers.append(coverage(ctx, population_.dataset, kept or rows))
        return amount, matched, parts, covers

    left, kept, left_parts, left_covers = summed(mine)
    right, kept_against, right_parts, right_covers = summed(theirs)
    difference = quantise(left - right)
    own, side = probe.own_side, probe.against

    metrics = {
        "population": str(len(mine[0][1])),
        "matched": str(len(kept)),
        "filter": ", and ".join(c.describe() for c in probe.where) or "(the whole document)",
        "left": str(left),
        "left_rows": str(len(kept)),
        "right": str(right),
        "right_rows": str(len(kept_against)),
        "against": side.describe(),
        "against_population": str(sum(len(rows) for _, rows in theirs)),
        # Which period each side's rows belong to. A difference between two
        # documents about different periods is exact and meaningless, and the
        # two are indistinguishable from the figure alone.
        "covers": " ".join(dict.fromkeys(cover.describe() for cover in left_covers)),
        "against_covers": " ".join(dict.fromkeys(cover.describe() for cover in right_covers)),
    }
    # Each population's own figure, where a side is more than one: a total
    # made of three files is checked against the three, not taken on trust.
    if own.plus:
        metrics["left_parts"] = "; ".join(left_parts)
    if side.plus:
        metrics["right_parts"] = "; ".join(right_parts)
    # A side is about another period only where every population on it is: a
    # side of three files, one of which carries a single line dated the month
    # before, is this period's side with a line at its edge - and each
    # population's own span is in the cover above, line by line.
    #
    # A population that dates nothing is not evidence either way. A trial
    # balance beside a register dated wholly in another year used to keep its
    # side from counting as outside, so of four relationships on one case,
    # each with a register in another period, three carried the warning and
    # the one with an account on the same side did not. Its period is unknown,
    # which is said; the dated rows beside it are still in another period.
    if any(_wholly_outside(covers) for covers in (left_covers, right_covers)):
        metrics["period_warning"] = (
            "At least one side is entirely outside the audit period, so this difference "
            "does not measure a shortfall in the period under audit."
        )
    elif any(_dated_part_outside(covers) for covers in (left_covers, right_covers)):
        metrics["period_warning"] = (
            "Every dated row on at least one side falls outside the audit period, and the rest "
            "of that side carries no date to place it, so this difference does not measure a "
            "shortfall in the period under audit."
        )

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
        rows_matched=len(kept),
        rows_evaluated=len(mine[0][1]),
        amount_matched=left,
        detail=_rows(kept, probe),
        metrics=metrics,
    )


def _wholly_outside(covers: list[Coverage]) -> bool:
    """Whether every population on one side is dated, and dated in another period."""
    return bool(covers) and all(cover.outside for cover in covers)


def _dated_part_outside(covers: list[Coverage]) -> bool:
    """Whether everything on one side that carries a date is in another period.

    True only where something is dated and something is not: a side nothing on
    which is dated says nothing about its period, and one wholly dated is the
    case above.
    """
    dated = [cover for cover in covers if cover.earliest is not None and cover.latest is not None]
    return bool(dated) and len(dated) < len(covers) and all(cover.outside for cover in dated)


def _measure(probe: Probe, rows: list[object], covers: Coverage) -> ProbeResult:
    matched = [row for row in rows if all(_matches(row, condition) for condition in probe.where)]
    metrics: dict[str, str] = {
        "population": str(len(rows)),
        "matched": str(len(matched)),
        "filter": ", and ".join(c.describe() for c in probe.where) or "(the whole document)",
        "covers": covers.describe(),
    }
    if covers.outside:
        metrics["period_warning"] = (
            "Every row summed falls outside the audit period, so this figure is about a "
            "different period from the one under audit."
        )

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

    if probe.shape in FLOW_SHAPES:
        return _flow(probe, matched, metrics)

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


def _flow(
    probe: Probe, matched: list[object], metrics: dict[str, str]
) -> tuple[Decimal, list[ProbeRow], Decimal]:
    """Money in against money out on the lines that matched, by the shared arithmetic.

    The investigator measured the same thing with the same function, so a
    figure it quoted and the test that checks it cannot disagree about what
    "matched" means.
    """
    money_in = total(_value(row, ProbeField.DEPOSIT_AMOUNT) for row in matched)
    money_out = total(_value(row, ProbeField.WITHDRAWAL_AMOUNT) for row in matched)
    metrics["money_in"] = str(quantise(money_in))
    metrics["money_out"] = str(quantise(money_out))

    if probe.shape is ProbeShape.RETENTION:
        retained = money_in - money_out
        metrics["retained"] = str(quantise(retained))
        return _share(retained, money_in), _rows(matched, probe), retained

    days = flows.by_day(
        (
            _value(row, ProbeField.TRANSACTION_DATE),
            _value(row, ProbeField.DEPOSIT_AMOUNT),
            _value(row, ProbeField.WITHDRAWAL_AMOUNT),
        )
        for row in matched
    )
    found = flows.matched(days)
    value = total(flows_[0] for flows_ in found.values())
    metrics["active_days"] = str(len(days))
    metrics["days_with_money_in_and_out"] = str(len(flows.both_ways(days)))
    metrics["matched_days"] = str(len(found))
    metrics["tolerance"] = f"{flows.DEFAULT_TOLERANCE:.0%}"
    metrics["value_in_on_matched_days"] = str(quantise(value))
    detail = [
        ProbeRow(
            reference=day.isoformat(),
            values={"money_in": str(quantise(money[0])), "money_out": str(quantise(money[1]))},
            amount=money[0],
        )
        for day, money in sorted(found.items(), key=lambda item: item[1][0], reverse=True)[:DETAIL_LIMIT]
    ]
    return _share(value, money_in), detail, value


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
    named = (probe.measure, probe.group_by, *(c.field for c in probe.where))
    if probe.shape in FLOW_SHAPES:
        named = (
            ProbeField.TRANSACTION_DATE,
            ProbeField.DEPOSIT_AMOUNT,
            ProbeField.WITHDRAWAL_AMOUNT,
            *(c.field for c in probe.where),
        )
    for probe_field in named:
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
            values={probe_field.value: _text(_value(row, probe_field)) for probe_field in shown},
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
    elif probe.shape is ProbeShape.RETENTION:
        body = f"{measured:.2%} of the money paid in is still in the account, across {matched} line(s)."
    elif probe.shape is ProbeShape.MATCHED_DAYS:
        body = (
            f"{measured:.2%} of the money paid in arrived on days when the money paid out was within "
            f"{flows.DEFAULT_TOLERANCE:.0%} of it, across {matched} line(s)."
        )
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
