"""What is still checked on the VAT return, and what no longer is.

The return is ZATCA's own record of what the taxpayer filed. It is the thing the
registers are measured *against*, not a document whose arithmetic is in doubt,
and six rules that re-derived its own boxes from each other have been removed:
box 6 against boxes 1 to 5, box 12 against 7 to 11, box 13 against the VAT in
those boxes, box 16 against 13, 14 and 15, and the two that recomputed standard
rated VAT from the amount at the standard rate.

Every one of them asked whether the authority's figure agreed with itself. When
it did, nine green ticks said nothing; when it did not, the finding was about
the spreadsheet somebody exported, not about the taxpayer - and it was raised
against the taxpayer all the same.

Two things did not go with them.

**Whether the upload could be read at all** is a fact about the file, and it now
reports as one. A box the mapper could not find, or one that came through
negative where a return has no negative, is a limitation of the workbook that
caveats the reconciliation reading it - see ``profile.vat_return_upload``. The
return is authoritative; the Excel file somebody exported from it is not the
return, and a missing box 6 silently attributed to the registers is exactly the
false pass the working rules exist to prevent.

**The correction limit** stayed, and is not a return check at all. Box 14
carrying more than the permitted correction asks whether the taxpayer should
have filed an amended return, which is a compliance question the return is the
evidence for rather than the subject of. It is categorised accordingly.

**The arithmetic came back, as a question about the copy.** A case holding only
the return ran nothing at all - every check here had gone, and the screen was a
column of "not run" over a document whose own figures could be read. So the
totals, the tax on each line at the rate it states, the lines that carry no tax
and the tax due are checked again, from the return alone. What has not come
back is the claim the old checks made: each of these is declared about the
file (:attr:`Subject.FILE`). A filed return is computed by the authority's own
system, so a copy that does not add up is a copy that is not the return as
filed, and the remedy is the filed return rather than a question to the
taxpayer. A copy that does add up is the evidence that the figures every other
check reads are the ones that were filed.
"""

from collections.abc import Sequence
from datetime import date
from decimal import Decimal

from ..domain.documents import DocumentKind
from ..domain.money import ZERO, quantise, standard_rate_on
from ..domain.vat_return import (
    BOXES_BY_KEY,
    CORRECTION_LIMIT,
    INPUT_VAT_BOXES,
    OUTPUT_VAT_BOXES,
    TOTAL_COMPONENTS,
    VAT_BOXES,
    BoxSection,
)
from ..investigation.enums import DatasetKind, RuleCategory, RuleStatus, Severity
from .registry import (
    ExceptionRecord,
    ReturnLineView,
    ReturnView,
    RuleContext,
    RuleOutcome,
    RuleSpec,
    Subject,
    not_run,
    passed,
    rule,
)

RETURN = frozenset({DatasetKind.VAT_RETURN})


def _spec(code: str, name: str, severity: Severity, checked: str, **kw) -> RuleSpec:
    """Compliance, not VAT_RETURN.

    The category is what the validation screen groups by, and "VAT return
    validation" is a heading that says the authority's own figures are being
    audited. What is left here reads the return to ask a question about the
    taxpayer's behaviour.
    """
    return RuleSpec(code, name, RuleCategory.COMPLIANCE, RETURN, severity, checked, **kw)


@rule(
    _spec(
        "VR-ADJ-001",
        "Previous-period correction within the permitted limit",
        Severity.HIGH,
        f"Box 14 does not exceed SAR {Decimal(CORRECTION_LIMIT):,}, above which an amended return is "
        "generally required.",
        evidence_hints=(DocumentKind.ADJUSTMENT_SCHEDULE, DocumentKind.PREVIOUS_VAT_RETURN),
        regulatory_tags=("correction", "amended return"),
    )
)
def correction_limit(ctx: RuleContext) -> RuleOutcome:
    vat_return = ctx.vat_return()
    correction = vat_return.vat("previous_period_corrections")
    if correction is None:
        return not_run("Previous-period corrections box is not present in the return.")
    limit = Decimal(CORRECTION_LIMIT)
    metrics = {"correction": str(correction), "limit": str(limit)}
    if abs(correction) <= limit:
        return passed("Correction is within the permitted limit.", evaluated=1, **metrics)
    return RuleOutcome(
        RuleStatus.EXCEPTION,
        f"Previous-period correction of SAR {abs(correction):,} exceeds the SAR {limit:,} limit.",
        records_evaluated=1,
        exceptions=[
            ExceptionRecord(
                "Corrections from previous period",
                metrics,
                amount=correction,
                vat_impact=correction,
                dataset_id=vat_return.dataset_id,
            )
        ],
        metrics=metrics,
    )


