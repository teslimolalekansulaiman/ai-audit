"""Article 50, transcribed - the seven kinds of expenditure whose input tax it blocks.

Rule 15 asks whether a purchase falls under Article 50. Until now that was one
question with one answer, and the answer was a population an auditor could not
work: "fourteen purchases may be restricted" is fourteen arguments, each about a
different limb, each with a different exception, presented as one.

The article states seven limbs and states exceptions against several of them
separately. What rescues a catering line is a statutory obligation to feed staff
at the workplace. What rescues a motor policy is that the vehicle carries more
than ten people, or is a fire engine, or is never available for private use.
Those are not the same conversation, and a single heading over both hides which
one each row is having.

So the limbs are the grouping, and they are **the article's own**. Not ours:
a taxonomy invented here would be a list of the categories we happened to think
of, which is the defect this whole layer exists to correct - one level up. Where
a line engages the article but no limb can be established, it is filed as
exactly that and stays visible, because a residual that exists to be chosen is
what stops a closed list quietly absorbing everything it has no heading for.

**Why a transcription and not a retrieval.** The same reason
:mod:`app.domain.rule_schedule` is one. Which limb a purchase engages is a legal
classification that goes into a letter under a citation, and a corpus search
that returns a different passage on the second run cannot found one. :data:`SOURCE`
names the document and the page, so the transcription is checkable against its
original rather than taken on trust.

**And nothing here concludes.** Every limb is qualified - by the chapeau's
re-supply exception, by its own statutory-obligation exception, or by the
definition of a restricted vehicle in 50(2) and the four vehicles that
definition excludes. A description cannot settle any of them. The limb says
which argument the auditor is having; the invoice, the contract and the
registration settle it.
"""

from __future__ import annotations

from dataclasses import dataclass

#: The document these were copied from, and where in it, so the transcription
#: can be checked. The article was amended in full by the resolution named: the
#: text below is the amended text, which is the one in force.
SOURCE = (
    "VAT Implementing Regulations (Arabic), Article 50, as amended by ZATCA Board "
    "resolution 24-06-01 of 17 Jumada al-Ula 1446 / 19 November 2024 - "
    "docs/regulations/vat-implementing-regulations-ar.pdf, p.121"
)

#: How a citation of one limb reads on a screen and in a letter.
INSTRUMENT = "Implementing Regulations"
ARTICLE = "Article 50"


@dataclass(frozen=True, slots=True)
class Limb:
    """One kind of expenditure Article 50(1) blocks the input tax on."""

    #: The key a reading is filed under. Never changes: a stored reading keyed
    #: on it would be lost if it did.
    key: str
    #: The article's own paragraph letter.
    paragraph: str
    #: What an auditor reads on the group heading.
    #:
    #: Deliberately not :attr:`text`. The article's own sentence is what the
    #: classifier is given and what the citation points at, and it is the wrong
    #: thing to put on a heading somebody scans nine of: "Insurance or
    #: healthcare services provided to the employees of the taxable person and
    #: their dependants" is a provision, and "Employee insurance & healthcare"
    #: is a population. Both are here so neither has to do the other's job.
    label: str
    #: The limb as the article states it, in the form the classifier is given.
    text: str
    #: What takes expenditure of this kind back out, in the article's own terms.
    #: Every limb has at least the chapeau's, and several state their own.
    exception: str

    @property
    def citation(self) -> str:
        return f"{INSTRUMENT}, {ARTICLE}(1)({self.paragraph})"


#: What the chapeau says, and the exception it states against every limb below.
#:
#: Carried apart from the limbs because it qualifies all of them: a taxpayer who
#: re-supplies what it bought as a taxable supply is deducting input tax on a
#: cost of making that supply, which is the ordinary case and not this article's.
CHAPEAU = (
    "A taxable person is not considered to have incurred the expenses relating to the "
    "following goods or services for the purposes of carrying on the economic activity, "
    "and is not allowed to deduct the input tax relating to those expenses, unless the "
    "taxable person re-supplies those goods or services as taxable supplies."
)

RESUPPLY_EXCEPTION = "unless the taxable person re-supplies those goods or services as taxable supplies"

