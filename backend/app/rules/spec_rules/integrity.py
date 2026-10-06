"""Sequence, duplicates, credit notes and cut-off - SEQ-*, DUP-*, CN-*, CUT-*.

These do not check whether a line is arithmetically right. They check whether
the population behaves the way a real set of invoices behaves: numbers running
unbroken, each one issued once, every credit note attached to something it
reduces, and every supply landing in the period it belongs to.

The failure they exist to catch is the one arithmetic cannot see. An invoice
that was never recorded is perfectly consistent with every other line in the
file; the only trace it leaves is a gap in the series.
"""

from __future__ import annotations

import re
from collections import defaultdict
from decimal import Decimal

from ...domain.money import quantise
from ...investigation.enums import DatasetKind
from ..engine import Failure, Outcome, failures, not_run, passed
from ..narrative import extract
from ..registry import RegisterView, RowView, RuleContext, repeated
from ..rulebook import SpecRule, implements
from ..series import numeric_stem, spans_a_sequence
from .support import described, money_or_zero

#: An invoice number as a series prefix and a running number. A register mixes
#: series - branches, document types, years - and comparing across them would
#: report a gap between every one.
_SERIES = re.compile(r"^(?P<prefix>.*?)(?P<number>\d+)\s*$")


@implements("SEQ-001", fault="Gap in the invoice sequence")
def seq_001(ctx: RuleContext, rule: SpecRule) -> Outcome:
    """Within each invoice series, the numbers run unbroken."""
    view = ctx.register(DatasetKind.SALES_REGISTER)
    if view is None:
        return not_run("No sales register has been attached.")

    # An invoice number belongs to a numbering, not to a file. Exports are
    # issued from the same sequence as domestic sales and kept in a schedule of
    # their own, so a gap in one is routinely an invoice sitting in the other.
    listed = ctx.register(DatasetKind.TAXPAYER_EXPORTS)

    found = []
    evaluated = 0
    unreadable = 0
    for prefix, numbers in _series(view, listed).items():
        ordered = sorted(numbers)
        if len(ordered) < 2:
            continue
        # References sharing a prefix are not necessarily one numbering. Where
        # they are spread far too widely to be a running sequence, every number
        # between them would be reported as an absent invoice - a statement
        # about how the references were grouped, dressed as a statement about
        # the taxpayer's record keeping.
        if not spans_a_sequence(ordered):
            unreadable += 1
            continue
        evaluated += len(ordered)
        for first, last in _gaps(ordered):
            missing = last - first + 1
            label = f"{prefix}{first}" if missing == 1 else f"{prefix}{first} to {prefix}{last}"
            found.append(
                Failure(
                    description=(
                        f"The '{prefix or 'unprefixed'}' invoice series skips {missing} "
                        f"number(s): {label}. Invoice numbers run without gaps, so each missing "
                        "number is an invoice that was either issued and left out of this "
                        "register, or cancelled - and a cancellation should have evidence "
                        "behind it."
                    ),
                    evidence_ref=label,
                    detail=described(
                        [("series", prefix or "unprefixed"), ("missing", missing), ("range", label)]
                    ),
                )
            )
    if evaluated == 0 and unreadable:
        return not_run(
            f"{unreadable} reference series carry numbers too far apart to be one running "
            "sequence; what they share is a prefix, not a numbering."
        )
    # Reported beside the result, never instead of it: a series this rule could
    # not read is a limit on what a clean answer covers, and one that is not
    # stated reads as a series with no gaps in it.
    extra = {"series_not_a_sequence": str(unreadable)} if unreadable else {}
    extra["populations_read"] = "sales register" + (" and export listing" if listed else "")

    # A gap is only absent if everywhere it could be has been looked at. A
    # return declaring exports with no listing to go with them leaves one of
    # the places these invoices live unopened, and a number missing from the
    # sales register may be sitting in it. The gaps are still reported - they
    # are real about the file read - and what they are not is established.
    if found and _exports_unaccounted(ctx, listed):
        return not_run(
            f"{len(found)} gap(s) were found in the numbering, and the return declares exports "
            "with no export schedule attached. Exports are issued from the same sequence and "
            "kept apart, so a number absent here may be on a schedule nobody has sent: the gaps "
            "cannot be called missing invoices until it arrives.",
            "taxpayer_exports",
        )
    return failures(found, evaluated, **extra)


