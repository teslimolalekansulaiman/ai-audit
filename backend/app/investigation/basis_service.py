"""Establishing the bases a round needs, and no more.

The orchestration between :mod:`app.investigation.basis`, which judges, and
:mod:`app.investigation.basis_store`, which remembers. Kept apart from both
because it is the only part that knows about a round.

**It costs nothing on the second run.** A check whose basis is already on file
against this corpus is not asked about again, so the first round pays for the
checks it raised and every round after it pays for nothing - which is what lets
this happen inside a round rather than behind a button. A new corpus version
resolves to a new key and the answers are established against it; the old ones
stay, because a finding raised last year was founded on the law as it stood.

**A declared article is not re-derived.** Where the schedule or the
reconciliation catalogue already records the provision, that is the answer and
retrieval is not asked for a second opinion. Retrieval's job against those is to
be measured - see :mod:`app.investigation.basis_eval` - not to compete.

**Nothing here raises.** A corpus that is not loaded, a model that cannot be
reached, a retrieval that fails: each produces a basis that says so. A round must
not fail because the regulations could not be searched, and a finding with no
established basis is a normal state of the platform rather than an error.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Sequence
from datetime import date

from sqlalchemy.ext.asyncio import AsyncSession

from ..llm.config import get_llm_settings
from ..llm.service import LLMService
from ..rag import indexing, versioning
from . import basis, basis_store, checks

logger = logging.getLogger(__name__)

#: How many bases may be established at once.
#:
#: Four, and the arithmetic is inherited rather than chosen. Establishing a
#: basis retrieves, and a retrieval cannot share the round's session: an
#: ``AsyncSession`` serves one operation at a time and overlapping reads would
#: interleave on a single cursor. So each takes its own, and the trace sink
#: opens one more alongside it to write the embedding's trace. That is 1 + n + n
#: against SQLAlchemy's default ceiling of fifteen, so eight would ask for
#: seventeen - before the hypotheses land, and they land together.
#:
#: Raising this means raising the pool with it, not just the semaphore.
CONCURRENCY = 4


async def key_for(session: AsyncSession, *, period_start: date | None, period_end: date | None) -> str:
    """Which corpus the answers will be established against."""
    try:
        resolution = await versioning.resolve(
            session, period_start=period_start, period_end=period_end, document_codes=()
        )
    except Exception:  # noqa: BLE001 - an unresolvable corpus is a state, not a fault
        return basis_store.version_key([])
    return basis_store.version_key(resolution.version_ids)


async def read_all(
    session: AsyncSession,
    codes: Sequence[str] | None = None,
    *,
    period_start: date | None = None,
    period_end: date | None = None,
) -> dict[str, dict]:
    """What is already established, and nothing more.

    The read path, and it is separate from :func:`ensure` on purpose. A screen
    listing a hundred and thirty-two checks must not establish a hundred and
    thirty-two bases because somebody opened it: that is a model call per check
    behind a page load, charged to whoever happened to look first. A check
    nobody has asked about reads as not established, which is true and is what
    the screen should say.

    Establishing is something a round does, or something an auditor asks for.
    """
    wanted = list(dict.fromkeys(codes)) if codes is not None else [c.code for c in checks.catalogue()]
    if not wanted:
        return {}
    key = await key_for(session, period_start=period_start, period_end=period_end)
    held = await basis_store.held(session, key, codes=wanted)
    found: dict[str, dict] = {}
    for code in wanted:
        check = checks.by_code(code)
        if check is not None and check.has_declared_basis:
            found[code] = _declared(check)
            continue
        found[code] = basis_store.read(held.get(code), code)
    return found


async def ensure(
    session: AsyncSession,
    llm: LLMService,
    codes: Sequence[str],
    *,
    period_start: date | None = None,
    period_end: date | None = None,
    case_reference: str | None = None,
) -> dict[str, dict]:
    """The basis for each of these checks, establishing whatever is not on file.

    Returns one entry per code, always. A code this platform does not know gets
    an unestablished basis rather than being dropped, because a screen asking
    about it is a screen that will otherwise show nothing and say nothing.

    **And it does not raise, which is this module's first promise.** The promise
    was made in the docstring at the top and kept only inside `establish` - a
    model that could not be reached produced a basis saying so, and anything
    that went wrong in the orchestration around it went up through
    `enrich_round`, through the round route, and onto the auditor's screen as a
    defect dialog over a round that had already done its work. The regulatory
    layer is strictly additive; a round must not die for it.

    So the whole body is guarded, and a failure comes back as every code
    unestablished with the reason. That is a state the screens already draw and
    already distinguish from an answer - "nothing was established" is visible,
    which is what separates it from the silent pass rule 2 exists to prevent.
    """
    try:
        return await _ensure(
            session,
            llm,
            codes,
            period_start=period_start,
            period_end=period_end,
            case_reference=case_reference,
        )
    except Exception as failure:  # noqa: BLE001 - see the docstring above
        # The whole trace, because this is a defect rather than a state: the
        # states below are returned, not raised, and anything reaching here is
        # something to fix.
        logger.exception("basis_ensure_failed failure=%s", type(failure).__name__)
        return {
            code: {
                **basis.unestablished(
                    code,
                    basis.Verdict.NO_MODEL,
                    note=f"Establishing the bases for this round failed with {type(failure).__name__}.",
                ).as_dict(),
                "source": "RETRIEVED",
            }
            for code in dict.fromkeys(codes)
        }


async def _ensure(
    session: AsyncSession,
    llm: LLMService,
    codes: Sequence[str],
    *,
    period_start: date | None = None,
    period_end: date | None = None,
    case_reference: str | None = None,
) -> dict[str, dict]:
    """The work. See :func:`ensure`, which is this and a promise not to raise."""
    import asyncio

    from ..db import SessionLocal

    wanted = list(dict.fromkeys(codes))
    if not wanted:
        return {}

    key = await key_for(session, period_start=period_start, period_end=period_end)
    held = await basis_store.held(session, key, codes=wanted)
    found: dict[str, dict] = {}
    outstanding: list[checks.Check] = []

    for code in wanted:
        check = checks.by_code(code)
        if check is None:
            found[code] = basis_store.read(None, code)
            continue
        if check.has_declared_basis:
            # Written down already, and by somebody who could be asked why.
            # Retrieval is not consulted: an article recorded in the approved
            # schedule does not become better for having a vector agree with it.
            found[code] = _declared(check)
            continue
        row = held.get(code)
        if row is not None and not _kept_nothing_it_read(row):
            found[code] = basis_store.read(row, code)
            continue
        outstanding.append(check)

    if not outstanding:
        return found

    if not (await indexing.corpus_summary(session)).get("retrievable_chunks"):
        for check in outstanding:
            found[check.code] = basis.unestablished(check.code, basis.Verdict.NO_CORPUS).as_dict()
            found[check.code]["source"] = "RETRIEVED"
        return found

    gate = asyncio.Semaphore(get_llm_settings().at_most(CONCURRENCY))

    async def establish(check: checks.Check) -> tuple[str, basis.Basis]:
        async with gate:
            try:
                # Its own session, for the reason the constant above gives.
                # Read-only: what is established is written afterwards, on the
                # caller's session and one at a time, so the round stays one
                # transaction and nothing interleaves on it.
                async with SessionLocal() as reading:
                    return check.code, await basis.establish(
                        reading,
                        llm,
                        check.subject,
                        period_start=period_start,
                        period_end=period_end,
                        case_reference=case_reference,
                    )
            except Exception as failure:  # noqa: BLE001 - see the module docstring
                logger.warning("basis_unestablished code=%s failure=%s", check.code, type(failure).__name__)
                return check.code, basis.unestablished(
                    check.code,
                    basis.Verdict.NO_MODEL,
                    note=f"Establishing it failed with {type(failure).__name__}.",
                )

    settled = dict(await asyncio.gather(*(establish(check) for check in outstanding)))
    for check in outstanding:
        answer = settled[check.code]
        await basis_store.remember(session, answer, surface=check.surface, key=key)
        found[check.code] = {**answer.as_dict(), "source": "RETRIEVED"}
    return found


def _kept_nothing_it_read(row) -> bool:
    """A basis read against passages it did not keep, from before it kept them.

    Bases used to keep only what founds a check, so where nothing did, the
    passages the search returned - the one thing an auditor could read for
    themselves - were dropped, and the issue showed no article and no reason.
    Such an answer is established once more to keep them. An answer that
    already carries them, one that founds the check, and one where nothing was
    retrieved are left as they are: the second costs nothing is a promise.
    """
    detail = row.detail or {}
    if "retrieved_provisions" in detail:
        return False
    return row.verdict in (basis.Verdict.UNRELATED.value, basis.Verdict.NO_MODEL.value)


def _declared(check: checks.Check) -> dict:
    """A basis somebody wrote down, in the shape a retrieved one comes back in.

    One shape for both, so a screen never has to ask which kind it is holding -
    and ``source`` says which it is, because where the answer came from is
    exactly what a reader needs to judge it.
    """
    return {
        "subject": check.code,
        "verdict": basis.Verdict.FOUNDS.value,
        "established": True,
        "sentence": ", ".join(check.declared),
        "articles": list(check.declared),
        "requirement": "",
        "reason": (
            f"Recorded against this check in {check.declared_source}. It was not retrieved and "
            "is not a judgement this platform made."
        ),
        "retrieval_confidence": "NONE",
        "confidence_basis": "",
        "provisions": [],
        "rejected_citations": [],
        "notes": list(check.notes),
        "model": "",
        "prompt_version": "",
        "instrument": check.instrument,
        "source": "DECLARED",
    }


async def for_case(
    session: AsyncSession,
    llm: LLMService,
    case_id: uuid.UUID,
    codes: Sequence[str],
) -> dict[str, dict]:
    """The same, with the period read off the case."""
    from ..models import AuditCase
    from . import regulatory as reg

    period_start, period_end = await reg.period_for(session, case_id)
    case = await session.get(AuditCase, case_id)
    return await ensure(
        session,
        llm,
        codes,
        period_start=period_start,
        period_end=period_end,
        case_reference=str(case.case_number) if case is not None else None,
    )


__all__ = ["CONCURRENCY", "ensure", "for_case", "key_for", "read_all"]
