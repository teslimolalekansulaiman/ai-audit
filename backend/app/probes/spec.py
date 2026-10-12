"""The vocabulary of a probe.

A probe is a question asked of one case's data, written as a spec the engine can
execute rather than as prose. It is deliberately small: a dataset, a filter, a
shape, and a threshold. Everything it can express is arithmetic over columns the
parser already produces, and nothing it can express reaches outside the register
it names.

That bound is the point. A probe is the only thing a model will ever be allowed
to author, and it must be impossible for one to assert a figure, name a
regulation, or reach a row it was not given. The model chooses what to look at;
this module defines the whole of what "what to look at" can mean, and the engine
computes the answer.

The spec round-trips through JSON so a round can persist exactly what it ran and
re-execute it later, with or without a model reachable.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from typing import Any

from ..domain.documents import DocumentKind
from ..investigation.enums import DatasetKind


class ProbeField(StrEnum):
    """Columns a probe may read. Nothing outside this list is reachable.

    Nine of these were the whole vocabulary for a long time, and all nine were
    register columns. That was the ceiling on what the investigation could test
    rather than merely reason about: an investigator that had concluded the
    revenue in the books might be explained by exports could not build the test,
    because no probe could read a trial balance or a customs declaration. It
    could only pick from the comparisons somebody had written in advance.

    So the vocabulary now covers every document the platform parses. A probe
    still reaches nothing outside this list, and :data:`DATASET_FIELDS` still
    refuses a field the named document does not carry - what changed is that the
    list describes the case rather than one file in it.
    """

    # --- a register line
    INVOICE_NUMBER = "invoice_number"
    ORIGINAL_INVOICE_NUMBER = "original_invoice_number"
    INVOICE_DATE = "invoice_date"
    COUNTERPARTY_TAX_ID = "counterparty_tax_id"
    COUNTERPARTY_NAME = "counterparty_name"
    AMOUNT_EXCL_VAT = "amount_excl_vat"
    VAT_CHARGED = "vat_charged"
    TOTAL_INCL_VAT = "total_incl_vat"
    IMPLIED_VAT_RATE = "implied_vat_rate"
    #: The treatment the file states, in the taxpayer's own words. Distinct from
    #: the rate the arithmetic implies.
    SUPPLY_CATEGORY = "supply_category"
    VAT_RATE = "vat_rate"
    PAYMENT_STATUS = "payment_status"
    NON_RECOVERABLE_AMOUNT = "non_recoverable_amount"
    GL_ACCOUNT = "gl_account"
    #: How much was supplied and in what unit, where the file states them. A
    #: unit price is the quotient of two columns a probe can already sum, and
    #: without these it could not be asked for at all.
    QUANTITY = "quantity"
    UNIT_OF_MEASURE = "unit_of_measure"
    #: Whatever a column headed "type" said, under its own name. Readable, and
    #: deliberately not the same field as the stated treatment: the header does
    #: not say which of the two it means.
    LINE_TYPE = "line_type"

    #: Shared: a register line, a bank narrative and a customs declaration all
    #: carry one, and a question about what something *is* reads the same column
    #: whichever file it is in.
    DESCRIPTION = "description"

    # --- a bank transaction
    TRANSACTION_DATE = "transaction_date"
    COUNTERPARTY_REF = "counterparty_ref"
    DEPOSIT_AMOUNT = "deposit_amount"
    WITHDRAWAL_AMOUNT = "withdrawal_amount"
    RUNNING_BALANCE = "running_balance"
    #: What rule 22's reading of the line made of it, by name: a supply in the
    #: trade or outside it, one of the exclusions, unclear or unread - see
    #: :data:`READ_AS_VALUES`. A divided credit answers part by part.
    #:
    #: The only way a question about what the money was can be put to a
    #: statement. A filter on the narrative would be a keyword list, which is
    #: the thing working rule 1 forbids; this reads the answer an auditor
    #: agreed, and a credit nobody has read answers as unread.
    READ_AS = "read_as"

    # --- a trial balance account
    GL_ACCOUNT_CODE = "gl_account_code"
    ACCOUNT_NAME = "account_name"
    ACCOUNT_TYPE = "account_type"
    #: What an auditor confirmed the account is for. Reads the confirmed role
    #: only - an account whose role a model proposed and nobody settled answers
    #: as absent, which is the state the confirm gate exists for.
    ACCOUNT_ROLE = "account_role"
    OPENING_DEBIT = "opening_debit"
    OPENING_CREDIT = "opening_credit"
    PERIOD_DEBIT = "period_debit"
    PERIOD_CREDIT = "period_credit"
    CLOSING_DEBIT = "closing_debit"
    CLOSING_CREDIT = "closing_credit"

    # --- a customs declaration
    DECLARATION_NUMBER = "declaration_number"
    DECLARATION_DATE = "declaration_date"
    TRADER_NAME = "trader_name"
    TRADER_VATIN = "trader_vatin"
    ORIGIN_COUNTRY = "origin_country"
    DESTINATION_COUNTRY = "destination_country"
    HS_CODE = "hs_code"
    INVOICE_CURRENCY = "invoice_currency"
    INVOICE_QUANTITY = "invoice_quantity"
    GROSS_WEIGHT = "gross_weight"
    NET_WEIGHT = "net_weight"
    CUSTOMS_VALUE = "customs_value"
    CUSTOMS_DUTY = "customs_duty"
    IMPORT_VAT = "import_vat"


#: Where a field's name and the view's attribute differ. Kept to the one case
#: that needs it: `role` alone would be an opaque thing to read in a stored
#: spec, and every other field is named on the view as it is named here.
_ATTRIBUTE: dict[ProbeField, str] = {ProbeField.ACCOUNT_ROLE: "role"}


def attribute_for(probe_field: ProbeField) -> str:
    """The attribute on a row view that holds this field."""
    return _ATTRIBUTE.get(probe_field, probe_field.value)


#: Fields that carry money, a rate, a weight or a quantity, and so may be summed
#: or compared as numbers.
NUMERIC_FIELDS: frozenset[ProbeField] = frozenset(
    {
        ProbeField.AMOUNT_EXCL_VAT,
        ProbeField.VAT_CHARGED,
        ProbeField.TOTAL_INCL_VAT,
        ProbeField.IMPLIED_VAT_RATE,
        ProbeField.VAT_RATE,
        ProbeField.NON_RECOVERABLE_AMOUNT,
        ProbeField.DEPOSIT_AMOUNT,
        ProbeField.WITHDRAWAL_AMOUNT,
        ProbeField.RUNNING_BALANCE,
        ProbeField.OPENING_DEBIT,
        ProbeField.OPENING_CREDIT,
        ProbeField.PERIOD_DEBIT,
        ProbeField.PERIOD_CREDIT,
        ProbeField.CLOSING_DEBIT,
        ProbeField.CLOSING_CREDIT,
        ProbeField.QUANTITY,
        ProbeField.INVOICE_QUANTITY,
        ProbeField.GROSS_WEIGHT,
        ProbeField.NET_WEIGHT,
        ProbeField.CUSTOMS_VALUE,
        ProbeField.CUSTOMS_DUTY,
        ProbeField.IMPORT_VAT,
    }
)

_REGISTER_FIELDS: frozenset[ProbeField] = frozenset(
    {
        ProbeField.INVOICE_NUMBER,
        ProbeField.ORIGINAL_INVOICE_NUMBER,
        ProbeField.INVOICE_DATE,
        ProbeField.COUNTERPARTY_TAX_ID,
        ProbeField.COUNTERPARTY_NAME,
        ProbeField.DESCRIPTION,
        ProbeField.AMOUNT_EXCL_VAT,
        ProbeField.VAT_CHARGED,
        ProbeField.TOTAL_INCL_VAT,
        ProbeField.IMPLIED_VAT_RATE,
        ProbeField.SUPPLY_CATEGORY,
        ProbeField.VAT_RATE,
        ProbeField.PAYMENT_STATUS,
        ProbeField.NON_RECOVERABLE_AMOUNT,
        ProbeField.GL_ACCOUNT,
        ProbeField.QUANTITY,
        ProbeField.UNIT_OF_MEASURE,
        ProbeField.LINE_TYPE,
    }
)

_BANK_FIELDS: frozenset[ProbeField] = frozenset(
    {
        ProbeField.TRANSACTION_DATE,
        ProbeField.DESCRIPTION,
        ProbeField.COUNTERPARTY_REF,
        ProbeField.DEPOSIT_AMOUNT,
        ProbeField.WITHDRAWAL_AMOUNT,
        ProbeField.RUNNING_BALANCE,
        ProbeField.READ_AS,
    }
)

#: What ``read_as`` answers with. The rule's own vocabulary: its three
#: exclusions and the fourth heading, the two businesses a supply is made in,
#: and the states that are neither - so a condition is written in words an
#: auditor agreed rather than in words a narrative happened to use.
READ_AS_VALUES: tuple[str, ...] = (
    "IN_THE_TRADE",
    "OUTSIDE_THE_TRADE",
    #: A supply, in a business nobody has said.
    "SUPPLY",
    "INTERNAL_TRANSFER",
    "OWNER_FUNDING",
    "FINANCING",
    "OTHER_NON_SUPPLY",
    #: Not a supply, under no exclusion the rule names.
    "NOT_A_SUPPLY",
    "UNCLEAR",
    "UNREAD",
)

_LEDGER_FIELDS: frozenset[ProbeField] = frozenset(
    {
        ProbeField.GL_ACCOUNT_CODE,
        ProbeField.ACCOUNT_NAME,
        ProbeField.ACCOUNT_TYPE,
        ProbeField.ACCOUNT_ROLE,
        ProbeField.OPENING_DEBIT,
        ProbeField.OPENING_CREDIT,
        ProbeField.PERIOD_DEBIT,
        ProbeField.PERIOD_CREDIT,
        ProbeField.CLOSING_DEBIT,
        ProbeField.CLOSING_CREDIT,
    }
)

_CUSTOMS_FIELDS: frozenset[ProbeField] = frozenset(
    {
        ProbeField.DECLARATION_NUMBER,
        ProbeField.DECLARATION_DATE,
        ProbeField.TRADER_NAME,
        ProbeField.TRADER_VATIN,
        ProbeField.ORIGIN_COUNTRY,
        ProbeField.DESTINATION_COUNTRY,
        ProbeField.DESCRIPTION,
        ProbeField.HS_CODE,
        ProbeField.INVOICE_CURRENCY,
        ProbeField.INVOICE_QUANTITY,
        ProbeField.GROSS_WEIGHT,
        ProbeField.NET_WEIGHT,
        ProbeField.CUSTOMS_VALUE,
        ProbeField.CUSTOMS_DUTY,
        ProbeField.IMPORT_VAT,
    }
)

#: Which columns each document actually carries. The parser checks a probe
#: against this, so asking a bank statement for an invoice number is refused
#: when the spec is read rather than answered with nothing when it is run - the
#: difference between a question nobody could ask and a question that looks
#: answered and found none.
DATASET_FIELDS: dict[DatasetKind, frozenset[ProbeField]] = {
    DatasetKind.SALES_REGISTER: _REGISTER_FIELDS,
    DatasetKind.PURCHASE_REGISTER: _REGISTER_FIELDS,
    DatasetKind.BANK_STATEMENT: _BANK_FIELDS,
    DatasetKind.TRIAL_BALANCE: _LEDGER_FIELDS,
    DatasetKind.CUSTOMS_IMPORT: _CUSTOMS_FIELDS,
    DatasetKind.CUSTOMS_EXPORT: _CUSTOMS_FIELDS,
    DatasetKind.TAXPAYER_IMPORTS: _REGISTER_FIELDS,
    DatasetKind.TAXPAYER_EXPORTS: _REGISTER_FIELDS,
    DatasetKind.EXEMPT_PURCHASES: _REGISTER_FIELDS,
    DatasetKind.REVERSE_CHARGE_PURCHASES: _REGISTER_FIELDS,
}


def fields_for(dataset: DatasetKind) -> frozenset[ProbeField]:
    """The columns this document carries. Empty for one a probe cannot read."""
    return DATASET_FIELDS.get(dataset, frozenset())


class CompareOp(StrEnum):
    EQ = "eq"
    NE = "ne"
    GT = "gt"
    GTE = "gte"
    LT = "lt"
    LTE = "lte"
    #: Inclusive of both ends.
    BETWEEN = "between"
    CONTAINS = "contains"
    IS_NULL = "is_null"
    NOT_NULL = "not_null"


class ProbeShape(StrEnum):
    """What a probe measures."""

    #: How many rows match.
    COUNT = "COUNT"
    #: The measure summed over matching rows.
    SUM = "SUM"
    #: Matching value as a share of the whole population's value.
    SHARE = "SHARE"
    #: The largest group's share of the matching value.
    CONCENTRATION = "CONCENTRATION"
    #: How many distinct values of the grouping field the matching rows carry.
    DISTINCT = "DISTINCT"
    #: Two populations put against each other, and what is left between them.
    #: The shape that lets the investigation test its own cross-document
    #: reasoning rather than pick from comparisons written in advance: imported
    #: machinery against fixed-asset additions in the books, the sales register
    #: against revenue as the ledger keeps it. Both sides are summed here and
    #: the difference is arithmetic, so a model proposing one still never
    #: supplies a figure.
    COMPARE = "COMPARE"
    #: Of the money paid into an account, the share still there: money in less
    #: money out, over money in. Bank statements only. The shape that lets an
    #: explanation about money passing through an account be put to a test -
    #: one that stays and one that leaves look identical in every sum of one
    #: column.
    RETENTION = "RETENTION"
    #: The share of money paid in that arrived on days when the money paid out
    #: was within five per cent of it. Bank statements only, for the same
    #: reason: whether what comes in leaves on the day it came is a question
    #: about two columns together, by day.
    MATCHED_DAYS = "MATCHED_DAYS"


#: The shapes that read a bank statement's two money columns together, and
#: nothing else. Neither takes a measure or a grouping: what they sum is fixed.
FLOW_SHAPES = frozenset({ProbeShape.RETENTION, ProbeShape.MATCHED_DAYS})


class ThresholdOp(StrEnum):
    GT = "gt"
    GTE = "gte"
    LT = "lt"
    LTE = "lte"


class ProbeOrigin(StrEnum):
    """Who asked the question. Never inferred, and never hidden."""

    #: Written into the platform and reviewed like any other code.
    CATALOGUE = "CATALOGUE"
    #: Added by the auditor for this case.
    AUDITOR = "AUDITOR"
    #: Proposed by a model. Executed by the engine, never by the model.
    MODEL_PROPOSED = "MODEL_PROPOSED"


class ProbeStatus(StrEnum):
    """Whether the probe's own question was answered, and how it came out."""

    #: Measured, and inside the threshold.
    WITHIN = "WITHIN"
    #: Measured, and past the threshold. An indicator, never a finding.
    FLAGGED = "FLAGGED"
    #: Measured, with no threshold to judge it against.
    MEASURED = "MEASURED"
    #: The data it needs is not on the case.
    NOT_RUN = "NOT_RUN"


