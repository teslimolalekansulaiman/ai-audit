"""A check an auditor writes, read into a plan and tried against a real file.

Global, with no case in the path, and that is the point rather than an
omission. The screen this serves - All Rules - is a sibling of the case
workspace, so there is routinely no case in hand when somebody writes a check.
Reading the check needs none: what the platform can measure and what it can
read are facts about the platform, so the answer is the same whichever file is
open. Only the trial needs a case, and it takes one as an argument.

Nothing here stores anything. A plan lives as long as the request that made it,
which is why the trial endpoint is handed the spec back rather than a key: the
parser validates it again, so a trial cannot run a measurement the probe
vocabulary would refuse.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi import status as http_status
from sqlalchemy.ext.asyncio import AsyncSession

from .. import schemas as S
from ..ai.agents import RuleBuilderAgent
from ..ai.rule_builder import Answer, Draft, Plan, read_draft
from ..db import get_session
from ..domain.documents import DOCUMENT_KIND_LABELS, DocumentKind
from ..identity import Actor
from ..investigation import authored_rules, rule_trial
from ..investigation.enums import DatasetKind
from ..observability import build_traced_llm_service
from ..probes.spec import Probe, SpecError
from ..rules.catalogue import READ_AS_DATA

router = APIRouter(prefix="/rules", tags=["rules"])

#: What the form is allowed to name. The catalogue's own list, so a document
#: the screen could never offer cannot arrive here either.
_OFFERED = {kind.value: kind for kind in READ_AS_DATA}


def _label(dataset: DatasetKind) -> str:
    try:
        return DOCUMENT_KIND_LABELS[DocumentKind(dataset.value)]
    except (KeyError, ValueError):
        return dataset.value.replace("_", " ").lower()


def _documents(named: list[str]) -> tuple[DatasetKind, ...]:
    """The documents the check names, refusing one the screen cannot offer.

    Refused rather than dropped. A check read against fewer documents than its
    author named is a different check, and it would read back as theirs.
    """
    out: list[DatasetKind] = []
    for name in named:
        kind = _OFFERED.get(str(name).strip().upper())
        if kind is None:
            raise HTTPException(
                status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"{name} is not a document this platform parses into rows.",
            )
        if kind not in out:
            out.append(kind)
    return tuple(out)


def _compiled(plan: Plan) -> S.CompiledProbeOut | None:
    """The spec read back from the parsed spec, never from the words for it."""
    probe = plan.probe
    if probe is None:
        return None
    columns = sorted(
        {f.value for f in (probe.measure, probe.group_by) if f is not None}
        | {c.field.value for c in probe.where}
    )
    return S.CompiledProbeOut(
        says=probe.describe(),
        shape=probe.shape.value,
        dataset=probe.dataset.value,
        measure=probe.measure.value if probe.measure else "",
        group_by=probe.group_by.value if probe.group_by else "",
        where=[S.ProbeConditionOut(field=c.field.value, says=c.describe()) for c in probe.where],
        threshold=(probe.threshold.describe(as_share=probe.unit == "share") if probe.threshold else ""),
        against=probe.against.describe() if probe.against else "",
        columns=columns,
        spec=probe.to_json(),
    )


def _plan_out(plan: Plan) -> S.RulePlanOut:
    return S.RulePlanOut(
        answer=plan.answer.value,
        understood=plan.understood,
        document=plan.dataset.value if plan.dataset else "",
        document_label=_label(plan.dataset) if plan.dataset else "",
        reads=[kind.value for kind in plan.reads],
        probe=_compiled(plan),
        criteria=plan.criteria.criteria if plan.criteria else "",
        disqualifying_facts=[fact.fact for fact in plan.criteria.exceptions] if plan.criteria else [],
        what_would_settle_it=plan.what_would_settle_it,
        missing=plan.missing.value if plan.missing else "",
        reason=plan.reason,
        regulation=plan.regulation,
        runnable=plan.runnable,
    )


def _trial_out(trial: rule_trial.Trial) -> S.RuleTrialOut:
    return S.RuleTrialOut(
        outcome=trial.outcome.value,
        ran=trial.ran,
        case_id=trial.case_id,
        case_number=trial.case_number,
        taxpayer=trial.taxpayer,
        rows_evaluated=trial.rows_evaluated,
        rows_matched=trial.rows_matched,
        measured="" if trial.measured is None else str(trial.measured),
        amount_matched="" if trial.amount_matched is None else str(trial.amount_matched),
        triggered=trial.triggered,
        summary=trial.summary,
        described=trial.described,
        wordings=trial.wordings,
        note=trial.note,
    )


@router.post("/drafts/read", response_model=S.RulePreviewOut)
async def read_rule_draft(
    payload: S.RuleDraftIn,
    officer: str | None = Query(default=None, description="Narrow the trial cases to one officer"),
    session: AsyncSession = Depends(get_session),
) -> S.RulePreviewOut:
    """Reads a draft into a plan, and names the cases it could be tried on.

    One model call. The cases come back with it so the auditor is not asked to
    go and find a file: they are the cases that could actually answer, which is
    derivable the moment the plan names its documents.
    """
    llm, _ = build_traced_llm_service()
    draft = Draft(
        name=payload.name.strip(),
        what_should_be_checked=payload.what_should_be_checked.strip(),
        documents=_documents(payload.documents),
        regulation=payload.regulation.strip(),
        expected_logic=payload.expected_logic.strip(),
        family=payload.family.strip(),
        outcome=payload.outcome.strip(),
    )
    plan = await read_draft(RuleBuilderAgent(llm), case_ref="rule-builder", draft=draft)
    cases = await rule_trial.candidates(session, plan, officer=(officer or "").strip())
    return S.RulePreviewOut(
        plan=_plan_out(plan),
        workflow=_workflow_out(plan),
        cannot_keep=_cannot_keep(plan),
        # The fourth state, carried from the start rather than invented by the
        # client: a check that has been read and not run is in a real state,
        # and the sentence for it is written here beside the other three.
        trial=_trial_out(rule_trial.before_any_trial(plan)),
        cases=[
            S.TrialCaseOut(
                case_id=case.case_id,
                case_number=case.case_number,
                taxpayer=case.taxpayer,
                rows=case.rows,
            )
            for case in cases
        ],
    )


@router.post("/drafts/try", response_model=S.RuleTrialOut)
async def try_rule_draft(
    payload: S.RuleTrialIn, session: AsyncSession = Depends(get_session)
) -> S.RuleTrialOut:
    """Runs a plan against one case. Reads only, and writes nothing.

    The plan is rebuilt from what the read handed back, so the measurement is
    parsed a second time by the same parser: a spec edited in transit into one
    that names a column the document does not carry is refused here exactly as
    it would have been there.
    """
    document = _documents([payload.document])[0]
    if payload.probe is None:
        plan = Plan(answer=Answer.SEMANTIC, dataset=document)
    else:
        try:
            probe = Probe.from_json({**payload.probe, "dataset": document.value})
        except SpecError as error:
            raise HTTPException(
                status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"That measurement cannot be run as written: {error}",
            ) from error
        plan = Plan(answer=Answer.DETERMINISTIC, dataset=document, probe=probe)

    trial = await rule_trial.try_it(session, plan, payload.case_id)
    return _trial_out(trial)


def _steps_out(definition: authored_rules.Definition) -> list[S.PublishedStepOut]:
    """A workflow as a reader sees it, rendered from the parsed definition.

    Through the parser rather than off the JSON, so what the auditor approves
    in the preview and what the register shows afterwards are the same thing
    read the same way - the discipline the compiled spec already follows.
    """
    asking = {key: getattr(q, "asking", "") for key, q in authored_rules.questions().items()}
    steps: list[S.PublishedStepOut] = []
    for step in definition.steps:
        says = ""
        if step.capability is authored_rules.Capability.DETERMINISTIC_MEASURE:
            try:
                says = Probe.from_json({**step.spec, "dataset": step.dataset.value}).describe()
            except SpecError as error:  # pragma: no cover - read_definition parsed it already
                says = f"Cannot be read back: {error}"
        steps.append(
            S.PublishedStepOut(
                id=step.id,
                capability=step.capability.value,
                dataset=step.dataset.value,
                depends_on=list(step.depends_on),
                gate=step.gate,
                gate_asks=asking.get(step.gate, ""),
                says=says,
            )
        )
    return steps


def _workflow_out(plan: Plan) -> list[S.PublishedStepOut]:
    """What would run if this plan were published, or nothing.

    Empty where the check did not compile into a measurement - the plan says
    why, and a workflow drawn for a check that cannot run would be the screen
    claiming more than the reading found.
    """
    if plan.probe is None or plan.dataset is None:
        return []
    try:
        return _steps_out(authored_rules.workflow_for(plan.probe, plan.dataset))
    except (ValueError, authored_rules.UnsupportedCapability):
        return []


def _cannot_keep(plan: Plan) -> str:
    """Why an approval is not offered, where the reading itself was fine.

    One case, and it is the one nothing else on the screen covers. A semantic
    check reads, runs, and reports real counts - and cannot be kept, because
    driving the classifier from an authored rule is a capability the platform
    *has* and the rule builder cannot reach. A screen that showed the figures
    and then an inert button would be silent about the one thing the auditor
    needs to know, and one that said "run it first" would be wrong about a
    check they had just watched run.

    Everything else is already said: NOT_READ and NOT_EXPRESSIBLE each have
    their own banner, carrying the reason the reading gave.
    """
    if plan.probe is not None or plan.answer is not Answer.SEMANTIC:
        return ""
    # The registry's own sentence, not a second copy of it: a screen explaining
    # the gap in its own words would go on explaining it after the gap closed.
    return (
        f"This check turns on {authored_rules.NOT_YET_COMPOSABLE['SEMANTIC_CLASSIFICATION']}. "
        "The reading above is real and so are its counts. There is nothing to keep yet."
    )


def _published_out(record) -> S.PublishedRuleOut:
    """A stored rule as the register shows it.

    The steps are read back through the parser rather than off the JSON, so
    what a reader sees is what would execute - the same discipline the preview
    already follows in rendering the spec from the parsed probe rather than
    from the words for it.
    """
    try:
        steps = _steps_out(authored_rules.read_definition(record.definition))
    except (ValueError, authored_rules.UnsupportedCapability) as error:
        # A stored definition this build cannot read. Said, not hidden: the
        # rule is live on the cases that hold it and a register that omitted it
        # would be a register nobody could use to find out why.
        steps = [S.PublishedStepOut(id="", capability="", dataset="", says=f"Cannot be read back: {error}")]

    trial = record.trial or {}
    return S.PublishedRuleOut(
        code=record.code,
        version=record.version,
        title=record.title,
        question=record.question,
        understood=record.understood,
        regulation=record.regulation,
        family=record.family,
        outcome=record.outcome,
        documents=list(record.documents or []),
        steps=steps,
        tried_on=str(trial.get("case_number") or ""),
        rows_evaluated=int(trial.get("rows_evaluated") or 0),
        rows_matched=int(trial.get("rows_matched") or 0),
        published_by=record.published_by,
        published_at=record.published_at.isoformat() if record.published_at else "",
        retired=record.retired_at is not None,
    )


@router.post("/published", response_model=S.PublishedRuleOut, status_code=http_status.HTTP_201_CREATED)
async def publish_rule(
    payload: S.RulePublishIn,
    actor: Actor,
    session: AsyncSession = Depends(get_session),
) -> S.PublishedRuleOut:
    """Keeps an approved check, and makes it the next case's too.

    The step after the preview, and the one the modal has always said was
    coming. What is stored is both halves: the business definition an auditor
    reads, and the workflow that executes - steps, each naming the capability
    that runs it.

    Three refusals, and each is a rule that would otherwise be published and
    then do nothing useful for ever:

    - a measurement the probe vocabulary will not take, parsed here as it was
      parsed in the preview, so a spec edited in transit is refused;
    - a capability no step can execute, named rather than stored;
    - a rule nothing has run, because approving a result is what this step is.
    """
    if payload.steps and (payload.probe or payload.document):
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                "A rule is given as a workflow or as a single measurement, not as both. Two "
                "answers to what this rule does is one more than the engine can execute."
            ),
        )
    if payload.steps:
        steps = payload.steps
    else:
        # The single-step shortcut the preview produces. Written as a workflow
        # of one, so what is stored has the same shape whichever way it arrived
        # and nothing has to be migrated when a rule grows a second step.
        document = _documents([payload.document])[0]
        steps = [
            {
                "id": "measure",
                "capability": authored_rules.Capability.DETERMINISTIC_MEASURE.value,
                "dataset": document.value,
                "spec": payload.probe or {},
            }
        ]
    try:
        definition = authored_rules.read_definition({"steps": steps})
    except authored_rules.UnsupportedCapability as error:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(error)
        ) from error
    except ValueError as error:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"That rule cannot be published as written: {error}",
        ) from error

    code = payload.code.strip().upper() or await authored_rules.next_code(session)
    try:
        record = await authored_rules.publish(
            session,
            code=code,
            title=payload.name.strip(),
            question=payload.what_should_be_checked.strip(),
            definition=definition,
            understood=payload.understood.strip(),
            regulation=payload.regulation.strip(),
            family=payload.family.strip(),
            outcome=payload.outcome.strip(),
            trial=payload.trial,
            published_by=actor,
        )
    except ValueError as error:
        raise HTTPException(status_code=http_status.HTTP_409_CONFLICT, detail=str(error)) from error
    await session.commit()
    return _published_out(record)


@router.get("/published", response_model=list[S.PublishedRuleOut])
async def read_published_rules(
    include_retired: bool = Query(default=False, description="Also return versions a later one replaced"),
    session: AsyncSession = Depends(get_session),
) -> list[S.PublishedRuleOut]:
    """Every authored rule the platform holds, newest version of each first.

    Retired versions are off by default and available on request, because the
    question "what runs now" and the question "what ran on that case last
    quarter" are different ones and the second has to be answerable.
    """
    return [_published_out(r) for r in await authored_rules.register(session, retired=include_retired)]
