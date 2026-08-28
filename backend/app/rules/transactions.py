"""Matching one population of transactions against another, line by line.

The aggregate reconciliations answer *how much*. This answers *which*, and the
two fail differently: a register and an invoice extract can agree to the riyal
while describing different transactions, and only a line-level comparison says
so.

§11 puts one requirement above the rest, and it is a requirement about honesty
rather than about matching:

    Matching must support composite keys and ambiguity. A column named
    invoice_number is not presumed unique. Return AMBIGUOUS_MATCH rather than
    silently choosing a candidate.

That is the whole design. An invoice reference appearing twice on one side and
once on the other has no correct pairing, and every way of picking one is a
guess that will read as a fact downstream - the register said 4,000 and the
invoice said 4,600, therefore a discrepancy of 600, when the truth is that
nobody knows which of two lines the invoice belongs to. This module widens the
key instead: where the reference alone does not identify a line, it tries the
reference with the amount, and where that still does not, it reports the
candidates and refuses to choose.

Two further things it does not do. It never normalises a reference beyond
trimming and case - stripping leading zeros or a branch prefix would be
deciding that two differently-numbered documents are the same one, which is an
assumption about a numbering convention this engine is not entitled to make.
And it reports a field difference only where both sides carry the field: an
extract without a VAT column produces no VAT differences, rather than a
difference against nothing.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal
from enum import StrEnum


class MatchState(StrEnum):
    """What became of one reference across the two populations."""

    #: Exactly one line on each side, identified by the key.
    MATCHED = "MATCHED"
    #: The key does not identify a single line. Never resolved by guessing.
    AMBIGUOUS = "AMBIGUOUS"
    #: In the first population and not the second.
    ONLY_LEFT = "ONLY_LEFT"
    #: In the second and not the first - cleared but never booked, typically.
    ONLY_RIGHT = "ONLY_RIGHT"


#: The fields tried, in order, until a reference identifies one line on each
#: side. The reference alone first, because that is what an auditor means by an
#: invoice number; the amount second, because two lines sharing a reference and
#: an amount are indistinguishable by anything this engine can see.
KEY_LADDER: tuple[tuple[str, ...], ...] = (("reference",), ("reference", "amount"))


@dataclass(frozen=True, slots=True)
class Line:
    """One transaction as one of the two sources states it."""

    reference: str
    amount: Decimal | None = None
    vat: Decimal | None = None
    when: date | None = None
    counterparty: str = ""
    #: Where this came from, for pointing an auditor back at it.
    row_number: int | None = None

    def key(self, fields: Sequence[str]) -> tuple:
        parts: list[object] = []
        for name in fields:
            if name == "reference":
                parts.append(self.reference)
            elif name == "amount":
                parts.append(self.amount)
            else:  # pragma: no cover - the ladder has no other fields
                parts.append(getattr(self, name, None))
        return tuple(parts)


@dataclass(frozen=True, slots=True)
class Difference:
    """One field on which two matched lines disagree."""

    field: str
    label: str
    left: object
    right: object
    #: Set for money and only for money, so a caller can total them.
    delta: Decimal | None = None


@dataclass(frozen=True, slots=True)
class Pairing:
    """One reference, and what the two populations say about it."""

    reference: str
    state: MatchState
    #: Which fields it took to identify the line. Longer than ("reference",)
    #: means the reference alone was not unique and the amount separated them.
    key_fields: tuple[str, ...] = ("reference",)
    left: tuple[Line, ...] = ()
    right: tuple[Line, ...] = ()
    differences: tuple[Difference, ...] = ()
    #: Why it could not be resolved, where it could not.
    reason: str = ""

    @property
    def agrees(self) -> bool:
        return self.state is MatchState.MATCHED and not self.differences


@dataclass(slots=True)
class Comparison:
    """Two populations, line by line."""

    left_label: str = ""
    right_label: str = ""
    pairs: list[Pairing] = field(default_factory=list)

    def of(self, *states: MatchState) -> list[Pairing]:
        return [pair for pair in self.pairs if pair.state in states]

    @property
    def matched(self) -> list[Pairing]:
        return self.of(MatchState.MATCHED)

    @property
    def ambiguous(self) -> list[Pairing]:
        return self.of(MatchState.AMBIGUOUS)

    @property
    def only_left(self) -> list[Pairing]:
        return self.of(MatchState.ONLY_LEFT)

    @property
    def only_right(self) -> list[Pairing]:
        return self.of(MatchState.ONLY_RIGHT)

    @property
    def differing(self) -> list[Pairing]:
        return [pair for pair in self.matched if pair.differences]

    def reading(self) -> str:
        """What the comparison establishes, in the auditor's terms."""
        if not self.pairs:
            return (
                f"Neither {self.left_label.lower()} nor {self.right_label.lower()} carries a "
                f"transaction reference to match on, so nothing could be compared line by line."
            )

        parts = [
            f"{len(self.matched)} reference(s) matched one-to-one, "
            f"{len(self.differing)} of them differing on at least one field."
        ]
        if self.only_left:
            parts.append(f"{len(self.only_left)} appear only in {self.left_label.lower()}.")
        if self.only_right:
            parts.append(f"{len(self.only_right)} appear only in {self.right_label.lower()}.")
        if self.ambiguous:
            parts.append(
                f"{len(self.ambiguous)} could not be matched to a single line and are reported "
                f"as ambiguous rather than paired off - the reference does not identify one "
                f"transaction, and choosing between the candidates would invent the answer."
            )
        return " ".join(parts)


