"""LLM configuration introspection.

Lets an operator confirm what a deployment is actually pointed at - target
platform, adapter, and the model behind each logical role - without shell
access. Credentials are never included: :meth:`LLMSettings.describe` reports
only whether a key is present.

Note for production: this endpoint reveals deployment names and should sit
behind the same authentication as the rest of the API once that exists.
"""

from typing import Any

from fastapi import APIRouter

from ..llm import get_llm_service

router = APIRouter(prefix="/llm", tags=["llm"])


@router.get("/config")
async def read_llm_config() -> dict[str, Any]:
    """Redacted snapshot of the active LLM configuration."""
    return get_llm_service().describe()
