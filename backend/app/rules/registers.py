"""Sales and purchase register rules.

Both registers share a shape, so the checks are written once and registered for
each side with its own code and severities. Where the two genuinely differ they
diverge: a missing customer tax ID is ordinary on a retail sale but notable on a
purchase, and only purchases carry the non-deductible-input indicator.
"""

import re
from collections import Counter, defaultdict
from decimal import Decimal

from ..domain import article_50
from ..domain.documents import DocumentKind
from ..domain.money import ZERO, quantise
from ..domain.money import total as sum_money
from ..domain.vat_return import INPUT_VAT_BOXES, OUTPUT_VAT_BOXES
from ..investigation.enums import DatasetKind, RuleCategory, RuleStatus, Severity
from ..investigation.questions import DEDUCTIBILITY_QUESTION_KEY
from .cells import EMPTY, NOWHERE, Cells
from .period import left_out_by_the_return
from .populations import PURCHASE_POPULATIONS, PurchasePopulation, Treatment
from .registry import (
    ExceptionRecord,
    RegisterView,
    RuleContext,
    RuleOutcome,
    RuleSpec,
    Subject,
    concentrated,
    not_run,
    passed,
    repeated,
    rule,
)
from .suppliers import Standing, standing

#: The fast path for descriptions this check can recognise without a model.
#:
#: A hit is an indicator. A miss is silence - not a clean line - and that is the
#: whole of what went wrong here: run over a register written in Arabic this
#: matched nothing and the rule reported a pass over seventy-eight rows it had
#: not read, on a file where thirty-nine of them carried a quarter of the refund
#: claimed. What a list can contribute is a cheap yes; it has no no. So the rule
#: below counts what was actually classified and reports the rest, and the
#: judgement itself lives in ``app/investigation/deductibility.py``.
_BLOCKED_HINTS = re.compile(
    r"\b(entertain\w*|catering|restaurant|hospitality|staff\s+meal|club|leisure)\b", re.IGNORECASE
)

#: What put a line in front of the auditor, recorded on the finding. A verdict
#: against the criteria and a word that happened to appear are not the same
#: quality of evidence and should not read as though they were.
_BY_WORD = "matched this check's word list"


def _view(ctx: RuleContext, kind: DatasetKind) -> RegisterView:
    return ctx.register(kind)


def _and(verdict: str, limitation: str) -> str:
    return f"{verdict} {limitation}" if limitation else verdict


def sits_against(first, last, start, end) -> str:
    """How a register's own span sits against the period, in words.

    Three shapes and they are not interchangeable. A file entirely before or
    entirely after the period is a file for another quarter. A file whose span
    covers the period while no line falls inside it is something else - the
    register is not from elsewhere, it simply has a hole where the period is -
    and calling that "does not overlap the period at all" is false about the
    file, which is the mistake this exists to stop being made twice.
    """
    if last < start:
        return "and ends before the period begins"
    if first > end:
        return "and begins after the period ends"
    return "and spans the period without placing a single line inside it"


def _a_different_quarter(
    view: RegisterView, dated: list, ctx: RuleContext, side: str, document: str = "register"
) -> RuleOutcome:
    """Every dated line outside the period is one fact, not one finding per row.

    A register 133 of whose 133 lines fall outside is not a taxpayer who
    mis-allocated a hundred and thirty-three transactions. It is a file and a
    case that do not describe the same quarter - either the register attached is
    not the one for the period under audit, or the case states the wrong period -
    and there is exactly one question to ask about it.

    Reported per row it buried that question under a screen of rows and then
    priced it: SAR 96,201.15 of a school's own VAT, which is every riyal on both
    its registers, arrived on a screen headed "at stake". So this carries no
    amount and no VAT impact. Nothing here is tax at risk until somebody says
    which of the two things is wrong, and the figures are in the metrics where an
    auditor can read them without being told what they mean.
    """
    first = min(r.invoice_date for r in dated)
    last = max(r.invoice_date for r in dated)
    return RuleOutcome(
        RuleStatus.WARNING,
        f"Every one of the {len(dated)} dated line(s) on this {side} {document} falls outside "
        f"{ctx.period_from} to {ctx.period_to}. The {document} runs {first} to {last} "
        f"{sits_against(first, last, ctx.period_from, ctx.period_to)}, so what this says is which "
        "quarter the file covers rather than anything about a line in it: either this is not the "
        f"{document} for the period under audit, or the case states the wrong period.",
        records_evaluated=len(dated),
        exceptions=[
            ExceptionRecord(
                reference=f"{first} to {last}",
                computed={
                    "register_runs": f"{first} to {last}",
                    "period_under_audit": f"{ctx.period_from} to {ctx.period_to}",
                    "dated_lines": str(len(dated)),
                    "how_it_sits": sits_against(first, last, ctx.period_from, ctx.period_to),
                },
                dataset_id=view.dataset_id,
            )
        ],
        metrics={
            "register_runs": f"{first} to {last}",
            "period_under_audit": f"{ctx.period_from} to {ctx.period_to}",
            "value_on_this_register": str(sum_money(r.amount_excl_vat for r in dated)),
            "vat_on_this_register": str(sum_money(r.vat_charged for r in dated)),
        },
    )


def _unclassified(unread: int, described: int) -> str:
    """What the check could not read, said only where there is some.

    The sentence rule 2 is about. A verdict over part of a population and a
    verdict over all of it look identical on a screen, and only one of them
    means what an auditor takes it to mean.
    """
    if not unread:
        return ""
    return (
        f"{unread} of the {described} description(s) here could not be classified at all, so "
        "this is what was found among those that could rather than what is on the file."
    )


def _exception(
    row, computed: dict[str, str], view: RegisterView, *, amount=None, vat=None
) -> ExceptionRecord:
    return ExceptionRecord(
        reference=row.reference,
        computed=computed,
        amount=amount,
        vat_impact=vat,
        row_id=row.row_id,
        dataset_id=view.dataset_id,
    )


#: What one invoice has exactly one of. Rows sharing a reference and disagreeing
#: about any of it are two invoices wearing one number, on any register.
_SINGULAR = (("date", lambda row: row.invoice_date),)


def _stated_treatment(row) -> dict[str, str]:
    """The rate and treatment a line states, where it states them.

    Beside what the arithmetic implies, because the two together say which of
    the line's figures is wrong: a stated 15% with 5% of tax on the line is a
    wrong amount, a stated 5% is a wrong rate, and "exempt" is neither.
    """
    stated = {}
    if row.vat_rate is not None:
        stated["rate_stated"] = f"{row.vat_rate:.2%}"
    if row.supply_category:
        stated["treatment_stated"] = row.supply_category
    return stated


def _said(value) -> str:
    """A value a line states, or that it states none."""
    if value is None:
        return "not stated"
    return value.isoformat() if hasattr(value, "isoformat") else str(value)


def _identity(side: str):
    """What identifies an invoice on this side, as the spec engine reads it.

    The taxpayer issues its own sales numbers, so the number is the identity.
    Two suppliers legitimately use the same number, so a purchase invoice is
    identified by its supplier as well. What is *on* the invoice is part of
    neither: an invoice covering three items is one invoice.
    """
    if side == "sales":
        return lambda row: ((row.invoice_number or "").strip().upper(),)
    return lambda row: (
        (row.counterparty_tax_id or row.counterparty_name or "").strip().upper(),
        (row.invoice_number or "").strip().upper(),
    )