# --------------------------------------------------- the copy's own arithmetic
def _copy_spec(code: str, name: str, severity: Severity, checked: str) -> RuleSpec:
    """A check of the uploaded copy against itself - about the file, never the taxpayer."""
    return RuleSpec(
        code,
        name,
        RuleCategory.VAT_RETURN,
        RETURN,
        severity,
        checked,
        evidence_hints=(DocumentKind.VAT_RETURN,),
        about=Subject.FILE,
    )


#: What a copy that does not add up means, said once for every check below.
_NOT_AS_FILED = (
    "A filed return is computed by the authority's own system, so this is the copy that was "
    "uploaded rather than the return as filed. Read the figures against the return as filed "
    "before reading any comparison drawn from them."
)


def _sar(value: Decimal) -> str:
    return f"SAR {value:,.2f}"


def _box(key: str) -> str:
    box = BOXES_BY_KEY[key]
    return f"box {box.code} ({box.label.lower()})"


def _total(ctx: RuleContext, total: str) -> RuleOutcome:
    """A total box against the boxes it totals: the value, the adjustment and the tax."""
    vat_return = ctx.vat_return()
    parts = TOTAL_COMPONENTS[total]
    if vat_return.amount(total) is None and vat_return.vat(total) is None:
        return not_run(f"The return states no figure for {_box(total)}, so there is no total to check.")

    unstated = [BOXES_BY_KEY[key].code for key in parts if vat_return.amount(key) is None]
    if unstated:
        return not_run(
            f"Box {', '.join(unstated)} states no value, so whether {_box(total)} is the sum of "
            "its boxes cannot be checked: a box with no figure is read as not stated, never as nil."
        )

    compared: list[tuple[str, Decimal, Decimal]] = []
    stated = vat_return.amount(total)
    if stated is not None:
        compared.append(("value", stated, sum((vat_return.amount(key) for key in parts), ZERO)))
    taxed = [key for key in parts if BOXES_BY_KEY[key].has_vat]
    if vat_return.vat(total) is not None and all(vat_return.vat(key) is not None for key in taxed):
        compared.append(("VAT", vat_return.vat(total), sum((vat_return.vat(key) for key in taxed), ZERO)))
    adjustments = [vat_return.adjustment(key) for key in parts]
    if vat_return.adjustment(total) is not None and all(value is not None for value in adjustments):
        compared.append(("adjustment", vat_return.adjustment(total), sum(adjustments, ZERO)))

    wrong = [
        (what, declared, summed)
        for what, declared, summed in compared
        if not ctx.tolerance.within_aggregate(declared - summed)
    ]
    boxes = ", ".join(BOXES_BY_KEY[key].code for key in parts)
    if not wrong:
        return passed(
            f"{_box(total).capitalize()} is the sum of boxes {boxes}: "
            + ", ".join(f"{what} {_sar(declared)}" for what, declared, _ in compared)
            + ".",
            evaluated=len(compared),
            compared=", ".join(what for what, _, _ in compared),
        )
    return RuleOutcome(
        RuleStatus.EXCEPTION,
        f"{_box(total).capitalize()} is not the sum of boxes {boxes} in the uploaded copy. {_NOT_AS_FILED}",
        records_evaluated=len(compared),
        exceptions=[
            ExceptionRecord(
                f"Box {BOXES_BY_KEY[total].code} {what}",
                {
                    "stated": str(declared),
                    "sum of its boxes": str(summed),
                    "difference": str(quantise(declared - summed)),
                },
                amount=quantise(declared - summed),
                dataset_id=vat_return.dataset_id,
            )
            for what, declared, summed in wrong
        ],
        metrics={"compared": ", ".join(what for what, _, _ in compared)},
    )


rule(
    _copy_spec(
        "VR-TOT-001",
        "The uploaded return's sales boxes add up to its total sales",
        Severity.MEDIUM,
        "Box 6 against boxes 1 to 5: the value, the VAT on the boxes that carry it, and the "
        "adjustments where the form carries an adjustment column. The return alone is enough.",
    )
)(lambda ctx: _total(ctx, "total_sales"))

rule(
    _copy_spec(
        "VR-TOT-002",
        "The uploaded return's purchase boxes add up to its total purchases",
        Severity.MEDIUM,
        "Box 12 against boxes 7 to 11: the value, the VAT on the boxes that carry it, and the "
        "adjustments where the form carries an adjustment column. The return alone is enough.",
    )
)(lambda ctx: _total(ctx, "total_purchases"))


#: Boxes whose lines carry tax at a rate, and so whose tax follows from it.
_TAXED_BOXES: tuple[str, ...] = tuple(
    box.key
    for box in VAT_BOXES
    if box.has_vat and not box.is_total and box.section is not BoxSection.COMPUTATION
)