def _exports_unaccounted(ctx: RuleContext, listed: RegisterView | None) -> bool:
    """Whether exports were declared and the schedule holding them is absent."""
    if listed is not None:
        return False
    declared = ctx.vat_return()
    return declared is not None and bool(declared.amount("exports"))


@implements("SEQ-002", fault="Invoice number reset or reused")
def seq_002(ctx: RuleContext, rule: SpecRule) -> Outcome:
    """No unexplained reset or reuse of a lower number later in the period.

    A series that returns to a number it has already passed is either a second
    series sharing a prefix or a document written after the fact.
    """
    view = ctx.register(DatasetKind.SALES_REGISTER)
    if view is None:
        return not_run("No sales register has been attached.")

    return _ordering_check(
        view,
        by=lambda item: (item[1].invoice_date, item[0]),
        inverted=lambda number, highest: number < highest,
        value=lambda item: item[0],
        subject="numbering",
        against="the order the invoices were dated",
        # Said as two facts the reader can check against the register in front
        # of them, rather than as "out of step, numbered near 4" - which names
        # no comparison the reader can make and no reason it matters.
        # The fault first, then the two facts behind it. The cause's headline
        # is this sentence's first clause, so a sentence opening with "is
        # numbered 6 and dated 2025-04-16" produces a headline stating two
        # facts and no fault.
        one=lambda row, number, neighbour: (
            f"Invoice {row.reference} carries a number that does not fit its date. It is "
            f"numbered {number} and dated {row.invoice_date.isoformat()}, while the invoices "
            f"issued around that date are numbered near {neighbour}. Numbers normally climb as "
            "the dates do; one that jumps or goes back usually means a second series sharing "
            "the same prefix, or an invoice written up after the event."
        ),
    )


@implements("SEQ-003", fault="Invoice numbers out of step with their dates")
def seq_003(ctx: RuleContext, rule: SpecRule) -> Outcome:
    """Invoice numbers run broadly in step with their dates.

    An inversion - a later number carrying an earlier date - is the signature of
    back-dating. Counted per series, because two branches numbering
    independently invert against each other constantly and mean nothing by it.
    """
    view = ctx.register(DatasetKind.SALES_REGISTER)
    if view is None:
        return not_run("No sales register has been attached.")

    return _ordering_check(
        view,
        by=lambda item: item[0],
        inverted=lambda date_, latest: date_ < latest,
        value=lambda item: item[1].invoice_date,
        subject="dating",
        against="the order the invoices were numbered",
        one=lambda row, date_, neighbour: (
            f"Invoice {row.reference} is dated earlier than its place in the numbering. It is "
            f"dated {date_.isoformat()}, while the invoices numbered either side of it are "
            f"dated around {neighbour.isoformat()}. A number issued later carrying an earlier "
            "date is what back-dating looks like in a register."
        ),
    )


@implements("DUP-001", fault="Duplicate invoice number")
def dup_001(ctx: RuleContext, rule: SpecRule) -> Outcome:
    """An invoice number appears once."""
    view = ctx.register(DatasetKind.SALES_REGISTER)
    if view is None:
        return not_run("No sales register has been attached.")
    return _duplicate_check(view, _sales_key, _SALES_SINGULAR, "sales invoice")


