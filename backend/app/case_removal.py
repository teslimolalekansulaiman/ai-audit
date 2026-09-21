"""Deleting an audit case, and saying first what that would take with it.

A platform that opens cases and never closes one accumulates them. Test cases,
abandoned cases, a case opened against the wrong taxpayer: all of them stay on
the caseload screen for ever, and until now the only way to remove one was to
reach into the database. That is a gap in the product rather than a policy -
nothing in the audit workflow says a case is permanent, and nothing in it
offered a way to end one either.

What makes it delicate is that a case is not a row. It is the file: the
documents the taxpayer sent, the rounds that read them, the issues those rounds
raised, the findings an auditor wrote, and the letters that actually went out.
Deleting the case deletes all of it and none of it can be reconstructed
afterwards. So the deletion has two halves and the first half is the point.
:func:`what_would_go` counts what is attached *before* anything is removed, and
the screen asking for confirmation says those numbers back. An auditor who
deletes a case here does it knowing what was on it.

Two things this deliberately does not do.

**It does not delete the taxpayer.** The schema already settled that:
``audit_cases.taxpayer_id`` is ``ON DELETE RESTRICT``, which is the database
saying the taxpayer registry outlives any one case against them. A taxpayer with
no open case is a taxpayer, not an orphan - and the account roles and column
mappings remembered at taxpayer level are what their *next* case reads.

**It does not decide whether deleting is appropriate.** A case that has written
to the taxpayer is on the record with somebody outside this system, and deleting
it destroys the only account of what was asked. That is worth knowing, so it is
counted on its own as :attr:`Removal.letters_sent` - but it is not a gate. The
auditor is the one who knows whether a letter went to a real taxpayer or to a
test address, and a rule here guessing at that would block the tidying this
exists for.
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from .investigation.models import AuditFlag, Correspondence, Finding, InvestigationRound
from .models import AuditCase, CaseDocument


@dataclass(frozen=True, slots=True)
class Removal:
    """What one case has on it, counted before it is deleted.

    Five numbers rather than a row count per table. They are the five an auditor
    recognises from the screens they have been working on, and a confirmation
    listing twenty-six tables would be read as a technical warning rather than
    as a description of their own case.
    """

    case_number: str
    taxpayer: str
    #: Files the taxpayer sent, or the auditor uploaded on their behalf.
    documents: int
    #: Investigation rounds run, and with them every rule result they produced.
    rounds: int
    #: Issues the rounds raised, decided or not.
    issues: int
    #: Findings an auditor wrote up.
    findings: int
    #: Letters that actually went out. Drafts are not counted here: a draft is
    #: the platform's, and a sent letter is a fact about the taxpayer's world.
    letters_sent: int

    @property
    def untouched(self) -> bool:
        """Whether the case is a shell - opened, and nothing done on it since.

        The status trail is not counted: every case carries an opening event, so
        a case with nothing but that has still had nothing done to it.
        """
        return not any((self.documents, self.rounds, self.issues, self.findings, self.letters_sent))


async def _count(session: AsyncSession, model: type, case_id, *conditions) -> int:
    total = await session.scalar(
        select(func.count()).select_from(model).where(model.case_id == case_id, *conditions)
    )
    return int(total or 0)


async def what_would_go(session: AsyncSession, case: AuditCase) -> Removal:
    """Counts what is attached to ``case``, changing nothing."""
    return Removal(
        case_number=case.case_number,
        taxpayer=case.taxpayer.name,
        documents=await _count(session, CaseDocument, case.id),
        rounds=await _count(session, InvestigationRound, case.id),
        issues=await _count(session, AuditFlag, case.id),
        findings=await _count(session, Finding, case.id),
        letters_sent=await _count(session, Correspondence, case.id, Correspondence.sent_at.is_not(None)),
    )


async def delete_case(session: AsyncSession, case: AuditCase) -> Removal:
    """Removes the case and everything hanging off it, and reports what went."""
    removal = await what_would_go(session, case)

    # The rounds go first, and the order is not cosmetic. `round_inputs` pins
    # the exact dataset version a round analysed and references `datasets` with
    # ON DELETE RESTRICT, which exists to stop a dataset being deleted out from
    # under a round that reported on it. Deleting the case cascades into both
    # tables, and Postgres checks a RESTRICT immediately rather than at the end
    # of the statement - so whether the delete succeeded would otherwise depend
    # on which of the two cascades the server happened to run first. Taking the
    # rounds out takes their inputs with them and releases the pin, which makes
    # the outcome the same every time instead of the same most of the time.
    await session.execute(delete(InvestigationRound).where(InvestigationRound.case_id == case.id))
    await session.execute(delete(AuditCase).where(AuditCase.id == case.id))

    # The row is gone; the instance must not linger in the identity map, or the
    # next flush tries to write an object the database no longer has.
    session.expunge(case)
    await session.flush()
    return removal
