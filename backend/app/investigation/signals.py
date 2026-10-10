"""What is worth looking at, and where the reason to look came from.

A signal is a reason to open a question. It is not an exception, not a finding
and not an accusation - most signals turn out to be nothing, which is the
normal outcome of asking rather than a failure of the check that raised one.

Four origins, and the split that matters runs between the first two and the
rest:

    deterministic exception       a rule fired on a population
    cross-document observation    two sources that should agree do not
    -----------------------------------------------------------------
    reconciliation difference     an amount that would not close
    auditor raised                a person said so

Everything above the line is arithmetic. It reproduces, it needs no model, and
it stands up on a deployment where no model is configured at all - which is
the property this module exists to preserve. The investigation degrades to
*fewer questions asked*, never to *questions asked without evidence*. Below the
line, a reconciliation difference is equally computed but is a statement about
a bridge rather than about a population, and an auditor-raised signal needs no
justification beyond the auditor.

Two things this module will not do.

**It does not judge.** A signal carries what was measured and the words that
describe it, both produced deterministically. What might explain it is the
investigator's question, and whether it is an issue is the auditor's.

**It does not raise one signal per row.** Rule 4 read at its source: the
observations it reads are already aggregated per rule, per probe and per
reconciliation, and :func:`collect` deduplicates on a key that is stable across
rounds - so the same question in round 2 finds the hypothesis that round 1
opened rather than raising a second one beside it.
"""

from __future__ import annotations

from collections.abc import Container, Iterable, Sequence
from dataclasses import dataclass, field, replace
from decimal import Decimal

from ..ai.context import Observation, RefKind
from ..domain.documents import DocumentKind
from ..domain.money import MaterialityPolicy
from ..rules.triangle import Leg, Triangle
from .enums import (
    MEASURED_ORIGINS,
    ReconciliationKind,
    ReconciliationSide,
    Severity,
    SignalOrigin,
)
from .flags import FLAG_OF_RECONCILIATION, FLAG_OF_RULE, FLAG_OF_SIDE


@dataclass(frozen=True, slots=True)
class Signal:
    """One reason to look, with everything needed to open a question from it."""

    origin: SignalOrigin
    #: Stable across rounds, and deliberately without the round number in it.
    #: A rule that fires again in round 2 is the same question, and a key that
    #: changed every round would open a new hypothesis each time and lose every
    #: thing the previous one established.
    key: str
    #: What was measured, in a sentence. Deterministic prose - for the measured
    #: origins this is the rule's or the comparison's own summary, never a
    #: model's paraphrase of it.
    statement: str
    #: The evidence references behind it, as ``kind:key@rN``. Carried with the
    #: round in them, unlike the key: what was investigated in round 1 must
    #: keep pointing at round 1's figures after round 2 has run.
    refs: tuple[str, ...] = ()
    severity: Severity | None = None
    #: What is at stake, where that is calculable. Never zeroed when it is not.
    amount: Decimal | None = None
    #: Document kinds that would help settle it, where the source named any.
    needs: tuple[DocumentKind, ...] = ()
    #: The flag code this came from, where it came from one.
    flag_code: str = ""
    detail: dict[str, str] = field(default_factory=dict)
    #: The economic fact this is about, as distinct from the layer that
    #: noticed it. Two signals sharing a cause are one question.
    #:
    #: This exists because the key could not do the job. A purchase gap is
    #: noticed by a reconciliation-category rule, by the bridge that would not
    #: close, and by the triangle that names the odd source out - three keys,
    #: so nothing collapsed, and an auditor read the same gap three times over
    #: with the issue about it underneath. The key still identifies the signal
    #: across rounds; the cause says what it is about.
    cause: str = ""

    @property
    def grouping(self) -> str:
        """What :func:`collect` deduplicates on. The cause, or the key alone.

        A signal with no cause established falls back to its key, which is the
        old behaviour: better to show it twice than to merge two things that
        were never shown to be the same.
        """
        return self.cause or self.key

    @property
    def measured(self) -> bool:
        """Whether this stands up with no model configured.

        True for every origin except the auditor's, which is a judgement and
        does not claim to be anything else. Read off MEASURED_ORIGINS rather
        than restated, because two definitions of "measured" in one codebase
        will eventually disagree - and this one did.
        """
        return self.origin in MEASURED_ORIGINS


