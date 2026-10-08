"""Pattern review: does this population look like real trading?

The compliance rules ask whether each line is correct. These ask whether the
population as a whole behaves the way genuine trading behaves - which catches
manipulation that line-by-line arithmetic never will, because every individual
line can be internally consistent and the set of them still be constructed.

Everything here is arithmetic over the register, with the measure and its
threshold stated on the result. That matters more than usual: a pattern is an
indicator, not a finding, and an auditor putting one to a taxpayer has to be
able to say exactly what was measured and against what. None of these rules
asserts a VAT impact, because none of them establishes one.
"""

from collections import Counter, defaultdict
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal

from ..domain.documents import DocumentKind
from ..domain.money import ZERO, quantise, total
from ..investigation.enums import DatasetKind, RuleCategory, RuleStatus, Severity
from .registry import (
    ExceptionRecord,
    RegisterView,
    RuleContext,
    RuleOutcome,
    RuleSpec,
    not_run,
    passed,
    rule,
)
from .series import absent_runs, missing_count, spans_a_sequence

#: How far past this register's own median gap a quiet stretch has to reach
#: before it is reported, and how many dated lines are needed before a median
#: means anything. Both mirror the bank statement's quiet-stretch rule, which
#: asks the same question of a different file.
QUIET_STRETCH_MULTIPLE = 6
QUIET_STRETCH_MINIMUM_ROWS = 12

#: Expected share of each leading digit under Benford's law, to four places.
#: log10(1 + 1/d), computed once and written out so the rule does no floating
#: point of its own.
BENFORD: dict[int, Decimal] = {
    1: Decimal("0.3010"),
    2: Decimal("0.1761"),
    3: Decimal("0.1249"),
    4: Decimal("0.0969"),
    5: Decimal("0.0792"),
    6: Decimal("0.0669"),
    7: Decimal("0.0580"),
    8: Decimal("0.0512"),
    9: Decimal("0.0458"),
}

#: Nigrini's published bands for the mean absolute deviation of the first-digit
#: distribution. Named thresholds rather than an invented one, so a result can
#: be cited rather than merely asserted.
BENFORD_CLOSE = Decimal("0.006")
BENFORD_ACCEPTABLE = Decimal("0.012")
BENFORD_MARGINAL = Decimal("0.015")

#: Below this a first-digit distribution says nothing; the rule declines to run.
BENFORD_MINIMUM_ROWS = 300

#: A register where more than this share of amounts are exact thousands is not
#: reporting measured transactions.
ROUND_NUMBER_SHARE = Decimal("0.15")

#: Days either side of the period end treated as the cut-off window.
CUTOFF_DAYS = 3

#: Value concentrated in the cut-off window beyond this multiple of the ordinary
#: daily rate is worth explaining.
CUTOFF_MULTIPLE = Decimal("3")


#: Proportions, not money, so they are rounded here rather than with the
#: two-place money helpers.
_FIVE_PLACES = Decimal("0.00001")


def _proportion(value: Decimal) -> Decimal:
    return value.quantize(_FIVE_PLACES, rounding=ROUND_HALF_UP)


def _amounts(register: RegisterView) -> list[Decimal]:
    return [row.amount_excl_vat for row in register.rows if row.amount_excl_vat]


def _leading_digit(amount: Decimal) -> int | None:
    digits = "".join(c for c in str(abs(amount)) if c.isdigit()).lstrip("0")
    return int(digits[0]) if digits else None


