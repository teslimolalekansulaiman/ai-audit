"""Lines invoiced in another currency, and the rate they were converted at.

A register exported from a system holding a foreign currency states each line
three times over: the amount in the currency it was invoiced in, the rate it
was converted at, and the amount in riyals. Two checks read them, and neither
needs anything the file does not carry except one rate the engine can state.

**The conversion holds.** The riyal figure is the foreign figure at the stated
rate. A line where it is not was either converted at a rate other than the one
it states or typed in twice from two sources, and either way the riyal figure
every other check reads is not the one the invoice supports. Reported as a
difference, never as tax: which of the three figures is wrong is not something
the arithmetic can say.

**The rate is the official one, where the engine holds one.** The riyal is
fixed to the dollar, so a dollar line converted at a bank's rate of the day
carries a riyal figure the fixed rate does not support - a project company
converted three invoices at 3.7514, 3.75211 and 3.75174 and claimed 3,937.50 of
input tax the rate did not give. For every other currency the official rate
moves and needs a published series the engine does not hold, so those lines are
counted as untested and named, not compared with a guess.
"""

from __future__ import annotations

from decimal import Decimal

from ..domain.exchange import LOCAL, currency_code, official_rate
from ..domain.money import ZERO, quantise
from ..investigation.enums import DatasetKind, RuleCategory, RuleStatus, Severity
from .registry import ExceptionRecord, RowView, RuleContext, RuleOutcome, RuleSpec, not_run, passed, rule

#: A stated rate within this of the official one is the official one written to
#: fewer or more places. Rates are quoted to four places; half a unit of the
#: fourth is the most a correctly copied 3.75 can differ by.
_RATE_TOLERANCE = Decimal("0.00005")


def _foreign(row: RowView) -> bool:
    code = currency_code(row.invoice_currency)
    return code is not None and code != LOCAL


