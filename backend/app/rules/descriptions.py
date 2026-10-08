"""Whether the lines on a transaction-level document say what they were.

A description is the only field on a register that says what a transaction
*was*. Every other column says when, how much, or with whom, and none of those
can be read for meaning. So a register whose description column is absent, or
present and empty, is one no semantic check can reach at all: rule 15 cannot
ask whether a purchase engages Article 50, rule 16 cannot ask whether what was
bought matches what is sold, rule 22 cannot ask what a deposit was for, and the
duplicate and treatment checks lose the field that would have told two similar
lines apart.

That was measurable and nothing measured it. The sales and purchase registers
had no description check of any kind; the bank statement had one that bundled
description with date and amount, so a verdict never said which of the three was
missing and no request could be drafted for the one that was.

**One implementation, instantiated per document.** The whole point is that the
rule does not vary by file. Sales, purchases and bank lines are different shapes
with the same question put to them, and a copy per document is how a check comes
to be tuned to the register somebody was looking at when they wrote it. Customs
is deliberately not here: ``IMP-DSC-001`` and ``EXP-DSC-001`` already ask this,
and they accept a commodity code in place of words - which is right at a border
and wrong everywhere else, so folding them in would lose it.

**What counts as saying nothing is structural, never a vocabulary.** Two tests
decide it and both hold in any language: a value that is empty or whitespace
only, and a value carrying no letter in any script - which is what ``-``,
``--``, ``.``, ``0``, ``###`` and ``/`` have in common, without anybody listing
them. :data:`PLACEHOLDERS` is a third test and a closed list, so it is a fast
path rather than the definition, and the rule says so in its own summary: it
reports how many lines it accepted as stated **without assessing what they say**.

Which is the limit worth stating plainly. This establishes that a description is
*there*. Whether it is informative is a reading, and a line reading "goods" is
present and says nothing. That judgement belongs to the auditor and to the
reading layer, and a check claiming it here would be claiming to have read
something it only counted.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from decimal import Decimal

from ..domain.documents import DocumentKind
from ..domain.money import quantise
from ..investigation.enums import DatasetKind, RuleCategory, RuleStatus, Severity
from .registry import ExceptionRecord, RuleContext, RuleOutcome, RuleSpec, not_held, not_run, passed, rule

ZERO = Decimal("0.00")

#: The canonical field every document here writes its narrative into.
FIELD = "description"

#: Values that state nothing while carrying letters, so the two structural
#: tests above do not reach them.
#:
#: A closed list, and therefore a fast path rather than the definition of an
#: empty description. It is folded and compared whole - never searched for
#: inside a longer string, or "N/A pending supplier invoice" would be read as
#: saying nothing when it says a good deal. Every rule using it reports how much
#: of the population it accepted without assessing, so what the list does not
#: know about is visible as a number rather than silent.
PLACEHOLDERS = frozenset(
    {
        "n/a",
        "na",
        "n.a.",
        "none",
        "nil",
        "null",
        "nan",
        "unknown",
        "unspecified",
        "no description",
        "not available",
        "not stated",
        "غير محدد",
        "غير متوفر",
        "لا يوجد",
        "بدون وصف",
    }
)


def states_nothing(value: str | None) -> bool:
    """Whether one description says nothing, by shape rather than by meaning.

    Three tests, in the order they are cheap and in the order they are neutral.
    The first two hold in any script; the third is the closed list, and every
    caller reports the population it passed without assessing.
    """
    text = (value or "").strip()
    if not text:
        return True
    if not any(ch.isalpha() for ch in text):
        return True
    return text.casefold() in PLACEHOLDERS


@dataclass(frozen=True, slots=True)
class Line:
    """One row, reduced to what this check needs of it.

    A shim rather than a shared base class on the views: sales rows and bank
    lines are different objects with different callers, and giving them a common
    ancestor to satisfy one check would put this rule's needs into theirs.
    """

    reference: str
    row_number: int
    description: str | None
    amount: Decimal | None
    row_id: object


def outcome(
    *,
    lines: Sequence[Line],
    column_absent: bool,
    noun: str,
    column: str,
    dataset_id: object = None,
    total: Decimal | None = None,
) -> RuleOutcome:
    """The verdict for one document, from its lines and whether it has a column.

    Four answers, and the first is the one that is easy to get wrong. An absent
    column is not a reason to decline: the column is what this rule is *about*,
    so a document without one has failed the check rather than escaped it. A
    document that is not attached at all is what declining is for, and that is
    the caller's to report.
    """
    if column_absent:
        return RuleOutcome(
            RuleStatus.EXCEPTION,
            f"This {noun} carries no {column} column at all. Nothing on it can be read for what "
            "a transaction was, which leaves every check that reads one unable to run - and the "
            "column is the taxpayer's to supply, not something that can be derived from the rest "
            "of the file.",
            records_evaluated=len(lines),
            exceptions=[
                ExceptionRecord(
                    reference=f"{column} column",
                    computed={"column": column, "state": "absent from the file"},
                    dataset_id=dataset_id,
                )
            ],
            metrics={"transactions": str(len(lines)), "column": "absent"},
        )

    if not lines:
        # Rule 2: a filter that matched nothing has tested nothing. `passed`
        # turns an empty population into NOT_RUN carrying this sentence.
        return passed(f"No line on this {noun} to read.", evaluated=0)

    silent = [line for line in lines if states_nothing(line.description)]
    value = quantise(sum((abs(line.amount) for line in silent if line.amount is not None), ZERO))
    carried = (
        quantise(total)
        if total is not None
        else quantise(sum((abs(line.amount) for line in lines if line.amount is not None), ZERO))
    )
    stated = len(lines) - len(silent)
    metrics = {
        "transactions": str(len(lines)),
        "saying_nothing": str(len(silent)),
        "stated_not_assessed": str(stated),
        "value_undescribed": str(value),
        "value_carried": str(carried),
    }

    #: Said on every verdict, including the clean one. What this rule
    #: establishes is that a description is there, and a line reading "goods" is
    #: there and says nothing - so a pass that did not carry this sentence would
    #: be read as "the descriptions are good", which it has not tested.
    caveat = (
        f" What those {stated} line(s) say is not assessed here: this establishes that a "
        "description is present, and whether it is informative is a reading."
    )

    if not silent:
        return passed(
            f"Every one of {len(lines)} {noun} line(s) states a {column}." + caveat,
            evaluated=len(lines),
            **metrics,
        )

    share = quantise(value / carried * 100) if carried else ZERO
    exceptions = [
        ExceptionRecord(
            reference=line.reference,
            computed={
                "row": str(line.row_number),
                column: (line.description or "").strip() or "(blank)",
            },
            amount=abs(line.amount) if line.amount is not None else None,
            row_id=line.row_id,
            dataset_id=dataset_id,
        )
        for line in silent
    ]

    if not stated:
        return RuleOutcome(
            RuleStatus.EXCEPTION,
            f"The {column} column on this {noun} is there and states nothing on any of its "
            f"{len(lines)} line(s), carrying SAR {value:,} - {share}% of the value on the file. "
            "A column that was exported empty is the same to every check as one that was never "
            "sent, and the taxpayer is the only place the content can come from.",
            records_evaluated=len(lines),
            exceptions=exceptions,
            amount_affected=value or None,
            metrics=metrics,
        )

    return RuleOutcome(
        RuleStatus.WARNING,
        f"{len(silent)} of {len(lines)} {noun} line(s) state no {column}, carrying SAR "
        f"{value:,} - {share}% of the value on this file. The rows are named below, so the "
        "request can ask about those rather than about the register." + caveat,
        records_evaluated=len(lines),
        exceptions=exceptions,
        amount_affected=value or None,
        metrics=metrics,
    )


def register_check(kind: DatasetKind, noun: str = "register") -> Callable[[RuleContext], RuleOutcome]:
    """The check as a register, or a listing filed beside one, answers it."""

    def check(ctx: RuleContext) -> RuleOutcome:
        view = ctx.register(kind)
        if view is None:
            return not_run(not_held(ctx, (kind,)))
        return outcome(
            lines=[
                Line(
                    reference=row.reference,
                    row_number=row.row_number,
                    description=row.description,
                    amount=row.amount_excl_vat,
                    row_id=row.row_id,
                )
                for row in view.rows
            ],
            column_absent=FIELD in (view.missing_fields or ()),
            noun=noun,
            column=FIELD,
            dataset_id=view.dataset_id,
        )

    return check


def bank_check(ctx: RuleContext) -> RuleOutcome:
    """The check as a bank statement answers it.

    An absent column is handled here and is expected never to be reached: the
    canonical schema makes a bank description required, so a statement without
    one fails to parse and never becomes a dataset a rule can see. It is kept
    because "required" is a property of the schema rather than of this rule, and
    a check that would report a clean pass the day that changed is the false
    pass rule 2 exists to prevent.
    """
    view = ctx.bank()
    if view is None:
        return not_run(not_held(ctx, (DatasetKind.BANK_STATEMENT,)))
    return outcome(
        lines=[
            Line(
                reference=line.reference,
                row_number=line.row_number,
                description=line.description,
                amount=line.net_movement,
                row_id=line.row_id,
            )
            for line in view.lines
        ],
        column_absent=FIELD in (view.missing_fields or ()),
        noun="statement",
        column="description",
        dataset_id=view.dataset_id,
    )


#: What the check declares about itself, in the catalogue's own words. Shared so
#: that three rules cannot drift into describing the same test three ways.
CHECKS = (
    "Lines stating no description: the column absent, exported empty, or blank on some rows. "
    "Nothing here reads a description; what is measured is whether there is one, because the "
    "lines that carry none are the lines no semantic check can reach. Empty, whitespace and "
    "values carrying no letter in any script are read as stating nothing; a short list of "
    "placeholder words is a fast path beside them, and what was accepted as stated is reported "
    "rather than assessed."
)

#: No evidence hint, on purpose. A hint is what makes the engine recommend
#: asking for a *document*, and no document supplies a column the taxpayer left
#: out of an export they wrote. What is needed is the register again with the
#: field populated, which is a question put to them - so the recommendation
#: falls to "ask for information", which is the ask an auditor would actually
#: write here.
_NO_DOCUMENT_WOULD_SETTLE_IT: tuple[DocumentKind, ...] = ()


def install() -> None:
    """Registers the check against every document that expects a narrative."""
    from .registers import LISTING_CHECKS

    # The listings too, under their own prefixes. Whether a purchase on the
    # exempt listing is exempt is a question about what was bought, and a line
    # that describes nothing leaves that question with nothing to read.
    listings = tuple(
        (kind, prefix, category, side.capitalize(), "listing")
        for kind, (prefix, side, category) in LISTING_CHECKS.items()
    )
    for kind, prefix, category, noun, document in (
        (DatasetKind.SALES_REGISTER, "SR", RuleCategory.SALES, "Sales", "register"),
        (DatasetKind.PURCHASE_REGISTER, "PR", RuleCategory.PURCHASE, "Purchase", "register"),
        *listings,
    ):
        rule(
            RuleSpec(
                f"{prefix}-DSC-001",
                f"Every {noun.lower()} line describes what was bought or sold",
                category,
                frozenset({kind}),
                Severity.MEDIUM,
                CHECKS,
                evidence_hints=_NO_DOCUMENT_WOULD_SETTLE_IT,
                regulatory_tags=("records", "description"),
            )
        )(register_check(kind, document))

    rule(
        RuleSpec(
            "BNK-DSC-001",
            "Every bank line describes what the money was for",
            RuleCategory.BANK,
            frozenset({DatasetKind.BANK_STATEMENT}),
            Severity.MEDIUM,
            CHECKS,
            evidence_hints=_NO_DOCUMENT_WOULD_SETTLE_IT,
            regulatory_tags=("bank statement", "records", "description"),
        )
    )(bank_check)
