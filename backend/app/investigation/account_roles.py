"""The gate a classification of a taxpayer's accounts stands behind.

`app.ai.account_roles` already refuses to let an invented role through: a role
outside the taxonomy is dropped to UNCLASSIFIED before it reaches here, and the
drop is counted. That catches the model making up a category. It does nothing
about the model *misreading* a real account - taking a clearing account for
revenue because it is called `Sales`, or a withholding tax account for VAT
because it is called `Tax` - and nothing automatic can catch that, because the
misreading is about the same words that would justify the right answer.

So a second gate sits behind the first, the same shape as the one the column
mapper stands behind: the model proposes, an auditor reviews every account and
keeps or corrects it, and only what they confirm is ever analysed on. An account
read but unconfirmed is not a state a reconciliation can use.

Three sources feed a proposal, in descending order of how much they are worth:

    remembered   the auditor confirmed this exact account, by code and by name,
                 on an earlier case for this taxpayer. Their own past decision,
                 which is the strongest thing available and is applied without
                 being asked about again
    the file     the trial balance carried an account type column and this is
                 what it said. The taxpayer's own assertion about their own
                 books - worth reading, and not an auditor's confirmation
    the model    read from the code and the name

A remembered role still appears on the screen, marked as remembered. It is not
re-asked, in the sense that confirming a hundred unchanged accounts is one
click; it is not hidden, because an auditor taking over a case needs to see what
their predecessor decided and be able to disagree.

What comes back for review rather than being inherited is an account whose name
has changed under a code that has not. An account renamed from `Suspense` to
`Other revenue` has almost certainly changed what it holds, and carrying the old
decision forward would put a confirmation on something nobody confirmed.
"""

from __future__ import annotations

import hashlib
import logging
import uuid
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..ai.account_roles import AccountToClassify, read_account_roles, return_as_text
from ..ai.agents import AccountRoleAgent
from ..domain.accounts import ROLES, AccountRole, parse_role
from ..domain.documents import DOCUMENT_KIND_LABELS
from ..domain.vat_return import VAT_BOXES
from ..llm import LLMService
from ..models import AuditCase
from . import schemas as S
from .elsewhere import CaseWords, lines_of
from .enums import DatasetKind, RoleSource
from .models import CaseAccountRole, Dataset, LedgerAccount, TaxpayerAccountRole

__all__ = [
    "confirm",
    "confirmed_roles",
    "options",
    "pending",
    "propose",
    "read_before_round",
    "readiness",
    "role_out",
    "work_view",
]

logger = logging.getLogger(__name__)


def name_fingerprint(name: object) -> str:
    """A stable identity for an account's name.

    Case, spacing and surrounding punctuation are normalised away, because a
    file that writes `Sales Revenue` one quarter and `SALES REVENUE  ` the next
    has not renamed anything. What survives is the words themselves, so a real
    rename misses and comes back for review.
    """
    folded = " ".join(str(name or "").strip().lower().split())
    return hashlib.sha256(folded.encode("utf-8")).hexdigest()[:32]


async def _ledger_accounts(
    session: AsyncSession, case_id: uuid.UUID
) -> tuple[Dataset | None, list[LedgerAccount]]:
    """The accounts of the case's current trial balance, in file order."""
    dataset = await session.scalar(
        select(Dataset).where(
            Dataset.case_id == case_id,
            Dataset.kind == DatasetKind.TRIAL_BALANCE,
            Dataset.is_current,
        )
    )
    if dataset is None:
        return None, []
    rows = await session.execute(
        select(LedgerAccount).where(LedgerAccount.dataset_id == dataset.id).order_by(LedgerAccount.row_number)
    )
    return dataset, list(rows.scalars())


async def _stored(session: AsyncSession, case_id: uuid.UUID) -> dict[str, CaseAccountRole]:
    rows = await session.execute(select(CaseAccountRole).where(CaseAccountRole.case_id == case_id))
    return {row.account_code: row for row in rows.scalars()}


async def _remembered(session: AsyncSession, taxpayer_id: uuid.UUID) -> dict[str, TaxpayerAccountRole]:
    rows = await session.execute(
        select(TaxpayerAccountRole).where(TaxpayerAccountRole.taxpayer_id == taxpayer_id)
    )
    return {row.account_code: row for row in rows.scalars()}