class SpecError(ValueError):
    """A probe that cannot be executed as written."""


def _decimal(value: object, what: str) -> Decimal:
    try:
        return Decimal(str(value))
    except (InvalidOperation, ArithmeticError, TypeError) as error:
        raise SpecError(f"{what} is not a number: {value!r}") from error


def _object(value: object, what: str) -> Mapping[str, Any]:
    """The part as an object, or a refusal saying what it should have been.

    A spec is written by a model as often as by the catalogue, and a model
    writes a condition as a sentence - "description mentions car" - or names a
    document where a side is described. Indexed by key, that string raised a
    TypeError nobody upstream expected, and one escaping the measuring look
    ended a whole investigation. Refused here it is what every other unusable
    spec already is: a reason the model is shown, with its own words quoted
    back so it can find what to write again.
    """
    if not isinstance(value, Mapping):
        raise SpecError(f"{what} must be an object, not {_quoted(value)}")
    return value


def _listed(value: object, what: str) -> tuple[Any, ...]:
    """The part as a list - empty where it is absent - or a refusal."""
    if value is None:
        return ()
    if not isinstance(value, (list, tuple)):
        raise SpecError(f"{what} must be a list, not {_quoted(value)}")
    return tuple(value)


def _quoted(value: object) -> str:
    shown = repr(value)
    return shown if len(shown) <= 80 else f"{shown[:77]}..."


