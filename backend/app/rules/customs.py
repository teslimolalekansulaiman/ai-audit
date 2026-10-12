"""Checks over a register of customs declarations, in either direction.

Goods crossing the border are where a taxpayer's VAT position rests on a
document nobody in the business wrote. On the way in, the tax is assessed by
customs, paid at the border and recovered on the return as input tax - and
nothing in the purchase register carries it, so the import register is often the
only thing on the case that can support the figure the return reclaims. On the
way out, nothing is charged at all: that is what zero rating means, and the
export declaration is the evidence that the goods actually left, without which a
zero-rated sale is an ordinary standard-rated one.

The two directions are checked by one implementation. A declaration has the same
shape whichever way it went - the file heads its trader column "importer /
exporter" - so writing the checks twice would mean two behaviours drifting
apart, and the direction is a parameter instead. What differs is named in
:class:`Direction` and nowhere else: the rule codes, the return box the register
is put beside, and the fact that only an import is charged duty and VAT.

Both directions are asked the same questions, and the first several are about
the file rather than the taxpayer:

    structure   is this export the shape the engine reads, and what is missing
                from it or additional to it
    the period  do the declaration dates fall inside the period under audit
    identity    does the trader on these declarations match the taxpayer whose
                case this is
    duplicates  is a declaration recorded more than once, which would double the
                value and any tax recovered against it
    the weights is the net weight of a consignment inside its gross weight
    description does each declaration say what crossed the border, in words or
                in a commodity code
    the codes   are the commodity codes the shape a commodity code takes
    adjustments which lines are negative, and does anything link them to what
                they adjust
    currency    how much of the register is invoiced in something other than
                riyals
    the edges   which declarations sit within days of the period boundary
    concentration how much of the value moves through how few traders
    the return  does the register support what the return declares in the box
                this direction belongs to

The import side adds two more: whether the VAT stated at the border can be right
at all given the value customs assessed, and how much of the register states no
VAT at all.

Nothing here classifies goods. What was traded, whether it was for the business,
whether it is machinery or stock, and whether the tax on it is recoverable are
judgements about meaning - and a commodity code is not a shortcut to any of them,
which is why the code is checked for its shape and never read for its content.
The arithmetic and the structure are all that is decided in Python.
"""

from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from functools import lru_cache

from ..domain.documents import DocumentKind
from ..domain.money import ZERO, quantise
from ..ingest.canonical import spec_document
from ..investigation.enums import DatasetKind, RuleCategory, RuleStatus, Severity
from ..investigation.questions import DEDUCTIBILITY_QUESTION_KEY
from .cells import Cells
from .import_regime import ImportRegime, import_regime, known_deferral
from .registry import (
    CustomsLineView,
    CustomsView,
    ExceptionRecord,
    RuleContext,
    RuleOutcome,
    RuleSpec,
    Subject,
    concentrated,
    not_run,
    passed,
    rule,
)


@dataclass(frozen=True, slots=True)
class Direction:
    """Everything that differs between the two ways goods cross the border."""

    dataset: DatasetKind
    document: DocumentKind
    category: RuleCategory
    #: The rule-code prefix. What an auditor cites, so it says the direction.
    prefix: str
    #: How a sentence about this register refers to it.
    noun: str
    #: The return box this register is the support for.
    box_key: str
    box_label: str
    #: Whether the box carries a tax figure as well as a value. Only the import
    #: box does: nothing is charged on the way out.
    box_has_vat: bool

    @property
    def requires(self) -> frozenset[DatasetKind]:
        return frozenset({self.dataset})

    def code(self, suffix: str) -> str:
        return f"{self.prefix}-{suffix}"


IMPORTS = Direction(
    dataset=DatasetKind.CUSTOMS_IMPORT,
    document=DocumentKind.CUSTOMS_IMPORT,
    category=RuleCategory.IMPORTS,
    prefix="IMP",
    noun="import",
    box_key="imports_vat_at_customs",
    box_label="imports subject to VAT paid at customs",
    box_has_vat=True,
)

EXPORTS = Direction(
    dataset=DatasetKind.CUSTOMS_EXPORT,
    document=DocumentKind.CUSTOMS_EXPORT,
    category=RuleCategory.EXPORTS,
    prefix="EXP",
    noun="export",
    box_key="exports",
    box_label="exports",
    box_has_vat=False,
)


def _readable(field_name: str) -> str:
    return field_name.replace("_", " ")


def _view(ctx: RuleContext, direction: Direction) -> tuple[CustomsView | None, RuleOutcome | None]:
    """The register, or the reason there is nothing here to read.

    A dataset ingested before customs declarations were held as data is a
    different shape entirely, so the view is asked for rather than assumed - a
    rule that raised on it would report itself as broken when the truth is that
    the file predates the reading.
    """
    view = ctx.customs(direction.dataset)
    if view is not None:
        return view, None
    return None, not_run(f"No {direction.noun} register has been provided in a form these checks can read.")


# --------------------------------------------------------------- the structure
def _structure(direction: Direction) -> Callable[[RuleContext], RuleOutcome]:
    """What this export gave the engine, against what the schema declares.

    Both directions of the difference are reported, and neither is a finding
    about the taxpayer. An absent column is a limit on what everything below can
    say; an unread column is as likely to be a gap in this engine's vocabulary
    as a column nobody needs. So this is a warning about the file and never an
    exception against the trader.
    """

    def check(ctx: RuleContext) -> RuleOutcome:
        view, declined = _view(ctx, direction)
        if declined is not None:
            return declined
        if not view.lines:
            return not_run(f"The {direction.noun} register contains no declarations.")

        absent = sorted(view.missing_fields or ())
        extra = list(view.unmapped_columns or ())
        metrics = {
            "declarations": str(len(view.lines)),
            "fields_absent": str(len(absent)),
            "columns_not_read": str(len(extra)),
        }
        # Reported beside the structure because it is a fact about the file of
        # the same kind: a register naming three currencies is not wrong, and it
        # is not something to put beside a return box without looking.
        if view.currencies:
            metrics["invoice_currencies"] = ", ".join(view.currencies)

        if not absent and not extra:
            return passed(
                f"Every column the engine reads is present, and every column of the file is read "
                f"({len(view.lines)} declaration(s)).",
                evaluated=len(view.lines),
                **metrics,
            )

        exceptions = [
            ExceptionRecord(
                reference=f"Missing column: {_readable(name)}",
                computed={
                    "field": _readable(name),
                    "state": "Absent from the file",
                    "consequence": "Checks reading this field cannot run against this file.",
                },
                dataset_id=view.dataset_id,
            )
            for name in absent
        ] + [
            ExceptionRecord(
                reference=f"Column not read: {header}",
                computed={
                    "header": header,
                    "state": "Read by no check",
                    "consequence": (
                        "No canonical field was bound to this column, so nothing here examines it."
                    ),
                },
                dataset_id=view.dataset_id,
            )
            for header in extra
        ]

        parts = []
        if absent:
            parts.append(f"{len(absent)} declared field(s) absent: {', '.join(_readable(n) for n in absent)}")
        if extra:
            parts.append(f"{len(extra)} column(s) read by nothing: {', '.join(extra)}")
        return RuleOutcome(
            RuleStatus.WARNING,
            f"The file differs from the {direction.noun} register schema - {'; '.join(parts)}.",
            records_evaluated=len(view.lines),
            exceptions=exceptions,
            metrics=metrics,
            unit="column",
        )

    return check


