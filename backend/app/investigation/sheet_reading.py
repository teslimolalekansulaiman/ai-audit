"""Reading the sheets the headings could not settle, and keeping what was read.

The orchestration half of :mod:`app.ai.sheet_reader`: which sheets are put to
the model, when, and what becomes of each reading.

    on upload           a sheet held against the card it was dropped on is
                        read blind, and a reading that lands on that card -
                        quoting cells that say so - files it there. A sheet
                        dropped on no card is read beside the vocabulary:
                        agreement changes nothing, a sheet the vocabulary
                        could not place is proposed as what the model read,
                        and a disagreement is left for the auditor with both
                        readings named
    before a read       a table whose headings left a field open has that
                        field read, and each answer the checks accept is
                        applied when the sheet is parsed - labelled as read by
                        the model, never as confirmed

The model settles nothing a person decided. It can lift a hold the headings put
on an auditor's choice, by agreeing with the auditor from the rows; it can put a
question to the auditor that the headings did not; and it can propose. A kind
the auditor picks is filed whatever the model read.
"""

from __future__ import annotations

import asyncio
import uuid
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from ..ai.agents import SheetColumnsAgent, SheetKindAgent
from ..ai.sheet_reader import KindReading, read_kind, supports
from ..ai.sheet_reader import read_columns as read_columns_of
from ..domain.documents import DocumentKind
from ..ingest import compatible
from ..ingest.canonical import TABULAR_KINDS
from ..ingest.mapper import Mapping
from ..ingest.workbook import read_sheet
from ..llm import LLMService
from .models import PackSheet

#: Model calls one upload makes at once. The tabs of a workbook are read
#: together rather than one after another, but not all at once: a workbook of
#: twelve monthly registers is twelve calls, and a gateway is shared.
AT_ONCE = 4


async def _bounded(calls) -> list:
    gate = asyncio.Semaphore(AT_ONCE)

    async def one(call):
        async with gate:
            return await call

    return await asyncio.gather(*(one(call) for call in calls))


@dataclass(frozen=True, slots=True)
class SheetReader:
    """The two readers, and the case their calls are traced against."""

    kinds: SheetKindAgent
    columns: SheetColumnsAgent
    case: str

    @classmethod
    def over(cls, llm: LLMService, case: str) -> SheetReader:
        return cls(SheetKindAgent(llm), SheetColumnsAgent(llm), case)


# ------------------------------------------------------------- what it is
async def read_kinds(
    reader: SheetReader, data: bytes, names: list[str]
) -> dict[str, tuple[KindReading, list[list[object]]]]:
    """Each named sheet read blind, all at once: the tabs of a workbook are
    independent readings, and one upload should wait on one call, not one per
    tab."""
    sheets: dict[str, list[list[object]]] = {}
    for name in names:
        try:
            _, rows = read_sheet(data, name)
        except Exception:  # noqa: BLE001 - a sheet that will not open is reported elsewhere
            continue
        sheets[name] = rows
    readings = await _bounded(
        read_kind(reader.kinds, case_id=reader.case, sheet_name=name, rows=rows)
        for name, rows in sheets.items()
    )
    return {name: (reading, sheets[name]) for name, reading in zip(sheets, readings, strict=True)}


def settles(reading: KindReading | None, kind: DocumentKind, rows: list[list[object]]) -> bool:
    """Whether a blind reading lands on the card, on a sheet that has the card's shape."""
    return (
        reading is not None
        and reading.read
        and reading.kind is not None
        and compatible(kind, reading.kind)
        and supports(kind, rows)
    )


def recorded(reading: KindReading, rows: list[list[object]], outcome: str, **context: object) -> dict:
    """A reading as the sheet keeps it: what was read, whether the sheet has
    that kind's shape, and what became of it."""
    return {
        **reading.as_dict(),
        "supported": bool(reading.kind is not None and supports(reading.kind, rows)),
        "outcome": outcome,
        **context,
    }


