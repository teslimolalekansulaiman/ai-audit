"""The checks this platform runs, and which provision founds each of them.

Not under a case, because a basis is not a fact about a case. Which article
founds PR-BLK-001 has the same answer whichever taxpayer is being audited, and
putting it on a case route would invite it being established per case - which is
how the platform came to cite differently on two runs over the same evidence.

Three routes and the split between them is the point:

``GET``   reads what is established. It calls no model, so a screen listing a
          hundred and thirty-two checks costs nothing to open. A check nobody
          has asked about reads as not established, which is true.
``POST``  establishes what is missing, because somebody asked. This is the
          model call, and it happens when an auditor presses something or a
          round needs it - never behind a page load.
``POST``  on one check records the auditor's own answer, which outranks the
          retrieved one and does not erase it.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi import status as http_status
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import get_session
from ..identity import Actor
from ..investigation import basis_service, basis_store, checks
from ..investigation import schemas as S
from ..observability import build_traced_llm_service

router = APIRouter(prefix="/checks", tags=["checks"])


def _out(check: checks.Check, basis: dict) -> S.CheckOut:
    return S.CheckOut(
        code=check.code,
        surface=check.surface,
        title=check.title,
        asks=check.asks,
        population=check.population,
        basis=S.CheckBasisOut.model_validate(basis),
    )


def _wanted(surface: str | None) -> list[checks.Check]:
    if not surface:
        return list(checks.catalogue())
    if surface not in basis_store.SURFACES:
        raise HTTPException(
            http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"{surface!r} is not one of {', '.join(basis_store.SURFACES)}.",
        )
    return list(checks.by_surface(surface))


@router.get("", response_model=S.ChecksView)
async def read_checks(
    surface: str | None = Query(default=None),
    session: AsyncSession = Depends(get_session),
):
    """Every check, with whatever founds it. Reads only; establishes nothing."""
    wanted = _wanted(surface)
    bases = await basis_service.read_all(session, [check.code for check in wanted])
    rows = [_out(check, bases[check.code]) for check in wanted]
    return S.ChecksView(
        checks=rows,
        established=sum(1 for row in rows if row.basis.established),
        total=len(rows),
    )


@router.get("/{code}", response_model=S.CheckOut)
async def read_check(code: str, session: AsyncSession = Depends(get_session)):
    check = checks.by_code(code)
    if check is None:
        raise HTTPException(http_status.HTTP_404_NOT_FOUND, f"No check is filed under {code!r}.")
    bases = await basis_service.read_all(session, [code])
    return _out(check, bases[code])


@router.post("/basis", response_model=S.ChecksView)
async def establish_bases(
    surface: str | None = Query(default=None),
    session: AsyncSession = Depends(get_session),
):
    """Searches the regulations for whatever has no basis yet, and records it.

    Deliberately a POST that somebody presses. It is a model call per check
    that has none, and the answer is kept against the corpus version, so this
    is expensive once and free afterwards - until a new version of the
    regulations is loaded, when the question is worth asking again.
    """
    wanted = _wanted(surface)
    llm, _ = build_traced_llm_service()
    bases = await basis_service.ensure(session, llm, [check.code for check in wanted])
    await session.commit()
    rows = [_out(check, bases[check.code]) for check in wanted]
    return S.ChecksView(
        checks=rows,
        established=sum(1 for row in rows if row.basis.established),
        total=len(rows),
    )


@router.post("/{code}/basis/override", response_model=S.CheckOut)
async def override_basis(
    code: str,
    payload: S.BasisOverrideBody,
    actor: Actor,
    session: AsyncSession = Depends(get_session),
):
    """The auditor establishing the provision themselves.

    It outranks what was retrieved and does not erase it: both stay on the row,
    so a reader can see that a person disagreed and with what. Refused where the
    check has a declared article - the schedule's own answer is not this
    screen's to overrule, and a platform that let it be would have two answers
    to a question the approved document already settles.
    """
    check = checks.by_code(code)
    if check is None:
        raise HTTPException(http_status.HTTP_404_NOT_FOUND, f"No check is filed under {code!r}.")
    if check.has_declared_basis:
        raise HTTPException(
            http_status.HTTP_409_CONFLICT,
            f"{code} already carries {', '.join(check.declared)} from {check.declared_source}. "
            "That is the approved document's answer, and it is not overruled from here.",
        )
    reason = payload.reason.strip()
    if not reason:
        # Required. An article with no account of why is the same unsourced
        # citation from a different direction.
        raise HTTPException(
            http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Establishing a basis needs a reason. It goes on the record beside the articles.",
        )
    articles = [str(item).strip() for item in payload.articles if str(item).strip()]
    if not articles:
        raise HTTPException(
            http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Name at least one article, or leave the basis unestablished - which is a real answer.",
        )

    key = await basis_service.key_for(session, period_start=None, period_end=None)
    row = await basis_store.override(session, code, key, articles=articles, reason=reason, by=actor)
    if row is None:
        # Nothing to disagree with yet. Refused rather than quietly creating a
        # row, because an override is a judgement about what retrieval found and
        # there is no retrieval here to judge.
        raise HTTPException(
            http_status.HTTP_409_CONFLICT,
            f"Nothing has been established for {code} against the loaded regulations yet, so "
            "there is no basis to overrule. Establish one first.",
        )
    await session.commit()
    return _out(check, basis_store.read(row, code))
