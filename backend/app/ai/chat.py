"""Answering questions about one case, from that case.

Not a chatbot with the case attached. The distinction is enforced in three
places, and each of them is a thing that would otherwise be a prompt line
somebody hopes holds:

**Arithmetic is answered before the model sees the question.** *I calculated X
and got Z, is that right?* is the most dangerous question an auditor can ask,
and the danger is not that the model computes badly - it is that models are
agreeable. Asked to check a figure, one will often confirm it. So the figure is
recomputed in exact decimal first, and the model is handed both numbers and left
with the only job it is actually good at: explaining why they differ.

**A provision has to have been retrieved before it can be named.** The corpus
is bound to the case's own audit period and the model can search it. What it
cannot do is supply an article number from memory: asked about deduction, a
model will produce one fluently and often wrongly, and every other guard passes
it because the figures are real and the references resolve.

**Quoting a figure correctly is not the same as describing it correctly.** The
snapshot says what each money figure measures, and an answer that calls a
consideration the tax is rejected even though every digit in it checks out.
That failure is invisible by reading - the number is genuinely in the case -
and it multiplies the taxpayer's exposure by roughly six.

**"I don't have that" is a return value.** When nothing in the snapshot bears on
the question, the refusal is produced without a model call. A prompt asking a
model to admit ignorance is a request; this is a branch.

**The tools are read-only.** Chat can look at anything and change nothing. A
conversation that can dismiss a flag is a conversation that can dismiss one by
accident, and the audit trail would record it as the auditor's act.
"""

from __future__ import annotations

import json
import re
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from ..llm import CallContext, Capability, LLMService, ModelRole, requires
from ..probes.spec import spec_language
from . import prompts
from .context import CaseContext, EvidenceRef
from .guards import check_basis, check_numbers, check_references, check_regulation
from .parsing import parse_object
from .regulation import RegulationSource, null_source
from .tools import Capability as ToolCapability
from .tools import ToolCall, ToolContext, invoke

#: Turns of history sent with a question. Enough to follow a follow-up, not so
#: much that an early answer keeps shaping every later one.
HISTORY_TURNS = 6

#: An arithmetic expression written out in a question, e.g. "1500000 * 0.15".
#: Deliberately narrow: only what `check_arithmetic` can evaluate exactly.
_EXPRESSION = re.compile(r"(?<![\w.])(\d[\d,]*(?:\.\d+)?(?:\s*[-+*/]\s*\(?\d[\d,]*(?:\.\d+)?\)?)+)")

#: A figure the auditor states as their answer: "and got 4,812,330.00".
_CLAIMED = re.compile(
    r"\b(?:got|gives?|equals?|comes? to|is|=)\s*(?:SAR\s*)?(\d[\d,]*(?:\.\d+)?)", re.IGNORECASE
)

#: Words that mean the question is about a calculation rather than about a fact.
_CALCULATION_WORDS = ("calculat", "computed", "worked out", "is that right", "correct", "check my")


@dataclass(slots=True)
class Turn:
    """One prior exchange, as the model is shown it."""

    role: str
    body: str


@dataclass(slots=True)
class Answer:
    """What one question produced."""

    body: str
    citations: tuple[str, ...] = ()
    tool_calls: list[ToolCall] = field(default_factory=list)
    #: True when the platform declined because the case does not hold it.
    unanswered: bool = False
    model: str = ""
    prompt_version: str = ""


