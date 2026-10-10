"""How money moves through an account, day by day. Arithmetic only.

Two readers ask the same question of a statement - the investigator exploring
it, and a probe testing what the investigation proposed - and a question with
two implementations gets two answers the first time either is changed. So the
counting lives here, once, and neither reader does its own.

Nothing here says what a pattern means. An account whose money out matches its
money in day after day may be collecting for somebody else, settling a
contractor's bills or sweeping to a parent; this counts the days.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import date
from decimal import Decimal

ZERO = Decimal("0.00")

#: Days on which money in and money out are within this share of the larger of
#: the two count as matched. Five per cent: a day's fees and a day's rounding
#: fall inside it; a day on which part of what arrived stayed does not.
DEFAULT_TOLERANCE = Decimal("0.05")


def by_day(
    movements: Iterable[tuple[date | None, Decimal | None, Decimal | None]],
) -> dict[date, tuple[Decimal, Decimal]]:
    """Money in and money out on each dated day. Undated movements are left out
    - a day nobody can name cannot be matched against anything."""
    days: dict[date, list[Decimal]] = {}
    for when, money_in, money_out in movements:
        if when is None:
            continue
        flows = days.setdefault(when, [ZERO, ZERO])
        flows[0] += money_in or ZERO
        flows[1] += money_out or ZERO
    return {day: (flows[0], flows[1]) for day, flows in days.items()}


def both_ways(days: Mapping[date, tuple[Decimal, Decimal]]) -> dict[date, tuple[Decimal, Decimal]]:
    """The days on which money came in and went out."""
    return {day: flows for day, flows in days.items() if flows[0] and flows[1]}


def matched(
    days: Mapping[date, tuple[Decimal, Decimal]], tolerance: Decimal = DEFAULT_TOLERANCE
) -> dict[date, tuple[Decimal, Decimal]]:
    """The days on which what went out was within the tolerance of what came in."""
    return {
        day: flows
        for day, flows in both_ways(days).items()
        if abs(flows[0] - flows[1]) <= tolerance * max(flows)
    }
