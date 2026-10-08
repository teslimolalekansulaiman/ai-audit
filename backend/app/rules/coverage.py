"""What the file actually gave us to work with.

A validation screen that reports only exceptions answers one question - what is
wrong with the rows we could test - and silently skips the larger one: how much
of the document was testable at all. Those are different, and the second is
usually the more important. A register carrying nine of its fourteen canonical
fields will pass a great many checks, and every one of those passes is a
statement about a narrower file than the auditor thinks they are reading.

So this module reports the population before any rule reports a verdict on it.
For each document held, every field the canonical schema declares for that
document type is placed in one of six states:

``COMPLETE``
    Bound to a column, and every row carries a value.
``PARTIAL``
    Bound, and some rows are blank. The count says how many.
``EMPTY``
    Bound to a column that holds nothing at all. Different from absent, and
    worth separating: the taxpayer's system exports this field and left it
    unfilled, which is a fact about the taxpayer rather than about the export.
``ABSENT``
    Nothing in the header could be bound to it. A fact about the export.
``SUPPLIED``
    A column was matched to it, but this report cannot count how full it is,
    because the rules read that fact in another shape - a bank statement's
    direction is carried as separate deposit and withdrawal amounts, and its
    opening and closing balances belong to the statement rather than to any one
    line. Saying so is the point: reporting them as empty would be a confident
    claim about the taxpayer's file drawn from a detail of our own plumbing.
``NOT_IN_REGISTER``
    Cannot come from a spreadsheet at all - a QR code lives in the e-invoice,
    not in an export of one. Reported so the rules needing it are seen to be
    unanswerable from this evidence rather than merely unanswered.

The report also runs the other way. A field in one of those six states says
what the schema expected and the file did not supply; a column the file
supplied that no field could be bound to says the export carries something no
check reads. Both mean the file is not the shape the engine assumes, they mean
different things, and the second used to be invisible - so the unread columns
are named alongside the states rather than left out of the account.

Nothing here is specific to a document, a taxpayer or a sector: the field list
comes from the canonical schema and the states come from counting. A register
this code has never seen is described by the same six words.

Where a rule declined and named the field that stopped it, the absence carries
that cost with it, so "this column is missing" is followed by "and these checks
are what its absence cost you".
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from enum import StrEnum

from ..domain.documents import DocumentKind
from ..ingest.canonical import CanonicalField, schema_for
from ..investigation.enums import DatasetKind
from .declared import DeclaredCheck
from .engine import Outcome
from .registry import BankView, CustomsView, LedgerView, RegisterView, RuleContext

#: Which dataset holds each document, and what to read its rows from. Driven by
#: the view classes rather than by any one file's shape.
_SOURCES: dict[DocumentKind, tuple[DatasetKind, str]] = {
    DocumentKind.SALES_REGISTER: (DatasetKind.SALES_REGISTER, "rows"),
    DocumentKind.PURCHASE_REGISTER: (DatasetKind.PURCHASE_REGISTER, "rows"),
    DocumentKind.BANK_STATEMENT: (DatasetKind.BANK_STATEMENT, "lines"),
    DocumentKind.TRIAL_BALANCE: (DatasetKind.TRIAL_BALANCE, "accounts"),
    DocumentKind.CUSTOMS_IMPORT: (DatasetKind.CUSTOMS_IMPORT, "lines"),
    DocumentKind.CUSTOMS_EXPORT: (DatasetKind.CUSTOMS_EXPORT, "lines"),
    DocumentKind.TAXPAYER_IMPORTS: (DatasetKind.TAXPAYER_IMPORTS, "rows"),
    DocumentKind.TAXPAYER_EXPORTS: (DatasetKind.TAXPAYER_EXPORTS, "rows"),
    DocumentKind.EXEMPT_PURCHASES: (DatasetKind.EXEMPT_PURCHASES, "rows"),
    DocumentKind.REVERSE_CHARGE_PURCHASES: (DatasetKind.REVERSE_CHARGE_PURCHASES, "rows"),
}


class FieldState(StrEnum):
    COMPLETE = "COMPLETE"
    PARTIAL = "PARTIAL"
    EMPTY = "EMPTY"
    ABSENT = "ABSENT"
    SUPPLIED = "SUPPLIED"
    NOT_IN_REGISTER = "NOT_IN_REGISTER"


#: What this module reports, declared beside the code that reports it so the
#: catalogue can name it without a sentence being typed into the catalogue.
#: See :mod:`app.rules.declared`.
DECLARES: tuple[DeclaredCheck, ...] = (
    DeclaredCheck(
        code="COV-FIELD-001",
        name="How much of each declared field the file actually supplied",
        what_is_checked=(
            "Every field the canonical schema declares for the document type, placed in one of "
            "six states by counting the rows that carry a value."
        ),
        means=(
            "This is what a pass is read against. A register carrying nine of its fourteen "
            "fields passes a great many checks, and every one of those passes is a statement "
            "about a narrower file than the auditor thinks they are reading. Where a rule "
            "declined and named the field that stopped it, the absence carries that cost."
        ),
        settled_by=("The same register with the missing columns populated",),
    ),
    DeclaredCheck(
        code="COV-FIELD-002",
        name="Columns the file supplied that no check reads",
        what_is_checked=(
            "Headers in the file that could not be bound to any field the canonical schema declares."
        ),
        means=(
            "The report run the other way. A field the schema expected and the file did not "
            "supply and a column the file supplied and no check reads both mean the file is "
            "not the shape the engine assumes, and they mean different things."
        ),
    ),
)


#: The states in which a field gave the rules nothing to read.
BLANK_STATES = (FieldState.EMPTY, FieldState.ABSENT, FieldState.NOT_IN_REGISTER)

#: Read when a row does not carry the attribute at all, which is different from
#: carrying it empty. Only a sentinel distinguishes the two through getattr.
_UNREADABLE = object()


@dataclass(frozen=True, slots=True)
class FieldCoverage:
    """One canonical field, and how much of it the file supplied."""

    document: DocumentKind
    #: The spec's name for the field, which is the name an auditor asking the
    #: taxpayer for it should use.
    name: str
    type: str
    required: bool
    state: FieldState
    populated: int
    rows: int
    #: Rules that declined because this field was not there to read.
    costs: tuple[str, ...] = ()

    @property
    def usable(self) -> bool:
        return self.state not in BLANK_STATES

    def statement(self) -> str:
        """One sentence an auditor can read without knowing the state words."""
        if self.state is FieldState.NOT_IN_REGISTER:
            return (
                f"{self.name} cannot appear in a spreadsheet export - it exists only in the "
                f"e-invoice itself, so no register can answer for it."
            )
        if self.state is FieldState.ABSENT:
            return f"{self.name} is not in this file; no column could be matched to it."
        if self.state is FieldState.SUPPLIED:
            return (
                f"{self.name} was matched to a column, and the rules read it in another shape, "
                f"so how completely it is filled is not counted here."
            )
        if self.state is FieldState.EMPTY:
            return f"{self.name} has a column but not one value in {self.rows} row(s)."
        if self.state is FieldState.PARTIAL:
            blank = self.rows - self.populated
            return f"{self.name} is stated on {self.populated} of {self.rows} row(s); {blank} are blank."
        return f"{self.name} is stated on all {self.rows} row(s)."


@dataclass(frozen=True, slots=True)
class DocumentCoverage:
    """Everything one attached document did and did not supply."""

    document: DocumentKind
    rows: int
    fields: tuple[FieldCoverage, ...]
    #: Headers the file carried that no canonical field was bound to. The other
    #: direction of the same question: the fields above say what the schema
    #: expected and the file did not supply, this says what the file supplied
    #: and the schema does not read. Either one means this export is not the
    #: shape the engine assumes, and only the two together say how.
    extra_columns: tuple[str, ...] = ()

    @property
    def carried(self) -> tuple[FieldCoverage, ...]:
        return tuple(f for f in self.fields if f.usable)

    @property
    def missing(self) -> tuple[FieldCoverage, ...]:
        """Fields that gave the rules nothing, worst first: required before optional."""
        blank = [f for f in self.fields if f.state in BLANK_STATES]
        return tuple(sorted(blank, key=lambda f: (not f.required, f.name)))

    @property
    def complete(self) -> bool:
        return not self.missing

    def headline(self) -> str:
        """What this document gave the rules, in one line."""
        carried, total = len(self.carried), len(self.fields)
        if self.rows == 0:
            sentence = f"{total} field(s) declared for this document type, and no rows to read them from."
        elif carried == total:
            sentence = (
                f"All {total} field(s) this document type declares are present across {self.rows} row(s)."
            )
        else:
            sentence = (
                f"{carried} of {total} field(s) this document type declares are present "
                f"across {self.rows} row(s); {total - carried} gave the rules nothing to read."
            )
        if self.extra_columns:
            listed = ", ".join(self.extra_columns)
            sentence += (
                f" {len(self.extra_columns)} column(s) in the file were not read by any check: {listed}."
            )
        return sentence


def coverage(
    ctx: RuleContext,
    documents: Iterable[DocumentKind],
    outcomes: dict[str, Outcome] | None = None,
) -> list[DocumentCoverage]:
    """What each held document supplied, field by field.

    ``outcomes`` is optional and only enriches: where a rule declined and named
    the field that stopped it, that field's absence is annotated with the check
    it cost. Without it the field states are unchanged - the population is a
    fact about the file, not about what happened to be run over it.
    """
    blocked = _blocked_by_field(outcomes or {})
    return [found for document in documents if (found := _for_document(ctx, document, blocked)) is not None]


def _for_document(
    ctx: RuleContext, document: DocumentKind, blocked: dict[str, tuple[str, ...]]
) -> DocumentCoverage | None:
    schema = schema_for(document)
    source = _SOURCES.get(document)
    if not schema or source is None:
        # A VAT return is a set of boxes rather than a table of rows, and has no
        # canonical row schema to report against. Silence is right here: an
        # empty table would read as a document that supplied nothing.
        return None

    dataset, attribute = source
    view = ctx.datasets.get(dataset)
    if not isinstance(view, RegisterView | BankView | LedgerView | CustomsView):
        return None

    rows: Sequence[object] = getattr(view, attribute, ())
    absent = set(view.missing_fields or ())
    return DocumentCoverage(
        document=document,
        rows=len(rows),
        fields=tuple(_for_field(document, f, rows, absent, blocked) for f in schema),
        extra_columns=tuple(view.unmapped_columns or ()),
    )


def _for_field(
    document: DocumentKind,
    declared: CanonicalField,
    rows: Sequence[object],
    absent: set[str],
    blocked: dict[str, tuple[str, ...]],
) -> FieldCoverage:
    values = [getattr(row, declared.column, _UNREADABLE) for row in rows]
    readable = not rows or any(value is not _UNREADABLE for value in values)
    populated = sum(1 for value in values if value is not _UNREADABLE and _stated(value))
    state = _state(declared, rows, absent, populated, readable)
    return FieldCoverage(
        document=document,
        name=declared.name,
        type=str(declared.type),
        required=declared.required,
        state=state,
        populated=populated,
        rows=len(rows),
        costs=blocked.get(declared.name, ()) if state in BLANK_STATES else (),
    )


def _state(
    declared: CanonicalField,
    rows: Sequence[object],
    absent: set[str],
    populated: int,
    readable: bool,
) -> FieldState:
    if not declared.mappable:
        return FieldState.NOT_IN_REGISTER
    if declared.name in absent:
        return FieldState.ABSENT
    if not readable:
        # The mapper bound a column, but a rule reads this fact in a different
        # shape than one attribute per row. Counting nothing and calling it
        # empty would blame the file for a decision of ours.
        return FieldState.SUPPLIED
    if populated == 0:
        # No column bound and no values are the same thing to a rule, but not to
        # the auditor asking why: one is a file that omits the column, the other
        # a file that exports it and never fills it in.
        return FieldState.EMPTY if rows else FieldState.ABSENT
    return FieldState.COMPLETE if populated == len(rows) else FieldState.PARTIAL


def _stated(value: object) -> bool:
    """Whether a cell said anything. False is a value; an empty string is not."""
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    return True


def _blocked_by_field(outcomes: dict[str, Outcome]) -> dict[str, tuple[str, ...]]:
    """Which rules each named field stopped, from the rules' own accounts."""
    found: dict[str, list[str]] = {}
    for rule_id, outcome in outcomes.items():
        for name in outcome.blocked_fields:
            found.setdefault(name, []).append(rule_id)
    return {name: tuple(sorted(rules)) for name, rules in found.items()}