@dataclass(frozen=True, slots=True)
class Condition:
    """One filter over one column."""

    field: ProbeField
    op: CompareOp
    value: Decimal | str | None = None
    #: The upper bound, for ``between`` only.
    upper: Decimal | None = None

    def __post_init__(self) -> None:
        if self.op in (CompareOp.IS_NULL, CompareOp.NOT_NULL):
            return
        if self.value is None:
            raise SpecError(f"{self.op.value} needs a value")
        if self.op is CompareOp.BETWEEN and self.upper is None:
            raise SpecError("between needs an upper bound")
        if self.op is CompareOp.CONTAINS and self.field in NUMERIC_FIELDS:
            raise SpecError(f"contains cannot be applied to {self.field.value}")

    def describe(self) -> str:
        name = self.field.value.replace("_", " ")
        if self.op is CompareOp.IS_NULL:
            return f"{name} is absent"
        if self.op is CompareOp.NOT_NULL:
            return f"{name} is present"
        if self.op is CompareOp.BETWEEN:
            return f"{name} between {self.value} and {self.upper}"
        words = {
            CompareOp.EQ: "is",
            CompareOp.NE: "is not",
            CompareOp.GT: "above",
            CompareOp.GTE: "at least",
            CompareOp.LT: "below",
            CompareOp.LTE: "at most",
            CompareOp.CONTAINS: "mentions",
        }
        return f"{name} {words[self.op]} {self.value}"

    def to_json(self) -> dict:
        return {
            "field": self.field.value,
            "op": self.op.value,
            "value": None if self.value is None else str(self.value),
            "upper": None if self.upper is None else str(self.upper),
        }

    @classmethod
    def from_json(cls, data: dict) -> Condition:
        data = _object(data, "A condition {field, op, value}")
        try:
            probe_field = ProbeField(data["field"])
            op = CompareOp(data["op"])
        except (KeyError, ValueError) as error:
            raise SpecError(f"Unknown field or operator in {data!r}") from error
        raw, upper = data.get("value"), data.get("upper")
        numeric = probe_field in NUMERIC_FIELDS and op is not CompareOp.CONTAINS
        return cls(
            field=probe_field,
            op=op,
            value=None if raw is None else (_decimal(raw, "value") if numeric else str(raw)),
            upper=None if upper is None else _decimal(upper, "upper bound"),
        )


