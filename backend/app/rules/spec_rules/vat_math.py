"""Output and input VAT arithmetic - VAT-MATH-*.

Where the tax is actually computed, and so where a wrong figure costs money in
one direction or the other. Everything here is exact decimal arithmetic over the
lines the register states; nothing is inferred from a total.

The recurring judgement in this domain is what to do with a line whose treatment
nobody stated. Assuming standard rating would report every unlabelled row as an
exception; assuming it is fine would let a mis-rated supply through; passing
over it entirely means a register with no treatment column is never checked at
all, which is the weakest of the three and was what these rules used to do.

So an unstated treatment is tested against what the law leaves open rather than
against a guess. A supply is standard rated, zero rated, exempt or outside the
scope, and only the first carries VAT - so a line stating a taxable amount and
the VAT on it agrees with the standard rate, or with nil, or with neither, and
only the last is reported. The finding says the rate is unaccounted for and
stops there: one row aggregating two supplies produces the same arithmetic as an
error, and which it is belongs to the investigation.
"""

from __future__ import annotations

from decimal import Decimal

from ...domain.money import quantise
from ...investigation.enums import DatasetKind, Severity
from ...investigation.questions import DEDUCTIBILITY_QUESTION_KEY
from ..engine import Failure, Outcome, failures, not_run
from ..registry import RegisterView, RuleContext
from ..rulebook import SpecRule, implements, standard_rate
from .support import (
    consistent_rate,
    described,
    is_blocked_expense,
    is_exempt,
    is_standard_rated,
    is_zero_rated,
    lawful_rates,
    money_or_zero,
    sar,
)


@implements("VAT-MATH-001", fault="Output VAT is not the standard rate on the consideration")
def vat_math_001(ctx: RuleContext, rule: SpecRule) -> Outcome:
    """Output VAT is the taxable consideration at the standard rate."""
    view = ctx.register(DatasetKind.SALES_REGISTER)
    if view is None:
        return not_run("No sales register has been attached.")
    return _rate_check(view, rule, "output")


@implements("VAT-MATH-002", fault="Gross does not equal net plus VAT")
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
                    f"Invoice {row.reference} does not add up. The line shows "
                    f"{sar(row.amount_excl_vat)} before VAT and {sar(row.vat_charged)} of VAT, "
                    f"which come to {sar(row.amount_excl_vat + row.vat_charged)}, but the total "
                    f"on the line reads {sar(row.total_incl_vat)}, which is "
                    f"{sar(abs(difference))} more than the parts. One of the three figures on "
                    "this line is wrong."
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


@implements("VAT-MATH-003", fault="Zero-rated line carrying output VAT")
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
                    f"Invoice {row.reference} is labelled '{row.supply_category}' in the register, "
                    f"which is a zero-rated supply, yet the line charges "
                    f"{sar(charged)} of VAT. A zero-rated supply carries no VAT, so either the "
                    "label is wrong or the VAT was charged in error."
                ),
                evidence_ref=row.reference,
                amount_sar=abs(charged),
                detail=described([("category", row.supply_category), ("vat charged", charged)]),
                row_id=row.row_id,
            )
        )
    return failures(found, evaluated)


@implements("VAT-MATH-004", fault="Exempt supply carrying output VAT")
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
                    f"Invoice {row.reference} is labelled '{row.supply_category}' in the register, "
                    f"which is an exempt supply, yet the line charges {sar(charged)} of VAT. An "
                    "exempt supply carries no VAT, so either the label is wrong or the VAT was "
                    "charged in error."
                ),
                evidence_ref=row.reference,
                amount_sar=abs(charged),
                detail=described([("category", row.supply_category), ("vat charged", charged)]),
                row_id=row.row_id,
            )
        )
    return failures(found, evaluated)


@implements("VAT-MATH-010", fault="Input VAT is not the standard rate on the consideration")
def vat_math_010(ctx: RuleContext, rule: SpecRule) -> Outcome:
    """Input VAT is the taxable consideration at the standard rate."""
    view = ctx.register(DatasetKind.PURCHASE_REGISTER)
    if view is None:
        return not_run("No purchase register has been attached.")
    return _rate_check(view, rule, "input")


