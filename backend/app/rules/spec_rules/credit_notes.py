"""Credit notes and period boundaries - CN-*, CUT-001, CUT-004, DUP-003.

A credit note is the only document in a VAT system that reduces the tax due,
which makes it the natural instrument for reducing it improperly. The three
things that can go wrong are all here: a note against an invoice that does not
exist, a note for more than the invoice it reduces, and a note taken in a period
other than the one its tax point falls in.

The cut-off rules ask the same question of ordinary invoices - whether the
supply landed in the period the return covers - and DUP-003 asks whether a
purchase was claimed in more than one period, which is the cross-period twin of
the duplicate check DUP-002 performs within a single file.
"""

from __future__ import annotations

from collections import defaultdict
from decimal import Decimal

from ...investigation.enums import DatasetKind
from ..engine import Failure, Outcome, failures, not_run, passed
from ..registers import sits_against
from ..registry import RegisterView, RowView, RuleContext
from ..rulebook import SpecRule, implements
from .support import described, money_or_zero, sar

ZERO = Decimal("0.00")


@implements("CN-001", fault="Credit note against an invoice that is not there")
def cn_001(ctx: RuleContext, rule: SpecRule) -> Outcome:
    """Every credit note points at an invoice that is actually there.

    A note referencing an invoice number the register does not contain reduces
    output VAT against nothing. The invoice may of course be in an earlier
    period's register, which the finding says rather than assuming fraud.
    """
    sales = ctx.register(DatasetKind.SALES_REGISTER)
    if sales is None:
        return not_run("No sales register has been attached.")

    notes = [row for row in sales.rows if row.is_credit_note]
    if not notes:
        return passed(0, credit_notes="none in the register")

    numbers = {
        str(row.invoice_number).strip().lower()
        for row in sales.rows
        if row.invoice_number and not row.is_credit_note
    }
    found = []
    for note in notes:
        original = str(note.original_invoice_number or "").strip().lower()
        if original and original in numbers:
            continue
        found.append(
            Failure(
                description=(
                    f"Credit note {note.reference} reduces output VAT against an invoice that is "
                    "not here. It references invoice "
                    f"{note.original_invoice_number or 'no invoice at all'}, and the sales register "
                    "holds no invoice by that number. A credit note reverses a supply, so there has "
                    "to be a supply for it to reverse; the invoice may sit in an earlier period's "
                    "register, and that is the thing to establish before the reduction stands."
                ),
                evidence_ref=note.reference,
                amount_sar=abs(money_or_zero(note.vat_charged)),
                detail=described(
                    [
                        ("references", note.original_invoice_number),
                        ("vat credited", note.vat_charged),
                        ("customer", note.counterparty_name),
                    ]
                ),
                row_id=note.row_id,
            )
        )
    return failures(found, len(notes))


@implements("CN-002", fault="Credit notes exceed the invoice they reduce")
def cn_002(ctx: RuleContext, rule: SpecRule) -> Outcome:
    """Credit notes against one invoice never exceed it in total.

    Cumulative, because two partial notes each smaller than the invoice can
    together exceed it - which is how the check is evaded when it is written
    per note.
    """
    sales = ctx.register(DatasetKind.SALES_REGISTER)
    if sales is None:
        return not_run("No sales register has been attached.")

    notes = [row for row in sales.rows if row.is_credit_note]
    if not notes:
        return passed(0, credit_notes="none in the register")

    invoices = {
        str(row.invoice_number).strip().lower(): row
        for row in sales.rows
        if row.invoice_number and not row.is_credit_note
    }
    credited: dict[str, list[RowView]] = defaultdict(list)
    for note in notes:
        key = str(note.original_invoice_number or "").strip().lower()
        if key in invoices:
            credited[key].append(note)
    if not credited:
        return not_run(
            f"None of the {len(notes)} credit note(s) references an invoice present in this "
            "register, so there is nothing to compare them against. CN-001 reports the linkage."
        )

    found = []
    for key, against in credited.items():
        invoice = invoices[key]
        total = sum((abs(money_or_zero(note.total_incl_vat)) for note in against), ZERO)
        gross = abs(money_or_zero(invoice.total_incl_vat))
        excess = total - gross
        if rule.tolerance.allows(excess, gross) or excess <= ZERO:
            continue
        found.append(
            Failure(
                description=(
                    f"Invoice {invoice.reference} has been credited for more than it was ever "
                    f"raised for. {len(against)} credit note(s) totalling {sar(total)} are set "
                    f"against it, and the invoice itself came to {sar(gross)}, which is {sar(excess)} more "
                    "credited than charged. A supply can be reversed at most once, so the excess "
                    "reduces output VAT on a sale that was never made: either a note is set against "
                    "the wrong invoice, or one of them is a duplicate."
                ),
                evidence_ref=invoice.reference,
                amount_sar=excess,
                detail=described(
                    [
                        ("invoice", gross),
                        ("credited", total),
                        ("excess", excess),
                        ("notes", len(against)),
                    ]
                ),
                row_id=invoice.row_id,
            )
        )
    return failures(found, len(credited))


