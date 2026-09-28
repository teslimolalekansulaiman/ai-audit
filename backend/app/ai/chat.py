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

**It looks things up before it answers.** The snapshot is a summary, and a real
question reaches past it: which article says that, what the exports actually came
to, what is still outstanding. So the model is given the read-only tools and
answers over however many rounds of looking it needs, up to a bound. Without that
loop the tools existed and nothing ever called them - the prompt told the model to
search the regulation before naming an article, the guard rejected the answer for
naming one it had not searched for, and there was no search to do. Three of the
nine tools were reachable and six were dead.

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

from ..llm import (
    CallContext,
    Capability,
    CompletionResult,
    LLMService,
    Message,
    ModelRole,
    ToolRequest,
    asked_for_tools,
    requires,
    tool_result,
)
from ..llm.reading import why_not_an_object
from ..probes.spec import spec_language
from . import prompts
from .context import CaseContext, EvidenceRef
from .guards import GuardReport, check_basis, check_numbers, check_references, check_regulation
from .parsing import parse_object
from .regulation import RegulationSource, null_source
from .tools import Capability as ToolCapability
from .tools import ToolCall, ToolContext, invoke, schemas_for

#: Turns of history sent with a question. Enough to follow a follow-up, not so
#: much that an early answer keeps shaping every later one.
HISTORY_TURNS = 6

#: Answers one question may produce. The guard budget, unchanged: a rejected
#: answer is retried once with the guard's own account of what was wrong, and
#: never again - a loop that ran until something passed would be a filter that
#: hid invention rather than a guard that caught it.
ANSWERS_PER_QUESTION = 2

#: Rounds of looking things up before an answer is due.
#:
#: Three, because the questions that need more than one are real - what does the
#: article say, then what do the lines it covers come to, then what the auditor
#: asked about both - and the ones that need more than three are a model working
#: through a document rather than answering. A round is one model call and up to
#: four tools, so the ceiling on a single question is five model calls and twelve
#: tool runs. An auditor waiting on an answer is the reason there is a ceiling at
#: all; a probe over a whole register is not free.
LOOKUPS_PER_QUESTION = 3

#: Tools one round of looking may run. Four, for the same reason as the
#: measurements cap: a bridge between three figures needs three.
TOOLS_PER_LOOKUP = 4

#: Said when no model answered. The case data is all reachable without one, and
#: saying where is more use than saying that something failed.
#: Where the case data is, said the same way whichever of the faults below
#: stopped the answer. An auditor who cannot get an answer here still has a
#: case to work, and nothing about the platform's trouble changes that.
_ELSEWHERE = "The case data is all here - the validation, reconciliation and flags tabs show it directly."

#: No model at all: the offline stand-in answered. The only one of the three
#: that is about configuration, and the only one this sentence used to be true
#: of - it was printed for all three, so a gateway error and a model that ran
#: out of room both reported themselves as a platform nobody had set up. A
#: report that names the wrong fault is worse than one that names none: it sends
#: whoever reads it to a setting that is already correct.
_NO_MODEL = f"There is no model configured to answer questions about a case. {_ELSEWHERE}"


#: Exception types that mean the request never got an answer.
#:
#: Named rather than imported, because this module holds no provider knowledge
#: and an adapter's exception classes are exactly that. The adapter normalises
#: what it caught into `LLMRequestError`; these are the shapes a transport
#: failure arrives in when something else raised first.
_UNREACHED = frozenset(
    {
        "LLMRequestError",
        "ConnectError",
        "ConnectTimeout",
        "ReadTimeout",
        "WriteTimeout",
        "PoolTimeout",
        "TimeoutException",
        "RemoteProtocolError",
        "TransportError",
    }
)


