"""Which debit/credit pair of a trial balance is which, where the headings do not say.

A trial balance exported with its three tiers under identical headings -
مدين | دائن | مدين | دائن | مدين | دائن, with no group row above them - says
nothing about which pair is the opening balance, which the period's movement
and which the closing balance. The mapper cannot tell them apart and asks; an
auditor answering from the convention of the export they happen to know, and a
remembered answer applied to the next file with the same headings, are both
guesses about a property the file states for itself.

Because it does. On every account the opening balance and the movement add up
to the closing balance, so the pair that is the sum of the other two is the
closing balance - on every row, or the reading is refused. Which of the other
two is the movement is the second fact the file states: a balance stands on
one side of an account, and a movement may stand on both, so a pair with
two-sided rows is the movement. Where neither pair shows that, the order rests
on position - opening first, as every export the identity has held for writes
it - and the binding says that is what it rests on.

Only the six tier columns, only where their headings repeat and say no more,
and only on a sheet whose arithmetic proves it. Anything less is left to the
auditor exactly as before.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ..domain.documents import DocumentKind
from ..domain.money import money
from .mapper import (
    EXACT,
    ColumnShape,
    FieldBinding,
    Mapping,
    Resolution,
    map_headers,
    normalise_header,
    score,
)

#: The tiers, in the order an export writes them, each as its two fields.
TIERS: tuple[tuple[str, str], ...] = (
    ("opening_debit", "opening_credit"),
    ("period_debit", "period_credit"),
    ("closing_debit", "closing_credit"),
)

#: What an account's sum may be out by before it is not the sum. A cent, the
#: rounding a two-place export introduces when it rounds each tier separately.
_ROUNDING = Decimal("0.01")
#: Accounts the identity has to hold on before it proves anything.
_ENOUGH = 2

_TIER_FIELDS = frozenset(field for tier in TIERS for field in tier)


@dataclass(frozen=True, slots=True)
class Proof:
    """The pairs, in tier order, and what established them."""

    #: Each tier's (debit, credit) column, opening first.
    pairs: tuple[tuple[int, int], tuple[int, int], tuple[int, int]]
    accounts: int
    #: Whether which of the first two is the movement rests on position alone.
    by_position: bool

    @property
    def note(self) -> str:
        movement = (
            "and the opening balance is taken to be the first of the other two pairs, as the "
            "export writes it - neither shows an account posted on both sides, which is what "
            "would have said which is the movement"
            if self.by_position
            else "and the movement is the pair with accounts posted on both sides, which a balance never is"
        )
        return (
            f"Read from the file's own arithmetic: on every one of {self.accounts} account(s) "
            f"two of the three debit/credit pairs add up to the third, so the third is the "
            f"closing balance, {movement}."
        )


def repeated_pairs(mapping: Mapping) -> list[tuple[int, int]] | None:
    """The three (debit, credit) column pairs, where the headings repeat and say no more.

    Three columns under one heading that reads as a debit and three under one
    that reads as a credit, alternating. Any other arrangement is not this
    layout, and is left to the headings and the auditor.
    """
    normalised = [normalise_header(header) for header in mapping.headers]
    groups: dict[str, list[int]] = {}
    for index, text in enumerate(normalised):
        if text:
            groups.setdefault(text, []).append(index)
    debit = credit = None
    for text, columns in groups.items():
        if len(columns) != 3:
            continue
        if _reads_as(text, "period_debit"):
            debit = columns
        elif _reads_as(text, "period_credit"):
            credit = columns
    if debit is None or credit is None:
        return None
    pairs = list(zip(debit, credit, strict=True))
    ordered = sorted(debit + credit)
    # Alternating, so each pair is two neighbouring columns of one tier.
    if any(abs(ordered.index(d) - ordered.index(c)) != 1 for d, c in pairs):
        return None
    return pairs


def _reads_as(text: str, field: str) -> bool:
    from .canonical import schema_for

    canonical = next(f for f in schema_for(DocumentKind.TRIAL_BALANCE) if f.name == field)
    return any(score(text, alias) >= EXACT for alias in canonical.aliases)


def adds_up(pairs: list[tuple[int, int]], body: list[list[object]]) -> bool:
    """Whether opening plus movement is closing on every account, pairs in tier order."""
    nets = _nets(pairs, body)[0]
    return bool(nets) and all(abs(row[0] + row[1] - row[2]) <= _ROUNDING for row in nets)


def _nets(
    pairs: list[tuple[int, int]], body: list[list[object]]
) -> tuple[list[tuple[Decimal, ...]], list[int]]:
    """Each account's net per pair, and how many accounts each pair posts on both sides."""
    nets: list[tuple[Decimal, ...]] = []
    two_sided = [0] * len(pairs)
    for row in body:
        cells = [(_figure(row, d), _figure(row, c)) for d, c in pairs]
        if all(debit is None and credit is None for debit, credit in cells):
            continue
        for tier, (debit, credit) in enumerate(cells):
            if debit and credit:
                two_sided[tier] += 1
        nets.append(tuple((debit or Decimal(0)) - (credit or Decimal(0)) for debit, credit in cells))
    return nets, two_sided


