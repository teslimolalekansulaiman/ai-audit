"""The case as one snapshot, with every value addressable by reference.

This is the only thing the AI layer reads. Whatever a capability does with a
case - investigate it, answer a question about it, draft a letter from it - it
starts here, so there is one place to audit what leaves the database and one
vocabulary for pointing at a number.

Two properties are load-bearing.

**No register rows.** A snapshot carries computed results: what a rule found,
what a probe measured, what a reconciliation could not explain. It never carries
the taxpayer's transactions. A model that wants to see lines has to ask for them
through a tool, which returns a bounded sample and records that it did.

**Every value has a reference.** ``probe:zero-rated-concentration@r3`` is enough
to find the observation again, in this round or a later one. Downstream, the
investigator cites references rather than restating figures, the drafter
resolves references back to the stored value, and the guard in
:mod:`app.ai.guards` rejects any number the model produced that is not one of
these. That chain is what stops a generated figure being mistaken for a
measured one, and it only holds because the reference - not the number - is what
travels.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..domain.documents import DocumentKind
from ..domain.gastat import activity_label
from ..investigation.enums import (
    DatasetKind,
    FlagStatus,
    ProbeOutcome,
    ReconciliationStatus,
    RequestItemStatus,
    RuleStatus,
    Severity,
)
from ..investigation.models import (
    AuditFlag,
    CaseProbe,
    Dataset,
    Finding,
    FlagDecision,
    FlagState,
    InvestigationRound,
    PackSheet,
    ProbeResult,
    Reconciliation,
    RequestItem,
    RuleResult,
    TaxpayerRequest,
)
from ..models import AuditCase, Taxpayer, TaxpayerActivity


class RefKind(StrEnum):
    """What a reference points at.

    The set is closed on purpose: a reference the index cannot resolve is a
    rejection, and that only means anything if the vocabulary is fixed.
    """

    RULE = "rule"
    PROBE = "probe"
    RECON = "recon"
    FLAG = "flag"
    FINDING = "finding"
    REQUEST = "request"
    DOCUMENT = "doc"


class Unit(StrEnum):
    """How to read an observation's value."""

    MONEY = "MONEY"
    COUNT = "COUNT"
    SHARE = "SHARE"
    RATE = "RATE"
    NONE = "NONE"


@dataclass(frozen=True, slots=True)
class EvidenceRef:
    """A stable pointer to one computed value in one round.

    Rendered as ``kind:key@rN``. The round is part of the identity because the
    same rule gives a different number in a later round, and a finding that
    cites round 3 must keep citing round 3 after round 4 has run.
    """

    kind: RefKind
    key: str
    round_number: int | None = None

    def __str__(self) -> str:
        suffix = f"@r{self.round_number}" if self.round_number is not None else ""
        return f"{self.kind.value}:{self.key}{suffix}"

    @classmethod
    def parse(cls, text: str) -> EvidenceRef | None:
        """Reads a reference back, or returns None if it is not one.

        Returns None rather than raising: the callers are guards checking model
        output, where a malformed reference is an ordinary rejection and not an
        exceptional condition.
        """
        raw = (text or "").strip()
        if ":" not in raw:
            return None
        kind_text, _, rest = raw.partition(":")
        try:
            kind = RefKind(kind_text.strip().lower())
        except ValueError:
            return None

        key, round_number = rest, None
        if "@r" in rest:
            key, _, round_text = rest.rpartition("@r")
            if not round_text.isdigit():
                return None
            round_number = int(round_text)
        key = key.strip()
        return cls(kind, key, round_number) if key else None


@dataclass(frozen=True, slots=True)
class Observation:
    """One measured fact, as computed by the deterministic layer.

    ``anomalous`` is the whole anomaly/finding distinction at its source: it
    says this value fell outside the band the rule or probe set for it, and
    nothing more. It is not a conclusion, it carries no VAT impact of its own,
    and it becomes a finding only by surviving the investigator's pipeline and
    then an auditor's decision.
    """

    ref: EvidenceRef
    label: str
    #: A sentence a person can read without seeing the underlying spec.
    statement: str
    value: Decimal | None = None
    unit: Unit = Unit.NONE
    anomalous: bool = False
    severity: Severity | None = None
    #: Named figures behind the value, pre-formatted. Never raw rows.
    detail: Mapping[str, str] = field(default_factory=dict)
    #: Document kinds that would help settle this observation, when known.
    needs: tuple[DocumentKind, ...] = ()
    dataset: DatasetKind | None = None

    def as_dict(self) -> dict:
        return {
            "ref": str(self.ref),
            "label": self.label,
            "statement": self.statement,
            "value": _plain(self.value),
            "unit": self.unit.value,
            "anomalous": self.anomalous,
            "severity": self.severity.value if self.severity else None,
            "detail": dict(self.detail),
            "needs": [kind.value for kind in self.needs],
            "dataset": self.dataset.value if self.dataset else None,
        }