# --------------------------------------------------------------- duplicates
def _duplicates(direction: Direction) -> Callable[[RuleContext], RuleOutcome]:
    """The same declaration number on more than one line.

    A declaration that itemises its goods legitimately repeats its number down
    several lines, and those lines differ. So repetition alone is not the
    finding: what is reported is repetition where the value repeats too, which
    is the shape a file duplicated by an export or a re-run of the same period
    actually takes.
    """

    def check(ctx: RuleContext) -> RuleOutcome:
        view, declined = _view(ctx, direction)
        if declined is not None:
            return declined
        numbered = [line for line in view.lines if (line.declaration_number or "").strip()]
        if not numbered:
            return not_run("No declaration on this register carries a declaration number.")

        grouped: dict[tuple[str, str], list] = defaultdict(list)
        for line in numbered:
            key = (line.declaration_number.strip().upper(), str(line.customs_value))
            grouped[key].append(line)

        repeated = {key: lines for key, lines in grouped.items() if len(lines) > 1}
        if not repeated:
            return passed(
                f"No declaration number repeats with the same value across {len(numbered)} line(s).",
                evaluated=len(numbered),
                declarations=str(len(numbered)),
            )

        exceptions = []
        exposure = ZERO
        for (number, _), lines in sorted(repeated.items()):
            duplicated = quantise(sum((line.customs_value or ZERO for line in lines[1:]), start=Decimal(0)))
            vat = quantise(sum((line.import_vat or ZERO for line in lines[1:]), start=Decimal(0)))
            exposure += duplicated
            exceptions.append(
                ExceptionRecord(
                    reference=number,
                    computed={
                        "occurrences": str(len(lines)),
                        "rows": ", ".join(str(line.row_number) for line in lines),
                        "value_each": str(lines[0].customs_value),
                        "value_repeated": str(duplicated),
                    },
                    amount=duplicated,
                    vat_impact=vat or None,
                    row_id=lines[1].row_id,
                    # The line it repeats, and any further repeats, drawn
                    # together with it.
                    with_rows=(lines[0].row_id, *(line.row_id for line in lines[2:])),
                    dataset_id=view.dataset_id,
                )
            )

        return RuleOutcome(
            RuleStatus.EXCEPTION,
            f"{len(exceptions)} declaration number(s) appear more than once with the same value, "
            f"repeating SAR {exposure:,} of declared value.",
            records_evaluated=len(numbered),
            exceptions=exceptions,
            amount_affected=exposure,
            metrics={"duplicated_declarations": str(len(exceptions)), "value_repeated": str(exposure)},
            unit="declaration",
        )

    return check


# ------------------------------------------------------------------- weights
def _weights(direction: Direction) -> Callable[[RuleContext], RuleOutcome]:
    def check(ctx: RuleContext) -> RuleOutcome:
        view, declined = _view(ctx, direction)
        if declined is not None:
            return declined
        testable = [
            line for line in view.lines if line.gross_weight is not None and line.net_weight is not None
        ]
        if not testable:
            return not_run(
                "This register does not state both a gross and a net weight, so neither can be "
                "checked against the other."
            )

        exceptions = [
            ExceptionRecord(
                reference=line.reference,
                computed={
                    "gross_weight": str(line.gross_weight),
                    "net_weight": str(line.net_weight),
                    "excess": str(line.net_weight - line.gross_weight),
                },
                row_id=line.row_id,
                dataset_id=view.dataset_id,
            )
            for line in testable
            if line.net_weight > line.gross_weight
        ]
        if not exceptions:
            return passed(
                f"Net weight is within gross weight on all {len(testable)} declaration(s) stating both.",
                evaluated=len(testable),
                declarations_tested=str(len(testable)),
            )
        return RuleOutcome(
            RuleStatus.WARNING,
            f"{len(exceptions)} declaration(s) state a net weight above their gross weight, which "
            "cannot be so - the two columns are the wrong way round in the file or in the reading.",
            records_evaluated=len(testable),
            exceptions=exceptions,
            metrics={"declarations_tested": str(len(testable)), "impossible": str(len(exceptions))},
        )

    return check


# ------------------------------------------------------------ against the return
def _against_the_return(direction: Direction) -> Callable[[RuleContext], RuleOutcome]:
    """The register's own total against the box the return declares it in.

    Only the sides the two documents both state are compared. A return that
    leaves the box empty and a register that carries no VAT column are different
    facts, and each is reported as the side it is rather than as a difference of
    the whole amount against nothing.
    """

    def check(ctx: RuleContext) -> RuleOutcome:
        view, declined = _view(ctx, direction)
        if declined is not None:
            return declined
        declared = ctx.vat_return()
        if declared is None:
            return not_run(
                f"Both the {direction.noun} register and the VAT return are needed for this comparison."
            )

        stated_value = declared.amount(direction.box_key)
        stated_vat = declared.vat(direction.box_key) if direction.box_has_vat else None
        if stated_value is None and stated_vat is None:
            return not_run(
                f"The return does not declare a figure for {direction.box_label}, so there is "
                "nothing to compare the register against."
            )

        exceptions: list[ExceptionRecord] = []
        metrics = {"declarations": str(len(view.lines))}
        # The box is the tax paid at customs, so it is set against the
        # declarations on which tax was paid - the regime the comparison of
        # regimes calls paid, by the same test. Summed whole, a declaration
        # deferred to the return read as value the customs box failed to
        # declare. Where the register carries no VAT column there is no regime
        # to read and the whole register is compared, as it always was.
        set_apart: dict[ImportRegime, int] = {}
        total_value, total_vat = view.total_value, view.total_vat
        if direction.box_has_vat and "import_vat" not in (view.missing_fields or ()):
            paid = []
            for line in view.lines:
                regime = import_regime(line)
                if regime is ImportRegime.PAID:
                    paid.append(line)
                else:
                    set_apart[regime] = set_apart.get(regime, 0) + 1
            if set_apart:
                total_value = quantise(sum((line.customs_value or ZERO for line in paid), ZERO))
                total_vat = quantise(sum((line.import_vat or ZERO for line in paid), ZERO))
                for regime, count in set_apart.items():
                    metrics[f"set_apart_{regime.value.lower()}"] = str(count)

        def compare(label: str, box: Decimal | None, register: Decimal, absent: str | None) -> None:
            if box is None:
                return
            metrics[f"return_{label}"] = str(box)
            metrics[f"register_{label}"] = str(register)
            if absent:
                metrics[f"{label}_note"] = absent
                return
            difference = quantise(box - register)
            metrics[f"difference_{label}"] = str(difference)
            if ctx.tolerance.within_aggregate(difference):
                return
            exceptions.append(
                ExceptionRecord(
                    reference=f"{direction.box_label} - {label}",
                    computed={
                        "declared_on_return": str(box),
                        "supported_by_register": str(register),
                        "difference": str(difference),
                    },
                    amount=difference if label == "value" else None,
                    vat_impact=difference if label == "vat" else None,
                    dataset_id=view.dataset_id,
                )
            )

        compare("value", stated_value, total_value, None)
        if direction.box_has_vat:
            compare(
                "vat",
                stated_vat,
                total_vat,
                "The register carries no VAT column, so its total is not evidence of nothing paid."
                if "import_vat" in (view.missing_fields or ())
                else None,
            )

        if not exceptions:
            said = f"What the return declares as {direction.box_label} agrees with the register"
            if set_apart:
                # Said, because the agreement is with fewer declarations than the
                # register holds - possibly none of them.
                said += (
                    f"'s {len(view.lines) - sum(set_apart.values())} declaration(s) on which tax was "
                    f"paid at the border; {_set_apart_said(set_apart)}"
                )
            return passed(f"{said}.", evaluated=len(view.lines), **metrics)
        return RuleOutcome(
            RuleStatus.EXCEPTION,
            f"{len(exceptions)} of the {direction.noun} figures on the return are not supported by "
            "the register of declarations.",
            records_evaluated=len(view.lines),
            exceptions=exceptions,
            metrics=metrics,
        )

    return check


