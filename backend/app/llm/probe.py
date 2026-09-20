"""Asking the configured model whether it can actually do what it was declared to.

Capabilities are a declaration. That is the right design - a HUMAIN deployment
cannot be interrogated for its feature set, so the operator states what it
provides and the platform believes them.

The cost of believing them is what this module exists to remove. A deployment
that declares ``json_output`` for a model which does not honour it passes every
check the platform makes: the readiness endpoint reports the investigation as
available, because a model *is* configured, and nothing has asked it anything.
The first sign of trouble is an audit screen hours later carrying no
hypotheses, no business profile and no reading of the registers, under a
sentence about the model not returning a JSON object - by which point the
operator has a symptom four steps from its cause.

That is a check reporting a pass without looking, which is the one thing this
engine is built never to do to an auditor. It should not do it to an operator
either.

So this asks. One small question with a known answer, sent to the model the
role actually resolves to, and a verdict on what came back. It is deliberately
not run on every readiness call - it costs a real request - but it is one call
away, and readiness now says that a declared capability is declared rather than
verified until somebody makes it.

What comes back is quoted in the result. The prompt carries no taxpayer content
and no case data, so there is nothing here to withhold: the excerpt is the whole
point, because "the model did not return JSON" is not actionable and "the model
returned ``Sure! Here is the JSON:``" is.
"""

from __future__ import annotations

from dataclasses import dataclass

from .capabilities import Capability
from .errors import LLMError
from .reading import parse_object
from .roles import ModelRole
from .service import LLMService
from .types import CallContext, system, user

#: A question whose answer is unambiguous, short enough that no model can run
#: out of room answering it, and free of anything a taxpayer ever sent.
_ASK = 'Return exactly this JSON object and nothing else: {"ok": true}'
_SYSTEM = "You return JSON objects. Return only the object asked for, with no commentary."

#: How much of the answer to quote back. Enough to see a markdown fence, a
#: refusal or a chatty preamble; too little to be a transcript.
EXCERPT = 400

#: Finish reasons that mean the answer was cut off rather than malformed. Both
#: spellings are in use across the platforms this runs against.
_TRUNCATED = frozenset({"length", "max_tokens"})


@dataclass(frozen=True, slots=True)
class Probe:
    """What one role's model did when asked for a JSON object."""

    role: str
    model: str
    #: Whether the model answered at all, and whether the answer parsed.
    reached: bool
    returned_json: bool
    #: Declared in configuration, as distinct from what happened above.
    declared: bool
    finish_reason: str | None = None
    #: What came back, capped. Empty where nothing did.
    excerpt: str = ""
    #: What an operator should do about it, in one sentence.
    diagnosis: str = ""

    @property
    def usable(self) -> bool:
        """Whether the stages that need JSON will work against this model."""
        return self.reached and self.returned_json

    def as_dict(self) -> dict:
        return {
            "role": self.role,
            "model": self.model,
            "declared": self.declared,
            "reached": self.reached,
            "returned_json": self.returned_json,
            "usable": self.usable,
            "finish_reason": self.finish_reason,
            "excerpt": self.excerpt,
            "diagnosis": self.diagnosis,
        }


async def probe_json(llm: LLMService, role: ModelRole) -> Probe:
    """Ask one role's model for a JSON object and report what it did."""
    spec = llm.model_for(role)
    declared = Capability.JSON_OUTPUT in spec.capabilities

    if not declared:
        return Probe(
            role=role.value,
            model=spec.model,
            reached=False,
            returned_json=False,
            declared=False,
            diagnosis=(
                "json_output is not declared for this role, so every stage that needs it refuses "
                "before calling the model. Add json_output to LLM_CAPABILITIES, or to this role's "
                "entry in LLM_ROLE_OVERRIDES."
            ),
        )

    try:
        result = await llm.complete(
            role=role,
            messages=[system(_SYSTEM), user(_ASK)],
            json_output=True,
            context=CallContext(agent="capability_probe"),
        )
    except LLMError as error:
        return Probe(
            role=role.value,
            model=spec.model,
            reached=False,
            returned_json=False,
            declared=True,
            diagnosis=f"The model could not be reached: {type(error).__name__}. {error}"[:400],
        )

    answered = (result.text or "").strip()
    parsed = parse_object(answered)
    excerpt = answered[:EXCERPT]

    if parsed is not None:
        return Probe(
            role=role.value,
            model=spec.model,
            reached=True,
            returned_json=True,
            declared=True,
            finish_reason=result.finish_reason,
            excerpt=excerpt,
            diagnosis="The declaration is correct: this model returns a JSON object when asked.",
        )

    if (result.finish_reason or "").lower() in _TRUNCATED:
        why = (
            "The answer was cut off before it finished, so it is not that the model cannot return "
            "JSON - it ran out of room. Raise LLM_MAX_OUTPUT_TOKENS. A truncated object is never "
            "repaired, because a completed object nobody wrote is worse than no answer."
        )
    elif not answered:
        why = (
            "The model returned nothing at all. Check the deployment name and that the role is "
            "pointed at a model that is actually serving."
        )
    else:
        why = (
            "The model answered but not with a JSON object, so json_output is declared in "
            "LLM_CAPABILITIES for a model that does not honour it. Point this role at a model with "
            "a JSON mode, or take json_output off the declaration - the stages that need it will "
            "then refuse up front and say so, instead of a round completing with nothing in it."
        )

    return Probe(
        role=role.value,
        model=spec.model,
        reached=True,
        returned_json=False,
        declared=True,
        finish_reason=result.finish_reason,
        excerpt=excerpt,
        diagnosis=why,
    )


async def probe_all(llm: LLMService) -> list[Probe]:
    """Every generating role, so a per-role override is caught rather than assumed."""
    from .roles import GENERATION_ROLES

    return [await probe_json(llm, role) for role in GENERATION_ROLES]
