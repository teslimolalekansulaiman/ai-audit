"""What a deposit is, asked once per wording and settled by an auditor.

Rule 22 compares bank deposits against the sales the return declares, and it
cannot be drawn until the credit side has been read: the deposits hold
transfers between the taxpayer's own accounts, owner funding, loans, refunds,
insurance proceeds and a good deal else, and only consideration for a supply is
comparable with declared sales at all.

Three things about how that reading is done, and each exists because the
obvious alternative fails:

**The question is asked positively.** Not "is this one of these exclusions" but
*is this consideration for a supply the taxpayer made*. Asked the other way, an
insurance payout correctly comes back "no, it is not a transfer, an owner
deposit or a loan" and is counted as a sales receipt - and the comparison
manufactures a difference out of a payout. Asked this way it comes back "not
consideration - insurance proceeds", in the model's own words, and the three
categories the rule names turn out to be how the answers usually group rather
than the only answers allowed.

**It is asked once per wording.** A statement repeats itself, and reading each
row separately would ask the same question hundreds of times and risk answering
it differently each time. Two identical descriptions cannot end up on opposite
sides of the comparison.

**Nothing counts until an auditor confirms it.** The comparison this feeds
raises Criticals, and a model's reading of four thousand narratives driving it
unreviewed is what every other confirm gate on this platform exists to prevent.
An unconfirmed reading is held and shown and contributes nothing.

And one thing it deliberately does not do: decide what to make of an undecided
line. A wording the model could not read is neither included nor excluded here.
Defaulted into the comparable population it would inflate the deposits and
manufacture an excess; defaulted out of it, it would shrink them and
manufacture a clean pass. Both are lies, so the arithmetic downstream reports a
range instead and this module reports what it could not settle.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..ai.criteria import Criteria, Disqualifier, Engager, Label, Line
from .enums import RoleSource
from .models import ReceiptReading
from .questions import (
    FINANCING,
    IN_THE_TRADE,
    INTERNAL_TRANSFER,
    OTHER_NON_SUPPLY,
    OUTSIDE_THE_TRADE,
    OWNER_FUNDING,
    RECEIPT_QUESTION_KEY,
)

#: The question rule 22 puts to the credit side, in the rule's own terms.
#:
#: Written here rather than assembled from a taxonomy, because it *is* the
#: rule: the criteria are what the classifier decides against, and a list of
#: categories in their place would be a list of the answers we happened to
#: think of.
#:
#: The key it is filed under is re-exported above rather than defined here, so
#: every module that already reads it from this one still can. It lives in
#: :mod:`app.investigation.questions`, which imports nothing: the criteria need
#: the AI layer, and the rule catalogue needs the key while the AI layer needs
#: the catalogue. The two were separate in the first place because a module
#: that only needs to find a stored reading should not have to import the
#: question's whole text - and so the two cannot drift.
RECEIPT_QUESTION = Criteria(
    label=RECEIPT_QUESTION_KEY,
    obligation=(
        "Bank deposits are being compared with the sales the VAT return declares, including "
        "the tax on them. Only money received as consideration for a supply the taxpayer made "
        "is comparable with declared sales; everything else on the credit side has to come out "
        "of the comparison, whatever it turns out to be."
    ),
    # The second sentence is the half the comparison stands on. Declared sales
    # are every supply the return declares, exempt and zero rated included, so
    # money received for a supply outside the trade belongs on this side of it.
    # The question used to list interest and the sale of an asset among the
    # things that are not payment for a supply, and so took out of the
    # comparison exactly the receipts a return declaring no exempt supply and no
    # disposal is silent about. Which treatment such a supply carries is not
    # this question's: it is asked only whether something was supplied, and in
    # which of the taxpayer's businesses.
    criteria=(
        "The line describes money received as consideration for a supply of goods or services "
        "the taxpayer made - a customer paying for what was sold to them, a collection against "
        "a sales invoice, a settlement of a customer balance, an advance for a supply to come. "
        "The supply need not be the taxpayer's trade, and need not carry tax: the proceeds of "
        "an asset the business sold, rent, and interest or profit earned on money the taxpayer "
        "deposited or lent are each received for something the taxpayer supplied."
    ),
    # Which business it was a supply of, read against what the taxpayer
    # actually does: rent is the trade of a business that lets property, and
    # interest the trade of one that lends. Both limbs stay in the comparison.
    # The second is what a return declaring no exempt supply is asked about.
    engaging=(
        Engager(
            "A supply in the course of the business the taxpayer is in - what it sells, paid "
            "for by the customer it sold it to, in advance, on account or in settlement.",
            IN_THE_TRADE,
        ),
        Engager(
            "A supply outside that business - the proceeds of an asset it used and sold, rent "
            "where letting is not what it does, interest or profit on money it deposited or "
            "lent where lending is not what it does, or any other income besides its trade.",
            OUTSIDE_THE_TRADE,
        ),
    ),
    disqualifying=(
        # The first three are the rule's own exclusions, in its own order:
        # "excluding inter-account transfers, owners' deposits, and financing".
        # Named so the comparison can show how much came out under each,
        # instead of grouping on whatever wording a reading happened to use -
        # which produced "Insurance payout", "Insurance proceeds" and "Refund
        # from insurer" as three exclusions of one thing.
        Disqualifier(
            "The line describes a movement between accounts the taxpayer itself holds.",
            INTERNAL_TRANSFER,
        ),
        Disqualifier(
            "The line describes money put in by an owner, a shareholder or a related party as "
            "funding rather than as payment for a supply.",
            OWNER_FUNDING,
        ),
        Disqualifier(
            "The line describes a loan, a facility drawdown, financing or any other borrowing.",
            FINANCING,
        ),
        # The fourth is not the rule's. A refund or an insurance payout is not
        # payment for a supply, so it is not comparable with declared sales -
        # but rule 22 names three exclusions and this is not one of them, so
        # taking it out is a judgement the rule does not make. Carried as
        # unstated, which is what stops it being netted off silently beside
        # the three that are.
        #
        # This is also the category that keeps the list honest. A closed
        # vocabulary of exclusions would quietly file everything it has no
        # heading for under the nearest one; this one exists to be named, and
        # the reason says what the line appears to be.
        Disqualifier(
            "The line describes money received for any other reason that is not payment for a "
            "supply the taxpayer made - a refund, a rebate, insurance proceeds, a grant, or "
            "anything else. Say in the reason what it appears to be.",
            OTHER_NON_SUPPLY,
            stated=False,
        ),
    ),
)


def question_for(accounts: Iterable[str] = (), names: Iterable[str] = ()) -> Criteria:
    """The deposit question, told who the taxpayer is and which accounts it holds.

    The first disqualifier - a movement between accounts the taxpayer itself
    holds - cannot be answered from a description. The reader needs the list,
    and until this existed it never got one: it was asked to apply a test
    against a fact nobody had given it, and the only answer available was to
    ignore the test. Seventy deposits saying "internal transfer" came back as
    consideration for a supply on exactly that.

    The names are the other half of the same gap. An account list settles a
    narrative that names an account. "TRANSFER TO ABC TRADING CO" names none,
    and without knowing who the taxpayer is the reader cannot tell whether ABC
    Trading is the taxpayer writing to itself or a customer paying an invoice -
    so it was left to infer from the word "transfer", which is the taxpayer's
    own word about the taxpayer's own money.

    The label does not change with either. It is the storage key, and a reading
    keyed on a list that grows every time an auditor confirms an account would
    lose every answer already given.
    """
    established: list[str] = []
    held = tuple(dict.fromkeys(reference for reference in accounts if reference))
    if held:
        established.append(f"Accounts the taxpayer is established to hold: {', '.join(held)}.")
    trading = tuple(dict.fromkeys(name for name in names if name))
    if trading:
        established.append(
            "Names the taxpayer is established to trade under: "
            f"{', '.join(trading)}. A counterparty that is none of these is not the taxpayer, "
            "whatever the line calls the movement."
        )
    return replace(RECEIPT_QUESTION, established=tuple(established))


#: Runs of whitespace, which are the only thing a fingerprint removes besides
#: case. Digits stay: masking them would merge a transfer from an account the
#: taxpayer holds with one from an account nobody has established, and that
#: distinction is the whole reason the accounts list exists.
_SPACES = re.compile(r"\s+")


def fingerprint(wording: str | None) -> str:
    """One narrative in the form two of them are compared in."""
    return _SPACES.sub(" ", (wording or "").strip()).casefold()


@dataclass(frozen=True, slots=True)
class Wording:
    """One distinct narrative, and every row that carries it."""

    text: str
    key: str
    rows: tuple[object, ...] = ()

    @property
    def count(self) -> int:
        return len(self.rows)


def distinct(lines: Sequence[object]) -> list[Wording]:
    """The narratives a statement actually carries, each once.

    Ordered by first appearance rather than by frequency, so a reviewer reads
    them in the order the statement does and can find one on the page.
    """
    found: dict[str, list[object]] = {}
    text: dict[str, str] = {}
    for line in lines:
        described = (getattr(line, "description", "") or "").strip()
        key = fingerprint(described)
        if not key:
            continue
        found.setdefault(key, []).append(line)
        text.setdefault(key, described)
    return [Wording(text=text[key], key=key, rows=tuple(rows)) for key, rows in found.items()]


def as_lines(wordings: Sequence[Wording]) -> list[Line]:
    """The wordings as the classifier takes them.

    The reference is the fingerprint, not a row number: the answer is about the
    wording and is applied back to every row carrying it.
    """
    return [
        Line(row_id=None, ref=wording.key, counterparty="", description=wording.text) for wording in wordings
    ]


@dataclass(frozen=True, slots=True)
class Reading:
    """What one wording was read as, and whether anybody has agreed."""

    wording: str
    key: str
    label: Label
    reason: str
    account_reference: str = ""
    #: Which of the question's declared exclusions took it out, where one did.
    #: Empty for a wording that engages, one nobody could decide, one no
    #: declared exclusion fits, and one read before the question named any.
    disqualifier: str = ""
    #: Which limb of the criteria it engaged, where the question named limbs.
    #: Empty on everything that does not engage, and on a wording that engages
    #: while fitting no declared limb.
    engaged_under: str = ""
    #: The counterparty the wording names, copied from it. Checked against the
    #: names the taxpayer is established to trade under; never parsed.
    counterparty_name: str = ""
    confirmed: bool = False

    @property
    def engages(self) -> bool:
        """Whether the criteria reached this wording, whatever they asked.

        The neutral name, because the store is per question and the questions
        are not all about money arriving: one asks whether a deposit is payment
        for a supply, another whether a purchase is expenditure an auditor has
        to satisfy themselves about. Both get the same four labels.
        """
        return self.label is Label.ENGAGES

    @property
    def is_consideration(self) -> bool:
        """Rule 22's name for the same answer."""
        return self.engages

    @property
    def is_excluded(self) -> bool:
        """Read as something other than payment for a supply.

        ``EXCLUDED`` and ``NOT_ENGAGED`` both land here. The question is asked
        positively, so a line the criteria do not reach and one an exception
        takes back out are the same answer to it - the difference matters to an
        article and not to this.
        """
        return self.label in (Label.NOT_ENGAGED, Label.EXCLUDED)

    @property
    def is_unclear(self) -> bool:
        return self.label is Label.UNCLEAR

    @property
    def excluded_under(self) -> str:
        """The exclusion this wording was filed under, if it was excluded.

        Empty on anything that is not an exclusion, so a caller cannot file a
        line under a heading by reading this off a wording that engages.
        """
        return self.disqualifier if self.is_excluded else ""

    @property
    def engaged_limb(self) -> str:
        """The limb this wording engaged, if it engaged one.

        The mirror of :attr:`excluded_under`, and empty on anything that does
        not engage for the same reason: a caller must not be able to file a
        line under an Article 50 limb by reading a stale value off a wording
        the same verdict says the article does not reach.
        """
        return self.engaged_under if self.engages else ""

    @property
    def reached_with_exception(self) -> bool:
        """Reached by the criteria, and taken back out by one of their exceptions.

        Kept apart from :attr:`is_excluded`, which folds this together with a
        line the criteria never reached. That fold is right where the only
        question is whether the line stays in a comparison, and wrong the
        moment the answers are grouped for somebody to read: "hospitality, but
        the employer is obliged to provide it" and "raw materials" are opposite
        arguments, and a screen that puts both under one heading has hidden the
        one worth reading.
        """
        return self.label is Label.EXCLUDED