def prove(pairs: list[tuple[int, int]], body: list[list[object]]) -> Proof | None:
    """The tier order the arithmetic establishes, or None where it does not.

    Every row carrying a figure in any of the six columns is tested, and one
    that does not add up refuses the reading: a sheet where the identity holds
    on most rows is a sheet whose layout is something else.
    """
    nets, two_sided = _nets(pairs, body)
    if len(nets) < _ENOUGH:
        return None

    for closing in (2, 0, 1):
        first, second = (tier for tier in range(3) if tier != closing)
        if not all(abs(row[first] + row[second] - row[closing]) <= _ROUNDING for row in nets):
            continue
        # The sum has to say something: a sheet of zeros adds up whichever way.
        if not any(row[closing] and (row[first] or row[second]) for row in nets):
            return None
        if two_sided[closing]:
            return None  # a balance stands on one side
        if two_sided[second] and not two_sided[first]:
            opening, movement, by_position = first, second, False
        elif two_sided[first] and not two_sided[second]:
            opening, movement, by_position = second, first, False
        elif not two_sided[first] and not two_sided[second]:
            opening, movement, by_position = first, second, True
        else:
            return None  # both posted on both sides: neither is a balance
        return Proof(
            pairs=(pairs[opening], pairs[movement], pairs[closing]),
            accounts=len(nets),
            by_position=by_position,
        )
    return None


def _kept(mapping: Mapping) -> dict[str, int | None]:
    """What a remembered layout settled outside the six, its absences included."""
    kept: dict[str, int | None] = {b.field: None for b in mapping.bindings if b.absent}
    kept.update(
        {
            b.field: b.column_index
            for b in mapping.bindings
            if b.resolution is Resolution.PROFILE and b.field not in _TIER_FIELDS
        }
    )
    return kept


def bind(
    mapping: Mapping,
    body: list[list[object]],
    *,
    filled: frozenset[int] | None = None,
    shapes: dict[int, ColumnShape] | None = None,
) -> Mapping:
    """The mapping, with the tiers bound where the arithmetic proves them.

    Re-mapped through the profile path so every other field is decided against
    the six columns being spoken for, exactly as an answer would be - and then
    marked as proved rather than as remembered, because nothing was.
    """
    pairs = repeated_pairs(mapping)
    if pairs is None:
        return mapping
    by = mapping.by_field()
    if all(by.get(field) is not None and by[field].bound for tier in TIERS for field in tier):
        held = [(by[debit].column_index, by[credit].column_index) for debit, credit in TIERS]
        remembered = all(by[field].resolution is Resolution.PROFILE for tier in TIERS for field in tier)
        if not remembered or adds_up(held, body):
            return mapping
        # A layout remembered for these headings that this file's arithmetic
        # does not bear out. The headings are the same on every export that
        # writes three bare pairs, so the memory was never evidence about which
        # pair is which - only the sums are, and here they disagree. The six
        # are put back to the headings, and proved or asked about.
        mapping = map_headers(
            list(mapping.headers),
            mapping.document_kind,
            header_row=mapping.header_row,
            profile=_kept(mapping),
            filled=filled,
            shapes=shapes,
        )
    proof = prove(pairs, body)
    if proof is None:
        return mapping

    chosen = {
        field: column
        for (debit_field, credit_field), (debit, credit) in zip(TIERS, proof.pairs, strict=True)
        for field, column in ((debit_field, debit), (credit_field, credit))
    }
    # Whatever a remembered layout settled for the other fields still stands.
    remapped = map_headers(
        list(mapping.headers),
        mapping.document_kind,
        header_row=mapping.header_row,
        profile={**_kept(mapping), **chosen},
        filled=filled,
        shapes=shapes,
    )
    bindings = tuple(
        FieldBinding(
            field=binding.field,
            resolution=Resolution.PROVED,
            column_index=binding.column_index,
            header=binding.header,
            confidence=1.0,
            note=proof.note,
        )
        if binding.field in chosen
        else binding
        for binding in remapped.bindings
    )
    return Mapping(
        document_kind=remapped.document_kind,
        header_row=remapped.header_row,
        headers=remapped.headers,
        fingerprint=remapped.fingerprint,
        bindings=bindings,
    )


def _figure(row: list[object], index: int) -> Decimal | None:
    cell = row[index] if 0 <= index < len(row) else None
    return money(cell)
