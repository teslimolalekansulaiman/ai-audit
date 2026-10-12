"""The investigator: the whole case, explored with the platform's own measurements.

Every other way a question opens here needs somebody to have written it down
first - a rule, a bridge, an article, a description worth reading, a total set
beside another total. None of them does what an auditor does in the first hour
with a file, which is to read the case as a whole and follow what it shows. A
statement whose receipts are a hundred times the declared sales, nearly all
from one party and nearly all paid straight out to another, breaks no rule and
needs no keyword. What it needs is somebody to ask who the money came from,
whether it stays, and what would have to be true for the figures to sit where
they do - and then to ask the next question the answer raises.

So this gives a model the case as Python counted it and lets it explore. It
asks; the engine answers. Each answer is a *look*, numbered and on the record,
and what it finally reports - the patterns it found, the explanations that
would fit each, what would tell them apart and what to ask the taxpayer for -
opens questions that go through the same gate as every other: a test committed
to before it runs, a challenger, and an auditor.

Four properties hold it to something an auditor can argue with, and none of
them is a prompt instruction.

**The figures are Python's.** Every number in the report is checked against
the brief and against what the looks returned, exactly as returned; a model
that wants a difference or a share asks for it. A report quoting a figure
nobody computed is sent back once with the figure named, and what still does
not hold is withheld - counted, never silently dropped.

**It explores; it does not write.** The looks are read-only by construction.
A question asked while looking around is not filed as a probe, and the tests it
commits to are proposed later, by the questions it opens. A relationship its
report proposes - two sides it reasoned belong together, either side summing
several documents - is filed by the round once the guard has read it, as a
proposal the auditor confirms, and measured by the engine every time it is
shown.

**It frames; it does not explain.** A fact about what the case looks like is
recorded only with the evidence it cites, and never as a reason a measured
difference needs no explaining. Where it changes what to ask, it names the
question it raised.

**It is bounded.** Replies, looks per reply and looks in all are capped, and
once the looks are spent the model is told so and has to report.

**It weighs the evidence; it does not invent the dependencies.** Which document
each line of the return is normally tested against is worked out in Python from
the line. The investigator is shown those candidates and decides, for this case,
whether each is actually required - with a reason, from the return, what the
taxpayer is registered to do, why the case was opened and what it already holds
- and may add evidence a line needs that no dependency names. What it sets aside
stays on the plan with its reason for the auditor to overrule.

**It is not told what to find.** No list of patterns, no sector, no taxpayer.
The brief says what the case holds and what the checks could not test; what is
worth asking about it is the investigator's judgement, and the alternatives it
has to name beside every hypothesis are what keep that judgement honest.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from typing import Any

from ..domain.documents import DocumentKind
from ..llm import CallContext, Capability, LLMService, Message, ModelRole, Role, requires, user
from ..llm.reading import why_not_an_object
from ..probes.spec import Probe, ProbeOrigin, ProbeShape, SpecError
from . import prompts
from .context import CaseContext
from .guards import GuardReport, check_basis, check_numbers, check_regulation, renderings, scalars
from .parsing import clip, parse_object
from .tools import Capability as ToolCapability
from .tools import ToolCall, ToolContext, invoke, tools_for

#: Model replies in one investigation, counting the report. Each reply that
#: looks is followed by another, so this bounds the conversation however the
#: looks are spread across it.
MAX_REPLIES = 8

#: Looks one reply may ask for, and looks in all.
PER_REPLY = 6
BUDGET = 24

#: What one report may carry. A model given room fills it; an auditor reads a
#: handful of well-founded questions and skims a list.
MAX_HYPOTHESES = 5
MAX_REQUESTS = 8
#: Relationships one report may propose, and facts it may record. Each
#: relationship is a comparison the auditor is asked to confirm, and a page of
#: them is a page nobody confirms.
MAX_RELATIONSHIPS = 4
MAX_FACTS = 5
#: Decisions one report may take on the documents the return's lines call for,
#: and documents it may add. Every candidate fits under the first; the second
#: is for what no dependency names, and a long list of those is a checklist.
MAX_DECISIONS = 40
MAX_ADDITIONS = 6

#: The priorities a decision or an addition may carry. A priority and a reason,
#: never a confidence.
PRIORITIES: tuple[str, ...] = ("CRITICAL", "HIGH", "MEDIUM", "LOW")

#: Characters kept of one field of the report. A guard against a runaway
#: answer rather than an editor, so it cuts where a sentence ends - see
#: :func:`app.ai.parsing.clip`.
_TEXT = 900
#: The two fields that carry the report's reasoning - what may be going on,
#: and the case summary - are its substance, and case 8's statement ran past
#: the shorter cap by a sentence.
_LONG = 2400

#: Characters of one look's result put back into the conversation. A result is
#: bounded by its tool already; this is the backstop for one that is not.
_RESULT_CHARS = 7000

#: The tools the investigator explores with. Every one reads and none writes:
#: ``run_probe`` files what it measures as a proposal, and a question asked
#: while looking around is not a proposal. Named rather than read off the
#: capability so that a tool added to the investigator later joins the
#: exploration only when somebody decides it should.
EXPLORING: tuple[str, ...] = (
    "bank_movements",
    "bank_pattern",
    "bank_lines",
    "measure",
    "vat_return_boxes",
    "trial_balance",
    "sample_rows",
    "rule_exceptions",
    "reading_answers",
    "check_arithmetic",
    "outstanding_requests",
)

#: The agent name the calls are traced under.
AGENT = "case_investigation"


class Nature(StrEnum):
    """What kind of open question a hypothesis is.

    Not a severity and not a verdict: four shapes an open question takes,
    because what the auditor does next differs between them. A pattern is
    put to a test and to the taxpayer; an unexplained difference wants the
    reconciling evidence; unplaced money wants its nature established before
    any comparison can use it; an evidence gap wants the missing evidence.
    """

    PATTERN = "PATTERN"
    UNEXPLAINED_DIFFERENCE = "UNEXPLAINED_DIFFERENCE"
    UNPLACED = "UNPLACED"
    EVIDENCE_GAP = "EVIDENCE_GAP"


#: What each nature reads as on the screen, where the open question is shown.
NATURE_LABELS: dict[Nature, str] = {
    Nature.PATTERN: "AI-identified hypothesis",
    Nature.UNEXPLAINED_DIFFERENCE: "Further evidence required",
    Nature.UNPLACED: "Unplaced - its nature has to be established",
    Nature.EVIDENCE_GAP: "Evidence completeness issue",
}


@dataclass(frozen=True, slots=True)
class Look:
    """One thing the investigator asked to see, and what came back."""

    ref: str
    tool: str
    arguments: Mapping[str, Any]
    why: str
    call: ToolCall

    @property
    def ok(self) -> bool:
        return self.call.ok

    def as_dict(self) -> dict[str, Any]:
        return {
            "ref": self.ref,
            "tool": self.tool,
            "arguments": dict(self.arguments),
            "why": self.why,
            "ok": self.call.ok,
            "result": dict(self.call.result) if self.call.result is not None else None,
            "error": self.call.error,
        }


@dataclass(frozen=True, slots=True)
class Lead:
    """One hypothesis the investigator reported, as it survived the checks."""

    key: str
    title: str
    nature: Nature
    statement: str
    #: Which look, or the brief, shows what - in the investigator's words,
    #: with the figures checked.
    evidence: tuple[tuple[str, str], ...]
    alternatives: tuple[str, ...]
    would_settle_it: str
    documents: tuple[DocumentKind, ...]
    #: What is at stake, where the investigator named a figure and a look
    #: returned it. Never a figure only the model stated.
    at_stake: Decimal | None = None
    at_stake_from: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "title": self.title,
            "nature": self.nature.value,
            "nature_label": NATURE_LABELS[self.nature],
            "statement": self.statement,
            "evidence": [{"look": ref, "shows": shows} for ref, shows in self.evidence],
            "alternatives": list(self.alternatives),
            "would_settle_it": self.would_settle_it,
            "documents": [kind.value for kind in self.documents],
            "at_stake": format(self.at_stake, "f") if self.at_stake is not None else None,
            "at_stake_from": self.at_stake_from,
        }


@dataclass(frozen=True, slots=True)
class Ask:
    """One thing the investigator proposes asking the taxpayer for.

    A priority and a reason, never a confidence: both are things an auditor
    can argue with, and a model's "HIGH certainty" is not.
    """

    ask: str
    #: DOCUMENT or INFORMATION - the two shapes a request item takes.
    kind: str
    document: DocumentKind | None
    why: str
    priority: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "ask": self.ask,
            "kind": self.kind,
            "document": self.document.value if self.document else None,
            "why": self.why,
            "priority": self.priority,
        }


@dataclass(frozen=True, slots=True)
class Relationship:
    """A comparison the investigator proposes the case needs, as the engine will run it.

    The investigator writes which populations make up each side - several
    documents on either, where that is what the two sides are - and never a
    figure. It is filed as a proposal for the auditor to confirm, and Python
    measures both sides every time it is shown.
    """

    title: str
    question: str
    #: What in the brief or the looks makes the two sides belong together.
    why: str
    probe: Probe

    def as_dict(self) -> dict[str, Any]:
        return {
            "title": self.title,
            "question": self.question,
            "why": self.why,
            "measures": self.probe.describe(),
            "spec": self.probe.to_json(),
        }


@dataclass(frozen=True, slots=True)
class Framing:
    """A fact that frames the case, with what shows it.

    Context and never an explanation. That a case looks like a project under
    construction says why its books carry work in progress; it does not say
    why the work in progress exceeds the purchases recorded, and a framing
    fact used that way would explain a measured difference away without a
    single document. So a fact stands only on evidence it cites, and where it
    changes what to ask, it names the question it raises.
    """

    fact: str
    evidence: tuple[tuple[str, str], ...]
    #: The title of a hypothesis in the same report that this fact leads to.
    raises: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "fact": self.fact,
            "evidence": [{"look": ref, "shows": shows} for ref, shows in self.evidence],
            "raises": self.raises,
        }


@dataclass(frozen=True, slots=True)
class EvidenceDecision:
    """The investigator's judgement on one document a line of the return calls for.

    Whether it is actually required on this case, and why; and a different
    priority where it gives one, with the same reason. The candidate is named
    as the brief names it - ``<line>|<DOCUMENT>`` - so a decision cannot land
    on a document nothing proposed.
    """

    candidate: str
    required: bool
    why: str
    #: Empty where the engine's priority stands.
    priority: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "candidate": self.candidate,
            "required": self.required,
            "why": self.why,
            "priority": self.priority,
        }


@dataclass(frozen=True, slots=True)
class EvidenceAddition:
    """Evidence a line of the return needs on this case that no dependency names."""

    population: str
    document: DocumentKind
    why: str
    priority: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "population": self.population,
            "document": self.document.value,
            "why": self.why,
            "priority": self.priority,
        }


@dataclass(slots=True)
class Weighing:
    """What the investigator made of the evidence the return's lines call for."""

    decisions: list[EvidenceDecision] = field(default_factory=list)
    additions: list[EvidenceAddition] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "decisions": [decision.as_dict() for decision in self.decisions],
            "additional": [addition.as_dict() for addition in self.additions],
        }


