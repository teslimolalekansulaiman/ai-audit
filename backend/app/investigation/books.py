"""The trial balance said in words: what each account was taken to be, and what it states.

Three readers are given the books - the model proposing what each account is
for, the investigator's brief, and the investigator's look at the trial
balance - and three phrasings of one balance are three chances to state it
differently. So the phrasing is here, once.

**Figures as the file states them.** A balance is put on the side it stands
on, which is all Dr and Cr say; the period's debits and credits are given as
the file gives them, sign included; a net movement is given as one where that
is all the file states. Nothing else is derived.

**Roles as they stand, said as that.** An account is confirmed as a role by
the auditor, proposed as one and not confirmed, or neither. The three are
never merged: a total over accounts nobody confirmed is a total of proposals,
and it is labelled as one wherever it is read.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from decimal import Decimal
from enum import StrEnum

from ..domain.accounts import AccountRole, label_for

ZERO = Decimal("0.00")


def balance(debit: Decimal | None, credit: Decimal | None) -> tuple[Decimal, str] | None:
    """A balance and the side it stands on, or nothing where the file stated neither."""
    if debit is None and credit is None:
        return None
    net = (debit or ZERO) - (credit or ZERO)
    return abs(net), "Dr" if net > 0 else "Cr" if net < 0 else ""


def with_side(label: str, amount: Decimal, side: str) -> str:
    return f"{label} {amount:,.2f}{f' {side}' if side else ''}"


def figures_of(account: object) -> tuple[str, ...]:
    """What the trial balance states one account at and moved by, labelled.

    Balances on the side they stand on; the period's movement as the file
    gives it - its debits and its credits where it separates them, sign
    included, and its net movement where that is all it states. Nothing is
    recomputed beyond putting a balance's two columns on one side, which is
    what Dr and Cr say.

    Takes the stored account or the rule engine's view of it: both carry the
    same columns under the same names.
    """
    said: list[str] = []
    opening = balance(getattr(account, "opening_debit", None), getattr(account, "opening_credit", None))
    if opening is not None:
        said.append(with_side("opening", *opening))
    debit, credit = getattr(account, "period_debit", None), getattr(account, "period_credit", None)
    if debit is not None or credit is not None:
        if debit is not None:
            said.append(f"debits in the period {debit:,.2f}")
        if credit is not None:
            said.append(f"credits in the period {credit:,.2f}")
    elif (net := getattr(account, "period_net", None)) is not None:
        said.append(f"net movement in the period, debits less credits, {net:,.2f}")
    closing = balance(getattr(account, "closing_debit", None), getattr(account, "closing_credit", None))
    if closing is not None:
        said.append(with_side("closing", *closing))
    return tuple(said)


class Standing(StrEnum):
    """Whose word an account's role rests on."""

    CONFIRMED = "CONFIRMED"
    PROPOSED = "PROPOSED"
    NONE = "NONE"


def standing(account: object) -> tuple[AccountRole | None, Standing]:
    """The role an account carries, and whether anybody agreed it.

    Read off the rule engine's view: ``role`` is what the round took the
    account to be and ``settled`` whether an auditor agreed it, and
    ``proposed`` is what was put forward and not confirmed. On an ordinary
    round an unconfirmed account has no role and its proposal sits apart; on a
    round told to proceed on proposals the proposal is the role, unsettled.
    Both read the same here.
    """
    role = getattr(account, "role", None)
    if role is not None:
        return role, Standing.CONFIRMED if getattr(account, "settled", True) else Standing.PROPOSED
    proposed = getattr(account, "proposed", None)
    if proposed is not None:
        return proposed, Standing.PROPOSED
    return None, Standing.NONE


def described(role: AccountRole | None, held: Standing) -> str:
    """The role and whose word it rests on, in a clause."""
    if held is Standing.NONE or role is None:
        return "no role proposed or confirmed"
    if role is AccountRole.UNCLASSIFIED:
        return (
            "confirmed by the auditor as not classified"
            if held is Standing.CONFIRMED
            else "the reading could not place it, and nobody has confirmed anything"
        )
    if held is Standing.CONFIRMED:
        return f"confirmed by the auditor as {label_for(role)}"
    return f"proposed as {label_for(role)}, not confirmed"


