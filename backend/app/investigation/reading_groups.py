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
#: Taken out, and no exception the question states was named.
#:
#: Only reachable on a question that names any: where none are named, an
#: exclusion has nothing to be placed under and RESCUED is the whole answer.
#:
#: It is neither of the two things it sits between, and that is why it exists.
#: It is not RESCUED, because the question's own exceptions are what rescue a
#: line and none of them was established - reading it as rescued offers a finding
#: over a population whose defence nobody identified. And it is not one of the
#: named exclusions, because which one applied is exactly what is not known.
#: Counted, visible, and nothing to decide: the honest answer is that the line is
#: out and the reading did not say under what.
EXCLUDED_UNNAMED = "EXCLUDED_UNNAMED"
#: Read, and the description did not say enough.
UNCLEAR = "UNCLEAR"
#: Nothing has read it.
UNREAD = "UNREAD"
#: It states no description, so there is nothing for a reading to read. Not
#: unread: no amount of reading will place it, and a pile of these headed "Not
#: yet read", marked as waiting for the reader, said the opposite.
UNDESCRIBED = "UNDESCRIBED"

_BUILT_IN_LABELS: dict[str, str] = {
    ENGAGED: "Worth looking at",
    ENGAGED_UNPLACED: article_50.UNPLACED_LABEL,
    RESCUED: "Reached by the criteria, but an exception applies",
    EXCLUDED_UNNAMED: "Taken out, and no stated exception was named",
    ORDINARY: "Ordinary business input",
    UNCLEAR: "Could not determine",
    UNREAD: "Not yet read",
    UNDESCRIBED: "No description to read",
}


class Kind(StrEnum):
    """What a group is, for ordering and for what may be decided about it.

    Four rather than one per key, because the key says which provision and this
    says what the auditor is looking at. A screen orders on it and the decision
    rules read it: there is nothing to confirm about a group of ordinary
    business inputs, and nothing to disregard about a group nobody has read.
    """

    #: The criteria reached it. This is the population a finding would be about -
    #: or, on a question that raises none, the population something is waiting on:
    #: the accounts a comparison will read once an auditor has confirmed them.
    #: Either way it is what the auditor works first, which is what this ranks.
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
    #: The line states no description, so no reading can place it - see
    #: :data:`UNDESCRIBED`. Said by the caller, which is what knows the line
    #: was never offered to a reading rather than not yet reached by one.
    undescribed: bool = False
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
    #: Whether the reading that placed this row has been agreed by an auditor.
    #:
    #: Carried on the row rather than derived by a screen, because the screen
    #: has no reading to ask. Without it a group of twenty accounts an auditor
    #: had just confirmed drew exactly as it had before they pressed the button,
    #: chip and all - "Ready to confirm", over work that was finished.
    settled: bool = False
    #: What the reading behind this row answered - ENGAGES, NOT_ENGAGED,
    #: EXCLUDED or UNCLEAR - and empty where nothing has read it. What a group is
    #: proposed as is read off these, so a screen offering "agree" knows which
    #: answer it would be agreeing to.
    label: str = ""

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
    #: The group this one divides, where it divides one. Empty on a group that
    #: stands on its own, which is all of them but the kinds of limb (g).
    #:
    #: A child is not a provision of its own and never carries a citation the
    #: article does not state: it inherits its parent's, because the limb is
    #: what reaches the expenditure and the kind is only the shape of the
    #: population under it.
    parent: str = ""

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
    def settled(self) -> int:
        """Rows whose reading an auditor has agreed.

        Separate from :attr:`answered`, which counts the rows they worked one at
        a time. This counts the rows the reading behind them is settled for,
        however it was settled - by agreeing the wording, or by confirming the
        whole group at once. It is what tells a group that has been confirmed
        from one that is waiting, and the two used to draw identically.
        """
        return sum(1 for member in self.members if member.settled)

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