def _call_failed(kind: str) -> str:
    """A model is configured and the call to it raised.

    "A model is configured" rather than "I reached a model", because the two are
    not the same and this covers both: a gateway that refused the request was
    reached, and one that is not listening was not. What holds either way is that
    something is configured - so this is a deployment's trouble to fix, and not
    the empty configuration the old wording sent people to look for.

    A transport failure says so and says to try again, because for once that is
    real advice: the adapter has already made three attempts with a wait between
    them, so a failure that survived those is either a gateway that is down or a
    network that is not carrying - and the auditor's own next attempt is a
    minute later, which is the one thing that might have changed.
    """
    if kind in _UNREACHED:
        return (
            f"I could not get through to the model - three attempts, none of them answered "
            f"({kind}). Asking again in a minute is worth trying; if it keeps happening the "
            f"gateway or the network is down rather than anything being misconfigured. "
            f"{_ELSEWHERE}"
        )
    return (
        f"A model is configured for this and the call to it failed ({kind}). That is this "
        f"deployment's trouble rather than anything about this case. {_ELSEWHERE}"
    )


def _not_an_object(result: CompletionResult) -> str:
    """A model answered, and not with something that could be read.

    The reason comes from `why_not_an_object`, which separates an answer cut off
    mid-sentence from a budget spent entirely on reasoning with nothing written -
    two faults that arrive identically and are fixed in opposite directions. It
    was built for the round's own hypotheses and the chat never used it, so every
    one of these arrived here as "no model configured".
    """
    return (
        f"A model answered but not in a shape I could read. {_ELSEWHERE}\n\n"
        f"{why_not_an_object(result.text, result.finish_reason)}"
    )


