"""Reconciliation between the VAT return and the underlying registers.

The reconstruction from a register is never assumed to equal the declared
figure. Known structural differences are added as explicit reconciling items
first - most importantly import and reverse-charge VAT, which appears on the
return but carries no VAT on the purchase-register line. Without that, every
compliant importer would be flagged.
"""

from dataclasses import dataclass, field
from decimal import Decimal

from ..domain.documents import DocumentKind
from ..domain.money import ZERO, quantise
from ..domain.vat_return import TOTAL_COMPONENTS
from ..investigation.enums import (
    DatasetKind,
    ExplanationCategory,
    ReconciliationKind,
    RuleCategory,
    RuleStatus,
    Severity,
)
from .alignment import Partition
from .period import outside as period_outside
from .recon_catalogue import Asks, Blocker
from .registry import ExceptionRecord, RuleContext, RuleOutcome, RuleSpec, not_run, passed, rule

SALES_PAIR = frozenset({DatasetKind.VAT_RETURN, DatasetKind.SALES_REGISTER})
PURCHASE_PAIR = frozenset({DatasetKind.VAT_RETURN, DatasetKind.PURCHASE_REGISTER})


@dataclass(slots=True)
class BridgeItem:
    category: ExplanationCategory
    label: str
    amount: Decimal
    source: str


