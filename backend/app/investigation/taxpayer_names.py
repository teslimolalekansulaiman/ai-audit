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

A bank statement's account holder would be the strongest source of all, and it
is absent: nothing parses one. The statements this platform ingests are read for
their rows, and a holder name lives in an unstructured header. That is a real
limit and it is stated rather than papered over - an auditor who knows the
taxpayer trades as something else enters it, which is the same answer arrived at
by the honest route.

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
from .enums import AliasSource
from .models import TaxpayerAlias


@dataclass(frozen=True, slots=True)
class Known:
    """The names this taxpayer is established to trade under, and on what basis."""

    #: Normalised name to the row that established it.
    names: dict[str, TaxpayerAlias]

    def holds(self, name: str | None) -> bool:
        return identity.normalise(name) in self.names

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

    @property
    def evidenced(self) -> tuple[str, ...]:
        """Those a document established, rather than somebody's word.

        The taxpayer record is a document; a trade name an auditor typed is a
        judgement. A reader checking a clean result against the exclusions that
        produced it is entitled to know which, exactly as they are for the
        accounts.
        """
        return tuple(
            sorted(alias.name for alias in self.names.values() if alias.source is AliasSource.REGISTRATION)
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


__all__ = ["Known", "adopt_from_registration", "known", "remember"]
