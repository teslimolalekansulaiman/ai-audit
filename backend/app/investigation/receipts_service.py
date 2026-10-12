"""Reading the credit side of a statement, once per wording, for one round.

The module beside this one holds the question and the store. This is what runs
it: the wordings a case's bank statements carry, minus the ones this taxpayer
already has a reading for, put to the classifier and written back unconfirmed.

Four properties are worth stating because each saves something real:

    once per wording   a statement repeats itself, and the saving is the whole
                       difference between a model call per row and a handful
    once per taxpayer  the same format arrives next period, and only what the
                       taxpayer has started writing since needs reading
    never confirmed    what comes back is a proposal. The comparison waits on
                       an auditor, not on this
    never in silence   every outcome is recorded, including the three that read
                       nothing, because a wording with no reading against it
                       used to mean any of four things and said none of them

And one it refuses: it never re-reads a wording somebody already has an answer
for, even an answer nobody has confirmed. A second reading of the same text
would either agree, in which case it cost a call for nothing, or disagree, in
which case the platform holds two answers to one question and the screen has to
pick. Re-reading is the auditor's to ask for.
"""

from __future__ import annotations

import uuid
from dataclasses import replace
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..ai.investigator import StandInError
from ..ai.sweep import apply_criteria
from ..domain.money import quantise
from ..llm.service import LLMService
from ..models import AuditCase
from . import bank_accounts, group_store, line_parts, ownership, reading_groups, receipts, taxpayer_names
from .enums import DatasetKind, EventType, ReadingSource
from .models import BankLine, BankLinePart, Dataset
from .questions import EXCLUSION_LABELS, INTERNAL_TRANSFER, STATED_EXCLUSIONS, SUPPLY_LABELS

#: Where a claimed inter-account transfer goes when nobody has established the
#: account or the name on the other side of it.
#:
#: Its own group rather than the exclusion it claims, because the two are
#: opposite answers to rule 22's comparison: one is money the taxpayer moved
#: between accounts an auditor holds statements for, and the other is a deposit
#: explained by the word the narrative used. A heading reading "Inter-account
#: transfers - 14 receipts, SAR 2.3m" over both would report the second as
#: settled, which is the exclusion resting on its own claim that the ownership
#: work exists to refuse.
UNSUPPORTED_TRANSFER = "TRANSFER_NOT_ESTABLISHED"

_GROUP_LABELS: dict[str, str] = {
    **EXCLUSION_LABELS,
    **SUPPLY_LABELS,
    UNSUPPORTED_TRANSFER: "Claimed as an inter-account transfer, with the other side not established",
}

#: And what sort of group that is: one the rule still has to answer for.
#:
#: Said out loud because the fallback would say the opposite. A key the
#: taxonomy did not produce is read there as a declared exclusion, which files
#: it with the rows that are out of the comparison - and this is the one group
#: that is still in it.
_GROUP_KINDS: dict[str, reading_groups.Kind] = {
    UNSUPPORTED_TRANSFER: reading_groups.Kind.ENGAGED,
}


class Outcome(StrEnum):
    """What came of asking for a case's deposits to be read.

    Four states, and the reason they are named rather than left as a bare
    count: three of them produce no readings at all, and on the screen they
    were indistinguishable. "Nothing has read these yet", "there is no
    statement to read", "every wording already has an answer" and "no model is
    connected, so nothing can read them" are four different things for an
    auditor to do next, and only the last is a fault.
    """

    READ = "READ"
    #: No bank statement on the case, so there is nothing to read.
    NO_STATEMENT = "NO_STATEMENT"
    #: Every wording already carries a reading, from this case or an earlier one.
    NOTHING_OUTSTANDING = "NOTHING_OUTSTANDING"
    #: The adapter returned its offline placeholder. Nothing was read and
    #: The model layer did not deliver a readable answer. Two faults share
    #: this bucket because the screen treats them alike - both mean nothing
    #: was read - but the reason line says which: the offline adapter
    #: answered, or a model answered and what came back could not be read.
    #: They are fixed in different places, so the distinction is carried in
    #: words rather than a second value the frontend would not flag.
    NO_MODEL = "NO_MODEL"