#: Which side of the period a line fell on. The audit schedule asks these as
#: two rules, not one, and gives them different reasons - so a finding that
#: reports "outside the period" and stops answers neither of them.
#:
#: An auditor asked to demonstrate the later-dated rule and an auditor asked to
#: demonstrate the earlier-dated one were being shown the same row with the same
#: explanation, and the only thing that distinguished them was a date the reader
#: had to compare against the period themselves.
_AFTER = "after the period under audit"
_BEFORE = "before the period under audit"

#: Why each side matters, per register. The two purchase reasons are the
#: schedule's own: a later invoice is input tax deducted before the tax point
#: arose, and an earlier one carries the risk that the same invoice was also
#: deducted in the period it belongs to.
#:
#: The sales reasons are stated as questions about which period should carry the
#: supply, because that is all the register supports. Inventing a consequence
#: for the sales side to match the purchase side would be inventing a rule the
#: schedule does not state.
#: The registers this file builds rules for, as ``_register_rules`` names them.
#: Declared so the reasons below can be checked against it rather than failing
#: on a case the first time somebody renames a side.
_SIDES: tuple[str, ...] = ("sales", "purchase")

_WHY_IT_MATTERS: dict[tuple[str, str], str] = {
    ("purchase", _AFTER): (
        "input tax deducted before the tax point arose; the invoice belongs to a later period"
    ),
    ("purchase", _BEFORE): (
        "the risk is a duplicate deduction - the same invoice may also have been deducted in "
        "the earlier period it is dated in"
    ),
    ("sales", _AFTER): "a supply the next period may be the one to declare",
    ("sales", _BEFORE): "a supply an earlier period may already have declared",
    # A listing carries no tax a supplier charged, so a date outside the period
    # is about which return reports the purchase rather than about a deduction.
    ("listing", _AFTER): "a purchase a later period's return may be the one to report",
    ("listing", _BEFORE): "a purchase an earlier period's return may already have reported",
}

#: What a listing is, by the treatment it asserts, for a sentence saying why a
#: check about tax a supplier charged has nothing to read on it.
_NONE_CHARGED: dict[Treatment, str] = {
    Treatment.EXEMPT: "the supplies on it are exempt",
    Treatment.REVERSE_CHARGE: "the buyer accounts for the tax on them",
}


def _which_side(when, ctx: RuleContext) -> str:
    return _AFTER if when > ctx.period_to else _BEFORE


def _outside_the_period(before: int, after: int, ctx: RuleContext) -> str:
    """Both counts, named, because a sentence carrying one hides the other.

    A register with two later invoices and one earlier one is two findings on
    the schedule and was one line on the screen. Naming the split in the
    summary is what lets the two be read apart before anybody opens a row.
    """
    counts = []
    if after:
        counts.append(f"{after} dated after {ctx.period_to}")
    if before:
        counts.append(f"{before} dated before {ctx.period_from}")
    return (
        f"{before + after} invoice(s) fall outside {ctx.period_from} to {ctx.period_to}: "
        + " and ".join(counts)
        + "."
    )


def _the_return_leaves_out(ctx: RuleContext, kind: DatasetKind, rows, outside) -> bool:
    """Whether the return's VAT is this register's, less the lines dated outside the period.

    The same test the reconciliation runs, on the same boxes the return's own
    roll-up checks read, so the period check cannot price tax a comparison on
    the next screen has shown the return never carried.
    """
    vat_return = ctx.vat_return()
    if vat_return is None:
        return False
    boxes = OUTPUT_VAT_BOXES if kind is DatasetKind.SALES_REGISTER else INPUT_VAT_BOXES
    stated = [figure for figure in (vat_return.vat(box) for box in boxes) if figure is not None]
    if not stated:
        return False
    return left_out_by_the_return(
        ctx,
        declared=sum(stated, ZERO),
        whole=sum((row.contributes(row.vat_charged) or ZERO for row in rows), ZERO),
        outside_the_period=sum((row.contributes(row.vat_charged) or ZERO for row in outside), ZERO),
    )


def _line_content(row) -> tuple:
    """What a row says beyond its invoice's identity - the line's own content."""
    return (
        (row.description or "").strip().casefold(),
        row.amount_excl_vat,
        row.vat_charged,
        row.total_incl_vat,
    )


def _treatment(row, ctx: RuleContext) -> tuple[str, str] | None:
    """How this line was taxed, and what settled it. None where nothing could.

    Two bases, and which one was used is reported rather than assumed. A
    register that states a treatment per line is answering the question
    directly; one that does not still confines each line to what its own
    arithmetic shows, which is weaker and far better than declining - a supply
    carrying no VAT and an identical supply carrying the standard rate are
    differently treated whether or not the file has a column saying so.
    """
    stated = (row.supply_category or "").strip()
    if stated:
        return stated.casefold(), "the treatment each line states"
    if row.vat_charged is None or row.amount_excl_vat in (None, 0):
        return None
    if row.vat_charged == 0:
        return "no VAT", "the VAT each line carries"
    implied = row.implied_vat_rate
    if implied is None:
        return None
    if ctx.tolerance.rate_matches(implied, ctx.standard_rate):
        return "the standard rate", "the VAT each line carries"
    return f"{implied:.2%}", "the VAT each line carries"


def _nothing_charged(kind: DatasetKind, population: PurchasePopulation, spec, invoice_evidence) -> None:
    """The one thing a listing of purchases nobody charged tax on asserts about every line.

    Not a check the registers have: on a register a line carrying tax is the
    ordinary case. On a listing of exempt purchases, or of purchases whose tax
    the buyer accounts for, a line stating tax a supplier charged is a purchase
    the listing cannot hold as it stands - the supplier charged tax and the
    purchase belongs with the ones whose tax is deducted, or the figure is
    wrong - and which of the two the arithmetic cannot say, so no tax is
    claimed for it.
    """

    @rule(
        spec(
            "NIL-001",
            f"No supplier charged tax on a line of {population.label}",
            Severity.HIGH,
            "Every line states no tax charged by the supplier, which is what the listing asserts "
            "about every purchase on it. A line stating some is reported with the tax it states.",
            evidence_hints=(invoice_evidence,),
        )
    )
    def nothing_charged(ctx: RuleContext) -> RuleOutcome:
        view = _view(ctx, kind)
        stated = [row for row in view.rows if row.vat_charged is not None]
        if not stated:
            return not_run(
                f"No line of {population.label} states a tax figure, so whether a supplier charged "
                "any cannot be read from it."
            )
        charged = [row for row in stated if not ctx.tolerance.within_line(row.vat_charged)]
        if not charged:
            return passed(
                f"None of {len(stated)} line(s) stating a tax figure states tax a supplier charged.",
                evaluated=len(stated),
            )
        tax = sum_money(row.vat_charged for row in charged)
        return RuleOutcome(
            RuleStatus.EXCEPTION,
            f"{len(charged)} of {len(stated)} line(s) state tax a supplier charged, SAR {tax:,} in "
            f"all, on {population.label}. Whether the supplier charged it and the purchase belongs "
            "elsewhere, or the figure is wrong, the line cannot say.",
            records_evaluated=len(stated),
            exceptions=[
                _exception(
                    row,
                    {
                        "amount_excl_vat": str(row.amount_excl_vat),
                        "tax_stated": str(row.vat_charged),
                        "supplier": row.counterparty_name or row.counterparty_tax_id or "",
                    },
                    view,
                    amount=row.amount_excl_vat,
                )
                for row in charged
            ],
            amount_affected=sum_money(row.amount_excl_vat for row in charged),
            metrics={"tax_stated": str(tax)},
        )


