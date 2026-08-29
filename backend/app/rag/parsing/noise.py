"""Removing the furniture a PDF repeats on every page.

Running headers, page numbers and confidentiality banners are not part of the
regulation, and left in they do measurable damage: they land inside the article
whose text happens to straddle a page break, they match queries about the
document's own title, and they inflate every duplicate check.

They are found by where they sit and how often they repeat, not by matching a
list of things ZATCA prints - a list like that would work on the documents it
was written against and silently fail on the next one.

The rule that keeps this safe is the last check in :func:`furniture`: a line
that reads as a legal heading is never furniture, however often it repeats.
Chapter headings repeat across the pages of a long chapter, and dropping one
would take the article beneath it out of the hierarchy.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass

from ..text import search_text
from .pdf import Line, Page

#: Fraction of the page height treated as the header and footer bands.
_BAND = 0.10

#: A form must recur on at least this share of pages, and on at least this many,
#: before it is called furniture. The floor matters for short documents, where
#: a two-page coincidence would otherwise clear any percentage.
_MIN_SHARE = 0.35
_MIN_PAGES = 3

#: Digits are masked before counting, so "Page 4 of 160" and "Page 5 of 160"
#: are recognised as the same running footer.
_DIGIT_RUN = re.compile(r"\d+")

#: A line that is nothing but a number, dots and dashes: a page number.
_PAGE_NUMBER = re.compile(r"^[\s.\-–—_ivxlcIVXLC]*\d{1,4}[\s.\-–—_]*$")


@dataclass(frozen=True, slots=True)
class Furniture:
    """What was identified as repeated page furniture, and on what evidence."""

    forms: frozenset[str]
    page_numbers_removed: int
    lines_removed: int

    def describe(self) -> list[str]:
        notes = []
        if self.page_numbers_removed:
            notes.append(f"Removed {self.page_numbers_removed} page number line(s).")
        if self.forms:
            listed = ", ".join(sorted(self.forms)[:5])
            notes.append(
                f"Removed {self.lines_removed} line(s) of repeated header/footer text "
                f"({len(self.forms)} distinct form(s): {listed})."
            )
        return notes


def _mask(text: str) -> str:
    return _DIGIT_RUN.sub("#", search_text(text))


def _in_band(line: Line, page: Page) -> bool:
    if page.height <= 0:
        return False
    return line.top <= page.height * _BAND or line.bottom >= page.height * (1 - _BAND)


def furniture(pages: list[Page], is_heading) -> Furniture:
    """Finds the repeated forms, given a predicate that recognises a heading.

    The predicate is passed in rather than imported so this module knows nothing
    about any particular legal vocabulary; it is the hierarchy detector's own
    notion of a heading, which is the one that matters.
    """
    if len(pages) < _MIN_PAGES:
        return Furniture(frozenset(), 0, 0)

    counts: Counter[str] = Counter()
    for page in pages:
        seen = {_mask(line.text) for line in page.lines if _in_band(line, page) and line.text.strip()}
        counts.update(form for form in seen if form)

    threshold = max(_MIN_PAGES, int(len(pages) * _MIN_SHARE))
    forms = {
        form
        for form, count in counts.items()
        if count >= threshold and form.strip("# ") and not is_heading(form)
    }
    return Furniture(frozenset(forms), 0, 0)


def strip(pages: list[Page], detected: Furniture, is_heading) -> tuple[list[Page], Furniture]:
    """Returns the pages with their furniture removed, and what was removed."""
    page_numbers = 0
    removed = 0
    cleaned: list[Page] = []

    for page in pages:
        keep: list[Line] = []
        for line in page.lines:
            text = line.text.strip()
            if not text:
                continue
            if _in_band(line, page) and not is_heading(text):
                if _PAGE_NUMBER.match(text):
                    page_numbers += 1
                    continue
                if _mask(text) in detected.forms:
                    removed += 1
                    continue
            keep.append(line)
        cleaned.append(
            Page(
                number=page.number,
                lines=tuple(keep),
                width=page.width,
                height=page.height,
                needs_text_layer=page.needs_text_layer,
            )
        )

    return cleaned, Furniture(detected.forms, page_numbers, removed)
