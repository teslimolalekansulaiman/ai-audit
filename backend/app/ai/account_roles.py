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

**What it reads.** A code and a name were all it had, and a name is often the
least informative thing about an account: `VAT` and `EBL` were left
unclassified on a case whose own documents said what both were. So each
account goes with what the trial balance states it at and moved by, on the
side the file put it; the return the taxpayer filed goes once; and under an
account go the lines elsewhere on the case that use a rare word of its name -
counted from the case in :mod:`app.investigation.elsewhere`, never from a list.

**What a reason may cite.** The figures it was given, as it was given them. A
sentence carrying any other figure is taken out of the reason before it is
stored, and the taking out is counted and said: a figure a model arrived at by
adding or subtracting two of ours is arithmetic nobody checked, and it reads
exactly like one that was quoted.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from ..domain.accounts import AccountRole, catalogue, parse_role
from ..investigation.elsewhere import Quoted
from .agents import AccountRoleAgent
from .guards import figures_in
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
    #: What the trial balance states the account at and moved by, each figure
    #: labelled and on the side the file put it - "opening 25,509,433.95 Dr".
    #: Which side an account stands on and which way it moved often settles
    #: what a name cannot.
    figures: tuple[str, ...] = ()
    #: Lines elsewhere on the case using a rare word of the code or the name.
    #: None where the account had such words and the request's budget for
    #: lines had run out, which the prompt says rather than leaving an absence
    #: that reads as "nothing else on the case mentions this".
    elsewhere: tuple[Quoted, ...] | None = ()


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
    #: Reasons from which a sentence citing a figure the model was not given
    #: was taken out.
    unsourced: int = 0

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
    """The accounts as the prompt states them, each with what goes with it.

    Verbatim. The name is not translated, tidied or truncated on the way in:
    the resemblance between a name and a role is part of what is being read,
    and normalising it here would throw away the evidence. The account's own
    line is the code, the name and any stated type, exactly as before; its
    figures and the lines elsewhere on the case follow it, indented.
    """
    lines = []
    for account in accounts:
        stated = f" | stated type: {account.stated_type}" if account.stated_type else ""
        lines.append(f"{account.code} | {account.name}{stated}")
        if account.figures:
            lines.append(f"    trial balance: {'; '.join(account.figures)}")
        if account.elsewhere is None:
            lines.append(
                "    lines elsewhere on the case were not looked up for this account: this "
                "request had already carried as many as it can"
            )
            continue
        for quoted in account.elsewhere:
            shown = len(quoted.lines)
            some = "" if shown == quoted.used_by else f"; {shown} of them"
            lines.append(
                f'    "{quoted.word}" is used by {quoted.used_by} of the case\'s {quoted.of} lines{some}:'
            )
            lines.extend(f"        {line.rendered()}" for line in quoted.lines)
    return "\n".join(lines)


def return_as_text(boxes: list[tuple[str, str, object, object]]) -> str:
    """The return as filed, one box per line, for the prompt.

    ``boxes`` is code, label, value and tax, in the form's order, each figure
    as declared and ``None`` where the return left it empty. A box with
    nothing in it is left out rather than written as zero: an empty box and a
    nil one are different statements, and this is not the place to make them
    the same.
    """
    lines = []
    for code, label, amount, tax in boxes:
        parts = []
        if amount is not None:
            parts.append(f"value {amount:,.2f}")
        if tax is not None:
            parts.append(f"VAT {tax:,.2f}")
        if parts:
            lines.append(f"Box {code} {label}: {'; '.join(parts)}")
    return "\n".join(lines) or "No VAT return is on this case."


async def read_account_roles(
    agent: AccountRoleAgent,
    *,
    case_id: str,
    accounts: list[AccountToClassify],
    declared: str = "",
) -> RoleProposal:
    """One pass over a trial balance, with everything unusable stripped out.

    ``declared`` is the return as :func:`return_as_text` writes it.
    """
    if not accounts:
        return RoleProposal.unread("This trial balance holds no accounts to classify.")

    stated = accounts_as_text(accounts)
    declared = declared or "No VAT return is on this case."
    try:
        raw = await agent.run(case_id=case_id, roles=role_catalogue(), accounts=stated, declared=declared)
    except Exception as error:  # noqa: BLE001 - a model being unavailable is not a crash
        return RoleProposal.unread(f"The classification could not be run: {type(error).__name__}.")

    payload = parse_object(raw)
    if payload is None:
        return RoleProposal.unread("The classification did not come back in a form that could be read.")

    known = {account.code for account in accounts}
    given = given_figures(stated, declared)
    proposals: list[ProposedRole] = []
    seen: set[str] = set()
    invented = 0
    unknown = 0
    unsourced = 0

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
        reason, removed = only_given_figures(str(entry.get("reason") or "").strip(), given)
        unsourced += bool(removed)
        proposals.append(ProposedRole(code=code, role=role, reason=reason[:500]))

    return RoleProposal(
        read=True,
        proposals=tuple(proposals),
        invented=invented,
        unknown_accounts=unknown,
        unsourced=unsourced,
    )


#: Where one sentence ends and the next begins: a full stop, question or
#: exclamation mark followed by a space. A decimal point is followed by a
#: digit, so a figure does not end one.
_BETWEEN_SENTENCES = re.compile(r"(?<=[.!?])\s+")

#: Said in place of what was taken out, so the auditor knows the reason they
#: are reading is not the whole of what came back.
REMOVED = "A sentence citing a figure the reading was not given was taken out of this reason."


def given_figures(*texts: str) -> frozenset[str]:
    """Every figure the request stated, in the forms a reason may write it."""
    found: set[str] = set()
    for text in texts:
        for token in figures_in(text):
            found.update({token, token.replace(",", "")})
    return frozenset(found)


def only_given_figures(reason: str, given: frozenset[str]) -> tuple[str, int]:
    """A reason with every sentence citing a figure it was not given taken out.

    A sentence and not the whole reason, because the rest of it may be exactly
    the argument an auditor needs - "the debit side only moved, and the
    return declares input tax and no output tax" survives a sentence beside it
    that computed a difference. And a sentence and not the figure alone,
    because a sentence with its figure cut out still asserts whatever the
    figure was there to establish.

    Returns the reason and how many sentences were removed.
    """
    kept: list[str] = []
    removed = 0
    for sentence in (part.strip() for part in _BETWEEN_SENTENCES.split(reason)):
        if not sentence:
            continue
        if any(token not in given and token.replace(",", "") not in given for token in figures_in(sentence)):
            removed += 1
            continue
        kept.append(sentence)
    if not removed:
        return reason, 0
    return " ".join([*kept, REMOVED]), removed
