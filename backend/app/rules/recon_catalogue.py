"""Every reconciliation the platform knows how to draw, and what each one means.

A reconciliation is not a finding. It is a test of whether two pieces of
evidence that should describe the same economic activity tell a coherent story,
and the purpose is never to force every source to equal every other source. It
is to define the comparable population, compute the relationship, name the
reconciling items that are legitimate, and isolate what is left.

That last step is where the value is and where the damage is. A residual of
SAR 4m means one thing when the two sides genuinely measure the same supplies
and nothing at all when they do not - and a screen that prints the number
without saying which case it is in has manufactured a finding out of an
incomparability. So every entry here carries, beside its inputs, the sentences
an auditor needs to read the answer: why the comparison is worth drawing, what
ordinarily explains a difference in it, what a clean result does and does not
prove, and what to do with a residual.

Those sentences are fixed. They are the same on every case, so they can be cited
in a report and argued with, which a sentence generated afresh each time could
not be. What varies per case is the figures, and the figures are Python's.

Three things gate a reconciliation, and they are not interchangeable:

    evidence     a document the case does not hold. The auditor can ask the
                 taxpayer for it, and the screen says which one
    mapping      something on the case nobody has settled yet - most often what
                 the trial balance accounts are for. Asking the taxpayer would
                 be absurd; the auditor settles it themselves
    capability   the platform cannot perform the analysis at all yet. Neither a
                 request nor a confirmation helps, and saying so plainly is the
                 only honest answer. The guide is explicit that this must not
                 turn into a document request

The catalogue is deliberately wider than what executes. A comparison declared
and reported as waiting on a fixed asset register is an honest statement of what
this platform would test given one; a comparison quietly absent is a coverage
claim nobody can check.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from ..domain.documents import DocumentKind
from ..investigation.enums import (
    DatasetKind,
    ReconciliationAvailability,
    ReconciliationKind,
    ReconciliationStatus,
)


class Blocker(StrEnum):
    """What kind of thing is in the way, which decides what to do about it."""

    #: A document the taxpayer has and the case does not.
    EVIDENCE = "EVIDENCE"
    #: Something on the case for the auditor to settle.
    MAPPING = "MAPPING"
    #: An analysis this platform cannot perform. Not a reason to write to
    #: anybody: the guide says so in terms, and a request sent because the
    #: engine is short of a feature wastes the taxpayer's time and the round.
    CAPABILITY = "CAPABILITY"
    #: Nothing is in the way. Another comparison on the case puts the same
    #: figure against more of what belongs beside it, and is drawn instead -
    #: see :attr:`ReconSpec.gives_way_to`. Recorded so the round says why this
    #: one has no figures, and never shown beside the one that replaced it.
    SUPERSEDED = "SUPERSEDED"


@dataclass(frozen=True, slots=True)
class Precondition:
    """Something that must be true before a comparison means anything."""

    key: str
    blocker: Blocker
    #: What is missing, in the auditor's words. Shown on the blocked list.
    says: str


#: Nothing reads a trial balance account until somebody has said what it is for.
#: The guide puts this first among its interpretation rules, and it is the one
#: precondition an auditor can clear without writing to anybody.
#: Said only where this comparison has no population at all - no account on the
#: chart confirmed as anything it reads. It used to be said whenever any account
#: anywhere on the chart was unclassified, which is why it names the whole chart:
#: an auditor who had settled the five revenue accounts the revenue comparison
#: reads saw this sentence over the salaries account.
#:
#: A chart that is part classified no longer reaches here. The comparison runs on
#: what was confirmed and the rest travels as value nobody has placed, which is
#: said on the bridge where the figures are.
ROLES_CONFIRMED = Precondition(
    key="ROLES_CONFIRMED",
    blocker=Blocker.MAPPING,
    says=(
        "No account on the trial balance has been classified as anything this comparison reads, "
        "so there is no population to put against the other side. Settle the accounts this "
        "comparison needs and it runs on them."
    ),
)

#: A balance that moved from 400 to 600 moved by 200 net, and that is all a
#: two-column trial balance can ever say. Two of the comparisons below need one
#: side of the movement on its own - what customers were billed, what stock went
#: out - and a net figure cannot answer either: a receivable that was billed a
#: million and collected a million moved by nothing.
#:
#: EVIDENCE rather than CAPABILITY, because the analysis is written and it is the
#: file that is short. No document is attached to it, so it never turns into a
#: request on its own: which trial balance to ask for is a judgement about the
#: taxpayer's system, and the sentence says what to ask for rather than assuming.
MOVEMENT_STATED = Precondition(
    key="MOVEMENT_STATED",
    blocker=Blocker.EVIDENCE,
    says=(
        "The trial balance does not state the period's debits and credits separately. This "
        "comparison needs one side of the movement on its own, and neither a change in balance "
        "nor a single net movement column can be taken apart into the two: an account billed a "
        "million and settled a million moved by nothing."
    ),
)

#: A bank total put straight against declared sales is the commonest way to
#: manufacture a finding from nothing: the credit side holds customer receipts,
#: transfers between the taxpayer's own accounts, loans, refunds and owner
#: funding, and only the first of those is consideration for a supply.
RECEIPTS_CLASSIFIED = Precondition(
    key="RECEIPTS_CLASSIFIED",
    blocker=Blocker.MAPPING,
    says=(
        "The credit side has not been read yet. Comparing it whole with declared sales would "
        "treat every loan, owner deposit and internal transfer as turnover. Review the readings "
        "on the bank statement and the comparison runs."
    ),
)

#: A register's own treatment column is the taxpayer's word in the taxpayer's
#: language. Reading `RC` or `عكسي` as the reverse charge needs a vocabulary,
#: and a vocabulary works for the registers it was written against.
TREATMENTS_CONFIRMED = Precondition(
    key="TREATMENTS_CONFIRMED",
    blocker=Blocker.CAPABILITY,
    says=(
        "Purchase lines have not been classified by VAT treatment. The register states a "
        "treatment in its own words, and nothing here reads those words into the return's boxes."
    ),
)

#: Whether a cost falls outside the business's economic activity is a judgement
#: about what was bought, which is the investigator's and not a keyword list's.
#: The reading exists: rule 15 asks it of every purchase description and an
#: auditor agrees or corrects each answer. So what this waits on is a mapping
#: on the case and not a capability the platform lacks - it was declared as
#: the latter long after the reading was built, and a precondition nothing can
#: satisfy holds the comparison on every case for ever.
#:
#: The comparison behind it has no builder yet, and once this is met it says
#: so - the order the bank payments comparison already takes. Which is why the
#: sentence below asks for the readings and promises nothing about what
#: follows them.
RESTRICTED_IDENTIFIED = Precondition(
    key="RESTRICTED_IDENTIFIED",
    blocker=Blocker.MAPPING,
    says=(
        "The purchase descriptions have not been read for deductibility yet. Which purchases "
        "may fall outside the business's economic activity is that reading's to establish, "
        "line by line on the purchase register, and until an auditor has agreed some of it "
        "there is no population here to measure."
    ),
)

#: Machinery, raw materials and goods for resale are the same column on a
#: customs register and three different questions afterwards.
GOODS_CLASSIFIED = Precondition(
    key="GOODS_CLASSIFIED",
    blocker=Blocker.CAPABILITY,
    says=(
        "Imported goods have not been classified into capital equipment, raw materials and goods "
        "for resale. Each belongs against a different part of the books."
    ),
)


#: Stock that left the warehouse, which is what the comparison against declared
#: supplies counts. The audit rule states it for goods and trading taxpayers,
#: and this is how that is established: not by asking an auditor to declare a
#: sector - there is no sector on this platform and inventing one would be a
#: jurisdiction-below-KSA assumption of exactly the kind the engine refuses -
#: but from the books themselves. A taxpayer whose confirmed accounts include
#: inventory, and whose inventory was credited during the period, moved goods.
#: One that has no inventory account, or has one that never moved, did not, and
#: the comparison has nothing to count.
#:
#: EVIDENCE rather than CAPABILITY, because the analysis is written and it is
#: the case that has nothing for it to read. No document is attached, so it
#: never turns into a request: a service business is not missing a document.
GOODS_MOVED = Precondition(
    key="GOODS_MOVED",
    blocker=Blocker.EVIDENCE,
    says=(
        "No account confirmed as inventory was credited during the period, so no stock left the "
        "warehouse for this to count. On a business that holds no stock there is nothing here to "
        "compare; on one that does, either the inventory accounts are not settled yet or the "
        "extract does not carry their credits."
    ),
)


class Asks(StrEnum):
    """Which way a difference has to fall before it is worth a question.

    Most comparisons conclude either way. Some do not, and the audit rules say
    so explicitly: what customers were billed is asked about only where it
    stands *above* the supplies declared, and stock released only where it
    stands above them too. The other direction on each has an ordinary
    explanation that is not evidence of anything - a supply settled in cash
    raises no receivable, and a business selling at a margin declares more than
    its stock cost - so reporting it as an unexplained difference would put a
    property of ordinary trading in front of an auditor as a question for the
    taxpayer.

    Declared on the spec rather than branched on in the runner, because it is a
    fact about what the comparison means and the registry is where those live.
    """

    EITHER_WAY = "EITHER_WAY"
    #: Only where the first of the two figures stands above the second.
    FIRST_ABOVE = "FIRST_ABOVE"
    #: Only where the second stands above the first.
    SECOND_ABOVE = "SECOND_ABOVE"


@dataclass(frozen=True, slots=True)
class ReconSpec:
    """One reconciliation: what it compares, what it needs, and what it means."""

    kind: ReconciliationKind
    title: str
    availability: ReconciliationAvailability
    #: Datasets without which there is nothing to compare.
    requires: frozenset[DatasetKind]
    #: Why an auditor draws this comparison at all.
    why: str
    #: What a clean result proves, and - the half that gets forgotten - what it
    #: does not. The guide's "audit meaning".
    means: str
    #: What ordinarily accounts for a difference here. Read before a residual is
    #: treated as anything: most differences on most cases are one of these.
    explains: tuple[str, ...] = ()
    #: What to do with a residual that survives them.
    next_step: str = ""
    #: The evidence worth asking for, and only if the residual is still open.
    request_if_unresolved: str = ""
    #: Conditions beyond the datasets.
    needs: tuple[Precondition, ...] = ()
    #: Document kinds that would let this run. Drives the blocked list, so an
    #: absence reads as "one upload buys you these three comparisons".
    unlocked_by: tuple[DocumentKind, ...] = ()
    #: Provisions the result may engage, for the regulatory layer to retrieve
    #: and verify. Never a citation on a finding by itself: the law does not say
    #: "reconcile document A to document B", and an article attached to a
    #: numerical difference would be a fabricated basis.
    legal: tuple[str, ...] = ()
    #: Which way a difference has to fall before it is a question. See
    #: :class:`Asks`.
    asks: Asks = Asks.EITHER_WAY
    #: What the other direction means, where only one of them is a question.
    #: Carried on the result as a note, so a difference that did not conclude
    #: says why rather than looking like one nobody looked at.
    other_way: str = ""
    #: Datasets of which the comparison needs any two, where it puts a family of
    #: files against each other rather than two named documents against one
    #: another. ``requires`` cannot say this: every dataset in it is needed.
    requires_two_of: frozenset[DatasetKind] = frozenset()
    #: What a difference that survives the explanations concludes as. A
    #: residual everywhere but where the figure counts something that should
    #: not exist at all - the same purchase on two files - which is not a
    #: shortfall and is reported as what it is. There, any of it concludes:
    #: its size says how much is at stake, not whether it happened, so no
    #: tolerance stands between it and the screen.
    differs_as: ReconciliationStatus = ReconciliationStatus.UNEXPLAINED
    #: The comparisons wherever drawn this one stands aside for: each puts the
    #: same declared figure against everything this one reads and more.
    #:
    #: Box 9 is the case that needs it. It declares services bought from abroad
    #: and goods whose tax the border deferred, so the box against either source
    #: alone is half a comparison - and drawn beside the box against both, the
    #: halves contradicted it. The services listing "matched" a box the
    #: deferred goods were missing from, and the goods "differed" by a figure
    #: that was their value less the services', which measures nothing. Where
    #: the whole comparison cannot be drawn, the part is still the strongest
    #: test the case supports, and it runs as before.
    gives_way_to: tuple[ReconciliationKind, ...] = ()
    #: The comparisons whose figures this one is made of, where it is made of
    #: others: a net position is output tax less input tax, so its residual is
    #: their residuals again, combined. Such a residual is read beside its
    #: components and never raised as an issue of its own.
    derived_from: tuple[ReconciliationKind, ...] = ()
    #: What the two figures are, as the columns over them are headed, where the
    #: pair is not a declaration put against a reconstruction. A books
    #: comparison headed its trial balance figure "Declared" - the books are
    #: not a declaration - and its return figure "Reconstructed", which nothing
    #: rebuilt. Named for the documents, in the order the figures are stored.
    sides: tuple[str, str] | None = None


#: The two registers against the return. The oldest comparisons on the platform
#: and still the ones that run on almost every case.
_CORE: tuple[ReconSpec, ...] = (
    ReconSpec(
        kind=ReconciliationKind.SALES,
        title="Sales register against the return's taxable sales",
        availability=ReconciliationAvailability.READY,
        requires=frozenset({DatasetKind.VAT_RETURN, DatasetKind.SALES_REGISTER}),
        why=(
            "Core declaration completeness: does the transaction population in the register "
            "support the taxable sales the return declares?"
        ),
        means=(
            "A match shows the register supports the filed sales population. It does not prove "
            "the register itself is complete - both could be short of the same supplies, and "
            "nothing here is independent of the taxpayer's own records."
        ),
        explains=(
            "Timing between invoice date and return period",
            "Credit notes reducing the declared figure",
            "Corrections made after the register was drawn",
            "Supplies under a treatment the register and the return classify differently",
        ),
        next_step=(
            "Register above return: investigate omitted or misclassified sales. Return above "
            "register: investigate a missing register population or a return-side adjustment."
        ),
        request_if_unresolved="The unmatched sales lines, or the return working paper.",
        unlocked_by=(DocumentKind.VAT_RETURN, DocumentKind.SALES_REGISTER),
        legal=("Art. 14",),
    ),
    ReconSpec(
        kind=ReconciliationKind.OUTPUT_VAT,
        title="Output tax charged against the return's output boxes",
        availability=ReconciliationAvailability.READY,
        requires=frozenset({DatasetKind.VAT_RETURN, DatasetKind.SALES_REGISTER}),
        why="Whether the tax on the register's supplies reaches the tax the return declares.",
        means=(
            "Read beside the sales comparison rather than alone. A base that differs with a tax "
            "that does not is a classification question; a tax that differs with a base that does "
            "not is a rate question."
        ),
        explains=(
            "Zero-rated and exempt supplies carrying no tax",
            "Credit notes",
            "Rounding across a large population",
        ),
        next_step="Compare against the sales base before concluding which side is wrong.",
        request_if_unresolved="The return working paper for the output boxes.",
        unlocked_by=(DocumentKind.VAT_RETURN, DocumentKind.SALES_REGISTER),
        legal=("Art. 14", "Art. 45"),
    ),
    ReconSpec(
        kind=ReconciliationKind.PURCHASE,
        title="Purchase register against the return's taxable purchases",
        availability=ReconciliationAvailability.READY,
        requires=frozenset({DatasetKind.VAT_RETURN, DatasetKind.PURCHASE_REGISTER}),
        why="Core consistency of the purchase population behind the input tax claimed.",
        means=(
            "A difference here is often legitimate: the return carries only the amounts that are "
            "tax-relevant, and the register carries everything bought. The comparison is worth "
            "reading as a bridge by treatment rather than as an equality."
        ),
        explains=(
            "Purchases carrying no recoverable tax",
            "Imports cleared at customs, which the register records without VAT",
            "Supplies accounted for under the reverse charge",
            "Timing and post-period adjustments",
        ),
        next_step="Bridge the difference by treatment before treating any of it as a residual.",
        request_if_unresolved="The return working paper, or the affected purchase population.",
        unlocked_by=(DocumentKind.VAT_RETURN, DocumentKind.PURCHASE_REGISTER),
        legal=("Art. 49",),
    ),
    ReconSpec(
        kind=ReconciliationKind.INPUT_VAT,
        title="Input tax claimed against the return's input boxes",
        availability=ReconciliationAvailability.READY,
        requires=frozenset({DatasetKind.VAT_RETURN, DatasetKind.PURCHASE_REGISTER}),
        why="Whether the tax the register records is the tax the return reclaims.",
        means=(
            "Import and reverse-charge VAT appear on the return and not on the invoice line, so "
            "they are added as reconciling items before anything is called a difference. Without "
            "that every compliant importer would show a shortfall."
        ),
        explains=(
            "Import VAT paid at the border",
            "VAT accounted for under the reverse charge",
            "Input tax the taxpayer chose not to claim",
            "Blocked or restricted input tax",
        ),
        next_step="Establish which treatment the residual sits in before testing deductibility.",
        request_if_unresolved="The affected invoices, or the return working paper.",
        unlocked_by=(DocumentKind.VAT_RETURN, DocumentKind.PURCHASE_REGISTER),
        legal=("Art. 49", "Art. 50"),
    ),
    ReconSpec(
        kind=ReconciliationKind.NET_VAT,
        title="Net tax due against both registers",
        availability=ReconciliationAvailability.READY,
        derived_from=(ReconciliationKind.OUTPUT_VAT, ReconciliationKind.INPUT_VAT),
        requires=frozenset(
            {DatasetKind.VAT_RETURN, DatasetKind.SALES_REGISTER, DatasetKind.PURCHASE_REGISTER}
        ),
        why=(
            "The only figure on this screen that is money rather than a subtotal, and the reason "
            "the two sides are worth reconciling at all."
        ),
        means=(
            "Direction and scale. Output overstated and input overstated by the same amount is "
            "two large differences and no tax effect; output understated and input overstated is "
            "two differences pointing the same way, and that is an assessment."
        ),
        explains=("Everything explaining either side above",),
        next_step="Read the sides before the net: the net says how much, the sides say where.",
        request_if_unresolved="Nothing on its own. Resolve the sides.",
        unlocked_by=(
            DocumentKind.VAT_RETURN,
            DocumentKind.SALES_REGISTER,
            DocumentKind.PURCHASE_REGISTER,
        ),
        legal=("Art. 45",),
    ),
)


#: Goods across the border. Independent evidence, in the strong sense: nobody in
#: the taxpayer's business wrote a customs declaration.
_BORDER: tuple[ReconSpec, ...] = (
    ReconSpec(
        kind=ReconciliationKind.IMPORT_VAT_VS_RETURN,
        title="Import VAT at the border against the return",
        availability=ReconciliationAvailability.READY,
        requires=frozenset({DatasetKind.VAT_RETURN, DatasetKind.CUSTOMS_IMPORT}),
        why=(
            "Whether the import tax the return reclaims is supported by tax actually assessed at "
            "the border. Nothing in the purchase register carries it, so the customs register is "
            "often the only thing on the case that can support the figure."
        ),
        means=(
            "A return above the customs support needs investigating. A return below it may simply "
            "be timing or tax the taxpayer chose not to claim, and is the weaker signal of the "
            "two."
        ),
        explains=(
            "Import VAT deferred and accounted for through the return rather than paid at customs",
            "Declarations cleared in one period and claimed in the next",
            "Import tax that is not recoverable",
        ),
        next_step="Separate the treatments before reading the residual as a claim without support.",
        request_if_unresolved="The affected declarations, or the return working paper.",
        unlocked_by=(DocumentKind.CUSTOMS_IMPORT, DocumentKind.VAT_RETURN),
        legal=("Art. 41", "Art. 42", "Art. 43", "Art. 44", "Art. 49"),
    ),
    ReconSpec(
        kind=ReconciliationKind.IMPORTS_VS_PURCHASES,
        title="Import declarations against the purchases that record them",
        availability=ReconciliationAvailability.READY,
        requires=frozenset({DatasetKind.CUSTOMS_IMPORT, DatasetKind.PURCHASE_REGISTER}),
        why="Whether goods that crossed the border reached the taxpayer's purchase records.",
        means=(
            "Each declaration is looked for among the purchases bought from suppliers the auditor "
            "agreed sell the taxpayer goods from abroad: by a document number both files state, by "
            "the same value, or paired by date with what is left. Value differences are expected "
            "and are not the point - customs assesses a value that includes freight and insurance "
            "to the border, and an invoice states what the supplier charged. What is worth reading "
            "is a declaration with no purchase behind it at all, and, the other way, goods bought "
            "from abroad that no declaration shows crossing the border."
        ),
        explains=(
            "Customs value against invoice value: freight, insurance and duty",
            "Foreign currency converted on different dates",
            "Goods cleared in one period and invoiced in another",
            "One invoice cleared in several shipments, or one shipment covering several invoices",
        ),
        next_step=(
            "Work from the declarations with no purchase record rather than from a value difference. "
            "A declaration with no purchase record is a question; a value gap usually is not. Where "
            "the card says suppliers have not been placed, settle them first: until then a "
            "declaration they could be the purchase for is not called unrecorded."
        ),
        request_if_unresolved="The supplier invoices for the declarations with no purchase record.",
        unlocked_by=(DocumentKind.CUSTOMS_IMPORT, DocumentKind.PURCHASE_REGISTER),
        legal=("Art. 49",),
        # Read this way only where it stands in for the matching: the whole
        # register against the declarations, which a register of home
        # purchases stands above on every case. Read both ways, the project
        # company's 185 million of domestic purchases arrived as 184.8 million
        # unexplained. The matching says which way it asks on its own bridge.
        asks=Asks.SECOND_ABOVE,
        other_way=(
            "A purchase register above the declarations holds what was bought at home as well, "
            "which no declaration covers. Only declarations standing above the register say that "
            "goods crossed the border that no purchase records."
        ),
    ),
    ReconSpec(
        kind=ReconciliationKind.IMPORTS_PAID_VS_RETURN,
        title="Imports cleared with VAT paid at the border, against the box that declares them",
        availability=ReconciliationAvailability.READY,
        requires=frozenset({DatasetKind.VAT_RETURN, DatasetKind.CUSTOMS_IMPORT}),
        why=(
            "Input tax on an import is deductible against the value the border assessed. The "
            "declaration is the authority's own record of that value, so a box standing above it "
            "is a deduction resting on something customs did not see."
        ),
        means=(
            "The two directions are not the same statement. The box above the declarations is "
            "value deducted that no clearance supports - the direction worth asking about, and "
            "the one this rule exists for. The declarations above the box are imports that "
            "cleared and were not deducted, which costs the taxpayer rather than the authority "
            "and is ordinarily a timing or eligibility matter."
        ),
        explains=(
            "Duty and other charges assessed at the border, which the invoice never carried",
            "Goods cleared in one period and deducted in another",
            "Imports not deducted at all, because the input tax was not recoverable",
        ),
        next_step=(
            "Where the box stands above the declarations, work the excess: it is value claimed "
            "with no clearance behind it, not a valuation difference."
        ),
        request_if_unresolved=(
            "The customs clearance documents for the period, and the supplier invoices behind them."
        ),
        asks=Asks.FIRST_ABOVE,
        other_way=(
            "Declarations above the box is not a question. Imports that cleared and were not "
            "deducted cost the taxpayer the input tax rather than the authority the output tax, "
            "and the ordinary reasons are a clearance in one period deducted in another or tax "
            "that was never recoverable to begin with."
        ),
        unlocked_by=(DocumentKind.CUSTOMS_IMPORT, DocumentKind.VAT_RETURN),
        legal=("Art. 49",),
    ),
    ReconSpec(
        kind=ReconciliationKind.IMPORTS_DEFERRED_VS_RETURN,
        title="Imports cleared with VAT deferred, against the box that declares them",
        availability=ReconciliationAvailability.READY,
        requires=frozenset({DatasetKind.VAT_RETURN, DatasetKind.CUSTOMS_IMPORT}),
        why=(
            "Where the border collected no tax, the taxpayer accounts for it on the return "
            "instead. Nothing was paid at clearance, so the return is the only record that the "
            "tax was ever accounted for at all - and the declarations are the only independent "
            "measure of how much should have been."
        ),
        means=(
            "Kept apart from the paid regime rather than added to it. The tax moves differently "
            "through each - collected and reclaimed against declared and reclaimed in the same "
            "return - and one comparison against both boxes together would net a shortfall in "
            "one against an excess in the other and report a case that ties."
        ),
        explains=(
            "Services received from non-residents, declared in the same box under the reverse "
            "charge and never in a customs extract",
            "Duty and other charges assessed at the border, which the invoice never carried",
            "Goods cleared in one period and accounted for in another",
            "A declaration on which the border collected nothing for a reason other than "
            "deferral, such as an exemption or a suspended regime",
        ),
        next_step=(
            "Where the box stands above the declarations, work the excess. The same box declares "
            "services received from non-residents, which no customs extract carries, so the "
            "reverse-charge listing - where the taxpayer filed one - is what separates services "
            "from goods with no deferred clearance behind them."
        ),
        request_if_unresolved=(
            "The customs clearance documents for the period, the deferral authorisation, and the "
            "listing of purchases accounted for under the reverse charge."
        ),
        asks=Asks.FIRST_ABOVE,
        other_way=(
            "Declarations above the box is not a question. The schedule asks about this "
            "comparison only where the return is higher, as it does where the tax was paid at "
            "the border. The ordinary reasons for the other direction are goods cleared in one "
            "period and accounted for in another, and a declaration on which the border "
            "collected nothing for a reason other than deferral."
        ),
        unlocked_by=(DocumentKind.CUSTOMS_IMPORT, DocumentKind.VAT_RETURN),
        legal=("Art. 49",),
        # Rule 25 as the schedule writes it, and the direction is the schedule's.
        # Where the services listing is on the case too, the box against both
        # sources asks the same question with the services taken out - and
        # drawn beside it this one's difference was the goods' value less the
        # services', which measures nothing, under a note reading the box's
        # shortfall as no question while the wider comparison raised it.
        gives_way_to=(ReconciliationKind.REVERSE_CHARGE_BOX_VS_SOURCES,),
    ),
    ReconSpec(
        kind=ReconciliationKind.IMPORTS_VALUE_VS_RETURN,
        title="Imports declared at customs, against both import boxes together",
        availability=ReconciliationAvailability.READY,
        requires=frozenset({DatasetKind.VAT_RETURN, DatasetKind.CUSTOMS_IMPORT}),
        why=(
            "Did the goods that crossed the border reach the return at all? The two comparisons "
            "above answer it per regime and need the VAT each declaration carried to tell the "
            "regimes apart. A customs extract that states only the value assessed cannot be "
            "split, and without this the return is compared against nothing - a taxpayer "
            "declaring no imports while the customs system holds declarations is reported as a "
            "comparison that could not be made."
        ),
        means=(
            "The two boxes are netted, which the regime comparisons deliberately refuse to do. "
            "They refuse because a shortfall in one regime would hide an excess in the other; "
            "here there is no column that tells the regimes apart, so there are no two figures "
            "for one to hide behind the other. What this cannot say is which box a difference "
            "belongs in, and it says so rather than choosing."
        ),
        explains=(
            "Duty and other charges assessed at the border, which the invoice never carried",
            "Goods cleared in one period and accounted for in another",
            "Imports made by another party on declarations naming this taxpayer",
        ),
        next_step=(
            "Where the declarations stand above the boxes, that is import value the return does "
            "not account for under either regime. Ask for the customs extract with its tax "
            "column so the two regimes can be told apart, and for the clearance documents."
        ),
        request_if_unresolved=(
            "The customs clearance documents for the period, and a customs extract stating the "
            "tax collected on each declaration."
        ),
        unlocked_by=(DocumentKind.CUSTOMS_IMPORT, DocumentKind.VAT_RETURN),
        legal=("Art. 49",),
        # Drawn only where the regimes cannot be told apart. Where they can, the
        # two regime comparisons say this and more, and the builder stands aside;
        # declared here so the round records that rather than a missing side.
        gives_way_to=(
            ReconciliationKind.IMPORTS_PAID_VS_RETURN,
            ReconciliationKind.IMPORTS_DEFERRED_VS_RETURN,
        ),
    ),
    ReconSpec(
        kind=ReconciliationKind.EXPORTS_VS_RETURN,
        title="Export declarations against the return's export sales",
        availability=ReconciliationAvailability.PARTIAL,
        requires=frozenset({DatasetKind.VAT_RETURN, DatasetKind.CUSTOMS_EXPORT}),
        why=(
            "Zero rating means nothing was charged. The export declaration is the evidence that "
            "the goods actually left, and without it a zero-rated sale is an ordinary standard-"
            "rated one."
        ),
        means=(
            "Not an equality, and only one direction concludes. The box above customs is the "
            "part of the export claim no declaration supports - ordinary where services were "
            "exported, and the Art. 33 evidence question where they were not. The residual "
            "bounds a population rather than measuring an error, and nothing here says which of "
            "its causes applies. Customs above the box is a different statement and not this "
            "rule's question; where the concern is a supply that reached no declaration at all, "
            "that is the export register against the sales register."
        ),
        explains=(
            "Exported services and international transport, declared in the same box and never "
            "crossing a border on a declaration",
            "Goods shipped in one period and invoiced in another",
            "Customs value against commercial value",
            "Goods exported through an agent or on a customer's own declaration",
        ),
        next_step=(
            "Take the residual as the population to work, not as a figure to assess. Where the "
            "box exceeds customs, establish what part of it is services before testing the rest "
            "against the evidence conditions for zero rating."
        ),
        request_if_unresolved="The customs, commercial and transport evidence for the affected supplies.",
        asks=Asks.FIRST_ABOVE,
        other_way=(
            "Customs above the box is not this rule's question. The schedule asks only where the "
            "return is higher, and the ordinary causes of the other direction do not turn on what "
            "was declared: goods exported on a customer's own declaration or through an agent, a "
            "shipment cleared in one period and invoiced in another, and the customs value "
            "against the commercial one. Goods that left the country may also be declared and "
            "simply not as exports - as standard-rated supplies carrying tax in full - which is "
            "the opposite of a shortfall. Where the concern is that they reached no declaration "
            "at all, that is the export register against the sales register, which is the "
            "comparison built to find a missing sale."
        ),
        unlocked_by=(DocumentKind.CUSTOMS_EXPORT, DocumentKind.VAT_RETURN),
        legal=("Art. 32", "Art. 33"),
    ),
    ReconSpec(
        kind=ReconciliationKind.EXPORTS_VS_SALES,
        sides=("Sales register", "Export declarations"),
        title="Export declarations against the sales register",
        availability=ReconciliationAvailability.READY,
        requires=frozenset({DatasetKind.CUSTOMS_EXPORT, DatasetKind.SALES_REGISTER}),
        why="Whether goods exported through customs are represented in the taxpayer's sales records.",
        means=(
            "An unmatched export may be a missing sale, and may equally be a structural or timing "
            "difference. It opens an export-completeness question rather than settling one."
        ),
        explains=(
            "Shipment and invoice falling in different periods",
            "Customs valuation against commercial valuation",
            "Goods exported on a customer's account or through an agent",
            "References that do not carry across between the two systems",
        ),
        next_step="Work the unmatched declarations; the totals will differ for valuation reasons alone.",
        request_if_unresolved="The commercial invoice or sales detail for the unmatched exports.",
        # The sales charging no VAT include exempt and other zero-rated supplies
        # that never crossed a border, so their standing above the declarations
        # is what they are. The question is the other way.
        asks=Asks.SECOND_ABOVE,
        other_way=(
            "Sales charging no VAT above the declarations include exempt supplies and zero-rated "
            "supplies that never left the Kingdom. Only declarations standing above them say that "
            "goods left that no untaxed sale records."
        ),
        unlocked_by=(DocumentKind.CUSTOMS_EXPORT, DocumentKind.SALES_REGISTER),
        legal=("Art. 32", "Art. 33"),
    ),
    ReconSpec(
        kind=ReconciliationKind.TAXPAYER_EXPORTS_VS_CUSTOMS,
        sides=("Export listing", "Export declarations"),
        title="The taxpayer's export listing against the declarations customs cleared",
        availability=ReconciliationAvailability.READY,
        requires=frozenset({DatasetKind.TAXPAYER_EXPORTS, DatasetKind.CUSTOMS_EXPORT}),
        why=(
            "Whether the taxpayer's own account of what they exported matches what the border "
            "recorded leaving."
        ),
        means=(
            "Two parties describing the same movements. A listing that exceeds the declarations "
            "claims exports customs has no record of, and zero rating rests on the customs "
            "evidence; declarations the listing omits are movements the taxpayer's own books do "
            "not account for."
        ),
        explains=(
            "Shipment and invoice falling in different periods",
            "Customs valuation against commercial valuation",
            "Consolidated declarations covering several of the listing's lines",
            "Exports cleared by an agent under their own reference",
        ),
        next_step=(
            "Work the lines on one side with nothing on the other. The totals differ for "
            "valuation reasons alone, so the residual is a population rather than an assessment."
        ),
        request_if_unresolved="The customs declarations for the exports the listing claims.",
        unlocked_by=(DocumentKind.TAXPAYER_EXPORTS, DocumentKind.CUSTOMS_EXPORT),
        legal=("Art. 32", "Art. 33"),
    ),
    ReconSpec(
        kind=ReconciliationKind.TAXPAYER_EXPORTS_VS_SALES,
        sides=("Export listing", "Sales register"),
        title="The taxpayer's export listing against their sales register",
        availability=ReconciliationAvailability.READY,
        requires=frozenset({DatasetKind.TAXPAYER_EXPORTS, DatasetKind.SALES_REGISTER}),
        why="Whether the supplies the taxpayer calls exports appear in the sales they recorded.",
        means=(
            "Both documents are the taxpayer's own, so a difference here is internal: the same "
            "supply described twice and not the same way. It is a bookkeeping question before it "
            "is a tax one, which is what separates it from the comparison against customs."
        ),
        explains=(
            "Export sales recorded in the register under a different reference",
            "The listing covering a period the register does not",
            "Supplies invoiced in one currency and listed in another",
        ),
        next_step=(
            "Reconcile line by line before treating the totals as a shortfall; two of the "
            "taxpayer's own files should agree, and where they do not the question is which is right."
        ),
        request_if_unresolved="The sales invoices behind the exports the listing carries.",
        unlocked_by=(DocumentKind.TAXPAYER_EXPORTS, DocumentKind.SALES_REGISTER),
        legal=("Art. 32", "Art. 33"),
    ),
    ReconSpec(
        kind=ReconciliationKind.TAXPAYER_IMPORTS_VS_CUSTOMS,
        sides=("Import listing", "Import declarations"),
        title="The taxpayer's import listing against the declarations customs cleared",
        availability=ReconciliationAvailability.READY,
        requires=frozenset({DatasetKind.TAXPAYER_IMPORTS, DatasetKind.CUSTOMS_IMPORT}),
        why=(
            "Whether the taxpayer's own account of what they imported matches what the border "
            "recorded arriving."
        ),
        means=(
            "Import VAT is deductible on what the taxpayer imported, and the declaration is the "
            "evidence of it. A listing claiming imports customs has no declaration for is input "
            "tax with nothing behind it."
        ),
        explains=(
            "Clearance and invoice falling in different periods",
            "Customs valuation including duty where the listing does not",
            "Goods cleared by an agent or a freight forwarder under their own reference",
        ),
        next_step="Work the unmatched lines; the totals differ for valuation reasons alone.",
        request_if_unresolved="The customs declarations for the imports the listing claims.",
        unlocked_by=(DocumentKind.TAXPAYER_IMPORTS, DocumentKind.CUSTOMS_IMPORT),
        legal=("Art. 47",),
    ),
    ReconSpec(
        kind=ReconciliationKind.TAXPAYER_IMPORTS_VS_PURCHASES,
        sides=("Import listing", "Purchase register"),
        title="The taxpayer's import listing against their purchase register",
        availability=ReconciliationAvailability.READY,
        requires=frozenset({DatasetKind.TAXPAYER_IMPORTS, DatasetKind.PURCHASE_REGISTER}),
        why="Whether the purchases the taxpayer calls imports appear in the purchases they recorded.",
        means=(
            "Both are the taxpayer's own files, so a difference is internal before it is a tax "
            "question - the same purchase described twice and not the same way."
        ),
        explains=(
            "Imports recorded in the register under the supplier rather than the declaration",
            "The listing covering a period the register does not",
            "Purchases invoiced in one currency and listed in another",
        ),
        next_step=(
            "Reconcile line by line. Two of the taxpayer's own files should agree, and where "
            "they do not the question is which is right."
        ),
        request_if_unresolved="The supplier invoices behind the imports the listing carries.",
        unlocked_by=(DocumentKind.TAXPAYER_IMPORTS, DocumentKind.PURCHASE_REGISTER),
        legal=("Art. 47",),
    ),
)


#: The taxpayer's own books. Independent of the registers, and useless until an
#: auditor has said what the accounts are for.
_BOOKS: tuple[ReconSpec, ...] = (
    ReconSpec(
        kind=ReconciliationKind.BOOKS_REVENUE,
        sides=("Trial balance", "Sales register"),
        title="Revenue, advances and other income in the books against sales",
        availability=ReconciliationAvailability.READY,
        requires=frozenset({DatasetKind.TRIAL_BALANCE, DatasetKind.SALES_REGISTER}),
        why=(
            "An independent completeness check over revenue: can what the books recorded be "
            "explained by domestic sales, exports, advances taken and identified other income?"
        ),
        means=(
            "Revenue in the books above the VAT populations is a completeness question, not "
            "undeclared sales. Exports, other income, advances, timing and accounting-only "
            "entries all sit in the gap before anything unexplained does."
        ),
        explains=(
            "Zero-rated, exempt and out-of-scope revenue",
            "Other income that is not a taxable supply",
            "Money taken before the supply, which is billed before it is earned",
            "Accounting entries with no supply behind them",
            "Revenue recognised in a period the register bills in another",
        ),
        next_step=(
            "Explain exports and other income first. Only the residual after those moves to a "
            "revenue-completeness question."
        ),
        request_if_unresolved="The mapped revenue accounts from the general ledger.",
        needs=(ROLES_CONFIRMED,),
        unlocked_by=(DocumentKind.TRIAL_BALANCE, DocumentKind.SALES_REGISTER),
        legal=("Art. 14", "Art. 32", "Art. 33"),
    ),
    ReconSpec(
        kind=ReconciliationKind.BOOKS_REVENUE_VS_RETURN,
        sides=("Trial balance", "VAT return"),
        title="Revenue, advances and other income in the books against the return",
        availability=ReconciliationAvailability.READY,
        requires=frozenset({DatasetKind.TRIAL_BALANCE, DatasetKind.VAT_RETURN}),
        why=(
            "The books are an account of what the business earned that nobody compiled for a "
            "return, and this is the one comparison that puts them against the return itself "
            "rather than against the register. A register can be complete against the books and "
            "still not be what was filed."
        ),
        means=(
            "Three populations on the books' side, because the return should carry all three: "
            "revenue, money taken before the supply - whose tax point can fall on the payment "
            "while the accounts still hold it as a liability - and income the books call other, "
            "which is not outside the tax for being called that. A difference either way is a "
            "question for the taxpayer and not a finding: the books and the return are prepared "
            "on different bases and the gap is where the reasons live."
        ),
        explains=(
            "Money taken before the supply, declared when it was paid",
            "Other income whose treatment nobody has established",
            "Zero-rated, exempt and out-of-scope revenue",
            "Sales returns the return's boxes are already net of",
            "Revenue recognised in a period the return declares in another",
        ),
        next_step=(
            "Settle what the other income and the advances are before reading the residual. "
            "Only what is left after those is a question about completeness."
        ),
        request_if_unresolved="The general ledger entries behind the revenue and other income accounts.",
        needs=(ROLES_CONFIRMED,),
        unlocked_by=(DocumentKind.TRIAL_BALANCE, DocumentKind.VAT_RETURN),
        legal=("Art. 14", "Art. 20", "Art. 23"),
    ),
    ReconSpec(
        kind=ReconciliationKind.BOOKS_OUTPUT_VAT,
        sides=("VAT return", "Trial balance"),
        title="The output VAT control account against the return",
        availability=ReconciliationAvailability.READY,
        requires=frozenset({DatasetKind.TRIAL_BALANCE, DatasetKind.VAT_RETURN}),
        why="An accounting-side control over the output tax declared.",
        means=(
            "The control account holds more than tax on sales. Separating the non-sales entries "
            "is part of the comparison, not something to do after it."
        ),
        explains=(
            "Manual journals",
            "Credit notes posted to the control account",
            "Reverse-charge and import entries",
            "Prior-period liabilities still sitting in the account",
        ),
        next_step="Build the movement before reading a balance difference as an error.",
        request_if_unresolved="The output VAT control account detail from the ledger.",
        needs=(ROLES_CONFIRMED,),
        unlocked_by=(DocumentKind.TRIAL_BALANCE, DocumentKind.VAT_RETURN),
        legal=("Art. 45", "Art. 14"),
    ),
    ReconSpec(
        kind=ReconciliationKind.BOOKS_INPUT_VAT,
        sides=("VAT return", "Trial balance"),
        title="The input VAT control account against the return",
        availability=ReconciliationAvailability.READY,
        requires=frozenset({DatasetKind.TRIAL_BALANCE, DatasetKind.VAT_RETURN}),
        why="An accounting-side control over the input tax claimed.",
        means=(
            "An unexplained residual may be a posting issue, a classification issue or a claim "
            "issue, and the account mapping has to be settled before any of the three can be told "
            "apart."
        ),
        explains=(
            "Import and reverse-charge VAT",
            "Non-deductible tax posted to the same account",
            "Corrections and journals",
            "Prior periods",
        ),
        next_step="Separate the non-claim entries, then test what remains against the return.",
        request_if_unresolved="The input VAT control account detail from the ledger.",
        needs=(ROLES_CONFIRMED,),
        unlocked_by=(DocumentKind.TRIAL_BALANCE, DocumentKind.VAT_RETURN),
        legal=("Art. 49", "Art. 50"),
    ),
    ReconSpec(
        kind=ReconciliationKind.BOOKS_NET_VAT,
        sides=("VAT return", "Trial balance"),
        title="The net VAT position in the books against the return",
        availability=ReconciliationAvailability.READY,
        derived_from=(ReconciliationKind.BOOKS_OUTPUT_VAT, ReconciliationKind.BOOKS_INPUT_VAT),
        requires=frozenset({DatasetKind.TRIAL_BALANCE, DatasetKind.VAT_RETURN}),
        why="Ties the accounting VAT position to the net position that was filed.",
        means=(
            "Only one direction concludes, and the audit rule says which: the books showing more "
            "owed than the return declared. A closing liability is not the same thing as a "
            "period's return liability, so this comparison needs a roll-forward before a "
            "difference means anything at all. Read the basis before the figure: where the books "
            "keep a net VAT account this is what the taxpayer stated, and where they do not it is "
            "the output and input control accounts set against each other, which is the "
            "comparison assembling a figure the books never posted."
        ),
        explains=(
            "The opening balance carried in",
            "Payments made and refunds received during the period",
            "Prior-period liabilities",
            "Journals and corrections",
            "A net position the books never posted, worked out at period end",
        ),
        next_step=(
            "Build the roll-forward. A raw balance difference here is almost always the opening position."
        ),
        request_if_unresolved="The VAT control account history, with payments and refunds.",
        asks=Asks.SECOND_ABOVE,
        other_way=(
            "The return above the books is not a question. The audit rule asks only where the "
            "difference is in the authority's favour, and this is the other one: the taxpayer "
            "declared more tax than their own books carry, which costs them rather than the "
            "authority. The ordinary causes are the ones this comparison already names - an "
            "opening balance carried in, payments made or refunds received during the period, a "
            "prior-period liability - and a taxpayer who has over-declared is not a taxpayer to "
            "write to about it."
        ),
        needs=(ROLES_CONFIRMED,),
        unlocked_by=(DocumentKind.TRIAL_BALANCE, DocumentKind.VAT_RETURN),
        legal=("Art. 45",),
    ),
    ReconSpec(
        kind=ReconciliationKind.BOOKS_FIXED_ASSETS,
        sides=("Import declarations", "Trial balance"),
        title="Capital imports against fixed-asset movement in the books",
        # READY since the goods question exists. It was PARTIAL and could never
        # become anything else: GOODS_CLASSIFIED returned False on every case,
        # so this comparison was declared, listed, and had never once run.
        availability=ReconciliationAvailability.READY,
        requires=frozenset({DatasetKind.CUSTOMS_IMPORT, DatasetKind.TRIAL_BALANCE}),
        why="Whether imported capital equipment reached the asset records.",
        means=(
            "A gap can be an entirely legitimate capitalisation difference. It becomes meaningful "
            "only when the asset cannot be bridged at all. The full bridge runs through a fixed "
            "asset register, which this platform does not read yet - what runs now is the outer "
            "two legs."
        ),
        explains=(
            "Freight, installation and other costs capitalised with the asset",
            "Locally bought additions in the same accounts",
            "Assets still in capital work in progress",
            "Disposals and depreciation inside the same movement",
        ),
        next_step=(
            "Reconcile the period's movement by asset class rather than additions against a closing balance."
        ),
        request_if_unresolved="The fixed asset register or additions schedule.",
        # Additions take in what was bought at home beside what was imported, so
        # their standing above the imports is ordinary. Imports above them are
        # equipment that crossed the border and reached no asset account.
        asks=Asks.FIRST_ABOVE,
        other_way=(
            "Additions above the capital imports are what was bought at home and capitalised "
            "beside them. Only imports standing above the additions say equipment crossed the "
            "border and reached no asset account."
        ),
        needs=(GOODS_CLASSIFIED, ROLES_CONFIRMED),
        unlocked_by=(DocumentKind.CUSTOMS_IMPORT, DocumentKind.TRIAL_BALANCE),
        legal=("Art. 41", "Art. 42", "Art. 43", "Art. 44", "Art. 49"),
    ),
    ReconSpec(
        kind=ReconciliationKind.BOOKS_INVENTORY,
        sides=("Trial balance", "Purchase register"),
        title="Purchases and inventory movement against cost of sales",
        availability=ReconciliationAvailability.PARTIAL,
        requires=frozenset({DatasetKind.PURCHASE_REGISTER, DatasetKind.TRIAL_BALANCE}),
        why=(
            "Explains a purchase-to-sales imbalance: were the goods bought consumed, sold, or "
            "still held? High purchases against low sales is entirely legitimate if stock built."
        ),
        means=(
            "This tests the taxpayer's likeliest explanation rather than looking for an error. A "
            "stock build that reconciles closes the question; one that does not keeps it open."
        ),
        explains=(
            "Stock built during the period",
            "Write-offs and scrap",
            "Goods in production or work in progress",
            "Landed cost differences between the register and the books",
        ),
        next_step="Where the roll-forward does not close, the inventory ledger is the next evidence.",
        request_if_unresolved="The inventory ledger, or the cost of sales account detail.",
        needs=(ROLES_CONFIRMED,),
        unlocked_by=(DocumentKind.PURCHASE_REGISTER, DocumentKind.TRIAL_BALANCE),
        legal=("Art. 49",),
    ),
    ReconSpec(
        kind=ReconciliationKind.BOOKS_RECEIVABLES,
        sides=("Trial balance", "VAT return"),
        title="What customers were billed against sales declared, tax included",
        availability=ReconciliationAvailability.READY,
        requires=frozenset({DatasetKind.TRIAL_BALANCE, DatasetKind.VAT_RETURN}),
        why=(
            "The receivables account is where a credit sale lands whatever the register says, so "
            "the period's debits on it are an independent count of what was billed - drawn from "
            "the books rather than from the population the return was compiled from."
        ),
        means=(
            "Billings, not revenue: the debit side of a receivable is the gross invoiced amount "
            "including tax, which is why it goes against sales including VAT and not against the "
            "net boxes. It is also not every sale. A business that takes cash never debits a "
            "receivable for it, so the books side reads low by exactly the cash trade and that "
            "shortfall is the expected shape rather than a finding."
        ),
        explains=(
            "Cash and card sales that never pass through a receivable",
            "Non-trade debtors posted to the same account group",
            "Invoices raised in the period for supplies declared in another",
            "Bad debts and write-offs posted against the debit side",
        ),
        next_step=(
            "Establish the cash-sale proportion before reading the difference. Only a receivables "
            "side above declared sales points the other way, and that is the one worth pursuing."
        ),
        request_if_unresolved="The receivables ledger showing the period's invoicing.",
        needs=(ROLES_CONFIRMED, MOVEMENT_STATED),
        asks=Asks.FIRST_ABOVE,
        other_way=(
            "Customers billed below the supplies declared is ordinary and is not a question. A "
            "supply settled in cash, by card or by offset raises no receivable at all, so a "
            "taxpayer with any counter trade bills less through the ledger than they declare - "
            "and the size of that gap is a property of how they sell rather than of what they "
            "filed."
        ),
        unlocked_by=(DocumentKind.TRIAL_BALANCE, DocumentKind.VAT_RETURN),
        legal=("Art. 20", "Art. 45"),
    ),
    ReconSpec(
        kind=ReconciliationKind.BOOKS_INVENTORY_VS_SALES,
        sides=("Trial balance", "VAT return"),
        title="Stock that left the warehouse against supplies declared",
        availability=ReconciliationAvailability.READY,
        requires=frozenset({DatasetKind.TRIAL_BALANCE, DatasetKind.VAT_RETURN}),
        why=(
            "Goods leaving stock and no supply declared for them is the shape of an unrecorded "
            "sale. Inventory credits count what went out of the door from the books' own side, "
            "independently of anything the sales register was compiled from."
        ),
        means=(
            "The two sides are on different bases and the comparison is a bound, not an equality: "
            "stock is credited at cost and a supply is declared at its selling price, so a trading "
            "business is expected to show sales above stock released and the gap between them is "
            "gross margin. This can therefore only fail in one direction. Stock released above "
            "declared sales is what it tests; anything else it reads as the margin, and it proves "
            "nothing at all about a business whose margin is wide."
        ),
        explains=(
            "Gross margin between cost and selling price",
            "Stock written off, scrapped or lost rather than sold",
            "Goods issued to production rather than to a customer",
            "Samples, gifts and internal consumption",
            "Stock released in the period for a supply declared in another",
        ),
        next_step=(
            "Where stock released exceeds declared sales, the inventory movement report is the "
            "next evidence: the question is what the goods were issued for."
        ),
        request_if_unresolved="The inventory movement report for the period.",
        needs=(ROLES_CONFIRMED, MOVEMENT_STATED, GOODS_MOVED),
        asks=Asks.FIRST_ABOVE,
        other_way=(
            "Stock released below the supplies declared is the ordinary case and is not a "
            "question. Inventory is credited at what the goods cost and a supply is declared at "
            "what they sold for, so a business trading at any margin at all declares more than "
            "the stock it released - the gap is the margin, and it is named as one."
        ),
        unlocked_by=(DocumentKind.TRIAL_BALANCE, DocumentKind.VAT_RETURN),
        legal=("Art. 14", "Art. 15"),
    ),
    ReconSpec(
        kind=ReconciliationKind.BOOKS_OTHER_INCOME,
        sides=("Trial balance", "VAT return"),
        title="Other income in the books against its VAT treatment",
        availability=ReconciliationAvailability.PARTIAL,
        requires=frozenset({DatasetKind.TRIAL_BALANCE, DatasetKind.VAT_RETURN}),
        why=(
            "Other income is where a revenue residual usually turns out to live, and it is the "
            "account whose label says least about what is in it."
        ),
        means=(
            "Other income is not automatically taxable and not automatically outside scope. What "
            "this produces is the population and its size; the nature of the underlying "
            "transactions decides the treatment, and no account label decides it."
        ),
        explains=(
            "Rebates and supplier credits",
            "Scrap and disposal proceeds",
            "Recharges between group entities",
            "Foreign exchange and other accounting income",
        ),
        next_step="Establish what the underlying transactions are before testing any treatment.",
        request_if_unresolved="The entries behind the material other-income accounts.",
        needs=(ROLES_CONFIRMED,),
        unlocked_by=(DocumentKind.TRIAL_BALANCE, DocumentKind.VAT_RETURN),
        legal=(),
    ),
)


#: The money. Every entry here carries the same warning, because it is the same
#: mistake: a bank total is not a sales figure.
_CASH: tuple[ReconSpec, ...] = (
    ReconSpec(
        kind=ReconciliationKind.BANK_RECEIPTS_VS_SALES,
        sides=("Sales register", "Bank statement"),
        title="Customer receipts against recorded revenue",
        availability=ReconciliationAvailability.PARTIAL,
        requires=frozenset({DatasetKind.BANK_STATEMENT, DatasetKind.SALES_REGISTER}),
        why=(
            "Cash actually received is an independent completeness signal for revenue, and the "
            "bank is the one document on the case the taxpayer did not write."
        ),
        means=(
            "Bank credits above recorded revenue are not undeclared sales. The credit side holds "
            "transfers between the taxpayer's own accounts, loans, owner funding, refunds and "
            "collections for other periods, and only the customer-receipt population is "
            "comparable with revenue at all."
        ),
        explains=(
            "Collections for supplies invoiced in an earlier or later period",
            "Advances received before the supply",
            "Financing and owner funding",
            "Transfers between the taxpayer's own accounts",
            "Amounts settled net of fees or offsets",
        ),
        next_step=(
            "Only the customer-receipt residual is worth investigating, and it is worth reading "
            "beside the same receipts against the return: money that reached neither is a "
            "different finding from money that reached the books and not the declaration."
        ),
        request_if_unresolved="The customer ledger or revenue account detail for the unmatched receipts.",
        needs=(RECEIPTS_CLASSIFIED,),
        unlocked_by=(DocumentKind.BANK_STATEMENT, DocumentKind.SALES_REGISTER),
        legal=("Art. 14",),
    ),
    ReconSpec(
        kind=ReconciliationKind.BANK_RECEIPTS_VS_RETURN,
        title="Customer receipts against the sales the return declares",
        availability=ReconciliationAvailability.PARTIAL,
        requires=frozenset({DatasetKind.BANK_STATEMENT, DatasetKind.VAT_RETURN}),
        why=(
            "Money actually received is an independent measure of turnover, and the bank is the "
            "one document on the case the taxpayer did not write. Receipts standing above the "
            "sales declared, once everything that is not payment for a supply has come out, is "
            "turnover that reached the business and not the return."
        ),
        means=(
            "Only one direction concludes. Receipts below declared sales is ordinary - credit "
            "terms, collections falling in the next period, sales settled other than through the "
            "bank - and says nothing. The residual is a band rather than a figure wherever the "
            "credit side holds lines nobody could place, and a band straddling zero means the "
            "answer depends on those lines: settle them before writing to anybody."
        ),
        explains=(
            "Collections for supplies invoiced in an earlier or later period",
            "Advances received before the supply",
            "Sales settled in cash or by offset and never banked",
            "Amounts received net of fees",
        ),
        next_step=(
            "Where receipts stand above declared sales on the whole band, work the excess: it is "
            "money received that no declared supply accounts for."
        ),
        request_if_unresolved=(
            "The customer ledger or revenue detail for the period, and the bank statements for every account."
        ),
        asks=Asks.SECOND_ABOVE,
        other_way=(
            "Receipts below declared sales is not a question, and the audit rule asks only where "
            "they exceed them. A supply on credit is declared when it is invoiced and banked when "
            "it is paid, so a taxpayer with any terms at all receives less in a period than they "
            "declare - and a supply settled in cash or by offset is never banked at all. The gap "
            "is a property of how they are paid rather than of what they filed."
        ),
        needs=(RECEIPTS_CLASSIFIED,),
        unlocked_by=(DocumentKind.BANK_STATEMENT, DocumentKind.VAT_RETURN),
        legal=("Art. 14",),
    ),
    ReconSpec(
        kind=ReconciliationKind.BANK_PAYMENTS_VS_PURCHASES,
        title="Supplier payments against purchases",
        availability=ReconciliationAvailability.PARTIAL,
        requires=frozenset({DatasetKind.BANK_STATEMENT, DatasetKind.PURCHASE_REGISTER}),
        why="A cash-side support test for purchases, useful against a specific supplier hypothesis.",
        means=(
            "Total bank debits must never be compared with total purchases. The debit side holds "
            "payroll, capital expenditure, financing, tax and transfers, and the comparison is "
            "only meaningful once supplier payments have been identified."
        ),
        explains=(
            "Payments for purchases invoiced in another period",
            "Advances to suppliers",
            "Payroll, capital expenditure, tax and financing",
            "Amounts settled by netting rather than payment",
        ),
        next_step="Identify supplier payments and link them to liabilities before reading any difference.",
        request_if_unresolved="The supplier ledger or payment evidence for the unmatched population.",
        needs=(RECEIPTS_CLASSIFIED,),
        unlocked_by=(DocumentKind.BANK_STATEMENT, DocumentKind.PURCHASE_REGISTER),
        legal=("Art. 49",),
    ),
)


#: Populations the registers single out themselves. No second document needed -
#: what makes these reconciliations rather than rules is that each one puts a
#: subset of a register beside what the return says about that subset. The
#: listings a taxpayer files as documents of their own are the block below.
_POPULATIONS: tuple[ReconSpec, ...] = (
    ReconSpec(
        kind=ReconciliationKind.REVERSE_CHARGE_VS_RETURN,
        title="Reverse-charge purchases against the return",
        availability=ReconciliationAvailability.PARTIAL,
        requires=frozenset({DatasetKind.PURCHASE_REGISTER, DatasetKind.VAT_RETURN}),
        why="Whether purchases the register marks as reverse charge reached the right return box.",
        means=(
            "This tests only the lines already identified as reverse charge. Whether the "
            "population itself is complete is a different question and a harder one - it turns on "
            "where each supplier belongs and what was supplied."
        ),
        explains=(
            "Lines classified differently by the register and the return",
            "Timing across the period boundary",
            "Tax accounted for and only partly deductible",
        ),
        next_step=(
            "Work the identified lines first; completeness of the population is a separate hypothesis."
        ),
        request_if_unresolved="The affected lines and their supplier evidence.",
        needs=(TREATMENTS_CONFIRMED,),
        unlocked_by=(DocumentKind.PURCHASE_REGISTER, DocumentKind.VAT_RETURN),
        legal=("Art. 49",),
    ),
    ReconSpec(
        kind=ReconciliationKind.RESTRICTED_INPUT_VS_RETURN,
        title="Purchases with restricted input tax against the tax claimed",
        availability=ReconciliationAvailability.PARTIAL,
        requires=frozenset({DatasetKind.PURCHASE_REGISTER, DatasetKind.VAT_RETURN}),
        why=(
            "Quantifies the tax at stake once a population of purchases has been identified as "
            "possibly falling outside the business's economic activity."
        ),
        means=(
            "A description is a signal and never a conclusion. What runs here is arithmetic over "
            "a candidate population; whether the restriction actually applies is a legal test "
            "against the facts of each purchase."
        ),
        explains=(
            "A genuine business purpose",
            "A statutory obligation to incur the cost",
            "Onward supply of the same goods",
            "Mixed use, apportioned",
        ),
        next_step="Establish the population, then put the legal test to the regulatory layer.",
        request_if_unresolved="The underlying invoices and evidence of business purpose.",
        needs=(RESTRICTED_IDENTIFIED,),
        unlocked_by=(DocumentKind.PURCHASE_REGISTER, DocumentKind.VAT_RETURN),
        legal=("Art. 49", "Art. 50"),
    ),
    ReconSpec(
        kind=ReconciliationKind.OUT_OF_PERIOD_PURCHASES,
        sides=("Purchase register", "VAT return"),
        title="Purchases dated outside the period against the tax claimed",
        availability=ReconciliationAvailability.PARTIAL,
        requires=frozenset({DatasetKind.PURCHASE_REGISTER, DatasetKind.VAT_RETURN}),
        why="Separates a deduction taken late from a deduction taken twice.",
        means=(
            "An out-of-period date is a signal, not an error. Deduction in a later period is "
            "permitted in circumstances the law sets out, and the question is whether the tax was "
            "already claimed once."
        ),
        explains=(
            "Deduction permitted in a later period",
            "An invoice received after the period closed",
            "A correction to an earlier return",
        ),
        next_step="Establish whether the same tax was claimed in the earlier period.",
        request_if_unresolved="The earlier period's return and claim detail.",
        unlocked_by=(DocumentKind.PURCHASE_REGISTER, DocumentKind.VAT_RETURN),
        legal=("Art. 49",),
    ),
    ReconSpec(
        kind=ReconciliationKind.CREDIT_NOTES_VS_SALES,
        sides=("Credit notes", "Naming an invoice on the register"),
        title="Credit notes against the sales they reduce",
        availability=ReconciliationAvailability.PARTIAL,
        requires=frozenset(
            {
                DatasetKind.SALES_REGISTER,
            }
        ),
        why="Whether each reduction in declared sales is traceable to the supply it adjusts.",
        means=(
            "An unmatched credit note may mean the adjustment was never reflected, and may mean "
            "the original supply is simply outside the population on the case. The full test needs "
            "the notes themselves, which this platform reads only as register lines."
        ),
        explains=(
            "A note adjusting part of a supply",
            "One note covering several invoices",
            "A note issued after the original was reissued",
            "The original supply falling in an earlier period",
        ),
        next_step="Work from notes with no original rather than from the total of the notes.",
        request_if_unresolved="The credit notes and the invoices they adjust.",
        unlocked_by=(DocumentKind.SALES_REGISTER,),
        legal=("Art. 40",),
    ),
)


#: Populations the taxpayer singles out themselves, by filing them as a
#: document. The block above is a subset of a register that something here had
#: to identify; these are listings somebody sent, so what is in them is settled
#: before any comparison is drawn and each needs a second document rather than
#: none. That is also why neither carries a precondition: there is no treatment
#: left to confirm.
_LISTINGS: tuple[ReconSpec, ...] = (
    ReconSpec(
        kind=ReconciliationKind.EXEMPT_PURCHASES_VS_RETURN,
        title="Exempt purchases against the listing behind them",
        # READY, where its three neighbours are PARTIAL, and for one reason:
        # each of them has to identify its population inside the purchase
        # register before it can measure anything, and this one does not. The
        # taxpayer filed the population as a document of its own, so what is
        # left is arithmetic over two figures both sides state.
        availability=ReconciliationAvailability.READY,
        requires=frozenset({DatasetKind.EXEMPT_PURCHASES, DatasetKind.VAT_RETURN}),
        why="Whether the exempt purchases declared are the ones the taxpayer can produce.",
        means=(
            "Both sides are the taxpayer's own. Agreement says the box is supported by a listing "
            "and says nothing about whether the supplies on it are exempt - that turns on what "
            "was bought from whom, which no total settles."
        ),
        explains=(
            "Purchases left on the main register rather than this listing",
            "Timing across the period boundary",
            "Supplies treated as exempt that are out of scope, or the reverse",
        ),
        next_step=(
            "Put the difference against the purchase register first: a line declared exempt and "
            "sitting in the input-tax population is a deduction as well as a classification."
        ),
        request_if_unresolved="The listing supporting the exempt box, and the invoices behind it.",
        unlocked_by=(DocumentKind.EXEMPT_PURCHASES, DocumentKind.VAT_RETURN),
        # No article. Nothing in the corpus this platform reads covers exempt
        # supplies, and a citation invented to fill the field would be worse
        # than the empty one - see BOOKS_OTHER_INCOME, which is empty for the
        # same reason.
        legal=(),
    ),
    ReconSpec(
        kind=ReconciliationKind.REVERSE_CHARGE_LISTING_VS_RETURN,
        title="Reverse-charge purchases against the listing behind them",
        availability=ReconciliationAvailability.READY,
        requires=frozenset({DatasetKind.REVERSE_CHARGE_PURCHASES, DatasetKind.VAT_RETURN}),
        why="Whether the reverse-charge purchases declared are the ones the taxpayer can produce.",
        means=(
            "The value only. The tax on these supplies is the taxpayer's to account for and the "
            "supplier charges none, so it is on the return and on no line of the listing - an "
            "agreement here says the box is supported by a listing and says nothing about whether "
            "the tax accounted on it is right."
        ),
        explains=(
            "Purchases left on the main register rather than this listing",
            "Timing across the period boundary",
            "Supplies treated as reverse charge that are zero rated or out of scope, or the reverse",
            "A supplier registered in the Kingdom, whose tax is charged rather than self-accounted",
        ),
        next_step=(
            "Read the declared tax against this value before the difference: the two are a rate "
            "apart on a fully taxable import, and a box stating one without the other is the "
            "likelier error."
        ),
        request_if_unresolved="The listing supporting the reverse-charge box, and the invoices behind it.",
        unlocked_by=(DocumentKind.REVERSE_CHARGE_PURCHASES, DocumentKind.VAT_RETURN),
        legal=("Art. 49",),
        # The box holds goods deferred at the border as well as services, and
        # goods are on no listing of services - so a box above the listing is
        # that content, not a fault, unless the declarations on the case show
        # no deferred goods at all. The builder says which it found.
        asks=Asks.SECOND_ABOVE,
        other_way=(
            "A box above the listing is not a question on its own. Goods imported with their tax "
            "deferred to the return are declared in the same box and are on no listing of "
            "services; where the import declarations are on the case, the comparison of the box "
            "against everything that belongs in it says whether they account for the rest."
        ),
        # Where the declarations are on the case too, the box against both says
        # this and the rest. Drawn beside it, a listing that "matches" the box
        # reads as box 9 being right while the deferred goods are missing from it.
        gives_way_to=(ReconciliationKind.REVERSE_CHARGE_BOX_VS_SOURCES,),
    ),
    ReconSpec(
        kind=ReconciliationKind.REVERSE_CHARGE_BOX_VS_SOURCES,
        title="The reverse-charge box against everything that belongs in it",
        availability=ReconciliationAvailability.READY,
        requires=frozenset(
            {DatasetKind.REVERSE_CHARGE_PURCHASES, DatasetKind.CUSTOMS_IMPORT, DatasetKind.VAT_RETURN}
        ),
        why=(
            "Box 9 declares two things the taxpayer accounts for themselves: services bought from "
            "abroad, which are on the reverse-charge listing, and goods imported with the tax "
            "deferred to the return, which are on the import declarations. Compared with either "
            "alone the box can never be short of the other."
        ),
        means=(
            "The value, against both sources added together. Agreement says the box holds what "
            "both documents put in it; it says nothing about the tax on it, which the comparison "
            "of the box's tax measures."
        ),
        explains=(
            "Goods deferred at the border in one period and declared in another",
            "Duty and charges assessed at the border, which a declared value may or may not include",
            "Services on the listing that are zero rated or out of scope",
            "A declaration on which the border collected nothing for a reason other than deferral",
        ),
        next_step=(
            "Find which source the difference sits in first. The table under the figures says "
            "what each source puts in the box, and where the box is one of them to the riyal it "
            "says so: the other is what the box leaves out."
        ),
        request_if_unresolved=(
            "The import declarations deferred to the return in the period, and the listing of "
            "services accounted for under the reverse charge."
        ),
        unlocked_by=(
            DocumentKind.REVERSE_CHARGE_PURCHASES,
            DocumentKind.CUSTOMS_IMPORT,
            DocumentKind.VAT_RETURN,
        ),
    ),
    ReconSpec(
        kind=ReconciliationKind.REVERSE_CHARGE_TAX_VS_RETURN,
        title="The tax on reverse-charge purchases against the box that declares it",
        availability=ReconciliationAvailability.READY,
        requires=frozenset({DatasetKind.REVERSE_CHARGE_PURCHASES, DatasetKind.VAT_RETURN}),
        why=(
            "The supplier charges nothing on a reverse-charged supply, so the tax is on the return "
            "and on no invoice. The listing says what the supplies were worth; at the rate in "
            "force on each one's date that is the tax the buyer owes on them, with the tax due on "
            "goods deferred at the border where the import declarations are on the case."
        ),
        means=(
            "The tax the buyer accounts for, not what they may deduct: whether it is recoverable "
            "in full is a separate question, and nothing here assumes it."
        ),
        explains=(
            "Supplies on the listing that are zero rated or out of scope",
            "Goods deferred at the border that no attached declaration carries",
            "Timing across the period boundary",
        ),
        next_step=(
            "Where the box states less tax than its sources owe, the shortfall is tax not "
            "accounted for on the return; read it against what was deducted before concluding "
            "anything about the net position."
        ),
        request_if_unresolved=(
            "The reverse-charge listing with the tax accounted on each line, and the deferral "
            "statements for the period."
        ),
        unlocked_by=(DocumentKind.REVERSE_CHARGE_PURCHASES, DocumentKind.VAT_RETURN),
        # Only a box below what its sources owe is certain to be a shortfall
        # unless the declarations are on the case too; the builder widens it to
        # both directions when they are.
        asks=Asks.SECOND_ABOVE,
        other_way=(
            "A box stating more tax than its sources owe is not a question on its own: goods "
            "imported with their tax deferred to the return are declared in the same box, and "
            "only the import declarations carry them."
        ),
    ),
)


#: Files against each other rather than a file against a figure. Every entry
#: above puts one document against another it should agree with; this puts a
#: family of documents against each other for what none of them should share.
_ACROSS_FILES: tuple[ReconSpec, ...] = (
    ReconSpec(
        kind=ReconciliationKind.PURCHASE_POPULATION_OVERLAP,
        title="The same purchase on more than one purchase file",
        availability=ReconciliationAvailability.READY,
        requires=frozenset(),
        requires_two_of=frozenset(
            {
                DatasetKind.PURCHASE_REGISTER,
                DatasetKind.EXEMPT_PURCHASES,
                DatasetKind.REVERSE_CHARGE_PURCHASES,
                DatasetKind.TAXPAYER_IMPORTS,
            }
        ),
        why=(
            "Each purchase file is compared with its own box and with nothing else, so a purchase on "
            "two of them is supported twice - in two boxes, or in one box twice - and no other "
            "comparison can say so."
        ),
        means=(
            "Lines are one purchase only on an exact key: the supplier with the invoice number, or the "
            "supplier with the date and the amount, in one currency where both state one. Finding none "
            "says no line of one file carries another's key; it says nothing about whether each line "
            "is on the right file, and nothing about lines stating no key. Finding one says the same "
            "purchase is on two files, and nothing about why."
        ),
        explains=(
            "Legitimately present in more than one supporting listing",
            "Classified twice for VAT - the treatments are mutually exclusive",
            "One is supporting detail for the other",
            "A genuine duplicate claim",
        ),
        next_step=(
            "Read the treatment each file states for the purchases on more than one. A file wholly "
            "contained in another reads differently from a few lines on both, and files stating "
            "different treatments for one purchase declare it in two boxes; the invoices, and how "
            "each file was drawn from the books, settle which of the four it is."
        ),
        request_if_unresolved=(
            "The invoices for the purchases on more than one file, and how each file was drawn from "
            "the books."
        ),
        unlocked_by=(
            DocumentKind.PURCHASE_REGISTER,
            DocumentKind.EXEMPT_PURCHASES,
            DocumentKind.REVERSE_CHARGE_PURCHASES,
            DocumentKind.TAXPAYER_IMPORTS,
        ),
        differs_as=ReconciliationStatus.OVERLAPPING,
    ),
)


CATALOGUE: tuple[ReconSpec, ...] = (
    *_CORE,
    *_BORDER,
    *_BOOKS,
    *_CASH,
    *_POPULATIONS,
    *_LISTINGS,
    *_ACROSS_FILES,
)

_BY_KIND: dict[ReconciliationKind, ReconSpec] = {spec.kind: spec for spec in CATALOGUE}


def spec_for(kind: ReconciliationKind) -> ReconSpec | None:
    return _BY_KIND.get(kind)


def out_of_reach(held: set[DatasetKind]) -> dict[ReconciliationKind, tuple[DatasetKind, ...]]:
    """Every comparison this case cannot draw, and the documents each one lacks.

    Read off each spec's own ``requires`` rather than derived beside it: the
    registry declares what a comparison needs, and a second answer computed from
    the shapes would be a second thing to keep in step.

    What this is for. Nothing carried the requirement anywhere a reader could
    see it, so a question about exports on a case holding no VAT return was
    answered with EXPORTS_VS_RETURN - customs declarations against a return that
    was not there - rather than EXPORTS_VS_SALES, which compares them to the
    register that was. Both are about exports; only one of them could run, and
    the names alone cannot tell them apart.
    """
    missing: dict[ReconciliationKind, tuple[DatasetKind, ...]] = {}
    for spec in CATALOGUE:
        absent = lacks(spec, held)
        if absent:
            missing[spec.kind] = absent
    return missing


def within_reach(held: set[DatasetKind]) -> tuple[ReconciliationKind, ...]:
    """The comparisons this case holds every document for, in catalogue order."""
    return tuple(spec.kind for spec in CATALOGUE if not lacks(spec, held))


def lacks(spec: ReconSpec, held: set[DatasetKind]) -> tuple[DatasetKind, ...]:
    """What one comparison lacks on a case holding ``held``, by dataset.

    Every dataset it requires that is not held, and - for a comparison between
    any two of a family - the members not held, until two of them are. One
    answer for the runner, the investigator's context and the reach lists, so
    that none of them can call a comparison drawable that another calls blocked.
    """
    absent = set(spec.requires - held)
    if spec.requires_two_of and len(spec.requires_two_of & held) < 2:
        absent |= spec.requires_two_of - held
    return tuple(sorted(absent, key=lambda dataset: dataset.value))