@implements("CN-003", fault="Credit note taken in the wrong period")
def cn_003(ctx: RuleContext, rule: SpecRule) -> Outcome:
    """A credit note is taken in the period its tax point falls in.

    Taking it early moves a reduction into a period it does not belong to,
    which understates that period's VAT. The register's own date is the tax
    point available here.
    """
    sales = ctx.register(DatasetKind.SALES_REGISTER)
    if sales is None:
        return not_run("No sales register has been attached.")
    declared = ctx.vat_return()
    if declared is None:
        return not_run("No VAT return has been attached.")

    start, end = _period(ctx, declared)
    if start is None or end is None:
        return not_run(
            "Neither the return nor the case states the period covered, so whether a credit note "
            "falls inside it cannot be determined."
        )

    notes = [row for row in sales.rows if row.is_credit_note and row.invoice_date is not None]
    if not notes:
        return passed(0, credit_notes="none carrying a date")

    found = []
    for note in notes:
        if start <= note.invoice_date <= end:
            continue
        where = "before" if note.invoice_date < start else "after"
        moved = (
            "forward into a period it has not reached"
            if where == "after"
            else "back into a period it has already left"
        )
        found.append(
            Failure(
                description=(
                    f"Credit note {note.reference} reduces the wrong period's VAT. It is dated "
                    f"{note.invoice_date.isoformat()}, {where} the return period "
                    f"{start.isoformat()} to {end.isoformat()}, yet it appears in this period's "
                    "register. A credit note belongs to the period its own tax point falls in, so "
                    f"taking it here moves the reduction - and the tax it saves - {moved}."
                ),
                evidence_ref=note.reference,
                amount_sar=abs(money_or_zero(note.vat_charged)),
                detail=described(
                    [
                        ("date", note.invoice_date),
                        ("period", f"{start.isoformat()} to {end.isoformat()}"),
                        ("vat credited", note.vat_charged),
                    ]
                ),
                row_id=note.row_id,
            )
        )
    return failures(found, len(notes), period=f"{start.isoformat()} to {end.isoformat()}")


@implements("CUT-001", fault="Invoice dated outside the return's period")
def cut_001(ctx: RuleContext, rule: SpecRule) -> Outcome:
    """Invoices in the return's register fall inside the return's period.

    The straightforward cut-off test, and the one that catches revenue pushed
    into the next period or pulled back from it. A prior-period adjustment is a
    legitimate reason for an out-of-period line, so the finding names that
    rather than asserting a misstatement.
    """
    sales = ctx.register(DatasetKind.SALES_REGISTER)
    if sales is None:
        return not_run("No sales register has been attached.")
    declared = ctx.vat_return()
    if declared is None:
        return not_run("No VAT return has been attached.")

    start, end = _period(ctx, declared)
    if start is None or end is None:
        return not_run("The return does not state the period it covers, so cut-off cannot be tested.")

    dated = [row for row in sales.rows if row.invoice_date is not None]
    if not dated:
        return not_run("The sales register states no invoice dates.")

    outside = [row for row in dated if not (start <= row.invoice_date <= end)]
    if outside and len(outside) == len(dated):
        # Every dated line outside the period is one fact about the file, not
        # one finding per row against the taxpayer. Reported per row on a
        # register of fifty-five it buried the only question worth asking under
        # fifty-five rows and priced each of them at gross. The rulebook's own
        # cut-off rule learned this; this one is its twin and had not.
        first = min(row.invoice_date for row in outside)
        last = max(row.invoice_date for row in outside)
        return failures(
            [
                Failure(
                    description=(
                        f"Every one of the {len(dated)} dated line(s) on the sales register falls "
                        f"outside {start.isoformat()} to {end.isoformat()}. The register runs "
                        f"{first.isoformat()} to {last.isoformat()} "
                        f"{sits_against(first, last, start, end)}, so what this says is which "
                        "quarter the file covers rather than anything about a line in it: either "
                        "this is not the register for the period under audit, or the case states "
                        "the wrong period."
                    ),
                    evidence_ref=f"{first.isoformat()} to {last.isoformat()}",
                    # No amount. Nothing here is tax at risk until somebody says
                    # which of the two things is wrong.
                    detail=described(
                        [
                            ("register runs", f"{first.isoformat()} to {last.isoformat()}"),
                            ("period under audit", f"{start.isoformat()} to {end.isoformat()}"),
                            ("dated lines", str(len(dated))),
                        ]
                    ),
                )
            ],
            len(dated),
            period=f"{start.isoformat()} to {end.isoformat()}",
            undated=str(len(sales.rows) - len(dated)),
        )

    found = []
    for row in outside:
        where = "before" if row.invoice_date < start else "after"
        found.append(
            Failure(
                description=(
                    f"Invoice {row.reference} is in the wrong period's register. It is dated "
                    f"{row.invoice_date.isoformat()}, {where} the return period "
                    f"{start.isoformat()} to {end.isoformat()}, and the return it was filed with "
                    "covers only those dates. VAT is declared in the period its tax point falls "
                    "in, so on its own date this sale belongs in another return. A prior-period "
                    "adjustment would explain it, and nothing in the register says it is one."
                ),
                evidence_ref=row.reference,
                amount_sar=row.total_incl_vat,
                detail=described(
                    [
                        ("invoice date", row.invoice_date),
                        ("period", f"{start.isoformat()} to {end.isoformat()}"),
                        ("vat", row.vat_charged),
                    ]
                ),
                row_id=row.row_id,
            )
        )
    return failures(
        found,
        len(dated),
        period=f"{start.isoformat()} to {end.isoformat()}",
        undated=str(len(sales.rows) - len(dated)),
    )