def _filed_as_exempt(ctx: RuleContext) -> set[int]:
    """Purchase register lines the taxpayer's own exempt listing carries as well.

    The listing asserts its treatment by being the listing it is, so a register
    line that is one of its purchases is a purchase the taxpayer filed as exempt
    whatever the register's own treatment column says. Found on the keys the
    overlap between the purchase files uses - the supplier with the invoice
    number, or with the date and the amount - and nothing nearer. By identity,
    because a line read from a file and not yet stored has no id to key on.
    """
    from ..overlap import overlap
    from ..populations import Treatment

    if ctx.register(DatasetKind.EXEMPT_PURCHASES) is None:
        return set()
    filed: set[int] = set()
    for purchase in overlap(ctx).found:
        if not any(seen.population.asserted_treatment is Treatment.EXEMPT for seen in purchase.sightings):
            continue
        for seen in purchase.sightings:
            if seen.population.dataset is DatasetKind.PURCHASE_REGISTER:
                filed.update(id(row) for row in seen.rows)
    return filed


@implements("VAT-MATH-011", fault="Recoverable VAT on a purchase the regulations may block")
def vat_math_011(ctx: RuleContext, rule: SpecRule) -> Outcome:
    """No recoverable VAT on a blocked or exempt-supply purchase.

    Two shapes of the same claim. A purchase the regulations block - hospitality,
    entertainment, a private motor vehicle - and a purchase made to produce an
    exempt supply are both non-recoverable, and both appear as input VAT on a
    register that did not separate them.

    What settles the first of those is a reading an auditor has confirmed, and
    the word list is only what answers where no reading has been given. This
    rule had the list alone, which made it the Critical half of a pair whose
    Medium half could be taught: an auditor could work through every
    description on the register, agree what each one was, and this check would
    still see none of it and go on declining. A closed vocabulary is a fast
    path, not an authority - and it is not even a reliable fast path in the
    language it is written for, since Arabic attaches its article to the front
    of the word and turns a listed term into an unlisted one.

    And an exemption can be stated somewhere other than the line. A taxpayer
    who files an exempt purchases listing has said of every purchase on it that
    it is exempt, so a register line that is one of those purchases is read as
    exempt from the listing - the claim this rule exists for, made on a purchase
    the taxpayer's own filing calls exempt.
    """
    view = ctx.register(DatasetKind.PURCHASE_REGISTER)
    if view is None:
        return not_run("No purchase register has been attached.")

    filed_as_exempt = _filed_as_exempt(ctx)
    found = []
    evaluated = 0
    unclassified = 0
    by_word = 0
    for row in view.rows:
        # The reading first, the list second, and a line nobody has spoken to
        # is counted rather than passed over. The same order the Medium check
        # on this question uses, so the two cannot disagree about one line.
        read = ctx.reading(DEDUCTIBILITY_QUESTION_KEY, row.description)
        settled = read is not None and not getattr(read, "is_unclear", True)
        if settled:
            blocked = bool(getattr(read, "engages", False))
            # Which reading, said exactly. A round the auditor told to proceed
            # on proposals is handed readings nobody has agreed, and a row that
            # claimed one had been "confirmed by an auditor" would be the
            # platform attributing its own answer to them.
            basis = (
                "a reading of the description confirmed by an auditor"
                if getattr(read, "confirmed", False)
                else "a reading of the description nobody has confirmed yet"
            )
        else:
            blocked = is_blocked_expense(row.description, row.supply_category)
            basis = "a term in this check's word list"
            by_word += blocked
        listed = id(row) in filed_as_exempt
        exempt = is_exempt(row.supply_category) or listed

        if not settled and not blocked and not exempt:
            # Nobody has read it, no listed term appears in it, and the file
            # states no treatment for it. The matcher is a closed vocabulary
            # and this register may simply not be written in it, so the count
            # is reported rather than read as a clean result - an
            # incompleteness that is visible is a limitation an auditor can act
            # on; a silent one is a false pass.
            unclassified += 1
            continue
        evaluated += 1
        if not blocked and not exempt:
            # Read, and read as something this rule does not reach. Tested.
            continue

        # A line the taxpayer already flagged as non-recoverable is correct
        # treatment, not an exception - that is exactly what the flag is for.
        if row.recoverable_flag is False:
            continue
        claimed = money_or_zero(row.vat_charged) - money_or_zero(row.non_recoverable_amount)
        if rule.tolerance.allows(claimed):
            continue

        # Exempt is a fact the file states - the line's treatment, or the
        # taxpayer's own exempt listing - and a claim against it is a figure
        # proved wrong: the Critical this rule is for. Blocked is not. What a
        # reading answers is the question "worth looking at" asks, whether the
        # restriction may reach what the line describes; whether it does turns
        # on what the purchase was for and on the exceptions to it, which no
        # description settles. Logged as the Critical it never was, it put
        # employee medical cover in front of an auditor as tax to reverse,
        # beside a reading that said only that it was worth a look. So that half
        # is re-cast one grade down, as a finding resting on a reading is held
        # (working rule 5): logged, priced, and a question rather than a wall.
        recast = blocked and not exempt
        if listed and not is_exempt(row.supply_category):
            description = (
                f"Purchase {row.reference} is on the taxpayer's exempt purchases listing as well, "
                f"which files it as exempt, yet the register line claims {sar(claimed)} of its VAT "
                "as recoverable. Either the listing holds a purchase it should not, or the VAT "
                "should not have been claimed."
            )
        elif recast:
            description = (
                f"Purchase {row.reference} is described as "
                f"'{row.description or row.supply_category}', which {basis} marks as a purchase "
                f"whose input VAT the regulations may restrict, and the line claims {sar(claimed)} "
                "of it as recoverable. Whether the restriction reaches it turns on what the "
                "purchase was for and on any exception that applies, which the description does "
                "not settle: a question to put to the taxpayer rather than a claim to reverse."
            )
        else:
            description = (
                f"Purchase {row.reference} is described as "
                f"'{row.description or row.supply_category}', which reads as an exempt supply. The "
                f"regulations block input VAT on these, but the line claims {sar(claimed)} "
                "as recoverable. Either the description does not match what was bought, or "
                "the VAT should not have been claimed."
            )
        found.append(
            Failure(
                description=description,
                severity=Severity.HIGH if recast else None,
                remediation=(
                    "Establish what the purchase was for and whether the restriction reaches it, "
                    "and reverse the claim only for what it does."
                    if recast
                    else ""
                ),
                evidence_ref=row.reference,
                amount_sar=abs(claimed),
                detail=described(
                    [
                        ("input vat", row.vat_charged),
                        ("marked non-recoverable", row.non_recoverable_amount),
                        ("still claimed", claimed),
                        ("description", row.description),
                        # Which of the two settled it, so an auditor reading the
                        # finding knows whether it rests on their own answer or
                        # on a word that happened to appear in the line.
                        (
                            "read from",
                            (
                                "the exempt purchases listing, which carries the same purchase"
                                if listed and not is_exempt(row.supply_category)
                                else "the stated treatment"
                            )
                            if exempt
                            else basis,
                        ),
                    ]
                ),
                row_id=row.row_id,
            )
        )

    metrics = {}
    if by_word:
        metrics["matched_by_word_list"] = str(by_word)
    if unclassified:
        metrics["not_classified"] = (
            f"{unclassified} of {len(view.rows)} purchase line(s) were not recognised as blocked "
            "or stated as exempt. Recovery on them has not been tested either way - the word list "
            "this check falls back on reads a fixed vocabulary and cannot judge a description "
            "outside it, and no reading has been confirmed for them on the purchases review."
        )
    return failures(found, evaluated, **metrics)