@implements("DUP-002", fault="Duplicate supplier invoice")
def dup_002(ctx: RuleContext, rule: SpecRule) -> Outcome:
    """A supplier invoice appears once.

    Keyed on the supplier, the number, the date and the gross amount together.
    Two suppliers legitimately use the same invoice number, and keying on the
    number alone would report every such pair as a duplicated claim.
    """
    view = ctx.register(DatasetKind.PURCHASE_REGISTER)
    if view is None:
        return not_run("No purchase register has been attached.")
    return _duplicate_check(view, _purchase_key, _PURCHASE_SINGULAR, "supplier invoice")


@implements("DUP-004", fault="Duplicate credit note")
def dup_004(ctx: RuleContext, rule: SpecRule) -> Outcome:
    """A credit note appears once.

    A note recorded twice reduces output VAT twice, which is the same money
    lost as a duplicated purchase claim and harder to see - the second copy
    reconciles against the original invoice exactly as the first one does.
    """
    view = ctx.register(DatasetKind.SALES_REGISTER)
    if view is None:
        return not_run("No sales register has been attached.")

    notes = [row for row in view.rows if row.is_credit_note]
    if not notes:
        return passed(0, credit_notes="none in the register")

    seen: dict[tuple, list[RowView]] = defaultdict(list)
    for row in notes:
        seen[(row.invoice_number, row.original_invoice_number)].append(row)

    found = [
        Failure(
            description=(
                f"Credit note {rows[0].reference}, issued against invoice "
                f"{rows[0].original_invoice_number}, is recorded {len(rows)} times in the "
                f"register. Only one of them is the credit note; the other "
                f"{len(rows) - 1} reduce the output VAT a second time for a supply that was only "
                "credited once."
            ),
            evidence_ref=rows[0].reference,
            amount_sar=money_or_zero(rows[0].vat_charged) * (len(rows) - 1),
            detail=described([("occurrences", len(rows)), ("against", rows[0].original_invoice_number)]),
            row_id=rows[0].row_id,
        )
        for rows in seen.values()
        if len(rows) > 1
    ]
    return failures(found, len(notes))