@dataclass(slots=True)
class Bridge:
    """Declared → reconstructed → explained → unexplained.

    The two ``*_source`` strings say where each side came from in words, for a
    reader. :attr:`source` says the same thing structurally, for the drill-down
    that lets an auditor open any of these figures.
    """

    kind: ReconciliationKind
    label: str
    declared: Decimal | None
    reconstructed: Decimal | None
    declared_source: str
    reconstructed_source: str
    #: The records this comparison was drawn from, as the file names them.
    #:
    #: The sources above say *how many* accounts and on what basis - "4 revenue
    #: account(s), the period's movement" - which is what a reader of the bridge
    #: needs. It is not what a taxpayer asked to explain the difference needs:
    #: they have to know which four, and the engine knew all along and said only
    #: the count. Named here so a request drafted from this comparison can name
    #: them too.
    references: tuple[str, ...] = ()
    items: list[BridgeItem] = field(default_factory=list)
    #: Value whose side of the comparison is not settled, where any is.
    #:
    #: The credit side of a bank statement is the case that needs it. A line
    #: nobody could read is neither a customer receipt nor an exclusion, and
    #: putting it on either side is a lie in a different direction: counted in,
    #: every unreadable narrative inflates the receipts and manufactures an
    #: excess; taken out, every one of them shrinks the receipts and
    #: manufactures a clean pass.
    #:
    #: So it is carried apart and the result is a band. Where the band lies
    #: wholly on one side of zero the conclusion survives the uncertainty and is
    #: worth acting on; where it straddles zero the answer genuinely depends on
    #: lines nobody has read, and the honest report is that it cannot conclude
    #: yet - which sends the auditor to the unread lines rather than the
    #: taxpayer to a difference that may not exist.
    uncertain: Decimal | None = None
    #: Where the difference sits, where both sides are populations and a key
    #: aligns them. Never an explanation and never subtracted from anything:
    #: the residual is unchanged by knowing which rows carry it. See
    #: :mod:`app.rules.alignment` for why this is not the thing the breakdown
    #: refuses to do.
    partition: Partition | None = None
    #: Figures a reader needs beside the comparison that are not part of it -
    #: the tax per rate, what each source contributed. Never subtracted from
    #: anything, which is why they are not items: an item explains the
    #: residual, and these explain only how the reconstructed side was built.
    position: dict = field(default_factory=dict)
    #: What the two figures are, as their columns are headed, where this
    #: builder knows better than the catalogue - the declarations against the
    #: purchase records stand on opposite sides depending on whether they
    #: could be matched. None takes the catalogue's.
    sides: tuple[str, str] | None = None
    #: Which way a difference has to fall before it is worth a question, where
    #: that depends on what the case holds rather than on the comparison alone.
    #: None takes the catalogue's. A box that declares two kinds of supply can
    #: be tested both ways only when both sources are on the case; with one of
    #: them missing, a box above the other is that one's content, not a fault.
    asks: Asks | None = None
    #: Why a side could not be stated, where the builder knows better than the
    #: runner's general sentence - which file, and which of its fields. Read
    #: only on a bridge that states no figure; a declined check names what
    #: stopped it rather than leaving the auditor to guess.
    withheld: str = ""
    #: Which kind of obstacle that is, where it is not a document the taxpayer
    #: has. A case period no document falls in is the auditor's to settle, and
    #: reported as missing evidence it would read as a letter to write.
    withheld_as: Blocker | None = None
    #: How much of this residual is another comparison's gap, by that
    #: comparison, signed as the residual is. Never subtracted from the figure
    #: on the screen - it is still the difference this comparison measured -
    #: and never an explanation. What it changes is how many issues the case
    #: carries: box 9's tax falling short by the tax on goods its value leaves
    #: out is the box's missing goods again, and one cause raised twice is the
    #: same figure counted twice in front of an auditor.
    same_cause: dict[ReconciliationKind, Decimal] = field(default_factory=dict)
    #: Why the answer waits on something, where the builder knows better than
    #: the runner's general sentence about value nobody has placed. Read only
    #: where the band does not conclude: what is open on the import matching
    #: is a declaration no number ties to a purchase, which settling a reading
    #: does not answer and a sentence about unplaced lines would misdirect.
    open_because: str = ""

    @property
    def band(self) -> tuple[Decimal, Decimal] | None:
        """The residual's two ends, narrowest first. None where nothing is open.

        The narrow end treats the unsettled value as belonging to the
        reconstructed side - which is where the items have already left it -
        and the wide end takes it out.
        """
        residual = self.unexplained
        if residual is None or not self.uncertain:
            return None
        return (residual, quantise(residual + self.uncertain))

    @property
    def concludes(self) -> bool:
        """Whether the band lies wholly on one side of zero.

        False on a bridge whose residual is not computed at all, because a
        comparison that produced no figure has not concluded either.
        """
        if self.unexplained is None:
            return False
        ends = self.band
        if ends is None:
            return True
        return ends[0] > 0 and ends[1] > 0 or ends[0] < 0 and ends[1] < 0

    @property
    def source(self) -> "BridgeSource | None":
        """What this bridge is made of, for a caller that wants to open it."""
        return BRIDGE_SOURCES.get(self.kind)

    @property
    def raw_difference(self) -> Decimal | None:
        if self.declared is None or self.reconstructed is None:
            return None
        return quantise(self.declared - self.reconstructed)

    @property
    def explained(self) -> Decimal:
        return quantise(sum((item.amount for item in self.items), start=Decimal(0)))

    @property
    def unexplained(self) -> Decimal | None:
        raw = self.raw_difference
        return None if raw is None else quantise(raw - self.explained)


@dataclass(frozen=True, slots=True)
class BridgeSource:
    """Where one bridge's two sides come from, structurally.

    The ``*_source`` strings on a bridge say this in words, for a reader. This
    says it in a form the drill-down can act on, and the two are kept in one
    place so a screen and the breakdown behind it cannot disagree about what a
    number is made of. Derived from the kind rather than stored on the row, so
    an old round explains itself the same way a new one does.
    """

    #: The dataset whose rows were summed. None where the figure is derived
    #: from other bridges rather than from a population.
    dataset: DatasetKind | None
    #: The row field that was summed. A register line contributes its net to
    #: one bridge and its VAT to another, and only the field separates them.
    field: str
    #: The return's own keys behind the declared figure.
    boxes: tuple[str, ...]


