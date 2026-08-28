"""Output and input VAT arithmetic - VAT-MATH-*.

Where the tax is actually computed, and so where a wrong figure costs money in
one direction or the other. Everything here is exact decimal arithmetic over the
lines the register states; nothing is inferred from a total.

The recurring judgement in this domain is what to do with a line whose treatment
nobody stated. Assuming standard rating would report every unlabelled row as an
exception; assuming it is fine would let a mis-rated supply through. So an
unstated treatment is neither - it is a line these rules pass over, and the
count of them is reported so an auditor can see how much of the register was
outside the check.
"""

from __future__ import annotations

from decimal import Decimal

from ...domain.money import quantise
from ...investigation.enums import DatasetKind
from ..engine import Failure, Outcome, failures, not_run
from ..registry import RegisterView, RuleContext
from ..rulebook import SpecRule, implements, standard_rate
from .support import (
    described,
    is_blocked_expense,
    is_exempt,
    is_standard_rated,
    is_zero_rated,
    money_or_zero,
)


@implements("VAT-MATH-001")
def vat_math_001(ctx: RuleContext, rule: SpecRule) -> Outcome:
    """Output VAT is the taxable consideration at the standard rate."""
    view = ctx.register(DatasetKind.SALES_REGISTER)
    if view is None:
        return not_run("No sales register has been attached.")
    return _rate_check(view, rule, "output")


@implements("VAT-MATH-002")
def vat_math_002(ctx: RuleContext, rule: SpecRule) -> Outcome:
    """Gross equals net plus VAT on the sales register.

    The same arithmetic DATA-014 applies across both registers, asked here of
    the sales side alone because the spec asks it twice - once as a data-quality
    check and once as an output-VAT check, with different severities. Reported
    separately so the exception log shows what each domain found.
    """
    view = ctx.register(DatasetKind.SALES_REGISTER)
    if view is None:
        return not_run("No sales register has been attached.")

    found = []
    evaluated = 0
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
                    f"Invoice {row.reference}: {row.amount_excl_vat} net plus {row.vat_charged} "
                    f"VAT is {row.amount_excl_vat + row.vat_charged}, but the total reads "
                    f"{row.total_incl_vat}."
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
            )
        )
    return failures(found, evaluated)


@implements("VAT-MATH-003")
def vat_math_003(ctx: RuleContext, rule: SpecRule) -> Outcome:
    """A zero-rated line carries no output VAT and names a valid category."""
    view = ctx.register(DatasetKind.SALES_REGISTER)
    if view is None:
        return not_run("No sales register has been attached.")

    found = []
    evaluated = 0
    for row in view.rows:
        if not is_zero_rated(row.supply_category):
            continue
        evaluated += 1
        charged = money_or_zero(row.vat_charged)
        if rule.tolerance.allows(charged):
            continue
        found.append(
            Failure(
                description=(
                    f"Invoice {row.reference} is zero rated as '{row.supply_category}' "
                    f"but carries {charged} of output VAT."
                ),
                evidence_ref=row.reference,
                amount_sar=abs(charged),
                detail=described([("category", row.supply_category), ("vat charged", charged)]),
                row_id=row.row_id,
            )
        )
    return failures(found, evaluated)


@implements("VAT-MATH-004")
def vat_math_004(ctx: RuleContext, rule: SpecRule) -> Outcome:
    """An exempt supply carries nil output VAT."""
    view = ctx.register(DatasetKind.SALES_REGISTER)
    if view is None:
        return not_run("No sales register has been attached.")

    found = []
    evaluated = 0
    for row in view.rows:
        if not is_exempt(row.supply_category):
            continue
        evaluated += 1
        charged = money_or_zero(row.vat_charged)
        if rule.tolerance.allows(charged):
            continue
        found.append(
            Failure(
                description=(
                    f"Invoice {row.reference} is exempt as '{row.supply_category}' "
                    f"but carries {charged} of output VAT."
                ),
                evidence_ref=row.reference,
                amount_sar=abs(charged),
                detail=described([("category", row.supply_category), ("vat charged", charged)]),
                row_id=row.row_id,
            )
        )
    return failures(found, evaluated)


@implements("VAT-MATH-010")
def vat_math_010(ctx: RuleContext, rule: SpecRule) -> Outcome:
    """Input VAT is the taxable consideration at the standard rate."""
    view = ctx.register(DatasetKind.PURCHASE_REGISTER)
    if view is None:
        return not_run("No purchase register has been attached.")
    return _rate_check(view, rule, "input")


@implements("VAT-MATH-011")
def vat_math_011(ctx: RuleContext, rule: SpecRule) -> Outcome:
    """No recoverable VAT on a blocked or exempt-supply purchase.

    Two shapes of the same claim. A purchase the regulations block - hospitality,
    entertainment, a private motor vehicle - and a purchase made to produce an
    exempt supply are both non-recoverable, and both appear as input VAT on a
    register that did not separate them.
    """
    view = ctx.register(DatasetKind.PURCHASE_REGISTER)
    if view is None:
        return not_run("No purchase register has been attached.")

    found = []
    evaluated = 0
    unclassified = 0
    for row in view.rows:
        blocked = is_blocked_expense(row.description, row.supply_category)
        exempt = is_exempt(row.supply_category)
        if not blocked and not exempt:
            # Neither recognised as blocked nor stated as exempt. The matcher
            # is a closed vocabulary and this register may simply not be
            # written in it, so the count is reported rather than read as a
            # clean result - an incompleteness that is visible is a limitation
            # an auditor can act on; a silent one is a false pass.
            unclassified += 1
            continue
        evaluated += 1

        # A line the taxpayer already flagged as non-recoverable is correct
        # treatment, not an exception - that is exactly what the flag is for.
        if row.recoverable_flag is False:
            continue
        claimed = money_or_zero(row.vat_charged) - money_or_zero(row.non_recoverable_amount)
        if rule.tolerance.allows(claimed):
            continue

        reason = "a blocked expense" if blocked else "an exempt supply"
        found.append(
            Failure(
                description=(
                    f"Purchase {row.reference} reads as {reason} "
                    f"('{row.description or row.supply_category}') but {claimed} of input VAT "
                    "appears recoverable."
                ),
                evidence_ref=row.reference,
                amount_sar=abs(claimed),
                detail=described(
                    [
                        ("input vat", row.vat_charged),
                        ("marked non-recoverable", row.non_recoverable_amount),
                        ("still claimed", claimed),
                        ("description", row.description),
                    ]
                ),
                row_id=row.row_id,
            )
        )

    metrics = {}
    if unclassified:
        metrics["not_classified"] = (
            f"{unclassified} of {len(view.rows)} purchase line(s) were not recognised as blocked "
            "or stated as exempt. Recovery on them has not been tested either way - the matcher "
            "reads a fixed vocabulary and cannot judge a description outside it."
        )
    return failures(found, evaluated, **metrics)