# ---------------------------------------------------- from what the rules found
def from_observations(observations: Iterable[Observation]) -> list[Signal]:
    """Signals from the deterministic layer's own output.

    Only the anomalous ones. An observation that fell inside its band is a
    measurement that answered its question, and opening an investigation into
    it would be manufacturing work rather than finding it.

    Nor a rule whose finding is about the document rather than the taxpayer -
    whether the export carries the columns the checks read, whether every row
    names an account. Those are true whatever the taxpayer did, so there is
    nothing to investigate: the file is asked for again, and the investigator
    still reads them as context about what the checks could see.

    What is *not* re-derived here: whether the observation should have been
    suppressed because the file cannot answer it. Rule 2b puts that in
    :mod:`app.rules.engine`, which withholds those before they ever become a
    RuleResult - so a second judgement at this layer would either duplicate it
    or, worse, disagree with it.
    """
    signals: list[Signal] = []
    for observation in observations:
        if not observation.anomalous:
            continue
        if _about_the_file(observation):
            continue

        origin = _origin_of(observation)
        if origin is None:
            continue

        signals.append(
            Signal(
                origin=origin,
                key=f"{observation.ref.kind.value}:{observation.ref.key}",
                statement=observation.statement or observation.label,
                refs=(str(observation.ref),),
                severity=observation.severity,
                amount=_amount_from(observation),
                needs=observation.needs,
                flag_code=observation.ref.key if observation.ref.kind is RefKind.RULE else "",
                detail=dict(observation.detail),
                cause=_cause_of(observation),
            )
        )
    return signals


def _about_the_file(observation: Observation) -> bool:
    """Whether this is a rule declared to judge the document, not the taxpayer."""
    if observation.ref.kind is not RefKind.RULE:
        return False
    from ..rules import get_rule
    from ..rules.registry import Subject

    found = get_rule(observation.ref.key)
    return found is not None and found.spec.about is Subject.FILE


def _cause_of(observation: Observation) -> str:
    """What this observation is about, named so two layers can agree.

    A rule resolves to the flag it raises, because the consolidation layer has
    already decided which rules are one issue and this must not disagree with
    it. A reconciliation resolves to the flag that is the issue for it, where
    one is. Anything that resolves to neither keeps its own reference, which
    leaves it standing on its own rather than merged into something it was
    never shown to be.
    """
    if observation.ref.kind is RefKind.RULE:
        owner = FLAG_OF_RULE.get(observation.ref.key)
        return f"flag:{owner}" if owner else f"rule:{observation.ref.key}"
    if observation.ref.kind is RefKind.RECON:
        return _side_cause(observation.ref.key) or f"recon:{observation.ref.key}"
    return f"{observation.ref.kind.value.lower()}:{observation.ref.key}"


def cause_for_key(key: str) -> str:
    """The cause behind a signal key, for a question that was stored before causes.

    Read at serve time rather than backfilled. A hypothesis carries the key it
    was opened from and nothing else, so a panel built only from what
    :func:`collect` returns today would keep showing every duplicate opened
    under the old rules until somebody ran a fresh round - which on a live case
    is the screen staying wrong for as long as the case does.

    The mapping is the same one the sources use. It has to be: two answers to
    "what is this about" would put one question in both lists.
    """
    head, _, rest = key.partition(":")
    if head == "rule":
        owner = FLAG_OF_RULE.get(rest)
        return f"flag:{owner}" if owner else key
    if head == "recon":
        return _side_cause(rest) or key
    if head == "xdoc":
        side, _, _ = rest.partition(":")
        try:
            return _triangle_cause(ReconciliationSide(side))
        except ValueError:
            return key
    return key


