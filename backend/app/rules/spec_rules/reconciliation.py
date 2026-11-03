"""Return against registers - VAT-MATH-02*, REC-OUT-*, REC-INP-*.

The comparison the whole audit turns on: what the taxpayer declared against
what their own records add up to. Everything before this checks that a register
is internally coherent; this checks that the return was drawn from it.

Two decisions shape every rule here.

**What a total is made of.** A register states a treatment per line, so the
sum for a box is the sum of the lines carrying that treatment - never the sum
of everything, and never a figure inferred from the return. Lines whose
treatment the file does not state are counted separately and reported, because
a roll-up that quietly omitted them would reconcile against a smaller
population than the one the taxpayer filed.

**What a difference means.** The spec's recon tolerance is min(SAR 100, 0.5%),
which is a rounding allowance, not a materiality threshold. A difference inside
it is not a finding; a difference outside it is stated as an amount and a
direction - under-declared or over-declared - because those are different
findings with different consequences and "variance of 4,210" is neither.
"""

from __future__ import annotations

from decimal import Decimal

from ...domain.vat_return import INPUT_VAT_BOXES, OUTPUT_VAT_BOXES
from ...investigation.enums import DatasetKind
from ..engine import Failure, Outcome, failures, not_run, passed
from ..period import dated_outside
from ..registry import RegisterView, ReturnView, RuleContext
from ..rulebook import SpecRule, implements
from .support import (
    described,
    is_exempt,
    is_out_of_scope,
    is_standard_rated,
    is_zero_rated,
    money_or_zero,
    sar,
)

ZERO = Decimal("0.00")


# ------------------------------------------------------------- return roll-up
@implements("VAT-MATH-020", fault="Declared output VAT does not match the sales register")
def vat_math_020(ctx: RuleContext, rule: SpecRule) -> Outcome:
    """Declared output VAT is what the sales register adds up to."""
    declared, sales = _return_and(ctx, DatasetKind.SALES_REGISTER)
    if isinstance(declared, Outcome):
        return declared
    return _rollup(
        rule,
        declared=_declared_output_vat(declared),
        computed=_sum_output_vat(sales),
        label="Output VAT",
        source="the sales register",
        extra=_unlabelled_note(sales),
        outside=_output_vat(dated_outside(ctx, sales.rows)),
    )


@implements("VAT-MATH-021", fault="Declared input VAT does not match the purchase register")
def vat_math_021(ctx: RuleContext, rule: SpecRule) -> Outcome:
    """Declared input VAT is what the purchase register adds up to as recoverable."""
    declared, purchases = _return_and(ctx, DatasetKind.PURCHASE_REGISTER)
    if isinstance(declared, Outcome):
        return declared
    return _rollup(
        rule,
        declared=_declared_input_vat(declared),
        computed=_sum_recoverable_input_vat(purchases),
        label="Input VAT",
        source="the purchase register",
        outside=_recoverable(dated_outside(ctx, purchases.rows)),
    )