@dataclass(slots=True)
class Inquiry:
    """What one investigation produced, including the nothing."""

    leads: list[Lead] = field(default_factory=list)
    asks: list[Ask] = field(default_factory=list)
    summary: str = ""
    context: list[Framing] = field(default_factory=list)
    relationships: list[Relationship] = field(default_factory=list)
    weighing: Weighing = field(default_factory=Weighing)
    looks: list[Look] = field(default_factory=list)
    #: Why no report came back, where none did.
    declined: str = ""
    #: True when the offline stand-in answered rather than a model.
    stand_in: bool = False
    #: Hypotheses, asks and notes the guard withheld, and why.
    withheld: int = 0
    withheld_because: str = ""
    replies: int = 0

    @property
    def reported(self) -> bool:
        return not self.declined

    def as_dict(self) -> dict[str, Any]:
        """The report as it is kept on the run."""
        return {
            "kind": AGENT,
            "summary": self.summary,
            "context": [fact.as_dict() for fact in self.context],
            "relationships": [relationship.as_dict() for relationship in self.relationships],
            "hypotheses": [lead.as_dict() for lead in self.leads],
            "requests": [ask.as_dict() for ask in self.asks],
            "evidence": self.weighing.as_dict(),
            "looks": len(self.looks),
            "replies": self.replies,
            "declined": self.declined,
            "stand_in": self.stand_in,
            "withheld": self.withheld,
            "withheld_because": self.withheld_because,
        }


