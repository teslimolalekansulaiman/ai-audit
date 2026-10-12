"""What kind of file this is, before anything judges what is in it.

Two properties of a register change the meaning of every finding on it, and no
rule can see either because every rule looks at one row at a time.

An **anonymised extract** - supplier identifiers replaced by 1, 2, 3 and names
by A, B, AB - makes every identifier check fire on every row. Those findings are
correct about the file and worthless about the taxpayer: 156 of them reporting
one fact, which is that the file was scrubbed before it was sent. An auditor
told this once can read past it. An auditor not told it works through 156 rows
before working it out.

An **all-negative register** is either a sign convention or a file of reversals,
and which one it is changes what every amount means. The rules carry the sign
through without an opinion, which is how "claims -44.89 of input VAT" reached
the screen. Where the return is on the case it often settles the question by
arithmetic - see :mod:`app.rules.sign` - and this module then reports what was
settled rather than what was in doubt. Where nothing settles it, the doubt is
what gets reported, and every figure passes through as the file wrote it.

So these are observations, not exceptions. They do not fire, they do not block,
and they carry no VAT impact. What they do is qualify: an issue whose cause is
explained by one of them is shown with that explanation attached, so the
auditor reads the cause rather than the symptom.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from enum import StrEnum

from ..domain.documents import DocumentKind
from ..domain.ksa import VAT_LENGTH
from ..domain.vat_return import BOXES_BY_KEY, VAT_BOXES
from ..investigation.enums import DatasetKind
from .registry import RegisterView, RuleContext

#: Registers and the listings filed beside them, and the document each one is.
#:
#: An observation here is pinned to the top of its own document's validation
#: section, so only a file read by checks of its own belongs here - a section
#: with no results is not drawn, and an observation with nowhere to sit would
#: be filed under "About the files", which is the exact move this module's
#: screen work undid. The exempt and reverse-charge listings are read by checks
#: of their own now, and so an all-negative listing, or one whose identifiers
#: were substituted, is said where its checks are.
_REGISTERS: dict[DatasetKind, DocumentKind] = {
    DatasetKind.SALES_REGISTER: DocumentKind.SALES_REGISTER,
    DatasetKind.PURCHASE_REGISTER: DocumentKind.PURCHASE_REGISTER,
    DatasetKind.EXEMPT_PURCHASES: DocumentKind.EXEMPT_PURCHASES,
    DatasetKind.REVERSE_CHARGE_PURCHASES: DocumentKind.REVERSE_CHARGE_PURCHASES,
}

#: How a sentence names each of them.
_CALLED: dict[DocumentKind, str] = {
    DocumentKind.SALES_REGISTER: "sales register",
    DocumentKind.PURCHASE_REGISTER: "purchase register",
    DocumentKind.EXEMPT_PURCHASES: "exempt purchases listing",
    DocumentKind.REVERSE_CHARGE_PURCHASES: "reverse-charge purchases listing",
}

#: Files whose suppliers are not registered here. A supplier whose tax the buyer
#: accounts for is one the Kingdom's register does not hold, so its identifier is
#: whatever its own country issues, and how long that is says nothing about
#: whether it was substituted.
_REGISTERED_ELSEWHERE: frozenset[DocumentKind] = frozenset({DocumentKind.REVERSE_CHARGE_PURCHASES})


def _party(document: DocumentKind) -> str:
    return "customer" if document is DocumentKind.SALES_REGISTER else "supplier"


#: Below this share of a column the observation is not about the file, it is
#: about a handful of rows - and a handful of rows is what the rules are for.
PREVALENT = 0.8

#: An identifier with at most this many digits was substituted, not damaged.
#:
#: Derived from the registration number rather than chosen, because the
#: question is how far a value sits from the thing it claims to be. A KSA VAT
#: number is fifteen digits and a TIN is ten; a mistyped or truncated one lands
#: near that, and a value missing more than half its digits is not a damaged
#: identifier but a different value standing in for one.
#:
#: It was five, tested strictly - which read as "1, 2, 3", the placeholders the
#: observation was first written against. The commonest substitution in real
#: exports is not that: it is a five-digit code that looks like an identifier,
#: and the test missed it by one character. On the register that prompted this,
#: every one of the sixty-four supplier identifiers was five digits long, the
#: observation did not fire at all, and the input tax rule reported the whole
#: of a 225,127.46 claim as unsupported because the file had been scrubbed.
PLACEHOLDER_LENGTH = VAT_LENGTH // 2

#: Enough rows for a proportion to mean something.
ENOUGH = 5

#: Boxes a filed return may legitimately carry as a negative: a correction to an
#: earlier period, and the three that net one side against the other.
_MAY_BE_NEGATIVE = frozenset(
    {"previous_period_corrections", "net_vat_due", "total_vat_due", "credit_carried_forward"}
)


class ObservationKind(StrEnum):
    ANONYMISED = "ANONYMISED"
    ALL_NEGATIVE = "ALL_NEGATIVE"
    MOSTLY_NEGATIVE = "MOSTLY_NEGATIVE"
    #: All-negative, and the return settled which reading was meant. Not a
    #: limitation: the question was asked and the file answered it, so this
    #: qualifies nothing and withholds nothing. It is here because an engine
    #: that re-reads a document has to say so - a register silently negated
    #: would be a worse defect than the signs it corrected.
    SIGN_SETTLED = "SIGN_SETTLED"
    AMBIGUOUS_REFERENCE = "AMBIGUOUS_REFERENCE"
    #: Boxes the return schema declares that the uploaded workbook did not
    #: carry. About the export, never about the filing.
    RETURN_BOXES_MISSING = "RETURN_BOXES_MISSING"
    #: Boxes the workbook carried with no figure in them. Also about the file,
    #: and kept apart from a box that is missing: the row was there and the
    #: cell was empty, and whether that is a nil box or a figure the export
    #: dropped is not something the upload can say.
    RETURN_BOXES_BLANK = "RETURN_BOXES_BLANK"
    #: A sales or purchase box that came through negative. A filed return has
    #: no negative supply, so this is the spreadsheet, not the return.
    RETURN_BOX_NEGATIVE = "RETURN_BOX_NEGATIVE"
    #: The copy's own boxes do not agree with each other - a total that is not
    #: its boxes, tax that does not follow from its rate. A filed return is
    #: computed by the authority's system, so this too is the copy.
    RETURN_DOES_NOT_ADD_UP = "RETURN_DOES_NOT_ADD_UP"


class Reach(StrEnum):
    """How far an observation's explanation extends over a document's findings.

    Two kinds, because two kinds of limitation exist. One is about a particular
    test - the identifiers were replaced, so identifier checks are meaningless -
    and names the rules it reaches. The other is about the figures themselves,
    and naming rules was how it went wrong: a hand-kept list of seven rule ids
    explained seven rules that stayed quiet on a real case and none of the four
    that reported one and a half million riyals against the taxpayer.
    """

    #: Only the rules in ``qualifies``.
    NAMED = "NAMED"
    #: Any finding that reports a figure taken from this document. Derived at
    #: the moment the finding is made rather than listed in advance, so a rule
    #: written next year is covered without anybody remembering to enrol it,
    #: and a rule that reports no figure is left alone - a sign convention says
    #: nothing about whether every line carries an invoice number.
    EVERY_FIGURE = "EVERY_FIGURE"


@dataclass(frozen=True, slots=True)
class DocumentObservation:
    """One fact about a document that changes how its findings read."""

    kind: ObservationKind
    document: DocumentKind
    #: A sentence an auditor can act on without seeing the underlying test.
    statement: str
    #: What it means for the findings beneath it.
    consequence: str
    detail: dict[str, str] = field(default_factory=dict)
    #: Rules whose findings this observation explains rather than contradicts.
    qualifies: tuple[str, ...] = ()
    #: How far that explanation reaches. See :class:`Reach`.
    reach: Reach = Reach.NAMED
    #: The dataset the limitation is about, where a rule names its inputs that
    #: way. Carried beside ``document`` because the two rule registries ask the
    #: question differently and a map between them in this module would be one
    #: more thing to keep in step.
    dataset: DatasetKind | None = None
    #: The rows the limitation actually covers, where it covers rows rather than
    #: the document. A file that scrubbed sixty of its seventy-eight identifiers
    #: leaves eighteen that can still be tested, and suppressing the rule outright
    #: would throw those away - so the rules named in ``qualifies`` skip these
    #: rows and test the rest. Empty means the observation explains the findings
    #: without silencing any of them, which is what a sign convention does.
    covers: frozenset[object] = frozenset()
    #: Whether a finding on a covered row is about the file rather than the
    #: taxpayer, and so should not be raised at all.
    suppresses: bool = False

    def as_dict(self) -> dict:
        return {
            "kind": self.kind.value,
            "document": self.document.value,
            "statement": self.statement,
            "consequence": self.consequence,
            "detail": dict(self.detail),
            "qualifies": list(self.qualifies),
            "reach": self.reach.value,
            "covers": len(self.covers),
            "suppresses": self.suppresses,
        }


#: Rules that test an identifier, and so fire on every row of a scrubbed file.
IDENTIFIER_RULES: tuple[str, ...] = ("DATA-010", "DATA-021", "VAT-MATH-012", "REC-INP-002")

#: Rules that ask whether a document appears more than once. A register whose
#: references already repeat gives them an ambiguous question to answer.
UNIQUENESS_RULES: tuple[str, ...] = ("DUP-001", "DUP-002", "DUP-003", "DUP-004", "SEQ-001")

#: A handful of repeated references is a taxpayer re-using a number. Below this
#: share of distinct references the file is not identifying its rows at all.
DISTINCT_ENOUGH = 0.95

#: Rules that read the return's boxes, and so inherit whatever the upload got
#: wrong. Named here so an incomplete workbook caveats the comparison rather
#: than the comparison reporting the shortfall against the registers.
RETURN_READING_RULES: tuple[str, ...] = (
    "REC-OUT-001",
    "REC-OUT-002",
    "REC-OUT-003",
    "REC-OUT-004",
    "REC-INP-001",
    "REC-INP-002",
    "REC-INP-003",
    "REC-INP-004",
    "REC-EXP-001",
    "REC-EXP-002",
    "REC-REV-001",
)

#: No list for the sign. It used to be seven rule ids, and on a real
#: all-negative purchase register it explained seven rules that stayed quiet
#: and none of the four that reported SAR 1,143,391.32 and SAR 171,508.68
#: against the taxpayer - two of them Critical, all four artefacts of the sign.
#: Two of the four were not even reachable by a list: they live in the other
#: rule registry, which had no limitation machinery at all.
#:
#: What the observation actually says is that every amount on this document
#: carries its sign unexamined, so what it explains is every finding that
#: reports one. That is Reach.EVERY_FIGURE, decided when the finding is made
#: rather than enumerated in advance, and it cannot drift out of step with the
#: rules because there is nothing to keep in step.


def qualifying(
    limitations: Sequence[DocumentObservation],
    *,
    rule_id: str,
    documents: frozenset[DocumentKind] = frozenset(),
    datasets: frozenset[DatasetKind] = frozenset(),
    reports_a_figure: bool = False,
) -> tuple[str, ...]:
    """The limitations that explain one finding, as sentences to carry on it.

    The half that was missing. Suppression was built and works: a finding a
    limitation makes meaningless is withheld, and the rule says how much it
    could not assess. But most limitations do not suppress anything, and
    deliberately - deciding that an all-negative register means a sign
    convention rather than a quarter of reversals would be inventing an
    accounting convention, so the figures pass through unchanged and the
    auditor decides.

    Nothing carried the explanation to them. The observation sat on one part of
    the screen saying every amount on this register has an unexamined sign, and
    two Criticals sat on another claiming one and a half million riyals of
    over-declared input tax, with nothing joining the two. An auditor meeting
    that pair has to work out for themselves that the second is an artefact of
    the first - and the ones who do not are the reason a screen of false
    Criticals teaches people to scroll past the real ones.

    Both rule registries ask through here, which is the other thing that had
    gone wrong: the reconciliation rules live in the registry that had no
    limitation machinery at all, so two of the four findings could not have
    been reached by a list however carefully it was kept.
    """
    said: list[str] = []
    for limitation in qualifies_for(
        limitations,
        rule_id=rule_id,
        documents=documents,
        datasets=datasets,
        reports_a_figure=reports_a_figure,
    ):
        if limitation.statement not in said:
            said.append(limitation.statement)
    return tuple(said)


def qualifies_for(
    limitations: Sequence[DocumentObservation],
    *,
    rule_id: str,
    documents: frozenset[DocumentKind] = frozenset(),
    datasets: frozenset[DatasetKind] = frozenset(),
    reports_a_figure: bool = False,
) -> tuple[DocumentObservation, ...]:
    """The limitations that explain one finding, as the observations themselves.

    Separate from :func:`qualifying` because the screens want different
    sentences off the same selection. Beside a rule's own verdict the useful
    half is the statement - what the file is. On a finding card, where the next
    thing the auditor does is decide what to ask for, it is the consequence.
    Deriving the choice twice is how the two drift apart.
    """
    found: list[DocumentObservation] = []
    for limitation in limitations:
        # Whichever reach, the limitation has to be about a document the rule
        # actually read. Both registers raise the same kinds of observation and
        # name the same rules, so without this a duplicate *sales* invoice was
        # explained by the purchase register's repeated references - true of
        # that register, unrelated to the finding, and exactly the kind of
        # confident irrelevance that teaches people to stop reading.
        touches = limitation.document in documents or (
            limitation.dataset is not None and limitation.dataset in datasets
        )
        if not touches:
            continue
        if limitation.reach is Reach.NAMED:
            if rule_id not in limitation.qualifies:
                continue
        elif not reports_a_figure:
            continue
        found.append(limitation)
    return tuple(found)


def profile(ctx: RuleContext) -> list[DocumentObservation]:
    """Everything worth saying about the documents before judging their contents."""
    found: list[DocumentObservation] = []
    found.extend(vat_return_upload(ctx))
    for dataset, document in _REGISTERS.items():
        view = ctx.register(dataset)
        if view is None or len(view.rows) < ENOUGH:
            continue
        found.extend(
            o
            for o in (
                _anonymised(view, document),
                _sign(view, document),
                _ambiguous_reference(view, document),
            )
            if o
        )
    return found


def vat_return_upload(ctx: RuleContext) -> list[DocumentObservation]:
    """What the uploaded return workbook could not give us.

    The return itself is the authority's record of what was filed and is not
    audited here. The *file* is a spreadsheet somebody exported or typed, and it
    can be short of a box or carry one the wrong way round - which is a fact
    about the export, reported as one.

    It is a limitation rather than a rule because of what it costs. The
    reconciliations read these boxes; a missing box 6 with no observation
    against it produces a difference reported against the sales register, which
    blames the taxpayer's records for a hole in a spreadsheet. So the affected
    comparisons are named in ``qualifies`` and the observation travels with
    them.

    Nothing is suppressed. A reconciliation that can still be drawn is still
    worth drawing, and an auditor reading the difference needs to know a box was
    missing rather than be shown nothing at all.
    """
    vat_return = ctx.vat_return()
    if vat_return is None:
        return []

    found: list[DocumentObservation] = []

    missing = [
        box for box in VAT_BOXES if box.key not in vat_return.amounts and box.key not in vat_return.vats
    ]
    if missing:
        shown = ", ".join(f"box {box.code}" for box in missing[:6])
        more = len(missing) - 6
        found.append(
            DocumentObservation(
                kind=ObservationKind.RETURN_BOXES_MISSING,
                document=DocumentKind.VAT_RETURN,
                statement=(
                    f"{len(missing)} of the {len(VAT_BOXES)} boxes the return schema declares were "
                    f"not found in the uploaded workbook: {shown}"
                    + (f", and {more} more." if more > 0 else ".")
                ),
                consequence=(
                    "This is a property of the file that was uploaded, not of the return that was "
                    "filed. Any comparison reading one of these boxes is reading a blank, and a "
                    "difference it reports may be the gap in the workbook rather than anything in "
                    "the registers."
                ),
                detail={"missing": str(len(missing)), "declared": str(len(VAT_BOXES))},
                qualifies=RETURN_READING_RULES,
            )
        )

    # A box the workbook carried and left empty is read as not stated, never
    # as nil, and every comparison reading it declines for want of a declared
    # side. That is the right reading and it was a silent one: the box was
    # found, so nothing above said anything, and the comparisons it cost
    # reported an absence with no account of where the absence came from.
    blank = [
        box
        for box in VAT_BOXES
        if box not in missing
        and vat_return.amounts.get(box.key) is None
        and vat_return.vats.get(box.key) is None
    ]
    if blank:
        shown = ", ".join(f"box {box.code}" for box in blank[:6])
        more = len(blank) - 6
        found.append(
            DocumentObservation(
                kind=ObservationKind.RETURN_BOXES_BLANK,
                document=DocumentKind.VAT_RETURN,
                statement=(
                    f"{len(blank)} of the {len(VAT_BOXES)} boxes were found in the uploaded workbook "
                    f"with no figure against them: {shown}" + (f", and {more} more." if more > 0 else ".")
                ),
                consequence=(
                    "A box with no figure is read as not stated rather than as nil, so a comparison "
                    "reading one has no declared side to put against the registers and says so - "
                    "unless it is a total and every box beneath it states a figure, when the total "
                    "is summed from them and the comparison says that instead. Whether a mandatory "
                    "box left blank is a nil declaration or a figure the export dropped is a "
                    "question for the taxpayer, not a difference against their records."
                ),
                detail={"blank": str(len(blank)), "declared": str(len(VAT_BOXES))},
                qualifies=RETURN_READING_RULES,
            )
        )

    negative = [
        (key, value)
        for key, value in vat_return.amounts.items()
        if value is not None and value < 0 and key not in _MAY_BE_NEGATIVE
    ]
    if negative:
        found.append(
            DocumentObservation(
                kind=ObservationKind.RETURN_BOX_NEGATIVE,
                document=DocumentKind.VAT_RETURN,
                statement=(
                    f"{len(negative)} sales or purchase box came through negative: "
                    + ", ".join(f"box {BOXES_BY_KEY[key].code}" for key, _ in negative[:6])
                    + "."
                ),
                consequence=(
                    "A filed return carries no negative supply, so this is how the workbook was "
                    "exported rather than what was declared. Read the figures against the file "
                    "before reading a difference against the registers."
                ),
                detail={"boxes": str(len(negative))},
                qualifies=RETURN_READING_RULES,
            )
        )

    from .vat_return import copy_inconsistencies

    disagreeing = copy_inconsistencies(ctx)
    if disagreeing:
        found.append(
            DocumentObservation(
                kind=ObservationKind.RETURN_DOES_NOT_ADD_UP,
                document=DocumentKind.VAT_RETURN,
                statement="The uploaded return does not agree with itself. " + " ".join(disagreeing),
                consequence=(
                    "A filed return is computed by the authority's own system, so the copy that was "
                    "uploaded is not the return as filed. Any comparison reading its boxes reads figures "
                    "that do not agree with each other: read a difference against the return as filed "
                    "before reading it against the registers."
                ),
                detail={"disagreements": str(len(disagreeing))},
                qualifies=(*RETURN_READING_RULES, "VAT-MATH-022"),
            )
        )

    return found


def _anonymised(view: RegisterView, document: DocumentKind) -> DocumentObservation | None:
    """Whether the counterparty identifiers were replaced before the file was sent.

    Two independent signals, either of which is conclusive on its own: tax
    identifiers that are far too short to be registration numbers, or
    counterparty names that are one- and two-letter codes. Both are checked
    because a file may scrub one and not the other.
    """
    stated = [r for r in view.rows if r.counterparty_tax_id] if document not in _REGISTERED_ELSEWHERE else []
    named = [r for r in view.rows if r.counterparty_name]

    scrubbed_ids = [r for r in stated if len(str(r.counterparty_tax_id).strip()) <= PLACEHOLDER_LENGTH]
    names = [str(r.counterparty_name).strip() for r in named]
    scrubbed_names = [r for r in named if _is_code(str(r.counterparty_name).strip())]
    ids = [str(r.counterparty_tax_id).strip() for r in stated]
    short_ids = [str(r.counterparty_tax_id).strip() for r in scrubbed_ids]
    code_names = [str(r.counterparty_name).strip() for r in scrubbed_names]

    id_share = len(short_ids) / len(ids) if ids else 0.0
    name_share = len(code_names) / len(names) if names else 0.0
    if id_share < PREVALENT and name_share < PREVALENT:
        return None

    # Which rows the substitution actually reached. Prevalence establishes that
    # the file was scrubbed; this says where, so a file that scrubbed sixty of
    # its seventy-eight identifiers still has eighteen that can be tested. The
    # alternative - suppressing the rule outright - would discard exactly the
    # rows most worth looking at, since they are the ones that were left real.
    covered = frozenset(r.row_id for r in (*scrubbed_ids, *scrubbed_names) if r.row_id is not None)

    # A dense run from 1 is a substitution; scattered short values might not be.
    numeric = sorted({int(v) for v in short_ids if v.isdigit()})
    sequential = bool(numeric) and numeric[0] <= 2 and numeric[-1] <= len(numeric) * 2

    signals = []
    if id_share >= PREVALENT:
        signals.append(
            f"{len(short_ids)} of {len(ids)} counterparty tax identifiers carry "
            f"{PLACEHOLDER_LENGTH} digits or fewer, against the {VAT_LENGTH} a registration "
            "number has" + (f", running {numeric[0]} to {numeric[-1]}" if sequential else "")
        )
    if name_share >= PREVALENT:
        signals.append(f"{len(code_names)} of {len(names)} counterparty names are one- or two-letter codes")

    side = _party(document)
    called = _CALLED.get(document, "register")
    return DocumentObservation(
        kind=ObservationKind.ANONYMISED,
        document=document,
        statement=(
            f"The {side} identifiers in this {called} appear to have been replaced before the "
            f"file was sent: {'; '.join(signals)}."
        ),
        consequence=(
            f"Every check on a {side} identifier will fire on every row, and those findings are "
            "about the substitution rather than about the taxpayer. They cannot be assessed until "
            f"the {called} is supplied with its real identifiers."
        ),
        detail={
            "identifiers": f"{len(short_ids)} of {len(ids)}" if ids else "none stated",
            "names": f"{len(code_names)} of {len(names)}" if names else "none stated",
            "sequential": "yes" if sequential else "no",
        },
        qualifies=IDENTIFIER_RULES,
        dataset=view.kind,
        covers=covered,
        suppresses=True,
    )


def _is_code(value: str) -> bool:
    """Whether a counterparty name is a placeholder rather than a name.

    One or two letters, or a short run of them - "A", "AB", "AAC". Deliberately
    not a list of names to exclude: a real company called "BP" would be caught,
    and being told the file looks scrubbed when it is not is recoverable, while
    the reverse is a screen of findings about nothing.
    """
    return len(value) <= 3 and value.isalpha()


def _sign(view: RegisterView, document: DocumentKind) -> DocumentObservation | None:
    """Whether the register runs negative, and how completely.

    A wholly negative register is a sign convention or a file of reversals; a
    mostly negative one is neither and is worth more attention, not less.
    """
    settled = getattr(view, "sign_settled", None)
    if settled is not None:
        return DocumentObservation(
            kind=ObservationKind.SIGN_SETTLED,
            document=document,
            statement=settled.statement,
            consequence=settled.consequence,
            detail={
                "settled against": settled.box,
                "declared": str(settled.declared),
                "as written": str(settled.as_written),
                "as magnitudes": str(settled.as_magnitudes),
                "lines re-read": str(settled.negated),
            },
            # NAMED with nothing named: it explains no finding, because there
            # are no findings left for it to explain.
            reach=Reach.NAMED,
            dataset=view.kind,
        )

    amounts = [r.total_incl_vat for r in view.rows if r.total_incl_vat is not None]
    if len(amounts) < ENOUGH:
        return None

    negative = [a for a in amounts if a < 0]
    share = len(negative) / len(amounts)
    if share < PREVALENT:
        return None

    total = sum(amounts, Decimal("0.00"))
    vat = sum((r.vat_charged for r in view.rows if r.vat_charged is not None), Decimal("0.00"))
    everything = share == 1.0
    called = _CALLED.get(document, "register")

    if everything:
        statement = (
            f"Every one of the {len(amounts)} lines in this {called} is negative, "
            f"totalling {total} gross and {vat} of VAT."
        )
        consequence = (
            f"Either the export carries amounts on the credit side by convention, or the {called} "
            "is entirely reversals and credit notes. The two mean opposite things and nothing in "
            "the file says which, so every amount reported below carries that sign unexamined. "
            "Confirm the convention before reading any figure here as a claim."
        )
        kind = ObservationKind.ALL_NEGATIVE
    else:
        statement = (
            f"{len(negative)} of {len(amounts)} lines in this {called} are negative "
            f"({share:.0%}), totalling {total} gross."
        )
        consequence = (
            f"A mixed-sign {called} is not a sign convention. The negative lines are reversals, "
            "credit notes or corrections, and which they are decides whether the VAT on them was "
            "properly adjusted."
        )
        kind = ObservationKind.MOSTLY_NEGATIVE

    return DocumentObservation(
        kind=kind,
        document=document,
        statement=statement,
        consequence=consequence,
        detail={
            "negative lines": f"{len(negative)} of {len(amounts)}",
            "gross total": str(total),
            "vat total": str(vat),
        },
        reach=Reach.EVERY_FIGURE,
        dataset=view.kind,
    )


def _ambiguous_reference(view: RegisterView, document: DocumentKind) -> DocumentObservation | None:
    """Whether the reference each row is identified by actually identifies one.

    Every finding this engine produces carries an ``evidence_ref``, and every
    one of those is the row's own reference - the invoice number, where the
    register states one. The whole exception log rests on that pointer being
    able to single out a line. When a register re-uses one number across
    unrelated transactions, the pointer stops pointing: an auditor opening a
    finding against invoice 41 finds five rows, different amounts, different
    dates, and no way to tell which the finding was about.

    It also quietly changes what a duplicate check means. Those rules key on
    more than the number precisely because two suppliers may legitimately share
    one, so they still answer correctly here - but "no duplicates" read against
    a register whose references already collide is a narrower statement than it
    appears, and the auditor should be told which they are reading.

    Deliberately about the engine's own contract rather than about a column. It
    asks whether the references are distinct, not whether any particular header
    was present, so a register from a system nobody here has seen is measured
    the same way.
    """
    references = [str(r.invoice_number).strip() for r in view.rows if r.invoice_number]
    if len(references) < ENOUGH:
        return None

    distinct = set(references)
    share = len(distinct) / len(references)
    if share >= DISTINCT_ENOUGH:
        return None

    repeated = Counter(references)
    worst = repeated.most_common(1)[0]
    collisions = sum(count - 1 for count in repeated.values() if count > 1)
    called = _CALLED.get(document, "register")

    return DocumentObservation(
        kind=ObservationKind.AMBIGUOUS_REFERENCE,
        document=document,
        statement=(
            f"The {called}'s {len(references)} lines carry only {len(distinct)} distinct "
            f"document references; '{worst[0]}' appears {worst[1]} times on lines that differ in "
            f"amount and date."
        ),
        consequence=(
            "A finding recorded against one of these references cannot be traced back to a single "
            f"line, because the reference does not identify one. Ask for a {called} carrying a "
            "unique line reference before treating any per-invoice finding as settled - and read "
            "the duplicate checks as narrower than they look, since they are keyed on more than "
            "the number for exactly this reason."
        ),
        detail={
            "distinct references": f"{len(distinct)} of {len(references)}",
            "repeated references": str(sum(1 for c in repeated.values() if c > 1)),
            "extra lines behind a shared reference": str(collisions),
        },
        qualifies=UNIQUENESS_RULES,
        dataset=view.kind,
    )
