"""What an email asked the taxpayer to send, read out of the email itself.

The completeness check has one question it cannot answer in Python. An auditor
pastes the email they sent - prose, in Arabic or English or both, numbered or
not, phrased however they phrase it - and the check needs to know what it asked
for. A keyword list over that would be tuned to the emails we happened to see
and would silently under-report every other one, which is the exact failure the
working rules put semantic classification behind a model to avoid.

So the model reads it, and then everything it returns is checked before any of
it counts:

    the quote must be in the email    an item whose quotation cannot be found
                                      in the text it was read from is
                                      discarded, and the discard is counted
    the kind must be a real kind      anything outside the document catalogue
                                      is dropped to no kind rather than
                                      inventing a category
    nothing is measured here          the model lists what was asked for; the
                                      comparison against what arrived, and
                                      every count in it, is Python's

The last of the three is the one that matters most. A model that is wrong about
an item produces one line on a screen an auditor can dismiss. A model that is
allowed to conclude something did not arrive produces a gap nobody can check.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from ..domain.documents import DOCUMENT_KIND_LABELS, DocumentKind
from .agents import AskedForAgent
from .parsing import parse_object

#: A quote longer than this is a model returning the email back rather than the
#: sentence that asks for something, and it verifies trivially against itself.
_MAX_QUOTE = 400


@dataclass(frozen=True, slots=True)
class AskedForItem:
    """One thing an email asked for, with the words it was read from."""

    what: str
    quote: str
    document_kind: DocumentKind | None = None


@dataclass(frozen=True, slots=True)
class AskedForReading:
    """What one email was read as, and whether it was read at all."""

    read: bool
    items: tuple[AskedForItem, ...] = ()
    #: Why nothing was read. Empty when it was.
    reason: str = ""
    #: Items dropped because their quote is not in the email.
    discarded: int = 0
    #: Items whose stated kind was not one of ours, kept without a kind.
    unclassified: int = 0

    @staticmethod
    def unread(reason: str) -> AskedForReading:
        return AskedForReading(read=False, reason=reason)


def _flatten(text: str) -> str:
    """Text reduced to what two renderings of the same sentence share.

    Compared rather than matched exactly because a quotation travels through a
    model: the spaces move, an Arabic presentation form comes back in its
    canonical shape, a bullet or a stray comma is dropped. None of that makes
    the sentence a different sentence. What is not normalised away is the words
    themselves - a quote whose *content* differs from the email fails, which is
    the case this guard exists for.
    """
    normalised = unicodedata.normalize("NFKC", text).casefold()
    # Punctuation in both scripts, and the bullets and list markers that sit in
    # front of a requested item.
    stripped = re.sub(r"[\s​-‏؛؟،؛.,;:!?\-–—*•·()\[\]\"'«»]+", " ", normalised)
    return stripped.strip()


def verify(quote: str, body: str, subject: str = "") -> bool:
    """Whether this quotation is actually in the email it was read from."""
    needle = _flatten(quote)
    if not needle or len(quote) > _MAX_QUOTE:
        return False
    return needle in _flatten(f"{subject}\n{body}")


def _kind(value: object) -> DocumentKind | None:
    text = str(value or "").strip().upper()
    try:
        return DocumentKind(text)
    except ValueError:
        return None


def kind_catalogue() -> str:
    """The kinds the model may choose from, as the prompt lists them."""
    return "\n".join(
        f"{kind.value} - {DOCUMENT_KIND_LABELS[kind]}"
        for kind in DocumentKind
        if kind in DOCUMENT_KIND_LABELS and kind is not DocumentKind.OTHER
    )


async def read_asked_for(
    agent: AskedForAgent, *, case_number: str, subject: str, body: str
) -> AskedForReading:
    """Asks the configured model what this email requested, and checks it back."""
    if not body.strip():
        return AskedForReading.unread("The recorded email has no body to read.")

    try:
        text = await agent.run(
            case_id=case_number, kinds=kind_catalogue(), subject=subject, body=body
        )
    except Exception:  # noqa: BLE001 - a model being unreachable is an outcome, not a crash
        return AskedForReading.unread(
            "The model could not be reached, so the email was not read. What was asked for on "
            "the structured request, and the workbooks that went out, are still compared."
        )

    payload = parse_object(text)
    if payload is None or payload.get("stand_in"):
        return AskedForReading.unread(
            "No model is configured, so the email was not read. What was asked for on the "
            "structured request, and the workbooks that went out, are still compared."
        )

    raw = payload.get("items")
    if not isinstance(raw, list):
        return AskedForReading.unread(
            "The model did not answer in the shape the prompt asked for, so the email was not read."
        )

    items: list[AskedForItem] = []
    discarded = unclassified = 0
    seen: set[str] = set()
    for entry in raw:
        if not isinstance(entry, dict):
            discarded += 1
            continue
        quote = str(entry.get("quote") or "").strip()
        what = str(entry.get("what") or "").strip()[:300]
        if not what or not verify(quote, body, subject):
            discarded += 1
            continue
        key = _flatten(quote)
        if key in seen:
            continue
        seen.add(key)
        kind = _kind(entry.get("document_kind"))
        if kind is None and str(entry.get("document_kind") or "").strip():
            unclassified += 1
        items.append(AskedForItem(what=what, quote=quote, document_kind=kind))

    return AskedForReading(
        read=True, items=tuple(items), discarded=discarded, unclassified=unclassified
    )