@dataclass(frozen=True, slots=True)
class CaseFacts:
    """Who and what the case is about, and what the taxpayer is registered to do.

    The registered activity is here for one reason: it is the only statement
    about what this taxpayer does that the file cannot contradict by being
    wrong. Everything else about their business has to be read out of the
    documents they sent, and a register can be incomplete, mislabelled or
    simply describe a business that has moved on from its registration.

    That makes it a cross-check rather than the answer. A purchase that looks
    out of place against a *derived* profile might just mean the profile was
    read off too few lines; one that looks out of place against both the
    derived profile and the registration is a different kind of observation.
    Neither is a finding.
    """

    case_id: uuid.UUID
    case_number: str
    taxpayer_name: str
    tax_identification_number: str
    period_from: date | None
    period_to: date | None
    status: str
    creation_reason: str
    #: GASTAT (ISIC Rev. 4) divisions, primary first, rendered with their
    #: catalogue labels. Empty where the taxpayer registered none.
    registered_activities: tuple[str, ...] = ()

    def as_dict(self) -> dict:
        return {
            "case_number": self.case_number,
            "taxpayer": self.taxpayer_name,
            "tin": self.tax_identification_number,
            "period_from": self.period_from.isoformat() if self.period_from else None,
            "period_to": self.period_to.isoformat() if self.period_to else None,
            "status": self.status,
            "creation_reason": self.creation_reason,
            "registered_activities": list(self.registered_activities),
        }


@dataclass(frozen=True, slots=True)
class RoundFacts:
    round_id: uuid.UUID
    round_number: int
    status: str
    trigger: str
    started_at: datetime
    finished_at: datetime | None
    datasets: tuple[DatasetKind, ...] = ()

    def as_dict(self) -> dict:
        return {
            "round_number": self.round_number,
            "status": self.status,
            "trigger": self.trigger,
            "finished": self.finished_at.isoformat() if self.finished_at else None,
            "datasets_analysed": [kind.value for kind in self.datasets],
        }


@dataclass(frozen=True, slots=True)
class DocumentFacts:
    """What the case holds, and what it is still waiting on."""

    held: tuple[DocumentKind, ...] = ()
    #: Sheets uploaded but not yet confirmed as any kind. These are analysed by
    #: nothing, so anything computed from them is absent rather than wrong.
    unconfirmed_sheets: int = 0
    outstanding: tuple[str, ...] = ()

    def as_dict(self) -> dict:
        return {
            "held": [kind.value for kind in self.held],
            "unconfirmed_worksheets": self.unconfirmed_sheets,
            "outstanding_from_taxpayer": list(self.outstanding),
        }


@dataclass(frozen=True, slots=True)
class RequestFacts:
    ref: EvidenceRef
    request_number: str
    status: str
    sent_at: datetime | None
    due_at: date | None
    items_total: int
    items_outstanding: int
    outstanding_kinds: tuple[DocumentKind, ...] = ()

    def as_dict(self) -> dict:
        return {
            "ref": str(self.ref),
            "request_number": self.request_number,
            "status": self.status,
            "sent": self.sent_at.isoformat() if self.sent_at else None,
            "due": self.due_at.isoformat() if self.due_at else None,
            "items": self.items_total,
            "outstanding": self.items_outstanding,
            "outstanding_kinds": [kind.value for kind in self.outstanding_kinds],
        }