#: What each bridge is made of. One table, read by the builders below and by
#: the breakdown that lets an auditor open any of these figures.
BRIDGE_SOURCES: dict[ReconciliationKind, BridgeSource] = {
    ReconciliationKind.SALES: BridgeSource(DatasetKind.SALES_REGISTER, "amount_excl_vat", ("total_sales",)),
    ReconciliationKind.OUTPUT_VAT: BridgeSource(
        DatasetKind.SALES_REGISTER,
        "vat_charged",
        ("standard_rated_sales", "citizen_healthcare_education"),
    ),
    ReconciliationKind.PURCHASE: BridgeSource(
        DatasetKind.PURCHASE_REGISTER, "amount_excl_vat", ("total_purchases",)
    ),
    ReconciliationKind.INPUT_VAT: BridgeSource(
        DatasetKind.PURCHASE_REGISTER,
        "vat_charged",
        ("standard_rated_purchases", "imports_vat_at_customs", "imports_reverse_charge"),
    ),
    ReconciliationKind.NET_VAT: BridgeSource(None, "", ("net_vat_due",)),
    ReconciliationKind.EXEMPT_PURCHASES_VS_RETURN: BridgeSource(
        DatasetKind.EXEMPT_PURCHASES, "amount_excl_vat", ("exempt_purchases",)
    ),
    # The box carries a tax figure as well as a value, and naming it here is
    # how that tax reaches the screen: the drill-down shows a box's amount and
    # its VAT together. Shown beside the value is where the self-accounted tax
    # belongs - visible to a reader, and not subtracted in a comparison against
    # a listing that cannot carry it.
    ReconciliationKind.REVERSE_CHARGE_LISTING_VS_RETURN: BridgeSource(
        DatasetKind.REVERSE_CHARGE_PURCHASES, "amount_excl_vat", ("imports_reverse_charge",)
    ),
}


def sales_bridge(ctx: RuleContext) -> Bridge | None:
    """Total sales: what the return declares against what the register supports.

    Against the total, and not against the standard-rated box. The register is
    asked to account for every supply the return declares, because a register
    that does not is the finding - and narrowing the question to the box the
    register happens to match would answer a question nobody asked. On a real
    case this read 1.53 million unexplained: the return declared 1,720,861.98,
    the register carried 186,116.02 of standard-rated sales, and the exports
    between them sat in a listing of their own.

    So the exports are named as a reconciling item rather than removed from the
    comparison. The difference is the same difference; what changes is that the
    part of it a document accounts for is shown accounted for, and the residual
    is what nothing explains.

    The item rests on the taxpayer's own export listing and is drawn only where
    one is attached. Taking it from the return's export box alone would explain
    the return with the return: a case supplying nothing for 1.5 million of
    declared exports would reconcile to zero, which is the false pass this
    comparison exists to prevent. With no listing the difference stands whole,
    and that is the honest answer.
    """
    vat_return, register = ctx.vat_return(), ctx.register(DatasetKind.SALES_REGISTER)
    if vat_return is None or register is None:
        return None
    declared, declared_source = _declared_total(vat_return, "total_sales", "total sales")
    bridge = Bridge(
        kind=ReconciliationKind.SALES,
        label="Value of taxable supplies",
        declared=declared,
        reconstructed=register.total_amount,
        declared_source=declared_source,
        reconstructed_source="Sales register, sum of amounts excluding VAT",
    )
    _exports_on_their_own_listing(ctx, vat_return, register, bridge)
    dated_outside_the_period(ctx, register, bridge, field="amount_excl_vat", against="the return")
    return bridge


def _exports_on_their_own_listing(
    ctx: RuleContext, vat_return: object, register: object, bridge: Bridge
) -> None:
    """The declared exports a separate listing carries and the register does not.

    Netted against the register's own untaxed lines before being named. A
    register that already carries the exports needs no item - its total already
    covers them, and an item on top would subtract them twice and report a
    reconciled file as 1.5 million over. What is netted is every line charging
    no tax, which is wider than exports and is the widest thing the register
    states without a treatment column; the source line says so, because a
    reader has to know which basis the figure was drawn on.
    """
    listing = ctx.register(DatasetKind.TAXPAYER_EXPORTS)
    exports = vat_return.amount("exports")
    if listing is None or not listing.rows or not exports:
        return

    no_tax = [row for row in register.rows if (row.vat_charged or ZERO) == ZERO]
    untaxed = quantise(sum((row.contributes(row.amount_excl_vat) or ZERO for row in no_tax), ZERO))
    carried = quantise(exports - untaxed)
    if carried <= ZERO:
        return

    bridge.items.append(
        BridgeItem(
            ExplanationCategory.CLASSIFICATION,
            "Exports the return declares and the sales register does not carry, which the "
            "taxpayer lists separately",
            carried,
            f"VAT return, exports box, less {_untaxed_basis(untaxed)} - supported by the "
            f"taxpayer's export listing of {len(listing.rows)} line(s) totalling {listing.total_amount}",
        )
    )