def compare(
    left: Iterable[Line],
    right: Iterable[Line],
    *,
    left_label: str = "the register",
    right_label: str = "the invoices",
) -> Comparison:
    """Every reference in either population, and what became of it.

    References are normalised here rather than by the caller. A call site that
    forgot would report every line as present in one population and absent from
    the other, purely because one export upper-cases its invoice numbers - and
    that reads on screen as a taxpayer who booked nothing they cleared.
    """
    built = Comparison(left_label=left_label, right_label=right_label)
    remaining_left = _normalised(left)
    remaining_right = _normalised(right)

    by_reference_left = _group(remaining_left, ("reference",))
    by_reference_right = _group(remaining_right, ("reference",))

    for reference in sorted(set(by_reference_left) | set(by_reference_right)):
        ours = by_reference_left.get(reference, [])
        theirs = by_reference_right.get(reference, [])
        built.pairs.extend(_resolve(reference[0], ours, theirs))
    return built


def _resolve(reference: str, left: list[Line], right: list[Line]) -> list[Pairing]:
    """One reference, resolved as far as the data allows and no further."""
    if left and not right:
        return [Pairing(reference=reference, state=MatchState.ONLY_LEFT, left=tuple(left))]
    if right and not left:
        return [Pairing(reference=reference, state=MatchState.ONLY_RIGHT, right=tuple(right))]

    if len(left) == 1 and len(right) == 1:
        return [_pair(reference, left[0], right[0], ("reference",))]

    # The reference does not identify a line on at least one side. Widen the
    # key before giving up - two lines sharing a reference but not an amount
    # are separable, and separating them is not a guess.
    return _widen(reference, left, right)


def _widen(reference: str, left: list[Line], right: list[Line]) -> list[Pairing]:
    """A second field, tried only because the first was not enough."""
    fields = KEY_LADDER[-1]
    ours = _group(left, fields)
    theirs = _group(right, fields)
    built: list[Pairing] = []
    unresolved_left: list[Line] = []
    unresolved_right: list[Line] = []

    for key in sorted(set(ours) | set(theirs), key=lambda value: str(value)):
        mine = ours.get(key, [])
        yours = theirs.get(key, [])
        if len(mine) == 1 and len(yours) == 1:
            built.append(_pair(reference, mine[0], yours[0], fields))
            continue
        unresolved_left.extend(mine)
        unresolved_right.extend(yours)

    if unresolved_left or unresolved_right:
        built.append(
            Pairing(
                reference=reference,
                state=MatchState.AMBIGUOUS,
                key_fields=fields,
                left=tuple(unresolved_left),
                right=tuple(unresolved_right),
                reason=_why_ambiguous(reference, unresolved_left, unresolved_right),
            )
        )
    return built


def _why_ambiguous(reference: str, left: Sequence[Line], right: Sequence[Line]) -> str:
    return (
        f"'{reference}' appears on {len(left)} line(s) in the first population and "
        f"{len(right)} in the second, and the amounts do not separate them. Any pairing "
        f"would be a choice this engine cannot defend, so none is made - ask for a register "
        f"carrying a unique line reference, or resolve these by hand."
    )


def _pair(reference: str, left: Line, right: Line, fields: tuple[str, ...]) -> Pairing:
    return Pairing(
        reference=reference,
        state=MatchState.MATCHED,
        key_fields=fields,
        left=(left,),
        right=(right,),
        differences=_differences(left, right),
    )


def _differences(left: Line, right: Line) -> tuple[Difference, ...]:
    """Where two matched lines disagree, on the fields both of them carry.

    A field absent from either side produces no difference. An extract with no
    VAT column has not disagreed about VAT; it has said nothing about it, and
    reporting that as a discrepancy is the false positive rule 2 exists to
    prevent.
    """
    found: list[Difference] = []

    if left.amount is not None and right.amount is not None and left.amount != right.amount:
        found.append(
            Difference(
                field="amount",
                label="Amount excluding VAT",
                left=left.amount,
                right=right.amount,
                delta=left.amount - right.amount,
            )
        )
    if left.vat is not None and right.vat is not None and left.vat != right.vat:
        found.append(
            Difference(
                field="vat",
                label="VAT",
                left=left.vat,
                right=right.vat,
                delta=left.vat - right.vat,
            )
        )
    if left.when is not None and right.when is not None and left.when != right.when:
        found.append(Difference(field="date", label="Date", left=left.when, right=right.when))

    ours = (left.counterparty or "").strip()
    theirs = (right.counterparty or "").strip()
    if ours and theirs and ours.casefold() != theirs.casefold():
        found.append(Difference(field="counterparty", label="Counterparty", left=ours, right=theirs))
    return tuple(found)


def _group(lines: Sequence[Line], fields: tuple[str, ...]) -> dict[tuple, list[Line]]:
    grouped: dict[tuple, list[Line]] = {}
    for line in lines:
        grouped.setdefault(line.key(fields), []).append(line)
    return grouped


def _normalised(lines: Iterable[Line]) -> list[Line]:
    """Every line with its reference as it will be compared, blanks dropped.

    A line carrying no reference is left out rather than grouped under the
    empty key: two blanks are not the same transaction, and pairing them would
    manufacture a match out of a missing column.
    """
    built: list[Line] = []
    for line in lines:
        reference = normalise(line.reference)
        if not reference:
            continue
        built.append(line if line.reference == reference else replace(line, reference=reference))
    return built


def normalise(reference: object) -> str:
    """A reference as it will be compared.

    Trimmed and upper-cased, and nothing else. Stripping leading zeros or a
    branch prefix would be deciding that two differently-numbered documents are
    the same document, which is an assumption about this taxpayer's numbering
    that no file in evidence supports.
    """
    return str(reference or "").strip().upper()
