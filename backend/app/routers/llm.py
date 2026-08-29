"""LLM configuration introspection.

Lets an operator confirm what a deployment is actually pointed at - target
platform, adapter, and the model behind each logical role - without shell
access. Credentials are never included: :meth:`LLMSettings.describe` reports
only whether a key is present.

Note for production: this endpoint reveals deployment names and should sit
behind the same authentication as the rest of the API once that exists.
"""

from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import get_session
from ..llm import get_llm_service

router = APIRouter(prefix="/llm", tags=["llm"])


@router.get("/config")
async def read_llm_config() -> dict[str, Any]:
    """Redacted snapshot of the active LLM configuration."""
    return get_llm_service().describe()


@router.get("/readiness")
async def read_llm_readiness(session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """Which AI features will actually work, and what is missing for the rest.

    Every AI capability in this platform degrades to something honest when no
    model is reachable - the investigation refuses and says why, chat points at
    the tabs holding the data, a letter falls back to its standard wording. That
    is the right behaviour, and it is also indistinguishable at a glance from a
    platform whose AI does nothing. This says which it is.
    """
    from ..ai.regulation import is_configured
    from ..ai.tools import Capability as ToolCapability
    from ..ai.tools import described, tools_for
    from ..llm import LLMTarget
    from ..llm.config import get_llm_settings
    from ..rag import indexing
    from ..rag import source as rag_source

    settings = get_llm_settings()
    live = settings.llm_target is not LLMTarget.ECHO
    blocked = None if live else "No model is configured - LLM_TARGET is the offline stand-in."
    regulation = await rag_source.build(session, get_llm_service())
    corpus = await indexing.corpus_summary(session)

    return {
        "model_configured": live,
        "target": settings.llm_target.value,
        "capabilities": {
            "investigation": {
                "available": live,
                "blocked_by": blocked,
                "degrades_to": "The run is recorded as failed and states that no model answered.",
            },
            "conversation": {
                "available": live,
                "blocked_by": blocked,
                "degrades_to": "Questions come back unanswered, pointing at the tabs holding the data.",
            },
            "letter_framing": {
                "available": live,
                "blocked_by": blocked,
                "degrades_to": "The deterministic wording, which is complete and correct.",
            },
            "report_narrative": {
                "available": live,
                "blocked_by": blocked,
                "degrades_to": "The template's own prompt, marked as needing auditor input.",
            },
            "regulatory_citation": {
                "available": is_configured(regulation),
                "blocked_by": None
                if is_configured(regulation)
                else f"{regulation.describe()} - findings are reported without a citation.",
                "degrades_to": "An issue is stated with no regulatory basis rather than an invented one.",
                "corpus": corpus,
            },
        },
        # What a model may ask the platform to compute, and who may ask it.
        # Listed here because it is the honest answer to "what can the AI do":
        # it can pose these questions, and Python answers them.
        "tools": described(),
        "read_only_in_conversation": all(not tool.mutates for tool in tools_for(ToolCapability.CHAT)),
    }