# -------------------------------------------------------------------- the period
def _period(direction: Direction) -> Callable[[RuleContext], RuleOutcome]:
    """Whether these declarations belong to the period the case is auditing.

    Out of period is not out of order. A declaration cleared the week before the
    quarter began is legitimate evidence of stock sold inside it, and a claim
    made one period late is a timing question rather than a false one. What is
    not legitimate is including either silently in a total put beside a return
    box, so the population is split and both halves are stated.
    """

    def check(ctx: RuleContext) -> RuleOutcome:
        view, declined = _view(ctx, direction)
        if declined is not None:
            return declined
        if ctx.period_from is None or ctx.period_to is None:
            return not_run(
                "This case states no audit period, so a declaration cannot be placed inside or outside one."
            )

        dated = [line for line in view.lines if line.declaration_date is not None]
        undated = [line for line in view.lines if line.declaration_date is None]
        if not dated:
            return not_run(
                f"No declaration on this {direction.noun} register carries a date that could be read."
            )

        outside = [line for line in dated if not (ctx.period_from <= line.declaration_date <= ctx.period_to)]
        outside_value = quantise(sum((line.customs_value or ZERO for line in outside), ZERO))
        undated_value = quantise(sum((line.customs_value or ZERO for line in undated), ZERO))
        metrics = {
            "declarations": str(len(view.lines)),
            "dated": str(len(dated)),
            "undated": str(len(undated)),
            "outside_the_period": str(len(outside)),
            "value_outside": str(outside_value),
            "value_undated": str(undated_value),
            "audit_period": f"{ctx.period_from.isoformat()} to {ctx.period_to.isoformat()}",
        }
        if not outside and not undated:
            return passed(
                f"Every one of {len(dated)} declaration(s) is dated inside the period under audit.",
                evaluated=len(dated),
                **metrics,
            )

        cells = Cells(view.lines)
        exceptions = [
            ExceptionRecord(
                reference=line.reference,
                computed={
                    "declaration_date": line.declaration_date.isoformat(),
                    "audit_period": metrics["audit_period"],
                    "placement": "before" if line.declaration_date < ctx.period_from else "after",
                },
                amount=line.customs_value,
                vat_impact=line.import_vat,
                row_id=line.row_id,
                dataset_id=view.dataset_id,
            )
            for line in outside
        ] + [
            ExceptionRecord(
                reference=line.reference,
                computed={
                    # What the date cell held, which "not stated" asserted
                    # whatever it was: an empty cell and a date that would not
                    # read are different things to ask the taxpayer about.
                    "declaration_date_cell": cells.of(line, "declaration_date"),
                    **({"hijri_date": line.hijri_date} if line.hijri_date else {}),
                    "consequence": "This line cannot be placed inside or outside the period.",
                },
                amount=line.customs_value,
                row_id=line.row_id,
                dataset_id=view.dataset_id,
            )
            for line in undated
        ]
        parts = []
        if outside:
            parts.append(f"{len(outside)} carrying SAR {outside_value:,} fall outside it")
        if undated:
            parts.append(f"{len(undated)} carrying SAR {undated_value:,} state no date")
        return RuleOutcome(
            RuleStatus.WARNING,
            f"Not every declaration on this {direction.noun} register belongs to the period under "
            f"audit - {'; and '.join(parts)}. Out of period is not out of order; included in a "
            "total put beside a return box, it is.",
            records_evaluated=len(view.lines),
            exceptions=exceptions,
            amount_affected=outside_value + undated_value or None,
            metrics=metrics,
        )

    return check


# ------------------------------------------------------------------- the trader
def _digits(value: str | None) -> str:
    """A tax identifier reduced to what can be compared.

    Spacing, punctuation and any prefix a customs system adds are stripped, so a
    number written one way on a registration and another on a declaration is
    still recognised as the same number. Nothing else is normalised: two
    different numbers stay different.
    """
    return "".join(character for character in (value or "") if character.isdigit())


def _is_the_taxpayer(stated: str | None, known: set[str]) -> bool:
    """Whether a declaration's trader identifier is the audited taxpayer's.

    A registration carries two numbers for one entity and the shorter is the
    start of the longer, so a declaration stating either is stating the same
    taxpayer. Matching on that relationship rather than on equality is what
    stops a file quoting the shorter number being reported as somebody else's
    throughout.

    Only values at least as long as the shortest registered identifier are
    compared at all. A customs system's own four-digit trader code is not a
    short tax number and must not be read as the start of one - it would match
    every taxpayer whose number begins with the same digit.
    """
    digits = _digits(stated)
    floor = min((len(one) for one in known), default=0)
    if len(digits) < floor or not floor:
        return False
    return any(digits == one or digits.startswith(one) or one.startswith(digits) for one in known)


def _identity(direction: Direction) -> Callable[[RuleContext], RuleOutcome]:
    """Whether these declarations were filed by the taxpayer under audit.

    A register of somebody else's declarations supports nothing on this case, and
    it is the easiest thing in the world to attach by accident - a broker's
    export covers every client they clear for. But it is also legitimate: goods
    are cleared by agents and exported on a customer's account, and a mismatch is
    the start of a question about the arrangement rather than the end of one.
    So the mismatch is reported with the identifier it found, and nothing is
    concluded from it.
    """

    def check(ctx: RuleContext) -> RuleOutcome:
        view, declined = _view(ctx, direction)
        if declined is not None:
            return declined
        known = {_digits(ctx.taxpayer_vat_number), _digits(ctx.taxpayer_tin)} - {""}
        if not known:
            return not_run(
                "This case carries no registered identifier for the taxpayer, so the trader named "
                "on these declarations cannot be compared with one."
            )

        floor = min(len(one) for one in known)
        stated = [line for line in view.lines if len(_digits(line.trader_vatin)) >= floor]
        if not stated:
            return not_run(
                f"No declaration on this {direction.noun} register states a trader identifier long "
                "enough to be a tax number, so none of them can be tied to the taxpayer or to "
                "anybody else."
            )

        mismatched = [line for line in stated if not _is_the_taxpayer(line.trader_vatin, known)]
        value = quantise(sum((line.customs_value or ZERO for line in mismatched), ZERO))
        metrics = {
            "declarations": str(len(view.lines)),
            "stating_an_identifier": str(len(stated)),
            "without_a_comparable_identifier": str(len(view.lines) - len(stated)),
            "not_the_taxpayer": str(len(mismatched)),
            "value_not_the_taxpayer": str(value),
        }
        if not mismatched:
            return passed(
                f"Every one of {len(stated)} declaration(s) stating a trader identifier states the "
                "taxpayer's own.",
                evaluated=len(stated),
                **metrics,
            )
        return RuleOutcome(
            RuleStatus.WARNING,
            f"{len(mismatched)} of {len(stated)} declaration(s) name a trader other than the "
            f"taxpayer under audit, carrying SAR {value:,}. Goods are legitimately cleared by "
            "agents and exported on a customer's account, so what this is depends on the "
            "arrangement behind it.",
            records_evaluated=len(stated),
            exceptions=[
                ExceptionRecord(
                    reference=line.reference,
                    computed={
                        "trader_on_the_declaration": (line.trader_vatin or "").strip(),
                        "trader_name": (line.trader_name or "").strip(),
                        "taxpayer_under_audit": ctx.taxpayer_vat_number or ctx.taxpayer_tin or "",
                    },
                    amount=line.customs_value,
                    row_id=line.row_id,
                    dataset_id=view.dataset_id,
                )
                for line in mismatched
            ],
            amount_affected=value or None,
            metrics=metrics,
        )

    return check


