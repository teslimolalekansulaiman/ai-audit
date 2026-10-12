"""Checks over a bank statement, before anything is reconciled against it.

A statement is the one document on a case the taxpayer did not write. That is
what makes it worth having and what makes it dangerous: the figures are the
bank's, so they are not in doubt, and every reconciliation the platform runs
against sales is only as good as the file it was given. A statement missing its
last fortnight reconciles to a shortfall that looks exactly like undeclared
revenue.

So nothing here compares the bank with anything else - that work already exists
and reads these rows. What is asked here is whether the rows can be relied on at
all:

    structure   is this export the shape the engine reads, and what is absent
    period      do the dates parse, and do they cover the period under audit
    the walk    does the opening balance plus the movements reach the closing
                balance the statement itself states
    the signs   is one column the money in and the other the money out, all the
                way down, or do they swap somewhere
    completeness do the material lines carry a date, an amount and a direction
    duplicates  is a transaction on the file twice, exactly or nearly
    reversals   are there equal and opposite pairs that net to nothing
    pairing     does money arrive and leave again in matched amounts
    gaps        are there stretches with no transactions inside an active period
    extremes    is one movement large enough to decide the whole reconciliation
    counterparties is the activity concentrated on a few names

The last five produce a measurement and no verdict. A large deposit is not a
finding, a gap is not a finding, and a pass-through pattern is not a finding -
each is a thing an auditor should see before reading a reconciliation, and
calling any of them non-compliance would be inventing a conclusion the file
cannot support.

Nothing here classifies a transaction. Whether a credit is a sale, a loan, a
transfer between the taxpayer's own accounts or a customer refund is a judgement
about meaning, and a keyword list attempting it would pass silently on every
statement written in a language the list does not hold. What the deterministic
side can say is that two movements are equal and opposite, or that one name
receives a third of the money - and those are said here, as measurements, for
somebody else to interpret.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from datetime import timedelta
from decimal import Decimal

from ..domain.documents import DocumentKind
from ..domain.money import ZERO, quantise
from ..investigation.enums import DatasetKind, RuleCategory, RuleStatus, Severity
from .cells import Cells
from .registry import (
    BankLineView,
    BankView,
    ExceptionRecord,
    RuleContext,
    RuleOutcome,
    RuleSpec,
    Subject,
    concentrated,
    not_run,
    passed,
    rule,
)

#: Every bank check needs the statement and nothing else.
_REQUIRES = frozenset({DatasetKind.BANK_STATEMENT})

#: How far apart two movements may fall and still be read as a pair. Wide enough
#: for a settlement that clears the following week, narrow enough that two
#: unrelated round numbers a quarter apart are not called a pair.
_PAIR_WINDOW = timedelta(days=7)

#: A reversal is the same amount back the other way, and banks post them close
#: together - a longer window turns every repeated round figure into a reversal.
_REVERSAL_WINDOW = timedelta(days=3)

#: A movement this many times the median is reported as one worth looking at.
#: The median rather than the mean, because one large movement drags a mean up
#: until it stops describing the account it was computed from.
_EXTREME_MULTIPLE = Decimal("20")

#: A run of quiet days longer than this many times the account's normal gap is
#: reported. Relative rather than absolute: a fortnight of silence means one
#: thing on an account posting daily and nothing at all on one posting monthly.
_GAP_MULTIPLE = 6

#: Below this many transactions there is no distribution to speak of, and a
#: "20 times the median" statement about nine lines is arithmetic theatre.
_ENOUGH_FOR_A_SHAPE = 12


def _view(ctx: RuleContext) -> tuple[BankView | None, RuleOutcome | None]:
    """The statement, or the reason there is nothing to read."""
    view = ctx.bank()
    if view is None:
        return None, not_run("No bank statement has been provided in a form these checks can read.")
    if not view.lines:
        return None, not_run("The bank statement contains no transactions.")
    return view, None


def _readable(field_name: str) -> str:
    return field_name.replace("_", " ")


def _movement(line: BankLineView) -> Decimal | None:
    """The line's signed movement, or None where it states neither side.

    Absent is not zero. A row carrying neither a deposit nor a withdrawal has
    not moved nothing; it has failed to say, and every sum including it as zero
    would be quietly wrong.
    """
    if line.deposit_amount is None and line.withdrawal_amount is None:
        return None
    return line.net_movement


def _dated(lines: Iterable[BankLineView]) -> list[BankLineView]:
    return [line for line in lines if line.transaction_date is not None]


def _listed(values: list[str], most: int = 20) -> str:
    """Values in a line of text, the first ``most`` of them and how many more."""
    shown = ", ".join(values[:most])
    return f"{shown} and {len(values) - most} more" if len(values) > most else shown


def _cells_behind(cells: Cells, line: BankLineView, absent: list[str]) -> dict[str, str]:
    """What the file had where a line's date or amount should have been."""
    found = {}
    if "date" in absent:
        found["date_cell"] = cells.of(line, "transaction_date")
    if "amount" in absent:
        found["in_cell"] = cells.of(line, "deposit_amount")
        found["out_cell"] = cells.of(line, "withdrawal_amount")
    return found


