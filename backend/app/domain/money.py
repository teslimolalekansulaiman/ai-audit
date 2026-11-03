"""Exact money arithmetic and the tolerance policy the rules compare against.

Excel stores numbers as IEEE-754 binary floats, so a cell displaying 100.10 can
read back as 100.09999999999999. Summed across thousands of invoices that error
is large enough to raise arithmetic exceptions on a fully compliant taxpayer.
Every monetary value therefore becomes a :class:`~decimal.Decimal` at the parse
boundary - via ``str``, never ``Decimal(float)`` - and stays exact from there.

Comparisons are never made for equality. VAT computed per line, per invoice and
per return legitimately differ by rounding, so every check compares against an
explicit tolerance that is recorded with the result and shown in the UI.
"""

from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

TWO_PLACES = Decimal("0.01")
ZERO = Decimal("0.00")

#: Single characters spreadsheets leave around numbers: thousands separator,
#: ordinary and non-breaking space, right-to-left mark, riyal sign.
_STRIP = str.maketrans({c: "" for c in ",\u0020\u00a0\u200f\ufdfc"})

#: Multi-character currency labels, stripped before the table above applies.
_CURRENCY_WORDS = ("SAR", "\u0631.\u0633", "\ufdfc")


def to_decimal(value: object) -> Decimal | None:
    """Parses a cell value into an exact Decimal, or None when not numeric.

    Floats are converted through ``str`` so the shortest repr is used, which is
    what the spreadsheet displayed, rather than the full binary expansion.
    """
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, Decimal):
        return value
    if isinstance(value, int):
        return Decimal(value)
    if isinstance(value, float):
        return Decimal(str(value))
    text = str(value).strip()
    if not text:
        return None
    negative = text.startswith("(") and text.endswith(")")
    if negative:
        text = text[1:-1]
    for word in _CURRENCY_WORDS:
        text = text.replace(word, "")
    for word in _CURRENCY_WORDS:
        text = text.replace(word, "")
    text = text.translate(_STRIP)
    if not text:
        return None
    try:
        parsed = Decimal(text)
    except InvalidOperation:
        return None
    return -parsed if negative else parsed


def money(value: object) -> Decimal | None:
    """Parses and quantises to 2 decimal places, the unit VAT is assessed in."""
    parsed = to_decimal(value)
    return None if parsed is None else quantise(parsed)


def quantise(value: Decimal) -> Decimal:
    return value.quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


#: What rounding one figure to the halala can move a sum by.
HALF_A_HALALA = Decimal("0.005")


def rounding_drift(figures: int) -> Decimal:
    """How far a sum of halala-rounded figures can stand from the same sum taken
    unrounded and rounded once: half a halala for each figure, and a halala for
    the total's own rounding.

    A system that keeps balances to more places than the cells it exports adds
    up the unrounded ones, so its totals line states that sum rounded once
    while the lines above state each balance rounded on its own. The two ways
    of rounding part by up to this much. Arithmetic rather than a tolerance
    anyone chose: a difference outside it is not rounding.
    """
    return HALF_A_HALALA * figures + Decimal("0.01")


def total(values) -> Decimal:
    """Exact sum, quantised once at the end rather than at every step."""
    accumulated = sum((v for v in values if v is not None), start=Decimal(0))
    return quantise(Decimal(accumulated))


@dataclass(frozen=True, slots=True)
class TolerancePolicy:
    """How much difference is rounding, and how much is an exception.

    Snapshotted into every investigation round, so a result can always be
    re-read against the policy it was produced under.
    """

    #: Per invoice line: base + VAT vs total, or VAT vs base x rate.
    line: Decimal = Decimal("0.02")
    #: Per aggregate comparison, e.g. register total vs a VAT return box.
    aggregate: Decimal = Decimal("1.00")
    #: Implied VAT rate band, in rate points. 15% of 33.33 invoices as 5.00,
    #: an implied 15.0015% - equality testing would flag it, banding does not.
    rate_band: Decimal = Decimal("0.0015")

    def within_line(self, difference: Decimal) -> bool:
        return abs(difference) <= self.line

    def within_aggregate(self, difference: Decimal) -> bool:
        return abs(difference) <= self.aggregate

    def rate_matches(self, implied: Decimal, expected: Decimal) -> bool:
        return abs(implied - expected) <= self.rate_band

    def describe(self) -> dict[str, str]:
        return {"line": str(self.line), "aggregate": str(self.aggregate), "rate_band": str(self.rate_band)}


@dataclass(frozen=True, slots=True)
class MaterialityPolicy:
    """What reaches the auditor's assessment. An auditor decision, not a default."""

    absolute: Decimal = Decimal("50000.00")
    #: Of declared turnover, applied when turnover is known.
    percentage: Decimal = Decimal("0.005")

    def threshold(self, turnover: Decimal | None = None) -> Decimal:
        if turnover is None:
            return self.absolute
        return min(self.absolute, quantise(turnover * self.percentage))

    def is_material(self, amount: Decimal | None, turnover: Decimal | None = None) -> bool:
        return amount is not None and abs(amount) >= self.threshold(turnover)

    def describe(self) -> dict[str, str]:
        return {"absolute": str(self.absolute), "percentage": str(self.percentage)}


# --------------------------------------------------------------------- rates
@dataclass(frozen=True, slots=True)
class RatePeriod:
    valid_from: date
    valid_to: date | None
    rate: Decimal


#: KSA standard rate history. A period is analysed under the rate in force at
#: the time, not today's rate. Confirm against ZATCA before production use.
STANDARD_RATES: tuple[RatePeriod, ...] = (
    RatePeriod(date(2018, 1, 1), date(2020, 6, 30), Decimal("0.05")),
    RatePeriod(date(2020, 7, 1), None, Decimal("0.15")),
)

#: Rates a register line may legitimately carry, besides the standard rate.
ZERO_RATE = Decimal("0.00")


def standard_rate_on(when: date) -> Decimal:
    """The standard VAT rate in force on ``when``."""
    for period in STANDARD_RATES:
        if period.valid_from <= when and (period.valid_to is None or when <= period.valid_to):
            return period.rate
    return STANDARD_RATES[-1].rate


def implied_rate(base: Decimal | None, vat: Decimal | None) -> Decimal | None:
    """VAT / base, or None when the base is absent or zero."""
    if base is None or vat is None or base == 0:
        return None
    return (vat / base).quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)


def expected_vat(base: Decimal, rate: Decimal) -> Decimal:
    return quantise(base * rate)