def _untaxed_basis(untaxed: Decimal) -> str:
    """What was netted off the export box, in the words of what was measured."""
    if untaxed == ZERO:
        return "the register's lines charging no tax, which come to nothing"
    return f"the register's lines charging no tax, {untaxed}"


def output_vat_bridge(ctx: RuleContext) -> Bridge | None:
    vat_return, register = ctx.vat_return(), ctx.register(DatasetKind.SALES_REGISTER)
    if vat_return is None or register is None:
        return None
    declared = vat_return.vat("standard_rated_sales")
    citizens = vat_return.vat("citizen_healthcare_education") or ZERO
    bridge = Bridge(
        kind=ReconciliationKind.OUTPUT_VAT,
        label="Output tax",
        declared=None if declared is None else quantise(declared + citizens),
        reconstructed=register.total_vat,
        declared_source="VAT return, output VAT boxes",
        reconstructed_source="Sales register, sum of VAT charged",
    )
    dated_outside_the_period(ctx, register, bridge, field="vat_charged", against="the return")
    return bridge


def purchase_bridge(ctx: RuleContext) -> Bridge | None:
    """Total purchases: the declared total against what the register supports.

    Against the total for the reason :func:`sales_bridge` is, and it inherits
    that function's defect one document over. Box 12 is the sum of five boxes
    and exempt purchases is one of them; a taxpayer who files those lines as a
    listing of their own has a purchase register that does not carry them, and
    the whole of the exempt population then reads as unexplained purchase
    difference on every case that uses the slot.

    So the same answer: the listing is named as a reconciling item rather than
    the comparison being narrowed, drawn only where the taxpayer actually
    attached one. Taking it from box 11 alone would explain the return with the
    return.
    """
    vat_return, register = ctx.vat_return(), ctx.register(DatasetKind.PURCHASE_REGISTER)
    if vat_return is None or register is None:
        return None
    declared, declared_source = _declared_total(vat_return, "total_purchases", "total purchases")
    bridge = Bridge(
        kind=ReconciliationKind.PURCHASE,
        label="Value of taxable purchases",
        declared=declared,
        reconstructed=register.total_amount,
        declared_source=declared_source,
        reconstructed_source="Purchase register, sum of amounts excluding VAT",
    )
    _purchases_on_their_own_listing(ctx, vat_return, register, bridge)
    dated_outside_the_period(ctx, register, bridge, field="amount_excl_vat", against="the return")
    return bridge


def _declared_total(vat_return: object, key: str, label: str) -> tuple[Decimal | None, str]:
    """A total the return declares, and where the figure came from.

    From the total box where the form states one, and from the boxes that make
    it up where it does not. A workbook that dropped the total row and carried
    every box beneath it was compared against nothing: the comparison reported
    a side the return never stated, on a return that had stated every part of
    it. The total is the form's own arithmetic over those boxes, so summing
    them invents nothing.

    Only where every one of them states a figure. A sum over whichever boxes
    the workbook happened to carry reads the rest as nil, and a box left blank
    is not a box stating nil - a return showing standard-rated sales and
    nothing else would be compared as though it had declared no exports. Where
    any is missing the side stays unstated, and the source says which.
    """
    stated = vat_return.amount(key)
    if stated is not None:
        return stated, f"VAT return, {label}"
    parts = [vat_return.amount(box) for box in TOTAL_COMPONENTS[key]]
    unstated = sum(1 for part in parts if part is None)
    if unstated == len(parts):
        return None, f"VAT return, {label}"
    if unstated:
        return None, (
            f"VAT return, {label}: no figure, and {unstated} of the {len(parts)} boxes that make it "
            "up state none either, so it cannot be summed from them"
        )
    return (
        quantise(sum(parts, ZERO)),
        f"VAT return, {label}, summed from the {len(parts)} boxes that make it up - the workbook "
        "states no figure for the total itself",
    )