def _register_rules(
    kind: DatasetKind,
    prefix: str,
    side: str,
    tax_id_severity: Severity,
    *,
    category: RuleCategory | None = None,
    population: PurchasePopulation | None = None,
) -> None:
    """Registers the shared catalogue for one register, or for one listing.

    A listing the taxpayer files apart is a population of its own (see
    :mod:`app.rules.populations`), read by the same checks under its own prefix
    and category. What differs is asked of the population rather than of the
    file's name: a check about tax a supplier charged asks whether a supplier
    charged any, and on a listing where none did it declines and says so -
    reporting every line of an exempt listing as a zero-VAT purchase would be
    reporting the listing's definition as a finding about it.
    """
    requires = frozenset({kind})
    category = category or (RuleCategory.SALES if side == "sales" else RuleCategory.PURCHASE)
    document = "register" if population is None or population.asserted_treatment is None else "listing"
    timing = "listing" if document == "listing" else side

    def none_charged(so: str) -> str:
        """Why a check about tax a supplier charged has nothing to read here, or nothing."""
        if population is None or population.supplier_charges_tax:
            return ""
        what = _NONE_CHARGED.get(population.asserted_treatment, "no supplier charges tax on them")
        return f"No supplier charged tax on a line of {population.label} - {what}. {so}"

    counterparty = "customer" if side == "sales" else "supplier"
    invoice_evidence = DocumentKind.SALES_INVOICE if side == "sales" else DocumentKind.PURCHASE_INVOICE

    def spec(code: str, name: str, severity: Severity, checked: str, **kw) -> RuleSpec:
        return RuleSpec(f"{prefix}-{code}", name, category, requires, severity, checked, **kw)

    @rule(
        spec(
            "STR-001",
            f"{side.title()} {document} has the required columns",
            Severity.CRITICAL,
            "Every required field was mapped to a column in the uploaded workbook.",
            about=Subject.FILE,
        )
    )
    def structure(ctx: RuleContext) -> RuleOutcome:
        view = _view(ctx, kind)
        if not view.missing_fields:
            return passed("All required columns mapped.", evaluated=1)
        return RuleOutcome(
            RuleStatus.EXCEPTION,
            f"{len(view.missing_fields)} required column(s) could not be mapped: "
            f"{', '.join(view.missing_fields)}.",
            records_evaluated=1,
            exceptions=[
                ExceptionRecord(
                    "Column mapping", {"missing": ", ".join(view.missing_fields)}, dataset_id=view.dataset_id
                )
            ],
        )

    @rule(
        spec(
            "CMP-001",
            f"{side.title()} invoices have an invoice number",
            Severity.HIGH,
            "Every line carries an invoice reference.",
        )
    )
    def invoice_numbers(ctx: RuleContext) -> RuleOutcome:
        view = _view(ctx, kind)
        bad = [r for r in view.rows if not r.invoice_number]
        if not bad:
            return passed("All lines carry an invoice number.", evaluated=len(view.rows))
        cells = Cells(view.rows)
        return RuleOutcome(
            RuleStatus.EXCEPTION,
            f"{len(bad)} line(s) have no invoice number.",
            records_evaluated=len(view.rows),
            exceptions=[
                _exception(
                    r,
                    {"row": str(r.row_number), "invoice_number_cell": cells.of(r, "invoice_number")},
                    view,
                    amount=r.amount_excl_vat,
                )
                for r in bad
            ],
            amount_affected=sum_money(r.amount_excl_vat for r in bad),
        )

    @rule(
        spec(
            "CMP-002",
            f"{side.title()} invoices have a date",
            Severity.HIGH,
            "Every line carries a readable invoice date.",
        )
    )
    def invoice_dates(ctx: RuleContext) -> RuleOutcome:
        view = _view(ctx, kind)
        bad = [r for r in view.rows if r.invoice_date is None]
        if not bad:
            return passed("All lines carry an invoice date.", evaluated=len(view.rows))
        # Which of the three kinds of nothing each line is: an empty cell, a
        # cell holding something that is not a date, or a column no line
        # fills. One summary covering all three told the auditor none of them.
        cells = Cells(view.rows)
        written = [cells.of(r, "invoice_date") for r in bad]
        unreadable = sum(1 for cell in written if cell not in (EMPTY, NOWHERE))
        empty = len(bad) - unreadable
        if not unreadable:
            said = ""
        elif not empty:
            said = (
                " It holds something that does not read as a date."
                if unreadable == 1
                else " Each holds something that does not read as a date."
            )
        else:
            said = (
                f" {unreadable} of them {'holds' if unreadable == 1 else 'hold'} something that does not "
                f"read as a date; {'the other is' if empty == 1 else 'the rest are'} empty."
            )
        return RuleOutcome(
            RuleStatus.EXCEPTION,
            f"{len(bad)} line(s) have no readable invoice date.{said}",
            records_evaluated=len(view.rows),
            exceptions=[
                _exception(
                    r,
                    {"row": str(r.row_number), "invoice_date_cell": cell},
                    view,
                    amount=r.amount_excl_vat,
                )
                for r, cell in zip(bad, written, strict=True)
            ],
            amount_affected=sum_money(r.amount_excl_vat for r in bad),
        )

    @rule(
        spec(
            "CMP-003",
            f"{counterparty.title()} tax ID present",
            tax_id_severity,
            f"Lines carry a {counterparty} tax identifier."
            + (" Retail sales to unregistered customers legitimately have none." if side == "sales" else ""),
            evidence_hints=(invoice_evidence,),
        )
    )
    def tax_ids(ctx: RuleContext) -> RuleOutcome:
        if why := none_charged(
            "A supplier's tax number is what supports deducting the tax it charged, and none is "
            "deducted on this one."
        ):
            return not_run(why)
        view = _view(ctx, kind)
        bad = [r for r in view.rows if not r.counterparty_tax_id]
        if not bad:
            return passed(f"All lines carry a {counterparty} tax ID.", evaluated=len(view.rows))
        cells = Cells(view.rows)
        status = (
            RuleStatus.WARNING if tax_id_severity in (Severity.INFO, Severity.LOW) else RuleStatus.EXCEPTION
        )
        note = " Expected for sales to unregistered customers." if side == "sales" else ""
        return RuleOutcome(
            status,
            f"{len(bad)} line(s) have no {counterparty} tax ID.{note}",
            records_evaluated=len(view.rows),
            exceptions=[
                _exception(
                    r,
                    {
                        "name": r.counterparty_name or "",
                        "row": str(r.row_number),
                        "tax_id_cell": cells.of(r, "counterparty_tax_id"),
                        # The line it matters on is the one carrying tax: a
                        # deduction or a charge with no number behind it.
                        "vat_charged": "not stated" if r.vat_charged is None else str(r.vat_charged),
                    },
                    view,
                    amount=r.amount_excl_vat,
                )
                for r in bad
            ],
            amount_affected=sum_money(r.amount_excl_vat for r in bad),
        )

    @rule(
        spec(
            "ARI-001",
            f"{side.title()} invoice arithmetic",
            Severity.HIGH,
            "Amount excluding VAT plus VAT equals the stated total, within the line tolerance.",
            evidence_hints=(invoice_evidence,),
            regulatory_tags=("invoice", "tax invoice"),
        )
    )
    def arithmetic(ctx: RuleContext) -> RuleOutcome:
        view = _view(ctx, kind)
        exceptions, evaluated = [], 0
        for row in view.rows:
            if row.amount_excl_vat is None or row.vat_charged is None or row.total_incl_vat is None:
                continue
            evaluated += 1
            expected = quantise(row.amount_excl_vat + row.vat_charged)
            difference = quantise(row.total_incl_vat - expected)
            if ctx.tolerance.within_line(difference):
                continue
            exceptions.append(
                _exception(
                    row,
                    {
                        "amount_excl_vat": str(row.amount_excl_vat),
                        "vat_charged": str(row.vat_charged),
                        "expected_total": str(expected),
                        "stated_total": str(row.total_incl_vat),
                        "difference": str(difference),
                        "tolerance": str(ctx.tolerance.line),
                    },
                    view,
                    amount=difference,
                )
            )
        if not exceptions:
            return passed(
                "Invoice arithmetic agrees within tolerance.",
                evaluated=evaluated,
                tolerance=str(ctx.tolerance.line),
            )
        return RuleOutcome(
            RuleStatus.EXCEPTION,
            f"{len(exceptions)} invoice(s) where base plus VAT does not equal the stated total.",
            records_evaluated=evaluated,
            exceptions=exceptions,
            # Value of the transactions in question; the arithmetic difference
            # itself is far smaller and is carried in the metrics.
            amount_affected=sum_money(
                row.amount_excl_vat for row in view.rows if any(e.row_id == row.row_id for e in exceptions)
            ),
            metrics={
                "tolerance": str(ctx.tolerance.line),
                "total_difference": str(sum_money(e.amount for e in exceptions)),
            },
        )

    @rule(
        spec(
            "RAT-001",
            f"{side.title()} implied VAT rate is within an expected band",
            Severity.HIGH,
            "VAT divided by the base falls within the standard rate band. Zero-VAT lines are "
            f"assessed separately because the {document} carries no tax-treatment field.",
            evidence_hints=(invoice_evidence,),
            regulatory_tags=("tax rate", "standard rate"),
        )
    )
    def rate_band(ctx: RuleContext) -> RuleOutcome:
        if why := none_charged("There is no rate to read off a line."):
            return not_run(why)
        view = _view(ctx, kind)
        standard = ctx.standard_rate
        exceptions, evaluated = [], 0
        for row in view.rows:
            if row.amount_excl_vat in (None, 0) or row.vat_charged is None or row.vat_charged == 0:
                continue
            evaluated += 1
            implied = row.implied_vat_rate
            if implied is None or ctx.tolerance.rate_matches(implied, standard):
                continue
            expected = quantise(row.amount_excl_vat * standard)
            exceptions.append(
                _exception(
                    row,
                    {
                        "amount_excl_vat": str(row.amount_excl_vat),
                        "vat_charged": str(row.vat_charged),
                        "implied_rate": f"{implied:.4%}",
                        **_stated_treatment(row),
                        "expected_rate": f"{standard:.2%}",
                        "expected_vat": str(expected),
                        "band": str(ctx.tolerance.rate_band),
                    },
                    view,
                    amount=row.amount_excl_vat,
                    vat=quantise(expected - row.vat_charged),
                )
            )
        if not exceptions:
            return passed(
                "Implied VAT rates are within the expected band.",
                evaluated=evaluated,
                expected_rate=f"{standard:.2%}",
            )
        return RuleOutcome(
            RuleStatus.EXCEPTION,
            f"{len(exceptions)} invoice(s) carry a VAT rate outside the expected band.",
            records_evaluated=evaluated,
            exceptions=exceptions,
            amount_affected=sum_money(e.amount for e in exceptions),
            vat_impact=sum_money(e.vat_impact for e in exceptions),
            metrics={"expected_rate": f"{standard:.2%}", "band": str(ctx.tolerance.rate_band)},
        )

    @rule(
        spec(
            "ZRO-001",
            f"Zero-VAT {side} lines require tax-treatment validation",
            Severity.HIGH,
            "Lines carrying no VAT are counted and valued. They cannot be classified as zero-rated, "
            f"exempt, export or out of scope because the {document} has no tax-treatment field.",
            evidence_hints=(invoice_evidence, DocumentKind.EXPORT_DOCUMENTATION, DocumentKind.CONTRACT),
            regulatory_tags=("zero rated", "exempt", "export"),
        )
    )
    def zero_vat(ctx: RuleContext) -> RuleOutcome:
        if why := none_charged(
            "A line carrying no tax is what the listing is, not a treatment waiting to be validated."
        ):
            return not_run(why)
        view = _view(ctx, kind)
        zero = [
            r
            for r in view.rows
            if r.vat_charged is not None and r.vat_charged == 0 and r.amount_excl_vat not in (None, 0)
        ]
        if not zero:
            return passed("No zero-VAT lines.", evaluated=len(view.rows))
        value = sum_money(r.amount_excl_vat for r in zero)
        hypothetical = quantise(value * ctx.standard_rate)
        return RuleOutcome(
            RuleStatus.WARNING,
            f"{len(zero)} line(s) carry no VAT, totalling SAR {value:,}. Treatment requires validation.",
            records_evaluated=len(view.rows),
            exceptions=[
                _exception(
                    r,
                    {
                        "amount_excl_vat": str(r.amount_excl_vat),
                        "description": r.description or "",
                        **_stated_treatment(r),
                        "treatment": "REQUIRES VALIDATION",
                    },
                    view,
                    amount=r.amount_excl_vat,
                )
                for r in zero
            ],
            amount_affected=value,
            # Still not a VAT impact: it is only an impact if the treatment
            # turns out to be wrong, which evidence has not shown. Carried as a
            # conditional figure rather than left in a metric, because an issue
            # with no figure at all sorts below every issue that has one - so
            # the largest unanswered question on a case sat at the bottom of
            # its own severity band, under the words "not calculable", which
            # was not even true: it is calculable, it is just not owed.
            conditional_vat=hypothetical,
            metrics={
                "value_at_standard_rate_if_taxable": str(hypothetical),
                "treatment_status": "UNVALIDATED",
            },
        )

    @rule(
        spec(
            "TRT-001",
            f"Identical {side} descriptions carry one treatment",
            Severity.HIGH,
            "Lines describing the same thing are grouped by their description, and the VAT "
            f"treatment carried across each group is compared. Where the {document} states a "
            "treatment that is what is compared; where it does not, what each line's own VAT "
            "shows is.",
            evidence_hints=(invoice_evidence, DocumentKind.CONTRACT),
            regulatory_tags=("tax rate", "zero rated", "exempt", "standard rate"),
        )
    )
    def one_treatment_per_description(ctx: RuleContext) -> RuleOutcome:
        """The same work, taxed two ways, and nothing saying which is right.

        Every rate check in the engine tests a line against itself - does the
        VAT on it follow from the amount on it - so a register can tax the same
        description at the standard rate on one line and at nothing on another
        and pass all of them, because each line is internally consistent. What
        no check looked at was the two lines against each other.

        On the register that exposed this, three identical Arabic descriptions
        carried SAR 277,767.00 with no VAT and SAR 67,750.01 at the standard
        rate. Both halves passed every check that ran.

        It is deliberately not an error. The same words can cover a domestic
        supply and an export, a period either side of a change, a part-exempt
        activity - and the register does not say which. So this reports that
        the file treats one description two ways and does not explain it, names
        both sides with their values, and leaves the answer to the invoice.
        """
        from ..investigation.receipts import fingerprint

        if why := none_charged("Every line on it carries the one treatment the listing asserts."):
            return not_run(why)
        view = _view(ctx, kind)
        groups: dict[str, list] = defaultdict(list)
        for row in view.rows:
            if (row.description or "").strip():
                groups[fingerprint(row.description)].append(row)

        # A description appearing once says nothing about consistency, and a
        # group nothing could read the treatment of has not been compared.
        # Both are counted: a check that examined a third of a register and a
        # check that examined all of it read the same on a screen.
        compared, uncomparable, split = 0, 0, []
        for rows in groups.values():
            if len(rows) < 2:
                continue
            read = [(_treatment(row, ctx), row) for row in rows]
            if any(found is None for found, _ in read):
                uncomparable += len(rows)
                continue
            bases = {basis for (_, basis), _ in read}
            if len(bases) > 1:
                # Half the group states a treatment and half does not. Comparing
                # a stated answer with a derived one would report the file's own
                # incompleteness as a disagreement about tax.
                uncomparable += len(rows)
                continue
            compared += len(rows)
            by_treatment: dict[str, list] = defaultdict(list)
            for (token, _), row in read:
                by_treatment[token].append(row)
            if len(by_treatment) > 1:
                split.append((rows[0].description or "", bases.pop(), by_treatment))

        if not compared:
            return not_run(
                f"No description on this {side} {document} appears on more than one line that "
                "this check could read a treatment for, so no two lines could be compared. "
                f"{len(groups)} distinct description(s), {uncomparable} line(s) in groups "
                "whose treatment could not be read on one footing."
            )

        counted = f"compared over {compared} line(s)" + (
            f"; {uncomparable} more sit in groups that could not be read on one footing"
            if uncomparable
            else ""
        )
        if not split:
            return passed(
                f"Every description appearing more than once carries one treatment throughout - {counted}.",
                evaluated=compared,
                lines_compared=str(compared),
                lines_not_compared=str(uncomparable),
            )

        exceptions = []
        for description, basis, by_treatment in split:
            computed = {
                "description": description,
                "compared_on": basis,
                "treatments": str(len(by_treatment)),
            }
            for token, rows in sorted(by_treatment.items()):
                value = sum_money(r.amount_excl_vat for r in rows)
                computed[f"{token}: value"] = str(value)
                computed[f"{token}: lines"] = str(len(rows))
                computed[f"{token}: invoices"] = ", ".join(
                    sorted({r.invoice_number for r in rows if r.invoice_number})[:6]
                )
            exceptions.append(
                ExceptionRecord(
                    reference=description[:80] or "(no description)",
                    computed=computed,
                    amount=sum_money(r.amount_excl_vat for rows in by_treatment.values() for r in rows),
                    dataset_id=view.dataset_id,
                )
            )

        # What it would come to if the untaxed side of each group should have
        # been taxed like the rest of it. A metric and not a VAT impact: which
        # side is wrong is exactly what has not been established, and reporting
        # it as tax would decide that here rather than on the invoice.
        untaxed = sum_money(
            r.amount_excl_vat
            for _, _, by_treatment in split
            for token, rows in by_treatment.items()
            if token == "no VAT"
            for r in rows
        )
        return RuleOutcome(
            RuleStatus.WARNING,
            f"{len(split)} description(s) appear on lines taxed more than one way, and the "
            f"{document} does not say why - {counted}.",
            records_evaluated=compared,
            exceptions=exceptions,
            amount_affected=sum_money(e.amount for e in exceptions),
            conditional_vat=quantise(untaxed * ctx.standard_rate),
            metrics={
                "lines_compared": str(compared),
                "lines_not_compared": str(uncomparable),
                "untaxed_value_in_split_groups": str(untaxed),
                "value_at_standard_rate_if_taxable": str(quantise(untaxed * ctx.standard_rate)),
            },
        )

    @rule(
        spec(
            "DUP-001",
            f"An invoice on this {side} {document} appears once",
            Severity.HIGH,
            f"References appearing on more than one line are read against the grain the {document} "
            "turns out to have: rows disagreeing about something an invoice has one of are two "
            "invoices under one number, and rows agreeing about all of it are lines of one.",
            evidence_hints=(invoice_evidence,),
        )
    )
    def duplicates(ctx: RuleContext) -> RuleOutcome:
        """The same reading the spec engine's duplicate check uses.

        This one keyed on invoice number, counterparty and amount, with no
        notion of grain at all - so one invoice covering two pupils at the same
        fee was two claims, at High, with VAT attached. Its twin in the other
        registry was taught to read the grain off the file; this was not, and a
        guarantee held in one of two registries is not a guarantee. The reading
        now lives in one place and both ask it.

        The counterparty is deliberately no longer part of the sales key. On a
        register whose customer names were substituted per row - which is how
        an anonymised export arrives - it made every line of every invoice
        unique, so the check passed by accident rather than by looking.
        """
        view = _view(ctx, kind)
        found = repeated(view.rows, key=_identity(side), singular=_SINGULAR, content=_line_content)
        if not found.on_several_rows:
            return passed(
                f"No reference on this {side} {document} appears on more than one line.",
                evaluated=len(view.rows),
                references=str(found.references),
            )

        metrics = {
            "references": str(found.references),
            "references_on_several_rows": str(found.on_several_rows),
            "register_grain": found.grain,
        }
        exceptions = [
            ExceptionRecord(
                reference=rows[0].reference,
                computed={
                    "rows": ", ".join(str(r.row_number) for r in rows),
                    "disagree_about": ", ".join(disagrees),
                    # What each row says about it, which is the finding: that
                    # they disagree is a conclusion, and these are its grounds.
                    **{
                        f"{name}_on_each_row": "; ".join(
                            f"row {r.row_number}: {_said(stated(r))}" for r in rows
                        )
                        for name, stated in _SINGULAR
                        if name in disagrees
                    },
                    "net_on_each_row": "; ".join(
                        f"row {r.row_number}: {_said(r.amount_excl_vat)}" for r in rows
                    ),
                    "why_it_is_here": "two invoices under one number",
                },
                amount=sum_money(r.amount_excl_vat for r in rows[1:]),
                vat_impact=sum_money(r.vat_charged for r in rows[1:]),
                row_id=rows[0].row_id,
                dataset_id=view.dataset_id,
                # Every row carrying the reference, so the screen shows what
                # they disagree about rather than the first of them alone.
                with_rows=tuple(r.row_id for r in rows[1:]),
            )
            for rows, disagrees in found.conflicting
        ]
        if found.identical and not found.line_grained:
            exceptions.extend(
                ExceptionRecord(
                    reference=rows[0].reference,
                    computed={
                        "rows": ", ".join(str(r.row_number) for r in rows),
                        "occurrences": str(len(rows)),
                        "why_it_is_here": "identical in every field",
                    },
                    amount=sum_money(r.amount_excl_vat for r in rows[1:]),
                    vat_impact=sum_money(r.vat_charged for r in rows[1:]),
                    row_id=rows[0].row_id,
                    dataset_id=view.dataset_id,
                    with_rows=tuple(r.row_id for r in rows[1:]),
                )
                for rows in found.identical
            )
        elif found.identical:
            # On a line-grained file two identical items on one invoice look
            # exactly like one item entered twice, and the file cannot tell
            # them apart. Counted rather than claimed.
            metrics["identical_repeats_not_settled"] = str(len(found.identical))

        if not exceptions:
            return passed(
                f"{found.spread} reference(s) span several lines of one invoice, which is what a "
                f"line-level export looks like; none of them disagree about the invoice itself.",
                evaluated=len(view.rows),
                **metrics,
            )
        return RuleOutcome(
            RuleStatus.EXCEPTION,
            f"{len(exceptions)} reference(s) appear on rows that are not lines of one invoice. "
            "Each is listed with every row that carries it.",
            records_evaluated=len(view.rows),
            exceptions=exceptions,
            amount_affected=sum_money(e.amount for e in exceptions),
            vat_impact=sum_money(e.vat_impact for e in exceptions),
            metrics=metrics,
            unit="reference",
        )

    @rule(
        spec(
            "NEG-001",
            f"Negative {side} lines",
            Severity.MEDIUM,
            "Negative lines are identified. They are most likely credit notes, not errors - "
            f"the {document} has no document-type field to confirm it.",
            evidence_hints=(DocumentKind.CREDIT_NOTE,),
            regulatory_tags=("credit note", "adjustment"),
        )
    )
    def negatives(ctx: RuleContext) -> RuleOutcome:
        """Negative lines the register does not otherwise explain.

        A line that references the invoice it adjusts is a credit note and is
        already accounted for as one. What is left here is a negative nobody has
        explained, which is the case this rule was always about.
        """
        view = _view(ctx, kind)
        negative = [
            r
            for r in view.rows
            if r.amount_excl_vat is not None and r.amount_excl_vat < 0 and not r.is_credit_note
        ]
        if not negative:
            return passed("No unexplained negative lines.", evaluated=len(view.rows))
        return RuleOutcome(
            RuleStatus.WARNING,
            f"{len(negative)} negative line(s), most likely credit notes.",
            records_evaluated=len(view.rows),
            exceptions=[
                _exception(
                    r,
                    {
                        "amount_excl_vat": str(r.amount_excl_vat),
                        "vat_charged": str(r.vat_charged),
                        "description": r.description or "",
                        "likely_type": "credit note",
                    },
                    view,
                    amount=r.amount_excl_vat,
                    vat=r.vat_charged,
                )
                for r in negative
            ],
            amount_affected=sum_money(r.amount_excl_vat for r in negative),
        )

    @rule(
        spec(
            "NEG-002",
            f"A negative line is offset by a supply to the same {counterparty}",
            Severity.MEDIUM,
            f"Negative value on each {counterparty}, against the positive value billed to that "
            f"same {counterparty}. A credit note reduces a supply that was made, so the "
            f"{counterparty} it reduces should have been supplied more than it was credited. "
            f"Where they have not, the reduction points at a supply this {document} cannot show.",
            evidence_hints=(DocumentKind.CREDIT_NOTE, invoice_evidence),
            regulatory_tags=("credit note", "adjustment"),
        )
    )
    def offset_by_counterparty(ctx: RuleContext) -> RuleOutcome:
        (
            """Negative value per counterparty, against what that counterparty was billed.

        Compared as totals rather than note by note. Pairing each negative with
        a particular positive is a choice with several right answers and no way
        to tell them apart from the register, and picking one would present an
        arbitrary match as a fact. What is not arbitrary is whether the
        """
            + counterparty
            + """ was billed at least as much as they were credited: below
        that, some part of the reduction has no supply behind it here.

        Lines naming nobody are reported separately and never counted as
        unmatched. A register that does not carry the counterparty cannot
        answer this question, and saying it failed would be a finding about the
        file dressed as one about the taxpayer.
        """
        )
        view = _view(ctx, kind)
        negative = [r for r in view.rows if r.amount_excl_vat is not None and r.amount_excl_vat < 0]
        if not negative:
            return passed(f"No negative {side} lines to offset.", evaluated=len(view.rows))

        def who(row) -> str:
            return (row.counterparty_name or "").strip().upper()

        anonymous = [r for r in negative if not who(r)]
        named = [r for r in negative if who(r)]

        billed: dict[str, Decimal] = defaultdict(Decimal)
        credited: dict[str, Decimal] = defaultdict(Decimal)
        for row in view.rows:
            value = row.amount_excl_vat
            name = who(row)
            if value is None or not name:
                continue
            if value < 0:
                credited[name] += -value
            else:
                billed[name] += value

        short = sorted(
            (name for name, amount in credited.items() if amount > billed.get(name, Decimal("0"))),
        )
        metrics = {
            "negative_lines": str(len(negative)),
            "counterparties_credited": str(len(credited)),
            "counterparties_short": str(len(short)),
        }
        if anonymous:
            # A limitation of the file, stated beside the result rather than
            # folded into it.
            metrics["negative_lines_naming_nobody"] = str(len(anonymous))

        if not credited:
            # Every negative line names nobody, so the question cannot be put at
            # all. Reporting a pass would be a clean answer to a test that never
            # ran on a single line.
            return not_run(
                f"{len(anonymous)} negative line(s) name no {counterparty}, so none could be read "
                f"against what that {counterparty} was billed."
            )
        if not short:
            summary = (
                f"Every {counterparty} credited was billed at least as much, across "
                f"{len(credited)} {counterparty}(s)."
            )
            if anonymous:
                summary += (
                    f" A further {len(anonymous)} negative line(s) name no {counterparty} and "
                    "could not be tested."
                )
            return passed(summary, evaluated=len(named), **metrics)

        exceptions = []
        for name in short:
            uncovered = credited[name] - billed.get(name, Decimal("0"))
            rows = [r for r in named if who(r) == name]
            worst = min(rows, key=lambda r: r.amount_excl_vat)
            exceptions.append(
                _exception(
                    worst,
                    {
                        counterparty: rows[0].counterparty_name or "",
                        "credited": str(quantise(credited[name])),
                        "billed": str(quantise(billed.get(name, Decimal("0")))),
                        "not_offset": str(quantise(uncovered)),
                        "negative_lines": str(len(rows)),
                        "references": ", ".join(r.reference for r in rows[:10]),
                    },
                    view,
                    amount=-uncovered,
                    vat=sum_money(r.vat_charged for r in rows),
                )
            )
        summary = (
            f"{len(short)} {counterparty}(s) were credited more than they were billed. "
            f"The uncovered part reduces a supply this {document} does not contain."
        )
        if anonymous:
            summary += f" A further {len(anonymous)} negative line(s) name no {counterparty}."
        return RuleOutcome(
            RuleStatus.WARNING,
            summary,
            records_evaluated=len(named),
            exceptions=exceptions,
            amount_affected=sum_money(e.amount for e in exceptions),
            vat_impact=sum_money(e.vat_impact for e in exceptions),
            metrics=metrics,
        )

    @rule(
        spec(
            "CRN-001",
            f"{side.title()} credit notes adjust an invoice in the population",
            Severity.MEDIUM,
            "Each credit note names the invoice it adjusts, and that invoice is present in the "
            f"{document}. A note against a supply that is not here reduces something this period "
            "cannot show.",
            evidence_hints=(DocumentKind.CREDIT_NOTE,),
            regulatory_tags=("credit note", "adjustment"),
        )
    )
    def credit_notes(ctx: RuleContext) -> RuleOutcome:
        """A credit note only evidences a reduction if the supply it reduces is here.

        One pointing at an invoice the register does not contain may be adjusting
        a supply from an earlier period, or from no period at all. Either way the
        reduction it makes to this period's tax cannot be traced, and an
        untraceable reduction is exactly what an auditor is looking for.
        """
        view = _view(ctx, kind)
        notes = [r for r in view.rows if r.is_credit_note]
        if not notes:
            return passed(f"No credit notes are identified in this {document}.", evaluated=len(view.rows))

        present = {(r.invoice_number or "").strip().upper() for r in view.rows if r.invoice_number}
        orphans = [r for r in notes if (r.original_invoice_number or "").strip().upper() not in present]
        if not orphans:
            return passed(
                f"All {len(notes)} credit note(s) adjust an invoice in the {document}.",
                evaluated=len(notes),
            )
        return RuleOutcome(
            RuleStatus.WARNING,
            f"{len(orphans)} of {len(notes)} credit note(s) adjust an invoice that is not in the {document}.",
            records_evaluated=len(notes),
            exceptions=[
                _exception(
                    r,
                    {
                        "adjusts": r.original_invoice_number or "",
                        "amount_excl_vat": str(r.amount_excl_vat),
                        "vat_charged": str(r.vat_charged),
                        "reduces_the_period_by": str(r.contributes(r.vat_charged)),
                    },
                    view,
                    amount=r.amount_excl_vat,
                    vat=r.vat_charged,
                )
                for r in orphans
            ],
            amount_affected=sum_money(r.amount_excl_vat for r in orphans),
        )

    @rule(
        spec(
            "PER-001",
            f"{side.title()} invoices fall within the return period",
            Severity.MEDIUM,
            "Invoice dates lie inside the period under audit, and a line outside it is reported "
            "with the side it fell on: a later date and an earlier one are different questions "
            "with different answers, and the schedule asks them separately. Either may be a "
            "timing difference rather than an error - the tax point cannot be determined from "
            f"the {document}.",
            evidence_hints=(invoice_evidence, DocumentKind.CONTRACT),
            regulatory_tags=("tax point", "time of supply"),
        )
    )
    def period(ctx: RuleContext) -> RuleOutcome:
        view = _view(ctx, kind)
        if ctx.period_from is None or ctx.period_to is None:
            # The case's period, not the return's. Reading it off a document
            # that may be absent made every cut-off rule decline on a case with
            # no return uploaded.
            return not_run(
                "This case states no audit period, so no invoice can be placed inside or outside one."
            )
        dated = [r for r in view.rows if r.invoice_date]
        if not dated:
            return not_run(
                f"No line on this {side} {document} of {len(view.rows)} carries an invoice date, so "
                "none of them can be placed against the period."
            )
        outside = [r for r in dated if not (ctx.period_from <= r.invoice_date <= ctx.period_to)]
        if not outside:
            return passed(
                "All invoice dates fall within the period.",
                evaluated=len(dated),
                period=f"{ctx.period_from} to {ctx.period_to}",
            )
        if len(outside) == len(dated) > 1:
            # One line outside the period is a line outside the period. It
            # cannot say which quarter a file covers: a listing of a single
            # reverse-charged service dated the month before, declared in this
            # period's box, is this period's listing with a timing question on
            # its one line.
            return _a_different_quarter(view, dated, ctx, side, document)
        # Two populations, not one. The consolidation layer groups by the shape
        # of a finding's own sentence, so wording the two sides differently is
        # what makes them arrive as the two causes the schedule asks about -
        # rather than as one cause whose rows happen to carry different dates.
        after = sum(1 for r in outside if r.invoice_date > ctx.period_to)
        summary = _outside_the_period(len(outside) - after, after, ctx)
        # On a listing no line states the tax that moves with its date - none
        # is charged, or the buyer accounts for it off the line - so a nil
        # here would be a figure read from an empty pocket.
        moved = sum_money(r.vat_charged for r in outside) if document == "register" else None
        if moved is not None and _the_return_leaves_out(ctx, kind, view.rows, outside):
            # Still the issue - which period these lines belong to is this
            # check's question and nobody has answered it. What is answered is
            # that the return under audit does not carry them, so the tax on
            # them is not this period's: the register's whole surplus over the
            # return is these lines, to the tolerance. Priced anyway, it was
            # the one figure on a case reported three ways and counted into
            # the VAT under review as though the return had claimed it.
            moved = None
            summary += (
                f" The return's {'output' if kind is DatasetKind.SALES_REGISTER else 'input'} VAT "
                "agrees with the register's lines inside the period, so this return does not carry "
                "these and no tax on them moves in this period."
            )
        return RuleOutcome(
            RuleStatus.WARNING,
            summary,
            records_evaluated=len(dated),
            exceptions=[
                _exception(
                    r,
                    {
                        "falls": _which_side(r.invoice_date, ctx),
                        "invoice_date": str(r.invoice_date),
                        "period_from": str(ctx.period_from),
                        "period_to": str(ctx.period_to),
                        "amount_excl_vat": str(r.amount_excl_vat),
                        "note": _WHY_IT_MATTERS[(timing, _which_side(r.invoice_date, ctx))],
                    },
                    view,
                    amount=r.amount_excl_vat,
                    vat=r.vat_charged,
                )
                for r in outside
            ],
            amount_affected=sum_money(r.amount_excl_vat for r in outside),
            vat_impact=moved,
        )

    if population is not None and not population.supplier_charges_tax:
        _nothing_charged(kind, population, spec, invoice_evidence)

    if document == "listing":
        # Concentration says something about where a register's trade goes. A
        # listing is a part of the trade filtered by treatment, and on a dozen
        # lines every supplier is a large share of it.
        return

    @rule(
        spec(
            "CON-001",
            f"{counterparty.title()} concentration",
            Severity.INFO,
            f"Share of value attributable to the largest {counterparty}.",
        )
    )
    def concentration(ctx: RuleContext) -> RuleOutcome:
        view = _view(ctx, kind)
        if not view.rows:
            return passed("No rows to analyse.", evaluated=0)
        totals = Counter()
        for row in view.rows:
            if row.amount_excl_vat:
                totals[row.counterparty_name or "Unidentified"] += row.amount_excl_vat
        if not totals:
            return passed("No values to analyse.", evaluated=len(view.rows))
        ranking = concentrated(totals)
        if not ranking.size:
            return passed(
                f"Every {counterparty} on this register nets to nothing, so there is no largest one to name.",
                evaluated=len(view.rows),
                counterparties=str(len(ranking.ranked)),
            )
        name, value = ranking.ranked[0]
        share = ranking.share()
        return passed(
            " ".join(
                said
                for said in (
                    f"Largest {counterparty} is {share:.1%} of value.",
                    ranking.says(counterparty),
                )
                if said
            ),
            evaluated=len(view.rows),
            largest=name,
            largest_value=str(quantise(value)),
            share=f"{share:.2%}",
            share_of=str(quantise(ranking.size)),
            counterparties=str(len(ranking.ranked)),
        )


