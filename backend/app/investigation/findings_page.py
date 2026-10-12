"""Six groups on one page: everything the round produced, in one shape.

What the auditor had was five screens, each owning one engine's output and each
with its own idea of what an item is. Validation had causes with transactions
under them, Reconciliation had bridges with figures either side, Completeness
had a coverage ratio, Readings had wordings awaiting agreement, and the
investigation had hypotheses with evidence for and against. All five are the
same act - something was noticed, here is what it rests on, what do you want to
do about it - and splitting them by which engine noticed made an auditor
assemble the case out of five pages.

So this assembles them once, and the assembly is here rather than in the screen
for two reasons the repository already holds. The severity has to be
:mod:`~app.investigation.grading`'s, which is arithmetic; and the recommended
action has to be derived, which is :mod:`~app.investigation.next_action`'s rule.
A screen computing either would be a second opinion nobody can test.

**Nothing here judges anything.** Every item is read out of a service that
already decided it. What this module adds is one item shape, one grade, one
recommendation, and a detail payload the panel can dispatch on - so that the
group an item is in says where it came from and nothing about how seriously to
take it.

**The groups are the sources, and the sixth is not a source.** Readings,
Validation, Reconciliation, Completeness and Investigation are what noticed.
Limits of the file is what could not be tested, it carries no severity at all,
and it is last because reading it first would have an auditor discount findings
that are not qualified by it - working rule 2b in the order of a page.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..domain.documents import DOCUMENT_KIND_LABELS, DocumentKind
from ..rules.registry import get_rule
from . import hypothesis_service, service
from . import readings as readings_service
from .enums import (
    DatasetKind,
    ExceptionStatus,
    HypothesisState,
    RecommendedAction,
    ReconciliationStatus,
    RuleCategory,
    RuleStatus,
    Severity,
)
from .grading import Certainty, Grade, certainty_of, grade
from .models import Dataset, VatReturnBox

ZERO = Decimal("0.00")

#: How many rows of a population travel with an item. The panel names the rows
#: rather than counting them, and a request written against named rows asks
#: about those rather than about the register - but a page carrying every row of
#: a 5,000-line register is a page nobody can load.
SHOWN = 12

#: The one thing :attr:`Item.measures` may say that lets a figure be read as a
#: share of the period's tax.
TAX = "tax"


class Source(StrEnum):
    """Which engine noticed. The rail's six groups, in the order they are read."""

    READINGS = "READINGS"
    VALIDATION = "VALIDATION"
    RECONCILIATION = "RECONCILIATION"
    COMPLETENESS = "COMPLETENESS"
    INVESTIGATION = "INVESTIGATION"
    FILE_LIMITS = "FILE_LIMITS"


#: The order and the words. Readings lead because several checks cannot
#: conclude until somebody has settled what the file's own words mean, so a
#: page that buried them had the checks reporting NOT_RUN into an empty room.
GROUPS: tuple[tuple[Source, str, str], ...] = (
    (
        Source.READINGS,
        "Readings",
        "read by the model from the file's own words, and settled by you",
    ),
    (
        Source.VALIDATION,
        "Validation",
        "each line checked against the rule that governs it",
    ),
    (
        Source.RECONCILIATION,
        "Reconciliation",
        "one document put against another",
    ),
    (
        Source.COMPLETENESS,
        "Completeness",
        "how much of the return the documents supplied could reach",
    ),
    (
        Source.INVESTIGATION,
        "Investigation",
        "lines of enquiry the rounds opened for themselves",
    ),
    (
        Source.FILE_LIMITS,
        "Limits of the file",
        "what could not be tested, and why - never graded, and never a finding about the taxpayer",
    ),
)


class Kind(StrEnum):
    """What the item is, which is a different question from where it came from.

    The distinction the whole platform rests on, put on the page: the engine
    raises signals and only an auditor's decision makes a finding. An
    observation is neither - it is a fact about the file.
    """

    SIGNAL = "SIGNAL"
    FINDING = "FINDING"
    OBSERVATION = "OBSERVATION"


class State(StrEnum):
    """How far the auditor has got with it."""

    TO_DECIDE = "TO_DECIDE"
    #: Put to the taxpayer, and the answer is not back.
    ASKED = "ASKED"
    DECIDED = "DECIDED"


class DetailKind(StrEnum):
    """Which block fills the middle of the panel. The only part that varies."""

    ROWS = "ROWS"
    COMPARISON = "COMPARISON"
    COVERAGE = "COVERAGE"
    READING = "READING"
    ENQUIRY = "ENQUIRY"
    LIMITATION = "LIMITATION"
    NONE = "NONE"


# --------------------------------------------------------------- the details
@dataclass(frozen=True, slots=True)
class Rows:
    """The transactions an item is about, named rather than counted."""

    kind: DetailKind = DetailKind.ROWS
    columns: tuple[str, ...] = ()
    rows: tuple[tuple[str, ...], ...] = ()
    #: How many there are in all, so a truncated table says it is truncated.
    total: int = 0