#: The purchase boxes a taxpayer may file a listing of their own for, and the
#: dataset each listing arrives as. A table rather than a function per box,
#: because the netting term below belongs to the register and can be subtracted
#: exactly once however many listings are attached.
_FILED_APART: tuple[tuple[str, DatasetKind, str, str, str], ...] = (
    (
        "exempt_purchases",
        DatasetKind.EXEMPT_PURCHASES,
        "Exempt purchases",
        "exempt purchases box",
        "exempt purchase listing",
    ),
    (
        "imports_reverse_charge",
        DatasetKind.REVERSE_CHARGE_PURCHASES,
        "Reverse-charge purchases",
        "reverse-charge imports box",
        "reverse-charge purchase listing",
    ),
)


def _purchases_on_their_own_listing(
    ctx: RuleContext, vat_return: object, register: object, bridge: Bridge
) -> None:
    """The declared purchases a separate listing carries and the register does not.

    The mirror of :func:`_exports_on_their_own_listing`, and netted the same
    way and for the same reason: a purchase register that already carries those
    lines needs no item, and one on top would subtract them twice.

    One item however many listings are attached, and that is the whole design
    rather than a tidiness choice. Each box is a component of the declared
    total the register does not carry, so each adds to what the listings
    account for - but the netting term is the register's own lines charging no
    tax, and it belongs to the register rather than to any one box. Netted once
    per box it comes off twice: a register of 100,000 taxed and 50,000 untaxed
    against boxes of 200,000 and 300,000 with both listings attached reports
    100,000 unexplained, which is the untaxed 50,000 subtracted a second time,
    on a file that reconciles exactly. Splitting the term between the boxes
    instead would mean inventing an allocation neither document states.

    What is netted is every line of the register charging no tax, which is
    wider than either population - imports carry no tax on the supplier's
    invoice, and zero-rated and out-of-scope purchases carry none either. Wider
    is the safe direction: it leaves part of the difference unexplained rather
    than explaining a part of it twice, and the source line states the basis so
    a reader knows which it was.

    The amount is the boxes', and only the item's existence turns on a listing
    being attached. A taxpayer declaring far more than they can produce still
    closes this comparison, and the shortfall surfaces once - on the listing's
    own, which is the comparison about exactly that.
    """
    filed: list[tuple[Decimal, str, str]] = []
    for key, dataset, noun, box, named in _FILED_APART:
        listing = ctx.register(dataset)
        declared = vat_return.amount(key)
        if listing is None or not listing.rows or not declared:
            continue
        filed.append(
            (
                declared,
                noun,
                f"the {box}, supported by the taxpayer's {named} of "
                f"{len(listing.rows)} line(s) totalling {listing.total_amount}",
            )
        )
    if not filed:
        return

    no_tax = [row for row in register.rows if (row.vat_charged or ZERO) == ZERO]
    untaxed = quantise(sum((row.contributes(row.amount_excl_vat) or ZERO for row in no_tax), ZERO))
    carried = quantise(sum((declared for declared, _, _ in filed), ZERO) - untaxed)
    if carried <= ZERO:
        return

    nouns = filed[0][1]
    if len(filed) > 1:
        nouns = f"{nouns} and {' and '.join(noun.lower() for _, noun, _ in filed[1:])}"
    bridge.items.append(
        BridgeItem(
            ExplanationCategory.CLASSIFICATION,
            f"{nouns} the return declares and the purchase register does not carry, "
            "which the taxpayer lists separately",
            carried,
            "VAT return, "
            + " and ".join(source for _, _, source in filed)
            + f", less {_untaxed_basis(untaxed)}",
        )
    )


