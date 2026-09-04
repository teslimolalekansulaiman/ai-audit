"""What the Evidence Reviewer read, checked back against what it was sent.

The same arrangement :mod:`app.ai.asked_for` uses on an email, applied to the
text a taxpayer's own records carry. The model reads; everything it returns is
verified before any of it counts:

    the quote must be in the passages   a reading whose quotation cannot be
                                        found in the text it was sent is
                                        discarded, and the discard is counted
    the locator must be one we gave     a reading pointing at a row that was
                                        never sent is discarded rather than
                                        attached to whichever row it names
    the bearing must be one of three    anything else becomes NEUTRAL, because
                                        a reviewer that invents a fourth verdict
                                        is not answering the question asked
    nothing is counted here             the reviewer reports what passages say;
                                        how many, how much and what follows are
                                        the engine's

The locator check is the one that is easy to leave out and expensive to. A
verified quote with a fabricated locator produces a reading that is genuinely
in the file, attached to a row that does not say it - which is worse than an
invented reading, because an auditor who goes and looks finds real text there
and has no reason to doubt the rest of it.

None of this makes a reading a fact. A quotation that verifies proves the words
exist, not that the model understood them, and nothing downstream may treat a
verified reading as anything but a proposal an auditor can overrule.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from ..investigation.narrative import Gathering, Passage
from .agents import EvidenceReviewerAgent
from .parsing import parse_object
from .quoting import verify

#: The three answers to "which way does this bear". A reviewer that returns
#: anything else is not answering the question, and its reading is kept as
#: neutral rather than dropped: the text it quoted is still real.
BEARINGS = ("FOR", "AGAINST", "NEUTRAL")


@dataclass(frozen=True, slots=True)
class Reading:
    """One thing the reviewer says a passage says."""

    reading: str
    quote: str
    locator: str
    bearing: str = "NEUTRAL"
    #: The passage it was read from, resolved from the locator.
    passage: Passage | None = None


@dataclass(frozen=True, slots=True)
class Review:
    """What one reading pass produced, and whether it happened at all."""

    read: bool
    readings: tuple[Reading, ...] = ()
    #: Why nothing was read. Empty when something was.
    reason: str = ""
    #: Readings dropped because their quote is not in the passages.
    unquoted: int = 0
    #: Readings dropped because their locator names no passage we sent.
    misplaced: int = 0
    #: Readings whose stated bearing was not one of the three, kept as neutral.
    unclassified: int = 0

    @staticmethod
    def unread(reason: str) -> Review:
        return Review(read=False, reason=reason)

    def bearing_on(self, bearing: str) -> tuple[Reading, ...]:
        return tuple(item for item in self.readings if item.bearing == bearing)

    @property
    def against(self) -> tuple[Reading, ...]:
        """The readings that argue against the hypothesis.

        Exposed by name because this is the set the challenge is built from,
        and a reviewer that found an ordinary explanation written on the face
        of the record has done the most useful thing it can do.
        """
        return self.bearing_on("AGAINST")


def _passages_prompt(gathering: Gathering) -> str:
    return "\n".join(f"[{passage.locator}] {passage.text}" for passage in gathering.passages)


async def review(
    agent: EvidenceReviewerAgent,
    gathering: Gathering,
    *,
    case_number: str,
    question: str,
) -> Review:
    """Asks the configured model what the case's records say, and checks it back."""
    if not gathering.passages:
        return Review.unread(
            "None of the documents held carry text to read - no description, narration or "
            "account name reached the parse."
        )

    try:
        text = await agent.run(
            case_id=case_number,
            question=question,
            limitation=gathering.limitation() or "Every row carrying text was read.",
            passages=_passages_prompt(gathering),
        )
    except Exception:  # noqa: BLE001 - a model being unreachable is an outcome, not a crash
        return Review.unread(
            "The model could not be reached, so the descriptions on the records were not "
            "read. Everything the deterministic layer measured still stands."
        )

    payload = parse_object(text)
    if payload is None or payload.get("stand_in"):
        return Review.unread(
            "No model is configured, so the descriptions on the records were not read. "
            "Everything the deterministic layer measured still stands."
        )

    raw = payload.get("readings")
    if not isinstance(raw, list):
        return Review.unread(
            "The model did not answer in the shape the prompt asked for, so nothing was read."
        )

    return _accept(raw, gathering.passages)


def _accept(raw: Sequence[object], passages: Sequence[Passage]) -> Review:
    """Everything that survives verification, and a count of what did not."""
    by_locator = {passage.locator: passage for passage in passages}
    sources = [passage.text for passage in passages]

    readings: list[Reading] = []
    unquoted = misplaced = unclassified = 0
    for entry in raw:
        if not isinstance(entry, dict):
            unquoted += 1
            continue

        statement = str(entry.get("reading") or "").strip()[:600]
        quote = str(entry.get("quote") or "").strip()
        locator = str(entry.get("locator") or "").strip()
        if not statement:
            unquoted += 1
            continue

        passage = by_locator.get(locator)
        if passage is None:
            misplaced += 1
            continue
        # Checked against the passage it names first, and the whole set second.
        # A model that quotes correctly but mislabels which row is less wrong
        # than one that invents the text, and the locator it gave is already
        # known to be one we sent - so the reading is kept against that row.
        if not verify(quote, passage.text) and not verify(quote, *sources):
            unquoted += 1
            continue

        bearing = str(entry.get("bearing") or "").strip().upper()
        if bearing not in BEARINGS:
            unclassified += 1
            bearing = "NEUTRAL"

        readings.append(
            Reading(
                reading=statement,
                quote=quote,
                locator=locator,
                bearing=bearing,
                passage=passage,
            )
        )

    return Review(
        read=True,
        readings=tuple(readings),
        unquoted=unquoted,
        misplaced=misplaced,
        unclassified=unclassified,
    )


__all__ = ["BEARINGS", "Reading", "Review", "review"]
