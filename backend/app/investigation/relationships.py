"""Relationships between a case's documents, proposed and confirmed.

A reconciliation is declared in the catalogue: a comparison somebody wrote,
reviewed, and gave a meaning, an explanation list and a legal basis. What a
particular taxpayer's books should agree with is often nothing the catalogue
could have written in advance - what a project company capitalised against the
purchases, reverse-charge services and imports that built it; the financing a
statement shows arriving against the loan the books carry. A bridge declared
for every such pair would be a catalogue of one taxpayer's chart, which is the
bias working rule 1 forbids.

So these are probes. A comparison is proposed - by the investigator, which
writes the spec and never the figure, or by the auditor - and executed here and
by every round in Python. It counts once the auditor confirms it, and a
confirmed one is shown beside the reconciliations as what it is: a relationship
this audit established, with both sides and what is left between them. Nothing
here joins the catalogue, and nothing here raises an issue: a confirmed
relationship is a measured question, and the issue is the auditor's to raise
from it.
"""

from __future__ import annotations

import re
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..domain.accounts import ROLES
from ..probes import engine
from ..probes.spec import (
    DATASET_FIELDS,
    NUMERIC_FIELDS,
    READ_AS_VALUES,
    CompareOp,
    Probe,
    ProbeShape,
    SpecError,
)
from .enums import EventType, ProbeOrigin, ProbeState
from .models import CaseProbe, InvestigationEvent, InvestigationRound, ProbeResult


class Refused(ValueError):
    """A relationship that cannot be stored as written, with the reason."""


def _label(dataset) -> str:
    return dataset.value.replace("_", " ").capitalize()


def vocabulary() -> dict:
    """What a relationship may be written in: the documents, their columns, and the words.

    From the probe parser's own tables, so the form offering them and the
    parser accepting them cannot disagree.
    """
    return {
        "documents": [
            {
                "dataset": dataset.value,
                "label": _label(dataset),
                "fields": sorted(field.value for field in fields),
                "measures": sorted(field.value for field in fields if field in NUMERIC_FIELDS),
            }
            for dataset, fields in DATASET_FIELDS.items()
        ],
        "operators": [op.value for op in CompareOp],
        "read_as": list(READ_AS_VALUES),
        "roles": [{"value": spec.role.value, "label": spec.label} for spec in ROLES],
    }


def _shown(record: CaseProbe, probe: Probe, result, measured_in: str) -> dict:
    metrics = dict(getattr(result, "metrics", None) or {})
    return {
        "id": str(record.id),
        "key": record.key,
        "title": record.title,
        "question": record.question,
        "rationale": record.rationale,
        "origin": record.origin.value,
        "status": record.status.value,
        "specification": probe.describe(),
        "this_side": probe.own_side.describe(),
        "against": probe.against.describe(),
        "outcome": getattr(getattr(result, "status", None), "value", "") if result is not None else "",
        "summary": getattr(result, "summary", "") or "",
        "left": metrics.get("left", ""),
        "right": metrics.get("right", ""),
        "difference": str(result.measured) if result is not None and result.measured is not None else "",
        "left_parts": metrics.get("left_parts", ""),
        "right_parts": metrics.get("right_parts", ""),
        "covers": metrics.get("covers", ""),
        "against_covers": metrics.get("against_covers", ""),
        "period_warning": metrics.get("period_warning", ""),
        "skipped_reason": getattr(result, "skipped_reason", None) or "",
        "measured_in": measured_in,
    }


async def listed(session: AsyncSession, case_id: uuid.UUID) -> dict:
    """Every comparison on the case that has not been set aside, measured.

    A confirmed one carries what the latest round recorded for it. One still
    waiting for the auditor, or confirmed since that round ran, is measured now
    against the same context a round builds - so the figure the auditor confirms
    is the one the next round will record, and it says which it is.
    """
    from .orchestrator import build_rule_context

    records = [
        record
        for record in (
            await session.execute(
                select(CaseProbe)
                .where(CaseProbe.case_id == case_id, CaseProbe.status != ProbeState.DISMISSED)
                .order_by(CaseProbe.created_at, CaseProbe.key)
            )
        ).scalars()
    ]
    parsed: list[tuple[CaseProbe, Probe]] = []
    for record in records:
        # The shipped probes are the platform's own questions, reviewed like
        # code and shown with the checks; these are the ones this case's audit
        # proposed or wrote.
        if record.origin is ProbeOrigin.CATALOGUE:
            continue
        try:
            probe = Probe.from_json(record.spec)
        except SpecError:
            continue
        if probe.compares:
            parsed.append((record, probe))

    latest = await session.scalar(
        select(InvestigationRound)
        .where(InvestigationRound.case_id == case_id)
        .order_by(InvestigationRound.round_number.desc())
        .limit(1)
    )
    recorded: dict[uuid.UUID, ProbeResult] = {}
    if latest is not None and parsed:
        recorded = {
            row.probe_id: row
            for row in (
                await session.execute(
                    select(ProbeResult).where(
                        ProbeResult.round_id == latest.id,
                        ProbeResult.probe_id.in_([record.id for record, _ in parsed]),
                    )
                )
            ).scalars()
        }

    ctx = None
    shown: list[dict] = []
    for record, probe in parsed:
        stored = recorded.get(record.id)
        if record.status is ProbeState.ACCEPTED and stored is not None:
            shown.append(_shown(record, probe, stored, f"round {latest.round_number}"))
            continue
        if ctx is None:
            ctx = await build_rule_context(session, case_id)
        shown.append(_shown(record, probe, engine.execute(probe, ctx), "now"))
    return {"relationships": shown, "vocabulary": vocabulary()}