def input_vat_bridge(ctx: RuleContext) -> Bridge | None:
    """Input VAT, with import and reverse-charge VAT added as reconciling items.

    The register records the VAT shown on the invoice. Imports cleared at
    customs and supplies under the reverse charge carry none there, but their
    VAT is declared on the return - so they are structural differences, not
    exceptions.
    """
    vat_return, register = ctx.vat_return(), ctx.register(DatasetKind.PURCHASE_REGISTER)
    if vat_return is None or register is None:
        return None

    standard = vat_return.vat("standard_rated_purchases")
    customs = vat_return.vat("imports_vat_at_customs") or ZERO
    reverse_charge = vat_return.vat("imports_reverse_charge") or ZERO
    declared = None if standard is None else quantise(standard + customs + reverse_charge)

    bridge = Bridge(
        kind=ReconciliationKind.INPUT_VAT,
        label="Deductible input tax",
        declared=declared,
        reconstructed=register.total_vat,
        declared_source="VAT return, input VAT boxes",
        reconstructed_source="Purchase register, sum of VAT charged",
    )
    if customs:
        bridge.items.append(
            BridgeItem(
                ExplanationCategory.REVERSE_CHARGE,
                "Import VAT paid at customs, not shown on the invoice line",
                customs,
                "VAT return box 8",
            )
        )
    if reverse_charge:
        bridge.items.append(
            BridgeItem(
                ExplanationCategory.REVERSE_CHARGE,
                "VAT accounted for under the reverse charge",
                reverse_charge,
                "VAT return box 9",
            )
        )
    dated_outside_the_period(ctx, register, bridge, field="vat_charged", against="the return")
    return bridge


def dated_outside_the_period(
    ctx: RuleContext, register: object, bridge: Bridge, *, field: str, against: str
) -> None:
    """Lines dated outside the period, named where the other side leaves them out.

    A register exported for more than the period - the two months before it as
    well, say - carries lines the return for the period never included. The
    comparison then reported their whole value as unexplained, the period check
    reported the same lines as dated outside, and a books comparison reported
    them a third time: one cause, three issues, and the first of them wrong
    about what it had found.

    So they are named as a reconciling item, and only where the figures say the
    other side leaves them out: the item must narrow the difference, and must
    not carry it past zero by more than the tolerance. A return that did
    include them reconciles without the item, and adding it there would
    manufacture a difference of exactly their value - which is the test. Never
    more than that: whether those lines belong on an earlier or a later return,
    or on none, is the period check's question, and it stays the one issue.

    Signed as the lines contribute, so a credit note dated outside the period
    reduces the item rather than adding to it.
    """
    if ctx.period_from is None or ctx.period_to is None:
        return
    # A period no document on the case falls in makes every line "outside" it,
    # and whatever that item explained would be explained by the wrong period.
    if period_outside(ctx):
        return
    before = bridge.unexplained
    if before is None or ctx.tolerance.within_aggregate(before):
        return
    outside = [
        row
        for row in register.rows
        if row.invoice_date is not None and not (ctx.period_from <= row.invoice_date <= ctx.period_to)
    ]
    value = quantise(sum((row.contributes(getattr(row, field)) or ZERO for row in outside), ZERO))
    if not value:
        return
    after = quantise(before + value)
    if abs(after) >= abs(before):
        return
    if (after < ZERO) != (before < ZERO) and not ctx.tolerance.within_aggregate(after):
        return

    earlier = sum(1 for row in outside if row.invoice_date < ctx.period_from)
    later = len(outside) - earlier
    sides = " and ".join(
        part
        for part in (
            f"{earlier} dated before {ctx.period_from.isoformat()}" if earlier else "",
            f"{later} dated after {ctx.period_to.isoformat()}" if later else "",
        )
        if part
    )
    bridge.items.append(
        BridgeItem(
            ExplanationCategory.TIMING,
            f"{len(outside)} line(s) dated outside the period under audit ({sides}), which "
            f"{against} appears not to include",
            -value,
            f"{_REGISTER_NAMES.get(register.kind, 'Register')}, invoice dates against the audit period "
            f"{ctx.period_from.isoformat()} to {ctx.period_to.isoformat()}. Drawn only because it "
            "narrows the difference; which period should carry these lines is the period check's "
            "question",
        )
    )


