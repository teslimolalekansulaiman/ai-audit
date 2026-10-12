"""An email in Arabic, under the original, in the box it was written in.

The auditor writes to the taxpayer and wants the same letter in Arabic beneath
it. Which words to use is the model's to choose; the figures are not. A letter
to a taxpayer is made of the amounts, dates, periods and references it asks
about, and a translation that turns 1,250,000 into 125,000, or ten working days
into fifteen, is a different letter that reads as the same one. So every figure
in the original has to come back in the translation and nothing new may appear,
and that is checked here, in Python - not asked of the model, and not left to
whoever reads the Arabic.

A translation that fails the check is asked for once more, with what it got
wrong named, and then refused rather than inserted. Arabic in the box is read
as Arabic that is right.

Nothing is stored. The translation goes back to the form, where the auditor
reads it, edits it and decides whether it goes out.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from ..rag.text import ARABIC_RANGE, detect_language, normalise_digits
from .agents import EmailTranslationAgent
from .parsing import parse_object

logger = logging.getLogger(__name__)

#: How many times the model is asked before the translation is refused.
ATTEMPTS = 2

#: The separators Arabic writes inside a number, as the ASCII ones they are.
_SEPARATORS = str.maketrans({"٫": ".", "٬": ","})

#: A figure and whatever joins its parts: 1,250,000.00 / 31/03/2025 /
#: 2026-00001 / 10:30. It starts and ends on a digit, so the full stop or comma
#: closing a sentence is never part of it.
_FIGURE = re.compile(r"\d(?:[\d,./:\-]*\d)?")

#: An amount or a count: digits, thousands separators, a decimal part.
_PLAIN = re.compile(r"^(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?$")

_LATIN_LETTER = re.compile(r"[A-Za-z]")

#: "the 15th of April": a figure, and the Arabic writes it as one.
_ORDINAL = re.compile(r"(st|nd|rd|th)(?![A-Za-z])", re.IGNORECASE)

#: One or two digits inside a word or a code - Q1, A4, B2B - which a
#: translation is entitled to write as words. A longer run beside letters is
#: still a figure: SAR1,250,000 and INV00123 are amounts and references.
_SHORT = re.compile(r"^\d{1,2}$")

#: Addresses keep their Latin letters in an Arabic email, so they say nothing
#: about which language it is in.
_ADDRESSES = re.compile(r"\S+@\S+|https?://\S+|www\.\S+", re.IGNORECASE)

NO_MODEL = "No model is configured, so there is nothing to translate with. Nothing was added to the email."


@dataclass(frozen=True, slots=True)
class Translation:
    """The Arabic for an email, or why there is none."""

    translated: bool
    arabic: str = ""
    #: Why nothing was translated. Empty when it was.
    reason: str = ""


def figures(text: str) -> dict[str, str]:
    """Every figure in a text, by value, with the way it was first written.

    By value so a figure written another way is the same figure: 1,250,000.00
    and 1250000, 03 and 3, a date with its day first and with its year first.
    A short number that is part of a code - Q1, A4 - is not a figure here,
    because a translation is entitled to write it as words.
    """
    found: dict[str, str] = {}
    normal = normalise_digits(text).translate(_SEPARATORS)
    for match in _FIGURE.finditer(normal):
        digits = match.group(0)
        before = normal[match.start() - 1 : match.start()]
        after = normal[match.end() : match.end() + 1]
        ordinal = _ORDINAL.match(normal, match.end())
        if ordinal:
            written = digits + ordinal.group(1)
        elif (_LATIN_LETTER.match(before) or _LATIN_LETTER.match(after)) and _SHORT.match(digits):
            continue
        else:
            written = digits
        for value in _values(digits):
            found.setdefault(value, written)
    return found


def _values(written: str) -> list[str]:
    if _PLAIN.match(written):
        try:
            return [format(Decimal(written.replace(",", "")).normalize(), "f")]
        except InvalidOperation:
            return [written]
    # A date, a range or a reference: each of its parts, in any order.
    return [str(int(part)) for part in re.findall(r"\d+", written)]


def compare(original: str, arabic: str) -> tuple[list[str], list[str]]:
    """The figures the translation lost, and the ones it brought in."""
    wanted = figures(original)
    given = figures(arabic)
    # Each as it was written, once: a date carries three values and is one figure.
    lost = list(dict.fromkeys(written for value, written in wanted.items() if value not in given))
    brought = list(dict.fromkeys(written for value, written in given.items() if value not in wanted))
    return lost, brought


def already_arabic(text: str) -> bool:
    """Written in Arabic already, by which script carries the text.

    By proportion rather than by the presence of a Latin letter, because an
    Arabic email quotes references as they are written - VAT-2026-00001,
    INV-000168 - and is still an Arabic email. Addresses are set aside first.
    """
    return detect_language(_ADDRESSES.sub(" ", text)) == "ar"


async def translate_to_arabic(agent: EmailTranslationAgent, *, case_number: str, text: str) -> Translation:
    """Asks the configured model for the Arabic, and checks its figures back."""
    if not text.strip():
        return Translation(translated=False, reason="There is nothing in the email to translate yet.")
    if already_arabic(text):
        return Translation(translated=False, reason="The email is already in Arabic.")

    correction = ""
    reason = ""
    for _ in range(ATTEMPTS):
        try:
            reply = await agent.run(case_id=case_number, text=text, correction=correction)
        except Exception as error:  # noqa: BLE001 - a model being unavailable is not a crash
            # The type, never the message: a gateway's error can quote the
            # request back, and the request is the taxpayer's letter.
            kind = type(error).__name__
            logger.warning("The email could not be translated: %s", kind)
            return Translation(
                translated=False,
                reason=f"The model could not be reached ({kind}). Nothing was added to the email.",
            )

        payload = parse_object(reply)
        if payload is not None and payload.get("stand_in"):
            return Translation(translated=False, reason=NO_MODEL)
        arabic = str((payload or {}).get("arabic") or "").strip()
        if not arabic or not ARABIC_RANGE.search(arabic):
            reason = "The model did not return an Arabic translation. Nothing was added to the email."
            correction = ""
            continue

        lost, brought = compare(text, arabic)
        if not lost and not brought:
            return Translation(translated=True, arabic=arabic)
        reason = _refusal(lost, brought)
        correction = _correction(lost, brought)

    return Translation(translated=False, reason=reason)


def _listed(written: list[str]) -> str:
    return ", ".join(written[:8]) + (f" and {len(written) - 8} more" if len(written) > 8 else "")


def _refusal(lost: list[str], brought: list[str]) -> str:
    said = []
    if lost:
        said.append(f"left out or changed {_listed(lost)}")
    if brought:
        said.append(f"wrote {_listed(brought)}, which the email does not say")
    return (
        f"The translation did not keep the email's figures as written: it {' and '.join(said)}. "
        "Nothing was added to the email. Translate it again, or write the Arabic yourself."
    )


def _correction(lost: list[str], brought: list[str]) -> str:
    """What the second attempt is told about the first. Facts only."""
    said = []
    if lost:
        said.append(f"left out or changed these figures: {'; '.join(lost)}")
    if brought:
        said.append(f"wrote these, which are not in the email: {'; '.join(brought)}")
    return (
        f"An earlier translation of this email {' and '.join(said)}. "
        "Copy every figure exactly as the email writes it.\n\n"
    )
