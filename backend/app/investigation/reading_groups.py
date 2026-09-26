"""Turning a page of readings into populations an auditor can work.

A screen that lists eighty-seven descriptions sorted by tax is a screen nobody
can start. The auditor's question is not "what does line forty say" but "how
much of this register is hospitality, and what would take it back out" - and the
answer to that was available all along, scattered one row at a time across a
list.

So the readings are grouped, and the grouping is **derived on every read**. There
is no stored group: a group is what the readings say it is, the same way the
response clock is what the dates say it is. Storing membership would create a
second answer that drifts from the first, and the first is the one in the
letter.

Four things the grouping has to get right, and each is a defect it was built
after:

**A limb is not a conclusion.** Every Article 50 group carries the exception
that would empty it - a statutory obligation to feed staff at the workplace, a
vehicle that carries eleven people - because a heading with a count beside it
reads as a finding unless something on it says otherwise.

**Reached-with-an-exception is its own group.** ``is_excluded`` folds
``EXCLUDED`` and ``NOT_ENGAGED`` together, which is right when the only question
is whether a line stays in a comparison and wrong the moment somebody reads the
answers: "hospitality, but the employer is obliged to provide it" and "raw
materials" are opposite arguments, and one heading over both hides the one worth
reading.

**An unread line is not a clean one.** Rows nobody has read and rows nobody
could read are two more groups, counted and named, because a taxonomy that shows
only what it classified is a taxonomy that reports a clean register over the
half it never opened.

**The auditor can take a row out.** A group decision applies to the rows still
selected when it is taken, and a row the auditor excluded carries their reason.
Eighteen catering lines sharing one description are one reading and eighteen
transactions; the reading stays the model's answer about the words, and the
override is the auditor's answer about a row.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal
from enum import StrEnum

from ..ai.criteria import Criteria, Label
from ..domain import article_50
from ..domain.money import ZERO, quantise

# --------------------------------------------------------------- group keys
#
# The keys that are not a limb and not a declared exclusion. Held here rather
# than invented at the call site, because a group key is what an auditor's
# decision is filed under and a key that moved would orphan the decision.

#: Engages, and the question declared no limbs to place it under.
ENGAGED = "ENGAGED"
#: Engages, the question declared limbs, and none of them was established.
ENGAGED_UNPLACED = article_50.UNPLACED
#: Reached by the criteria, and taken back out by an exception they state.
RESCUED = "REACHED_WITH_EXCEPTION"
#: The criteria never reached it, and no declared exclusion was named.
ORDINARY = "NOT_ENGAGED"
#: Read, and the description did not say enough.
UNCLEAR = "UNCLEAR"
#: Nothing has read it.
UNREAD = "UNREAD"

_BUILT_IN_LABELS: dict[str, str] = {
    ENGAGED: "Worth looking at",
    ENGAGED_UNPLACED: article_50.UNPLACED_LABEL,
    RESCUED: "Reached by the criteria, but an exception applies",
    ORDINARY: "Ordinary business input",
    UNCLEAR: "Could not determine",
    UNREAD: "Not yet read",
}


class Kind(StrEnum):
    """What a group is, for ordering and for what may be decided about it.

    Four rather than one per key, because the key says which provision and this
    says what the auditor is looking at. A screen orders on it and the decision
    rules read it: there is nothing to confirm about a group of ordinary
    business inputs, and nothing to disregard about a group nobody has read.
    """

    #: The criteria reached it. This is the population a finding would be about.
    ENGAGED = "ENGAGED"
    #: The criteria reached it and an exception took it out. Worth reading,
    #: never a finding - and deliberately not filed with the ordinary rows.
    RESCUED = "RESCUED"
    #: Outside the criteria. Counted, because a pass is a statement about rows
    #: that were examined.
    ORDINARY = "ORDINARY"
    #: Neither examined nor excluded. The honest residue.
    UNSETTLED = "UNSETTLED"


#: The order groups are worked in, worst first.
_RANK: dict[Kind, int] = {Kind.ENGAGED: 0, Kind.UNSETTLED: 1, Kind.RESCUED: 2, Kind.ORDINARY: 3}


@dataclass(frozen=True, slots=True)
class Member:
    """One transaction under a group, with the evidence behind its classification."""

    row_id: uuid.UUID | None
    #: Which table it came from, so an override can name it unambiguously.
    source_kind: str
    #: What the file calls it - an invoice number, or the statement's row.
    reference: str
    occurred_on: date | None
    counterparty: str
    description: str
    amount: Decimal = ZERO
    tax: Decimal = ZERO
    #: The wording whose reading placed it here.
    wording_key: str = ""
    #: Why the reading put it here, in the reader's words.
    reason: str = ""
    #: Taken out of the decision by the auditor, and why. The classification is
    #: untouched: excluding a row is a statement about this decision, not a
    #: claim that the description means something else.
    excluded_by_auditor: bool = False
    exclusion_reason: str = ""
    #: Where the auditor moved it from, where they moved it.
    moved_from: str = ""
    #: What the auditor decided about this transaction, where they worked the
    #: group row by row. Empty on a row nobody has answered - which is not the
    #: same as a row answered "could not determine", and the tally keeps them
    #: apart because only the second is work somebody has done.
    verdict: str = ""

    @property
    def selected(self) -> bool:
        return not self.excluded_by_auditor


@dataclass(frozen=True, slots=True)
class Group:
    """One population under one question, and what the auditor may do with it."""

    key: str
    label: str
    kind: Kind
    members: tuple[Member, ...] = ()
    #: What would take this population back out, in the provision's own terms.
    #: Empty where the question states none - which is most groups, and all of
    #: the ones that are not about a provision.
    exception: str = ""
    #: The provision this group is, where it is one. Never inferred.
    citation: str = ""

    @property
    def total(self) -> int:
        return len(self.members)

    @property
    def selected(self) -> tuple[Member, ...]:
        return tuple(m for m in self.members if m.selected)

    @property
    def excluded(self) -> tuple[Member, ...]:
        return tuple(m for m in self.members if not m.selected)

    @property
    def amount(self) -> Decimal:
        """What the selected rows come to. The excluded ones are not in it.

        Deliberately the selected total and not the whole group's: the figure
        beside a heading is what the decision would be about, and showing the
        population's total beside a decision covering less of it is how a letter
        comes to claim more than the auditor agreed.
        """
        return quantise(sum((m.amount for m in self.selected), ZERO))

    @property
    def tax(self) -> Decimal:
        return quantise(sum((m.tax for m in self.selected), ZERO))

    @property
    def tally(self) -> dict[str, int]:
        """What the auditor has decided across this population, by verdict.

        Only what somebody answered. A row nobody has reached is absent rather
        than counted as undecided: the group already says how many transactions
        it holds, and a residual derived by subtraction cannot be mistaken for
        an answer the way a heading reading "4 undecided" can.
        """
        found: dict[str, int] = {}
        for member in self.members:
            if member.verdict:
                found[member.verdict] = found.get(member.verdict, 0) + 1
        return found

    @property
    def answered(self) -> int:
        """Transactions carrying a verdict, however the auditor reached it."""
        return sum(1 for member in self.members if member.verdict)

    @property
    def wordings(self) -> int:
        """How many distinct descriptions this population is made of.

        The count that says whether a group of forty rows is forty arguments or
        one: forty transactions carrying one wording were settled by a single
        reading, and an auditor reviewing the group is reviewing that reading.
        """
        return len({m.wording_key for m in self.members if m.wording_key})


def label_for(key: str, question: Criteria | None = None, exclusions: dict[str, str] | None = None) -> str:
    """What a group heading reads, for any key this module can produce.

    Looked up in three places in order, and empty where none of them knows the
    key - which is a key nobody declared, and is shown as itself rather than
    given a label this module invented.
    """
    if key in _BUILT_IN_LABELS:
        return _BUILT_IN_LABELS[key]
    named = article_50.label_for(key)
    if named:
        return named
    if exclusions and key in exclusions:
        return exclusions[key]
    return ""


def key_of(reading: object | None, *, limbs: Collection[str] = ()) -> str:
    """Which group one reading puts its rows in.

    The whole taxonomy, in one function, so there is one answer to it. A screen
    that derived this and a rule that derived it separately would disagree the
    first time either changed.

    ``limbs`` is what the question declares, not merely whether it declares
    any. A stored reading carrying a limb the question no longer states is the
    case that needs the difference: the sweep drops a limb a model invents, but
    a limb that was real when the reading was written and has since been
    renamed survives in the database, and a key nobody declares falls through
    every branch below to the one that reads it as a declared exclusion. That
    files a line the provision reached among the lines it did not, which is the
    false pass one heading up.
    """
    if reading is None:
        return UNREAD
    label = getattr(reading, "label", Label.UNCLEAR)
    if label is Label.UNCLEAR:
        return UNCLEAR
    if label is Label.ENGAGES:
        limb = getattr(reading, "engaged_limb", "") or ""
        if limb and limb in limbs:
            return limb
        # A question with limbs whose reading named none - or named one the
        # question no longer states - is not the same as a question with no
        # limbs at all. The first is a gap somebody can close by looking; the
        # second is the question's shape. Either way the line engages, and it
        # is filed where an auditor will see it rather than under its own key.
        return ENGAGED_UNPLACED if limbs else ENGAGED
    # Not engaged, or reached and taken back out. A declared exclusion names the
    # group; without one, which of the two it is decides.
    named = getattr(reading, "disqualifier", "") or ""
    if named:
        return named
    return RESCUED if label is Label.EXCLUDED else ORDINARY


def kind_of(key: str, question: Criteria | None = None, kinds: dict[str, Kind] | None = None) -> Kind:
    """What sort of group a key is.

    ``kinds`` is consulted first and holds only keys a caller introduced. It is
    the other half of ``assemble``'s ``regroup``: a key this module never
    produced has no sort this module can derive, and the fallback below would
    read it as a declared exclusion and file it with the settled rows.
    """
    if kinds and key in kinds:
        return kinds[key]
    if key in (UNCLEAR, UNREAD):
        return Kind.UNSETTLED
    if key == RESCUED:
        return Kind.RESCUED
    if key == ORDINARY:
        return Kind.ORDINARY
    if key in (ENGAGED, ENGAGED_UNPLACED):
        return Kind.ENGAGED
    if question is not None and key in question.limb_keys:
        return Kind.ENGAGED
    # A declared exclusion. Ordinary for the purposes of a finding: the line is
    # out, and the heading says under what.
    return Kind.ORDINARY


@dataclass(slots=True)
class Override:
    """The auditor's answer about one row, as the grouping receives it."""

    row_id: uuid.UUID
    excluded: bool = False
    reason: str = ""
    to_group: str = ""
    #: The verdict, where the auditor reached one. Three of the four also set
    #: ``excluded``, because a row cleared, parked on the taxpayer or still
    #: unsettled is not a row a finding is raised over - the verdict says which
    #: of the three it is, and the exclusion is what keeps it out of the money.
    verdict: str = ""