@dataclass(frozen=True, slots=True)
class FindingFacts:
    """An auditor-confirmed finding. The only kind the report may cite."""

    ref: EvidenceRef
    title: str
    statement: str
    amount: Decimal | None
    vat_impact: Decimal | None
    regulatory_reference: str
    round_number: int

    def as_dict(self) -> dict:
        return {
            "ref": str(self.ref),
            "title": self.title,
            "statement": self.statement,
            "amount": _plain(self.amount),
            "vat_impact": _plain(self.vat_impact),
            "regulatory_reference": self.regulatory_reference,
            "round_number": self.round_number,
        }


@dataclass(frozen=True, slots=True)
class DecidedFlag:
    """A flag the auditor has already ruled on.

    Carried so the investigator can leave it alone. Re-raising something an
    auditor has dismissed is how an assistant becomes noise.
    """

    ref: EvidenceRef
    title: str
    decision: str
    rationale: str


@dataclass(frozen=True, slots=True)
class CaseContext:
    """Everything the AI layer is allowed to know about one case."""

    case: CaseFacts
    round: RoundFacts | None = None
    observations: tuple[Observation, ...] = ()
    documents: DocumentFacts = field(default_factory=DocumentFacts)
    requests: tuple[RequestFacts, ...] = ()
    findings: tuple[FindingFacts, ...] = ()
    decided: tuple[DecidedFlag, ...] = ()

    # ------------------------------------------------------------- resolution
    def index(self) -> dict[str, Observation]:
        return {str(observation.ref): observation for observation in self.observations}

    def resolve(self, ref: EvidenceRef | str) -> Observation | None:
        key = str(ref)
        return self.index().get(key)

    def known_refs(self) -> frozenset[str]:
        """Every reference that resolves, including non-observation records."""
        refs = {str(observation.ref) for observation in self.observations}
        refs.update(str(record.ref) for record in self.requests)
        refs.update(str(record.ref) for record in self.findings)
        refs.update(str(record.ref) for record in self.decided)
        return frozenset(refs)

    def anomalies(self) -> tuple[Observation, ...]:
        """The observations that fell outside their band. Not findings."""
        return tuple(observation for observation in self.observations if observation.anomalous)

    def numbers(self) -> frozenset[str]:
        """Every figure that legitimately appears in this snapshot.

        The guard compares numeric literals in model output against this set.
        Values are held in several renderings - ``1234.50``, ``1,234.50``,
        ``1234.5`` - because which one a model happens to type should not decide
        whether a correct citation is rejected.
        """
        seen: set[str] = set()
        for observation in self.observations:
            _collect_number(seen, observation.value)
            for text in observation.detail.values():
                _collect_text(seen, text)
        for record in self.findings:
            _collect_number(seen, record.amount)
            _collect_number(seen, record.vat_impact)
        for record in self.requests:
            _collect_number(seen, Decimal(record.items_total))
            _collect_number(seen, Decimal(record.items_outstanding))
        return frozenset(seen)

    # ---------------------------------------------------------------- payload
    def as_prompt_dict(self, *, observations: Sequence[Observation] | None = None) -> dict:
        """The snapshot in the shape a prompt receives it.

        The single place where case data becomes prompt input, so what we send
        to a model is one function to read rather than a search through every
        capability. ``observations`` narrows it to a subset - the investigator
        works one cluster at a time and has no reason to carry the rest.
        """
        chosen = self.observations if observations is None else tuple(observations)
        return {
            "case": self.case.as_dict(),
            "round": self.round.as_dict() if self.round else None,
            "documents": self.documents.as_dict(),
            "observations": [observation.as_dict() for observation in chosen],
            "requests": [record.as_dict() for record in self.requests],
            "confirmed_findings": [record.as_dict() for record in self.findings],
            "already_decided": [
                {
                    "ref": str(record.ref),
                    "title": record.title,
                    "decision": record.decision,
                    "rationale": record.rationale,
                }
                for record in self.decided
            ],
        }