#: Article 50(2), which limbs (d), (e) and (f) all turn on.
#:
#: The passenger count is the test and the four exclusions are the carve-outs.
#: None of them is answerable from a description - a van's seating, whether a
#: vehicle is available for private use, whether it is registered as an
#: emergency vehicle - which is precisely why a reading against these limbs is a
#: classification and not a conclusion.
RESTRICTED_VEHICLE = (
    "A restricted vehicle is any vehicle designed to carry no more than ten persons, "
    "excluding: (a) trucks, cranes and similar heavy equipment used exclusively for the "
    "purposes of the economic activity without being available for private use; "
    "(b) vehicles purchased or leased for the purpose of re-supplying them as a taxable "
    "supply by sale or lease, or using them in any similar other activity; "
    "(c) vehicles registered as emergency vehicles, such as ambulances, fire engines, "
    "security and guarding vehicles; and (d) vehicles used exclusively for the purposes "
    "of the economic activity without being available for private use."
)

_VEHICLE_EXCEPTION = (
    "unless the vehicle is not a restricted vehicle - it carries more than ten persons, "
    "or it is heavy equipment, an emergency vehicle, held for re-supply, or used "
    "exclusively for the activity and not available for private use"
)

_STATUTORY_OBLIGATION = (
    "unless a law in force in the Kingdom obliges the taxable person to provide those "
    "services to its employees"
)

#: The seven limbs, in the article's own order.
#:
#: Seven and not five. (c) - insurance and healthcare for employees - is a limb
#: of its own and was the one most easily lost: the check this feeds was created
#: after a keyword list missed a SAR 63,218.25 medical-insurance line, and it is
#: also the limb most often rescued by its exception, since employer-provided
#: cover is frequently compulsory. Losing it would lose both the finding and the
#: argument against the finding.
#:
#: And insurance appears twice: on employees in (c), on restricted vehicles in
#: (e). A motor policy filed under (c) and an employee policy filed under (e)
#: both cite a provision that does not reach them.
LIMBS: tuple[Limb, ...] = (
    Limb(
        key="A50_ENTERTAINMENT",
        paragraph="a",
        label="Entertainment, sports & cultural",
        text=(
            "Any form of entertainment, sporting or cultural services, or attendance at "
            "events of an entertainment character."
        ),
        exception=RESUPPLY_EXCEPTION,
    ),
    Limb(
        key="A50_HOSPITALITY",
        paragraph="b",
        label="Catering, food & hospitality",
        text="Hospitality services and the catering of food and beverages.",
        exception=(f"{_STATUTORY_OBLIGATION} at the workplace, or {RESUPPLY_EXCEPTION}"),
    ),
    Limb(
        key="A50_EMPLOYEE_COVER",
        paragraph="c",
        label="Employee insurance & healthcare",
        text=(
            "Insurance or healthcare services provided to the employees of the taxable "
            "person and their dependants."
        ),
        exception=f"{_STATUTORY_OBLIGATION}, or {RESUPPLY_EXCEPTION}",
    ),
    Limb(
        key="A50_VEHICLE_ACQUISITION",
        paragraph="d",
        label="Restricted motor vehicles — purchase or lease",
        text="The purchase or lease of a restricted vehicle.",
        exception=_VEHICLE_EXCEPTION,
    ),
    Limb(
        key="A50_VEHICLE_UPKEEP",
        paragraph="e",
        label="Restricted motor vehicles — insurance, repair & maintenance",
        text=(
            "Insurance on a restricted vehicle, or carrying out any repair, modification, "
            "maintenance or other similar service on one."
        ),
        exception=_VEHICLE_EXCEPTION,
    ),
    Limb(
        key="A50_VEHICLE_FUEL",
        paragraph="f",
        label="Restricted motor vehicles — fuel",
        text="The supply of fuel used in a restricted vehicle.",
        exception=_VEHICLE_EXCEPTION,
    ),
    Limb(
        key="A50_NON_BUSINESS",
        paragraph="g",
        label="Private / non-business goods & services",
        text=(
            "Any goods or services designated for personal use, or for any purposes other "
            "than the purposes of the economic activity."
        ),
        exception=RESUPPLY_EXCEPTION,
    ),
)

#: Where a line engages the article and no limb could be established.
#:
#: Not a limb, and named so that it can never be mistaken for one. It is where
#: a reading goes that says "this is expenditure Article 50 reaches" without
#: saying which kind, and where a line flagged only by the residual word list
#: goes - a word that appeared in a description is not a regulatory
#: classification and must not be shown as one.
#:
#: It exists to be chosen. A closed list with no residual files everything it
#: has no heading for under the nearest heading, which is how a taxonomy stops
#: being checkable.
UNPLACED = "A50_LIMB_UNPLACED"
UNPLACED_LABEL = "Engages Article 50, but no limb could be established"