# -------------------------------------------------------------- what was traded
def _described(direction: Direction) -> Callable[[RuleContext], RuleOutcome]:
    """Whether each declaration says what crossed the border.

    In words or in a commodity code - either will do, and the point is that one
    of them is there. Nothing here reads the description: what is measured is
    whether there is anything to read, because a line describing nothing cannot
    be matched to an invoice, tied to an asset or classified by anybody, and the
    value riding on those lines is what says how much that costs.
    """

    def check(ctx: RuleContext) -> RuleOutcome:
        view, declined = _view(ctx, direction)
        if declined is not None:
            return declined

        silent = [
            line
            for line in view.lines
            if not (line.description or "").strip() and not (line.hs_code or "").strip()
        ]
        value = quantise(sum((line.customs_value or ZERO for line in silent), ZERO))
        total = quantise(sum((line.customs_value or ZERO for line in view.lines), ZERO))
        metrics = {
            "declarations": str(len(view.lines)),
            "saying_nothing": str(len(silent)),
            "value_undescribed": str(value),
            "value_declared": str(total),
        }
        if not silent:
            return passed(
                f"Every one of {len(view.lines)} declaration(s) carries a description or a commodity code.",
                evaluated=len(view.lines),
                **metrics,
            )
        share = quantise(value / total * 100) if total else ZERO
        return RuleOutcome(
            RuleStatus.WARNING,
            f"{len(silent)} of {len(view.lines)} declaration(s) carry neither a description nor a "
            f"commodity code, covering SAR {value:,} - {share}% of the value on this register. "
            "Nothing can match, classify or trace those lines.",
            records_evaluated=len(view.lines),
            exceptions=[
                ExceptionRecord(
                    reference=line.reference,
                    computed={
                        "description": "not stated",
                        "commodity_code": "not stated",
                        "consequence": "This line cannot be matched, classified or traced.",
                    },
                    amount=line.customs_value,
                    row_id=line.row_id,
                    dataset_id=view.dataset_id,
                )
                for line in silent
            ],
            amount_affected=value or None,
            metrics=metrics,
        )

    return check


#: What a commodity code looks like anywhere it is used: an even number of
#: digits, six at the narrowest and a national extension beyond that. Only the
#: shape is tested. What a code *means* - the rate it attracts, the relief it
#: qualifies for - is a question for a reference table this platform does not
#: hold, and guessing at it from the digits would be inventing a treatment.
_CODE_LENGTHS = frozenset({6, 8, 10, 12})


def _codes(direction: Direction) -> Callable[[RuleContext], RuleOutcome]:
    """Whether the commodity codes are the shape a commodity code takes.

    Shape only, and said so in the summary: a code that is the right length is
    not thereby the right code, and a file whose codes are all well-formed has
    been checked for typing errors and nothing else.
    """

    def check(ctx: RuleContext) -> RuleOutcome:
        view, declined = _view(ctx, direction)
        if declined is not None:
            return declined
        coded = [line for line in view.lines if (line.hs_code or "").strip()]
        if not coded:
            return not_run(f"No declaration on this {direction.noun} register carries a commodity code.")

        malformed = [
            line
            for line in coded
            if len(_digits(line.hs_code)) not in _CODE_LENGTHS
            or _digits(line.hs_code) != "".join((line.hs_code or "").split()).replace(".", "")
        ]
        metrics = {
            "declarations": str(len(view.lines)),
            "carrying_a_code": str(len(coded)),
            "malformed": str(len(malformed)),
            "tested_for": "shape only - digit count and separators, never meaning",
        }
        if not malformed:
            return passed(
                f"All {len(coded)} commodity code(s) on this register are the shape a commodity "
                "code takes. What they mean is not tested here.",
                evaluated=len(coded),
                **metrics,
            )
        return RuleOutcome(
            RuleStatus.WARNING,
            f"{len(malformed)} of {len(coded)} commodity code(s) are not the shape a commodity code "
            "takes. A code that cannot be read cannot be looked up, whatever it was meant to say.",
            records_evaluated=len(coded),
            exceptions=[
                ExceptionRecord(
                    reference=line.reference,
                    computed={
                        "commodity_code": (line.hs_code or "").strip(),
                        "digits": str(len(_digits(line.hs_code))),
                        "expected": "6, 8, 10 or 12 digits",
                    },
                    amount=line.customs_value,
                    row_id=line.row_id,
                    dataset_id=view.dataset_id,
                )
                for line in malformed
            ],
            metrics=metrics,
        )

    return check


# --------------------------------------------------------------- the adjustments
def _adjustments(direction: Direction) -> Callable[[RuleContext], RuleOutcome]:
    """Declarations carrying a negative value, and what they adjust.

    A negative line is an amendment, a cancellation or a re-export, and each is
    ordinary. What is not ordinary is one sitting in a register with nothing it
    reduces: netted into the total it lowers the figure put beside a return box
    by an amount nobody traced, and left out it raises it by the same. So the
    population is reported with whether the declaration it adjusts is on this
    file at all.
    """

    def check(ctx: RuleContext) -> RuleOutcome:
        view, declined = _view(ctx, direction)
        if declined is not None:
            return declined
        valued = [line for line in view.lines if line.customs_value is not None]
        if not valued:
            return not_run(
                f"No declaration on this {direction.noun} register states a value, so none of them "
                "can be read as an adjustment to another."
            )

        negative = [line for line in valued if line.customs_value < ZERO]
        if not negative:
            return passed(
                f"No declaration among {len(valued)} states a negative value.",
                evaluated=len(valued),
                declarations_tested=str(len(valued)),
                adjustments="0",
            )

        positives = {
            (line.declaration_number or "").strip().upper()
            for line in valued
            if line.customs_value > ZERO and (line.declaration_number or "").strip()
        }
        unlinked = [
            line for line in negative if (line.declaration_number or "").strip().upper() not in positives
        ]
        value = quantise(sum((line.customs_value or ZERO for line in negative), ZERO))
        unlinked_value = quantise(sum((line.customs_value or ZERO for line in unlinked), ZERO))
        metrics = {
            "declarations_tested": str(len(valued)),
            "adjustments": str(len(negative)),
            "value_of_adjustments": str(value),
            "without_an_original_on_this_file": str(len(unlinked)),
            "value_without_an_original": str(unlinked_value),
        }
        return RuleOutcome(
            RuleStatus.WARNING,
            f"{len(negative)} declaration(s) carry a negative value totalling SAR {value:,}, of "
            f"which {len(unlinked)} name no declaration that is also on this file. Netted into the "
            "total these lower the figure put beside a return box; left out they raise it.",
            records_evaluated=len(valued),
            exceptions=[
                ExceptionRecord(
                    reference=line.reference,
                    computed={
                        "customs_value": str(line.customs_value),
                        "original_on_this_file": (
                            "no" if line in unlinked else "yes, under the same declaration number"
                        ),
                    },
                    amount=line.customs_value,
                    vat_impact=line.import_vat,
                    row_id=line.row_id,
                    dataset_id=view.dataset_id,
                )
                for line in negative
            ],
            amount_affected=abs(value) or None,
            metrics=metrics,
        )

    return check


