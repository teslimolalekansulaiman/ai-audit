"""How severe a thing is, derived from what the round measured.

Severity used to be declared. The spec named one per rule, a flag definition
named one per flag, and where several rules fed a flag the worst of them won.
That is defensible for ordering a list and indefensible the moment an auditor
asks *why this one is High* - the honest answer was "because a line in a JSON
file says so", which is the same shape of answer as a model's confidence score
and no better for being deterministic.

So the grade is computed here, from three things the engine already records,
and every one of them is something an auditor can go and check:

**Exposure** - the tax the item puts in question, as a share of the net VAT
declared for the period. A share rather than a figure, because SAR 60,000 is a
different question to a corner shop and to a contractor, and a threshold in
riyals would make the engine harsher on small taxpayers with no rule saying so.

**Certainty** - how far the check actually got. Three states, and they are
states of the *evidence*, not degrees of belief: arithmetic on a complete
population that proves a figure wrong; a difference measured between documents
whose cause is not established; or something worth looking at where nothing has
been proven at all. Every rule family maps to one of the three by what it does,
not by how confident anybody feels about it.

**Coverage** - what share of the population the check could reach. It never
raises a grade. It can only hold one down, which is rule 2 in the working
rules put on the severity: a Critical asserted over 62% of a register is a
claim wider than what was tested.

The grid those produce is the whole argument, and the shape of it is the point:

============  ==============  ==================  ================
certainty     minor (<2%)     moderate (2-10%)    material (>=10%)
============  ==============  ==================  ================
established   MEDIUM          HIGH                **CRITICAL**
indicated     LOW             MEDIUM              HIGH
raised        LOW             LOW                 MEDIUM
============  ==============  ==================  ================

``CRITICAL`` sits in one cell and only one. It is the grade that refuses
sign-off, so it has to mean the engine proved a figure wrong on money that
matters. A signal cannot reach it however large the number beside it, because
what is large is the question rather than the error - and a screen of Criticals
raised on questions is how a sign-off gate stops being read.

Four things override the grid, and all four are the repository's own rules
rather than judgements added here.

- **A limit of the file has no grade** (working rule 2b). Substituted supplier
  identifiers are correct about the export and silent about the taxpayer.
- **A check that did not run has no grade** (working rule 2). It has a reason
  and the field that stopped it, and grading it would turn an absence into a
  verdict in one direction or the other.
- **A check that rested on a reading nobody settled is not established.** It
  still has a grade, because it found something real: the arithmetic ran and the
  figure is the figure. What it does not have is a population an auditor chose -
  a model read the descriptions and the check computed over what that reading
  selected - so the certainty is held at *indicated*, which is the state this
  vocabulary already has for a difference whose cause is not established.
  CRITICAL is the grade that refuses sign-off and it has to mean the engine
  proved a figure wrong; proving arithmetic over a population somebody may
  disagree with is a smaller claim, and reporting it as the larger one is how a
  sign-off gate stops being read. This is not a confidence rating and could not
  be one (working rule 3): it is the engine saying which of two things it did.
- **The auditor may move it**, and the derived grade stays beside theirs. That
  is not implemented here - this module says where a grade comes from, and
  :class:`Grade` carries enough for the screen to show both.

Nothing in this module reads a model, a database or a clock. It is arithmetic
over values passed to it, which is what makes the grade reproducible in a
report and arguable in front of a taxpayer.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import ROUND_DOWN, Decimal
from enum import StrEnum

from .enums import RuleCategory, Severity

__all__ = [
    "Band",
    "Certainty",
    "Grade",
    "MATERIAL",
    "MODERATE",
    "certainty_of",
    "grade",
]

ZERO = Decimal("0.00")

#: At or above this share of net VAT, the exposure is material.
MATERIAL = Decimal("10")

#: At or above this share, moderate. Below it, minor.
MODERATE = Decimal("2")

#: Coverage at or above this share supports the grade the grid gives. Below it
#: the grade is capped at HIGH, because CRITICAL is a claim about a population
#: and this one was not seen.
FULL_ENOUGH = Decimal("80")


class Band(StrEnum):
    """How much of the period's tax the item puts in question."""

    MATERIAL = "MATERIAL"
    MODERATE = "MODERATE"
    MINOR = "MINOR"
    #: No figure at all. Not the same as a small one: a check that could not
    #: price what it found has not said the amount is small.
    UNPRICED = "UNPRICED"