def read_as(sheet: PackSheet) -> DocumentKind | None:
    """The kind a model read this sheet as, where the reading counted.

    Only a reading that survived its checks and names a kind whose shape the
    sheet has. A reading the checks refused is on the record and is not
    evidence for anything.
    """
    kind = (sheet.reading or {}).get("kind") or {}
    if not kind.get("read") or not kind.get("supported") or not kind.get("kind"):
        return None
    try:
        return DocumentKind(kind["kind"])
    except ValueError:
        return None


def agrees(sheet: PackSheet, kind: DocumentKind) -> bool:
    """Whether the model read this sheet as the kind about to be confirmed."""
    read = read_as(sheet)
    return read is not None and compatible(kind, read)


def disputes(sheet: PackSheet, kind: DocumentKind) -> bool:
    """Whether the model read this sheet as something the kind is not."""
    read = read_as(sheet)
    return read is not None and not compatible(kind, read)


# ------------------------------------------------------- which column is which
def columns_read(
    reading: dict | None, kind: DocumentKind, fingerprint: str
) -> dict[str, tuple[int | None, str]]:
    """The fields a model placed on this layout, with its reasons.

    Only for the kind and the header row it was read against: a sheet moved
    to another card, or a file whose headings have changed, is read again
    rather than given another layout's answers.
    """
    columns = (reading or {}).get("columns") or {}
    if columns.get("kind") != kind.value or columns.get("fingerprint") != fingerprint:
        return {}
    return {
        answer["field"]: (answer.get("column"), str(answer.get("reason") or ""))
        for answer in columns.get("accepted") or []
        if isinstance(answer, dict) and answer.get("field")
    }


async def read_columns(
    session: AsyncSession,
    case_id: uuid.UUID,
    kinds: set[DocumentKind],
    reader: SheetReader | None,
) -> None:
    """Reads the fields each filed table's headings left open, before it is parsed.

    A sheet is read once per layout: the reading is kept with the kind and the
    header row it was made against, and a later rebuild applies it without a
    call. Nothing is recorded where no model is configured.
    """
    if reader is None:
        return
    from .ingestion import _parse_with_profile, sheets_for

    work = []
    for kind in sorted(kinds, key=lambda k: k.value):
        if kind not in TABULAR_KINDS:
            continue
        for sheet, document in await sheets_for(session, case_id, kind):
            # What the last read of this sheet found, where it was read as this
            # kind: settled, or open and already put to the model for that
            # header row. Either way there is nothing to ask, and a register of
            # forty thousand lines is not parsed a second time to learn it.
            last = Mapping.from_dict(sheet.mapping or {})
            if last is not None and last.document_kind is kind:
                done = (sheet.reading or {}).get("columns") or {}
                if last.complete or (
                    done.get("kind") == kind.value and done.get("fingerprint") == last.fingerprint
                ):
                    continue
            parsed = await _parse_with_profile(session, document.data, kind, sheet.sheet_name, count=False)
            mapping = parsed.mapping
            if mapping is None or mapping.complete or mapping.header_row is None:
                continue
            done = (sheet.reading or {}).get("columns") or {}
            if done.get("kind") == kind.value and done.get("fingerprint") == mapping.fingerprint:
                continue
            try:
                _, rows = read_sheet(document.data, sheet.sheet_name)
            except Exception:  # noqa: BLE001 - a sheet that will not open is reported elsewhere
                continue
            work.append((sheet, kind, mapping, rows))
    if not work:
        return

    readings = await _bounded(
        read_columns_of(reader.columns, case_id=reader.case, rows=rows, mapping=mapping)
        for _, _, mapping, rows in work
    )
    for (sheet, kind, mapping, _), reading in zip(work, readings, strict=True):
        # Only a reply that came back is kept. A call that failed - a timeout,
        # a reply that would not parse - is not an answer about this layout,
        # and keeping it would stop the layout being read again.
        if not reading.read:
            continue
        sheet.reading = {
            **(sheet.reading or {}),
            "columns": {"kind": kind.value, "fingerprint": mapping.fingerprint, **reading.as_dict()},
        }
    await session.flush()