@dataclass(frozen=True, slots=True)
class _Failed:
    """A completion call that raised, carrying the exception's type and no more.

    The type, never the message: a gateway's error text quotes the request back,
    and a question about a case carries the taxpayer's figures with it.
    """

    kind: str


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

    # Everything the model was handed that did not come from a tool, as one
    # string: the case snapshot, the auditor's own words and the conversation so
    # far. A provision named in any of them is one somebody put in front of it;
    # a provision named in none of them, and in nothing a search returned, is
    # one it supplied from memory.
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

    # What the model may go and look at, if the deployment's model takes tools.
    #
    # Checked rather than assumed. Capabilities are configuration here - a
    # HUMAIN deployment cannot be interrogated for its feature set - so sending
    # tools to a model that has not declared them is a failed call, and a failed
    # call is the whole chat dark. Where they are not declared the answer comes
    # from the snapshot and the `measurements` path below, which is weaker and
    # says so rather than being silently the same.
    offered: tuple[dict[str, Any], ...] = ()
    if Capability.TOOL_CALLING in llm.model_for(ModelRole.CASE_CHAT).capabilities:
        offered = schemas_for(ToolCapability.CHAT)

    # Declared is not the same as true.
    #
    # An operator declares what a model can do because a deployment cannot be
    # interrogated for it, and a declaration can be wrong - a small model behind
    # a gateway that advertises the OpenAI protocol and rejects the tools
    # parameter, a model swapped under a config nobody revisited. Without this,
    # being wrong costs every question on the panel: the call fails, and the
    # auditor is told there is no model configured, which is false and reads as
    # an outage rather than as a setting.
    #
    # So a rejection costs the looking and not the answer. It is recorded rather
    # than swallowed - a limitation that is visible is a limitation, and one
    # that is silent is the false pass - and the readiness screen reports the
    # same thing before anybody asks a question.
    refused_tools = False

    # The calls the model has already been shown as part of the conversation.
    # Everything else goes in the prompt - which is how the arithmetic computed
    # before any model call reaches a model that never asked for it, and how a
    # measurement reaches one whose deployment cannot take tools at all.
    carried: set[int] = set()
    exchange: list[Message] = []

    correction = ""
    measured = False
    looked = 0
    # The guards the investigator's output passes, over however much looking the
    # question needed. An answer here is read and acted on exactly as a finding
    # is, and a figure nobody measured is no more acceptable for being
    # conversational.
    #
    # Two *answers*, and it stays two. A rejected answer is worth one retry,
    # because the prompt already forbids calculating and a model that did it
    # anyway is usually recoverable by being told which figure was rejected -
    # which the guard names, and without which the auditor gets nothing back
    # from a legitimate question every time they ask it. Never more than one:
    # asking until something passed would turn a guard that catches invention
    # into a filter that hides it, and the answer it finally let through would
    # be the least examined one.
    #
    # Looking things up spends from its own budget, not from this one. A call
    # that came back asking for a figure produced no answer, and charging it
    # against the answers would mean a question that needed two searches got one
    # attempt at being right.
    #
    # Termination is structural rather than hoped for. Each pass either spends a
    # lookup or produces an answer, both bounded; and once the lookups are gone
    # the tools stop being offered, so asking for one stops being expressible
    # rather than being refused in prose a model may argue with.
    attempted = 0
    while attempted < ANSWERS_PER_QUESTION:
        available = offered if looked < LOOKUPS_PER_QUESTION else ()
        result = await _complete(
            llm,
            context,
            text,
            history,
            tools,
            exchange=exchange,
            carried=carried,
            tools_offered=available,
            # Said from `offered` rather than from `available`, because the two
            # differ in a way the model must not confuse: no tools on this
            # deployment, and no rounds left on this question, both arrive here
            # as an empty tuple on the wire and mean opposite things. Told the
            # first when the second is true, a model answers as though the case
            # were all there was, having already looked three times.
            lookups=_lookups_line(offered, LOOKUPS_PER_QUESTION - looked),
            correction=correction,
        )
        if isinstance(result, _Failed) and available and not refused_tools:
            # A raised call on the first request that carried tools. This is what
            # a model rejecting the tools parameter looks like from here, and
            # recovering from it comes before reporting it: the answer from the
            # case data alone is worth more than a sentence about the failure.
            #
            # On `_Failed` rather than on None, which is what it was when a
            # raised call and an absent model shared one return value. Separating
            # them broke this until the tests said so - the recovery is the
            # reason the distinction has to be made here rather than only at the
            # point of reporting.
            #
            # Once, and only for the first call that carried them: a model that
            # rejected the declaration will reject it every time, and asking
            # again with the same tools is a second failed call for one answer.
            refused_tools = True
            offered = ()
            tools.record(
                ToolCall(
                    tool="tool_calling",
                    arguments={},
                    ok=False,
                    error=(
                        "This deployment declares tool calling, and the model refused the "
                        "request carrying it. Answered from the case data alone, without "
                        "looking anything up. LLM_CAPABILITIES names a capability the "
                        "configured model does not have."
                    ),
                )
            )
            continue
        if isinstance(result, _Failed):
            return Answer(body=_call_failed(result.kind), tool_calls=tools.calls, unanswered=True)
        if result is None:
            return Answer(body=_NO_MODEL, tool_calls=tools.calls, unanswered=True)

        # It asked to look something up rather than answering.
        #
        # The request goes back into the conversation verbatim beside its
        # results, which is the part that makes this a loop rather than a single
        # call repeated: a model that cannot see what it asked for asks for it
        # again, and a model that cannot see what came back answers as though it
        # had never asked.
        if result.tool_calls and available:
            looked += 1
            exchange.append(asked_for_tools(result.tool_calls, result.text))
            exchange.extend(await _look(tools, result.tool_calls, carried))
            continue

        payload = _payload(result)
        if payload is None:
            # A model answered and it could not be read. Which of the two ways
            # that happens - cut off, or the whole budget spent thinking -
            # decides what to change, and they are fixed in opposite directions.
            return Answer(body=_not_an_object(result), tool_calls=tools.calls, unanswered=True)
        if payload.get("stand_in"):
            # The offline adapter. The one case that really is a configuration.
            return Answer(body=_NO_MODEL, tool_calls=tools.calls, unanswered=True)

        # What the model asked to have computed, before it answers.
        #
        # The path for a deployment whose model takes no tools, and still the
        # path a model may take where one does. An auditor asking to reconcile
        # three figures is asking for that bridge, and the catalogue holds the
        # pairs somebody wrote in advance - so without this the only honest
        # answer available was about the wrong comparison.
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
        # The whole result of every call that worked, nested rows and all.
        # `check_numbers` walks it. Flattening one level here is what made the
        # guard reject the taxpayer's own declared figures: every tool that
        # returns rows returns them as a list, and one level down is where all
        # the money is.
        allowed = [call.result for call in tools.calls if call.ok and call.result]
        retrieved = json.dumps([call.as_dict() for call in tools.calls], default=str, ensure_ascii=False)
        checked = _check(payload, context, allowed=allowed, shown=shown, retrieved=retrieved)

        if checked.clean:
            body = _body(checked.lead, checked.kept)
            return Answer(
                body=body,
                citations=_resolvable(payload.get("citations"), context),
                tool_calls=tools.calls,
                unanswered=bool(payload.get("answered") is False) or not body,
                model=llm.model_for(ModelRole.CASE_CHAT).model,
                prompt_version=prompts.CASE_CHAT.version,
            )
        if attempted == 1:
            # A whole clean answer beats a salvaged one, so the retry comes first
            # and gets every complaint, not only the ones that cost a point.
            correction = prompts.CASE_CHAT_CORRECTION.format(problem=checked.whole().summary())

    # Twice is enough, and what is left is shown rather than thrown away.
    #
    # It used to be all or nothing: one refused figure withheld the answer
    # entirely, so a reply with four sound points and one bad percentage read the
    # same as a reply that was wrong throughout, and an auditor learns from that
    # to stop asking. A point is a claim that stands alone - that is what made it
    # a point - so the ones that hold are shown and the ones that do not are
    # named as missing.
    #
    # Declared, never quietly dropped. Four findings shown where there were five
    # reads as the whole picture, and that omission would be this platform's own
    # failure mode reached through the door marked helpfulness.
    #
    # The lead is different and is not salvageable. It is the answer; a lead
    # resting on a figure that was refused has nothing underneath it, and showing
    # its points beneath a sentence nobody may read would be worse than the
    # refusal. There the whole thing goes, as before.
    if checked.salvageable:
        return Answer(
            body=_body(checked.lead, checked.kept, _withheld(checked.dropped)),
            citations=_resolvable(payload.get("citations"), context),
            tool_calls=tools.calls,
            # Answered: what is shown was checked and holds. The note says what
            # is not there, which is the honest shape of a partial answer.
            unanswered=False,
            model=llm.model_for(ModelRole.CASE_CHAT).model,
            prompt_version=prompts.CASE_CHAT.version,
        )

    return Answer(
        body=_refused(checked.whole(), looked=looked, could_look=bool(offered)),
        tool_calls=tools.calls,
        unanswered=True,
        model=llm.model_for(ModelRole.CASE_CHAT).model,
        prompt_version=prompts.CASE_CHAT.version,
    )


