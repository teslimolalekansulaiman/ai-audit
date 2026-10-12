"""LLM configuration and usage introspection.

Lets an operator confirm what a deployment is actually pointed at - target
platform, adapter, and the model behind each logical role - and what it has
actually been doing, without shell access. Credentials are never included:
:meth:`LLMSettings.describe` reports only whether a key is present.

Note for production: these endpoints reveal deployment names and usage volumes
and should sit behind the same authentication as the rest of the API once that
exists.
"""

from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi import status as http_status
from pydantic import BaseModel
from sqlalchemy import Integer, case, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import model_profile
from ..db import get_session
from ..identity import Actor
from ..llm import get_llm_service
from ..llm.config import get_llm_settings
from ..llm.errors import LLMConfigurationError
from ..llm.reading import TRUNCATED
from ..llm.roles import GENERATION_ROLES
from ..models import LLMTraceRecord

router = APIRouter(prefix="/llm", tags=["llm"])

#: What a usage breakdown may be grouped by, and the column that does it.
#: A closed set, because the grouping reaches SQL - an open one would be an
#: injection surface, and there is no question worth asking that needs it.
GROUPINGS: dict[str, Any] = {
    "role": LLMTraceRecord.role,
    "model": LLMTraceRecord.model,
    "agent": LLMTraceRecord.agent,
    "case": LLMTraceRecord.case_reference,
    "prompt_version": LLMTraceRecord.prompt_version,
    "day": func.date(LLMTraceRecord.occurred_at),
}

#: The role the embedding path records itself under. Named once here so the
#: split between generation and embeddings is not a string repeated in three
#: places that drift apart.
EMBEDDING_ROLE = "EMBEDDING_MODEL"


@router.get("/config")
async def read_llm_config() -> dict[str, Any]:
    """Redacted snapshot of the active LLM configuration."""
    return get_llm_service().describe()


class ProfileChoice(BaseModel):
    #: The name of a profile this deployment offers, or null for the models its
    #: own configuration names.
    profile: str | None = None


def _resolved(settings: Any) -> dict[str, str]:
    """What each role would actually be served by. The point of the screen.

    Reported by resolving rather than by repeating configuration, because the
    two have already disagreed: a deployment named a model, the settings read
    it, and a constant further down the resolution order served a different one
    for weeks without anything being wrong enough to report.
    """
    return {role.value: settings.resolve_model(role).model for role in GENERATION_ROLES}