# --------------------------------------------------------------- construction
async def build(
    session: AsyncSession,
    case_id: uuid.UUID,
    *,
    round_number: int | None = None,
) -> CaseContext | None:
    """Assembles the snapshot for a case, pinned to one round.

    Pinned, not live: a capability reasoning about round 3 must see round 3's
    numbers, and the reason the request counter was wrong before was exactly
    this - datasets pinned to the round while requests read the present.
    """
    case = await session.get(AuditCase, case_id)
    if case is None:
        return None
    taxpayer = await session.get(Taxpayer, case.taxpayer_id)

    round_ = await _round(session, case_id, round_number)
    facts = CaseFacts(
        case_id=case.id,
        case_number=case.case_number,
        taxpayer_name=taxpayer.name if taxpayer else "Taxpayer",
        tax_identification_number=taxpayer.tin if taxpayer else "",
        period_from=case.tax_period_from,
        period_to=case.tax_period_to,
        status=case.status.value,
        creation_reason=case.creation_reason or "",
        registered_activities=await _activities(session, case.taxpayer_id),
    )

    observations: list[Observation] = []
    round_facts = None
    if round_ is not None:
        round_facts = await _round_facts(session, round_)
        observations.extend(await _rule_observations(session, round_))
        observations.extend(await _probe_observations(session, round_))
        observations.extend(await _reconciliation_observations(session, round_))

    as_at = None
    if round_ is not None:
        as_at = round_.finished_at or round_.started_at

    return CaseContext(
        case=facts,
        round=round_facts,
        observations=tuple(observations),
        documents=await _documents(session, case_id, as_at=as_at),
        requests=await _requests(session, case_id, as_at=as_at),
        findings=await _findings(session, case_id),
        decided=await _decided(session, case_id),
    )


async def _activities(session: AsyncSession, taxpayer_id: uuid.UUID) -> tuple[str, ...]:
    """The taxpayer's registered divisions, primary first, with their labels.

    Rendered through the catalogue rather than passed as bare codes: "41" means
    nothing to a model, and asking one to recall what ISIC division 41 covers
    would be inviting it to supply a fact from memory that the catalogue holds
    already.
    """
    codes = (
        (
            await session.execute(
                select(TaxpayerActivity.activity_code)
                .where(TaxpayerActivity.taxpayer_id == taxpayer_id)
                .order_by(TaxpayerActivity.position)
            )
        )
        .scalars()
        .all()
    )
    return tuple(activity_label(code) for code in codes)


async def _round(
    session: AsyncSession, case_id: uuid.UUID, round_number: int | None
) -> InvestigationRound | None:
    query = select(InvestigationRound).where(InvestigationRound.case_id == case_id)
    if round_number is not None:
        query = query.where(InvestigationRound.round_number == round_number)
    query = query.order_by(InvestigationRound.round_number.desc()).limit(1)
    return (await session.execute(query)).scalars().first()


async def _round_facts(session: AsyncSession, round_: InvestigationRound) -> RoundFacts:
    from ..investigation.models import RoundInput

    kinds = (await session.execute(select(RoundInput.kind).where(RoundInput.round_id == round_.id))).scalars()
    return RoundFacts(
        round_id=round_.id,
        round_number=round_.round_number,
        status=round_.status.value,
        trigger=round_.trigger.value,
        started_at=round_.started_at,
        finished_at=round_.finished_at,
        datasets=tuple(sorted(set(kinds), key=lambda kind: kind.value)),
    )


async def _rule_observations(session: AsyncSession, round_: InvestigationRound) -> list[Observation]:
    """One observation per rule that actually ran.

    NOT_RUN results are dropped rather than carried as zeroes. A rule that could
    not run measured nothing, and a model shown ``0 affected`` will read it as a
    clean result - which is the opposite of what it means.
    """
    results = (
        (
            await session.execute(
                select(RuleResult).where(RuleResult.round_id == round_.id).order_by(RuleResult.rule_code)
            )
        )
        .scalars()
        .all()
    )

    observations = []
    for result in results:
        if result.status is RuleStatus.NOT_RUN:
            continue
        detail = {key: str(value) for key, value in (result.metrics or {}).items()}
        if result.records_evaluated:
            detail.setdefault("records_evaluated", str(result.records_evaluated))
        if result.amount_affected is not None:
            detail.setdefault("amount_affected", _plain(result.amount_affected) or "")
        if result.vat_impact is not None:
            detail.setdefault("vat_impact", _plain(result.vat_impact) or "")

        observations.append(
            Observation(
                ref=EvidenceRef(RefKind.RULE, result.rule_code, round_.round_number),
                label=result.rule_name,
                statement=result.summary,
                value=Decimal(result.records_affected),
                unit=Unit.COUNT,
                anomalous=result.status in (RuleStatus.EXCEPTION, RuleStatus.WARNING),
                severity=result.severity,
                detail=detail,
            )
        )
    return observations


