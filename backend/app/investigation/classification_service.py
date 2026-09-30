"""The chart of accounts, as groups an auditor settles in one decision each.

The reading half is :mod:`app.investigation.classification` - the question, the
taxonomy as its limbs, and which grouping each role lands in. This is the half
that touches the case: it assembles the groups, and it approves one.

**Approving writes through the gate that already exists.** Every rule reads
`CaseAccountRole.confirmed_role`, and `account_roles.confirm` is what writes it -
upserting the case's row, remembering the decision against this taxpayer's own
chart so the next case inherits it, and recording the event. Writing a second
path to the same column would be two answers to "who confirmed this account", and
the one a rule read would depend on which screen the auditor happened to use.

So approving a group is two writes through two existing functions: the readings
under it are agreed, and the roles they name are confirmed. Neither is a new
mechanism; what is new is that an auditor does it to twenty accounts at once
instead of to one, which is the whole point of grouping them.

**What cannot be approved says so rather than approving nothing.** A group of
accounts nobody could place has no role to confirm, and a button over it that
silently did nothing would be worse than no button - it would read as work done.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from ..domain.accounts import AccountRole
from ..models import AuditCase
from . import account_roles, classification, populations, reading_groups, reading_service, receipts
from .classification import ACCOUNT_ROLE_QUESTION, role_of

__all__ = ["Approved", "approve", "groups", "view"]


async def groups(session: AsyncSession, case_id: uuid.UUID) -> list[reading_groups.Group]:
    """The chart of accounts as the comparisons that read it divide it.

    The generic grouper, told the three things it cannot derive for this question:
    which grouping each role belongs to, what each grouping is, and what each one
    reads. Everything else - the money, the auditor's row exclusions, the ordering
    worst-first - is the same code every other question goes through.
    """
    return await reading_service.groups(
        session,
        case_id,
        ACCOUNT_ROLE_QUESTION,
        populations.LEDGER_ACCOUNTS,
        regroup=classification.regroup,
        kinds=classification.KINDS,
        labels=classification.LABELS,
    )


async def view(session: AsyncSession, case_id: uuid.UUID) -> dict:
    """Every distinct account naming, and what each was read as. Calls no model."""
    return await reading_service.view(session, case_id, ACCOUNT_ROLE_QUESTION, populations.LEDGER_ACCOUNTS)


@dataclass(frozen=True, slots=True)
class Approved:
    """What approving one group actually did.

    Three counts rather than one, because they answer three different questions
    and a single "confirmed: 14" answers none of them. An auditor who approves a
    group of twenty and sees fourteen has to be able to tell whether six were
    already settled or six could not be.
    """

    #: Accounts whose role this confirmed.
    confirmed: int = 0
    #: Readings this agreed. Fewer than the accounts where a naming repeats, which
    #: is the point of reading per wording.
    agreed: int = 0
    #: Accounts in the group with no role to confirm. Always zero on a group a
    #: comparison reads; not zero is a group whose readings do not all name a role,
    #: and the accounts stay unclassified rather than being given the group's.
    unplaced: int = 0
    #: What the auditor left out of this decision, row by row. Their answer about
    #: a row, so it is honoured and counted rather than folded into the total.
    withheld: int = 0


async def approve(session: AsyncSession, case_id: uuid.UUID, group_key: str, *, by: str) -> Approved:
    """Confirms every account under one group, at the role its reading names.

    Raises ``LookupError`` where the case or the group is not there, and
    ``ValueError`` where the group is one that cannot be approved - accounts
    nobody could place, or nothing has read. Both are refusals with a reason
    rather than an approval of nothing.

    The role comes from each account's own reading, never from the group. A group
    is several roles - the VAT control accounts are six - and taking the group's
    name as the answer would confirm an input tax account as an output one because
    they were settled together.
    """
    case = await session.get(AuditCase, case_id)
    if case is None:
        raise LookupError("case not found")

    found = next((group for group in await groups(session, case_id) if group.key == group_key), None)
    if found is None:
        raise LookupError(f"no group {group_key!r} on this trial balance")
    if found.kind is reading_groups.Kind.UNSETTLED:
        raise ValueError(
            f"{found.label} holds accounts with no role to confirm. Read them, or name a role "
            "for each, and they become part of a group that can be approved."
        )

    held = await receipts.held_for(session, case.taxpayer_id, ACCOUNT_ROLE_QUESTION.label)
    choices: dict[str, str] = {}
    wordings: set[str] = set()
    unplaced = 0
    for member in found.selected:
        read = held.readings.get(member.wording_key)
        role = role_of(read) if read is not None else AccountRole.UNCLASSIFIED
        if role is AccountRole.UNCLASSIFIED or not member.reference:
            # An account with no code cannot be confirmed either: the role is
            # stored against the code, and a blank one would collide with every
            # other account the file left unnumbered.
            unplaced += 1
            continue
        choices[member.reference] = role.value
        wordings.add(member.wording_key)

    agreed = await receipts.confirm(
        session, case.taxpayer_id, ACCOUNT_ROLE_QUESTION.label, sorted(wordings), by=by
    )
    settled = await account_roles.confirm(session, case_id, choices=choices, confirmed_by=by)
    return Approved(
        confirmed=len(settled),
        agreed=agreed,
        unplaced=unplaced,
        withheld=len(found.excluded),
    )
