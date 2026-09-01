"""Who the platform records as having acted.

Every sign-off in this system names a person. ``confirmed_by`` on a settled
classification, ``decided_by`` on an outcome, the actor on a decision-log entry:
each of them is a claim that a human took responsibility for a judgment an
auditor may later have to defend in front of the taxpayer.

Until this module existed those names arrived in the request body, defaulting to
the string ``"Auditor"``. Anyone able to reach the API could record that a named
colleague had approved a classification, and nothing in the stored row said
otherwise. A forgeable audit trail is worse than none: it reads as evidence.

So the name is taken from the identity the platform verified, and the request
body is no longer consulted. There is no login here and no user table - the
deployment already authenticates every caller before a byte reaches the
application, and this reads the result of that rather than repeating it.

Resolution runs in one fixed order, and the last step is a refusal:

1. the verified identity header, when the platform set one;
2. ``DEV_ACTOR``, and only where no header was present *and* the setting is
   filled in - a local machine, in other words;
3. otherwise the request is refused.

Step 3 is the point of the whole module. A deployment that loses its identity
header stops accepting sign-offs instead of quietly attributing them all to
``"Auditor"`` for another six months. It is the same principle the rules engine
runs on: a check that did not look never reports a pass, and a name that was
never verified is not a person.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, HTTPException, Request
from fastapi import status as http_status

from .config import Settings, get_settings

#: Set by IAP and by Cloud Run's proxy once a caller has proved a Google
#: identity. The value arrives as ``accounts.google.com:someone@example.com``.
_IAP_EMAIL = "x-goog-authenticated-user-email"

#: Cloud Run's own header for the same thing, without the issuer prefix.
_RUN_EMAIL = "x-goog-authenticated-user-id"

#: What a proxy in front of the application may assert. Trusted only because
#: nothing reaches the service except through it - see deploy/README.md.
_FORWARDED_EMAIL = "x-forwarded-email"

_HEADERS = (_IAP_EMAIL, _FORWARDED_EMAIL, _RUN_EMAIL)


def _verified(request: Request) -> str | None:
    """The caller's email as the platform vouched for it, or ``None``."""
    for header in _HEADERS:
        raw = request.headers.get(header, "").strip()
        if not raw:
            continue
        # IAP prefixes the issuer: "accounts.google.com:someone@example.com".
        _, _, email = raw.rpartition(":")
        email = (email or raw).strip()
        if email:
            return email
    return None


def resolve_actor(request: Request, settings: Settings) -> str:
    """The name to record against an action, or a refusal.

    Kept separate from the dependency so the rule can be tested without
    standing up a request stack.
    """
    verified = _verified(request)
    if verified:
        return verified

    # No header. Only a machine that has been explicitly told it is a
    # development one may name an actor, and it names the one it was given.
    if settings.dev_actor:
        return settings.dev_actor

    raise HTTPException(
        status_code=http_status.HTTP_401_UNAUTHORIZED,
        detail=(
            "No verified identity on this request, and no DEV_ACTOR configured. "
            "Actions that record who performed them cannot be attributed, so "
            "they are refused rather than recorded against a placeholder."
        ),
    )


async def current_actor(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
) -> str:
    return resolve_actor(request, settings)


#: The annotation routers use: ``actor: Actor``.
Actor = Annotated[str, Depends(current_actor)]