def _rate(value: Decimal) -> str:
    """A rate as it was written, without the places storage pads it to.

    The column keeps six places, so a rate the file wrote as 3.7514 comes back
    as 3.751400 - which reads as a rate stated to six places, and the precision
    a rate was quoted to is part of what an auditor compares.
    """
    text = format(value, "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def _base_at(row: RowView, fixed: Decimal) -> dict[str, str]:
    """The line's value as invoiced, in riyals as stated, and at the official rate.

    Beside the tax because the rate moved both: what a line was converted at is
    read off the value first, and an auditor checking the tax figure starts
    from the base it was charged on. Only where the file states the amount
    before conversion - the riyal figure is never converted back to make one.
    """
    if row.foreign_net_amount is None:
        return {}
    return {
        "net_as_invoiced": str(row.foreign_net_amount),
        "net_stated_in_riyals": "not stated" if row.amount_excl_vat is None else str(row.amount_excl_vat),
        "net_at_the_official_rate": str(quantise(row.foreign_net_amount * fixed)),
    }


def _install(kind: DatasetKind, prefix: str, side: str, category: RuleCategory) -> None:
    requires = frozenset({kind})
    noun = f"{side} register"

    @rule(
        RuleSpec(
            f"{prefix}-FX-001",
            f"Foreign-currency {side} lines convert at the rate they state",
            category,
            requires,
            Severity.MEDIUM,
            "On every line stating an amount before conversion, a rate and a riyal amount, the "
            "riyal amount is the foreign amount at the stated rate - for the value and, where both "
            "are stated, for the tax.",
        )
    )
    def conversion(ctx: RuleContext) -> RuleOutcome:
        view = ctx.register(kind)
        if view is None:
            return not_run(f"No {noun} is attached to this case.")
        stated = [
            row
            for row in view.rows
            if row.exchange_rate is not None
            and row.foreign_net_amount is not None
            and row.amount_excl_vat is not None
        ]
        if not stated:
            missing = [
                field
                for field in ("exchange_rate", "foreign_net_amount")
                if field in (view.missing_fields or ()) or not any(getattr(r, field) for r in view.rows)
            ]
            return not_run(
                f"No line of this {noun} states an amount before conversion and the rate it was "
                f"converted at ({', '.join(missing) or 'not stated'}), so no conversion can be checked."
            )
        exceptions = []
        affected = ZERO
        for row in stated:
            rate = row.exchange_rate
            differences = {}
            net = quantise(row.foreign_net_amount * rate)
            if not ctx.tolerance.within_line(net - row.amount_excl_vat):
                differences["net"] = (net, row.amount_excl_vat)
            if row.foreign_vat is not None and row.vat_charged is not None:
                tax = quantise(row.foreign_vat * rate)
                if not ctx.tolerance.within_line(tax - row.vat_charged):
                    differences["vat"] = (tax, row.vat_charged)
            if not differences:
                continue
            affected += abs(row.amount_excl_vat)
            computed = {"currency": currency_code(row.invoice_currency) or "", "rate_stated": _rate(rate)}
            for label, (converted, riyals) in differences.items():
                # The amount as invoiced first: the three figures the check
                # set against each other are this, the rate, and the riyals.
                invoiced = row.foreign_net_amount if label == "net" else row.foreign_vat
                computed[f"{label}_as_invoiced"] = str(invoiced)
                computed[f"{label}_converted_at_the_stated_rate"] = str(converted)
                computed[f"{label}_stated_in_riyals"] = str(riyals)
                computed[f"{label}_difference"] = str(quantise(riyals - converted))
            exceptions.append(
                ExceptionRecord(
                    reference=row.reference,
                    computed=computed,
                    amount=row.amount_excl_vat,
                    row_id=row.row_id,
                    dataset_id=view.dataset_id,
                )
            )
        scope = {"lines_tested": str(len(stated)), "lines_held": str(len(view.rows))}
        if not exceptions:
            return passed(
                f"Every one of {len(stated)} line(s) stating a foreign amount and a rate converts to "
                "the riyal figure it states.",
                evaluated=len(stated),
                **scope,
            )
        return RuleOutcome(
            RuleStatus.EXCEPTION,
            f"{len(exceptions)} of {len(stated)} line(s) state a riyal figure their own foreign "
            "amount and rate do not give. Which of the three is wrong the arithmetic cannot say.",
            records_evaluated=len(stated),
            exceptions=exceptions,
            amount_affected=quantise(affected),
            metrics=scope,
        )

    @rule(
        RuleSpec(
            f"{prefix}-FX-002",
            f"Foreign-currency {side} lines convert at the official rate, where one is held",
            category,
            requires,
            Severity.MEDIUM,
            "The rate each foreign-currency line states, against the official rate for its currency "
            "where the engine holds one - which is the riyal's fixed rate to the dollar. Lines in "
            "any other currency are counted as untested, by currency.",
        )
    )
    def official(ctx: RuleContext) -> RuleOutcome:
        view = ctx.register(kind)
        if view is None:
            return not_run(f"No {noun} is attached to this case.")
        foreign = [row for row in view.rows if _foreign(row) and row.exchange_rate]
        if not foreign:
            return not_run(
                f"No line of this {noun} states a foreign currency and the rate it was converted at."
            )
        held = [row for row in foreign if official_rate(row.invoice_currency) is not None]
        untested: dict[str, int] = {}
        for row in foreign:
            if official_rate(row.invoice_currency) is None:
                code = currency_code(row.invoice_currency) or ""
                untested[code] = untested.get(code, 0) + 1
        metrics = {
            "lines_tested": str(len(held)),
            "untested_by_currency": ", ".join(f"{code} {count}" for code, count in sorted(untested.items())),
        }
        if not held:
            return not_run(
                "No official rate is held for "
                + ", ".join(sorted(untested))
                + ": the rate for these currencies moves, and comparing a stated rate with a guessed "
                "one would invent the finding."
            )
        exceptions = []
        effect = ZERO
        for row in held:
            fixed = official_rate(row.invoice_currency)
            if abs(row.exchange_rate - fixed) <= _RATE_TOLERANCE:
                continue
            # The tax in riyals at the stated rate, against the same tax at the
            # fixed one - the foreign tax where the file states it, and the
            # riyal figure converted back where it does not.
            riyals = row.vat_charged or ZERO
            at_fixed = (
                quantise(row.foreign_vat * fixed)
                if row.foreign_vat is not None
                else quantise(riyals * fixed / row.exchange_rate)
            )
            difference = quantise(riyals - at_fixed)
            if ctx.tolerance.within_line(difference):
                continue
            effect += difference
            exceptions.append(
                ExceptionRecord(
                    reference=row.reference,
                    computed={
                        "currency": currency_code(row.invoice_currency) or "",
                        "rate_used": _rate(row.exchange_rate),
                        "official_rate": _rate(fixed),
                        **_base_at(row, fixed),
                        **({"vat_as_invoiced": str(row.foreign_vat)} if row.foreign_vat is not None else {}),
                        "vat_stated_in_riyals": str(riyals),
                        "vat_at_the_official_rate": str(at_fixed),
                        "difference": str(difference),
                    },
                    amount=row.amount_excl_vat,
                    # On purchases a higher riyal tax is more input tax claimed
                    # than the official rate gives; on sales a lower one is less
                    # output tax declared. Either is the authority's figure.
                    vat_impact=difference if side == "purchase" else -difference,
                    row_id=row.row_id,
                    dataset_id=view.dataset_id,
                )
            )
        if not exceptions:
            return passed(
                f"Every one of {len(held)} line(s) in a currency with an official rate converts at it.",
                evaluated=len(held),
                **metrics,
            )
        impact = effect if side == "purchase" else -effect
        return RuleOutcome(
            RuleStatus.EXCEPTION,
            f"{len(exceptions)} of {len(held)} line(s) convert at a rate other than the official one, "
            f"moving the tax in riyals by SAR {effect:,}.",
            records_evaluated=len(held),
            exceptions=exceptions,
            vat_impact=impact,
            metrics={**metrics, "tax_moved": str(effect)},
        )


_install(DatasetKind.SALES_REGISTER, "SR", "sales", RuleCategory.SALES)
_install(DatasetKind.PURCHASE_REGISTER, "PR", "purchase", RuleCategory.PURCHASE)