# --------------------------------------------------------------- the structure
def _structure(ctx: RuleContext) -> RuleOutcome:
    """What this export gave the engine, against what the schema declares.

    Both directions, and neither is a finding about the taxpayer: an absent
    column limits what everything below can say, and a column nothing reads is
    as likely to be a gap in this engine's vocabulary as one nobody needs.
    """
    view, declined = _view(ctx)
    if declined is not None:
        return declined

    absent = sorted(view.missing_fields or ())
    extra = list(view.unmapped_columns or ())
    metrics = {
        "transactions": str(len(view.lines)),
        "fields_absent": str(len(absent)),
        "columns_not_read": str(len(extra)),
        "states_opening_balance": "yes" if view.opening_balance is not None else "no",
        "states_closing_balance": "yes" if view.closing_balance is not None else "no",
    }
    if not absent and not extra:
        return passed(
            f"Every column the engine reads is present, and every column of the file is read "
            f"({len(view.lines)} transaction(s)).",
            evaluated=len(view.lines),
            **metrics,
        )

    exceptions = [
        ExceptionRecord(
            reference=f"Missing column: {_readable(name)}",
            computed={
                "field": _readable(name),
                "state": "Absent from the file",
                "consequence": "Checks reading this field cannot run against this file.",
            },
            dataset_id=view.dataset_id,
        )
        for name in absent
    ] + [
        ExceptionRecord(
            reference=f"Column not read: {header}",
            computed={
                "header": header,
                "state": "Read by no check",
                "consequence": "No canonical field was bound to this column, so nothing examines it.",
            },
            dataset_id=view.dataset_id,
        )
        for header in extra
    ]
    parts = []
    if absent:
        parts.append(f"{len(absent)} declared field(s) absent: {', '.join(_readable(n) for n in absent)}")
    if extra:
        parts.append(f"{len(extra)} column(s) read by nothing: {', '.join(extra)}")
    return RuleOutcome(
        RuleStatus.WARNING,
        f"The file differs from the bank statement schema - {'; '.join(parts)}.",
        records_evaluated=len(view.lines),
        exceptions=exceptions,
        metrics=metrics,
        unit="column",
    )


# ------------------------------------------------------------------- the period
def _period(ctx: RuleContext) -> RuleOutcome:
    """Whether the statement covers the period the case is auditing.

    A statement short of its last fortnight reconciles to a shortfall that reads
    exactly like undeclared revenue, so this runs before anything compares the
    two. What is reported is the coverage, not a verdict: a taxpayer may
    legitimately have supplied one month, and this says so rather than deciding
    what it means.
    """
    view, declined = _view(ctx)
    if declined is not None:
        return declined
    if ctx.period_from is None or ctx.period_to is None:
        return not_run("This case states no audit period, so the statement's dates cannot be placed in one.")

    dated = _dated(view.lines)
    undated = len(view.lines) - len(dated)
    if not dated:
        return not_run("No transaction on this statement carries a date that could be read.")

    first = min(line.transaction_date for line in dated)
    last = max(line.transaction_date for line in dated)
    outside = [line for line in dated if not (ctx.period_from <= line.transaction_date <= ctx.period_to)]
    if len(outside) == len(dated):
        # Not a statement short by some days: a statement and a period that
        # never meet. Counted as a shortfall it read as hundreds of days
        # missing, which is a finding about the bank file when the fault may
        # as easily be the period typed on the case. Both are named, and
        # neither is chosen.
        return RuleOutcome(
            RuleStatus.EXCEPTION,
            f"None of the statement's {len(dated)} dated transaction(s) falls inside the period under "
            f"audit: the statement runs {first.isoformat()} to {last.isoformat()}, and the case period "
            f"is {ctx.period_from.isoformat()} to {ctx.period_to.isoformat()}. Either the case period or "
            "the statement is wrong, and nothing on this statement can be compared with the period "
            "until that is settled.",
            records_evaluated=len(view.lines),
            exceptions=[
                ExceptionRecord(
                    reference="Statement coverage",
                    computed={
                        "covers": f"{first.isoformat()} to {last.isoformat()}",
                        "audit_period": f"{ctx.period_from.isoformat()} to {ctx.period_to.isoformat()}",
                        "overlap": "none",
                    },
                    dataset_id=view.dataset_id,
                )
            ],
            metrics={
                "statement_from": first.isoformat(),
                "statement_to": last.isoformat(),
                "audit_from": ctx.period_from.isoformat(),
                "audit_to": ctx.period_to.isoformat(),
                "transactions": str(len(view.lines)),
                "outside_the_period": str(len(outside)),
            },
        )
    metrics = {
        "statement_from": first.isoformat(),
        "statement_to": last.isoformat(),
        "audit_from": ctx.period_from.isoformat(),
        "audit_to": ctx.period_to.isoformat(),
        "transactions": str(len(view.lines)),
        "undated": str(undated),
        "outside_the_period": str(len(outside)),
    }

    shortfalls = []
    if first > ctx.period_from:
        shortfalls.append(f"nothing before {first.isoformat()}, {(first - ctx.period_from).days} day(s) in")
    if last < ctx.period_to:
        shortfalls.append(f"nothing after {last.isoformat()}, {(ctx.period_to - last).days} day(s) short")

    if not shortfalls and not undated:
        return passed(
            f"The statement covers the period under audit, {first.isoformat()} to {last.isoformat()}, "
            f"with every one of {len(dated)} transaction(s) dated.",
            evaluated=len(dated),
            **metrics,
        )

    exceptions = []
    if shortfalls:
        exceptions.append(
            ExceptionRecord(
                reference="Statement coverage",
                computed={
                    "covers": f"{first.isoformat()} to {last.isoformat()}",
                    "audit_period": f"{ctx.period_from.isoformat()} to {ctx.period_to.isoformat()}",
                    "shortfall": "; ".join(shortfalls),
                },
                dataset_id=view.dataset_id,
            )
        )
    if undated:
        # Which lines, and what their date cells held. The count alone said
        # there were some and left the auditor to find them; each is also
        # raised on its own by the completeness check, so this names them
        # rather than repeating them.
        cells = Cells(view.lines)
        lines = [line for line in view.lines if line.transaction_date is None]
        written = sorted({cells.of(line, "transaction_date") for line in lines})
        exceptions.append(
            ExceptionRecord(
                reference="Transactions with no readable date",
                computed={
                    "transactions": str(undated),
                    "rows": _listed([str(line.row_number) for line in lines]),
                    "date_cells": _listed(written),
                    "value_moved": str(
                        quantise(sum((abs(m) for line in lines if (m := _movement(line)) is not None), ZERO))
                    ),
                    "consequence": "These lines cannot be placed inside or outside the period.",
                },
                dataset_id=view.dataset_id,
            )
        )
    said = "; ".join(shortfalls) if shortfalls else f"{undated} transaction(s) carry no readable date"
    return RuleOutcome(
        RuleStatus.WARNING,
        f"The statement does not cover the period under audit as supplied - {said}. Any comparison "
        "against it measures a shorter period than the return declares.",
        records_evaluated=len(view.lines),
        exceptions=exceptions,
        metrics=metrics,
    )


