"""Citation identity.

Every retrieved passage arrives at the reasoning model already carrying the
identifier it must be cited by. The model never composes one, and the guard in
:mod:`app.ai.guards` rejects any citation that was not among the identifiers
handed over - so an article number the model has never seen cannot reach a
finding.

Two identifiers are minted, and they answer different questions:

``citation_id``
    *This* passage, in *this* language, in *this* version of the document.
    ``VAT_IR_AR_V2025_ART53_P5``. What a footnote points at.

``canonical_provision_id``
    The provision itself, across languages and versions.
    ``VAT_IR_ART53_P5``. What links the Arabic text of Article 53(5) to its
    English counterpart, and this year's wording to last year's.

Both are derived from the document's code and the provision's position, so
re-ingesting the same document produces the same identifiers and a citation
stored on a finding six months ago still resolves.
"""

from __future__ import annotations

import re
import unicodedata

#: What may appear in an identifier. Anything else is folded to an underscore,
#: so a code stays safe in a URL, a filename and a log line.
_SAFE = re.compile(r"[^A-Za-z0-9]+")


def document_code(title: str, fallback: str = "DOC") -> str:
    """A short, stable code for a document, from its title.

    Only used when the operator does not supply one. Ingestion asks for a code
    precisely because a derived one changes if the title is retyped, and an
    identifier that moves is not an identifier.
    """
    ascii_form = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode()
    words = [word for word in _SAFE.split(ascii_form) if word]
    if not words:
        return fallback
    initials = "".join(word[0] for word in words if word[0].isalpha()).upper()
    return (initials or fallback)[:16]


def _clean(value: str) -> str:
    return _SAFE.sub("_", value).strip("_").upper()


def canonical_id(
    code: str,
    *,
    article: int | str | None = None,
    article_label: str = "",
    paragraph: str = "",
    subparagraph: str = "",
    part: int | None = None,
) -> str:
    """The identifier of a provision, independent of language and version."""
    parts = [_clean(code)]
    if article is not None and str(article).strip():
        parts.append(f"ART{_clean(str(article))}")
    elif article_label:
        parts.append(f"ART{_clean(article_label)}")
    if paragraph:
        parts.append(f"P{_clean(paragraph)}")
    if subparagraph:
        parts.append(f"S{_clean(subparagraph)}")
    if part is not None:
        parts.append(f"C{part}")
    return "_".join(parts)


def article_token(number: int | None, label: str) -> str:
    """The article's identity within its document.

    Normally the number. An article inserted by a later amendment keeps the
    number of the article it follows - *المادة الثانية والثلاثون (مكرر)* - and
    is a different provision, so its marker travels with the number.
    """
    marker = ""
    for word in ("مكرر", "bis", "ter", "quater"):
        if word in label.lower() or word in label:
            marker = _clean(word) if word.isascii() else "MUKARRAR"
            break
    base = str(number) if number is not None else _clean(label)
    return f"{base}_{marker}" if marker else base


def citation_id(canonical: str, *, language: str, version: str) -> str:
    """The identifier of one language's text of one version of a provision.

    Suffixed rather than infixed, so the canonical identifier stays legible at
    the front: ``VAT_IR_ART53_P5_AR_V2025_04``. Both language texts of a
    provision are authoritative and can be read differently, and the wording
    changes when the instrument is amended, so neither can be left out of the
    thing a finding cites.
    """
    parts = [canonical, _clean(language or "UND")]
    if version:
        parts.append(f"V{_clean(version)}")
    return "_".join(parts)


def reference(
    document_title: str,
    *,
    article_label: str = "",
    article_number: int | None = None,
    paragraph: str = "",
    subparagraph: str = "",
) -> str:
    """The human reference an auditor reads: *… — Article 53(5)*.

    Built only from parts that were actually extracted. A provision whose
    number could not be read is referenced by its document and page rather than
    by a number that was inferred - the whole point of the identifier is that
    someone can go and check it.
    """
    label = str(article_number) if article_number is not None else article_label
    if not label:
        return document_title
    tail = f"({paragraph})" if paragraph else ""
    if subparagraph:
        tail = f"{tail}({subparagraph})" if tail else f"({subparagraph})"
    return f"{document_title} — Article {label}{tail}"