async def _probe_observations(session: AsyncSession, round_: InvestigationRound) -> list[Observation]:
    rows = (
        await session.execute(
            select(ProbeResult, CaseProbe)
            .join(CaseProbe, CaseProbe.id == ProbeResult.probe_id)
            .where(ProbeResult.round_id == round_.id)
            .order_by(CaseProbe.key)
        )
    ).all()

    observations = []
    for result, probe in rows:
        if result.status is ProbeOutcome.NOT_RUN:
            continue
        detail = {key: str(value) for key, value in (result.metrics or {}).items()}
        detail.setdefault("rows_matched", str(result.rows_matched))
        detail.setdefault("rows_evaluated", str(result.rows_evaluated))
        if result.amount_matched is not None:
            detail.setdefault("amount_matched", _plain(result.amount_matched) or "")

        spec = probe.spec or {}
        needs = tuple(
            kind for kind in (_document_kind(name) for name in spec.get("needs", [])) if kind is not None
        )
        observations.append(
            Observation(
                ref=EvidenceRef(RefKind.PROBE, probe.key, round_.round_number),
                label=probe.title,
                statement=result.summary or probe.question,
                value=result.measured,
                unit=_probe_unit(spec.get("shape")),
                anomalous=result.status is ProbeOutcome.FLAGGED,
                detail=detail,
                needs=needs,
                dataset=probe.dataset_kind,
            )
        )
    return observations


async def _reconciliation_observations(
    session: AsyncSession, round_: InvestigationRound
) -> list[Observation]:
    records = (
        (
            await session.execute(
                select(Reconciliation)
                .where(Reconciliation.round_id == round_.id)
                .order_by(Reconciliation.kind)
            )
        )
        .scalars()
        .all()
    )

    observations = []
    for record in records:
        detail = {
            "declared": _plain(record.declared) or "not stated",
            "reconstructed": _plain(record.reconstructed) or "not computed",
            "explained": _plain(record.explained) or "0.00",
            "declared_source": record.declared_source,
            "reconstructed_source": record.reconstructed_source,
        }
        unexplained = record.unexplained
        if unexplained is not None:
            # The figure itself, so what is at stake on a bridge that did not
            # close is readable rather than inferred. The key is the one
            # signals._amount_from looks for, and until this was written that
            # branch had never once been reached: every reconciliation signal
            # arrived carrying no amount at all, so nothing could rank it and
            # materiality could not assess it.
            detail["unexplained"] = _plain(unexplained) or "0.00"
        observations.append(
            Observation(
                ref=EvidenceRef(RefKind.RECON, record.kind.value, round_.round_number),
                label=record.label,
                statement=_reconciliation_sentence(record),
                value=unexplained,
                unit=Unit.MONEY,
                # The conclusion the runner already reached, not a second
                # opinion about the same two figures. Testing ``!= 0`` here was
                # exact-equality arithmetic standing where a tolerance belongs,
                # and it disagreed with the screen: a sales bridge 29 halalas
                # apart is reported MATCHED on the reconciliation tab and was
                # simultaneously raising an observation against the taxpayer.
                #
                # Only UNEXPLAINED. NOT_COMPARABLE is two populations that do
                # not measure the same supplies, and a residual between them is
                # not evidence of anything; NOT_RUN never computed one.
                anomalous=record.status is ReconciliationStatus.UNEXPLAINED,
                detail=detail,
            )
        )
    return observations