@dataclass(frozen=True, slots=True)
class Corner:
    """One document's figure in a comparison."""

    label: str
    figure: Decimal | None
    source: str = ""


@dataclass(frozen=True, slots=True)
class Edge:
    """One pair of corners, and what separates them."""

    left: str
    right: str
    difference: Decimal | None
    #: What the case can already account for out of that difference.
    explained: Decimal = ZERO
    within: bool = False
    note: str = ""


@dataclass(frozen=True, slots=True)
class Comparison:
    """A reconciliation, drawn rather than described.

    Two corners make a line and three make the triangle the catalogue is built
    around: the leg that fails says which document the difference sits on,
    which two figures either side of one number never could.
    """

    kind: DetailKind = DetailKind.COMPARISON
    corners: tuple[Corner, ...] = ()
    edges: tuple[Edge, ...] = ()
    measures: str = ""
    means: str = ""
    explains: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Coverage:
    """What the checks could reach, and what the rest is worth."""

    kind: DetailKind = DetailKind.COVERAGE
    #: Percentage of the population the checks reached, where it is known.
    reached: Decimal | None = None
    #: Label and figure, in the order they are read.
    lines: tuple[tuple[str, str], ...] = ()
    #: Checks the gap cost, named. An absence with no consequence attached
    #: reads as tidy-up rather than as scope.
    cost: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True, slots=True)
class Choice:
    """One answer the auditor may give to a reading, and what it does.

    The vocabulary, not the population. Which distinct wordings are still
    awaiting an answer is a drill-down of its own - there can be hundreds of
    them per rule, and a page carrying every one for every rule is a page
    nobody can load. What belongs here is how many are outstanding and what
    answering them feeds.
    """

    value: str
    label: str
    effect: str


@dataclass(frozen=True, slots=True)
class ReadingDetail:
    """What the rule asks, what it is put to, and what settling it feeds."""

    kind: DetailKind = DetailKind.READING
    asking: str = ""
    population: str = ""
    feeds: str = ""
    #: What the schedule applies the rule to, which is what tells rules 24 and
    #: 26 apart: their test and action are identical, their populations are not.
    document: str = ""
    article: str = ""
    instrument: str = ""
    awaiting: int = 0
    settled: int = 0
    answers: tuple[Choice, ...] = ()
    #: Why the rows are not here, where they are not.
    unavailable_reason: str = ""


@dataclass(frozen=True, slots=True)
class Leg:
    """One thing for the enquiry, against it, or left open."""

    stance: str
    text: str


@dataclass(frozen=True, slots=True)
class Enquiry:
    """A line of enquiry, and the case either way."""

    kind: DetailKind = DetailKind.ENQUIRY
    statement: str = ""
    prediction: str = ""
    legs: tuple[Leg, ...] = ()
    state: str = ""
    state_reason: str = ""


@dataclass(frozen=True, slots=True)
class Limitation:
    """A property of the export, and what it costs the checks."""

    kind: DetailKind = DetailKind.LIMITATION
    statement: str = ""
    consequence: str = ""
    document: str = ""
    covers: int = 0
    suppresses: bool = False
    qualifies: tuple[str, ...] = ()


Detail = Rows | Comparison | Coverage | ReadingDetail | Enquiry | Limitation | None


# ------------------------------------------------------------ the item shape
@dataclass(frozen=True, slots=True)
class Advice:
    """The one action to take, and the sentence that produced it.

    A separate object from the decision so that nothing here can be mistaken
    for one. Every button stays live whatever this says, and a recommendation
    an auditor ignores is not an error.
    """

    action: RecommendedAction
    because: str
    document: str = ""


@dataclass(frozen=True, slots=True)
class Item:
    """One thing on the page, whichever engine noticed it."""

    key: str
    source: Source
    kind: Kind
    state: State
    title: str
    subtitle: str
    reference: str
    grade: Grade
    advice: Advice | None = None
    #: What the item puts in question, whatever that figure measures.
    at_stake: Decimal | None = None
    #: What :attr:`at_stake` is: ``tax``, ``base`` (the consideration the tax
    #: is charged on), ``movement`` (a balance in the books), or empty where
    #: whatever produced the figure did not say.
    #:
    #: Carried because only a tax figure can be read as a share of net VAT, and
    #: banding a base figure against it overstates by roughly the rate: an
    #: enquiry into SAR 674,530 of purchases carrying no VAT is not 20% of the
    #: period's tax in question, and grading it as though it were put three
    #: HIGHs on this page that the arithmetic never supported.
    measures: str = ""
    #: What would settle it, in the words of whatever produced it.
    settles_it: tuple[str, ...] = ()
    #: What the check behind this read that nobody had settled.
    #:
    #: Not the same statement as an ungraded limit of the file, and the page has
    #: to keep them apart. A limitation means the finding says nothing about the
    #: taxpayer; this means the finding stands and the basis it stands on is a
    #: reading rather than an answer somebody gave - so the thing to do about it
    #: is to settle the reading or ask the taxpayer, never to confirm it.
    rested_on: tuple[str, ...] = ()
    #: Document kinds that would answer it, labelled for the screen.
    documents: tuple[str, ...] = ()
    detail: Detail = None

    @property
    def tax_at_risk(self) -> Decimal | None:
        """The figure, where it is tax. None where it measures something else."""
        return self.at_stake if self.measures == TAX else None