@implements("CUT-002", fault="Tax point is not the earliest trigger")
def cut_002(ctx: RuleContext, rule: SpecRule) -> Outcome:
    """The tax point is the earliest of the triggers, not the latest.

    A register carries the invoice date; payment and delivery dates live in
    systems this file does not include. What can be checked here is that the
    date used is not later than the period the file claims to cover - the shape
    a deferred tax point takes.
    """
    if ctx.period_to is None:
        return not_run(
            "The period under audit is not known from the attached documents, so a deferred "
            "tax point cannot be identified."
        )

    found = []
    evaluated = 0
    spanning = 0
    before = 0
    ahead = 0
    ahead_value = Decimal("0.00")
    from .support import registers

    for document, view in registers(ctx, rule):
        label = "sales" if document.value.startswith("SALES") else "purchase"
        for row in view.rows:
            if row.invoice_date is None:
                continue

            # Dated before the period begins, which this rule had no branch for.
            # It tested only `invoice_date > period_to`, so everything earlier
            # fell through to the narrative check and was described as being
            # "inside the period" - of a line that could be a year before it
            # started. On a case whose stated period did not match its register
            # that produced eighteen findings, each asserting something untrue
            # about the file, beside a reconciliation saying every line was
            # outside the period. Both could not be right.
            #
            # A line outside the period is a cut-off question and is reported as
            # one. It is not a deferred tax point, which is what this rule is
            # for, so it is set aside here - counted and named, never silently,
            # because a line nobody tested must not be counted as examined.
            if ctx.period_from is not None and row.invoice_date < ctx.period_from:
                before += 1
                continue

            evaluated += 1
            signals = extract(row.description)

            # A term the narrative states, invoiced once. The VAT was taken in
            # full for a service that spans periods, which is a timing question
            # rather than an error - counted and reported, not raised per row.
            if any((unit == "month" and amount > 3) or unit == "year" for amount, unit in signals.durations):
                spanning += 1

            if row.invoice_date > ctx.period_to:
                found.append(
                    Failure(
                        description=(
                            f"{label.capitalize()} line {row.reference} is dated "
                            f"{row.invoice_date.isoformat()}, which falls after this return "
                            f"period ends on {ctx.period_to.isoformat()}. It belongs in the next "
                            "period's return, so including it here moves tax into the wrong "
                            "period."
                        ),
                        evidence_ref=row.reference,
                        amount_sar=row.total_incl_vat,
                        detail=described([("date", row.invoice_date), ("period end", ctx.period_to)]),
                        row_id=row.row_id,
                        document=document.value,
                    )
                )
                continue

            # The date column says when the document was raised. The narrative
            # often says what it is *for*, and where those disagree the tax
            # point is the question - a bill dated in April for March is a
            # prior-period supply whatever its invoice date says.
            elsewhere = _named_elsewhere(signals, ctx)
            if elsewhere is None:
                continue
            outside, earlier = elsewhere

            # And the other direction is not the same question. A line invoiced
            # in June whose description names August is a supply that has not
            # happened yet, and the tax point this rule tests for is the
            # *earliest* trigger - which on that line is the invoice. So the
            # tax point is already right, and raising it under this rule
            # attached the wrong sentence and the wrong remediation to it:
            # "correct the tax point" told an auditor to change a date that was
            # not wrong. On the case that found this, two such lines carried
            # SAR 92,660.79 of a SAR 106,942.64 headline - 87% of the exposure
            # pointing the wrong way.
            #
            # Counted rather than dropped. An invoice ahead of its supply is
            # worth knowing about; it is a question about prepayments, and this
            # rule is not the one that asks it.
            if not earlier:
                ahead += 1
                ahead_value += row.total_incl_vat or Decimal("0.00")
                continue

            found.append(
                Failure(
                    description=(
                        f"{label.capitalize()} line {row.reference} is dated "
                        f"{row.invoice_date.isoformat()}, inside this return period, but its own "
                        f"description says the supply took place in {outside} - before the "
                        "period began. VAT is due in the period the supply happened, not the "
                        "period the paperwork was raised, so on the face of the description this "
                        "belongs in an earlier return."
                    ),
                    evidence_ref=row.reference,
                    amount_sar=row.total_incl_vat,
                    detail=described(
                        [
                            ("invoice date", row.invoice_date),
                            ("period named", outside),
                            ("description", row.description),
                        ]
                    ),
                    row_id=row.row_id,
                    document=document.value,
                )
            )

    # Everything was set aside, so this rule examined nothing. `failures` would
    # say NOT_RUN on its own - the engine's guarantee - but it would say it
    # without a cause, and a bare "did not run" beside a register full of lines
    # is the thing an auditor cannot act on. A declining rule names what stopped
    # it.
    if not evaluated and before:
        return not_run(
            f"Every one of the {before} dated line(s) falls before {ctx.period_from.isoformat()}, "
            "when the period begins. A deferred tax point is a line invoiced inside the period for "
            "a supply outside it, and there is no line inside the period here to ask that of. That "
            "the register is dated elsewhere is reported by the cut-off checks, once."
        )

    metrics = {}
    if before:
        metrics["dated_before_the_period"] = (
            f"{before} line(s) are dated before {ctx.period_from.isoformat()} and were not tested "
            "here. A line outside the period is a cut-off question, reported by the cut-off checks; "
            "a deferred tax point is a line inside it whose supply is not."
        )
    if ahead:
        metrics["named_after_the_period"] = (
            f"{ahead} line(s) invoiced inside the period name a period after it, carrying SAR "
            f"{quantise(ahead_value)}. An invoice raised ahead of its supply already uses the "
            "earliest trigger, which is what this rule tests for, so the tax point on those lines "
            "is not deferred. Whether a prepayment was accounted for correctly is a different "
            "question, and it is not this one."
        )
    if spanning:
        metrics["spanning_terms"] = (
            f"{spanning} line(s) state a term of more than three months, so their VAT was taken in "
            "full for a service spanning periods"
        )
    return failures(found, evaluated, **metrics)