_REGISTER_NAMES = {
    DatasetKind.SALES_REGISTER: "Sales register",
    DatasetKind.PURCHASE_REGISTER: "Purchase register",
}


def net_vat_bridge(ctx: RuleContext) -> Bridge | None:
    """Output less input: the figure the taxpayer actually pays or reclaims.

    The one number on this screen that is money rather than a subtotal, and the
    reason the two sides are worth reconciling at all. It is built from the same
    boxes and the same registers as the sides below, so it never disagrees with
    them - what it adds is direction and scale. Output overstated and input
    overstated by the same amount is two large differences and no tax effect;
    output understated and input overstated is two large differences pointing
    the same way, and that is an assessment.

    Reconstructed from both registers, so it needs both. A case holding one
    register can still reconcile that side; it cannot state a net position, and
    saying so is better than netting against a half the file does not contain.
    """
    vat_return = ctx.vat_return()
    sales = ctx.register(DatasetKind.SALES_REGISTER)
    purchases = ctx.register(DatasetKind.PURCHASE_REGISTER)
    if vat_return is None or sales is None or purchases is None:
        return None

    # Box 16, as the return's own schema keys it. This read `net_vat_payable`
    # for a long time, which is the canonical name of a *column* a file may
    # carry and never a box key - so the lookup returned nothing on every
    # return ever parsed and the fallback below did all the work. The two
    # answers are close enough that nothing caught it: the fallback reaches the
    # same figure by subtraction wherever the return's own arithmetic holds,
    # and differs precisely where it does not, which is the case worth seeing.
    declared = vat_return.vat("net_vat_due")
    if declared is None:
        # The return states the two halves even where it does not state the
        # net, and the subtraction is ours to do rather than the taxpayer's to
        # be trusted on.
        output = vat_return.vat("standard_rated_sales")
        recoverable = vat_return.vat("standard_rated_purchases")
        if output is None or recoverable is None:
            return None
        declared = quantise(output - recoverable)

    return Bridge(
        kind=ReconciliationKind.NET_VAT,
        label="Net tax due or reclaimable",
        declared=declared,
        reconstructed=quantise(sales.total_vat - purchases.total_vat),
        declared_source="VAT return, net VAT payable",
        reconstructed_source="Output VAT less input VAT, both registers",
    )


BRIDGE_BUILDERS = (
    net_vat_bridge,
    sales_bridge,
    output_vat_bridge,
    purchase_bridge,
    input_vat_bridge,
)


def _outcome_for(ctx: RuleContext, bridge: Bridge | None, evidence: tuple[DocumentKind, ...]) -> RuleOutcome:
    if bridge is None:
        return not_run("The required datasets are not both present.")
    if bridge.declared is None or bridge.reconstructed is None:
        return not_run(f"{bridge.label}: the declared figure is not present in the return.")

    unexplained = bridge.unexplained
    metrics = {
        "declared": str(bridge.declared),
        "reconstructed": str(bridge.reconstructed),
        "raw_difference": str(bridge.raw_difference),
        "explained": str(bridge.explained),
        "unexplained": str(unexplained),
        "tolerance": str(ctx.tolerance.aggregate),
        **{
            f"explained_{index}": f"{item.label}: {item.amount}" for index, item in enumerate(bridge.items, 1)
        },
    }
    if ctx.tolerance.within_aggregate(unexplained):
        # Said differently when something had to be explained to get there. A
        # comparison that closed only once a million of lines dated outside
        # the period were named has not reconciled in the way one that agreed
        # outright has, and the sentence was the same for both.
        if bridge.items and not ctx.tolerance.within_aggregate(bridge.raw_difference):
            named = "; ".join(f"{item.label}: {item.amount}" for item in bridge.items)
            return passed(
                f"{bridge.label} reconciles within tolerance once the reconciling items are taken "
                f"out ({named}).",
                evaluated=1,
                **metrics,
            )
        return passed(f"{bridge.label} reconciles within tolerance.", evaluated=1, **metrics)

    tax = bridge.kind in (ReconciliationKind.OUTPUT_VAT, ReconciliationKind.INPUT_VAT)
    vat_impact = unexplained if tax else None
    return RuleOutcome(
        RuleStatus.EXCEPTION,
        f"{bridge.label}: SAR {abs(unexplained):,} remains unexplained after known reconciling items.",
        records_evaluated=1,
        # The row keeps its own figure whichever kind it is, because that is
        # what ranks it for sampling.
        exceptions=[ExceptionRecord(bridge.label, metrics, amount=unexplained, vat_impact=vat_impact)],
        # The rule does not. A VAT bridge's unexplained figure is tax, and it is
        # reported as tax one line down; reporting it here as well let the flag
        # that reads both purchase bridges add them together. The screen said
        # SAR 1,314,900.00 affected, which is 1,143,391.32 of unexplained
        # purchase value plus 171,508.68 of unexplained input tax - a number of
        # no kind at all, and larger than either thing it was made of.
        amount_affected=None if tax else unexplained,
        vat_impact=vat_impact,
        metrics=metrics,
    )