#: Worst first, then biggest first. Ungraded items sort last whatever they
#: carry: a limit of the file and a comparison that could not run are not
#: "less severe" than a Low, they are outside the scale, and sorting them in
#: among the grades is how an auditor comes to read them as mild findings.
_RANK: dict[Severity | None, int] = {
    Severity.CRITICAL: 0,
    Severity.HIGH: 1,
    Severity.MEDIUM: 2,
    Severity.LOW: 3,
    Severity.INFO: 4,
    None: 5,
}


def _order(items: tuple[Item, ...]) -> tuple[Item, ...]:
    return tuple(
        sorted(
            items,
            key=lambda item: (
                _RANK[item.grade.severity],
                -abs(item.at_stake or ZERO),
                item.title,
            ),
        )
    )


@dataclass(frozen=True, slots=True)
class Group:
    source: Source
    label: str
    blurb: str
    items: tuple[Item, ...] = ()

    @property
    def tax_at_risk(self) -> Decimal:
        """Only the figures that are tax. A base and a tax do not add up."""
        return sum((abs(i.tax_at_risk) for i in self.items if i.tax_at_risk is not None), ZERO)


@dataclass(frozen=True, slots=True)
class Page:
    round_number: int | None = None
    #: The denominator every exposure share is read against. None where no VAT
    #: return has been attached, and then nothing on the page is banded - which
    #: is stated rather than defaulted, because a page silently grading
    #: everything Medium for want of a denominator looks like a quiet case.
    net_vat: Decimal | None = None
    groups: tuple[Group, ...] = field(default_factory=tuple)

    @property
    def tax_at_risk(self) -> Decimal:
        return sum((g.tax_at_risk for g in self.groups), ZERO)

    @property
    def figures_unstated(self) -> int:
        """Figures carried without units, so the incompleteness is a number.

        Every one of these is a real amount an auditor can act on. What is not
        claimed about them is that they are tax, so none is read as a share of
        the period's VAT. Counted rather than hidden: a lookup table that
        quietly widens its coverage is the closed vocabulary working rule 1
        forbids, and one whose gaps are on screen is a limitation.
        """
        return sum(
            1
            for group in self.groups
            for item in group.items
            if item.at_stake is not None and item.measures != TAX
        )

    @property
    def counts(self) -> dict[str, int]:
        items = [item for group in self.groups for item in group.items]
        return {
            "to_decide": sum(1 for i in items if i.state is State.TO_DECIDE),
            "asked": sum(1 for i in items if i.state is State.ASKED),
            "decided": sum(1 for i in items if i.state is State.DECIDED),
            "signals": sum(1 for i in items if i.kind is Kind.SIGNAL),
            "findings": sum(1 for i in items if i.kind is Kind.FINDING),
            "observations": sum(1 for i in items if i.kind is Kind.OBSERVATION),
            "figures_unstated": self.figures_unstated,
        }


# ------------------------------------------------------------- the ingredients
async def net_vat_declared(session: AsyncSession, case_id: uuid.UUID) -> Decimal | None:
    """The period's net VAT, from the return the taxpayer filed.

    Read from the return rather than reconstructed, because it is the
    denominator for *exposure* - what share of the tax this case is about one
    item puts in question - and the taxpayer's own declaration is the figure
    that question is asked against. Absent where no return has been attached,
    and absence is carried through rather than filled in.
    """
    dataset = await session.scalar(
        select(Dataset)
        .where(
            Dataset.case_id == case_id,
            Dataset.kind == DatasetKind.VAT_RETURN,
            Dataset.is_current.is_(True),
        )
        .order_by(Dataset.version.desc())
        .limit(1)
    )
    if dataset is None:
        return None
    box = await session.scalar(
        select(VatReturnBox).where(
            VatReturnBox.dataset_id == dataset.id,
            VatReturnBox.box_key == "net_vat_due",
        )
    )
    if box is None:
        return None
    return box.vat if box.vat is not None else box.amount


def _label(kind: str) -> str:
    try:
        return DOCUMENT_KIND_LABELS.get(DocumentKind(kind), kind)
    except ValueError:
        return kind


def _money(value: Decimal | None) -> str:
    return "" if value is None else f"{value:,.2f}"