@router.get("/profiles")
async def read_profiles(session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """Which sets of models this deployment offers, and which is answering."""
    settings = get_llm_settings()
    chosen = await model_profile.load(session, force=True)
    offered = settings.profiles()
    serving = model_profile.settings_now(settings)
    return {
        "chosen": chosen,
        # What retrieval is actually reading, and how much of the corpus it can
        # reach. Reported because the failure it guards against reports nothing:
        # a model with no vectors returns no passages and no error.
        "retrieval": await model_profile.coverage(session, settings),
        # True where the chosen profile asked for its own embeddings and the
        # corpus has none, so retrieval stayed where the vectors are.
        "retrieval_fell_back": serving.llm_embedding_model
        != settings.with_profile(chosen).llm_embedding_model
        if chosen
        else False,
        # Named by the deployment and never here: a provider's name written into
        # the application would be the one thing the adapter layer exists to
        # keep out of it.
        "offered": [
            {
                "name": name,
                "resolves": _resolved(settings.with_profile(name)),
                "embeds_with": settings.with_profile(name).llm_embedding_model,
                # True for a profile that sets nothing, which is how the models
                # a deployment is configured for get a name of its choosing on
                # the screen. Reported so the screen can drop its own generic
                # row for the same thing rather than offering the choice twice
                # under two names, which is what it did.
                "is_the_configured_one": settings.with_profile(name).model_dump()
                == settings.model_dump(),
            }
            for name in sorted(offered)
        ],
        "configured": _resolved(settings),
        "serving": _resolved(model_profile.settings_now(settings)),
    }


@router.put("/profile")
async def choose_profile(
    choice: ProfileChoice,
    actor: Actor,
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Switches the models this deployment answers on.

    Recorded with who asked for it. Not refused while a round is running - the
    round holds the service it was built with, so it finishes on the models it
    started on, and the next one picks this up.
    """
    try:
        await model_profile.choose(session, choice.profile, by=actor)
    except LLMConfigurationError as refusal:
        # A name this deployment does not offer: the screen's, not the
        # platform's, so it is answered rather than raised. The message names
        # what is on offer, which is what a profile renamed under a running
        # deployment needs said.
        raise HTTPException(status_code=http_status.HTTP_400_BAD_REQUEST, detail=str(refusal)) from refusal
    settings = get_llm_settings()
    return {"chosen": choice.profile, "serving": _resolved(model_profile.settings_now(settings))}


def investigation_availability(*, live: bool, blocked: str | None, declared_json: bool) -> dict[str, Any]:
    """What may honestly be claimed about the investigation, and what may not.

    Separate from the route so the claim is testable without a database. It
    used to read ``"available": live`` - a model is configured, therefore the
    investigation works - and a deployment that declared json_output for a model
    which does not honour it satisfied that completely. The first sign was an
    audit screen with nothing on it.

    So the capability is reported as declared and *not verified*, and the call
    that would verify it is named. A green tick for something nobody asked the
    model is the same shape as a green screen because the column was missing.
    """
    return {
        "available": live and declared_json,
        "blocked_by": blocked
        or (
            None
            if declared_json
            else "json_output is not declared for the audit reasoning role, so every stage that "
            "needs it refuses before calling the model."
        ),
        "verified": False,
        "verify_with": "POST /api/llm/probe",
        "note": "json_output is declared by configuration and has not been tested against the "
        "model. A model that does not honour it completes a round with nothing in it.",
        "degrades_to": "The run is recorded as failed and states that no model answered.",
    }


@router.post("/probe")
async def probe_models() -> dict[str, Any]:
    """Ask each generating role's model for a JSON object, and report what it did.

    One real request per role, which is why it is a POST and not part of
    readiness. It exists because "the model did not return a JSON object" is a
    symptom four steps from its cause, and an operator cannot act on it: the
    platform knows what came back and had no way of saying so.

    The prompt carries no case or taxpayer content, so the answer is quoted in
    full up to a cap. That quote is the whole value of the call.
    """
    from ..llm import probe_all

    probes = await probe_all(get_llm_service())
    return {
        "usable": all(p.usable for p in probes),
        "roles": [p.as_dict() for p in probes],
    }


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
    from ..llm import Capability, LLMTarget, ModelRole
    from ..llm.config import get_llm_settings
    from ..rag import indexing
    from ..rag import source as rag_source

    settings = get_llm_settings()
    live = settings.llm_target is not LLMTarget.ECHO
    blocked = None if live else "No model is configured - LLM_TARGET is the offline stand-in."
    # Declared, not verified. A deployment that declares json_output for a model
    # which does not honour it passes every check made here, and the first sign
    # is an empty investigation screen. POST /llm/probe asks the model instead.
    declared_json = Capability.JSON_OUTPUT in settings.resolve_model(ModelRole.AUDIT_REASONING).capabilities
    # The chat is two different products depending on this one declaration: one
    # that reads the regulation and measures a population before answering, and
    # one that answers from a snapshot written before the question was read.
    # Nothing said which you had. A capability whose absence is visible is a
    # limitation; one whose absence is silent is the false pass, and this one
    # went unnoticed long enough to look like a defect in the panel.
    can_look = Capability.TOOL_CALLING in settings.resolve_model(ModelRole.CASE_CHAT).capabilities
    regulation = await rag_source.build(session, get_llm_service())
    corpus = await indexing.corpus_summary(session)

    return {
        "model_configured": live,
        "target": settings.llm_target.value,
        "capabilities": {
            "investigation": investigation_availability(
                live=live, blocked=blocked, declared_json=declared_json
            ),
            "conversation": {
                "available": live,
                "blocked_by": blocked,
                "degrades_to": "Questions come back unanswered, pointing at the tabs holding the data.",
                # Declared, like everything else here. A model that declares it
                # and refuses the request is reported by the chat itself, on the
                # answer, because only a call can establish that.
                "looks_things_up": can_look,
                "limited_by": (
                    None
                    if can_look
                    else (
                        "The model configured for the chat has not declared tool calling, so it "
                        "cannot measure a population or read a provision before answering. It "
                        "answers from the case summary alone. Add tool_calling to "
                        "LLM_CAPABILITIES where the configured model supports it."
                    )
                ),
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


def _measures() -> list:
    """The columns every usage row reports, in one place.

    Errors and fallbacks are counted rather than rated here; the rate is
    computed once the counts are known, because a rate over zero calls is not
    zero - it is undefined, and reporting it as zero would say a model that was
    never called never failed.
    """
    return [
        func.count().label("calls"),
        func.count(LLMTraceRecord.error).label("errors"),
        func.sum(cast(LLMTraceRecord.fallback_used, Integer)).label("fallbacks"),
        # The two counts that separate a model answering in the wrong shape
        # from one that never got to answer. A call that ended at "length"
        # ran out of budget; a call that wrote nothing at all was billed for
        # an answer that does not exist. Both arrive at the agent as the same
        # "did not return a JSON object", and they are fixed in opposite
        # directions - raise the budget, or change the model.
        # IN rather than equality: TRUNCATED is the set of spellings providers
        # use for this, and there is more than one.
        func.count(case((LLMTraceRecord.finish_reason.in_(TRUNCATED), 1))).label("truncated"),
        func.count(case((LLMTraceRecord.response_chars == 0, 1))).label("empty"),
        func.sum(LLMTraceRecord.input_tokens).label("input_tokens"),
        func.sum(LLMTraceRecord.output_tokens).label("output_tokens"),
        func.sum(LLMTraceRecord.total_tokens).label("total_tokens"),
        func.avg(LLMTraceRecord.latency_ms).label("avg_ms"),
        func.percentile_disc(0.95).within_group(LLMTraceRecord.latency_ms).label("p95_ms"),
        func.max(LLMTraceRecord.latency_ms).label("max_ms"),
    ]


#: How much of an error message is reported, and how many distinct ones.
#:
#: Truncated because a platform's error text can quote back the request that
#: caused it, and a report prompt carries taxpayer figures. An error long
#: enough to embed a document is an error that has already said what it is in
#: its first line. Rule 7 is about what leaves the process, and an API response
#: leaves it further than a log does.

ERROR_EXCERPT = 300
DISTINCT_ERRORS = 20


async def _failures(session: AsyncSession, window: Any) -> Any:
    """Distinct failures, most frequent first.

    A count of errors says something is wrong; it never says what, and the
    thing that says what has been sitting in a column nobody could read. The
    same message appearing on one agent and not another is most of the
    diagnosis before anybody opens the code.
    """
    message = func.left(LLMTraceRecord.error, ERROR_EXCERPT).label("message")
    return (
        await session.execute(
            select(
                LLMTraceRecord.role,
                LLMTraceRecord.agent,
                LLMTraceRecord.model,
                message,
                func.count().label("occurrences"),
                func.avg(LLMTraceRecord.latency_ms).label("avg_ms"),
                func.max(LLMTraceRecord.occurred_at).label("last_seen"),
            )
            .where(window, LLMTraceRecord.error.is_not(None))
            .group_by(LLMTraceRecord.role, LLMTraceRecord.agent, LLMTraceRecord.model, message)
            .order_by(func.count().desc())
            .limit(DISTINCT_ERRORS)
        )
    ).all()


def _key(value: Any) -> str | None:
    """A group key as text, keeping absent distinct from empty.

    A call with no agent recorded is still a call, and rendering it as "" would
    put it in the same bucket as one whose agent was the empty string.
    """
    return None if value is None else str(value)


def _stats(row: Any) -> dict[str, Any]:
    """One measured row as JSON, with nothing inferred that was not counted."""
    calls = int(row.calls or 0)
    errors = int(row.errors or 0)
    return {
        "calls": calls,
        "errors": errors,
        # None rather than 0.0 on an empty population: a rate needs something
        # to be a rate of, and "0% failed" about no calls is a false statement.
        "error_rate": round(errors / calls, 4) if calls else None,
        "fallbacks": int(row.fallbacks or 0),
        # Counted, never rated: a proportion here would invite reading a
        # single truncated call out of two as a fifty percent problem.
        "truncated": int(row.truncated or 0),
        "empty_answers": int(row.empty or 0),
        "input_tokens": int(row.input_tokens) if row.input_tokens is not None else None,
        "output_tokens": int(row.output_tokens) if row.output_tokens is not None else None,
        "total_tokens": int(row.total_tokens) if row.total_tokens is not None else None,
        "avg_latency_ms": round(float(row.avg_ms)) if row.avg_ms is not None else None,
        "p95_latency_ms": int(row.p95_ms) if row.p95_ms is not None else None,
        "max_latency_ms": int(row.max_ms) if row.max_ms is not None else None,
    }


@router.get("/usage")
async def read_llm_usage(
    days: int = Query(7, ge=1, le=90, description="How many days back to measure."),
    by: str = Query(
        "role",
        description=(
            f"Group the breakdown by any of: {', '.join(GROUPINGS)}. "
            "Several may be combined with commas - 'role,model' answers which model "
            "served which role, which neither alone can."
        ),
    ),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """What this deployment has actually asked a model to do, and what it cost.

    Every model call - generation and embedding alike - writes a trace row in
    its own transaction, so this counts the calls that were made rather than
    the ones whose surrounding work happened to succeed. A round that crashed
    still shows the calls it made before it died, which is exactly when
    somebody wants to know.

    Tokens are reported as they came back from the platform and are ``null``
    where it did not report them. No cost is computed: a price per token is not
    something this platform is told, and multiplying by a rate nobody supplied
    would be inventing the most quotable number on the page.
    """
    # Several dimensions at once, because the useful questions need two. "Which
    # model served which role" is not answerable from a breakdown by either one
    # - role alone hides that a role's calls were split across models mid-period,
    # and model alone hides which workload spent them.
    dimensions = [part.strip() for part in by.split(",") if part.strip()]
    unknown = [part for part in dimensions if part not in GROUPINGS]
    if unknown or not dimensions:
        # A closed set, so the error can name the whole of it.
        return {
            "error": (
                f"Cannot group by {', '.join(repr(u) for u in unknown) or by!r}. "
                f"One or more of: {', '.join(GROUPINGS)}."
            )
        }

    since = datetime.now(UTC) - timedelta(days=days)
    window = LLMTraceRecord.occurred_at >= since

    totals = (await session.execute(select(*_measures()).where(window))).one()

    # Generation and embeddings are different workloads with different shapes -
    # one is slow and expensive per call, the other fast and numerous - and an
    # average across both describes neither.
    split = (
        await session.execute(
            select(
                case((LLMTraceRecord.role == EMBEDDING_ROLE, "embedding"), else_="generation").label("kind"),
                *_measures(),
            )
            .where(window)
            .group_by("kind")
        )
    ).all()

    columns = [GROUPINGS[part].label(f"d{index}") for index, part in enumerate(dimensions)]
    rows = (
        await session.execute(
            select(*columns, *_measures()).where(window).group_by(*columns).order_by(func.count().desc())
        )
    ).all()

    return {
        "window": {
            "days": days,
            "from": since.isoformat(),
            "to": datetime.now(UTC).isoformat(),
        },
        "totals": _stats(totals),
        "by_kind": {row.kind: _stats(row) for row in split},
        "grouped_by": dimensions,
        # Each dimension under its own name, and "key" as the whole of them
        # joined - so a single-dimension breakdown reads as it always did and a
        # combined one can be filtered on either half.
        "breakdown": [
            {
                **{part: _key(getattr(row, f"d{index}")) for index, part in enumerate(dimensions)},
                "key": " · ".join(_key(getattr(row, f"d{index}")) or "-" for index in range(len(dimensions))),
                **_stats(row),
            }
            for row in rows
        ],
        "failures": [
            {
                "role": row.role,
                "agent": row.agent,
                "model": row.model,
                "message": row.message,
                "occurrences": row.occurrences,
                "avg_latency_ms": round(float(row.avg_ms)) if row.avg_ms is not None else None,
                "last_seen": row.last_seen.isoformat() if row.last_seen else None,
            }
            for row in await _failures(session, window)
        ],
    }