# ------------------------------------------------------------------- the currency
@lru_cache(maxsize=1)
def _local_currency() -> str:
    """The currency the jurisdiction's figures are stated in.

    Read from the spec rather than typed here, so the one place that declares
    what jurisdiction this engine audits stays the one place that declares it.
    """
    return str(spec_document().get("currency") or "").upper()


def _currency(direction: Direction) -> Callable[[RuleContext], RuleOutcome]:
    """How much of this register was invoiced in something other than riyals.

    The value column is stated in riyals - it is what the column is headed - so
    this changes no arithmetic. What it changes is what a difference against a
    return box means: a register a third of which was invoiced abroad carries
    whatever rate the declarant used on the day, and a variance of that size has
    an explanation before it has a finding.
    """

    def check(ctx: RuleContext) -> RuleOutcome:
        view, declined = _view(ctx, direction)
        if declined is not None:
            return declined
        stated = [line for line in view.lines if (line.invoice_currency or "").strip()]
        if not stated:
            return not_run(
                f"No declaration on this {direction.noun} register names the currency it was invoiced in."
            )

        local = _local_currency()
        foreign = [line for line in stated if (line.invoice_currency or "").strip().upper() != local]
        value = quantise(sum((line.customs_value or ZERO for line in foreign), ZERO))
        total = quantise(sum((line.customs_value or ZERO for line in view.lines), ZERO))
        metrics = {
            "declarations": str(len(view.lines)),
            "naming_a_currency": str(len(stated)),
            "invoiced_abroad": str(len(foreign)),
            "value_invoiced_abroad": str(value),
            "currencies": ", ".join(view.currencies) or "",
        }
        if not foreign:
            return passed(
                f"Every one of {len(stated)} declaration(s) naming a currency names {local}.",
                evaluated=len(stated),
                **metrics,
            )
        share = quantise(value / total * 100) if total else ZERO
        return RuleOutcome(
            RuleStatus.WARNING,
            f"{len(foreign)} of {len(stated)} declaration(s) were invoiced in a currency other than "
            f"{local}, carrying SAR {value:,} - {share}% of the value on this register. The value "
            "column is in riyals whatever the invoice was, so a difference against a return box of "
            "about this size has a conversion behind it before it has a finding.",
            records_evaluated=len(stated),
            exceptions=[
                ExceptionRecord(
                    reference=line.reference,
                    computed={
                        "invoice_currency": (line.invoice_currency or "").strip(),
                        "customs_value": str(line.customs_value),
                    },
                    amount=line.customs_value,
                    row_id=line.row_id,
                    dataset_id=view.dataset_id,
                )
                for line in foreign
            ],
            metrics=metrics,
        )

    return check


# ---------------------------------------------------------------- the boundary
#: How close to the start or end of the period a declaration has to fall before
#: it is worth reading against the return that claimed it. Days, because that is
#: the unit a clearance and an accounting cut-off differ by.
_BOUNDARY_DAYS = 7


def _boundary(direction: Direction) -> Callable[[RuleContext], RuleOutcome]:
    """Declarations sitting within days of the period's edge.

    Never a finding, and the summary says so. Goods cross the border on one date
    and are accounted for on another, and the two falling either side of a
    quarter end is the ordinary case rather than the suspicious one - which is
    exactly why the population is worth having in front of an auditor reading a
    difference between this register and the return.
    """

    def check(ctx: RuleContext) -> RuleOutcome:
        view, declined = _view(ctx, direction)
        if declined is not None:
            return declined
        if ctx.period_from is None or ctx.period_to is None:
            return not_run(
                "This case states no audit period, so no declaration can be measured against its boundary."
            )
        dated = [line for line in view.lines if line.declaration_date is not None]
        if not dated:
            return not_run(
                f"No declaration on this {direction.noun} register carries a date that could be read."
            )

        near = [
            line
            for line in dated
            if abs((line.declaration_date - ctx.period_from).days) <= _BOUNDARY_DAYS
            or abs((line.declaration_date - ctx.period_to).days) <= _BOUNDARY_DAYS
        ]
        value = quantise(sum((line.customs_value or ZERO for line in near), ZERO))
        metrics = {
            "declarations_dated": str(len(dated)),
            "within_days": str(_BOUNDARY_DAYS),
            "near_a_boundary": str(len(near)),
            "value_near_a_boundary": str(value),
            "audit_period": f"{ctx.period_from.isoformat()} to {ctx.period_to.isoformat()}",
        }
        if not near:
            return passed(
                f"No declaration falls within {_BOUNDARY_DAYS} day(s) of either end of the period "
                "under audit.",
                evaluated=len(dated),
                **metrics,
            )
        return passed(
            f"{len(near)} declaration(s) carrying SAR {value:,} fall within {_BOUNDARY_DAYS} day(s) "
            "of an end of the period. Goods cross the border on one date and are accounted for on "
            "another; this is the population where the two can differ, not a finding.",
            evaluated=len(dated),
            **metrics,
        )

    return check


# ------------------------------------------------------------ the concentration
def _concentration(direction: Direction) -> Callable[[RuleContext], RuleOutcome]:
    """How much of the value moves through how few traders, and from where.

    A measurement. What it is for is sampling: an auditor testing ten
    declarations out of four hundred wants the ten that carry the money, and a
    register where one counterparty holds most of it is a different sampling
    problem from one spread evenly.
    """

    def check(ctx: RuleContext) -> RuleOutcome:
        view, declined = _view(ctx, direction)
        if declined is not None:
            return declined
        valued = [line for line in view.lines if line.customs_value is not None]
        if not valued:
            return not_run(f"No declaration on this {direction.noun} register states a value to aggregate.")

        named = [line for line in valued if (line.trader_name or line.trader_vatin or "").strip()]
        if not named:
            return not_run(
                f"No declaration on this {direction.noun} register names its trader, so the value "
                "cannot be grouped by who moved it."
            )

        by_trader: dict[str, Decimal] = defaultdict(lambda: ZERO)
        for line in named:
            key = (line.trader_name or line.trader_vatin or "").strip()
            by_trader[key] += line.customs_value or ZERO
        ranking = concentrated(by_trader)
        total = quantise(sum(by_trader.values(), start=ZERO))
        top = ranking.ranked[:5]
        share = quantise(ranking.share(len(top)) * 100)

        countries: dict[str, Decimal] = defaultdict(lambda: ZERO)
        for line in valued:
            place = (line.origin_country or line.destination_country or "").strip()
            if place:
                countries[place] += line.customs_value or ZERO

        headline = (
            f"{len(by_trader)} trader(s) account for SAR {total:,} of declared value; "
            f"the largest {len(top)} carry {share}% of it."
        )
        if ranking.negatives:
            # "of it" would point at the net, which is not what the share is of.
            headline = (
                f"{len(by_trader)} trader(s) declared SAR {total:,} net, moving SAR "
                f"{quantise(ranking.size):,} either way; the largest {len(top)} carry {share}% "
                "of what moved."
            )

        return passed(
            " ".join(said for said in (headline, ranking.says("trader")) if said),
            evaluated=len(named),
            declarations_tested=str(len(named)),
            declarations_without_a_trader=str(len(valued) - len(named)),
            traders=str(len(by_trader)),
            value_declared=str(total),
            share_of=str(quantise(ranking.size)),
            top_share_percent=str(share),
            largest=", ".join(f"{name} SAR {quantise(value):,}" for name, value in top),
            countries=", ".join(
                f"{place} SAR {quantise(value):,}" for place, value in concentrated(countries).ranked[:5]
            ),
        )

    return check