@rule(
    RuleSpec(
        "RC-SAL-001",
        "Sales value reconciles to the sales register",
        RuleCategory.RECONCILIATION,
        SALES_PAIR,
        Severity.CRITICAL,
        "Total sales declared on the return against the sum of the register.",
        evidence_hints=(DocumentKind.GENERAL_LEDGER, DocumentKind.TRIAL_BALANCE, DocumentKind.SALES_INVOICE),
        regulatory_tags=("taxable supplies", "output vat"),
    )
)
def sales_reconciliation(ctx: RuleContext) -> RuleOutcome:
    return _outcome_for(ctx, sales_bridge(ctx), (DocumentKind.GENERAL_LEDGER,))


@rule(
    RuleSpec(
        "RC-SAL-002",
        "Output VAT reconciles to the sales register",
        RuleCategory.RECONCILIATION,
        SALES_PAIR,
        Severity.CRITICAL,
        "Output VAT declared against the VAT charged in the register.",
        evidence_hints=(DocumentKind.SALES_INVOICE, DocumentKind.GENERAL_LEDGER),
        regulatory_tags=("output vat",),
    )
)
def output_vat_reconciliation(ctx: RuleContext) -> RuleOutcome:
    return _outcome_for(ctx, output_vat_bridge(ctx), (DocumentKind.SALES_INVOICE,))


@rule(
    RuleSpec(
        "RC-PUR-001",
        "Purchase value reconciles to the purchase register",
        RuleCategory.RECONCILIATION,
        PURCHASE_PAIR,
        Severity.HIGH,
        "Total purchases declared on the return against the sum of the register.",
        evidence_hints=(DocumentKind.GENERAL_LEDGER, DocumentKind.TRIAL_BALANCE),
        regulatory_tags=("input tax",),
    )
)
def purchase_reconciliation(ctx: RuleContext) -> RuleOutcome:
    return _outcome_for(ctx, purchase_bridge(ctx), (DocumentKind.GENERAL_LEDGER,))


@rule(
    RuleSpec(
        "RC-PUR-002",
        "Input VAT reconciles to the purchase register",
        RuleCategory.RECONCILIATION,
        PURCHASE_PAIR,
        Severity.HIGH,
        "Input VAT declared against the VAT in the register, after adding import and "
        "reverse-charge VAT which never appears on a purchase-register line.",
        evidence_hints=(DocumentKind.PURCHASE_INVOICE, DocumentKind.CUSTOMS_IMPORT),
        regulatory_tags=("input tax", "reverse charge", "import"),
    )
)
def input_vat_reconciliation(ctx: RuleContext) -> RuleOutcome:
    return _outcome_for(ctx, input_vat_bridge(ctx), (DocumentKind.PURCHASE_INVOICE,))