async def ask(
    session: AsyncSession,
    *,
    case_id: uuid.UUID,
    question: str,
    context: CaseContext,
    llm: LLMService,
    history: Sequence[Turn] = (),
    regulation: RegulationSource | None = None,
) -> Answer:
    """Answers one question about one case."""
    text = (question or "").strip()
    if not text:
        return Answer(body="Ask me something about this case.", unanswered=True)

    tools = ToolContext(
        session=session,
        case_id=case_id,
        round_id=context.round.round_id if context.round else None,
        round_number=context.round.round_number if context.round else None,
        regulation=regulation or null_source(),
    )

    # Computed before the model is involved, so the figure in the answer is the
    # platform's and not a continuation of the auditor's sentence.
    await _precompute(tools, text)

    # The same guards the investigator's output passes. An answer is read and
    # acted on exactly as a finding is, and a figure nobody measured is no more
    # acceptable for being conversational.
    #
    # Asked once, and asked again only if the first answer broke a guard. The
    # prompt already forbids calculating, and a model that does it anyway is
    # usually recoverable by being told which figure was rejected - which the
    # guard names. Without that second attempt the auditor gets nothing back
    # from a legitimate question, and gets nothing back every time they ask it,
    # because the retry is what makes the second attempt differ from the first.
    #
    # Exactly one. A loop that ran until something passed would be a filter
    # that hid invention rather than a guard that caught it, and the cleanest
    # answer it eventually produced would be the least examined.
    # Everything the model was handed, as one string: the case, what the
    # regulation tool returned, the auditor's own words and the conversation so
    # far. A provision named in any of them is one somebody put in front of it;
    # a provision named in none of them is one it supplied from memory.
    #
    # The auditor's question is in here deliberately. "Does Article 50 apply?"
    # is a question about Article 50, and a guard that refused to let the answer
    # say "Article 50" would fail at exactly the moment it is asked a
    # regulatory question - which is the failure that gets guards turned off.
    shown = "\n".join(
        [
            text,
            "\n".join(turn.body for turn in history),
            json.dumps(context.as_prompt_dict(), default=str, ensure_ascii=False),
        ]
    )

    correction = ""
    measured = False
    # Answers, not model calls.
    #
    # The budget is two *answers*, and it stays two: asking until something
    # passes would turn a guard that catches invention into a filter that hides
    # it, and the answer it finally let through would be the one nobody
    # examined. A call that comes back asking for figures produced no answer, so
    # it spends nothing - and `measured` closes the door behind it, so a model
    # that keeps asking to measure gets asked to answer instead.
    attempted = 0
    while attempted < 2:
        payload = await _complete(llm, context, text, history, tools, correction=correction)
        if payload is None:
            return Answer(
                body=(
                    "I could not reach a model to answer that. The case data is all here - the "
                    "validation, reconciliation and flags tabs show it directly - but there is no "
                    "model configured to talk about it."
                ),
                tool_calls=tools.calls,
                unanswered=True,
            )

        # What the model asked to have computed, before it answers.
        #
        # This is the whole of the difference between a screen that answers a
        # question and one that reports whatever a round happened to run. An
        # auditor asking to reconcile three figures is asking for that bridge,
        # and the catalogue holds the pairs somebody wrote in advance - so
        # without this the only honest answer available was about the wrong
        # comparison.
        #
        # The model names the question; the engine answers it. Nothing here
        # executes anything a model wrote: a spec is parsed, refused if it is
        # malformed or names a column the document does not carry, and run by
        # the same engine every rule uses. The same split the article examiner
        # already works to.
        wanted = payload.get("measurements")
        if wanted and not measured:
            measured = True
            await _measure_what_was_asked(tools, wanted)
            continue

        attempted += 1
        body = str(payload.get("answer", "")).strip()
        allowed = [
            str(value) for call in tools.calls if call.ok and call.result for value in call.result.values()
        ]
        retrieved = json.dumps([call.as_dict() for call in tools.calls], default=str, ensure_ascii=False)
        report = (
            check_numbers(body, context, extra=allowed)
            .merge(check_basis(body, context))
            .merge(check_references(body, context))
            .merge(check_regulation(body, f"{shown}\n{retrieved}"))
        )
        if report.clean:
            return Answer(
                body=body,
                citations=_resolvable(payload.get("citations"), context),
                tool_calls=tools.calls,
                unanswered=bool(payload.get("answered") is False) or not body,
                model=llm.model_for(ModelRole.CASE_CHAT).model,
                prompt_version=prompts.CASE_CHAT.version,
            )
        if attempted == 1:
            correction = prompts.CASE_CHAT_CORRECTION.format(problem=report.summary())

    # Twice is enough. The auditor is told what was wrong with it rather than
    # that something was, so they can see whether the platform is missing a
    # figure the case really holds or the model reached for one it never had.
    return Answer(
        body=(
            "I drafted an answer that referred to figures this case does not hold, so I have "
            "not shown it. What went wrong: " + report.summary()
        ),
        tool_calls=tools.calls,
        unanswered=True,
        model=llm.model_for(ModelRole.CASE_CHAT).model,
        prompt_version=prompts.CASE_CHAT.version,
    )


#: Measurements one question may ask for.
#:
#: A bridge between three figures needs three, so four leaves headroom for the
#: question an auditor actually asks and stops well short of a model working
#: through a document a column at a time.
MEASUREMENTS_PER_TURN = 4