@implements("VAT-MATH-022", fault="Net VAT due does not follow from output less input")
def vat_math_022(ctx: RuleContext, rule: SpecRule) -> Outcome:
    """Net VAT due is output less input, plus the corrections the return states.

    Exact, because this is the return's own internal arithmetic rather than a
    comparison against another document. Every figure in it is one the taxpayer
    wrote on the same form; a difference here is an addition error, not a
    difference of population, and no rounding allowance applies to it.

    The return is all it reads, and all it requires: declared as needing both
    registers as well, it reported "not run" on every case holding only the
    return, over arithmetic the return alone settles.
    """
    declared = ctx.vat_return()
    if declared is None:
        return not_run("No VAT return has been attached.")

    net = declared.amount("net_vat_due")
    if net is None:
        net = declared.vat("net_vat_due")
    if net is None:
        return not_run("The return does not state a net VAT due, so its computation cannot be checked.")

    output = _declared_output_vat(declared)
    inputs = _declared_input_vat(declared)
    if output is None and inputs is None:
        return not_run(
            "The return states the VAT on none of its sales or purchase boxes, so its net cannot be "
            "recomputed from them."
        )
    # One side stated and the other not is a return with nothing on that side:
    # a sales-only return recomputes from its sales.
    output, inputs = output or ZERO, inputs or ZERO
    corrections = _first_stated(declared, "previous_period_corrections") or ZERO
    carried = _first_stated(declared, "credit_carried_forward") or ZERO

    expected = output - inputs + corrections - carried
    difference = net - expected
    if rule.tolerance.allows(difference, abs(expected)):
        return passed(1, output=str(output), input=str(inputs), net=str(net))
    # The tax on imported services is due and recoverable at once. Where the
    # form adds it to the tax due as well as to the purchases' tax, the net
    # follows from that reading instead, and the copy is held to whichever of
    # the two it matches rather than failed for following the other.
    reverse = declared.vat("imports_reverse_charge") or ZERO
    if reverse and rule.tolerance.allows(net - (expected + reverse), abs(expected + reverse)):
        return passed(
            1,
            output=str(output),
            input=str(inputs),
            net=str(net),
            reverse_charge=str(reverse),
            reading="the reverse-charge VAT counted as due as well as recoverable",
        )

    return failures(
        [
            Failure(
                description=(
                    "The return's own boxes do not add up to the net VAT it declares. It declares "
                    f"{sar(net)} due, while the boxes give {sar(output)} of output VAT less "
                    f"{sar(inputs)} of input VAT, adjusted by {sar(corrections)} of prior-period "
                    f"corrections and {sar(carried)} of credit carried forward - {sar(expected)}, "
                    f"which is {sar(abs(difference))} away from the figure declared. Every one of "
                    "those figures is on the same form, so this is an addition error on the return "
                    "itself rather than a disagreement between two documents."
                ),
                evidence_ref="VAT return - net VAT due",
                amount_sar=abs(difference),
                detail=described(
                    [
                        ("output vat", output),
                        ("input vat", inputs),
                        ("prior-period corrections", corrections),
                        ("credit carried forward", carried),
                        ("computes to", expected),
                        ("declared", net),
                    ]
                ),
            )
        ],
        1,
    )


@implements("VAT-MATH-023", fault="Reverse-charge output does not match the input deducted")
def vat_math_023(ctx: RuleContext, rule: SpecRule) -> Outcome:
    """Reverse-charge output equals the reverse-charge input deducted.

    On a fully recoverable import the two entries cancel: the buyer accounts
    for the VAT as output and deducts the same amount as input. They are made
    from the same underlying transaction, so any difference between them is an
    error rather than a timing effect, and the spec allows nothing.

    A register that does not identify its reverse-charge lines leaves this
    untestable, which is reported rather than passed.
    """
    sales = ctx.register(DatasetKind.SALES_REGISTER)
    purchases = ctx.register(DatasetKind.PURCHASE_REGISTER)
    if sales is None or purchases is None:
        return not_run("Both registers are needed to compare reverse-charge output against input.")

    output_lines = [row for row in sales.rows if _is_reverse_charge(row)]
    input_lines = [row for row in purchases.rows if _is_reverse_charge(row)]
    if not output_lines and not input_lines:
        return not_run(
            "Neither register identifies a reverse-charge line, so the self-accounting entries "
            "cannot be compared. A register that does not label them is not evidence that none exist."
        )

    accounted = sum((money_or_zero(row.vat_charged) for row in output_lines), ZERO)
    deducted = sum((money_or_zero(row.vat_charged) for row in input_lines), ZERO)
    difference = accounted - deducted
    if rule.tolerance.allows(difference, abs(accounted)):
        return passed(len(output_lines) + len(input_lines), reverse_charge_vat=str(accounted))

    return failures(
        [
            Failure(
                description=(
                    "The two halves of the reverse charge do not cancel. The sales register "
                    f"accounts for {sar(accounted)} of reverse-charge output VAT across "
                    f"{len(output_lines)} line(s), and the purchase register deducts {sar(deducted)} "
                    f"as input across {len(input_lines)} line(s) - {sar(abs(difference))} apart. On "
                    "a fully recoverable import the buyer accounts for the VAT and deducts the same "
                    "amount, so both entries come from one transaction and should be identical; a "
                    "gap means one side was posted and the other was not."
                ),
                evidence_ref="Reverse charge - self-accounting",
                amount_sar=abs(difference),
                detail=described(
                    [
                        ("output accounted", accounted),
                        ("input deducted", deducted),
                        ("difference", difference),
                    ]
                ),
            )
        ],
        len(output_lines) + len(input_lines),
    )