def key_of(reading: object | None, *, limbs: Collection[str] = (), excluded: Collection[str] = ()) -> str:
    """Which group one reading puts its rows in.

    The whole taxonomy, in one function, so there is one answer to it. A screen
    that derived this and a rule that derived it separately would disagree the
    first time either changed.

    ``excluded`` is the same thing on the other side of the answer: what the
    question declares as its named exceptions. It changes only one case - a line
    the reading took out without naming which fact did it - and it changes it
    from "an exception applies" to "no stated exception was named", which is the
    difference between a defence somebody identified and one nobody did.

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
    if label is not Label.EXCLUDED:
        return ORDINARY
    # Excluded, and the question named no fact it could be filed under. Where the
    # question declares none that is the whole answer and RESCUED says it. Where
    # it declares several, the reading had names available and used none, so what
    # is known is that the line is out and not why - which is a weaker statement
    # than "an exception applies" and must not be shown as that one.
    return RESCUED if not excluded else EXCLUDED_UNNAMED


def kind_of(
    key: str,
    question: Criteria | None = None,
    kinds: dict[str, Kind] | None = None,
    *,
    limbs: Collection[str] | None = None,
) -> Kind:
    """What sort of group a key is.

    ``kinds`` is consulted first and holds only keys a caller introduced. It is
    the other half of ``assemble``'s ``regroup``: a key this module never
    produced has no sort this module can derive, and the fallback below would
    read it as a declared exclusion and file it with the settled rows.

    ``limbs`` overrides the question's, for the same reason :func:`assemble`
    takes it: on rule 15 the limbs were established by a second question, and
    without them a line placed under a limb falls past every branch below to the
    exclusion fallback - which reads a population the article reaches as one it
    does not.
    """
    if kinds and key in kinds:
        return kinds[key]
    if key in (UNCLEAR, UNREAD, UNDESCRIBED):
        return Kind.UNSETTLED
    if key == RESCUED:
        return Kind.RESCUED
    if key == EXCLUDED_UNNAMED:
        # Out, and nothing to argue: the auditor cannot ask the taxpayer about an
        # exception the reading did not identify. ORDINARY makes it undecidable,
        # which is the point - the whole defect this key exists for was a finding
        # offered over a population nobody could name a defence for.
        return Kind.ORDINARY
    if key in article_50.relief_keys():
        # The article's own reliefs. Reached and taken back out by something the
        # provision itself states, which is a real argument to have with the
        # taxpayer - so decidable, unlike the exclusions that say the article
        # never reached the line at all.
        return Kind.RESCUED
    if key == ORDINARY:
        return Kind.ORDINARY
    if key in (ENGAGED, ENGAGED_UNPLACED):
        return Kind.ENGAGED
    declared = question.limb_keys if limbs is None and question is not None else (limbs or ())
    if key in declared:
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
    limbs: Collection[str] | None = None,
    order: Callable[[str], int] | None = None,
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

    ``limbs`` overrides what the question declares, for the one case where the
    limbs were established by a different question from the one being grouped.
    Rule 15 is that case and it is not an edge: asking whether a line engages
    Article 50 and asking which of its seven limbs it engages are two readings on
    purpose, because bundling them into one reply is what stopped any reply
    arriving. The limbs are merged back onto the engagement readings before they
    get here; this is the caller saying which limbs those are, and without it
    every line the second reading placed collapses into one heading.

    ``order`` sorts the groups within a kind, for a caller whose headings have an
    order of their own. Article 50's do - the provision states them (a) to (g) -
    and reading them in the article's sequence is what lets an auditor check the
    screen against the law. Absent, the groups sort worst-first, which is the
    right default for headings that are populations rather than provisions.
    """
    overrides = overrides or {}
    limbs = frozenset(question.limb_keys if limbs is None else limbs)
    excluded = frozenset(question.keys)
    rank = order or (lambda key: 0)
    collected: dict[str, list[Member]] = {}

    for member, reading in members:
        if member.undescribed and reading is None:
            key = UNDESCRIBED
        else:
            key = key_of(reading, limbs=limbs, excluded=excluded)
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
        # Whether the reading behind this row has been agreed. Read here, where
        # the reading is already in hand, rather than looked up again by
        # whatever draws the group.
        member = replace(
            member,
            settled=bool(getattr(reading, "confirmed", False)),
            label=_answered(reading),
        )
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
            kind=kind_of(key, question, kinds, limbs=limbs),
            members=tuple(rows),
            exception=exceptions(key) if exceptions else _exception_for(key),
            citation=citations(key) if citations else _citation_for(key),
        )
        for key, rows in collected.items()
    ]
    # Worst first, then the caller's own order where it has one, then by what
    # rides on it. An auditor works the population that costs the most, and a
    # list ordered by whatever the file happened to be sorted by is a list nobody
    # can start - except where the headings are a provision's own paragraphs, and
    # then their order is the provision's.
    groups.sort(key=lambda g: (_RANK[g.kind], rank(g.key), -abs(g.tax), -abs(g.amount), g.label))
    return groups


