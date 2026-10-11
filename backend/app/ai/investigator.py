"""The investigative agent.

Five stages, three of which involve no model at all:

    Triage        collect anomalies, cluster them, drop what is already decided
    Investigator  hypotheses, each with a prediction expressed as a probe
    Engine        execute the probes; real numbers, persisted, re-runnable
    Challenger    a separate call, arguing the hypothesis is wrong
    Adjudicator   write the finding from what actually happened

Three properties this is built to hold, none of which is a prompt instruction.

**A hypothesis is tested by measurement, not by reasoning.** The model's job is
to choose the question; the probe engine answers it. A hypothesis whose
prediction could not be executed is recorded as untested rather than being
allowed to read as though something confirmed it.

**The challenge is a separate call with its own context.** An agent asked to
argue both sides writes a token counter-argument and then dismisses it in the
same breath - the objection and the reply come out of one continuation, so the
objection is shaped to lose. Giving the challenger only the hypothesis and the
evidence, and asking it to break them, is what makes the alternative real.

**The evidence grade is derived here, in Python, from the tool-call record.** A
model asked for a confidence produces a number calibrated to nothing, which an
auditor will read as though it were calibrated. What can honestly be said is
which tests ran and what came back.

The auditor decides. Nothing in this module writes a Finding, an outcome or a
report; the only route out is :class:`FlagDecision`, which is a person's act.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from ..domain.documents import DocumentKind
from ..investigation.enums import AgentRunStatus, EvidenceGrade
from ..investigation.hypothesis import _SELF_REPORTED
from ..investigation.models import AgentFinding, AgentRun, InvestigationRound
from ..llm import CallContext, Capability, LLMService, ModelRole, requires
from ..llm.reading import why_not_an_object
from ..probes.spec import ProbeField, ProbeShape, spec_language
from . import prompts
from .context import CaseContext, Observation, RefKind, cluster
from .guards import GuardReport, check_generated
from .parsing import parse_object
from .regulation import RegulationSource, is_configured, null_source
from .tools import Capability as ToolCapability
from .tools import ToolCall, ToolContext, invoke

#: Hypotheses carried forward from one cluster. A model asked for more produces
#: a list rather than an argument, and every one costs a challenge call.
MAX_HYPOTHESES = 3

#: Clusters examined in one run. Bounded so a case with a hundred anomalies
#: cannot silently turn into a hundred model calls.
MAX_CLUSTERS = 6

#: What the model is told it may express a probe in. Rendered from the engine's
#: own enums, so the vocabulary offered can never drift from what will parse.
#:
#: Defined once. The coordinator carried a copy, and a copy of a vocabulary is
#: a second thing that can drift from the parser - the grammar below was added
#: to one and not the other for exactly as long as there were two.
VOCABULARY = {
    "shapes": [shape.value for shape in ProbeShape],
    "fields": [field_.value for field_ in ProbeField],
    "operators": ["eq", "ne", "gt", "gte", "lt", "lte", "is_null", "not_null", "contains"],
    # What a probe may say, in the parser's own description of itself. The
    # three lists above are the tokens; without the sentence saying how they
    # combine the investigator was handed a vocabulary and no grammar, while
    # chat and the probe tool each carried the grammar and not the tokens.
    "language": spec_language(),
}


def vocabulary_prompt() -> str:
    """The tokens as JSON and the grammar as prose, the way a reader uses them.

    The grammar is a page of sentences, and a page of sentences inside a JSON
    string is a page of escaped newlines.
    """
    tokens = {name: value for name, value in VOCABULARY.items() if name != "language"}
    return f"{_json(tokens)}\n\nHow a probe is written:\n{VOCABULARY['language']}"


class StandInError(RuntimeError):
    """A model layer that did not deliver a usable answer.

    Raised rather than parsed around: a placeholder that flowed through the
    pipeline would produce findings that look like reasoning and are not, and
    the whole point of the run is that a reader can tell the difference.

    Two conditions reach this, and they are not the same fault. ``stand_in`` is
    true when the offline adapter answered - genuinely no model. It is false
    when a model was called, answered, and was billed, but what came back could
    not be read as a JSON object.

    Callers used to catch this and report "no model is connected" for both,
    which sent an operator to check a gateway that was working while the real
    cause - a reasoning budget spent before a token was written - went
    unexamined. The flag exists so a caller can say which happened instead of
    assuming one of them.

    It defaults to true because that is what this class has always meant: it is
    named for the stand-in adapter, and every caller that raises it without
    saying otherwise - including the doubles in the suite that stand for a
    model service that is not there - means an absent model. Defaulting to
    false quietly reversed that and reported an unset key as a gateway fault,
    which the suite caught. A raise that means the other thing says so.
    """

    def __init__(self, message: str, *, stand_in: bool = True) -> None:
        super().__init__(message)
        self.stand_in = stand_in


@dataclass(slots=True)
class Hypothesis:
    """A candidate explanation and the measurement that would test it."""

    explanation: str
    anomaly_refs: tuple[str, ...]
    prediction: str
    probe: dict[str, Any] | None
    would_need: tuple[str, ...] = ()
    #: Filled by the engine stage.
    result: ToolCall | None = None

    @property
    def tested(self) -> bool:
        return self.result is not None and self.result.ok


@dataclass(slots=True)
class Challenge:
    alternative_explanation: str
    unstated_assumptions: tuple[str, ...] = ()
    #: Whether a measurement excluded the alternative. Never the model's word
    #: on its own - see :attr:`tested`, and the coordinator's
    #: ``_put_the_alternative_to_a_test``, which withholds this where nothing
    #: ran. An exclusion is the one answer that takes the contest off the
    #: screen, and the side that raised the alternative is not the side that
    #: gets to close it unevidenced.
    excluded_by_evidence: bool = False
    would_settle_it: tuple[str, ...] = ()
    contradicting: tuple[str, ...] = ()
    #: Whether the measurement the challenge asked for actually ran.
    tested: bool = False

    @property
    def excluded(self) -> bool:
        """Excluded, and a test said so. What the grade and the screen read."""
        return self.excluded_by_evidence and self.tested


@dataclass(slots=True)
class RunOutcome:
    """What one execution produced, for the caller to persist and report."""

    run: AgentRun
    findings: list[AgentFinding] = field(default_factory=list)


# ------------------------------------------------------------------- the grade
def grade(
    hypothesis: Hypothesis, challenge: Challenge | None, context: CaseContext
) -> tuple[EvidenceGrade, str]:
    """Derives how well evidenced a finding is from what actually ran.

    Ordinal and computed, never stated by the model. The ordering encodes one
    judgement: an unexcluded alternative outranks a passed test, because a
    result consistent with two explanations has not distinguished between them.
    """
    if not hypothesis.tested:
        reason = (
            "No test could be run against this, so nothing here confirms or excludes it."
            if hypothesis.probe is None
            else "The proposed test did not run: "
            + (hypothesis.result.error or "no reason given" if hypothesis.result else "not attempted")
        )
        return EvidenceGrade.UNTESTED, reason

    if challenge is not None and not challenge.excluded and challenge.alternative_explanation:
        return (
            EvidenceGrade.CONTESTED,
            "A test ran, but it does not distinguish this from an ordinary explanation: "
            f"{challenge.alternative_explanation}",
        )

    # Corroboration means evidence from outside the platform's own parse of the
    # taxpayer's books - the registers agreeing with themselves is not
    # independent of the possibility that the registers are what is wrong.
    # Read from the one set that names them rather than restated here. Two
    # copies of a judgement is how this drifted: the other copy learned the
    # taxpayer's own listings and this one did not, so the same case graded one
    # way through the engine and another way through the model.
    supporting_documents = {kind for kind in context.documents.held if kind not in _SELF_REPORTED}
    if supporting_documents:
        held = ", ".join(sorted(kind.value.replace("_", " ").lower() for kind in supporting_documents))
        return (
            EvidenceGrade.CORROBORATED,
            f"The test held, and the case holds evidence beyond the registers themselves ({held}).",
        )
    return (
        EvidenceGrade.SUPPORTED,
        "The test held on the registers and return. No document outside them was available "
        "to corroborate it.",
    )


# ------------------------------------------------------------------- the stages
async def run(
    session: AsyncSession,
    *,
    case_id: uuid.UUID,
    round_: InvestigationRound,
    context: CaseContext,
    llm: LLMService,
    regulation: RegulationSource | None = None,
    actor: str = "Auditor",
) -> RunOutcome:
    """Executes the pipeline against one round and records everything it did."""
    source = regulation or null_source()
    tools = ToolContext(
        session=session,
        case_id=case_id,
        round_id=round_.id,
        round_number=round_.round_number,
        regulation=source,
    )

    record = AgentRun(
        case_id=case_id,
        round_id=round_.id,
        round_number=round_.round_number,
        status=AgentRunStatus.RUNNING,
        model=llm.model_for(ModelRole.AUDIT_REASONING).model,
        adapter=llm.adapter_name,
        prompt_versions={
            "investigator": prompts.INVESTIGATOR.version,
            "challenger": prompts.CHALLENGER.version,
            "adjudicator": prompts.ADJUDICATOR.version,
        },
    )
    session.add(record)
    await session.flush()

    # 1 - triage. Deterministic: which anomalies are worth a model's attention.
    anomalies = _triage(context)
    groups = cluster(anomalies)[:MAX_CLUSTERS]
    record.anomalies_considered = len(anomalies)
    record.clusters = len(groups)

    findings: list[AgentFinding] = []
    guard = GuardReport()
    try:
        for key, observations in groups:
            hypotheses = await _hypothesise(llm, context, key, observations)
            for hypothesis in hypotheses[:MAX_HYPOTHESES]:
                # 3 - the engine answers. The model never supplies the number.
                hypothesis.result = await _measure(tools, hypothesis)

                # 4 - a separate call, with only the hypothesis and the evidence.
                challenge = await _challenge(llm, context, hypothesis, observations, round_)

                # 5 - write it up, and grade it from what actually ran.
                finding, report = await _adjudicate(
                    llm, context, hypothesis, challenge, observations, key, round_, tools, source
                )
                guard = guard.merge(report)
                if finding is not None:
                    finding.run_id = record.id
                    finding.case_id = case_id
                    session.add(finding)
                    findings.append(finding)
        record.hypotheses = len(findings)
        record.status = AgentRunStatus.COMPLETED
    except StandInError as error:
        # Not a failure of the pipeline - a statement that no model was reached.
        # Recorded as such so the workspace can say so rather than showing an
        # empty result the reader would take for "nothing found".
        record.status = AgentRunStatus.FAILED
        record.stand_in = True
        record.error = str(error)
    except Exception as error:  # noqa: BLE001 - recorded, not swallowed
        record.status = AgentRunStatus.FAILED
        record.error = f"{type(error).__name__}: {error}"

    record.tool_calls = [call.as_dict() for call in tools.calls]
    record.guard_report = guard.as_dict()
    record.finished_at = datetime.now(UTC)
    await session.flush()
    return RunOutcome(run=record, findings=findings)


def _triage(context: CaseContext) -> list[Observation]:
    """Anomalies worth investigating, with the settled ones removed.

    Re-raising something an auditor has already ruled on is how an assistant
    becomes noise, so a decided flag takes its rule out of scope for this run.
    """
    decided = {record.ref.key for record in context.decided}
    return [
        observation
        for observation in context.anomalies()
        if not (observation.ref.kind is RefKind.RULE and observation.ref.key in decided)
    ]


async def _hypothesise(
    llm: LLMService,
    context: CaseContext,
    key: str,
    observations: Sequence[Observation],
) -> list[Hypothesis]:
    payload = await _complete(
        llm,
        prompts.INVESTIGATOR,
        case_ref=context.case.case_number,
        agent="investigator",
        fields={
            "round_number": context.round.round_number if context.round else 0,
            "cluster": key,
            "context": _json(context.as_prompt_dict(observations=observations)),
            "anomalies": _json([observation.as_dict() for observation in observations]),
            "vocabulary": vocabulary_prompt(),
        },
    )

    out = []
    for entry in payload.get("hypotheses", [])[:MAX_HYPOTHESES]:
        if not isinstance(entry, dict) or not entry.get("explanation"):
            continue
        probe = entry.get("probe")
        out.append(
            Hypothesis(
                explanation=str(entry["explanation"]),
                anomaly_refs=_strings(entry.get("anomaly_refs")),
                prediction=str(entry.get("prediction", "")),
                probe=probe if isinstance(probe, dict) else None,
                would_need=_strings(entry.get("would_need")),
            )
        )
    return out


async def _measure(tools: ToolContext, hypothesis: Hypothesis) -> ToolCall | None:
    """Executes the hypothesis's own prediction, if it proposed one.

    Returning None rather than inventing a test is deliberate: a hypothesis with
    no way to be wrong is worth reporting as exactly that.
    """
    if not hypothesis.probe:
        return None
    spec = dict(hypothesis.probe)
    key = str(spec.pop("key", "")).strip() or "proposed-test"
    return await invoke(
        tools,
        ToolCapability.INVESTIGATOR,
        "run_probe",
        {
            "key": key,
            "spec": spec,
            "question": hypothesis.prediction,
            "rationale": hypothesis.explanation,
        },
    )


async def _challenge(
    llm: LLMService,
    context: CaseContext,
    hypothesis: Hypothesis,
    observations: Sequence[Observation],
    round_: InvestigationRound,
) -> Challenge | None:
    """Argues the hypothesis is wrong, from its own context.

    Given only the claim and the evidence - never the reasoning that produced
    the claim - so it has nothing to agree with.
    """
    payload = await _complete(
        llm,
        prompts.CHALLENGER,
        case_ref=context.case.case_number,
        agent="challenger",
        # Its own role, so a deployment can price the argument against a
        # finding separately from the finding.
        role=ModelRole.CHALLENGE,
        fields={
            "round_number": round_.round_number,
            "hypothesis": f"{hypothesis.explanation}\nPrediction: {hypothesis.prediction}",
            "anomalies": _json([observation.as_dict() for observation in observations]),
            "results": _json(hypothesis.result.as_dict() if hypothesis.result else {"tested": False}),
        },
    )
    if not payload:
        return None
    return Challenge(
        alternative_explanation=str(payload.get("alternative_explanation", "")),
        unstated_assumptions=_strings(payload.get("unstated_assumptions")),
        excluded_by_evidence=bool(payload.get("excluded_by_evidence")),
        tested=bool(payload.get("tested")),
        would_settle_it=_strings(payload.get("would_settle_it")),
        contradicting=_strings(payload.get("contradicting")),
    )


async def _adjudicate(
    llm: LLMService,
    context: CaseContext,
    hypothesis: Hypothesis,
    challenge: Challenge | None,
    observations: Sequence[Observation],
    key: str,
    round_: InvestigationRound,
    tools: ToolContext,
    source: RegulationSource,
) -> tuple[AgentFinding | None, GuardReport]:
    """Writes the finding, checks it, and grades it from the run's own record."""
    hits: list[dict] = []
    if is_configured(source):
        call = await invoke(
            tools,
            ToolCapability.INVESTIGATOR,
            "regulation_search",
            {"query": hypothesis.explanation},
        )
        if call.ok and call.result:
            hits = list(call.result.get("hits", []))

    payload = await _complete(
        llm,
        prompts.ADJUDICATOR,
        case_ref=context.case.case_number,
        agent="adjudicator",
        fields={
            "round_number": round_.round_number,
            "hypothesis": f"{hypothesis.explanation}\nPrediction: {hypothesis.prediction}",
            "results": _json(hypothesis.result.as_dict() if hypothesis.result else {"tested": False}),
            "challenge": _json(_as_dict(challenge)),
            "regulation": _json(hits) if hits else "None retrieved.",
        },
    )
    if not payload.get("title"):
        return None, GuardReport()

    # Figures that reached the model through a tool result are legitimately
    # quotable, so they are admitted alongside the snapshot's own.
    extra = _numbers_from(hypothesis.result)
    citation = str(payload.get("regulatory_basis") or "").strip() or None
    report = check_generated(
        payload,
        context,
        extra_numbers=extra,
        citation=citation,
        source=source,
        citations_allowed=[hit.get("reference", "") for hit in hits],
    )

    level, reason = grade(hypothesis, challenge, context)
    finding = AgentFinding(
        round_number=round_.round_number,
        title=str(payload["title"])[:255],
        statement=str(payload.get("statement", "")),
        cluster=key[:64],
        anomaly_refs=list(hypothesis.anomaly_refs or [str(o.ref) for o in observations]),
        hypothesis=hypothesis.explanation,
        predictions=[_prediction(hypothesis)],
        supporting=list(_strings(payload.get("supporting"))),
        contradicting=list(
            _strings(payload.get("contradicting")) or (challenge.contradicting if challenge else ())
        ),
        alternative_explanation=challenge.alternative_explanation if challenge else "",
        evidence_grade=level,
        grade_reason=reason,
        missing_evidence=_document_kinds(
            payload.get("missing_evidence"),
            hypothesis.would_need,
            challenge.would_settle_it if challenge else (),
        ),
        # Held back rather than passed through when the guard objected: an
        # unsupportable citation is dropped, and the finding still stands.
        regulatory_basis=citation if (citation and report.clean) else None,
        recommended_action=str(payload.get("recommended_action", "")),
        challenged=challenge is not None,
    )
    return finding, report