@dataclass(slots=True)
class Totals:
    """What the accounts carrying one role, on one standing, come to together."""

    role: AccountRole | None
    held: Standing
    accounts: int = 0
    opening: Decimal = ZERO
    debits: Decimal = ZERO
    credits: Decimal = ZERO
    net: Decimal = ZERO
    closing: Decimal = ZERO
    #: Whether any account in the group states each of these at all, so a
    #: total of nothing is not said as a total of nil.
    states: set[str] = field(default_factory=set)

    def add(self, account: object) -> None:
        self.accounts += 1
        opening = balance(getattr(account, "opening_debit", None), getattr(account, "opening_credit", None))
        if opening is not None:
            self.states.add("opening")
            self.opening += (getattr(account, "opening_debit", None) or ZERO) - (
                getattr(account, "opening_credit", None) or ZERO
            )
        debit, credit = getattr(account, "period_debit", None), getattr(account, "period_credit", None)
        if debit is not None or credit is not None:
            self.states.add("sides")
            self.debits += debit or ZERO
            self.credits += credit or ZERO
        elif (net := getattr(account, "period_net", None)) is not None:
            self.states.add("net")
            self.net += net
        closing = balance(getattr(account, "closing_debit", None), getattr(account, "closing_credit", None))
        if closing is not None:
            self.states.add("closing")
            self.closing += (getattr(account, "closing_debit", None) or ZERO) - (
                getattr(account, "closing_credit", None) or ZERO
            )

    @property
    def label(self) -> str:
        if self.role is None:
            return "No role proposed or confirmed"
        name = "Not classified" if self.role is AccountRole.UNCLASSIFIED else label_for(self.role)
        return f"{name}, {'confirmed' if self.held is Standing.CONFIRMED else 'proposed and not confirmed'}"

    def figures(self) -> tuple[str, ...]:
        said: list[str] = []
        if "opening" in self.states:
            said.append(with_side("opening", *_sided(self.opening)))
        if "sides" in self.states:
            said.append(f"debits in the period {self.debits:,.2f}")
            said.append(f"credits in the period {self.credits:,.2f}")
        if "net" in self.states:
            said.append(f"net movement in the period, debits less credits, {self.net:,.2f}")
        if "closing" in self.states:
            said.append(with_side("closing", *_sided(self.closing)))
        return tuple(said)


def _sided(net: Decimal) -> tuple[Decimal, str]:
    return abs(net), "Dr" if net > 0 else "Cr" if net < 0 else ""


def totals_by_role(accounts: Iterable[object]) -> list[Totals]:
    """The accounts summed by the role they carry and whose word it rests on.

    Confirmed and proposed are kept apart even where the role is the same: a
    total that mixed them would read as the books' when part of it is a
    model's reading. Ordered confirmed first, then proposed, then the accounts
    nothing has been said about, and by size within each.
    """
    grouped: dict[tuple[AccountRole | None, Standing], Totals] = {}
    for account in accounts:
        role, held = standing(account)
        key = (role, held)
        if key not in grouped:
            grouped[key] = Totals(role=role, held=held)
        grouped[key].add(account)
    order = {Standing.CONFIRMED: 0, Standing.PROPOSED: 1, Standing.NONE: 2}
    return sorted(
        grouped.values(),
        key=lambda found: (order[found.held], -(abs(found.debits) + abs(found.credits) + abs(found.net))),
    )


def activity(account: object) -> Decimal:
    """How much an account moved and holds, for choosing which to name first."""
    columns = ("period_debit", "period_credit", "period_net")
    moved = sum((abs(getattr(account, name, None) or ZERO) for name in columns), ZERO)
    held = balance(getattr(account, "closing_debit", None), getattr(account, "closing_credit", None))
    return moved + (held[0] if held else ZERO)