class Certainty(StrEnum):
    """How far the evidence got, as a property of the check rather than a belief."""

    #: Arithmetic on a complete population. A figure is wrong and by how much
    #: was computed: a duplicate claimed twice, a rate that is not lawful, a
    #: deduction dated outside the period.
    ESTABLISHED = "ESTABLISHED"
    #: A difference is measured and its cause is not. Two documents disagree,
    #: and either could be the one that is right.
    INDICATED = "INDICATED"
    #: Worth looking at, nothing proven. A reading of what a description means,
    #: a pattern in the trading, a provision a line might engage.
    RAISED = "RAISED"


#: Which rule families establish a figure, which measure a difference, and
#: which raise a question.
#:
#: Keyed by what the family *does*, so a rule added to one of them inherits the
#: right certainty without anybody grading it. The three that are not listed -
#: EVIDENCE, COMPLIANCE and anything new - fall to INDICATED, which is the
#: middle and the one that overstates least: calling an unmapped family
#: ESTABLISHED would let it reach CRITICAL on nobody's authority.
_CERTAINTY: dict[RuleCategory, Certainty] = {
    RuleCategory.SALES: Certainty.ESTABLISHED,
    RuleCategory.PURCHASE: Certainty.ESTABLISHED,
    RuleCategory.VAT_RETURN: Certainty.ESTABLISHED,
    RuleCategory.RECONCILIATION: Certainty.INDICATED,
    RuleCategory.ANALYTICAL: Certainty.RAISED,
    RuleCategory.PATTERN: Certainty.RAISED,
}


def certainty_of(category: RuleCategory | None) -> Certainty:
    """The certainty a rule family carries, with the safe default for the rest."""
    if category is None:
        return Certainty.INDICATED
    return _CERTAINTY.get(category, Certainty.INDICATED)


#: The grid, read as ``_GRID[certainty][band]``. Written out rather than
#: computed from an index so that changing one cell is changing one cell, and
#: so the table in the docstring and the table in the code are the same object
#: to anybody reading both.
_GRID: dict[Certainty, dict[Band, Severity]] = {
    Certainty.ESTABLISHED: {
        Band.MATERIAL: Severity.CRITICAL,
        Band.MODERATE: Severity.HIGH,
        Band.MINOR: Severity.MEDIUM,
        Band.UNPRICED: Severity.MEDIUM,
    },
    Certainty.INDICATED: {
        Band.MATERIAL: Severity.HIGH,
        Band.MODERATE: Severity.MEDIUM,
        Band.MINOR: Severity.LOW,
        Band.UNPRICED: Severity.MEDIUM,
    },
    Certainty.RAISED: {
        Band.MATERIAL: Severity.MEDIUM,
        Band.MODERATE: Severity.LOW,
        Band.MINOR: Severity.LOW,
        Band.UNPRICED: Severity.LOW,
    },
}

_BAND_WORDS: dict[Band, str] = {
    Band.MATERIAL: "material",
    Band.MODERATE: "moderate",
    Band.MINOR: "minor",
    Band.UNPRICED: "not priced",
}

_CERTAINTY_WORDS: dict[Certainty, str] = {
    Certainty.ESTABLISHED: "established, computed on the population",
    Certainty.INDICATED: "indicated, the gap is measured and its cause is not",
    Certainty.RAISED: "raised, nothing is proven wrong",
}


@dataclass(frozen=True, slots=True)
class Grade:
    """One item's severity, and the three measurements that produced it.

    ``severity`` is ``None`` where the item is not graded at all, which is not
    the same as LOW and must never be drawn as one: a limit of the file and a
    check that did not run are both ungraded, and both have a reason instead.
    """

    severity: Severity | None
    band: Band
    certainty: Certainty
    #: The exposure as a percentage of net VAT, where both were known.
    share: Decimal | None = None
    #: What the item puts in question, in riyals.
    tax_at_risk: Decimal | None = None
    #: What share of the population the check reached, where it reported one.
    coverage: Decimal | None = None
    #: True where coverage held the grade below what the grid gave.
    capped: bool = False
    #: What the check rested on that nobody settled, where it rested on
    #: anything. Set and graded, not set and ungraded: the finding stands, and
    #: the certainty it stands at is *indicated* rather than *established*.
    rested_on: tuple[str, ...] = field(default_factory=tuple)
    #: True where the unsettled basis held the certainty below the one the
    #: rule family carries. False where the family was already no higher.
    held_back: bool = False
    #: Why there is no severity. Empty on a graded item.
    ungraded_because: str = ""
    #: One line per input, for the "why this is High" block. Built here so the
    #: screen cannot paraphrase the grade into something the grid did not say.
    because: tuple[str, ...] = field(default_factory=tuple)

    @property
    def graded(self) -> bool:
        return self.severity is not None

    @property
    def blocks_sign_off(self) -> bool:
        """Only a Critical does, and only one cell of the grid reaches Critical."""
        return self.severity is Severity.CRITICAL