# --------------------------------------------------------------------- helpers
async def _complete(
    llm: LLMService,
    template: prompts.PromptTemplate,
    *,
    case_ref: str,
    agent: str,
    fields: dict[str, Any],
    role: ModelRole = ModelRole.AUDIT_REASONING,
) -> dict[str, Any]:
    """One model call, returning parsed JSON.

    A response that is not JSON, or that is the offline adapter's placeholder,
    is refused here rather than being coerced into a shape the rest of the
    pipeline would treat as a reading.
    """
    result = await llm.complete(
        role=role,
        messages=template.render(case_id=case_ref, **fields),
        requires=requires(Capability.JSON_OUTPUT),
        json_output=True,
        # The case *number*, not the row id: it is what the audit trail is keyed
        # on everywhere else, and what the column is sized for.
        context=CallContext(agent=agent, case_id=case_ref, prompt_version=template.version),
    )
    payload = parse_object(result.text)
    if payload is None:
        raise StandInError(
            f"The model configured for audit reasoning did not return a JSON object at the "
            f"{agent} stage. The investigation needs one that can; nothing was recorded as a "
            f"finding. {why_not_an_object(result.text, result.finish_reason)}",
            stand_in=False,
        )
    if payload.get("stand_in"):
        raise StandInError(
            "No model was called - the offline stand-in adapter answered. Configure a model "
            "for audit reasoning before running an investigation.",
            stand_in=True,
        )
    return payload


