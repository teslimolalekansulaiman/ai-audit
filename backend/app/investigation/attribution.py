"""What accounts for a difference, worked out rather than asserted.

A bridge says the return and the documents differ by an amount. That is the
start of the question, not the answer: an auditor's next move depends entirely
on whether the gap is one invoice, a month, or four hundred small variances,
and the bridge alone cannot tell those apart.

So the population behind the reconstructed figure is examined and a small set of
hypotheses is tested against the gap, in order of how much each would settle:

    period      the rows dated outside the period under audit
    month       the rows in whichever single month closes it
    documents   a handful of rows that sum to it exactly

The first that closes the gap is reported, with the rows behind it, and nothing
is reported when none of them do. A residual nobody can attribute is a true
answer and the one this is most careful to keep saying: an attribution invented
to fill the panel would send an auditor to ask the taxpayer about the wrong
thing.

Everything here is arithmetic over rows the platform already holds. No model is
involved, and the same input always produces the same sentence.
"""

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..rules.reconciliation import BRIDGE_SOURCES
from .enums import ReconciliationKind
from .models import Dataset, InvestigationRound, Reconciliation, RegisterRow, RoundInput

#: Below this a difference is rounding rather than something to attribute.
_NOISE = Decimal("1.00")

#: How close a hypothesis must come to the gap to be said to close it. A riyal
#: either way, because the figures are money and the gap is a subtraction of two
#: sums that were each rounded.
_TOLERANCE = Decimal("1.00")

#: More rows than this and naming them is not an explanation, it is a list.
#: The count is still reported - "412 transactions" is itself the finding.
_NAMEABLE = 5


@dataclass(frozen=True, slots=True)
class Contributor:
    """One transaction behind a difference."""

    reference: str
    invoice_date: date | None
    counterparty: str
    amount: Decimal | None
    vat: Decimal | None


@dataclass(frozen=True, slots=True)
class Attribution:
    """What accounts for a gap, and how confident that is."""

    #: PERIOD, MONTH, DOCUMENTS or UNATTRIBUTED.
    basis: str
    #: One sentence, written for the auditor.
    reading: str
    #: True when the rows below account for the gap within tolerance.
    closes_gap: bool = False
    #: How many rows are behind it, which may exceed those listed.
    count: int = 0
    contributors: list[Contributor] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "basis": self.basis,
            "reading": self.reading,
            "closes_gap": self.closes_gap,
            "count": self.count,
            "contributors": [
                {
                    "reference": c.reference,
                    "invoice_date": c.invoice_date.isoformat() if c.invoice_date else None,
                    "counterparty": c.counterparty,
                    "amount": str(c.amount) if c.amount is not None else None,
                    "vat": str(c.vat) if c.vat is not None else None,
                }
                for c in self.contributors
            ],
        }


def _money(value: Decimal | None) -> Decimal:
    return value if value is not None else Decimal(0)


def _contributor(row: RegisterRow) -> Contributor:
    return Contributor(
        reference=row.invoice_number or f"row {row.row_number}",
        invoice_date=row.invoice_date,
        counterparty=row.counterparty_name or "",
        amount=row.amount_excl_vat,
        vat=row.vat_charged,
    )


def _sum(rows: list[RegisterRow], *, tax: bool) -> Decimal:
    return sum((_money(r.vat_charged if tax else r.amount_excl_vat) for r in rows), Decimal(0))


def _closes(subtotal: Decimal, gap: Decimal) -> bool:
    """Whether removing this subset would bring the two figures together.

    The gap is declared less reconstructed. A subset that is in the
    reconstruction and not in the return accounts for it when its own total
    equals the gap's magnitude.
    """
    return abs(abs(gap) - abs(subtotal)) <= _TOLERANCE


def _plural(count: int, word: str) -> str:
    return f"{count} {word}{'' if count == 1 else 's'}"


def _named(rows: list[RegisterRow]) -> str:
    return ", ".join(r.invoice_number or f"row {r.row_number}" for r in rows[:_NAMEABLE])


async def attribute(
    session: AsyncSession,
    round_: InvestigationRound,
    record: Reconciliation,
    *,
    period_from: date,
    period_to: date,
) -> Attribution | None:
    """What accounts for one bridge's difference, or ``None`` when it reconciles."""
    gap = record.unexplained
    if gap is None or abs(gap) < _NOISE:
        return None

    source = BRIDGE_SOURCES.get(record.kind)
    if source is None or source.dataset is None:
        # The net position has no population of its own: it is derived from the
        # two sides, and what accounts for it is what accounts for them.
        return None

    dataset_id = (
        await session.execute(
            select(Dataset.id)
            .join(RoundInput, RoundInput.dataset_id == Dataset.id)
            .where(RoundInput.round_id == round_.id, Dataset.kind == source.dataset)
            .limit(1)
        )
    ).scalar_one_or_none()
    if dataset_id is None:
        return None

    rows = list(
        (
            await session.execute(
                select(RegisterRow)
                .where(RegisterRow.dataset_id == dataset_id)
                .order_by(RegisterRow.row_number)
            )
        )
        .scalars()
        .all()
    )
    if not rows:
        return None

    tax = record.measures_tax if hasattr(record, "measures_tax") else _is_tax(record.kind)
    return _test(rows, gap=gap, tax=tax, period_from=period_from, period_to=period_to)