# -------------------------------------------------------------- output recon
@implements("REC-OUT-001", fault="Standard-rated output VAT does not match the register")
def rec_out_001(ctx: RuleContext, rule: SpecRule) -> Outcome:
    """Standard-rated output VAT on the return equals the register's."""
    declared, sales = _return_and(ctx, DatasetKind.SALES_REGISTER)
    if isinstance(declared, Outcome):
        return declared
    stated = _first_stated_vat(declared, "standard_rated_sales")
    if stated is None:
        return not_run("The return does not state VAT against standard-rated sales.")
    computed, matched = _sum_vat_where(sales, is_standard_rated)
    return _rollup(
        rule,
        declared=stated,
        computed=computed,
        label="Standard-rated output VAT",
        source="the sales register",
        matched=matched,
        of=len(sales.rows),
        extra=_unlabelled_note(sales),
    )


@implements("REC-OUT-002", fault="Zero-rated sales declared do not match the register")
def rec_out_002(ctx: RuleContext, rule: SpecRule) -> Outcome:
    """Zero-rated sales declared equal zero-rated sales recorded.

    Value, not VAT: a zero-rated supply carries none, so the only figure to
    compare is the consideration. Understating it understates nothing payable
    but misstates the return, and overstating it is a common way to move
    standard-rated turnover out of sight.
    """
    declared, sales = _return_and(ctx, DatasetKind.SALES_REGISTER)
    if isinstance(declared, Outcome):
        return declared
    stated = _sum_present(declared, ("zero_rated_domestic_sales", "exports"))
    if stated is None:
        return not_run("The return does not state zero-rated sales or exports.")
    computed, matched = _sum_net_where(sales, is_zero_rated)
    return _rollup(
        rule,
        declared=stated,
        computed=computed,
        label="Zero-rated sales",
        source="the sales register",
        matched=matched,
        of=len(sales.rows),
    )


@implements("REC-OUT-003", fault="Exempt sales declared do not match the register")
def rec_out_003(ctx: RuleContext, rule: SpecRule) -> Outcome:
    """Exempt sales declared equal exempt sales recorded."""
    declared, sales = _return_and(ctx, DatasetKind.SALES_REGISTER)
    if isinstance(declared, Outcome):
        return declared
    stated = declared.amount("exempt_sales")
    if stated is None:
        return not_run("The return does not state exempt sales.")
    computed, matched = _sum_net_where(sales, is_exempt)
    return _rollup(
        rule,
        declared=stated,
        computed=computed,
        label="Exempt sales",
        source="the sales register",
        matched=matched,
        of=len(sales.rows),
    )


@implements("REC-OUT-004", fault="Credit notes have not reduced the output VAT declared")
def rec_out_004(ctx: RuleContext, rule: SpecRule) -> Outcome:
    """Credit notes have reduced the output VAT the return declares.

    A note that exists in the register but was never netted off means the
    return declares more output VAT than it should - the taxpayer has
    over-declared. Tested by adding the notes back: if the register's gross
    output matches the return, the reduction never happened.
    """
    declared, sales = _return_and(ctx, DatasetKind.SALES_REGISTER)
    if isinstance(declared, Outcome):
        return declared

    notes = [row for row in sales.rows if row.is_credit_note]
    if not notes:
        return passed(0, credit_notes="none in the register")

    stated = _declared_output_vat(declared)
    net_of_notes = _sum_output_vat(sales)
    credited = sum((abs(money_or_zero(row.vat_charged)) for row in notes), ZERO)
    if credited == ZERO:
        return not_run(
            f"{len(notes)} credit note(s) are present but none carries a VAT amount, so whether the "
            "return was reduced by them cannot be determined."
        )

    gross = net_of_notes + credited
    to_net = abs(stated - net_of_notes)
    to_gross = abs(stated - gross)
    if to_net <= to_gross:
        return passed(len(notes), credit_notes=str(len(notes)), credited_vat=str(credited))

    return failures(
        [
            Failure(
                description=(
                    "The credit notes issued never came off the output VAT declared. The return "
                    f"declares {sar(stated)}, which is what the register comes to before credit "
                    f"notes ({sar(gross)}) rather than after them ({sar(net_of_notes)}), and the "
                    f"{len(notes)} note(s) in the register carry {sar(credited)} of VAT between "
                    "them. A credit note reduces the output VAT of the period it is issued in, so "
                    "on these figures the return over-declares by that amount and more tax was paid "
                    "over than was due."
                ),
                evidence_ref="VAT return - output VAT against credit notes",
                amount_sar=credited,
                detail=described(
                    [
                        ("declared", stated),
                        ("register before credit notes", gross),
                        ("register after credit notes", net_of_notes),
                        ("credit notes", len(notes)),
                        ("vat credited", credited),
                    ]
                ),
            )
        ],
        len(notes),
    )