@implements("CUT-004", fault="Invoice from before the period with nothing to justify it")
def cut_004(ctx: RuleContext, rule: SpecRule) -> Outcome:
    """An invoice from before the period is justified by its tax point.

    Where CUT-001 reports every line outside the period, this asks the narrower
    question the regulations turn on: a supply invoiced earlier can still belong
    in this return if its tax point - payment or delivery - fell in it. A
    register carries the invoice date and a payment status, so what it can show
    is whether the line offers any justification at all.
    """
    sales = ctx.register(DatasetKind.SALES_REGISTER)
    if sales is None:
        return not_run("No sales register has been attached.")
    declared = ctx.vat_return()
    if declared is None:
        return not_run("No VAT return has been attached.")

    start, end = _period(ctx, declared)
    if start is None:
        return not_run("The return does not state the period it covers.")

    earlier = [
        row
        for row in sales.rows
        if row.invoice_date is not None and row.invoice_date < start and not row.is_credit_note
    ]
    if not earlier:
        return passed(len(sales.rows), note="No invoice predates the return period.")
    if all(row.payment_status is None for row in earlier):
        return not_run(
            f"{len(earlier)} invoice(s) predate the period, and the register states no payment "
            "status, so whether their tax point falls in this period cannot be determined. The "
            "payment or delivery dates are needed."
        )

    found = []
    for row in earlier:
        if row.payment_status and _paid(row.payment_status):
            continue
        found.append(
            Failure(
                description=(
                    f"Invoice {row.reference} has no tax point in this period to sit on. It is "
                    f"dated {row.invoice_date.isoformat()}, before the period beginning "
                    f"{start.isoformat()}, and the register does not record it as paid. The tax "
                    "point is the earliest of the invoice, the payment and the supply, so an "
                    "invoice raised before the period and paid in none of it has no trigger inside "
                    "these dates - and belongs in the earlier return."
                ),
                evidence_ref=row.reference,
                amount_sar=row.total_incl_vat,
                detail=described(
                    [
                        ("invoice date", row.invoice_date),
                        ("period start", start),
                        ("payment status", row.payment_status),
                    ]
                ),
                row_id=row.row_id,
            )
        )
    return failures(found, len(earlier), period_end=end.isoformat() if end else None)


@implements("DUP-003", fault="Supplier invoice claimed in more than one period")
def dup_003(ctx: RuleContext, rule: SpecRule) -> Outcome:
    """No supplier invoice was claimed in more than one period.

    The claim made twice across two returns, which neither period's own
    duplicate check can see. Detecting it needs the earlier period's purchase
    register, and one period's file is what this case holds - so the honest
    result names what the check would take rather than reporting a clean one.

    What can be done here is to report the population an auditor would compare:
    the purchases dated outside the return's own period, which are the only
    candidates for having been claimed before.
    """
    purchases = ctx.register(DatasetKind.PURCHASE_REGISTER)
    if purchases is None:
        return not_run("No purchase register has been attached.")
    declared = ctx.vat_return()
    if declared is None:
        return not_run("No VAT return has been attached.")

    start, end = _period(ctx, declared)
    if start is None or end is None:
        return not_run("The return does not state the period it covers.")

    outside = [
        row
        for row in purchases.rows
        if row.invoice_date is not None
        and not (start <= row.invoice_date <= end)
        and money_or_zero(row.vat_charged) > ZERO
    ]
    claimed = sum((money_or_zero(row.vat_charged) for row in outside), ZERO)
    return not_run(
        "Whether a purchase was claimed in an earlier period cannot be established from one "
        f"period's register. {len(outside)} line(s) carrying {claimed} of input VAT are dated "
        f"outside {start.isoformat()} to {end.isoformat()} and are the population to compare "
        "against the prior period's purchase register."
    )


# --------------------------------------------------------------------- helpers
def _period(ctx: RuleContext, declared) -> tuple:
    """The period under audit: the case's, and the return's only as a fallback.

    This had the two the other way round. The audit period is a fact about the
    case, and a return that stated a different one would silently govern every
    cut-off test - so a file could be judged against a period nobody opened the
    audit for. The return is still read where the case says nothing, because a
    period from somewhere beats no period at all.
    """
    start = ctx.period_from or getattr(declared, "period_from", None)
    end = ctx.period_to or getattr(declared, "period_to", None)
    return start, end


def _paid(status: str) -> bool:
    import re

    return bool(re.search(r"\b(paid|settled|received|cleared|مدفوع)\b", status, re.IGNORECASE))


def _gross(register: RegisterView) -> Decimal:
    return sum((money_or_zero(row.total_incl_vat) for row in register.rows), ZERO)
