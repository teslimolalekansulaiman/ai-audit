"""The two sides of each reconciliation in the catalogue.

One function per comparison, and each does exactly one thing: state what each
side of it is worth on this case, and name the reconciling items it can prove.
Nothing here decides a status, nothing here decides whether the comparison was
worth drawing at all, and nothing here reports. Those belong to the runner,
which has already established that the evidence is present and the populations
are comparable before any of this is called.

Which means a builder can be read as the arithmetic alone, and that is the
point. The judgement lives in the catalogue, where it is prose an auditor can
argue with, and the runner, where it is a gate. Here there is only the sum.

The builders for the five original bridges stay in ``reconciliation.py``, where
the rules that report them also live; they are registered from here so the
catalogue remains the one statement of what exists.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from itertools import combinations

from ..domain.accounts import AccountRole
from ..domain.money import ZERO, expected_vat, quantise, standard_rate_on
from ..domain.vat_return import INPUT_VAT_BOXES, OUTPUT_VAT_BOXES, TOTAL_COMPONENTS
from ..investigation import goods, ownership
from ..investigation.bank_accounts import normalise as normalise_account
from ..investigation.enums import DatasetKind, ExplanationCategory, ReconciliationKind
from ..investigation.questions import (
    EXCLUSION_LABELS,
    GOODS_QUESTION_KEY,
    IN_THE_TRADE,
    INTERNAL_TRANSFER,
    OUTSIDE_THE_TRADE,
    STATED_EXCLUSIONS,
)
from ..investigation.questions import RECEIPT_QUESTION_KEY as RECEIPT_QUESTION
from ..investigation.receipts import fingerprint
from . import import_matching
from .alignment import Partition, partition, quantity_key
from .import_regime import ImportRegime, import_regime
from .overlap import ON_THE_DATE_AND_AMOUNT, ON_THE_INVOICE, Overlap, Overlapping, Sighting, overlap
from .period import left_out_by_the_return
from .period import outside as period_outside
from .populations import Treatment
from .recon_catalogue import Asks, Blocker
from .recon_runner import builds
from .reconciliation import (
    Bridge,
    BridgeItem,
    dated_outside_the_period,
    input_vat_bridge,
    net_vat_bridge,
    output_vat_bridge,
    purchase_bridge,
    sales_bridge,
)
from .registry import BankView, CustomsView, LedgerAccountView, LedgerView, RegisterView, RuleContext
from .transactions import normalise

# The five that existed before the catalogue. Registered rather than rewritten.
builds(ReconciliationKind.SALES)(sales_bridge)
builds(ReconciliationKind.OUTPUT_VAT)(output_vat_bridge)
builds(ReconciliationKind.PURCHASE)(purchase_bridge)
builds(ReconciliationKind.INPUT_VAT)(input_vat_bridge)
builds(ReconciliationKind.NET_VAT)(net_vat_bridge)


def _movement(accounts: list[LedgerAccountView]) -> Decimal | None:
    """What a group of accounts moved by, credits less debits.

    On the period's own movement where the file states one, and on the
    difference between the two balances where it does not. Returns None where
    it states neither, because a group of accounts that said nothing has not
    moved by zero.

    Either shape of a stated movement answers this. The question is what the
    accounts moved by, which is the two sides netted against each other, and a
    file that wrote the netting in one column has already answered it. Only the
    comparisons below that want one side alone care which shape arrived.
    """
    if not accounts:
        return None
    stated = [a for a in accounts if a.states_movement]
    if stated:
        return quantise(sum((-a.period_movement for a in stated), ZERO))
    balanced = [
        a
        for a in accounts
        if (a.closing_debit is not None or a.closing_credit is not None)
        and (a.opening_debit is not None or a.opening_credit is not None)
    ]
    if not balanced:
        return None
    return quantise(
        sum(
            (
                ((a.closing_credit or ZERO) - (a.closing_debit or ZERO))
                - ((a.opening_credit or ZERO) - (a.opening_debit or ZERO))
                for a in balanced
            ),
            ZERO,
        )
    )


def _one_side(accounts: list[LedgerAccountView], *, debit: bool) -> Decimal | None:
    """The period's debits, or its credits, on their own.

    Read from the two movement columns and from nothing else. A change in
    balance is the two sides already netted against each other and cannot be
    separated back out - an account billed a million and settled a million
    moved by nothing - so an account stating no movement contributes nothing
    here rather than a figure inferred from its balances. A single net movement
    column is the same netting written down by the taxpayer's own system rather
    than computed here, and is no more separable, so it counts as stating
    nothing for this purpose too. Returns None where no account in the group
    stated both sides, which is the difference between a group that moved by
    zero and a group that said nothing this can use.
    """
    stated = [a for a in accounts if a.states_both_sides]
    if not stated:
        return None
    return quantise(sum(((a.period_debit if debit else a.period_credit) or ZERO for a in stated), ZERO))


def _declared_sales(vat_return: object) -> Decimal | None:
    """Every supply the return declares, before tax.

    From the total the form states where it states one, and from the boxes that
    make it up where it does not. Returns None where neither is stated, because
    a return that declared nothing and a return whose sales section was never
    filled in are not the same document.
    """
    stated = vat_return.amount("total_sales")
    if stated is not None:
        return stated
    parts = [vat_return.amount(box) for box in TOTAL_COMPONENTS["total_sales"]]
    if all(part is None for part in parts):
        return None
    return quantise(sum((part for part in parts if part is not None), ZERO))


def _declared_output_vat(vat_return: object) -> Decimal:
    """Tax on the supplies declared. Only the boxes that carry any."""
    return quantise(sum(((vat_return.vat(box) or ZERO) for box in OUTPUT_VAT_BOXES), ZERO))


def _named(*groups: list[LedgerAccountView]) -> tuple[str, ...]:
    """The accounts a comparison read, by the code and name the chart gives them.

    The file's own identifiers and nothing composed here. A taxpayer asked
    about "4 revenue accounts" has to guess which four; asked about "4100
    Domestic sales" they open their chart and look. The platform knew this at
    the point it drew the figure and reported only the count.
    """
    seen: dict[str, None] = {}
    for group in groups:
        for account in group:
            reference = (account.reference or "").strip()
            if reference:
                seen.setdefault(reference, None)
    return tuple(seen)


def _basis(ledger: LedgerView, accounts: list[LedgerAccountView]) -> str:
    """Which columns the books figure came from, and how much of the chart it saw.

    A trial balance stating the period's movement and one stating only balances
    answer a slightly different question, and an auditor reading a difference
    has to know which was available. A third shape says so too: a movement
    written as one signed column is the taxpayer's own netting, which answers
    this comparison exactly and answers the two that need a single side not at
    all.

    And how far down the chart it got. These comparisons no longer wait for
    every account to be classified - they draw on what an auditor confirmed -
    which makes the accounts still unplaced part of what the figure means rather
    than a reason there is no figure. The width they put on the answer is on the
    bridge as a band; this is the sentence that says why the band is there, in
    the same place the reader is already looking to find out where the figure
    came from. An incompleteness stated is a limitation, and the same
    incompleteness unstated is the false pass.
    """
    if any(a.states_both_sides for a in accounts):
        basis = "the period's movement, as the trial balance states it"
    elif any(a.states_movement for a in accounts):
        basis = "the period's movement, stated net of its two sides"
    else:
        basis = "the difference between opening and closing balances"
    unplaced = ledger.awaiting_a_role
    if not unplaced:
        return basis
    return (
        f"{basis}; {len(unplaced)} of {len(ledger.accounts)} account(s) on this chart are not "
        "classified and any of them could belong here"
    )


# ------------------------------------------------------------ goods at the border
@builds(ReconciliationKind.IMPORT_VAT_VS_RETURN)
def import_vat_vs_return(ctx: RuleContext) -> Bridge | None:
    """Import tax reclaimed against import tax assessed at the border."""
    vat_return, imports = ctx.vat_return(), ctx.imports()
    if vat_return is None or imports is None:
        return None
    declared = vat_return.vat("imports_vat_at_customs")
    bridge = Bridge(
        kind=ReconciliationKind.IMPORT_VAT_VS_RETURN,
        label="Import VAT paid at customs",
        declared=declared,
        reconstructed=imports.total_vat,
        declared_source="VAT return, imports subject to VAT paid at customs",
        reconstructed_source="Import register, sum of VAT stated at the border",
    )
    if "import_vat" in (imports.missing_fields or ()):
        # The register carries no VAT column at all. Its total is zero because
        # nothing stated a figure, which is not evidence that nothing was paid.
        bridge.reconstructed = None
    return bridge


@dataclass(frozen=True, slots=True)
class _Regime:
    """One import regime's declarations, and what could not be assigned to either.

    Which regime a declaration is under is read from whether the border
    collected tax on it: a figure the file states, not a judgement about what
    the goods were. A line stating nothing at all is neither - the file has not
    said - and it is counted apart rather than folded into the larger group,
    because a blank silently read as a nil would move value into the deferred
    regime and report a deduction the taxpayer never claimed.
    """

    value: Decimal
    duty: Decimal
    lines: int
    #: Declarations that state no VAT figure, so neither regime can claim them.
    unstated: int
    unstated_value: Decimal
    #: Of this regime's lines, those whose value was derived rather than stated.
    derived: int = 0


def _regimes(imports: CustomsView) -> tuple[_Regime, _Regime] | None:
    """The declarations split by whether the border collected tax.

    Returns nothing where the register carries no VAT column at all. Every line
    would then look like a deferral, which would put the whole population
    against the wrong box and report the paid box as entirely unsupported -
    a confident finding drawn from a column the export happened not to include.
    """
    if "import_vat" in (imports.missing_fields or ()):
        return None

    # Nothing collected is a deferral only where something was due. A file
    # stating the tax due as nil is saying the goods bore none, and reading
    # that as deferred would put them against the reverse-charge box. The test
    # is the one every reader of the regimes uses; see import_regime.
    paid = [line for line in imports.lines if import_regime(line) is ImportRegime.PAID]
    deferred = [line for line in imports.lines if import_regime(line) is ImportRegime.DEFERRED]
    unstated = [line for line in imports.lines if import_regime(line) is ImportRegime.UNSTATED]
    unstated_value = _sum(line.customs_value for line in unstated)

    def regime(lines: list) -> _Regime:
        return _Regime(
            value=_sum(line.customs_value for line in lines),
            duty=_sum(line.customs_duty for line in lines),
            lines=len(lines),
            unstated=len(unstated),
            unstated_value=unstated_value,
            derived=sum(1 for line in lines if getattr(line, "value_derived", False)),
        )

    return regime(paid), regime(deferred)


def _sum(values) -> Decimal:
    return quantise(sum((value or ZERO for value in values), ZERO))


def _regime_bridge(
    kind: ReconciliationKind, label: str, declared: Decimal | None, regime: _Regime, box: str
) -> Bridge:
    """One regime against the box that declares it.

    Duty is named rather than summed into the reconstructed side. The border
    assesses it on top of the value and the tax base includes it, but whether
    the taxpayer put the bare value or the assessed base in the box is a
    property of how they complete the form - and deciding that for them would
    be inventing an accounting convention. Named, it is visible and the auditor
    reads the bridge either way.
    """
    bridge = Bridge(
        kind=kind,
        label=label,
        declared=declared,
        reconstructed=regime.value,
        declared_source=f"VAT return, {box}",
        reconstructed_source=(
            f"Import register, {regime.lines} declaration line(s) on which the border "
            f"{'collected' if kind is ReconciliationKind.IMPORTS_PAID_VS_RETURN else 'collected no'} "
            f"tax, sum of the value customs assessed"
            + (
                f" - {regime.derived} of them stating no value, theirs derived from the VAT due "
                "at the standard rate"
                if regime.derived
                else ""
            )
        ),
    )
    if regime.duty:
        bridge.items.append(
            BridgeItem(
                ExplanationCategory.CLASSIFICATION,
                "Duty assessed at the border, which the tax base includes and no invoice carries",
                regime.duty,
                "Import register, duty column",
            )
        )
    return bridge


@builds(ReconciliationKind.IMPORTS_PAID_VS_RETURN)
def imports_paid_vs_return(ctx: RuleContext) -> Bridge | None:
    """Imports cleared with tax collected, against the box that declares them."""
    vat_return, imports = ctx.vat_return(), ctx.imports()
    if vat_return is None or imports is None:
        return None
    split = _regimes(imports)
    if split is None:
        return None
    paid, _ = split
    return _regime_bridge(
        ReconciliationKind.IMPORTS_PAID_VS_RETURN,
        "Imports with VAT paid at customs",
        vat_return.amount("imports_vat_at_customs"),
        paid,
        "imports subject to VAT paid at customs",
    )


@builds(ReconciliationKind.IMPORTS_DEFERRED_VS_RETURN)
def imports_deferred_vs_return(ctx: RuleContext) -> Bridge | None:
    """Imports cleared with nothing collected, against the box that declares them."""
    vat_return, imports = ctx.vat_return(), ctx.imports()
    if vat_return is None or imports is None:
        return None
    split = _regimes(imports)
    if split is None:
        return None
    _, deferred = split
    return _regime_bridge(
        ReconciliationKind.IMPORTS_DEFERRED_VS_RETURN,
        "Imports with VAT deferred to the return",
        vat_return.amount("imports_reverse_charge"),
        deferred,
        "imports subject to VAT accounted for through reverse charge",
    )


@builds(ReconciliationKind.IMPORTS_VALUE_VS_RETURN)
def imports_value_vs_return(ctx: RuleContext) -> Bridge | None:
    """Everything that crossed the border, against both import boxes together.

    Only where the regime split cannot be made. Splitting needs the VAT each
    declaration carried, and a customs extract may state only the value
    assessed - the declaration number, the goods, the weights, the value, and
    no tax at all. Both regime comparisons then decline, correctly, because
    neither can tell which of the two boxes a declaration belongs in.

    What they decline to say is that goods crossed the border. A taxpayer
    declaring nothing under either box while the customs system holds
    declarations is the plainest finding on this side, and answering it needs
    no split at all: whichever regime the goods were under, the return declares
    nothing for either. Leaving it undrawn is the half of working rule 2 that
    fails in the direction that looks careful - a check that could have tested
    something and chose not to.

    The two boxes are netted here, which the regime comparisons refuse to do.
    Their objection is that a shortfall in one would hide an excess in the
    other, and it is a good one wherever the two can be told apart. With no
    column that tells them apart there are not two figures for one to hide
    behind the other, and the choice is between this and nothing.
    """
    vat_return, imports = ctx.vat_return(), ctx.imports()
    if vat_return is None or imports is None:
        return None
    if _regimes(imports) is not None:
        # The split is available, so the two regime comparisons say this and
        # more. Drawing both would report the same difference twice.
        return None

    paid = vat_return.amount("imports_vat_at_customs")
    deferred = vat_return.amount("imports_reverse_charge")
    if paid is None and deferred is None:
        # Neither box is stated. A return that left both blank has not
        # declared nothing, and the comparison says so by not being drawn.
        return None

    bridge = Bridge(
        kind=ReconciliationKind.IMPORTS_VALUE_VS_RETURN,
        label="Imports declared, against the value customs assessed",
        declared=quantise(sum((box for box in (paid, deferred) if box is not None), ZERO)),
        reconstructed=imports.total_value,
        declared_source=(
            "VAT return, imports subject to VAT paid at customs and imports under the reverse "
            "charge, together - the register states no tax column, so the two cannot be told apart"
        ),
        reconstructed_source=(
            f"Import register, {len(imports.lines)} declaration(s), sum of the value customs assessed"
        ),
    )
    if imports.total_duty:
        bridge.items.append(
            BridgeItem(
                ExplanationCategory.CLASSIFICATION,
                "Duty assessed at the border, which the tax base includes and no invoice carries",
                imports.total_duty,
                "Import register, duty column",
            )
        )
    return bridge


@builds(ReconciliationKind.IMPORTS_VS_PURCHASES)
def imports_vs_purchases(ctx: RuleContext) -> Bridge | None:
    """Each declaration looked for among the purchases that record it; the totals only as a stand-in.

    The matching needs to know which purchases were bought from abroad, and
    that is the auditor's answer about each supplier. Until any supplier on the
    records has one, the declarations are put against the whole register as
    they always were - a total, which a register of home purchases stands above
    in the direction that is not a question - and the card says why, with what
    the proposals would show.
    """
    imports = ctx.imports()
    purchases = ctx.register(DatasetKind.PURCHASE_REGISTER)
    if imports is None or purchases is None:
        return None
    if import_matching.answered(ctx):
        return import_matching.bridge_for(ctx, imports)

    bridge = Bridge(
        kind=ReconciliationKind.IMPORTS_VS_PURCHASES,
        label="Imported goods against recorded purchases",
        declared=purchases.total_amount,
        reconstructed=imports.total_value,
        declared_source="Purchase register, sum of amounts excluding VAT",
        reconstructed_source="Import register, sum of the value customs assessed",
        sides=("Purchase register", "Import declarations"),
    )
    duty = imports.total_duty
    if duty:
        # Customs assesses a value that the supplier never invoiced. Naming it
        # is the difference between a bridge and a bare subtraction.
        bridge.items.append(
            BridgeItem(
                ExplanationCategory.CLASSIFICATION,
                "Duty assessed at the border, which no supplier invoice carries",
                -duty,
                "Import register, duty column",
            )
        )
    bridge.position["matching_held"] = import_matching.held_for(ctx, imports)
    return bridge


# --------------------------------------------------------------- the money in
#: What a line comes out under when the file establishes the account it came
#: from and the reading filed it under no exclusion of the rule's that turns on
#: that - an insurance receipt from an account established as the taxpayer's
#: own, say. Named here rather than taken from a model's wording, because this
#: group is the one the file proves and it should read the same on every case.
#:
#: Deliberately not rule 22's own words. A corroborated transfer claim comes
#: out under "Inter-account transfers", which is what the rule calls it; this
#: heading says what the file establishes without re-filing the reading under a
#: limb the reader did not choose.
_OWN_ACCOUNTS = "Movements between accounts the taxpayer holds"

#: An exclusion nobody filed under a heading.
#:
#: A wording read before the question named its exclusions, or one the reader
#: could not put under any of them. It is still not consideration for a supply,
#: so it still comes out - but it comes out under a heading that says nobody
#: chose one, rather than being folded into whichever exclusion is nearest.
_UNFILED = "Not consideration for a supply, under no stated exclusion"


@dataclass(slots=True)
class Receipts:
    """The credit side of a statement, sorted by what each line was read as.

    Three destinations and the third is the one that earns the class. A line
    read as consideration is comparable with declared sales; a line read as
    something else comes out and is named; and a line nobody could place is
    neither, because putting it on either side is a lie in a different
    direction. Carried apart, it becomes the width of a band rather than a
    silent contribution to a figure.
    """

    #: Read as money received for a supply the taxpayer made.
    comparable: Decimal = ZERO
    comparable_lines: int = 0
    #: Of that, what the reading put outside the taxpayer's trade - an asset
    #: sold, rent, interest earned. Still comparable, and still counted above;
    #: carried apart for the one question it raises on its own, which is
    #: whether any of it is a supply the return should declare as exempt.
    outside_the_trade: Decimal = ZERO
    outside_the_trade_lines: int = 0
    #: And what it placed in neither business. Comparable all the same - it
    #: was paid for a supply - but a figure for the supplies outside the trade
    #: is not established while any of this is left.
    unsorted: Decimal = ZERO
    unsorted_lines: int = 0
    #: Taken out, by the exclusion it was taken out under, and whether the rule
    #: being applied states that exclusion in its own text.
    #:
    #: The second half is what the screen was missing. Rule 22 compares
    #: deposits with declared sales "excluding inter-account transfers, owners'
    #: deposits, and financing" - three exclusions, and a deposit that is
    #: simply not payment for a supply (a refund, insurance proceeds, a grant)
    #: is none of them. Taking it out is still right and it is still a
    #: judgement the rule does not make, so it is shown as one rather than
    #: netted off silently beside the three that are.
    excluded: dict[str, tuple[Decimal, int, bool]] = field(default_factory=dict)
    #: Credits the auditor divided, each part placed on its own. Counted so
    #: the comparison can say how much of its population rests on that.
    divided_lines: int = 0
    #: Neither placed nor placeable: unread, unclear, or claiming a transfer
    #: from an account nobody has established.
    unplaced: Decimal = ZERO
    unplaced_lines: int = 0
    total: Decimal = ZERO
    lines: int = 0

    @property
    def excluded_total(self) -> Decimal:
        return quantise(sum((amount for amount, _, _ in self.excluded.values()), ZERO))

    @property
    def excluded_beyond_the_rule(self) -> Decimal:
        """What came out under no exclusion the rule states.

        The figure an auditor has to agree with rather than read past. A bridge
        that closes on the rule's own three exclusions is arithmetic; one that
        closes because a further amount was set aside as "not a supply" is a
        judgement, and the two should not arrive as one number.
        """
        return quantise(sum((amount for amount, _, stated in self.excluded.values() if not stated), ZERO))

    def take(self, group: str, amount: Decimal, *, stated: bool) -> None:
        held, count, was_stated = self.excluded.get(group, (ZERO, 0, stated))
        self.excluded[group] = (quantise(held + amount), count + 1, was_stated)


def _receipts(ctx: RuleContext, statement: BankView, question: str, *, proposed: bool = False) -> Receipts:
    """Every credit on the statement, put where its reading says.

    A line whose wording claims a movement between the taxpayer's own accounts
    is deliberately *not* excluded until something corroborates it. The
    description is the taxpayer's own word about the taxpayer's own money, and
    the account or the party it names is what would support it; without either,
    taking the line out would let anyone drop a deposit out of the comparison
    by typing "internal transfer". It goes to the unplaced side, where it
    widens the band and shows up in the question, which is where a claim
    nothing supports belongs.

    Who decides that is :mod:`app.investigation.ownership`, and asking it is
    the point. This loop used to decide for itself, and its version checked the
    account reference and nothing else - so a claim naming an account nobody
    had established stayed in the comparison, while the same claim naming
    *nothing at all* left it, because a blank reference failed the test for
    having a reference rather than for having no evidence. SAR 368,543,500 came
    out of a comparison against declared sales of SAR 2.4m on the word
    "transfer" alone, and the screen beside it said the line stayed in: the
    Readings tab already ran the real three-state test and moved such a line to
    "claimed as an inter-account transfer, with the other side not
    established". Two layers, two answers, and the guard was defeated by naming
    less.

    Only the transfer claim turns on ownership. An owner's deposit and a
    financing drawdown come from somebody who is not the taxpayer, so an
    account that is not theirs is what the exclusion predicts rather than what
    would undermine it, and demanding ownership evidence of those would hold
    every one of them.
    """
    found = Receipts()
    for line in statement.lines:
        if not line.is_deposit:
            continue
        amount = line.deposit_amount or ZERO
        found.total = quantise(found.total + amount)
        found.lines += 1

        # A line the auditor divided is placed part by part. Only where the
        # parts still add to the credit: a division that no longer describes
        # the line it was written against is not an answer about this one.
        row_id = getattr(line, "row_id", None)
        parts = ctx.line_parts.get(row_id) if row_id is not None else None
        if parts and quantise(sum((part.amount for part in parts), ZERO)) == quantise(amount):
            found.divided_lines += 1
            for part in parts:
                _place(found, ctx, part.reading, part.amount)
            continue
        read = (
            ctx.proposed_readings.get(question, {}).get(fingerprint(line.description))
            if proposed
            else ctx.reading(question, line.description)
        )
        _place(found, ctx, read, amount)
    return found


def _placed(found: Receipts) -> dict[str, str]:
    """Where the credit side went, as figures a reader sets beside the comparison."""
    excluded = quantise(sum((amount for amount, _, _ in found.excluded.values()), ZERO))
    return {
        "credits": str(found.total),
        "credit_lines": str(found.lines),
        "comparable": str(found.comparable),
        "comparable_lines": str(found.comparable_lines),
        "excluded": str(excluded),
        "excluded_lines": str(sum(count for _, count, _ in found.excluded.values())),
        "unplaced": str(found.unplaced),
        "unplaced_lines": str(found.unplaced_lines),
    }


def _as_proposed(ctx: RuleContext, statement: BankView, question: str, declared: Decimal | None) -> dict:
    """What the comparison would show on the readings as they stand, where that differs.

    On an ordinary round a check reads only what an auditor agreed, and a
    credit side nobody has settled is all unplaced - so the comparison cannot
    conclude, and says so. That is the gate and it holds here: nothing below is
    concluded from, and nothing reads it as a result. It is said beside the
    refusal because "this cannot be compared until the credits are settled"
    and "settled as proposed, the comparable credits exceed declared sales by
    eighteen million" are both true, and an auditor deciding whether to settle
    them is entitled to the second.
    """
    if ctx.on_proposals or not ctx.proposed_readings.get(question):
        return {}
    taken = ctx.receipt_readings.get(question, {})
    unconfirmed = [key for key in ctx.proposed_readings[question] if key not in taken]
    if not unconfirmed:
        return {}
    found = _receipts(ctx, statement, question, proposed=True)
    placed = _placed(found)
    if declared is not None:
        placed["comparable_less_declared"] = str(quantise(found.comparable - declared))
    placed["wordings_not_confirmed"] = str(len(unconfirmed))
    placed["basis"] = "readings proposed and not yet confirmed by the auditor"
    return placed


#: Where rule 22's comparison puts a credit: inside it, out of it under an
#: exclusion, or on neither side because what it is has not been established.
COMPARABLE = "COMPARABLE"
EXCLUDED = "EXCLUDED"
UNPLACED = "UNPLACED"


def placement(read: object | None, accounts: frozenset[str], names: frozenset[str]) -> str:
    """Which side of the comparison a reading puts its credit on.

    The one answer both the comparison and the screen that settles readings
    give, from one function. They used to answer apart, and a credit claiming
    an internal transfer from an account nobody had established read on the
    Readings tab as "out of the comparison" beside a sentence saying it was not
    excluded - while the comparison had put it on neither side.
    """
    named = (getattr(read, "account_reference", "") or "").strip() if read else ""
    established = bool(named) and normalise_account(named) in accounts
    if read is None or getattr(read, "is_unclear", False):
        return UNPLACED
    if getattr(read, "is_consideration", False):
        return UNPLACED if named and not established else COMPARABLE
    if (getattr(read, "excluded_under", "") or "").strip() == INTERNAL_TRANSFER:
        return EXCLUDED if ownership.read_against(read, accounts, names).supports_exclusion else UNPLACED
    if established:
        return EXCLUDED
    return UNPLACED if named else EXCLUDED


def _place(found: Receipts, ctx: RuleContext, read: object | None, amount: Decimal) -> None:
    """One credit, or one part of one, put where its reading says."""
    named = (getattr(read, "account_reference", "") or "").strip() if read else ""
    established = bool(named) and normalise_account(named) in ctx.taxpayer_accounts
    if placement(read, ctx.taxpayer_accounts, ctx.taxpayer_names) == UNPLACED:
        found.unplaced = quantise(found.unplaced + amount)
        found.unplaced_lines += 1
        return

    if read is None or getattr(read, "is_unclear", False):
        found.unplaced = quantise(found.unplaced + amount)
        found.unplaced_lines += 1
    elif getattr(read, "is_consideration", False):
        # An account nobody has established cuts both ways, and only one of
        # them was guarded. Taking a deposit *out* of the comparison on an
        # unverified account has always been refused - that is the branch
        # below, and it is why a claim of "internal" nothing supports stays
        # in. Putting one *into* the comparison on the same unverified
        # account was not refused, because this branch was reached first.
        #
        # A statement whose credit side said "internal transfer" and named
        # a sender account, seventy lines and SAR 368,543,500 of it, was
        # read as consideration for a supply and compared against declared
        # sales of SAR 2.4m. The reading is not wrong to be uncertain; it
        # is wrong to be certain, and the certainty rested on a fact the
        # file does not carry. Unplaced is what that is: not counted as
        # sales, not excluded from the comparison, and reported as neither
        # until somebody says whose account it is.
        if named and not established:
            found.unplaced = quantise(found.unplaced + amount)
            found.unplaced_lines += 1
        else:
            found.comparable = quantise(found.comparable + amount)
            found.comparable_lines += 1
            business = getattr(read, "engaged_limb", "") or ""
            if business == OUTSIDE_THE_TRADE:
                found.outside_the_trade = quantise(found.outside_the_trade + amount)
                found.outside_the_trade_lines += 1
            elif business != IN_THE_TRADE:
                found.unsorted = quantise(found.unsorted + amount)
                found.unsorted_lines += 1
    elif (getattr(read, "excluded_under", "") or "").strip() == INTERNAL_TRANSFER:
        # The one exclusion that is a claim about whose account the money
        # came from, so the one that has to be corroborated. Three states,
        # and only the first takes the line out.
        if ownership.read_against(read, ctx.taxpayer_accounts, ctx.taxpayer_names).supports_exclusion:
            found.take(EXCLUSION_LABELS[INTERNAL_TRANSFER], amount, stated=True)
        else:
            found.unplaced = quantise(found.unplaced + amount)
            found.unplaced_lines += 1
    elif established:
        found.take(_OWN_ACCOUNTS, amount, stated=True)
    elif named:
        found.unplaced = quantise(found.unplaced + amount)
        found.unplaced_lines += 1
    else:
        # The exclusion the reading was filed under, by name. Grouping on
        # the reason instead produced "Insurance payout", "Insurance
        # proceeds" and "Refund from insurer" as three exclusions of one
        # thing, and left nothing saying which of them rule 22 authorises.
        under = (getattr(read, "excluded_under", "") or "").strip()
        found.take(
            EXCLUSION_LABELS.get(under, _UNFILED),
            amount,
            stated=under in STATED_EXCLUSIONS,
        )


def bank_receipts(ctx: RuleContext) -> Receipts | None:
    """The statement's credit side, read the way rule 22 reads it.

    For a check that needs the same sorting without drawing a comparison. None
    where the case holds no statement, which is a different answer from a
    statement with nothing on its credit side.
    """
    statement = ctx.bank()
    if statement is None:
        return None
    return _receipts(ctx, statement, RECEIPT_QUESTION)


def _receipts_bridge(
    kind: ReconciliationKind, label: str, declared: Decimal | None, found: Receipts, source: str
) -> Bridge:
    """One side's declared figure against the credit side, exclusion by exclusion.

    Every exclusion is a named item carrying its amount and how many lines it
    came from, so an auditor reading a clean result can see what was taken out
    to reach it. That is not presentation: a comparison that closed because
    four fifths of the credit side was excluded is a statement about the
    classification rather than about the taxpayer, and the figure alone says
    the opposite.
    """
    bridge = Bridge(
        kind=kind,
        label=label,
        declared=declared,
        reconstructed=found.total,
        declared_source=source,
        reconstructed_source=(
            f"Bank statement, {found.lines} credit(s)"
            + (f", {found.divided_lines} of them divided by the auditor" if found.divided_lines else "")
        ),
        uncertain=found.unplaced or None,
        position={"receipts": _placed(found)},
    )
    # The rule's own exclusions first, then anything set aside beyond them, so
    # the order on screen is the order of how much the reader had to decide.
    for group, (amount, count, stated) in sorted(
        found.excluded.items(), key=lambda item: (not item[1][2], -item[1][0])
    ):
        bridge.items.append(
            BridgeItem(
                ExplanationCategory.CLASSIFICATION,
                f"{group} ({count} line(s))",
                -amount,
                "Bank statement, credits read as not consideration for a supply"
                if stated
                else "Bank statement, credits set aside beyond the exclusions the rule states",
            )
        )
    return bridge


@builds(ReconciliationKind.BANK_RECEIPTS_VS_RETURN)
def bank_receipts_vs_return(ctx: RuleContext) -> Bridge | None:
    """Money in, against the sales the return declares with the tax on them."""
    statement, vat_return = ctx.bank(), ctx.vat_return()
    if statement is None or vat_return is None:
        return None
    sales = _declared_sales(vat_return)
    if sales is None:
        return None
    declared = quantise(sales + _declared_output_vat(vat_return))
    bridge = _receipts_bridge(
        ReconciliationKind.BANK_RECEIPTS_VS_RETURN,
        "Customer receipts against declared sales including VAT",
        declared,
        _receipts(ctx, statement, RECEIPT_QUESTION),
        "VAT return, total sales plus the output tax on them",
    )
    if proposed := _as_proposed(ctx, statement, RECEIPT_QUESTION, declared):
        bridge.position["as_proposed"] = proposed
    return bridge


@builds(ReconciliationKind.BANK_RECEIPTS_VS_SALES)
def bank_receipts_vs_sales(ctx: RuleContext) -> Bridge | None:
    """Money in, against what the register says was sold.

    The same credit side read the same way, put against the taxpayer's own
    working paper rather than against what they filed. Money that reaches
    neither is a different finding from money that reaches the books and not
    the declaration, which is why these are two comparisons.
    """
    statement = ctx.bank()
    sales = ctx.register(DatasetKind.SALES_REGISTER)
    if statement is None or sales is None:
        return None
    declared = quantise(sales.total_amount + sales.total_vat)
    bridge = _receipts_bridge(
        ReconciliationKind.BANK_RECEIPTS_VS_SALES,
        "Customer receipts against the sales register",
        declared,
        _receipts(ctx, statement, RECEIPT_QUESTION),
        "Sales register, amounts plus the VAT charged on them",
    )
    if proposed := _as_proposed(ctx, statement, RECEIPT_QUESTION, declared):
        bridge.position["as_proposed"] = proposed
    return bridge


@builds(ReconciliationKind.EXPORTS_VS_RETURN)
def exports_vs_return(ctx: RuleContext) -> Bridge | None:
    """Customs exports against the return's export box.

    This was held on every case until now, by a precondition asking for zero-
    rated sales to be separated into exported goods and everything else. The
    return already separates them: exports are their own box, apart from
    zero-rated domestic sales, so the population this reads was never the
    undivided one the precondition described.

    What the box does hold besides goods is exported services and international
    transport, which leave no declaration behind because nothing crossed a
    border to be declared. That is narrow enough to name, and naming it is the
    difference between a comparison that bounds a question and one that
    declines to ask it. So the comparison runs, and what it can conclude is
    stated per direction in the catalogue rather than asserted here.

    Deliberately no explanatory item. The services component is real and its
    size is unknown, and an item carrying the whole residual would close the
    bridge and report a match - turning the one question this exists to raise
    into a clean screen.
    """
    vat_return, exports = ctx.vat_return(), ctx.exports()
    if vat_return is None or exports is None:
        return None
    declared = vat_return.amount("exports")
    lines = len(exports.lines)
    return Bridge(
        kind=ReconciliationKind.EXPORTS_VS_RETURN,
        label="Exports declared against exports cleared",
        declared=declared,
        reconstructed=exports.total_value,
        declared_source="VAT return, exports box",
        reconstructed_source=(
            f"Export register, {lines} declaration line(s), sum of the value customs assessed"
        ),
    )


@builds(ReconciliationKind.EXPORTS_VS_SALES)
def exports_vs_sales(ctx: RuleContext) -> Bridge | None:
    """Customs exports against the sales that carry no tax.

    The comparable population on the sales side is the lines charging no VAT.
    That is arithmetic rather than a reading of a treatment column: a line that
    charged tax is not an export whatever the file calls it, and a line that
    charged none is the population an export could be in. It is wider than
    exported goods - it holds exempt and out-of-scope supplies too - and the
    comparison is stated as a bound rather than an equality because of it.
    """
    exports = ctx.exports()
    sales = ctx.register(DatasetKind.SALES_REGISTER)
    if exports is None or sales is None:
        return None

    untaxed = [row for row in sales.rows if (row.vat_charged or ZERO) == ZERO]
    if not untaxed:
        return None
    return Bridge(
        kind=ReconciliationKind.EXPORTS_VS_SALES,
        label="Exports cleared against sales charging no tax",
        declared=quantise(sum((row.contributes(row.amount_excl_vat) or ZERO for row in untaxed), ZERO)),
        reconstructed=exports.total_value,
        declared_source=f"Sales register, {len(untaxed)} line(s) charging no VAT",
        reconstructed_source="Export register, sum of the value customs assessed",
    )


# ------------------------------------------------------------------- the books
@builds(ReconciliationKind.BOOKS_REVENUE)
def books_revenue(ctx: RuleContext) -> Bridge | None:
    """Revenue in the books against the sales and exports that should explain it."""
    ledger = ctx.ledger()
    sales = ctx.register(DatasetKind.SALES_REGISTER)
    if ledger is None or sales is None:
        return None

    revenue = ledger.by_role(AccountRole.REVENUE_TRADING, AccountRole.REVENUE_OTHER)
    booked = _movement(revenue)
    if booked is None and ledger.none_of(AccountRole.REVENUE_TRADING, AccountRole.REVENUE_OTHER):
        booked = ZERO
    if booked is None:
        return None

    bridge = Bridge(
        kind=ReconciliationKind.BOOKS_REVENUE,
        label="Revenue recorded against revenue declared",
        declared=booked,
        reconstructed=sales.total_amount,
        declared_source=(
            f"Trial balance, {len(revenue)} revenue account(s), {_basis(ledger, revenue)}"
            if revenue
            else _NONE_OF.format(what="revenue")
        ),
        references=_named(revenue),
        reconstructed_source="Sales register, sum of amounts excluding VAT",
    )
    exports = ctx.exports()
    if exports is not None and exports.total_value:
        # Exports are revenue in the books and are not in the domestic sales
        # register. Naming them is what stops the whole export population
        # reading as a revenue gap.
        bridge.items.append(
            BridgeItem(
                ExplanationCategory.CLASSIFICATION,
                "Exports, which the books record as revenue and the sales register does not carry",
                exports.total_value,
                "Export register",
            )
        )
    other = ledger.by_role(AccountRole.REVENUE_OTHER)
    other_income = _movement(other)
    if other and other_income:
        bridge.items.append(
            BridgeItem(
                ExplanationCategory.CLASSIFICATION,
                f"Other income across {len(other)} account(s), which may not be a taxable supply",
                other_income,
                "Trial balance, accounts confirmed as other income",
            )
        )
    # Revenue is booked gross of what came back and the register is net of it,
    # as the return is. The comparison against the return below named the
    # returns and this one did not, so the same chart reported the same returns
    # as explained there and as revenue the register was missing here: 283,384
    # unexplained on a case whose returns account carried 292,759 and whose
    # books, net of it, came to the return's declared sales within three
    # halalas. Same accounts, same sign, read the same way in both.
    contra = ledger.revenue_contra()
    returned = _movement(contra)
    if contra and returned:
        bridge.items.append(
            BridgeItem(
                ExplanationCategory.CREDIT_NOTE,
                f"Sales returns and discounts across {len(contra)} account(s), which the sales "
                "register is already net of",
                -returned,
                "Trial balance, accounts confirmed as sales returns and discounts",
            )
        )
    advances = ledger.by_role(AccountRole.ADVANCES_RECEIVED)
    taken = _movement(advances)
    if advances and taken:
        # Money taken before the supply sits in a liability and not in revenue,
        # while the tax point can fall on the payment - so it is billed in a
        # period the books have not recognised it in. Negative because it lands
        # on the register's side of this comparison and not on the books'. The
        # net movement rather than the credits alone, so an advance released
        # into revenue this period moves the item back the other way, which is
        # the direction that case genuinely runs in.
        bridge.items.append(
            BridgeItem(
                ExplanationCategory.TIMING,
                f"Net movement on {len(advances)} advance account(s): money taken before the supply",
                -taken,
                "Trial balance, accounts confirmed as advances received",
            )
        )
    return bridge


@builds(ReconciliationKind.BOOKS_REVENUE_VS_RETURN)
def books_revenue_vs_return(ctx: RuleContext) -> Bridge | None:
    """What the books earned, against what the return declared.

    The sibling of the comparison above, and a different question. That one
    asks whether the sales register carries everything the books recorded; this
    asks whether the *return* does. A register can be complete against the
    books and still not be what was filed, and plenty of returns are prepared
    from something other than the register.

    Three populations on the books' side, not one, and each is there because
    leaving it out understates what the return should have carried:

    **Revenue**, which is the obvious one.

    **Money taken before the supply.** The tax point can fall on the payment,
    so the return declares it; the accounts hold it as a liability until the
    supply happens, so revenue does not. A books side without it reads low
    against a return that included it, which looks like the return over-
    declaring and is the taxpayer doing it correctly.

    **Other income.** Not automatically a taxable supply and not automatically
    outside the tax either - and the account label decides neither. Included so
    the figure is on the screen next to the difference, rather than left out on
    a guess about what is in it.

    What the file could not supply is named rather than assumed to be nil. A
    case where nobody confirmed an advances account and a case where the
    taxpayer takes no advances produce the same figure, and only the first is a
    reason to look again.
    """
    ledger, vat_return = ctx.ledger(), ctx.vat_return()
    if ledger is None or vat_return is None:
        return None

    declared = _declared_sales(vat_return)
    if declared is None:
        return None

    revenue = ledger.by_role(AccountRole.REVENUE_TRADING, AccountRole.REVENUE_OTHER)
    advances = ledger.by_role(AccountRole.ADVANCES_RECEIVED)
    earned = _movement(revenue)
    taken = _movement(advances)
    if earned is None and taken is None:
        # A settled chart holding neither records neither, and a return
        # declaring sales against books that record none of them is the
        # comparison's whole point rather than a reason to skip it.
        if not ledger.none_of(
            AccountRole.REVENUE_TRADING, AccountRole.REVENUE_OTHER, AccountRole.ADVANCES_RECEIVED
        ):
            return None

    booked = quantise((earned or ZERO) + (taken or ZERO))
    other = ledger.by_role(AccountRole.REVENUE_OTHER)
    parts = [
        f"{len(revenue)} revenue account(s)" if revenue else "no revenue account confirmed",
        (
            f"{len(other)} of them confirmed as other income"
            if other
            else "none of them confirmed as other income"
        ),
        f"{len(advances)} advance account(s)" if advances else "no advance account confirmed",
    ]

    bridge = Bridge(
        kind=ReconciliationKind.BOOKS_REVENUE_VS_RETURN,
        label="Revenue, advances and other income against supplies declared",
        declared=booked,
        reconstructed=declared,
        declared_source=(
            f"Trial balance: {', '.join(parts)}, {_basis(ledger, revenue + advances)}"
            if revenue or advances
            else _NONE_OF.format(what="revenue or money taken in advance")
        ),
        references=_named(revenue, advances),
        reconstructed_source="VAT return, every supply declared before tax",
    )

    # The books carry revenue gross of what came back; the return's boxes are
    # net of it. Named rather than folded into the figure above, because a
    # sales return is a thing that happened and not an adjustment to arithmetic.
    #
    # Negated, because `_movement` answers in the convention of the accounts it
    # was written for. It returns credits less debits, which is the direction
    # revenue moves and the opposite of the direction returns move, so a contra
    # group comes back negative - and an item carrying that sign is subtracted
    # from a difference it was meant to close, doubling it. On a real case the
    # books stood 292,759.46 above the return, sales returns of 290,686.49
    # accounted for all but about two thousand of it, and the screen reported
    # 583,445.95 unexplained: the two added rather than cancelling. The same
    # figure is already added back the right way round in the inventory
    # comparison below, which is how one reconciling item came to carry two
    # signs in one pack.
    #
    # The revenue side of the returns only. Read as the whole contra family it
    # took in the entry returning the goods to stock at cost as well, and
    # 2,072.97 stayed unexplained that was that entry and nothing else.
    contra = ledger.revenue_contra()
    returned = _movement(contra)
    if contra and returned:
        bridge.items.append(
            BridgeItem(
                ExplanationCategory.CREDIT_NOTE,
                f"Sales returns and discounts across {len(contra)} account(s), which the return's "
                "boxes are already net of",
                -returned,
                "Trial balance, accounts confirmed as sales returns and discounts",
            )
        )
    return bridge


def _vat_books_bridge(
    ctx: RuleContext,
    *,
    kind: ReconciliationKind,
    label: str,
    roles: tuple[AccountRole, ...],
    boxes: tuple[str, ...],
    declared_source: str,
    noun: str,
    raised_by_debit: bool,
) -> Bridge | None:
    """One VAT control account group against the return boxes it should carry.

    Shared because the three of them differ in nothing but which accounts and
    which boxes - and writing them out three times would be three behaviours
    drifting apart.

    Read on the side that raises the tax, not on the net movement. A control
    account is routinely swept to the settlement account at period end, and one
    that is leaves equal debits and credits behind: 29,162.25 raised and
    29,162.25 cleared nets to nothing, so the comparison reported the books as
    carrying no output tax at all and the whole declared figure as unexplained.
    It did that on every case keeping its control accounts that way, and the
    difference it was there to find - 1,244.85 between the books and the return
    on the file this was written from - was inside the figure it discarded.

    The raising side is the credit on an output account and the debit on an
    input one, which is where the tax arrives before anything is done with it.
    It is not a perfect measure: the opposite side may hold reversals as well as
    sweeps, and no column on a trial balance says which. The net is no measure
    at all once the account is swept, and between a figure that is right unless
    the period carried reversals and a figure that is zero whenever the books
    are tidy, this takes the first and says which side it read.

    Where the file states no movement columns the sides cannot be separated -
    a balance is the netting already done - and the net is what the file
    supports. It is used there, and the basis says so.
    """
    ledger, vat_return = ctx.ledger(), ctx.vat_return()
    if ledger is None or vat_return is None:
        return None

    accounts = ledger.by_role(*roles)
    raised = _one_side(accounts, debit=raised_by_debit)
    booked = raised if raised is not None else _movement(accounts)
    absent = booked is None and ledger.none_of(*roles)
    if absent:
        booked = ZERO
    if booked is None:
        return None

    stated = [vat_return.vat(box) for box in boxes]
    if all(value is None for value in stated):
        return None

    side = (
        f"{'debits' if raised_by_debit else 'credits'} for the period, the side the tax is raised on"
        if raised is not None
        else "the movement net of what was cleared, the only basis the file states"
    )
    return Bridge(
        kind=kind,
        label=label,
        declared=quantise(sum((value for value in stated if value is not None), ZERO)),
        reconstructed=abs(booked),
        declared_source=declared_source,
        reconstructed_source=(
            _NONE_OF.format(what=f"an {noun} account" if noun[0] in "aeiou" else f"a {noun} account")
            if absent
            else f"Trial balance, {len(accounts)} {noun} account(s), {side}; {_basis(ledger, accounts)}"
        ),
        references=_named(accounts),
    )


#: Where a books figure is nil because the chart holds no such account. Said in
#: full, because "Trial balance, 0 revenue account(s)" reads as a figure the
#: engine failed to find rather than one the books state.
_NONE_OF = (
    "Trial balance: no account on it is {what}, and every account on it has been confirmed - "
    "so the books record none"
)


@builds(ReconciliationKind.BOOKS_OUTPUT_VAT)
def books_output_vat(ctx: RuleContext) -> Bridge | None:
    return _vat_books_bridge(
        ctx,
        kind=ReconciliationKind.BOOKS_OUTPUT_VAT,
        label="Output tax in the books against the return",
        roles=(AccountRole.VAT_OUTPUT,),
        boxes=("standard_rated_sales", "citizen_healthcare_education"),
        declared_source="VAT return, output VAT boxes",
        noun="output VAT control",
        # A liability: the tax arrives as a credit.
        raised_by_debit=False,
    )


@builds(ReconciliationKind.BOOKS_INPUT_VAT)
def books_input_vat(ctx: RuleContext) -> Bridge | None:
    return _vat_books_bridge(
        ctx,
        kind=ReconciliationKind.BOOKS_INPUT_VAT,
        label="Input tax in the books against the return",
        roles=(AccountRole.VAT_INPUT,),
        boxes=("standard_rated_purchases", "imports_vat_at_customs", "imports_reverse_charge"),
        declared_source="VAT return, input VAT boxes",
        noun="input VAT control",
        # Recoverable from the authority: the tax arrives as a debit.
        raised_by_debit=True,
    )


@builds(ReconciliationKind.BOOKS_NET_VAT)
def books_net_vat(ctx: RuleContext) -> Bridge | None:
    """The net position the books carry, against the net the return declares.

    Written out rather than sharing the control-account helper, for two reasons
    that both matter only here.

    **Two bases, and the stronger one first.** Where the books keep a net VAT
    account, the movement on it is the position the taxpayer stated. Where they
    do not - and many charts do not, because the net is worked out at period end
    rather than posted anywhere - it is the output control less the input
    control, which is the same figure arrived at the way the books arrive at it.
    Declining because the first is absent would have declined on a charting
    convention. Which basis was used is said, because they are not equally
    strong evidence: one is the taxpayer's own statement of the figure and the
    other is this comparison assembling it.

    **The sign is information here and nowhere else.** Output tax and input tax
    are magnitudes put against boxes that state magnitudes. The net is a
    direction: positive is owed to the authority and negative is reclaimable,
    on the return and in the books alike. Taking its magnitude would report a
    taxpayer reclaiming a million as differing from the books by two million.

    **Adjustments are a third term, and only on the assembled basis.** The
    audit rule constructs the books' net as the output tax less the input tax
    less the adjustments, and an account holding credit notes, bad debt relief
    or a prior-period correction is a real component of that. Where this
    assembles the net from the two controls, it assembles all three: they are
    three accounts, and the movement on one is not the movement on another.

    Where the taxpayer keeps a net VAT account, it is not subtracted, because
    whether an adjustment was posted through that account is something its own
    postings decide and a trial balance does not say - and subtracting a figure
    that is already inside it would manufacture exactly the difference this
    comparison exists to find. What happens instead is that the adjustment
    accounts are named, with their movement, beside the figure. An auditor
    reading a difference then has the number that might explain it, without
    this engine having decided a charting convention on their behalf.
    """
    ledger, vat_return = ctx.ledger(), ctx.vat_return()
    if ledger is None or vat_return is None:
        return None

    declared = vat_return.vat("net_vat_due")
    if declared is None:
        return None

    corrected = ledger.by_role(AccountRole.VAT_ADJUSTMENTS)
    adjustments = _movement(corrected)

    stated = ledger.by_role(AccountRole.VAT_PAYABLE, AccountRole.VAT_RECEIVABLE)
    booked = _movement(stated)
    if booked is not None:
        named = _named(stated, corrected)
        source = (
            f"Trial balance, {len(stated)} VAT payable or receivable account(s), {_basis(ledger, stated)}"
        )
        if adjustments is not None:
            source += (
                f". {len(corrected)} adjustment account(s) moved by SAR {abs(adjustments):,}, not "
                "taken off this figure: whether they were posted through the net account is a "
                "question for the ledger and not for a trial balance"
            )
    else:
        charged = ledger.by_role(AccountRole.VAT_OUTPUT)
        deducted = ledger.by_role(AccountRole.VAT_INPUT)
        output, inputs = _movement(charged), _movement(deducted)
        if output is None and inputs is None:
            return None
        named = _named(charged, deducted, corrected)
        # Assembled from both controls or not at all. Case 8's chart had an
        # input control and nothing identified as output tax, and the net was
        # drawn from the input side alone: every riyal of output tax the return
        # declared became a difference, read as the taxpayer declaring more
        # than their books carry. An account nobody has placed is not an
        # account the books lack - only a settled chart says that, and then the
        # missing side is nil and said to be.
        unstated = [
            noun
            for noun, moved, role in (
                ("output VAT", output, AccountRole.VAT_OUTPUT),
                ("input VAT", inputs, AccountRole.VAT_INPUT),
            )
            if moved is None and not ledger.none_of(role)
        ]
        if unstated:
            return Bridge(
                kind=ReconciliationKind.BOOKS_NET_VAT,
                label="The net VAT position in the books against the return",
                declared=declared,
                reconstructed=None,
                declared_source="VAT return, net VAT due or reclaimable",
                reconstructed_source="",
                references=named,
                withheld=(
                    "The books keep no net VAT account, so their net position is the output VAT "
                    "control set against the input VAT control - and no "
                    f"{' or '.join(unstated)} account is identified on this trial balance. Drawn "
                    "from one side, the net would report the whole of the other as a difference. "
                    "Settle what each account on the trial balance is for: if none of them is "
                    f"{' or '.join(unstated)}, the books record none and this is drawn on that basis."
                ),
                withheld_as=Blocker.MAPPING,
            )
        # Credits less debits, from _movement, on all three. Output stands in
        # credit so it arrives positive and input stands in debit so it arrives
        # negative, which makes the net their sum rather than their difference.
        # An adjustment reducing the tax stands in debit and arrives negative
        # too, so it is added for the same reason and reduces the net.
        booked = quantise((output or ZERO) + (inputs or ZERO) + (adjustments or ZERO))
        third = (
            f"{len(corrected)} adjustment account(s)"
            if adjustments is not None
            else "no adjustment account confirmed"
        )
        # A side that is nil because the settled chart holds no such account
        # is said in those words, not counted as "0 ... account(s)".
        nil = [noun for noun, moved in (("output", output), ("input", inputs)) if moved is None]
        controls = (
            f"{len(charged)} output and {len(deducted)} input control account(s) set against each other"
            if not nil
            else (
                f"{len(charged or deducted)} {'input' if nil == ['output'] else 'output'} control "
                f"account(s) and no {nil[0]} VAT account - every account on it has been confirmed, "
                "so the books record none"
            )
        )
        source = (
            f"Trial balance, no net VAT account: {controls}, less {third}, "
            f"{_basis(ledger, charged + deducted + corrected)}"
        )

    return Bridge(
        kind=ReconciliationKind.BOOKS_NET_VAT,
        label="The net VAT position in the books against the return",
        declared=declared,
        reconstructed=booked,
        declared_source="VAT return, net VAT due or reclaimable",
        reconstructed_source=source,
        references=named,
    )


@builds(ReconciliationKind.BOOKS_FIXED_ASSETS)
def books_fixed_assets(ctx: RuleContext) -> Bridge | None:
    """Capital goods imported against what the books added to fixed assets.

    Declared in the catalogue since it was written and never once run: it is
    gated on `GOODS_CLASSIFIED`, and until the goods question existed that
    precondition returned False on every case. The gate was right. Machinery,
    raw materials and stock arrive through the same column of the same file,
    and a comparison that put *all* imports against fixed assets would report
    a manufacturer's entire raw-material spend as assets nobody capitalised.

    So the question is asked of the declarations first - what were these goods -
    and only the lines an auditor has agreed are capital equipment reach this.

    The direction that matters is one way. Assets bought at home are additions
    with no import behind them, so additions above the imports are ordinary and
    named as such; imports of capital equipment *above* what the books
    capitalised are the case worth asking about, because the tax was recovered
    on something the books did not record as an asset.
    """
    ledger, imports = ctx.ledger(), ctx.imports()
    if ledger is None or imports is None:
        return None

    assets = ledger.by_role(AccountRole.FIXED_ASSETS)
    additions = _one_side(assets, debit=True)
    if additions is None:
        return None

    capital, unplaced = ZERO, ZERO
    for line in imports.lines:
        value = line.customs_value or ZERO
        if not value:
            continue
        read = ctx.reading(GOODS_QUESTION_KEY, line.description)
        placed = getattr(read, "engaged_under", "") if read is not None else ""
        if placed == goods.CAPITAL_EQUIPMENT:
            capital += value
        elif read is None or getattr(read, "is_unclear", True):
            unplaced += value

    bridge = Bridge(
        kind=ReconciliationKind.BOOKS_FIXED_ASSETS,
        label="Capital goods imported against additions to fixed assets",
        declared=quantise(capital),
        reconstructed=quantise(additions),
        declared_source=(
            "Import declarations whose goods an auditor confirmed as capital equipment, at the "
            "value customs assessed"
        ),
        reconstructed_source=(f"Trial balance, {len(assets)} fixed asset account(s), debits for the period"),
        references=_named(assets),
    )
    if unplaced:
        # Rule 2 of this codebase, on the face of the comparison. Value whose
        # kind nobody has agreed is not capital and is not *not* capital, and a
        # difference read without knowing how much of the population was never
        # placed is a difference read against a number that could still move.
        bridge.items.append(
            BridgeItem(
                ExplanationCategory.CLASSIFICATION,
                "Imported value whose kind has not been settled, which could still fall either side",
                -quantise(unplaced),
                "Import declarations, goods not yet classified or read as unclear",
            )
        )
    return bridge


@builds(ReconciliationKind.BOOKS_INVENTORY)
def books_inventory(ctx: RuleContext) -> Bridge | None:
    """Purchases plus the stock movement against what the books charged to cost.

    The taxpayer's likeliest explanation for heavy purchases and light sales,
    tested rather than assumed: goods bought either sold, were consumed, are
    still on the shelf, or went into production - and a build that reconciles
    closes the question.

    Three places, not two. Stock and work in progress are both purchases that
    have not reached cost of sales, they are different accounts, and a
    manufacturer holds most of it in the second. The catalogue has listed
    "goods in production or work in progress" among what this explains since it
    was written; until now the bridge named only the stock, so a taxpayer
    building work in progress had that whole movement land in the unexplained
    residual - and the explanation they would have given was the one the
    comparison had left out.
    """
    ledger = ctx.ledger()
    purchases = ctx.register(DatasetKind.PURCHASE_REGISTER)
    if ledger is None or purchases is None:
        return None

    cost = ledger.by_role(AccountRole.COST_OF_SALES)
    charged = _movement(cost)
    if charged is None:
        return None

    inventory = ledger.by_role(AccountRole.INVENTORY)
    # Stock credits when it leaves, so a build is a debit and _movement returns
    # it negative. The sign is turned here rather than in _movement, which owes
    # the same answer to every caller.
    built = _movement(inventory)
    bridge = Bridge(
        kind=ReconciliationKind.BOOKS_INVENTORY,
        label="Purchases and stock movement against cost of sales",
        declared=abs(charged),
        reconstructed=purchases.total_amount,
        declared_source=(f"Trial balance, {len(cost)} cost of sales account(s), {_basis(ledger, cost)}"),
        references=_named(cost),
        reconstructed_source="Purchase register, sum of amounts excluding VAT",
    )
    if inventory and built:
        bridge.items.append(
            BridgeItem(
                ExplanationCategory.TIMING,
                f"Movement on {len(inventory)} inventory account(s): stock bought and not yet sold",
                built,
                "Trial balance, accounts confirmed as inventory",
            )
        )
    progress = ledger.by_role(AccountRole.WORK_IN_PROGRESS)
    building = _movement(progress)
    if progress and building:
        # The third place a purchase can be sitting, and the catalogue has
        # always said this comparison explains it. Goods that went into
        # production are no longer stock and are not yet a cost of sale, so a
        # manufacturer building work in progress reads as a purchases gap for
        # as long as this is not named - and the taxpayer's true explanation is
        # the one the comparison would be missing.
        #
        # Same sign as inventory: a build debits the account and `_movement`
        # returns credits less debits, so it arrives negative and lands on the
        # purchases side, which is where the money went.
        bridge.items.append(
            BridgeItem(
                ExplanationCategory.TIMING,
                f"Movement on {len(progress)} work in progress account(s): bought and gone into "
                "production, neither still stock nor yet a cost of sale",
                building,
                "Trial balance, accounts confirmed as work in progress",
            )
        )
    # Last, so it is tested against what the stock and production leave open.
    # A register exported with the months before the period carries purchases
    # the books charged to cost in those months, and without this they read as
    # stock the period never bought.
    dated_outside_the_period(
        ctx, purchases, bridge, field="amount_excl_vat", against="the books' movement for the period"
    )
    return bridge


@builds(ReconciliationKind.BOOKS_RECEIVABLES)
def books_receivables(ctx: RuleContext) -> Bridge | None:
    """What customers were billed in the period, against what the return declares.

    The debits alone, never the net movement: a receivable rises by what was
    invoiced and falls by what was collected, and collections say nothing about
    what was declared. The runner has already established the file states its
    movement columns, so this reads them without a fallback - there is no
    honest one, because the two sides are indistinguishable inside a balance.

    Gross on both sides. A receivable is debited with the invoice total, tax
    included, so the return side is its sales plus the output tax on them. That
    holds however the supplies are rated: a zero rated one contributes its net
    to the sales and nothing to the tax, which is what the receivable was
    debited with.

    Which is the whole reason the export receivables are taken out of the
    residual where the file separates them. Both sides stay whole - every
    receivable, every supply, all of the tax - because removing a population
    from a comparison loses whatever it had to say. What the export half gets is
    an explanation of its own: the debits on the export accounts against the
    exports the return declares, two figures neither of which carries tax. Where
    those agree the item is nothing and the difference was always the domestic
    one; where they do not, the part that is theirs leaves the residual and is
    named, so what is left is the receivables that could have carried tax
    against the supplies that bore it.

    Without that, a chart whose only billed customers were abroad put the whole
    of the output tax opposite receivables that could not have held any, and the
    tax read as a difference nobody could explain. Where the file makes no such
    distinction, or the return states no exports, the gross comparison is what
    the file supports and is what runs.
    """
    ledger, vat_return = ctx.ledger(), ctx.vat_return()
    if ledger is None or vat_return is None:
        return None

    receivables = ledger.by_role(AccountRole.RECEIVABLES)
    billed = _one_side(receivables, debit=True)
    if billed is None:
        return None

    net = _declared_sales(vat_return)
    if net is None:
        return None

    bridge = Bridge(
        kind=ReconciliationKind.BOOKS_RECEIVABLES,
        label="Customers billed against supplies declared",
        declared=billed,
        reconstructed=quantise(net + _declared_output_vat(vat_return)),
        declared_source=(f"Trial balance, {len(receivables)} receivable account(s), debits for the period"),
        reconstructed_source="VAT return, total sales with the output tax on them",
        references=_named(receivables),
    )

    exports = vat_return.amount("exports")
    abroad = [a for a in receivables if a.role is AccountRole.RECEIVABLES_EXPORT]
    billed_abroad = _one_side(abroad, debit=True)
    if exports is not None and billed_abroad is not None and billed_abroad != exports:
        bridge.items.append(
            BridgeItem(
                ExplanationCategory.CLASSIFICATION,
                f"Exports: {len(abroad)} account(s) billed customers abroad, against the exports "
                "the return declares. Neither figure carries tax, so this part of the difference "
                "is not about the output tax and is taken out of what is",
                quantise(billed_abroad - exports),
                "Trial balance, accounts confirmed as export receivables, against the return's exports",
            )
        )
    return bridge


@builds(ReconciliationKind.BOOKS_INVENTORY_VS_SALES)
def books_inventory_vs_sales(ctx: RuleContext) -> Bridge | None:
    """Stock that left against supplies declared: a bound, not an equality.

    Inventory is credited when goods go out, so the period's credits count what
    left the warehouse - at cost, which is what makes this a bound. A business
    selling at a margin declares more than its stock cost, so the gap between
    the two sides is that margin and it is named as such. What the comparison
    actually tests is the other direction: stock released above everything the
    return declares is stock that went out with no supply behind it.

    Two things are put on the same basis first. Goods coming back debit stock
    rather than reversing the credit, so the credits are gross of returns while
    the return's boxes are net of them - and sales returns are added back so
    the two sides count the same movements.

    Raw materials are left out where the file separates them, because crediting
    them is not the movement this tests. Materials leaving a raw materials
    account go into production; goods leaving a finished goods account go out of
    the door, and only the second is a release a supply is expected to stand
    behind. Counting both put this 23% above what left the warehouse on the
    first real manufacturer's chart it was run against, and 23% of a cost of
    sales is the size of a finding. A chart that holds its stock in one account
    is read whole, because there the distinction is one the file never made.

    And where the chart confirms its cost of sales, that is the second measure
    of the same release, and the smaller of the two is the bound. A finished
    goods account also carries stock moving within itself and between the
    stock accounts - credited out of one warehouse and debited into another -
    and a trial balance states only the period's totals, so nothing on it can
    separate that from goods leaving. The cost of sales carries only what the
    books charge as sold. On a manufacturer's chart the finished goods account
    was credited 4,199,628.18 against a cost of sales of 1,578,885.57, and
    drawn on the credits this reported 2,186,006.77 of stock released with no
    supply behind it: a claim wider than anything tested. Each measure can
    overstate the release in its own way and neither can understate it, so the
    comparison is drawn on the smaller and the other is named beside it, where
    an auditor can see the gap between them without it being called a finding.
    """
    ledger, vat_return = ctx.ledger(), ctx.vat_return()
    if ledger is None or vat_return is None:
        return None

    held = ledger.by_role(AccountRole.INVENTORY)
    raw = [a for a in held if a.role is AccountRole.INVENTORY_RAW_MATERIALS]
    inventory = [a for a in held if a.role is not AccountRole.INVENTORY_RAW_MATERIALS]
    released = _one_side(inventory, debit=False)
    if released is None:
        return None

    declared = _declared_sales(vat_return)
    if declared is None:
        return None

    aside = f", {len(raw)} raw materials account(s) left out as movement into production" if raw else ""
    source = f"Trial balance, {len(inventory)} inventory account(s), credits for the period{aside}"
    references = _named(inventory)

    costs = ledger.by_role(AccountRole.COST_OF_SALES)
    charged = _one_side(costs, debit=True)
    if (
        charged is not None
        and charged > ZERO
        and charged < released
        and not ctx.tolerance.within_aggregate(released - charged)
    ):
        source = (
            f"Trial balance, {len(costs)} cost of sales account(s), debits for the period - the "
            f"smaller of two measures of the stock released. The {len(inventory)} inventory "
            f"account(s) were credited {released:,.2f}{aside}, {quantise(released - charged):,.2f} more "
            "than the books charge to cost of sales; a trial balance cannot say whether that is "
            "stock moving within or between the stock accounts or stock released other than by a sale"
        )
        references = _named(costs, inventory)
        released = charged

    bridge = Bridge(
        kind=ReconciliationKind.BOOKS_INVENTORY_VS_SALES,
        label="Stock released against supplies declared",
        declared=released,
        reconstructed=declared,
        declared_source=source,
        reconstructed_source="VAT return, total sales",
        references=references,
    )

    contra = ledger.by_role(AccountRole.REVENUE_CONTRA)
    returned = _one_side(contra, debit=True) or ZERO
    if returned:
        bridge.items.append(
            BridgeItem(
                ExplanationCategory.CREDIT_NOTE,
                f"Sales returns across {len(contra)} account(s), added back so both sides count "
                "the goods that went out",
                returned,
                "Trial balance, accounts confirmed as sales returns and discounts",
            )
        )

    comparable = quantise(declared + returned)
    margin = quantise(comparable - released)
    if margin > ZERO:
        share = f", {(margin / comparable * 100):.1f}% of the supplies declared" if comparable else ""
        bridge.items.append(
            BridgeItem(
                ExplanationCategory.CLASSIFICATION,
                f"Gross margin between stock at cost and supplies at selling price{share}",
                -margin,
                "Derived: the supplies declared, less the cost of the stock released for them",
            )
        )
    return bridge


@builds(ReconciliationKind.BOOKS_OTHER_INCOME)
def books_other_income(ctx: RuleContext) -> Bridge | None:
    """Other income in the books, put beside the return's non-standard supplies.

    One-sided by nature: what this produces is the size of a population whose
    treatment nobody has established, which is exactly what makes it worth
    seeing beside a revenue residual of about the same size.
    """
    ledger, vat_return = ctx.ledger(), ctx.vat_return()
    if ledger is None or vat_return is None:
        return None

    other = ledger.by_role(AccountRole.REVENUE_OTHER)
    booked = _movement(other)
    if booked is None:
        return None

    exempt = vat_return.amount("exempt_sales") or ZERO
    zero_rated = vat_return.amount("zero_rated_domestic_sales") or ZERO
    return Bridge(
        kind=ReconciliationKind.BOOKS_OTHER_INCOME,
        label="Other income against supplies declared at no tax",
        declared=abs(booked),
        reconstructed=quantise(exempt + zero_rated),
        declared_source=(f"Trial balance, {len(other)} other income account(s), {_basis(ledger, other)}"),
        references=_named(other),
        reconstructed_source="VAT return, zero-rated and exempt sales",
    )


# ------------------------------------------- populations a register singles out
@builds(ReconciliationKind.OUT_OF_PERIOD_PURCHASES)
def out_of_period_purchases(ctx: RuleContext) -> Bridge | None:
    """Tax claimed on invoices dated outside the period under audit.

    Deterministic throughout: a date is either inside the period or it is not,
    and that is the whole of what this measures. Whether a later deduction was
    permitted is the law's question and not this one's.
    """
    purchases = ctx.register(DatasetKind.PURCHASE_REGISTER)
    if purchases is None or ctx.period_from is None or ctx.period_to is None:
        return None

    dated = [row for row in purchases.rows if row.invoice_date is not None]
    if not dated:
        return None
    # The answer DATA-011 gives, for the reason it gives it. Against a period
    # no document on the case falls in, every line is dated outside it, and
    # this card put the register's whole input tax on the screen as a figure
    # nothing explained - a property of how the case was opened, reported as
    # one of the taxpayer's.
    stray = period_outside(ctx)
    if stray:
        return Bridge(
            kind=ReconciliationKind.OUT_OF_PERIOD_PURCHASES,
            label="Input tax on invoices dated outside the period",
            declared=None,
            reconstructed=None,
            declared_source="",
            reconstructed_source="",
            withheld=f"Dates are not judged against the case period here. {stray}",
            withheld_as=Blocker.MAPPING,
        )
    outside = [row for row in dated if not (ctx.period_from <= row.invoice_date <= ctx.period_to)]
    bridge = Bridge(
        kind=ReconciliationKind.OUT_OF_PERIOD_PURCHASES,
        label="Input tax on invoices dated outside the period",
        declared=quantise(sum((row.vat_charged or ZERO for row in outside), ZERO)),
        reconstructed=ZERO,
        declared_source=(
            f"Purchase register, {len(outside)} of {len(dated)} line(s) dated outside "
            f"{ctx.period_from.isoformat()} to {ctx.period_to.isoformat()}"
        ),
        reconstructed_source="Nothing on the return identifies tax claimed late",
    )
    # This card measures tax *claimed* late, and assumed every line it found
    # was claimed. Where the return's input tax is the register's less exactly
    # these lines, none of it was: the comparison of the two explains its
    # difference by them on this same screen, and this card went on reporting
    # their whole tax as unexplained beside it. Named as the reason it is
    # explained, so the figure stays visible and the period check stays the
    # question of which return they belong to.
    vat_return = ctx.vat_return()
    if vat_return is not None and outside:
        stated = [figure for figure in (vat_return.vat(box) for box in INPUT_VAT_BOXES) if figure is not None]
        late = sum((row.contributes(row.vat_charged) or ZERO for row in outside), ZERO)
        if (
            stated
            and late
            and left_out_by_the_return(
                ctx,
                declared=sum(stated, ZERO),
                whole=sum((row.contributes(row.vat_charged) or ZERO for row in purchases.rows), ZERO),
                outside_the_period=late,
            )
        ):
            bridge.items.append(
                BridgeItem(
                    ExplanationCategory.TIMING,
                    "The return's input tax agrees with the register's lines inside the period, so "
                    "it does not claim the tax on these",
                    bridge.declared,
                    "VAT return, input tax boxes, against the purchase register with and without these lines",
                )
            )
    return bridge


@builds(ReconciliationKind.CREDIT_NOTES_VS_SALES)
def credit_notes_vs_sales(ctx: RuleContext) -> Bridge | None:
    """Credit notes against the invoices they adjust.

    A note is identified by referencing an earlier document, never by its sign:
    both conventions for writing one are in use, and a register that writes them
    positive would otherwise show none at all.
    """
    sales = ctx.register(DatasetKind.SALES_REGISTER)
    if sales is None:
        return None

    notes = [row for row in sales.rows if row.is_credit_note]
    if not notes:
        return None

    invoices = {
        (row.invoice_number or "").strip().upper()
        for row in sales.rows
        if not row.is_credit_note and (row.invoice_number or "").strip()
    }
    orphaned = [row for row in notes if (row.original_invoice_number or "").strip().upper() not in invoices]
    return Bridge(
        kind=ReconciliationKind.CREDIT_NOTES_VS_SALES,
        label="Credit notes against the invoices they adjust",
        declared=quantise(sum((abs(row.amount_excl_vat or ZERO) for row in notes), ZERO)),
        reconstructed=quantise(
            sum(
                (abs(row.amount_excl_vat or ZERO) for row in notes if row not in orphaned),
                ZERO,
            )
        ),
        declared_source=f"Sales register, {len(notes)} credit note(s)",
        reconstructed_source=(
            f"{len(notes) - len(orphaned)} of them naming an invoice that is also on this register"
        ),
    )


# ------------------------------------- the taxpayer's own account of the border
#
# Their listing is a third statement about the same movements, and until these
# it was compared with nothing. Both slots parsed, reached the rules layer, and
# no comparison read either - so a case holding the taxpayer's own export
# listing got answers about customs declarations, which are a different document
# filed by a different party.


def _on_quantity(listing, cleared) -> Partition:
    """A taxpayer's listing against the declarations customs cleared, aligned.

    On the quantity, which is what both documents say about a shipment besides
    its price. Aligning on the value would match every row that agrees and
    strand every row that does not, which restates the difference rather than
    locating it.

    Grouped rather than paired, because the border and the invoice count the
    same goods in different documents: ten declarations of 26.125 tonnes against
    three invoices covering three, three and four of them. A matcher wanting
    pairs reports ten rows it could not place; grouping reports one quantity
    each side wrote under, and leaves the rest as an alignment nobody made.
    """
    return partition(
        [(quantity_key(row.quantity), row.contributes(row.amount_excl_vat)) for row in listing.rows],
        [(quantity_key(line.invoice_quantity), line.customs_value) for line in cleared.lines],
        key_label="quantity",
    )


@builds(ReconciliationKind.TAXPAYER_EXPORTS_VS_CUSTOMS)
def taxpayer_exports_vs_customs(ctx: RuleContext) -> Bridge | None:
    """What the taxpayer says they exported, against what the border cleared."""
    listing = ctx.register(DatasetKind.TAXPAYER_EXPORTS)
    cleared = ctx.exports()
    if listing is None or cleared is None:
        return None
    return Bridge(
        kind=ReconciliationKind.TAXPAYER_EXPORTS_VS_CUSTOMS,
        label="Exports the taxpayer lists against exports customs cleared",
        declared=listing.total_amount,
        reconstructed=cleared.total_value,
        declared_source=(
            f"Taxpayer export listing, {len(listing.rows)} line(s), sum of amounts excluding VAT"
        ),
        reconstructed_source=(
            f"Export declarations, {len(cleared.lines)} line(s), sum of the value customs assessed"
        ),
        partition=_on_quantity(listing, cleared),
    )


@builds(ReconciliationKind.TAXPAYER_EXPORTS_VS_SALES)
def taxpayer_exports_vs_sales(ctx: RuleContext) -> Bridge | None:
    """The export listing against the sales that should already contain it.

    Both files are the taxpayer's own, which is what makes this a different
    question from the one against customs: two of their own documents should
    agree, and where they do not the question is which is right rather than
    whether a supply happened.
    """
    listing = ctx.register(DatasetKind.TAXPAYER_EXPORTS)
    sales = ctx.register(DatasetKind.SALES_REGISTER)
    if listing is None or sales is None:
        return None
    return _listing_within_register(
        ReconciliationKind.TAXPAYER_EXPORTS_VS_SALES,
        label="Exports the taxpayer lists against their sales register",
        listing=listing,
        listing_name="Taxpayer export listing",
        register=sales,
        register_name="Sales register",
    )


#: How many of a listing's invoices a request drafted from it names. A sample
#: rather than the population: the draft names these and says how many more.
NAMED_INVOICES = 12


def _invoices_named(listing: RegisterView) -> tuple[str, ...]:
    """The invoices a listing carries, largest first, as the file numbers them.

    What a taxpayer asked about a listing acts on - the reason the books
    comparisons name their accounts. Largest first because a request names a
    few and says how many more, and the few should be the ones carrying the
    value.
    """
    rows = sorted(
        (row for row in listing.rows if (row.invoice_number or "").strip()),
        key=lambda row: -abs(row.amount_excl_vat or ZERO),
    )
    seen: dict[str, None] = {}
    for row in rows:
        seen.setdefault(row.invoice_number.strip(), None)
        if len(seen) >= NAMED_INVOICES:
            break
    return tuple(seen)


def _invoice_key(row) -> str | None:
    """The invoice number as it is compared. None where the row states none."""
    return normalise(row.invoice_number) or None


def _listing_within_register(
    kind: ReconciliationKind,
    *,
    label: str,
    listing: RegisterView,
    listing_name: str,
    register: RegisterView,
    register_name: str,
) -> Bridge:
    """A listing the taxpayer filed, against the register that should already hold it.

    Containment, not equality. The listing is a part of the register - the
    exports among the sales, the imports among the purchases - and the two
    totals were being subtracted from each other, which reported every
    domestic sale the taxpayer made as a difference between two of their own
    files: on the case that exposed it the whole sales register less the
    exports arrived as unexplained.

    So the comparison is drawn on the invoice number both files state. The
    declared side is what the listing says those invoices come to; the
    reconstructed side is what the register says under the same numbers, so a
    residual is a listed invoice the register does not carry, or carries at a
    different value, and nothing else. The partition names which. A listing
    stating no invoice number on any line cannot be placed at all, and that is
    reported as a side not stated rather than the totals standing in for it.
    """
    keyed = [(_invoice_key(row), row.contributes(row.amount_excl_vat)) for row in listing.rows]
    listed = {key for key, _ in keyed if key is not None}
    within = [
        (_invoice_key(row), row.contributes(row.amount_excl_vat))
        for row in register.rows
        if _invoice_key(row) in listed
    ]
    # Summed from the same rows the partition is built from, so the two parts
    # of the partition add back to the difference exactly.
    declared = quantise(sum((value or ZERO for _, value in keyed), ZERO))
    reconstructed = quantise(sum((value or ZERO for _, value in within), ZERO)) if listed else None
    return Bridge(
        kind=kind,
        label=label,
        declared=declared,
        reconstructed=reconstructed,
        declared_source=f"{listing_name}, {len(listing.rows)} line(s), sum of amounts excluding VAT",
        reconstructed_source=(
            f"{register_name}, the {len(within)} line(s) carrying an invoice number the listing "
            "states, sum of amounts excluding VAT"
            if listed
            else f"{register_name}: nothing could be looked up, the listing states no invoice numbers"
        ),
        references=_invoices_named(listing),
        partition=partition(keyed, within, key_label="invoice number") if listed else None,
    )


@builds(ReconciliationKind.TAXPAYER_IMPORTS_VS_CUSTOMS)
def taxpayer_imports_vs_customs(ctx: RuleContext) -> Bridge | None:
    """What the taxpayer says they imported, against what the border cleared."""
    listing = ctx.register(DatasetKind.TAXPAYER_IMPORTS)
    cleared = ctx.imports()
    if listing is None or cleared is None:
        return None

    bridge = Bridge(
        kind=ReconciliationKind.TAXPAYER_IMPORTS_VS_CUSTOMS,
        label="Imports the taxpayer lists against imports customs cleared",
        declared=listing.total_amount,
        reconstructed=cleared.total_value,
        declared_source=(
            f"Taxpayer import listing, {len(listing.rows)} line(s), sum of amounts excluding VAT"
        ),
        reconstructed_source=(
            f"Import declarations, {len(cleared.lines)} line(s), sum of the value customs assessed"
        ),
        partition=_on_quantity(listing, cleared),
    )
    duty = cleared.total_duty
    if duty:
        # The same naming the customs-against-purchases bridge does, and for the
        # same reason: customs assesses a value no supplier invoiced, and a
        # bridge that does not name it is a bare subtraction.
        bridge.items.append(
            BridgeItem(
                ExplanationCategory.CLASSIFICATION,
                "Duty assessed at the border, which no supplier invoice carries",
                -duty,
                "Import register, duty column",
            )
        )
    return bridge


@builds(ReconciliationKind.EXEMPT_PURCHASES_VS_RETURN)
def exempt_purchases_vs_return(ctx: RuleContext) -> Bridge | None:
    """The exempt box against the listing the taxpayer filed behind it.

    The return is the declared side, as it is everywhere a return is one of the
    two: the question is whether a figure they filed is supported, not whether
    a listing they sent agrees with something. The box is passed through
    unguarded on purpose - a return leaving box 11 empty reports as a side not
    stated rather than as a zero, and a zero here would manufacture a
    difference the size of the listing out of a box nobody filled in.
    """
    vat_return = ctx.vat_return()
    listing = ctx.register(DatasetKind.EXEMPT_PURCHASES)
    if vat_return is None or listing is None:
        return None
    return Bridge(
        kind=ReconciliationKind.EXEMPT_PURCHASES_VS_RETURN,
        label="Exempt purchases declared against the listing behind them",
        declared=vat_return.amount("exempt_purchases"),
        reconstructed=listing.total_amount,
        declared_source="VAT return, exempt purchases box",
        reconstructed_source=(
            f"Exempt purchase listing, {len(listing.rows)} line(s), sum of amounts excluding VAT"
        ),
        references=_invoices_named(listing),
    )


@builds(ReconciliationKind.REVERSE_CHARGE_LISTING_VS_RETURN)
def reverse_charge_listing_vs_return(ctx: RuleContext) -> Bridge | None:
    """The reverse-charge box against the listing the taxpayer filed behind it.

    The value, and only the value. Box 9 states a tax as well, and putting that
    tax against this listing would report the whole of it as unaccounted for on
    every correctly prepared file there is: the supplier charges nothing on a
    reverse-charge supply, so the listing's tax column is empty by definition
    and the residual would be the entire declared figure. That is a worse
    failure than the one its exempt sibling avoids - there the box states no
    tax either, so the comparison would put nothing against nothing and report
    a match; here it would put something against nothing and report a finding.

    The box is passed through unguarded for the same reason as everywhere else:
    a return leaving box 9 empty has not stated a side, and a zero would make a
    difference the size of the listing out of a box nobody filled in.
    """
    vat_return = ctx.vat_return()
    listing = ctx.register(DatasetKind.REVERSE_CHARGE_PURCHASES)
    if vat_return is None or listing is None:
        return None
    bridge = Bridge(
        kind=ReconciliationKind.REVERSE_CHARGE_LISTING_VS_RETURN,
        label="Reverse-charge purchases declared against the listing behind them",
        declared=vat_return.amount("imports_reverse_charge"),
        reconstructed=listing.total_amount,
        declared_source="VAT return, reverse-charge imports box",
        reconstructed_source=(
            f"Reverse-charge purchase listing, {len(listing.rows)} line(s), sum of amounts excluding VAT"
        ),
        references=_invoices_named(listing),
    )
    # The box can hold goods deferred at the border, which no listing of
    # services carries, so a box above the listing is ordinarily that. Not
    # where the declarations are on the case and defer nothing: then nothing
    # could account for an excess, and it is a question again.
    regimes = _regimes(ctx.imports()) if ctx.imports() is not None else None
    if regimes is not None and regimes[1].lines == 0:
        bridge.asks = Asks.EITHER_WAY
    return bridge


@dataclass(frozen=True, slots=True)
class _RateBand:
    rate: Decimal
    lines: int
    base: Decimal
    tax: Decimal


@dataclass(frozen=True, slots=True)
class _ReverseChargeTax:
    """The tax the buyer owes on a reverse-charge listing, by the rate in force."""

    bands: tuple[_RateBand, ...]
    #: Lines dated nowhere, taxed at the rate in force for the period and counted.
    undated: int
    #: Lines stating no amount, which nothing can tax.
    unusable: int

    @property
    def base(self) -> Decimal:
        return quantise(sum((band.base for band in self.bands), ZERO))

    @property
    def tax(self) -> Decimal:
        return quantise(sum((band.tax for band in self.bands), ZERO))


def _reverse_charge_tax(ctx: RuleContext, listing: RegisterView) -> _ReverseChargeTax:
    """Each line's base at the standard rate in force on its own date.

    Per line and by date, because the rate moved: a listing spanning the change
    carries two rates, and the period's rate applied to all of it would tax the
    earlier supplies at a rate that did not yet exist. The tax is quantised per
    line, as an invoice would state it, and the rate is carried with every band.
    """
    grouped: dict[Decimal, list[tuple[Decimal, Decimal]]] = {}
    undated = unusable = 0
    for row in listing.rows:
        base = row.amount_excl_vat
        if base is None:
            unusable += 1
            continue
        if row.invoice_date is None:
            undated += 1
            rate = ctx.standard_rate
        else:
            rate = standard_rate_on(row.invoice_date)
        grouped.setdefault(rate, []).append((base, expected_vat(base, rate)))
    bands = tuple(
        _RateBand(
            rate=rate,
            lines=len(entries),
            base=quantise(sum((base for base, _ in entries), ZERO)),
            tax=quantise(sum((tax for _, tax in entries), ZERO)),
        )
        for rate, entries in sorted(grouped.items())
    )
    return _ReverseChargeTax(bands=bands, undated=undated, unusable=unusable)


@dataclass(frozen=True, slots=True)
class _DeferredTax:
    """The tax due on goods the border deferred to the return."""

    lines: int
    tax: Decimal
    #: Of those lines, how many state the tax due; the rest are taxed on their
    #: value and duty at the rate in force on the declaration's date.
    stated: int
    #: Lines stating neither the tax due nor a value.
    unusable: int


def _deferred_tax(ctx: RuleContext) -> _DeferredTax | None:
    """The tax due on the deferred declarations, where they are on the case.

    None where they are not, or where the register cannot say which regime a
    declaration is under: nothing can be put in the deferred regime then
    without guessing which declarations belong there.
    """
    imports = ctx.imports()
    if imports is None or _regimes(imports) is None:
        return None
    deferred = [line for line in imports.lines if import_regime(line) is ImportRegime.DEFERRED]
    tax = ZERO
    stated = unusable = 0
    for line in deferred:
        if line.expected_vat is not None:
            tax += line.expected_vat
            stated += 1
        elif line.customs_value is not None:
            rate = standard_rate_on(line.declaration_date) if line.declaration_date else ctx.standard_rate
            tax += expected_vat(line.customs_value + (line.customs_duty or ZERO), rate)
        else:
            unusable += 1
    return _DeferredTax(lines=len(deferred), tax=quantise(tax), stated=stated, unusable=unusable)


def _percent(rate: Decimal) -> str:
    return f"{rate:.2%}"


def _stated(figure: Decimal | None) -> str:
    return "" if figure is None else str(figure)


def _made_of(
    declared: Decimal | None, sources: list[tuple[str, Decimal]], ctx: RuleContext
) -> tuple[tuple[int, ...], tuple[int, ...]] | None:
    """Which of a box's sources its declared figure is, where exactly one combination is.

    Arithmetic and nothing else. The box is put against the sum of every
    combination of its sources, and only where a single combination meets it
    within tolerance does that say anything: the box is those sources, and the
    rest are what it leaves out. Where none meets it there is nothing to
    attribute, and where several do - a source stating nothing fits both in and
    out - choosing one would be a guess. Returns the positions held and left out.
    """
    if declared is None:
        return None
    fits = [
        chosen
        for size in range(len(sources) + 1)
        for chosen in combinations(range(len(sources)), size)
        if ctx.tolerance.within_aggregate(declared - sum((sources[i][1] for i in chosen), ZERO))
    ]
    if len(fits) != 1:
        return None
    held = fits[0]
    return held, tuple(i for i in range(len(sources)) if i not in held)


def _box_nine_sources(listing: RegisterView, deferred_value: Decimal) -> list[tuple[str, Decimal]]:
    """What belongs in box 9, by name and value, in the order both comparisons read it."""
    return [
        ("the services on the reverse-charge listing", listing.total_amount),
        ("the goods deferred to the return at the border", deferred_value),
    ]


def _joined(names: list[str]) -> str:
    return " and ".join(names)


@builds(ReconciliationKind.REVERSE_CHARGE_BOX_VS_SOURCES)
def reverse_charge_box_vs_sources(ctx: RuleContext) -> Bridge | None:
    """Box 9 against the services listing and the deferred declarations together.

    Each source is compared with the box on its own beside this, and each of
    those comparisons is one-directional because the box holds the other's
    content too. Only the two together can say the box is short.
    """
    vat_return = ctx.vat_return()
    listing = ctx.register(DatasetKind.REVERSE_CHARGE_PURCHASES)
    imports = ctx.imports()
    if vat_return is None or listing is None or imports is None:
        return None
    regimes = _regimes(imports)
    if regimes is None:
        return None
    deferred = regimes[1]
    bridge = Bridge(
        kind=ReconciliationKind.REVERSE_CHARGE_BOX_VS_SOURCES,
        label="The reverse-charge box against everything that belongs in it",
        declared=vat_return.amount("imports_reverse_charge"),
        reconstructed=quantise(listing.total_amount + deferred.value),
        declared_source="VAT return, reverse-charge imports box",
        reconstructed_source=(
            f"Reverse-charge purchase listing, {len(listing.rows)} line(s), "
            f"{listing.total_amount:,}; and import register, {deferred.lines} declaration(s) on which "
            f"the border collected nothing on tax that was due, {deferred.value:,}"
            + (
                f" - {deferred.derived} of them stating no value, theirs derived from the VAT due at "
                "the standard rate"
                if deferred.derived
                else ""
            )
        ),
        references=_invoices_named(listing),
        position={
            "title": "What belongs in the reverse-charge box",
            "measure": "base",
            "rows": [
                {
                    "label": "Services on the reverse-charge listing",
                    "lines": len(listing.rows),
                    "base": str(listing.total_amount),
                },
                {
                    "label": "Goods deferred to the return at the border",
                    "lines": deferred.lines,
                    "base": str(deferred.value),
                },
            ],
        },
    )
    if deferred.duty:
        bridge.items.append(
            BridgeItem(
                ExplanationCategory.CLASSIFICATION,
                "Duty assessed at the border on the deferred goods, which the tax base includes and "
                "no invoice carries",
                deferred.duty,
                "Import register, duty column",
            )
        )
    # Where the box is some of its sources to the riyal, which one it left out
    # is arithmetic, and it is the sentence an auditor would otherwise work out
    # from the table by hand.
    sources = _box_nine_sources(listing, deferred.value)
    found = _made_of(bridge.declared, sources, ctx)
    if found is not None and found[1]:
        held, left_out = found
        missing = _joined([f"{sources[i][0]}, {sources[i][1]:,}" for i in left_out])
        if held:
            bridge.position["reading"] = (
                f"The box is {_joined([sources[i][0] for i in held])} to the riyal. Not in it: {missing}."
            )
        else:
            bridge.position["reading"] = f"The box declares none of what belongs in it: {missing}."
    return bridge


@builds(ReconciliationKind.REVERSE_CHARGE_TAX_VS_RETURN)
def reverse_charge_tax_vs_return(ctx: RuleContext) -> Bridge | None:
    """The tax box 9 declares against the tax its sources owe.

    The listing's base at the rate in force on each line's date, and the tax due
    on the goods deferred at the border where the declarations are on the case.
    The rate is the engine's, never the line's: the line states the supplier's
    rate, which on a reverse-charged supply is nil by definition.
    """
    vat_return = ctx.vat_return()
    listing = ctx.register(DatasetKind.REVERSE_CHARGE_PURCHASES)
    if vat_return is None or listing is None:
        return None
    services = _reverse_charge_tax(ctx, listing)
    goods = _deferred_tax(ctx)
    reconstructed = quantise(services.tax + (goods.tax if goods is not None else ZERO))

    said = [
        f"{band.lines} line(s) at {_percent(band.rate)} on {band.base:,}, {band.tax:,}"
        for band in services.bands
    ]
    source = "Reverse-charge purchase listing at the standard rate in force on each line's date: " + (
        "; ".join(said) if said else "no line states an amount"
    )
    if services.undated:
        source += f" ({services.undated} undated, taxed at the period's rate)"
    if services.unusable:
        source += f"; {services.unusable} line(s) stating no amount, not taxed"
    if goods is not None:
        source += (
            f". Import register, {goods.lines} declaration(s) deferred to the return, tax due {goods.tax:,}"
            + (f" ({goods.stated} as stated on the declaration)" if goods.stated else "")
        )
    else:
        source += ". No import declarations that say which were deferred are on the case"

    rows = [
        {
            "label": f"Services at {_percent(band.rate)}",
            "lines": band.lines,
            "base": str(band.base),
            "rate": _percent(band.rate),
            "tax": str(band.tax),
        }
        for band in services.bands
    ]
    if goods is not None:
        rows.append(
            {
                "label": "Goods deferred to the return at the border",
                "lines": goods.lines,
                "tax": str(goods.tax),
            }
        )
    bridge = Bridge(
        kind=ReconciliationKind.REVERSE_CHARGE_TAX_VS_RETURN,
        label="The tax on reverse-charge purchases against the box that declares it",
        declared=vat_return.vat("imports_reverse_charge"),
        reconstructed=reconstructed,
        declared_source="VAT return, tax on the reverse-charge imports box",
        reconstructed_source=source,
        references=_invoices_named(listing),
        position={
            "title": "The tax the reverse charge puts on the return",
            "measure": "tax",
            "rows": rows,
            # A nil the return states is a figure; only a box it left empty
            # is absent, and the two must not print alike.
            "declared": {
                "base": _stated(vat_return.amount("imports_reverse_charge")),
                "tax": _stated(vat_return.vat("imports_reverse_charge")),
            },
        },
    )
    # Both of the box's contents are on the case, so a box above them is a
    # question too: nothing else belongs in it.
    if goods is not None:
        bridge.asks = Asks.EITHER_WAY
        _attribute_to_the_value(ctx, bridge, listing, services.tax, goods.tax)
    return bridge


def _attribute_to_the_value(
    ctx: RuleContext, bridge: Bridge, listing: RegisterView, services_tax: Decimal, goods_tax: Decimal
) -> None:
    """The part of the tax gap that is the value gap again.

    Where the box's value is some of its sources to the riyal, the tax due on
    the sources it leaves out is missing from the tax because those sources are
    missing from the box - one cause, already raised by the box against
    everything that belongs in it. What is left is the box's own: the tax due on
    what it does declare, against the tax it states. Attributed, never
    subtracted, so the figure on the screen is still the whole difference.
    """
    imports = ctx.imports()
    regimes = _regimes(imports) if imports is not None else None
    residual = bridge.unexplained
    if regimes is None or residual is None:
        return
    found = _made_of(
        ctx.vat_return().amount("imports_reverse_charge"), _box_nine_sources(listing, regimes[1].value), ctx
    )
    if found is None or not found[1]:
        return
    held, left_out = found
    taxes = (services_tax, goods_tax)
    names = [name for name, _ in _box_nine_sources(listing, regimes[1].value)]
    elsewhere = quantise(sum((taxes[i] for i in left_out), ZERO))
    if not elsewhere:
        return
    # Signed as the residual is: tax missing from the box makes it negative.
    bridge.same_cause[ReconciliationKind.REVERSE_CHARGE_BOX_VS_SOURCES] = -elsewhere
    own = quantise(residual + elsewhere)
    owed = quantise(sum((taxes[i] for i in held), ZERO))
    declared = bridge.declared if bridge.declared is not None else ZERO
    bridge.position["reading"] = (
        f"Of the {abs(residual):,} difference, {elsewhere:,} is the tax due on "
        f"{_joined([names[i] for i in left_out])}, which the box's value leaves out - the gap the box "
        f"against everything that belongs in it measures. The other {abs(own):,} is the box's own: "
        f"{owed:,} due on what it does declare, against the {declared:,} it states."
    )


@builds(ReconciliationKind.TAXPAYER_IMPORTS_VS_PURCHASES)
def taxpayer_imports_vs_purchases(ctx: RuleContext) -> Bridge | None:
    """The import listing against the purchases that should already contain it."""
    listing = ctx.register(DatasetKind.TAXPAYER_IMPORTS)
    purchases = ctx.register(DatasetKind.PURCHASE_REGISTER)
    if listing is None or purchases is None:
        return None
    return _listing_within_register(
        ReconciliationKind.TAXPAYER_IMPORTS_VS_PURCHASES,
        label="Imports the taxpayer lists against their purchase register",
        listing=listing,
        listing_name="Taxpayer import listing",
        register=purchases,
        register_name="Purchase register",
    )


# ---------------------------------------------- one purchase on two files
#
# Every purchase file is compared with its own box and with nothing else. This
# is the comparison between them; the pass itself is in app.rules.overlap.

#: How many overlapping purchases the screen names one by one, largest first.
#: The rows above them count every one, and the list says how many more.
OVERLAPS_NAMED = 25

_TREATMENT_SAID: dict[Treatment, str] = {
    Treatment.STANDARD: "standard rated",
    Treatment.ZERO_RATED: "zero rated",
    Treatment.EXEMPT: "exempt",
    Treatment.REVERSE_CHARGE: "reverse charge",
    Treatment.OUT_OF_SCOPE: "out of scope",
}

#: The keys in the order a sentence names them: the number first, because it
#: is what both files state about the document rather than about its figures.
_MATCHED_ON: dict[str, str] = {
    ON_THE_INVOICE: "the invoice number",
    ON_THE_DATE_AND_AMOUNT: "the date and the amount",
}


def _and(words: list[str]) -> str:
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1]


def _treatment_said(sighting: Sighting) -> str:
    """What one file says a purchase's treatment is, in words, and how it says it."""
    if sighting.population.asserted_treatment is not None:
        return f"{_TREATMENT_SAID[sighting.population.asserted_treatment]}, by being on this listing"
    stated = sorted({_TREATMENT_SAID[treatment] for treatment in sighting.treatments if treatment})
    if not stated:
        return "none a word on the line places"
    return " and ".join(stated) + (", and none placed on some lines" if None in sighting.treatments else "")


