"""Getting the words off a legal PDF in the order they were written.

A PDF stores where each glyph was drawn, not what the sentence was. For
left-to-right text the difference rarely shows. For Arabic it decides whether
the extraction is usable at all: the producer lays the line out right-to-left,
so a naive reader returns the characters backwards, and the two ZATCA sources
this was built against return *some* runs backwards and some forwards within
one line. Neither is a corrupt file; both are what the format allows.

So the text is rebuilt from geometry rather than read off the stream:

1. Characters are grouped into lines by vertical position.
2. Each line is ordered by horizontal position - right to left where the page
   is Arabic, left to right where it is not.
3. Runs of digits and Latin letters inside an Arabic line are reversed back,
   because those render left-to-right inside right-to-left text. This is not
   cosmetic: ``(30)`` extracted as ``)03(`` is a different number of days.
4. Combining marks are re-attached to the letter they sit on, which the
   vertical grouping would otherwise strand on a line of their own.

A page that yields no characters is reported as needing another route rather
than returned empty, because an empty page and a scanned page look identical
downstream and only one of them is a document that was ingested correctly.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from io import BytesIO

from ..text import ARABIC_RANGE, LATIN_RANGE, repair_encoding

#: Vertical tolerance for grouping characters into one line, as a fraction of
#: the median character height on the page. Superscripts, footnote markers and
#: combining marks sit slightly off the baseline; a fixed tolerance in points
#: fails on any document that changes size.
_LINE_TOLERANCE = 0.5

#: Characters that render left-to-right inside right-to-left text.
_LTR_STRONG = {"L", "EN"}

#: Weak and neutral classes that belong to a left-to-right run when they sit
#: between two characters of it - a decimal point, a slash in a date, a space
#: between two figures.
_LTR_JOINING = {"ES", "ET", "CS", "WS", "ON", "BN"}

#: A bracket pair around a left-to-right run appears mirrored after the
#: right-to-left ordering, so it is taken into the run and un-mirrored with it.
_MIRRORED_PAIRS = {")": "(", "]": "[", "}": "{", "»": "«", ">": "<"}

#: Every bracket, with its mirror. A bracket inside right-to-left text is drawn
#: with its mirrored glyph, and that is the character the extraction gets back:
#: "(مكرر)" comes out as ")مكرر(". Reversing it would reverse the Arabic too, so
#: the bracket is mirrored where it stands - unless it was already put right by
#: being reversed with a number run.
_MIRROR = {
    "(": ")",
    ")": "(",
    "[": "]",
    "]": "[",
    "{": "}",
    "}": "{",
    "«": "»",
    "»": "«",
    "<": ">",
    ">": "<",
}


@dataclass(frozen=True, slots=True)
class Line:
    """One visual line, in reading order."""

    text: str
    page_number: int
    top: float
    bottom: float
    x0: float
    x1: float
    size: float
    #: ``rtl`` or ``ltr``: which way this line was ordered.
    direction: str

    @property
    def blank(self) -> bool:
        return not self.text.strip()


@dataclass(frozen=True, slots=True)
class Page:
    number: int
    lines: tuple[Line, ...]
    width: float
    height: float
    #: Set when the page carried no extractable characters at all.
    needs_text_layer: bool = False

    @property
    def text(self) -> str:
        return "\n".join(line.text for line in self.lines)


@dataclass(slots=True)
class Extraction:
    pages: list[Page] = field(default_factory=list)
    #: Pages with no text layer, in page order. Empty for a searchable PDF.
    scanned_pages: list[int] = field(default_factory=list)
    #: What the extractor wants recorded on the ingestion report.
    warnings: list[str] = field(default_factory=list)

    @property
    def page_count(self) -> int:
        return len(self.pages)


def _direction(text: str) -> str:
    return "rtl" if len(ARABIC_RANGE.findall(text)) > len(LATIN_RANGE.findall(text)) else "ltr"


def _median(values: list[float]) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    return ordered[len(ordered) // 2]


def _resolve_number_runs(classes: list[str], text: str) -> list[str]:
    """Applies the two weak-type rules that decide what belongs to a number.

    A European terminator next to a number is part of it (``15%``), and a
    separator between two numbers is part of them (``1,000``, ``1/2``). Without
    these the percent sign and the thousands separator get left behind on the
    other side of the figure when the run is put back in order.
    """
    resolved = list(classes)
    for index, kind in enumerate(classes):
        if kind in {"ES", "CS"}:
            before = resolved[index - 1] if index else None
            after = classes[index + 1] if index + 1 < len(classes) else None
            if before == "EN" and after == "EN":
                resolved[index] = "EN"
        elif kind == "ET":
            before = resolved[index - 1] if index else None
            after = classes[index + 1] if index + 1 < len(classes) else None
            if before == "EN" or after == "EN":
                resolved[index] = "EN"
    return resolved


def _reverse_ltr_runs(text: str) -> str:
    """Un-reverses the digit and Latin runs inside a right-to-left line.

    Ordering the line right-to-left puts every character in logical order
    except these: they were laid out left-to-right, so reading the line
    backwards reads them backwards too. Neutral characters at the edge of such
    a run belong to the surrounding right-to-left text and are left where they
    are - the exception is a bracket pair enclosing the run, which was mirrored
    on the way out and is put back with it.
    """
    if not text:
        return text
    classes = _resolve_number_runs([unicodedata.bidirectional(char) for char in text], text)
    result = list(text)
    length = len(text)
    reversed_spans: list[range] = []
    index = 0

    while index < length:
        if classes[index] not in _LTR_STRONG:
            index += 1
            continue

        # Extend only as far as the last strong character: trailing neutrals
        # belong to the right-to-left text around the run.
        end = index
        cursor = index
        while cursor < length:
            if classes[cursor] in _LTR_STRONG:
                end = cursor
            elif classes[cursor] not in _LTR_JOINING:
                break
            cursor += 1

        start, stop = index, end + 1
        if (
            start > 0
            and stop < length
            and text[start - 1] in _MIRRORED_PAIRS
            and text[stop] == _MIRRORED_PAIRS[text[start - 1]]
        ):
            start, stop = start - 1, stop + 1

        result[start:stop] = list(reversed(result[start:stop]))
        reversed_spans.append(range(start, stop))
        index = end + 1

    already_ordered = {position for span in reversed_spans for position in span}
    for position, char in enumerate(result):
        if char in _MIRROR and position not in already_ordered:
            result[position] = _MIRROR[char]
    return "".join(result)


def _attach_combining_marks(chars: list[dict], direction: str) -> list[dict]:
    """Orders a line, placing each combining mark on the letter it sits on.

    A mark has no advance width, so its recorded position is the letter's. It
    would otherwise sort by an arbitrary tie-break, and in the sources this was
    built against it landed in the middle of the wrong word. Each mark goes to
    exactly one letter - the nearest - because attaching it to every letter
    within reach doubles it.
    """
    bases: list[dict] = []
    marks: list[dict] = []
    for char in chars:
        glyph = char["text"]
        combining = len(glyph) == 1 and unicodedata.category(glyph) == "Mn"
        (marks if combining else bases).append(char)

    reverse = direction == "rtl"
    bases.sort(key=lambda c: c["x0"], reverse=reverse)
    if not marks:
        return bases
    if not bases:
        return marks

    def centre(char: dict) -> float:
        return (char["x0"] + char["x1"]) / 2

    owned: dict[int, list[dict]] = {}
    orphans: list[dict] = []
    for mark in marks:
        nearest = min(bases, key=lambda base: abs(centre(base) - centre(mark)))
        width = max(nearest["x1"] - nearest["x0"], 0.1)
        if abs(centre(nearest) - centre(mark)) <= width:
            owned.setdefault(id(nearest), []).append(mark)
        else:
            # Kept rather than dropped: losing a character silently is exactly
            # what this pipeline must not do.
            orphans.append(mark)

    ordered: list[dict] = []
    for base in bases:
        ordered.append(base)
        ordered.extend(owned.get(id(base), ()))
    ordered.extend(orphans)
    return ordered


#: A character this much smaller than the line it sits on is set as a
#: superscript. In a regulation that means a footnote marker - these documents
#: footnote every amending decree - and it is glued to the word before it, so
#: "Article Eight" arrives as "Article Eight 142".
_SUPERSCRIPT_RATIO = 0.78


def _strip_superscript_markers(chars: list[dict]) -> tuple[list[dict], int]:
    """Drops superscript digits, which are reference markers rather than text."""
    sizes = [char.get("size") or 0.0 for char in chars if (char.get("size") or 0.0) > 0]
    if not sizes:
        return chars, 0
    body = _median(sizes)
    kept: list[dict] = []
    removed = 0
    for char in chars:
        size = char.get("size") or 0.0
        glyph = char["text"]
        if size and size < body * _SUPERSCRIPT_RATIO and glyph.strip().isdigit():
            removed += 1
            continue
        kept.append(char)
    return (kept, removed) if kept else (chars, 0)


def _line_from(chars: list[dict], page_number: int, page_direction: str) -> tuple[Line | None, int]:
    chars, markers = _strip_superscript_markers(chars)
    raw = "".join(char["text"] for char in chars)
    # A line of nothing but a marker - "1-" alone above its paragraph - carries
    # no script to read a direction from, and ordering it the wrong way turns
    # the marker into "-1".
    direction = _direction(raw) if (ARABIC_RANGE.search(raw) or LATIN_RANGE.search(raw)) else page_direction
    ordered = _attach_combining_marks(chars, direction)
    text = "".join(char["text"] for char in ordered)
    text = repair_encoding(text)
    if direction == "rtl":
        text = _reverse_ltr_runs(text)
    text = re.sub(r"[ \t]+", " ", text).strip()
    if not text:
        return None, markers
    return Line(
        text=text,
        page_number=page_number,
        top=min(char["top"] for char in chars),
        bottom=max(char["bottom"] for char in chars),
        x0=min(char["x0"] for char in chars),
        x1=max(char["x1"] for char in chars),
        size=_median([char.get("size", 0.0) or 0.0 for char in chars]),
        direction=direction,
    ), markers


#: A gutter must be at least this share of the page width, and each column at
#: least this share, before a page is read as two columns. Narrower gaps occur
#: inside justified prose and between a marker and its text.
_MIN_GUTTER = 0.028
_MIN_COLUMN = 0.15

#: Columns are looked for only over the middle of the page, so a heading or a
#: footer that spans the full width does not close the gutter.
_GUTTER_BAND = (0.12, 0.92)


def _columns(chars: list[dict], width: float, height: float) -> list[tuple[float, float]]:
    """Finds the column boundaries on a page, or an empty list for one column.

    A two-column comparison table - the shape an amendment history is set in -
    otherwise merges left into right on every row, producing a line that is two
    unrelated half-sentences spliced together. That is not a formatting
    blemish: it fabricates text that appears in the document and says something
    neither column says.
    """
    if width <= 0 or height <= 0:
        return []
    body = [char for char in chars if height * _GUTTER_BAND[0] <= char["top"] <= height * _GUTTER_BAND[1]]
    if len(body) < 200:
        return []

    #: One bucket per 0.5% of the width, marked where any character sits.
    buckets = 200
    occupied = [False] * buckets
    for char in body:
        start = max(0, min(buckets - 1, int(char["x0"] / width * buckets)))
        end = max(0, min(buckets - 1, int(char["x1"] / width * buckets)))
        for index in range(start, end + 1):
            occupied[index] = True

    gaps: list[tuple[int, int]] = []
    run_start: int | None = None
    for index, filled in enumerate(occupied):
        if not filled and run_start is None:
            run_start = index
        elif filled and run_start is not None:
            gaps.append((run_start, index))
            run_start = None

    minimum = int(buckets * _MIN_GUTTER)
    column_floor = int(buckets * _MIN_COLUMN)
    interior = [
        gap
        for gap in gaps
        if gap[1] - gap[0] >= minimum and gap[0] >= column_floor and gap[1] <= buckets - column_floor
    ]
    if len(interior) != 1:
        return []

    cut = (interior[0][0] + interior[0][1]) / 2 * width / buckets
    return [(0.0, cut), (cut, width)]


def _group_into_lines(chars: list[dict]) -> list[list[dict]]:
    heights = [char["bottom"] - char["top"] for char in chars if char["bottom"] > char["top"]]
    tolerance = max(_median(heights) * _LINE_TOLERANCE, 1.0)

    groups: list[list[dict]] = []
    current: list[dict] = []
    anchor: float | None = None
    for char in sorted(chars, key=lambda c: (c["top"], c["x0"])):
        if anchor is None or abs(char["top"] - anchor) <= tolerance:
            current.append(char)
            anchor = char["top"] if anchor is None else anchor
        else:
            groups.append(current)
            current = [char]
            anchor = char["top"]
    if current:
        groups.append(current)
    return groups


def extract(data: bytes) -> Extraction:
    """Reads a PDF into ordered lines with their positions.

    Positions travel with the text because two later stages need them: the page
    a passage came from is part of its citation, and repeated furniture is
    identified by where on the page it sits, not by what it says.
    """
    import pdfplumber  # Imported here: PDF support is optional at install time.

    extraction = Extraction()
    markers = 0
    columns = 0
    with pdfplumber.open(BytesIO(data)) as document:
        for index, page in enumerate(document.pages, start=1):
            chars = [char for char in page.chars if char.get("text")]
            if not chars:
                extraction.pages.append(
                    Page(
                        number=index,
                        lines=(),
                        width=float(page.width),
                        height=float(page.height),
                        needs_text_layer=True,
                    )
                )
                extraction.scanned_pages.append(index)
                continue

            page_direction = _direction("".join(char["text"] for char in chars))
            bounds = _columns(chars, float(page.width), float(page.height))
            if bounds:
                columns += 1
                # Right column first on an Arabic page: that is the first one
                # a reader reaches.
                ordered = list(reversed(bounds)) if page_direction == "rtl" else bounds
                groups = [
                    group
                    for low, high in ordered
                    for group in _group_into_lines(
                        [c for c in chars if low <= (c["x0"] + c["x1"]) / 2 < high]
                    )
                ]
            else:
                groups = _group_into_lines(chars)

            lines = []
            for group in groups:
                line, removed = _line_from(group, index, page_direction)
                markers += removed
                if line is not None:
                    lines.append(line)
            extraction.pages.append(
                Page(
                    number=index,
                    lines=tuple(lines),
                    width=float(page.width),
                    height=float(page.height),
                )
            )

    if columns:
        extraction.warnings.append(
            f"{columns} page(s) were read as two columns. A comparison table set side by side "
            "otherwise splices the two halves of each row into one sentence that appears in the "
            "document and is in neither column."
        )
    if markers:
        extraction.warnings.append(
            f"Removed {markers} superscript reference marker(s) from the body text. These are the "
            "footnote numbers recording which amendment produced a provision; left in place they "
            "attach to the preceding word and corrupt article numbers."
        )
    if extraction.scanned_pages:
        extraction.warnings.append(
            f"{len(extraction.scanned_pages)} page(s) carry no text layer and were not read: "
            f"{_ranges(extraction.scanned_pages)}. They need an OCR pass before their articles "
            "can be indexed."
        )
    return extraction


def _ranges(numbers: list[int]) -> str:
    """Compacts a page list to ranges, so a warning about a scanned document
    reads as '1-140' rather than as a hundred and forty numbers."""
    if not numbers:
        return ""
    spans: list[tuple[int, int]] = []
    start = previous = numbers[0]
    for number in numbers[1:]:
        if number == previous + 1:
            previous = number
            continue
        spans.append((start, previous))
        start = previous = number
    spans.append((start, previous))
    return ", ".join(str(a) if a == b else f"{a}-{b}" for a, b in spans)