def _named_elsewhere(signals, ctx) -> tuple[str, bool] | None:
    """A period the narrative names outside the one under audit, and which side.

    The side is the whole point. This used to answer "outside" and nothing
    more, so a June invoice naming August and an April invoice naming March
    came back identical - and they are opposite facts. Returns the period and
    whether it falls *before* the one under audit.

    Only where the narrative gives a year. "for March" without one is relative
    to a period the file does not state, and guessing which March is how a
    cut-off finding becomes wrong.
    """
    if ctx.period_from is None or ctx.period_to is None:
        return None
    starts = (ctx.period_from.year, ctx.period_from.month)
    ends = (ctx.period_to.year, ctx.period_to.month)
    for year, month in signals.months:
        if year is None:
            continue
        named = (year, month)
        if named < starts:
            return f"{year}-{month:02d}", True
        if named > ends:
            return f"{year}-{month:02d}", False
    return None


@implements("CUT-005", fault="Input VAT deducted with no valid tax invoice")
def cut_005(ctx: RuleContext, rule: SpecRule) -> Outcome:
    """Input VAT is deducted only on a valid tax invoice.

    Goods received and not yet invoiced are accrued in the ledger, and the VAT
    on them is not deductible until the invoice exists. The shape on a register
    is a purchase carrying input VAT with no invoice number against it.
    """
    view = ctx.register(DatasetKind.PURCHASE_REGISTER)
    if view is None:
        return not_run("No purchase register has been attached.")

    found = []
    evaluated = 0
    for row in view.rows:
        claimed = money_or_zero(row.vat_charged)
        if claimed == 0:
            continue
        evaluated += 1
        signals = extract(row.description)

        # The number column is not always the supplier's invoice number. Where a
        # register keys on its own vouchers, the supplier's reference is written
        # into the narrative - and a narrative that announces one and gives none
        # ("invoice #-") is the only place its absence is visible. Reading the
        # column alone passed every such line.
        if row.invoice_number and not signals.reference_announced_absent:
            continue

        if signals.reference_announced_absent:
            problem = (
                f"Purchase {row.reference} claims {claimed} of input VAT and its description names "
                "a supplier invoice without giving its number."
            )
        else:
            problem = (
                f"A purchase of {row.amount_excl_vat} claims {claimed} of input VAT with no "
                "supplier invoice number recorded against it."
            )
        found.append(
            Failure(
                description=problem,
                evidence_ref=row.reference,
                amount_sar=claimed,
                detail=described(
                    [
                        ("input vat", claimed),
                        ("supplier", row.counterparty_name),
                        ("net", row.amount_excl_vat),
                        ("description", row.description),
                    ]
                ),
                row_id=row.row_id,
            )
        )
    return failures(found, evaluated)


# --------------------------------------------------------------------- helpers
def _parse_reference(reference: str | None) -> tuple[str, int] | None:
    """A reference split into its series prefix and its number."""
    if not reference:
        return None
    match = _SERIES.match(str(reference).strip())
    if match is None:
        return None
    return match.group("prefix"), int(match.group("number"))


def _series(*views: RegisterView) -> dict[str, set[int]]:
    """The numbers present in each series, across every population given.

    More than one view because an invoice number belongs to a numbering, not to
    a file. A taxpayer issuing domestic sales and exports from one sequence
    keeps them in two schedules, and reading either alone reports every invoice
    in the other as absent. On the register this was written against the sales
    file skips 250300030 and the export listing holds it: a High finding put to
    a taxpayer who issued the invoice and filed it where it belonged.

    A series whose numbers do not run as one sequence is split again on the
    leading digits that name it, where they do. See :func:`numeric_stem`.
    """
    found: dict[str, set[int]] = defaultdict(set)
    for view in views:
        if view is None:
            continue
        for row in view.rows:
            parsed = _parse_reference(row.invoice_number)
            if parsed is not None:
                found[parsed[0]].add(parsed[1])

    split: dict[str, set[int]] = {}
    for prefix, numbers in found.items():
        stem = numeric_stem(numbers)
        if stem is None:
            split[prefix] = numbers
            continue
        for number in numbers:
            split.setdefault(f"{prefix}{str(number)[:stem]}", set()).add(number)
    return split


