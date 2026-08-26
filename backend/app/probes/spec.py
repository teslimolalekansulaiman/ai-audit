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

from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from enum import StrEnum

from ..domain.documents import DocumentKind
from ..investigation.enums import DatasetKind


class ProbeField(StrEnum):
    """Columns a probe may read. Nothing outside this list is reachable."""

    INVOICE_NUMBER = "invoice_number"
    INVOICE_DATE = "invoice_date"
    COUNTERPARTY_TAX_ID = "counterparty_tax_id"
    COUNTERPARTY_NAME = "counterparty_name"
    DESCRIPTION = "description"
    AMOUNT_EXCL_VAT = "amount_excl_vat"
    VAT_CHARGED = "vat_charged"
    TOTAL_INCL_VAT = "total_incl_vat"
    IMPLIED_VAT_RATE = "implied_vat_rate"


#: Fields that carry money or a rate, and so may be summed or compared.
NUMERIC_FIELDS: frozenset[ProbeField] = frozenset(
    {
        ProbeField.AMOUNT_EXCL_VAT,
        ProbeField.VAT_CHARGED,
        ProbeField.TOTAL_INCL_VAT,
        ProbeField.IMPLIED_VAT_RATE,
    }
)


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
    #: Documents that would settle the question, if the answer needs settling.
    needs: tuple[DocumentKind, ...] = ()
    #: Why the question is worth asking. A model's rationale lives here.
    rationale: str = ""
    origin: ProbeOrigin = ProbeOrigin.CATALOGUE
    metadata: dict = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.key or not self.key.replace("-", "").replace("_", "").isalnum():
            raise SpecError(f"A probe key must be a plain identifier, not {self.key!r}")
        if self.shape in (ProbeShape.SUM, ProbeShape.SHARE, ProbeShape.CONCENTRATION):
            if self.measure is None:
                raise SpecError(f"{self.shape.value} needs a measure")
            if self.measure not in NUMERIC_FIELDS:
                raise SpecError(f"{self.measure.value} cannot be summed")
        if self.shape in (ProbeShape.CONCENTRATION, ProbeShape.DISTINCT) and self.group_by is None:
            raise SpecError(f"{self.shape.value} needs a grouping field")

    @property
    def unit(self) -> str:
        """What the measure is counted in, for display."""
        if self.shape in (ProbeShape.SHARE, ProbeShape.CONCENTRATION):
            return "share"
        if self.shape in (ProbeShape.COUNT, ProbeShape.DISTINCT):
            return "count"
        return "amount"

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
            "needs": [kind.value for kind in self.needs],
            "rationale": self.rationale,
            "origin": self.origin.value,
            "metadata": dict(self.metadata),
        }

    @classmethod
    def from_json(cls, data: dict) -> Probe:
        """Rebuilds a probe from what a round persisted.

        Every unknown name is refused rather than ignored: a spec that cannot be
        executed exactly as it was written is not a spec a round may re-run.
        """
        try:
            dataset = DatasetKind(data["dataset"])
            shape = ProbeShape(data["shape"])
            origin = ProbeOrigin(data.get("origin", ProbeOrigin.CATALOGUE.value))
            measure = ProbeField(data["measure"]) if data.get("measure") else None
            group_by = ProbeField(data["group_by"]) if data.get("group_by") else None
            needs = tuple(DocumentKind(kind) for kind in data.get("needs", ()))
        except (KeyError, ValueError) as error:
            raise SpecError(f"Unusable probe spec: {error}") from error

        return cls(
            key=str(data.get("key", "")),
            title=str(data.get("title", "")),
            question=str(data.get("question", "")),
            dataset=dataset,
            shape=shape,
            where=tuple(Condition.from_json(entry) for entry in data.get("where", ())),
            measure=measure,
            group_by=group_by,
            threshold=Threshold.from_json(data["threshold"]) if data.get("threshold") else None,
            needs=needs,
            rationale=str(data.get("rationale", "")),
            origin=origin,
            metadata=dict(data.get("metadata", {})),
        )