# --------------------------------------------------------------------- the walk
def _walks(ctx: RuleContext) -> RuleOutcome:
    """Opening balance, plus every movement, against the closing balance stated.

    The one question a statement can answer entirely from itself, and the one
    worth asking first: a file that does not walk is missing lines, carrying
    lines that are not movements, or reading a column the wrong way round - and
    each of those makes every figure below it wrong by an amount nobody knows.

    Declines where the file states neither end, which is most of them. That is a
    limitation of the export rather than a fault in it, and reporting a pass
    from a statement that never stated a balance would be the false pass this
    engine exists to avoid.
    """
    view, declined = _view(ctx)
    if declined is not None:
        return declined
    if view.opening_balance is None or view.closing_balance is None:
        missing = "an opening" if view.opening_balance is None else "a closing"
        if view.opening_balance is None and view.closing_balance is None:
            missing = "an opening or a closing"
        return not_run(
            f"This statement states no {missing} balance, so the movements on it cannot be walked "
            "from one end of the period to the other."
        )

    movements = [m for m in (_movement(line) for line in view.lines) if m is not None]
    unmoved = len(view.lines) - len(movements)
    walked = quantise(view.opening_balance + sum(movements, start=ZERO))
    stated = quantise(view.closing_balance)
    difference = quantise(walked - stated)
    metrics = {
        "opening_balance": str(quantise(view.opening_balance)),
        "movements": str(len(movements)),
        "net_movement": str(quantise(sum(movements, start=ZERO))),
        "closing_computed": str(walked),
        "closing_stated": str(stated),
        "difference": str(difference),
    }
    if unmoved:
        metrics["lines_stating_no_amount"] = str(unmoved)

    if ctx.tolerance.within_aggregate(difference):
        return passed(
            f"The statement walks: SAR {quantise(view.opening_balance):,} plus {len(movements)} "
            f"movement(s) reaches the SAR {stated:,} it states as its closing balance.",
            evaluated=len(view.lines),
            **metrics,
        )
    return RuleOutcome(
        RuleStatus.EXCEPTION,
        f"The statement does not walk. Its opening balance plus the movements on it reaches "
        f"SAR {walked:,}, and it states a closing balance of SAR {stated:,} - a difference of "
        f"SAR {difference:,}. Lines are missing from this file, or something on it is not a movement.",
        records_evaluated=len(view.lines),
        exceptions=[
            ExceptionRecord(
                reference="Balance roll-forward",
                computed=metrics,
                amount=abs(difference),
                dataset_id=view.dataset_id,
            )
        ],
        amount_affected=abs(difference),
        metrics=metrics,
    )


# -------------------------------------------------------------------- the signs
def _signs(ctx: RuleContext) -> RuleOutcome:
    """Whether one column is the money in and the other the money out.

    Two shapes say it is not. A line carrying a figure in both columns has not
    said which way it went; a line carrying a negative in one of them is using
    that column for both directions, which means the other column's meaning is
    not what it appears either. Either way a sum over the file is adding
    receipts to payments, and the reconciliation that follows is arithmetic on
    two different things.
    """
    view, declined = _view(ctx)
    if declined is not None:
        return declined

    both, negative = [], []
    for line in view.lines:
        deposit, withdrawal = line.deposit_amount, line.withdrawal_amount
        if deposit is not None and withdrawal is not None and deposit != ZERO and withdrawal != ZERO:
            both.append(line)
        elif (deposit is not None and deposit < ZERO) or (withdrawal is not None and withdrawal < ZERO):
            negative.append(line)

    metrics = {
        "transactions": str(len(view.lines)),
        "both_directions": str(len(both)),
        "negative_amounts": str(len(negative)),
    }
    if not both and not negative:
        return passed(
            f"Each of {len(view.lines)} transaction(s) states its amount in one direction only.",
            evaluated=len(view.lines),
            **metrics,
        )

    exceptions = [
        ExceptionRecord(
            reference=line.reference,
            computed={
                "deposit": str(line.deposit_amount),
                "withdrawal": str(line.withdrawal_amount),
                "reading": "Both columns carry a figure, so the direction is not stated.",
            },
            amount=abs(line.net_movement),
            row_id=line.row_id,
            dataset_id=view.dataset_id,
        )
        for line in both
    ] + [
        ExceptionRecord(
            reference=line.reference,
            computed={
                "deposit": str(line.deposit_amount),
                "withdrawal": str(line.withdrawal_amount),
                "reading": "A negative figure, so this column carries movements in both directions.",
            },
            amount=abs(line.net_movement),
            row_id=line.row_id,
            dataset_id=view.dataset_id,
        )
        for line in negative
    ]
    return RuleOutcome(
        RuleStatus.WARNING,
        f"{len(exceptions)} transaction(s) do not state one direction each - "
        f"{len(both)} carry a figure in both columns and {len(negative)} carry a negative one. "
        "Totals summed from this file add receipts to payments until the convention is settled.",
        records_evaluated=len(view.lines),
        exceptions=exceptions,
        metrics=metrics,
    )