@implements("VAT-MATH-012")
def vat_math_012(ctx: RuleContext, rule: SpecRule) -> Outcome:
    """Input VAT is claimed only where the supplier's VATIN is present and valid.

    Deduction rests on holding a valid tax invoice, and a tax invoice names the
    supplier's registration. A claim against a supplier the register cannot
    identify is a claim with nothing behind it.
    """
    from .support import vatin_valid

    view = ctx.register(DatasetKind.PURCHASE_REGISTER)
    if view is None:
        return not_run("No purchase register has been attached.")

    found = []
    evaluated = 0
    for row in view.rows:
        claimed = money_or_zero(row.vat_charged)
        if claimed == 0:
            continue
        if row.recoverable_flag is False:
            continue
        evaluated += 1
        if vatin_valid(row.counterparty_tax_id):
            continue

        stated = row.counterparty_tax_id
        problem = "names no supplier VAT number" if not stated else f"gives '{stated}', which is not valid"
        found.append(
            Failure(
                description=(f"Purchase {row.reference} claims {claimed} of input VAT but {problem}."),
                evidence_ref=row.reference,
                amount_sar=claimed,
                detail=described(
                    [
                        ("input vat", claimed),
                        ("supplier vatin", stated or "absent"),
                        ("supplier", row.counterparty_name),
                    ]
                ),
                row_id=row.row_id,
            )
        )
    return failures(found, evaluated)


@implements("VAT-MATH-013")
def vat_math_013(ctx: RuleContext, rule: SpecRule) -> Outcome:
    """The recoverable and non-recoverable portions account for the input VAT.

    Where the register states both, they must add up to what was incurred. A
    line where they do not is either a claim for more than was charged or an
    amount that has fallen out of both columns.
    """
    view = ctx.register(DatasetKind.PURCHASE_REGISTER)
    if view is None:
        return not_run("No purchase register has been attached.")
    if all(row.non_recoverable_amount is None for row in view.rows):
        return not_run(
            "The purchase register does not state a non-recoverable amount, so the split "
            "between recoverable and blocked input VAT cannot be tested."
        )

    found = []
    evaluated = 0
    for row in view.rows:
        if row.vat_charged is None or row.non_recoverable_amount is None:
            continue
        evaluated += 1
        if row.non_recoverable_amount <= row.vat_charged:
            continue
        excess = row.non_recoverable_amount - row.vat_charged
        found.append(
            Failure(
                description=(
                    f"Purchase {row.reference} marks {row.non_recoverable_amount} as "
                    f"non-recoverable against only {row.vat_charged} of input VAT."
                ),
                evidence_ref=row.reference,
                amount_sar=excess,
                detail=described(
                    [
                        ("input vat", row.vat_charged),
                        ("non-recoverable", row.non_recoverable_amount),
                        ("excess", excess),
                    ]
                ),
                row_id=row.row_id,
            )
        )
    return failures(found, evaluated)


# --------------------------------------------------------------------- helpers
def _rate_check(view: RegisterView, rule: SpecRule, direction: str) -> Outcome:
    """Standard-rated lines carry the standard rate on their taxable amount.

    Only lines the file labelled standard rated. A register that states no
    treatment at all leaves nothing to check here, and the number of lines that
    fell outside the check is reported rather than passed over - "0 exceptions
    from 0 rows examined" is not a clean result.
    """
    expected = standard_rate()
    found = []
    evaluated = 0
    unlabelled = 0

    for row in view.rows:
        if row.amount_excl_vat is None or row.vat_charged is None:
            continue
        if not is_standard_rated(row.supply_category):
            if row.supply_category is None:
                unlabelled += 1
            continue

        evaluated += 1
        computed = quantise(row.amount_excl_vat * expected)
        difference = row.vat_charged - computed
        if rule.tolerance.allows(difference):
            continue
        found.append(
            Failure(
                description=(
                    f"{row.reference}: {direction} VAT of {row.vat_charged} against a taxable "
                    f"amount of {row.amount_excl_vat}, where {expected * Decimal('100')}% "
                    f"gives {computed}."
                ),
                evidence_ref=row.reference,
                amount_sar=abs(difference),
                detail=described(
                    [
                        ("taxable", row.amount_excl_vat),
                        ("charged", row.vat_charged),
                        ("expected", computed),
                        ("difference", difference),
                    ]
                ),
                row_id=row.row_id,
            )
        )

    metrics = {"expected_rate": str(expected)}
    if unlabelled:
        metrics["not_examined"] = (
            f"{unlabelled} line(s) state no supply category, so their rate was not tested"
        )
    return failures(found, evaluated, **metrics)