def _gaps(ordered: list[int]) -> list[tuple[int, int]]:
    """Runs of absent numbers between the ones present, as (first, last).

    The endpoints, never the numbers between them. Materialising the run costs
    memory in proportion to the size of the gap, and a gap is as large as the
    highest reference in the file: one register whose references were grouped
    into a single series spanning two hundred million took the engine past its
    twelve-gigabyte limit on a few hundred rows.
    """
    runs: list[tuple[int, int]] = []
    for previous, current in zip(ordered, ordered[1:], strict=False):
        if current - previous > 1:
            runs.append((previous + 1, current - 1))
    return runs


#: Above this share of a series running out of order, the register is not in
#: issue order at all. Reporting each row as a finding at that point would
#: accuse a whole file of back-dating when what it actually shows is a sort.
DISORDERED = 0.25
#: And not before this many, however high the share. One invoice out of two is
#: 50% and is still one invoice: a share only says something about a file once
#: there is enough of the file for it to say it about, and an auditor can work
#: through a list this long without it burying anything.
MANY = 20
#: How many offending invoices a population-level finding names.
EXAMPLES = 5


def _out_of_place(ordered: list, value, inverted) -> list[tuple]:
    """The fewest rows whose removal would leave the series running in step.

    A running maximum gets this badly wrong. One invoice numbered 0012 dated in
    January raises the maximum to 12, and then 0001 through 0011 - every one of
    them correctly placed - are each reported as being "below 12 already used".
    One back-dated document produces eleven findings and ten of them name an
    innocent invoice, which is exactly the kind of output that teaches an
    auditor to stop reading.

    So what is reported is the anomaly itself: everything outside the longest
    run that is already in order. Ties keep the earlier row, so a genuine
    duplicate number is reported once rather than twice.

    Each break is returned with the values it sits between, so the finding can
    say what it is out of step with rather than just that it is.
    """
    values = [value(item) for item in ordered]
    if len(values) < 2:
        return []

    # Longest non-decreasing subsequence, by index. tails[k] is the index of the
    # smallest possible tail of a run of length k+1.
    tails: list[int] = []
    previous: list[int | None] = [None] * len(values)
    for i, current in enumerate(values):
        low, high = 0, len(tails)
        while low < high:
            middle = (low + high) // 2
            # Strictly-after: a value equal to the tail extends the run.
            if inverted(current, values[tails[middle]]):
                high = middle
            else:
                low = middle + 1
        previous[i] = tails[low - 1] if low else None
        if low == len(tails):
            tails.append(i)
        else:
            tails[low] = i

    keep = set()
    cursor = tails[-1] if tails else None
    while cursor is not None:
        keep.add(cursor)
        cursor = previous[cursor]

    breaks = []
    for i, item in enumerate(ordered):
        if i in keep:
            continue
        before = next((values[j] for j in range(i - 1, -1, -1) if j in keep), None)
        after = next((values[j] for j in range(i + 1, len(values)) if j in keep), None)
        breaks.append((item[1], values[i], before if before is not None else after))
    return breaks