@dataclass(frozen=True, slots=True)
class Kind:
    """One kind of expenditure within limb (g), for reviewing a population.

    Not a limb, and carries no citation of its own. Article 50 has seven limbs
    and "gifts" is not one of them - a gift is expenditure designated for
    somebody's personal use, which is (g), and the provision that reaches it is
    (g). What these do is split a heading an auditor cannot work.

    Limb (g) is the one that collects. Entertainment, catering, employee cover
    and the three vehicle limbs each name what they are about; (g) is "anything
    for personal use, or for purposes other than the activity's", which on a
    real register means gifts, an employee's phone bill, a staff party and a
    dozen things that fit none of those. Twenty rows under one heading is twenty
    arguments, and the auditor needs to see which kind each one is before they
    can work through them.

    Two are named and the third is the residual, which exists to be chosen. A
    closed list with no residual files everything it has no heading for under
    the nearest heading, which is how a taxonomy stops being checkable - the
    same reason :data:`UNPLACED` exists one level up.
    """

    key: str
    label: str
    #: What the classifier is asked, in the form it is asked in.
    text: str


#: The kinds of (g) expenditure a population is split into.
#:
#: Two named, because they are the two an auditor asks a different question
#: about: a gift is a supply to somebody outside the business, and an employee's
#: personal expense is a benefit to somebody inside it. Both may be blocked and
#: neither is blocked by being called what it is - a gift re-supplied as a
#: taxable supply is deductible like anything else, and the chapeau says so.
NON_BUSINESS_KINDS: tuple[Kind, ...] = (
    Kind(
        key="A50G_GIFTS",
        label="Gifts",
        text=(
            "Something given away rather than consumed by the business - a gift, a donation, a "
            "prize, a giveaway, hospitality handed to somebody outside the business."
        ),
    ),
    Kind(
        key="A50G_PERSONAL",
        label="Employee or personal expenses",
        text=(
            "Something that benefits an identified person rather than the activity - an "
            "employee's own bill, their travel that is not for the business, a personal "
            "subscription, anything bought for a named individual's use."
        ),
    ),
)

#: Where a (g) line the sub-reading could not place goes. Shown, never folded
#: into one of the two above: a residual absorbed into a named heading is a
#: count somebody will act on that nothing supports.
NON_BUSINESS_OTHER = "A50G_OTHER"
NON_BUSINESS_OTHER_LABEL = "Other potential non-business expenditure"

#: The limb these divide. Held here so nothing else has to know the pairing.
NON_BUSINESS_LIMB = "A50_NON_BUSINESS"

_KINDS_BY_KEY: dict[str, Kind] = {kind.key: kind for kind in NON_BUSINESS_KINDS}


def kind(key: str) -> Kind | None:
    """One kind of (g) expenditure by its key, or nothing for a key that is not one."""
    return _KINDS_BY_KEY.get(key)


def kind_label(key: str) -> str:
    """What a sub-group heading reads, for any key this module can produce."""
    if key == NON_BUSINESS_OTHER:
        return NON_BUSINESS_OTHER_LABEL
    found = _KINDS_BY_KEY.get(key)
    return found.label if found is not None else ""


def kind_keys() -> tuple[str, ...]:
    """Every named kind's key. The residual is not among them."""
    return tuple(item.key for item in NON_BUSINESS_KINDS)


_BY_KEY: dict[str, Limb] = {limb.key: limb for limb in LIMBS}


def limb(key: str) -> Limb | None:
    """One limb by its key, or nothing for a key that is not one."""
    return _BY_KEY.get(key)


def label_for(key: str) -> str:
    """What a group heading reads, for any key this module can produce."""
    if key == UNPLACED:
        return UNPLACED_LABEL
    found = _BY_KEY.get(key)
    return found.label if found is not None else ""


def keys() -> tuple[str, ...]:
    """Every limb key, in the article's order. The residual is not among them."""
    return tuple(limb.key for limb in LIMBS)


__all__ = [
    "ARTICLE",
    "CHAPEAU",
    "INSTRUMENT",
    "LIMBS",
    "NON_BUSINESS_KINDS",
    "NON_BUSINESS_LIMB",
    "NON_BUSINESS_OTHER",
    "NON_BUSINESS_OTHER_LABEL",
    "RESTRICTED_VEHICLE",
    "RESUPPLY_EXCEPTION",
    "SOURCE",
    "UNPLACED",
    "UNPLACED_LABEL",
    "Kind",
    "Limb",
    "keys",
    "kind",
    "kind_keys",
    "kind_label",
    "label_for",
    "limb",
]