def _reconciliation_sentence(record: Reconciliation) -> str:
    """What this comparison concluded, in the words its own status settled on.

    Read off the status for the same reason ``anomalous`` is: a bridge whose
    residual sits inside tolerance reconciles, and a sentence that recomputed
    that from ``unexplained == 0`` said "leaving -0.29 unexplained" beside a
    tile reading *Reconciles*. One of the two was wrong and an auditor had no
    way to tell which.
    """
    declared = _plain(record.declared)
    reconstructed = _plain(record.reconstructed)
    unexplained = _plain(record.unexplained)
    if declared is None or reconstructed is None:
        return f"{record.label} could not be reconciled: one side was not available."
    sides = f"{declared} declared against {reconstructed} reconstructed"
    if record.status is ReconciliationStatus.MATCHED:
        return f"{record.label} reconciles: {sides}."
    if record.status is ReconciliationStatus.EXPLAINED:
        # Worth keeping apart from MATCHED. A bridge that needed an import VAT
        # line to close is a different statement from one that closed on its
        # own, and the difference is what an auditor would ask about next.
        explained = _plain(record.explained) or "0.00"
        return f"{record.label} reconciles once {explained} of known reconciling items is allowed: {sides}."
    if record.status is ReconciliationStatus.NOT_COMPARABLE:
        return f"{record.label}: {sides}, but the two sides do not measure the same supplies."
    if record.status is ReconciliationStatus.UNEXPLAINED and unexplained is not None:
        return f"{record.label}: {sides}, leaving {unexplained} unexplained."
    # Everything left reached no conclusion, including the rows written before
    # these statuses existed - migration 0047 leaves those at NOT_RUN on the
    # grounds that a status inferred later is not the one the round reached.
    # Those rows carry two figures and a residual. Reading the residual off
    # them is the inference that was refused; calling them reconciled is the
    # opposite one. Neither is said.
    return f"{record.label} could not be reconciled: {sides}."


async def _documents(session: AsyncSession, case_id: uuid.UUID, *, as_at: datetime | None) -> DocumentFacts:
    kinds = (
        await session.execute(
            select(Dataset.kind).where(Dataset.case_id == case_id, Dataset.is_current.is_(True))
        )
    ).scalars()
    held = tuple(sorted({_as_document_kind(kind) for kind in kinds}, key=lambda k: k.value))

    unconfirmed = await session.scalar(
        select(func.count())
        .select_from(PackSheet)
        .where(PackSheet.case_id == case_id, PackSheet.document_kind.is_(None))
    )

    return DocumentFacts(
        held=held,
        unconfirmed_sheets=int(unconfirmed or 0),
        outstanding=await _outstanding_descriptions(session, case_id, as_at=as_at),
    )


async def _outstanding_descriptions(
    session: AsyncSession, case_id: uuid.UUID, *, as_at: datetime | None
) -> tuple[str, ...]:
    query = (
        select(RequestItem)
        .join(TaxpayerRequest, TaxpayerRequest.id == RequestItem.request_id)
        .where(TaxpayerRequest.case_id == case_id, TaxpayerRequest.sent_at.is_not(None))
    )
    if as_at is not None:
        query = query.where(TaxpayerRequest.sent_at <= as_at)

    items = (await session.execute(query)).scalars().all()
    return tuple(
        item.description
        for item in items
        if item.status in (RequestItemStatus.OUTSTANDING, RequestItemStatus.INSUFFICIENT)
    )


async def _requests(
    session: AsyncSession, case_id: uuid.UUID, *, as_at: datetime | None
) -> tuple[RequestFacts, ...]:
    query = select(TaxpayerRequest).where(TaxpayerRequest.case_id == case_id)
    if as_at is not None:
        query = query.where(TaxpayerRequest.sent_at.is_not(None), TaxpayerRequest.sent_at <= as_at)
    query = query.order_by(TaxpayerRequest.request_number)

    records = (await session.execute(query)).scalars().all()
    out = []
    for record in records:
        outstanding = [
            item
            for item in record.items
            if item.status in (RequestItemStatus.OUTSTANDING, RequestItemStatus.INSUFFICIENT)
        ]
        out.append(
            RequestFacts(
                ref=EvidenceRef(RefKind.REQUEST, record.request_number),
                request_number=record.request_number,
                status=record.status.value,
                sent_at=record.sent_at,
                due_at=record.due_at,
                items_total=len(record.items),
                items_outstanding=len(outstanding),
                outstanding_kinds=tuple(
                    sorted({item.document_kind for item in outstanding}, key=lambda k: k.value)
                ),
            )
        )
    return tuple(out)