# ------------------------------------------------------------- what is missing
def _complete(ctx: RuleContext) -> RuleOutcome:
    """Whether each line says when and how much.

    Stated as a share of value as well as a count, because twelve incomplete
    rows out of nine hundred is a different fact depending on whether they carry
    SAR 400 or a third of the account.

    The description used to be tested here too, which made this three checks
    wearing one verdict: a line missing only its narrative was reported by a
    rule called "states when, how much and what it was", and an auditor could
    not tell from that which of the three was absent or draft a request for it.
    It is ``BNK-DSC-001`` now - the same check every other transaction-level
    document gets - and this keeps the two fields no request can supply.
    """
    view, declined = _view(ctx)
    if declined is not None:
        return declined

    # A file with no date column is a listing, not a statement with its dates
    # left out line by line. That is one fact about the file, which the
    # structure check states once; counting it again against every line made
    # an undated list of deposits a warning about every deposit on it.
    dated = "transaction_date" not in (view.missing_fields or ())
    incomplete = []
    for line in view.lines:
        absent = []
        if dated and line.transaction_date is None:
            absent.append("date")
        if _movement(line) is None:
            absent.append("amount")
        if absent:
            incomplete.append((line, absent))

    known = quantise(sum((abs(m) for m in (_movement(line) for line in view.lines) if m is not None), ZERO))
    unstated = quantise(sum((abs(m) for line, _ in incomplete if (m := _movement(line)) is not None), ZERO))
    cells = Cells(view.lines)
    metrics = {
        "transactions": str(len(view.lines)),
        "incomplete": str(len(incomplete)),
        "value_of_incomplete_lines": str(unstated),
        "value_moved": str(known),
    }
    if not incomplete:
        if not dated:
            return passed(
                f"Each of {len(view.lines)} transaction(s) states an amount. The file carries no "
                "date column, so no line was tested for one - the structure check reports it.",
                evaluated=len(view.lines),
                **metrics,
            )
        return passed(
            f"Each of {len(view.lines)} transaction(s) states a date and an amount.",
            evaluated=len(view.lines),
            **metrics,
        )
    return RuleOutcome(
        RuleStatus.WARNING,
        f"{len(incomplete)} of {len(view.lines)} transaction(s) do not state a date or an "
        f"amount. Nothing below ages or matches them, and they carry SAR {unstated:,} of the "
        "movement on this file.",
        records_evaluated=len(view.lines),
        exceptions=[
            ExceptionRecord(
                reference=line.reference,
                computed={
                    "absent": ", ".join(absent),
                    "row": str(line.row_number),
                    **_cells_behind(cells, line, absent),
                },
                amount=abs(m) if (m := _movement(line)) is not None else None,
                row_id=line.row_id,
                dataset_id=view.dataset_id,
            )
            for line, absent in incomplete
        ],
        amount_affected=unstated or None,
        metrics=metrics,
    )


# ---------------------------------------------------------------- duplicates
def _key(line: BankLineView, *, with_description: bool) -> tuple:
    parts = [
        line.transaction_date.isoformat() if line.transaction_date else "",
        str(_movement(line)),
        (line.counterparty_ref or "").strip().upper(),
    ]
    if with_description:
        parts.append(" ".join((line.description or "").split()).upper())
    return tuple(parts)


def _duplicates(ctx: RuleContext) -> RuleOutcome:
    """The same date, amount, reference and narration on more than one line.

    An account can legitimately take the same amount from the same payer twice
    in a day, so this is a question rather than a finding - but the shape it
    detects is also exactly what a file exported twice, or a month appended to
    itself, looks like, and that doubles a population nobody checked.
    """
    view, declined = _view(ctx)
    if declined is not None:
        return declined
    usable = [line for line in view.lines if line.transaction_date and _movement(line) is not None]
    if not usable:
        return not_run(
            "No transaction on this statement states both a date and an amount, so no two of them "
            "can be compared."
        )

    grouped: dict[tuple, list[BankLineView]] = defaultdict(list)
    for line in usable:
        grouped[_key(line, with_description=True)].append(line)
    repeated = {key: lines for key, lines in grouped.items() if len(lines) > 1}

    if not repeated:
        return passed(
            f"No transaction repeats another exactly across {len(usable)} line(s).",
            evaluated=len(usable),
            transactions_tested=str(len(usable)),
        )

    exposure = ZERO
    exceptions = []
    for lines in repeated.values():
        repeated_value = quantise(
            sum((abs(m) for line in lines[1:] if (m := _movement(line)) is not None), ZERO)
        )
        exposure += repeated_value
        exceptions.append(
            ExceptionRecord(
                reference=lines[0].reference,
                computed={
                    "occurrences": str(len(lines)),
                    "rows": ", ".join(str(line.row_number) for line in lines),
                    "amount_each": str(_movement(lines[0])),
                    "value_repeated": str(repeated_value),
                },
                amount=repeated_value,
                row_id=lines[1].row_id,
                dataset_id=view.dataset_id,
                with_rows=_besides(lines, lines[1]),
            )
        )
    return RuleOutcome(
        RuleStatus.WARNING,
        f"{len(exceptions)} transaction(s) appear more than once with the same date, amount, "
        f"reference and description, repeating SAR {exposure:,} of movement. An account can take "
        "the same amount twice in a day; a file exported twice looks the same.",
        records_evaluated=len(usable),
        exceptions=exceptions,
        amount_affected=exposure,
        metrics={"transactions_tested": str(len(usable)), "value_repeated": str(exposure)},
        unit="transaction",
    )