def _side_cause(kind: str) -> str:
    """The flag that is the issue for one reconciliation, or nothing.

    By the comparison and not by its side. The side is a tab, and every
    comparison reading the purchase register sits on the purchases tab; the
    flag is one disagreement between that register and the return, and only
    the comparisons that measure it are that disagreement seen again. Resolved
    by side, the exempt and reverse-charge listings arrived on the screen as
    the register failing to add up.
    """
    try:
        owner = FLAG_OF_RECONCILIATION.get(ReconciliationKind(kind))
    except ValueError:
        return ""
    return f"flag:{owner}" if owner else ""


#: Comparisons that put files against each other for what they share, rather
#: than one figure against another.
_ACROSS_FILES = frozenset({ReconciliationKind.PURCHASE_POPULATION_OVERLAP.value})


def _origin_of(observation: Observation) -> SignalOrigin | None:
    """Which origin an observation belongs to, by what produced it.

    A probe is a deterministic exception rather than a cross-document one even
    though a model chose the question: what settles the origin is what
    *measured* it, and a probe runs over a single dataset. Cross-document means
    two sources compared against each other: the triangle, and the purchase
    files put against each other for a purchase on more than one. That one is
    measured on the reconciliation screen, but what it found is a fact about
    the populations - the same line in two of them - and not a residual on a
    bridge.
    """
    if observation.ref.kind is RefKind.RECON:
        if observation.ref.key in _ACROSS_FILES:
            return SignalOrigin.CROSS_DOCUMENT_OBSERVATION
        return SignalOrigin.RECONCILIATION_DIFFERENCE
    if observation.ref.kind in (RefKind.RULE, RefKind.PROBE):
        return SignalOrigin.DETERMINISTIC_EXCEPTION
    return None


def _amount_from(observation: Observation) -> Decimal | None:
    """What is at stake, preferring VAT over the gross figure.

    Read out of the detail rather than off ``value``, because ``value`` is
    whatever the observation measured - a count for a rule, a percentage for a
    concentration probe - and reading a count as money would put "156" into a
    column of riyals.

    **A stated zero is not an answer while another figure is stated.** The
    preference order used to stop at the first pocket that was filled, and a
    rule which computed its VAT impact as nil filled the first one. Two rules
    describing the same four credit notes - one that reports value only, one
    that reports value and a nil VAT impact because school fees carry no tax -
    arrived on the same screen as SAR 24,305.75 and SAR 0.00. The second is not
    a smaller exposure; it is the same exposure read from an empty pocket.

    It matters more than a wrong label, because materiality is tested against
    this figure: a real question would have been suppressed as immaterial on a
    zero that was never its measure. So a zero is taken only when every figure
    the observation states is zero, and that is then a measurement rather than
    an artefact of the order these are read in.
    """
    stated: list[Decimal] = []
    for name in ("vat_impact", "amount_affected", "amount_matched", "unexplained"):
        raw = observation.detail.get(name)
        if not raw:
            continue
        try:
            stated.append(Decimal(str(raw).replace(",", "")))
        except (ArithmeticError, ValueError):
            continue
    for figure in stated:
        if figure != 0:
            return figure
    return stated[0] if stated else None


# ------------------------------------------------ from documents disagreeing
def from_triangles(triangles: Iterable[Triangle]) -> list[Signal]:
    """Signals from sources that should agree and do not.

    The conclusion three sources buy that two cannot: where two agree and one
    does not, the odd one out is named, and that is a materially stronger
    signal than "these two numbers differ". Where the triangle is incomplete,
    each disagreeing edge is still a signal in its own right - it just cannot
    say which side is wrong, and it says so rather than implying it.
    """
    signals: list[Signal] = []
    for found in triangles:
        odd = found.odd_one_out()
        if odd is not None:
            signals.append(
                Signal(
                    origin=SignalOrigin.CROSS_DOCUMENT_OBSERVATION,
                    key=f"xdoc:{found.side.value}:odd-{odd.value}",
                    cause=_triangle_cause(found.side),
                    statement=f"{found.label}: {found.reading()}",
                    refs=(f"recon:{found.side.value}",),
                    severity=Severity.HIGH,
                    amount=_widest(found.legs),
                    detail={leg.label: _leg_detail(leg) for leg in found.legs if leg.drawn},
                )
            )
            # The odd-one-out supersedes the individual edges: reporting both
            # would put the same disagreement on the screen three times, which
            # is rule 4 broken by a layer that is meant to enforce it.
            continue

        for leg in found.legs:
            if leg.drawn and leg.agrees is False:
                signals.append(
                    Signal(
                        origin=SignalOrigin.CROSS_DOCUMENT_OBSERVATION,
                        key=f"xdoc:{found.side.value}:{leg.left.value}-{leg.right.value}",
                        cause=_triangle_cause(found.side),
                        statement=(f"{found.label}, {leg.label}: {_leg_detail(leg)}. {leg.meaning}"),
                        refs=(f"recon:{found.side.value}",),
                        severity=Severity.MEDIUM,
                        amount=abs(leg.vat_difference) if leg.vat_difference is not None else None,
                        detail={leg.label: _leg_detail(leg)},
                    )
                )
    return signals


