"""A check an auditor wrote, kept so that every later case gets it too.

The builder could already read a draft into a plan, compile the measurement
into a spec the parser validates, and run it against a real file so the auditor
approves a result rather than a sentence. What it could not do was keep it. The
router said so outright - "Nothing here stores anything. A plan lives as long as
the request that made it" - and the spec it built carried ``key:
"awaiting-approval"``, shaped for a row nothing ever wrote. An auditor could
author a check, watch it work, approve it, and have nothing the next case could
use.

This is the store. Four properties, and each of them is the reason for a
decision that would otherwise look over-built.

**The definition is a workflow, even while every workflow has one step.** A
published rule holds an ordered list of steps, each naming the capability that
executes it, what it reads, what it depends on, and whether an auditor has to
confirm something before the next one runs. Today the planner emits exactly one
kind of step, because one is what it can compile. Writing the single shape into
the column instead would mean migrating every published rule the day the second
shape arrives - and a rule whose stored form changed underneath it is the thing
versioning exists to prevent.

**A capability this platform does not have is refused, not accepted.** The
enum below names what exists. A definition naming anything else cannot be
published, and the refusal says which capability is missing rather than storing
a rule that would decline on every case forever.

**A version is immutable, and a case keeps the one it got.** Publishing a
change writes a new version beside the old rather than over it: the key a case
materialises carries the version, so a case that ran v1 keeps asking v1's
question however many times it is re-run, and v2 reaches the cases that had not
seen the rule yet. That is what stops an edit rewriting a conclusion somebody
already signed.

**And nothing is published untried.** The trial that justified it is stored
with it - which case, how many rows it evaluated, how many it matched - because
a check approved having never run is the engine's own spine turned around. The
rest of this platform refuses to call a check passed when it did not look; a
rule published without looking would be the same claim one layer up.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..probes.spec import Probe, SpecError
from .enums import DatasetKind, ProbeOrigin, ProbeState
from .models import CaseProbe, Dataset, PublishedRule

__all__ = [
    "Capability",
    "Definition",
    "Step",
    "UnsupportedCapability",
    "applicable_to",
    "current",
    "gate_for",
    "materialise",
    "next_code",
    "publish",
    "questions",
    "read_definition",
    "register",
    "workflow_for",
]


class Capability(StrEnum):
    """What a step is executed by.

    Named for what the platform can actually do, and the list is short on
    purpose: a name here is a promise that a step declaring it will run. The
    capabilities this platform has and has not yet exposed to an authored rule
    are a different list, and :class:`UnsupportedCapability` is how the gap
    between them is reported rather than papered over.
    """

    #: A quantity over columns the parser already produces, executed by the
    #: probe runner from a stored spec. The only one a planner can emit today.
    DETERMINISTIC_MEASURE = "DETERMINISTIC_MEASURE"


#: Capabilities the platform has, that an authored rule cannot yet compose.
#:
#: Listed rather than omitted, because the auditor asking for one needs to be
#: told that the capability exists and that the *rule builder* cannot reach it -
#: which is a different answer from "this platform cannot do that", and sends
#: them somewhere different.
NOT_YET_COMPOSABLE: dict[str, str] = {
    "SEMANTIC_CLASSIFICATION": (
        "reading what a description means. The platform does this - it is how "
        "purchases, deposits and the chart of accounts are classified - but a rule "
        "an auditor writes cannot yet drive it"
    ),
    "RECONCILIATION": "comparing two populations against each other and explaining the residual",
    "REGULATORY_SEARCH": "finding the provision that founds a finding",
    "EVIDENCE_REVIEW": "deciding whether what was supplied settles the question",
    "CHALLENGER": "arguing the opposite case against a finding before it stands",
    "AUDITOR_CONFIRMATION": "holding a step until an auditor has agreed what the one before it found",
    "INFORMATION_REQUEST": "asking the taxpayer for what is missing and resuming when it arrives",
}


def questions() -> dict[str, object]:
    """Every reading question this platform asks, by key.

    What a gate may name. Read from the questions themselves rather than
    listed here, so a gate cannot name one the platform stopped asking and a
    question added later is immediately gateable.
    """
    from . import readings

    found: dict[str, object] = {}
    for card in (*readings.rules(), readings.classification()):
        for question in card.questions:
            found.setdefault(question.key, question)
    return found


class UnsupportedCapability(Exception):
    """A definition names something no step can execute.

    Raised rather than stored. A rule that cannot run is worse than a rule that
    was refused: the refusal is read once by the person who can do something
    about it, and the rule declines on every case for ever.
    """

    def __init__(self, capability: str) -> None:
        known = NOT_YET_COMPOSABLE.get(capability)
        if known is not None:
            said = f"{capability} is {known}."
        else:
            said = f"{capability} is not a capability this platform has."
        super().__init__(
            f"This rule needs a capability that cannot be composed yet. {said} The rule has not "
            "been published, because a rule that cannot run is worse than one that was refused."
        )
        self.capability = capability


@dataclass(frozen=True, slots=True)
class Step:
    """One thing the rule does, and what does it.

    ``depends_on`` and ``gate`` are carried from the first version even though
    nothing emits them yet - see the module docstring. A step with a gate is a
    step the orchestrator must stop before, and the field exists so that the
    definition which eventually has one is the same shape as the definitions
    already stored.
    """

    id: str
    capability: Capability
    #: What it reads. One dataset per step today; a step reading two names the
    #: second inside its own spec, as the probe vocabulary's ``against`` does.
    dataset: DatasetKind
    #: The capability's own configuration, frozen. For a measure, the probe
    #: spec - which is what executes, never a Python object rebuilt from words.
    spec: dict = field(default_factory=dict)
    #: Steps that must have produced their answer first.
    depends_on: tuple[str, ...] = ()
    #: What an auditor has to confirm before the next step runs. Empty where
    #: the step needs no confirmation.
    gate: str = ""

    def to_json(self) -> dict:
        return {
            "id": self.id,
            "capability": self.capability.value,
            "dataset": self.dataset.value,
            "spec": self.spec,
            "depends_on": list(self.depends_on),
            "gate": self.gate,
        }


@dataclass(frozen=True, slots=True)
class Definition:
    """The executable half of a published rule.

    The business half - what it is called, what it is for, what the auditor
    cited - lives on the row. This is what runs.
    """

    steps: tuple[Step, ...]

    @property
    def documents(self) -> tuple[DatasetKind, ...]:
        """Every dataset the rule reads, in first-named order.

        What makes a case applicable. Derived rather than stored beside the
        steps, so a definition cannot claim to need a document no step reads.
        """
        seen: list[DatasetKind] = []
        for step in self.steps:
            if step.dataset not in seen:
                seen.append(step.dataset)
        return tuple(seen)

    def to_json(self) -> dict:
        return {"steps": [step.to_json() for step in self.steps]}


def read_definition(value: dict) -> Definition:
    """A stored definition, read back and checked.

    Every refusal here is a rule that would otherwise have been published and
    then declined for ever on a case nobody was watching.
    """
    steps_json = value.get("steps") if isinstance(value, dict) else None
    if not isinstance(steps_json, list) or not steps_json:
        raise ValueError("A rule definition carries at least one step.")

    steps: list[Step] = []
    seen: set[str] = set()
    for raw in steps_json:
        if not isinstance(raw, dict):
            raise ValueError("Each step is an object.")
        name = str(raw.get("capability") or "").strip().upper()
        try:
            capability = Capability(name)
        except ValueError as error:
            raise UnsupportedCapability(name or "(unnamed)") from error

        step_id = str(raw.get("id") or "").strip()
        if not step_id:
            raise ValueError("Each step carries an id, so another can depend on it.")
        if not step_id.replace("-", "").replace("_", "").isalnum():
            # The id becomes part of the probe key the case stores, and the
            # spec parser takes a plain identifier. Refused here, where the
            # author is reading the refusal.
            raise ValueError(f"A step id must be a plain identifier, not {step_id!r}.")
        if step_id in seen:
            raise ValueError(f"Two steps share the id {step_id!r}.")
        seen.add(step_id)

        try:
            dataset = DatasetKind(str(raw.get("dataset") or "").strip().upper())
        except ValueError as error:
            raise ValueError(f"{raw.get('dataset')!r} is not a document this platform reads.") from error

        spec = raw.get("spec")
        if not isinstance(spec, dict):
            raise ValueError(f"Step {step_id!r} carries no configuration for its capability.")
        if capability is Capability.DETERMINISTIC_MEASURE:
            # Parsed now, so a definition that cannot execute is refused at the
            # moment somebody is reading the refusal rather than on a case.
            try:
                Probe.from_json({**spec, "dataset": dataset.value})
            except SpecError as error:
                raise ValueError(f"Step {step_id!r} does not compile: {error}") from error

        depends = tuple(str(d).strip() for d in (raw.get("depends_on") or []) if str(d).strip())
        for other in depends:
            if other not in seen:
                raise ValueError(f"Step {step_id!r} depends on {other!r}, which does not come before it.")
        gate = str(raw.get("gate") or "").strip()
        if gate and gate not in questions():
            # Named rather than silently ignored. A gate nothing recognises
            # would let the step run on an input nobody settled, which is the
            # clean zero the gate exists to prevent.
            raise ValueError(
                f"Step {step_id!r} waits on {gate!r}, which is not a question this platform asks. "
                f"It asks: {', '.join(sorted(questions()))}."
            )
        steps.append(
            Step(
                id=step_id,
                capability=capability,
                dataset=dataset,
                spec=spec,
                depends_on=depends,
                gate=gate,
            )
        )
    return Definition(steps=tuple(steps))


# ------------------------------------------------------------------- the store
async def publish(
    session: AsyncSession,
    *,
    code: str,
    title: str,
    question: str,
    definition: Definition,
    understood: str = "",
    regulation: str = "",
    family: str = "",
    outcome: str = "",
    trial: dict | None = None,
    published_by: str = "",
) -> PublishedRule:
    """Writes a new version of one rule, and retires the one before it.

    A version is never edited. The case that materialised v1 goes on asking
    v1's question however often it is re-run, because the key it holds names
    that version - so an auditor revising a rule cannot move a figure somebody
    has already signed off.

    Refuses a rule nothing has tried. The trial is the whole of what makes an
    approval an approval of a result rather than of a sentence, and a rule that
    was never run claiming it was is the false pass this engine is built to
    refuse, one layer up from where it usually refuses it.
    """
    if not (trial or {}).get("ran"):
        raise ValueError(
            "This rule has not been run against a case, so there is nothing to publish. Try it on "
            "a file first: a rule approved having never run is a rule nobody has seen work."
        )

    held = await current(session, code)
    version = (held.version + 1) if held is not None else 1
    if held is not None:
        held.retired_at = datetime.now(UTC)

    record = PublishedRule(
        code=code,
        version=version,
        title=title,
        question=question,
        understood=understood,
        regulation=regulation,
        family=family,
        outcome=outcome,
        definition=definition.to_json(),
        documents=[kind.value for kind in definition.documents],
        trial=dict(trial or {}),
        published_by=published_by,
    )
    session.add(record)
    await session.flush()
    return record


async def current(session: AsyncSession, code: str) -> PublishedRule | None:
    """The version of one rule a case would pick up now, or nothing."""
    return await session.scalar(
        select(PublishedRule)
        .where(PublishedRule.code == code, PublishedRule.retired_at.is_(None))
        .order_by(PublishedRule.version.desc())
        .limit(1)
    )


async def applicable_to(session: AsyncSession, case_id: uuid.UUID) -> list[PublishedRule]:
    """Every live rule whose documents this case actually holds.

    Applicability is the documents and nothing else. A rule reading a register
    the case has not been given would decline on every round and report that it
    could not look - which is true, and is noise on a case that was never going
    to answer it. The rule reaches the case when the document does.
    """
    live = (
        (
            await session.execute(
                select(PublishedRule)
                .where(PublishedRule.retired_at.is_(None))
                .order_by(PublishedRule.code, PublishedRule.version)
            )
        )
        .scalars()
        .all()
    )
    if not live:
        return []

    held = set(
        (
            await session.execute(
                select(Dataset.kind).where(Dataset.case_id == case_id, Dataset.is_current.is_(True))
            )
        )
        .scalars()
        .all()
    )
    return [rule for rule in live if held.issuperset({DatasetKind(k) for k in rule.documents})]


def key_for(rule: PublishedRule, step: Step) -> str:
    """What a materialised step is keyed by on the case.

    The version is in it, and that is the whole mechanism: ``_ensure`` writes a
    key the case does not hold, so a case carrying v1 is untouched when v2 is
    published, and a case that has never seen the rule gets whichever version
    is live when it next runs.

    Hyphens rather than punctuation, because this is a probe key and the spec
    parser takes a plain identifier - which is also why a step id is held to
    the same shape where it is read.
    """
    return f"{rule.code}-v{rule.version}-{step.id}"


async def materialise(session: AsyncSession, case_id: uuid.UUID) -> int:
    """Puts every applicable published rule onto one case. Returns how many.

    The same thing ``_ensure_catalogue_probes`` does for the shipped questions,
    and for the same reason: written once per case so the case keeps the
    question as it was asked. What it adds is that the question was authored
    rather than shipped, which the origin records.

    Only the step kinds that execute today are written. A definition that got
    past :func:`read_definition` has none of the others, so this is a guard
    against a row that predates a capability being withdrawn rather than a
    branch anybody is expected to hit.
    """
    rules = await applicable_to(session, case_id)
    if not rules:
        return 0

    held = set((await session.execute(select(CaseProbe.key).where(CaseProbe.case_id == case_id))).scalars())
    written = 0
    for rule in rules:
        # Any version of this rule, not this version of it. A case already
        # running v1 keeps v1: adding v2 beside it would ask one question twice
        # and report the same thing under two keys, and dropping v1 for v2
        # would be the edit rewriting a signed-off round that the version is
        # there to prevent. The rule reaches a case once, and which version it
        # was is then a fact about that case.
        if any(key.startswith(f"{rule.code}-v") for key in held):
            continue
        try:
            definition = read_definition(rule.definition)
        except (ValueError, UnsupportedCapability):
            # A stored definition this build can no longer execute. Left alone
            # rather than written as something else: the rule is visible in the
            # register with its version, and a case silently running a changed
            # question is the one thing the version exists to prevent.
            continue
        for step in definition.steps:
            if step.capability is not Capability.DETERMINISTIC_MEASURE:
                continue
            key = key_for(rule, step)
            if key in held:
                continue
            session.add(
                CaseProbe(
                    case_id=case_id,
                    key=key,
                    title=rule.title,
                    question=rule.question,
                    rationale=rule.understood,
                    dataset_kind=step.dataset,
                    spec={**step.spec, "dataset": step.dataset.value, "key": key},
                    # The auditor authored it and approved what it read back,
                    # which is the origin reserved for exactly this.
                    origin=ProbeOrigin.AUDITOR,
                    status=ProbeState.ACCEPTED,
                    # What has to be settled before this means anything. The
                    # round enforces it; the case carries it, because the case
                    # is where the question is settled.
                    waits_for=step.gate,
                )
            )
            written += 1
    await session.flush()
    return written


async def next_code(session: AsyncSession) -> str:
    """The code for a rule nobody has published before.

    Numbered rather than derived from the title: a code is what a case's probe
    key is built from and what a finding is filed under years later, and a
    title an auditor rewrites would otherwise take the history with it.
    """
    held = (await session.execute(select(PublishedRule.code).distinct())).scalars().all()
    used = {int(code[5:]) for code in held if code.startswith("AUTH-") and code[5:].isdigit()}
    return f"AUTH-{(max(used) + 1 if used else 1):04d}"


async def register(session: AsyncSession, *, retired: bool = False) -> list[PublishedRule]:
    """Every authored rule, newest version of each first.

    Retired versions are available rather than gone: "what runs now" and "what
    ran on that case last quarter" are different questions, and a store that
    could only answer the first would make a signed-off round unexplainable.
    """
    query = select(PublishedRule).order_by(PublishedRule.code, PublishedRule.version.desc())
    if not retired:
        query = query.where(PublishedRule.retired_at.is_(None))
    return list((await session.execute(query)).scalars().all())


async def gate_is_open(session: AsyncSession, case_id: uuid.UUID, gate: str) -> tuple[bool, str]:
    """Whether the decision a step waits on has been made. And if not, what is left.

    Counted through :func:`app.investigation.readings.outstanding_for`, which is
    the single place the counting regimes are chosen between - so a gate cannot
    come to a different answer from the tab badge, the section chip and the
    round's own pre-flight about whether the same queue is settled.

    A gate naming a question this build no longer asks is closed, and says so.
    Letting it open would run a measure over an input nobody settled, which is
    the clean zero the gate exists to prevent.
    """
    from . import readings

    question = questions().get(gate)
    if question is None:
        return False, f"{gate} is not a question this platform asks, so nothing can settle it."

    waiting = await readings.outstanding_for(session, case_id, question)
    if waiting:
        asking = getattr(question, "asking", gate)
        return False, (
            f"{waiting} decision(s) are outstanding on {asking.lower()}. This measure reads what "
            "that settles, so it has not been run: over an unsettled population it would read "
            "nothing and report a clean zero."
        )
    return True, ""


async def ask_for_what_would_settle_it(
    session: AsyncSession,
    case_id: uuid.UUID,
    *,
    probe: Probe,
    flagged: bool,
    measured: object,
    round_number: int,
) -> tuple[str, ...]:
    """Asks the taxpayer for what a flagged step needs and the case has not got.

    The last thing an authored rule could not do. A published rule could
    measure, flag and sit there: the auditor read a figure outside its
    threshold, and the document that would have settled it was not on the case
    and nobody asked for it.

    **The trigger is arithmetic, not judgement.** The step flagged, which is the
    threshold it was published with; ``needs`` names what would settle it, which
    the spec carries; and the case either holds that document or does not, which
    is a row. No model decides that evidence is insufficient - "insufficient"
    here means the thing that would settle it is absent, and that is countable.

    **Only what is absent.** A document already on the case is one the auditor
    can read, and asking the taxpayer to send it again is how a letter comes to
    contain items that make its author look as though they had not looked.

    **And nothing is sent.** The ask joins the case's one pending request and
    waits there with every other ask on the case, leaving in the single letter
    when the auditor finishes the review - which is what stops a rule that
    flags on forty cases sending forty emails. Making the same ask twice is one
    ask; ``ask_about_flag`` has deduplicated identical items since it was
    written, so a rule re-measuring the same gap each round adds nothing.

    Returns what it asked for, which is what the round records.
    """
    from . import schemas as S
    from . import service
    from .enums import AskKind
    from .ingestion import DOCUMENT_TO_DATASET

    if not flagged or not probe.needs:
        return ()

    held = set(
        (
            await session.execute(
                select(Dataset.kind).where(Dataset.case_id == case_id, Dataset.is_current.is_(True))
            )
        )
        .scalars()
        .all()
    )
    asked: list[str] = []
    for kind in probe.needs:
        dataset = DOCUMENT_TO_DATASET.get(kind)
        if dataset is not None and dataset in held:
            continue
        # What was measured and why that is the question, in the figures the
        # step actually produced. An auditor reading the letter a month later
        # can tell what asked for this, and the taxpayer can tell what it is
        # about - which a bare document name cannot do either of.
        said = probe.describe()
        wanted = (
            f"{said} This came to {measured}, which is outside what the rule allows, and the "
            "document that would settle it is not on the case."
        )
        await service.ask_about_flag(
            session,
            case_id,
            None,
            S.IssueAskBody(
                ask_kind=AskKind.DOCUMENT,
                question=wanted,
                document_kind=kind,
                decided_by="",
                rationale=f"Asked by {probe.title or probe.key}, which measured outside its threshold.",
            ),
            round_number,
        )
        asked.append(kind.value)
    return tuple(asked)


#: Fields no document states, that only a settled decision produces.
#:
#: A trial balance states a code, a name and figures. Which of those accounts
#: holds the revenue is nowhere in the file - it is what an auditor confirmed,
#: and `account_role` on a row is that confirmation and nothing else. So a
#: measurement reading this field reads a decision, and running it before the
#: decision is made does not fail: it matches no rows and reports a clean zero.
#:
#: Which makes the gate derivable rather than guessed. The planner does not
#: decide that a rule needs a confirmation - it reads which fields the
#: measurement touches and finds that one of them is produced by a question.
#: Nothing is inferred and no model is asked; the map is a fact about the
#: vocabulary.
#:
#: It is a closed list, and it says so. One entry is every field in the probe
#: vocabulary whose value a reading writes *today*; a field that becomes
#: reading-derived later and is not added here gets no gate, and a rule reading
#: it would publish, run, match nothing and report a clean zero. That is why
#: there is no fallback and no guess: both halves are checked - a key that is
#: not a field in the vocabulary and a value that is not a question the
#: platform asks are each a dead entry that would silently never fire, and
#: ``tests/test_a_rule_the_next_case_also_gets.py`` fails on either.
#:
#: Keyed by the field's spec name rather than by :class:`ProbeField`, because
#: the gate is read off the stored spec and that is the name a stored spec
#: carries.
_SETTLED_BY: dict[str, str] = {"account_role": "TB-ROLE"}


def gate_for(probe: Probe) -> str:
    """The question a measurement needs settled, where it reads one.

    Empty for the ordinary measurement over columns a file states, which is
    most of them - and a gate nobody needs would hold a rule for ever behind a
    decision that has nothing to do with it.
    """
    touched = {f.value for f in (probe.measure, probe.group_by) if f is not None}
    touched |= {condition.field.value for condition in probe.where}
    for name in sorted(touched):
        question = _SETTLED_BY.get(name)
        if question is not None:
            return question
    return ""


def workflow_for(probe: Probe, dataset: DatasetKind) -> Definition:
    """The workflow one compiled measurement becomes.

    One step today, because one measurement is one step - and the gate, where
    the measurement reads something an auditor has to settle first. A rule
    needing a classification *this platform does not already run* is a rule the
    planner cannot compose, and :class:`UnsupportedCapability` is what says so
    rather than a workflow that would decline for ever.
    """
    return read_definition(
        {
            "steps": [
                {
                    "id": "measure",
                    "capability": Capability.DETERMINISTIC_MEASURE.value,
                    "dataset": dataset.value,
                    "spec": probe.to_json(),
                    "gate": gate_for(probe),
                }
            ]
        }
    )