def _besides(lines: list[BankLineView], shown: BankLineView) -> tuple[object, ...]:
    """Every other line of a group, in the statement's order, beside the one it is filed against."""
    return tuple(line.row_id for line in lines if line is not shown)


def _near_duplicates(ctx: RuleContext) -> RuleOutcome:
    """The same date, amount and reference, with the narration differing.

    Reported separately from the exact case and never collapsed. Two postings a
    bank wrote up differently are one transaction ingested twice; two genuinely
    separate payments of the same amount on the same day are two. Nothing here
    can tell which, and netting them would destroy the evidence either way.
    """
    view, declined = _view(ctx)
    if declined is not None:
        return declined
    usable = [line for line in view.lines if line.transaction_date and _movement(line) is not None]
    if not usable:
        return not_run(
            "No transaction on this statement states both a date and an amount, so no two of them "
            "can be compared."
        )

    grouped: dict[tuple, list[BankLineView]] = defaultdict(list)
    for line in usable:
        grouped[_key(line, with_description=False)].append(line)

    near = []
    for lines in grouped.values():
        if len(lines) < 2:
            continue
        narrations = {" ".join((line.description or "").split()).upper() for line in lines}
        if len(narrations) > 1:
            near.append(lines)

    if not near:
        return passed(
            f"No two transactions share a date, an amount and a reference while differing only in "
            f"their description, across {len(usable)} line(s).",
            evaluated=len(usable),
            transactions_tested=str(len(usable)),
        )

    exposure = ZERO
    exceptions = []
    for lines in near:
        repeated_value = quantise(
            sum((abs(m) for line in lines[1:] if (m := _movement(line)) is not None), ZERO)
        )
        exposure += repeated_value
        exceptions.append(
            ExceptionRecord(
                reference=lines[0].reference,
                computed={
                    "occurrences": str(len(lines)),
                    "rows": ", ".join(str(line.row_number) for line in lines),
                    "amount_each": str(_movement(lines[0])),
                    "descriptions": " | ".join((line.description or "").strip() for line in lines),
                },
                amount=repeated_value,
                row_id=lines[1].row_id,
                dataset_id=view.dataset_id,
                with_rows=_besides(lines, lines[1]),
            )
        )
    return RuleOutcome(
        RuleStatus.WARNING,
        f"{len(exceptions)} group(s) of transactions share a date, an amount and a reference while "
        f"their descriptions differ, covering SAR {exposure:,} beyond the first of each. Nothing "
        "here decides whether they are one transaction written twice or two that happen to match.",
        records_evaluated=len(usable),
        exceptions=exceptions,
        amount_affected=exposure,
        metrics={"transactions_tested": str(len(usable)), "value_in_question": str(exposure)},
        unit="group",
    )


# ------------------------------------------------------------------- reversals
def _reversals(ctx: RuleContext) -> RuleOutcome:
    """Equal and opposite movements close enough together to be one undone.

    Measured, not judged. A reversal pair is money that arrived and went back,
    so counting it as a receipt overstates what the account actually took - and
    a reconciliation against declared sales that includes both sides is
    comparing a gross figure with a net one.
    """
    view, declined = _view(ctx)
    if declined is not None:
        return declined
    usable = [line for line in _dated(view.lines) if _movement(line) not in (None, ZERO)]
    if not usable:
        return not_run(
            "No transaction on this statement states both a date and a non-zero amount, so no pair "
            "of them can be matched."
        )

    matched = _pair_up(usable, window=_REVERSAL_WINDOW, same_counterparty=False)
    value = quantise(sum((abs(_movement(first)) for first, _ in matched), ZERO))
    metrics = {
        "transactions_tested": str(len(usable)),
        "pairs": str(len(matched)),
        "value_reversed": str(value),
        "window_days": str(_REVERSAL_WINDOW.days),
    }
    if not matched:
        return passed(
            f"No equal and opposite pair falls within {_REVERSAL_WINDOW.days} day(s) of its "
            f"counterpart, across {len(usable)} transaction(s).",
            evaluated=len(usable),
            **metrics,
        )
    return RuleOutcome(
        RuleStatus.WARNING,
        f"{len(matched)} pair(s) of transactions are equal and opposite within "
        f"{_REVERSAL_WINDOW.days} day(s), covering SAR {value:,}. Counted on one side only, the "
        "account's receipts are that much lower than its deposits suggest.",
        records_evaluated=len(usable),
        exceptions=[_pair_record(view, first, second, "Reversal") for first, second in matched],
        amount_affected=value,
        metrics=metrics,
        unit="pair",
    )


