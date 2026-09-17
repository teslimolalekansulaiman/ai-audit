"""Which bank accounts are the taxpayer's, and what rests on knowing.

One comparison on this platform turns entirely on this question. A credit
described as a transfer from account 800008 is excluded from the bank-against-
sales work only if 800008 is the taxpayer's own account - and the description
saying so is the taxpayer's own word, written by the party under audit. Without
a list of their accounts, anyone could drop a deposit out of the test by typing
"internal transfer" beside it, and it would leave the population with a tidy,
plausible reason that nobody could check.

With the list, the same information flips:

    on the list       an evidenced exclusion, and the auditor can see why
    not on the list   a description claiming internal that nothing supports.
                      A question, not a quiet exclusion - and sometimes the
                      more interesting half of the two

Nothing here parses an account number out of arbitrary text. References are
compared as text after the separators are taken out, which is format-neutral:
an IBAN's structure is a standard and an internal account number is not, and a
platform that assumed either would be assuming a banking system. Where a
reference has to be *found* in a narrative, the classification reports it and
this module checks it against the set - reading is the model's, membership is
Python's.

Held at taxpayer level for the same reason the chart of accounts is: an account
belongs to the business rather than to a case, and the next period asks the
same question about the same accounts.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .enums import AccountSource, DatasetKind
from .models import Dataset, TaxpayerBankAccount

#: Everything that separates the parts of an account reference somewhere in the
#: world. Taken out before comparing, so "SA03 8000 0000 6080 1016 7519" and
#: "SA0380000000608010167519" are the same account - which they are.
_SEPARATORS = re.compile(r"[^0-9A-Za-z]+")


def normalise(reference: str | None) -> str:
    """One account reference, in the form two of them are compared in."""
    return _SEPARATORS.sub("", reference or "").upper()


@dataclass(frozen=True, slots=True)
class Known:
    """The accounts this taxpayer is established to hold, and on what basis."""

    #: Normalised reference to the account as it was recorded.
    accounts: dict[str, TaxpayerBankAccount]

    def holds(self, reference: str | None) -> bool:
        return normalise(reference) in self.accounts

    def basis(self, reference: str | None) -> AccountSource | None:
        found = self.accounts.get(normalise(reference))
        return found.source if found is not None else None

    def unknown(self, references: Iterable[str | None]) -> tuple[str, ...]:
        """Those of the references given that nobody has established.

        Ordered by first appearance and de-duplicated, because the question
        this produces names the accounts once each. Blank references are not
        unknown accounts - they are lines that named no account at all, and
        saying otherwise would ask the taxpayer about nothing.
        """
        found: dict[str, str] = {}
        for reference in references:
            key = normalise(reference)
            if key and key not in self.accounts and key not in found:
                found[key] = (reference or "").strip()
        return tuple(found.values())

    @property
    def evidenced(self) -> tuple[str, ...]:
        """Those a statement on some case actually established.

        Kept apart from the rest because an exclusion resting on a statement
        and one resting on somebody's word are different evidence for the same
        fact, and a reader checking a clean result against the exclusions that
        produced it is entitled to know which.
        """
        return tuple(
            sorted(
                account.reference
                for account in self.accounts.values()
                if account.source is AccountSource.STATEMENT
            )
        )


async def known(session: AsyncSession, taxpayer_id: uuid.UUID) -> Known:
    """Every account established for this taxpayer, however it was established."""
    rows = (
        (
            await session.execute(
                select(TaxpayerBankAccount).where(TaxpayerBankAccount.taxpayer_id == taxpayer_id)
            )
        )
        .scalars()
        .all()
    )
    return Known({row.normalised: row for row in rows})


async def remember(
    session: AsyncSession,
    taxpayer_id: uuid.UUID,
    reference: str,
    *,
    source: AccountSource,
    by: str = "",
    label: str = "",
) -> TaxpayerBankAccount | None:
    """Records an account as the taxpayer's. Returns nothing if already held.

    A second claim never overwrites the first. An account established from a
    statement is the stronger evidence and must not be quietly downgraded when
    somebody later types it in; and an account an auditor accepted is a
    decision they made, which a later upload does not get to revise on their
    behalf. Either change is the auditor's to make deliberately.
    """
    key = normalise(reference)
    if not key:
        return None
    held = await session.scalar(
        select(TaxpayerBankAccount).where(
            TaxpayerBankAccount.taxpayer_id == taxpayer_id,
            TaxpayerBankAccount.normalised == key,
        )
    )
    if held is not None:
        return None
    record = TaxpayerBankAccount(
        taxpayer_id=taxpayer_id,
        reference=reference.strip(),
        normalised=key,
        label=label,
        source=source,
        confirmed_by=by,
    )
    session.add(record)
    await session.flush()
    return record


async def declared_by_statements(session: AsyncSession, case_id: uuid.UUID) -> tuple[str, ...]:
    """The accounts this case's bank statements say they are for.

    Absent on most of them, and absent is reported rather than guessed: a case
    whose statements name no account between them cannot say whether it holds
    every account the taxpayer has or one of four, and that limit belongs on
    the screen rather than behind an assumption.
    """
    rows = (
        (
            await session.execute(
                select(Dataset.account_reference).where(
                    Dataset.case_id == case_id,
                    Dataset.kind == DatasetKind.BANK_STATEMENT,
                    Dataset.is_current.is_(True),
                )
            )
        )
        .scalars()
        .all()
    )
    return tuple(reference for reference in rows if (reference or "").strip())


async def adopt_from_statements(
    session: AsyncSession, case_id: uuid.UUID, taxpayer_id: uuid.UUID
) -> tuple[str, ...]:
    """Remembers every account this case's statements declare. Returns the new ones.

    A statement attached to the case is evidence the account is the taxpayer's
    that needs no further confirmation: the auditor obtained it under the
    audit, and it is theirs by the fact of holding it.
    """
    added: list[str] = []
    for reference in await declared_by_statements(session, case_id):
        record = await remember(session, taxpayer_id, reference, source=AccountSource.STATEMENT)
        if record is not None:
            added.append(record.reference)
    return tuple(added)


def references_in(verdicts: Sequence[object]) -> tuple[str, ...]:
    """Account references a classification reported, in the order it found them.

    The reading is the model's - it says a line names an account, and which -
    and every use of the answer is Python's. That split is what keeps this
    free of a pattern for "an account number", which would be a pattern for
    one banking system's account numbers.
    """
    found: list[str] = []
    for verdict in verdicts:
        reference = getattr(verdict, "account_reference", "") or ""
        if reference.strip():
            found.append(reference.strip())
    return tuple(found)