#: What each spec-rule family establishes, and what its figure measures.
#:
#: A closed vocabulary, and it says so: a family not listed here falls to
#: INDICATED with its figure's units unstated, which is the reading that
#: overstates least in both directions. What the list does not know about is
#: counted on the page as :attr:`Page.figures_unstated` rather than being
#: silently banded - working rule 1, applied to a lookup table.
#:
#: The units matter more than they look. ``SpecException.amount_sar`` is
#: whatever the rule that raised it recorded: a VAT difference on one rule, a
#: deposit or a gross invoice total on the next. Reading a share of net VAT off
#: a gross figure overstates by roughly the rate, and it was putting HIGHs on
#: this page that no arithmetic supported.
_SPEC_FAMILIES: dict[str, tuple[Certainty, str]] = {
    # The rule computes the tax and compares it. Both halves are stated.
    "VAT-MATH": (Certainty.ESTABLISHED, TAX),
    # An exact duplicate is a fact about the file. Its amount is the line's,
    # which the rules record variously, so the units are not claimed.
    "DUP": (Certainty.ESTABLISHED, ""),
    # A gap or an overlap in a numbered series is a fact; the figure beside it
    # is the value of the documents involved, not tax on them.
    "SEQ": (Certainty.ESTABLISHED, ""),
    # A field that is absent or malformed is a fact about the row.
    "DATA": (Certainty.ESTABLISHED, ""),
    # Two documents disagreeing establishes a gap and nothing about which of
    # them is wrong.
    "REC": (Certainty.INDICATED, ""),
}


def _family(rule_id: str) -> str:
    """The part of a spec rule id before its number: ``VAT-MATH-011`` -> ``VAT-MATH``."""
    return rule_id.rsplit("-", 1)[0] if "-" in rule_id else rule_id


def _reads_as(rule_id: str) -> tuple[Certainty, str]:
    """What a rule establishes, and what its figure measures.

    The registry is asked first, because a registry rule declares a category
    and the category says what the family does. A spec rule has no category, so
    its id's family is looked up instead; anything neither knows about is
    INDICATED with unstated units.
    """
    found = get_rule(rule_id)
    if found is not None:
        category: RuleCategory | None = found.spec.category
        return certainty_of(category), TAX if category in _TAX_CATEGORIES else ""
    return _SPEC_FAMILIES.get(_family(rule_id), (Certainty.INDICATED, ""))


#: Registry categories whose rules report a VAT impact rather than a value.
_TAX_CATEGORIES: frozenset[RuleCategory] = frozenset({RuleCategory.VAT_RETURN, RuleCategory.RECONCILIATION})


# ------------------------------------------------------------------ readings
def _readings_items(rules, net_vat: Decimal | None) -> tuple[Item, ...]:
    """One item per question a reading rule puts to a population.

    Per question rather than per rule: rules 24 and 26 state two consequences
    in one sentence and those are two things to settle, and a single item for
    both would have an auditor agree one by pressing the other.
    """
    items: list[Item] = []
    for rule in rules:
        for question in rule.questions:
            if not question.available and question.awaiting == 0 and question.settled == 0:
                # Nothing to read and nothing read. A question put to a
                # population this case does not hold is not an item; it is the
                # reason a check further down reports NOT_RUN, and it says so
                # there.
                continue
            answers = tuple(
                Choice(value=answer.value, label=answer.label, effect=answer.effect)
                for answer in question.answers
            )
            # Unpriced, and that is the honest answer rather than a gap. What a
            # reading is worth is not known until it has been agreed and a round
            # has carried it into the check that consumes it, so a figure here
            # would be pricing an answer nobody has given yet.
            built = grade(
                tax_at_risk=None,
                net_vat=net_vat,
                certainty=Certainty.RAISED,
                did_not_run=question.unavailable_reason if not question.available else "",
            )
            # Settled only when the population is here and nothing is
            # outstanding on it. A question whose rows are not on the case has
            # not been decided - it cannot be, and reading it as decided puts a
            # tick beside a check that never ran.
            settled = question.available and not question.awaiting
            state = State.DECIDED if settled else State.TO_DECIDE
            items.append(
                Item(
                    key=f"reading:{rule.number}:{question.key}",
                    source=Source.READINGS,
                    kind=Kind.SIGNAL,
                    state=state,
                    title=rule.title,
                    subtitle=question.asking,
                    # A card that is not one of the schedule's rules has a code,
                    # and "Rule IMP-UNSTATED" would cite a rule nobody wrote.
                    reference=f"Rule {rule.number}" if rule.numbered else "",
                    grade=built,
                    advice=_advice_for_reading(question),
                    measures="",
                    settles_it=(question.feeds,) if question.feeds else (),
                    detail=ReadingDetail(
                        asking=question.asking,
                        population=question.population,
                        feeds=question.feeds,
                        document=rule.document,
                        article=rule.article,
                        instrument=rule.instrument,
                        awaiting=question.awaiting,
                        settled=question.settled,
                        answers=answers,
                        unavailable_reason=question.unavailable_reason,
                    ),
                )
            )
    return tuple(items)