@dataclass(slots=True)
class Held:
    """Every reading this taxpayer has for one question."""

    readings: dict[str, Reading] = field(default_factory=dict)

    def of(self, wording: str | None) -> Reading | None:
        return self.readings.get(fingerprint(wording))

    @property
    def confirmed(self) -> dict[str, Reading]:
        return {key: read for key, read in self.readings.items() if read.confirmed}

    @property
    def awaiting(self) -> tuple[Reading, ...]:
        """Read and not yet agreed. Shown, and counted in nothing."""
        return tuple(read for read in self.readings.values() if not read.confirmed)

    def taken(self, *, on_proposals: bool) -> dict[str, Reading]:
        """The readings a round may work from.

        The confirmed ones, which is the gate as it has always stood - or every
        reading there is, where the auditor chose to proceed without settling
        them. That choice does not make a proposal into an agreement: each
        reading still carries :attr:`Reading.confirmed`, so anything that
        rested on one can say which, and the store is untouched. A confirmation
        is remembered for this taxpayer and reused on their later cases, so one
        written that nobody gave is a fact no later round could tell from the
        real thing.

        Running on them and agreeing with them are different acts, and only the
        second is the auditor's to make.
        """
        return dict(self.readings) if on_proposals else self.confirmed


def with_limbs(engagement: Held, limbs: Held) -> Held:
    """One question's readings, carrying the limb a second question established.

    The limb used to ride on the engagement reading, returned in the same reply
    that decided whether a line engaged at all. That cost the check: the pair
    asked the model for a label, a reason, two copied names, a named exclusion
    and one of Article 50's seven limbs, and on a small model none of it came
    back - sixty-seven of sixty-seven descriptions, at forty lines a call and at
    ten and at two. Nothing was classified, so a register of gifts and an Eid
    ice-cream cart reported as a check that had not run.

    So they are two readings now, and this is where they are read as one. Every
    consumer downstream asks a reading for its ``engaged_limb`` and still can;
    what changed is which question answered it.

    A wording the limb reading never reached, or reached without placing, keeps
    the engagement reading exactly as it stands - which is a flagged line with no
    limb, and is filed as unplaced rather than dropped. Grouping cannot decide
    whether something was found.
    """
    merged = {}
    for key, read in engagement.readings.items():
        placed = limbs.readings.get(key)
        limb = placed.engaged_limb if placed is not None else ""
        merged[key] = replace(read, engaged_under=limb) if limb and read.engages else read
    return Held(merged)


