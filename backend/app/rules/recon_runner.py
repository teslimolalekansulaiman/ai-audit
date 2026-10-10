"""Running the catalogue against one case, and saying what each one concluded.

The catalogue says what every reconciliation compares and what it means. This
decides, for a particular case, which of them could be drawn at all and what
each of those that could concluded.

Three questions in order, and the order is the whole design:

    is the evidence here      a comparison whose documents are not on the case
                              is not a failure. It is a comparison waiting on an
                              upload, and the auditor wants to know which upload
                              buys them what
    can the two sides be
    compared at all           the harder gate. The documents can be present and
                              the populations still not measure the same thing -
                              a bank's whole credit side against declared sales,
                              customs exports against a zero-rated box holding
                              services. Reporting a residual there manufactures
                              a finding out of an incomparability
    what do the figures say   only now, and only in tolerance terms

The second gate is the one that earns this module. Without it every case with a
bank statement would show several million unexplained against sales, every time,
and an auditor would learn to ignore the screen - which costs more than the
screen was ever worth.

Nothing here is a finding and nothing here writes to a taxpayer. An unexplained
residual opens a question; a missing capability says so and asks nobody for
anything, which the reconciliation guide is explicit about.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace

from ..domain.accounts import AccountRole, label_for
from ..domain.documents import DOCUMENT_KIND_LABELS, DocumentKind
from ..domain.money import ZERO, quantise
from ..investigation.classification import roles_for
from ..investigation.enums import (
    DatasetKind,
    ReconciliationAvailability,
    ReconciliationKind,
    ReconciliationStatus,
)
from ..investigation.questions import DEDUCTIBILITY_QUESTION_KEY, GOODS_QUESTION_KEY, RECEIPT_QUESTION_KEY
from .recon_catalogue import CATALOGUE, ROLES_CONFIRMED, Asks, Blocker, Precondition, ReconSpec, lacks
from .reconciliation import Bridge
from .registry import RuleContext
from .unsettled import Trusted, Unsettled

#: A builder takes the case and returns the two sides, or nothing where it
#: cannot. Returning nothing is not an error - it is how a builder says the
#: populations it needed were not both there.
Builder = Callable[[RuleContext], Bridge | None]

#: Every builder, by the reconciliation it draws. Registered rather than listed
#: in a tuple so the catalogue stays the single statement of what exists: a
#: kind in the catalogue with no builder is reported as unbuilt rather than
#: silently absent, which is the same property the rule spec has.
_BUILDERS: dict[ReconciliationKind, Builder] = {}


def builds(kind: ReconciliationKind) -> Callable[[Builder], Builder]:
    """Registers the builder for one reconciliation."""

    def decorator(fn: Builder) -> Builder:
        if kind in _BUILDERS:
            raise ValueError(f"Two builders registered for {kind.value}")
        _BUILDERS[kind] = fn
        return fn

    return decorator


def builder_for(kind: ReconciliationKind) -> Builder | None:
    return _BUILDERS.get(kind)


@dataclass(slots=True)
class Blocked:
    """Why one reconciliation could not run, and what would clear it."""

    blocker: Blocker
    says: str
    #: The documents that would unlock it. Empty for a mapping or a capability,
    #: because neither is bought with an upload.
    documents: tuple[DocumentKind, ...] = ()

    @property
    def can_be_requested(self) -> bool:
        """Whether asking the taxpayer for something would actually help.

        False for a capability, and the guide says why: a request sent because
        the engine is short of a feature wastes the taxpayer's time and the
        round, and arrives as a question they cannot answer.
        """
        return self.blocker is Blocker.EVIDENCE and bool(self.documents)


@dataclass(slots=True)
class Result:
    """One reconciliation, run or not, on one case."""

    spec: ReconSpec
    status: ReconciliationStatus
    bridge: Bridge | None = None
    blocked: Blocked | None = None
    #: Standing caveats about this result, beyond the catalogue's fixed text.
    notes: list[str] = field(default_factory=list)
    #: What this comparison read that nobody had settled, where it read any.
    #: The chart, ordinarily: a books comparison reads accounts by their role,
    #: and on a round told to proceed on proposals those are a model's.
    rested_on: tuple[Trusted, ...] = ()

    @property
    def kind(self) -> ReconciliationKind:
        return self.spec.kind

    @property
    def ran(self) -> bool:
        return self.status in _CONCLUDED


#: The statuses that mean figures were actually computed.
_CONCLUDED = frozenset(
    {
        ReconciliationStatus.MATCHED,
        ReconciliationStatus.EXPLAINED,
        ReconciliationStatus.UNEXPLAINED,
        ReconciliationStatus.OVERLAPPING,
    }
)


def missing_documents(ctx: RuleContext, spec: ReconSpec) -> tuple[DocumentKind, ...]:
    """Which of the documents this needs are not on the case.

    Mapped back from datasets to document kinds, because an auditor attaches a
    document and the screen has to name one. A dataset is what the engine calls
    it afterwards.
    """
    absent = set(lacks(spec, set(ctx.datasets)))
    if not absent:
        return ()
    wanted = {_DOCUMENT_FOR.get(kind) for kind in absent} - {None}
    # Ordered by the spec's own list so the sentence reads the way the
    # catalogue names them rather than in set order.
    return tuple(kind for kind in spec.unlocked_by if kind in wanted)


def _not_on_case(ctx: RuleContext, absent: tuple[DocumentKind, ...], spec: ReconSpec | None = None) -> str:
    """What is missing, with an attached file that did not read said as that.

    "Not on this case" about a document the auditor uploaded sends them looking
    for a file they already gave. What stops the comparison there is the reason
    the file did not read, and that is what they are told.

    A comparison between any two of a family is short of a second file rather
    than of each of them, and says that: "not on this case" followed by three
    listings reads as three uploads where one would do.
    """
    unread = {
        document: reason
        for dataset, reason in ctx.unreadable.items()
        if (document := _DOCUMENT_FOR.get(dataset)) is not None
    }
    short = _short_of_two(ctx, spec) if spec is not None else ""
    family = (
        {_DOCUMENT_FOR[dataset] for dataset in spec.requires_two_of if dataset in _DOCUMENT_FOR}
        if short
        else set()
    )
    never = [kind for kind in absent if kind not in unread and kind not in family]
    said = [short] if short else []
    if never:
        said.append(f"Not on this case: {', '.join(DOCUMENT_KIND_LABELS.get(k, k.value) for k in never)}.")
    for kind in absent:
        if kind in unread:
            reason = " ".join(unread[kind].split()).rstrip(".")
            said.append(
                f"{DOCUMENT_KIND_LABELS.get(kind, kind.value)} is attached but could not be read: {reason}."
            )
    return " ".join(said)


def _short_of_two(ctx: RuleContext, spec: ReconSpec) -> str:
    """Why a comparison between any two of a family cannot run, where that is why."""
    family = spec.requires_two_of
    if not family or len(family & set(ctx.datasets)) >= 2:
        return ""
    members = [document for document in spec.unlocked_by if _DATASET_OF.get(document) in family]
    held = [document for document in members if _DATASET_OF[document] in ctx.datasets]
    named = ", ".join(DOCUMENT_KIND_LABELS.get(document, document.value) for document in members)
    holding = (
        f"this case holds one, the {DOCUMENT_KIND_LABELS.get(held[0], held[0].value)}"
        if held
        else "this case holds none of them"
    )
    return f"This comparison needs any two of: {named}; {holding}."


#: Which document produces which dataset. The inverse of the ingestion map, and
#: only for the kinds a reconciliation can name.
_DOCUMENT_FOR: dict[DatasetKind, DocumentKind] = {
    DatasetKind.VAT_RETURN: DocumentKind.VAT_RETURN,
    DatasetKind.SALES_REGISTER: DocumentKind.SALES_REGISTER,
    DatasetKind.PURCHASE_REGISTER: DocumentKind.PURCHASE_REGISTER,
    DatasetKind.TRIAL_BALANCE: DocumentKind.TRIAL_BALANCE,
    DatasetKind.BANK_STATEMENT: DocumentKind.BANK_STATEMENT,
    DatasetKind.CUSTOMS_IMPORT: DocumentKind.CUSTOMS_IMPORT,
    DatasetKind.CUSTOMS_EXPORT: DocumentKind.CUSTOMS_EXPORT,
    DatasetKind.TAXPAYER_IMPORTS: DocumentKind.TAXPAYER_IMPORTS,
    DatasetKind.TAXPAYER_EXPORTS: DocumentKind.TAXPAYER_EXPORTS,
    DatasetKind.GENERAL_LEDGER: DocumentKind.GENERAL_LEDGER,
    DatasetKind.EXEMPT_PURCHASES: DocumentKind.EXEMPT_PURCHASES,
    DatasetKind.REVERSE_CHARGE_PURCHASES: DocumentKind.REVERSE_CHARGE_PURCHASES,
}
_DATASET_OF: dict[DocumentKind, DatasetKind] = {
    document: dataset for dataset, document in _DOCUMENT_FOR.items()
}


def unmet(ctx: RuleContext, spec: ReconSpec) -> Precondition | None:
    """The first precondition this case does not satisfy.

    First rather than all: an auditor clears one thing at a time, and a list of
    four blockers reads as a wall rather than as a next step.
    """
    for condition in spec.needs:
        if not _met(ctx, spec, condition):
            return condition
    return None


def _met(ctx: RuleContext, spec: ReconSpec, condition: Precondition) -> bool:
    """Whether one precondition holds on this case.

    A capability nobody has built never holds, and says so through the
    catalogue's own wording rather than through a special case here.
    """
    if condition.key == "ROLES_CONFIRMED":
        # Whether this comparison has anything of its own to sum, not whether
        # the whole chart is settled.
        #
        # It used to be the whole chart, and that made settling a hundred and
        # fourteen accounts a comparison does not read a precondition of the
        # five it does: an auditor who confirmed the revenue group got the same
        # blank screen as one who had confirmed nothing, over a property of the
        # salaries account. Which is working rule 2's other half - a check that
        # could have tested something and declined is as misleading as one that
        # passed without looking, and it fails in the direction that looks
        # careful.
        #
        # So the floor is a population rather than a finished chart. Below it
        # there is genuinely nothing to compare and the decline stands; above
        # it the comparison draws on what was confirmed and the accounts nobody
        # placed travel as a band - see ``run``.
        #
        # A finished chart holding none of them also passes, and that is not a
        # loophole. This condition is about classification being outstanding. A
        # taxpayer with no stock account has a chart that says so, and telling
        # that auditor to settle the accounts this comparison needs sends them
        # to work that does not exist - which is the same defect as the old gate
        # with the sides swapped. Past here the comparison's own precondition
        # says what is actually missing, or the builder finds no side and the
        # runner says that.
        ledger = ctx.ledger()
        if ledger is None:
            return False
        return ledger.reads_anything(*roles_for(spec.kind)) or ledger.roles_confirmed
    if condition.key == "MOVEMENT_STATED":
        ledger = ctx.ledger()
        return ledger is not None and ledger.states_both_sides
    if condition.key == "GOODS_MOVED":
        # Inferred from the books and never declared. The audit rule states
        # this comparison for goods and trading taxpayers, and there is no
        # sector on this platform to key on - inventing one would be exactly
        # the jurisdiction-below-KSA assumption the engine refuses. What the
        # books say instead is sufficient and is a fact rather than a
        # judgement: an account an auditor confirmed as inventory, credited
        # during the period, is stock that left the warehouse. No such credit
        # and there is nothing for this to count.
        ledger = ctx.ledger()
        if ledger is None:
            return False
        inventory = ledger.by_role(AccountRole.INVENTORY)
        return any((account.period_credit or ZERO) > ZERO for account in inventory)
    if condition.key == "RECEIPTS_CLASSIFIED":
        # Met once an auditor has agreed at least one reading of the credit
        # side, not once every wording is agreed. Partial coverage is not a
        # reason to report nothing: what has not been read lands on the
        # unplaced side, widens the band, and is stated - which is a more
        # useful answer than silence and a more honest one than a figure that
        # quietly assumed what the unread lines were.
        return bool(ctx.receipt_readings.get(RECEIPT_QUESTION_KEY))
    if condition.key == "GOODS_CLASSIFIED":
        # Met on the same terms as the receipts: once an auditor has agreed at
        # least one reading, not once every wording is agreed. What has not
        # been placed is reported as value the comparison could not attribute,
        # which is a more useful answer than silence and a more honest one than
        # a figure that quietly assumed what the unread lines were.
        return bool(ctx.receipt_readings.get(GOODS_QUESTION_KEY))
    if condition.key == "RESTRICTED_IDENTIFIED":
        # Met on the same terms as the receipts and the goods: once an auditor
        # has agreed at least one reading of the purchase descriptions. The
        # population it identifies is whatever those readings put under
        # Article 50, and a description nobody has read is not in it.
        return bool(ctx.receipt_readings.get(DEDUCTIBILITY_QUESTION_KEY))
    # TREATMENTS_CONFIRMED needs a semantic classification this platform does
    # not perform yet. It is declared rather than omitted so the screen can say
    # which analysis is missing, and it must never become a document request.
    #
    # The bar for one of these is that no useful test survives without it, not
    # that the comparison would be sharper with it. A fifth sat here holding
    # the export comparison on every case for a separation the return already
    # makes, and a comparison held for something it did not need reported
    # nothing at all for as long as it stood.
    return False


def _status_of(ctx: RuleContext, spec: ReconSpec, bridge: Bridge) -> tuple[ReconciliationStatus, str]:
    """Matched, explained or unexplained, with why it did not conclude.

    From the figures alone, except for the one thing the figures cannot say:
    which way a difference has to fall before it is worth a question. Most
    comparisons conclude either way and this changes nothing for them. Two do
    not, and for those an ordinary property of trading was being reported as an
    unexplained difference - a taxpayer with counter trade bills less through
    the receivables ledger than they declare, and a business selling at a
    margin declares more than its stock cost. Neither is evidence of anything,
    and both were arriving on the screen as a figure with a next step attached.

    The residual is not touched. What changes is the conclusion drawn from it,
    and the note says which direction it fell and what that direction means -
    because a difference reported without one reads as a comparison nobody
    looked at.
    """
    unexplained = bridge.unexplained
    if unexplained is None:
        return ReconciliationStatus.NOT_RUN, ""
    if spec.differs_as is not ReconciliationStatus.UNEXPLAINED:
        # A figure counting what should not exist at all - the same purchase on
        # two files - concludes on any of it. Its size says how much is at
        # stake, not whether it happened, and a tolerance would let a small one
        # read as agreement.
        return (spec.differs_as if unexplained else ReconciliationStatus.MATCHED), ""
    if ctx.tolerance.within_aggregate(unexplained):
        # Within tolerance either way. Whether anything had to be explained to
        # get there is the difference between the two: a bridge that needed an
        # import VAT item to close is a different statement from one that
        # closed on its own, and an auditor reads them differently.
        return (ReconciliationStatus.EXPLAINED if bridge.items else ReconciliationStatus.MATCHED), ""
    asks = bridge.asks or spec.asks
    ordinary = (asks is Asks.FIRST_ABOVE and unexplained < ZERO) or (
        asks is Asks.SECOND_ABOVE and unexplained > ZERO
    )
    if ordinary:
        return ReconciliationStatus.EXPLAINED, spec.other_way
    return ReconciliationStatus.UNEXPLAINED, ""


def run(ctx: RuleContext, specs: tuple[ReconSpec, ...] = CATALOGUE) -> list[Result]:
    """Every reconciliation in the catalogue, against one case.

    Everything is returned, including what could not run. A screen that shows
    only what ran cannot tell an auditor that one more upload would buy them
    three more comparisons, and that is the most actionable thing this produces
    on a thin case.

    What each comparison read that nobody had settled is recorded around the
    attempt rather than inside it. A bridge over the books reads the chart by
    the role an auditor confirmed, and on a round told to proceed on proposals
    it reads what a model proposed instead - so the figure is real, the
    comparison is worth drawing, and the difference it reports is not yet a
    difference anybody can put to a taxpayer. Cleared per comparison, because
    the sales-against-the-return bridge reads no chart at all and a caveat
    copied onto it would be a caveat on the wrong figure.
    """
    results: list[Result] = []
    for spec in specs:
        ctx.unsettled.clear()
        result = _attempt(ctx, spec)
        result.rested_on = ctx.unsettled.trusted()
        results.append(result)
    return _giving_way(results)


def _giving_way(results: list[Result]) -> list[Result]:
    """Each comparison that a wider one on the case replaces, recorded as that.

    Decided on what was drawn, after everything has been attempted, because the
    test is whether the wider comparison actually stated both of its figures on
    this case - not whether its documents are here. Where it could not, the
    narrower one is the strongest test left and stands as it was drawn.
    """
    drawn = {result.kind: result for result in results if result.ran}

    def replacing(kind: ReconciliationKind, seen: frozenset = frozenset()) -> list[ReconSpec]:
        # Followed to the comparison actually on the screen: a part replaced by
        # a part that is itself replaced names the whole, not the middle.
        spec = drawn[kind].spec
        wider = [other for other in spec.gives_way_to if other in drawn and other not in seen]
        if not wider:
            return [spec]
        return [found for other in wider for found in replacing(other, seen | {kind})]

    settled: list[Result] = []
    for result in results:
        wider = [kind for kind in result.spec.gives_way_to if kind in drawn]
        if not wider:
            settled.append(result)
            continue
        named = list(dict.fromkeys(spec.title for kind in wider for spec in replacing(kind)))
        settled.append(
            Result(
                spec=result.spec,
                status=ReconciliationStatus.NOT_RUN,
                blocked=Blocked(
                    blocker=Blocker.SUPERSEDED,
                    says=(
                        f"Not drawn on its own: {'; '.join(named)} puts the same figure against "
                        "this and the rest of what belongs beside it, and is drawn instead."
                    ),
                ),
            )
        )
    return settled


def _attempt(ctx: RuleContext, spec: ReconSpec) -> Result:
    """One comparison, run or not, and the conclusion either way.

    Every path returns a :class:`Result`; none of them is an absence. A
    comparison the catalogue declares and this phase does not execute, one
    waiting on an upload, one whose precondition is unmet and one that drew
    both figures are four different things to tell an auditor, and the status
    on what comes back is which of them it was.
    """
    if spec.availability is ReconciliationAvailability.FUTURE:
        return Result(
            spec=spec,
            status=ReconciliationStatus.NOT_RUN,
            blocked=Blocked(
                blocker=Blocker.CAPABILITY,
                says="This comparison is declared but not executed in this phase.",
            ),
        )

    absent = missing_documents(ctx, spec)
    if absent:
        return Result(
            spec=spec,
            status=ReconciliationStatus.NOT_RUN,
            blocked=Blocked(
                blocker=Blocker.EVIDENCE,
                says=_not_on_case(ctx, absent, spec),
                documents=absent,
            ),
        )

    condition = unmet(ctx, spec)
    if condition is not None:
        # The evidence is here and the comparison still cannot be drawn.
        # NOT_COMPARABLE rather than NOT_RUN, because the two ask different
        # things of the auditor: one is an upload, this is not.
        return Result(
            spec=spec,
            status=ReconciliationStatus.NOT_COMPARABLE,
            blocked=Blocked(
                blocker=condition.blocker,
                says=_held_for_roles(ctx, spec) if condition.key == ROLES_CONFIRMED.key else condition.says,
            ),
            bridge=_as_proposed(ctx, spec, condition),
        )

    builder = _BUILDERS.get(spec.kind)
    if builder is None:
        return Result(
            spec=spec,
            status=ReconciliationStatus.NOT_RUN,
            blocked=Blocked(
                blocker=Blocker.CAPABILITY,
                says="This comparison is in the catalogue and has no implementation yet.",
            ),
        )

    bridge = builder(ctx)
    if bridge is None or bridge.declared is None or bridge.reconstructed is None:
        # The documents are here and one side of the comparison is still not
        # stated - a return that leaves the box empty, a register with no
        # rows of the kind this reads. Not a difference: an absence.
        return Result(
            spec=spec,
            status=ReconciliationStatus.NOT_RUN,
            bridge=bridge,
            blocked=Blocked(
                blocker=(
                    bridge.withheld_as if bridge is not None and bridge.withheld_as else Blocker.EVIDENCE
                ),
                says=(bridge.withheld if bridge is not None and bridge.withheld else "")
                or (
                    "One side of this comparison is not stated on the documents held, so "
                    "there is nothing to put against the other."
                ),
            ),
        )

    _widen_for_unplaced_accounts(ctx, spec, bridge)

    if not _concludes(ctx, bridge):
        # The figures are here and the answer depends on lines nobody has
        # placed. Reported with the bridge attached rather than as a blank:
        # the auditor needs the exclusion chain in front of them, because
        # what it points at is the unread lines rather than the taxpayer.
        return Result(
            spec=spec,
            status=ReconciliationStatus.NOT_COMPARABLE,
            bridge=bridge,
            blocked=Blocked(
                blocker=Blocker.MAPPING,
                says=bridge.open_because
                or (
                    "The answer turns on value nobody has placed on either side of this "
                    "comparison. Settle those lines and it concludes either way."
                ),
            ),
        )

    status, note = _status_of(ctx, spec, bridge)
    return Result(spec=spec, status=status, bridge=bridge, notes=[note] if note else [])


def _held_for_roles(ctx: RuleContext, spec: ReconSpec) -> str:
    """Why a books comparison is held, naming the accounts it is waiting on.

    "No account has been classified" was true on every case it was said on and
    no help on any of them: an auditor facing a chart of nineteen accounts, or
    four hundred, was told the comparison needed some of them and not which.
    Where an account is proposed as something the comparison reads, it is
    named with the proposal - that is the click that runs the comparison.
    Where none is, the accounts still to be settled are named instead, because
    the one the comparison needs is among them or the chart has none.
    """
    ledger = ctx.ledger()
    if ledger is None or not ledger.accounts:
        return ROLES_CONFIRMED.says
    waiting = ledger.proposed_as(*roles_for(spec.kind))
    if waiting:
        them = "it" if len(waiting) == 1 else "them"
        named = _some(
            f"{account.reference}, proposed as {label_for(account.proposed)}"
            for account in waiting
            if account.proposed is not None
        )
        return (
            "No account on the trial balance has been confirmed as anything this comparison reads. "
            f"Proposed and waiting to be confirmed: {named}. Confirm or correct {them} under What each "
            f"account is for and it runs on {them}."
        )
    unsettled = ledger.awaiting_a_role
    total = len(ledger.accounts)
    counted = (
        f"{len(unsettled)} of its {total} accounts are"
        if len(unsettled) < total
        else "Its one account is"
        if total == 1
        else "Both its accounts are"
        if total == 2
        else f"All {total} of its accounts are"
    )
    return (
        "No account on the trial balance has been confirmed or proposed as anything this comparison "
        f"reads, so there is nothing to put against the other side. {counted} still to be settled: "
        f"{_some(account.reference for account in unsettled)}. Settle "
        f"{'it' if len(unsettled) == 1 else 'them'} and it runs on whatever holds what it reads."
    )


def _some(names: Iterable[str], shown: int = 4) -> str:
    """A few names and how many more, for a sentence that cannot hold four hundred."""
    listed = list(names)
    head = "; ".join(listed[:shown])
    return head if len(listed) <= shown else f"{head}; and {len(listed) - shown} more"


def _on_proposed_roles(ctx: RuleContext, spec: ReconSpec) -> Bridge | None:
    """What a held books comparison would show on the roles as proposed.

    Held stays the status and nothing here concludes: no account it reads has
    been confirmed. But the roles exist as proposals, and "this cannot run
    until the accounts are settled" beside nothing left the auditor confirming
    them blind - when what the confirmation would show is arithmetic, and
    arithmetic is ours to do. So the comparison is drawn once more on a copy
    of the chart with each proposal taken as its account's role, and every
    figure from it travels beside the held result, labelled as resting on roles
    nobody has confirmed.

    The bridge carried has neither side set. Nothing was established on the
    chart as confirmed, and a record whose figures were the proposals' would
    read, anywhere it was summed or quoted, as the comparison's own.
    """
    ledger = ctx.ledger()
    if ledger is None or ctx.on_proposals or not ledger.proposed_as(*roles_for(spec.kind)):
        return None
    builder = _BUILDERS.get(spec.kind)
    if builder is None:
        return None
    proposed = replace(
        ctx,
        datasets={**ctx.datasets, DatasetKind.TRIAL_BALANCE: ledger.on_proposals()},
        unsettled=Unsettled(),
    )
    if unmet(proposed, spec) is not None:
        return None
    drawn = builder(proposed)
    if drawn is None or drawn.declared is None or drawn.reconstructed is None:
        return None
    _widen_for_unplaced_accounts(proposed, spec, drawn)
    chart = proposed.ledger()
    taken = [account for account in chart.accounts if account.reference in proposed.unsettled.roles]
    figures: dict[str, object] = {
        "declared": str(drawn.declared),
        "reconstructed": str(drawn.reconstructed),
        "difference": str(drawn.unexplained),
        "declared_source": drawn.declared_source,
        "reconstructed_source": drawn.reconstructed_source,
        "accounts": [
            {"reference": account.reference, "role": label_for(account.role)}
            for account in taken
            if account.role is not None
        ],
        "basis": "account roles proposed and not yet confirmed by the auditor",
    }
    if drawn.uncertain:
        # Accounts nobody proposed anything for, or proposed as unclassified:
        # the proposals leave them unplaced exactly as the chart does.
        figures["unplaced"] = str(drawn.uncertain)
        figures["concludes"] = _concludes(proposed, drawn)
    held = Bridge(
        kind=spec.kind,
        label=drawn.label,
        declared=None,
        reconstructed=None,
        declared_source="",
        reconstructed_source="",
    )
    held.position["on_proposed_roles"] = figures
    return held


def _as_proposed(ctx: RuleContext, spec: ReconSpec, condition: Precondition) -> Bridge | None:
    """The comparison held for want of agreed answers, with what the proposals show.

    Held is right and stays the status: nothing an auditor agreed places the
    credit side, so nothing concludes. But the readings exist as proposals,
    and "this cannot be compared until the credits are settled" beside
    nothing at all left the auditor deciding whether to settle them blind. The
    bridge is attached only where its builder states what the proposals would
    show, and every figure in it is labelled as resting on them. The accounts
    of a trial balance are the same question asked of a chart, and are drawn
    by :func:`_on_proposed_roles`.
    """
    if condition.key == ROLES_CONFIRMED.key:
        return _on_proposed_roles(ctx, spec)
    if condition.key != "RECEIPTS_CLASSIFIED" or not ctx.proposed_readings.get(RECEIPT_QUESTION_KEY):
        return None
    builder = _BUILDERS.get(spec.kind)
    bridge = builder(ctx) if builder is not None else None
    if bridge is None or "as_proposed" not in bridge.position:
        return None
    return bridge


def _widen_for_unplaced_accounts(ctx: RuleContext, spec: ReconSpec, bridge: Bridge) -> None:
    """Carries the chart nobody has classified onto a books comparison as a band.

    A comparison over the books now runs on the accounts an auditor confirmed
    rather than waiting for all of them, and the accounts still unplaced are the
    reason that figure may not be the whole of its side. Guessing either way is
    wrong in opposite directions: left out they understate the books and
    manufacture a clean match, put in they overstate them and manufacture a
    difference. So they are carried apart, exactly as a bank narrative nobody
    could read already is, and ``_concludes`` decides whether the answer survives
    them. Where it does the comparison concludes; where it does not the figures
    are shown with the unplaced accounts named as what to settle next.

    Added to whatever the builder already put there rather than replacing it.
    Two populations can be unsettled on one comparison - the credit side of a
    bank statement and the chart it is put against - and a band that reported
    only the later one would be narrower than the truth.

    Only the comparisons that wait on the roles. The rest do not read the chart,
    so an unclassified account says nothing about them.
    """
    if ROLES_CONFIRMED not in spec.needs:
        return
    ledger = ctx.ledger()
    if ledger is None:
        return
    unplaced = ledger.unplaced_movement
    if not unplaced:
        return
    bridge.uncertain = quantise((bridge.uncertain or ZERO) + unplaced)


def _verdict(ctx: RuleContext, value) -> int:
    """Which of the three things one end of a band says: agrees, above, below."""
    if ctx.tolerance.within_aggregate(value):
        return 0
    return 1 if value > 0 else -1


def _concludes(ctx: RuleContext, bridge: Bridge) -> bool:
    """Whether both ends of the residual say the same thing.

    A bridge carrying no unsettled value has one end and always concludes. One
    that does concludes only where the unsettled value cannot change the
    answer - and the case that makes this worth writing is a residual of nil
    beside half a million nobody could place, which reads as a clean match and
    is not one.
    """
    ends = bridge.band
    if ends is None:
        return True
    return _verdict(ctx, ends[0]) == _verdict(ctx, ends[1])


def unlocks(results: list[Result]) -> dict[DocumentKind, list[Result]]:
    """Which document would unlock which comparisons.

    The most useful thing on a thin case: not "eight comparisons did not run"
    but "the purchase register buys you three of them". Only evidence blockers
    appear - a mapping and a missing capability are not bought with an upload,
    and putting them here would produce a request nobody can answer.
    """
    grouped: dict[DocumentKind, list[Result]] = {}
    for result in results:
        blocked = result.blocked
        if blocked is None or not blocked.can_be_requested:
            continue
        for document in blocked.documents:
            grouped.setdefault(document, []).append(result)
    return grouped