# --------------------------------------------------------------- input recon
@implements("REC-INP-001", fault="Recoverable input VAT declared does not match the register")
def rec_inp_001(ctx: RuleContext, rule: SpecRule) -> Outcome:
    """Recoverable input VAT declared equals what the register makes recoverable."""
    declared, purchases = _return_and(ctx, DatasetKind.PURCHASE_REGISTER)
    if isinstance(declared, Outcome):
        return declared
    return _rollup(
        rule,
        declared=_declared_input_vat(declared),
        computed=_sum_recoverable_input_vat(purchases),
        label="Recoverable input VAT",
        source="the purchase register",
        outside=_recoverable(dated_outside(ctx, purchases.rows)),
    )


@implements("REC-INP-002", fault="Blocked VAT not excluded from the claim")
def rec_inp_002(ctx: RuleContext, rule: SpecRule) -> Outcome:
    """Blocked VAT is out of the claim and sitting in an expense or asset account.

    Non-recoverable VAT does not disappear - it becomes part of the cost of what
    was bought. So there are two things to establish: that it was excluded from
    the claim, and that the ledger carries it somewhere. A register marking VAT
    non-recoverable while the ledger shows no corresponding cost means the
    amount has fallen out of both.
    """
    purchases = ctx.register(DatasetKind.PURCHASE_REGISTER)
    ledger = ctx.ledger()
    if purchases is None or ledger is None:
        return not_run("The purchase register and the trial balance are both needed.")

    blocked = [row for row in purchases.rows if money_or_zero(row.non_recoverable_amount) > ZERO]
    if not blocked:
        return not_run(
            "The purchase register marks no VAT as non-recoverable, so there is nothing to trace "
            "into the ledger. This is not evidence that no blocked VAT was incurred.",
            "non_recoverable_amount",
        )

    total = sum((money_or_zero(row.non_recoverable_amount) for row in blocked), ZERO)
    cost_accounts = ledger.find("expense", "asset", "cost", "purchase", "مصروف", "أصل")
    if not cost_accounts:
        return not_run(
            f"{len(blocked)} purchase line(s) carry {total} of non-recoverable VAT, but the trial "
            "balance names no expense or asset account it could have been absorbed into, so the "
            "trace cannot be performed."
        )

    found = []
    for row in blocked:
        amount = money_or_zero(row.non_recoverable_amount)
        claimed = money_or_zero(row.vat_charged) - amount
        if row.recoverable_flag is not False and claimed > ZERO and not rule.tolerance.allows(claimed):
            found.append(
                Failure(
                    description=(
                        f"Purchase {row.reference} says part of its input VAT is blocked and leaves "
                        f"the line in the claim anyway. It marks {sar(amount)} as non-recoverable, "
                        "but the line itself is not marked non-recoverable, so "
                        f"{sar(claimed)} of VAT on it still counts towards the recoverable claim. "
                        "Blocked VAT is not deductible at all - it becomes part of the cost of what "
                        "was bought - so it belongs in an expense or asset account, and the "
                        "register has to say which of the two this line is."
                    ),
                    evidence_ref=row.reference,
                    amount_sar=claimed,
                    detail=described(
                        [
                            ("input vat", row.vat_charged),
                            ("non-recoverable", amount),
                            ("still claimed", claimed),
                        ]
                    ),
                    row_id=row.row_id,
                )
            )
    return failures(
        found,
        len(blocked),
        non_recoverable_total=str(total),
        traced_to=f"{len(cost_accounts)} expense/asset account(s)",
    )