async def activities(session: AsyncSession, taxpayer_id: uuid.UUID) -> tuple[str, ...]:
    """What the taxpayer is registered to do.

    Every question asked of a document needs it. Without it, "money received for
    a supply the taxpayer made" has no business to be about and "expenditure for
    the taxable activity" has no activity, and both readings would be guessing
    at the trade - a celebration cake is a different question at a school and at
    a bakery.
    """
    from ..models import Taxpayer

    taxpayer = await session.get(Taxpayer, taxpayer_id)
    if taxpayer is None:
        return ()
    await session.refresh(taxpayer, ["activities"])
    return tuple(item.activity_code for item in sorted(taxpayer.activities, key=lambda a: a.position))


async def held_for(session: AsyncSession, taxpayer_id: uuid.UUID, question: str) -> Held:
    """Every reading recorded for this taxpayer against this question."""
    rows = (
        (
            await session.execute(
                select(ReceiptReading).where(
                    ReceiptReading.taxpayer_id == taxpayer_id,
                    ReceiptReading.question == question,
                )
            )
        )
        .scalars()
        .all()
    )
    return Held(
        {
            row.fingerprint: Reading(
                wording=row.wording,
                key=row.fingerprint,
                label=_label(row.label),
                reason=row.reason,
                account_reference=row.account_reference,
                disqualifier=row.disqualifier,
                engaged_under=row.engaged_under,
                counterparty_name=row.counterparty_name,
                confirmed=row.confirmed,
            )
            for row in rows
        }
    )