# ---------------------------------------------------------------- the work
async def investigate(
    llm: LLMService,
    tools: ToolContext,
    *,
    context: CaseContext,
    brief: str,
    case_ref: str,
    round_number: int,
    candidates: Collection[str] = (),
    populations: Collection[str] = (),
) -> Inquiry:
    """Explores the case and reports. Never raises for a model's failings.

    A model that cannot be reached, cannot follow the protocol or reports
    nothing the guard admits returns an inquiry saying which - the caller
    decides what to do instead, and the record says what happened.

    ``candidates`` are the documents the return's lines call for, as the brief
    names them, and ``populations`` the lines themselves: the only things a
    decision or an addition in the report may name.
    """
    inquiry = Inquiry()
    messages = prompts.CASE_INVESTIGATION.render(
        case_id=case_ref,
        stage=_stage(round_number),
        brief=brief,
        tools=catalogue(),
        per_reply=PER_REPLY,
        budget=BUDGET,
        max_hypotheses=MAX_HYPOTHESES,
        max_requests=MAX_REQUESTS,
        max_relationships=MAX_RELATIONSHIPS,
        max_facts=MAX_FACTS,
        max_additions=MAX_ADDITIONS,
        kinds=", ".join(kind.value for kind in DocumentKind),
    )
    corrected = False
    unreadable = False

    while inquiry.replies < MAX_REPLIES:
        result = await llm.complete(
            role=ModelRole.AUDIT_REASONING,
            messages=messages,
            requires=requires(Capability.JSON_OUTPUT),
            json_output=True,
            json_schema=REPLY_SCHEMA,
            context=CallContext(
                agent=AGENT, case_id=case_ref, prompt_version=prompts.CASE_INVESTIGATION.version
            ),
        )
        inquiry.replies += 1
        last = inquiry.replies >= MAX_REPLIES
        payload = parse_object(result.text)

        if payload is not None and payload.get("stand_in"):
            inquiry.stand_in = True
            inquiry.declined = "No model was reached - the offline stand-in answered."
            return inquiry

        if payload is None or not _is_reply(payload):
            if unreadable or last:
                inquiry.declined = (
                    "The investigator's reply could not be read as a look or a report. "
                    + why_not_an_object(result.text, result.finish_reason)
                )
                return inquiry
            # Once. A model that answered in prose has usually understood the
            # task and missed the format, and is worth telling; one that does it
            # twice is not going to stop.
            unreadable = True
            messages = [*messages, _said(result.text), user(prompts.CASE_INVESTIGATION_UNREADABLE.format())]
            continue

        report = payload.get("report")
        if isinstance(report, Mapping):
            accepted, problems = _accept(
                report,
                inquiry.looks,
                context=context,
                brief=brief,
                candidates=frozenset(candidates),
                populations=frozenset(populations),
            )
            if problems.breaches and not corrected and not last:
                # Told once, by name, which figures were not anybody's - and
                # given the looks to compute them if the report needs them. A
                # second refusal is the answer: asking until something passes
                # would make the guard a filter that hides invention.
                corrected = True
                messages = [
                    *messages,
                    _said(result.text),
                    user(
                        prompts.CASE_INVESTIGATION_CORRECTION.format(
                            problem=problems.summary(), remaining=_left(inquiry)
                        )
                    ),
                ]
                continue
            _fill(inquiry, accepted)
            return inquiry

        # A reply asking to look. Whatever the budget leaves of it runs; what
        # it does not is refused by name rather than dropped, so the model
        # knows which of its questions went unanswered.
        wanted = [item for item in payload.get("looks") or [] if isinstance(item, Mapping)]
        if not wanted:
            if last:
                break
            messages = [*messages, _said(result.text), user(prompts.CASE_INVESTIGATION_UNREADABLE.format())]
            continue
        ran = await _look(tools, wanted, inquiry)
        spent = _left(inquiry) == 0 or inquiry.replies >= MAX_REPLIES - 1
        follow = prompts.CASE_INVESTIGATION_SPENT if spent else prompts.CASE_INVESTIGATION_RESULTS
        messages = [
            *messages,
            _said(result.text),
            user(follow.format(results=_rendered(ran), remaining=_left(inquiry))),
        ]

    inquiry.declined = f"The investigator did not report within {MAX_REPLIES} replies."
    return inquiry


