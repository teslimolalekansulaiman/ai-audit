"""Recovering the legal hierarchy from a flat sequence of lines.

A regulation is a tree - chapter, article, paragraph, subparagraph - and the
tree is what makes the corpus citable. A passage retrieved as "somewhere in the
Implementing Regulations" is not a reference an auditor can act on; the same
passage retrieved as Article 53(5) is.

The hard part is not finding the headings. It is not finding the things that
look like headings. *المادة* opens a heading and it also opens thousands of
cross-references - "the period referred to in Article Fifteen of these
Regulations" - and once a PDF has been broken into lines, a cross-reference
that happens to begin a line is character-for-character what a heading looks
like. A detector that read them all found 130 articles in a 79-article
document, most of them duplicates of real ones.

Two rules separate them, and both are properties of how legislation is written
rather than of any particular document:

1. **A heading's number is only a number.** *المادة الخامسة: التسجيل* opens
   with an ordinal and then stops. *المادة الخامسة عشرة من هذه اللائحة* runs
   straight on into a sentence. Only tokens the ordinal grammar recognises are
   taken as the number, so the second one is left with an unread remainder.
2. **Article numbers run forwards.** Where a heading's own shape cannot settle
   it, a number that continues the sequence is a heading and one that jumps
   back to an article already seen is a reference to it.

Everything passed over by those rules is reported rather than discarded
quietly: the ingestion report lists the lines that open with a structural
keyword and were read as text, because a genuinely missed article is in that
list.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import StrEnum

from ..text import collapse_whitespace, fold, normalise_digits
from .numbering import read_leading_number


class Level(StrEnum):
    """Where a provision sits in the tree, from widest to narrowest."""

    DOCUMENT = "DOCUMENT"
    PART = "PART"
    CHAPTER = "CHAPTER"
    SECTION = "SECTION"
    ARTICLE = "ARTICLE"
    PARAGRAPH = "PARAGRAPH"
    SUBPARAGRAPH = "SUBPARAGRAPH"
    APPENDIX = "APPENDIX"


#: Depth order, used to decide which open provisions a new heading closes.
_DEPTH: dict[Level, int] = {
    Level.DOCUMENT: 0,
    Level.PART: 1,
    Level.CHAPTER: 2,
    Level.APPENDIX: 2,
    Level.SECTION: 3,
    Level.ARTICLE: 4,
    Level.PARAGRAPH: 5,
    Level.SUBPARAGRAPH: 6,
}

#: Structural keywords, per level. Adding a jurisdiction's word for "chapter"
#: is one entry here and nothing else.
_KEYWORDS: tuple[tuple[Level, tuple[str, ...]], ...] = (
    (Level.PART, ("الباب", "Part", "Book")),
    (Level.CHAPTER, ("الفصل", "Chapter")),
    (Level.SECTION, ("القسم", "الفرع", "Section", "Division")),
    (Level.APPENDIX, ("الملحق", "ملحق", "Appendix", "Annex", "Schedule")),
    (Level.ARTICLE, ("المادة", "مادة", "Article", "Regulation")),
)

_KEYWORD_LEVEL = {word: level for level, words in _KEYWORDS for word in words}

_HEADING = re.compile(
    r"^\s*(?P<keyword>{keywords})\s+(?P<rest>.{{1,200}})$".format(
        keywords="|".join(re.escape(word) for _, words in _KEYWORDS for word in words)
    )
)

#: What may stand between a heading's number and its title.
_TITLE_SEPARATORS = (":", "：", "-", "–", "—", ".", "،", ",", "|")

#: A supplementary article inserted by a later amendment, keeping the number of
#: the article it follows. Arabic drafting marks it *مكرر*; the Latin
#: convention is *bis*, *ter*. It is a distinct provision that shares a number,
#: so it must not be rejected for repeating one.
_SUPPLEMENT = re.compile(r"^[\s(\[]*(?P<marker>مكرر|مكررا|bis|ter|quater)[\s)\]]*", re.IGNORECASE)

#: A numbered paragraph: "1-", "2 -", "3.", "(4)". The separator is required, so
#: a line that merely opens with a figure is not read as a paragraph.
_PARAGRAPH = re.compile(r"^\s*\(?(?P<number>\d{1,3})\)?\s*[-–—.)]\s*(?P<rest>.*)$")

#: Arabic legal drafting letters its subparagraphs in the abjad sequence
#: (أ ب ج د ه و ز ...), not in alphabetical order.
_ABJAD = "أبجدهوزحطيكلمنسعفصقرشتثخذضظغ"
_SUBPARAGRAPH = re.compile(
    rf"^\s*\(?(?P<letter>[{_ABJAD}]|[a-z])\)\s*(?P<rest>.*)$|"
    rf"^\s*(?P<letter2>[{_ABJAD}])\s*[-–—]\s*(?P<rest2>.*)$"
)


@dataclass(frozen=True, slots=True)
class Heading:
    level: Level
    number: int | None
    number_label: str
    title: str
    #: False when the line could equally be a cross-reference, and only the
    #: numbering sequence can settle it.
    certain: bool
    #: True for an article inserted by amendment under an existing number
    #: (*مكرر*, *bis*). It shares the number and is not the same provision.
    supplement: bool = False


@dataclass(slots=True)
class Provision:
    """One node of the legal tree."""

    level: Level
    #: The number as an integer, when one could be read. ``None`` is a real
    #: answer: the heading is kept with its label and no number rather than
    #: given a guessed one. A wrong article number sends an auditor to the
    #: wrong provision and looks right while doing it.
    number: int | None
    #: The number exactly as the document writes it - "الخامسة", "53", "أ".
    number_label: str
    title: str
    page_start: int
    page_end: int
    #: Index into the tree's provision list; ``None`` for a top-level node.
    parent: int | None = None
    lines: list[str] = field(default_factory=list)
    #: Position among siblings, so ordering survives a round-trip through the
    #: database without depending on primary-key order.
    position: int = 0
    #: Depth in the tree. Headings take a fixed depth from their level; markers
    #: inside an article take whatever depth their nesting works out to, since
    #: legal drafting nests 1 -> أ -> 1 -> أ as deep as the drafter needed.
    depth: int = 0
    #: True for a provision inside an annex rather than the operative text.
    #: The Implementing Regulations carry an amendment history in which every
    #: article appears twice, before and after the change; retrieving the
    #: "before" column as current law would hand an auditor repealed wording.
    in_annex: bool = False

    @property
    def text(self) -> str:
        return "\n".join(self.lines).strip()

    @property
    def heading(self) -> str:
        label = f"{self.level.value.title()} {self.number_label}".strip()
        return f"{label}: {self.title}" if self.title else label


def _read_number_part(text: str) -> tuple[int | None, str, bool, str]:
    """Reads ``text`` as a heading's number, returning what it could not read.

    The number may carry a supplement marker - *مكرر*, *bis* - which is part of
    the identity of the provision rather than of its title, since it names a
    different article from the one whose number it shares.
    """
    number, label, leftover = read_leading_number(text)
    if number is None:
        return None, "", False, text.strip()

    leftover = leftover.strip()
    supplement = _SUPPLEMENT.match(leftover)
    if supplement is None:
        return number, label, False, leftover
    return (
        number,
        f"{label} ({supplement.group('marker')})",
        True,
        leftover[supplement.end() :].strip(),
    )


def match_heading(text: str) -> Heading | None:
    """Reads a structural heading off a line, or returns ``None``."""
    stripped = collapse_whitespace(text)
    if not stripped or len(stripped) > 240:
        return None
    match = _HEADING.match(stripped)
    if match is None:
        return None

    level = _KEYWORD_LEVEL.get(match.group("keyword"))
    if level is None:
        return None
    rest = match.group("rest")

    # A colon is the strongest signal a heading gives: what precedes it is the
    # number and what follows is the title. Taken only when the part before it
    # reads as nothing but a number, so a sentence that happens to contain a
    # colon is not turned into a heading.
    for separator in (":", "："):
        before, found, after = rest.partition(separator)
        if not found:
            continue
        number, label, supplement, leftover = _read_number_part(before)
        if number is not None and not leftover:
            return Heading(level, number, label, collapse_whitespace(after), True, supplement)

    number, label, supplement, leftover = _read_number_part(rest)
    if number is None or not label:
        return None
    if not leftover:
        return Heading(level, number, label, "", True, supplement)
    if leftover[0] in _TITLE_SEPARATORS:
        return Heading(level, number, label, collapse_whitespace(leftover[1:]), True, supplement)
    # A title running straight on from the number is how a heading is sometimes
    # set, and also how every cross-reference reads. The sequence decides.
    return Heading(level, number, label, collapse_whitespace(leftover), False, supplement)


def is_heading(text: str) -> bool:
    """Whether a line reads as a structural heading.

    Exposed for the furniture detector, which must never remove one.
    """
    return match_heading(text) is not None


#: What counts as the numbering starting over rather than a heading mis-read:
#: a drop to well under the highest article seen, from a document long enough
#: for that to mean something, followed by a run that climbs again.
_RESTART_FRACTION = 0.6
_RESTART_MIN_PEAK = 10
_RESTART_WINDOW = 8
_RESTART_ASCENT = 0.7


@dataclass(slots=True)
class Tree:
    provisions: list[Provision]
    warnings: list[str] = field(default_factory=list)
    #: Lines that open with a structural keyword and were read as text.
    passed_over: list[str] = field(default_factory=list)
    #: Page the annex begins on, when one was identified.
    annex_page: int | None = None

    def articles(self) -> list[Provision]:
        return [p for p in self.provisions if p.level is Level.ARTICLE]

    def by_level(self, level: Level) -> list[Provision]:
        return [p for p in self.provisions if p.level is level]

    def ancestors(self, index: int) -> list[Provision]:
        chain: list[Provision] = []
        cursor = self.provisions[index].parent
        while cursor is not None:
            chain.append(self.provisions[cursor])
            cursor = self.provisions[cursor].parent
        return list(reversed(chain))


def _annex_boundary(lines: list[tuple[str, int]]) -> int | None:
    """The line index where the operative text ends and an annex begins.

    An instrument numbers its articles once, forwards. A document that runs to
    Article 79 and then starts again at Article 14 and climbs back is not one
    instrument - the second run is a schedule, a comparison table, or an
    amendment history reproducing provisions that have already appeared under
    their own numbers.

    That shape is what is looked for, rather than any heading the annex might
    carry: one large drop from the highest article reached, followed by a run
    that ascends again. A single mis-read cross-reference produces the drop but
    not the climb, which is what separates the two.

    The cut is made at the top of the page the second run starts on, so the
    annex's own title travels with it instead of being read as the last
    paragraph of the final article.
    """
    candidates: list[tuple[int, int, int]] = []
    for index, (text, page) in enumerate(lines):
        heading = match_heading(text)
        if heading is None or heading.level is not Level.ARTICLE or heading.number is None:
            continue
        if not heading.certain or heading.supplement:
            continue
        candidates.append((index, page, heading.number))

    for position in range(1, len(candidates)):
        _, page, number = candidates[position]
        peak = max(n for _, _, n in candidates[:position])
        if peak < _RESTART_MIN_PEAK or number > peak * _RESTART_FRACTION:
            continue

        tail = [n for _, _, n in candidates[position : position + _RESTART_WINDOW]]
        if len(tail) < 4:
            continue
        steps = list(zip(tail, tail[1:], strict=False))
        if sum(1 for a, b in steps if b >= a) < len(steps) * _RESTART_ASCENT:
            continue

        first_on_page = next(
            (index for index, (_, line_page) in enumerate(lines) if line_page == page),
            candidates[position][0],
        )
        return min(first_on_page, candidates[position][0])
    return None


def build(lines: list[tuple[str, int]]) -> Tree:
    """Builds the tree from ``(text, page_number)`` pairs in reading order.

    Text before the first heading is kept in a preamble node rather than
    dropped: an enacting formula and the decrees that amended an instrument
    precede its first chapter and are part of it.
    """
    provisions: list[Provision] = []
    warnings: list[str] = []
    passed_over: list[str] = []
    open_at: dict[int, int] = {}
    highest: dict[Level, int] = {}
    boundary = _annex_boundary(lines)
    annex_page: int | None = None
    in_annex = False
    pending_marker = False

    def current_parent(depth: int) -> int | None:
        for candidate in range(depth - 1, -1, -1):
            if candidate in open_at:
                return open_at[candidate]
        return None

    def open_provision(level: Level, number, label, title, page, depth=None) -> int:
        depth = _DEPTH[level] if depth is None else depth
        for existing in [d for d in open_at if d >= depth]:
            open_at.pop(existing, None)
        parent = current_parent(depth)
        index = len(provisions)
        siblings = sum(1 for p in provisions if p.parent == parent and p.level is level)
        nonlocal_annex = in_annex
        provisions.append(
            Provision(
                level=level,
                number=number,
                number_label=label,
                title=title,
                page_start=page,
                page_end=page,
                parent=parent,
                position=siblings,
                depth=depth,
                in_annex=nonlocal_annex,
            )
        )
        open_at[depth] = index
        return index

    def append_line(text: str, page: int) -> None:
        if not open_at:
            open_provision(Level.DOCUMENT, None, "", "Preamble", page)
        deepest = open_at[max(open_at)]
        provisions[deepest].lines.append(text)
        for index in open_at.values():
            provisions[index].page_end = max(provisions[index].page_end, page)

    for position, (text, page) in enumerate(lines):
        stripped = collapse_whitespace(text)
        if not stripped:
            continue

        if boundary is not None and position == boundary and not in_annex:
            in_annex = True
            annex_page = page
            open_at.clear()
            highest.clear()
            open_provision(Level.APPENDIX, None, "", "Annex - text outside the numbered body", page)

        heading = match_heading(stripped)
        if heading is not None and not pending_marker:
            if _accepted(heading, highest, passed_over, stripped, page):
                open_provision(heading.level, heading.number, heading.number_label, heading.title, page)
                if heading.number is not None:
                    highest[heading.level] = max(highest.get(heading.level, 0), heading.number)
                # A wider heading may legitimately restart the numbering beneath it.
                if heading.level in {Level.PART, Level.CHAPTER, Level.APPENDIX}:
                    highest.pop(Level.SECTION, None)
                continue
            append_line(stripped, page)
            pending_marker = False
            continue

        inside_article = any(
            provisions[index].level in {Level.ARTICLE, Level.PARAGRAPH, Level.SUBPARAGRAPH}
            for index in open_at.values()
        )
        if inside_article:
            marker = _paragraph_marker(stripped)
            if marker is not None:
                level, number, label, rest = marker
                depth = _marker_depth(level, number, open_at, provisions)
                open_provision(level, number, label, "", page, depth)
                if rest:
                    append_line(rest, page)
                else:
                    # A marker alone on its line: its text is the next line.
                    pending_marker = True
                continue

        append_line(stripped, page)
        pending_marker = False

    if annex_page is not None:
        held = sum(1 for p in provisions if p.in_annex and p.level is Level.ARTICLE)
        warnings.append(
            f"From page {annex_page} the article numbering restarts, so everything after it was "
            f"read as an annex rather than as operative text ({held} article heading(s)). Annex "
            "provisions are stored and searchable but are left out of retrieval unless asked for: "
            "an amendment history reproduces the wording a provision had before it was changed, "
            "and that wording is not the law."
        )
    if passed_over:
        warnings.append(
            f"{len(passed_over)} line(s) read as running text although they open with a "
            "structural keyword. A cross-reference inside a sentence is written the same way as "
            "a heading; if an article is missing from the list, it is in here."
        )
    if not any(p.level is Level.ARTICLE for p in provisions):
        warnings.append(
            "No articles were identified. The document's structure could not be established, so "
            "its text is indexed as one block and cannot be cited to an article."
        )
    return Tree(provisions, warnings, passed_over, annex_page)


def _accepted(
    heading: Heading, highest: dict[Level, int], passed_over: list[str], text: str, page: int
) -> bool:
    """Whether a candidate heading is the real thing."""
    if heading.number is None or heading.supplement:
        return True
    seen = highest.get(heading.level)

    if not heading.certain:
        # Its title runs on from its number, so it reads like a cross-reference.
        # Only continuing the sequence distinguishes it from one.
        if seen is not None and heading.number != seen + 1:
            passed_over.append(f"page {page}: {text[:90]} (does not continue the numbering)")
            return False
        return True

    if seen is not None and heading.number <= seen:
        passed_over.append(f"page {page}: {text[:90]} (numbering goes backwards)")
        return False
    return True


def _marker_depth(
    level: Level, number: int | None, open_at: dict[int, int], provisions: list[Provision]
) -> int:
    """Where a marker inside an article belongs in the nesting.

    Legal drafting nests a numbered list inside a lettered item inside a
    numbered paragraph, and the markers alone do not say how deep any of them
    is. Two rules settle it, and both are the same principle used for headings:
    a marker of the *other* kind than the one it sits in goes one level deeper,
    and a marker that continues an outer sequence closes back to it.

    Getting this wrong is not cosmetic. Reading the "1. 2. 3." inside
    subparagraph (a) as paragraphs of the article renumbers everything after
    them, and every citation from that point on names the wrong paragraph.
    """
    frames = sorted(
        (depth, provisions[index])
        for depth, index in open_at.items()
        if provisions[index].level in {Level.PARAGRAPH, Level.SUBPARAGRAPH}
    )
    if not frames:
        return _DEPTH[level]

    if number is not None:
        for depth, provision in reversed(frames):
            if provision.level is level and provision.number is not None and provision.number == number - 1:
                return depth

    innermost_depth, innermost = frames[-1]
    return innermost_depth if innermost.level is level else innermost_depth + 1


def _paragraph_marker(text: str) -> tuple[Level, int | None, str, str] | None:
    """Reads a paragraph or subparagraph marker off the start of a line."""
    normalised = normalise_digits(text)

    match = _SUBPARAGRAPH.match(normalised)
    if match is not None:
        letter = match.group("letter") or match.group("letter2") or ""
        rest = match.group("rest") or match.group("rest2") or ""
        if letter:
            return Level.SUBPARAGRAPH, _abjad_position(letter), letter, collapse_whitespace(rest)

    match = _PARAGRAPH.match(normalised)
    if match is not None:
        rest = collapse_whitespace(match.group("rest") or "")
        # A marker alone on its line is how a paragraph opens when its text is
        # set below it; a bare figure inside a sentence is not. Length is what
        # separates the two, so "1-" opens a paragraph and "2020" does not.
        if rest or len(normalised.strip()) <= 4:
            return Level.PARAGRAPH, int(match.group("number")), match.group("number"), rest
    return None


def _abjad_position(letter: str) -> int | None:
    """Ordinal position of a subparagraph letter in the sequence it belongs to."""
    folded = fold(letter)
    if not folded:
        return None
    for sequence in (fold(_ABJAD), "abcdefghijklmnopqrstuvwxyz"):
        position = sequence.find(folded)
        if position >= 0:
            return position + 1
    return None