# ------------------------------------------------------- imports only: the tax
def _import_vat_floor(ctx: RuleContext) -> RuleOutcome:
    """Whether the tax stated at the border can be right at all.

    One-sided on purpose. The base for import VAT is the customs value plus duty
    plus the charges a declaration carries, and a register that omits any of
    those cannot support an equality test - a line that looks 200 short may
    simply have paid duty this file does not show. What that uncertainty cannot
    do is make a figure *below* the rate on the value alone correct, so that is
    what is tested, and the finding is stated as the shortfall against the
    narrowest lawful base rather than as the tax due.
    """
    view, declined = _view(ctx, IMPORTS)
    if declined is not None:
        return declined
    # A value the file did not state was worked out from the VAT due, at the
    # standard rate. Testing that VAT against it is the same division run
    # backwards: it can only ever agree, or - set against the VAT collected on a
    # deferred import - report the whole deferral as a shortfall. Neither is a
    # test, so those declarations are left out and counted.
    derived = [line for line in view.lines if line.value_derived]
    testable = [
        line
        for line in view.lines
        if _vat_due(line) is not None and line.customs_value is not None and line not in derived
    ]
    if not testable:
        if derived:
            return not_run(
                f"{len(derived)} declaration(s) state no customs value; the value used for them was "
                "derived from the VAT due, so that VAT cannot be tested against it."
            )
        return not_run(
            "This register states no VAT against a customs value, so what was paid at the "
            "border cannot be tested from it."
        )

    rate = ctx.standard_rate
    exceptions = []
    shortfall = ZERO
    for line in testable:
        floor = quantise((line.customs_value or ZERO) * rate)
        stated = _vat_due(line) or ZERO
        difference = quantise(floor - stated)
        if difference <= ZERO or ctx.tolerance.within_line(difference):
            continue
        shortfall += difference
        computed = {
            "customs_value": str(line.customs_value),
            "import_vat_stated": str(line.import_vat),
            "standard_rate": f"{rate:.2%}",
            "vat_on_value_alone": str(floor),
            "shortfall": str(difference),
        }
        if line.expected_vat is not None:
            computed["vat_due_stated"] = str(line.expected_vat)
        exceptions.append(
            ExceptionRecord(
                reference=line.reference,
                computed=computed,
                amount=line.customs_value,
                vat_impact=difference,
                row_id=line.row_id,
                dataset_id=view.dataset_id,
            )
        )

    scope = {
        "declarations_tested": str(len(testable)),
        "declarations_held": str(len(view.lines)),
        "declarations_with_a_derived_value": str(len(derived)),
        "standard_rate": f"{rate:.2%}",
    }
    if not exceptions:
        return passed(
            f"Every one of {len(testable)} declaration(s) stating VAT carries at least the "
            f"standard rate on its customs value.",
            evaluated=len(testable),
            **scope,
        )
    return RuleOutcome(
        RuleStatus.EXCEPTION,
        f"{len(exceptions)} declaration(s) state less VAT than the standard rate on the customs "
        f"value alone, short by SAR {shortfall:,} before any duty or charges.",
        records_evaluated=len(testable),
        exceptions=exceptions,
        vat_impact=shortfall,
        metrics={**scope, "shortfall": str(shortfall)},
    )


def _vat_due(line: CustomsLineView) -> Decimal | None:
    """The VAT a declaration was liable to: what was due where the file says,
    else what was collected.

    Deferral moves when the tax is paid, not how much of it there is. Set
    against the VAT collected, a deferred import reads as short by every riyal
    of it; the figure that can be wrong at the border is the one that was due.
    """
    return line.expected_vat if line.expected_vat is not None else line.import_vat


_SET_APART_SAID: dict[ImportRegime, str] = {
    ImportRegime.DEFERRED: "deferred to the return, compared with the reverse-charge box instead",
    ImportRegime.NOTHING_DUE: "with nothing due",
    ImportRegime.UNSTATED: "stating no VAT, so in neither regime",
    ImportRegime.OTHER: "stating a negative figure",
}


def _set_apart_said(set_apart: dict[ImportRegime, int]) -> str:
    return "; ".join(f"{count} {_SET_APART_SAID[regime]}" for regime, count in set_apart.items())


# --------------------------------------------- imports only: what states no tax
def _no_vat_stated(ctx: RuleContext) -> RuleOutcome:
    """How much of an import register states no VAT at all.

    Three different facts arrive at the same figure and this separates only the
    two it can. A declaration may carry a zero because the goods were relieved,
    exempt or zero rated; it may carry nothing because the export did not
    include the column on that row; and a register with no VAT column anywhere
    is a third thing again, reported by the structure check rather than here.

    None of the three is a finding. What makes the population worth producing is
    that input tax recovered on the return has to be supported by tax actually
    charged at the border, and the part of the register stating none of it is
    the part that supports nothing.
    """
    view, declined = _view(ctx, IMPORTS)
    if declined is not None:
        return declined
    if "import_vat" in (view.missing_fields or ()):
        return not_run(
            "This import register carries no VAT column at all, so nothing on it states whether "
            "tax was charged at the border."
        )

    # A declaration that collected nothing on tax that was due is not a
    # declaration that carried none: the tax went to the return, and the
    # comparison of deferred imports with box 9 is where it is tested.
    deferred = [line for line in view.lines if known_deferral(line)]
    zero_rated = [
        line
        for line in view.lines
        if line.import_vat is not None and line.import_vat == ZERO and line not in deferred
    ]
    silent = [line for line in view.lines if line.import_vat is None]
    value = quantise(sum((line.customs_value or ZERO for line in (*zero_rated, *silent)), ZERO))
    total = quantise(sum((line.customs_value or ZERO for line in view.lines), ZERO))
    metrics = {
        "declarations": str(len(view.lines)),
        "stating_zero_vat": str(len(zero_rated)),
        "stating_no_vat_figure": str(len(silent)),
        "deferred_to_the_return": str(len(deferred)),
        "value_carrying_no_tax": str(value),
        "value_declared": str(total),
    }
    if not zero_rated and not silent:
        said = f"Every one of {len(view.lines)} declaration(s) states VAT charged at the border"
        if deferred:
            said += (
                f", or VAT due and deferred to the return - {len(deferred)} of them, whose tax the "
                "return has to carry"
            )
        return passed(f"{said}.", evaluated=len(view.lines), **metrics)
    share = quantise(value / total * 100) if total else ZERO
    return RuleOutcome(
        RuleStatus.WARNING,
        f"{len(zero_rated) + len(silent)} of {len(view.lines)} declaration(s) carry no import VAT - "
        f"{len(zero_rated)} state zero and {len(silent)} state nothing at all - covering SAR "
        f"{value:,}, {share}% of the value on this register. Goods can be relieved, exempt or zero "
        "rated at the border; this is the part of the register that supports no input tax, not a "
        "finding that any of it should have.",
        records_evaluated=len(view.lines),
        exceptions=[
            ExceptionRecord(
                reference=line.reference,
                computed={
                    "customs_value": str(line.customs_value),
                    "import_vat": "0.00" if line.import_vat is not None else "not stated",
                    "reading": (
                        "The declaration states no tax was charged."
                        if line.import_vat is not None
                        else "The file gives no figure for this line."
                    ),
                },
                amount=line.customs_value,
                row_id=line.row_id,
                dataset_id=view.dataset_id,
            )
            for line in (*zero_rated, *silent)
        ],
        amount_affected=value or None,
        metrics=metrics,
    )


