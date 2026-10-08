"""Accounts a trial balance carries twice: once themselves, once inside a total.

An "all levels" export writes the chart as a tree. Each heading account - assets,
current assets, cash, banks - carries the sum of the accounts beneath it, and
the accounts beneath it are on the sheet too. Read as a flat list every riyal
is counted once per level it sits under: a construction company's closing
balances came to 12.9 million on each side for a business holding 2.7 million,
and every comparison over the books read the inflated figure.

A row is a total of others when two things are true of it, and both are read
off the sheet rather than assumed of any accounting system:

- its code is the start of other codes on the same sheet - the tree's own
  notation, 102 above 10201 above 10201020001; and
- on every tier it states, its figure is the sum of the accounts immediately
  beneath it.

The second is what makes the first safe. A chart numbered so that 10 and 100
are siblings rather than parent and child fails the sum and is read as written;
only a row that is provably the total of rows also present is set aside, and it
is set aside with a reason naming them.
"""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal

#: What a total may be out by against its parts, per part: each was rounded to
#: two places on its own.
_ROUNDING = Decimal("0.01")


def totals(accounts: Sequence[object]) -> dict[int, tuple[str, ...]]:
    """The rows that are the sum of other rows, by row number, with the codes summed.

    ``accounts`` are parsed trial balance lines carrying ``gl_account_code``,
    ``row_number`` and the six tier figures (and ``period_net``).
    """
    coded = [(str(a.gl_account_code).strip(), a) for a in accounts if str(a.gl_account_code or "").strip()]
    codes = [code for code, _ in coded]
    found: dict[int, tuple[str, ...]] = {}
    for code, account in coded:
        beneath = [other for other in coded if other[0] != code and other[0].startswith(code)]
        if not beneath:
            continue
        children = [
            (child_code, child) for child_code, child in beneath if not _between(code, child_code, codes)
        ]
        if children and _is_their_sum(account, [child for _, child in children]):
            found[account.row_number] = tuple(child_code for child_code, _ in children)
    return found


def _between(parent: str, child: str, codes: list[str]) -> bool:
    """Whether another code on the sheet sits between these two in the tree."""
    return any(
        middle not in (parent, child) and middle.startswith(parent) and child.startswith(middle)
        for middle in codes
    )


def _is_their_sum(account: object, children: list[object]) -> bool:
    """Whether every tier the row states is the sum of the same tier beneath it."""
    allowed = _ROUNDING * max(1, len(children))
    compared = 0
    for net in (_opening, _movement, _closing):
        own = net(account)
        if own is None:
            continue
        parts = [net(child) for child in children]
        total = sum((part for part in parts if part is not None), Decimal(0))
        if abs(own - total) > allowed:
            return False
        compared += 1
    return compared > 0


def _pair(debit: Decimal | None, credit: Decimal | None) -> Decimal | None:
    if debit is None and credit is None:
        return None
    return (debit or Decimal(0)) - (credit or Decimal(0))


def _opening(account: object) -> Decimal | None:
    return _pair(account.opening_debit, account.opening_credit)


def _movement(account: object) -> Decimal | None:
    stated = _pair(account.period_debit, account.period_credit)
    return stated if stated is not None else account.period_net


def _closing(account: object) -> Decimal | None:
    return _pair(account.closing_debit, account.closing_credit)