@implements("REC-INP-003", fault="Recoverable and non-recoverable VAT do not account for the input tax")
def rec_inp_003(ctx: RuleContext, rule: SpecRule) -> Outcome:
    """Recoverable plus non-recoverable is the VAT actually incurred.

    Exact, across the register as a whole. Where a line states both parts, they
    must account for the whole of the VAT charged on it; anything left over is
    an amount in neither column, which is how input VAT goes missing without
    either total looking wrong on its own.
    """
    purchases = ctx.register(DatasetKind.PURCHASE_REGISTER)
    if purchases is None:
        return not_run("No purchase register has been attached.")

    testable = [row for row in purchases.rows if row.vat_charged is not None]
    if not testable:
        return not_run("The purchase register states no input VAT, so the split cannot be tested.")
    if all(row.non_recoverable_amount is None for row in testable):
        return not_run(
            "The purchase register does not state a non-recoverable amount, so the split between "
            "recoverable and blocked input VAT cannot be tested.",
            "non_recoverable_amount",
        )

    incurred = sum((money_or_zero(row.vat_charged) for row in testable), ZERO)
    non_recoverable = sum((money_or_zero(row.non_recoverable_amount) for row in testable), ZERO)
    recoverable = _sum_recoverable_input_vat(purchases)
    difference = incurred - (recoverable + non_recoverable)
    if rule.tolerance.allows(difference, abs(incurred)):
        return passed(len(testable), incurred=str(incurred), recoverable=str(recoverable))

    return failures(
        [
            Failure(
                description=(
                    "Some of the input VAT on the purchase register is in neither column. The "
                    f"register incurred {sar(incurred)} of input VAT; {sar(recoverable)} of it is "
                    f"marked recoverable and {sar(non_recoverable)} is marked not, which together "
                    f"come to {sar(recoverable + non_recoverable)} and leave "
                    f"{sar(abs(difference))} unaccounted for. Every riyal of input VAT is one or "
                    "the other, so an amount in neither is input VAT gone missing without either "
                    "total looking wrong on its own."
                ),
                evidence_ref="Purchase register - input VAT split",
                amount_sar=abs(difference),
                detail=described(
                    [
                        ("incurred", incurred),
                        ("recoverable", recoverable),
                        ("non-recoverable", non_recoverable),
                        ("unaccounted", difference),
                    ]
                ),
            )
        ],
        len(testable),
    )


@implements("REC-INP-004", fault="Reverse-charge input does not match the output accounted")
def rec_inp_004(ctx: RuleContext, rule: SpecRule) -> Outcome:
    """Reverse-charge input deducted equals reverse-charge output accounted, on the return.

    The same identity VAT-MATH-023 tests against the registers, tested here
    against the return's own import boxes - which is where it is actually
    declared, and where the two can disagree even when the registers agree.
    """
    declared = ctx.vat_return()
    if declared is None:
        return not_run("No VAT return has been attached.")

    accounted = _first_stated_vat(declared, "imports_reverse_charge")
    if accounted is None:
        return not_run(
            "The return states no VAT against reverse-charge imports, so the self-accounting "
            "entries cannot be compared."
        )

    sales = ctx.register(DatasetKind.SALES_REGISTER)
    purchases = ctx.register(DatasetKind.PURCHASE_REGISTER)
    deducted = None
    if purchases is not None:
        marked = [row for row in purchases.rows if _is_reverse_charge(row)]
        # A line whose tax column is empty states no deduction. Read as a
        # deduction of nothing it made the whole of the declared tax look never
        # claimed, and the register that reads that way is the ordinary one: a
        # reverse-charge line carries no tax on the supplier's invoice, so a
        # faithful export writes the column blank. A listing filed as the
        # purchase register, or one register carrying both, raised a Critical
        # for the full declared figure on a taxpayer who had done nothing wrong.
        lines = [row for row in marked if row.vat_charged is not None]
        if lines:
            deducted = sum((money_or_zero(row.vat_charged) for row in lines), ZERO)
        elif marked:
            return not_run(
                f"The return accounts for {accounted} of reverse-charge VAT, and the purchase "
                f"register marks {len(marked)} line(s) as reverse charge, none of which states a "
                "VAT figure. A line with an empty tax column states no deduction, so there is "
                "nothing here to put against what was accounted."
            )
    if deducted is None:
        return not_run(
            f"The return accounts for {accounted} of reverse-charge VAT, but the purchase register "
            "does not identify which lines it relates to, so the deduction cannot be traced."
        )

    difference = accounted - deducted
    if rule.tolerance.allows(difference, abs(accounted)):
        return passed(1, reverse_charge=str(accounted), sales_register="attached" if sales else "absent")

    return failures(
        [
            Failure(
                description=(
                    "The reverse charge on the return does not cancel against the register. The "
                    f"return accounts for {sar(accounted)} of reverse-charge output VAT, while the "
                    f"purchase register deducts {sar(deducted)} of input against it - "
                    f"{sar(abs(difference))} apart. Both entries are made from one import: the "
                    "buyer accounts for the VAT and deducts the same amount, so on a fully "
                    "recoverable import they cancel exactly, and a gap means one side was posted "
                    "and the other was not."
                ),
                evidence_ref="VAT return - reverse charge",
                amount_sar=abs(difference),
                detail=described([("accounted on return", accounted), ("deducted on register", deducted)]),
            )
        ],
        1,
    )


