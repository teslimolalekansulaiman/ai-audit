"""Data completeness, format and invoice completeness - DATA-*.

The first eleven rules of the spec, and the ones everything else depends on: a
reconciliation over a register with half its dates missing is arithmetic on
noise. These run on a single document each, the moment it is mapped.

Two of them cannot be answered from a register at all, and say so rather than
passing. A QR code and a cryptographic stamp live inside the e-invoice; a
spreadsheet export of one carries neither, and a check that reported "0 missing"
from their absence would be reporting that every invoice complied when what
actually happened is that nobody looked.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from ...domain.documents import DocumentKind
from ...domain.money import rounding_drift
from ...ingest.canonical import schema_for
from ...investigation.enums import DatasetKind
from ..engine import Failure, Outcome, failures, not_run, passed
from ..period import outside
from ..registry import RuleContext
from ..rulebook import SpecRule, implements, standard_rate
from .support import (
    described,
    field_name,
    is_exempt,
    is_standard_rated,
    is_zero_rated,
    registers,
    sar,
    side,
    vatin_valid,
)

#: How far outside the period under audit a date is still plausible. A register
#: legitimately carries a prior-period credit note or an early accrual; a date
#: in 1899 or 2087 is a data fault, and the two need separating.
PLAUSIBLE_YEARS = 2


@implements("DATA-001", fault="Required field left empty")
def data_001(ctx: RuleContext, rule: SpecRule) -> Outcome:
    """Every required field populated, on both registers.

    Which fields are required is the canonical schema's statement and not this
    rule's. The five the rule used to name were a copy of that schema, and a
    copy drifts: read from the schema, the fields the mapping screen demands
    and the fields this check tests are one list by construction, and a field
    the schema adds is tested the day it is added.
    """
    found: list[Failure] = []
    evaluated = 0

    for document, view in registers(ctx, rule):
        label = "sales" if document is DocumentKind.SALES_REGISTER else "purchase"
        required = [f for f in schema_for(document) if f.required]
        for row in view.rows:
            evaluated += 1
            # No default on the attribute: a required field the row view cannot
            # carry is a defect of the build, not an empty cell on this line.
            absent = [field_name(f) for f in required if _blank(getattr(row, f.column))]
            if not absent:
                continue
            found.append(
                Failure(
                    description=(
                        f"{label.capitalize()} line {row.reference} leaves "
                        f"{', '.join(absent)} empty. These are fields every line has to carry "
                        "for the checks that read them to run, so this line is outside anything "
                        "that depends on them."
                    ),
                    evidence_ref=row.reference,
                    amount_sar=row.total_incl_vat,
                    detail=described([("missing", ", ".join(absent)), ("register", label)]),
                    row_id=row.row_id,
                    document=document.value,
                )
            )
    return failures(found, evaluated, registers_checked=str(len(registers(ctx, rule))))


def _blank(value: object) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


@implements("DATA-002", fault="Mandatory return box left blank")
def data_002(ctx: RuleContext, rule: SpecRule) -> Outcome:
    """Mandatory return boxes carry a value.

    A null box is not a zero. A return that leaves standard-rated sales blank
    is not declaring nil - it is failing to declare, and the two get different
    treatment.

    **And a box this platform could not find is neither.** The two arrive here
    as the same absence - no amount and no VAT against the key - and they are
    opposite statements about the taxpayer. A real return stating standard-rated
    purchases of SAR 400,000 under a wording the box list did not carry was
    reported as a Critical for leaving the box empty: a finding that was false
    about the taxpayer, correct about our reading, and pointed at the one party
    who could do nothing about it.

    So the check reports what it can stand behind. Where the return has rows
    nothing matched, an absent box is a box this could not read, the finding
    says so, and it names the rows - because the rows are what somebody has to
    look at to close the gap. Where every row was read, an absent box really is
    absent and the original finding is the right one.
    """
    view = ctx.vat_return()
    if view is None:
        return not_run("No VAT return has been attached.")

    mandatory = (
        ("standard_rated_sales", "standard rated sales"),
        ("total_sales", "total sales"),
        ("standard_rated_purchases", "standard rated purchases"),
        ("total_purchases", "total purchases"),
        ("total_vat_due", "total VAT due"),
        ("net_vat_due", "net VAT due"),
    )
    absent = [(key, label) for key, label in mandatory if view.amount(key) is None and view.vat(key) is None]
    if not absent:
        return passed(len(mandatory))

    if not view.read_every_row:
        # Not a failure of the return, so not a failure at all. Reported as a
        # check that could not be made, naming the rows that stopped it: the
        # return states figures this platform did not recognise, and until
        # somebody says what they are the boxes cannot be called empty.
        unread = ", ".join(f"'{row}'" for row in view.unread[:4])
        more = f" and {len(view.unread) - 4} more" if len(view.unread) > 4 else ""
        return not_run(
            f"{len(absent)} mandatory box(es) have no figure, and this return carries "
            f"{len(view.unread)} labelled row(s) that no box on this platform's list matched: "
            f"{unread}{more}. A box nothing matched and a box left blank cannot be told apart "
            "from here, and only one of them is the taxpayer's doing.",
            "vat_return_boxes",
        )

    found = [
        Failure(
            description=(
                f"The VAT return leaves the '{label}' box empty. A mandatory box left blank is "
                "not the same as a nil return - nothing on the form says the figure is zero, so "
                "the return as filed does not state it at all."
            ),
            evidence_ref=label,
            detail={"box": key},
        )
        for key, label in absent
    ]
    return failures(found, len(mandatory))


#: The three tiers a trial balance states, each as (label, debit, credit).
#:
#: Named here rather than inside the check because the labels are what the
#: finding says, and a finding that reads "the opening balances do not balance"
#: sends an auditor to a different place from one that reads "the period's
#: movements do not balance". The first is a brought-forward that was already
#: wrong; the second is an entry made this period.
_TIERS: tuple[tuple[str, str, str], ...] = (
    ("opening balances", "opening_debit", "opening_credit"),
    ("period movements", "period_debit", "period_credit"),
    ("closing balances", "closing_debit", "closing_credit"),
)


def _tier_totals(ledger, debit: str, credit: str) -> tuple[Decimal, Decimal] | None:
    """What one tier's two columns come to, or None where it states neither.

    A tier no account carries is a tier the file does not state, and summing
    its absent columns to zero and reporting that zero equals zero is the pass
    that was never tested. None is how that is said.
    """
    stated = any(getattr(a, debit) is not None or getattr(a, credit) is not None for a in ledger.accounts)
    if not stated:
        return None
    debits = sum((getattr(a, debit) or Decimal("0.00") for a in ledger.accounts), Decimal("0.00"))
    credits = sum((getattr(a, credit) or Decimal("0.00") for a in ledger.accounts), Decimal("0.00"))
    return debits, credits


@implements("DATA-004", fault="Trial balance does not balance")
def data_004(ctx: RuleContext, rule: SpecRule) -> Outcome:
    """The trial balance balances, at every tier the file states.

    Double entry holds at each of the three: what was brought forward balances,
    what moved in the period balances, and what is carried out balances. They
    are one question asked three times, which is why they are one rule - but
    testing one of them was never testing the other two.

    It used to read ``LedgerView.total_debits``, documented as "closing where
    stated, period otherwise". On the ordinary export carrying both, that tested
    the closing pair and never looked at the movements - so a period whose
    debits and credits differed by fifty thousand passed, as long as the
    balances it carried forward happened to agree. The closing columns are
    opening plus movement, so an error in the movements that is also in the
    opening figures cancels exactly there: the one place it cannot be seen.
    """
    ledger = ctx.ledger()
    if ledger is None:
        return not_run("No trial balance has been attached.")
    if not ledger.accounts:
        return not_run("The trial balance carries no accounts.")

    found: list[Failure] = []
    tested: list[str] = []
    metrics: dict[str, str] = {}

    for label, debit, credit in _TIERS:
        totals = _tier_totals(ledger, debit, credit)
        if totals is None:
            continue
        debits, credits = totals
        tested.append(label)
        metrics[f"{debit}s"] = str(debits)
        metrics[f"{credit}s"] = str(credits)
        difference = debits - credits
        if rule.tolerance.allows(difference):
            continue
        found.append(
            Failure(
                description=(
                    f"The {label} do not balance. Debits come to {sar(debits)} and credits to "
                    f"{sar(credits)}, leaving {sar(abs(difference))} unaccounted for. A trial "
                    "balance that does not balance means at least one journal entry is "
                    "incomplete, and every figure drawn from these accounts is unreliable "
                    "until it is found."
                ),
                evidence_ref=f"trial balance: {label}",
                amount_sar=abs(difference),
                detail=described(
                    [("tier", label), ("debits", debits), ("credits", credits), ("difference", difference)]
                ),
            )
        )

    if not tested:
        return not_run(
            "The trial balance states neither debits nor credits for any of the opening, "
            "movement or closing columns, so there is nothing to balance.",
            "opening_debit",
            "period_debit",
            "closing_debit",
        )

    # The tiers tested, not the accounts. A pass here is a statement about the
    # comparisons that were actually made, and a file stating one tier of three
    # has had one question answered however many accounts it carries.
    metrics["tiers"] = ", ".join(tested)
    return failures(found, len(tested), **metrics)


#: The money columns of a trial balance, and how a finding names each.
#:
#: Read in the order an auditor reads the sheet, so six findings arrive in the
#: order the six columns appear rather than in whatever order a dict iterates.
_COLUMNS: tuple[tuple[str, str], ...] = (
    ("opening_debit", "opening debit"),
    ("opening_credit", "opening credit"),
    ("period_debit", "movement debit"),
    ("period_credit", "movement credit"),
    ("closing_debit", "closing debit"),
    ("closing_credit", "closing credit"),
)


@implements("DATA-024", fault="Column does not add up to the total the sheet states")
def data_024(ctx: RuleContext, rule: SpecRule) -> Outcome:
    """Each column adds up to the total the sheet itself states for it.

    The totals line at the bottom of a trial balance is the one assertion the
    file makes about its own completeness, and it is the only thing in the file
    that can catch a row the export left out. Every other check reads the rows,
    so a filtered export is internally consistent with itself: the accounts
    balance, the tiers agree, and the file is short by whatever was filtered
    with nothing anywhere to say so.

    Which is why this is a different finding from DATA-004 and not a second
    opinion on it. That one asks whether the books balance - a journal entry to
    go and find. This asks whether the file contains what it is summarising - a
    re-export to go and ask for. A trial balance can fail either without the
    other, and consolidating them would give an auditor one finding and the
    wrong next action half the time.

    Where the sheet states no totals the check says so rather than passing. A
    file that asserts nothing about itself has not been shown to be complete,
    and on the strength of that silence it is the file, not the taxpayer, that
    the auditor has to go back to.
    """
    ledger = ctx.ledger()
    if ledger is None:
        return not_run("No trial balance has been attached.")
    if not ledger.accounts:
        return not_run("The trial balance carries no accounts.")
    if not ledger.stated_totals:
        return not_run(
            "The trial balance states no totals of its own, so there is nothing to test the "
            "rows against. The accounts were read and added up; what is missing is the file's "
            "own claim about what they should come to, which is the only thing in a trial "
            "balance that can show a row the export left out."
        )

    found: list[Failure] = []
    checked = 0

    for column, label in _COLUMNS:
        claimed = ledger.stated_totals.get(column)
        if claimed is None:
            continue
        checked += 1
        actual = sum(
            (getattr(account, column) or Decimal("0.00") for account in ledger.accounts),
            Decimal("0.00"),
        )
        difference = claimed - actual
        # The totals line is the sheet's own sum, and a system holding balances
        # to more places than its cells adds up the unrounded ones - so its
        # total and the rounded cells part by up to half a halala a line without
        # a row being missing. A difference inside that is two roundings of one
        # sum; the file left nothing out.
        if rule.tolerance.allows(difference) or abs(difference) <= rounding_drift(len(ledger.accounts)):
            continue
        found.append(
            Failure(
                description=(
                    f"The {label} column does not add up to what the sheet says it does. The "
                    f"totals line reads {sar(claimed)}; the {len(ledger.accounts)} accounts "
                    f"above it come to {sar(actual)}, a difference of {sar(abs(difference))}. "
                    + (
                        "The totals line counts accounts this export does not contain - rows "
                        "filtered, hidden or lost on the way - so every figure taken from this "
                        "file is understated by that much."
                        if difference > 0
                        else "The accounts come to more than the sheet's own total claims, so "
                        "either the totals line was not recalculated after the sheet was last "
                        "changed or a row is counted here that the total leaves out."
                    )
                ),
                evidence_ref=f"trial balance: {label} total",
                amount_sar=abs(difference),
                detail=described(
                    [
                        ("column", label),
                        ("stated", claimed),
                        ("rows_come_to", actual),
                        ("difference", difference),
                        ("accounts", len(ledger.accounts)),
                    ]
                ),
            )
        )

    return failures(found, checked, columns_stated=str(checked))


@implements("DATA-010", fault="VAT number in the wrong format")
def data_010(ctx: RuleContext, rule: SpecRule) -> Outcome:
    """Every stated VATIN has the KSA structure.

    A line with no VATIN at all is not this rule's finding - retail sales
    genuinely have none, and DATA-021 asks that question where it belongs. What
    is checked here is that a number the file *did* state is a real one.
    """
    found: list[Failure] = []
    evaluated = 0

    for document, view in registers(ctx, rule):
        party = side(document)
        for row in view.rows:
            if not row.counterparty_tax_id:
                continue
            evaluated += 1
            if vatin_valid(row.counterparty_tax_id):
                continue
            found.append(
                Failure(
                    description=(
                        f"Line {row.reference} gives the {party}'s VAT number as "
                        f"'{row.counterparty_tax_id}'. A Saudi VAT registration number is 15 "
                        "digits beginning and ending with 3, so this is not one - the number is "
                        "either mistyped or belongs to something else, and as it stands the "
                        f"{party} on this line cannot be identified."
                    ),
                    evidence_ref=row.reference,
                    amount_sar=row.vat_charged,
                    detail=described([("stated", row.counterparty_tax_id), ("party", party)]),
                    row_id=row.row_id,
                    document=document.value,
                )
            )
    return failures(found, evaluated)


@implements("DATA-011", fault="Date outside a plausible range")
def data_011(ctx: RuleContext, rule: SpecRule) -> Outcome:
    """Dates fall inside a plausible range.

    Bounded by the period under audit rather than by absolute limits, because
    the fault this catches is a mis-parsed or mistyped date - a 1900 serial, a
    year typed as 2205 - and those are only visible relative to the period the
    file claims to cover.
    """
    # A window built around a period no document is about flags every line on
    # the case as a typing error, when the likelier error is the period. The
    # dates are not judged against it; why is said once, naming both.
    stray = outside(ctx)
    if stray:
        return not_run(f"Dates are not judged against the case period here. {stray}")

    lower, upper = _plausible_window(ctx)
    found: list[Failure] = []
    evaluated = 0

    for document, view in registers(ctx, rule):
        label = "sales" if document is DocumentKind.SALES_REGISTER else "purchase"
        for row in view.rows:
            if row.invoice_date is None:
                continue
            evaluated += 1
            if lower <= row.invoice_date <= upper:
                continue
            found.append(
                Failure(
                    description=(
                        f"{label.capitalize()} line {row.reference} is dated "
                        f"{row.invoice_date.isoformat()}. Nothing in this audit should be dated "
                        f"outside {lower.isoformat()} to {upper.isoformat()}, so this date is "
                        "almost certainly a typing or format error rather than the real date of "
                        "the supply - which matters, because the date decides which return the "
                        "line belongs in."
                    ),
                    evidence_ref=row.reference,
                    amount_sar=row.total_incl_vat,
                    detail=described([("date", row.invoice_date), ("register", label)]),
                    row_id=row.row_id,
                    document=document.value,
                )
            )

    bank = ctx.bank() if DocumentKind.BANK_STATEMENT in rule.required_documents else None
    if bank is not None:
        for line in bank.lines:
            if line.transaction_date is None:
                continue
            evaluated += 1
            if lower <= line.transaction_date <= upper:
                continue
            found.append(
                Failure(
                    description=(
                        f"Bank line {line.reference} is dated "
                        f"{line.transaction_date.isoformat()}, far outside the period this audit "
                        "covers. A statement line dated years from the period is a parsing or "
                        "typing error, and it will not match anything in the registers while it "
                        "stands."
                    ),
                    evidence_ref=line.reference,
                    amount_sar=line.deposit_amount or line.withdrawal_amount,
                    detail=described([("date", line.transaction_date)]),
                    row_id=line.row_id,
                )
            )

    return failures(found, evaluated, window=f"{lower.isoformat()} to {upper.isoformat()}")


@implements("DATA-013", fault="VAT rate does not match the treatment")
def data_013(ctx: RuleContext, rule: SpecRule) -> Outcome:
    """A standard-rated line carries the standard rate; a zero-rated line carries nil.

    Read from the rate the file states where it states one, and from the rate
    the arithmetic implies otherwise. A line whose treatment nobody stated is
    not checked here: assuming standard rating would report every unlabelled
    line as an exception. That population is not left untested - VAT-MATH-010
    and VAT-MATH-001 test it against the rates the law leaves open - but the
    question this rule asks, whether the rate agrees with the stated treatment,
    has no answer without a stated treatment.
    """
    expected = standard_rate()
    found: list[Failure] = []
    evaluated = 0

    attached = registers(ctx, rule)
    if attached and all(row.supply_category is None for _, view in attached for row in view.rows):
        return not_run(
            "No line in the attached register(s) states how its supply was treated, so no rate "
            "can be compared against the treatment it belongs to. The rates themselves are "
            "tested against what the law allows by the input and output VAT rules.",
            "supply_category",
        )

    for document, view in attached:
        party = side(document)
        for row in view.rows:
            category = row.supply_category
            stated = row.vat_rate if row.vat_rate is not None else row.implied_vat_rate
            if stated is None:
                continue

            if is_standard_rated(category):
                evaluated += 1
                if rule.tolerance.allows(stated - expected):
                    continue
                found.append(
                    Failure(
                        description=(
                            f"Line {row.reference} is labelled standard rated, which is "
                            f"{_percent(expected)}, but the rate stated on the line is "
                            f"{_percent(stated)}. A standard-rated supply carries the standard "
                            "rate, so either the label or the rate is wrong."
                        ),
                        evidence_ref=row.reference,
                        amount_sar=row.vat_charged,
                        detail=described([("stated rate", stated), ("expected", expected), ("party", party)]),
                        row_id=row.row_id,
                    )
                )
            elif is_zero_rated(category) or is_exempt(category):
                evaluated += 1
                if stated == 0:
                    continue
                treatment = "zero rated" if is_zero_rated(category) else "exempt"
                found.append(
                    Failure(
                        description=(
                            f"Line {row.reference} is labelled {treatment}, which carries no "
                            f"VAT at all, but the line states a rate of {_percent(stated)}. "
                            "Either the label is wrong or VAT was applied to a supply that "
                            "should not have carried any."
                        ),
                        evidence_ref=row.reference,
                        amount_sar=row.vat_charged,
                        detail=described([("stated rate", stated), ("treatment", treatment)]),
                        row_id=row.row_id,
                    )
                )
    return failures(found, evaluated, expected_rate=str(expected))


@implements("DATA-014", fault="Gross does not equal net plus VAT")
def data_014(ctx: RuleContext, rule: SpecRule) -> Outcome:
    """Gross equals net plus VAT, on every line."""
    found: list[Failure] = []
    evaluated = 0

    for document, view in registers(ctx, rule):
        label = "sales" if document is DocumentKind.SALES_REGISTER else "purchase"
        for row in view.rows:
            if row.amount_excl_vat is None or row.vat_charged is None or row.total_incl_vat is None:
                continue
            evaluated += 1
            difference = row.total_incl_vat - (row.amount_excl_vat + row.vat_charged)
            if rule.tolerance.allows(difference):
                continue
            found.append(
                Failure(
                    description=(
                        f"{label.capitalize()} line {row.reference} does not add up. The line "
                        f"shows {sar(row.amount_excl_vat)} before VAT and "
                        f"{sar(row.vat_charged)} of VAT, which come to "
                        f"{sar(row.amount_excl_vat + row.vat_charged)}, but the total on the "
                        f"line reads {sar(row.total_incl_vat)} - a difference of "
                        f"{sar(abs(difference))}. One of the three figures is wrong."
                    ),
                    evidence_ref=row.reference,
                    amount_sar=abs(difference),
                    detail=described(
                        [
                            ("net", row.amount_excl_vat),
                            ("vat", row.vat_charged),
                            ("gross", row.total_incl_vat),
                            ("difference", difference),
                        ]
                    ),
                    row_id=row.row_id,
                    document=document.value,
                )
            )
    return failures(found, evaluated, tolerance=rule.tolerance.describe())


@implements("DATA-020", fault="Tax invoice missing a required field")
def data_020(ctx: RuleContext, rule: SpecRule) -> Outcome:
    """A tax invoice carries the fields a tax invoice must carry.

    The ones a register can evidence: a number, a date, an amount, and the
    supply's treatment. The rest of the statutory list - the supplier's address,
    the description of goods - is not in an export and is not claimed here.
    """
    view = ctx.register(DatasetKind.SALES_REGISTER)
    if view is None:
        return not_run("No sales register has been attached.")

    found = []
    for row in view.rows:
        absent = [
            name
            for name, present in (
                ("an invoice number", bool(row.invoice_number)),
                ("an invoice date", row.invoice_date is not None),
                ("a taxable amount", row.amount_excl_vat is not None),
                ("a VAT amount", row.vat_charged is not None),
            )
            if not present
        ]
        if not absent:
            continue
        found.append(
            Failure(
                description=(
                    f"Invoice {row.reference} does not carry {', '.join(absent)}. A tax invoice "
                    "has to show these, and one that does not is not a valid tax invoice - which "
                    "matters to the customer, who cannot deduct the VAT on it."
                ),
                evidence_ref=row.reference,
                amount_sar=row.total_incl_vat,
                detail=described([("missing", ", ".join(absent))]),
                row_id=row.row_id,
            )
        )
    return failures(found, len(view.rows))


@implements("DATA-021", fault="Business customer's VAT number missing")
def data_021(ctx: RuleContext, rule: SpecRule) -> Outcome:
    """A business customer's VATIN is present.

    A retail sale has no customer VATIN and needs none, so the question is
    which lines look like business supplies. A named customer with no VAT
    number is the shape that matters: somebody was identified well enough to
    name, and not well enough to charge correctly.
    """
    view = ctx.register(DatasetKind.SALES_REGISTER)
    if view is None:
        return not_run("No sales register has been attached.")

    found = []
    evaluated = 0
    for row in view.rows:
        if not row.counterparty_name:
            continue
        evaluated += 1
        if row.counterparty_tax_id:
            continue
        found.append(
            Failure(
                description=(
                    f"Invoice {row.reference} is made out to '{row.counterparty_name}' but "
                    "gives no VAT number for them. A sale to a registered business has to show "
                    "the customer's VAT number; without it the invoice reads as a sale to a "
                    "consumer, and the customer cannot deduct the VAT."
                ),
                evidence_ref=row.reference,
                amount_sar=row.total_incl_vat,
                detail=described([("customer", row.counterparty_name)]),
                row_id=row.row_id,
            )
        )
    return failures(found, evaluated)


@implements("DATA-022", fault="Simplified invoice with no QR code")
def data_022(ctx: RuleContext, rule: SpecRule) -> Outcome:
    """A simplified invoice carries a QR code.

    Not answerable from a register. The QR code is part of the e-invoice
    document, and an export of one carries the figures without it - so a check
    reading "0 missing" would be reporting that every invoice complied when
    nobody looked at the thing that would show it.
    """
    return not_run(
        "A register export does not carry QR codes - they are part of the e-invoice itself. "
        "This needs the Fatoora XML or a sample of the invoices to be checked."
    )


@implements("DATA-023", fault="E-invoice stamp or previous-invoice hash missing")
def data_023(ctx: RuleContext, rule: SpecRule) -> Outcome:
    """Phase-2 cryptographic stamp and previous-invoice hash are present.

    Same as DATA-022: the stamp and the hash chain live in the e-invoice, not
    in a spreadsheet of its contents.
    """
    return not_run(
        "A register export does not carry the cryptographic stamp or the previous-invoice "
        "hash - both are part of the e-invoice. This needs the Fatoora XML to be checked."
    )


# --------------------------------------------------------------------- helpers
def _plausible_window(ctx: RuleContext) -> tuple[date, date]:
    """The date range a line may fall in without being a data fault."""
    anchor_from = ctx.period_from
    anchor_to = ctx.period_to
    if anchor_from is None or anchor_to is None:
        today = date.today()
        anchor_from = anchor_from or date(today.year - 1, 1, 1)
        anchor_to = anchor_to or today
    span = timedelta(days=365 * PLAUSIBLE_YEARS)
    return anchor_from - span, anchor_to + span


def _percent(rate: Decimal | None) -> str:
    """A rate as an auditor writes it: 15%, 5.5%, 0%.

    Trailing zeros are trimmed by hand rather than with ``Decimal.normalize``,
    which turns 10.00 into 1E+1 and put "carries a rate of 1E+1%" in front of
    an auditor.
    """
    if rate is None:
        return "no rate"
    value = (rate * Decimal("100")).quantize(Decimal("0.01"))
    text = f"{value:f}".rstrip("0").rstrip(".")
    return f"{text or '0'}%"