def _stated_role(account: LedgerAccount) -> AccountRole | None:
    """The role the file's own type column names, in the rare case it names one.

    The column holds whatever the taxpayer's accounting system wrote, in
    whatever language they keep their books in: `REVENUE`, `إيرادات`, `P&L`,
    `4`. So it is parsed against the taxonomy and dropped unless it matches
    exactly, and no synonym list stands behind it - a table mapping `REVENUE` to
    trading revenue and `إيرادات` to the same would work for the charts it was
    written against and mis-map every other one, which is the defect this whole
    classification exists to replace.

    What the stated type is actually for is evidence: it goes to the model
    alongside the code and the name, and the model weighs it. This exact-match
    path only catches a file that happens to write one of our own role names,
    which is rare and costs nothing to honour when it happens.
    """
    return parse_role(account.account_type)


def _balance(debit: Decimal | None, credit: Decimal | None) -> tuple[Decimal, str] | None:
    """A balance and the side it stands on, or nothing where the file stated neither."""
    if debit is None and credit is None:
        return None
    net = (debit or Decimal("0.00")) - (credit or Decimal("0.00"))
    return abs(net), "Dr" if net > 0 else "Cr" if net < 0 else ""


def figures_of(account: LedgerAccount) -> tuple[str, ...]:
    """What the trial balance states one account at and moved by, labelled.

    Balances on the side they stand on; the period's movement as the file
    gives it - its debits and its credits where it separates them, sign
    included, and its net movement where that is all it states. Nothing is
    recomputed beyond putting a balance's two columns on one side, which is
    what Dr and Cr say.
    """
    said: list[str] = []
    opening = _balance(account.opening_debit, account.opening_credit)
    if opening is not None:
        said.append(_with_side("opening", *opening))
    if account.period_debit is not None or account.period_credit is not None:
        if account.period_debit is not None:
            said.append(f"debits in the period {account.period_debit:,.2f}")
        if account.period_credit is not None:
            said.append(f"credits in the period {account.period_credit:,.2f}")
    elif account.period_net is not None:
        said.append(f"net movement in the period, debits less credits, {account.period_net:,.2f}")
    closing = _balance(account.closing_debit, account.closing_credit)
    if closing is not None:
        said.append(_with_side("closing", *closing))
    return tuple(said)


def _with_side(label: str, amount: Decimal, side: str) -> str:
    return f"{label} {amount:,.2f}{f' {side}' if side else ''}"


async def _the_case(session: AsyncSession, case_id: uuid.UUID) -> tuple[CaseWords, str]:
    """The case's own lines, counted, and the return as filed, for the reading.

    Read through the same context a round runs under, so the reading sees
    exactly the documents the checks see. Imported here because the context
    reads the roles this module stores.
    """
    from .ingestion import DOCUMENT_TO_DATASET
    from .orchestrator import build_rule_context

    ctx = await build_rule_context(session, case_id)
    named = {dataset: DOCUMENT_KIND_LABELS[document] for document, dataset in DOCUMENT_TO_DATASET.items()}
    case_words = CaseWords(
        lines_of((named.get(kind, kind.value), view) for kind, view in ctx.datasets.items())
    )
    filed = ctx.vat_return()
    boxes = (
        [(box.code, box.label, filed.amount(box.key), filed.vat(box.key)) for box in VAT_BOXES]
        if filed is not None
        else []
    )
    return case_words, return_as_text(boxes)


