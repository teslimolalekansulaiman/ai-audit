"""Putting an authored check to a real file, once, before anybody approves it.

A read-back an auditor cannot disagree with is a read-back that proved nothing.
``Probe.describe()`` renders the compiled spec as a sentence - *"Total amount
excl vat of purchase register rows where vat rate is 0, flagged when above 0"* -
and that is the first half: it is the spec itself read back, not a paraphrase of
it, so approving the sentence is approving the thing that will run.

The second half is this module. A spec can read back perfectly and still be
wrong in the way that matters, and only the data shows it:

    0 of 4,912        the filter is wrong, or that register does not carry what
                      the check assumed it did
    4,912 of 4,912    the filter is not filtering. Approved, this raises a
                      finding per row - which CLAUDE.md rule 4 exists to
                      prevent and no amount of reading the spec would reveal
    14 of 4,912       worth looking at the fourteen

**The figure belongs to the case, not to the check.** A check that matched
nothing on one taxpayer's file is not a broken check, so nothing here is a
property of the rule and none of it may be stored as one. What the record keeps
is which of the four things happened, and against which file.

**Four outcomes, and one of them is that it was never run.** The screen the
"Create a new rule" button sits on is global - it is a sibling of the case
workspace, not a tab inside one - so there is frequently no case in hand at
all. Refusing to read a check until the auditor opens one would be the platform
declining where it could have answered; running it against nothing and showing
a zero would be worse. So a check may be approved never having been run, and
the record says so. That is the same discipline the engine rests on, turned
around: a check that did not look never reports a pass, and a check that was
never tried never claims it was.

**And the trial never writes.** A measurable check is arithmetic over rows the
case already holds, which costs nothing and changes nothing. A semantic one is
reported as the population it would be put to - how many rows carry a
description, and how many distinct wordings they come to - and deliberately not
run: putting criteria to a live register means model calls writing unconfirmed
readings against a taxpayer's case, for a check nobody has approved. The
population is what answers the sanity question anyway. A register where nothing
describes anything cannot answer a semantic check, and that is visible without
asking a model a single thing.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..ai.rule_builder import Answer, Plan
from ..ai.sweep import lines_of
from ..domain.documents import DOCUMENT_KIND_LABELS, DocumentKind
from ..ingest.mapper import fold
from ..models import AuditCase, Taxpayer
from ..probes import engine as probe_engine
from ..probes.spec import ProbeStatus
from .enums import DatasetKind, ParseStatus
from .models import Dataset
from .orchestrator import build_rule_context

__all__ = [
    "Candidate",
    "Trial",
    "Tried",
    "candidates",
    "never_tried",
    "try_it",
]


class Tried(StrEnum):
    """What came of a trial. See the module docstring."""

    #: Arithmetic ran. The figures are this case's, never the check's.
    MEASURED = "MEASURED"
    #: A semantic check: the rows it would be put to, and not the verdicts.
    POPULATION = "POPULATION"
    #: The case holds no rows of the document the check reads.
    NOTHING_TO_READ = "NOTHING_TO_READ"
    #: No case was chosen. The check has never been run against anything.
    NOT_TRIED = "NOT_TRIED"


@dataclass(frozen=True, slots=True)
class Candidate:
    """One case a check could be tried against, and how much of it there is."""

    case_id: uuid.UUID
    case_number: str
    taxpayer: str
    #: Rows of the document the check reads. The smaller side of a comparison,
    #: because that is the side that bounds what the trial can say.
    rows: int


@dataclass(frozen=True, slots=True)
class Trial:
    """What came of putting one authored check to one real file."""

    outcome: Tried
    case_id: uuid.UUID | None = None
    case_number: str = ""
    taxpayer: str = ""
    #: Rows the check looked at, and rows it reached.
    rows_evaluated: int = 0
    rows_matched: int = 0
    #: What the measurement came to, and the consideration behind the rows it
    #: matched. Both the engine's, both absent on anything but a measurement.
    measured: Decimal | None = None
    amount_matched: Decimal | None = None
    #: Whether the measurement passed the threshold the check states.
    triggered: bool = False
    #: The engine's own sentence about what it found.
    summary: str = ""
    #: For a semantic check: rows carrying a description at all, and the
    #: distinct wordings among them - which is what the reading would cost,
    #: since one wording is read once however many rows share it.
    described: int = 0
    wordings: int = 0
    #: What the figures are, or why there are none. Always set.
    note: str = ""

    @property
    def ran(self) -> bool:
        return self.outcome in (Tried.MEASURED, Tried.POPULATION)


def _label(dataset: DatasetKind) -> str:
    try:
        return DOCUMENT_KIND_LABELS[DocumentKind(dataset.value)]
    except (KeyError, ValueError):
        return dataset.value.replace("_", " ").lower()


def never_tried(reason: str = "") -> Trial:
    """The honest state when no case was chosen.

    Not an error and not a refusal. It is the fact that this check has been
    read and never run, which is a thing an auditor may decide is enough.
    """
    return Trial(
        outcome=Tried.NOT_TRIED,
        note=reason
        or (
            "This check has not been run against any file. The wording and the spec are what "
            "you have seen; how it behaves on a register is not."
        ),
    )


def before_any_trial(plan: Plan) -> Trial:
    """The state every plan starts in, worded for which kind of plan it is.

    A plan the platform could not express has nothing to try, and saying "it
    has not been run" about it would imply that running it is the step that is
    missing. It is not.
    """
    if plan.runnable:
        return never_tried()
    return never_tried(
        "There is nothing to run: the check could not be expressed as written, so no "
        "measurement and no criteria were produced."
    )


async def candidates(
    session: AsyncSession, plan: Plan, *, officer: str = "", limit: int = 12
) -> list[Candidate]:
    """The cases this check could actually be tried against, newest first.

    Narrowed to the ones that can answer, because a picker listing every case
    is a picker that mostly offers trials the engine is about to decline. A
    comparison needs both of its documents, so a case holding one of the two is
    not a candidate - it would produce a decline dressed as a choice.

    Scoped to one officer where one is given, which is what ``list_cases``
    already does. That is a choice about what to *offer*, not an access rule:
    :func:`try_it` takes a case id like every other route on this platform and
    checks only that the case exists, so nothing here should be read as
    enforcing who may see which taxpayer.
    """
    wanted = [kind for kind in plan.reads if kind is not None]
    if not plan.runnable or not wanted:
        return []

    rows: dict[uuid.UUID, Candidate] = {}
    for position, kind in enumerate(wanted):
        query = (
            select(AuditCase.id, AuditCase.case_number, Taxpayer.name, Dataset.row_count)
            .join(Taxpayer, Taxpayer.id == AuditCase.taxpayer_id)
            .join(Dataset, Dataset.case_id == AuditCase.id)
            .where(
                Dataset.kind == kind,
                Dataset.is_current.is_(True),
                Dataset.parse_status == ParseStatus.PARSED,
                Dataset.row_count > 0,
            )
            .order_by(AuditCase.created_at.desc())
            .limit(limit * 4)
        )
        if officer.strip():
            query = query.where(AuditCase.audit_officer == officer.strip())

        here = {
            case_id: Candidate(case_id=case_id, case_number=number, taxpayer=name, rows=count)
            for case_id, number, name, count in (await session.execute(query)).all()
        }
        if position == 0:
            rows = here
            continue
        # Both documents, and the row count becomes the smaller of the two: it
        # is shown so an auditor can pick a file with something in it, and the
        # larger side would overstate what the trial has to work with.
        rows = {
            case_id: Candidate(
                case_id=case_id,
                case_number=found.case_number,
                taxpayer=found.taxpayer,
                rows=min(found.rows, here[case_id].rows),
            )
            for case_id, found in rows.items()
            if case_id in here
        }

    return list(rows.values())[:limit]


async def try_it(session: AsyncSession, plan: Plan, case_id: uuid.UUID) -> Trial:
    """Runs the plan against one case, or says why it could not be."""
    if not plan.runnable:
        return never_tried(
            "There is nothing to run: the check could not be expressed as written, so no "
            "measurement and no criteria were produced."
        )

    case = await session.get(AuditCase, case_id)
    if case is None:
        return never_tried("That case is no longer on the system, so nothing was run.")
    taxpayer = await session.get(Taxpayer, case.taxpayer_id)
    where = {
        "case_id": case_id,
        "case_number": case.case_number,
        "taxpayer": taxpayer.name if taxpayer else "",
    }

    if plan.answer is Answer.DETERMINISTIC:
        return await _measure(session, plan, where)
    return await _population(session, plan, where)


async def _measure(session: AsyncSession, plan: Plan, where: dict) -> Trial:
    """The measurable half: the probe engine, on the real rows, for free."""
    if plan.probe is None:
        return Trial(outcome=Tried.NOT_TRIED, **where, note=never_tried().note)
    ctx = await build_rule_context(session, where["case_id"])
    result = probe_engine.execute(plan.probe, ctx)

    if result.status is ProbeStatus.NOT_RUN:
        return Trial(
            outcome=Tried.NOTHING_TO_READ,
            **where,
            note=result.skipped_reason
            or f"{where['case_number']} holds nothing the check could be run over.",
        )

    triggered = result.flagged
    matched = f"{result.rows_matched} of {result.rows_evaluated}"
    if plan.probe.threshold is None:
        verdict = (
            f"It matched {matched} rows. The check states no threshold, so it reports the "
            f"figure rather than flagging it."
        )
    elif triggered:
        verdict = f"It matched {matched} rows, and that is past the threshold: this file would be flagged."
    else:
        verdict = (
            f"It matched {matched} rows, and that is inside the threshold: this file would not be flagged."
        )

    return Trial(
        outcome=Tried.MEASURED,
        **where,
        rows_evaluated=result.rows_evaluated,
        rows_matched=result.rows_matched,
        measured=result.measured,
        amount_matched=result.amount_matched,
        triggered=triggered,
        summary=result.summary,
        note=(
            f"{verdict} These figures are {where['case_number']}'s, not the check's - a check "
            f"that matches nothing on one file is not a check that is wrong."
        ),
    )


async def _population(session: AsyncSession, plan: Plan, where: dict) -> Trial:
    """The semantic half: what the criteria would be put to, and nothing run.

    Deliberately short of the verdicts. Running criteria means model calls
    writing unconfirmed readings against a live case for a check nobody has
    approved, and the reading service's confirm gate exists precisely so that
    no reading counts until an auditor agrees it - which a trial cannot stand
    in for. What it can do is show whether the file could answer at all.
    """
    if plan.dataset is None:
        return Trial(outcome=Tried.NOT_TRIED, **where, note=never_tried().note)
    lines, population = await lines_of(session, where["case_id"], plan.dataset)
    if population == 0:
        return Trial(
            outcome=Tried.NOTHING_TO_READ,
            **where,
            note=(
                f"{where['case_number']} holds no {_label(plan.dataset).lower()} rows, so there "
                f"is nothing for the criteria to be put to."
            ),
        )

    wordings = len({fold(line.description.lower()) for line in lines})
    if not lines:
        note = (
            f"Of {population} rows, none carries a description. A check that turns on what the "
            f"transactions are cannot be answered from this file, whatever the criteria say - "
            f"which is a fact about the export, not about the taxpayer."
        )
    else:
        note = (
            f"The criteria would be put to {wordings} distinct wordings across {len(lines)} "
            f"described rows of {population}. One wording is read once however many rows share "
            f"it. The verdicts are not produced here: a reading counts only once an auditor has "
            f"confirmed it, and nothing is written against a case for a check that is not yet "
            f"approved."
        )

    return Trial(
        outcome=Tried.POPULATION,
        **where,
        rows_evaluated=population,
        described=len(lines),
        wordings=wordings,
        note=note,
    )
