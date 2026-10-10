"""The suppliers on a case's purchase records, read for whether they sell goods from abroad.

What it is for: each customs declaration on the case is looked for among the
purchases that should stand behind it, and those are the lines of suppliers
selling the taxpayer goods from abroad. Which suppliers those are is a reading -
see :mod:`app.ai.import_suppliers` for why no column settles it - so a model
proposes, supplier by supplier, and an auditor agrees or corrects.

Kept in the store every other reading is kept in, under its own question, so it
inherits what that store already guarantees:

    one answer per supplier     every line of a supplier stands or falls with it
    never overwritten           a supplier already read, or settled by the
                                auditor, is not read again
    remembered per taxpayer     the next period asks only about new suppliers
    nothing counts unagreed     the matching reads confirmed answers, and says
                                what the proposals would show beside a figure
                                it declined to draw

Read before a round only where the case holds customs declarations. Without
them there is nothing to look for, and a classification nobody needs is a
review an auditor would be asked to do for nothing; the screen still offers it.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..ai import prompts
from ..ai.agents import ImportSupplierAgent
from ..ai.criteria import Label
from ..ai.import_suppliers import read_import_suppliers
from ..llm import LLMService
from ..models import AuditCase
from ..rules.populations import population_of
from ..rules.suppliers import RECORDS, Standing, Supplier, key_of, standing_of, suppliers
from . import receipts
from .enums import DatasetKind
from .models import CustomsDeclarationLine, Dataset, RegisterRow
from .questions import IMPORT_SUPPLIER_QUESTION_KEY

logger = logging.getLogger(__name__)

KEY = IMPORT_SUPPLIER_QUESTION_KEY

#: What an auditor can say about a supplier, and what each answer does. The
#: three every reading offers; the effect is the half a button alone does not
#: say.
ANSWERS: tuple[tuple[str, str, str], ...] = (
    (
        "ENGAGES",
        "Goods from abroad",
        "Its lines are where the customs declarations are looked for, and a line no declaration "
        "is found for is reported as one.",
    ),
    (
        "NOT_ENGAGED",
        "Not goods from abroad",
        "Bought at home, or a service: its lines are not looked at for a declaration.",
    ),
    (
        "UNCLEAR",
        "Could not tell",
        "Counted as lines nobody has placed. A declaration they could be the purchase for is "
        "not called unrecorded while they stand.",
    ),
)


async def _current(session: AsyncSession, case_id: uuid.UUID, kinds: Sequence[DatasetKind]) -> list[Dataset]:
    return list(
        (
            await session.execute(
                select(Dataset).where(
                    Dataset.case_id == case_id,
                    Dataset.kind.in_(list(kinds)),
                    Dataset.is_current.is_(True),
                )
            )
        ).scalars()
    )


async def records(session: AsyncSession, case_id: uuid.UUID) -> list[tuple[DatasetKind, list[RegisterRow]]]:
    """Every line on the case's purchase records, by file, in the order the files are read."""
    held = {dataset.kind: dataset for dataset in await _current(session, case_id, RECORDS)}
    found: list[tuple[DatasetKind, list[RegisterRow]]] = []
    for kind in RECORDS:
        dataset = held.get(kind)
        if dataset is None:
            continue
        query = select(RegisterRow).where(RegisterRow.dataset_id == dataset.id)
        rows = (await session.execute(query.order_by(RegisterRow.row_number))).scalars()
        found.append((kind, list(rows)))
    return found


async def declarations_held(session: AsyncSession, case_id: uuid.UUID) -> int:
    """How many customs declaration lines the case holds. None means nothing to look for."""
    datasets = await _current(session, case_id, (DatasetKind.CUSTOMS_IMPORT,))
    if not datasets:
        return 0
    return len(
        list(
            (
                await session.execute(
                    select(CustomsDeclarationLine.id).where(
                        CustomsDeclarationLine.dataset_id.in_([dataset.id for dataset in datasets])
                    )
                )
            ).scalars()
        )
    )