def _label(value: str) -> Label:
    """A stored label read back.

    An unreadable one becomes UNCLEAR rather than raising: a row written by a
    version that knew a label this one does not is a reading nobody can act on,
    and treating it as unassessed is true.
    """
    try:
        return Label(value)
    except ValueError:
        return Label.UNCLEAR


def unread(wordings: Sequence[Wording], held: Held) -> list[Wording]:
    """The wordings this taxpayer has no reading for yet.

    What makes the next period cheap: the same statement format arrives, and
    only what the taxpayer has started writing since is put to a model.
    """
    return [wording for wording in wordings if wording.key not in held.readings]


async def record(
    session: AsyncSession,
    taxpayer_id: uuid.UUID,
    question: str,
    wording: Wording,
    verdict: object,
    *,
    model: str = "",
    prompt_version: str = "",
    trace_id: uuid.UUID | None = None,
    proposed_from: RoleSource = RoleSource.MODEL,
) -> ReceiptReading | None:
    """Stores one reading, unconfirmed. Returns nothing if one is already held.

    Never overwrites. A reading an auditor has agreed is their decision, and a
    later round finding the same wording does not get to revise it on their
    behalf - if it should change, they change it.
    """
    existing = await session.scalar(
        select(ReceiptReading).where(
            ReceiptReading.taxpayer_id == taxpayer_id,
            ReceiptReading.question == question,
            ReceiptReading.fingerprint == wording.key,
        )
    )
    if existing is not None:
        return None
    row = ReceiptReading(
        taxpayer_id=taxpayer_id,
        question=question,
        fingerprint=wording.key,
        wording=wording.text,
        label=getattr(verdict, "label", Label.UNCLEAR).value,
        reason=getattr(verdict, "reason", ""),
        account_reference=getattr(verdict, "account_reference", ""),
        disqualifier=getattr(verdict, "disqualifier", "") or "",
        engaged_under=getattr(verdict, "engaged_under", "") or "",
        counterparty_name=getattr(verdict, "counterparty_name", "") or "",
        model=model,
        prompt_version=prompt_version,
        trace_id=trace_id,
        proposed_from=proposed_from,
    )
    session.add(row)
    await session.flush()
    return row