def _rate_date(ctx: RuleContext, vat_return: ReturnView) -> date | None:
    return vat_return.period_to or vat_return.period_from or ctx.period_to or ctx.period_from


def _expected(line: ReturnLineView, rate: Decimal) -> list[tuple[str, Decimal]]:
    """The tax the line's figures give at its rate, on each base the form could mean.

    The value and the adjustment together where the form carries an adjustment,
    and the value alone, because which of the two the tax column was computed
    on is the form's to say and a copy does not say it.
    """
    bases = []
    if line.adjustment is not None and line.adjustment != 0:
        bases.append(("value and adjustment", line.amount + line.adjustment))
    bases.append(("value", line.amount))
    return [(basis, quantise(base * rate)) for basis, base in bases]


@rule(
    _copy_spec(
        "VR-RAT-001",
        "Each line's VAT follows from the rate it is charged at",
        Severity.MEDIUM,
        "Every taxed line of the return - the standard and reduced rates, supplies to government "
        "bodies, imports and the reverse charge - at the rate the line states, in a rate column "
        "or in its own wording. A line stating no rate is checked against the standard rate in "
        "force for the period, and the check says so.",
    )
)
def line_rates(ctx: RuleContext) -> RuleOutcome:
    vat_return = ctx.vat_return()
    when = _rate_date(ctx, vat_return)
    checked: list[tuple[str, ReturnLineView, Decimal, str, list[tuple[str, Decimal]]]] = []
    unstated, assumed = 0, 0
    for key in _TAXED_BOXES:
        for line in vat_return.lines(key):
            if line.amount is None or line.vat is None:
                unstated += 1
                continue
            rate, basis = line.rate, f"the rate the line states in its {line.rate_source or 'wording'}"
            if rate is None:
                if when is None:
                    unstated += 1
                    continue
                rate, basis = standard_rate_on(when), "the standard rate in force, as the line states none"
                assumed += 1
            checked.append((key, line, rate, basis, _expected(line, rate)))

    if not checked:
        return not_run(
            "No taxed line of the return states both a value and its VAT, so no line's tax can be "
            "put against its rate."
        )

    wrong = [
        (key, line, rate, basis, expected)
        for key, line, rate, basis, expected in checked
        if not any(ctx.tolerance.within_aggregate(line.vat - figure) for _, figure in expected)
    ]
    notes = []
    if assumed:
        notes.append(
            f"{assumed} line(s) state no rate and were checked against the standard rate in force; "
            "a line combining rates would read the same way."
        )
    if unstated:
        notes.append(f"{unstated} line(s) state no value or no VAT and were not checked.")
    tail = (" " + " ".join(notes)) if notes else ""
    if not wrong:
        return passed(
            f"The VAT on each of {len(checked)} taxed line(s) follows from its rate.{tail}",
            evaluated=len(checked),
            assumed=str(assumed),
            unstated=str(unstated),
        )
    return RuleOutcome(
        RuleStatus.EXCEPTION,
        f"{len(wrong)} of {len(checked)} taxed line(s) state VAT that does not follow from their rate "
        f"in the uploaded copy. {_NOT_AS_FILED}{tail}",
        records_evaluated=len(checked),
        exceptions=[
            ExceptionRecord(
                _line_name(key, line),
                {
                    "value": str(line.amount),
                    "adjustment": "" if line.adjustment is None else str(line.adjustment),
                    "rate": f"{rate * 100:.2f}%",
                    "rate from": basis,
                    "VAT stated": str(line.vat),
                    "VAT at the rate": str(expected[0][1]),
                    "difference": str(quantise(line.vat - expected[0][1])),
                },
                amount=quantise(line.vat - expected[0][1]),
                dataset_id=vat_return.dataset_id,
            )
            for key, line, rate, basis, expected in wrong
        ],
        metrics={"assumed": str(assumed), "unstated": str(unstated)},
    )


def _line_name(key: str, line: ReturnLineView) -> str:
    """A line as the form names it: its number and its own words."""
    number = line.code or BOXES_BY_KEY[key].code
    words = line.label if not line.whole_box else BOXES_BY_KEY[key].label
    return f"Line {number} - {words}"


#: Boxes that carry no tax on the form: zero-rated, exempt and exported supplies.
_UNTAXED_BOXES: tuple[str, ...] = tuple(
    box.key for box in VAT_BOXES if not box.has_vat and box.section is not BoxSection.COMPUTATION
)