def _is_tax(kind: ReconciliationKind) -> bool:
    return kind in (ReconciliationKind.OUTPUT_VAT, ReconciliationKind.INPUT_VAT)


def _test(
    rows: list[RegisterRow],
    *,
    gap: Decimal,
    tax: bool,
    period_from: date,
    period_to: date,
) -> Attribution:
    """The hypotheses, in the order an auditor would try them."""
    measure = "tax" if tax else "value"

    # 1. Outside the period. The most common cause and the most consequential:
    #    it is a timing question, not a missing-income question, and the two
    #    are answered by different requests to the taxpayer.
    outside = [
        r
        for r in rows
        if r.invoice_date is not None and not (period_from <= r.invoice_date <= period_to)
    ]
    if outside and _closes(_sum(outside, tax=tax), gap):
        earliest = min(r.invoice_date for r in outside if r.invoice_date)
        latest = max(r.invoice_date for r in outside if r.invoice_date)
        window = (
            earliest.isoformat() if earliest == latest else f"{earliest.isoformat()} to {latest.isoformat()}"
        )
        return Attribution(
            basis="PERIOD",
            reading=(
                f"The two agree once {_plural(len(outside), 'transaction')} dated outside the period "
                f"under audit are set aside ({window}). The {measure} is not missing from the "
                f"records; it falls in a different period."
            ),
            closes_gap=True,
            count=len(outside),
            contributors=[_contributor(r) for r in outside[:_NAMEABLE]],
        )

    # 2. A single month. A register filed one month short looks like this, and
    #    naming the month is what turns the gap into a question.
    months: dict[tuple[int, int], list[RegisterRow]] = {}
    for row in rows:
        if row.invoice_date is not None:
            months.setdefault((row.invoice_date.year, row.invoice_date.month), []).append(row)
    for (year, month), group in sorted(months.items()):
        if _closes(_sum(group, tax=tax), gap):
            label = date(year, month, 1).strftime("%B %Y")
            return Attribution(
                basis="MONTH",
                reading=(
                    f"The two agree once {label} is set aside: its "
                    f"{_plural(len(group), 'transaction')} "
                    f"{'accounts' if len(group) == 1 else 'account'} for the whole difference."
                ),
                closes_gap=True,
                count=len(group),
                contributors=[_contributor(r) for r in group[:_NAMEABLE]],
            )

    # 3. A handful of documents. Tried last because it is the weakest claim -
    #    any gap can be met by some subset if the search is wide enough - so
    #    only single rows and exact pairs are considered.
    singles = [r for r in rows if _closes(_money(r.vat_charged if tax else r.amount_excl_vat), gap)]
    if singles:
        row = singles[0]
        return Attribution(
            basis="DOCUMENTS",
            reading=(
                f"One transaction accounts for the whole difference: "
                f"{row.invoice_number or f'row {row.row_number}'}"
                f"{f' dated {row.invoice_date.isoformat()}' if row.invoice_date else ''}"
                f"{f', {row.counterparty_name}' if row.counterparty_name else ''}."
            ),
            closes_gap=True,
            count=1,
            contributors=[_contributor(row)],
        )

    for index, first in enumerate(rows):
        for second in rows[index + 1 :]:
            pair = [first, second]
            if _closes(_sum(pair, tax=tax), gap):
                return Attribution(
                    basis="DOCUMENTS",
                    reading=(
                        f"Two transactions together account for the whole difference: "
                        f"{_named(pair)}."
                    ),
                    closes_gap=True,
                    count=2,
                    contributors=[_contributor(r) for r in pair],
                )

    # Nothing closed it. Said plainly: a residual nobody can attribute is the
    # reason evidence is requested, and inventing a cause would send the
    # auditor to ask about the wrong thing.
    return Attribution(
        basis="UNATTRIBUTED",
        reading=(
            f"No period, month or small set of transactions accounts for this difference. "
            f"It is spread across the {_plural(len(rows), 'row')} of the register, which is what "
            f"a systematic difference looks like rather than an omission."
        ),
        closes_gap=False,
        count=len(rows),
    )
