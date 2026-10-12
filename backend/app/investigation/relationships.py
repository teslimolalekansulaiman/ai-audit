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
here joins the catalogue, and nothing here raises an issue on its own: a
confirmed relationship is a measured question, and the issue is the auditor's
to raise from it - which the card offers, beside asking the taxpayer, and which
it does not offer where the same two figures are already a comparison on the
reconciliation screen, because then the question is that comparison's.
"""

from __future__ import annotations

import re
import uuid
from decimal import Decimal, InvalidOperation

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..domain.accounts import ROLES
from ..domain.documents import DOCUMENT_KIND_LABELS, DocumentKind
from ..probes import engine
from ..probes.spec import (
    DATASET_FIELDS,
    NUMERIC_FIELDS,
    READ_AS_VALUES,
    CompareOp,
    Condition,
    Probe,
    ProbeField,
    ProbeShape,
    Side,
    SpecError,
)
from .enums import RECONCILIATION_SIDES, EventType, ProbeOrigin, ProbeState, SignalOrigin
from .models import (
    CaseProbe,
    Hypothesis,
    InvestigationEvent,
    InvestigationRound,
    ProbeResult,
    Reconciliation,
)
from .recon_labels import BRIDGE_LABELS, SIDE_LABELS
from .ref_names import readable, said
from .signals import same_figure
from .stages import round_label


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


# ------------------------------------------------------------- how a side reads
#: What each account role is called, for a filter on one.
_ROLE_LABELS = {spec.role.value: spec.label for spec in ROLES}

#: The columns a chart names an account by.
_ACCOUNT_FIELDS = frozenset({ProbeField.GL_ACCOUNT_CODE, ProbeField.ACCOUNT_NAME})

#: The columns a document dates its rows by, whose values are dates rather
#: than the file's own words.
_DATE_FIELDS = frozenset(engine.DATE_COLUMN.values())

_OPERATORS = {
    CompareOp.EQ: "is",
    CompareOp.NE: "is not",
    CompareOp.GT: "above",
    CompareOp.GTE: "at least",
    CompareOp.LT: "below",
    CompareOp.LTE: "at most",
    CompareOp.CONTAINS: "mentions",
}


def _document(dataset) -> str:
    """A document as every other screen names it."""
    try:
        return DOCUMENT_KIND_LABELS[DocumentKind(dataset.value)]
    except (ValueError, KeyError):
        return _label(dataset)


def _value(condition: Condition, value: object) -> str:
    """A filter's value: a figure or a date as written, the file's own words quoted."""
    if condition.field in NUMERIC_FIELDS or condition.field in _DATE_FIELDS:
        return str(value)
    return f"“{value}”"


def _filter_said(condition: Condition) -> str:
    """One filter, as the card reads it.

    An account is said as the account, whichever column of the chart the file
    names it by. A chart exported without codes identifies each account by its
    own words, so the column the spec calls a code holds a name - and "where gl
    account code is Project cost including EPC / CWIP" read as though a name
    had been mistaken for a code, over a figure that summed exactly the row it
    should have.
    """
    field, op = condition.field, condition.op
    if op is CompareOp.IS_NULL:
        return f"no {said(field.value)} stated"
    if op is CompareOp.NOT_NULL:
        return f"{said(field.value)} stated"
    if field in _ACCOUNT_FIELDS and op in (CompareOp.EQ, CompareOp.NE, CompareOp.CONTAINS):
        named = f"“{condition.value}”"
        return {
            CompareOp.EQ: f"account {named}",
            CompareOp.NE: f"accounts other than {named}",
            CompareOp.CONTAINS: f"accounts mentioning {named}",
        }[op]
    if field is ProbeField.ACCOUNT_ROLE and op in (CompareOp.EQ, CompareOp.NE):
        role = _ROLE_LABELS.get(str(condition.value), said(str(condition.value).lower()))
        return f"accounts {'' if op is CompareOp.EQ else 'not '}confirmed as {role}"
    if field is ProbeField.READ_AS and op in (CompareOp.EQ, CompareOp.NE):
        if str(condition.value) == "UNREAD":
            return "credits nobody has read" if op is CompareOp.EQ else "credits that have been read"
        answer = said(str(condition.value).lower())
        return f"credits {'' if op is CompareOp.EQ else 'not '}read as {answer}"
    if op is CompareOp.BETWEEN:
        return (
            f"{said(field.value)} between {_value(condition, condition.value)} "
            f"and {_value(condition, condition.upper)}"
        )
    return f"{said(field.value)} {_OPERATORS[op]} {_value(condition, condition.value)}"


def _population_said(population: Side) -> str:
    filters = " and ".join(_filter_said(condition) for condition in population.where)
    measure = said(population.measure.value)
    return f"{_document(population.dataset)}: {measure}" + (f", {filters}" if filters else "")


def side_said(side: Side) -> str:
    """One side of a relationship in words: each document, the column summed, its filter.

    The spec's own sentence - "closing debit of trial balance where gl account
    code is ..." - is the parser's, kept for reading a spec back by eye. This is
    the one a card shows and a request carries.
    """
    return "; plus ".join(_population_said(population) for population in side.populations)


def _accounts_named(probe: Probe) -> list[str]:
    """The accounts a relationship names, exactly as the file names them.

    What a request about it lists as the records concerned: a taxpayer looks up
    their own account by their own words, never by a name the platform gave it.
    """
    named = [
        str(condition.value)
        for side in (probe.own_side, probe.against)
        for population in side.populations
        for condition in population.where
        if condition.field in _ACCOUNT_FIELDS and condition.op is CompareOp.EQ and condition.value
    ]
    return list(dict.fromkeys(named))


#: One population's figure as the engine records it: "trial balance: 61,000,000.00 (1 row(s))".
_PART = re.compile(r"^.*?: (-?[\d,]+\.\d{2}) \((\d+) row\(s\)\)$")


def _parts_said(recorded: str, side: Side) -> str:
    """Each population's own figure, named as the side names it.

    The engine labels a part by its document alone, so two accounts from one
    trial balance read "trial balance: 61,000,000.00; trial balance:
    4,100,000.00" under a side that had just named them. Read back here in
    the side's own words, in the engine's order; left exactly as recorded
    where it does not read back one part per population.
    """
    parts = recorded.split("; ") if recorded else []
    populations = side.populations
    if not parts or len(parts) != len(populations):
        return recorded
    said_parts = []
    for part, population in zip(parts, populations, strict=True):
        found = _PART.match(part)
        if found is None:
            return recorded
        figure, rows = found.group(1), int(found.group(2))
        said_parts.append(f"{_population_said(population)}: {figure} ({rows} row{'' if rows == 1 else 's'})")
    return "; ".join(said_parts)


def _amount(value: object) -> Decimal | None:
    if value is None or value == "":
        return None
    try:
        return Decimal(str(value))
    except InvalidOperation:
        return None


def _figure(value: Decimal | None) -> str:
    return f"{value:,.2f}" if value is not None else ""


# ------------------------------------------------------ what else the case holds
def _same_as(left: Decimal | None, right: Decimal | None, comparisons: list[Reconciliation]) -> dict | None:
    """The comparison on the reconciliation screen that measures these two figures already.

    Both figures, either way round, to the riyal and above what is worth
    matching - the test the signals put to one difference seen twice
    (:func:`signals.same_figure`). The gap alone is not enough: two different
    pairs of figures can leave the same difference, and that is a coincidence
    rather than one measurement. Nothing about what the figures mean is
    matched, only the numbers.

    Case 7's input VAT account against the register's tax column left exactly
    what "TB Input VAT vs. VAT Return Input VAT" leaves, because the return
    states the register's tax to the halala: one gap, drawn twice, which would
    have reached the taxpayer as two requests.
    """
    if left is None or right is None:
        return None
    for record in comparisons:
        declared, reconstructed = record.declared, record.reconstructed
        if declared is None or reconstructed is None:
            continue
        if (same_figure(left, declared) and same_figure(right, reconstructed)) or (
            same_figure(left, reconstructed) and same_figure(right, declared)
        ):
            side = RECONCILIATION_SIDES.get(record.kind)
            return {
                "kind": record.kind.value,
                "label": BRIDGE_LABELS.get(record.kind, record.label),
                "side": SIDE_LABELS.get(side, "") if side is not None else "",
                "unexplained": str(record.unexplained) if record.unexplained is not None else "",
            }
    return None


def _raised(
    key: str, difference: Decimal | None, questions: list[Hypothesis], titles: dict[str, str]
) -> dict | None:
    """The question in Investigation this relationship's gap stands behind, if any.

    Its own first: the question a flagged relationship opened, or the one the
    auditor raised from the card, both filed under the reference the round
    recorded it by. Then the investigator's question stating the same figure -
    matched on the number, as the coordinator matches the two when it folds
    them into one, and on nothing about what the figures mean.
    """
    own = f"probe:{key}".lower()
    for question in questions:
        refs = {str(ref).lower().split("@", 1)[0] for ref in question.signal_refs or []}
        if (question.signal_key or "").lower() == own or own in refs:
            return _question(question, "raised", titles)
    for question in questions:
        if question.origin is SignalOrigin.CASE_INVESTIGATION and same_figure(
            difference, question.amount_at_stake
        ):
            return _question(question, "figure", titles)
    return None


def _question(question: Hypothesis, how: str, titles: dict[str, str]) -> dict:
    return {
        "id": str(question.id),
        "statement": readable(question.statement or question.signal_statement or "", titles),
        "state": question.state.value,
        "how": how,
    }


def _shown(
    record: CaseProbe,
    probe: Probe,
    result,
    measured_in: str,
    *,
    comparisons: list[Reconciliation],
    questions: list[Hypothesis],
    titles: dict[str, str],
    has_round: bool = True,
) -> dict:
    metrics = dict(getattr(result, "metrics", None) or {})
    left, right = _amount(metrics.get("left")), _amount(metrics.get("right"))
    difference = result.measured if result is not None else None
    title = readable(record.title, titles)
    this_side, against = side_said(probe.own_side), side_said(probe.against)

    leaves = difference is not None and difference != 0
    confirmed = record.status is ProbeState.ACCEPTED
    same_as = _same_as(left, right, comparisons)
    raised = _raised(record.key, difference, questions, titles)
    return {
        "id": str(record.id),
        "key": record.key,
        "title": title,
        # The model's own words, with the platform's spelling of a column put
        # back as the words it stands for: "vat_charged" is a database column,
        # and the card is read by an auditor.
        "question": readable(record.question, titles),
        "rationale": readable(record.rationale, titles),
        "origin": record.origin.value,
        "status": record.status.value,
        "specification": probe.describe(),
        "this_side": this_side,
        "against": against,
        "outcome": getattr(getattr(result, "status", None), "value", "") if result is not None else "",
        "summary": getattr(result, "summary", "") or "",
        "left": metrics.get("left", ""),
        "right": metrics.get("right", ""),
        "difference": str(difference) if difference is not None else "",
        "left_parts": _parts_said(metrics.get("left_parts", ""), probe.own_side),
        "right_parts": _parts_said(metrics.get("right_parts", ""), probe.against),
        "covers": metrics.get("covers", ""),
        "against_covers": metrics.get("against_covers", ""),
        "period_warning": metrics.get("period_warning", ""),
        "skipped_reason": getattr(result, "skipped_reason", None) or "",
        "measured_in": measured_in,
        "same_as": same_as,
        "raised": raised,
        # What an ask about it says before the auditor edits a word: the
        # relationship, both sides with their figures, and what is left between
        # them. Composed here, from figures the engine measured, so the request
        # cannot state a number the card does not.
        "asked_about": (
            f"{title} - {_figure(left)} ({this_side}) against {_figure(right)} ({against}), "
            f"a difference of {_figure(difference)}"
            if leaves and left is not None and right is not None
            else ""
        ),
        "references": _accounts_named(probe),
        "settled_by": [
            {"value": kind.value, "label": DOCUMENT_KIND_LABELS.get(kind, kind.value)} for kind in probe.needs
        ],
        # A question to put to the taxpayer where the auditor has confirmed
        # there is one: confirmed, and leaving something. Not where a comparison
        # above measures the same two figures - asked from both, one gap is two
        # items in one letter.
        "askable": confirmed and leaves and same_as is None,
        # And to raise in Investigation, where nothing there asks it already -
        # once the case has run a round, because Investigation lists nothing
        # before one. Not only once a round recorded it: a case runs two
        # rounds and no third, and a relationship confirmed after the second
        # would otherwise be a gap with no route to a finding.
        "raisable": confirmed and leaves and same_as is None and raised is None and has_round,
    }


async def _held(session: AsyncSession, case_id: uuid.UUID) -> list[tuple[CaseProbe, Probe]]:
    """Every comparison on the case not set aside, with its parsed spec."""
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
    return parsed


async def _measured(
    session: AsyncSession, case_id: uuid.UUID, parsed: list[tuple[CaseProbe, Probe]]
) -> list[dict]:
    """Each relationship as the card shows it.

    A confirmed one carries what the latest round recorded for it. One still
    waiting for the auditor, or confirmed since that round ran, is measured now
    against the same context a round builds - so the figure the auditor confirms
    is the one the next round will record, and it says which it is.
    """
    from .orchestrator import build_rule_context

    latest = await session.scalar(
        select(InvestigationRound)
        .where(InvestigationRound.case_id == case_id)
        .order_by(InvestigationRound.round_number.desc())
        .limit(1)
    )
    recorded: dict[uuid.UUID, ProbeResult] = {}
    comparisons: list[Reconciliation] = []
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
        comparisons = list(
            (
                await session.execute(
                    select(Reconciliation)
                    .where(Reconciliation.round_id == latest.id)
                    .order_by(Reconciliation.kind)
                )
            ).scalars()
        )
    questions: list[Hypothesis] = []
    titles: dict[str, str] = {}
    if parsed:
        questions = list(
            (
                await session.execute(
                    select(Hypothesis).where(Hypothesis.case_id == case_id).order_by(Hypothesis.created_at)
                )
            ).scalars()
        )
        named = select(CaseProbe.key, CaseProbe.title).where(CaseProbe.case_id == case_id)
        titles = {key: title for key, title in (await session.execute(named)).all() if key and title}

    ctx = None
    shown: list[dict] = []
    for record, probe in parsed:
        stored = recorded.get(record.id)
        if record.status is ProbeState.ACCEPTED and stored is not None:
            result, measured_in = stored, round_label(latest.round_number).lower()
        else:
            if ctx is None:
                ctx = await build_rule_context(session, case_id)
            result, measured_in = engine.execute(probe, ctx), "now"
        shown.append(
            _shown(
                record,
                probe,
                result,
                measured_in,
                comparisons=comparisons,
                questions=questions,
                titles=titles,
                has_round=latest is not None,
            )
        )
    return shown


async def listed(session: AsyncSession, case_id: uuid.UUID) -> dict:
    """Every comparison on the case that has not been set aside, measured.

    And whether a round is still to come, so a figure measured now is not
    promised a round that will never record it: a case runs two and no third.
    """
    from .stages import next_run

    return {
        "relationships": await _measured(session, case_id, await _held(session, case_id)),
        "vocabulary": vocabulary(),
        # Planning is not one of the two, so a case that has only planned
        # still has both rounds to come.
        "rounds_left": not (await next_run(session, case_id)).refused,
    }


async def raise_question(
    session: AsyncSession, case_id: uuid.UUID, probe_id: uuid.UUID, *, actor: str
) -> Hypothesis | None:
    """A confirmed relationship's gap, opened as a question in Investigation.

    The auditor's to raise - nothing raises one from a relationship on its own -
    so it opens as theirs, filed under the reference the round recorded the
    relationship by and keyed as a flagged one would be: the question carries
    the evidence it stands on, the card can say where it is, and a round that
    later flags the same relationship finds it open rather than raising a
    second. Refused, in words, where there is nothing to raise: not confirmed,
    not yet recorded by a round, leaving nothing, already asked in
    Investigation, or measured already by a comparison on the reconciliation
    screen. None where the case holds no such relationship.
    """
    from .coordinator import open_from_signals
    from .signals import raised_by_auditor

    found = [(record, probe) for record, probe in await _held(session, case_id) if record.id == probe_id]
    if not found:
        return None
    [(record, probe)] = found
    [shown] = await _measured(session, case_id, found)
    if not shown["raisable"]:
        raise Refused(_why_not_raisable(record, shown))

    latest = await session.scalar(
        select(InvestigationRound)
        .where(InvestigationRound.case_id == case_id)
        .order_by(InvestigationRound.round_number.desc())
        .limit(1)
    )
    left, right = _amount(shown["left"]), _amount(shown["right"])
    statement = (
        f"{shown['title']}: {_figure(left)} against {_figure(right)}, leaving "
        f"{_figure(_amount(shown['difference']))} between them."
    )
    # Filed under the round that recorded it, where one did. One measured
    # since is said to be, and cites no round: a reference to a round that
    # holds no such measurement would be evidence nobody can open.
    recorded = shown["measured_in"] != "now"
    signal = raised_by_auditor(
        statement=statement if recorded else f"{statement} Measured on the documents as they stand.",
        refs=[f"probe:{record.key}@r{latest.round_number}"] if recorded else [],
        needs=list(probe.needs),
        key=f"probe:{record.key}",
    )
    opened = await open_from_signals(session, case_id=case_id, round_=latest, signals=[signal], actor=actor)
    return opened[0] if opened else None


def _why_not_raisable(record: CaseProbe, shown: dict) -> str:
    if record.status is not ProbeState.ACCEPTED:
        return "Confirm the relationship first. A proposal nobody has confirmed is not a question yet."
    if shown["raised"] is not None:
        return "Investigation already asks about this gap. Open that question rather than raising a second."
    if shown["same_as"] is not None:
        return (
            f"These two figures are already compared as “{shown['same_as']['label']}”. "
            "Raise it from that comparison, so the gap is one question."
        )
    if _amount(shown["difference"]) in (None, 0):
        return "It leaves nothing between the two sides, so there is no gap to raise."
    return "Run a round first. Investigation lists its questions once the case has run one."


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


__all__ = [
    "Refused",
    "file_proposed",
    "listed",
    "measuring_the_same",
    "raise_question",
    "side_said",
    "vocabulary",
    "write",
]
