"""Which set of models the deployment is answering on.

A deployment may offer more than one - a hosted service, and models served
beside it - and this is where the choice between them is kept and read. The
profiles themselves are configuration (``LLM_PROFILES``); nothing here knows
what a name means, only which name is current.

The choice is read on a path that cannot await. ``build_traced_llm_service`` is
called from thirty-odd places, all of them already inside a request, and making
it async would rewrite every one of them to resolve a string that changes about
once a month. So the name is held in a module-level cache, loaded when the
application starts and written through when somebody chooses - and refreshed on
a timer, because a deployment running more than one instance has one cache per
instance and the one that served the switch is not the one that will serve the
next round.

That staleness is bounded and deliberate. Within ``FRESH_FOR`` of a switch, an
instance that did not serve it may still answer on the previous profile. For a
setting changed occasionally and read constantly that is the right trade; what
would not be is a database read on every model call.
"""

from __future__ import annotations

import logging
import time

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .llm.config import LLMSettings, get_llm_settings
from .models import ModelProfileChoice

logger = logging.getLogger(__name__)

#: How long a loaded choice is trusted before it is read again. Long enough that
#: the database is not in the path of a model call, short enough that an
#: instance which did not serve a switch picks it up within a round's setup.
FRESH_FOR = 30.0

#: The current choice, and when it was read. ``None`` is a real value here - it
#: means the deployment's own configuration - so absence is tracked separately.
_chosen: str | None = None
_loaded_at: float | None = None


def current() -> str | None:
    """The chosen profile, or ``None`` for the deployment's configuration.

    Synchronous and never touches the database: this is read on the path that
    builds a service for a model call.
    """
    return _chosen


def remember(name: str | None) -> None:
    """Holds a choice without reading it back."""
    global _chosen, _loaded_at
    _chosen = name
    _loaded_at = time.monotonic()


def stale() -> bool:
    return _loaded_at is None or (time.monotonic() - _loaded_at) > FRESH_FOR


async def load(session: AsyncSession, *, force: bool = False) -> str | None:
    """Reads the latest choice, unless the one in hand is still fresh."""
    if not force and not stale():
        return _chosen
    row = (
        await session.execute(
            select(ModelProfileChoice.profile).order_by(ModelProfileChoice.chosen_at.desc()).limit(1)
        )
    ).scalar_one_or_none()
    remember(row)
    return row


async def choose(session: AsyncSession, name: str | None, *, by: str) -> None:
    """Records a choice and makes it current for this instance.

    The name is checked against what the deployment offers before it is written.
    A row naming a profile nothing defines would leave the platform refusing
    every model call, with the reason in a configuration file rather than on the
    screen that set it.
    """
    settings = get_llm_settings()
    if name is not None:
        settings.with_profile(name)  # Raises where the name is not on offer.
    session.add(ModelProfileChoice(profile=name or "", chosen_by=by))
    await session.flush()
    remember(name)
    logger.info("The models were switched to %s by %s", name or "the deployment's configuration", by)


def settings_now(base: LLMSettings | None = None) -> LLMSettings:
    """The configuration as the current choice has it.

    A choice naming a profile the deployment no longer offers is reported and
    then ignored, which is the one place this module prefers carrying on to
    stopping: the alternative is a deployment that answers nothing at all
    because a name was removed from a configuration file, and the models it
    falls back to are the ones its own environment names.
    """
    settings = get_llm_settings() if base is None else base
    name = current()
    if not name:
        return settings
    try:
        return settings.with_profile(name)
    except Exception:  # noqa: BLE001 - the reason is in the message, not the type
        logger.warning("The chosen models are not on offer any more; using the configured ones.")
        return settings
