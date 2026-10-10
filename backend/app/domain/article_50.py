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
        label="Restricted motor vehicles - purchase or lease",
        text="The purchase or lease of a restricted vehicle.",
        exception=_VEHICLE_EXCEPTION,
    ),
    Limb(
        key="A50_VEHICLE_UPKEEP",
        paragraph="e",
        label="Restricted motor vehicles - insurance, repair & maintenance",
        text=(
            "Insurance on a restricted vehicle, or carrying out any repair, modification, "
            "maintenance or other similar service on one."
        ),
        exception=_VEHICLE_EXCEPTION,
    ),
    Limb(
        key="A50_VEHICLE_FUEL",
        paragraph="f",
        label="Restricted motor vehicles - fuel",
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


@dataclass(frozen=True, slots=True)
class Relief:
    """One thing the article itself says takes expenditure back out.

    Three, and they are not interchangeable. The chapeau's re-supply exception
    qualifies every limb; the statutory obligation qualifies (b) and (c) only;
    the definition of a restricted vehicle qualifies (d), (e) and (f) and is not
    really an exception at all - a vehicle outside the definition was never
    reached by those limbs in the first place.

    Named, because the name is what an auditor asks the taxpayer for. A
    population under one heading of "an exception applies" is one letter that has
    to ask for three different things; under these it is three letters, each
    asking for the one document that would settle it - the re-supply invoices,
    the obligation, the vehicle registration.

    **None of them is answerable from a description alone, and most lines will
    not carry one.** A purchase description does not say whether a law obliges
    this employer to feed its staff, or how many people a van seats. Where the
    line does say so it is filed here; where it does not, it stays under its limb
    with the exception printed on the card, which is the argument the auditor
    goes on to have. Filing a line here on no evidence would take it out of the
    finding, and that is the direction a wrong answer must not fall.
    """

    key: str
    label: str
    #: What the classifier is asked, in the form it is asked in.
    text: str
    #: The paragraph letters this reaches. Empty where it reaches all of them.
    #: Read onto the heading so an auditor can see the argument is not available
    #: against every limb.
    paragraphs: tuple[str, ...] = ()

    @property
    def reaches(self) -> str:
        """Which limbs it is an answer to, in words. Empty where it is all of them."""
        if not self.paragraphs:
            return ""
        named = ", ".join(f"({letter})" for letter in self.paragraphs)
        return f"an answer against {named} only"


#: The article's own reliefs, in the order the article states them.
#:
#: The chapeau first because it qualifies everything below it, then the two the
#: limbs state for themselves.
RELIEFS: tuple[Relief, ...] = (
    Relief(
        key="A50X_RESUPPLY",
        label="Re-supplied as a taxable supply",
        text=(
            "The line itself says the goods or services were bought to be supplied on - bought "
            "for resale, for hire out, or to be provided to a customer as part of what this "
            "business sells. The chapeau allows the deduction where they are re-supplied as "
            "taxable supplies. Name this only where the line says so; a purchase that merely "
            "could be resupplied is not one that was."
        ),
    ),
    Relief(
        key="A50X_STATUTORY",
        label="Provided under a statutory obligation",
        text=(
            "The line itself says the service was provided to employees because a law in force "
            "in the Kingdom requires this employer to provide it - compulsory medical cover, "
            "meals a labour regulation obliges an employer to supply at the workplace. Name this "
            "only where the line says so. Whether an obligation exists is a fact about the "
            "employer and is not in a purchase description, so on most lines the right answer is "
            "that it engages and the obligation is what the auditor asks about."
        ),
        paragraphs=("b", "c"),
    ),
    Relief(
        key="A50X_NOT_RESTRICTED",
        label="Not a restricted vehicle as defined",
        text=(
            "The line itself says the vehicle is outside the definition - it carries more than "
            "ten persons, or it is heavy equipment, an emergency vehicle, held for re-supply, or "
            "used exclusively for the activity and not available for private use. A bus, an "
            "ambulance, a crane, a forklift. Name this only where the line says so: seating and "
            "private availability are not in a description, and a vehicle nobody can place stays "
            "under its limb."
        ),
        paragraphs=("d", "e", "f"),
    ),
)

_RELIEFS_BY_KEY: dict[str, Relief] = {relief.key: relief for relief in RELIEFS}


def relief(key: str) -> Relief | None:
    """One relief by its key, or nothing for a key that is not one."""
    return _RELIEFS_BY_KEY.get(key)


def relief_keys() -> tuple[str, ...]:
    """Every relief's key, in the article's order."""
    return tuple(item.key for item in RELIEFS)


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
#: Said as a possibility, because that is all a description establishes. It
#: read "Engages Article 50", which on a heading reads as the article applied -
#: and without a limb there is not even an exception yet to argue.
UNPLACED_LABEL = "May fall under Article 50 - the description does not say which limb"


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


#: Every key this article can produce, in the order the article states them:
#: the seven limbs, then the line that engages without one, then the three
#: reliefs. What an auditor reads down the screen is then the provision's own
#: sequence rather than whichever population happened to be largest.
_ORDER: dict[str, int] = {
    **{item.key: index for index, item in enumerate(LIMBS)},
    UNPLACED: len(LIMBS),
    **{item.key: len(LIMBS) + 1 + index for index, item in enumerate(RELIEFS)},
}


def order_of(key: str) -> int:
    """Where this key sits in the article's own sequence.

    A key the article does not state sorts after every key it does, rather than
    among them: the (g) kinds, the residuals and whatever a later question
    introduces are not provisions and must not be interleaved with provisions.
    """
    return _ORDER.get(key, len(_ORDER))


def label_for(key: str) -> str:
    """What a group heading reads, for any key this module can produce.

    Limbs, the residual, and the reliefs. A relief carries which limbs it answers
    where it does not answer all of them: "Provided under a statutory obligation"
    over a population that includes a vehicle line would be a defence the article
    does not give against (d).
    """
    if key == UNPLACED:
        return UNPLACED_LABEL
    found = _BY_KEY.get(key)
    if found is not None:
        return found.label
    given = _RELIEFS_BY_KEY.get(key)
    if given is None:
        return ""
    return f"{given.label} - {given.reaches}" if given.reaches else given.label


def keys() -> tuple[str, ...]:
    """Every limb key, in the article's order. The residual is not among them."""
    return tuple(limb.key for limb in LIMBS)


__all__ = [
    "ARTICLE",
    "CHAPEAU",
    "INSTRUMENT",
    "Kind",
    "LIMBS",
    "Limb",
    "NON_BUSINESS_KINDS",
    "NON_BUSINESS_LIMB",
    "NON_BUSINESS_OTHER",
    "NON_BUSINESS_OTHER_LABEL",
    "RELIEFS",
    "RESTRICTED_VEHICLE",
    "RESUPPLY_EXCEPTION",
    "Relief",
    "SOURCE",
    "UNPLACED",
    "UNPLACED_LABEL",
    "keys",
    "kind",
    "kind_keys",
    "kind_label",
    "label_for",
    "limb",
    "order_of",
    "relief",
    "relief_keys",
]