def _paired(ctx: RuleContext) -> RuleOutcome:
    """Money in and the same money out again, to or from the same name.

    The shape a settlement account takes, and the shape an account holding funds
    for somebody else takes. Neither is non-compliance and this says so: what it
    produces is the matched population and its value, so that a reconciliation
    treating every credit as a sale can be read against how much of the credit
    side went straight back out.
    """
    view, declined = _view(ctx)
    if declined is not None:
        return declined
    usable = [
        line
        for line in _dated(view.lines)
        if _movement(line) not in (None, ZERO) and (line.counterparty_ref or "").strip()
    ]
    if not usable:
        return not_run(
            "No transaction on this statement carries a date, an amount and a counterparty "
            "reference, so no flow can be followed from one to another."
        )

    matched = _pair_up(usable, window=_PAIR_WINDOW, same_counterparty=True)
    value = quantise(sum((abs(_movement(first)) for first, _ in matched), ZERO))
    deposits = quantise(sum((abs(m) for line in usable if (m := _movement(line)) and m > ZERO), ZERO))
    metrics = {
        "transactions_tested": str(len(usable)),
        "pairs": str(len(matched)),
        "value_paired": str(value),
        "deposits_tested": str(deposits),
        "window_days": str(_PAIR_WINDOW.days),
    }
    if not matched:
        return passed(
            f"No amount arrives and leaves again to the same counterparty within "
            f"{_PAIR_WINDOW.days} day(s), across {len(usable)} transaction(s).",
            evaluated=len(usable),
            **metrics,
        )
    return RuleOutcome(
        RuleStatus.WARNING,
        f"{len(matched)} amount(s) totalling SAR {value:,} arrive and leave again to the same "
        f"counterparty within {_PAIR_WINDOW.days} day(s). Whether that is settlement, funds held "
        "for somebody else or ordinary trading is not decided here.",
        records_evaluated=len(usable),
        exceptions=[_pair_record(view, first, second, "Paired movement") for first, second in matched],
        amount_affected=value,
        metrics=metrics,
        unit="pair",
    )


def _pair_up(
    lines: list[BankLineView], *, window: timedelta, same_counterparty: bool
) -> list[tuple[BankLineView, BankLineView]]:
    """Each inbound movement matched to at most one outbound of the same size.

    One-to-one on purpose: without it a single SAR 10,000 withdrawal would pair
    with every SAR 10,000 deposit in the window and the count would say more
    about how round the figures are than about the account.
    """
    incoming = [line for line in lines if (_movement(line) or ZERO) > ZERO]
    outgoing = [line for line in lines if (_movement(line) or ZERO) < ZERO]
    spent: set[int] = set()
    pairs = []
    for first in sorted(incoming, key=lambda line: (line.transaction_date, line.row_number)):
        amount = abs(_movement(first) or ZERO)
        for index, second in enumerate(outgoing):
            if index in spent:
                continue
            if abs(_movement(second) or ZERO) != amount:
                continue
            if abs(second.transaction_date - first.transaction_date) > window:
                continue
            if same_counterparty and not _same_name(first, second):
                continue
            spent.add(index)
            pairs.append((first, second))
            break
    return pairs


def _same_name(first: BankLineView, second: BankLineView) -> bool:
    left = (first.counterparty_ref or "").strip().upper()
    right = (second.counterparty_ref or "").strip().upper()
    return bool(left) and left == right


def _pair_record(view: BankView, first: BankLineView, second: BankLineView, label: str) -> ExceptionRecord:
    amount = quantise(abs(_movement(first) or ZERO))
    return ExceptionRecord(
        reference=f"{label}: {first.reference}",
        computed={
            "amount": str(amount),
            "in_on": first.transaction_date.isoformat() if first.transaction_date else "",
            "out_on": second.transaction_date.isoformat() if second.transaction_date else "",
            "rows": f"{first.row_number}, {second.row_number}",
            "counterparty": (first.counterparty_ref or second.counterparty_ref or "").strip(),
        },
        amount=amount,
        row_id=first.row_id,
        dataset_id=view.dataset_id,
        with_rows=(second.row_id,),
    )


