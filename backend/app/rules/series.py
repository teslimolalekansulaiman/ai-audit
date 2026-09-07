"""Invoice-number series, as structure rather than meaning.

A reference like ``INV-2025-0413`` is a prefix and a running number, and both
the pattern rules and the spec rules read it that way to ask the same question:
does the numbering run unbroken, and where does it not? That is parsing, so it
is deterministic and it lives in one place - a series is grouped by the same
rule and bounded by the same rule wherever it is read, because a threshold
written down twice becomes two thresholds.

Nothing here decides whether a gap is a finding. It says which numbers are
absent and whether the numbers are a sequence at all.
"""

from __future__ import annotations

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