async def propose(
    session: AsyncSession,
    case_id: uuid.UUID,
    *,
    agent: AccountRoleAgent | None = None,
    case_number: str = "",
    reread: bool = False,
) -> list[CaseAccountRole]:
    """Builds or refreshes the proposal for every account on this case.

    Idempotent in two directions, and both matter. A row the auditor has
    already settled is left exactly as it is. And an account a model has
    already read is not read again: opening the screen twice must not produce
    two different proposals for the same account, because an auditor halfway
    through a review would find the ground moving under them - and because a
    chart of four hundred accounts would be re-read on every page load.

    ``reread`` forces the question again, for the case where the first attempt
    failed because no model was configured or it could not be reached.
    """
    case = await session.get(AuditCase, case_id)
    if case is None:
        return []

    dataset, accounts = await _ledger_accounts(session, case_id)
    if not accounts:
        return []

    stored = await _stored(session, case_id)
    remembered = await _remembered(session, case.taxpayer_id)

    # Only the accounts nothing already answers for are put to the model. A
    # chart of a thousand accounts that was confirmed last quarter costs
    # nothing on this one, which is the whole point of remembering.
    to_read: list[LedgerAccount] = []
    now = datetime.now(UTC)

    for account in accounts:
        code = (account.gl_account_code or "").strip()
        if not code:
            continue
        name = (account.account_name or "").strip()
        fingerprint = name_fingerprint(name)

        row = stored.get(code)
        if row is None:
            row = CaseAccountRole(case_id=case_id, account_code=code)
            session.add(row)
            stored[code] = row
        row.dataset_id = dataset.id if dataset else None
        row.account_name = name
        row.name_fingerprint = fingerprint
        row.updated_at = now

        if row.confirmed_role is not None:
            continue

        known = remembered.get(code)
        if known is not None and known.name_fingerprint == fingerprint:
            # The auditor's own past decision about this exact account. Applied
            # rather than re-derived, and marked so the screen can say so.
            if row.proposed_from is not RoleSource.REMEMBERED:
                # Counted once per case that inherits it, not once per time the
                # screen is opened - the figure is meant to say how much work a
                # confirmation saved, not how often somebody looked at it.
                known.times_used += 1
                known.last_used_at = now
            row.proposed_role = known.role
            row.proposed_from = RoleSource.REMEMBERED
            row.proposed_reason = (
                f"Confirmed as {known.role.value} on an earlier case for this taxpayer, "
                f"against the same account name."
            )
            continue

        if row.proposed_from is RoleSource.MODEL and not reread:
            continue

        stated = _stated_role(account)
        if stated is not None:
            row.proposed_role = stated
            row.proposed_from = RoleSource.FILE
            row.proposed_reason = f"The trial balance states this account's type as {account.account_type!r}."
            continue

        to_read.append(account)

    if to_read and agent is not None:
        case_words, declared = await _the_case(session, case_id)
        reading = await read_account_roles(
            agent,
            case_id=case_number or str(case_id),
            accounts=[
                AccountToClassify(
                    code=(account.gl_account_code or "").strip(),
                    name=(account.account_name or "").strip(),
                    stated_type=(account.account_type or "").strip(),
                    figures=figures_of(account),
                    elsewhere=case_words.quoting(account.gl_account_code, account.account_name),
                )
                for account in to_read
            ],
            declared=declared,
        )
        if reading.read:
            for proposal in reading.proposals:
                row = stored.get(proposal.code)
                if row is None or row.confirmed_role is not None:
                    continue
                row.proposed_role = proposal.role
                row.proposed_from = RoleSource.MODEL
                row.proposed_reason = proposal.reason
        else:
            for candidate in to_read:
                row = stored.get((candidate.gl_account_code or "").strip())
                if row is not None and row.confirmed_role is None:
                    row.proposed_from = RoleSource.NONE
                    row.proposed_reason = reading.reason

    await session.flush()
    return sorted(stored.values(), key=lambda row: row.account_code)


async def read_before_round(case_id: uuid.UUID, llm: LLMService) -> None:
    """The chart read before the checks run, on a session of its own.

    Before, for the reason the bank's credit side is read before: a books
    comparison held for want of confirmed roles says which accounts it is
    waiting on and what the proposals would show, and there are no proposals
    until something has read the chart. Read only when the auditor opened the
    classification screen, a first round said "nothing proposed" over a chart
    nobody had been asked about, and the comparisons that would have shown a
    figure showed a sentence.

    Only accounts nothing already answers for are put to the model - see
    :func:`propose` - so a second round costs nothing. Nothing is confirmed
    here, and nothing a check concludes reads what this proposes.

    A failure here does not take the round with it. A model that could not be
    reached is already recorded against each account by :func:`propose`; what
    is left is the throw nobody anticipated, which is logged by its type and
    leaves the accounts as they were - unproposed, which the screen says.
    """
    from ..db import SessionLocal

    async with SessionLocal() as apart:
        case = await apart.get(AuditCase, case_id)
        if case is None:
            return
        try:
            await propose(apart, case_id, agent=AccountRoleAgent(llm), case_number=case.case_number)
            await apart.commit()
        except Exception as error:  # noqa: BLE001 - see the docstring
            await apart.rollback()
            logger.warning("The chart was not read before the round: %s", type(error).__name__)