def _stage(round_number: int) -> str:
    """Which run this is, as the investigator is told it."""
    if round_number == 0:
        return (
            "planning - before the two rounds: the case holds no document a check can test line "
            "by line, so this run assesses the return and decides what to ask for"
        )
    return f"round {round_number}"


def catalogue() -> str:
    """The looks on offer, as their declarations.

    The schemas the tools already carry, so what the investigator is told a
    look takes is what the look will accept.
    """
    offered = [tool.schema() for tool in tools_for(ToolCapability.INVESTIGATOR) if tool.name in EXPLORING]
    return json.dumps(offered, ensure_ascii=False, indent=1)


async def _look(tools: ToolContext, wanted: Sequence[Mapping[str, Any]], inquiry: Inquiry) -> list[Look]:
    """Runs what the reply asked for, within the budget, and numbers it."""
    ran: list[Look] = []
    room = min(PER_REPLY, _left(inquiry))
    for item in wanted:
        name = str(item.get("tool") or "").strip()
        arguments = item.get("arguments")
        arguments = dict(arguments) if isinstance(arguments, Mapping) else {}
        why = _text(item.get("why"))
        ref = f"L{len(inquiry.looks) + 1}"
        if room <= 0:
            call = ToolCall(
                tool=name,
                arguments=arguments,
                ok=False,
                error="Not run: the looks for this reply, or for the investigation, are spent.",
            )
        elif name not in EXPLORING:
            call = ToolCall(
                tool=name,
                arguments=arguments,
                ok=False,
                error=f"'{name}' is not a look available here. Available: {', '.join(EXPLORING)}.",
            )
            tools.record(call)
            room -= 1
        else:
            call = await invoke(tools, ToolCapability.INVESTIGATOR, name, arguments)
            room -= 1
        look = Look(ref=ref, tool=name, arguments=arguments, why=why, call=call)
        inquiry.looks.append(look)
        ran.append(look)
    return ran