def band_for(tax_at_risk: Decimal | None, net_vat: Decimal | None) -> tuple[Band, Decimal | None]:
    """The exposure band, and the share it was read off.

    An item with no figure is UNPRICED rather than MINOR. So is one on a case
    whose net VAT is not known or is zero - without a denominator there is no
    share, and defaulting to "small" would be the engine deciding that what it
    could not measure does not matter.
    """
    if tax_at_risk is None:
        return Band.UNPRICED, None
    at_risk = abs(tax_at_risk)
    if net_vat is None or abs(net_vat) == ZERO:
        return Band.UNPRICED, None
    # Truncated, and the band is read off the truncated figure rather than the
    # exact one. Both thresholds sit on a tenth, so truncating toward zero can
    # never move a share across one - 9.99% stays below ten and 10.04% stays
    # above it - which makes the number on the screen and the band beside it
    # the same statement. Rounding to nearest does not: 9.9999% displays as
    # 10.0% and would then have to read either "10.0%, moderate", which looks
    # like a mistake, or "material", which moves the stated threshold to 9.95%
    # on nobody's authority.
    share = (at_risk / abs(net_vat) * 100).quantize(Decimal("0.1"), rounding=ROUND_DOWN)
    if share >= MATERIAL:
        return Band.MATERIAL, share
    if share >= MODERATE:
        return Band.MODERATE, share
    return Band.MINOR, share


def grade(
    *,
    tax_at_risk: Decimal | None,
    net_vat: Decimal | None,
    certainty: Certainty,
    coverage: Decimal | None = None,
    limitation: str = "",
    did_not_run: str = "",
    rested_on: tuple[str, ...] = (),
) -> Grade:
    """The severity of one item, and the reasons that produced it.

    ``limitation`` and ``did_not_run`` are the two ungraded cases, and they are
    checked before anything else: an item the file could not answer has no
    severity to compute, and computing one anyway is what turns a property of
    an export into a screen of Criticals against a taxpayer.

    ``rested_on`` is not one of them. An item that rested on a reading nobody
    settled is graded, because something was found; it is graded at *indicated*,
    because what selected the population was a reading rather than an auditor.
    """
    band, share = band_for(tax_at_risk, net_vat)

    # Before the grid, after the two ungraded cases. An item that is not graded
    # at all does not need its certainty held down, and saying both would read
    # as two reasons for one absence.
    held_back = bool(rested_on) and certainty is Certainty.ESTABLISHED
    if held_back:
        certainty = Certainty.INDICATED

    if limitation:
        return Grade(
            severity=None,
            band=band,
            certainty=certainty,
            share=share,
            tax_at_risk=tax_at_risk,
            coverage=coverage,
            rested_on=rested_on,
            held_back=held_back,
            ungraded_because=limitation,
            because=("Not graded: this is a property of the file rather than a finding about the taxpayer.",),
        )

    if did_not_run:
        return Grade(
            severity=None,
            band=band,
            certainty=certainty,
            share=share,
            tax_at_risk=tax_at_risk,
            coverage=coverage,
            rested_on=rested_on,
            held_back=held_back,
            ungraded_because=did_not_run,
            because=("Not graded: the check did not run, so it has established nothing.",),
        )

    from_grid = _GRID[certainty][band]
    capped = False
    severity = from_grid
    if coverage is not None and coverage < FULL_ENOUGH and from_grid is Severity.CRITICAL:
        severity = Severity.HIGH
        capped = True

    reasons = [
        f"Exposure - {_BAND_WORDS[band]}"
        + (f", {share}% of net VAT" if share is not None else ", no figure was computed"),
        f"Certainty - {_CERTAINTY_WORDS[certainty]}",
    ]
    if coverage is None:
        reasons.append("Coverage - the check did not report how much it reached")
    elif capped:
        reasons.append(
            f"Coverage - {coverage}% of the population, below {FULL_ENOUGH}%, so the grade is "
            f"held at High: a Critical over a part of a file claims more than was tested"
        )
    else:
        reasons.append(f"Coverage - {coverage}% of the population")

    if held_back:
        reasons.append(
            "Basis - this ran on a reading nobody has settled, so the certainty is held at "
            "indicated: the arithmetic is sound and the population it ran over was chosen by a "
            "reading rather than agreed by you"
        )
    elif rested_on:
        reasons.append(
            "Basis - this ran on a reading nobody has settled, which is no lower than the "
            "certainty this check already carries"
        )

    return Grade(
        severity=severity,
        band=band,
        certainty=certainty,
        share=share,
        tax_at_risk=tax_at_risk,
        coverage=coverage,
        capped=capped,
        rested_on=rested_on,
        held_back=held_back,
        because=tuple(reasons),
    )
