"""Checks over a register of customs import declarations.

Goods brought into the country are the one purchase a taxpayer makes where the
tax is assessed by somebody else. That makes the register useful and makes it
easy to get wrong in a particular way: the VAT is paid at the border, recovered
on the return as input tax, and nothing in the purchase register carries it -
so an import register is often the only document on the case that can support
the figure the return reclaims.

Four questions are asked here, and the first is about the file rather than the
taxpayer:

    structure   is this export the shape the engine reads, and what is missing
                from it or additional to it
    duplicates  is a declaration recorded more than once, which would double
                both the value and the tax recovered on it
    the tax     is the VAT stated at the border at least the standard rate on
                the value customs assessed
    the weights is the net weight of a consignment inside its gross weight

Nothing here classifies goods. What was imported, whether it was for the
business, and whether the tax on it is recoverable are judgements about
meaning; the arithmetic and the structure are all that is decided in Python.
"""

from collections import defaultdict
from decimal import Decimal

from ..domain.documents import DocumentKind
from ..domain.money import ZERO, quantise
from ..investigation.enums import DatasetKind, RuleCategory, RuleStatus, Severity
from .registry import ExceptionRecord, RuleContext, RuleOutcome, RuleSpec, not_run, passed, rule

#: What an import register is asked to be, in the words an auditor would use
#: when asking the taxpayer to resupply it. Read from the canonical schema so
#: this cannot drift from what the mapper actually binds.
IMPORTS = frozenset({DatasetKind.CUSTOMS_IMPORT})


def _readable(field_name: str) -> str:
    return field_name.replace("_", " ")


#: What every check here reads. A dataset that was ingested before import
#: declarations were held as data is a different shape entirely, so the view is
#: asked for rather than assumed - a rule that raised on it would report itself
#: as broken when the truth is that the file predates the reading.
_NO_VIEW = "No import register has been provided in a form these checks can read."


def _lines(ctx: RuleContext):
    view = ctx.imports()
    return view, (None if view is not None else not_run(_NO_VIEW))


@rule(
    RuleSpec(
        "IMP-STR-001",
        "The import register is the shape the engine reads",
        RuleCategory.IMPORTS,
        IMPORTS,
        Severity.MEDIUM,
        "Every field the canonical schema declares for an import register is compared with what "
        "the file bound, in both directions: fields the schema expected and no column supplied, "
        "and columns the file supplied that no field reads. Reported before any verdict about the "
        "taxpayer, because a check can only speak for the columns it had.",
        evidence_hints=(DocumentKind.CUSTOMS_IMPORT,),
    )
)
def register_structure(ctx: RuleContext) -> RuleOutcome:
    """What this export gave the engine, against what the schema declares.

    Both directions are reported, and neither is a finding about the taxpayer.
    An absent column is a limit on what everything below can say; an unread
    column is as likely to be a gap in this engine's vocabulary as a column
    nobody needs. So this is a warning about the file and never an exception
    against the importer.
    """
    view, declined = _lines(ctx)
    if declined is not None:
        return declined
    if not view.lines:
        return not_run("The import register contains no declarations.")

    absent = sorted(view.missing_fields or ())
    extra = list(view.unmapped_columns or ())
    metrics = {
        "declarations": str(len(view.lines)),
        "fields_absent": str(len(absent)),
        "columns_not_read": str(len(extra)),
    }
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
                "field": name,
                "state": "ABSENT",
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
                "state": "UNMAPPED",
                "consequence": ("No canonical field was bound to this column, so nothing here examines it."),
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
        f"The file differs from the import register schema - {'; '.join(parts)}.",
        records_evaluated=len(view.lines),
        exceptions=exceptions,
        metrics=metrics,
    )


@rule(
    RuleSpec(
        "IMP-DUP-001",
        "A customs declaration is recorded once",
        RuleCategory.IMPORTS,
        IMPORTS,
        Severity.HIGH,
        "Declaration numbers appearing on more than one line. A declaration recorded twice "
        "doubles both the value imported and any tax recovered against it.",
        evidence_hints=(DocumentKind.CUSTOMS_IMPORT, DocumentKind.PURCHASE_INVOICE),
        regulatory_tags=("import", "input tax", "deduction"),
    )
)
def duplicate_declarations(ctx: RuleContext) -> RuleOutcome:
    """The same declaration number on more than one line.

    A declaration that itemises its goods legitimately repeats its number down
    several lines, and those lines differ. So repetition alone is not the
    finding: what is reported is repetition where the value repeats too, which
    is the shape a file duplicated by an export or a re-import of the same
    period actually takes.
    """
    view, declined = _lines(ctx)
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
                dataset_id=view.dataset_id,
            )
        )

    return RuleOutcome(
        RuleStatus.EXCEPTION,
        f"{len(exceptions)} declaration number(s) appear more than once with the same value, "
        f"repeating SAR {exposure:,} of imported value.",
        records_evaluated=len(numbered),
        exceptions=exceptions,
        amount_affected=exposure,
        metrics={"duplicated_declarations": str(len(exceptions)), "value_repeated": str(exposure)},
    )