async def _findings(session: AsyncSession, case_id: uuid.UUID) -> tuple[FindingFacts, ...]:
    records = (
        (
            await session.execute(
                select(Finding).where(Finding.case_id == case_id).order_by(Finding.created_at)
            )
        )
        .scalars()
        .all()
    )
    return tuple(
        FindingFacts(
            ref=EvidenceRef(RefKind.FINDING, str(record.id)),
            title=record.title,
            statement=record.statement,
            amount=record.amount,
            vat_impact=record.vat_impact,
            regulatory_reference=record.regulatory_reference,
            round_number=record.round_number,
        )
        for record in records
    )


async def _decided(session: AsyncSession, case_id: uuid.UUID) -> tuple[DecidedFlag, ...]:
    rows = (
        await session.execute(
            select(FlagDecision, AuditFlag)
            .join(AuditFlag, AuditFlag.id == FlagDecision.flag_id)
            .where(AuditFlag.case_id == case_id)
            .order_by(FlagDecision.decided_at)
        )
    ).all()
    return tuple(
        DecidedFlag(
            ref=EvidenceRef(RefKind.FLAG, flag.flag_code),
            title=flag.title,
            decision=decision.decision.value,
            rationale=decision.rationale,
        )
        for decision, flag in rows
    )


async def open_flags(session: AsyncSession, round_id: uuid.UUID) -> list[tuple[FlagState, AuditFlag]]:
    """Flag states for a round, newest assessment first. Used by triage."""
    rows = (
        await session.execute(
            select(FlagState, AuditFlag)
            .join(AuditFlag, AuditFlag.id == FlagState.flag_id)
            .where(FlagState.round_id == round_id, FlagState.status != FlagStatus.NOT_APPLICABLE)
            .order_by(FlagState.severity, AuditFlag.flag_code)
        )
    ).all()
    return [(state, flag) for state, flag in rows]


# --------------------------------------------------------------------- helpers
def _plain(value: Decimal | None) -> str | None:
    if value is None:
        return None
    return format(value, "f")


def _collect_number(seen: set[str], value: Decimal | None) -> None:
    if value is None:
        return
    plain = format(value, "f")
    seen.add(plain)
    seen.add(plain.rstrip("0").rstrip(".") if "." in plain else plain)
    seen.add(f"{value:,}")
    try:
        seen.add(f"{value:,.2f}")
    except (ValueError, ArithmeticError):
        pass


def _collect_text(seen: set[str], text: str) -> None:
    """Adds any figure appearing inside a pre-formatted detail value."""
    token = ""
    for char in f"{text} ":
        if char.isdigit() or char in ".,-":
            token += char
        else:
            cleaned = token.strip(".,-")
            if cleaned and any(c.isdigit() for c in cleaned):
                seen.add(cleaned)
                seen.add(cleaned.replace(",", ""))
            token = ""


def _probe_unit(shape: str | None) -> Unit:
    match shape:
        case "COUNT" | "DISTINCT":
            return Unit.COUNT
        case "SUM":
            return Unit.MONEY
        case "SHARE" | "CONCENTRATION":
            return Unit.SHARE
        case _:
            return Unit.NONE


def _document_kind(name: object) -> DocumentKind | None:
    try:
        return DocumentKind(str(name))
    except ValueError:
        return None


def _as_document_kind(kind: DatasetKind) -> DocumentKind:
    """Dataset kinds are a subset of document kinds, sharing their names."""
    return DocumentKind(kind.value)


def cluster(observations: Iterable[Observation]) -> list[tuple[str, tuple[Observation, ...]]]:
    """Groups anomalies into the units an investigation actually works in.

    Clustering by dataset is deliberately blunt. A finer key - counterparty, or
    return box - would split evidence that belongs together, and the point of a
    cluster is to put every anomaly bearing on one question in front of the
    model at the same time.
    """
    buckets: dict[str, list[Observation]] = {}
    for observation in observations:
        key = observation.dataset.value if observation.dataset else _bucket_for(observation.ref)
        buckets.setdefault(key, []).append(observation)
    return [(key, tuple(values)) for key, values in sorted(buckets.items())]


def _bucket_for(ref: EvidenceRef) -> str:
    if ref.kind is RefKind.RECON:
        return "RECONCILIATION"
    if ref.kind is RefKind.RULE:
        prefix = ref.key.split("-")[0]
        return {"SR": "SALES_REGISTER", "PR": "PURCHASE_REGISTER", "VR": "VAT_RETURN"}.get(prefix, "GENERAL")
    return "GENERAL"
