"""What each account in a trial balance looks like it is for, read by a model.

The books cannot answer this about themselves. There is no standard chart of
accounts, the names are in whichever language the taxpayer keeps them in, and
the resemblance between a name and a role is exactly the thing that misleads:
an account called `Sales` is sometimes a clearing account, one called `Other` is
sometimes most of the turnover, one called `VAT` is sometimes withholding tax.
A keyword list over the names would work for the charts we happened to see and
mis-map every other one silently, which is the failure semantic classification
is put behind a model to avoid.

So the model reads it, and then everything it returns is checked before any of
it counts:

    the role must be one of ours    a role outside the taxonomy is dropped to
                                    UNCLASSIFIED rather than stored, and the
                                    drop is counted
    the code must be one we sent    a proposal for an account that is not on
                                    this trial balance is discarded, and that
                                    is counted too
    no number comes back            the model returns a role and a reason. It
                                    is not asked for a confidence and any it
                                    volunteers is not read
    nothing is decided here         the proposal reaches an auditor, and only
                                    what they confirm is ever analysed on

The last is the one that matters. A model wrong about an account produces one
line on a screen an auditor corrects in a second. A model allowed to decide
would put a taxpayer's liabilities into their revenue, and the figure that came
out the other end would be arithmetically perfect and about nothing.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..domain.accounts import AccountRole, catalogue, parse_role
from .agents import AccountRoleAgent
from .parsing import parse_object


@dataclass(frozen=True, slots=True)
class AccountToClassify:
    """One account, as it is put to the model."""

    code: str
    name: str
    #: The type the file's own accounting system assigned, where it carries one.
    #: Evidence, not an answer: it is the taxpayer's assertion about their own
    #: books, which is worth reading and is not an auditor's confirmation.
    stated_type: str = ""


@dataclass(frozen=True, slots=True)
class ProposedRole:
    """What one account was proposed as, and why."""

    code: str
    role: AccountRole
    reason: str


@dataclass(frozen=True, slots=True)
class RoleProposal:
    """What a whole trial balance was read as, and whether it was read at all."""

    read: bool
    proposals: tuple[ProposedRole, ...] = ()
    #: Why nothing was read. Empty when it was.
    reason: str = ""
    #: Proposals naming a role outside the taxonomy, kept as UNCLASSIFIED.
    invented: int = 0
    #: Proposals for an account code that was not on the trial balance.
    unknown_accounts: int = 0

    @staticmethod
    def unread(reason: str) -> RoleProposal:
        return RoleProposal(read=False, reason=reason)


def role_catalogue() -> str:
    """The roles the model may choose from, as the prompt lists them.

    The same text the auditor's picker is built from, so the two offer the same
    vocabulary. A model shown a different list from the screen would propose
    roles the auditor has no way to confirm.
    """
    return catalogue()


def accounts_as_text(accounts: list[AccountToClassify]) -> str:
    """The accounts as the prompt states them, one per line.

    Verbatim. The name is not translated, tidied or truncated on the way in:
    the resemblance between a name and a role is the whole of what is being
    read, and normalising it here would throw away the evidence.
    """
    lines = []
    for account in accounts:
        stated = f" | stated type: {account.stated_type}" if account.stated_type else ""
        lines.append(f"{account.code} | {account.name}{stated}")
    return "\n".join(lines)


async def read_account_roles(
    agent: AccountRoleAgent, *, case_id: str, accounts: list[AccountToClassify]
) -> RoleProposal:
    """One pass over a trial balance, with everything unusable stripped out."""
    if not accounts:
        return RoleProposal.unread("This trial balance holds no accounts to classify.")

    try:
        raw = await agent.run(
            case_id=case_id, roles=role_catalogue(), accounts=accounts_as_text(accounts)
        )
    except Exception as error:  # noqa: BLE001 - a model being unavailable is not a crash
        return RoleProposal.unread(f"The classification could not be run: {type(error).__name__}.")

    payload = parse_object(raw)
    if payload is None:
        return RoleProposal.unread("The classification did not come back in a form that could be read.")

    known = {account.code for account in accounts}
    proposals: list[ProposedRole] = []
    seen: set[str] = set()
    invented = 0
    unknown = 0

    for entry in payload.get("accounts") or []:
        if not isinstance(entry, dict):
            continue
        code = str(entry.get("code") or "").strip()
        if code not in known:
            # A proposal about an account that is not on this file. Dropped
            # rather than stored: it cannot be reviewed against anything.
            unknown += 1
            continue
        if code in seen:
            continue
        seen.add(code)

        role = parse_role(entry.get("role"))
        if role is None:
            invented += 1
            role = AccountRole.UNCLASSIFIED
        proposals.append(
            ProposedRole(code=code, role=role, reason=str(entry.get("reason") or "").strip()[:500])
        )

    return RoleProposal(
        read=True,
        proposals=tuple(proposals),
        invented=invented,
        unknown_accounts=unknown,
    )