def assemble(
    question: Criteria,
    members: Sequence[tuple[Member, object | None]],
    *,
    exclusions: dict[str, str] | None = None,
    overrides: dict[uuid.UUID, Override] | None = None,
    citations: Callable[[str], str] | None = None,
    exceptions: Callable[[str], str] | None = None,
    regroup: Callable[[str, object | None], str] | None = None,
    kinds: dict[str, Kind] | None = None,
) -> list[Group]:
    """Every group this population makes, worst first.

    ``members`` pairs each transaction with the reading that placed it, which
    the caller looks up because only the caller knows where its rows live. What
    happens to the pair afterwards is the same for every question, which is why
    it happens once here.

    A group with no members is not returned. A group with members all of whom
    the auditor excluded is, because a decision covering nothing is still a
    decision somebody should see they are about to take.

    ``regroup`` is how a question states a distinction this module cannot know.
    :func:`key_of` reads a reading's own answer, and that answer is sometimes not
    the whole of where a row belongs: rule 22's inter-account transfer is an
    exclusion the reading names and a claim about ownership somebody has to have
    established, and filing an unestablished one under the settled heading would
    show a population as explained on the strength of the word it used. The hook
    takes the key and the reading and returns the key the caller wants, and it
    runs before the auditor's overrides - their answer about a row is always the
    last word. ``kinds`` says what the keys it introduces are, because nothing
    here can derive that either.
    """
    overrides = overrides or {}
    limbs = frozenset(question.limb_keys)
    collected: dict[str, list[Member]] = {}

    for member, reading in members:
        key = key_of(reading, limbs=limbs)
        if regroup is not None:
            key = regroup(key, reading) or key
        override = overrides.get(member.row_id) if member.row_id is not None else None
        moved_from = ""
        if override is not None and override.to_group:
            # The auditor disagreeing about one row rather than about the
            # words. Recorded as a move so the group it came from still says a
            # row left it - a silent move reads as the model having placed it
            # there, which is a claim the record cannot support.
            moved_from, key = key, override.to_group
        placed = (
            member
            if override is None
            else replace(
                member,
                excluded_by_auditor=override.excluded,
                exclusion_reason=override.reason,
                moved_from=moved_from,
                verdict=override.verdict,
            )
        )
        collected.setdefault(key, []).append(placed)

    groups = [
        Group(
            key=key,
            label=label_for(key, question, exclusions) or key,
            kind=kind_of(key, question, kinds),
            members=tuple(rows),
            exception=exceptions(key) if exceptions else _exception_for(key),
            citation=citations(key) if citations else _citation_for(key),
        )
        for key, rows in collected.items()
    ]
    # Worst first, then by what rides on it. An auditor works the population
    # that costs the most, and a list ordered by whatever the file happened to
    # be sorted by is a list nobody can start.
    groups.sort(key=lambda g: (_RANK[g.kind], -abs(g.tax), -abs(g.amount), g.label))
    return groups


def _exception_for(key: str) -> str:
    """What the provision says would take this group back out, where it says so."""
    found = article_50.limb(key)
    return found.exception if found is not None else ""


def _citation_for(key: str) -> str:
    found = article_50.limb(key)
    return found.citation if found is not None else ""


#: What may be decided about a group, by what sort of group it is.
#:
#: Read rather than hardcoded on a screen, and negative where it matters: there
#: is nothing to confirm about a population the criteria never reached, and
#: nothing at all to do about one nobody has read except read it.
def decidable(kind: Kind) -> bool:
    return kind in (Kind.ENGAGED, Kind.RESCUED)


__all__ = [
    "ENGAGED",
    "ENGAGED_UNPLACED",
    "ORDINARY",
    "RESCUED",
    "UNCLEAR",
    "UNREAD",
    "Group",
    "Kind",
    "Member",
    "Override",
    "assemble",
    "decidable",
    "key_of",
    "kind_of",
    "label_for",
]