_register_rules(DatasetKind.SALES_REGISTER, "SR", "sales", Severity.INFO)
_register_rules(DatasetKind.PURCHASE_REGISTER, "PR", "purchase", Severity.MEDIUM)

#: The listings a taxpayer files apart, and the identity their checks carry.
#: Not EX- and RC-: those letters already open codes that mean exports and the
#: reverse-charge comparisons, and a code is read before its name is.
LISTING_CHECKS: dict[DatasetKind, tuple[str, str, RuleCategory]] = {
    DatasetKind.EXEMPT_PURCHASES: ("EPL", "exempt purchase", RuleCategory.EXEMPT_PURCHASES),
    DatasetKind.REVERSE_CHARGE_PURCHASES: (
        "RCL",
        "reverse-charge purchase",
        RuleCategory.REVERSE_CHARGE_PURCHASES,
    ),
}

# Iterated off the populations rather than named twice more, so what each check
# asks of a listing is what the population declares about it. A filtered copy of
# a register is checked as that register, and has no entry.
for _population in PURCHASE_POPULATIONS:
    if _population.dataset in LISTING_CHECKS:
        _prefix, _side, _category = LISTING_CHECKS[_population.dataset]
        _register_rules(
            _population.dataset,
            _prefix,
            _side,
            Severity.MEDIUM,
            category=_category,
            population=_population,
        )