def _overlapping_said(purchase: Overlapping) -> dict:
    return {
        "supplier": purchase.supplier,
        "references": list(
            dict.fromkeys(ref for sighting in purchase.sightings for ref in sighting.references)
        ),
        "matched_on": "the supplier with "
        + " and with ".join(words for basis, words in _MATCHED_ON.items() if basis in purchase.basis),
        "counted_more_than_once": str(purchase.counted_more_than_once),
        "treatments_differ": purchase.treatments_differ,
        "where": [
            {
                "file": sighting.population.label,
                "lines": len(sighting.rows),
                "amount": str(sighting.amount),
                "treatment": _treatment_said(sighting),
            }
            for sighting in purchase.sightings
        ],
    }


def _not_compared(found: Overlap) -> list[str]:
    """Each file held and left out, and why, in the order the case holds them."""
    said = [
        f"{population.label.capitalize()}: {keyed} of {lines} line(s) name a supplier together with an "
        "invoice number or with a date and an amount - fewer than half, so it was not compared"
        for population, keyed, lines in found.set_aside
    ]
    said += [
        f"{population.label.capitalize()} is a copy of the register by construction and is compared "
        "through it"
        for population in found.through
    ]
    return said


@builds(ReconciliationKind.PURCHASE_POPULATION_OVERLAP)
def purchase_population_overlap(ctx: RuleContext) -> Bridge | None:
    """Every purchase file on the case against every other, for one purchase on two.

    Declared is the files as filed, each in full; reconstructed is the same
    lines with every purchase counted once; what lies between is the value
    stated more than once. Not a residual: nothing is short of anything, and
    the runner concludes it as an overlap rather than as a difference.
    """
    found = overlap(ctx)
    label = "The same purchase on more than one purchase file"
    if not found.speaks:
        if not found.compared and not found.set_aside and not found.through:
            return None
        return Bridge(
            kind=ReconciliationKind.PURCHASE_POPULATION_OVERLAP,
            label=label,
            declared=None,
            reconstructed=None,
            declared_source="",
            reconstructed_source="",
            withheld=(
                "Fewer than two purchase files could be compared, and an overlap is between two. "
                + ". ".join(_not_compared(found))
                + "."
            ),
        )

    declared = found.as_filed
    at_stake = found.counted_more_than_once
    filed = "; ".join(
        f"{population.label}, {len(view.rows)} line(s), "
        f"{quantise(sum((row.contributes(row.amount_excl_vat) or ZERO for row in view.rows), ZERO)):,}"
        for population, view in found.compared
    )
    differing = sum(1 for purchase in found.found if purchase.treatments_differ)
    once = (
        "The same lines with each purchase counted once: "
        + (f"{len(found.found)} purchase(s) are" if found.found else "no purchase is")
        + " on more than one file, matched exactly on the supplier with the invoice number or with the "
        "date and the amount"
        + (f", {differing} of them stated with different treatments on different files" if differing else "")
    )
    if found.unkeyed:
        once += f"; {found.unkeyed} line(s) naming neither could not be compared"
    left_out = _not_compared(found)
    if left_out:
        once += "; " + "; ".join(part[0].lower() + part[1:] for part in left_out)

    combinations: dict[tuple[str, ...], list[Overlapping]] = {}
    for purchase in found.found:
        combinations.setdefault(tuple(population.label for population in purchase.files), []).append(purchase)
    named = found.found[:OVERLAPS_NAMED]
    return Bridge(
        kind=ReconciliationKind.PURCHASE_POPULATION_OVERLAP,
        label=label,
        declared=declared,
        reconstructed=quantise(declared - at_stake),
        declared_source=f"Purchase files as filed, each in full: {filed}",
        reconstructed_source=once,
        references=tuple(
            dict.fromkeys(
                reference
                for purchase in named
                for sighting in purchase.sightings
                for reference in sighting.references
            )
        )[:NAMED_INVOICES],
        position={
            "title": "Purchases on more than one file",
            "measure": "base",
            "counts": "purchases",
            "rows": [
                {
                    "label": "On " + _and(list(files)),
                    "lines": len(purchases),
                    "base": str(quantise(sum((p.counted_more_than_once for p in purchases), ZERO))),
                }
                for files, purchases in sorted(
                    combinations.items(), key=lambda item: (-len(item[1]), item[0])
                )
            ],
            "purchases": [_overlapping_said(purchase) for purchase in named],
            "more": len(found.found) - len(named),
        },
    )