# ------------------------------------------------------------------ registration
def _register(direction: Direction) -> None:
    """Every check both directions get, under this direction's codes."""
    rule(
        RuleSpec(
            direction.code("STR-001"),
            f"The {direction.noun} register carries the columns the checks need",
            direction.category,
            direction.requires,
            Severity.MEDIUM,
            "Every field the canonical schema declares for this register is compared with what the "
            "file bound, in both directions: fields the schema expected and no column supplied, and "
            "columns the file supplied that no field reads. Reported before any verdict about the "
            "taxpayer, because a check can only speak for the columns it had.",
            evidence_hints=(direction.document,),
            about=Subject.FILE,
        )
    )(_structure(direction))

    rule(
        RuleSpec(
            direction.code("DUP-001"),
            "A customs declaration is recorded once",
            direction.category,
            direction.requires,
            Severity.HIGH,
            "Declaration numbers appearing on more than one line with the same value. A declaration "
            "recorded twice doubles the value declared and any tax claimed against it.",
            evidence_hints=(direction.document,),
            regulatory_tags=(direction.noun, "customs", "declaration"),
        )
    )(_duplicates(direction))

    rule(
        RuleSpec(
            direction.code("WGT-001"),
            "Net weight sits inside gross weight",
            direction.category,
            direction.requires,
            Severity.LOW,
            "Whether each declaration's net weight is within its gross weight. A net exceeding a "
            "gross is arithmetically impossible, so it says the two columns were read the wrong way "
            "round or the file states them the wrong way round - which matters before any figure "
            "beside them is relied on.",
            evidence_hints=(direction.document,),
        )
    )(_weights(direction))

    rule(
        RuleSpec(
            direction.code("REC-001"),
            f"Declarations at customs against the return's {direction.noun} box",
            direction.category,
            frozenset({direction.dataset, DatasetKind.VAT_RETURN}),
            Severity.HIGH,
            f"The value customs assessed, summed from the register, against what the return "
            f"declares as {direction.box_label}.",
            evidence_hints=(direction.document, DocumentKind.VAT_RETURN),
            regulatory_tags=(direction.noun, "customs", "vat return"),
        )
    )(_against_the_return(direction))

    rule(
        RuleSpec(
            direction.code("PER-001"),
            f"The {direction.noun} declarations belong to the period under audit",
            direction.category,
            direction.requires,
            Severity.HIGH,
            "Declaration dates against the period the case is auditing, with the declarations "
            "carrying no readable date counted separately. Out of period is not out of order - a "
            "clearance either side of a quarter end is ordinary - but included silently in a total "
            "put beside a return box it is.",
            evidence_hints=(direction.document,),
            regulatory_tags=(direction.noun, "customs", "tax point"),
        )
    )(_period(direction))

    rule(
        RuleSpec(
            direction.code("IDN-001"),
            f"The {direction.noun} declarations are the taxpayer's own",
            direction.category,
            direction.requires,
            Severity.HIGH,
            "The trader identifier on each declaration against the taxpayer's registration. A "
            "register of somebody else's declarations supports nothing on this case - and goods "
            "are also legitimately cleared by agents and moved on a customer's account, so a "
            "mismatch is where a question about the arrangement starts rather than ends.",
            evidence_hints=(direction.document, DocumentKind.CONTRACT),
            regulatory_tags=(direction.noun, "customs", "registration"),
        )
    )(_identity(direction))

    rule(
        RuleSpec(
            direction.code("DSC-001"),
            "Each declaration says what crossed the border",
            direction.category,
            direction.requires,
            Severity.MEDIUM,
            "Declarations carrying neither a description nor a commodity code, with the value "
            "riding on them. Nothing here reads a description; what is measured is whether there "
            "is one, because a line describing nothing cannot be matched to an invoice, tied to an "
            "asset or classified by anybody.",
            evidence_hints=(direction.document,),
        )
    )(_described(direction))

    rule(
        RuleSpec(
            direction.code("HS-001"),
            "Commodity codes are the right length and all digits",
            direction.category,
            direction.requires,
            Severity.LOW,
            "The digit count and separators of each commodity code. Shape only: a code of the "
            "right length is not thereby the right code, and what a code means - the rate it "
            "attracts, the relief it qualifies for - needs a reference table this platform does "
            "not hold.",
            evidence_hints=(direction.document,),
        )
    )(_codes(direction))

    rule(
        RuleSpec(
            direction.code("ADJ-001"),
            "Adjustment declarations are identified and linked",
            direction.category,
            direction.requires,
            Severity.MEDIUM,
            "Declarations carrying a negative value, and whether the declaration they adjust is on "
            "this file at all. Amendments and re-exports are ordinary; netted into a total they "
            "lower the figure put beside a return box by an amount nobody traced, and left out "
            "they raise it by the same.",
            evidence_hints=(direction.document,),
            regulatory_tags=(direction.noun, "customs", "adjustment"),
        )
    )(_adjustments(direction))

    rule(
        RuleSpec(
            direction.code("FX-001"),
            "How much of the register was invoiced to a customer abroad",
            direction.category,
            direction.requires,
            Severity.LOW,
            "The share of declarations, by count and by value, naming a currency other than the "
            "one the jurisdiction states its figures in. The value column is in riyals whatever "
            "the invoice was, so this changes no arithmetic - it changes what a difference against "
            "a return box of about this size is likely to be.",
            evidence_hints=(direction.document,),
        )
    )(_currency(direction))

    rule(
        RuleSpec(
            direction.code("CUT-001"),
            "Declarations at the edge of the period are identified",
            direction.category,
            direction.requires,
            Severity.LOW,
            "Declarations falling within a few days of either end of the period under audit. Goods "
            "cross the border on one date and are accounted for on another, so this is the "
            "population where the two can legitimately differ rather than a finding about any of "
            "them.",
            evidence_hints=(direction.document, DocumentKind.VAT_RETURN),
            regulatory_tags=(direction.noun, "customs", "tax point"),
        )
    )(_boundary(direction))

    rule(
        RuleSpec(
            direction.code("CON-001"),
            "Declared value is aggregated by trader and by country",
            direction.category,
            direction.requires,
            Severity.LOW,
            "The value moving through each trader and each country, and the share carried by the "
            "largest few. A measurement for sampling: an auditor testing ten declarations out of "
            "four hundred wants the ten carrying the money.",
            evidence_hints=(direction.document,),
        )
    )(_concentration(direction))


for _direction in (IMPORTS, EXPORTS):
    _register(_direction)

