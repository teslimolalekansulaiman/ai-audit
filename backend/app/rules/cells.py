"""What a file had in the cell a check needed, on a line where the value did not read.

A field that is None on a line is one of three things, and they are different
findings: a cell the file left empty, a cell it filled with something that is
not a value of the field's kind - a date of "31/02/2025" - and a column no line
of the file fills at all. A check that says only "no readable date" has said
none of them, and the auditor has to open the workbook to find out which.

Read from each line's cells as the file wrote them (``cells`` on every line a
rule reads), so this says what is there and never what it should have been.
"""

from __future__ import annotations

from collections.abc import Iterable

#: The cell is there and empty, on a file whose other lines fill it.
EMPTY = "(empty cell)"
#: No line of the file fills this column, so there is no cell to quote.
NOWHERE = "(not stated on any line of the file)"


class Cells:
    """Which columns any line of one population fills, read once.

    Once rather than per line: whether a column is empty here or empty
    everywhere is a question about the whole population, and asking it of
    every line in turn would read the population once for each of its lines.
    """

    def __init__(self, lines: Iterable[object]):
        self._filled = {column for line in lines for column in (getattr(line, "cells", None) or {})}

    def of(self, line: object, column: str) -> str:
        """The cell as written, or which of the two kinds of nothing it is."""
        cell = (getattr(line, "cells", None) or {}).get(column)
        if cell:
            return cell
        return EMPTY if column in self._filled else NOWHERE