@implements("VAT-MATH-012", fault="Input VAT claimed without a valid supplier VAT number")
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
        # Said in full rather than as "which is not valid". The reader is being
        # asked to act on this line, and "gives '121212', which is not valid"
        # tells them neither what 121212 is nor what a valid one looks like -
        # so there is nothing in the sentence they can check against the
        # invoice in front of them.
        problem = (
            "but the register names no VAT number for the supplier"
            if not stated
            else (
                f"but the supplier's VAT number is shown as '{stated}'. A Saudi VAT "
                "registration number is 15 digits, beginning and ending with 3, so this is not "
                "one"
            )
        )
        found.append(
            Failure(
                description=(
                    f"Purchase {row.reference} from "
                    f"{row.counterparty_name or 'a supplier the register does not name'} claims "
                    f"{sar(claimed)} of input VAT, {problem}. Input VAT is deductible only on a "
                    "valid tax invoice, and a tax invoice must carry the supplier's registration "
                    "number, so as it stands this claim is not supported."
                ),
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


@implements("VAT-MATH-013", fault="Recoverable and non-recoverable portions do not account for the input tax")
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
            "between recoverable and blocked input VAT cannot be tested.",
            "non_recoverable_amount",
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
                    f"Purchase {row.reference} sets aside "
                    f"{sar(row.non_recoverable_amount)} as non-recoverable, but the line was only "
                    f"charged {sar(row.vat_charged)} of VAT in the first place - "
                    f"{sar(excess)} more is marked non-recoverable than exists. The two figures "
                    "cannot both be right."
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
    """Every line carries a rate the law allows, on the taxable amount stated.

    Two populations, tested differently, because the file gives different
    evidence about each.

    Where the file labels a line standard rated, the test is exact: the VAT is
    the taxable amount at the standard rate, and any difference beyond tolerance
    is that line's error.

    Where the file labels nothing, an earlier version of this check tested
    nothing at all - a register with no treatment column had every line pass out
    of the population, and the rule reported that it had not run. That was
    honest but weak, because a line still states a taxable amount and the VAT
    charged on it, and those two numbers confine it: a supply is standard rated,
    zero rated, exempt or outside the scope, and the last three carry no VAT. So
    an unlabelled line is tested against the rates the law leaves open, and only
    a line agreeing with none of them is reported.

    What that finding claims is deliberately narrow. A rate between the two is
    as consistent with one row aggregating a standard-rated and a zero-rated
    supply as with an error, so the line says the rate is unaccounted for and
    leaves what it means to the investigation. The tax is not asserted here.
    """
    expected = standard_rate()
    lawful = lawful_rates(expected)
    found = []
    evaluated = 0
    stated = 0
    derived = 0
    unusable = 0

    for row in view.rows:
        if row.amount_excl_vat is None or row.vat_charged is None:
            unusable += 1
            continue

        labelled = is_standard_rated(row.supply_category)
        if not labelled and row.supply_category is not None:
            # Labelled as something else - zero rated, exempt, out of scope.
            # Those treatments have their own rules and are not this one's.
            continue

        evaluated += 1
        if labelled:
            stated += 1
            computed = quantise(row.amount_excl_vat * expected)
            difference = row.vat_charged - computed
            if rule.tolerance.allows(difference):
                continue
            found.append(
                Failure(
                    description=(
                        f"Invoice {row.reference} does not carry the VAT its own stated rate "
                        f"produces. It charges {sar(row.vat_charged)} of {direction} VAT on "
                        f"{sar(row.amount_excl_vat)}, where the "
                        f"{expected * Decimal('100'):.0f}% rate the register states for this "
                        f"line gives {sar(computed)} - a difference of {sar(abs(difference))}."
                    ),
                    evidence_ref=row.reference,
                    amount_sar=abs(difference),
                    detail=described(
                        [
                            ("taxable", row.amount_excl_vat),
                            ("charged", row.vat_charged),
                            ("expected", computed),
                            ("difference", difference),
                            ("basis", "stated"),
                        ]
                    ),
                    row_id=row.row_id,
                )
            )
            continue

        derived += 1
        agrees = consistent_rate(row.amount_excl_vat, row.vat_charged, lawful, rule.tolerance.allows)
        if agrees is not None:
            continue
        at_standard = quantise(row.amount_excl_vat * expected)
        found.append(
            Failure(
                description=(
                    f"Invoice {row.reference} carries VAT at neither of the two rates it lawfully "
                    f"could. It charges {sar(row.vat_charged)} of {direction} VAT on "
                    f"{sar(row.amount_excl_vat)}. The register does not say how this supply was "
                    "treated, and a supply is standard rated, zero rated, exempt or outside the "
                    f"scope - so the VAT is either {sar(at_standard)} at the standard rate, or "
                    "nothing at all. It is neither, and nothing in the file says which it should "
                    "have been."
                ),
                evidence_ref=row.reference,
                amount_sar=abs(row.vat_charged - at_standard),
                detail=described(
                    [
                        ("taxable", row.amount_excl_vat),
                        ("charged", row.vat_charged),
                        ("at standard rate", at_standard),
                        ("difference from standard", row.vat_charged - at_standard),
                        ("basis", "derived"),
                    ]
                ),
                row_id=row.row_id,
            )
        )

    metrics = {"expected_rate": str(expected)}
    if stated:
        metrics["stated_treatment"] = f"{stated} line(s) tested against the treatment they state"
    if derived:
        metrics["derived_treatment"] = (
            f"{derived} line(s) state no treatment and were tested against the rates the law "
            f"allows, which the file cannot narrow further"
        )
    if unusable:
        metrics["not_examined"] = (
            f"{unusable} line(s) state no taxable amount or no VAT, so no rate could be tested"
        )
    return failures(found, evaluated, **metrics)
