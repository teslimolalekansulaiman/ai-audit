"""Invoice-number series, as structure rather than meaning.

A reference like ``INV-2025-0413`` is a prefix and a running number, and both
the pattern rules and the spec rules read it that way to ask the same question:
does the numbering run unbroken, and where does it not? That is parsing, so it
is deterministic and it lives in one place - a series is grouped by the same
rule and bounded by the same rule wherever it is read, because a threshold
written down twice becomes two thresholds.

Nothing here decides whether a gap is a finding. It says which numbers are
absent and whether the numbers are a sequence at all.

**The grouping lives here too.** It used to be written twice, once per rule
family, and only one of the two learned that a series can be written in digits.
So the same register, read by the same engine, had its numbering tested by one
check and declined by the other - and the chat, handed the check that declined,
worked the series out for itself and had its answer withheld for quoting
figures nobody measured. :func:`read` is the one reading both families start
from, and so does anything that answers a question about a numbering.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field

#: How far a series may spread before it stops being one running sequence,
#: expressed as a multiple of the numbers present rather than as a fixed span.
#: What makes a sequence testable is that the file accounts for most of it, and
#: a register holding one slice of a longer series is still a sequence: a month
#: of an annual numbering is about eight per cent present and must still be
#: tested. The bound is here to exclude the absurd, not to judge how dense a
#: real register should be, so it is deliberately loose.
SPARSEST_SEQUENCE = 100


def spans_a_sequence(numbers: set[int] | list[int]) -> bool:
    """Whether these numbers are plausibly one running series.

    A series is grouped by the prefix its references share, and a reference
    carrying no letters has an empty prefix - so a register numbered 1001..1200
    with a single nine-digit reference among it groups all of them together and
    spans nine hundred million. Twenty invoices spread over nine hundred
    million are not a numbering with nine hundred million gaps in it; they are
    references that happen to end in digits.

    Reporting those as absent invoices would read as a finding about the
    taxpayer when it is an artefact of how the references were grouped.
    """
    if not numbers:
        return False
    return (max(numbers) - min(numbers) + 1) <= SPARSEST_SEQUENCE * len(numbers)


def absent_runs(ordered: list[int]) -> list[tuple[int, int]]:
    """The gaps between consecutive numbers, as inclusive (first, last) runs.

    Derived from the numbers that are present, never by enumerating the ones
    that are not. Building the full range in order to subtract from it costs
    memory in proportion to the highest reference in the file rather than to
    the number of invoices in it: on one register that meant a set of roughly
    two hundred and thirty million integers - thirteen gigabytes - for a few
    hundred rows, and the container was killed before the rule returned.
    """
    runs: list[tuple[int, int]] = []
    for previous, current in zip(ordered, ordered[1:], strict=False):
        if current - previous > 1:
            runs.append((previous + 1, current - 1))
    return runs


def missing_count(ordered: list[int]) -> int:
    """How many numbers the series skips, by arithmetic rather than by counting."""
    if not ordered:
        return 0
    return (ordered[-1] - ordered[0] + 1) - len(ordered)


#: The most leading digits that may be taken as a series rather than a counter.
#: A counter needs room to run: taking nine of a nine-digit reference would make
#: every invoice its own series, and a series of one tests nothing while passing
#: every check. Four is what the real numberings carry - two for the year and
#: two for the series within it - and the search below stops at the shortest
#: stem that works anyway, so this only bounds how far it looks.
LONGEST_NUMERIC_STEM = 4


def numeric_stem(numbers: list[int] | set[int]) -> int | None:
    """How many leading digits of these references name the series, if any.

    A reference like ``INV-0413`` wears its series in letters and is split on
    them. A great many systems write it in digits instead - ``250300028`` is
    year 25, series 03, invoice 28 - and to a parser that groups on letters
    every one of those is the same empty prefix. One register of 111 invoices
    then grouped as a single series running from 250200374 to 251300004: a span
    of 1.1 million over 111 numbers, which :func:`spans_a_sequence` rejects, so
    the sequence check declined on a file whose numbering is perfectly dense.

    Found rather than assumed, and only where the population as a whole is not
    already a sequence. The shortest stem that leaves every group a sequence is
    taken, so a register that needs no splitting is never split and a register
    that does is split as little as will serve. Nothing is chosen to make the
    answer come out: the test is the same bound applied to each group, and a
    stem that leaves an absurd group fails exactly as the whole did.

    Returns None where no stem works, which is the honest answer for references
    that merely end in digits. The caller then declines, as it did before.
    """
    present = sorted(numbers)
    if len(present) < 2 or spans_a_sequence(present):
        return None

    width = len(str(present[0]))
    if any(len(str(number)) != width for number in present):
        # Mixed widths are not one numbering written two ways; they are
        # references that happen to be numeric. Splitting them on leading
        # digits would group by magnitude.
        return None

    for stem in range(1, min(LONGEST_NUMERIC_STEM, width - 1) + 1):
        grouped: dict[str, list[int]] = {}
        for number in present:
            grouped.setdefault(str(number)[:stem], []).append(number)
        if len(grouped) < 2:
            continue
        if all(spans_a_sequence(group) for group in grouped.values()):
            return stem
    return None


#: A reference as what precedes its running number and the running number.
#: Non-greedy on the prefix, so every trailing digit belongs to the number.
_REFERENCE = re.compile(r"^(?P<prefix>.*?)(?P<number>\d+)\s*$")


def parse(reference: str | None) -> tuple[str, str] | None:
    """A reference split into its prefix and the digits of its running number.

    The digits are returned as written, leading zeros and all, because how wide
    the taxpayer writes a number is part of how an absent one should be named.
    """
    if reference is None:
        return None
    text = str(reference).strip()
    if not text:
        return None
    match = _REFERENCE.match(text)
    if match is None:
        return None
    return match.group("prefix"), match.group("number")


@dataclass(frozen=True, slots=True, eq=False)
class Series:
    """One numbering, and the numbers of it a file holds.

    ``prefix`` is what the references write before the running number. ``stem``
    is the leading digits that name the series where the numbering is written in
    digits - ``2502`` of ``250200374`` - and empty where the letters say it. The
    running number keeps its stem: ``250200374`` is the number, and the stem is
    how it was grouped, never something to be written in front of it again.
    """

    prefix: str
    stem: str
    #: Each number present, with the reference that carried it as written.
    written: Mapping[int, str] = field(default_factory=dict)
    #: The widest running number seen, so an absent number is padded the way
    #: the series pads the ones that are present.
    width: int = 0

    @property
    def name(self) -> str:
        """The series as a reader would name it: ``INV-``, ``2502``, or empty."""
        return f"{self.prefix}{self.stem}"

    @property
    def numbers(self) -> list[int]:
        return sorted(self.written)

    def __len__(self) -> int:
        return len(self.written)

    def reference(self, number: int) -> str:
        """How the taxpayer writes this number.

        As written where the file holds it. An absent number has no written form,
        so it is given the series' own: its prefix, padded to its width.
        """
        held = self.written.get(number)
        if held is not None:
            return held
        return f"{self.prefix}{number:0{self.width}d}"

    def is_sequence(self) -> bool:
        return spans_a_sequence(self.numbers)

    def absent(self) -> list[tuple[int, int]]:
        return absent_runs(self.numbers)

    def missing(self) -> int:
        return missing_count(self.numbers)


@dataclass(frozen=True, slots=True)
class Numbering:
    """Every series a set of references runs in, and which series each is in."""

    series: tuple[Series, ...] = ()
    #: Each reference as written, against the series it was read into.
    placed: Mapping[str, Series] = field(default_factory=dict)
    #: References with no running number to read - ``A/B/C`` - counted rather
    #: than dropped, so a reading that skipped them can say how many it did.
    unnumbered: int = 0

    def of(self, reference: str | None) -> Series | None:
        """The series a reference was read into, or None if it carries no number."""
        if reference is None:
            return None
        return self.placed.get(str(reference).strip())


def read(references: Iterable[str | None], *, shortest: int = 1) -> Numbering:
    """The numberings these references run in.

    Grouped on the letters first, then - where a group's numbers are too far
    apart to be one running sequence - on the leading digits that name the
    series, as :func:`numeric_stem` finds them. A group that needs no splitting
    is never split.

    ``shortest`` is the fewest digits a running number may have and still count.
    A caller whose population holds references like ``2025-01-15`` - a date, read
    as the fifteenth number of a series called ``2025-01-`` - says how many it
    needs before a tail is a number rather than a day.
    """
    grouped: dict[str, dict[int, str]] = {}
    widths: dict[str, int] = {}
    seen: list[tuple[str, str, int]] = []
    unnumbered = 0
    for reference in references:
        parsed = parse(reference)
        if parsed is None:
            if reference is not None and str(reference).strip():
                unnumbered += 1
            continue
        prefix, digits = parsed
        if len(digits) < shortest:
            unnumbered += 1
            continue
        text, number = str(reference).strip(), int(digits)
        # The first spelling of a number is the one it is shown by; a second -
        # "0413" beside "413" - is the same invoice and is placed with it.
        grouped.setdefault(prefix, {}).setdefault(number, text)
        widths[prefix] = max(widths.get(prefix, 0), len(digits))
        seen.append((text, prefix, number))

    series: list[Series] = []
    home: dict[tuple[str, int], Series] = {}
    for prefix, written in grouped.items():
        stem = numeric_stem(written.keys())
        if stem is None:
            parts = {"": written}
        else:
            parts = {}
            for number, as_written in written.items():
                parts.setdefault(str(number)[:stem], {})[number] = as_written
        for leading, part in parts.items():
            one = Series(prefix=prefix, stem=leading, written=part, width=widths[prefix])
            series.append(one)
            for number in part:
                home[(prefix, number)] = one

    placed = {text: home[(prefix, number)] for text, prefix, number in seen}

    series.sort(key=lambda item: (item.prefix, item.stem))
    return Numbering(series=tuple(series), placed=placed, unnumbered=unnumbered)