# ------------------------------------------------- purchase-specific indicators
@rule(
    RuleSpec(
        "PR-BLK-001",
        "Purchases whose description suggests the input VAT is blocked",
        RuleCategory.PURCHASE,
        frozenset({DatasetKind.PURCHASE_REGISTER}),
        Severity.MEDIUM,
        "Descriptions read for expenditure whose deductibility has to be established before the "
        "input tax on it is allowed. An indicator only: the register has no field confirming "
        "deductibility, so this cannot be a conclusion. Reports how much of the register nothing "
        "could classify, because a list of words that matches nothing has read nothing.",
        evidence_hints=(DocumentKind.PURCHASE_INVOICE, DocumentKind.CONTRACT),
        regulatory_tags=("input tax", "non-deductible", "blocked expenses"),
    )
)
def blocked_input_vat(ctx: RuleContext) -> RuleOutcome:
    view = ctx.register(DatasetKind.PURCHASE_REGISTER)
    described = [r for r in view.rows if (r.description or "").strip()]
    if not described:
        return not_run(
            f"No line on this purchase register of {len(view.rows)} carries a description, so "
            "there is nothing for this check to read."
        )

    # A reading first, the word list second, and neither counts a line it could
    # not speak to. An auditor's confirmed verdict beats a word that happened to
    # appear in the same line, which is why the reading is asked for first even
    # where the list would have matched.
    #
    # Each flagged line carries the limb of Article 50 it engaged, so the
    # exceptions group by the provision rather than arriving as one heap. A
    # line the word list caught carries the residual and never a limb: a word
    # that appeared in a description is not a regulatory classification, and
    # showing it as one would put a citation in a letter that nothing read.
    flagged: list[tuple[object, str, str]] = []
    classified = 0
    for row in described:
        read = ctx.reading(DEDUCTIBILITY_QUESTION_KEY, row.description)
        if read is not None and not getattr(read, "is_unclear", True):
            classified += 1
            if getattr(read, "engages", False):
                flagged.append(
                    (
                        row,
                        getattr(read, "reason", "") or "read against the criteria",
                        getattr(read, "engaged_limb", "") or article_50.UNPLACED,
                    )
                )
        elif _BLOCKED_HINTS.search(row.description or ""):
            classified += 1
            flagged.append((row, _BY_WORD, article_50.UNPLACED))
    unread = len(described) - classified
    metrics = {
        "descriptions": str(len(described)),
        "classified": str(classified),
        "not_classified": str(unread),
    }
    # How the flagged population divides across the article. Counted here
    # rather than left for a screen to derive, so the figure a rule reports and
    # the figure a group shows cannot disagree.
    for key in (*article_50.keys(), article_50.UNPLACED):
        found = sum(1 for _, _, limb in flagged if limb == key)
        if found:
            metrics[f"limb_{key.lower()}"] = str(found)

    if not classified:
        return not_run(
            f"Nothing could classify any of the {len(described)} description(s) on this "
            "register. The word list this check falls back on matched none of them, and a list "
            "of words that matches nothing has read nothing rather than found nothing - so this "
            "is what was not tested, not a register with no such expenditure in it."
        )

    if not flagged:
        return passed(
            _and(
                f"None of the {classified} description(s) that could be classified describes "
                "expenditure whose deductibility has to be established.",
                _unclassified(unread, len(described)),
            ),
            evaluated=classified,
            **metrics,
        )

    rows = [row for row, _, _ in flagged]
    return RuleOutcome(
        RuleStatus.WARNING,
        _and(
            f"{len(flagged)} purchase(s) describe expenditure whose deductibility has to be "
            "established before the input tax on it is allowed.",
            _unclassified(unread, len(described)),
        ),
        records_evaluated=classified,
        exceptions=[
            ExceptionRecord(
                r.reference,
                {
                    "description": r.description or "",
                    "amount_excl_vat": str(r.amount_excl_vat),
                    "vat_charged": str(r.vat_charged),
                    "why_it_is_here": basis,
                    # Which limb, and the citation that goes with it. Carried on
                    # the row so a letter quotes the provision the line actually
                    # engages rather than the article as a whole - and so the
                    # exception that would rescue it can be named, since each
                    # limb states a different one.
                    "article_50_limb": limb,
                    "article_50_limb_label": article_50.label_for(limb),
                    "article_50_exception": (found.exception if (found := article_50.limb(limb)) else ""),
                    "status": "Indicator only, not a conclusion",
                },
                amount=r.amount_excl_vat,
                vat_impact=r.vat_charged,
                row_id=r.row_id,
                dataset_id=view.dataset_id,
            )
            for r, basis, limb in flagged
        ],
        amount_affected=sum_money(r.amount_excl_vat for r in rows),
        vat_impact=sum_money(r.vat_charged for r in rows),
        metrics=metrics,
    )