@dataclass(frozen=True, slots=True)
class Side:
    """The other population in a comparison.

    Its own document, its own filter and its own column, because the whole
    point is that the two sides are not the same file. What it deliberately has
    no room for is a second threshold or a second question: a comparison asks
    one thing, and the answer is the difference.
    """

    dataset: DatasetKind
    measure: ProbeField
    where: tuple[Condition, ...] = ()
    #: Further populations added to this side, each from its own document.
    #:
    #: A side of a relationship is often more than one file: what a project
    #: capitalised is put against the purchases on the register, the purchases
    #: the taxpayer accounted for under the reverse charge and the goods it
    #: imported, together. One level only - a population added here adds none
    #: of its own.
    plus: tuple[Side, ...] = ()

    def __post_init__(self) -> None:
        if self.measure not in NUMERIC_FIELDS:
            raise SpecError(f"{self.measure.value} cannot be summed")
        _check_fields(self.dataset, (self.measure, *(c.field for c in self.where)))
        if any(other.plus for other in self.plus):
            raise SpecError("A population added to a side adds none of its own")

    @property
    def populations(self) -> tuple[Side, ...]:
        """Every population this side sums, itself first."""
        return (self, *self.plus)

    def describe(self) -> str:
        return ", plus ".join(_population(side) for side in self.populations)

    def to_json(self) -> dict:
        found = {
            "dataset": self.dataset.value,
            "measure": self.measure.value,
            "where": [c.to_json() for c in self.where],
        }
        # Only where there is any, so a stored side written before this existed
        # reads back as the same spec rather than as a different question.
        if self.plus:
            found["plus"] = [side.to_json() for side in self.plus]
        return found

    @classmethod
    def from_json(cls, data: dict) -> Side:
        data = _object(data, "A comparison side {dataset, measure, where}")
        try:
            dataset = DatasetKind(data["dataset"])
            measure = ProbeField(data["measure"])
        except (KeyError, ValueError) as error:
            raise SpecError(f"Unusable comparison side: {error}") from error
        return cls(
            dataset=dataset,
            measure=measure,
            where=tuple(
                Condition.from_json(entry) for entry in _listed(data.get("where"), "A side's 'where'")
            ),
            plus=tuple(cls.from_json(entry) for entry in _listed(data.get("plus"), "A side's 'plus'")),
        )