async def propose(
    session: AsyncSession,
    case_id: uuid.UUID,
    *,
    agent: ImportSupplierAgent | None,
    case_number: str = "",
) -> dict:
    """Reads every supplier nothing has answered for yet, and stores the proposals.

    Never over an answer already held. A supplier the model read on an earlier
    case for this taxpayer, or that the auditor settled, keeps that answer; a
    reading that failed leaves the suppliers unread so the next attempt asks
    again rather than finding them "read".
    """
    case = await session.get(AuditCase, case_id)
    if case is None:
        return {"read": 0, "reason": "No such case."}
    found, _ = suppliers(await records(session, case_id))
    if not found:
        return {"read": 0, "reason": "The purchase records name no supplier."}
    held = await receipts.held_for(session, case.taxpayer_id, KEY)
    outstanding = [supplier for supplier in found if supplier.key not in held.readings]
    if not outstanding:
        return {"read": 0, "reason": "Every supplier on the purchase records already has a reading."}
    if agent is None:
        return {"read": 0, "outstanding": len(outstanding), "reason": "No model was asked."}

    reading = await read_import_suppliers(
        agent,
        case_id=case_number or str(case_id),
        suppliers=outstanding,
        activities=await receipts.activities(session, case.taxpayer_id),
    )
    if not reading.read:
        return {"read": 0, "outstanding": len(outstanding), "reason": reading.reason}

    by_key = {supplier.key: supplier for supplier in outstanding}
    written = 0
    for verdict in reading.verdicts:
        supplier = by_key.get(verdict.key)
        if supplier is None:
            continue
        if await receipts.record(
            session,
            case.taxpayer_id,
            KEY,
            receipts.Wording(text=supplier.name, key=supplier.key),
            verdict,
            prompt_version=prompts.IMPORT_SUPPLIERS.version,
        ):
            written += 1
    await session.flush()
    said = [f"{written} of {len(outstanding)} supplier(s) read, and waiting for you to agree or change them."]
    if reading.unanswered:
        said.append(f"{reading.unanswered} came back with no answer and are still unread.")
    if reading.invented:
        said.append(f"{reading.invented} came back with an answer that is none of the three: still unread.")
    if reading.unsourced:
        said.append(
            f"{reading.unsourced} reason(s) had a sentence taken out for citing a figure the reading was "
            "not given."
        )
    return {"read": written, "outstanding": len(outstanding), "reason": " ".join(said)}


async def read_before_round(case_id: uuid.UUID, llm: LLMService) -> None:
    """The suppliers read before the checks run, where there are declarations to look for.

    Before, for the reason the chart and the deposits are: the matching held for
    want of agreed answers says what the proposals would show, and there are no
    proposals until something has read the suppliers. On a session of its own,
    and a failure is logged by its type and leaves the suppliers unread - which
    the screen says - rather than taking the round with it.
    """
    from ..db import SessionLocal

    async with SessionLocal() as apart:
        case = await apart.get(AuditCase, case_id)
        if case is None:
            return
        try:
            if not await declarations_held(apart, case_id):
                return
            await propose(apart, case_id, agent=ImportSupplierAgent(llm), case_number=case.case_number)
            await apart.commit()
        except Exception as error:  # noqa: BLE001 - see the docstring
            await apart.rollback()
            logger.warning("The suppliers were not read before the round: %s", type(error).__name__)


def _document(kind: DatasetKind) -> str:
    """A file as a sentence names it: "the purchase register", "the exempt purchases listing"."""
    population = population_of(kind)
    return population.label if population is not None else kind.value.replace("_", " ").lower()


def _supplier_out(supplier: Supplier, read: receipts.Reading | None) -> dict:
    return {
        "key": supplier.key,
        "name": supplier.name,
        "lines": supplier.lines,
        "documents": [
            {"document": kind.value, "label": _document(kind), "lines": count}
            for kind, count in supplier.documents
        ],
        "tax_numbers": list(supplier.tax_numbers),
        "countries": [{"value": value, "lines": count} for value, count in supplier.countries],
        "country_unstated": supplier.country_unstated,
        "currencies": [{"value": value, "lines": count} for value, count in supplier.currencies],
        "currency_unstated": supplier.currency_unstated,
        "charging": supplier.charging,
        "not_charging": supplier.not_charging,
        "vat_unstated": supplier.vat_unstated,
        "rates": [{"value": value, "lines": count} for value, count in supplier.rates],
        "net": str(supplier.net),
        "vat": str(supplier.vat),
        "first": supplier.first.isoformat() if supplier.first else None,
        "last": supplier.last.isoformat() if supplier.last else None,
        "descriptions": [{"value": value, "lines": count} for value, count in supplier.descriptions],
        "more_descriptions": supplier.more_descriptions,
        "reading": (
            None
            if read is None
            else {
                "label": read.label.value,
                "standing": standing_of(read).value,
                "reason": read.reason,
                "confirmed": read.confirmed,
            }
        ),
    }