def _refused(report: GuardReport, *, looked: int, could_look: bool) -> str:
    """What the auditor reads when two drafts in a row failed the guards.

    Three parts, and the third is the one that was missing. What happened; what
    the draft did, in words they can check against the case; and why it is
    likely to have happened here, which is the only part that tells them whether
    to change something or ask differently.

    That last part is not a guess about the model. It is read off what this
    question actually had available: an answer that could not look anything up
    had to produce its figures from a summary, and saying so turns "the AI got
    it wrong again" into a setting somebody can go and change.
    """
    if could_look and looked:
        why = (
            "It looked things up and still reached for figures beyond what came back. "
            "Asking for one thing at a time usually settles it."
        )
    elif could_look:
        why = (
            "It answered without looking anything up, though it could have. "
            "Asking for a specific figure - what the exports came to, what a rule says - "
            "makes it measure rather than estimate."
        )
    else:
        why = (
            "It could not look anything up on this deployment, so every figure had to come "
            "from the case summary or from working one out - and working one out is what the "
            "guards refuse. Enabling tool calling for the configured model would let it "
            "measure instead."
        )
    return (
        "I drafted an answer and have not shown it, because parts of it were not in this "
        f"case.\n\n{report.explain()}\n\n{why}"
    )


async def _look(
    tools: ToolContext,
    requested: tuple[ToolRequest, ...],
    carried: set[int],
) -> list[Message]:
    """Runs what the model asked for, and answers every request it made.

    Every one, including the ones past the cap. A provider that is handed an
    assistant turn with four requests and a reply answering three rejects the
    whole conversation, so a cap enforced by dropping a request would not slow a
    talkative model down - it would take the auditor's question out entirely, and
    only on the questions that needed the most looking.

    So the surplus is refused rather than dropped, and recorded as a refusal, so
    the trail under the answer shows the ceiling being reached instead of showing
    nothing. `invoke` enforces the allow-list and never raises: a tool this
    capability may not call, or a name that does not exist, comes back as a
    refusal the model can act on.
    """
    out: list[Message] = []
    for position, request in enumerate(requested):
        if position < TOOLS_PER_LOOKUP:
            ran = await invoke(tools, ToolCapability.CHAT, request.name, request.arguments)
        else:
            ran = ToolCall(
                tool=request.name,
                arguments=dict(request.arguments),
                ok=False,
                error=(
                    f"Not run: {len(requested)} tools were asked for in one go and "
                    f"{TOOLS_PER_LOOKUP} is the limit. Ask for the ones the answer needs."
                ),
            )
            tools.record(ran)
        carried.add(len(tools.calls) - 1)
        out.append(tool_result(request.id, _as_answer(ran)))
    return out