def _pattern_rules(kind: DatasetKind, prefix: str, side: str, counterparty: str) -> None:
    """Registers the pattern rules for one register.

    Sales and purchases share these shapes exactly - a constructed purchase
    ledger looks the same as a constructed sales ledger - so they are written
    once and instantiated twice.
    """

    # --------------------------------------------- trading days without a break
    @rule(
        RuleSpec(
            f"{prefix}-DAY-001",
            f"{side} do not stop for a stretch this register cannot explain",
            RuleCategory.PATTERN,
            frozenset({kind}),
            Severity.MEDIUM,
            "Runs of days carrying no invoice, measured against the median gap in this register "
            "rather than a fixed number of days. A business that invoices monthly has a "
            "twenty-nine day gap by design and one that invoices daily does not, so an absolute "
            "threshold describes the trading pattern instead of testing it. Reported beside how "
            f"much of the population names no {counterparty} tax identifier, because a stretch "
            "with no sales means most where the sales are to consumers.",
            evidence_hints=(DocumentKind.SALES_INVOICE, DocumentKind.POS_REPORT),
            regulatory_tags=("taxable supplies", "record keeping"),
        )
    )
    def trading_days(ctx: RuleContext) -> RuleOutcome:
        """Stretches with no invoice at all, against what this register calls normal.

        Never a conclusion. A business closes for a holiday, bills one customer
        a month, or shuts for a fortnight in August, and none of that is a
        finding. What the rule can say is that the file went quiet for far
        longer than it usually does, and how much of the surrounding population
        is sold to people who would never appear in anyone else's records.
        """
        register = ctx.register(kind)
        dated = sorted(r.invoice_date for r in register.rows if r.invoice_date)
        if len(dated) < QUIET_STRETCH_MINIMUM_ROWS:
            return not_run(
                f"{len(dated)} dated line(s) is too few to say what a normal gap between "
                f"{side.lower()} looks like in this register; "
                f"at least {QUIET_STRETCH_MINIMUM_ROWS} are needed."
            )

        days = sorted(set(dated))
        if len(days) < 2:
            return not_run(
                f"Every dated line falls on {days[0].isoformat()}, so this register describes no "
                "interval between one day and the next."
            )

        intervals = [(later - earlier).days for earlier, later in zip(days, days[1:], strict=False)]
        typical = sorted(intervals)[len(intervals) // 2] or 1
        threshold = typical * QUIET_STRETCH_MULTIPLE
        found = [
            (earlier, later)
            for earlier, later in zip(days, days[1:], strict=False)
            if (later - earlier).days > threshold
        ]

        # Read from the file, not from a sector list. A register selling to
        # unregistered consumers carries no tax identifier on most of its lines,
        # and that is the population a break in trading matters most for. Where
        # the column is absent altogether this says so instead, because a column
        # nobody supplied is not evidence about who the customers are.
        identified = sum(1 for r in register.rows if (r.counterparty_tax_id or "").strip())
        has_column = "customer_vatin" not in (register.missing_fields or ()) and (
            "vendor_vatin" not in (register.missing_fields or ())
        )
        metrics = {
            "dated_lines": str(len(dated)),
            "trading_days": str(len(days)),
            "typical_gap_days": str(typical),
            "reported_above_days": str(threshold),
            "quiet_stretches": str(len(found)),
            "first_day": days[0].isoformat(),
            "last_day": days[-1].isoformat(),
        }
        if has_column:
            metrics["lines_naming_no_tax_identifier"] = str(len(register.rows) - identified)
        else:
            metrics["counterparty_tax_identifier"] = "not a column of this register"

        if not found:
            return passed(
                f"No stretch of this register is quiet for more than {threshold} day(s), against "
                f"a typical gap of {typical} between one invoiced day and the next.",
                evaluated=len(dated),
                **metrics,
            )
        return RuleOutcome(
            RuleStatus.WARNING,
            f"{len(found)} stretch(es) carry no {side.lower()} for more than {threshold} day(s), "
            f"against a typical gap of {typical}. A closure explains a break; so does an "
            "incomplete register, and the file alone cannot separate them.",
            records_evaluated=len(dated),
            exceptions=[
                ExceptionRecord(
                    reference=f"{earlier.isoformat()} to {later.isoformat()}",
                    computed={
                        "quiet_days": str((later - earlier).days - 1),
                        "last_line_before": earlier.isoformat(),
                        "next_line_after": later.isoformat(),
                        "typical_gap_days": str(typical),
                    },
                    dataset_id=register.dataset_id,
                )
                for earlier, later in found
            ],
            metrics=metrics,
        )

    # ------------------------------------------------------------- Benford
    @rule(
        RuleSpec(
            f"{prefix}-BEN-001",
            f"{side} amounts follow a natural first-digit distribution",
            RuleCategory.PATTERN,
            frozenset({kind}),
            Severity.MEDIUM,
            "The leading digit of every invoice amount, compared with the distribution genuine "
            "transaction values follow (Benford's law), measured as mean absolute deviation "
            "against Nigrini's published conformity bands. Invented figures cluster differently "
            "from measured ones. Non-conformity is an indicator to explain, never a finding.",
            regulatory_tags=("record keeping", "taxable supplies"),
        )
    )
    def benford(ctx: RuleContext) -> RuleOutcome:
        register = ctx.register(kind)
        amounts = _amounts(register)
        if len(amounts) < BENFORD_MINIMUM_ROWS:
            return not_run(
                f"{len(amounts)} invoice(s) is too few for a first-digit test; "
                f"at least {BENFORD_MINIMUM_ROWS} are needed for the distribution to mean anything."
            )

        counts = Counter(digit for digit in (_leading_digit(a) for a in amounts) if digit)
        population = sum(counts.values())
        deviations: dict[int, Decimal] = {}
        for digit, expected in BENFORD.items():
            observed = Decimal(counts.get(digit, 0)) / population
            deviations[digit] = abs(observed - expected)
        mad = _proportion(sum(deviations.values()) / len(BENFORD))

        metrics = {
            "mean_absolute_deviation": str(mad),
            "population": str(population),
            "close_conformity_below": str(BENFORD_CLOSE),
            "nonconformity_above": str(BENFORD_MARGINAL),
            **{
                f"digit_{digit}_observed": f"{Decimal(counts.get(digit, 0)) / population:.4f}"
                for digit in BENFORD
            },
            **{f"digit_{digit}_expected": str(expected) for digit, expected in BENFORD.items()},
        }

        if mad <= BENFORD_ACCEPTABLE:
            band = "close conformity" if mad <= BENFORD_CLOSE else "acceptable conformity"
            return passed(
                f"First-digit distribution is within {band} (MAD {mad}).",
                evaluated=population,
                **metrics,
            )

        worst = sorted(deviations.items(), key=lambda entry: entry[1], reverse=True)[:3]
        band = "marginal conformity" if mad <= BENFORD_MARGINAL else "non-conformity"
        return RuleOutcome(
            status=RuleStatus.WARNING,
            summary=(
                f"First-digit distribution shows {band} (MAD {mad}, against {BENFORD_ACCEPTABLE} "
                f"for acceptable). The largest departures are on digits "
                f"{', '.join(str(digit) for digit, _ in worst)}."
            ),
            records_evaluated=population,
            metrics=metrics,
            exceptions=[
                ExceptionRecord(
                    reference=f"Leading digit {digit}",
                    computed={
                        "observed_share": f"{Decimal(counts.get(digit, 0)) / population:.4f}",
                        "expected_share": str(BENFORD[digit]),
                        "deviation": str(_proportion(deviation)),
                        "invoices": str(counts.get(digit, 0)),
                    },
                    dataset_id=register.dataset_id,
                )
                for digit, deviation in worst
            ],
        )

    # ------------------------------------------------------- round numbers
    @rule(
        RuleSpec(
            f"{prefix}-RND-001",
            f"{side} amounts are not unusually often round numbers",
            RuleCategory.PATTERN,
            frozenset({kind}),
            Severity.MEDIUM,
            "The share of invoice amounts that are exact thousands. Measured trading produces "
            "few of them; a ledger written rather than recorded produces many.",
            evidence_hints=(DocumentKind.SALES_INVOICE, DocumentKind.PURCHASE_INVOICE),
            regulatory_tags=("record keeping",),
        )
    )
    def round_numbers(ctx: RuleContext) -> RuleOutcome:
        register = ctx.register(kind)
        amounts = _amounts(register)
        if not amounts:
            return not_run(f"The {side.lower()} register holds no amounts.")

        rounds = [amount for amount in amounts if amount % 1000 == 0]
        share = Decimal(len(rounds)) / Decimal(len(amounts))
        metrics = {
            "round_invoices": str(len(rounds)),
            "population": str(len(amounts)),
            "share": f"{share:.4f}",
            "threshold": str(ROUND_NUMBER_SHARE),
        }
        if share <= ROUND_NUMBER_SHARE:
            return passed(
                f"{share:.1%} of invoice amounts are exact thousands.", evaluated=len(amounts), **metrics
            )
        return RuleOutcome(
            status=RuleStatus.WARNING,
            summary=(
                f"{share:.1%} of invoice amounts are exact thousands, against a {ROUND_NUMBER_SHARE:.0%} "
                f"threshold. Worth establishing how these amounts were arrived at."
            ),
            records_evaluated=len(amounts),
            amount_affected=total(rounds),
            metrics=metrics,
            exceptions=[
                ExceptionRecord(
                    reference=row.reference,
                    computed={"amount_excl_vat": str(row.amount_excl_vat)},
                    amount=row.amount_excl_vat,
                    row_id=row.row_id,
                    dataset_id=register.dataset_id,
                )
                for row in register.rows
                if row.amount_excl_vat and row.amount_excl_vat % 1000 == 0
            ][:200],
        )

    # ---------------------------------------------------- sequence integrity
    @rule(
        RuleSpec(
            f"{prefix}-SEQ-001",
            f"{side} invoice numbering runs without gaps",
            RuleCategory.PATTERN,
            frozenset({kind}),
            Severity.MEDIUM,
            "Numeric invoice references within each prefix, checked for missing numbers. A gap is "
            "not itself wrong - a cancelled invoice leaves one - but an unexplained gap is where "
            "an unrecorded supply hides.",
            evidence_hints=(DocumentKind.SALES_INVOICE, DocumentKind.SUPPORTING_SCHEDULE),
            regulatory_tags=("record keeping", "tax invoice"),
        )
    )
    def sequence(ctx: RuleContext) -> RuleOutcome:
        register = ctx.register(kind)
        series: dict[str, set[int]] = defaultdict(set)
        #: The zero-padding each series uses, so a reported gap reads exactly as
        #: the taxpayer's own reference does.
        width: dict[str, int] = {}
        for row in register.rows:
            reference = (row.invoice_number or "").strip()
            if not reference:
                continue
            tail = ""
            while reference and reference[-1].isdigit():
                tail = reference[-1] + tail
                reference = reference[:-1]
            if len(tail) >= 3:
                series[reference].add(int(tail))
                width[reference] = max(width.get(reference, 0), len(tail))

        long_enough = {prefix_: numbers for prefix_, numbers in series.items() if len(numbers) >= 20}
        # Long enough is not the same as being a sequence. A prefix is whatever
        # precedes the trailing digits, so every reference carrying no letters
        # shares the prefix "" - and a register numbered 1001..1200 with one
        # nine-digit reference among it puts all of them in one "series"
        # spanning nine hundred million. Enumerating that is what took the
        # engine past twelve gigabytes; claiming those numbers as absent
        # invoices would have been worse, because it reads as a finding about
        # the taxpayer when it is an artefact of how references were grouped.
        #
        # The bound is deliberately loose. It is here to exclude the absurd,
        # not to judge how dense a real series should be: a register holding
        # one month of an annual sequence is legitimately about eight per cent
        # present, and must still be tested.
        usable = {p: n for p, n in long_enough.items() if spans_a_sequence(n)}
        not_a_sequence = sorted(set(long_enough) - set(usable))
        if not usable:
            if not_a_sequence:
                return not_run(
                    f"{len(not_a_sequence)} reference series carry numbers too far apart to be one "
                    "running sequence; what they share is a prefix, not a numbering."
                )
            return not_run(
                "No invoice-number series long enough to test; references do not share a numbered format."
            )

        gaps: list[ExceptionRecord] = []
        missing_total = 0
        for prefix_, numbers in sorted(usable.items()):
            ordered = sorted(numbers)
            low, high = ordered[0], ordered[-1]
            missing_total += missing_count(ordered)
            pad = width.get(prefix_, 0)

            def reference_for(number: int, prefix_=prefix_, pad=pad) -> str:
                return f"{prefix_}{number:0{pad}d}"

            for first, last in absent_runs(ordered):
                gaps.append(
                    ExceptionRecord(
                        reference=(
                            reference_for(first)
                            if first == last
                            else f"{reference_for(first)} to {reference_for(last)}"
                        ),
                        computed={
                            "series": prefix_ or "(no prefix)",
                            "missing_numbers": str(last - first + 1),
                            "series_range": f"{reference_for(low)} to {reference_for(high)}",
                        },
                        dataset_id=register.dataset_id,
                    )
                )

        metrics = {
            "series_tested": str(len(usable)),
            "invoices_seen": str(sum(len(numbers) for numbers in usable.values())),
            "numbers_missing": str(missing_total),
            "gaps": str(len(gaps)),
        }
        # An incompleteness that is visible is a limitation; one that is silent
        # is a false pass. A series this rule could not read as a sequence is
        # reported beside the ones it could, so a clean result is read against
        # the population it actually covered.
        if not_a_sequence:
            metrics["series_not_a_sequence"] = str(len(not_a_sequence))
        if not gaps:
            return passed(
                f"{len(usable)} invoice series run without a missing number.",
                evaluated=sum(len(numbers) for numbers in usable.values()),
                **metrics,
            )
        return RuleOutcome(
            status=RuleStatus.WARNING,
            summary=(
                f"{missing_total} invoice number(s) are absent across {len(gaps)} gap(s) in "
                f"{len(usable)} series. Each needs an explanation - a cancellation, or a supply "
                f"not in the register."
            ),
            records_evaluated=sum(len(numbers) for numbers in usable.values()),
            metrics=metrics,
            exceptions=gaps[:200],
        )

    # ------------------------------------------------------- near duplicates
    @rule(
        RuleSpec(
            f"{prefix}-NDP-001",
            f"{side} invoices are not near-duplicates of one another",
            RuleCategory.PATTERN,
            frozenset({kind}),
            Severity.MEDIUM,
            f"The same amount billed to the same {counterparty} within seven days under a different "
            "invoice number. Exact duplicates are caught elsewhere; this catches one supply "
            "recorded twice under two references.",
            evidence_hints=(DocumentKind.SALES_INVOICE, DocumentKind.PAYMENT_EVIDENCE),
            regulatory_tags=("tax invoice", "record keeping"),
        )
    )
    def near_duplicates(ctx: RuleContext) -> RuleOutcome:
        register = ctx.register(kind)
        grouped: dict[tuple, list] = defaultdict(list)
        for row in register.rows:
            if row.amount_excl_vat is None or row.invoice_date is None:
                continue
            key = (row.counterparty_tax_id or row.counterparty_name or "", row.amount_excl_vat)
            grouped[key].append(row)

        pairs: list[ExceptionRecord] = []
        affected = ZERO
        for (party, amount), rows in grouped.items():
            if len(rows) < 2:
                continue
            ordered = sorted(rows, key=lambda r: r.invoice_date)
            for earlier, later in zip(ordered, ordered[1:], strict=False):
                if earlier.invoice_number == later.invoice_number:
                    continue  # an exact duplicate, reported by the duplicate rule
                if later.invoice_date - earlier.invoice_date > timedelta(days=7):
                    continue
                affected += amount
                pairs.append(
                    ExceptionRecord(
                        reference=f"{earlier.reference} / {later.reference}",
                        computed={
                            "counterparty": str(party),
                            "amount_excl_vat": str(amount),
                            "first_date": earlier.invoice_date.isoformat(),
                            "second_date": later.invoice_date.isoformat(),
                            "days_apart": str((later.invoice_date - earlier.invoice_date).days),
                        },
                        amount=amount,
                        row_id=later.row_id,
                        dataset_id=register.dataset_id,
                    )
                )

        metrics = {"population": str(len(register.rows)), "pairs": str(len(pairs))}
        if not pairs:
            return passed(
                f"No {side.lower()} invoice repeats an amount to the same {counterparty} within a week.",
                evaluated=len(register.rows),
                **metrics,
            )
        return RuleOutcome(
            status=RuleStatus.WARNING,
            summary=(
                f"{len(pairs)} pair(s) bill the same amount to the same {counterparty} within seven "
                f"days under different invoice numbers."
            ),
            records_evaluated=len(register.rows),
            amount_affected=affected,
            metrics=metrics,
            exceptions=pairs[:200],
        )

    # ------------------------------------------------------ cut-off pressure
    @rule(
        RuleSpec(
            f"{prefix}-CUT-001",
            f"{side} value is not concentrated at the period boundary",
            RuleCategory.PATTERN,
            frozenset({kind}),
            Severity.MEDIUM,
            f"Value invoiced in the {CUTOFF_DAYS} days either side of the period end, against the "
            "ordinary daily rate for the period. A spike is where a supply is moved across the "
            "boundary into a period that suits.",
            evidence_hints=(DocumentKind.SALES_INVOICE, DocumentKind.CONTRACT),
            regulatory_tags=("time of supply", "tax period"),
        )
    )
    def cutoff(ctx: RuleContext) -> RuleOutcome:
        register = ctx.register(kind)
        if ctx.period_to is None:
            return not_run(
                "This case states no audit period, so no invoice can be placed inside or outside one."
            )
        dated = [row for row in register.rows if row.invoice_date and row.amount_excl_vat]
        if not dated:
            return not_run(f"The {side.lower()} register holds no dated invoices.")

        span = max(1, ((ctx.period_to - ctx.period_from).days + 1) if ctx.period_from else 1)
        window = [row for row in dated if abs((row.invoice_date - ctx.period_to).days) <= CUTOFF_DAYS]
        period_value = total(row.amount_excl_vat for row in dated)
        window_value = total(row.amount_excl_vat for row in window)
        daily = period_value / span if span else ZERO
        window_daily = window_value / Decimal(CUTOFF_DAYS * 2 + 1)
        multiple = (window_daily / daily) if daily else ZERO

        metrics = {
            "window_days": str(CUTOFF_DAYS * 2 + 1),
            "window_invoices": str(len(window)),
            "window_value": str(quantise(window_value)),
            "ordinary_daily_value": str(quantise(daily)),
            "window_daily_value": str(quantise(window_daily)),
            "multiple": f"{multiple:.2f}",
            "threshold_multiple": str(CUTOFF_MULTIPLE),
        }
        if multiple <= CUTOFF_MULTIPLE:
            return passed(
                f"Value around the period end runs at {multiple:.1f}x the ordinary daily rate.",
                evaluated=len(dated),
                **metrics,
            )
        return RuleOutcome(
            status=RuleStatus.WARNING,
            summary=(
                f"Value invoiced within {CUTOFF_DAYS} days of the period end runs at {multiple:.1f}x "
                f"the ordinary daily rate. The time of supply for these needs establishing."
            ),
            records_evaluated=len(dated),
            amount_affected=quantise(window_value),
            metrics=metrics,
            exceptions=[
                ExceptionRecord(
                    reference=row.reference,
                    computed={
                        "invoice_date": row.invoice_date.isoformat(),
                        "amount_excl_vat": str(row.amount_excl_vat),
                        "days_from_period_end": str((row.invoice_date - ctx.period_to).days),
                    },
                    amount=row.amount_excl_vat,
                    row_id=row.row_id,
                    dataset_id=register.dataset_id,
                )
                for row in sorted(window, key=lambda r: r.amount_excl_vat or ZERO, reverse=True)
            ][:200],
        )

    # -------------------------------------------------- one-off counterparties
    @rule(
        RuleSpec(
            f"{prefix}-ONE-001",
            f"No {counterparty} with a single transaction carries an outsized amount",
            RuleCategory.PATTERN,
            frozenset({kind}),
            Severity.MEDIUM,
            f"{counterparty.title()}s appearing exactly once in the period, and the share of value "
            "they carry. A trading relationship that exists for one large invoice is worth "
            "establishing.",
            evidence_hints=(DocumentKind.CONTRACT, DocumentKind.PAYMENT_EVIDENCE),
            regulatory_tags=("taxable supplies", "tax invoice"),
        )
    )
    def one_offs(ctx: RuleContext) -> RuleOutcome:
        register = ctx.register(kind)
        by_party: dict[str, list] = defaultdict(list)
        for row in register.rows:
            if row.amount_excl_vat is None:
                continue
            key = row.counterparty_tax_id or row.counterparty_name
            if key:
                by_party[key].append(row)
        if not by_party:
            return not_run(f"No {counterparty} is identified on the {side.lower()} register.")

        population = total(row.amount_excl_vat for rows in by_party.values() for row in rows)
        singles = [rows[0] for rows in by_party.values() if len(rows) == 1]
        single_value = total(row.amount_excl_vat for row in singles)
        share = (single_value / population) if population else ZERO
        # A one-off worth more than the average party's whole year is the case
        # worth putting to the auditor, rather than every small one-off.
        average = population / Decimal(len(by_party)) if by_party else ZERO
        notable = [row for row in singles if row.amount_excl_vat and row.amount_excl_vat > average]

        metrics = {
            "counterparties": str(len(by_party)),
            "single_transaction_counterparties": str(len(singles)),
            "single_transaction_value": str(quantise(single_value)),
            "share_of_value": f"{share:.4f}",
            "average_counterparty_value": str(quantise(average)),
        }
        if not notable:
            return passed(
                f"{len(singles)} {counterparty}(s) appear once, none above the average relationship.",
                evaluated=len(by_party),
                **metrics,
            )
        return RuleOutcome(
            status=RuleStatus.WARNING,
            summary=(
                f"{len(notable)} {counterparty}(s) appear once in the period and each carries more "
                f"than the average relationship for the whole period."
            ),
            records_evaluated=len(by_party),
            amount_affected=total(row.amount_excl_vat for row in notable),
            metrics=metrics,
            exceptions=[
                ExceptionRecord(
                    reference=row.reference,
                    computed={
                        "counterparty": str(row.counterparty_name or row.counterparty_tax_id or ""),
                        "amount_excl_vat": str(row.amount_excl_vat),
                        "average_counterparty_value": str(quantise(average)),
                    },
                    amount=row.amount_excl_vat,
                    row_id=row.row_id,
                    dataset_id=register.dataset_id,
                )
                for row in sorted(notable, key=lambda r: r.amount_excl_vat or ZERO, reverse=True)
            ][:200],
        )

    # keep the closures reachable for the registry's decorator side effect
    del benford, round_numbers, sequence, near_duplicates, cutoff, one_offs


_pattern_rules(DatasetKind.SALES_REGISTER, "SR", "Sales", "customer")
_pattern_rules(DatasetKind.PURCHASE_REGISTER, "PR", "Purchase", "supplier")
