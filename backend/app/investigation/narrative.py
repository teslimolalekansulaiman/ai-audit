"""The text a case carries, gathered from every document that carries any.

:mod:`app.rules.narrative` reads the *structure* in a description - a
percentage, a duration, a date, a document reference - and says plainly that
the rest is the investigator's work. This is the other half of that handoff:
it collects the text itself, from wherever in the case it lives, so a model can
be asked what it says.

The point is that it is not only invoices. Every accounting system writes the
reason for a transaction down somewhere, and in this schema that somewhere is
seven different columns on five different tables:

    sales and purchase registers   the description, and who the counterparty is
    general ledger accounts        the account name and its type
    bank statements                the narration and the counterparty reference
    customs declarations           the goods description, the HS code, the trader
    additional evidence            whatever keys its parse produced

A register line reading "60% advance, Riyadh fit-out, contract 2024-118" is the
only place on the whole file that says what the money was for. Reading it is
not optional detail work - it is frequently the difference between an anomaly
that explains itself and one that does not, and no amount of arithmetic over
the amount column reaches it.

Three properties hold here, and all three are about staying deterministic.

**Nothing is interpreted.** This module selects, truncates and locates text. It
does not classify it, score it or decide what is interesting. Which passages
are worth reading is a bounded selection by dataset and row; what they *mean*
is the Evidence Reviewer's, and it answers with a quote so its reading can be
checked back against what was gathered here.

**Every passage carries where it came from.** A reading nobody can trace to a
row is a reading nobody can verify or act on, so the locator is built here from
the row number and the dataset rather than asked of the model.

**It is bounded.** A register has a hundred thousand rows and a prompt does
not. What is gathered is capped, and the cap is reported - a truncated read
that does not say it was truncated is the silent incompleteness rule 1 forbids.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from .enums import DatasetKind
from .models import (
    BankLine,
    CustomsDeclarationLine,
    Dataset,
    EvidenceRow,
    LedgerAccount,
    RegisterRow,
)

#: Passages gathered from one dataset in one pass. A register of a hundred
#: thousand rows does not fit a prompt and never will, so the question is not
#: whether to cap but whether the cap is visible.
PER_DATASET = 60

#: Characters kept from one passage. Long enough for a real narration, short
#: enough that sixty of them stay a readable prompt.
MAX_PASSAGE = 400

#: Rows examined when deciding what carries text at all, where that cannot be
#: asked of the database. Higher than the passage cap, because it bounds memory
#: rather than the prompt.
SCAN_LIMIT = 5_000


@dataclass(frozen=True, slots=True)
class Passage:
    """One piece of text from the case, and exactly where it came from."""

    #: ``sales-register#row-412``. Built here, never asked of a model.
    locator: str
    #: The text itself, joined from the columns of one row that carry any.
    text: str
    dataset_id: uuid.UUID | None = None
    dataset_kind: DatasetKind | None = None
    #: The named parts, so a reading can say which column it came from.
    parts: dict[str, str] = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {"locator": self.locator, "text": self.text, "parts": dict(self.parts)}


@dataclass(frozen=True, slots=True)
class Gathering:
    """Everything readable on the case, and what could not be reached.

    ``incomplete`` is the rule-1 half. A closed selection that quietly returned
    the first sixty rows of a register would let a model report "no hospitality
    in this population" having seen 0.06% of it, and nothing on the screen would
    say so.
    """

    passages: tuple[Passage, ...] = ()
    #: Per dataset kind: how many rows carried text, and how many were read.
    coverage: dict[str, tuple[int, int]] = field(default_factory=dict)

    @property
    def incomplete(self) -> bool:
        return any(read < total for read, total in self.coverage.values())

    def limitation(self) -> str:
        """What was not read, in a sentence, or empty when everything was."""
        short = [
            f"{kind.replace('_', ' ').lower()} ({read} of {total} rows carrying text)"
            for kind, (read, total) in sorted(self.coverage.items())
            if read < total
        ]
        if not short:
            return ""
        return (
            "Not every row was read: " + "; ".join(short) + ". Anything concluded about "
            "the population as a whole is limited to the rows above."
        )

    def as_prompt_dict(self) -> dict:
        return {
            "passages": [passage.as_dict() for passage in self.passages],
            "coverage": {
                kind: {"read": read, "carrying_text": total}
                for kind, (read, total) in sorted(self.coverage.items())
            },
            "limitation": self.limitation(),
        }


def _clip(value: object) -> str:
    text = str(value or "").strip()
    return text[:MAX_PASSAGE]


def _join(parts: dict[str, str]) -> str:
    return " | ".join(f"{name}: {text}" for name, text in parts.items() if text)


def _passage(
    *,
    prefix: str,
    row_number: object,
    parts: dict[str, str],
    dataset_id: uuid.UUID | None,
    kind: DatasetKind | None,
) -> Passage | None:
    """One row as a passage, or None where the row carried no text at all."""
    kept = {name: _clip(value) for name, value in parts.items()}
    kept = {name: text for name, text in kept.items() if text}
    if not kept:
        return None
    return Passage(
        locator=f"{prefix}#row-{row_number}",
        text=_join(kept),
        dataset_id=dataset_id,
        dataset_kind=kind,
        parts=kept,
    )


async def gather(
    session: AsyncSession,
    case_id: uuid.UUID,
    *,
    limit: int = PER_DATASET,
    row_numbers: Sequence[int] | None = None,
) -> Gathering:
    """Every readable passage on the case's current datasets.

    ``row_numbers`` narrows a register to specific rows - what an investigation
    into eighteen flagged lines actually wants, rather than sixty arbitrary
    ones. Where it is given, the coverage still counts the whole population, so
    a reading of eighteen rows is never presented as a reading of the register.
    """
    datasets = (
        (
            await session.execute(
                select(Dataset).where(Dataset.case_id == case_id, Dataset.is_current.is_(True))
            )
        )
        .scalars()
        .all()
    )

    passages: list[Passage] = []
    coverage: dict[str, tuple[int, int]] = {}
    for dataset in datasets:
        found, total = await _from_dataset(session, dataset, limit=limit, row_numbers=row_numbers)
        if not total:
            continue
        passages.extend(found)
        read, seen = coverage.get(dataset.kind.value, (0, 0))
        coverage[dataset.kind.value] = (read + len(found), seen + total)

    return Gathering(passages=tuple(passages), coverage=coverage)


async def _from_dataset(
    session: AsyncSession,
    dataset: Dataset,
    *,
    limit: int,
    row_numbers: Sequence[int] | None,
) -> tuple[list[Passage], int]:
    """The passages one dataset yields, and how many rows carried text at all.

    The second figure is the one that keeps the reading honest: it counts the
    whole population, not the slice that was read, so the gap between them is
    what :meth:`Gathering.limitation` reports.
    """
    prefix = dataset.kind.value.lower().replace("_", "-")

    if dataset.kind in (DatasetKind.SALES_REGISTER, DatasetKind.PURCHASE_REGISTER):
        return await _rows(
            session,
            dataset,
            model=RegisterRow,
            prefix=prefix,
            columns=("description", "counterparty_name", "gl_account", "supply_category"),
            text_columns=(RegisterRow.description, RegisterRow.counterparty_name),
            limit=limit,
            row_numbers=row_numbers,
        )

    # A trial balance is a list of accounts with balances, ingested into the
    # same rows as the ledger. Its account names are among the most telling
    # text on a case - an account called "entertainment" or "director's
    # personal" says what a register of clean arithmetic does not - and it was
    # the one population with readable text that nothing ever read.
    if dataset.kind in (DatasetKind.GENERAL_LEDGER, DatasetKind.TRIAL_BALANCE):
        return await _rows(
            session,
            dataset,
            model=LedgerAccount,
            prefix=prefix,
            columns=("account_name", "account_type", "gl_account_code"),
            text_columns=(LedgerAccount.account_name,),
            limit=limit,
            row_numbers=row_numbers,
        )

    if dataset.kind is DatasetKind.BANK_STATEMENT:
        return await _rows(
            session,
            dataset,
            model=BankLine,
            prefix=prefix,
            columns=("description", "counterparty_ref"),
            text_columns=(BankLine.description, BankLine.counterparty_ref),
            limit=limit,
            row_numbers=row_numbers,
        )

    if dataset.kind in (DatasetKind.CUSTOMS_IMPORT, DatasetKind.CUSTOMS_EXPORT):
        return await _rows(
            session,
            dataset,
            model=CustomsDeclarationLine,
            prefix=prefix,
            columns=("description", "hs_code", "trader_name", "origin_country", "destination_country"),
            text_columns=(CustomsDeclarationLine.description, CustomsDeclarationLine.trader_name),
            limit=limit,
            row_numbers=row_numbers,
        )

    return await _evidence_rows(session, dataset, prefix=prefix, limit=limit)


async def _rows(
    session: AsyncSession,
    dataset: Dataset,
    *,
    model: type,
    prefix: str,
    columns: tuple[str, ...],
    text_columns: tuple,
    limit: int,
    row_numbers: Sequence[int] | None,
) -> tuple[list[Passage], int]:
    where = [model.dataset_id == dataset.id]
    # "Carries text" is decided on the columns that hold a narrative, not on
    # every column: a row with only an account code has nothing to read.
    carrying = [column.is_not(None) for column in text_columns]
    condition = carrying[0]
    for extra in carrying[1:]:
        condition = condition | extra
    where.append(condition)

    # Counted in the database rather than by loading every id. The whole point
    # of this figure is that it covers a register of a hundred thousand rows,
    # which is exactly the size at which pulling them back to call len() stops
    # being merely wasteful.
    total = int(await session.scalar(select(func.count()).select_from(model).where(*where)) or 0)

    query = select(model).where(*where)
    if row_numbers:
        query = query.where(model.row_number.in_(list(row_numbers)))
    query = query.order_by(model.row_number).limit(limit)

    found: list[Passage] = []
    for row in (await session.execute(query)).scalars().all():
        passage = _passage(
            prefix=prefix,
            row_number=row.row_number,
            parts={name: getattr(row, name, None) for name in columns},
            dataset_id=dataset.id,
            kind=dataset.kind,
        )
        if passage is not None:
            found.append(passage)
    return found, total


async def _evidence_rows(
    session: AsyncSession, dataset: Dataset, *, prefix: str, limit: int
) -> tuple[list[Passage], int]:
    """Additional-evidence datasets, whose shape is whatever the parse produced.

    Held as JSON rather than columns, so what is readable is discovered rather
    than named: every string value that is not obviously a figure. A numeric
    string is dropped because "1250.00" tells a reader nothing the amount
    columns have not already said.
    """
    # Scanned rather than counted in the database: what counts as text here is
    # decided by inspecting each row's JSON, which SQL cannot do for us. Capped
    # so a large evidence dataset cannot pull unbounded rows into memory - and
    # the cap is part of what Gathering reports, not hidden behind it.
    rows = (
        (
            await session.execute(
                select(EvidenceRow)
                .where(EvidenceRow.dataset_id == dataset.id)
                .order_by(EvidenceRow.row_number)
                .limit(SCAN_LIMIT)
            )
        )
        .scalars()
        .all()
    )

    found: list[Passage] = []
    carrying = 0
    for row in rows:
        parts = {
            str(key): str(value)
            for key, value in (row.data or {}).items()
            if isinstance(value, str) and value.strip() and not _looks_numeric(value)
        }
        if not parts:
            continue
        carrying += 1
        if len(found) >= limit:
            continue
        passage = _passage(
            prefix=prefix,
            row_number=row.row_number,
            parts=parts,
            dataset_id=dataset.id,
            kind=dataset.kind,
        )
        if passage is not None:
            found.append(passage)

    if len(rows) < SCAN_LIMIT:
        return found, carrying

    # The scan hit its cap, so `carrying` is a floor rather than the figure. The
    # denominator falls back to the dataset's whole row count, which overstates
    # how much was missed - some of those rows carry no text. That is the right
    # direction to be wrong in: a limitation reported larger than it is costs a
    # reader nothing, and one reported smaller is the silent incompleteness this
    # module exists to prevent.
    everything = int(
        await session.scalar(
            select(func.count()).select_from(EvidenceRow).where(EvidenceRow.dataset_id == dataset.id)
        )
        or 0
    )
    return found, max(carrying, everything)


def _looks_numeric(value: str) -> bool:
    stripped = value.strip().replace(",", "").replace(" ", "")
    if not stripped:
        return True
    try:
        float(stripped)
    except ValueError:
        return False
    return True


__all__ = ["MAX_PASSAGE", "PER_DATASET", "SCAN_LIMIT", "Gathering", "Passage", "gather"]