def _as_answer(call: ToolCall) -> str:
    """One tool's result as the model reads it.

    The tool and its arguments are left out: the model asked, so it knows. What
    it does not know is whether the call ran, and a refusal that arrives looking
    like an empty result is one a model reports as an absence in the case.
    """
    body: dict[str, Any] = {"ok": call.ok}
    if call.ok:
        body["result"] = dict(call.result) if call.result is not None else {}
    else:
        body["error"] = call.error
    return json.dumps(body, default=str, ensure_ascii=False)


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
    *,
    exchange: Sequence[Message] = (),
    carried: set[int] | None = None,
    tools_offered: tuple[dict[str, Any], ...] = (),
    lookups: str = "",
    correction: str = "",
) -> CompletionResult | _Failed | None:
    """One model call. Returns None when no model answered.

    Returns the result rather than a parsed object, because a turn that asked to
    look something up has no object in it: the whole reply is the request, and
    parsing it first was what made the request invisible.

    ``exchange`` is the requests and results so far, and goes after the prompt in
    the order they happened. ``correction`` is empty on the first attempt and
    carries the guard's own account of what was wrong on the second.
    """
    recent = list(history)[-HISTORY_TURNS:]
    seen = carried or set()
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
                # Only the calls the conversation below does not already carry.
                # A result stated twice is a result a model reads as two, and
                # the one place that reliably matters is a count.
                tool_results=json.dumps(
                    [call.as_dict() for index, call in enumerate(tools.calls) if index not in seen],
                    default=str,
                ),
                probe_spec=spec_language(),
                lookups=lookups,
                history="\n".join(f"{turn.role}: {turn.body}" for turn in recent) or "Nothing yet.",
                question=question,
                correction=correction,
            )
            + list(exchange),
            requires=requires(Capability.JSON_OUTPUT),
            json_output=True,
            tools=tools_offered,
            context=CallContext(
                agent="case_chat",
                case_id=context.case.case_number,
                prompt_version=prompts.CASE_CHAT.version,
            ),
        )
    except Exception as failure:
        # The type is enough to act on and is safe to show; see `_Failed`.
        return _Failed(type(failure).__name__)
    return result