async def run(session: AsyncSession, llm: LLMService, case_id: uuid.UUID) -> dict:
    """Reads this case's unanswered wordings, and records what came of it.

    The reading itself is below; this is the half that makes it accountable.
    An outcome that read nothing is written to the timeline exactly like one
    that read twelve, because on the screen the two were the same silence.
    """
    from .service import record_event

    outcome = await _read(session, llm, case_id)
    await record_event(
        session,
        case_id=case_id,
        event_type=EventType.DEPOSITS_READ,
        title=(
            f"{outcome.get('read', 0)} bank wording(s) read"
            if outcome.get("outcome") == Outcome.READ
            else "The deposits were not read"
        ),
        detail={str(key): str(value) for key, value in outcome.items()},
        actor="System",
    )
    return outcome


async def _read(session: AsyncSession, llm: LLMService, case_id: uuid.UUID) -> dict:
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
        return {
            "ran": False,
            "outcome": Outcome.NO_STATEMENT.value,
            "reason": "No bank statement is attached to this case.",
            "read": 0,
            "wordings": 0,
        }

    wordings = receipts.distinct(lines)
    question = receipts.RECEIPT_QUESTION_KEY
    established = await bank_accounts.known(session, case.taxpayer_id)
    # The taxpayer's own name, adopted before the question is built rather than
    # after it: a reader asked whether a counterparty is the taxpayer needs to
    # have been told who the taxpayer is, and a first round that asked without
    # it would store readings nothing could revise.
    await taxpayer_names.adopt_from_registration(session, case.taxpayer_id)
    # And the name the statement itself is in, which is the stronger of the
    # two and was read past for longer. "تحويل داخلي" says a transfer is
    # internal to a bank, not that it stayed inside one taxpayer's accounts,
    # so what settles it is whether the party the line names is the party the
    # header names - and the header is three lines above the table.
    await taxpayer_names.adopt_from_statements(session, case.id, case.taxpayer_id)
    trading = await taxpayer_names.known(session, case.taxpayer_id)
    held = await receipts.held_for(session, case.taxpayer_id, question)
    outstanding = receipts.unread(wordings, held)
    if not outstanding:
        return {
            "ran": True,
            "outcome": Outcome.NOTHING_OUTSTANDING.value,
            "read": 0,
            "wordings": len(wordings),
            "awaiting_review": len(held.awaiting),
            "reason": "Every wording on this statement already has a reading.",
        }

    # Caught rather than raised past this point. A missing model is a state of
    # the installation, not of the case, and the caller needs to be told which
    # of four things happened. Raising here put "no model is connected" and
    # "nothing has read these yet" through the same silent path, and the screen
    # showed both as a wording with no reading against it.
    try:
        verdicts = await apply_criteria(
            llm,
            str(case.case_number),
            # Told which accounts the taxpayer is established to hold and which
            # names it trades under, so the first disqualifier is a test the
            # reader can actually apply rather than one it can only ignore.
            receipts.question_for(established.accounts, [a.name for a in trading.names.values()]),
            receipts.as_lines(outstanding),
            await receipts.activities(session, case.taxpayer_id),
        )
    except StandInError as error:
        return {
            "ran": False,
            "outcome": Outcome.NO_MODEL.value,
            "read": 0,
            "wordings": len(wordings),
            "outstanding": len(outstanding),
            "awaiting_review": len(held.awaiting),
            "reason": (
                # Which of the two, rather than the rarer one for both.
                # A model that answered unreadably and no model at all send
                # an operator to different places, and reporting the second
                # for the first means checking a gateway that is working.
                (
                    "No model is connected, so the deposits cannot be read. "
                    "Until one is, nothing will be read until it does."
                )
                if error.stand_in
                else (
                    "A model was called and answered, but what came back could not be "
                    "read, so the deposits were not classified. "
                    f"{error}"
                )
            ),
        }

    # Matched back by the wording's own fingerprint, which is what it was sent
    # as. A verdict for a wording that was not sent is dropped upstream; one
    # that never came back leaves the wording unread, and unread lands on the
    # unplaced side of the comparison rather than on either answer.
    by_key = {verdict.ref: verdict for verdict in verdicts}
    written = 0
    unanswered = 0
    for wording in outstanding:
        verdict = by_key.get(wording.key)
        if verdict is None:
            continue
        # A reading nobody answered is not a reading, and storing it would be
        # the false pass rule 2 exists to prevent - one layer up. A stored
        # reading is what `unread` skips and what `record` refuses to
        # overwrite, so an UNCLEAR written because nothing came back would
        # claim the wording had been read and no later round would ever ask
        # again. Left unstored it stays outstanding, which is what it is.
        if not getattr(verdict, "answered", True):
            unanswered += 1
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
        "outcome": Outcome.READ.value,
        "read": written,
        "wordings": len(wordings),
        "outstanding": len(outstanding),
        "awaiting_review": len(after.awaiting),
        "lines": len(lines),
        # What nothing answered for, even after asking again. Counted and said
        # out loud: a silent shortfall between "67 outstanding" and "37 read"
        # is the kind of gap an auditor discovers by subtracting.
        "unanswered": unanswered,
        "reason": (
            f"{written} of {len(outstanding)} unread wording(s) were read, and are waiting "
            "for you to agree or change them."
            + (
                f" {unanswered} came back with no answer even after asking again, and are "
                "still outstanding - nothing was recorded for them."
                if unanswered
                else ""
            )
        ),
    }


