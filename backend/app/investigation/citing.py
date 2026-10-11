"""What to cite for a check, in the words a letter or a finding uses.

A rule number and a check code are the platform's names for its own work. "Rule
15" is a line in the audit's working schedule and "PR-BLK-001" a key in its
registry, and neither means anything to a taxpayer or belongs in a finding: what
a finding rests on, and what a letter points the taxpayer to, is the article of
the law. So wherever the platform writes about a check for somebody outside it,
the check is named by the provision it rests on - and where none is recorded, by
nothing at all.

**Recorded, never chosen here.** An article reaches a citation from one of the
places the platform already keeps one: the rule schedule's own column, a
reconciliation's catalogue, a basis an auditor set, or a provision a round read
and established as founding the check - the same answer the issue panel shows in
its title. Nothing here searches the corpus or asks a model, and a check with no
recorded basis is cited as nothing, which is the answer rule 3 allows and the
only one it does.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Mapping

from sqlalchemy.ext.asyncio import AsyncSession


def citation(answer: Mapping) -> str:
    """One basis, as the words a letter or a finding cites.

    ``answer`` is a basis as :func:`basis_service.read_all` returns it. Empty
    unless it is established: a passage the search merely returned is shown to
    the auditor as retrieved and is never cited to anybody.
    """
    if not answer or not answer.get("established"):
        return ""
    cited: list[str] = []
    provisions = [item for item in answer.get("provisions") or [] if isinstance(item, Mapping)]
    if provisions:
        for item in provisions:
            article = str(item.get("article") or "").strip()
            document = str(item.get("document") or "").strip()
            if article:
                cited.append(f"{document}, {article}" if document else article)
    else:
        # Written down rather than retrieved: one instrument, its articles as
        # whoever recorded them wrote them.
        instrument = str(answer.get("instrument") or "").strip()
        written = (str(article).strip() for article in answer.get("articles") or [])
        articles = ", ".join(dict.fromkeys(article for article in written if article))
        if articles:
            cited.append(f"{instrument}, {articles}" if instrument else articles)
    return "; ".join(dict.fromkeys(cited))


def schedule_article(number: str) -> str:
    """The article the rule schedule records against one of its rules, cited.

    Empty where the schedule records none, which five of its rules do - an
    answer the schedule gives, not a gap to be filled.
    """
    from ..domain import rule_schedule

    try:
        named = rule_schedule.row(str(number).strip()).articles
    except (KeyError, ValueError):
        named = _card_articles(str(number).strip())
    articles = [str(article).strip() for article in named if str(article).strip()]
    if not articles:
        return ""
    return f"{rule_schedule.INSTRUMENT}, {', '.join(articles)}"


def _card_articles(code: str) -> tuple[str, ...]:
    """What a Readings card that is not a rule cites, by its code.

    Only what the schedule's own rows give it: the card for imports stating no
    VAT figure asks rules 24 and 26's questions, both rules name the same
    articles, and a request raised over its rows rests on them as surely as one
    raised over either rule's. The trial balance card stands for no row and
    cites nothing.
    """
    from .readings import ReadingCard, cards

    card = next((found for found in cards() if found.number == code), None)
    return card.articles if isinstance(card, ReadingCard) else ()


def is_check_code(text: str) -> bool:
    """Whether a piece of text is one of the platform's own check codes, whole."""
    from .correspondence import rule_references

    stripped = str(text or "").strip()
    return bool(stripped) and rule_references(stripped) == [stripped]


async def articles_for(session: AsyncSession, case_id: uuid.UUID, codes: Iterable[str]) -> dict[str, str]:
    """The recorded article for each of these checks, cited; one read for all of them."""
    wanted = list(dict.fromkeys(code.strip() for code in codes if str(code or "").strip()))
    if not wanted:
        return {}
    from . import basis_service
    from . import regulatory as reg

    period_start, period_end = await reg.period_for(session, case_id)
    answers = await basis_service.read_all(session, wanted, period_start=period_start, period_end=period_end)
    return {code: citation(answers.get(code) or {}) for code in wanted}


async def article_for(session: AsyncSession, case_id: uuid.UUID, code: str) -> str:
    """The recorded article for one check on this case, cited; empty where none is.

    Read back, never established: what a round established is on file against
    the corpus the case's period resolves to, and a check nobody has read is one
    with nothing to cite yet.
    """
    return (await articles_for(session, case_id, [code])).get(str(code or "").strip(), "")


__all__ = ["article_for", "articles_for", "citation", "is_check_code", "schedule_article"]