#: How a point is marked in the body, and the only marker the panel looks for.
#:
#: The body stays one string because that is what the guards read, what the
#: conversation carries forward and what is stored - a second field would have
#: to be checked, remembered and migrated, and would let a point reach an
#: auditor without passing a guard.
POINT = "- "

#: Points carried from one answer. Enough for a case's open issues; past it the
#: auditor is reading a list rather than an answer, and the lead said the thing
#: that mattered.
MAX_POINTS = 12


@dataclass(frozen=True, slots=True)
class _Checked:
    """One drafted answer with each part judged on its own.

    The lead and the points are checked separately because they can be salvaged
    separately. A point is a claim that stands alone - that is what made it a
    point - so one carrying a figure the case does not hold can be dropped while
    its neighbours stand. The lead cannot: it is the answer, and an answer whose
    own sentence rests on a figure that was refused has nothing left to show.
    """

    lead: str
    kept: tuple[str, ...]
    #: One report per dropped point, in the order they were written.
    dropped: tuple[GuardReport, ...]
    #: The lead's own report, clean or not.
    lead_report: GuardReport

    @property
    def clean(self) -> bool:
        return self.lead_report.clean and not self.dropped

    @property
    def salvageable(self) -> bool:
        """Something survived worth showing.

        A clean lead is the whole requirement. Every point may have gone and the
        lead still answers the question - it is the sentence written to be read
        on its own.
        """
        return self.lead_report.clean and bool(self.lead.strip())

    def whole(self) -> GuardReport:
        """Every complaint at once, for the correction and for the refusal."""
        report = self.lead_report
        for dropped in self.dropped:
            report = report.merge(dropped)
        return report


def _check(
    payload: dict[str, Any],
    context: CaseContext,
    *,
    allowed: list[Any],
    shown: str,
    retrieved: str,
) -> _Checked:
    """The four guards over the lead and over each point, separately."""

    def judge(text: str) -> GuardReport:
        return (
            check_numbers(text, context, extra=allowed)
            # The tool results here as well. A figure the VAT return files in a
            # VAT column is tax on the taxpayer's own declaration, and without
            # this the guard judged it only by whatever the snapshot happened to
            # carry under the same value - which refused an answer for calling
            # the taxpayer's VAT "tax".
            .merge(check_basis(text, context, extra=allowed))
            .merge(check_references(text, context))
            .merge(check_regulation(text, f"{shown}\n{retrieved}"))
        )

    lead = str(payload.get("answer", "")).strip()
    kept: list[str] = []
    dropped: list[GuardReport] = []
    for point in _points(payload, lead):
        report = judge(point)
        if report.clean:
            kept.append(point)
        else:
            dropped.append(report)
    return _Checked(lead=lead, kept=tuple(kept), dropped=tuple(dropped), lead_report=judge(lead))


def _withheld(dropped: tuple[GuardReport, ...]) -> str:
    """The line that says something is missing from what follows.

    Said rather than left out, and this is the whole reason point-level
    withholding is honest. Four findings shown where there were five reads as
    the complete picture, and an auditor acting on it has been misled by an
    omission nobody declared - which is the failure the whole platform is built
    against, arriving through the door marked helpfulness.
    """
    count = len(dropped)
    what = "One point is" if count == 1 else f"{count} points are"
    report = dropped[0]
    for other in dropped[1:]:
        report = report.merge(other)
    return f"{what} not shown here. {report.explain()}"


