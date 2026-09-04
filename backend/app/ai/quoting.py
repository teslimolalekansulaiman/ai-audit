"""Checking that a model actually read what it says it read.

Every place a model reports something it found in a document, the same guard
applies: it must quote the words it read that from, and the quotation must be
findable in the source. It catches the failure that matters most and does not
pretend to catch the other one.

    caught       an item invented outright. There is no sentence in the source
                 that says it, so the quote does not verify and it is dropped.
    not caught   a real sentence misread. The quote verifies because the words
                 are there; what the model made of them is still its reading.

That asymmetry is why nothing downstream is allowed to treat a verified reading
as a fact about the case. It is a proposal that survived one specific check,
and the platform settles the rest the way it settles the column mapper and the
sheet-kind detector - a person confirms it.

Comparison is on a flattened form rather than exact text because a quotation
travels through a model: the spaces move, an Arabic presentation form comes
back in its canonical shape, a bullet or a stray comma is dropped. None of that
makes the sentence a different sentence. What is deliberately *not* normalised
away is the words themselves - a quote whose content differs from the source
fails, which is the case this exists for.
"""

from __future__ import annotations

import re
import unicodedata

#: A quote longer than this is a model returning the document back rather than
#: the sentence that says something, and it verifies trivially against itself.
MAX_QUOTE = 400

#: Punctuation in both scripts, plus the bullets and list markers that sit in
#: front of an item. Includes the zero-width and directional marks that survive
#: a copy out of a PDF or a spreadsheet cell.
_NOISE = re.compile(r"[\s​-‏؛؟،؛.,;:!?\-–—*•·()\[\]\"'«»]+")


def flatten(text: str) -> str:
    """Text reduced to what two renderings of the same sentence share."""
    normalised = unicodedata.normalize("NFKC", text).casefold()
    return _NOISE.sub(" ", normalised).strip()


def verify(quote: str, *sources: str) -> bool:
    """Whether this quotation is in any of the texts it claims to come from.

    Several sources rather than one because a document is rarely a single
    string: an email has a subject and a body, a register row has a description
    and a counterparty name, and a quotation that spans neither of them alone is
    still a quotation from the row.
    """
    needle = flatten(quote)
    if not needle or len(quote) > MAX_QUOTE:
        return False
    haystack = flatten("\n".join(source for source in sources if source))
    return needle in haystack


__all__ = ["MAX_QUOTE", "flatten", "verify"]