def _advice_for_reading(question) -> Advice:
    if not question.available:
        why = question.unavailable_reason or "the population is not on this case"
        return Advice(
            RecommendedAction.ASK_FOR_DOCUMENT,
            f"Nothing here can be read yet: {why}.",
        )
    if question.awaiting:
        return Advice(
            RecommendedAction.ASK_FOR_INFORMATION,
            f"{question.awaiting} wording(s) are still unsettled. What the words mean is a reading, "
            "and where you cannot settle one from the file the taxpayer is the only place it can "
            "come from.",
        )
    return Advice(
        RecommendedAction.CONFIRM_FINDING,
        f"Every wording is settled, and what you agreed feeds {question.feeds or 'the check behind it'}. "
        "Running a round carries it into the checks.",
    )


# ---------------------------------------------------------------- validation
def _validation_items(log, sections, net_vat: Decimal | None) -> tuple[Item, ...]:
    """One item per cause, with the transactions under it.

    Working rule 4: a screen of 156 identical findings hides the four that are
    not identical, so the consolidation layer's causes are what reach the page
    and the rows travel inside them.
    """
    by_id = {str(found.id): found for found in log.exceptions}
    read = _records_read(sections)
    items: list[Item] = []
    for issue in log.issues:
        if not issue.still_present or issue.phase != 1:
            continue
        # `member_ids` are UUIDs and the map is keyed by their string form;
        # comparing the two matches nothing and silently empties the table.
        members = [by_id[str(m)] for m in (issue.member_ids or []) if str(m) in by_id]
        certainty, measures = _reads_as(issue.rule_id)
        rested_on = tuple(issue.rested_on or ())
        built = grade(
            tax_at_risk=issue.exposure if measures == TAX else None,
            net_vat=net_vat,
            certainty=certainty,
            coverage=read.get(issue.rule_id),
            limitation="; ".join(issue.qualified_by) if issue.qualified_by else "",
            rested_on=rested_on,
        )
        items.append(
            Item(
                key=f"validation:{issue.key}",
                source=Source.VALIDATION,
                kind=Kind.SIGNAL,
                state=_state_of(issue.status),
                title=issue.description,
                subtitle=issue.headline,
                reference=issue.rule_id,
                grade=built,
                advice=_advice_for_issue(issue, built),
                at_stake=issue.exposure,
                measures=measures,
                settles_it=(issue.remediation,) if issue.remediation else (),
                rested_on=rested_on,
                documents=tuple(_label(d) for d in issue.required_documents),
                detail=Rows(
                    columns=("Row", "Reference", "What the line says", "Amount"),
                    rows=tuple(
                        (
                            str(member.detail.get("row", "")) if member.detail else "",
                            member.evidence_ref,
                            member.description,
                            _money(member.amount_sar),
                        )
                        for member in members[:SHOWN]
                    ),
                    total=len(members),
                ),
            )
        )
    return tuple(items)


def _records_read(sections) -> dict[str, Decimal]:
    """What share of its population each check actually reached.

    The coverage the grade is capped by. Taken from the rule's own count of
    records evaluated against the section's population, because that is a
    number the rule reported rather than one inferred from whether a file
    looked complete.
    """
    reached: dict[str, Decimal] = {}
    for section in sections:
        population = section.records_analysed
        if not population:
            continue
        for result in section.results:
            if result.status is RuleStatus.NOT_RUN:
                continue
            share = Decimal(result.records_evaluated) / Decimal(population) * 100
            reached[result.rule_code] = min(share, Decimal("100")).quantize(Decimal("0.1"))
    return reached


def _state_of(status: ExceptionStatus) -> State:
    if status in (ExceptionStatus.RESOLVED, ExceptionStatus.ACCEPTED):
        return State.DECIDED
    if status is ExceptionStatus.IN_PROGRESS:
        return State.ASKED
    return State.TO_DECIDE


def _advice_for_issue(issue, built: Grade) -> Advice:
    """What to do about a validation cause, read off what the round recorded.

    Five branches, in the order an auditor would rule them out, and each
    returns the reason that produced it. No model is consulted and no
    confidence is attached - a "HIGH" is not something anybody can disagree
    with, "the dates are on the file and nothing is outstanding" is.
    """
    if not built.graded:
        return Advice(
            RecommendedAction.NOT_A_FINDING,
            "This is a property of the file rather than something the taxpayer did. It is worth "
            "knowing and it is not a finding against them.",
        )
    if built.rested_on:
        # Before the document branch, and that is the point of it. What is
        # unsettled here is what the file's own words mean, and no document on
        # the taxonomy says what a description meant - an invoice for the same
        # line describes it again in the same vocabulary. Either the auditor
        # settles the reading on the Readings tab, or the taxpayer accounts for
        # what the line was for; confirming it is the one thing that is not
        # available, because what would be confirmed is a reading nobody gave.
        return Advice(
            RecommendedAction.ASK_FOR_INFORMATION,
            "This rested on a reading nobody has settled: "
            + " ".join(built.rested_on)
            + " Settle it on the Readings tab if you can read it from the file, and otherwise the "
            "taxpayer's own account of what these were for is the only place it can come from.",
        )
    if issue.required_documents:
        first = _label(issue.required_documents[0])
        return Advice(
            RecommendedAction.ASK_FOR_DOCUMENT,
            f"Nothing has been asked about this yet, and {first.lower()} would settle it.",
            document=first,
        )
    if built.certainty is Certainty.ESTABLISHED and not built.capped:
        return Advice(
            RecommendedAction.CONFIRM_FINDING,
            f"The arithmetic is on the file and reached the whole population: {issue.count} "
            "record(s) stand outside what the rule allows, and no document on the taxonomy would "
            "change that.",
        )
    return Advice(
        RecommendedAction.ASK_FOR_INFORMATION,
        "The figures are established and no document on the taxonomy would settle this. What is "
        "missing is the taxpayer's own account of it.",
    )


