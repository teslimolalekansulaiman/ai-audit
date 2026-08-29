"""Reading the question before searching for the answer.

Deterministic, and no model. What a retrieval layer needs out of a question -
which language it is in, whether it names an article, which instrument it is
about, what period it concerns - is all recoverable by reading it, and a model
in this position would be slower, non-reproducible, and one more thing that can
invent an article number.

The one thing worth stating plainly: naming an article is not a hint to the
ranker. "What does Article 50 say" has a right answer that the index holds, and
recognising it here is what lets retrieval return that answer instead of
whatever is nearest in vector space.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .structure.numbering import read_leading_number
from .text import collapse_whitespace, detect_language, normalise_digits, search_text

#: An article named in the question, in either language and either script.
_ARTICLE = re.compile(
    r"(?:article|art\.?|المادة|المواد|مادة)\s*(?:no\.?|رقم)?\s*(?P<rest>[^,،.;؛(\n]{1,40})",
    re.IGNORECASE,
)

#: A paragraph named alongside it: "Article 53(5)", "Article 53, paragraph 5".
_PARAGRAPH = re.compile(r"\(\s*(\d{1,3})\s*\)|(?:paragraph|para\.?|الفقرة)\s*(\d{1,3})", re.IGNORECASE)

#: A four-digit year, for a question that names a period in passing.
_YEAR = re.compile(r"\b(19|20)\d{2}\b")


@dataclass(slots=True)
class Understanding:
    """What was read off the question. Every field is evidence, not a guess."""

    text: str
    language: str
    #: What the lexical arm searches for: the question, folded the same way the
    #: index was.
    terms: str
    article_numbers: tuple[int, ...] = ()
    paragraph_numbers: tuple[str, ...] = ()
    years: tuple[int, ...] = ()
    #: Set when the question names an instrument rather than asking generally.
    document_hints: tuple[str, ...] = ()
    notes: list[str] = field(default_factory=list)

    @property
    def is_exact_lookup(self) -> bool:
        """True when the question names a provision rather than describing one."""
        return bool(self.article_numbers)

    def as_dict(self) -> dict:
        return {
            "query": self.text,
            "language": self.language,
            "normalised_terms": self.terms,
            "article_numbers": list(self.article_numbers),
            "paragraph_numbers": list(self.paragraph_numbers),
            "years": list(self.years),
            "document_hints": list(self.document_hints),
            "notes": self.notes,
        }


def understand(query: str, *, document_codes: tuple[str, ...] = ()) -> Understanding:
    """Reads the retrieval signals out of a question."""
    cleaned = collapse_whitespace(query)
    understanding = Understanding(
        text=cleaned,
        language=detect_language(cleaned),
        terms=search_text(cleaned),
    )
    if not cleaned:
        understanding.notes.append("The question was empty, so nothing could be searched for.")
        return understanding

    articles: list[int] = []
    for match in _ARTICLE.finditer(cleaned):
        number, label, _ = read_leading_number(match.group("rest"))
        if number is not None and label:
            articles.append(number)
    understanding.article_numbers = tuple(dict.fromkeys(articles))

    paragraphs = [
        group for match in _PARAGRAPH.finditer(normalise_digits(cleaned)) for group in match.groups() if group
    ]
    understanding.paragraph_numbers = tuple(dict.fromkeys(paragraphs))

    understanding.years = tuple(
        dict.fromkeys(int(match.group()) for match in _YEAR.finditer(normalise_digits(cleaned)))
    )

    # A code is only taken as a hint when the question actually spells it out.
    # Guessing which instrument a conceptual question is about would narrow the
    # search on no evidence, and the provision that answers it is often in the
    # instrument nobody named.
    folded = search_text(cleaned).upper().replace(" ", "_")
    understanding.document_hints = tuple(code for code in document_codes if code.upper() in folded)

    if understanding.article_numbers:
        understanding.notes.append(
            "The question names "
            + ", ".join(f"Article {n}" for n in understanding.article_numbers)
            + ", so those articles are looked up directly rather than searched for."
        )
    return understanding