async def view(session: AsyncSession, case_id: uuid.UUID) -> dict:
    """Every supplier on the purchase records, what the lines say, and what it was read as."""
    case = await session.get(AuditCase, case_id)
    if case is None:
        raise LookupError("case not found")
    found, unnamed = suppliers(await records(session, case_id))
    held = await receipts.held_for(session, case.taxpayer_id, KEY)
    out = [_supplier_out(supplier, held.readings.get(supplier.key)) for supplier in found]

    lines = {standing.value.lower(): 0 for standing in Standing}
    lines[Standing.UNNAMED.value.lower()] = unnamed
    for supplier in found:
        read = held.readings.get(supplier.key)
        placed = standing_of(read if read is not None and read.confirmed else None)
        lines[placed.value.lower()] += supplier.lines

    readings = [held.readings.get(supplier.key) for supplier in found]
    confirmed = sum(1 for read in readings if read is not None and read.confirmed)
    proposed = sum(1 for read in readings if read is not None and not read.confirmed)
    return {
        "suppliers": out,
        "total": len(found),
        "confirmed": confirmed,
        "proposed": proposed,
        "unread": len(found) - confirmed - proposed,
        "unnamed_lines": unnamed,
        # By what was agreed, never by what was proposed: these are the counts
        # the matching works from.
        "lines": lines,
        "declarations": await declarations_held(session, case_id),
        "answers": [{"value": value, "label": label, "effect": effect} for value, label, effect in ANSWERS],
    }


async def pending(session: AsyncSession, case_id: uuid.UUID) -> int:
    """Suppliers waiting on the auditor, where there are declarations that wait on them.

    Nought where the case holds no declarations: nothing is matched there, so
    nothing is waiting, and a count would ask an auditor for a review that
    changes no figure.
    """
    case = await session.get(AuditCase, case_id)
    if case is None or not await declarations_held(session, case_id):
        return 0
    # Who each line was bought from and nothing else: the Readings badge counts
    # this on every summary, and the rest of a register is not needed to say it.
    datasets = [dataset.id for dataset in await _current(session, case_id, RECORDS)]
    named = (
        await session.execute(
            select(RegisterRow.counterparty_name, RegisterRow.counterparty_tax_id).where(
                RegisterRow.dataset_id.in_(datasets)
            )
        )
    ).all()
    keys = {key for name, tax_id in named if (key := key_of(name, tax_id))}
    held = await receipts.held_for(session, case.taxpayer_id, KEY)
    return sum(1 for key in keys if not ((read := held.readings.get(key)) and read.confirmed))


async def _on_this_case(session: AsyncSession, case_id: uuid.UUID) -> tuple[AuditCase, dict[str, Supplier]]:
    case = await session.get(AuditCase, case_id)
    if case is None:
        raise LookupError("case not found")
    found, _ = suppliers(await records(session, case_id))
    return case, {supplier.key: supplier for supplier in found}


async def confirm(session: AsyncSession, case_id: uuid.UUID, keys: Sequence[str], *, by: str) -> int:
    """Agrees the proposals for these suppliers, as they stand. Returns how many changed.

    Only suppliers this case's records carry: a reading is stored for the
    taxpayer and read on every later case, so agreeing one nothing on this file
    carries would settle a question nobody was asked.
    """
    case, on_case = await _on_this_case(session, case_id)
    agreed = [key for key in keys if key in on_case]
    return await receipts.confirm(session, case.taxpayer_id, KEY, agreed, by=by)


async def answer(
    session: AsyncSession,
    case_id: uuid.UUID,
    key: str,
    label: Label,
    *,
    by: str,
    reason: str = "",
) -> None:
    """The auditor's own answer for one supplier, whether or not a model read it first.

    Recorded as theirs and confirmed. Refused for a supplier this case's
    records do not carry.
    """
    case, on_case = await _on_this_case(session, case_id)
    supplier = on_case.get(key)
    if supplier is None:
        raise LookupError("No supplier on this case's purchase records is filed under that key.")
    await receipts.answer(
        session,
        case.taxpayer_id,
        KEY,
        receipts.Wording(text=supplier.name, key=supplier.key),
        label,
        by=by,
        reason=reason,
    )


__all__ = [
    "ANSWERS",
    "KEY",
    "answer",
    "confirm",
    "declarations_held",
    "pending",
    "propose",
    "read_before_round",
    "records",
    "view",
]