def _left(inquiry: Inquiry) -> int:
    """Looks remaining. Refusals for want of room do not spend any."""
    spent = sum(1 for look in inquiry.looks if not _unrun(look))
    return max(0, BUDGET - spent)


def _unrun(look: Look) -> bool:
    return not look.call.ok and (look.call.error or "").startswith("Not run:")


def _rendered(looks: Sequence[Look]) -> str:
    parts = []
    for look in looks:
        head = f"{look.ref} {look.tool} {json.dumps(dict(look.arguments), ensure_ascii=False, default=str)}"
        if look.call.ok:
            body = json.dumps(look.call.result, ensure_ascii=False, default=str)
            if len(body) > _RESULT_CHARS:
                body = body[:_RESULT_CHARS] + f" ... (cut at {_RESULT_CHARS} characters)"
            parts.append(f"{head}\n{body}")
        else:
            parts.append(f"{head}\nrefused: {look.call.error}")
    return "\n\n".join(parts)


def _said(text: str) -> Message:
    """The model's own reply, put back so it can see what it asked."""
    return Message(Role.ASSISTANT, text or "")


def _is_reply(payload: Mapping[str, Any]) -> bool:
    return isinstance(payload.get("report"), Mapping) or isinstance(payload.get("looks"), list)


#: The envelope, and only the envelope.
#:
#: This is the one call in the engine long enough to drift: it reads the whole
#: case, and twice it answered with an essay - the second time after being told
#: by name which format was wanted. Asking again was already tried and is not
#: the fix; the provider enforcing a shape is.
#:
#: What it constrains is exactly what `_is_reply` tests - a look or a report -
#: and nothing inside either. The temptation is to write the report out in full
#: here, and it would be the wrong trade: a schema enumerating every field of a
#: hypothesis turns prose into silent truncation, and an auditor can see that an
#: answer is not JSON where they cannot see that a hypothesis was dropped for
#: not matching a shape written months earlier. The guards and `_accept` already
#: judge the contents, and they do it where the reasons can be reported.
REPLY_SCHEMA: Mapping[str, Any] = {
    "type": "object",
    "properties": {
        "looks": {"type": "array", "items": {"type": "object"}},
        "report": {"type": "object"},
    },
}


# --------------------------------------------------------------- the report
@dataclass(slots=True)
class _Accepted:
    leads: list[Lead] = field(default_factory=list)
    asks: list[Ask] = field(default_factory=list)
    summary: str = ""
    context: list[Framing] = field(default_factory=list)
    relationships: list[Relationship] = field(default_factory=list)
    weighing: Weighing = field(default_factory=Weighing)
    #: Withheld for a figure nobody computed.
    withheld: list[str] = field(default_factory=list)
    #: Withheld for something other than a figure, each with its reason.
    refused: list[str] = field(default_factory=list)