async def _last_read(session: AsyncSession, case_id: uuid.UUID) -> dict | None:
    """The most recent attempt to read this case's deposits, or None.

    None means no attempt has been recorded at all, which is the state of a
    case whose deposit screen has never been opened and whose rounds have not
    run. It is the one answer that resolves itself by looking.
    """
    from .models import InvestigationEvent

    event = await session.scalar(
        select(InvestigationEvent)
        .where(
            InvestigationEvent.case_id == case_id,
            InvestigationEvent.event_type == EventType.DEPOSITS_READ,
        )
        .order_by(InvestigationEvent.occurred_at.desc())
        .limit(1)
    )
    if event is None:
        return None
    detail = dict(event.detail or {})
    return {
        "outcome": detail.get("outcome", ""),
        "reason": detail.get("reason", ""),
        "read": detail.get("read", "0"),
        "at": event.occurred_at.isoformat() if event.occurred_at else "",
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


async def wordings(session: AsyncSession, case_id: uuid.UUID) -> list[receipts.Wording]:
    """Every distinct deposit wording this case's statements carry."""
    return receipts.distinct(await _deposit_lines(session, case_id))


async def pending(session: AsyncSession, case_id: uuid.UUID) -> int:
    """How many distinct deposit wordings are waiting on the auditor.

    The same count as the purchases one, for the same reason and with the same
    definition: unread and read-but-unconfirmed are both decisions this case
    needs and does not have. Model-free, because it is drawn on every page load.
    """
    case = await session.get(AuditCase, case_id)
    if case is None:
        return 0
    lines = await _deposit_lines(session, case_id)
    if not lines:
        return 0
    held = await receipts.held_for(session, case.taxpayer_id, receipts.RECEIPT_QUESTION_KEY)
    waiting = 0
    for wording in receipts.distinct(lines):
        read = held.readings.get(wording.key)
        if read is None or not read.confirmed:
            waiting += 1

    # And every account a reading named that nobody has established. Those are
    # decisions too, and the loudest kind: until one is answered the deposits
    # naming it sit in neither half of the comparison, so the bridge reports a
    # range rather than a figure. A screen that counted only the readings said
    # "All settled" over five such accounts and three hundred and sixty-eight
    # million riyals that had been settled by nobody.
    accounts = await bank_accounts.known(session, case.taxpayer_id)
    waiting += len(
        accounts.unknown(read.account_reference for read in held.readings.values() if read.account_reference)
    )

    # And every counterparty a claimed inter-account transfer named that nobody
    # has established as the taxpayer. The same kind of decision as an
    # unestablished account and for the same reason: until one is answered the
    # deposits naming it sit in neither half of the comparison. Counting only
    # the accounts left the half of the question an account reference cannot
    # reach - a narrative naming a company and no account - waiting on nobody.
    trading = await taxpayer_names.known(session, case.taxpayer_id)
    return waiting + len(
        trading.unknown(
            read.counterparty_name
            for read in held.readings.values()
            if read.excluded_under == INTERNAL_TRANSFER and read.counterparty_name
        )
    )


async def view(session: AsyncSession, case_id: uuid.UUID) -> dict:
    """The readings for this case, for the screen that settles them.

    One row per wording, with how many lines carry it and what they add to, so
    a reviewer can see at a glance which of thirty wordings is worth the
    argument. The value is Python's: the reading says what a line is and the
    rows say what it came to.
    """
    from ..rules.recon_bridges import placement

    case = await session.get(AuditCase, case_id)
    if case is None:
        raise LookupError("case not found")

    lines = await _deposit_lines(session, case_id)
    wordings = {wording.key: wording for wording in receipts.distinct(lines)}
    held = await receipts.held_for(session, case.taxpayer_id, receipts.RECEIPT_QUESTION_KEY)
    accounts = await bank_accounts.known(session, case.taxpayer_id)
    trading = await taxpayer_names.known(session, case.taxpayer_id)
    divided = await line_parts.held(session, case_id)

    rows = []
    for key, wording in wordings.items():
        read = held.readings.get(key)
        amount = sum((line.deposit_amount or Decimal("0.00")) for line in wording.rows)
        named = (read.account_reference if read else "") or ""
        # Whether the other side of the movement is the taxpayer, checked
        # against what is established rather than read off the word the line
        # used. Only computed where the reading claims an inter-account
        # transfer: every other exclusion stands on its own terms, and asking
        # who a loan came from would be asking a question nothing turns on.
        owner = (
            ownership.read(read, accounts, trading)
            if read is not None and read.excluded_under == INTERNAL_TRANSFER
            else None
        )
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
                # Which of rule 22's exclusions took it out, and what that
                # reads as. An auditor agreeing an exclusion is agreeing to a
                # deduction from the figure the comparison rests on, so the
                # heading it goes under is part of what they are agreeing to.
                "excluded_under": read.excluded_under if read else "",
                "excluded_under_label": (EXCLUSION_LABELS.get(read.excluded_under, "") if read else ""),
                # Whether rule 22 states that exclusion in its own text. Three
                # of the four it does; the fourth is a judgement the rule does
                # not make, and an auditor should see which they are agreeing.
                "exclusion_stated": bool(read and read.excluded_under in STATED_EXCLUSIONS),
                # And on the other side of the answer, which business it was a
                # supply of. Both stay in the comparison; the second is what a
                # return declaring no exempt supply is asked about.
                "engaged_under": read.engaged_limb if read else "",
                "engaged_under_label": (SUPPLY_LABELS.get(read.engaged_limb, "") if read else ""),
                # Lines carrying this wording that the auditor divided, and so
                # placed part by part rather than by this reading.
                "divided_lines": sum(1 for line in wording.rows if line.id in divided),
                # The distinction the accounts list exists to draw, carried to
                # the screen: a claim of internal backed by an account the
                # taxpayer holds, and one backed by nothing.
                "account_established": bool(named) and accounts.holds(named),
                # And the same question asked of a counterparty, which is the
                # half an account reference could never answer. A narrative
                # reading "TRANSFER TO ABC TRADING CO" names no account at all,
                # so nothing checked it - and the deposit left the comparison on
                # the strength of the word "transfer".
                "counterparty_named": (read.counterparty_name if read else "") or "",
                "ownership": owner.verdict.value if owner else "",
                "ownership_basis": owner.basis if owner else "",
                "ownership_resembles": owner.resembles if owner else "",
                # The gate. An inter-account transfer nobody established does
                # not leave the comparison: the exclusion is the taxpayer's own
                # word about the taxpayer's own money until something checks it.
                "exclusion_supported": bool(owner is None or owner.supports_exclusion),
                # Where rule 22's comparison puts these credits, from the same
                # function the comparison uses: inside it, out under an
                # exclusion, or on neither side while what they are is not
                # established. What the row's own label has to agree with.
                "placed_as": placement(read, frozenset(accounts.accounts), frozenset(trading.names)),
            }
        )

    unknown = accounts.unknown(
        read.account_reference for read in held.readings.values() if read.account_reference
    )
    # Counterparties a reading named that nobody has established as the
    # taxpayer, and those close enough to an established name to be worth
    # asking about. Two lists, because they are two different questions: the
    # first is for the taxpayer, the second is for the auditor.
    claimed = [
        read
        for read in held.readings.values()
        if read.excluded_under == INTERNAL_TRANSFER and read.counterparty_name
    ]
    unknown_parties = trading.unknown(read.counterparty_name for read in claimed)
    resembling = ownership.resembling_candidates(claimed, trading)
    return {
        "wordings": rows,
        "awaiting_review": sum(1 for row in rows if row["label"] and not row["confirmed"]),
        "unread": sum(1 for row in rows if not row["label"]),
        # Why the unread ones are unread. An auditor looking at a wording with
        # no reading cannot otherwise tell whether nothing has asked yet, or
        # something asked and there was no model to answer - and one of those
        # they can wait out while the other will never resolve itself.
        "last_read": await _last_read(session, case_id),
        "accounts": [
            {"reference": item.reference, "source": item.source.value, "label": item.label}
            for item in accounts.accounts.values()
        ],
        # One question naming every account nobody has established, not one per
        # account: they are one cause and one thing to put to the taxpayer.
        "unknown_accounts": list(unknown),
        "unknown_counterparties": list(unknown_parties),
        # Offered to the auditor to confirm, never applied. A similarity score
        # that took a deposit out of the comparison would be the keyword defect
        # with an extra decimal place.
        "resembling_counterparties": [{"named": named, "resembles": known} for named, known in resembling],
        "names_established": [alias.name for alias in trading.names.values()],
    }