def _population(side: Side) -> str:
    subject = side.dataset.value.replace("_", " ").lower()
    where = " where " + ", and ".join(c.describe() for c in side.where) if side.where else ""
    return f"{side.measure.value.replace('_', ' ')} of {subject}{where}"


def _check_fields(dataset: DatasetKind, wanted: Iterable[ProbeField]) -> None:
    """Refuses a column the named document does not carry.

    Checked when the spec is read rather than when it is run. A bank statement
    asked for an invoice number would otherwise match nothing and report a
    clean zero, which reads exactly like a question that was asked and found
    nothing - and it is the other thing entirely.
    """
    available = fields_for(dataset)
    if not available:
        raise SpecError(f"A probe cannot read {dataset.value.replace('_', ' ').lower()}")
    for probe_field in wanted:
        if probe_field is not None and probe_field not in available:
            raise SpecError(f"{dataset.value.replace('_', ' ').lower()} does not carry {probe_field.value}")


@dataclass(frozen=True, slots=True)
class Threshold:
    """What makes the measure worth putting to the auditor."""

    op: ThresholdOp
    value: Decimal

    def breached(self, measured: Decimal) -> bool:
        return {
            ThresholdOp.GT: measured > self.value,
            ThresholdOp.GTE: measured >= self.value,
            ThresholdOp.LT: measured < self.value,
            ThresholdOp.LTE: measured <= self.value,
        }[self.op]

    def describe(self, *, as_share: bool = False) -> str:
        """Reads the threshold back. A share reads as a percentage, because
        "below -0.02" is not a sentence anyone checks by eye."""
        words = {
            ThresholdOp.GT: "above",
            ThresholdOp.GTE: "at least",
            ThresholdOp.LT: "below",
            ThresholdOp.LTE: "at most",
        }
        shown = f"{self.value:.2%}" if as_share else f"{self.value}"
        return f"{words[self.op]} {shown}"

    def to_json(self) -> dict:
        return {"op": self.op.value, "value": str(self.value)}

    @classmethod
    def from_json(cls, data: dict) -> Threshold:
        data = _object(data, "The threshold {op, value}")
        try:
            return cls(op=ThresholdOp(data["op"]), value=_decimal(data["value"], "threshold"))
        except (KeyError, ValueError) as error:
            raise SpecError(f"Unusable threshold {data!r}") from error