@rule(
    RuleSpec(
        "IMP-VAT-001",
        "Import VAT is at least the standard rate on the customs value",
        RuleCategory.IMPORTS,
        IMPORTS,
        Severity.HIGH,
        "The VAT stated at the border against the standard rate applied to the value customs "
        "assessed. Tested in one direction only: the base includes duty and other charges the "
        "register may not carry, and every one of those can only raise it - so VAT below the "
        "rate on the value alone is understated whatever else the declaration held.",
        evidence_hints=(DocumentKind.CUSTOMS_IMPORT, DocumentKind.PAYMENT_EVIDENCE),
        regulatory_tags=("import", "input tax", "customs"),
    )
)
def import_vat_floor(ctx: RuleContext) -> RuleOutcome:
    """Whether the tax stated at the border can be right at all.

    One-sided on purpose. The base for import VAT is the customs value plus
    duty plus the charges a declaration carries, and a register that omits any
    of those cannot support an equality test - a line that looks 200 short may
    simply have paid duty this file does not show. What that uncertainty cannot
    do is make a figure *below* the rate on the value alone correct, so that is
    what is tested, and the finding is stated as the shortfall against the
    narrowest lawful base rather than as the tax due.
    """
    view, declined = _lines(ctx)
    if declined is not None:
        return declined
    testable = [line for line in view.lines if line.import_vat is not None and line.customs_value is not None]
    if not testable:
        return not_run(
            "This register states no VAT against a customs value, so what was paid at the "
            "border cannot be tested from it."
        )

    rate = ctx.standard_rate
    exceptions = []
    shortfall = ZERO
    for line in testable:
        floor = quantise((line.customs_value or ZERO) * rate)
        difference = quantise(floor - (line.import_vat or ZERO))
        if difference <= ZERO or ctx.tolerance.within_line(difference):
            continue
        shortfall += difference
        exceptions.append(
            ExceptionRecord(
                reference=line.reference,
                computed={
                    "customs_value": str(line.customs_value),
                    "import_vat_stated": str(line.import_vat),
                    "standard_rate": f"{rate:.2%}",
                    "vat_on_value_alone": str(floor),
                    "shortfall": str(difference),
                },
                amount=line.customs_value,
                vat_impact=difference,
                row_id=line.row_id,
                dataset_id=view.dataset_id,
            )
        )

    scope = {
        "declarations_tested": str(len(testable)),
        "declarations_held": str(len(view.lines)),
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


@rule(
    RuleSpec(
        "IMP-WGT-001",
        "Net weight sits inside gross weight",
        RuleCategory.IMPORTS,
        IMPORTS,
        Severity.LOW,
        "Whether each declaration's net weight is within its gross weight. A net exceeding a "
        "gross is arithmetically impossible, so it says the two columns were read the wrong way "
        "round or the file states them the wrong way round - which matters before any figure "
        "beside them is relied on.",
        evidence_hints=(DocumentKind.CUSTOMS_IMPORT,),
    )
)
def weights_are_consistent(ctx: RuleContext) -> RuleOutcome:
    view, declined = _lines(ctx)
    if declined is not None:
        return declined
    testable = [line for line in view.lines if line.gross_weight is not None and line.net_weight is not None]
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


@rule(
    RuleSpec(
        "IMP-REC-001",
        "Imports declared at customs against the return's import box",
        RuleCategory.IMPORTS,
        frozenset({DatasetKind.CUSTOMS_IMPORT, DatasetKind.VAT_RETURN}),
        Severity.HIGH,
        "The customs value and the VAT paid at the border, summed from the register, against "
        "what the return declares as imports subject to VAT paid at customs.",
        evidence_hints=(DocumentKind.CUSTOMS_IMPORT, DocumentKind.VAT_RETURN),
        regulatory_tags=("import", "input tax", "customs"),
    )
)
def imports_against_the_return(ctx: RuleContext) -> RuleOutcome:
    """The register's own total against the box the return declares it in.

    Only the sides the two documents both state are compared. A return that
    leaves the import box empty and a register that carries no VAT column are
    different facts, and each is reported as the side it is rather than as a
    difference of the whole amount against nothing.
    """
    view, declined = _lines(ctx)
    if declined is not None:
        return declined
    declared = ctx.vat_return()
    if declared is None:
        return not_run("Both the import register and the VAT return are needed for this comparison.")

    stated_value = declared.amount("imports_vat_at_customs")
    stated_vat = declared.vat("imports_vat_at_customs")
    if stated_value is None and stated_vat is None:
        return not_run(
            "The return does not declare a figure for imports subject to VAT paid at customs, "
            "so there is nothing to compare the register against."
        )

    exceptions = []
    metrics = {"declarations": str(len(view.lines))}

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
                reference=f"Imports at customs - {label}",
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

    compare("value", stated_value, view.total_value, None)
    compare(
        "vat",
        stated_vat,
        view.total_vat,
        "The register carries no VAT column, so its total is not evidence of nothing paid."
        if "import_vat" in (view.missing_fields or ())
        else None,
    )

    if not exceptions:
        return passed(
            "What the return declares as imports at customs agrees with the register.",
            evaluated=len(view.lines),
            **metrics,
        )
    return RuleOutcome(
        RuleStatus.EXCEPTION,
        f"{len(exceptions)} of the import figures on the return are not supported by the "
        "register of declarations.",
        records_evaluated=len(view.lines),
        exceptions=exceptions,
        metrics=metrics,
    )