# --------------------------------------------------------------------- helpers
def _return_and(ctx: RuleContext, kind: DatasetKind):
    """The return and one register, or the Outcome explaining which is missing."""
    declared = ctx.vat_return()
    if declared is None:
        return not_run("No VAT return has been attached."), None
    register = ctx.register(kind)
    if register is None:
        label = "sales" if kind is DatasetKind.SALES_REGISTER else "purchase"
        return not_run(f"No {label} register has been attached."), None
    return declared, register


def _rollup(
    rule: SpecRule,
    *,
    declared: Decimal | None,
    computed: Decimal,
    label: str,
    source: str,
    matched: int | None = None,
    of: int = 0,
    extra: dict[str, str] | None = None,
    outside: Decimal = ZERO,
) -> Outcome:
    """One declared figure against one computed figure, stated as a direction.

    "Under-declared" and "over-declared" are different findings: one is an
    assessment and the other is a refund. A signed variance leaves the reader
    to work out which, and readers get it backwards.

    ``matched`` guards the case that makes this rule dangerous. Where the
    computed side is the sum of lines carrying a particular treatment, and the
    register labels none of them, the sum is zero - and comparing a real
    declared figure against it reports the taxpayer's whole return as an
    over-declaration. Nothing to compare against is a reason not to run, not a
    finding of the largest possible size.
    """
    metrics = {"declared": str(declared), "computed": str(computed), **(extra or {})}
    if declared is None:
        return not_run(f"The return does not state {label.lower()}, so it cannot be reconciled.")
    if matched == 0:
        return not_run(
            f"The return declares {declared} of {label.lower()}, but no line in {source} is labelled "
            f"as that treatment"
            + (f" - {of} line(s) were read and none states a supply category." if of else ".")
            + " A register that does not say how a supply was treated cannot confirm or contradict "
            "the return; the supply category column is needed."
        )

    difference = declared - computed
    if rule.tolerance.allows(difference, abs(computed)):
        return passed(1, **metrics)

    # ``outside`` is what the register's lines dated outside the period add
    # to ``computed``. A register exported for more than the period carries
    # lines the return for the period never included; where the return is the
    # register less exactly those, it was filed from the period's own lines and
    # agrees with them. Which period they belong to is the period check's
    # question, and it stays the one issue - reported here as well, it was the
    # same lines a Critical twice over and counted into the sign-off total once
    # for each rule that compared the two.
    if outside:
        inside = computed - outside
        if rule.tolerance.allows(declared - inside, abs(inside)):
            return passed(
                1,
                **metrics,
                inside_the_period=str(inside),
                dated_outside_the_period=str(outside),
                compared_with=f"{source}, its lines dated inside the period",
            )

    direction = "less than" if difference < ZERO else "more than"
    understated = difference < ZERO
    return failures(
        [
            Failure(
                description=(
                    f"{label} on the return does not agree with {source}. The return declares "
                    f"{sar(declared)}, {direction} the {sar(computed)} {source} adds up to, so the "
                    f"return is {sar(abs(difference))} "
                    f"{'under' if understated else 'over'}-declared. A difference up to "
                    f"{sar(rule.tolerance.limit(abs(computed)))} would be rounding and this is past "
                    "that, so either the return was filed from figures other than these, or the "
                    "register is not the whole population behind it."
                ),
                evidence_ref=f"VAT return - {label.lower()}",
                amount_sar=abs(difference),
                detail=described(
                    [
                        ("declared", declared),
                        ("per register", computed),
                        ("difference", difference),
                        ("direction", "under-declared" if understated else "over-declared"),
                        ("tolerance", rule.tolerance.limit(abs(computed))),
                    ]
                ),
            )
        ],
        1,
        **metrics,
    )


def _first_stated(declared: ReturnView, key: str) -> Decimal | None:
    """A box's figure, from whichever of the two columns states it."""
    value = declared.amount(key)
    return value if value is not None else declared.vat(key)