rule(
    RuleSpec(
        "IMP-VAT-001",
        "Import VAT is at least the standard rate on the customs value",
        RuleCategory.IMPORTS,
        IMPORTS.requires,
        Severity.HIGH,
        "The VAT stated at the border against the standard rate applied to the value customs "
        "assessed. Tested in one direction only: the base includes duty and other charges the "
        "register may not carry, and every one of those can only raise it - so VAT below the rate "
        "on the value alone is understated whatever else the declaration held.",
        evidence_hints=(DocumentKind.CUSTOMS_IMPORT, DocumentKind.PAYMENT_EVIDENCE),
        regulatory_tags=("import", "input tax", "customs"),
    )
)(_import_vat_floor)

rule(
    RuleSpec(
        "IMP-ZRO-001",
        "How much of the import register shows no tax paid at the border",
        RuleCategory.IMPORTS,
        IMPORTS.requires,
        Severity.MEDIUM,
        "Declarations stating zero import VAT, and declarations stating no VAT figure at all, "
        "separated because they are different facts - one says tax was not charged and the other "
        "says the file did not say. Goods can be relieved, exempt or zero rated at the border, so "
        "neither is a finding; together they are the part of the register that supports no input "
        "tax recovered on the return.",
        evidence_hints=(DocumentKind.CUSTOMS_IMPORT, DocumentKind.PAYMENT_EVIDENCE),
        regulatory_tags=("import", "input tax", "exemption"),
    )
)(_no_vat_stated)


# --------------------------------------------------- what the border brought in
#: Each line's regime as the Article 50 finding states it, read the way every
#: other import check reads it. It called every line not paid at the border
#: "VAT deferred", a line stating no VAT figure among them - which is neither.
_REGIME_SAID: dict[ImportRegime, str] = {
    ImportRegime.PAID: "VAT paid at the border",
    ImportRegime.DEFERRED: "VAT deferred",
    ImportRegime.NOTHING_DUE: "no VAT due, as the file states",
    ImportRegime.UNSTATED: "VAT not stated in the file",
    ImportRegime.OTHER: "a negative VAT figure",
}


def _restricted_imports(ctx: RuleContext) -> RuleOutcome:
    """Declarations whose goods engage Article 50, from the auditor's readings.

    The purchase register's counterpart, and the thing rules 24 and 26 have
    always said they fed. They did not: the question told an auditor their
    answer produced "an Article 50 finding on the imports" and no rule in the
    catalogue made one, so a settled reading on a declaration reached nothing.
    A decision the platform asks for and then drops is worse than one it never
    asks for, because the auditor does the work and concludes it was discarded.

    **Readings only, and no word list.** ``PR-BLK-001`` keeps one as a fast
    path, inherited from before the classification moved out of deterministic
    code. Adding a second here would be adding a new closed English vocabulary
    to a new rule, which is the thing rule 1 was written about - the fix for a
    register of Arabic descriptions was never ten Arabic words, it was taking
    the judgement out of the engine. So this reads what the auditor settled and
    reports the rest as unread, which sends them to the Readings tab rather
    than quietly passing a register nothing has looked at.

    **Both regimes at once.** VAT paid at the border and VAT deferred are two
    populations for the purposes of asking, which is why rules 24 and 26 are
    separate. They are one population for the purposes of the answer: a reading
    is stored against the wording, so a description settled under one regime is
    settled under the other, and two rules here would report the same decision
    twice.

    **And the declarations under neither.** A file stating no VAT figure puts
    its declarations under no regime; they are asked the same question on a
    card of their own, and read here like the rest. What this reports for them
    is the value and no tax, because the file states none.
    """
    view, declined = _view(ctx, IMPORTS)
    if declined is not None:
        return declined

    described = [line for line in view.lines if (line.description or "").strip()]
    if not described:
        return not_run(
            f"No declaration on this register of {len(view.lines)} carries a description, so "
            "there is nothing for this check to read."
        )

    engaged: list[CustomsLineView] = []
    classified = 0
    for line in described:
        read = ctx.reading(DEDUCTIBILITY_QUESTION_KEY, line.description)
        if read is None or getattr(read, "is_unclear", True):
            continue
        classified += 1
        if getattr(read, "engages", False):
            engaged.append(line)

    unread = len(described) - classified
    value = quantise(sum((line.customs_value or ZERO for line in engaged), ZERO))
    # The tax is summed over the lines that state it and the others are counted
    # apart. A line whose file states no VAT figure carried none that anybody
    # knows of, and adding it in as a nil would report a tax figure nobody gave.
    unstated = [line for line in engaged if line.import_vat is None]
    tax = quantise(sum((line.import_vat or ZERO for line in engaged), ZERO))
    metrics = {
        "declarations": str(len(described)),
        "classified": str(classified),
        "not_classified": str(unread),
        "engaging_article_50": str(len(engaged)),
        "value_engaged": str(value),
        "import_vat_engaged": str(tax),
        "engaged_vat_unstated": str(len(unstated)),
    }

    if not classified:
        return not_run(
            f"None of the {len(described)} description(s) on this import register has been read "
            "yet. Whether goods engage Article 50 is a judgement rather than a calculation, so "
            "this waits on the Readings tab - and reports what it has not been told rather than "
            "a register with nothing restricted in it."
        )

    unclassified = (
        f" {unread} of the {len(described)} description(s) here has not been settled, so this "
        "covers the rest."
        if unread
        else ""
    )

    if not engaged:
        return passed(
            f"None of the {classified} description(s) settled on this import register describes "
            "goods whose input tax Article 50 restricts." + unclassified,
            evaluated=classified,
            **metrics,
        )

    if not unstated:
        carried = f"SAR {value:,} of customs value and SAR {tax:,} of tax at the border."
    elif len(unstated) == len(engaged):
        carried = (
            f"SAR {value:,} of customs value. The file states no VAT on any of them, so what the "
            "border collected or deferred on them is not something it says."
        )
    else:
        carried = (
            f"SAR {value:,} of customs value. SAR {tax:,} of tax at the border is stated on "
            f"{len(engaged) - len(unstated)} of them, and the file states no VAT on the other "
            f"{len(unstated)}."
        )
    return RuleOutcome(
        RuleStatus.WARNING,
        f"{len(engaged)} import declaration(s) describe goods whose input tax Article 50 may "
        f"restrict, carrying {carried}" + unclassified,
        records_evaluated=classified,
        exceptions=[
            ExceptionRecord(
                line.reference,
                {
                    "description": line.description or "",
                    "customs_value": str(line.customs_value),
                    "import_vat": str(line.import_vat) if line.import_vat is not None else "not stated",
                    "regime": _REGIME_SAID[import_regime(line)],
                    "status": "Read and agreed",
                },
                amount=line.customs_value,
                vat_impact=line.import_vat,
                row_id=line.row_id,
                dataset_id=view.dataset_id,
            )
            for line in engaged
        ],
        amount_affected=value or None,
        vat_impact=tax or None,
        metrics=metrics,
    )


rule(
    RuleSpec(
        "IMP-BLK-001",
        "Imports whose input tax Article 50 may block",
        RuleCategory.IMPORTS,
        IMPORTS.requires,
        Severity.MEDIUM,
        "Declarations whose goods engage Article 50, taken from what the auditor settled on the "
        "Readings tab. Nothing here decides what a description means: whether goods are restricted "
        "is a judgement, and this reports the ones already judged and says how many are still "
        "unread rather than passing a register nothing has looked at.",
        evidence_hints=(DocumentKind.CUSTOMS_IMPORT, DocumentKind.PURCHASE_INVOICE),
        regulatory_tags=("import", "input tax", "non-deductible", "blocked expenses"),
    )
)(_restricted_imports)