# ------------------------------------------------------------------- the gaps
def _gaps(ctx: RuleContext) -> RuleOutcome:
    """Stretches with no transaction, measured against the account's own rhythm.

    Relative rather than absolute, because a fortnight of silence means one
    thing on an account posting daily and nothing at all on one posting monthly.
    What it may indicate is a statement supplied a page short - which is a fact
    about the file, not about the taxpayer, and is why it is a measurement.
    """
    view, declined = _view(ctx)
    if declined is not None:
        return declined
    dated = sorted(_dated(view.lines), key=lambda line: line.transaction_date)
    if len(dated) < _ENOUGH_FOR_A_SHAPE:
        return not_run(
            f"This statement carries {len(dated)} dated transaction(s), too few to say what a "
            "normal gap on this account looks like."
        )

    days = sorted({line.transaction_date for line in dated})
    intervals = [(later - earlier).days for earlier, later in zip(days, days[1:], strict=False)]
    if not intervals:
        return not_run("Every transaction on this statement falls on the same day.")

    typical = sorted(intervals)[len(intervals) // 2] or 1
    threshold = typical * _GAP_MULTIPLE
    found = [
        (earlier, later)
        for earlier, later in zip(days, days[1:], strict=False)
        if (later - earlier).days > threshold
    ]
    metrics = {
        "dated_transactions": str(len(dated)),
        "typical_gap_days": str(typical),
        "reported_above_days": str(threshold),
        "gaps": str(len(found)),
    }
    if not found:
        return passed(
            f"No stretch of this statement is quiet for more than {threshold} day(s), against a "
            f"typical gap of {typical}.",
            evaluated=len(dated),
            **metrics,
        )
    return RuleOutcome(
        RuleStatus.WARNING,
        f"{len(found)} stretch(es) of this statement carry no transaction for more than "
        f"{threshold} day(s), against a typical gap of {typical}. An account can be quiet; a "
        "statement can also be supplied a page short.",
        records_evaluated=len(dated),
        exceptions=[
            ExceptionRecord(
                reference=f"{earlier.isoformat()} to {later.isoformat()}",
                computed={
                    "quiet_days": str((later - earlier).days),
                    "typical_gap_days": str(typical),
                    "last_transaction": earlier.isoformat(),
                    "next_transaction": later.isoformat(),
                },
                dataset_id=view.dataset_id,
            )
            for earlier, later in found
        ],
        metrics=metrics,
    )


# --------------------------------------------------------------- the extremes
def _extremes(ctx: RuleContext) -> RuleOutcome:
    """Movements large enough to decide a reconciliation on their own.

    Against the median of the account, not a fixed amount: what is enormous on
    one taxpayer's account is a Tuesday on another's, and an absolute threshold
    would say more about the size of the business than about the transaction.
    Never a finding - a large movement is a large movement, and what it was is
    the investigator's question.
    """
    view, declined = _view(ctx)
    if declined is not None:
        return declined
    amounts = [abs(m) for line in view.lines if (m := _movement(line)) not in (None, ZERO)]
    if len(amounts) < _ENOUGH_FOR_A_SHAPE:
        return not_run(
            f"This statement carries {len(amounts)} transaction(s) with an amount, too few for the "
            "distribution of the account to mean anything."
        )

    median = sorted(amounts)[len(amounts) // 2]
    if median <= ZERO:
        return not_run("More than half the transactions on this statement are for nothing at all.")
    threshold = quantise(median * _EXTREME_MULTIPLE)
    large = [line for line in view.lines if (m := _movement(line)) is not None and abs(m) >= threshold]
    value = quantise(sum((abs(_movement(line) or ZERO) for line in large), ZERO))
    total = quantise(sum(amounts, start=ZERO))
    metrics = {
        "transactions_tested": str(len(amounts)),
        "median_transaction": str(quantise(median)),
        "reported_at_or_above": str(threshold),
        "transactions_reported": str(len(large)),
        "value_reported": str(value),
        "value_moved": str(total),
    }
    if not large:
        return passed(
            f"No transaction reaches {_EXTREME_MULTIPLE} times the median of SAR "
            f"{quantise(median):,} on this account.",
            evaluated=len(amounts),
            **metrics,
        )
    share = quantise(value / total * 100) if total else ZERO
    return RuleOutcome(
        RuleStatus.WARNING,
        f"{len(large)} transaction(s) reach {_EXTREME_MULTIPLE} times the median of SAR "
        f"{quantise(median):,}, and together carry SAR {value:,} - {share}% of everything that "
        "moved. A reconciliation over this account is decided by these lines.",
        records_evaluated=len(amounts),
        exceptions=[
            ExceptionRecord(
                reference=line.reference,
                computed={
                    "amount": str(quantise(abs(_movement(line) or ZERO))),
                    "direction": "in" if (_movement(line) or ZERO) > ZERO else "out",
                    "median_transaction": str(quantise(median)),
                    "row": str(line.row_number),
                },
                amount=quantise(abs(_movement(line) or ZERO)),
                row_id=line.row_id,
                dataset_id=view.dataset_id,
            )
            for line in sorted(large, key=lambda line: -abs(_movement(line) or ZERO))
        ],
        amount_affected=value,
        metrics=metrics,
    )


# ---------------------------------------------------------- the counterparties
def _concentration(ctx: RuleContext) -> RuleOutcome:
    """How much of the money arrives from how few names.

    A measurement, and one that says as much about the file as the business:
    where the reference column is a bank's own posting code rather than a payer,
    the answer will be that everything is concentrated on nothing. So the share
    of transactions carrying no usable name is reported beside the figure, and
    an auditor reads one against the other.
    """
    view, declined = _view(ctx)
    if declined is not None:
        return declined
    deposits = [line for line in view.lines if (_movement(line) or ZERO) > ZERO]
    if not deposits:
        return not_run("Nothing on this statement is a receipt, so there is no payer to aggregate by.")

    named = [line for line in deposits if (line.counterparty_ref or "").strip()]
    if not named:
        return not_run(
            "No receipt on this statement carries a counterparty reference, so the money cannot be "
            "grouped by who sent it."
        )

    by_name: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for line in named:
        by_name[(line.counterparty_ref or "").strip()] += abs(_movement(line) or ZERO)
    ranking = concentrated(by_name)
    received = quantise(ranking.size)
    unnamed_value = quantise(
        sum((abs(_movement(line) or ZERO) for line in deposits if line not in named), ZERO)
    )
    top = ranking.ranked[:5]
    share = quantise(ranking.share(len(top)) * 100)

    return passed(
        f"{len(by_name)} counterparty name(s) account for SAR {received:,} of receipts; the "
        f"largest {len(top)} carry {share}% of it.",
        evaluated=len(named),
        receipts_tested=str(len(named)),
        receipts_without_a_name=str(len(deposits) - len(named)),
        value_without_a_name=str(unnamed_value),
        counterparties=str(len(by_name)),
        value_received=str(received),
        top_share_percent=str(share),
        largest=", ".join(f"{name} SAR {quantise(value):,}" for name, value in top),
    )


# ------------------------------------------------------------------ registration
def _spec(code: str, name: str, severity: Severity, what: str, **extra) -> RuleSpec:
    return RuleSpec(
        code,
        name,
        RuleCategory.BANK,
        _REQUIRES,
        severity,
        what,
        evidence_hints=(DocumentKind.BANK_STATEMENT,),
        **extra,
    )


rule(
    _spec(
        "BNK-STR-001",
        "The statement is the shape the engine reads",
        Severity.MEDIUM,
        "Every field the canonical schema declares for a bank statement against what the file "
        "bound, in both directions: fields the schema expected and no column supplied, and columns "
        "the file supplied that no field reads. Reported before any verdict, because a check can "
        "only speak for the columns it had.",
        about=Subject.FILE,
    )
)(_structure)

rule(
    _spec(
        "BNK-PER-001",
        "The statement covers the period under audit",
        Severity.HIGH,
        "The first and last transaction dates on the statement against the period the case is "
        "auditing, with the transactions carrying no readable date counted separately. A statement "
        "short at either end reconciles to a shortfall that reads exactly like undeclared revenue.",
        regulatory_tags=("records", "bank statement"),
    )
)(_period)

rule(
    _spec(
        "BNK-BAL-001",
        "The statement walks from its opening balance to its closing balance",
        Severity.CRITICAL,
        "The opening balance the file states, plus every movement on it, against the closing "
        "balance the file states. Declines where the file states neither, which is common and is a "
        "limitation of the export. Where it does state them and does not walk, lines are missing "
        "or something on the file is not a movement.",
        regulatory_tags=("records", "bank statement"),
    )
)(_walks)

rule(
    _spec(
        "BNK-SGN-001",
        "Money in and money out are in separate columns",
        Severity.HIGH,
        "Transactions carrying a figure in both the deposit and the withdrawal column, or a "
        "negative figure in either. Both shapes mean the columns do not hold one direction each, "
        "and a total summed over them adds receipts to payments.",
    )
)(_signs)

rule(
    _spec(
        "BNK-CMP-001",
        "Each transaction states when and how much",
        Severity.HIGH,
        "Transactions missing a date or an amount, reported as a count and as a share of the "
        "value that moved. Nothing below ages or matches an incomplete line, so this is the size "
        "of what every later bank check could not see. What a movement *was* is BNK-DSC-001, "
        "kept apart so a verdict names the field that is missing.",
    )
)(_complete)

rule(
    _spec(
        "BNK-DUP-001",
        "A transaction appears once",
        Severity.HIGH,
        "Transactions repeating another exactly - the same date, amount, reference and description. "
        "An account can take the same amount from the same payer twice in a day, so this is a "
        "question; it is also the shape a file exported twice takes, which doubles a population.",
        regulatory_tags=("bank statement", "records"),
    )
)(_duplicates)

rule(
    _spec(
        "BNK-DUP-002",
        "Near-duplicate transactions are reported, never collapsed",
        Severity.MEDIUM,
        "Transactions sharing a date, an amount and a reference while their descriptions differ. "
        "Two postings the bank wrote up differently are one transaction ingested twice; two "
        "separate payments of the same amount are two. Nothing here decides which, and netting "
        "them would destroy the evidence either way.",
    )
)(_near_duplicates)

rule(
    _spec(
        "BNK-REV-001",
        "Equal and opposite movements are identified",
        Severity.MEDIUM,
        "Pairs of transactions of the same amount in opposite directions within a few days of each "
        "other. Money that arrived and went back is not a receipt, and a comparison against "
        "declared sales that counts both sides is comparing a gross figure with a net one.",
    )
)(_reversals)

rule(
    _spec(
        "BNK-PAR-001",
        "Money that arrives and leaves again is measured",
        Severity.MEDIUM,
        "Amounts received from a counterparty and paid back out to the same one within a week. The "
        "shape a settlement account takes, and the shape an account holding funds for somebody "
        "else takes. Neither is non-compliance; the population and its value are produced so a "
        "reconciliation treating every credit as a sale can be read against it.",
    )
)(_paired)

rule(
    _spec(
        "BNK-GAP-001",
        "Quiet stretches are measured against the account's own rhythm",
        Severity.LOW,
        "Runs of days with no transaction, against the median gap on this account rather than a "
        "fixed number. An account can be quiet; a statement can also be supplied a page short, and "
        "the two are indistinguishable from the file alone.",
    )
)(_gaps)

rule(
    _spec(
        "BNK-EXT-001",
        "Movements large enough to decide a reconciliation are identified",
        Severity.LOW,
        "Transactions reaching a multiple of the median movement on this account, with their share "
        "of everything that moved. Measured against the account rather than a fixed amount, "
        "because an absolute threshold says more about the size of the business than about the "
        "transaction. Never a finding.",
    )
)(_extremes)

rule(
    _spec(
        "BNK-CON-001",
        "Receipts are aggregated by who sent them",
        Severity.LOW,
        "The value of receipts by counterparty reference, and the share carried by the largest few "
        "- reported beside how many receipts carry no usable name at all, because where the "
        "reference column holds the bank's own posting codes the concentration figure describes "
        "the file rather than the business.",
    )
)(_concentration)
