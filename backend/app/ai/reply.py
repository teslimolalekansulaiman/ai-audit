"""What the taxpayer's own reply says about the things we asked them for.

The completeness check reads two records against each other - what was asked,
and what arrived - and until now both were files. That leaves a whole class of
ask with nowhere to land. An auditor writes "please explain the movement in
output tax between Q2 and Q3"; the taxpayer answers it in a paragraph. No file
arriving proves that ask was answered and no file missing proves it was not, so
it sat on the screen permanently grey, and the case file held one side of a
conversation.

So the reply is read too. The model is given the reply and the list of things
this taxpayer was actually asked for, and reports which of them the reply
speaks to, quoting the words. Everything it returns is checked before any of it
counts:

    the quote must be in the reply   an item whose quotation cannot be found in
                                     the text is discarded, and counted
    the ask must be one of ours      an item naming something nobody asked this
                                     taxpayer for is discarded, and counted
    the stance is what was said      four states, each recognisable from the
                                     words themselves, and none of them a
                                     judgement about whether the answer is good

Three things this deliberately does not do, and each is a rule rather than an
omission.

**It does not decide whether an answer is adequate.** "The Q3 movement is the
cancelled Aramco contract" is a claim, and whether it holds is the audit - the
registers say whether a contract of that size was reversed, and that is
arithmetic, not reading. A model grading the explanation would settle a case on
a paragraph of prose.

**It does not decide that a document arrived.** A taxpayer writing "the bank
statements are attached" has said something useful and has not put a file on the
case. Whether the file is there is a question about the file, and completeness
answers it from the documents. The stance annotates the row; it never fills it.

**It does not distinguish "cannot" from "will not".** A reply that says the
records were lost in an office move and one that declines to produce them both
land in WITHHELD, carrying their own words. Which of the two an auditor is
reading is a judgement with consequences, and it is theirs.

And one thing it does beyond the asks. A taxpayer answering a document request
routinely says something in passing that no request asked about and an auditor
would want to know - the accounting system changed mid-period, a branch was
sold, a warehouse fire took the 2024 records, the person who filed the returns
has left. None of it maps to an ask, so a reader confined to the ask list drops
it on the floor. It is reported separately, quoted, and it settles nothing: a
note is something to look at, not an answer to anything.

The bar is deliberately high. Pleasantries, acknowledgements and restatements of
what was asked are not notes, and a screen carrying five of those per reply is a
screen an auditor stops reading.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum

from .agents import TaxpayerReplyAgent
from .parsing import parse_object
from .quoting import flatten, verify

#: More than a reply plausibly speaks to. A model returning eighty items about
#: nine asks has misunderstood the task, and the excess is noise on a screen.
MAX_ITEMS = 40

#: A reply carrying more than a handful of things worth knowing is a model
#: reporting pleasantries. Capped low on purpose - the value of this list is
#: that an auditor reads all of it.
MAX_NOTES = 5


class Stance(StrEnum):
    """What the reply does about one ask, as the reply's own words show it.

    Four rather than six. The two that were dropped - refusing versus being
    unable, and answering fully versus partly - are both judgements about the
    taxpayer rather than readings of the text, and both are the auditor's to
    make with the quotation in front of them.
    """

    #: The reply gives the substance that was asked for. The only stance that
    #: can settle an ask by itself, and only where the ask was never a document.
    ANSWERED = "ANSWERED"
    #: Says the thing is attached, enclosed, or is on its way. Says nothing
    #: about whether it is on the case - completeness answers that from files.
    SENDING = "SENDING"
    #: Says it is not being provided: not held, cannot be produced, or declined.
    WITHHELD = "WITHHELD"
    #: Speaks to the ask without doing any of the three - a partial answer, a
    #: question back, a clarification. The reading that claims least.
    ADDRESSED = "ADDRESSED"


STANCE_LABELS: dict[Stance, str] = {
    Stance.ANSWERED: "Answered in the reply",
    Stance.SENDING: "Says it is being sent",
    Stance.WITHHELD: "Says it is not being provided",
    Stance.ADDRESSED: "Mentioned in the reply",
}


@dataclass(frozen=True, slots=True)
class ReplyItem:
    """One thing the reply said about one ask, with the words it was read from."""

    #: The key of the ask this speaks to, as it was given to the model.
    ask: str
    stance: Stance
    #: The words from the reply, verbatim and in the language they were written.
    quote: str

    @property
    def label(self) -> str:
        return STANCE_LABELS[self.stance]


@dataclass(frozen=True, slots=True)
class ReplyNote:
    """Something the reply raises that answers no ask, and is worth knowing.

    It settles nothing. A note is a reason for an auditor to look at something,
    and turning one into an answer would be the model deciding what matters.
    """

    #: What it is, in a short English line.
    note: str
    #: The taxpayer's own words, verified against the reply before storage.
    quote: str


@dataclass(frozen=True, slots=True)
class ReplyReading:
    """What one reply was read as saying, and whether it was read at all."""

    read: bool
    items: tuple[ReplyItem, ...] = ()
    #: Things the reply raises that answer no ask. See ReplyNote.
    notes: tuple[ReplyNote, ...] = ()
    #: Why nothing was read. Empty when it was.
    reason: str = ""
    #: Items dropped because their quote is not in the reply.
    discarded: int = 0
    #: Items dropped because they named an ask nobody put to this taxpayer.
    unmatched: int = 0

    @staticmethod
    def unread(reason: str) -> ReplyReading:
        return ReplyReading(read=False, reason=reason)


def _stance(value: object) -> Stance:
    """The stance the model named, or the one that claims least.

    An unrecognised stance is not discarded, because the item still carries a
    verified quotation and a real ask - the reply does speak to it, which is
    true whatever word the model reached for. It degrades to ADDRESSED, which is
    the weakest of the four and cannot settle anything on its own.
    """
    try:
        return Stance(str(value or "").strip().upper())
    except ValueError:
        return Stance.ADDRESSED


def ask_catalogue(asks: Mapping[str, str]) -> str:
    """The asks the model may name, as the prompt lists them.

    Given as an explicit closed list because it *is* one: these are the things
    this taxpayer was asked for, and an item naming anything else is about a
    conversation that did not happen.
    """
    return "\n".join(f"{key} - {text}" for key, text in asks.items())


async def read_reply(
    agent: TaxpayerReplyAgent,
    *,
    case_number: str,
    subject: str,
    body: str,
    asks: Mapping[str, str],
) -> ReplyReading:
    """Asks the configured model what this reply says about each ask.

    Returns unread rather than raising, in every direction: a model that is
    unreachable, unconfigured or answering in the wrong shape is an outcome the
    screen reports, and the document comparison runs regardless.
    """
    if not body.strip():
        return ReplyReading.unread("The recorded reply has no body to read.")
    if not asks:
        return ReplyReading.unread(
            "Nothing has been asked of this taxpayer on the record, so there is nothing to read "
            "the reply against. Record the request you sent, and confirm what it asked for."
        )

    try:
        text = await agent.run(case_id=case_number, asks=ask_catalogue(asks), subject=subject, body=body)
    except Exception:  # noqa: BLE001 - a model being unreachable is an outcome, not a crash
        return ReplyReading.unread(
            "The model could not be reached, so the reply was not read. What arrived as documents "
            "is still compared against what was asked for."
        )

    payload = parse_object(text)
    if payload is None or payload.get("stand_in"):
        return ReplyReading.unread(
            "No model is configured, so the reply was not read. What arrived as documents is "
            "still compared against what was asked for."
        )

    raw = payload.get("items")
    if not isinstance(raw, list):
        return ReplyReading.unread(
            "The model did not answer in the shape the prompt asked for, so the reply was not read."
        )

    items: list[ReplyItem] = []
    discarded = unmatched = 0
    seen: set[tuple[str, str]] = set()
    for entry in raw[:MAX_ITEMS]:
        if not isinstance(entry, dict):
            discarded += 1
            continue
        ask = str(entry.get("ask") or "").strip()
        quote = str(entry.get("quote") or "").strip()
        if ask not in asks:
            unmatched += 1
            continue
        if not verify(quote, body, subject):
            discarded += 1
            continue
        key = (ask, flatten(quote))
        if key in seen:
            continue
        seen.add(key)
        items.append(ReplyItem(ask=ask, stance=_stance(entry.get("stance")), quote=quote))

    # The same quotation guard, for the same reason: an auditor cannot act on
    # words nobody can find in the email they were supposedly read from.
    notes: list[ReplyNote] = []
    told: set[str] = set()
    for entry in payload.get("notes") or []:
        if len(notes) >= MAX_NOTES:
            break
        if not isinstance(entry, dict):
            discarded += 1
            continue
        note = str(entry.get("note") or "").strip()[:300]
        quote = str(entry.get("quote") or "").strip()
        if not note or not verify(quote, body, subject):
            discarded += 1
            continue
        key = flatten(quote)
        if key in told:
            continue
        told.add(key)
        notes.append(ReplyNote(note=note, quote=quote))

    return ReplyReading(
        read=True,
        items=tuple(items),
        notes=tuple(notes),
        discarded=discarded,
        unmatched=unmatched,
    )


__all__ = [
    "MAX_ITEMS",
    "MAX_NOTES",
    "STANCE_LABELS",
    "ReplyItem",
    "ReplyNote",
    "ReplyReading",
    "Stance",
    "read_reply",
]