async def pending(
    session: AsyncSession,
    case_id: uuid.UUID,
    *,
    agent: AccountRoleAgent | None = None,
    case_number: str = "",
) -> list[CaseAccountRole]:
    """Every account on the case, proposing roles for any that have none.

    Opening the review is what triggers the reading, the same way the ask
    review works: the alternative is a screen with nothing on it and a button
    to fill it, which is a worse version of the same trip.
    """
    await propose(session, case_id, agent=agent, case_number=case_number)
    rows = await session.execute(
        select(CaseAccountRole)
        .where(CaseAccountRole.case_id == case_id)
        .order_by(CaseAccountRole.account_code)
    )
    return list(rows.scalars())


async def confirm(
    session: AsyncSession,
    case_id: uuid.UUID,
    *,
    choices: dict[str, str],
    confirmed_by: str,
) -> list[CaseAccountRole]:
    """Records what the auditor settled, and remembers it for this taxpayer.

    ``choices`` maps an account code to a role name and is trusted no further
    than any other request body: a role outside the taxonomy is refused rather
    than stored, because unlike a free-text correction there is no reading of it
    that could be right.

    Remembered at taxpayer level as it is confirmed, so the next case for the
    same taxpayer inherits it - and remembered against the account's name as
    well as its code, so a rename comes back rather than inheriting silently.
    """
    case = await session.get(AuditCase, case_id)
    if case is None:
        raise ValueError("No such case.")

    # The accounts exist on the trial balance whether or not anybody has opened
    # the screen. Without this, a confirmation that arrived before the first
    # read found no rows to settle and silently did nothing - which is the worst
    # of the three possible behaviours, because it looks like it worked.
    await propose(session, case_id)
    stored = await _stored(session, case_id)
    remembered = await _remembered(session, case.taxpayer_id)
    now = datetime.now(UTC)
    settled: list[CaseAccountRole] = []

    for code, value in choices.items():
        row = stored.get(str(code).strip())
        if row is None:
            continue
        role = parse_role(value)
        if role is None:
            raise ValueError(f"{value!r} is not one of the account roles this engine understands.")

        row.confirmed_role = role
        row.confirmed_by = confirmed_by or "Auditor"
        row.confirmed_at = now
        row.updated_at = now
        settled.append(row)

        known = remembered.get(row.account_code)
        if known is None:
            known = TaxpayerAccountRole(
                taxpayer_id=case.taxpayer_id,
                account_code=row.account_code,
                role=role,
                account_name=row.account_name,
                name_fingerprint=row.name_fingerprint,
                confirmed_by=row.confirmed_by,
                confirmed_at=now,
                times_used=1,
                last_used_at=now,
            )
            session.add(known)
            remembered[row.account_code] = known
        else:
            known.role = role
            known.account_name = row.account_name
            known.name_fingerprint = row.name_fingerprint
            known.confirmed_by = row.confirmed_by
            known.confirmed_at = now

    if settled:
        from .enums import EventType
        from .service import record_event

        # Every figure a reconciliation draws from the books reads this, so a
        # number reached before the mapping was confirmed and one reached after
        # are not the same number.
        await record_event(
            session,
            case_id=case_id,
            round_number=None,
            event_type=EventType.MAPPING_CONFIRMED,
            title=f"Account roles confirmed: {len(settled)} account(s)",
            detail={
                "accounts": len(settled),
                "roles": ", ".join(sorted({row.confirmed_role.value for row in settled})),
                "remembered_for": "this taxpayer's future cases",
            },
            actor=confirmed_by or "Auditor",
        )
    await session.flush()
    return settled


async def confirmed_roles(session: AsyncSession, case_id: uuid.UUID) -> dict[str, AccountRole]:
    """The confirmed role for each account code, for the rules to read.

    Only confirmed ones. A proposal is not in here, which is what makes the
    gate a gate rather than a formality.
    """
    rows = await session.execute(
        select(CaseAccountRole.account_code, CaseAccountRole.confirmed_role).where(
            CaseAccountRole.case_id == case_id, CaseAccountRole.confirmed_role.is_not(None)
        )
    )
    return {code: role for code, role in rows.tuples()}