def _triangle_cause(side: ReconciliationSide) -> str:
    """The flag covering this side, so the triangle joins the rules on it."""
    owner = FLAG_OF_SIDE.get(side)
    return f"flag:{owner}" if owner else f"recon:{side.value}"


def _leg_detail(leg: Leg) -> str:
    parts = []
    if leg.net_difference is not None:
        parts.append(f"net differs by {leg.net_difference}")
    if leg.vat_difference is not None:
        parts.append(f"VAT differs by {leg.vat_difference}")
    return "; ".join(parts) if parts else "no figure could be compared"


def _widest(legs: Sequence[Leg]) -> Decimal | None:
    """The largest VAT difference across the drawn edges.

    The widest rather than the sum: the three edges of a triangle measure the
    same underlying disagreement from three angles, and adding them would
    report roughly twice the money that is actually at stake.
    """
    figures = [abs(leg.vat_difference) for leg in legs if leg.drawn and leg.vat_difference is not None]
    return max(figures) if figures else None


# -------------------------------------------------------- from the auditor
def raised_by_auditor(
    *,
    statement: str,
    refs: Sequence[str] = (),
    needs: Sequence[DocumentKind] = (),
    key: str = "",
) -> Signal:
    """A question the auditor opened themselves.

    Needs no rule behind it and is not made to pretend it has one. An audit
    reaches things the rulebook does not look for, and a platform with nowhere
    to put that either loses it or pushes the auditor to force it into the
    nearest check that half fits - which is how a file ends up with a finding
    against a rule that was never really the point.
    """
    return Signal(
        origin=SignalOrigin.AUDITOR_RAISED,
        key=key.strip() or f"auditor:{_slug(statement)}",
        statement=statement.strip(),
        refs=tuple(refs),
        needs=tuple(needs),
    )


def _slug(text: str) -> str:
    kept = [character if character.isalnum() else "-" for character in text.lower()]
    return "".join(kept).strip("-")[:80] or "note"