async def answer(
    session: AsyncSession,
    taxpayer_id: uuid.UUID,
    question: str,
    wording: Wording,
    label: Label,
    *,
    by: str,
    reason: str = "",
    disqualifier: str | None = None,
    engaged_under: str | None = None,
) -> ReceiptReading:
    """The auditor's reading of one wording, whether or not a model read it first.

    Where a model's reading is held this is :func:`relabel`. Where none is -
    no model configured, a call that failed, a wording that arrived after the
    reading ran - it used to be nothing at all: the screen offered the wording,
    the route answered "no reading for that wording", and the question the
    wording fed could not be settled on this platform by anybody. A car on a
    construction company's purchase register stayed unanswerable for as long
    as the model did.

    So the auditor's answer is recorded as a reading of its own, marked as
    theirs from the start, and confirmed - it is their decision, and nobody
    else's proposal stands behind it.
    """
    await record(session, taxpayer_id, question, wording, None, proposed_from=RoleSource.AUDITOR)
    row = await relabel(
        session,
        taxpayer_id,
        question,
        wording.key,
        label,
        by=by,
        reason=reason,
        disqualifier=disqualifier,
        engaged_under=engaged_under,
    )
    if row is None:  # recorded a line above, so only a concurrent delete reaches here
        raise LookupError(f"the reading of {wording.key!r} vanished as it was written")
    return row


