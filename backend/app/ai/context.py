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
    CorrespondenceStatus,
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
    Correspondence,
    CorrespondenceAskReading,
    CorrespondenceReplyReading,
    Dataset,
    Finding,
    FlagDecision,
    FlagState,
    Hypothesis,
    InvestigationRound,
    PackSheet,
    ProbeResult,
    Reconciliation,
    RequestItem,
    RuleResult,
    TaxpayerRequest,
)
from ..models import AuditCase, CaseDocument, Taxpayer, TaxpayerActivity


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
    #: A question the investigation is working, which outlives the round that
    #: opened it and so carries no round in its reference.
    HYPOTHESIS = "hypothesis"
    #: One letter on the case file, in either direction.
    LETTER = "letter"
    #: One reading question - what is being asked of a population's wordings,
    #: and how much of it an auditor has agreed.
    READING = "reading"


class Unit(StrEnum):
    """How to read an observation's value."""

    MONEY = "MONEY"
    COUNT = "COUNT"
    SHARE = "SHARE"
    RATE = "RATE"
    NONE = "NONE"


class Basis(StrEnum):
    """What a MONEY figure measures. Stated by whatever produced it, never
    inferred from the number or from the name of the field holding it.

    ``Unit.MONEY`` says a figure is in riyals and stops there, and a snapshot
    that says no more than that invites the one mistake an auditor cannot spot
    from the outside: a consideration quoted as tax. Half a million riyals of
    purchases and half a million riyals of VAT on purchases are the same token
    in a prompt, and an assistant that calls the first one tax has multiplied
    the taxpayer's exposure by roughly six and shown its working.

    So the vocabulary separates them, and ``UNSTATED`` is a real answer rather
    than a gap to be filled in later. A rule that sums ``amount_affected`` is
    summing a VAT difference on one rule and a gross line total on the next;
    neither the rule nor anything downstream knows which, and saying so is the
    honest report. :func:`app.ai.guards.check_basis` is what makes the
    distinction load-bearing: a figure the snapshot did not call tax cannot be
    described as tax in an answer.
    """

    #: VAT itself.
    TAX = "TAX"
    #: Consideration, a taxable base, a turnover - the figure tax is charged on.
    BASE = "BASE"
    #: A residual, a difference or a flow: what a bridge did not close by, what
    #: moved through an account. Neither tax nor the base it sits on.
    MOVEMENT = "MOVEMENT"
    #: Its producer did not say, so nothing may.
    UNSTATED = "UNSTATED"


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
    #: What ``value`` measures, where the unit is MONEY. Defaults to UNSTATED
    #: so a builder that says nothing says nothing, rather than a figure
    #: arriving as tax because nobody thought about it.
    basis: Basis = Basis.UNSTATED
    anomalous: bool = False
    severity: Severity | None = None
    #: Named figures behind the value, pre-formatted. Never raw rows.
    detail: Mapping[str, str] = field(default_factory=dict)
    #: What the named figures in ``detail`` measure, for the keys whose producer
    #: knows. A key absent from here is UNSTATED - never read off its name,
    #: because ``amount_affected`` is a VAT difference on one rule and a gross
    #: line total on the next.
    detail_basis: Mapping[str, Basis] = field(default_factory=dict)
    #: Document kinds that would help settle this observation, when known.
    needs: tuple[DocumentKind, ...] = ()
    dataset: DatasetKind | None = None

    @property
    def money_basis(self) -> Basis | None:
        """The basis, where there is a money figure for it to describe."""
        return self.basis if self.unit is Unit.MONEY and self.value is not None else None

    def as_dict(self) -> dict:
        return {
            "ref": str(self.ref),
            "label": self.label,
            "statement": self.statement,
            "value": _plain(self.value),
            "unit": self.unit.value,
            "measures": basis.value if (basis := self.money_basis) else None,
            "anomalous": self.anomalous,
            "severity": self.severity.value if self.severity else None,
            "detail": dict(self.detail),
            "detail_measures": {key: value.value for key, value in self.detail_basis.items()},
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
class HypothesisFacts:
    """One question the investigation is working, and where it has got to.

    Not an :class:`Observation`, because a hypothesis is not a measured fact:
    it has a state rather than a value, most of them are closed having found
    nothing, and ``anomalous`` would be a claim about the taxpayer that no rule
    made. It travels beside the observations for the same reason a finding
    does - it can be cited, and the figure on it has to be legal to quote.

    ``amount_at_stake`` carries its :class:`Basis` because the figure is read
    out of whichever pocket the signal filled: a rule's VAT impact on one
    question and a gross line total on the next. Quoting the second as tax
    would overstate the exposure several times over, and nothing about the
    number itself says which it is.
    """

    ref: EvidenceRef
    origin: str
    #: What the signal said, in the words of whatever raised it.
    signal: str
    #: The explanation being tested. Empty while nothing has proposed one.
    statement: str
    prediction: str
    state: str
    #: Why it is in that state, in the coordinator's words. A state with no
    #: stated reason is unreviewable, and an assistant asked "why is this still
    #: open" has nothing to answer from.
    state_reason: str
    evidence_grade: str
    grade_reason: str
    #: Document kinds that would settle it, so "what would close this" is
    #: answerable without the model proposing documents of its own.
    would_settle_it: tuple[DocumentKind, ...] = ()
    amount_at_stake: Decimal | None = None
    basis: Basis = Basis.UNSTATED
    priority: str = ""
    priority_reason: str = ""
    opened_round: int = 0
    settled: bool = False

    def as_dict(self) -> dict:
        return {
            "ref": str(self.ref),
            "origin": self.origin,
            "signal": self.signal,
            "statement": self.statement,
            "prediction": self.prediction,
            "state": self.state,
            "state_reason": self.state_reason,
            "evidence_grade": self.evidence_grade,
            "grade_reason": self.grade_reason,
            "would_settle_it": [kind.value for kind in self.would_settle_it],
            "amount_at_stake": _plain(self.amount_at_stake),
            "measures": self.basis.value if self.amount_at_stake is not None else None,
            "priority": self.priority,
            "priority_reason": self.priority_reason,
            "opened_round": self.opened_round,
            "settled": self.settled,
        }


@dataclass(frozen=True, slots=True)
class ReplyPoint:
    """One thing the taxpayer's reply was read as saying, after confirmation.

    The quotation is the taxpayer's own words, verified against the reply
    before it was stored. It travels rather than the letter body for two
    reasons: a reply is a document and documents do not go into snapshots, and
    a paragraph an auditor has confirmed the reading of is a different kind of
    evidence from one nobody has looked at.
    """

    ask: str
    stance: str
    quote: str


@dataclass(frozen=True, slots=True)
class LetterFacts:
    """One letter on the case file, in whichever direction it travelled.

    Only letters that actually went out or actually came in. A draft is a
    proposal an auditor has not sent, and an assistant telling them the
    taxpayer has been asked for something on the strength of one would be
    reporting an event that did not happen.

    What it was read as saying is carried only once an auditor has confirmed
    that reading. ``read_unconfirmed`` says a reading exists and has not been
    agreed, so the absence of items is never mistaken for a letter that asked
    for nothing.
    """

    ref: EvidenceRef
    kind: str
    inbound: bool
    subject: str
    sent_at: datetime | None
    round_number: int | None = None
    #: What a confirmed reading says this letter asked for.
    asked: tuple[str, ...] = ()
    #: What a confirmed reading says this reply answers, and how.
    answered: tuple[ReplyPoint, ...] = ()
    #: Other things the reply raised that answer no ask, once confirmed.
    notes: tuple[str, ...] = ()
    #: A reading of this letter exists and nobody has agreed it yet.
    read_unconfirmed: bool = False

    def as_dict(self) -> dict:
        return {
            "ref": str(self.ref),
            "kind": self.kind,
            "direction": "from the taxpayer" if self.inbound else "to the taxpayer",
            "subject": self.subject,
            "sent": self.sent_at.isoformat() if self.sent_at else None,
            "round_number": self.round_number,
            "asked_for": list(self.asked),
            "answers": [
                {"ask": point.ask, "stance": point.stance, "quote": point.quote} for point in self.answered
            ],
            "also_said": list(self.notes),
            "reading_not_confirmed": self.read_unconfirmed,
        }


@dataclass(frozen=True, slots=True)
class ReadingFacts:
    """One reading question, and how much of it an auditor has settled.

    A summary and never the wordings themselves. A register's distinct
    descriptions are closer to rows than to computed results, and the rule this
    module rests on is that rows are asked for through a tool - which returns a
    bounded sample and records that it did - rather than shipped in a prompt.

    ``confirmed`` against ``wordings`` is the load-bearing pair. A reading is a
    model's proposal until an auditor agrees it, the comparison behind it is a
    Critical-level one, and an assistant that reported a proposed
    classification as the answer would be the confirm gate not existing.
    """

    ref: EvidenceRef
    #: What each wording is being asked, in the question's own words.
    asking: str
    #: The rule this settles, so "what does agreeing this change" is answerable.
    feeds: str
    population: str
    #: Distinct wordings an auditor has agreed, and distinct wordings still
    #: waiting on one. Both are the services' own counts, read through the same
    #: view the tab's badge reads: rule 22 has a rule this could not have
    #: guessed - a deposit reading that names an account nobody has established
    #: is outstanding even though the reading itself is agreed - and a tally
    #: recomputed here would not know it. Their sum is not published as a
    #: total for the same reason.
    confirmed: int = 0
    awaiting: int = 0
    available: bool = True
    #: Why there is nothing to read, when there is nothing to read.
    unavailable_reason: str = ""

    @property
    def settled(self) -> bool:
        """Nothing here is waiting on the auditor, and there was something to wait on."""
        return self.available and self.awaiting == 0

    def as_dict(self) -> dict:
        return {
            "ref": str(self.ref),
            "asking": self.asking,
            "feeds": self.feeds,
            "population": self.population,
            "confirmed_by_auditor": self.confirmed,
            "awaiting_the_auditor": self.awaiting,
            "available": self.available,
            "unavailable_reason": self.unavailable_reason,
            "settled": self.settled,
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
    hypotheses: tuple[HypothesisFacts, ...] = ()
    letters: tuple[LetterFacts, ...] = ()
    #: ``None`` where they were not gathered, which is not the same fact as no
    #: question having anything outstanding. Counting them reads the registers
    #: the questions are put to, so the callers with no use for them do not pay
    #: for it - and the distinction is kept rather than flattened to an empty
    #: tuple, because an empty list of reading questions in a prompt reads as
    #: "nothing left to settle", which is the false pass this platform exists
    #: to refuse.
    readings: tuple[ReadingFacts, ...] | None = None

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
        refs.update(str(record.ref) for record in self.hypotheses)
        refs.update(str(record.ref) for record in self.letters)
        refs.update(str(record.ref) for record in self.readings or ())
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
        for record in self.hypotheses:
            _collect_number(seen, record.amount_at_stake)
        for record in self.readings or ():
            _collect_number(seen, Decimal(record.confirmed))
            _collect_number(seen, Decimal(record.awaiting))
        return frozenset(seen)

    def bases(self) -> dict[str, frozenset[Basis]]:
        """Every money figure in the snapshot against what its producers say it
        measures.

        Keyed on the rendering rather than the value, so it lines up with the
        tokens :mod:`app.ai.guards` reads out of model output - the same reason
        :meth:`numbers` holds several renderings of one figure.

        A figure stated in two places with two bases collects both, and the
        guard treats that as tax being one lawful reading of it. That is the
        right way round: the risk is a consideration described as tax, not a
        tax figure described too cautiously.
        """
        found: dict[str, set[Basis]] = {}

        def note(value: Decimal | None, basis: Basis) -> None:
            if value is None:
                return
            renderings: set[str] = set()
            _collect_number(renderings, value)
            for text in renderings:
                found.setdefault(text, set()).add(basis)

        for observation in self.observations:
            if observation.unit is Unit.MONEY:
                note(observation.value, observation.basis)
            for key, text in observation.detail.items():
                # Only where the whole value is one figure. A composite string
                # would spread one key's basis over every number in it, and the
                # direction that gets wrong is the dangerous one.
                figure = _single_figure(text)
                if figure is not None:
                    note(figure, observation.detail_basis.get(key, Basis.UNSTATED))
        for finding in self.findings:
            # The two are separate columns on a finding, which is the whole
            # reason a finding can be quoted safely and a hypothesis cannot.
            note(finding.vat_impact, Basis.TAX)
            note(finding.amount, Basis.UNSTATED)
        for question in self.hypotheses:
            note(question.amount_at_stake, question.basis)
        return {key: frozenset(value) for key, value in found.items()}

    # ---------------------------------------------------------------- payload
    def as_prompt_dict(self, *, observations: Sequence[Observation] | None = None) -> dict:
        """The snapshot in the shape a prompt receives it.

        The single place where case data becomes prompt input, so what we send
        to a model is one function to read rather than a search through every
        capability. ``observations`` narrows it to a subset - the investigator
        works one cluster at a time and has no reason to carry the rest.
        """
        chosen = self.observations if observations is None else tuple(observations)
        payload = {
            "case": self.case.as_dict(),
            "round": self.round.as_dict() if self.round else None,
            "documents": self.documents.as_dict(),
            "observations": [observation.as_dict() for observation in chosen],
            "requests": [record.as_dict() for record in self.requests],
            "confirmed_findings": [record.as_dict() for record in self.findings],
            "open_questions": [record.as_dict() for record in self.hypotheses],
            "correspondence": [record.as_dict() for record in self.letters],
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
        # Which standing comparisons this case can draw, and what each of the
        # rest is missing.
        #
        # Read off the catalogue's own `requires`. Without it the names were all
        # anything had to go on, and "exports against the return" and "exports
        # against the sales register" read as the same thing - so a question
        # about exports on a case with no return was answered with the one that
        # could not run, and the answer was about the missing return rather than
        # about the taxpayer.
        payload["reconciliations"] = self.reach()

        # Present only where they were gathered. An absent key is a question
        # nobody asked; an empty list would be an answer nobody measured.
        if self.readings is not None:
            payload["readings"] = [record.as_dict() for record in self.readings]
        return payload

    def reach(self) -> dict:
        """What the standing comparisons can and cannot do on this case."""
        from ..investigation.ingestion import DOCUMENT_TO_DATASET
        from ..rules.recon_catalogue import out_of_reach, within_reach

        held = {
            dataset for kind in self.documents.held if (dataset := DOCUMENT_TO_DATASET.get(kind)) is not None
        }
        return {
            "can_be_drawn": [kind.value for kind in within_reach(held)],
            "cannot_be_drawn": {
                kind.value: [dataset.value for dataset in absent]
                for kind, absent in out_of_reach(held).items()
            },
            "note": (
                "These are the comparisons somebody wrote in advance. A comparison that is not "
                "here is not one this case cannot make - ask for it as a measurement."
            ),
        }


# --------------------------------------------------------------- construction
async def build(
    session: AsyncSession,
    case_id: uuid.UUID,
    *,
    round_number: int | None = None,
    readings: bool = False,
) -> CaseContext | None:
    """Assembles the snapshot for a case, pinned to one round.

    Pinned, not live: a capability reasoning about round 3 must see round 3's
    numbers, and the reason the request counter was wrong before was exactly
    this - datasets pinned to the round while requests read the present.

    ``readings`` is off by default because counting them reads the registers
    the questions are put to, which costs an order of magnitude more than
    everything else here put together, and the investigator has no use for
    them. The capability that answers an auditor's questions asks for them; the
    rest leave :attr:`CaseContext.readings` at ``None``, which says they were
    not gathered rather than that nothing is outstanding.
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
        hypotheses=await _hypotheses(session, case_id),
        letters=await _letters(session, case_id, as_at=as_at),
        readings=await _readings(session, case_id) if readings else None,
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
                # ``vat_impact`` is the one figure a rule states the meaning of.
                # ``amount_affected`` is whatever that rule summed - a VAT
                # difference on one, a gross line total on the next - so it
                # goes without a basis rather than with a guessed one.
                detail_basis={"vat_impact": Basis.TAX} if "vat_impact" in detail else {},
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
                # A probe's shape says it summed money; nothing in the spec
                # says whether it summed tax or the consideration under it, so
                # the basis stays UNSTATED and the guard keeps it out of any
                # sentence calling it tax.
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
        # What could not be placed, and what the difference would be counting
        # it - beside the residual and never inside it. See
        # `app.investigation.reconciliation._settled`.
        position = record.position or {}
        band = position.get("band") or {}
        if band:
            detail["unplaced"] = str(band.get("unplaced") or "")
            if band.get("established"):
                detail["difference_counting_the_unplaced"] = str(band.get("widest") or "")
        proposed = position.get("as_proposed") or {}
        if proposed:
            detail["on_unconfirmed_readings_comparable"] = str(proposed.get("comparable") or "")
            detail["on_unconfirmed_readings_comparable_less_declared"] = str(
                proposed.get("comparable_less_declared") or ""
            )
            detail["on_unconfirmed_readings_unplaced"] = str(proposed.get("unplaced") or "")
        # A books comparison held for want of confirmed roles, drawn again on
        # the roles as proposed. Beside the held result and never as its own:
        # the record's two sides stay empty, so nothing here is a residual.
        roles = position.get("on_proposed_roles") or {}
        if roles:
            detail["on_proposed_roles_declared"] = str(roles.get("declared") or "")
            detail["on_proposed_roles_reconstructed"] = str(roles.get("reconstructed") or "")
            detail["on_proposed_roles_difference"] = str(roles.get("difference") or "")
        observations.append(
            Observation(
                ref=EvidenceRef(RefKind.RECON, record.kind.value, round_.round_number),
                label=record.label,
                statement=_reconciliation_sentence(record),
                value=unexplained,
                unit=Unit.MONEY,
                # A residual, whatever the two sides measure. True of every
                # bridge in the catalogue: the gap between a declared figure
                # and a reconstructed one is neither the tax nor the base, and
                # a bridge that compares two VAT control totals leaves a
                # difference that is still a difference.
                basis=Basis.MOVEMENT,
                # The conclusion the runner already reached, not a second
                # opinion about the same two figures. Testing ``!= 0`` here was
                # exact-equality arithmetic standing where a tolerance belongs,
                # and it disagreed with the screen: a sales bridge 29 halalas
                # apart is reported MATCHED on the reconciliation tab and was
                # simultaneously raising an observation against the taxpayer.
                #
                # UNEXPLAINED, and an overlap - the same purchase found on two
                # files, which is a question though not a residual. NOT_COMPARABLE
                # is two populations that do not measure the same supplies, and
                # a residual between them is not evidence of anything; NOT_RUN
                # never computed one.
                anomalous=record.status in _ANOMALOUS,
                detail=detail,
                detail_basis={"unexplained": Basis.MOVEMENT},
            )
        )
    return observations


#: What a reconciliation can conclude that is worth a question.
_ANOMALOUS = frozenset({ReconciliationStatus.UNEXPLAINED, ReconciliationStatus.OVERLAPPING})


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
    roles = (getattr(record, "position", None) or {}).get("on_proposed_roles") or {}
    if record.status is ReconciliationStatus.NOT_COMPARABLE and roles:
        # Held: no account it reads is confirmed. What the proposals would
        # give is said as that, so it can be cited and never as a difference
        # the comparison found.
        taken = "; ".join(
            f"{account.get('reference')} as {account.get('role')}" for account in roles.get("accounts") or []
        )
        return (
            f"{record.label} is held: no account it reads has been confirmed. On the account roles "
            f"proposed and not yet confirmed{f' ({taken})' if taken else ''}, it would put "
            f"{roles.get('declared')} ({roles.get('declared_source')}) against {roles.get('reconstructed')} "
            f"({roles.get('reconstructed_source')}), {roles.get('difference')} apart. That rests on roles "
            "nobody has agreed and concludes nothing."
        )
    if declared is None or reconstructed is None:
        return f"{record.label} could not be reconciled: one side was not available."
    sides = f"{declared} declared against {reconstructed} reconstructed"
    position = record.position or {}
    band = position.get("band") or {}
    proposed = position.get("as_proposed") or {}
    if record.status is ReconciliationStatus.UNEXPLAINED and band and unexplained is not None:
        # The established difference and the value that would widen it, said
        # apart. Counting money nobody has placed as receipts is the
        # conclusion the open question is about.
        return (
            f"{record.label}: {sides}. {band.get('unplaced')} of the reconstructed side cannot be placed "
            f"until its nature is established, so the difference that stands without it is {unexplained}; "
            f"counted in, it would be {band.get('widest')}."
        )
    if record.status is ReconciliationStatus.NOT_COMPARABLE and proposed:
        return (
            f"{record.label}: {sides}, but it cannot conclude until the credits are settled. On the "
            f"readings proposed and not yet confirmed, {proposed.get('comparable')} of the credits are "
            f"comparable with what was declared, {proposed.get('comparable_less_declared')} more than "
            f"it, and {proposed.get('unplaced')} cannot be placed until its nature is established."
        )
    if position.get("matching") and position.get("reading"):
        # Found one by one rather than totalled: what each declaration was
        # found against is the finding, and the sentence the bridge wrote from
        # its own counts says it better than two totals can.
        return f"{record.label}: {sides}. {position['reading']}"
    if record.status is ReconciliationStatus.MATCHED:
        return f"{record.label} reconciles: {sides}."
    note = " ".join(str(getattr(record, "note", "") or "").split())
    held = position.get("matching_held") or {}
    if record.status is ReconciliationStatus.EXPLAINED and note and not record.explained:
        # Concluded with nothing reconciling it: the difference fell the way
        # the comparison says is ordinary. "Reconciles once 0.00 of known
        # items is allowed" said a register 184 million above the
        # declarations agreed with them.
        direction = "in the direction that is not a question"
        said = f"{record.label}: {sides}, {unexplained} apart, {direction}. {note}"
        if held:
            said += f" {held.get('says', '')}"
            proposals = held.get("on_proposals") or {}
            if proposals.get("reading"):
                said += (
                    f" On the supplier readings proposed and not yet agreed: {proposals['reading']} That "
                    "rests on readings nobody has agreed and concludes nothing."
                )
        return said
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
    if record.status is ReconciliationStatus.OVERLAPPING and unexplained is not None:
        # The four readings travel with the question, because nothing else
        # carries them to whoever works it: which one it is, is the question.
        return (
            f"{record.label}: {declared} across the files as filed, {reconstructed} with each purchase "
            f"counted once - {unexplained} is stated on more than one file. Which it is is not "
            "established: present on two listings legitimately, classified twice under treatments "
            "that exclude each other, one file the supporting detail of the other, or claimed twice."
        )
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
        .join(CaseDocument, CaseDocument.id == PackSheet.document_id)
        .where(
            PackSheet.case_id == case_id,
            PackSheet.document_kind.is_(None),
            CaseDocument.superseded_by.is_(None),
        )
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
                # The document kinds still outstanding, and only those. An
                # information ask names no document - a question about the Q3
                # transfer is not a file - so it contributes nothing to this
                # set rather than a None that has no `.value` to sort on. Read
                # unconditionally, one question on a case took the whole panel
                # down with an AttributeError.
                outstanding_kinds=tuple(
                    sorted(
                        {item.document_kind for item in outstanding if item.document_kind is not None},
                        key=lambda k: k.value,
                    )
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


async def _hypotheses(session: AsyncSession, case_id: uuid.UUID) -> tuple[HypothesisFacts, ...]:
    """Every question opened on this case, settled or not.

    Settled ones are carried rather than filtered out. "We looked at that and
    it was the cancelled contract" is the most useful answer an assistant can
    give, and dropping refuted questions would leave it re-raising work the
    investigation has already done - which is how an assistant becomes noise.
    """
    records = (
        (
            await session.execute(
                select(Hypothesis)
                .where(Hypothesis.case_id == case_id)
                .order_by(Hypothesis.created_at, Hypothesis.id)
            )
        )
        .scalars()
        .all()
    )

    out = []
    for record in records:
        detail = {key: str(value) for key, value in (record.signal_detail or {}).items()}
        out.append(
            HypothesisFacts(
                ref=EvidenceRef(RefKind.HYPOTHESIS, record.signal_key or str(record.id)),
                origin=record.origin.value,
                signal=record.signal_statement,
                statement=record.statement,
                prediction=record.prediction,
                state=record.state.value,
                state_reason=record.state_reason,
                evidence_grade=record.evidence_grade.value if record.evidence_grade else "",
                grade_reason=record.grade_reason,
                would_settle_it=tuple(
                    kind
                    for kind in (_document_kind(name) for name in record.would_settle_it or [])
                    if kind is not None
                ),
                amount_at_stake=record.amount_at_stake,
                basis=_stake_basis(record.amount_at_stake, detail),
                priority=record.priority.value if record.priority else "",
                priority_reason=record.priority_reason,
                opened_round=record.opened_round,
                settled=record.settled_at is not None,
            )
        )
    return tuple(out)


#: What each pocket :func:`app.investigation.signals._amount_from` reads
#: actually measures. A pocket absent from here has no basis to state: a rule's
#: ``amount_affected`` is a VAT difference on one rule and a gross line total on
#: the next, which is the same incompleteness the findings page reports as
#: ``figures_unstated`` rather than guessing at.
_POCKET_BASIS: Mapping[str, Basis] = {
    "vat_impact": Basis.TAX,
    "unexplained": Basis.MOVEMENT,
}


def _stake_basis(amount: Decimal | None, detail: Mapping[str, str]) -> Basis:
    """Which pocket a hypothesis' figure came out of, and so what it measures.

    Read back from the signal's own detail rather than stored beside the
    figure, because the detail is what the signal recorded and the figure was
    taken from it. Where more than one pocket holds the same number they have
    to agree before anything is claimed: a figure that is the VAT impact on one
    reading and a gross total on another is not tax, it is ambiguous, and
    ``UNSTATED`` is what ambiguous means here.
    """
    if amount is None:
        return Basis.UNSTATED

    found = set()
    for name, text in detail.items():
        if _single_figure(text) == amount:
            found.add(_POCKET_BASIS.get(name, Basis.UNSTATED))
    return found.pop() if len(found) == 1 else Basis.UNSTATED


async def _letters(
    session: AsyncSession, case_id: uuid.UUID, *, as_at: datetime | None
) -> tuple[LetterFacts, ...]:
    """What has actually passed between the auditor and the taxpayer.

    Drafts are excluded. A letter nobody sent is a proposal, and an assistant
    reporting that the taxpayer has been asked for something on the strength of
    one would be describing an event that did not happen.

    What each was read as saying comes from the confirmed reading and never the
    proposal beside it - the same rule the completeness comparison follows, for
    the same reason. A reading nobody agreed is reported as unconfirmed rather
    than quietly used, because an ask list that is silently a model's is one
    nobody can audit.
    """
    query = select(Correspondence).where(
        Correspondence.case_id == case_id,
        Correspondence.status == CorrespondenceStatus.SENT,
    )
    if as_at is not None:
        query = query.where(Correspondence.sent_at.is_not(None), Correspondence.sent_at <= as_at)
    records = (
        (await session.execute(query.order_by(Correspondence.sent_at, Correspondence.created_at)))
        .scalars()
        .all()
    )
    if not records:
        return ()

    ids = [record.id for record in records]
    asks = {
        reading.correspondence_id: reading
        for reading in (
            await session.execute(
                select(CorrespondenceAskReading).where(CorrespondenceAskReading.correspondence_id.in_(ids))
            )
        )
        .scalars()
        .all()
    }
    replies = {
        reading.correspondence_id: reading
        for reading in (
            await session.execute(
                select(CorrespondenceReplyReading).where(
                    CorrespondenceReplyReading.correspondence_id.in_(ids)
                )
            )
        )
        .scalars()
        .all()
    }

    out = []
    for record in records:
        ask = asks.get(record.id)
        reply = replies.get(record.id)
        asked = tuple(
            text
            for item in (ask.confirmed_items or [] if ask else [])
            if (text := str(item.get("what", "")).strip())
        )
        answered = tuple(
            ReplyPoint(
                ask=str(item.get("ask", "")),
                stance=str(item.get("stance", "")),
                quote=str(item.get("quote", "")),
            )
            for item in (reply.confirmed_items or [] if reply else [])
        )
        notes = tuple(
            text
            for item in (reply.confirmed_notes or [] if reply else [])
            if (text := str(item.get("note", "")).strip())
        )
        out.append(
            LetterFacts(
                ref=EvidenceRef(RefKind.LETTER, str(record.id)),
                kind=record.kind.value,
                inbound=record.kind.inbound,
                subject=record.subject,
                sent_at=record.sent_at,
                round_number=record.round_number,
                asked=asked,
                answered=answered,
                notes=notes,
                read_unconfirmed=any(
                    reading is not None and reading.read and reading.confirmed_items is None
                    for reading in (ask, reply)
                ),
            )
        )
    return tuple(out)


async def _readings(session: AsyncSession, case_id: uuid.UUID) -> tuple[ReadingFacts, ...]:
    """Each reading question with this case's counts, as the screen shows them.

    Through the readings view rather than off the rows, so the snapshot and the
    tab cannot disagree about how much is settled. Rule 22's deposits are
    counted by a service of their own - a reading that names an account nobody
    has established is outstanding even though the reading itself is agreed -
    and a tally computed here would not know that.

    A summary per question, never the wordings. Distinct descriptions off a
    register are closer to rows than to results, and rows are asked for through
    a tool that bounds them and records the call.
    """
    from ..investigation import readings as readings_module

    try:
        found = await readings_module.view(session, case_id)
        # The imports stating no VAT figure, asked rules 24 and 26's questions
        # on a card of their own where the case holds any. Their reference
        # carries the card's code, which is never a rule number.
        unstated = await readings_module.unstated_imports_view(session, case_id)
    except LookupError:
        return ()
    if unstated is not None:
        found = [*found, unstated]

    out = []
    for rule in found:
        for question in rule.questions:
            out.append(
                ReadingFacts(
                    # Addressed the way the screen addresses it: by the rule,
                    # the question and the rows together. None of the three is
                    # an identity on its own. Rules 15 and 24 ask the same
                    # question of the purchase register and of the imports the
                    # border taxed; rule 15 asks it of the purchase register
                    # and of the chart of accounts, under one number. One
                    # reference for two of those would silently merge
                    # populations with different answers and different counts.
                    ref=EvidenceRef(
                        RefKind.READING,
                        ".".join(
                            part for part in (rule.number, question.key, question.population_key) if part
                        ),
                    ),
                    asking=question.asking,
                    feeds=question.feeds,
                    population=question.population,
                    confirmed=question.settled,
                    awaiting=question.awaiting,
                    available=question.available,
                    unavailable_reason=question.unavailable_reason,
                )
            )
    return tuple(out)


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


def _single_figure(text: str) -> Decimal | None:
    """The value of a detail entry that is one figure and nothing else.

    Returns None for anything composite. A basis names what one number
    measures, and spreading a key's basis over every number inside a sentence
    would attribute it to figures it was never about.
    """
    raw = (text or "").strip().replace(",", "")
    if not raw:
        return None
    try:
        return Decimal(raw)
    except (ArithmeticError, ValueError):
        return None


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
        case "SHARE" | "CONCENTRATION" | "RETENTION" | "MATCHED_DAYS":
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
