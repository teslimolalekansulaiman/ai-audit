"""Reading and writing which provision founds a check.

:mod:`app.investigation.basis` establishes the answer and touches no session;
this is the half that knows where it is kept. Split for the reason the grouping
and its queries are split: the judgement is worth testing without a database,
and the queries are worth changing without anything having to re-derive what a
basis is.

**Keyed on the check and the corpus versions, never on the case.** Which article
founds PR-BLK-001 does not depend on whose books are being audited. Establishing
it per round is what let two rounds over identical evidence cite differently, and
it would put a model call per check inside every round.

**Established once, read back after.** A check whose basis is already on file
against these versions is not asked about again. On a second round that is the
whole population, and the pass costs nothing - which is what lets it run inside
a round rather than behind a button somebody has to know to press.

**A "no" is stored like a "yes".** A check the regulations do not found gets a
row saying so. A table holding only the successes would make "nothing founds
this" and "nobody has looked" the same absence, which is the distinction the
whole engine is built to keep.
"""

from __future__ import annotations

import hashlib
import uuid
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .basis import Basis, Verdict, unestablished
from .models import CheckBasis

#: What a check belongs to, for a screen that wants only its own.
VALIDATION = "VALIDATION"
RECONCILIATION = "RECONCILIATION"
INVESTIGATION = "INVESTIGATION"
READINGS = "READINGS"
SURFACES = (VALIDATION, RECONCILIATION, INVESTIGATION, READINGS)


def version_key(version_ids: Sequence[uuid.UUID] | Sequence[str]) -> str:
    """A stable name for the corpus the answer was reached against.

    A digest rather than the list, because the list is long and the column is
    an index. Sorted first, so the same versions resolved in a different order
    are the same key rather than two.

    Empty where no version resolved, which is its own key: a basis established
    with no corpus is not a basis established against one, and the two must not
    share a row.
    """
    names = sorted(str(item) for item in version_ids)
    if not names:
        return "no-corpus"
    return hashlib.sha256("|".join(names).encode("utf-8")).hexdigest()[:32]


async def held(
    session: AsyncSession, key: str, *, codes: Iterable[str] | None = None
) -> dict[str, CheckBasis]:
    """Every basis already established against this corpus, by check code."""
    query = select(CheckBasis).where(CheckBasis.version_key == key)
    if codes is not None:
        wanted = list(codes)
        if not wanted:
            return {}
        query = query.where(CheckBasis.code.in_(wanted))
    rows = (await session.execute(query)).scalars().all()
    return {row.code: row for row in rows}


async def remember(session: AsyncSession, found: Basis, *, surface: str, key: str) -> CheckBasis:
    """Stores what was established, replacing any earlier answer for this corpus.

    Replaced rather than appended: one corpus, one answer per check. A second
    row would be a second basis, and a screen would have to pick.
    """
    row = await session.scalar(
        select(CheckBasis).where(CheckBasis.code == found.subject, CheckBasis.version_key == key)
    )
    if row is None:
        row = CheckBasis(code=found.subject, version_key=key)
        session.add(row)
    row.surface = surface
    row.verdict = found.verdict.value
    row.detail = found.as_dict()
    row.model = found.model
    row.prompt_version = found.prompt_version
    row.established_at = datetime.now(UTC)
    await session.flush()
    return row


async def override(
    session: AsyncSession,
    code: str,
    key: str,
    *,
    articles: Sequence[str],
    reason: str,
    by: str,
) -> CheckBasis | None:
    """The auditor's own answer about which provision founds a check.

    It outranks the retrieved one and does not erase it: both stay on the row so
    a reader can see that a person disagreed with what was retrieved, and what
    they said instead. Returns nothing where no basis has been established for
    this check, because there would be nothing to disagree with yet.
    """
    row = await session.scalar(
        select(CheckBasis).where(CheckBasis.code == code, CheckBasis.version_key == key)
    )
    if row is None:
        return None
    row.overridden_articles = [str(item).strip() for item in articles if str(item).strip()]
    row.overridden_reason = reason
    row.overridden_by = by
    row.overridden_at = datetime.now(UTC)
    await session.flush()
    return row


def read(row: CheckBasis | None, code: str) -> dict:
    """One basis in the shape every screen reads it, whatever produced it.

    Three states and they are not two: established by retrieval and read against
    the check, established by an auditor who overruled it, and not established -
    which itself carries the reason, because "the regulations do not found this"
    and "nobody has looked" are different things to do next.
    """
    if row is None:
        return {
            **unestablished(code, Verdict.NOT_FOUND).as_dict(),
            "reason": (
                "No provision has been established for this check yet. It has not been looked "
                "for, which is not the same as having looked and found none."
            ),
            "source": "NOT_ESTABLISHED",
            "established": False,
        }
    detail = dict(row.detail or {})
    if row.overridden_articles:
        # The auditor's answer, and the retrieved one kept beside it. A screen
        # that showed only the override would hide that something disagreed;
        # one that showed only the retrieval would ignore a decision somebody
        # signed.
        return {
            **detail,
            "subject": row.code,
            "verdict": Verdict.FOUNDS.value,
            "established": True,
            "articles": list(row.overridden_articles),
            "sentence": ", ".join(row.overridden_articles),
            "reason": row.overridden_reason,
            "source": "AUDITOR",
            "overridden_by": row.overridden_by,
            "overridden_at": row.overridden_at.isoformat() if row.overridden_at else "",
            "retrieved": {
                "articles": detail.get("articles", []),
                "verdict": detail.get("verdict", ""),
                "reason": detail.get("reason", ""),
            },
        }
    return {**detail, "subject": row.code, "source": "RETRIEVED"}


__all__ = [
    "INVESTIGATION",
    "READINGS",
    "RECONCILIATION",
    "SURFACES",
    "VALIDATION",
    "held",
    "override",
    "read",
    "remember",
    "version_key",
]