def _ordering_check(view: RegisterView, *, by, inverted, value, subject: str, against: str, one) -> Outcome:
    """Whether a series runs in step, reported at the scale the fault occurs at.

    A handful of out-of-order invoices in an otherwise clean series is a list of
    invoices to look at, and each gets its own exception. A series where a
    quarter or more of the numbers are out of order is not a set of individual
    faults - it is one fact about the file, and emitting eighteen hundred rows
    of it buries every other finding on the screen and tells the auditor
    nothing they can act on.

    So the same measurement produces two shapes of finding depending on what it
    finds, and the population-level one names examples rather than listing
    everything.
    """
    by_series: dict[str, list[tuple[int, RowView]]] = defaultdict(list)
    for row in view.rows:
        parsed = _parse_reference(row.invoice_number)
        if parsed is None or row.invoice_date is None:
            continue
        by_series[parsed[0]].append((parsed[1], row))

    if not by_series:
        return not_run(
            "No invoice number in the register parses as a series and a running number, so the "
            "sequence cannot be tested."
        )

    found: list[Failure] = []
    evaluated = 0
    for prefix, entries in by_series.items():
        ordered = sorted(entries, key=by)
        evaluated += len(ordered)
        breaks = _out_of_place(ordered, value, inverted)
        if not breaks:
            continue

        share = len(breaks) / len(ordered)
        if len(breaks) < MANY or share < DISORDERED:
            found.extend(
                Failure(
                    description=one(row, current, highest),
                    evidence_ref=row.reference,
                    amount_sar=row.total_incl_vat,
                    detail=described([("series", prefix or "unprefixed"), ("out of order against", against)]),
                    row_id=row.row_id,
                )
                for row, current, highest in breaks
            )
            continue

        examples = ", ".join(row.reference for row, _, _ in breaks[:EXAMPLES])
        found.append(
            Failure(
                description=(
                    f"In the '{prefix or 'unprefixed'}' series, {len(breaks):,} of "
                    f"{len(ordered):,} invoices ({share:.0%}) do not follow "
                    f"{against}. At that scale this is not a list of individual invoices to look "
                    f"at - the {subject} does not track the order of issue at all, which is a "
                    "fact about how this register was produced rather than about any one "
                    "invoice. The most likely explanation is that the export is simply sorted or "
                    f"numbered some other way. Examples: {examples}."
                ),
                evidence_ref=f"{prefix or 'unprefixed'} series",
                detail=described(
                    [
                        ("series", prefix or "unprefixed"),
                        ("out of order", len(breaks)),
                        ("in series", len(ordered)),
                        ("share", f"{share:.0%}"),
                    ]
                ),
            )
        )

    return failures(found, evaluated)


def _party(row: RowView) -> str:
    return (row.counterparty_tax_id or row.counterparty_name or "").strip().upper()


def _sales_key(row: RowView) -> tuple:
    """The taxpayer issues its own numbers, so the number identifies the invoice."""
    return ((row.invoice_number or "").strip().upper(),)


def _purchase_key(row: RowView) -> tuple:
    """Two suppliers legitimately use the same number, so the supplier is part of
    the identity. What is *on* the invoice is not: an invoice covering three
    items is one invoice, and keying on its amount made each item a separate one.
    """
    return (_party(row), (row.invoice_number or "").strip().upper())


#: What one invoice has exactly one of, and how a row states it. Rows sharing a
#: reference and disagreeing about any of these are two invoices wearing one
#: number, which is an error on a register of any shape.
#:
#: The counterparty is not on either list, and the reason is worth keeping. An
#: invoice does have exactly one customer, so it belongs here on the face of it -
#: but a register whose parties were substituted before it was sent states a
#: different one on every row, and there the test would read the substitution as
#: a conflict and report every multi-line invoice in the file. That is the
#: finding this whole check was rewritten to stop making. The date is what a
#: register states about an invoice that a substitution does not reach.
_SALES_SINGULAR = (("date", lambda row: row.invoice_date),)
_PURCHASE_SINGULAR = (("date", lambda row: row.invoice_date),)


