"""Which names are the taxpayer's, and what rests on knowing.

The companion to :mod:`app.investigation.bank_accounts`, and it exists because
that module answers only half of one question. A credit described as a transfer
from account 800008 is excluded from the bank-against-sales work only if 800008
is the taxpayer's own account, and the accounts list settles that. A credit
described as "TRANSFER TO ABC TRADING CO" names no account at all, so nothing
could check it - and the deposit left the comparison on the strength of the word
"transfer", which is the taxpayer's own word about the taxpayer's own money.

With the names, the same information flips exactly as it does for accounts:

    on the list       an evidenced exclusion, and the auditor can see why
    not on the list   a description claiming internal that nothing supports.
                      A question, not a quiet exclusion - and often the more
                      interesting half of the two

Two sources, and they are not equal evidence. The taxpayer record is the name the
case was opened under. A trade name an auditor entered - or a close name they
confirmed is the same entity - is a judgement they made, and is marked as one so
a reader checking a clean result can tell which exclusions rest on a document and
which rest on somebody's word.

A bank statement's account holder is the strongest source of all - it is the
bank's own record of whose account it is - and for a long time it was absent,
because nothing parsed one. The statements this platform ingests were read for
their rows, and a holder name lives in the block above them, which the table
reader scored past as decoration. :mod:`app.ingest.preamble` reads it now, and
what it costs when a header is written in words that module does not list is
visible rather than silent.

That changed one sentence an auditor reads, and no verdicts. "The line names
ABC, and nothing establishes that it is the taxpayer" is true and nearly
useless. "The line names ABC; this statement is in the name of AAAA" is the same
verdict with the evidence in it, and the deposit stays in the comparison either
way.

Nothing here transliterates, and nothing matches approximately.
:mod:`app.domain.identity` explains why: a threshold that quietly accepted "ABC
Trading" as "ABC Trading Est." would take money out of a test on a similarity
score, which is the keyword defect one layer up. A close name is offered to the
auditor as a candidate and confirmed by them, which turns it into a row here.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..domain import identity
from .enums import AliasSource, DatasetKind
from .models import Dataset, TaxpayerAlias


@dataclass(frozen=True, slots=True)
class Known:
    """The names this taxpayer is established to trade under, and on what basis."""

    #: Normalised name to the row that established it.
    names: dict[str, TaxpayerAlias]

    def holds(self, name: str | None) -> bool:
        return identity.normalise(name) in self.names

    @property
    def on_a_statement(self) -> tuple[str, ...]:
        """The names a bank statement the case holds prints as its account holder.

        Separated from the rest because it answers a different question. The
        others say whether a party is the taxpayer; this says who the account
        belongs to, which is what lets a line naming somebody else be described
        as naming somebody else rather than as naming nobody known.

        "The line names ABC, and nothing establishes that it is the taxpayer" is
        true and nearly useless. "The line names ABC; this statement is in the
        name of AAAA" is the same verdict with the evidence in it, and an
        auditor can act on the second.
        """
        return tuple(row.name for row in self.names.values() if row.source is AliasSource.STATEMENT)

    def basis(self, name: str | None) -> AliasSource | None:
        found = self.names.get(identity.normalise(name))
        return found.source if found is not None else None

    def unknown(self, names: Iterable[str | None]) -> tuple[str, ...]:
        """Those of the names given that nobody has established.

        De-duplicated and in first-appearance order, because the question this
        produces names each one once. A blank name is not an unknown party - it
        is a line that named nobody - and asking the taxpayer about nothing is
        worse than not asking.
        """
        found: dict[str, str] = {}
        for name in names:
            key = identity.normalise(name)
            if key and key not in self.names and key not in found:
                found[key] = (name or "").strip()
        return tuple(found.values())

    def resembling(self, name: str | None) -> tuple[TaxpayerAlias, identity.Resemblance] | None:
        """The known name this one is close to, where one is close.

        A candidate and never a conclusion. It exists so a screen can ask "is
        ABC Trading Est. the same entity as ABC Trading Co.?" rather than
        leaving the auditor to notice; answering it is theirs, and the answer
        arrives here as a row.
        """
        best: tuple[TaxpayerAlias, identity.Resemblance] | None = None
        for held in self.names.values():
            found = identity.resembles(name, held.name)
            if not found.close:
                continue
            if best is None or found.ratio > best[1].ratio:
                best = (held, found)
        return best

    #: The sources that are a document rather than somebody's judgement.
    #:
    #: Named rather than written inline because a source added later defaults
    #: to the wrong side of this line in silence. A statement holder arrived
    #: exactly that way: the strongest evidence of the three, and until it was
    #: listed here it read as an auditor's word.
    _FROM_A_DOCUMENT = frozenset({AliasSource.REGISTRATION, AliasSource.STATEMENT})

    @property
    def evidenced(self) -> tuple[str, ...]:
        """Those a document established, rather than somebody's word.

        The taxpayer record is a document and so is a bank statement's own
        header; a trade name an auditor typed is a judgement. A reader checking
        a clean result against the exclusions that produced it is entitled to
        know which, exactly as they are for the accounts.
        """
        return tuple(
            sorted(alias.name for alias in self.names.values() if alias.source in self._FROM_A_DOCUMENT)
        )


async def known(session: AsyncSession, taxpayer_id: uuid.UUID) -> Known:
    """Every name established for this taxpayer, however it was established."""
    rows = (
        (await session.execute(select(TaxpayerAlias).where(TaxpayerAlias.taxpayer_id == taxpayer_id)))
        .scalars()
        .all()
    )
    return Known({row.normalised: row for row in rows})


async def remember(
    session: AsyncSession,
    taxpayer_id: uuid.UUID,
    name: str,
    *,
    source: AliasSource,
    by: str = "",
) -> TaxpayerAlias | None:
    """Records a name as the taxpayer's. Returns nothing if already held.

    A second claim never overwrites the first, for the reason the accounts have:
    a name established from a bank statement is the stronger evidence and must
    not be quietly downgraded when somebody later types it in, and a name an
    auditor accepted is a decision a later upload does not get to revise on
    their behalf.

    A name with nothing identifying left after normalisation is refused. "شركة"
    and "LLC" name no party, and a row for one would match every company at
    once - which would empty the comparison rather than narrow it.
    """
    key = identity.normalise(name)
    if not key:
        return None
    held = await session.scalar(
        select(TaxpayerAlias).where(
            TaxpayerAlias.taxpayer_id == taxpayer_id,
            TaxpayerAlias.normalised == key,
        )
    )
    if held is not None:
        return None
    record = TaxpayerAlias(
        taxpayer_id=taxpayer_id,
        name=name.strip(),
        normalised=key,
        source=source,
        confirmed_by=by,
    )
    session.add(record)
    await session.flush()
    return record


async def adopt_from_registration(session: AsyncSession, taxpayer_id: uuid.UUID) -> tuple[str, ...]:
    """Remembers the name the case was opened under. Returns it if it was new.

    The one name this platform can establish without asking anybody. Idempotent,
    so a round may run it every time, and it never overwrites: a name an auditor
    accepted is a decision a later run does not get to revise on their behalf.
    """
    from ..models import Taxpayer

    taxpayer = await session.get(Taxpayer, taxpayer_id)
    if taxpayer is None or not (taxpayer.name or "").strip():
        return ()
    record = await remember(session, taxpayer_id, taxpayer.name, source=AliasSource.REGISTRATION)
    return (record.name,) if record is not None else ()


async def held_by_statements(session: AsyncSession, case_id: uuid.UUID) -> tuple[str, ...]:
    """The holders this case's bank statements print above their own tables.

    Absent on an export that states no holder, and absent is reported rather
    than guessed - :mod:`app.ingest.preamble` says why a label it does not
    recognise comes back unread instead of being matched approximately.

    In first-appearance order over the current datasets, which is the order the
    auditor attached them in.
    """
    rows = (
        (
            await session.execute(
                select(Dataset.statement_holder)
                .where(
                    Dataset.case_id == case_id,
                    Dataset.kind == DatasetKind.BANK_STATEMENT,
                    Dataset.is_current.is_(True),
                )
                .order_by(Dataset.created_at)
            )
        )
        .scalars()
        .all()
    )
    return tuple(holder for holder in rows if (holder or "").strip())


async def adopt_from_statements(
    session: AsyncSession, case_id: uuid.UUID, taxpayer_id: uuid.UUID
) -> tuple[str, ...]:
    """Remembers every holder this case's statements name. Returns the new ones.

    The companion to :func:`app.investigation.bank_accounts.adopt_from_statements`
    and the same argument: a statement the auditor obtained under the audit is
    evidence about the taxpayer that needs no further confirmation, because it
    is theirs by the fact of holding it. What this adds is the other half of
    rule 22's comparison - the accounts list answers a line that names an
    account, and until now nothing answered a line that names a company.

    Run on every round rather than written at ingest, for the reason the
    accounts have: it is idempotent, so a statement attached before this
    platform could read a header is adopted the next time a round looks, with
    no backfill. And it never overwrites, so an auditor who typed a trade name
    keeps their own row.
    """
    added: list[str] = []
    for holder in await held_by_statements(session, case_id):
        record = await remember(session, taxpayer_id, holder, source=AliasSource.STATEMENT)
        if record is not None:
            added.append(record.name)
    return tuple(added)


__all__ = [
    "Known",
    "adopt_from_registration",
    "adopt_from_statements",
    "held_by_statements",
    "known",
    "remember",
]
