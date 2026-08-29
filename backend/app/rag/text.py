"""Text normalisation for a bilingual legal corpus.

Two texts are kept for every passage, and the distinction is the whole point of
this module:

``text``
    What the document says. Never altered, because it is what a citation sends
    the reader to and what the auditor reads back.

``search_text``
    A normalised form used only to build the lexical index and to compare a
    query against it. It is allowed to lose distinctions the reader needs, and
    it is never displayed.

Arabic makes that separation load-bearing. The same word is written with or
without diacritics, with any of four alef forms, with a final ya or alef
maqsura, and stretched with tatweel for justification. A reader sees one word;
a ``LIKE`` or a ``tsvector`` sees several. Folding those differences is what
makes lexical retrieval work at all - and doing it to the stored text would
change what the regulation appears to say.

The transformations below are orthographic. None of them changes a letter into
a different letter, drops a word, or reorders anything.
"""

from __future__ import annotations

import re
import unicodedata

#: Presentation-form blocks. A PDF may encode Arabic as the contextual glyph
#: that was drawn (initial, medial, final, isolated) rather than as the letter.
#: NFKC maps those back to the letters they render, and expands the lam-alef
#: ligatures into their two letters. Applied to the *stored* text too: it
#: recovers the characters the document is written in rather than changing them.
_PRESENTATION_FORMS = re.compile(r"[ﭐ-﷿ﹰ-﻿]")

#: Kashida. Inserted by typesetters to justify a line; carries no meaning and
#: no reader sees it as a character.
_TATWEEL = "ـ"

#: Short vowels, sukun, shadda and the superscript alef. Optional in modern
#: written Arabic and used inconsistently within one document, so a query and
#: the text it should match often differ only here.
_DIACRITICS = re.compile(r"[ً-ٰٟۖ-ۭ]")

#: Directional overrides and embeddings, which some producers emit inline.
_BIDI_CONTROLS = re.compile(r"[‎‏‪-‮⁦-⁩]")

#: Zero-width joiners and the like: invisible, and they split tokens.
_ZERO_WIDTH = re.compile(r"[​-‍﻿]")

#: Arabic-Indic and Extended Arabic-Indic digits, folded to ASCII so that
#: "المادة ٥٣" and "Article 53" reach the same article number.
_ARABIC_INDIC = {ord(c): str(i) for i, c in enumerate("٠١٢٣٤٥٦٧٨٩")}
_EXTENDED_INDIC = {ord(c): str(i) for i, c in enumerate("۰۱۲۳۴۵۶۷۸۹")}

#: Alef with any hamza or madda, and the dotless ya, folded to their base form.
#: Standard for Arabic information retrieval: the variants are written
#: interchangeably, so an index that distinguishes them misses real matches.
_LETTER_FOLDING = str.maketrans(
    {
        "آ": "ا",  # آ
        "أ": "ا",  # أ
        "إ": "ا",  # إ
        "ٱ": "ا",  # ٱ
        "ى": "ي",  # ى -> ي
        "ة": "ه",  # ة -> ه
        "ؤ": "و",  # ؤ -> و
        "ئ": "ي",  # ئ -> ي
    }
)

#: Arabic punctuation, mapped to its ASCII counterpart for the search form only.
_PUNCTUATION_FOLDING = str.maketrans({"،": ",", "؛": ";", "؟": "?", "٫": ".", "٬": ","})

ARABIC_RANGE = re.compile(r"[؀-ۿݐ-ݿﭐ-﷿ﹰ-﻿]")
LATIN_RANGE = re.compile(r"[A-Za-z]")


def repair_encoding(text: str) -> str:
    """Recovers the letters a PDF drew as contextual glyphs.

    Applied to the text that is stored and displayed. It is not a normalisation
    in the sense the rest of this module means: a presentation form *is* the
    letter, encoded by which neighbour it had, and leaving it in place breaks
    every comparison, every search and the rendering in most fonts.
    """
    if not text:
        return ""
    if _PRESENTATION_FORMS.search(text):
        text = unicodedata.normalize("NFKC", text)
    text = _BIDI_CONTROLS.sub("", text)
    text = _ZERO_WIDTH.sub("", text)
    return text.replace(_TATWEEL, "")


def normalise_digits(text: str) -> str:
    """Arabic-Indic digits to ASCII. Leaves every other character alone."""
    return text.translate(_ARABIC_INDIC).translate(_EXTENDED_INDIC)


def collapse_whitespace(text: str) -> str:
    return re.sub(r"[ \t ]+", " ", text.replace("\r\n", "\n").replace("\r", "\n")).strip()


#: The Arabic definite article. Written joined to the noun, so "الفاتورة" and
#: "فاتورة" are one word to a reader and two to an index. Stripped only where
#: what remains is still a word - "الف" is a thousand, not "the ف".
_DEFINITE_ARTICLE = re.compile(r"\bال(\w{3,})")


def light_stem(text: str) -> str:
    """Removes the Arabic definite article from the search form.

    The lightest stemming there is, and the one that earns the most: legal
    drafting uses the definite form almost everywhere and a question rarely
    does. Applied to the query and the index alike, so both lose exactly the
    same distinction.
    """
    return _DEFINITE_ARTICLE.sub(r"\1", text)


def fold(text: str) -> str:
    """Orthographic folding, without stemming.

    The form to compare *words* in: diacritics, alef variants, digit scripts
    and punctuation gone, and nothing removed from the word itself. Structural
    parsing uses this - an ordinal is recognised by its whole word, and a
    stemmer that takes the definite article off "العشرون" turns a heading into
    a line of prose.
    """
    if not text:
        return ""
    folded = repair_encoding(text)
    folded = _DIACRITICS.sub("", folded)
    folded = normalise_digits(folded)
    folded = folded.translate(_LETTER_FOLDING).translate(_PUNCTUATION_FOLDING)
    folded = re.sub(r"[^\w\s]+", " ", folded, flags=re.UNICODE)
    return collapse_whitespace(folded.lower())


def search_text(text: str) -> str:
    """The indexed form. Lossy on purpose, and never shown to anyone.

    Folding plus light stemming. The result is only ever compared against a
    query put through the same function, so the two sides lose exactly the same
    distinctions.
    """
    return light_stem(fold(text))


def detect_language(text: str) -> str:
    """``ar``, ``en``, or ``mixed`` by which script carries the text.

    Counting characters rather than guessing from metadata: a document's
    declared language and the language of its body disagree often enough that
    the declaration cannot be trusted, and the body is what gets retrieved.
    """
    arabic = len(ARABIC_RANGE.findall(text))
    latin = len(LATIN_RANGE.findall(text))
    if arabic == 0 and latin == 0:
        return "und"
    total = arabic + latin
    if arabic / total >= 0.85:
        return "ar"
    if latin / total >= 0.85:
        return "en"
    return "mixed"


def is_arabic(text: str) -> bool:
    return detect_language(text) in {"ar", "mixed"}


def excerpt(text: str, limit: int) -> str:
    """Trims to ``limit`` characters on a word boundary, marking the cut.

    Used where a passage is shown in a list rather than read in full. The
    marker is there so nobody mistakes a trimmed passage for a short article.
    """
    cleaned = collapse_whitespace(text)
    if len(cleaned) <= limit:
        return cleaned
    cut = cleaned[:limit].rsplit(" ", 1)[0]
    return f"{cut}…"