def _laid_out(payload: dict[str, Any]) -> str:
    """The lead and the points as one body, laid out here rather than by a model.

    Asking a model to format its own answer is asking it to hold a layout rule
    in mind while it reasons about an audit, and it loses. Told to lead and then
    give one line per point, it produced two hundred and fifty words in a single
    paragraph with three findings inside semicolons - twice, at two different
    versions of the wording.

    So the model says what the points *are* and this says how they read. The
    same division as everywhere else here: the model chooses the question, the
    engine answers it; the model chooses the content, Python lays it out. A rule
    that cannot be forgotten is better than one that is merely stated.

    Anything the model marked up itself is stripped. It is told not to, and a
    dash it adds anyway would otherwise arrive doubled.
    """
    lead = str(payload.get("answer", "")).strip()
    return _body(lead, _points(payload, lead))


def _points(payload: dict[str, Any], lead: str) -> tuple[str, ...]:
    """The points the model offered, cleaned and bounded, before any judging.

    Separate from laying them out because each is judged on its own now, and a
    point that fails is dropped rather than costing the answer. Reading them out
    once, here, is what keeps the checker and the layout agreeing on what a point
    is - the alternative was parsing them back out of the body they had been
    joined into.
    """
    raw = payload.get("points")
    points: list[str] = []
    for item in raw if isinstance(raw, list) else []:
        text = _unmarked(str(item))
        if text and text != lead:
            points.append(text)
        if len(points) == MAX_POINTS:
            break
    return tuple(points)


def _body(lead: str, points: tuple[str, ...], note: str = "") -> str:
    """The lead, the points and any note about what is missing, as one string.

    The note goes last. A point that could not be shown is a caveat on what is
    above it, and a caveat read before the thing it qualifies is read twice.
    """
    blocks = [block for block in (lead, "\n".join(f"{POINT}{point}" for point in points)) if block]
    if note:
        blocks.append(note)
    return "\n\n".join(blocks)


#: Leading bullet, dash, asterisk or number a model added of its own accord.
_MARKED = re.compile(r"^\s*(?:[-*\u2022\u00b7]+|\d+[.)])\s*")


def _unmarked(text: str) -> str:
    """One point with any markup the model added of its own accord removed."""
    return _MARKED.sub("", text.strip()).strip()


def _payload(result: CompletionResult) -> dict[str, Any] | None:
    """The object the model answered with, or None when it did not answer one.

    A stand-in answer is not None: it parses, and it says which adapter produced
    it. Collapsing the two here is what let "no model configured" be printed for
    a model that had answered - the caller reads `stand_in` itself now.
    """
    return parse_object(result.text)


def _lookups_line(offered: tuple[dict[str, Any], ...], left: int) -> str:
    """What the model may go and look at on this call, in plain words.

    Three states, not two, and the third is the one worth being careful about.
    Nothing to look with; something to look with and rounds left; something to
    look with and the rounds spent. The last two are the same empty tuple on the
    wire, so this is said from what the deployment supports rather than from what
    this call carries.

    Said per call rather than in the system prompt, because it changes per call
    and because it differs by deployment: capabilities are configuration here, so
    whether a model can be handed tools at all is not something the prompt can
    assume. A model told it has tools when it has none writes a request nothing
    will run and answers nothing; one told it has none when it has them declines
    a question it could have settled.
    """
    if not offered:
        return (
            "No tools are available on this deployment: the model configured for this case "
            "has not declared tool calling. Where you need a figure the case data does not "
            "carry, return 'measurements' as described above. You cannot read the regulation, "
            "so do not name an article."
        )
    names = ", ".join(sorted(str(tool.get("name", "")) for tool in offered))
    if left <= 0:
        return (
            "You have used every round of looking things up for this question. Answer from the "
            "case data and the results above. Where they do not settle it, say what is missing."
        )
    return (
        f"You may look things up before you answer, by calling these tools: {names}. "
        f"Rounds of looking left, including this one: {left}. Ask for everything one round "
        f"needs at once, up to {TOOLS_PER_LOOKUP} tools, and stop looking once you can answer - "
        "the auditor is waiting on the answer, not on the search."
    )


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
