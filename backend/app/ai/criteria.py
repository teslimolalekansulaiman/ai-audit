"""What a question asks of a line, and what comes back.

A leaf. It imports nothing from this application, which is what lets both the
regulatory sweep and the modules that ask their own questions depend on it
without depending on each other - the sweep reaches back into the orchestrator
to build a context, so anything importing the sweep to get these types closed
a circle.

The types here are the whole interface between "what is being asked" and "what
a line was taken to be", and the vocabulary is deliberately tiny. There is no
list of what a line may be: the labels are about *engagement* with criteria
that arrive from outside, which is what lets the same code answer an article's
question and a rule's without knowing which it has. :class:`Method` sits with
them because the choice it names - arithmetic or reading - is made by both
entrances before either reaches any of this.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from enum import StrEnum


class Method(StrEnum):
    """How a question would be answered: by arithmetic, or by reading.

    The whole of the choice, and deliberately only two. Everything this platform
    can settle without semantics is a quantity over columns the parser already
    produces; everything else is what a description says. There is no third
    machine, and a question that is neither is a question nobody here can run -
    which is a real answer and the one worth saying out loud.

    It lived in the regulatory sweep, which was the only thing choosing between
    the two while an article was the only thing asking. An auditor writing a
    rule in their own words reaches the same two, so the vocabulary belongs
    here with the rest of what both entrances share. A second copy would drift,
    and the drift would be two layers disagreeing about which half of the engine
    a rule is for.
    """

    #: Turns on what the transactions are, which only descriptions can say.
    READ_LINES = "READ_LINES"
    #: Turns on a quantity, date, rate or threshold: Python can settle it.
    MEASURE = "MEASURE"


class Label(StrEnum):
    """What one line was taken to be, against the criteria it was read with."""

    ENGAGES = "ENGAGES"
    #: Reached by the criteria, but an exception they state applies.
    EXCLUDED = "EXCLUDED"
    NOT_ENGAGED = "NOT_ENGAGED"
    #: The description does not say enough. Reported, never guessed.
    UNCLEAR = "UNCLEAR"


@dataclass(frozen=True, slots=True)
class Disqualifier:
    """One fact that takes a line back out, and optionally a name for it.

    The name is what lets a caller aggregate. Rule 22 excludes "inter-account
    transfers, owners' deposits, and financing" and compares what is left with
    declared sales, so an auditor reading the comparison has to be able to see
    how much came out under each - and, more sharply, how much came out under
    something the rule does not name at all. Grouping on the reason a model
    wrote produced "Insurance payout", "Insurance proceeds" and "Refund from
    insurer" as three exclusions of one thing, and no way to tell which of them
    the rule actually authorises.

    Unnamed is the ordinary case and stays supported. A provision's exceptions
    arrive from the provision itself, discovered per article, and inventing
    names for them here would be a taxonomy of exceptions nobody wrote.
    """

    #: The fact, in the words of whatever is asking.
    fact: str
    #: What to file a line under when this is the fact that applied. Empty
    #: where the caller does not aggregate, which is most of them.
    key: str = ""
    #: Whether the thing asking authorises this exclusion in its own text.
    #:
    #: Rule 22 names three. A deposit that is not payment for a supply and is
    #: none of those three - a refund, insurance proceeds, an asset sale - is
    #: still not comparable with declared sales, but taking it out is a
    #: judgement the rule does not make. Carried so the comparison can show it
    #: as one, rather than netting it off silently with the three it does.
    stated: bool = True


@dataclass(frozen=True, slots=True)
class Engager:
    """One limb of the criteria a line may engage under, and a name for it.

    The mirror of :class:`Disqualifier`, on the other side of the answer. A
    disqualifier names why a line came out; this names which part of the
    criteria it came in under.

    It exists because some criteria are a list. Article 50 blocks the input tax
    on seven kinds of expenditure and states an exception against several of
    them separately, so "engages Article 50" is not one population an auditor
    can work: the exception that rescues a hospitality line is a statutory
    obligation to feed staff at the workplace, and the exception that rescues a
    vehicle is that it carries more than ten people. One heading over both
    hides which question each row is actually asking.

    **The limbs belong to whatever is asking, never to this module.** There is
    no list of what a line may be here, for the same reason there is no list of
    exclusions: a vocabulary written in the engine is a vocabulary the next
    provision does not fit. Article 50's limbs are the article's, transcribed
    from it; a rule that has no limbs supplies none and its lines are grouped
    by the answer alone.
    """

    #: The limb, in the words of whatever is asking.
    fact: str
    #: What to file a line under when this is the limb it engaged. Empty where
    #: the caller does not group, which is most of them.
    key: str = ""


@dataclass(frozen=True, slots=True)
class Criteria:
    """What a question asks of a line, in the words of whatever is asking.

    An article supplies these from its own text. A rule supplies them from its
    own statement. Nothing downstream knows which, and that is the point: no
    taxonomy of what a line may be exists for either caller to be limited by,
    which is why the same code works on a document it has never seen and on a
    question nobody wrote in advance.
    """

    #: What is being applied, for the record. An article's citation, a rule's code.
    label: str
    #: The obligation or objective the criteria serve, in its own words.
    obligation: str
    #: What would mark a line as engaging. Supplied, never held here.
    criteria: str
    #: The facts that take a line back out again.
    #:
    #: Plain strings where the caller does not aggregate on them, or
    #: :class:`Disqualifier` where it does. Read them through
    #: :attr:`exceptions`, which returns one shape either way.
    disqualifying: tuple[Disqualifier | str, ...] = ()
    #: What the caller already knows that the line itself does not say.
    #:
    #: A disqualifying fact is only usable if the reader can tell whether it
    #: applies. "A movement between accounts the taxpayer itself holds" cannot
    #: be answered from a description alone - it needs the list of accounts -
    #: and a reader asked to apply a test against a fact nobody gave them can
    #: only answer by ignoring it. Which is what happened: seventy deposits
    #: whose own words said "internal transfer" came back as consideration for
    #: a supply, because the one thing that would have settled them was not in
    #: the prompt.
    #:
    #: Established facts only. Nothing derived, nothing assumed, and empty
    #: where the caller has none - an absent list is not an empty one, and the
    #: criteria have to keep saying so.
    established: tuple[str, ...] = ()
    #: The limbs of the criteria, where what is asking has more than one.
    #:
    #: Empty is the ordinary case and stays supported: a question with one test
    #: has nothing to group by, and inventing limbs so the field could be
    #: populated would be a taxonomy nobody wrote. Where they are given, a
    #: verdict says which one it engaged and :attr:`limb_keys` is what that
    #: answer is checked against.
    engaging: tuple[Engager | str, ...] = ()

    @property
    def limbs(self) -> tuple[Engager, ...]:
        """The limbs, however the caller wrote them."""
        return tuple(limb if isinstance(limb, Engager) else Engager(limb) for limb in self.engaging)

    @property
    def limb_keys(self) -> tuple[str, ...]:
        """The limbs a line may be filed under, in the order they were stated.

        What a verdict's ``engaged_under`` is checked against, and the same
        guarantee :attr:`keys` gives on the other side: a name that is not here
        was invented and is dropped rather than stored. A line forced under a
        limb that does not describe it is worse than one left unplaced, because
        the letter that follows cites a provision the line does not engage.
        """
        return tuple(limb.key for limb in self.limbs if limb.key)

    @property
    def exceptions(self) -> tuple[Disqualifier, ...]:
        """The disqualifying facts, however the caller wrote them."""
        return tuple(
            fact if isinstance(fact, Disqualifier) else Disqualifier(fact) for fact in self.disqualifying
        )

    @property
    def keys(self) -> tuple[str, ...]:
        """The names a line may be filed under, in the order they were stated.

        What a verdict's ``disqualifier`` is checked against. A name that is not
        here is one the model made up, and it is dropped rather than stored -
        an exclusion category nobody declared is a category no auditor can
        argue with.
        """
        return tuple(fact.key for fact in self.exceptions if fact.key)


@dataclass(slots=True)
class Line:
    """One line, as the classifier receives it - without its money."""

    row_id: uuid.UUID | None
    ref: str
    counterparty: str
    description: str

    def as_prompt(self) -> dict:
        return {"ref": self.ref, "counterparty": self.counterparty, "description": self.description}


@dataclass(slots=True)
class LineVerdict:
    """What the classifier made of one line."""

    row_id: uuid.UUID | None
    ref: str
    label: Label
    reason: str
    #: The account, card or ledger reference the description names, copied from
    #: it. Empty where it names none, which is most lines on most documents.
    #:
    #: Read rather than computed, and that is the whole of its use: nothing in
    #: Python looks for "an account number" in a narrative, because a pattern
    #: for one would be a pattern for one banking system's numbers and for
    #: whichever language the line happens to be written in. The model copies
    #: what is there and Python checks it against what is already known, which
    #: is membership rather than parsing.
    account_reference: str = ""
    #: Which of the criteria's named disqualifiers took this line out, where
    #: the criteria named any and one applied. Always one of
    #: :attr:`Criteria.keys` - anything else was invented and is dropped.
    disqualifier: str = ""
    #: Which of the criteria's named limbs this line engaged, where the criteria
    #: named any. Always one of :attr:`Criteria.limb_keys` - anything else was
    #: invented and is dropped.
    #:
    #: One limb, not several. A hotel bill for a corporate entertainment event
    #: engages two of Article 50's, and the consequence is the same under
    #: either - the input tax is blocked - so filing it under both would double
    #: the population and the exposure and settle nothing. It is filed under one
    #: and the reason names the other.
    engaged_under: str = ""
    #: The counterparty the description names, copied from it. Empty where it
    #: names none.
    #:
    #: Read rather than parsed, for the reason :attr:`account_reference` is: a
    #: pattern for "a company name" is a pattern for one language's company
    #: names. The model copies what is written and Python compares it with what
    #: is already established, which is membership rather than parsing - and
    #: the comparison is what stops "transfer to ABC Trading" being accepted as
    #: a movement between the taxpayer's own accounts on the strength of the
    #: word "transfer".
    counterparty_name: str = ""
    #: Whether anything ever answered for this line.
    #:
    #: False is still ``UNCLEAR``, because an unassessed line is unassessed. It
    #: is a different fact from the other UNCLEAR, and they arrived as one for
    #: as long as a missing entry was written out as undecidable: "the
    #: description does not say enough" is about the file and is the auditor's
    #: to resolve by asking the taxpayer, while "no answer came back" is about
    #: the run and resolves by asking again. Thirty of sixty-seven Arabic
    #: purchase descriptions were the second and read as the first, which made
    #: a full register look thin.
    answered: bool = True