def _accept(
    report: Mapping[str, Any],
    looks: Sequence[Look],
    *,
    context: CaseContext,
    brief: str,
    candidates: frozenset[str] = frozenset(),
    populations: frozenset[str] = frozenset(),
) -> tuple[_Accepted, GuardReport]:
    """What of a report survives, and every objection to what does not.

    Checked part by part. A hypothesis is a claim that stands alone, so one
    resting on a figure nobody computed costs that hypothesis and not its
    neighbours; the summary and each note likewise. The objections are
    returned whole so the one correction the model gets can name them all.
    """
    allowed = _allowed(looks, brief)
    shown = "\n".join(
        [brief, *(json.dumps(look.as_dict(), default=str, ensure_ascii=False) for look in looks)]
    )
    accepted = _Accepted()
    objections = GuardReport()

    def holds(text: str) -> bool:
        nonlocal objections
        if not text:
            return True
        found = check_numbers(text, context, extra=allowed)
        found = found.merge(check_basis(text, context, extra=[look.call.result for look in looks if look.ok]))
        found = found.merge(check_regulation(text, shown))
        objections = objections.merge(found)
        return found.clean

    summary = _text(report.get("summary"), _LONG)
    if holds(summary):
        accepted.summary = summary
    elif summary:
        accepted.withheld.append("the summary")

    seen: set[str] = set()
    for entry in _entries(report.get("hypotheses"))[:MAX_HYPOTHESES]:
        lead = _lead(entry, looks)
        if lead is None or lead.key in seen:
            continue
        words = " ".join(
            [
                lead.title,
                lead.statement,
                *(shows for _, shows in lead.evidence),
                *lead.alternatives,
                lead.would_settle_it,
            ]
        )
        if not holds(words):
            accepted.withheld.append(f"the hypothesis '{lead.title}'")
            continue
        seen.add(lead.key)
        accepted.leads.append(lead)

    for entry in _entries(report.get("requests"))[:MAX_REQUESTS]:
        ask = _ask(entry)
        if ask is None:
            continue
        if not holds(f"{ask.ask} {ask.why}"):
            accepted.withheld.append("a request")
            continue
        accepted.asks.append(ask)

    # After the hypotheses, so a fact can name the question it raises.
    raised = {lead.title for lead in accepted.leads}
    for entry in report.get("context") or []:
        if len(accepted.context) >= MAX_FACTS:
            break
        fact, refused = _framing(entry, looks, raised)
        if fact is None:
            if refused:
                accepted.refused.append(refused)
            continue
        if not holds(" ".join([fact.fact, *(shows for _, shows in fact.evidence)])):
            accepted.withheld.append("a framing fact")
            continue
        accepted.context.append(fact)

    measured: set[str] = set()
    for entry in _entries(report.get("relationships"))[:MAX_RELATIONSHIPS]:
        relationship, refused = _relationship(entry)
        if relationship is None:
            accepted.refused.append(refused)
            continue
        if relationship.probe.identity() in measured:
            continue
        if not holds(" ".join([relationship.title, relationship.question, relationship.why])):
            accepted.withheld.append(f"the relationship '{relationship.title}'")
            continue
        measured.add(relationship.probe.identity())
        accepted.relationships.append(relationship)

    evidence = report.get("evidence")
    if isinstance(evidence, Mapping):
        decided: set[str] = set()
        for entry in _entries(evidence.get("decisions"))[:MAX_DECISIONS]:
            decision, refused = _decision(entry, candidates)
            if decision is None:
                if refused:
                    accepted.refused.append(refused)
                continue
            if decision.candidate in decided:
                continue
            if not holds(decision.why):
                accepted.withheld.append(f"the decision on {decision.candidate}")
                continue
            decided.add(decision.candidate)
            accepted.weighing.decisions.append(decision)
        added: set[tuple[str, DocumentKind]] = set()
        for entry in _entries(evidence.get("additional"))[:MAX_ADDITIONS]:
            addition, refused = _addition(entry, populations, candidates)
            if addition is None:
                if refused:
                    accepted.refused.append(refused)
                continue
            if (addition.population, addition.document) in added:
                continue
            if not holds(addition.why):
                accepted.withheld.append(f"the evidence added for line {addition.population}")
                continue
            added.add((addition.population, addition.document))
            accepted.weighing.additions.append(addition)
    return accepted, objections


def _fill(inquiry: Inquiry, accepted: _Accepted) -> None:
    inquiry.leads = accepted.leads
    inquiry.asks = accepted.asks
    inquiry.summary = accepted.summary
    inquiry.context = accepted.context
    inquiry.relationships = accepted.relationships
    inquiry.weighing = accepted.weighing
    inquiry.withheld = len(accepted.withheld) + len(accepted.refused)
    said = []
    if accepted.withheld:
        said.append(
            "Withheld because a figure in it appears in nothing the investigator was shown or "
            "measured: " + ", ".join(accepted.withheld) + "."
        )
    if accepted.refused:
        said.append("Withheld: " + "; ".join(accepted.refused) + ".")
    inquiry.withheld_because = " ".join(said)


def _decision(entry: Mapping[str, Any], candidates: frozenset[str]) -> tuple[EvidenceDecision | None, str]:
    """One decision on a candidate document - or why it does not stand.

    Only on a candidate the brief listed: a decision about a document nothing
    proposed would set aside, or re-prioritise, a request that does not exist.
    A document judged not required must say why, and so must a changed
    priority - both are things the auditor will be asked to accept.
    """
    candidate = str(entry.get("candidate") or "").strip()
    if not candidate:
        return None, ""
    if candidate not in candidates:
        return None, (
            f"a decision named '{candidate[:60]}', which is not a document the return's lines call for"
        )
    required = _yes_or_no(entry.get("required"))
    if required is None:
        return None, f"the decision on {candidate} did not say whether the document is required"
    why = _text(entry.get("why"))
    priority = str(entry.get("priority") or "").strip().upper()
    priority = priority if priority in PRIORITIES else ""
    if not why and (not required or priority):
        return None, f"the decision on {candidate} gave no reason"
    return EvidenceDecision(candidate=candidate, required=required, why=why, priority=priority), ""