def line_out(line: BankLine, parts: list[BankLinePart] | None = None) -> dict:
    """One credit for the screen, with the parts it was divided into, if any."""
    return {
        "row_id": str(line.id),
        "row_number": line.row_number,
        "date": line.transaction_date.isoformat() if line.transaction_date else "",
        "amount": str(quantise(line.deposit_amount or Decimal("0.00"))),
        "parts": [
            {
                "amount": str(quantise(part.amount)),
                "label": part.label,
                "excluded_under": part.disqualifier,
                "excluded_under_label": EXCLUSION_LABELS.get(part.disqualifier, ""),
                "engaged_under": part.engaged_under,
                "engaged_under_label": SUPPLY_LABELS.get(part.engaged_under, ""),
                "account_reference": part.account_reference,
                "reason": part.reason,
            }
            for part in parts or []
        ],
    }


async def lines_of(session: AsyncSession, case_id: uuid.UUID, key: str) -> dict:
    """The credits one wording carries, in the order the statement has them."""
    credits = await _deposit_lines(session, case_id)
    lines = [line for line in credits if receipts.fingerprint(line.description) == key]
    divided = await line_parts.held(session, case_id)
    return {"key": key, "lines": [line_out(line, divided.get(line.id)) for line in lines]}


async def groups(session: AsyncSession, case_id: uuid.UUID) -> list[reading_groups.Group]:
    """The credit side, divided the way rule 22 divides it.

    The same lines :func:`view` lists one wording at a time, assembled into the
    populations the auditor decides about. The wording stays the unit a reading
    is settled in - two identical narratives must not get two answers - and the
    group is the unit a taxpayer is written to about.

    One thing this does that the generic taxonomy cannot: a reading claiming an
    inter-account transfer is filed under that heading only where something
    establishes the account or the name on the other side. Where nothing does,
    the row is its own group, because rule 22's exclusion is a fact about the
    taxpayer's accounts and not a fact about the word the narrative used.
    """
    case = await session.get(AuditCase, case_id)
    if case is None:
        raise LookupError("case not found")

    lines = await _deposit_lines(session, case_id)
    held = await receipts.held_for(session, case.taxpayer_id, receipts.RECEIPT_QUESTION_KEY)
    accounts = await bank_accounts.known(session, case.taxpayer_id)
    trading = await taxpayer_names.known(session, case.taxpayer_id)
    overrides = await group_store.overrides_for(session, case_id, receipts.RECEIPT_QUESTION_KEY)

    def member(line: BankLine, *, wording_key: str = "", reason: str = "") -> reading_groups.Member:
        return reading_groups.Member(
            row_id=line.id,
            source_kind=ReadingSource.BANK_LINE.value,
            # The statement's own row number. A bank line carries no invoice
            # number, and a letter naming one would be naming something the
            # taxpayer cannot look up.
            reference=f"Row {line.row_number}",
            occurred_on=line.transaction_date,
            counterparty=(line.counterparty_ref or "").strip(),
            description=(line.description or "").strip(),
            amount=quantise(line.deposit_amount or Decimal("0.00")),
            # A bank statement states no tax. Zero here is the absence of a
            # figure rather than a computed one, and the screen shows the
            # deposit alone.
            tax=Decimal("0.00"),
            wording_key=wording_key,
            reason=reason,
        )

    divided = await line_parts.held(session, case_id)
    members: list[tuple[reading_groups.Member, object | None]] = []
    described: set[uuid.UUID] = set()
    for wording in receipts.distinct(lines):
        read = held.readings.get(wording.key)
        for line in wording.rows:
            described.add(line.id)
            parts = divided.get(line.id)
            if parts:
                # Placed part by part, as the comparison places it: a heading
                # holding the whole line under its wording's reading would say
                # something about the line the auditor has said is not true.
                for part in parts:
                    placed = replace(
                        member(line, reason=part.reason),
                        reference=f"Row {line.row_number}, part {part.position} of {len(parts)}",
                        amount=quantise(part.amount),
                    )
                    members.append((placed, line_parts.as_reading(part, wording.text)))
                continue
            members.append((member(line, wording_key=wording.key, reason=read.reason if read else ""), read))
    for line in lines:
        if line.id in described:
            continue
        members.append(
            (
                replace(
                    member(line, reason="The line carries no narrative, so nothing can read it."),
                    undescribed=True,
                ),
                None,
            )
        )

    def regroup(key: str, reading: object | None) -> str:
        # A supply placed in neither business is the population this heading
        # held before the question asked which business: still paid for a
        # supply and still compared. The taxonomy's own name for it is the
        # unplaced Article 50 limb, which says something about a deposit that
        # no deposit can be.
        if key == reading_groups.ENGAGED_UNPLACED:
            return reading_groups.ENGAGED
        if key != INTERNAL_TRANSFER or reading is None:
            return key
        return key if ownership.read(reading, accounts, trading).supports_exclusion else UNSUPPORTED_TRANSFER

    return reading_groups.assemble(
        receipts.RECEIPT_QUESTION,
        members,
        exclusions=_GROUP_LABELS,
        overrides=overrides,
        regroup=regroup,
        kinds=_GROUP_KINDS,
    )
