"""Reading the credit side of a statement, once per wording, for one round.

The module beside this one holds the question and the store. This is what runs
it: the wordings a case's bank statements carry, minus the ones this taxpayer
already has a reading for, put to the classifier and written back unconfirmed.

Three properties are worth stating because each saves something real:

    once per wording   a statement repeats itself, and the saving is the whole
                       difference between a model call per row and a handful
    once per taxpayer  the same format arrives next period, and only what the
                       taxpayer has started writing since needs reading
    never confirmed    what comes back is a proposal. The comparison waits on
                       an auditor, not on this

And one it refuses: it never re-reads a wording somebody already has an answer
for, even an answer nobody has confirmed. A second reading of the same text
would either agree, in which case it cost a call for nothing, or disagree, in
which case the platform holds two answers to one question and the screen has to
pick. Re-reading is the auditor's to ask for.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..ai.sweep import apply_criteria
from ..domain.money import quantise
from ..llm.service import LLMService
from ..models import AuditCase, Taxpayer
from . import bank_accounts, receipts
from .enums import DatasetKind
from .models import BankLine, Dataset


async def run(session: AsyncSession, llm: LLMService, case_id: uuid.UUID) -> dict:
    """Reads whatever wordings this case carries and nobody has answered yet.

    Returns what it did rather than raising on a case with no statement: a
    round runs this whether or not a bank statement was attached, and "no
    statement" is a state of the case rather than an error.
    """
    case = await session.get(AuditCase, case_id)
    if case is None:
        raise LookupError("case not found")

    lines = await _deposit_lines(session, case_id)
    if not lines:
        return {"ran": False, "reason": "No bank statement is attached to this case.", "read": 0}

    wordings = receipts.distinct(lines)
    question = receipts.RECEIPT_QUESTION_KEY
    held = await receipts.held_for(session, case.taxpayer_id, question)
    outstanding = receipts.unread(wordings, held)
    if not outstanding:
        return {
            "ran": True,
            "read": 0,
            "wordings": len(wordings),
            "awaiting_review": len(held.awaiting),
            "reason": "Every wording on this statement already has a reading.",
        }

    verdicts = await apply_criteria(
        llm,
        str(case.case_number),
        receipts.RECEIPT_QUESTION,
        receipts.as_lines(outstanding),
        await _activities(session, case.taxpayer_id),
    )

    # Matched back by the wording's own fingerprint, which is what it was sent
    # as. A verdict for a wording that was not sent is dropped upstream; one
    # that never came back leaves the wording unread, and unread lands on the
    # unplaced side of the comparison rather than on either answer.
    by_key = {verdict.ref: verdict for verdict in verdicts}
    written = 0
    for wording in outstanding:
        verdict = by_key.get(wording.key)
        if verdict is None:
            continue
        if await receipts.record(
            session,
            case.taxpayer_id,
            question,
            wording,
            verdict,
            prompt_version=_prompt_version(),
        ):
            written += 1

    after = await receipts.held_for(session, case.taxpayer_id, question)
    return {
        "ran": True,
        "read": written,
        "wordings": len(wordings),
        "awaiting_review": len(after.awaiting),
        "lines": len(lines),
    }


def _prompt_version() -> str:
    from ..ai import prompts

    return prompts.LINE_CLASSIFICATION.version


async def _deposit_lines(session: AsyncSession, case_id: uuid.UUID) -> list[BankLine]:
    """Every credit on every current bank statement the case holds.

    Credits only: rule 22 is about money in, and reading the payments side
    against a question about receipts would spend calls on lines the answer
    cannot reach.
    """
    datasets = (
        (
            await session.execute(
                select(Dataset.id).where(
                    Dataset.case_id == case_id,
                    Dataset.kind == DatasetKind.BANK_STATEMENT,
                    Dataset.is_current.is_(True),
                )
            )
        )
        .scalars()
        .all()
    )
    if not datasets:
        return []
    rows = (
        (
            await session.execute(
                select(BankLine)
                .where(BankLine.dataset_id.in_(list(datasets)))
                .order_by(BankLine.dataset_id, BankLine.row_number)
            )
        )
        .scalars()
        .all()
    )
    return [row for row in rows if (row.deposit_amount or 0) > 0]


async def _activities(session: AsyncSession, taxpayer_id: uuid.UUID) -> tuple[str, ...]:
    """What the taxpayer is registered to do.

    Without it, "money received for a supply the taxpayer made" has no business
    to be about, and the reading would be guessing at the trade.
    """
    taxpayer = await session.get(Taxpayer, taxpayer_id)
    if taxpayer is None:
        return ()
    await session.refresh(taxpayer, ["activities"])
    return tuple(item.activity_code for item in sorted(taxpayer.activities, key=lambda a: a.position))


async def view(session: AsyncSession, case_id: uuid.UUID) -> dict:
    """The readings for this case, for the screen that settles them.

    One row per wording, with how many lines carry it and what they add to, so
    a reviewer can see at a glance which of thirty wordings is worth the
    argument. The value is Python's: the reading says what a line is and the
    rows say what it came to.
    """
    case = await session.get(AuditCase, case_id)
    if case is None:
        raise LookupError("case not found")

    lines = await _deposit_lines(session, case_id)
    wordings = {wording.key: wording for wording in receipts.distinct(lines)}
    held = await receipts.held_for(session, case.taxpayer_id, receipts.RECEIPT_QUESTION_KEY)
    accounts = await bank_accounts.known(session, case.taxpayer_id)

    rows = []
    for key, wording in wordings.items():
        read = held.readings.get(key)
        amount = sum((line.deposit_amount or Decimal("0.00")) for line in wording.rows)
        named = (read.account_reference if read else "") or ""
        rows.append(
            {
                "key": key,
                "wording": wording.text,
                "lines": wording.count,
                "amount": str(quantise(amount)),
                "label": read.label.value if read else "",
                "reason": read.reason if read else "",
                "confirmed": bool(read and read.confirmed),
                "names_account": named,
                # The distinction the accounts list exists to draw, carried to
                # the screen: a claim of internal backed by an account the
                # taxpayer holds, and one backed by nothing.
                "account_established": bool(named) and accounts.holds(named),
            }
        )

    unknown = accounts.unknown(
        read.account_reference for read in held.readings.values() if read.account_reference
    )
    return {
        "wordings": rows,
        "awaiting_review": sum(1 for row in rows if row["label"] and not row["confirmed"]),
        "unread": sum(1 for row in rows if not row["label"]),
        "accounts": [
            {"reference": item.reference, "source": item.source.value, "label": item.label}
            for item in accounts.accounts.values()
        ],
        # One question naming every account nobody has established, not one per
        # account: they are one cause and one thing to put to the taxpayer.
        "unknown_accounts": list(unknown),
    }