def find(wordings: Sequence[Wording], key: str) -> Wording | None:
    """One wording by its key, among those a case's population actually carries.

    What stops an answer being recorded against a wording the case does not
    hold: a reading is stored for the taxpayer and read on every later case,
    so one written against a key nothing on this file carries would be an
    answer to a question nobody was asked.
    """
    return next((wording for wording in wordings if wording.key == key), None)


async def confirm(
    session: AsyncSession,
    taxpayer_id: uuid.UUID,
    question: str,
    keys: Sequence[str],
    *,
    by: str,
) -> int:
    """Marks readings as agreed. Returns how many this changed.

    The gate rule 22 waits on. Until an auditor has been through them, the
    comparison reports that it has not been classified rather than reporting a
    figure drawn from a reading nobody checked.
    """
    if not keys:
        return 0
    rows = (
        (
            await session.execute(
                select(ReceiptReading).where(
                    ReceiptReading.taxpayer_id == taxpayer_id,
                    ReceiptReading.question == question,
                    ReceiptReading.fingerprint.in_(list(keys)),
                )
            )
        )
        .scalars()
        .all()
    )
    changed = 0
    for row in rows:
        if row.confirmed:
            continue
        row.confirmed = True
        row.confirmed_by = by
        row.confirmed_at = datetime.now(UTC)
        changed += 1
    await session.flush()
    return changed


async def relabel(
    session: AsyncSession,
    taxpayer_id: uuid.UUID,
    question: str,
    key: str,
    label: Label,
    *,
    by: str,
    reason: str = "",
    disqualifier: str | None = None,
    engaged_under: str | None = None,
) -> ReceiptReading | None:
    """The auditor disagreeing with a reading, which is the point of showing it.

    Recorded as confirmed by them, because a label they chose is theirs whether
    or not it is the one the model proposed.

    A label that is not an exclusion clears the heading rather than leaving the
    old one attached. Otherwise a wording moved from "financing" to "payment
    for a supply" would stay filed under financing, and the comparison would
    both count it and explain it away.

    The limb is cleared the same way and for the same reason, on the other side
    of the answer: a wording the auditor moves out of ENGAGES keeps no Article
    50 limb, or the group would still hold a row the same reading now says the
    article does not reach.
    """
    row = await session.scalar(
        select(ReceiptReading).where(
            ReceiptReading.taxpayer_id == taxpayer_id,
            ReceiptReading.question == question,
            ReceiptReading.fingerprint == key,
        )
    )
    if row is None:
        return None
    row.label = label.value
    if reason:
        row.reason = reason
    if label in (Label.NOT_ENGAGED, Label.EXCLUDED):
        # Left alone when the caller says nothing, so agreeing a label without
        # touching the heading keeps the one already there.
        if disqualifier is not None:
            row.disqualifier = disqualifier
    else:
        row.disqualifier = ""
    if label is Label.ENGAGES:
        # Left alone when the caller says nothing, so agreeing a reading keeps
        # the limb the model proposed; set when the auditor moves it.
        if engaged_under is not None:
            row.engaged_under = engaged_under
    else:
        row.engaged_under = ""
    row.confirmed = True
    row.confirmed_by = by
    row.confirmed_at = datetime.now(UTC)
    await session.flush()
    return row