@dataclass(frozen=True, slots=True)
class Probe:
    """One question, in a form the engine can answer.

    ``key`` is stable for the life of the probe: a round records its results
    against it, so the same question re-run later is comparable with the last
    time it was asked.
    """

    key: str
    title: str
    #: What an auditor is actually asking, in their words.
    question: str
    dataset: DatasetKind
    shape: ProbeShape
    where: tuple[Condition, ...] = ()
    #: The column summed, for SUM, SHARE and CONCENTRATION.
    measure: ProbeField | None = None
    #: The column grouped by, for CONCENTRATION and DISTINCT.
    group_by: ProbeField | None = None
    threshold: Threshold | None = None
    #: The population this one is put against, for a comparison. None for every
    #: other shape, because they ask about one population.
    against: Side | None = None
    #: Further populations added to this side of a comparison - see
    #: :attr:`Side.plus`. Empty for every other shape.
    plus: tuple[Side, ...] = ()
    #: Documents that would settle the question, if the answer needs settling.
    needs: tuple[DocumentKind, ...] = ()
    #: Why the question is worth asking. A model's rationale lives here.
    rationale: str = ""
    origin: ProbeOrigin = ProbeOrigin.CATALOGUE
    metadata: dict = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.key or not self.key.replace("-", "").replace("_", "").isalnum():
            raise SpecError(f"A probe key must be a plain identifier, not {self.key!r}")
        if self.shape in FLOW_SHAPES:
            if self.dataset is not DatasetKind.BANK_STATEMENT:
                raise SpecError(
                    f"{self.shape.value} reads a bank statement's money in and out, and nothing else"
                )
            if self.measure is not None or self.group_by is not None:
                raise SpecError(
                    f"{self.shape.value} sums deposits and withdrawals itself, "
                    "so it takes no measure or grouping"
                )
        if self.shape in (ProbeShape.SUM, ProbeShape.SHARE, ProbeShape.CONCENTRATION):
            if self.measure is None:
                raise SpecError(f"{self.shape.value} needs a measure")
            if self.measure not in NUMERIC_FIELDS:
                raise SpecError(f"{self.measure.value} cannot be summed")
        if self.shape in (ProbeShape.CONCENTRATION, ProbeShape.DISTINCT) and self.group_by is None:
            raise SpecError(f"{self.shape.value} needs a grouping field")
        if self.shape is ProbeShape.COMPARE:
            if self.against is None:
                raise SpecError("A comparison needs a second population to compare against")
            if self.measure is None:
                raise SpecError("A comparison needs a measure on its own side")
            if self.measure not in NUMERIC_FIELDS:
                raise SpecError(f"{self.measure.value} cannot be summed")
        elif self.against is not None:
            raise SpecError(f"{self.shape.value} compares nothing, so it takes no second side")
        if self.plus and self.shape is not ProbeShape.COMPARE:
            raise SpecError(f"{self.shape.value} measures one population, so it adds none")
        if any(side.plus for side in self.plus):
            raise SpecError("A population added to a side adds none of its own")
        _check_fields(
            self.dataset,
            [f for f in (self.measure, self.group_by) if f is not None] + [c.field for c in self.where],
        )

    @property
    def unit(self) -> str:
        """What the measure is counted in, for display."""
        if self.shape in (ProbeShape.SHARE, ProbeShape.CONCENTRATION, *FLOW_SHAPES):
            return "share"
        if self.shape in (ProbeShape.COUNT, ProbeShape.DISTINCT):
            return "count"
        return "amount"

    @property
    def compares(self) -> bool:
        return self.shape is ProbeShape.COMPARE

    @property
    def own_side(self) -> Side | None:
        """This side of a comparison as a side, with whatever was added to it."""
        if not self.compares:
            return None
        return Side(dataset=self.dataset, measure=self.measure, where=self.where, plus=self.plus)

    def identity(self) -> str:
        """What the probe measures, and nothing about who asked or why.

        Two proposals of one relationship are one relationship. A model asked
        again next round names it again, in other words and under another key,
        and keyed on those it was a second question about the same two
        populations - so it is identified by what it measures: the shape, the
        populations and their filters, in an order that does not depend on the
        order they were written in. The threshold is not part of it: the same
        two populations judged against a different line are still the same
        relationship.
        """
        import json

        def side(found: Side) -> list:
            return sorted(
                json.dumps(
                    {
                        "dataset": population.dataset.value,
                        "measure": population.measure.value,
                        "where": sorted(json.dumps(c.to_json(), sort_keys=True) for c in population.where),
                    },
                    sort_keys=True,
                )
                for population in found.populations
            )

        own = self.own_side
        return json.dumps(
            {
                "shape": self.shape.value,
                "dataset": self.dataset.value,
                "where": sorted(json.dumps(c.to_json(), sort_keys=True) for c in self.where),
                "measure": self.measure.value if self.measure else None,
                "group_by": self.group_by.value if self.group_by else None,
                "own": side(own) if own is not None else None,
                "against": side(self.against) if self.against is not None else None,
            },
            sort_keys=True,
        )

    def describe(self) -> str:
        """The spec read back as a sentence, so it can be checked by eye."""
        where = " where " + ", and ".join(c.describe() for c in self.where) if self.where else ""
        subject = self.dataset.value.replace("_", " ").lower()
        if self.shape is ProbeShape.COUNT:
            body = f"How many {subject} rows{where}"
        elif self.shape is ProbeShape.SUM:
            body = f"Total {self.measure.value.replace('_', ' ')} of {subject} rows{where}"
        elif self.shape is ProbeShape.SHARE:
            body = (
                f"{self.measure.value.replace('_', ' ')} of {subject} rows{where}, "
                f"as a share of the whole register"
            )
        elif self.shape is ProbeShape.CONCENTRATION:
            body = (
                f"The largest {self.group_by.value.replace('_', ' ')}'s share of "
                f"{self.measure.value.replace('_', ' ')} across {subject} rows{where}"
            )
        elif self.shape is ProbeShape.COMPARE:
            body = f"{self.own_side.describe()}, against {self.against.describe()}"
        elif self.shape is ProbeShape.RETENTION:
            body = f"Of the money paid into the account{where}, the share still there after what was paid out"
        elif self.shape is ProbeShape.MATCHED_DAYS:
            body = (
                f"The share of the money paid into the account{where} that arrived on days when "
                "the money paid out was within 5% of it"
            )
        else:
            body = f"How many distinct {self.group_by.value.replace('_', ' ')} values{where}"
        if self.threshold is None:
            return body
        return f"{body}, flagged when {self.threshold.describe(as_share=self.unit == 'share')}"

    def to_json(self) -> dict:
        return {
            "key": self.key,
            "title": self.title,
            "question": self.question,
            "dataset": self.dataset.value,
            "shape": self.shape.value,
            "where": [c.to_json() for c in self.where],
            "measure": self.measure.value if self.measure else None,
            "group_by": self.group_by.value if self.group_by else None,
            "threshold": self.threshold.to_json() if self.threshold else None,
            "against": self.against.to_json() if self.against else None,
            "needs": [kind.value for kind in self.needs],
            "rationale": self.rationale,
            "origin": self.origin.value,
            "metadata": dict(self.metadata),
        } | ({"plus": [side.to_json() for side in self.plus]} if self.plus else {})

    @classmethod
    def from_json(cls, data: dict) -> Probe:
        """Rebuilds a probe from what a round persisted.

        Every unknown name is refused rather than ignored: a spec that cannot be
        executed exactly as it was written is not a spec a round may re-run.
        """
        data = _object(data, "A probe spec")
        needed = _listed(data.get("needs"), "'needs'")
        try:
            dataset = DatasetKind(data["dataset"])
            shape = ProbeShape(data["shape"])
            origin = ProbeOrigin(data.get("origin", ProbeOrigin.CATALOGUE.value))
            measure = ProbeField(data["measure"]) if data.get("measure") else None
            group_by = ProbeField(data["group_by"]) if data.get("group_by") else None
            needs = tuple(DocumentKind(kind) for kind in needed)
        except (KeyError, ValueError) as error:
            raise SpecError(f"Unusable probe spec: {error}") from error

        return cls(
            key=str(data.get("key", "")),
            title=str(data.get("title", "")),
            question=str(data.get("question", "")),
            dataset=dataset,
            shape=shape,
            where=tuple(Condition.from_json(entry) for entry in _listed(data.get("where"), "'where'")),
            measure=measure,
            group_by=group_by,
            threshold=Threshold.from_json(data["threshold"]) if data.get("threshold") else None,
            against=Side.from_json(data["against"]) if data.get("against") else None,
            plus=tuple(Side.from_json(entry) for entry in _listed(data.get("plus"), "'plus'")),
            needs=needs,
            rationale=str(data.get("rationale", "")),
            origin=origin,
            metadata=dict(_object(data.get("metadata") or {}, "metadata")),
        )