def _line_content(row: RowView) -> tuple:
    """What a row says beyond its invoice's identity - the line's own content."""
    return (
        (row.description or "").strip().casefold(),
        row.amount_excl_vat,
        row.vat_charged,
        row.total_incl_vat,
    )


def _listed(names: list[str]) -> str:
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


def _duplicate_check(view: RegisterView, key, singular, label: str) -> Outcome:
    """A repeated reference, read against the grain the register turns out to have.

    Four Criticals on a school's sales register said INV/2025/04/0003 appeared
    three times. It is one invoice covering two pupils and a discount line, on a
    file exported at line level - where a number recurring is the shape of the
    export and not an error by anybody. Keying on the number alone cannot tell
    that from an invoice issued twice, and reported the ordinary case as the
    serious one, four times, at Critical.

    The grain is not assumed; it is read off the file. Rows sharing a reference
    and disagreeing about something an invoice has one of - its date, its
    customer - are two invoices wearing one number, and that is a failure on any
    register. Rows agreeing about all of it and differing in what a line may
    differ in are lines of one invoice. And rows identical in every field are a
    duplicate on an invoice-grained register and unsettleable on a line-grained
    one, because two identical items on one invoice look exactly like one item
    entered twice - so where the file has already shown itself to be
    line-grained, those are reported as what could not be settled rather than as
    a finding about the taxpayer.
    """
    # The grouping and the grain are shared with the other rule registry, which
    # asks the same question about the same files and had no idea what a
    # recurrence meant. One reading, so the two cannot answer differently.
    found_repeats = repeated(view.rows, key=key, singular=singular, content=_line_content)
    conflicting = found_repeats.conflicting
    identical = found_repeats.identical
    line_grained = found_repeats.line_grained
    metrics = {
        "references": str(found_repeats.references),
        "references_on_several_rows": str(found_repeats.on_several_rows),
        "register_grain": found_repeats.grain,
    }

    found = [
        Failure(
            description=(
                f"{label.capitalize()} {rows[0].reference} appears on {len(rows)} rows, and those "
                f"rows give different values for its {_listed(list(disagrees))}. One "
                f"{label} has one of each, so these are not several lines of the same "
                f"{label} - they are different {label}s carrying the same reference, which means "
                "the reference identifies nothing."
            ),
            evidence_ref=rows[0].reference,
            amount_sar=_beyond_the_first(rows),
            detail=described(
                [
                    ("rows", ", ".join(str(r.row_number) for r in rows)),
                    ("disagree about", _listed(list(disagrees))),
                    ("value beyond the first", _beyond_the_first(rows)),
                ]
            ),
            row_id=rows[0].row_id,
        )
        for rows, disagrees in conflicting
    ]

    if identical and not line_grained:
        found.extend(
            Failure(
                description=(
                    f"{label.capitalize()} {rows[0].reference} is recorded {len(rows)} times. "
                    "The copies are identical in every field - same date, same party, same "
                    f"amounts (rows {', '.join(str(r.row_number) for r in rows)}) - so only one "
                    f"of them can be a real {label}, and the rest count the same tax twice."
                ),
                evidence_ref=rows[0].reference,
                amount_sar=_beyond_the_first(rows),
                detail=described(
                    [
                        ("occurrences", len(rows)),
                        ("counterparty", rows[0].counterparty_name),
                        ("duplicated value", _beyond_the_first(rows)),
                    ]
                ),
                row_id=rows[0].row_id,
            )
            for rows in identical
        )
    elif identical:
        metrics["identical_repeats"] = str(len(identical))
        metrics["identical_repeats_not_settled"] = (
            "two identical items on one invoice and one item entered twice look the same on a "
            "register exported at line level, so these are reported and not concluded"
        )

    return failures(found, len(view.rows), **metrics)


def _beyond_the_first(rows: list[RowView]) -> Decimal | None:
    value = money_or_zero(rows[0].total_incl_vat) * (len(rows) - 1)
    return value if value else None