def _addition(
    entry: Mapping[str, Any], populations: frozenset[str], candidates: frozenset[str]
) -> tuple[EvidenceAddition | None, str]:
    """One document added for a line of the return - or why it is not.

    For a line the brief listed, naming a document kind that exists, with the
    reason it is needed on this case. A document already a candidate for that
    line is a decision, not an addition.
    """
    population = str(entry.get("population") or "").strip()
    if not population:
        return None, ""
    if population not in populations:
        return None, f"evidence was added for '{population[:40]}', which is not a line of the return"
    documents = _kinds([entry.get("document")])
    if not documents:
        return None, f"evidence added for line {population} named no document kind"
    document = documents[0]
    if f"{population}|{document.value}" in candidates:
        return None, ""
    why = _text(entry.get("why"))
    if not why:
        return None, f"evidence added for line {population} gave no reason"
    priority = str(entry.get("priority") or "").strip().upper()
    return (
        EvidenceAddition(
            population=population,
            document=document,
            why=why,
            priority=priority if priority in PRIORITIES else "MEDIUM",
        ),
        "",
    )


def _yes_or_no(value: object) -> bool | None:
    if isinstance(value, bool):
        return value
    text = str(value or "").strip().casefold()
    if text in ("true", "yes", "required"):
        return True
    if text in ("false", "no", "not required"):
        return False
    return None


def _framing(entry: object, looks: Sequence[Look], raised: set[str]) -> tuple[Framing | None, str]:
    """One framing fact, standing on the evidence it cites - or why it does not stand.

    A fact citing nothing it was shown is not recorded. Framing is the one part
    of the report that reads as settled background, and background nobody can
    trace is the shape an assumption takes on its way into a conclusion.
    """
    if isinstance(entry, str):
        entry = {"fact": entry}
    if not isinstance(entry, Mapping):
        return None, ""
    fact = _text(entry.get("fact"))
    if not fact:
        return None, ""
    evidence = _cited(entry.get("evidence"), looks)
    if not evidence:
        return None, f"a framing fact cited nothing it was shown ('{fact[:80]}')"
    raises = _text(entry.get("raises"))[:200]
    return Framing(fact=fact, evidence=evidence, raises=raises if raises in raised else ""), ""


def _relationship(entry: Mapping[str, Any]) -> tuple[Relationship | None, str]:
    """One proposed relationship as the engine will run it - or why it cannot be.

    The spec is read by the probe parser and nothing else, so a population on
    a document the case cannot hold, a column a document does not carry or a
    side that is not a sum is refused here, by name, rather than filed as a
    question that would answer nothing.
    """
    title = _text(entry.get("title"), 160)
    if not title:
        return None, "a relationship had no title"
    spec = entry.get("spec")
    if not isinstance(spec, Mapping):
        return None, f"the relationship '{title}' gave no comparison to run"
    question = _text(entry.get("question"))
    why = _text(entry.get("why"))
    try:
        probe = Probe.from_json(
            {
                **dict(spec),
                "key": _key(title).replace("investigation-", "relationship-"),
                "title": title,
                "question": question,
                "rationale": why,
                "origin": ProbeOrigin.MODEL_PROPOSED.value,
            }
        )
    except (SpecError, TypeError) as error:
        return None, f"the relationship '{title}' could not be run as written: {error}"
    if probe.shape is not ProbeShape.COMPARE:
        return None, f"the relationship '{title}' puts nothing against anything: it must be a COMPARE"
    return Relationship(title=title, question=question, why=why, probe=probe), ""


def _cited(value: object, looks: Sequence[Look]) -> tuple[tuple[str, str], ...]:
    """Evidence pointing at a look that ran, or at the brief, with what it shows."""
    refs = {look.ref for look in looks if look.ok}
    cited = []
    for item in _entries(value):
        ref = str(item.get("look") or "").strip().upper()
        shows = _text(item.get("shows"))
        if shows and (ref == "BRIEF" or ref in refs):
            cited.append((ref, shows))
    return tuple(cited)