def _as_dict(challenge: Challenge | None) -> dict:
    """The challenge as the adjudicator receives it.

    Written out rather than reflected: these dataclasses use slots, so there is
    no __dict__ to fall back on, and a silently empty challenge would leave the
    adjudicator writing up an unopposed hypothesis while the finding still
    recorded that it had been challenged.
    """
    if challenge is None:
        return {}
    return {
        "alternative_explanation": challenge.alternative_explanation,
        "unstated_assumptions": list(challenge.unstated_assumptions),
        "excluded_by_evidence": challenge.excluded_by_evidence,
        "would_settle_it": list(challenge.would_settle_it),
        "contradicting": list(challenge.contradicting),
    }


def _prediction(hypothesis: Hypothesis) -> dict:
    return {
        "prediction": hypothesis.prediction,
        "probe": hypothesis.probe,
        "ran": hypothesis.tested,
        "result": hypothesis.result.as_dict() if hypothesis.result else None,
    }


def _numbers_from(call: ToolCall | None) -> list[str]:
    """Figures a tool returned, which the model may legitimately quote."""
    if call is None or not call.ok or not call.result:
        return []
    return [
        str(value) for value in call.result.values() if isinstance(value, (int, float, str)) and str(value)
    ]


def _document_kinds(*sources: Any) -> list[str]:
    """Whatever was named as missing, reduced to kinds a request can carry.

    Anything that is not a document kind is dropped rather than kept as prose:
    the value of this field is that it populates a request item, and text does
    not populate anything.
    """
    out: list[str] = []
    for source in sources:
        for name in _strings(source):
            try:
                kind = DocumentKind(str(name).strip().upper().replace(" ", "_"))
            except ValueError:
                continue
            if kind.value not in out:
                out.append(kind.value)
    return out


def _strings(value: Any) -> tuple[str, ...]:
    if isinstance(value, str):
        return (value,)
    if isinstance(value, (list, tuple)):
        return tuple(str(item) for item in value if isinstance(item, (str, int, float)) and str(item).strip())
    return ()


def _json(value: Any) -> str:
    return json.dumps(value, default=str, ensure_ascii=False)