# --------------------------------------------------------------- gathering up
class Signals(list):
    """The signals to look at, and the ones materiality left out to get there.

    A list, because that is what every caller wants and what the tests around
    this module assert against - and two attributes beside it, because "eight
    observations" and "eight observations, with three more below materiality"
    are different statements and only the second one can be argued with. A
    threshold that removes work silently is indistinguishable from a file that
    had less to say, which is rule 2's complaint one layer up from the rules.

    ``append`` and ``extend`` apply the same test the constructor applied.
    Two sources arrive after a case has been collected - the reading of the
    descriptions, and the enquiry into why the totals sit where they do - and a
    list that took those without asking would have made the threshold depend on
    which layer happened to raise the signal.
    """

    __slots__ = ("materiality", "turnover", "immaterial", "causes")

    def __init__(
        self,
        signals: Iterable[Signal] = (),
        *,
        materiality: MaterialityPolicy | None = None,
        turnover: Decimal | None = None,
    ) -> None:
        super().__init__()
        self.materiality = materiality
        self.turnover = turnover
        #: What the threshold held back, in the order it arrived. Kept rather
        #: than counted so the number on the screen can be defended by naming
        #: what is behind it.
        self.immaterial: list[Signal] = []
        #: Every key the collection read and the cause it was counted under,
        #: including the keys a shared cause folded away. What a stored
        #: question is about is read from here before its key is reasoned
        #: about afresh, so one decided by its figure stays decided.
        self.causes: dict[str, str] = {}
        self.extend(signals)

    @property
    def threshold(self) -> Decimal | None:
        """The figure the test was made against, or nothing where none was."""
        if self.materiality is None:
            return None
        return self.materiality.threshold(self.turnover)

    def reaches_the_auditor(self, signal: Signal) -> bool:
        """Whether this one belongs on the list, rather than under the count.

        Three things are never held back, and each for its own reason.

        **A signal with no policy to test it against.** Materiality is an
        auditor's decision, so a caller that states none gets the whole list.

        **A signal the auditor raised themselves.** They decided it was worth
        looking at; a threshold does not get to overrule that.

        **A signal carrying no amount.** Two absent invoice numbers and a
        six-day gap in the sales have no figure, and they have none because
        nothing about them is measured in riyals - not because the measurement
        came out small. Reading that as "below the threshold" is the same
        mistake as reading an empty population as a pass.
        """
        if self.materiality is None or signal.origin is SignalOrigin.AUDITOR_RAISED:
            return True
        if signal.amount is None:
            return True
        return self.materiality.is_material(signal.amount, self.turnover)

    def append(self, signal: Signal) -> None:
        if self.reaches_the_auditor(signal):
            super().append(signal)
        else:
            self.immaterial.append(signal)

    def extend(self, signals: Iterable[Signal]) -> None:
        for signal in signals:
            self.append(signal)

    def excluding(self, causes: Container[str]) -> Signals:
        """The same collection without the causes the case already carries.

        Applied to both halves. A signal that is already a consolidated issue
        is not a question, and it is not a suppressed question either - it
        would inflate the count with things the auditor is looking at anyway.
        """
        kept = Signals(materiality=self.materiality, turnover=self.turnover)
        kept.causes = dict(self.causes)
        kept.extend(signal for signal in self if signal.cause not in causes)
        kept.immaterial.extend(signal for signal in self.immaterial if signal.cause not in causes)
        return kept


def collect(
    *,
    observations: Iterable[Observation] = (),
    triangles: Iterable[Triangle] = (),
    raised: Iterable[Signal] = (),
    materiality: MaterialityPolicy | None = None,
    turnover: Decimal | None = None,
) -> Signals:
    """Every signal on the case, deduplicated and ordered by what to look at first.

    Deduplication is on the *cause* - the economic fact - and the first one
    wins. The order the sources are read in therefore matters and is chosen: a
    cross-document observation naming the odd source out is a stronger
    statement of the same disagreement than the reconciliation difference
    underneath it, which is in turn stronger than the rule that measured one
    side of it. So triangles are read first and the weaker statements of the
    same fact are dropped rather than shown beside it.

    That ordering was always here and did nothing, because the keys never
    collided: a rule, a bridge and a triangle about one purchase gap are three
    keys, so all three survived and an auditor read the same gap three times.
    Rule 4 - one issue per cause - stated at the layer that raises the
    questions rather than only at the layer that consolidates them.

    Materiality is applied last and only where one is given. It is the same
    test the assessment already applies to findings, and the inconsistency it
    removes is that a difference too small to be worth a finding was arriving
    as a question regardless - so the two lists on one case disagreed about
    what was worth the auditor's time. What it holds back is counted rather
    than dropped: see :class:`Signals`.
    """
    found = [*from_triangles(triangles), *from_observations(observations), *raised]
    threshold = materiality.threshold(turnover) if materiality is not None else None
    merged = _one_figure(found, floor=threshold if threshold is not None else WORTH_MATCHING)
    seen: dict[str, Signal] = {}
    for signal in merged:
        seen.setdefault(signal.grouping, signal)
    collected = Signals(sorted(seen.values(), key=_worst_first), materiality=materiality, turnover=turnover)
    collected.causes = {signal.key: signal.grouping for signal in merged}
    return collected


#: Two statements of one figure differ by no more than this. A difference
#: carried from one comparison into another arrives with the same halalas, give
#: or take the rounding of a box.
SAME_FIGURE = Decimal("1.00")