def _lead(entry: Mapping[str, Any], looks: Sequence[Look]) -> Lead | None:
    title = _text(entry.get("title"), 200)
    statement = _text(entry.get("statement"), _LONG)
    if not title or not statement:
        return None
    try:
        nature = Nature(str(entry.get("nature") or "").strip().upper())
    except ValueError:
        nature = Nature.PATTERN
    # Evidence points at a look that ran, or at the brief. A look that was
    # refused showed nothing, and one that never happened cannot be cited.
    evidence = _cited(entry.get("evidence"), looks)
    amount, source = _at_stake(entry.get("at_stake"), looks)
    return Lead(
        key=_key(title),
        title=title,
        nature=nature,
        statement=statement,
        evidence=evidence,
        alternatives=tuple(_strings(entry.get("alternatives"))[:4]),
        would_settle_it=_text(entry.get("would_settle_it")),
        documents=_kinds(entry.get("documents")),
        at_stake=amount,
        at_stake_from=source,
    )


def _ask(entry: Mapping[str, Any]) -> Ask | None:
    text = _text(entry.get("ask"))
    if not text:
        return None
    document = _kinds([entry.get("document")]) if entry.get("document") else ()
    kind = str(entry.get("kind") or "").strip().upper()
    # The two shapes a request item takes, settled from what was named rather
    # than from what was said: a document ask naming no document cannot be
    # matched against anything that arrives, so it is a question.
    kind = "DOCUMENT" if kind == "DOCUMENT" and document else "INFORMATION"
    priority = str(entry.get("priority") or "").strip().upper()
    return Ask(
        ask=text,
        kind=kind,
        document=document[0] if kind == "DOCUMENT" else None,
        why=_text(entry.get("why")),
        priority=priority if priority in ("HIGH", "MEDIUM", "LOW") else "MEDIUM",
    )


def _at_stake(value: Any, looks: Sequence[Look]) -> tuple[Decimal | None, str]:
    """A figure at stake, where a look that ran returned it exactly."""
    if not isinstance(value, Mapping):
        return None, ""
    ref = str(value.get("look") or "").strip().upper()
    figure = str(value.get("figure") or "").strip()
    look = next((look for look in looks if look.ref == ref and look.ok), None)
    if look is None or not figure:
        return None, ""
    returned: set[str] = set()
    for scalar in scalars(look.call.result):
        returned.update(renderings(scalar))
    if figure not in returned and figure.replace(",", "") not in returned:
        return None, ""
    try:
        return abs(Decimal(figure.replace(",", ""))), ref
    except InvalidOperation:
        return None, ""


def _allowed(looks: Sequence[Look], brief: str) -> list[Any]:
    """Every figure the report may quote: the brief's, and what the looks returned.

    Including the numbers written inside what came back as text - an account
    number in a bank narrative, a reference in a description. Those were shown
    to the investigator as much as any total was, and refusing them would
    reject a report for naming the account the money came from.
    """
    allowed: list[Any] = [look.call.result for look in looks if look.ok and look.call.result]
    allowed.extend(match.group(0) for match in _FIGURE.finditer(brief))
    for look in looks:
        if look.ok and look.call.result:
            for value in scalars(look.call.result):
                if isinstance(value, str):
                    allowed.extend(match.group(0) for match in _FIGURE.finditer(value))
    return allowed


_FIGURE = re.compile(r"-?\d[\d,]*(?:\.\d+)?")


# ------------------------------------------------------------------- helpers
def _text(value: object, limit: int = _TEXT) -> str:
    return clip(value, limit)


def _strings(value: object) -> list[str]:
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, (list, tuple)):
        return []
    return [text for text in (_text(item) for item in value if isinstance(item, (str, int, float))) if text]


def _entries(value: object) -> list[Mapping[str, Any]]:
    if not isinstance(value, (list, tuple)):
        return []
    return [item for item in value if isinstance(item, Mapping)]


def _kinds(value: object) -> tuple[DocumentKind, ...]:
    """Document kinds named, reduced to the ones that exist. Prose is dropped:
    the field's whole use is populating a request, and prose populates nothing."""
    out: list[DocumentKind] = []
    for name in value if isinstance(value, (list, tuple)) else []:
        try:
            kind = DocumentKind(str(name or "").strip().upper().replace(" ", "_"))
        except ValueError:
            continue
        if kind not in out:
            out.append(kind)
    return tuple(out)


def _slug(text: str) -> str:
    return re.sub(r"[^\w]+", " ", text.casefold()).strip()


def _key(title: str) -> str:
    """The same key next round for the same hypothesis, worded the same way."""
    return "investigation-" + hashlib.sha256(_slug(title).encode()).hexdigest()[:10]


def already(statements: Iterable[str]) -> frozenset[str]:
    """What was already raised, in the form a hypothesis is compared to it."""
    return frozenset(_slug(text) for text in statements if text)


def raised(text: str, before: frozenset[str]) -> bool:
    """Whether this says, word for word, something already raised."""
    return bool(text) and _slug(text) in before