# ------------------------------------------------------------ reconciliation
def _reconciliation_items(view, net_vat: Decimal | None) -> tuple[Item, ...]:
    """One item per comparison that concluded something worth deciding.

    A comparison that matched has nothing on this page - it belongs on the
    Reconciliation tab, where what agreed is as much of the answer as what did
    not. What reaches here is a residual nothing accounts for, or a pair that
    could not be compared and says which document would let them be.
    """
    items: list[Item] = []
    for recon in view.reconciliations:
        if recon.status in (ReconciliationStatus.MATCHED, ReconciliationStatus.EXPLAINED):
            continue
        blocked = recon.status in (ReconciliationStatus.NOT_RUN, ReconciliationStatus.NOT_COMPARABLE)
        # A bridge states what it measures, and only the tax ones can be read
        # as a share of the period's tax. A residual on a base comparison is
        # consideration: real, worth asking about, and roughly the rate larger
        # than the tax on it.
        built = grade(
            tax_at_risk=recon.unexplained if recon.measures == TAX else None,
            net_vat=net_vat,
            # Two documents disagreeing measures a gap and establishes nothing
            # about which of them is wrong.
            certainty=Certainty.INDICATED,
            did_not_run=recon.blocked_by if blocked else "",
            rested_on=tuple(recon.rested_on or ()),
        )
        corners = (
            Corner(recon.declared_source or "Declared", recon.declared, "as filed"),
            Corner(recon.reconstructed_source or "Reconstructed", recon.reconstructed, "from the file"),
        )
        difference = (
            None
            if recon.declared is None or recon.reconstructed is None
            else recon.declared - recon.reconstructed
        )
        items.append(
            Item(
                key=f"reconciliation:{recon.kind}",
                source=Source.RECONCILIATION,
                kind=Kind.SIGNAL,
                state=State.TO_DECIDE,
                title=recon.label,
                subtitle=recon.guidance.means or recon.guidance.why,
                reference=str(recon.kind),
                grade=built,
                advice=_advice_for_recon(recon, blocked),
                at_stake=recon.unexplained,
                measures=recon.measures,
                rested_on=tuple(recon.rested_on or ()),
                settles_it=tuple(
                    part for part in (recon.guidance.next_step, recon.guidance.request_if_unresolved) if part
                ),
                detail=Comparison(
                    corners=corners,
                    edges=(
                        Edge(
                            left=corners[0].label,
                            right=corners[1].label,
                            difference=difference,
                            explained=recon.explained,
                            within=recon.status is ReconciliationStatus.MATCHED,
                            note=recon.blocked_by,
                        ),
                    ),
                    measures=recon.measures,
                    means=recon.guidance.means,
                    explains=tuple(recon.guidance.explains),
                ),
            )
        )
    return tuple(items)


def _advice_for_recon(recon, blocked: bool) -> Advice:
    if blocked:
        return Advice(
            RecommendedAction.ASK_FOR_DOCUMENT,
            f"Nothing could be compared: {recon.blocked_by or 'a document this needs is not attached'}.",
        )
    if recon.rested_on:
        # A residual on a basis nobody agreed is not yet a difference to put to
        # a taxpayer as a difference: move one account out of revenue and it may
        # not be a residual at all. So the two ways out are both named, as they
        # are on a validation cause - settle it, or ask - and the action is the
        # ask because the taxpayer is who knows what their own accounts hold.
        # A reason that said only "settle those" would recommend an ask and
        # then argue for something else.
        return Advice(
            RecommendedAction.ASK_FOR_INFORMATION,
            "This comparison rested on a reading nobody has settled: "
            + " ".join(recon.rested_on)
            + " Settle it yourself where the file says enough, and otherwise ask the taxpayer what "
            "those accounts hold - until one of the two happens the difference could move either "
            "way.",
        )
    return Advice(
        RecommendedAction.ASK_FOR_INFORMATION,
        recon.guidance.request_if_unresolved
        or "A residual survives every explanation the case can offer, and what it means is the "
        "taxpayer's to account for. A difference between two documents is a question, never a "
        "finding on its own.",
    )