_KEYED = re.compile(r"[^a-z0-9]+")


async def measuring_the_same(session: AsyncSession, case_id: uuid.UUID, probe: Probe) -> CaseProbe | None:
    """A probe already on the case that measures what this one measures.

    Whatever it is called and whoever filed it, and whatever became of it: a
    question the auditor set aside stays set aside, and asking it again under
    another name does not revive it.
    """
    identity = probe.identity()
    for held in (await session.execute(select(CaseProbe).where(CaseProbe.case_id == case_id))).scalars():
        try:
            if Probe.from_json(held.spec).identity() == identity:
                return held
        except SpecError:
            continue
    return None


async def file_proposed(
    session: AsyncSession, case_id: uuid.UUID, probe: Probe, *, asking: str
) -> tuple[CaseProbe, bool]:
    """A model's question, filed as a proposal for the auditor; and whether it is new.

    The same populations asked about again are the same question, so a
    proposal is matched on what it measures before it is matched on its name,
    and the one already on the case is returned unchanged. A key already taken
    by a different question is never reused - the result recorded against it
    would be attributed to a question nobody asked - so the proposal gets a
    key of its own.
    """
    same = await measuring_the_same(session, case_id, probe)
    if same is not None:
        return same, False

    taken = set((await session.execute(select(CaseProbe.key).where(CaseProbe.case_id == case_id))).scalars())
    key, suffix = probe.key, 2
    while key in taken:
        key = f"{probe.key}-{suffix}"
        suffix += 1
    if key != probe.key:
        probe = Probe.from_json({**probe.to_json(), "key": key})

    record = CaseProbe(
        case_id=case_id,
        key=probe.key,
        title=probe.title,
        question=probe.question,
        rationale=probe.rationale,
        dataset_kind=probe.dataset,
        spec=probe.to_json(),
        origin=ProbeOrigin.MODEL_PROPOSED,
        status=ProbeState.PROPOSED,
        proposed_by=asking,
    )
    session.add(record)
    await session.flush()
    return record, True


async def write(
    session: AsyncSession,
    case_id: uuid.UUID,
    *,
    title: str,
    question: str,
    spec: dict,
    actor: str,
) -> CaseProbe:
    """The auditor's own relationship, confirmed as they write it.

    Refused where it is not a comparison or does not parse, and where the case
    already holds one measuring the same two sides - which is then the one to
    confirm, rather than a second beside it.
    """
    title = (title or "").strip()
    if not title:
        raise Refused("Say what the relationship is, so it can be found again.")
    key = _KEYED.sub("-", title.lower()).strip("-")[:48] or "relationship"
    try:
        probe = Probe.from_json(
            {**spec, "key": key, "title": title, "question": question, "origin": ProbeOrigin.AUDITOR.value}
        )
    except SpecError as error:
        raise Refused(str(error)) from error
    if probe.shape is not ProbeShape.COMPARE:
        raise Refused("A relationship puts one population against another: write it as a comparison.")

    identity = probe.identity()
    for held in (await session.execute(select(CaseProbe).where(CaseProbe.case_id == case_id))).scalars():
        try:
            if Probe.from_json(held.spec).identity() == identity:
                raise Refused(f"This case already measures that relationship, as {held.title!r}.")
        except SpecError:
            continue

    taken = {
        row
        for row in (
            await session.execute(select(CaseProbe.key).where(CaseProbe.case_id == case_id))
        ).scalars()
    }
    base, suffix = key, 2
    while key in taken:
        key = f"{base[:44]}-{suffix}"
        suffix += 1
    if key != probe.key:
        probe = Probe.from_json({**probe.to_json(), "key": key})

    record = CaseProbe(
        case_id=case_id,
        key=probe.key,
        title=probe.title,
        question=probe.question,
        rationale="",
        dataset_kind=probe.dataset,
        spec=probe.to_json(),
        origin=ProbeOrigin.AUDITOR,
        status=ProbeState.ACCEPTED,
        proposed_by=actor,
    )
    session.add(record)
    session.add(
        InvestigationEvent(
            case_id=case_id,
            event_type=EventType.PROBE_UPDATED,
            title=f"Relationship written: {probe.title}",
            detail={
                "key": probe.key,
                "origin": ProbeOrigin.AUDITOR.value,
                "status": ProbeState.ACCEPTED.value,
            },
            actor=actor,
        )
    )
    await session.flush()
    return record


__all__ = ["Refused", "file_proposed", "listed", "measuring_the_same", "vocabulary", "write"]