async def _measure_what_was_asked(tools: ToolContext, wanted: Any) -> None:
    """Runs the measurements the model said it needed, and nothing else.

    The model names the question and the engine answers it - the same split the
    article examiner already works to, and the reason a figure in a chat answer
    can be traced to a spec rather than to a sentence. Nothing a model wrote is
    executed here: a spec is parsed, refused if it is malformed or names a
    column its document does not carry, and run by the engine every rule uses.

    A refusal goes back to the model as a refusal. Dropping it silently would
    leave the model with a question it believed it had asked and no answer to,
    and the likeliest thing it does next is answer from the snapshot as though
    it had measured - which is the invention every guard downstream exists to
    catch, arriving with the guards' own blessing because no figure was quoted.
    """
    if not isinstance(wanted, list):
        return
    for item in wanted[:MEASUREMENTS_PER_TURN]:
        if not isinstance(item, dict):
            continue
        spec = item.get("spec")
        arguments = {
            "spec": spec if isinstance(spec, dict) else item,
            "question": str(item.get("why") or item.get("question") or ""),
        }
        await invoke(tools, ToolCapability.CHAT, "measure", arguments)


async def _precompute(tools: ToolContext, question: str) -> None:
    """Runs whatever the question asks for, before anything is generated.

    Only arithmetic for now, and only when the question is actually about a
    calculation: an invoice number is a run of digits too, and evaluating one
    would put a meaningless figure in front of the model.
    """
    lowered = question.lower()
    if not any(word in lowered for word in _CALCULATION_WORDS):
        return

    match = _EXPRESSION.search(question)
    if match is None:
        return

    arguments: dict[str, Any] = {"expression": match.group(1).replace(",", "")}
    claimed = _claimed_after(question, match.end())
    if claimed is not None:
        arguments["expected"] = claimed
    await invoke(tools, ToolCapability.CHAT, "check_arithmetic", arguments)


def _claimed_after(question: str, position: int) -> str | None:
    """The figure the auditor says they arrived at, if they stated one."""
    match = _CLAIMED.search(question, position)
    return match.group(1).replace(",", "") if match else None


async def _complete(
    llm: LLMService,
    context: CaseContext,
    question: str,
    history: Sequence[Turn],
    tools: ToolContext,
    correction: str = "",
) -> dict[str, Any] | None:
    """One model call. Returns None when no model answered.

    ``correction`` is empty on the first attempt and carries the guard's own
    account of what was wrong on the second.
    """
    recent = list(history)[-HISTORY_TURNS:]
    try:
        result = await llm.complete(
            # Its own role, not the one the hypothesis calls use. Both ask a
            # model to reason about an audit, but everything this one says is
            # checked before the auditor sees it - the arithmetic recomputed
            # before the question is asked, and four guards over the answer -
            # and a guard that catches a fabrication is what makes a faster
            # model a retry rather than a wrong answer somebody acts on.
            role=ModelRole.CASE_CHAT,
            messages=prompts.CASE_CHAT.render(
                case_id=context.case.case_number,
                context=json.dumps(context.as_prompt_dict(), default=str, ensure_ascii=False),
                tool_results=json.dumps([call.as_dict() for call in tools.calls], default=str),
                probe_spec=spec_language(),
                history="\n".join(f"{turn.role}: {turn.body}" for turn in recent) or "Nothing yet.",
                question=question,
                correction=correction,
            ),
            requires=requires(Capability.JSON_OUTPUT),
            json_output=True,
            context=CallContext(
                agent="case_chat",
                case_id=context.case.case_number,
                prompt_version=prompts.CASE_CHAT.version,
            ),
        )
    except Exception:
        return None

    payload = parse_object(result.text)
    if payload is None or payload.get("stand_in"):
        return None
    return payload


def _resolvable(value: Any, context: CaseContext) -> tuple[str, ...]:
    """Keeps only the citations that point at something in this case."""
    known = context.known_refs()
    out = []
    for item in value if isinstance(value, list) else []:
        text = str(item).strip()
        if text in known:
            out.append(text)
            continue
        parsed = EvidenceRef.parse(text)
        if parsed is not None and any(ref.startswith(f"{parsed.kind.value}:{parsed.key}") for ref in known):
            out.append(text)
    return tuple(dict.fromkeys(out))
