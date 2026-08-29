"""Cross-references between provisions.

Legal text is a graph as well as a tree: Article 50 conditions a deduction on
the invoice requirements in Article 53, and reading either alone gives half the
rule. The references are extracted so that retrieval can later follow one, and
so the auditor sees what a retrieved provision depends on.

Only references that name a number are captured, and only from the phrasing
that actually introduces one. An inferred reference would be a fabricated
statement about the law, which is worse than not having the edge at all - so
the extractor is deliberately conservative and reports what it found rather
than what it suspects.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from ..text import collapse_whitespace
from .numbering import read_leading_number

#: Where the reference points: this instrument, or a named other one.
_SAME_INSTRUMENT = ("هذه اللائحة", "هذا النظام", "هذه الأحكام", "these Regulations", "this Law")

#: The phrases that introduce a reference to another provision. The keyword is
#: followed by the number, in words or figures.
_REFERENCE = re.compile(
    r"(?P<keyword>المادة|المادتين|المواد|الفقرة|الفقرات|الفصل|Article|Articles|paragraph|Paragraph|Chapter)"
    r"\s+(?P<rest>[^.،؛\n]{1,80})"
)


@dataclass(frozen=True, slots=True)
class Reference:
    """One extracted edge."""

    #: ``ARTICLE``, ``PARAGRAPH`` or ``CHAPTER``.
    target_level: str
    target_number: int
    #: The document it points at, when the sentence names one; empty when the
    #: reference is internal, which is the common case.
    target_document: str
    #: The words the reference was read from, so it can be checked.
    snippet: str


_LEVELS = {
    "المادة": "ARTICLE",
    "المادتين": "ARTICLE",
    "المواد": "ARTICLE",
    "Article": "ARTICLE",
    "Articles": "ARTICLE",
    "الفقرة": "PARAGRAPH",
    "الفقرات": "PARAGRAPH",
    "paragraph": "PARAGRAPH",
    "Paragraph": "PARAGRAPH",
    "الفصل": "CHAPTER",
    "Chapter": "CHAPTER",
}


def extract(text: str, *, exclude_self: int | None = None) -> list[Reference]:
    """Cross-references named in a passage.

    ``exclude_self`` drops references to the article the text is part of -
    "the paragraph referred to in this Article" is not an edge to anywhere.
    """
    found: dict[tuple[str, int], Reference] = {}
    for match in _REFERENCE.finditer(collapse_whitespace(text)):
        level = _LEVELS.get(match.group("keyword"))
        if level is None:
            continue
        number, label, _ = read_leading_number(match.group("rest"))
        if number is None or not label:
            continue
        if level == "ARTICLE" and exclude_self is not None and number == exclude_self:
            continue

        tail = match.group("rest")[len(label) :]
        document = ""
        for marker in _SAME_INSTRUMENT:
            if marker in tail:
                document = ""
                break
        else:
            # Named instrument, e.g. "of the Unified Agreement". Kept as the
            # words used rather than resolved, because resolving it would mean
            # guessing which loaded document is meant.
            document = collapse_whitespace(tail)[:80]

        key = (level, number)
        found.setdefault(
            key,
            Reference(
                target_level=level,
                target_number=number,
                target_document=document,
                snippet=collapse_whitespace(match.group(0))[:160],
            ),
        )
    return list(found.values())