async def roles_taken(
    session: AsyncSession, case_id: uuid.UUID, *, on_proposals: bool
) -> dict[str, tuple[AccountRole, bool]]:
    """What each account was taken to be, and whether anybody settled it.

    The confirmed role where there is one. Where there is not and the auditor
    chose to run without settling, the role a model proposed - and the second
    element says which of the two it was, so every figure summed from the
    account can say what it rested on.

    Nothing is written. The proposal stays a proposal in the store: a
    confirmation is remembered for this taxpayer and reused on their later
    cases, so recording one nobody gave would settle that taxpayer's chart for
    every case after this and leave no way to tell that nobody looked.
    """
    rows = await session.execute(
        select(
            CaseAccountRole.account_code,
            CaseAccountRole.confirmed_role,
            CaseAccountRole.proposed_role,
        ).where(CaseAccountRole.case_id == case_id)
    )
    taken: dict[str, tuple[AccountRole, bool]] = {}
    for code, confirmed, proposed in rows.tuples():
        if confirmed is not None:
            taken[code] = (confirmed, True)
        elif on_proposals and proposed is not None:
            taken[code] = (proposed, False)
    return taken


def role_out(row: CaseAccountRole) -> S.AccountRoleOut:
    """One account as the screen reads it."""
    return S.AccountRoleOut(
        account_code=row.account_code,
        account_name=row.account_name,
        proposed_role=row.proposed_role.value if row.proposed_role else None,
        proposed_from=row.proposed_from.value,
        proposed_reason=row.proposed_reason,
        confirmed_role=row.confirmed_role.value if row.confirmed_role else None,
        confirmed_by=row.confirmed_by,
        confirmed_at=row.confirmed_at,
    )


def options() -> list[S.AccountRoleOption]:
    """The taxonomy as a picker. The same list the model is offered."""
    return [
        S.AccountRoleOption(
            value=spec.value,
            label=spec.label,
            account_class=spec.account_class.value,
            describes=spec.describes,
        )
        for spec in ROLES
    ]


async def work_view(
    session: AsyncSession,
    case_id: uuid.UUID,
    *,
    agent: AccountRoleAgent | None = None,
    case_number: str = "",
) -> S.AccountRoleWorkView:
    """Everything the classification screen needs, in one answer."""
    rows = await pending(session, case_id, agent=agent, case_number=case_number)
    counts = await readiness(session, case_id)
    return S.AccountRoleWorkView(
        accounts=[role_out(row) for row in rows],
        options=options(),
        total=counts["accounts"],
        confirmed=counts["confirmed"],
        outstanding=counts["outstanding"],
        carried=counts["carried"],
        proposed=counts["proposed"],
        unproposed=counts["unproposed"],
        unclassified=counts["unclassified"],
    )


async def readiness(session: AsyncSession, case_id: uuid.UUID) -> dict[str, int]:
    """How much of the chart has been settled, and what the rest of it is.

    One figure for what is outstanding is not enough, and the way it is not
    enough is the failure this codebase refuses everywhere else: a hundred
    accounts nobody has ever decided and a hundred the auditor settled last
    quarter, sitting filled in and waiting for a click, produce the same
    sentence. The first is a review; the second is a formality. An auditor who
    cannot tell them apart reads "100 of 100 still to confirm" as the platform
    having forgotten what they told it.

    So what is outstanding is reported by where its proposal came from:

        carried     confirmed on an earlier case for this taxpayer, against the
                    same account name. Their own past decision, waiting to be
                    accepted onto this case rather than asked again
        proposed    read from the file's own account type column, or by the
                    model, and never confirmed by anybody
        unproposed  nothing proposed it at all - no memory, no stated type, and
                    no reading. The only ones that are a question from scratch

    The three sum to ``outstanding``, and the gate still reads that one figure:
    a carried role is not a confirmed role, because nobody confirmed it here.
    """
    rows = await session.execute(select(CaseAccountRole).where(CaseAccountRole.case_id == case_id))
    accounts = list(rows.scalars())
    confirmed = [row for row in accounts if row.confirmed_role is not None]
    open_rows = [row for row in accounts if row.confirmed_role is None]
    carried = [row for row in open_rows if row.proposed_from is RoleSource.REMEMBERED]
    proposed = [
        row
        for row in open_rows
        if row.proposed_from is not RoleSource.REMEMBERED and row.proposed_role is not None
    ]
    return {
        "accounts": len(accounts),
        "confirmed": len(confirmed),
        "outstanding": len(open_rows),
        "carried": len(carried),
        "proposed": len(proposed),
        "unproposed": len(open_rows) - len(carried) - len(proposed),
        "unclassified": len([row for row in confirmed if row.confirmed_role is AccountRole.UNCLASSIFIED]),
    }