# ------------------------------------------------------------- completeness
def _completeness_items(completeness, net_vat: Decimal | None) -> tuple[Item, ...]:
    """The coverage of the round, as one item rather than a ratio in a corner.

    A pass is a statement about the rows that were examined. This is the
    denominator, and it belongs where the verdicts are read rather than behind
    a disclosure triangle on another screen.
    """
    if completeness.checks_total == 0:
        return ()
    reached = (
        (Decimal(completeness.checks_ran) / Decimal(completeness.checks_total) * 100).quantize(Decimal("0.1"))
        if completeness.checks_total
        else None
    )
    outstanding = completeness.items_outstanding
    built = grade(
        # Coverage is not tax. What the unreached part is worth is the
        # reconciliation's figure, not this one, and putting a number here
        # would be claiming the gap is an understatement.
        tax_at_risk=None,
        net_vat=net_vat,
        certainty=Certainty.INDICATED,
        coverage=reached,
    )
    lines: tuple[tuple[str, str], ...] = (
        ("Checks in the catalogue", str(completeness.checks_total)),
        ("Checks that ran", str(completeness.checks_ran)),
        ("Populations analysed", str(len(completeness.datasets))),
        ("Requested and still outstanding", str(outstanding)),
    )
    return (
        Item(
            key="completeness:round",
            source=Source.COMPLETENESS,
            kind=Kind.SIGNAL if completeness.gaps else Kind.OBSERVATION,
            state=State.ASKED if outstanding else State.TO_DECIDE,
            title=f"{completeness.checks_ran} of {completeness.checks_total} checks could run",
            subtitle=completeness.statement or "What the round reached, and what it could not look at.",
            reference="Coverage",
            grade=built,
            advice=_advice_for_completeness(completeness),
            measures="",
            settles_it=tuple(dict.fromkeys(gap.reason for gap in completeness.gaps))[:SHOWN],
            detail=Coverage(
                reached=reached,
                lines=lines,
                cost=tuple((gap.rule_code, gap.rule_name) for gap in completeness.gaps[:SHOWN]),
            ),
        ),
    )


def _advice_for_completeness(completeness) -> Advice:
    if completeness.items_outstanding:
        return Advice(
            RecommendedAction.AWAIT_REPLY,
            f"{completeness.items_outstanding} item(s) have been asked for and have not arrived. "
            "The thing to do about the gap has been done.",
        )
    if completeness.gaps:
        return Advice(
            RecommendedAction.ASK_FOR_DOCUMENT,
            f"{len(completeness.gaps)} check(s) could not run for want of data. Each one names the "
            "document that would let it.",
        )
    return Advice(
        RecommendedAction.NOT_A_FINDING,
        "Every check in the catalogue could run. Nothing about coverage is outstanding.",
    )


# ------------------------------------------------------------- investigation
_ENQUIRY_STATE: dict[HypothesisState, State] = {
    HypothesisState.PROPOSED: State.TO_DECIDE,
    HypothesisState.TESTING: State.ASKED,
    HypothesisState.SUPPORTED: State.TO_DECIDE,
    HypothesisState.REFUTED: State.TO_DECIDE,
}


def _investigation_items(view, net_vat: Decimal | None) -> tuple[Item, ...]:
    """One item per open question the investigation raised for itself."""
    items: list[Item] = []
    for hypothesis in view.hypotheses:
        # Unbanded on purpose. `amount_at_stake` is whatever the signal that
        # opened the enquiry recorded - the value of a concentration, the
        # consideration on lines carrying no VAT, sometimes tax - and nothing
        # says which. Reading a share of net VAT off a figure whose units are
        # not stated is the widest claim on this page, so the figure travels
        # and the band does not.
        built = grade(
            tax_at_risk=None,
            net_vat=net_vat,
            # An enquiry that rests on arithmetic alone has measured something;
            # one resting on a reading has not. The hypothesis records which.
            certainty=Certainty.INDICATED if hypothesis.measured else Certainty.RAISED,
        )
        legs = tuple(Leg(stance="OPEN", text=text) for text in hypothesis.would_settle_it[:SHOWN])
        items.append(
            Item(
                key=f"investigation:{hypothesis.id}",
                source=Source.INVESTIGATION,
                kind=Kind.SIGNAL,
                state=_ENQUIRY_STATE.get(hypothesis.state, State.TO_DECIDE),
                title=hypothesis.statement or hypothesis.signal_statement,
                subtitle=hypothesis.prediction or hypothesis.state_reason,
                reference=hypothesis.signal_key or "Enquiry",
                grade=built,
                advice=_advice_for_enquiry(hypothesis),
                at_stake=hypothesis.amount_at_stake,
                measures="",
                settles_it=tuple(hypothesis.would_settle_it[:SHOWN]),
                detail=Enquiry(
                    statement=hypothesis.statement or hypothesis.signal_statement,
                    prediction=hypothesis.prediction,
                    legs=legs,
                    state=str(hypothesis.state),
                    state_reason=hypothesis.state_reason,
                ),
            )
        )
    return tuple(items)