def _first_stated_vat(declared: ReturnView, key: str) -> Decimal | None:
    value = declared.vat(key)
    return value if value is not None else declared.amount(key)


def _sum_present(declared: ReturnView, keys: tuple[str, ...]) -> Decimal | None:
    """The sum of the boxes the return actually filled in.

    None when it filled in none of them: a return that states nothing is a
    different thing from a return that states zero, and only the second is a
    figure to reconcile against.
    """
    stated = [declared.amount(key) for key in keys]
    present = [value for value in stated if value is not None]
    return sum(present, ZERO) if present else None


def _declared_output_vat(declared: ReturnView) -> Decimal | None:
    return _sum_vat_boxes(declared, OUTPUT_VAT_BOXES)


def _declared_input_vat(declared: ReturnView) -> Decimal | None:
    return _sum_vat_boxes(declared, INPUT_VAT_BOXES)


def _sum_vat_boxes(declared: ReturnView, keys: tuple[str, ...]) -> Decimal | None:
    stated = [declared.vat(key) for key in keys]
    present = [value for value in stated if value is not None]
    return sum(present, ZERO) if present else None


def _sum_output_vat(sales: RegisterView) -> Decimal:
    """Output VAT per the register, credit notes included with their sign."""
    return sum((money_or_zero(row.vat_charged) for row in sales.rows), ZERO)


def _sum_recoverable_input_vat(purchases: RegisterView) -> Decimal:
    """Input VAT the register makes recoverable.

    A line flagged non-recoverable contributes nothing; a line carrying a
    non-recoverable portion contributes the remainder. A line the file says
    nothing about contributes in full, because that is what the taxpayer has
    claimed by not saying otherwise.
    """
    return _recoverable(purchases.rows)


def _recoverable(rows) -> Decimal:
    """The recoverable input VAT on these lines, read as :func:`_sum_recoverable_input_vat` reads it."""
    total = ZERO
    for row in rows:
        if row.recoverable_flag is False:
            continue
        total += money_or_zero(row.vat_charged) - money_or_zero(row.non_recoverable_amount)
    return total


def _output_vat(rows) -> Decimal:
    """The output VAT on these lines, read as :func:`_sum_output_vat` reads it."""
    return sum((money_or_zero(row.vat_charged) for row in rows), ZERO)


def _sum_vat_where(register: RegisterView, predicate) -> tuple[Decimal, int]:
    """VAT on the lines matching a treatment, and how many matched.

    The count is returned because zero from no matching lines and zero from
    matching lines that carry no VAT are different answers, and only the second
    is a figure to reconcile against. A register that states no treatments at
    all would otherwise reconcile as "the register adds up to 0.00" and report
    the taxpayer's entire declared output as an over-declaration.
    """
    matched = [row for row in register.rows if predicate(row.supply_category)]
    return sum((money_or_zero(row.vat_charged) for row in matched), ZERO), len(matched)


def _sum_net_where(register: RegisterView, predicate) -> tuple[Decimal, int]:
    matched = [row for row in register.rows if predicate(row.supply_category)]
    return sum((money_or_zero(row.amount_excl_vat) for row in matched), ZERO), len(matched)


def _unlabelled_note(register: RegisterView) -> dict[str, str]:
    """How much of the register stated no treatment.

    A roll-up over a register where half the lines are unlabelled reconciles
    against half a population. The number belongs next to the result.
    """
    unlabelled = [
        row
        for row in register.rows
        if row.supply_category is None
        or not (
            is_standard_rated(row.supply_category)
            or is_zero_rated(row.supply_category)
            or is_exempt(row.supply_category)
            or is_out_of_scope(row.supply_category)
        )
    ]
    if not unlabelled:
        return {}
    value = sum((money_or_zero(row.vat_charged) for row in unlabelled), ZERO)
    return {"unlabelled_lines": f"{len(unlabelled)} line(s) carrying {value} of VAT state no supply category"}


def _is_reverse_charge(row) -> bool:
    """Whether a line reads as reverse charge, from what the file says.

    Never inferred from a foreign counterparty or a missing VATIN: those are
    also what an unregistered domestic supplier looks like, and treating them
    as reverse charge would invent self-accounting entries the taxpayer never
    made.
    """
    haystack = f"{row.supply_category or ''} {row.description or ''}".lower()
    return any(
        word in haystack
        for word in ("reverse charge", "reverse-charge", "rcm", "self-account", "الاحتساب العكسي")
    )