#: Below this, and where the case states no materiality, two figures agreeing
#: could be two small differences that happen to match, so nothing is merged on
#: them.
WORTH_MATCHING = Decimal("100.00")

#: Origins that put one document against another, and so can see a difference
#: something else on the case has already measured, from a second angle.
_COMPARISONS = frozenset({SignalOrigin.RECONCILIATION_DIFFERENCE, SignalOrigin.CROSS_DOCUMENT_OBSERVATION})


def same_figure(one: Decimal | None, other: Decimal | None, *, floor: Decimal = WORTH_MATCHING) -> bool:
    """Whether two amounts state one figure: to the riyal, and worth matching.

    The test :func:`_one_figure` puts to two signals, named so a stored
    question can be put to it as well. The sign is set aside, because a
    residual and the excess it measures are one figure written from opposite
    sides: receipts 18,238,428.65 above declared sales, and declared sales
    leaving -18,238,428.65 against receipts.
    """
    if one is None or other is None or abs(one) < floor or abs(other) < floor:
        return False
    return abs(abs(one) - abs(other)) <= SAME_FIGURE


def _one_figure(signals: list[Signal], *, floor: Decimal) -> list[Signal]:
    """A comparison stating a figure the case already states, under that figure's cause.

    One cause arrived as several questions because each layer that saw it named
    it for itself. Purchases dated outside the period were a flag from the rule
    that dated them, a residual on the comparison that measured them, and the
    edge of the purchases triangle between the register and the return - three
    keys and three causes for one figure, 153,913.04, give or take eleven
    halalas of a box's rounding. A residual with no output tax under it is the
    input tax residual again on the net comparison, to the riyal.

    So a comparison whose figure another signal states, to the riyal and above
    what is worth matching, takes that signal's cause. A rule's cause first,
    because a rule measured the population and the comparison is that
    population seen again; otherwise the first of the comparisons' causes in
    order, which puts an issue's before a question's and does not depend on
    which order the layers were read in - the issue raised for a residual no
    rule measured is chosen the same way, and the two have to agree for the
    question to leave with the issue. Two rules are
    never merged on a figure: each measured a population of its own, and two
    populations of equal value are a coincidence a figure cannot rule out. What
    is merged here is arithmetic - the same number - and nothing about what the
    figures mean.
    """

    def worth(signal: Signal) -> bool:
        return signal.amount is not None and abs(signal.amount) >= floor

    def same(one: Signal, other: Signal) -> bool:
        return same_figure(one.amount, other.amount, floor=floor)

    merged: list[Signal] = []
    for index, signal in enumerate(signals):
        if signal.origin in _COMPARISONS and worth(signal):
            # A rule from anywhere in the list; otherwise the same choice from
            # every comparison stating the figure, itself included, so a chain
            # of three ends under one cause rather than two.
            measured = [
                other
                for at, other in enumerate(signals)
                if at != index
                and other.origin is SignalOrigin.DETERMINISTIC_EXCEPTION
                and same(signal, other)
            ]
            peers = [other for other in signals if other.origin in _COMPARISONS and same(signal, other)]
            cause = measured[0].grouping if measured else min(peer.grouping for peer in peers)
            if cause != signal.grouping:
                signal = replace(signal, cause=cause)
        merged.append(signal)
    return merged


#: Highest first. A signal with no severity sorts below every graded one rather
#: than at the top, which is where a naive "unknown is worst" ordering puts it.
_RANK = {
    Severity.CRITICAL: 0,
    Severity.HIGH: 1,
    Severity.MEDIUM: 2,
    Severity.LOW: 3,
    Severity.INFO: 4,
}


def _worst_first(signal: Signal) -> tuple[int, Decimal, str]:
    rank = _RANK.get(signal.severity, 5) if signal.severity else 5
    # Negated so the larger amount sorts first within a severity band.
    amount = -(signal.amount or Decimal(0))
    return (rank, amount, signal.key)


__all__ = [
    "SAME_FIGURE",
    "WORTH_MATCHING",
    "same_figure",
    "Signal",
    "Signals",
    "cause_for_key",
    "collect",
    "from_observations",
    "from_triangles",
    "raised_by_auditor",
]