def _advice_for_enquiry(hypothesis) -> Advice:
    if hypothesis.state is HypothesisState.SUPPORTED:
        why = hypothesis.state_reason or "the prediction held"
        return Advice(
            RecommendedAction.CONFIRM_FINDING,
            f"A test ran and the evidence is consistent with it: {why}.",
        )
    if hypothesis.state is HypothesisState.REFUTED:
        why = hypothesis.state_reason or "the prediction did not hold"
        return Advice(
            RecommendedAction.NOT_A_FINDING,
            f"A test ran and the evidence contradicts it: {why}.",
        )
    if hypothesis.state is HypothesisState.TESTING:
        return Advice(
            RecommendedAction.AWAIT_REPLY,
            "A test was chosen and is running. Asking again before it reports would be asking twice.",
        )
    return Advice(
        RecommendedAction.ASK_FOR_INFORMATION,
        "Nothing has tested this yet, and what would settle it is not on the file.",
    )


# ------------------------------------------------------------ file limits
def _limitation_items(observations) -> tuple[Item, ...]:
    """Facts about the export, carrying no severity at all.

    Working rule 2b. A register whose supplier identifiers were replaced fails
    every identifier check on every row: correct about the file, worthless
    about the taxpayer, and a screen of Criticals blocking sign-off over a
    property of somebody's export if it were graded.
    """
    return tuple(
        Item(
            key=f"limit:{observation.document}:{observation.kind}",
            source=Source.FILE_LIMITS,
            kind=Kind.OBSERVATION,
            state=State.TO_DECIDE,
            title=observation.statement,
            subtitle=observation.consequence,
            reference=_label(str(observation.document)),
            grade=grade(
                tax_at_risk=None,
                net_vat=None,
                certainty=Certainty.RAISED,
                limitation=observation.statement,
            ),
            detail=Limitation(
                statement=observation.statement,
                consequence=observation.consequence,
                document=_label(str(observation.document)),
                covers=observation.covers,
                suppresses=observation.suppresses,
                qualifies=tuple(observation.qualifies),
            ),
        )
        for observation in observations
    )


# ------------------------------------------------------------------- the page
async def build(session: AsyncSession, case_id: uuid.UUID, round_number: int | None = None) -> Page:
    """Everything the round produced, in six groups and one shape.

    Each source is read from the service that owns it, so a change to what
    Validation concludes reaches this page without anybody editing it. What
    this adds is the grade, the recommendation and the group - and it adds them
    the same way to all six, which is the only reason the page can be read as
    one thing.
    """
    validation = await service.validation(session, case_id, round_number)
    # Re-run, like every other screen that shows the log. A page reading a
    # stored ledger while the Validation section re-runs is a page that
    # disagrees with it the moment a file is replaced - and two numbers for one
    # thing, with no way to tell which is current, is worse than one slow page.
    # It is also what brings the document observations back: they are produced
    # by the rebuild and are empty without it.
    log = await service.exception_log(session, case_id, phase=None, rerun=True)
    reconciliation = await service.reconciliation_view(session, case_id, round_number)
    readings = await readings_service.view(session, case_id)
    # The imports stating no VAT figure are asked rules 24 and 26's questions on
    # a card of their own, and are as much to decide as anything on those two.
    unstated = await readings_service.unstated_imports_view(session, case_id)
    if unstated is not None:
        readings = [*readings, unstated]
    hypotheses = await hypothesis_service.view(session, case_id, round_number)
    net_vat = await net_vat_declared(session, case_id)

    by_source: dict[Source, tuple[Item, ...]] = {
        Source.READINGS: _readings_items(readings, net_vat),
        Source.VALIDATION: _validation_items(log, validation.sections, net_vat),
        Source.RECONCILIATION: _reconciliation_items(reconciliation, net_vat),
        Source.COMPLETENESS: _completeness_items(validation.completeness, net_vat),
        Source.INVESTIGATION: _investigation_items(hypotheses, net_vat),
        Source.FILE_LIMITS: _limitation_items(log.observations),
    }

    return Page(
        round_number=validation.round_number,
        net_vat=net_vat,
        groups=tuple(
            Group(source=source, label=label, blurb=blurb, items=_order(by_source[source]))
            for source, label, blurb in GROUPS
        ),
    )


__all__ = [
    "Advice",
    "Comparison",
    "Corner",
    "Coverage",
    "DetailKind",
    "Edge",
    "Enquiry",
    "GROUPS",
    "Group",
    "Item",
    "Kind",
    "Leg",
    "Limitation",
    "Page",
    "ReadingDetail",
    "Rows",
    "Source",
    "State",
    "Choice",
    "build",
    "net_vat_declared",
]