@rule(
    _copy_spec(
        "VR-NIL-001",
        "Lines that carry no VAT state none",
        Severity.MEDIUM,
        "Zero-rated, exported and exempt sales, and zero-rated and exempt purchases, carry no tax "
        "on the form. A copy stating tax against one of them has the tax in the wrong place.",
    )
)
def untaxed_lines(ctx: RuleContext) -> RuleOutcome:
    vat_return = ctx.vat_return()
    lines = [(key, line) for key in _UNTAXED_BOXES for line in vat_return.lines(key)]
    if not lines:
        return not_run("The return states none of the boxes that carry no tax.")
    wrong = [(key, line) for key, line in lines if line.vat not in (None, ZERO)]
    if not wrong:
        return passed(f"None of the {len(lines)} untaxed line(s) states any VAT.", evaluated=len(lines))
    return RuleOutcome(
        RuleStatus.EXCEPTION,
        f"{len(wrong)} line(s) that carry no tax on the form state VAT in the uploaded copy. {_NOT_AS_FILED}",
        records_evaluated=len(lines),
        exceptions=[
            ExceptionRecord(
                _line_name(key, line),
                {"value": "" if line.amount is None else str(line.amount), "VAT stated": str(line.vat)},
                amount=line.vat,
                dataset_id=vat_return.dataset_id,
            )
            for key, line in wrong
        ],
    )


def _stated_vat(vat_return: ReturnView, keys: Sequence[str]) -> Decimal | None:
    stated = [vat_return.vat(key) for key in keys]
    present = [value for value in stated if value is not None]
    return sum(present, ZERO) if present else None


def tax_due_readings(vat_return: ReturnView) -> list[tuple[str, Decimal]]:
    """The tax due the boxes give, on each reading of the reverse charge.

    The tax on imported services is self-accounted: due and recoverable at once.
    Whether the form adds it to the tax due as well as to the purchases' tax is
    the form's own arithmetic, and a copy does not say which it followed - so
    both are computed and the copy is held to whichever it matches. Where box 9
    states no tax the two readings are one.
    """
    output = _stated_vat(vat_return, OUTPUT_VAT_BOXES)
    inputs = _stated_vat(vat_return, INPUT_VAT_BOXES)
    if output is None and inputs is None:
        return []
    output, inputs = output or ZERO, inputs or ZERO
    readings = [("sales VAT less purchases VAT", quantise(output - inputs))]
    reverse = vat_return.vat("imports_reverse_charge")
    if reverse not in (None, ZERO):
        readings.append(
            (
                "sales VAT and the reverse-charge VAT, less purchases VAT",
                quantise(output + reverse - inputs),
            )
        )
    return readings


@rule(
    _copy_spec(
        "VR-DUE-001",
        "The tax due follows from the VAT on sales and on purchases",
        Severity.MEDIUM,
        "Box 13 against the VAT on the sales boxes less the VAT on the purchase boxes, with the "
        "reverse-charge VAT read either way the form may count it. The return alone is enough.",
    )
)
def tax_due(ctx: RuleContext) -> RuleOutcome:
    vat_return = ctx.vat_return()
    declared = vat_return.vat("total_vat_due")
    if declared is None:
        declared = vat_return.amount("total_vat_due")
    if declared is None:
        return not_run("The return states no total VAT due (box 13), so there is nothing to check.")
    readings = tax_due_readings(vat_return)
    if not readings:
        return not_run("The return states the VAT on none of its sales or purchase boxes.")
    matched = next(
        (said for said, figure in readings if ctx.tolerance.within_aggregate(declared - figure)), None
    )
    if matched is not None:
        return passed(
            f"Box 13 states {_sar(declared)}, which is the {matched}.", evaluated=1, reading=matched
        )
    said, figure = readings[0]
    return RuleOutcome(
        RuleStatus.EXCEPTION,
        f"Box 13 states {_sar(declared)} while the boxes give {_sar(figure)} ({said}) in the uploaded "
        f"copy. {_NOT_AS_FILED}",
        records_evaluated=1,
        exceptions=[
            ExceptionRecord(
                "Box 13 - total VAT due",
                {
                    "stated": str(declared),
                    **{reading: str(value) for reading, value in readings},
                    "difference": str(quantise(declared - figure)),
                },
                amount=quantise(declared - figure),
                dataset_id=vat_return.dataset_id,
            )
        ],
    )


def copy_inconsistencies(ctx: RuleContext) -> list[str]:
    """Each way the uploaded copy fails to agree with itself, in a sentence.

    The checks above, read once more for the profile: what the file is has to
    be settled before any rule reading its boxes speaks, and a copy that does
    not add up qualifies every comparison drawn from it.
    """
    if ctx.vat_return() is None:
        return []
    found: list[str] = []
    for check in (
        lambda: _total(ctx, "total_sales"),
        lambda: _total(ctx, "total_purchases"),
        lambda: line_rates(ctx),
        lambda: untaxed_lines(ctx),
        lambda: tax_due(ctx),
    ):
        outcome = check()
        if outcome.status is RuleStatus.EXCEPTION:
            found.append(outcome.summary.split(" in the uploaded copy")[0])
    return found
