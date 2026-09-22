"""The conversation, as part of the case file.

Thin by design: the reasoning is in :mod:`app.ai.chat` and the case snapshot is
built by :mod:`app.ai.context`, both of which the investigator uses too. What
lives here is persistence and the one product judgement worth making locally -
which questions are worth suggesting given what this case actually holds.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..ai import chat as ai_chat
from ..ai import context as case_context
from ..llm import LLMService
from ..rag import source as rag_source
from . import schemas as S
from .models import ChatMessage

#: Turns loaded for context. The panel shows everything; the model sees a window.
HISTORY_LIMIT = 20


async def view(session: AsyncSession, case_id: uuid.UUID) -> S.ChatView:
    messages = await _history(session, case_id)
    snapshot = await case_context.build(session, case_id, readings=True)
    return S.ChatView(
        messages=[_out(message) for message in messages],
        suggestions=_suggestions(snapshot),
    )


async def ask(
    session: AsyncSession,
    case_id: uuid.UUID,
    payload: S.AskBody,
    llm: LLMService,
) -> S.ChatView | None:
    """Records the question, answers it, and records the answer."""
    snapshot = await case_context.build(session, case_id, round_number=payload.round_number, readings=True)
    if snapshot is None:
        return None

    history = await _history(session, case_id)
    round_number = snapshot.round.round_number if snapshot.round else None

    session.add(
        ChatMessage(
            case_id=case_id,
            role="auditor",
            body=payload.question.strip(),
            round_number=round_number,
            actor=payload.actor or "Auditor",
        )
    )

    # "Which rule says that?" is one of the questions an auditor asks most, and
    # the corpus is where the answer is. Bound to this case's own audit period,
    # so a question about a 2021 case is not answered from the 2025 text.
    regulation = await rag_source.build(
        session,
        llm,
        period_start=snapshot.case.period_from,
        period_end=snapshot.case.period_to,
        case_id=snapshot.case.case_number,
    )

    answer = await ai_chat.ask(
        session,
        case_id=case_id,
        question=payload.question,
        context=snapshot,
        llm=llm,
        history=[ai_chat.Turn(role=m.role, body=m.body) for m in history],
        regulation=regulation,
    )

    session.add(
        ChatMessage(
            case_id=case_id,
            role="platform",
            body=answer.body,
            round_number=round_number,
            citations=list(answer.citations),
            tool_calls=[call.as_dict() for call in answer.tool_calls],
            unanswered=answer.unanswered,
            model=answer.model,
            prompt_version=answer.prompt_version,
            actor="Platform",
        )
    )
    await session.flush()
    return S.ChatView(
        messages=[_out(message) for message in await _history(session, case_id)],
        suggestions=_suggestions(snapshot),
    )


async def _history(session: AsyncSession, case_id: uuid.UUID) -> list[ChatMessage]:
    rows = (
        (
            await session.execute(
                select(ChatMessage)
                .where(ChatMessage.case_id == case_id)
                .order_by(ChatMessage.seq.desc())
                .limit(HISTORY_LIMIT)
            )
        )
        .scalars()
        .all()
    )
    return list(reversed(rows))


def _suggestions(snapshot) -> list[str]:
    """Questions worth asking of this case, given where it actually stands.

    Derived rather than fixed: a list that offers "what documents are missing?"
    on a case with no outstanding request teaches an auditor that the panel does
    not know anything, which is the first impression worth avoiding.
    """
    if snapshot is None:
        return []

    out = ["Where does this case stand today?"]
    if snapshot.round is None:
        out.append("What do you need before the analysis can run?")
        return out

    anomalies = snapshot.anomalies()
    if anomalies:
        out.append("What was found in this round?")
        out.append(f"Why was {anomalies[0].label.lower()} flagged?")
    if snapshot.documents.outstanding:
        out.append("What documents are still outstanding?")
    if snapshot.findings:
        out.append("Summarise the confirmed findings.")
    else:
        out.append("What is still unresolved?")
    return out[:5]


def _out(message: ChatMessage) -> S.ChatMessageOut:
    return S.ChatMessageOut(
        id=message.id,
        role=message.role,
        body=message.body,
        round_number=message.round_number,
        citations=list(message.citations or []),
        tool_calls=list(message.tool_calls or []),
        unanswered=message.unanswered,
        actor=message.actor,
        created_at=message.created_at,
    )
