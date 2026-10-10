"""What the investigator can ask of a bank statement, answered by Python.

A statement answers the questions an auditor asks of it only when somebody asks
them: who the money came from and who it went to, whether it stays in the
account or passes straight through, whether what arrives on a day leaves on the
same day. No rule asks those - each is a question about a pattern, and which
pattern is worth asking about depends on what the investigator has already
seen. So the investigator asks, and this module counts.

Nothing here reads meaning. Lines are grouped by the narrative the bank wrote,
by day or by month, and filtered on text the investigator names - a party it
read in a narrative, say. Whether a group of lines is a customer, a lender or
the taxpayer's own other account is the investigator's judgement and is never
made here; the totals it argues from are always this module's.

The functions take plain lines so they can be tested without a database; the
handlers in :mod:`app.ai.tools` load the case's statement and call them.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from ..domain.money import quantise
from ..ingest.mapper import fold
from ..rules import flows

#: Groups returned from one question. A statement with four hundred distinct
#: narratives is answered by its largest groups and a count of the rest.
GROUP_LIMIT = 25

#: Lines returned from one sample, for the reason the register sample gives.
LINE_LIMIT = 25

#: Days on which money in and money out are within this share of the larger
#: of the two count as matched - the same tolerance a probe testing the
#: pattern uses, from the one place both read it.
DEFAULT_TOLERANCE = flows.DEFAULT_TOLERANCE

#: How far apart an amount and the same amount the other way may fall and still
#: be read as a pair. The statement check uses three days; the investigator may
#: widen it to the statement's own settlement rhythm, up to a fortnight.
DEFAULT_WINDOW = 3
MAX_WINDOW = 14

#: Pairs shown as examples beside the count.
PAIR_EXAMPLES = 9

_ZERO = Decimal("0.00")
_SPACE = re.compile(r"\s+")

#: What the money figures in an answer are, stated the way the guards read it:
#: a mapping under ``measures`` naming the basis of its siblings. Money that
#: moved through an account is neither a tax nor the consideration under one,
#: and stating so is what stops a sentence calling a receipt "VAT".
_MOVEMENT = "MOVEMENT"


def _measures(*names: str) -> dict[str, str]:
    return {"measures": {name: _MOVEMENT for name in names}}


@dataclass(frozen=True, slots=True)
class Line:
    """One transaction, as these questions see it."""

    row: int
    when: date | None
    narrative: str
    money_in: Decimal
    money_out: Decimal
    balance: Decimal | None = None


def _words(text: str) -> str:
    """A narrative as it is grouped and searched: spacing, case and the
    orthography Arabic writes two ways folded away, nothing else."""
    return fold(_SPACE.sub(" ", (text or "").strip())).casefold()


def _money(value: Decimal) -> str:
    return str(quantise(value))


def _percent(part: Decimal, whole: Decimal) -> dict[str, str]:
    """A share in the forms it is likely to be quoted in.

    Given both ways because the figure guard admits only what a tool returned:
    a share quoted as 94.6% has to have come back as 94.6 for the sentence that
    quotes it to stand.
    """
    if not whole:
        return {"percent": "0.00", "percent_rounded": "0.0", "percent_fine": "0.000"}
    share = part / whole * 100
    return {
        "percent": str(share.quantize(Decimal("0.01"))),
        "percent_rounded": str(share.quantize(Decimal("0.1"))),
        # A share well under one per cent rounds to nothing at two places, and
        # "nothing stays in the account" and "0.026% stays" are different claims.
        "percent_fine": str(share.quantize(Decimal("0.001"))),
    }


def _matches(line: Line, terms: Sequence[str]) -> bool:
    if not terms:
        return True
    said = _words(line.narrative)
    return any(term in said for term in terms)


def _terms(contains: object) -> tuple[str, ...]:
    """What the investigator asked to find, as one term or several alternatives."""
    if contains is None or contains == "":
        return ()
    found = contains if isinstance(contains, list | tuple) else [contains]
    return tuple(_words(str(term)) for term in found if str(term).strip())


def _in_range(line: Line, start: date | None, end: date | None) -> bool:
    if start is None and end is None:
        return True
    if line.when is None:
        return False
    return (start is None or line.when >= start) and (end is None or line.when <= end)


def _span(lines: Sequence[Line]) -> dict[str, str]:
    dated = [line.when for line in lines if line.when is not None]
    return {
        "first_date": min(dated).isoformat() if dated else "",
        "last_date": max(dated).isoformat() if dated else "",
    }


def _whole(lines: Sequence[Line]) -> dict[str, object]:
    money_in = sum((line.money_in for line in lines), _ZERO)
    money_out = sum((line.money_out for line in lines), _ZERO)
    return {
        "lines": len(lines),
        "lines_in": sum(1 for line in lines if line.money_in),
        "lines_out": sum(1 for line in lines if line.money_out),
        "money_in": _money(money_in),
        "money_out": _money(money_out),
        "net_movement": _money(money_in - money_out),
        **_span(lines),
        **_measures("money_in", "money_out", "net_movement"),
    }


# ----------------------------------------------------------------- movements
def movements(
    lines: Sequence[Line],
    *,
    group_by: str = "narrative",
    direction: str = "both",
    contains: object = None,
    start: date | None = None,
    end: date | None = None,
    top: int = 10,
) -> dict[str, object]:
    """Money in and out, for the lines asked about, grouped as asked.

    Every share is of the whole statement's money in or money out, whatever was
    filtered, so a share read off one answer means the same thing as a share
    read off another.
    """
    if group_by not in ("narrative", "day", "month", "none"):
        raise ValueError("group_by is one of narrative, day, month or none")
    if direction not in ("in", "out", "both"):
        raise ValueError("direction is one of in, out or both")
    terms = _terms(contains)
    whole_in = sum((line.money_in for line in lines), _ZERO)
    whole_out = sum((line.money_out for line in lines), _ZERO)

    chosen = [
        line
        for line in lines
        if _matches(line, terms)
        and _in_range(line, start, end)
        and (direction == "both" or (line.money_in if direction == "in" else line.money_out))
    ]

    groups: dict[str, list[Line]] = defaultdict(list)
    shown_as: dict[str, str] = {}
    for line in chosen:
        if group_by == "narrative":
            key = _words(line.narrative)
            shown_as.setdefault(key, _SPACE.sub(" ", line.narrative.strip()) or "(no narrative)")
        elif group_by == "day":
            key = line.when.isoformat() if line.when else "(undated)"
        elif group_by == "month":
            key = line.when.strftime("%Y-%m") if line.when else "(undated)"
        else:
            key = "all"
        groups[key].append(line)

    def figures(rows: Sequence[Line]) -> dict[str, object]:
        money_in = sum((row.money_in for row in rows), _ZERO) if direction != "out" else _ZERO
        money_out = sum((row.money_out for row in rows), _ZERO) if direction != "in" else _ZERO
        return {
            "lines": len(rows),
            "money_in": _money(money_in),
            "share_of_money_in": _percent(money_in, whole_in),
            "money_out": _money(money_out),
            "share_of_money_out": _percent(money_out, whole_out),
            **_span(rows),
            **_measures("money_in", "money_out"),
        }

    # Largest first, so the cap keeps what matters - except by month, where a
    # quarter is three groups and the order of the calendar is the reading.
    ranked = sorted(
        groups.items(),
        key=lambda item: sum((row.money_in + row.money_out for row in item[1]), _ZERO),
        reverse=True,
    )
    if group_by == "month":
        ranked = sorted(groups.items())
    limit = max(1, min(top, GROUP_LIMIT))
    shown = [{"group": shown_as.get(key, key), **figures(rows)} for key, rows in ranked[:limit]]
    return {
        "statement": _whole(lines),
        "asked": {
            "group_by": group_by,
            "direction": direction,
            "contains": list(terms),
            "from": start.isoformat() if start else "",
            "to": end.isoformat() if end else "",
        },
        "matched": figures(chosen),
        "groups": shown,
        "groups_total": len(groups),
        "groups_shown": len(shown),
    }


# -------------------------------------------------------------------- pattern
def pattern(
    lines: Sequence[Line],
    *,
    tolerance: Decimal = DEFAULT_TOLERANCE,
    window_days: int = DEFAULT_WINDOW,
    opening: Decimal | None = None,
    closing: Decimal | None = None,
) -> dict[str, object]:
    """How money moves through the account, measured.

    The measurements an auditor reaches for when receipts dwarf declared sales:
    whether what arrives stays, whether it leaves on the day it came, where the
    balance sat, and how much of the movement is the same amount coming and
    going. None of them is a conclusion - an account that collects for somebody
    else and an account that settles a contractor's bills both look like this.
    """
    tolerance = max(Decimal("0"), min(tolerance, Decimal("0.5")))
    window = timedelta(days=max(0, min(window_days, MAX_WINDOW)))
    money_in = sum((line.money_in for line in lines), _ZERO)
    money_out = sum((line.money_out for line in lines), _ZERO)

    days = flows.by_day((line.when, line.money_in, line.money_out) for line in lines)
    both = flows.both_ways(days)
    matched = flows.matched(days, tolerance)

    balances = [line.balance for line in lines if line.balance is not None]
    if opening is not None:
        balances = [opening, *balances]

    return {
        "statement": _whole(lines),
        "active_days": len(days),
        "days_with_money_in_and_out": len(both),
        "days_in_matched_by_out": len(matched),
        "tolerance_percent": str((tolerance * 100).quantize(Decimal("0.1"))),
        # The same count at two fixed tolerances beside the one asked for, so a
        # figure quoted from one answer can be read against another without a
        # second look - and so "matched" is never one tolerance's word alone.
        "days_matched_exactly": len(flows.matched(days, Decimal("0"))),
        "days_matched_within_1_percent": len(flows.matched(days, Decimal("0.01"))),
        "value_in_on_matched_days": _money(sum((flows[0] for flows in matched.values()), _ZERO)),
        "share_of_money_in_on_matched_days": _percent(
            sum((flows[0] for flows in matched.values()), _ZERO), money_in
        ),
        "retained": _money(money_in - money_out),
        "retained_share_of_money_in": _percent(money_in - money_out, money_in),
        "opening_balance": _money(opening) if opening is not None else "",
        "closing_balance": _money(closing) if closing is not None else "",
        "lowest_balance": _money(min(balances)) if balances else "",
        "highest_balance": _money(max(balances)) if balances else "",
        "highest_balance_share_of_money_in": _percent(max(balances), money_in) if balances else {},
        **_pairs(lines, window),
        **_measures(
            "value_in_on_matched_days",
            "retained",
            "opening_balance",
            "closing_balance",
            "lowest_balance",
            "highest_balance",
            "equal_and_opposite_value",
        ),
    }


def _pairs(lines: Sequence[Line], window: timedelta) -> dict[str, object]:
    """Equal amounts the other way within the window, each line used once."""
    # By position rather than by row number: a statement read from two sheets
    # can number its rows twice, and a debit used once must stay used.
    outs = sorted(
        ((at, line) for at, line in enumerate(lines) if line.money_out and line.when is not None),
        key=lambda item: (item[1].when, item[1].row, item[0]),
    )
    used: set[int] = set()
    pairs: list[tuple[Line, Line]] = []
    for credit in sorted(
        (line for line in lines if line.money_in and line.when is not None),
        key=lambda line: (line.when, line.row),
    ):
        for at, debit in outs:
            if at in used or debit.money_out != credit.money_in:
                continue
            if abs(debit.when - credit.when) <= window:
                used.add(at)
                pairs.append((credit, debit))
                break
    value = sum((credit.money_in for credit, _ in pairs), _ZERO)
    return {
        "pair_window_days": window.days,
        "equal_and_opposite_pairs": len(pairs),
        "equal_and_opposite_value": _money(value),
        "pair_examples": [
            {
                **_measures("amount"),
                "amount": _money(credit.money_in),
                "in_on": credit.when.isoformat(),
                "in_narrative": credit.narrative,
                "out_on": debit.when.isoformat(),
                "out_narrative": debit.narrative,
            }
            for credit, debit in pairs[:PAIR_EXAMPLES]
        ],
    }


# --------------------------------------------------------------------- sample
def sample(
    lines: Sequence[Line],
    *,
    contains: object = None,
    direction: str = "both",
    minimum: Decimal | None = None,
    start: date | None = None,
    end: date | None = None,
    limit: int = 10,
) -> dict[str, object]:
    """A few lines as the bank wrote them, largest first, for quoting."""
    terms = _terms(contains)
    chosen = [
        line
        for line in lines
        if _matches(line, terms)
        and _in_range(line, start, end)
        and (direction == "both" or (line.money_in if direction == "in" else line.money_out))
        and (minimum is None or max(line.money_in, line.money_out) >= minimum)
    ]
    chosen.sort(key=lambda line: max(line.money_in, line.money_out), reverse=True)
    return {
        "matched": len(chosen),
        "lines": [
            {
                "row": line.row,
                "date": line.when.isoformat() if line.when else "",
                "narrative": line.narrative,
                "money_in": _money(line.money_in) if line.money_in else "",
                "money_out": _money(line.money_out) if line.money_out else "",
                "balance": _money(line.balance) if line.balance is not None else "",
                **_measures("money_in", "money_out", "balance"),
            }
            for line in chosen[: max(1, min(limit, LINE_LIMIT))]
        ],
    }


def as_lines(rows: Iterable[object]) -> list[Line]:
    """Stored statement rows as these questions read them."""
    return [
        Line(
            row=row.row_number,
            when=row.transaction_date,
            narrative=row.description or "",
            money_in=row.deposit_amount or _ZERO,
            money_out=row.withdrawal_amount or _ZERO,
            balance=row.running_balance,
        )
        for row in rows
    ]