def spec_language() -> str:
    """What a probe may say, written from the parser rather than beside it.

    Generated because the two drift otherwise, and the drift is silent in the
    expensive direction: a model told a document is unreadable will not ask
    about it, and nothing reports the question that was never put. The engine
    widened from nine register columns to every document on the case, and a
    description still naming "a register" would have left that unreachable.

    It lives here, beside the parser, because three callers now need it - the
    investigator's probe tool, chat's measure tool, and chat's own prompt - and
    a copy in any one of them is the drift this is written to prevent.
    """
    shapes = "|".join(shape.value for shape in ProbeShape)
    lines = [
        f"Probe spec. Keys: dataset, shape ({shapes}), optional where conditions, "
        "measure, group_by, threshold, and - for COMPARE only - against.",
        "",
        "COMPARE takes 'against': {dataset, measure, where}. It sums this side, sums "
        "that side, and returns what is left between them.",
        "",
        "RETENTION and MATCHED_DAYS read a bank statement only, and take no measure or "
        "group_by. RETENTION is the share of the money paid in that is still there after "
        "what was paid out (money in less money out, over money in). MATCHED_DAYS is the "
        "share of the money paid in that arrived on days when the money paid out was within "
        "5% of it. Both are shares written as fractions: a threshold of 0.01 is one per cent.",
        "",
        "Either side of a COMPARE may be more than one document: 'plus' on the probe adds "
        "populations to this side, and 'plus' inside 'against' adds them to that one - each "
        "a {dataset, measure, where} of its own, summed with the rest.",
        "",
        "A bank statement's read_as is what rule 22's reading made of a line, one of: "
        + ", ".join(READ_AS_VALUES)
        + ". Filter on it to ask about financing, transfers or supplies outside the trade; "
        "never filter on the narrative's words.",
        "",
        "Each document carries only its own columns, and a column it does not carry "
        "is refused rather than answered:",
    ]
    for dataset, fields in DATASET_FIELDS.items():
        named = ", ".join(sorted(probe_field.value for probe_field in fields))
        lines.append(f"  {dataset.value}: {named}")
    return "\n".join(lines)
