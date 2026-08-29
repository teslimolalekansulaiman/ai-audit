"""The table of contents: a trap, and then a check.

A contents page is made of lines that look exactly like headings, and a
detector that reads them as headings produces a phantom copy of every article
in the document - each one holding a page number instead of a provision.

Once it is recognised, though, it becomes the best validation the ingestion has
available: it is the drafter's own list of what the document contains, so the
articles found in the body can be compared against it. A document whose
contents page lists seventy-nine articles and whose body yielded seventy-one is
a failed extraction, and this is how that is known rather than assumed.

Recognition is by the leader dots and the trailing page number, which is what
makes a contents line a contents line in any language.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..text import collapse_whitespace, normalise_digits
from .hierarchy import match_heading

#: Leader dots (or the ellipsis character) followed by a page number. Four is
#: enough to be deliberate; a sentence does not end in four full stops.
_ENTRY = re.compile(r"^(?P<label>.*?)[\s.·…]{4,}\s*(?P<page>\d{1,4})\s*$")

#: A contents page is mostly entries. Below this it is a body page that happens
#: to contain one.
_PAGE_SHARE = 0.4
_MIN_ENTRIES = 3


@dataclass(frozen=True, slots=True)
class Entry:
    level: str
    number: int | None
    number_label: str
    title: str
    target_page: int


@dataclass(slots=True)
class Contents:
    """What the contents pages declare the document to hold."""

    pages: frozenset[int] = frozenset()
    entries: list[Entry] = field(default_factory=list)

    @property
    def found(self) -> bool:
        return bool(self.entries)

    def article_numbers(self) -> set[int]:
        return {e.number for e in self.entries if e.level == "ARTICLE" and e.number is not None}


def _entry(text: str) -> Entry | None:
    match = _ENTRY.match(collapse_whitespace(normalise_digits(text)))
    if match is None:
        return None
    label = collapse_whitespace(match.group("label"))
    if not label:
        return None
    heading = match_heading(label)
    if heading is None:
        return None
    return Entry(
        heading.level.value,
        heading.number,
        heading.number_label,
        heading.title,
        int(match.group("page")),
    )


def detect(pages) -> Contents:
    """Finds the contents pages and reads their entries."""
    contents_pages: set[int] = set()
    entries: list[Entry] = []

    for page in pages:
        body = [line.text for line in page.lines if line.text.strip()]
        if not body:
            continue
        found = [entry for text in body if (entry := _entry(text)) is not None]
        if len(found) >= _MIN_ENTRIES and len(found) >= len(body) * _PAGE_SHARE:
            contents_pages.add(page.number)
            entries.extend(found)

    # Duplicates are dropped: a contents page that wraps a long title over two
    # lines can yield the same entry twice.
    unique: dict[tuple[str, int | None, str], Entry] = {}
    for entry in entries:
        unique.setdefault((entry.level, entry.number, entry.title), entry)
    return Contents(frozenset(contents_pages), list(unique.values()))