def divide(groups: list[Group], parent_key: str, kind_of_row: Callable[[Member], str]) -> list[Group]:
    """One group replaced by the kinds its rows fall into, in place.

    Limb (g) is the one that needs it. The other six name what they are about;
    (g) collects everything designated for personal use or for a purpose other
    than the business's, which on a real register is gifts, an employee's phone
    bill, a staff party and a dozen things that fit none of those.

    Three things this keeps true, and each is a way for a split to claim more
    than it knows:

    **A child carries the parent's citation, never one of its own.** "Gifts" is
    not a limb of Article 50, and a heading with an article beside it that
    nobody transcribed is the fabricated citation the platform refuses
    everywhere. The limb reaches the expenditure; the kind is the shape of the
    population under it.

    **A row nothing placed keeps the parent's own heading.** It is not filed
    under the residual, because the residual is "read, and none of the kinds
    fits" - a different answer from "nobody has read it for a kind yet", and
    folding the second into the first reports work as done.

    **The parent stays when nothing was divided.** A split that produced one
    child holding everything is not a split, and replacing the heading with it
    would lose the limb an auditor is actually arguing about.
    """
    found = next((group for group in groups if group.key == parent_key), None)
    if found is None:
        return groups

    by_kind: dict[str, list[Member]] = {}
    for member in found.members:
        by_kind.setdefault(kind_of_row(member), []).append(member)

    unplaced = by_kind.pop("", [])
    if not by_kind:
        # Nothing has been read for a kind. The limb stands as it is rather
        # than gaining a single child that is a copy of itself.
        return groups

    children = [
        Group(
            key=key,
            label=article_50.kind_label(key) or key,
            kind=found.kind,
            members=tuple(rows),
            # The parent's, both of them. A kind states no exception of its own
            # and cites no provision of its own.
            exception=found.exception,
            citation=found.citation,
            parent=found.key,
        )
        for key, rows in by_kind.items()
    ]
    children.sort(key=lambda g: (-abs(g.tax), -abs(g.amount), g.label))

    kept = [group for group in groups if group.key != parent_key]
    # The parent goes back only where rows are still under it directly - lines
    # nobody has read for a kind. It keeps its own heading and its own count,
    # so the screen never says the population was divided when part of it was
    # not.
    at = [index for index, group in enumerate(groups) if group.key == parent_key][0]
    replacement: list[Group] = []
    if unplaced:
        replacement.append(replace(found, members=tuple(unplaced)))
    replacement.extend(children)
    return kept[:at] + replacement + kept[at:]


def _exception_for(key: str) -> str:
    """What the provision says would take this group back out, where it says so.

    A limb carries its own. A relief carries none: it *is* the exception, and a
    heading that answered "what would take this back out" with itself would read
    as though the population could be rescued twice.
    """
    found = article_50.limb(key)
    return found.exception if found is not None else ""


def _citation_for(key: str) -> str:
    """The provision this group is, where it is one.

    A relief cites the chapeau or the limb it qualifies rather than a provision
    of its own, and Article 50 states them inside the paragraphs they qualify -
    so the citation is the article, without a paragraph letter. Naming one would
    be citing a provision the relief does not have.
    """
    found = article_50.limb(key)
    if found is not None:
        return found.citation
    given = article_50.relief(key)
    return f"{article_50.INSTRUMENT}, {article_50.ARTICLE}" if given is not None else ""


def _answered(reading: object | None) -> str:
    """What a stored reading answered, as its label's value; nothing where there is none."""
    if reading is None:
        return ""
    label = getattr(reading, "label", None)
    return str(getattr(label, "value", label) or "")


def proposed(group: Group) -> str:
    """The one answer every reading under a group gave, or nothing.

    Nothing where the rows were not all read the same way - an auditor moved
    some in, or nothing has read them - because "agree" over a group whose
    readings disagree would be agreeing to two answers with one button.
    Only the rows still selected: a row taken out of the group's decision is
    not part of what the group is proposed as.
    """
    said = {member.label for member in group.selected if member.wording_key}
    return next(iter(said)) if len(said) == 1 and "" not in said else ""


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
    "EXCLUDED_UNNAMED",
    "Group",
    "Kind",
    "Member",
    "ORDINARY",
    "Override",
    "RESCUED",
    "UNCLEAR",
    "UNDESCRIBED",
    "UNREAD",
    "assemble",
    "decidable",
    "key_of",
    "kind_of",
    "label_for",
    "proposed",
]