@rule(
    RuleSpec(
        "PR-IMP-001",
        "Purchases carrying no VAT that may in fact be imports",
        RuleCategory.PURCHASE,
        frozenset({DatasetKind.PURCHASE_REGISTER}),
        Severity.INFO,
        "Purchase lines carrying no VAT. Imports and reverse-charge supplies legitimately carry "
        "none on the invoice, with the VAT accounted for on the return instead.",
        evidence_hints=(DocumentKind.CUSTOMS_IMPORT,),
        regulatory_tags=("import", "reverse charge"),
    )
)
def import_indicators(ctx: RuleContext) -> RuleOutcome:
    """Purchase lines charging no VAT, and which of them were bought from abroad.

    Which of them are imports is read supplier by supplier - where the supplier
    is, the currency, the VAT and what its lines describe, together - and
    agreed by the auditor; this counts what the readings say. It used to be a
    list of four English words over the description, which called a line an
    import on the word "shipment" and could not read an Arabic register at all.
    What nobody has agreed is counted as that, never as either answer.
    """
    view = ctx.register(DatasetKind.PURCHASE_REGISTER)
    zero = [r for r in view.rows if r.vat_charged is not None and r.vat_charged == 0 and r.amount_excl_vat]
    if not zero:
        return passed("No zero-VAT purchase lines.", evaluated=len(view.rows))
    placed = [(row, standing(ctx, row)) for row in zero]
    imported = sum(1 for _, stood in placed if stood is Standing.IMPORTED)
    at_home = sum(1 for _, stood in placed if stood is Standing.NOT_IMPORTED)
    unplaced = len(zero) - imported - at_home
    value = sum_money(r.amount_excl_vat for r in zero)
    said = [f"{len(zero)} purchase line(s) carry no VAT, totalling SAR {value:,}."]
    if imported:
        said.append(
            f"{imported} are bought from suppliers agreed to sell goods from abroad, which a customs "
            "declaration should stand behind."
        )
    if at_home:
        said.append(f"{at_home} are bought from suppliers agreed not to.")
    if unplaced:
        said.append(
            f"{unplaced} are bought from suppliers nobody has agreed either way, so whether they are "
            "imports is not established."
        )
    return RuleOutcome(
        RuleStatus.WARNING,
        " ".join(said),
        records_evaluated=len(view.rows),
        exceptions=[
            ExceptionRecord(
                r.reference,
                {
                    "amount_excl_vat": str(r.amount_excl_vat),
                    "description": r.description or "",
                    "supplier_reading": stood.value,
                },
                amount=r.amount_excl_vat,
                row_id=r.row_id,
                dataset_id=view.dataset_id,
            )
            for r, stood in placed
        ],
        amount_affected=value,
        metrics={
            "from_suppliers_abroad": str(imported),
            "from_suppliers_at_home": str(at_home),
            "supplier_not_agreed": str(unplaced),
        },
    )
