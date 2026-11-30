"""Investigation ORM models.

Two decisions carry most of the weight here:

* **Datasets are versioned and pinned to a round.** ``round_inputs`` records the
  exact dataset and checksum a round analysed, so replacing a file later cannot
  retroactively change what an earlier round concluded.
* **A flag has a stable identity and one immutable state per round.**
  ``audit_flags`` is the identity, ``flag_states`` is the history. Nothing is
  updated in place, so the trail of how an issue moved is never lost.
"""

import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy import (
    Enum as SAEnum,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.dialects.postgresql import UUID as PgUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ..db import Base
from ..domain.accounts import AccountRole
from ..domain.documents import DocumentKind
from .enums import (
    AccountSource,
    AgentRunStatus,
    AliasSource,
    Applicability,
    AskKind,
    AuditorDecision,
    ClassifiedBy,
    CorrespondenceOrigin,
    CorrespondenceStatus,
    CorrespondenceType,
    DatasetKind,
    EventType,
    EvidenceGrade,
    EvidenceStatus,
    ExceptionStatus,
    ExplanationCategory,
    FindingOrigin,
    FindingStatus,
    FlagStatus,
    GroupDecision,
    HypothesisState,
    LifecycleTransition,
    NonResponseTreatment,
    OutcomeStatus,
    OverrideAction,
    ParseStatus,
    PenaltyLimb,
    PenaltyPosition,
    Priority,
    ProbeOrigin,
    ProbeOutcome,
    ProbeState,
    ReadingSource,
    RecommendationOrigin,
    RecommendationStatus,
    ReconciliationKind,
    ReconciliationStatus,
    ReportStatus,
    RequestItemStatus,
    RequestStatus,
    RoleSource,
    RoundStatus,
    RoundTrigger,
    RowVerdict,
    RuleCategory,
    RuleStatus,
    Severity,
    SignalOrigin,
    SpecialistRole,
)


def _pk() -> Mapped[uuid.UUID]:
    return mapped_column(PgUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)


def _money(**kw) -> Mapped[Decimal | None]:
    """Numeric(18,2) - exact, never float."""
    return mapped_column(Numeric(18, 2), **kw)


def _now() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


# ------------------------------------------------------------------ datasets
class PackSheet(Base):
    """One worksheet of one attached workbook, and what it was taken to be.

    The unit of the investigation pack is a sheet, not a file: an accountant
    routinely sends the return, the sales register and the purchase register as
    three tabs of one workbook, and a year of trading as twelve files. Holding
    the assignment here lets either arrive, lets the auditor correct a
    detection, and lets a sheet be left out without deleting the file.
    """

    __tablename__ = "pack_sheets"
    __table_args__ = (UniqueConstraint("document_id", "sheet_name", name="uq_pack_sheet"),)

    id: Mapped[uuid.UUID] = _pk()
    case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("audit_cases.id", ondelete="CASCADE"), index=True)
    document_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("case_documents.id", ondelete="CASCADE"), index=True
    )
    sheet_name: Mapped[str] = mapped_column(String(255), nullable=False)
    #: Position in the workbook, so sheets read in the order they were written.
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    #: What the sheet is analysed as. Null means nothing has been settled yet.
    document_kind: Mapped[DocumentKind | None] = mapped_column(
        SAEnum(DocumentKind, name="document_kind"), nullable=True, index=True
    )
    #: What detection proposed, kept even after the auditor overrides it.
    detected_kind: Mapped[DocumentKind | None] = mapped_column(
        SAEnum(DocumentKind, name="document_kind"), nullable=True
    )
    detection_confidence: Mapped[Decimal | None] = mapped_column(Numeric(4, 3), nullable=True)
    detection_reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    #: Candidates the detection could not separate, for the auditor to choose from.
    alternatives: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    assigned_by: Mapped[ClassifiedBy] = mapped_column(
        SAEnum(ClassifiedBy, name="classified_by"), nullable=False, default=ClassifiedBy.SYSTEM_PROPOSED
    )
    #: An auditor can set a sheet aside without detaching the workbook.
    included: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    data_rows: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = _now()

    #: Set when the auditor says what this sheet is. Until then the sheet feeds
    #: no dataset and no round can run: a detection is a suggestion, and an
    #: analysis built on a suggestion nobody looked at is the ambiguity the
    #: whole confirmation step exists to remove.
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    confirmed_by: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    #: What the structural check said at the moment of confirmation, kept rather
    #: than recomputed so the record shows what the auditor was actually told.
    consistency: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    #: Why a contradicted kind was confirmed anyway. Required in that case.
    override_reason: Mapped[str] = mapped_column(Text, nullable=False, default="")

    #: What the column mapper bound for this sheet, kept rather than recomputed.
    #: A binding confirmed differently later would otherwise silently change
    #: what an earlier round's numbers meant.
    mapping: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    mapping_fingerprint: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    #: What a model read on this sheet where the headings could not settle it,
    #: and whether the reading counted: ``kind`` - what the sheet is, with the
    #: cells quoted for it - and ``columns`` - which column holds a field the
    #: mapper left open, each answer with the check it passed or failed. See
    #: :mod:`app.ai.sheet_reader`. Empty where nothing was read.
    reading: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict, server_default="{}")

    @property
    def confirmed(self) -> bool:
        return self.confirmed_at is not None

    @property
    def analysable(self) -> bool:
        """Whether this sheet may feed a dataset."""
        return self.confirmed and self.included and self.document_kind is not None


class Dataset(Base):
    """A parsed, versioned view of the worksheets assigned to one kind."""

    __tablename__ = "datasets"
    __table_args__ = (UniqueConstraint("case_id", "kind", "version", name="uq_dataset_version"),)

    id: Mapped[uuid.UUID] = _pk()
    case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("audit_cases.id", ondelete="CASCADE"), index=True)
    document_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("case_documents.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[DatasetKind] = mapped_column(SAEnum(DatasetKind, name="dataset_kind"), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    #: Content hash of the source file: what makes a round's inputs provable.
    checksum: Mapped[str] = mapped_column(String(64), nullable=False)
    parse_status: Mapped[ParseStatus] = mapped_column(
        SAEnum(ParseStatus, name="parse_status"), nullable=False
    )
    #: Every sheet the population was read from, joined. Unbounded because a
    #: kind may span any number of sheets - a year of monthly registers is an
    #: ordinary upload, and twelve tab names ran past the 255 characters this
    #: used to allow.
    sheet_name: Mapped[str] = mapped_column(Text, nullable=False, default="")
    header_row: Mapped[int | None] = mapped_column(Integer, nullable=True)
    row_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    skipped_rows: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    missing_fields: Mapped[list] = mapped_column(ARRAY(Text), nullable=False, default=list)
    #: Headers the file carried that no canonical field was bound to. The other
    #: direction of the same question ``missing_fields`` answers: one says what
    #: the schema expected and the file did not supply, this says what the file
    #: supplied and the schema does not read. An auditor asking whether this
    #: export is the shape the engine assumes needs both.
    unmapped_columns: Mapped[list] = mapped_column(ARRAY(Text), nullable=False, default=list)
    parse_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    period_from: Mapped[date | None] = mapped_column(Date, nullable=True)
    period_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    #: Whose account this document is, in the file's own words, where its header
    #: said. Empty where it said nothing this platform could read.
    #:
    #: The strongest evidence there is about whether a party a line names is the
    #: taxpayer, and for a long time it was thrown away: the parser scored its
    #: way to the header row and started there. A deposit claiming an internal
    #: transfer from "ABC" then had nothing to be put beside, so every one of
    #: them sat unestablished - on a real file, 94% of the quarter's credits.
    statement_holder: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    #: Which bank. Read because "internal transfer" means internal to a bank, so
    #: an auditor reading the exclusion wants to know which one.
    statement_bank: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    #: Labelled pairs above the table that no alias recognised, as they appeared.
    #:
    #: The incompleteness of the label vocabulary, made visible. A statement
    #: whose header is written in words nobody listed is a gap somebody can see
    #: and close, and the alternative is a header this platform cannot read
    #: producing exactly the screen a header it read produces.
    preamble_unread: Mapped[list] = mapped_column(JSONB, nullable=False, server_default="[]")
    #: Totals computed arithmetically at parse time, never by a model.
    total_amount: Mapped[Decimal | None] = _money(nullable=True)
    total_vat: Mapped[Decimal | None] = _money(nullable=True)
    total_gross: Mapped[Decimal | None] = _money(nullable=True)
    #: What the file's own totals line claimed each column came to, by canonical
    #: column, as decimal strings. Empty where the file stated none.
    #:
    #: The counterpart of the three above and not a duplicate of them: those are
    #: what the rows add up to, this is what the file says they add up to. They
    #: are the same number on a sound file and that is worth testing, because
    #: where they differ the export is missing rows it is still summarising -
    #: filtered, hidden, or lost in transit - and every figure drawn from it is
    #: short by the difference while looking perfectly consistent.
    #:
    #: Held only where *every* sheet of the document stated its totals. A
    #: partial claim compared against the whole population would manufacture a
    #: shortfall out of a file that states nothing wrong.
    stated_totals: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default="{}")
    #: What the file states its balance was at each end of the period, where it
    #: states them. Bank statements only, and often absent - a great many
    #: exports carry the movements and neither end. Held separately from the
    #: totals above because they are the file's own assertion rather than
    #: anything summed from it, which is exactly what makes them worth having:
    #: a statement whose movements do not walk from one to the other is missing
    #: lines, and every reconciliation built on it inherits that.
    opening_balance: Mapped[Decimal | None] = _money(nullable=True)
    closing_balance: Mapped[Decimal | None] = _money(nullable=True)
    #: Which account this statement is for. Bank statements only, and absent
    #: where the file does not say - a case whose statements have no account
    #: between them cannot say whether it holds all of the taxpayer's accounts
    #: or one of four, and absent is reported rather than filled in.
    #:
    #: Written from the statement's own header where it states one under a
    #: label :mod:`app.ingest.preamble` recognises. That module's refusal to
    #: guess is what makes this safe: the whole weight of a transfer exclusion
    #: rests on this field, so a value is taken only from a labelled cell, a
    #: placeholder is not a value, and a label nobody listed comes back unread
    #: rather than matched approximately. An auditor's entry is never
    #: overwritten by a later parse.
    account_reference: Mapped[str | None] = mapped_column(String(64), nullable=True)
    is_current: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, index=True)
    created_at: Mapped[datetime] = _now()

    #: Every worksheet that went into this version, in the order read:
    #: ``{document_id, filename, sheet_name, rows}``. A snapshot rather than a
    #: foreign key, because a round pins a dataset version and must still be
    #: able to say what it was built from after a file is detached.
    sources: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)

    mappings: Mapped[list["ColumnMapping"]] = relationship(cascade="all, delete-orphan", lazy="selectin")


class ColumnMapping(Base):
    """Which spreadsheet column supplied which canonical field."""

    __tablename__ = "column_mappings"

    id: Mapped[uuid.UUID] = _pk()
    dataset_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("datasets.id", ondelete="CASCADE"), index=True)
    field: Mapped[str] = mapped_column(String(64), nullable=False)
    #: The header as the file wrote it; see :class:`RegisterRow` on why
    #: nothing read from a file has a length.
    source_header: Mapped[str] = mapped_column(Text, nullable=False)
    column_index: Mapped[int] = mapped_column(Integer, nullable=False)
    confidence: Mapped[Decimal] = mapped_column(Numeric(4, 3), nullable=False)
    confirmed_by: Mapped[str | None] = mapped_column(String(120), nullable=True)


class CaseProbe(Base):
    """A question asked of one case's data, held as a spec rather than as code.

    The spec is the record: a round re-executes exactly what is stored here, so
    the same question gives the same number whether or not the thing that
    proposed it is still reachable. Nothing here ever joins the rule catalogue -
    that takes a code change and a test, not a row.
    """

    __tablename__ = "case_probes"
    __table_args__ = (UniqueConstraint("case_id", "key", name="uq_case_probe_key"),)

    id: Mapped[uuid.UUID] = _pk()
    case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("audit_cases.id", ondelete="CASCADE"), index=True)
    key: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    question: Mapped[str] = mapped_column(Text, nullable=False, default="")
    #: Why the question is worth asking. A model's reasoning lives here, apart
    #: from every measured value, so it can never be read as one.
    rationale: Mapped[str] = mapped_column(Text, nullable=False, default="")
    dataset_kind: Mapped[DatasetKind] = mapped_column(
        SAEnum(DatasetKind, name="dataset_kind", create_type=False), nullable=False
    )
    #: The whole spec, frozen. This is what is executed, not the Python object.
    spec: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    #: A reading question whose answers this probe needs before it means
    #: anything. Empty where it needs none, which is almost all of them.
    #:
    #: The gate a published rule's step declares, carried onto the case because
    #: the case is where it is enforced. A measure over accounts an auditor has
    #: not classified does not read zero accounts and report a clean zero - it
    #: does not run, and says which question is holding it. That is the engine's
    #: own rule about a check that did not look, applied to a check whose input
    #: is a decision somebody has still to make.
    waits_for: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    origin: Mapped[ProbeOrigin] = mapped_column(
        SAEnum(ProbeOrigin, name="probe_origin"), nullable=False, default=ProbeOrigin.CATALOGUE
    )
    status: Mapped[ProbeState] = mapped_column(
        SAEnum(ProbeState, name="probe_state"), nullable=False, default=ProbeState.ACCEPTED
    )
    #: Set when something other than the catalogue proposed it.
    proposed_by: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    model: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    prompt_version: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    trace_id: Mapped[uuid.UUID | None] = mapped_column(PgUUID(as_uuid=True), nullable=True)
    created_at: Mapped[datetime] = _now()


class PublishedRule(Base):
    """A check an auditor wrote, kept for every case after the one it was tried on.

    The rule builder could read a draft, compile the measurement, and run it on
    a real file - and then the plan died with the request. The spec it built
    even carried ``key: "awaiting-approval"``, shaped for this row and written
    nowhere. An auditor could author a check, watch it work, approve it, and
    have nothing the next case could use.

    **A version is a row, and rows are never edited.** Publishing a change
    writes the next version and retires the one before it. A case materialises
    a step under a key carrying the version, so a case that ran v1 goes on
    asking v1's question however often it is re-run and v2 reaches the cases
    that had not seen the rule - which is what stops an edit moving a figure
    somebody has already signed off.

    **The definition is a workflow, even while every workflow has one step.**
    See :mod:`app.investigation.authored_rules`: a stored shape that has to
    change is a migration of live rules, and the second step kind is coming.

    **And the trial is stored with it.** What makes an approval an approval of
    a result rather than of a sentence is that somebody watched it run, and the
    case it ran on is part of the record of why this rule exists.
    """

    __tablename__ = "published_rules"
    __table_args__ = (UniqueConstraint("code", "version", name="uq_published_rule_version"),)

    id: Mapped[uuid.UUID] = _pk()
    #: Stable across versions. What a case's probe key is built from.
    code: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)

    title: Mapped[str] = mapped_column(String(200), nullable=False)
    #: What the auditor said they wanted checked, in their words.
    question: Mapped[str] = mapped_column(Text, nullable=False, default="")
    #: The check restated as the reading took it - what the auditor approved.
    understood: Mapped[str] = mapped_column(Text, nullable=False, default="")
    #: Whatever they cited, verbatim. Never proposed and never completed.
    regulation: Mapped[str] = mapped_column(Text, nullable=False, default="")
    family: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    outcome: Mapped[str] = mapped_column(String(64), nullable=False, default="")

    #: The executable half: ordered steps, each naming its capability, what it
    #: reads, what it depends on and what has to be confirmed before the next.
    definition: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    #: The datasets its steps read, derived from them. What makes a case
    #: applicable, denormalised so the question can be asked in one query.
    documents: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    #: The trial that justified publishing: the case, and what it found there.
    trial: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)

    published_by: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    published_at: Mapped[datetime] = _now()
    #: Set when a later version replaced it. A retired version still executes
    #: on the cases that already hold it; it simply reaches no new ones.
    retired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ProbeResult(Base):
    """What one probe measured in one round."""

    __tablename__ = "probe_results"
    __table_args__ = (UniqueConstraint("round_id", "probe_id", name="uq_probe_result"),)

    id: Mapped[uuid.UUID] = _pk()
    round_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("investigation_rounds.id", ondelete="CASCADE"), index=True
    )
    probe_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("case_probes.id", ondelete="CASCADE"))
    status: Mapped[ProbeOutcome] = mapped_column(SAEnum(ProbeOutcome, name="probe_outcome"), nullable=False)
    #: The measure itself: a count, an amount, or a share, per the probe's shape.
    measured: Mapped[Decimal | None] = mapped_column(Numeric(18, 4), nullable=True)
    amount_matched: Mapped[Decimal | None] = _money(nullable=True)
    rows_matched: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    rows_evaluated: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    skipped_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    metrics: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    #: The rows or groups behind the measure, so a lead can be opened.
    detail: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    created_at: Mapped[datetime] = _now()


class VatReturnBox(Base):
    __tablename__ = "vat_return_boxes"
    __table_args__ = (UniqueConstraint("dataset_id", "box_key", name="uq_return_box"),)

    id: Mapped[uuid.UUID] = _pk()
    dataset_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("datasets.id", ondelete="CASCADE"), index=True)
    box_code: Mapped[str] = mapped_column(String(8), nullable=False)
    box_key: Mapped[str] = mapped_column(String(64), nullable=False)
    label: Mapped[str] = mapped_column(String(255), nullable=False)
    section: Mapped[str] = mapped_column(String(32), nullable=False)
    amount: Mapped[Decimal | None] = _money(nullable=True)
    vat: Mapped[Decimal | None] = _money(nullable=True)
    raw_label: Mapped[str] = mapped_column(Text, nullable=False, default="")
    #: The box's adjustments, where the form carries an adjustment column.
    adjustment: Mapped[Decimal | None] = _money(nullable=True)
    #: The rows the box was summed from, each with its own number, wording,
    #: figures and stated rate. Kept because one box can hold populations that
    #: are evidenced differently - box 1 holds the standard rate, the reduced
    #: rate and supplies to government bodies. Empty for a return read before
    #: they were kept; a round re-reads such a return from its file.
    lines: Mapped[list] = mapped_column(JSONB, nullable=False, server_default="[]", default=list)


class RegisterRow(Base):
    """One invoice line from a sales or purchase register.

    Sales and purchase registers share a shape, so they share a table; the
    dataset's kind says which side it is. ``raw`` keeps the original cell values
    beside the normalised ones so a parse can be audited.

    Every text column here holds a cell as the taxpayer's file wrote it, so none
    of them has a length. They had lengths, chosen for the values imagined at
    the time, and the first treatment label longer than the imagined one -
    "Imports subject to VAT accounted for through reverse charge mechanism
    (15%)", seventy-seven characters on a real reverse-charge listing - failed
    the insert and took the whole upload down with it. A file is what it is;
    a limit on how much of a cell may be stored is a crash waiting for the file
    that exceeds it, and a cut cell is a different value from the one the
    taxpayer wrote. The two invoice-number columns carried indexes nothing
    queried, which would have refused a long value on their own account.
    """

    __tablename__ = "register_rows"

    id: Mapped[uuid.UUID] = _pk()
    dataset_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("datasets.id", ondelete="CASCADE"), index=True)
    row_number: Mapped[int] = mapped_column(Integer, nullable=False)
    invoice_number: Mapped[str | None] = mapped_column(Text, nullable=True)
    #: The invoice this line adjusts. Present only on a credit note, and the
    #: only thing on a register that identifies one.
    original_invoice_number: Mapped[str | None] = mapped_column(Text, nullable=True)
    invoice_date: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)
    counterparty_tax_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    counterparty_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    amount_excl_vat: Mapped[Decimal | None] = _money(nullable=True)
    vat_charged: Mapped[Decimal | None] = _money(nullable=True)
    total_incl_vat: Mapped[Decimal | None] = _money(nullable=True)
    implied_vat_rate: Mapped[Decimal | None] = mapped_column(Numeric(10, 6), nullable=True)

    #: How the supply was treated. Without it a zero-rated line and an exempt
    #: line are indistinguishable, and they attract different rules.
    supply_category: Mapped[str | None] = mapped_column(Text, nullable=True)
    #: The rate as the file states it, distinct from the rate the arithmetic
    #: implies - the difference between the two is what tells a wrong rate from
    #: a wrong base.
    vat_rate: Mapped[Decimal | None] = mapped_column(Numeric(10, 6), nullable=True)
    payment_status: Mapped[str | None] = mapped_column(Text, nullable=True)

    #: Purchases only: whether the input VAT was claimed, how much was not, and
    #: where it was posted.
    recoverable_flag: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    non_recoverable_amount: Mapped[Decimal | None] = _money(nullable=True)
    gl_account: Mapped[str | None] = mapped_column(Text, nullable=True)

    #: How much was supplied and in what unit. Not money, so not quantised to
    #: the halala: a weight rounded to two places is a weight the file did not
    #: state.
    quantity: Mapped[Decimal | None] = mapped_column(Numeric(20, 6), nullable=True)
    unit_of_measure: Mapped[str | None] = mapped_column(Text, nullable=True)
    #: A column headed "type", stored under its own name because the header
    #: does not say whether it means the VAT treatment or what was supplied.
    line_type: Mapped[str | None] = mapped_column(Text, nullable=True)

    #: The currency the line was invoiced in, the rate it was converted to
    #: riyals at, and its figures before conversion. The rate is not money and
    #: is not quantised: 3.7514 is a rate the file stated, and 3.75 is not.
    invoice_currency: Mapped[str | None] = mapped_column(Text, nullable=True)
    exchange_rate: Mapped[Decimal | None] = mapped_column(Numeric(20, 6), nullable=True)
    foreign_net_amount: Mapped[Decimal | None] = _money(nullable=True)
    foreign_vat: Mapped[Decimal | None] = _money(nullable=True)
    #: Where the other party is, as the file states it. Evidence for whether a
    #: purchase crossed the border, read beside the currency and the VAT
    #: charged - never an answer on its own.
    counterparty_country: Mapped[str | None] = mapped_column(Text, nullable=True)

    raw: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)


# -------------------------------------------------------------------- rounds
class InvestigationRound(Base):
    __tablename__ = "investigation_rounds"
    __table_args__ = (UniqueConstraint("case_id", "round_number", name="uq_round_number"),)

    id: Mapped[uuid.UUID] = _pk()
    case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("audit_cases.id", ondelete="CASCADE"), index=True)
    round_number: Mapped[int] = mapped_column(Integer, nullable=False)
    trigger: Mapped[RoundTrigger] = mapped_column(SAEnum(RoundTrigger, name="round_trigger"), nullable=False)
    status: Mapped[RoundStatus] = mapped_column(SAEnum(RoundStatus, name="round_status"), nullable=False)
    started_at: Mapped[datetime] = _now()
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    #: The tolerance and materiality policy this round ran under.
    policy: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    #: Headline counts, so the timeline needs no aggregation query.
    summary: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    #: Seconds per phase, keyed as the progress steps are: rules, enrich,
    #: profile, regulations, wordings, descriptions, totals, questions,
    #: finalise. Written once when the round stops.
    #:
    #: Here rather than in a log because the question is always asked later and
    #: about a particular round - this case against that one, round 2 against
    #: round 1, a big register against a small one - and a log line answers it
    #: only for whoever still has the log. It also makes "has the rules phase
    #: got slower since we added twelve of them" one query over every round
    #: ever run.
    #:
    #: Empty on every round that ran before this was recorded, and on any round
    #: whose phases were not captured. Empty means not measured; it does not
    #: mean instant, and nothing should average over it as though it were zero.
    phase_seconds: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default="{}", default=dict)
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    #: What the return declared and the evidence each part of it needed, as
    #: this round found it: every population with its figures and priority,
    #: each document it needs and where the case stood on it - held, asked for
    #: and outstanding, asked for by this round, below the planning threshold,
    #: or set aside by the investigation with its reason. See
    #: :mod:`app.investigation.return_evidence`. Kept on the round because the
    #: answer depends on what the case held that day, and a later screen must
    #: show what this round saw rather than what the case holds now.
    evidence_assessment: Mapped[dict] = mapped_column(
        JSONB, nullable=False, server_default="{}", default=dict
    )


class RoundInput(Base):
    """Pins exactly which dataset version a round analysed."""

    __tablename__ = "round_inputs"
    __table_args__ = (UniqueConstraint("round_id", "dataset_id", name="uq_round_input"),)

    id: Mapped[uuid.UUID] = _pk()
    round_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("investigation_rounds.id", ondelete="CASCADE"), index=True
    )
    dataset_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("datasets.id", ondelete="RESTRICT"))
    kind: Mapped[DatasetKind] = mapped_column(SAEnum(DatasetKind, name="dataset_kind", create_type=False))
    checksum: Mapped[str] = mapped_column(String(64), nullable=False)


class RuleResult(Base):
    __tablename__ = "rule_results"
    __table_args__ = (UniqueConstraint("round_id", "rule_code", name="uq_rule_result"),)

    id: Mapped[uuid.UUID] = _pk()
    round_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("investigation_rounds.id", ondelete="CASCADE"), index=True
    )
    rule_code: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    rule_name: Mapped[str] = mapped_column(String(255), nullable=False)
    category: Mapped[RuleCategory] = mapped_column(SAEnum(RuleCategory, name="rule_category"), nullable=False)
    status: Mapped[RuleStatus] = mapped_column(
        SAEnum(RuleStatus, name="rule_status"), nullable=False, index=True
    )
    severity: Mapped[Severity] = mapped_column(SAEnum(Severity, name="severity"), nullable=False)
    records_evaluated: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    records_affected: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    #: What one of ``records_affected`` is - a row, a pair, a missing column, a
    #: gap - so the count is said in the word that is true of it.
    unit: Mapped[str] = mapped_column(String(16), nullable=False, default="row", server_default="row")
    amount_affected: Mapped[Decimal | None] = _money(nullable=True)
    vat_impact: Mapped[Decimal | None] = _money(nullable=True)
    #: The tax at stake only if the question the check raises is answered one
    #: way - the same amount from two suppliers being one piece of work. Kept
    #: apart from :attr:`vat_impact`, which is measured, so neither is read as
    #: the other; without it the screen called a stated figure "none calculable".
    conditional_vat: Mapped[Decimal | None] = _money(nullable=True)
    #: Named figures behind the result, e.g. declared / reconstructed / tolerance.
    metrics: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    #: Set only when status is NOT_RUN; names the dataset that was missing.
    skipped_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    #: What a limitation of the file says about this finding, where one does
    #: and does not silence it. Established before any rule ran, by looking at
    #: the document rather than at a row, and stored beside the finding so the
    #: explanation survives the round - a caveat that lives only in the request
    #: that produced it is a caveat nobody reads on the screen afterwards.
    qualified_by: Mapped[list] = mapped_column(JSONB, nullable=False, server_default="[]")
    #: What this check read that nobody had settled, where it read any. One
    #: entry per kind of unsettled answer, as :class:`app.rules.unsettled.Trusted`
    #: writes it.
    #:
    #: Stored rather than re-derived, and that is the difference from
    #: ``qualified_by``: a limitation is a property of the file that is still
    #: there next time anybody looks, while what a check rested on is a fact
    #: about this run of it. An auditor who settles the readings afterwards has
    #: not changed what the round did, and a screen that recomputed this would
    #: quietly rewrite the round's own record of itself.
    rested_on: Mapped[list] = mapped_column(JSONB, nullable=False, server_default="[]")

    exceptions: Mapped[list["RuleException"]] = relationship(cascade="all, delete-orphan")


class RuleException(Base):
    """One record that failed one rule."""

    __tablename__ = "rule_exceptions"

    id: Mapped[uuid.UUID] = _pk()
    rule_result_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("rule_results.id", ondelete="CASCADE"), index=True
    )
    dataset_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("datasets.id", ondelete="CASCADE"), nullable=True
    )
    register_row_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("register_rows.id", ondelete="CASCADE"), nullable=True, index=True
    )
    #: The bank line, customs declaration or trial balance account it is about,
    #: where it is about one. A column for each, for the reason
    #: ``register_row_id`` is resolved rather than assumed: until these, an
    #: exception about anything but a register row could name its line only in
    #: its reference - a date and a narrative, a declaration number, an account
    #: code - so the screen could not show the row to go to or what the line
    #: stated.
    bank_line_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("bank_lines.id", ondelete="CASCADE"), nullable=True, index=True
    )
    customs_line_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("customs_declarations.id", ondelete="CASCADE"), nullable=True, index=True
    )
    ledger_account_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("ledger_accounts.id", ondelete="CASCADE"), nullable=True, index=True
    )
    #: The other lines it is about, where it is about more than one: the
    #: earlier invoice of a pair, every other row carrying a repeated
    #: reference. Each as ``{"column": ..., "id": ...}``, the column naming
    #: which table the id is in, resolved as the line above is. Not foreign
    #: keys, because a list of them cannot be one; a line that has gone since
    #: is simply not shown.
    with_lines: Mapped[list] = mapped_column(JSON, nullable=False, default=list, server_default="[]")
    #: Where it stood in the rule's own list. A finding's lines are read in the
    #: order the rule raised them - the file's order, or largest first where
    #: the rule ranked them - and a primary key that is a random UUID keeps no
    #: order at all, so a table cut at two hundred lines showed whichever two
    #: hundred the database happened to return.
    position: Mapped[int | None] = mapped_column(Integer, nullable=True)
    reference: Mapped[str] = mapped_column(String(160), nullable=False, default="")
    #: The computed values behind the exception, for the drill-down table.
    #:
    #: JSON rather than JSONB, which is the one column here where the
    #: difference is the point. JSONB stores an object's keys sorted by length,
    #: so a rate check's "rate stated, official rate, VAT stated, VAT at the
    #: official rate, difference" came back as "currency, difference, rate
    #: stated..." - the answer before the figures it answers. The rule writes
    #: its figures in the order they are read, and that order is kept.
    computed: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    amount: Mapped[Decimal | None] = _money(nullable=True)
    vat_impact: Mapped[Decimal | None] = _money(nullable=True)


# ------------------------------------------------------------ reconciliation
class Reconciliation(Base):
    __tablename__ = "reconciliations"
    __table_args__ = (UniqueConstraint("round_id", "kind", name="uq_reconciliation"),)

    id: Mapped[uuid.UUID] = _pk()
    round_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("investigation_rounds.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[ReconciliationKind] = mapped_column(
        SAEnum(ReconciliationKind, name="reconciliation_kind"), nullable=False
    )
    #: What this comparison concluded, as distinct from what its two figures
    #: were. The distinction that matters is between a difference and an
    #: inability to compare: the same residual means opposite things depending
    #: on whether the two sides measure the same supplies at all.
    status: Mapped[ReconciliationStatus] = mapped_column(
        SAEnum(ReconciliationStatus, name="reconciliation_status"),
        nullable=False,
        default=ReconciliationStatus.NOT_RUN,
    )
    #: What is in the way, where nothing ran. Three kinds of obstacle need three
    #: different actions - a document the taxpayer has, a mapping the auditor
    #: has not settled, or an analysis this platform cannot perform - and the
    #: last must never turn into a letter to the taxpayer.
    blocked_by: Mapped[str | None] = mapped_column(Text, nullable=True)
    #: Which of the three obstacles that was - evidence, a mapping, or a
    #: capability - as the round found it. Stored because the screen used to
    #: work it out again from the case as it stands, and a comparison held
    #: because its answer turned on value nobody had placed has no unmet
    #: precondition to find: it was shown as a capability the platform lacks,
    #: never as the auditor's to settle, which is what it is.
    blocker: Mapped[str | None] = mapped_column(String(16), nullable=True)
    #: Why a residual left standing is not a question, where the comparison
    #: concludes in one direction only. Without it a difference arrives on the
    #: screen as "explained" with nothing to say what explained it.
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    label: Mapped[str] = mapped_column(String(160), nullable=False)
    declared: Mapped[Decimal | None] = _money(nullable=True)
    reconstructed: Mapped[Decimal | None] = _money(nullable=True)
    explained: Mapped[Decimal] = _money(nullable=False, default=0)
    unexplained: Mapped[Decimal | None] = _money(nullable=True)
    #: Where each side of the comparison came from, in words.
    #:
    #: Text rather than a bounded string, because these are composed sentences
    #: and the composition is open-ended: a books comparison names how many
    #: accounts it read, on what basis, and how much of the chart is still
    #: unclassified, and the net VAT one adds what the adjustment accounts moved
    #: by and why it did not subtract them. At 160 characters that overflowed -
    #: and overflowed as a failed round rather than a truncated sentence, so a
    #: chart with enough unplaced accounts took the whole investigation down.
    declared_source: Mapped[str] = mapped_column(Text, nullable=False, default="")
    reconstructed_source: Mapped[str] = mapped_column(Text, nullable=False, default="")
    #: The accounts this comparison was drawn from, as the chart names them.
    #:
    #: The two sources above say how many and on what basis, which is what a
    #: reader of the bridge needs. A taxpayer asked to explain the difference
    #: needs to know which ones, and until this column the engine knew and
    #: reported only the count.
    references: Mapped[list] = mapped_column(JSONB, nullable=False, server_default="[]")
    #: What each of the two figures is, as their columns are headed, where they
    #: are not a declaration and a reconstruction. Stated by the builder, which
    #: knows: the declarations against the purchase records stand on opposite
    #: sides depending on whether they could be matched. Empty where the
    #: catalogue's names, or the plain ones, are the truth of it.
    sides: Mapped[list] = mapped_column(JSON, nullable=False, default=list, server_default="[]")
    #: What this comparison read that nobody had settled. The chart, where it
    #: reads the books: a figure built from accounts a model proposed roles for
    #: is a real figure on a basis an auditor has not agreed, and a residual is
    #: only a difference anybody can put to a taxpayer once they have.
    rested_on: Mapped[list] = mapped_column(JSONB, nullable=False, server_default="[]")
    #: Where the difference sits, on the comparisons whose two sides are both
    #: populations. Groups both files wrote under and disagreed on, groups only
    #: one of them wrote under, and how much of each side carried no key at all.
    #:
    #: Not an explanation and never subtracted from anything - knowing which
    #: rows carry a residual does not reduce it. What it changes is the sentence
    #: an auditor can write: "exports differ by 9,375.05, reconcile this"
    #: becomes "one shipment of 25.486 tonnes, cleared at 62,817.23 and invoiced
    #: at 53,442.23". Empty where the comparison puts a population against a
    #: box, because a box has no rows behind it to align.
    located: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default="{}")
    #: Figures a reader of this comparison needs side by side that are not
    #: themselves compared: the tax per rate on the reverse-charge listing, and
    #: what each source of box 9 contributed. Kept apart from the items because
    #: an item is subtracted from the residual, and none of these explains it.
    position: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default="{}")

    items: Mapped[list["ReconciliationItem"]] = relationship(cascade="all, delete-orphan", lazy="selectin")


class ReconciliationItem(Base):
    """A line in the difference bridge. Never classified automatically."""

    __tablename__ = "reconciliation_items"

    id: Mapped[uuid.UUID] = _pk()
    reconciliation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("reconciliations.id", ondelete="CASCADE"), index=True
    )
    category: Mapped[ExplanationCategory] = mapped_column(
        SAEnum(ExplanationCategory, name="explanation_category"), nullable=False
    )
    #: What this line of the bridge is, and where the figure behind it came
    #: from. Both are composed sentences with the file's own values in them -
    #: an account count, a quantity, a total carried through to two decimals -
    #: so neither has a length anyone can bound in advance.
    #:
    #: Text for the reason the two source columns on the reconciliation itself
    #: are: at 160 characters a sentence overflows as a failed round rather
    #: than as a truncated sentence, and takes the whole investigation down
    #: with it. That was fixed there and left here, and the next composed item
    #: found the same edge - 168 characters of "exports the return declares and
    #: the register does not carry, supported by the taxpayer's listing of 8
    #: lines totalling ..." - and stopped a round part-way through.
    #:
    #: Truncating instead would cut mid-word and lose the figure at the end,
    #: which is the half an auditor reads.
    label: Mapped[str] = mapped_column(Text, nullable=False)
    amount: Mapped[Decimal] = _money(nullable=False)
    classified_by: Mapped[ClassifiedBy] = mapped_column(
        SAEnum(ClassifiedBy, name="classified_by"), nullable=False
    )
    source: Mapped[str] = mapped_column(Text, nullable=False, default="")
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")


# --------------------------------------------------------- flags & findings
class AuditFlag(Base):
    """A consolidated issue's stable identity across rounds.

    The discriminator matters: keyed on code alone, two genuinely separate
    instances of the same issue - say a difference in each of two periods -
    would collapse into one and corrupt each other's history.
    """

    __tablename__ = "audit_flags"
    __table_args__ = (UniqueConstraint("case_id", "flag_code", "discriminator", name="uq_flag_identity"),)

    id: Mapped[uuid.UUID] = _pk()
    case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("audit_cases.id", ondelete="CASCADE"), index=True)
    flag_code: Mapped[str] = mapped_column(String(48), nullable=False)
    discriminator: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    first_raised_round: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = _now()

    states: Mapped[list["FlagState"]] = relationship(
        back_populates="flag", cascade="all, delete-orphan", order_by="FlagState.round_number"
    )


class FlagState(Base):
    """One immutable assessment of a flag, for one round."""

    __tablename__ = "flag_states"
    __table_args__ = (UniqueConstraint("flag_id", "round_id", name="uq_flag_state_round"),)

    id: Mapped[uuid.UUID] = _pk()
    flag_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("audit_flags.id", ondelete="CASCADE"), index=True)
    round_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("investigation_rounds.id", ondelete="CASCADE"), index=True
    )
    round_number: Mapped[int] = mapped_column(Integer, nullable=False)

    severity: Mapped[Severity] = mapped_column(
        SAEnum(Severity, name="severity", create_type=False), nullable=False
    )
    status: Mapped[FlagStatus] = mapped_column(
        SAEnum(FlagStatus, name="flag_status"), nullable=False, index=True
    )
    transition: Mapped[LifecycleTransition] = mapped_column(
        SAEnum(LifecycleTransition, name="lifecycle_transition"), nullable=False
    )
    evidence_status: Mapped[EvidenceStatus] = mapped_column(
        SAEnum(EvidenceStatus, name="evidence_status"), nullable=False
    )

    records_affected: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    amount_affected: Mapped[Decimal | None] = _money(nullable=True)
    #: Omitted, never zeroed, when it cannot reasonably be calculated.
    vat_impact: Mapped[Decimal | None] = _money(nullable=True)
    #: Tax if the condition the flag states turns out to hold. Stored beside
    #: vat_impact and never merged into it: one is owed and the other is not,
    #: and an issue list that added them would rank a question above a debt.
    conditional_vat: Mapped[Decimal | None] = _money(nullable=True)
    #: For a partial resolution: what the evidence explained, and what remains.
    explained_amount: Mapped[Decimal | None] = _money(nullable=True)

    observation: Mapped[str] = mapped_column(Text, nullable=False, default="")
    why_flagged: Mapped[str] = mapped_column(Text, nullable=False, default="")
    recommended_step: Mapped[str] = mapped_column(Text, nullable=False, default="")
    evidence_available: Mapped[list] = mapped_column(ARRAY(Text), nullable=False, default=list)
    evidence_missing: Mapped[list] = mapped_column(ARRAY(Text), nullable=False, default=list)
    created_at: Mapped[datetime] = _now()

    flag: Mapped[AuditFlag] = relationship(back_populates="states")
    rule_links: Mapped[list["FlagRuleLink"]] = relationship(cascade="all, delete-orphan", lazy="selectin")


class FlagRuleLink(Base):
    """Which rule results support a flag in a given round."""

    __tablename__ = "flag_rule_links"
    __table_args__ = (UniqueConstraint("flag_state_id", "rule_result_id", name="uq_flag_rule"),)

    id: Mapped[uuid.UUID] = _pk()
    flag_state_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("flag_states.id", ondelete="CASCADE"), index=True
    )
    rule_result_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("rule_results.id", ondelete="CASCADE"))


class FlagNarrative(Base):
    """An AI hypothesis about a flag. Never a deterministic field.

    Stored apart from every computed value so a hypothesis can never be mistaken
    for a measurement, and carrying its own provenance so it stays attributable
    after the model configuration moves on.
    """

    __tablename__ = "flag_narratives"

    id: Mapped[uuid.UUID] = _pk()
    flag_state_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("flag_states.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[str] = mapped_column(String(48), nullable=False, default="HYPOTHESIS")
    content: Mapped[str] = mapped_column(Text, nullable=False)
    model_role: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    target: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    adapter: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    model: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    prompt_version: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    trace_id: Mapped[uuid.UUID | None] = mapped_column(PgUUID(as_uuid=True), nullable=True)
    created_at: Mapped[datetime] = _now()


class RegulatoryCitation(Base):
    """A retrieved regulatory passage. Only ever from an ingested corpus."""

    __tablename__ = "regulatory_citations"

    id: Mapped[uuid.UUID] = _pk()
    flag_state_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("flag_states.id", ondelete="CASCADE"), index=True
    )
    source_document: Mapped[str] = mapped_column(String(255), nullable=False)
    article: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    extract: Mapped[str] = mapped_column(Text, nullable=False)
    relevance: Mapped[str] = mapped_column(Text, nullable=False, default="")
    applicability: Mapped[Applicability] = mapped_column(
        SAEnum(Applicability, name="applicability"), nullable=False
    )
    retrieval_score: Mapped[Decimal | None] = mapped_column(Numeric(6, 4), nullable=True)
    corpus_name: Mapped[str] = mapped_column(String(160), nullable=False, default="")

    # ------------------------------------------------------------ provenance
    # A citation nobody can resolve back to a specific passage of a specific
    # version is a claim rather than a reference. The law is amended, the
    # Arabic and English texts are both authoritative and can be read
    # differently, and an article without its paragraph sends the reader to
    # several pages. All three are needed to go and check.
    corpus_version: Mapped[str] = mapped_column(String(80), nullable=False, server_default="")
    #: The corpus's own identifier for this passage. Deterministic, stable
    #: across re-ingestion, and the only thing a generated finding is permitted
    #: to cite - so a citation stored here can be resolved back to the exact
    #: passage that was retrieved, years later.
    citation_id: Mapped[str] = mapped_column(String(200), nullable=False, server_default="")
    language: Mapped[str] = mapped_column(String(16), nullable=False, server_default="")
    paragraph: Mapped[str] = mapped_column(String(80), nullable=False, server_default="")
    created_at: Mapped[datetime] = _now()


class FlagDecision(Base):
    """The auditor's conclusion. Authoritative."""

    __tablename__ = "flag_decisions"

    id: Mapped[uuid.UUID] = _pk()
    flag_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("audit_flags.id", ondelete="CASCADE"), index=True)
    round_number: Mapped[int] = mapped_column(Integer, nullable=False)
    decision: Mapped[AuditorDecision] = mapped_column(
        SAEnum(AuditorDecision, name="auditor_decision"), nullable=False
    )
    rationale: Mapped[str] = mapped_column(Text, nullable=False)
    decided_by: Mapped[str] = mapped_column(String(120), nullable=False, default="Auditor")
    decided_at: Mapped[datetime] = _now()
    #: Set when the auditor was deciding on an agent finding. The only route
    #: from the investigator's output to anything reportable.
    agent_finding_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("agent_findings.id", ondelete="SET NULL"), nullable=True
    )


class Finding(Base):
    """Written by an auditor. Never by the engine.

    Two routes reach this table and neither of them is automatic. One is a
    CONFIRM_FINDING decision on a flag the engine raised: the system seeds the
    wording and figures from that flag so the auditor has somewhere to start,
    and from that point the recorded values are authoritative and the engine
    never writes over them. The other is the auditor writing one themselves,
    against no flag at all - the audit found something the rulebook does not
    look for, and a platform with nowhere to put that either loses it or
    pushes the auditor to force it into the nearest rule that half fits.

    So :attr:`flag_id` and :attr:`decision_id` are nullable, and :attr:`origin`
    says which route was taken. What that distinction protects is the report: a
    system-confirmed finding has a rule, a population and a measured figure
    behind it, an auditor-added one has the auditor's judgement, and a reader
    is entitled to know which they are looking at.
    """

    __tablename__ = "findings"

    id: Mapped[uuid.UUID] = _pk()
    case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("audit_cases.id", ondelete="CASCADE"), index=True)
    #: The flag this was confirmed on. Null on an auditor-added finding, which
    #: is why the uniqueness here is over the flags that exist: Postgres does
    #: not consider two nulls equal, so any number of findings may have none.
    flag_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("audit_flags.id", ondelete="CASCADE"), unique=True, nullable=True
    )
    decision_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("flag_decisions.id", ondelete="CASCADE"), nullable=True
    )
    #: The hypothesis it was confirmed from, on an INVESTIGATION_CONFIRMED
    #: finding. Not unique: one explanation can be the cause of several
    #: findings, and forcing them into one row would be rule 4 read backwards -
    #: consolidation groups rows that share a cause, it does not merge separate
    #: conclusions that happen to share an investigation.
    hypothesis_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("hypotheses.id", ondelete="SET NULL"), nullable=True, index=True
    )
    origin: Mapped[FindingOrigin] = mapped_column(
        SAEnum(FindingOrigin, name="finding_origin"),
        nullable=False,
        default=FindingOrigin.SYSTEM_CONFIRMED,
        server_default=FindingOrigin.SYSTEM_CONFIRMED.value,
        index=True,
    )
    #: How settled it is. Only CONFIRMED reaches the report.
    status: Mapped[FindingStatus] = mapped_column(
        SAEnum(FindingStatus, name="finding_status"),
        nullable=False,
        default=FindingStatus.CONFIRMED,
        server_default=FindingStatus.CONFIRMED.value,
    )
    round_number: Mapped[int] = mapped_column(Integer, nullable=False)
    #: The short title the report and the taxpayer letter both use.
    title: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    statement: Mapped[str] = mapped_column(Text, nullable=False)
    #: Why the auditor reached it. Internal; never sent to the taxpayer.
    rationale: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    #: What kind of issue it is, in the same vocabulary the rules use, so an
    #: auditor-added finding sorts and reports beside the ones the engine
    #: raised rather than under a heading of its own.
    category: Mapped[RuleCategory | None] = mapped_column(
        SAEnum(RuleCategory, name="rule_category"), nullable=True
    )
    #: The period the finding is about, which is not always the case period -
    #: an audit covering a year can find something in one month of it, and an
    #: assessment has to say which.
    period_from: Mapped[date | None] = mapped_column(Date, nullable=True)
    period_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    #: The document, invoice or transaction it was seen on, as the auditor
    #: refers to it. Free text because the reference an auditor has is an
    #: invoice number on one case and a GL line on the next.
    related_reference: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    #: The check this finding was confirmed from, where it came from one - a
    #: validation check's code. Provenance, and nothing a finding is read from:
    #: a finding names the article it rests on, never the platform's own key
    #: for the check that raised it. Empty on one an auditor wrote themselves
    #: and on one confirmed from an issue, which carries its flag instead.
    source_check: Mapped[str] = mapped_column(String(64), nullable=False, server_default="")
    #: Set when that reference is a document already on the case.
    related_document_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("case_documents.id", ondelete="SET NULL"), nullable=True
    )
    amount: Mapped[Decimal | None] = _money(nullable=True)
    vat_impact: Mapped[Decimal | None] = _money(nullable=True)
    regulatory_reference: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    #: Where that reference was picked from the loaded corpus rather than
    #: typed. Both are legitimate - a corpus that has not been ingested yet is
    #: not a reason to refuse the auditor a citation they know - but only a
    #: picked one can be resolved back to a passage, so they are not conflated.
    regulation_version_id: Mapped[uuid.UUID | None] = mapped_column(PgUUID(as_uuid=True), nullable=True)
    regulation_article: Mapped[str] = mapped_column(String(80), nullable=False, server_default="")
    supporting_evidence: Mapped[list] = mapped_column(JSONB, nullable=False, server_default="[]")
    auditor_comment: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    #: True once the auditor has changed any field the system seeded.
    auditor_edited: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    #: Who wrote it. Recorded on an auditor-added finding, where there is no
    #: decision row carrying the name.
    created_by: Mapped[str] = mapped_column(String(120), nullable=False, server_default="")
    created_at: Mapped[datetime] = _now()
    updated_at: Mapped[datetime] = _now()


class FindingAttachment(Base):
    """One file the auditor attached to a finding they wrote.

    A link rather than a column, because the file is as often something already
    on the case - the register the exception was seen in - as it is a new
    screenshot, and the case file should point at one copy either way.
    """

    __tablename__ = "finding_attachments"
    __table_args__ = (UniqueConstraint("finding_id", "document_id", name="uq_finding_attachment"),)

    id: Mapped[uuid.UUID] = _pk()
    finding_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("findings.id", ondelete="CASCADE"), index=True)
    document_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("case_documents.id", ondelete="CASCADE"), index=True
    )
    #: What the auditor says the file shows. The platform does not read a
    #: working paper, so this is the only description of it that means anything.
    note: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    created_at: Mapped[datetime] = _now()


# ------------------------------------------------------- taxpayer correspondence
class Correspondence(Base):
    """One letter to the taxpayer: drafted here, or sent elsewhere and recorded.

    Kept apart from the structured TaxpayerRequest it was drafted from, so the
    ask and its wording can each change without disturbing the other, and so a
    findings communication - which has no request behind it - fits the same shape.

    A recorded letter is the same row with :attr:`origin` set to ``RECORDED``:
    the email an auditor actually sent, pasted in afterwards with the workbooks
    that went out attached to it. It shares this table rather than getting its
    own because the question the case file has to answer is "what has the
    taxpayer been told", and an answer split across two tables is one an auditor
    has to assemble. What separates the two is enforced rather than implied: a
    new draft never supersedes a record of something already sent.
    """

    __tablename__ = "correspondence"

    id: Mapped[uuid.UUID] = _pk()
    case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("audit_cases.id", ondelete="CASCADE"), index=True)
    #: The request this letter asks for, when it is a request letter.
    request_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("taxpayer_requests.id", ondelete="SET NULL"), nullable=True, index=True
    )
    #: The finalized outcome this letter reports, when it is a findings letter.
    outcome_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("investigation_outcomes.id", ondelete="SET NULL"), nullable=True, index=True
    )
    kind: Mapped[CorrespondenceType] = mapped_column(
        SAEnum(CorrespondenceType, name="correspondence_type"), nullable=False
    )
    status: Mapped[CorrespondenceStatus] = mapped_column(
        SAEnum(CorrespondenceStatus, name="correspondence_status"),
        nullable=False,
        default=CorrespondenceStatus.DRAFT,
    )
    #: Whether the platform composed this or the auditor recorded what they sent.
    origin: Mapped[CorrespondenceOrigin] = mapped_column(
        SAEnum(CorrespondenceOrigin, name="correspondence_origin"),
        nullable=False,
        default=CorrespondenceOrigin.COMPOSED,
        index=True,
    )
    #: Who it went to, as the auditor addressed them. Free text: a taxpayer
    #: contact is an email address on one case and a person's name on the next,
    #: and demanding one shape would lose the other.
    recipient: Mapped[str] = mapped_column(String(255), nullable=False, server_default="")
    #: When it actually went out. Set on a recorded letter, and the thing that
    #: distinguishes correspondence from a draft of it.
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    round_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    #: Which reminder against the standard this letter is: 1 at the first
    #: threshold, 2 at the second. Null on everything that is not a reminder.
    #:
    #: Stated rather than inferred by counting the follow-ups on the request.
    #: Counting was the obvious implementation and it is wrong: an auditor who
    #: writes to the taxpayer about something else entirely - a clarification,
    #: a correction to a template - produces a follow-up letter that would be
    #: counted as the first reminder, and the rung it never satisfied falls
    #: silent. The clock reads this column, so only a letter that says it is a
    #: reminder can settle a reminder.
    reminder_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    subject: Mapped[str] = mapped_column(Text, nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    #: The composed draft as first generated, so auditor edits stay visible.
    generated_body: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    due_at: Mapped[date | None] = mapped_column(Date, nullable=True)
    #: What the draft was built from, for the audit trail.
    provenance: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default="{}")
    auditor_edited: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    approved_by: Mapped[str] = mapped_column(String(120), nullable=False, server_default="")
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = _now()
    updated_at: Mapped[datetime] = _now()

    attachments: Mapped[list["CorrespondenceAttachment"]] = relationship(
        cascade="all, delete-orphan", lazy="selectin", order_by="CorrespondenceAttachment.created_at"
    )


class CorrespondenceAttachment(Base):
    """One workbook that went out with a letter.

    A link rather than a column on the document, because the same blank template
    is sent again with the follow-up and the case file should say so once per
    letter rather than hold two copies of an identical file.
    """

    __tablename__ = "correspondence_attachments"
    __table_args__ = (
        UniqueConstraint("correspondence_id", "document_id", name="uq_correspondence_attachment"),
    )

    id: Mapped[uuid.UUID] = _pk()
    correspondence_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("correspondence.id", ondelete="CASCADE"), index=True
    )
    document_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("case_documents.id", ondelete="CASCADE"), index=True
    )
    #: What the auditor said this attachment is for, in their words. The
    #: platform does not read the file, so this is the only description of it
    #: that means anything.
    note: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    created_at: Mapped[datetime] = _now()


class CorrespondenceAskReading(Base):
    """What a model read an email as asking for, and whether an auditor has said so.

    This is the gate the completeness check runs behind. A model reading an
    email is a proposal, not a fact about the case, and nothing it returns
    reaches the comparison until an auditor has looked at it - kept, edited or
    dropped, one item at a time - and confirmed the result. That is a
    different question from whether the quotation is genuine: verification
    catches the model inventing a request; this catches the model
    *misreading* a real one, which no amount of matching against the source
    text can rule out.

    ``proposed_items`` is the model's own answer, kept verbatim once verified,
    because a report drafted from a confirmed reading should still be able to
    show what the model actually said against what the auditor made of it.
    ``confirmed_items`` is null until an auditor confirms, and from that point
    is what the comparison reads - never ``proposed_items`` directly, however
    long it has stood, because reading the unconfirmed proposal would be the
    gate not existing.
    """

    __tablename__ = "correspondence_ask_readings"
    __table_args__ = (UniqueConstraint("correspondence_id", name="uq_correspondence_ask_reading"),)

    id: Mapped[uuid.UUID] = _pk()
    case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("audit_cases.id", ondelete="CASCADE"), index=True)
    correspondence_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("correspondence.id", ondelete="CASCADE"), index=True
    )
    #: Whether the model answered in a shape that could be read at all.
    read: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    #: Why not, when it was not - no model configured, unreachable, malformed.
    reason: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    #: The model's own answer: {what, quote, document_kind}, quotation verified
    #: against the email before it was stored. Never edited after the fact.
    proposed_items: Mapped[list] = mapped_column(JSONB, nullable=False, server_default="[]")
    #: Quotes the model returned that were not in the email, and so never made
    #: it into proposed_items at all.
    discarded: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    #: Items whose stated document kind was not a real one.
    unclassified: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    #: What the auditor kept: {what, quote, document_kind}. Null until
    #: confirmed. The completeness check reads this and nothing else.
    confirmed_items: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    confirmed_by: Mapped[str] = mapped_column(String(120), nullable=False, server_default="")
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = _now()
    updated_at: Mapped[datetime] = _now()

    @property
    def confirmed(self) -> bool:
        return self.confirmed_at is not None


class CorrespondenceReplyReading(Base):
    """What a model read the taxpayer's reply as answering, and whether an
    auditor has said so.

    The mirror of :class:`CorrespondenceAskReading`, one direction over. A
    taxpayer answers a request in prose as often as in files, and until the
    reply is read against the asks it stands beside, an ask like "explain the
    movement in output tax" can never be settled by anything: no file arriving
    proves it and no file missing disproves it.

    Two things it is deliberately not allowed to do, and both are enforced in
    ``app.ai.reply`` rather than left to the prompt.

    It does not decide whether an answer is *good*. The model reports that this
    reply speaks to that ask, in these words. Whether the explanation holds is
    the audit - it is the whole point of the investigation - and a model that
    graded it would be settling the case on a paragraph of prose.

    It does not turn a missing document into a received one. A taxpayer writing
    "we no longer hold the 2024 bank statements" has explained an absence, not
    filled it. The completeness comparison keeps the ask outstanding and puts
    their words on the row, which is the difference between chasing blindly and
    chasing knowing what you will be told.
    """

    __tablename__ = "correspondence_reply_readings"
    __table_args__ = (UniqueConstraint("correspondence_id", name="uq_correspondence_reply_reading"),)

    id: Mapped[uuid.UUID] = _pk()
    case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("audit_cases.id", ondelete="CASCADE"), index=True)
    correspondence_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("correspondence.id", ondelete="CASCADE"), index=True
    )
    #: Whether the model answered in a shape that could be read at all.
    read: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    #: Why not, when it was not - no model configured, unreachable, malformed.
    reason: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    #: The model's own answer: {ask, stance, quote}, quotation verified against
    #: the reply before it was stored. Never edited after the fact.
    proposed_items: Mapped[list] = mapped_column(JSONB, nullable=False, server_default="[]")
    #: Items dropped because their quotation is not in the reply.
    discarded: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    #: Items naming an ask that was never put to this taxpayer.
    unmatched: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    #: The model's own answer to a different question: {note, quote} for things
    #: the reply raises that answer no ask. A taxpayer saying in passing that
    #: the accounting system changed mid-period has told the auditor something
    #: no document request asked about, and a reader confined to the ask list
    #: drops it on the floor.
    proposed_notes: Mapped[list] = mapped_column(JSONB, nullable=False, server_default="[]")
    #: What the auditor kept: {ask, stance, quote}. Null until confirmed, and
    #: the only thing the completeness comparison ever reads.
    confirmed_items: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    #: The notes the auditor kept. Null until confirmed, like the items. A note
    #: settles nothing and moves nothing - it is shown, and that is all.
    confirmed_notes: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    confirmed_by: Mapped[str] = mapped_column(String(120), nullable=False, server_default="")
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = _now()
    updated_at: Mapped[datetime] = _now()

    @property
    def confirmed(self) -> bool:
        return self.confirmed_at is not None


# --------------------------------------------------- finalized investigation
class InvestigationOutcome(Base):
    """The auditor-approved position the audit report is built from.

    Versioned rather than mutated: reopening a finalized investigation leaves
    the finalized version intact and starts the next one, so what a report was
    generated from can always be recovered.
    """

    __tablename__ = "investigation_outcomes"
    __table_args__ = (UniqueConstraint("case_id", "version", name="uq_outcome_version"),)

    id: Mapped[uuid.UUID] = _pk()
    case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("audit_cases.id", ondelete="CASCADE"), index=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[OutcomeStatus] = mapped_column(
        SAEnum(OutcomeStatus, name="outcome_status"), nullable=False, default=OutcomeStatus.FINALIZED
    )
    round_number: Mapped[int] = mapped_column(Integer, nullable=False)
    #: The consolidated position, frozen at finalization.
    snapshot: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default="{}")
    #: What was still open when the auditor chose to conclude anyway.
    unresolved: Mapped[list] = mapped_column(JSONB, nullable=False, server_default="[]")
    #: Every blocking exception that did not stop this finalize, and how it did
    #: not: ACCEPTED carries who accepted it and why, CARRIED_OPEN says nobody
    #: decided it and the investigation concluded on its confirmed findings. A
    #: finalized outcome with no blockers is either a clean return or a return
    #: somebody concluded around, and those are not the same audit.
    overrides: Mapped[list] = mapped_column(JSONB, nullable=False, server_default="[]")
    finalized_by: Mapped[str] = mapped_column(String(120), nullable=False, server_default="")
    finalized_at: Mapped[datetime] = _now()
    reopened_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reopened_reason: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    created_at: Mapped[datetime] = _now()


class ReportTemplate(Base):
    """A supplied audit-report structure. The system populates it; it never
    invents a report format of its own."""

    __tablename__ = "report_templates"

    id: Mapped[uuid.UUID] = _pk()
    key: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    source_filename: Mapped[str] = mapped_column(String(255), nullable=False, server_default="")
    #: Ordered section definitions: key, title, guidance, field list.
    sections: Mapped[list] = mapped_column(JSONB, nullable=False, server_default="[]")
    is_default: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    created_at: Mapped[datetime] = _now()


class AuditReport(Base):
    """A draft report populated from one finalized outcome, and editable.

    It carries the penalty the auditor settled on before it was generated, and
    that needs saying carefully because the rule it looks like it breaks is a
    real one. Nothing in this platform *computes* a penalty: the Law sets a
    ceiling, the amount follows a published classification of violations, and
    the decision belongs to a process this platform is not part of. A figure
    this engine derived would be a number nobody is entitled to, and a number in
    a draft is a number that gets quoted.

    What is stored here is not that. It is what the auditor typed, with the
    reason they gave for it, on the screen that generates the report - a
    recorded human decision, the same kind of fact as the treatment and the
    basis beside it. The platform proposes none, suggests none, and checks none
    against a schedule it does not hold. It asks, it keeps what it was told, and
    it labels it as theirs wherever it appears.

    Versioned with the report rather than kept beside it, so a file that carries
    two drafts says what each of them stated. An auditor who revised the figure
    revised it in a version somebody can read.
    """

    __tablename__ = "audit_reports"

    id: Mapped[uuid.UUID] = _pk()
    case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("audit_cases.id", ondelete="CASCADE"), index=True)
    outcome_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("investigation_outcomes.id", ondelete="CASCADE"), index=True
    )
    template_key: Mapped[str] = mapped_column(String(64), nullable=False)
    template_name: Mapped[str] = mapped_column(String(200), nullable=False, server_default="")
    status: Mapped[ReportStatus] = mapped_column(
        SAEnum(ReportStatus, name="report_status"), nullable=False, default=ReportStatus.DRAFT
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    #: Populated sections: key, title, blocks, each block carrying its source.
    sections: Mapped[list] = mapped_column(JSONB, nullable=False, server_default="[]")
    #: Finding id -> the internal chain it traces back to.
    traceability: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default="{}")
    # --------------------------------------------------- the auditor's penalty
    #: Whether a penalty is in play, as the auditor recorded it. The same three
    #: answers the determination screen offers, because it is the same question
    #: and two vocabularies for one question is how a file comes to disagree
    #: with itself.
    penalty_position: Mapped[PenaltyPosition] = mapped_column(
        SAEnum(PenaltyPosition, name="penalty_position", create_type=False),
        nullable=False,
        server_default=PenaltyPosition.TO_BE_DETERMINED.value,
    )
    #: What the auditor typed. Never computed, never proposed, never validated
    #: against a schedule this platform does not hold. Null wherever the
    #: position is not REFERRED - an amount under "not applicable" would be a
    #: figure contradicting the sentence next to it.
    penalty_amount: Mapped[Decimal | None] = _money(nullable=True)
    #: Why, in the auditor's words. Required with an amount: a figure in a
    #: report with no account of where it came from is the one thing worse than
    #: no figure, because it reads as the platform's.
    penalty_reason: Mapped[str] = mapped_column(Text, nullable=False, server_default="")

    approved_by: Mapped[str] = mapped_column(String(120), nullable=False, server_default="")
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = _now()
    updated_at: Mapped[datetime] = _now()


# --------------------------------------------------------- evidence workflow
class EvidenceRecommendation(Base):
    __tablename__ = "evidence_recommendations"

    id: Mapped[uuid.UUID] = _pk()
    round_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("investigation_rounds.id", ondelete="CASCADE"), index=True
    )
    #: The flag this was proposed for, where a flag proposed it.
    #:
    #: Nullable, because not every request traces to one. A request that comes
    #: from a Readings group traces to a group - a population under a rule - and
    #: the old column forced it onto whichever flag state the round happened to
    #: hold first, which corrupted the trace it exists to preserve. Worse, on a
    #: round with no flag states at all the request could not be created and the
    #: call returned nothing: an auditor pressed "request information" on a
    #: clean case and the platform did nothing and said nothing.
    flag_state_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("flag_states.id", ondelete="CASCADE"), nullable=True, index=True
    )
    document_kind: Mapped[DocumentKind] = mapped_column(
        SAEnum(DocumentKind, name="document_kind"), nullable=False
    )
    proves: Mapped[str] = mapped_column(Text, nullable=False)
    rationale: Mapped[str] = mapped_column(Text, nullable=False, default="")
    population_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    population_value: Mapped[Decimal | None] = _money(nullable=True)
    sample_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    sample_value: Mapped[Decimal | None] = _money(nullable=True)
    #: How the sample was chosen, so it can be reproduced and defended later.
    sampling_method: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    sampling_criteria: Mapped[list] = mapped_column(ARRAY(Text), nullable=False, default=list)
    priority: Mapped[Priority] = mapped_column(SAEnum(Priority, name="priority"), nullable=False)
    status: Mapped[RecommendationStatus] = mapped_column(
        SAEnum(RecommendationStatus, name="recommendation_status"), nullable=False
    )
    #: An auditor note narrowing or widening what is being asked for.
    scope_note: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    #: What decision becomes possible if this evidence is sufficient. Distinct
    #: from `proves`, which is what the document would demonstrate: one is the
    #: fact, the other is what the auditor could then conclude.
    expected_resolution: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    #: What the case already holds that bears on this request, so the taxpayer
    #: is never asked twice. Empty means nothing relevant is held; a request
    #: made anyway despite something being held must say why it is insufficient.
    evidence_held: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    #: period, transaction_refs, counterparties, accounts. Structured rather
    #: than prose because the letter has to render it and the auditor has to be
    #: able to narrow it - a scope only a human can read cannot be edited by one
    #: and then relied on by the composer.
    scope: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default="{}")
    #: Each auditor edit, with what it was before. An approved request that was
    #: changed is not the same request the engine proposed, and the letter is
    #: built from the change rather than the proposal.
    edits: Mapped[list] = mapped_column(JSONB, nullable=False, server_default="[]")
    origin: Mapped[RecommendationOrigin] = mapped_column(
        SAEnum(RecommendationOrigin, name="recommendation_origin"), nullable=False
    )
    auditor_comment: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = _now()

    samples: Mapped[list["RecommendationSample"]] = relationship(
        cascade="all, delete-orphan", lazy="selectin"
    )


class RecommendationIssue(Base):
    """Which issues one evidence request would help resolve.

    A request links to several, not one. Two issues asking for the same
    supplier's invoices are one request to the taxpayer, and consolidating them
    is what stops the letter reading as a shopping list - but the trace back to
    every issue it serves has to survive that consolidation, or the auditor
    cannot see what answering it would settle.
    """

    __tablename__ = "recommendation_issues"
    __table_args__ = (UniqueConstraint("recommendation_id", "flag_state_id", name="uq_recommendation_issue"),)

    id: Mapped[uuid.UUID] = _pk()
    recommendation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("evidence_recommendations.id", ondelete="CASCADE"), index=True
    )
    flag_state_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("flag_states.id", ondelete="CASCADE"), index=True
    )
    #: How many transactions of this issue's population this request covers.
    covers: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class RecommendationSample(Base):
    """A transaction selected for a sample, and why it was selected."""

    __tablename__ = "recommendation_samples"

    id: Mapped[uuid.UUID] = _pk()
    recommendation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("evidence_recommendations.id", ondelete="CASCADE"), index=True
    )
    register_row_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("register_rows.id", ondelete="CASCADE"), nullable=True
    )
    reference: Mapped[str] = mapped_column(String(160), nullable=False)
    amount: Mapped[Decimal | None] = _money(nullable=True)
    vat_amount: Mapped[Decimal | None] = _money(nullable=True)
    selection_reason: Mapped[str] = mapped_column(String(255), nullable=False)
    rank: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class TaxpayerRequest(Base):
    __tablename__ = "taxpayer_requests"
    __table_args__ = (UniqueConstraint("case_id", "request_number", name="uq_request_number"),)

    id: Mapped[uuid.UUID] = _pk()
    case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("audit_cases.id", ondelete="CASCADE"), index=True)
    request_number: Mapped[str] = mapped_column(String(24), nullable=False)
    status: Mapped[RequestStatus] = mapped_column(
        SAEnum(RequestStatus, name="request_status"), nullable=False
    )
    created_at: Mapped[datetime] = _now()
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    due_at: Mapped[date | None] = mapped_column(Date, nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")

    # ------------------------------------------- when the clock should not run
    #: A date agreed with the taxpayer, and why. A taxpayer who asked for two
    #: more weeks and was given them is not a non-responder; escalating them
    #: anyway produces a record of nothing, and eventually a determination
    #: about a silence that never happened. The reason is required beside the
    #: date because "extended" with no account of it is not an audit trail.
    extension_until: Mapped[date | None] = mapped_column(Date, nullable=True)
    extension_reason: Mapped[str] = mapped_column(Text, nullable=False, server_default="")

    #: Defers the interruption, and nothing else. The state is unchanged, the
    #: case keeps its place in the counts an audit manager reads, and the flag
    #: comes back on the date given - which is the whole of what the auditor
    #: agreed to when they pressed "not now". A snooze that cleared the state
    #: would quietly resolve the thing it was only postponing.
    snoozed_until: Mapped[date | None] = mapped_column(Date, nullable=True)
    snooze_reason: Mapped[str] = mapped_column(Text, nullable=False, server_default="")

    items: Mapped[list["RequestItem"]] = relationship(cascade="all, delete-orphan", lazy="selectin")


class RequestItem(Base):
    __tablename__ = "request_items"

    id: Mapped[uuid.UUID] = _pk()
    request_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("taxpayer_requests.id", ondelete="CASCADE"), index=True
    )
    recommendation_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("evidence_recommendations.id", ondelete="SET NULL"), nullable=True
    )
    flag_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("audit_flags.id", ondelete="SET NULL"), nullable=True
    )
    #: The hypothesis this was asked for. An investigation reaches things no
    #: rule looks for, so what it needs cannot always hang off a flag - and an
    #: ask nobody can trace back to the question it answers is an ask nobody
    #: can close when the answer arrives.
    hypothesis_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("hypotheses.id", ondelete="SET NULL"), nullable=True, index=True
    )
    #: Which of the two shapes this item is. Both travel on one request and
    #: reach the taxpayer in one letter; they are told apart because what closes
    #: them differs - a file arriving, or the taxpayer's own words.
    ask_kind: Mapped[AskKind] = mapped_column(
        SAEnum(AskKind, name="ask_kind"), nullable=False, server_default=AskKind.DOCUMENT.value
    )
    #: Null on an information ask. A question about the Q3 transfer names no
    #: document kind, and inventing one so the column could stay non-nullable
    #: would put a file into the matching pass that nobody ever asked for.
    document_kind: Mapped[DocumentKind | None] = mapped_column(
        SAEnum(DocumentKind, name="document_kind", create_type=False), nullable=True
    )
    description: Mapped[str] = mapped_column(Text, nullable=False)
    period_from: Mapped[date | None] = mapped_column(Date, nullable=True)
    period_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    transaction_refs: Mapped[list] = mapped_column(ARRAY(Text), nullable=False, default=list)
    status: Mapped[RequestItemStatus] = mapped_column(
        SAEnum(RequestItemStatus, name="request_item_status"), nullable=False
    )

    # --------------------------------------------------------- what came back
    # Three states rather than one, because three different things settle them:
    # what arrived is counted, what it is comes from the file, and whether it
    # answers the question is a person's. Stored as text like the sufficiency
    # column on the submissions table, which is the sibling they are read with.
    response_state: Mapped[str] = mapped_column(String(32), nullable=False, server_default="NOT_RECEIVED")
    validation_state: Mapped[str] = mapped_column(String(32), nullable=False, server_default="PENDING")
    #: The references this item asked for that nothing received reaches. What
    #: makes PARTIAL actionable rather than a label.
    missing_components: Mapped[list] = mapped_column(ARRAY(Text), nullable=False, server_default="{}")
    #: How the two states above were arrived at, in the auditor's terms.
    match_reason: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    matched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    requires_auditor_review: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")


class NonResponseDetermination(Base):
    """What the auditor decided about a request the taxpayer did not answer.

    A position, not a conclusion. Recording one does not close the case, does
    not move its status, does not sign anything off and creates no finding; it
    stops that request escalating and gives the report something true to say
    about a hole in the evidence. The auditor moves the case on themselves.

    Most of the columns are frozen copies rather than live lookups, because the
    question the report answers is what was outstanding *when the decision was
    taken*. A determination read against today's completeness would show items
    that arrived afterwards as though they had been missing all along, and
    would silently rewrite the basis on which somebody concluded an audit.

    There is deliberately no amount column anywhere on this table. The Law sets
    a ceiling; the amount follows a published classification of violations and
    penalties and is imposed by a decision this platform is not part of. A
    field here would invite a number nobody is entitled to compute, and a
    number in a draft is a number that gets quoted.
    """

    __tablename__ = "non_response_determinations"
    __table_args__ = (UniqueConstraint("request_id", name="uq_determination_request"),)

    id: Mapped[uuid.UUID] = _pk()
    case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("audit_cases.id", ondelete="CASCADE"), index=True)
    request_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("taxpayer_requests.id", ondelete="CASCADE"), index=True
    )

    # ------------------------------------------------ the record, as it stood
    #: Calendar days from the request's sent date to the decision.
    days_elapsed: Mapped[int] = mapped_column(Integer, nullable=False)
    #: The items still outstanding, each as the letter described it.
    outstanding: Mapped[list] = mapped_column(JSONB, nullable=False, server_default="[]")
    #: Reminder number and the date it went out.
    reminders: Mapped[list] = mapped_column(JSONB, nullable=False, server_default="[]")
    #: What the coverage layer said the absence cost: which checks could not
    #: run, and which document each of them was waiting on. Facts about the
    #: file, and never rendered as findings against the taxpayer.
    coverage: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default="{}")

    # --------------------------------------------------- the auditor's words
    #: The narrative, seeded from the coverage figures and then the auditor's.
    effect: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    #: Why it is reasonable to conclude now. Required, and not seeded: an
    #: assessment has to state the basis on which it was calculated, and a
    #: basis the platform wrote is not the auditor's.
    basis: Mapped[str] = mapped_column(Text, nullable=False)

    treatment: Mapped[NonResponseTreatment] = mapped_column(
        SAEnum(NonResponseTreatment, name="non_response_treatment"), nullable=False
    )
    treatment_note: Mapped[str] = mapped_column(Text, nullable=False, server_default="")

    #: Independent of the treatment, because imposing a fine does not affect
    #: collection of the tax due. They are not alternatives and the screen does
    #: not present them as one question.
    penalty_position: Mapped[PenaltyPosition] = mapped_column(
        SAEnum(PenaltyPosition, name="penalty_position"), nullable=False
    )
    penalty_limb: Mapped[PenaltyLimb | None] = mapped_column(
        SAEnum(PenaltyLimb, name="penalty_limb"), nullable=True
    )
    penalty_note: Mapped[str] = mapped_column(Text, nullable=False, server_default="")

    #: Only the provisions the auditor ticked, as the retrieval returned them:
    #: citation id, reference and title. Nothing is stored that was not
    #: retrieved, so a corpus that answered nothing leaves this empty and the
    #: report simply carries no references - which is the correct answer.
    citations: Mapped[list] = mapped_column(JSONB, nullable=False, server_default="[]")

    decided_by: Mapped[str] = mapped_column(String(120), nullable=False)
    decided_at: Mapped[datetime] = _now()
    created_at: Mapped[datetime] = _now()
    updated_at: Mapped[datetime] = _now()


class EvidenceSubmission(Base):
    """Links a received document to what was asked for. Received ≠ sufficient."""

    __tablename__ = "evidence_submissions"

    id: Mapped[uuid.UUID] = _pk()
    request_item_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("request_items.id", ondelete="CASCADE"), index=True
    )
    document_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("case_documents.id", ondelete="CASCADE"), index=True
    )
    received_at: Mapped[datetime] = _now()
    sufficiency: Mapped[str] = mapped_column(String(32), nullable=False, default="PENDING_REVIEW")
    reviewed_by: Mapped[str | None] = mapped_column(String(120), nullable=True)
    review_note: Mapped[str] = mapped_column(Text, nullable=False, default="")


class InvestigationEvent(Base):
    """Append-only timeline behind Investigation History."""

    __tablename__ = "investigation_events"

    id: Mapped[uuid.UUID] = _pk()
    case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("audit_cases.id", ondelete="CASCADE"), index=True)
    round_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    event_type: Mapped[EventType] = mapped_column(SAEnum(EventType, name="event_type"), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    detail: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    actor: Mapped[str] = mapped_column(String(120), nullable=False, default="System")
    occurred_at: Mapped[datetime] = _now()


class EvidenceRow(Base):
    """A row from an additional-evidence dataset.

    Evidence types differ too much in shape to share fixed columns the way the
    two registers do, so rows are held as JSON with the canonical keys the
    parser mapped. The evidence rules read named keys, not positions.
    """

    __tablename__ = "evidence_rows"

    id: Mapped[uuid.UUID] = _pk()
    dataset_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("datasets.id", ondelete="CASCADE"), index=True)
    row_number: Mapped[int] = mapped_column(Integer, nullable=False)
    data: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)


# ------------------------------------------------------- the investigative agent
class AgentRun(Base):
    """One execution of the investigation pipeline against one round.

    Holds what was asked and what came back at every stage. A finding is only
    worth what its run can show, so the tool calls are recorded in order and the
    evidence grade is computed from them rather than accepted from the model.
    """

    __tablename__ = "agent_runs"

    id: Mapped[uuid.UUID] = _pk()
    case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("audit_cases.id", ondelete="CASCADE"), index=True)
    round_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("investigation_rounds.id", ondelete="CASCADE"), index=True
    )
    round_number: Mapped[int] = mapped_column(Integer, nullable=False)
    #: The hypothesis this run was working, when it was working one. Null on a
    #: sweep that opened hypotheses rather than testing an existing one, which
    #: is why it is nullable rather than the run being keyed on it.
    hypothesis_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("hypotheses.id", ondelete="SET NULL"), nullable=True, index=True
    )
    status: Mapped[AgentRunStatus] = mapped_column(
        SAEnum(AgentRunStatus, name="agent_run_status"), nullable=False, default=AgentRunStatus.RUNNING
    )
    model: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    adapter: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    prompt_versions: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)

    anomalies_considered: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    clusters: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    hypotheses: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    #: Every call the run made, in order, with its arguments and its result.
    tool_calls: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    guard_report: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    #: What the case investigator reported, on its own runs: the summary, the
    #: facts that frame the case, the hypotheses and the requests it proposed,
    #: and what the guard withheld. Empty on every other run.
    report: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default="{}", default=dict)
    #: True when no model was reached and the offline adapter answered. Recorded
    #: on the run so nothing downstream can mistake a stand-in for a reading.
    stand_in: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime] = _now()
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    findings: Mapped[list["AgentFinding"]] = relationship(
        cascade="all, delete-orphan", lazy="selectin", order_by="AgentFinding.created_at"
    )


class AgentFinding(Base):
    """What the investigator concluded, and everything it rests on.

    Deliberately not an AuditFlag. A model's reading and a measured exception
    must never be able to occupy the same row, because once they can they will
    eventually be read as the same kind of thing. This reaches a report only by
    an auditor deciding on it - :class:`FlagDecision` carries the link - which
    is what makes "the AI does not decide" a property of the schema rather than
    a sentence in a prompt.
    """

    __tablename__ = "agent_findings"

    id: Mapped[uuid.UUID] = _pk()
    run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("agent_runs.id", ondelete="CASCADE"), index=True)
    case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("audit_cases.id", ondelete="CASCADE"), index=True)
    round_number: Mapped[int] = mapped_column(Integer, nullable=False)

    title: Mapped[str] = mapped_column(String(255), nullable=False)
    statement: Mapped[str] = mapped_column(Text, nullable=False, default="")
    cluster: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    #: The measured observations this started from, as references not figures.
    anomaly_refs: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    hypothesis: Mapped[str] = mapped_column(Text, nullable=False, default="")
    #: Each prediction with the tool call that tested it and what came back.
    predictions: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    supporting: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    contradicting: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    alternative_explanation: Mapped[str] = mapped_column(Text, nullable=False, default="")

    evidence_grade: Mapped[EvidenceGrade] = mapped_column(
        SAEnum(EvidenceGrade, name="evidence_grade"), nullable=False
    )
    grade_reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    #: DocumentKind values, so what is missing can populate a request item
    #: rather than sitting in prose nobody acts on.
    missing_evidence: Mapped[list] = mapped_column(ARRAY(Text), nullable=False, default=list)
    #: Null while no regulation source is configured. An issue may have no
    #: citable basis; it may not have an invented one.
    regulatory_basis: Mapped[str | None] = mapped_column(Text, nullable=True)
    recommended_action: Mapped[str] = mapped_column(Text, nullable=False, default="")
    #: False when the challenge stage did not run, so a finding never looks
    #: adversarially tested when nothing tested it.
    challenged: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    dismissed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    dismissed_by: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    created_at: Mapped[datetime] = _now()


# ------------------------------------------------------------ investigation
class Hypothesis(Base):
    """One candidate explanation, and everything that was done to it.

    The durable unit of investigative work, and deliberately not an
    :class:`AuditFlag`. A flag is a consolidated *issue* - it exists because
    rules fired, it has a population and a measured figure, and it is the
    engine's claim about the taxpayer. A hypothesis is a *question*: it can be
    opened by a rule firing, but equally by two documents disagreeing, by a
    reconciliation that would not close, or by the auditor saying so - and most
    of them turn out to be nothing, which is the normal and correct outcome of
    asking.

    Requiring a flag behind every one would have meant either inventing flags
    for questions no rule asks, or refusing to record the question. Both are
    worse than a second table.

    Nothing here decides anything. The engine may move a hypothesis as far as
    SUPPORTED, REFUTED or UNRESOLVED - all three are statements about what was
    tested - and the last two states are an auditor's. :mod:`app.investigation.
    hypothesis` holds the gate, and it is Python: a specialist returns a
    structured assessment, the coordinator checks the preconditions actually
    hold, and only then does the state change.
    """

    __tablename__ = "hypotheses"

    id: Mapped[uuid.UUID] = _pk()
    case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("audit_cases.id", ondelete="CASCADE"), index=True)
    #: The round it was opened in. A hypothesis outlives its round - the
    #: taxpayer answers, another round runs, and the same question is still
    #: open - so this records where it started rather than where it belongs.
    round_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("investigation_rounds.id", ondelete="SET NULL"), nullable=True, index=True
    )
    opened_round: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    # ------------------------------------------------------------- the signal
    #: Where the reason to look came from. Never inferred; set by whatever
    #: raised it, and MEASURED_ORIGINS says which two needed no model.
    origin: Mapped[SignalOrigin] = mapped_column(
        SAEnum(SignalOrigin, name="signal_origin"), nullable=False, index=True
    )
    #: The evidence references the signal was built from, as ``kind:key@rN``
    #: strings. References rather than figures, so a later round showing a
    #: different number does not silently rewrite what was investigated.
    signal_refs: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    #: What the signal said, in a sentence a person can read. Written by
    #: whatever raised it - deterministic prose for the measured origins.
    signal_statement: Mapped[str] = mapped_column(Text, nullable=False, default="")
    #: Set when the signal came from a flag, which is common but not required.
    flag_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("audit_flags.id", ondelete="SET NULL"), nullable=True, index=True
    )
    #: A stable key for the question this asks, so the same signal in a later
    #: round finds the hypothesis already open rather than raising a second.
    signal_key: Mapped[str] = mapped_column(String(160), nullable=False, default="")
    #: The named figures and facts the signal carried, as whatever raised it
    #: recorded them. An open map because what a rule records is not what a
    #: provision records: a rule reports a population and an amount, a corpus
    #: candidate reports the article, its criteria and the exceptions the
    #: provision itself states, and a description sweep reports the words it
    #: read and the rows it read them on.
    #:
    #: Those exceptions are why this is stored rather than left on the screen
    #: that produced it. A provision applied without the conditions it states
    #: produces findings that are wrong, and the challenger arguing against a
    #: hypothesis is exactly who needs to see them.
    signal_detail: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)

    # ---------------------------------------------------------- the hypothesis
    #: The explanation being tested. Empty while the signal has been recorded
    #: but nothing has proposed an explanation for it yet.
    statement: Mapped[str] = mapped_column(Text, nullable=False, default="")
    #: What would have to be true, expressed so it can be measured.
    prediction: Mapped[str] = mapped_column(Text, nullable=False, default="")
    state: Mapped[HypothesisState] = mapped_column(
        SAEnum(HypothesisState, name="hypothesis_state"),
        nullable=False,
        default=HypothesisState.PROPOSED,
        index=True,
    )
    #: Why it is in that state, in the coordinator's words rather than a
    #: model's. A state with no stated reason is unreviewable.
    state_reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    #: Every state this passed through, appended never rewritten: each entry
    #: carries the state, the reason, who moved it and when.
    history: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)

    # ------------------------------------------------------------ what it cost
    #: Derived in Python from what actually ran. Never stated by a model.
    evidence_grade: Mapped[EvidenceGrade | None] = mapped_column(
        SAEnum(EvidenceGrade, name="evidence_grade", create_type=False), nullable=True
    )
    grade_reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    #: DocumentKind values that would settle it, so what is missing can
    #: populate a request item rather than sitting in prose nobody acts on.
    would_settle_it: Mapped[list] = mapped_column(ARRAY(Text), nullable=False, default=list)

    #: What the signal put at stake when it was last raised, where that is
    #: calculable. Refreshed each round rather than frozen, because the figure
    #: moves when the taxpayer sends a corrected register - and never zeroed
    #: when it cannot be worked out, which would read as "nothing at stake".
    amount_at_stake: Mapped[Decimal | None] = _money(nullable=True)
    priority: Mapped[Priority | None] = mapped_column(
        SAEnum(Priority, name="priority", create_type=False), nullable=True
    )
    #: Why it is worth the auditor's time before the others. Prose, because a
    #: number here would be the fake precision rule 3 forbids.
    priority_reason: Mapped[str] = mapped_column(Text, nullable=False, default="")

    created_by: Mapped[str] = mapped_column(String(120), nullable=False, default="System")
    created_at: Mapped[datetime] = _now()
    updated_at: Mapped[datetime] = _now()
    settled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    settled_by: Mapped[str] = mapped_column(String(120), nullable=False, default="")

    assessments: Mapped[list["HypothesisAssessment"]] = relationship(
        back_populates="hypothesis",
        cascade="all, delete-orphan",
        lazy="selectin",
        order_by="HypothesisAssessment.created_at",
    )


class BusinessProfile(Base):
    """What the taxpayer appears to do, read off their own sales register.

    The premise every description-derived observation rests on. "This purchase
    is inconsistent with the business" is unarguable; "this purchase is
    inconsistent with a business the sales register shows selling air
    conditioning installation, read off 120 of 4,200 lines" can be argued with
    in three separate places - and one of them is this row.

    That is why it is stored rather than recomputed per question. An auditor
    who disagrees with the premise should be able to correct it once, not
    reject fourteen observations that each restate it. :attr:`confirmed_at`
    marks that they have looked; :attr:`auditor_activity` replaces the reading
    when they disagree, and from that point it is the auditor's statement and
    nothing overwrites it.

    Derived from *sales* deliberately. The profile exists to test purchases
    against, and a profile built from purchases absorbs whatever is unusual in
    them - a block of entertainment invoices becomes "this business does
    hospitality", and then nothing in it looks out of place.
    """

    __tablename__ = "business_profiles"
    __table_args__ = (UniqueConstraint("case_id", name="uq_business_profile_case"),)

    id: Mapped[uuid.UUID] = _pk()
    case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("audit_cases.id", ondelete="CASCADE"), index=True)

    #: True when a model read the register. False carries the reason instead.
    read: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    reason: Mapped[str] = mapped_column(Text, nullable=False, server_default="")

    #: What the register appears to show, in the reader's own words.
    activity: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    sells: Mapped[list] = mapped_column(ARRAY(Text), nullable=False, server_default="{}")
    customers: Mapped[list] = mapped_column(ARRAY(Text), nullable=False, server_default="{}")
    #: The lines it was read from: quote and locator, so the premise itself can
    #: be checked against the file rather than taken.
    support: Mapped[list] = mapped_column(JSONB, nullable=False, server_default="[]")

    #: How far the reading goes. A profile off 12 lines and one off 400 are
    #: different claims and the screen has to be able to say which.
    lines_read: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    basis: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    unquoted: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")

    #: The registration at the time of reading, snapshotted: the cross-check
    #: has to stay legible after the taxpayer record is edited.
    registered_activities: Mapped[list] = mapped_column(ARRAY(Text), nullable=False, server_default="{}")
    #: Null where the comparison could not be made - no registration on file,
    #: or nothing readable to compare it with.
    consistent: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    divergence: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    unregistered_activity: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    divergence_reason: Mapped[str] = mapped_column(Text, nullable=False, server_default="")

    #: The auditor's own statement of what the business does, which supersedes
    #: the reading entirely. Empty until they write one.
    auditor_activity: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    confirmed_by: Mapped[str] = mapped_column(String(120), nullable=False, server_default="")
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    model_role: Mapped[str] = mapped_column(String(64), nullable=False, server_default="")
    adapter: Mapped[str] = mapped_column(String(64), nullable=False, server_default="")
    model: Mapped[str] = mapped_column(String(128), nullable=False, server_default="")
    prompt_version: Mapped[str] = mapped_column(String(32), nullable=False, server_default="")
    created_at: Mapped[datetime] = _now()
    updated_at: Mapped[datetime] = _now()

    @property
    def stated(self) -> str:
        """What the rest of the investigation should treat as the premise.

        The auditor's wording where they gave one, the reading otherwise. A
        single accessor because every caller wants the same precedence and one
        of them will otherwise get it backwards.

        Both are read through ``or ""``: a server_default fills a column at
        INSERT, so a row constructed in Python and not yet flushed carries None
        in every one of them, and the premise is read on exactly that row when
        a profile is built and used in the same pass.
        """
        return (self.auditor_activity or "").strip() or (self.activity or "").strip()


class HypothesisAssessment(Base):
    """One specialist's answer to one question about one hypothesis.

    Stored per specialist rather than merged, because merging is where the
    guarantee would be lost. The challenger's objection and the investigator's
    claim have to stay separately readable for the objection to mean anything -
    once they are one paragraph, nobody can tell whether the alternative was
    considered or written to be dismissed.

    Carries its own provenance for the same reason :class:`FlagNarrative` does:
    the model configuration moves on, and an assessment nobody can attribute is
    a claim of unknown origin sitting in an audit file.
    """

    __tablename__ = "hypothesis_assessments"

    id: Mapped[uuid.UUID] = _pk()
    hypothesis_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("hypotheses.id", ondelete="CASCADE"), index=True
    )
    run_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("agent_runs.id", ondelete="SET NULL"), nullable=True
    )
    specialist: Mapped[SpecialistRole] = mapped_column(
        SAEnum(SpecialistRole, name="specialist_role"), nullable=False
    )
    #: The structured answer, in the shape that specialist's prompt asks for.
    #: Validated before it is acted on; stored whether or not it validated, so
    #: a rejected answer is reviewable rather than lost.
    content: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    #: What the coordinator did with it, and why. Empty until it acts.
    disposition: Mapped[str] = mapped_column(Text, nullable=False, default="")
    #: False when validation rejected it. The row stays either way.
    accepted: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    model_role: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    adapter: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    model: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    prompt_version: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    created_at: Mapped[datetime] = _now()

    hypothesis: Mapped[Hypothesis] = relationship(back_populates="assessments")


class EvidenceObservation(Base):
    """Something the Evidence Reviewer read in a document, quoted back.

    Every document, not only invoices. A purchase register's description
    column, a general ledger's narration, an account name on a trial balance,
    a customs declaration's goods description, a supplier name - the text an
    accounting system carries alongside its figures is where the reason for a
    transaction is written, and it is the one place the deterministic layer
    cannot go. Rule 1 puts meaning behind a model precisely so this can be read
    in whatever language the taxpayer keeps their books in.

    What protects it is the quotation. The reviewer reports what it read *and
    the words it read it from*, and a quote that is not in the source is
    discarded before it counts - the same guard :mod:`app.ai.asked_for` applies
    to an email. An observation is a reading, never a conclusion: it has no VAT
    impact, no severity, and no route to a finding that does not pass through a
    hypothesis and then an auditor.
    """

    __tablename__ = "evidence_observations"

    id: Mapped[uuid.UUID] = _pk()
    case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("audit_cases.id", ondelete="CASCADE"), index=True)
    hypothesis_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("hypotheses.id", ondelete="CASCADE"), nullable=True, index=True
    )
    #: Which document it was read from. A dataset rather than a file where the
    #: text came out of a parsed register.
    document_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("case_documents.id", ondelete="CASCADE"), nullable=True, index=True
    )
    dataset_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("datasets.id", ondelete="CASCADE"), nullable=True, index=True
    )
    #: Where in it - a row number, a sheet and cell, a page. Free text because
    #: what locates a passage differs by document kind.
    locator: Mapped[str] = mapped_column(String(160), nullable=False, default="")

    #: What the reviewer says the text says. Its reading, in its words.
    reading: Mapped[str] = mapped_column(Text, nullable=False)
    #: The words it read that from, verbatim from the source.
    quote: Mapped[str] = mapped_column(Text, nullable=False, default="")
    #: True when the quote was found in the source text it claims to come from.
    #: An unverified observation is kept and shown as unverified rather than
    #: deleted: that the model produced it is itself part of the record.
    verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    #: Whether this reading bears for or against the hypothesis, or neither.
    #: Three-valued on purpose - a reviewer forced to choose a side will find
    #: one, and most narrative text is simply neutral.
    bearing: Mapped[str] = mapped_column(String(16), nullable=False, default="NEUTRAL")

    model_role: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    adapter: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    model: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    prompt_version: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    created_at: Mapped[datetime] = _now()


class ChatMessage(Base):
    """One turn of a conversation about a case.

    Kept on the case rather than in the browser. What an auditor asked and what
    they were told is part of how the audit was conducted: if an answer was
    wrong, it has to be findable afterwards, and the working behind it has to
    still be there.
    """

    __tablename__ = "chat_messages"

    id: Mapped[uuid.UUID] = _pk()
    #: Turn order. created_at cannot give it: both halves of one exchange are
    #: written in the same transaction, and now() returns the transaction's own
    #: time, so the two rows carry an identical timestamp.
    seq: Mapped[int] = mapped_column(BigInteger, Identity(always=True), nullable=False)
    case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("audit_cases.id", ondelete="CASCADE"), index=True)
    #: "auditor" or "platform".
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    round_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    #: References into the case snapshot, so an answer can be opened.
    citations: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    tool_calls: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    #: True when the platform declined because the case does not hold it. A
    #: refusal is a result, and is stored as one rather than as an empty answer.
    unanswered: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    model: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    prompt_version: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    actor: Mapped[str] = mapped_column(String(120), nullable=False, default="Auditor")
    created_at: Mapped[datetime] = _now()


class MappingProfile(Base):
    """A column mapping an auditor confirmed, remembered by layout.

    Keyed on a hash of the header row rather than on the taxpayer. The same
    accounting system exports the same layout for every client that uses it, so
    a confirmation made once resolves the next firm's file too - and a layout
    that changes misses the hash and comes back to be confirmed, which is
    exactly the moment a column has moved under you.
    """

    __tablename__ = "mapping_profiles"
    __table_args__ = (UniqueConstraint("fingerprint", "document_kind", name="uq_mapping_profile"),)

    id: Mapped[uuid.UUID] = _pk()
    fingerprint: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    document_kind: Mapped[DocumentKind] = mapped_column(
        SAEnum(DocumentKind, name="document_kind", create_type=False), nullable=False
    )
    #: Canonical field name to column index, as the auditor settled it.
    bindings: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    #: The header row itself, so the profile list reads as layouts not hashes.
    headers: Mapped[list] = mapped_column(ARRAY(Text), nullable=False, default=list)
    #: Composed from the layout's own first headers, so as long as they are.
    label: Mapped[str] = mapped_column(Text, nullable=False, default="")
    confirmed_by: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    times_used: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = _now()


class CaseAccountRole(Base):
    """What one account in this case's trial balance was taken to be.

    The working state of the mapping screen: one row per account code on the
    case, holding what was proposed, where the proposal came from, and what the
    auditor settled. Kept per case rather than only per taxpayer because two
    cases against the same taxpayer can be open at once, and because the history
    of a case has to be able to say what was proposed to the auditor who worked
    it, not only what they decided.

    The confirmation is what every rule reads. A row with no ``confirmed_role``
    has been read and not yet reviewed, and nothing analyses on it.
    """

    __tablename__ = "case_account_roles"
    __table_args__ = (UniqueConstraint("case_id", "account_code", name="uq_case_account_role"),)

    id: Mapped[uuid.UUID] = _pk()
    case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("audit_cases.id", ondelete="CASCADE"), index=True)
    #: The trial balance version the account was read from. Null once the
    #: dataset it came from has been superseded, which does not invalidate a
    #: confirmation: the auditor decided about an account, not about a file.
    dataset_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("datasets.id", ondelete="SET NULL"), nullable=True
    )
    account_code: Mapped[str] = mapped_column(Text, nullable=False)
    account_name: Mapped[str] = mapped_column(Text, nullable=False, default="")
    #: A hash of the name as it was when this row was written. What makes a
    #: renamed account come back for review rather than inherit a decision made
    #: about something that was called something else.
    name_fingerprint: Mapped[str] = mapped_column(String(32), nullable=False, default="")

    proposed_role: Mapped[AccountRole | None] = mapped_column(
        SAEnum(AccountRole, name="account_role"), nullable=True
    )
    proposed_from: Mapped[RoleSource] = mapped_column(
        SAEnum(RoleSource, name="role_source"), nullable=False, default=RoleSource.NONE
    )
    #: Why, in the words whatever proposed it used. Never a confidence number:
    #: a reason is something an auditor can disagree with and a number is not.
    proposed_reason: Mapped[str] = mapped_column(Text, nullable=False, default="")

    confirmed_role: Mapped[AccountRole | None] = mapped_column(
        SAEnum(AccountRole, name="account_role"), nullable=True
    )
    confirmed_by: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    created_at: Mapped[datetime] = _now()
    updated_at: Mapped[datetime] = _now()


class TaxpayerAccountRole(Base):
    """A role an auditor confirmed against one account of one taxpayer's books.

    Keyed on the taxpayer rather than on a layout, which is the opposite of how
    column mappings are remembered and right for the opposite reason. A column
    layout belongs to an accounting system and is shared by every client of it;
    a chart of accounts belongs to the taxpayer, and two firms using the same
    software number their revenue differently.

    A code whose account has been renamed misses on the name fingerprint and
    comes back to be reviewed. That is the case worth being strict about: an
    account renamed from `Suspense` to `Other revenue` has almost certainly
    changed what it holds, and inheriting the old decision would carry a
    confirmation forward onto something nobody confirmed.
    """

    __tablename__ = "taxpayer_account_roles"
    __table_args__ = (UniqueConstraint("taxpayer_id", "account_code", name="uq_taxpayer_account_role"),)

    id: Mapped[uuid.UUID] = _pk()
    taxpayer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("taxpayers.id", ondelete="CASCADE"), index=True)
    account_code: Mapped[str] = mapped_column(Text, nullable=False)
    account_name: Mapped[str] = mapped_column(Text, nullable=False, default="")
    name_fingerprint: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    role: Mapped[AccountRole] = mapped_column(SAEnum(AccountRole, name="account_role"), nullable=False)
    confirmed_by: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    confirmed_at: Mapped[datetime] = _now()
    times_used: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = _now()


class TaxpayerBankAccount(Base):
    """An account somebody has established belongs to this taxpayer.

    Keyed on the taxpayer for the same reason a chart of accounts is: a bank
    account belongs to the business, not to a case, and the next period's audit
    asks the same question about the same accounts.

    It exists because "transfer between the taxpayer's own accounts" is
    otherwise unanswerable. A statement says a credit came from account 800008;
    whether that is the taxpayer's own account or a customer's is the whole
    difference between an exclusion and a sale, and the statement cannot say -
    in an audit, the taxpayer wrote the description. With this, the check is a
    set membership: on the list, evidenced exclusion; not on the list, a
    description claiming internal that nothing supports, which is worth a
    question rather than a quiet exclusion.

    ``source`` carries how it came to be believed, because an account confirmed
    from a statement the case holds and one an auditor typed in are different
    evidence for the same fact, and a reader comparing a clean result against
    the exclusions that produced it needs to know which.
    """

    __tablename__ = "taxpayer_bank_accounts"
    __table_args__ = (UniqueConstraint("taxpayer_id", "normalised", name="uq_taxpayer_bank_account"),)

    id: Mapped[uuid.UUID] = _pk()
    taxpayer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("taxpayers.id", ondelete="CASCADE"), index=True)
    #: The account as it is written - a number, an IBAN, whatever the file or
    #: the auditor states. Compared as text, never parsed into parts: an IBAN's
    #: structure is a standard and an internal account number is not, and a
    #: platform that assumed either would be assuming a banking system.
    reference: Mapped[str] = mapped_column(String(64), nullable=False)
    #: The same reference with its separators taken out, which is the form two
    #: of them are compared in and the form the constraint is on: "SA03 8000
    #: 0000" and "SA0380000000" are one account, and holding them as two rows
    #: would let a transfer be excluded against one spelling and questioned
    #: against the other.
    normalised: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    #: What to call it on screen, where anybody said.
    label: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    source: Mapped[AccountSource] = mapped_column(
        SAEnum(AccountSource, name="account_source"), nullable=False
    )
    confirmed_by: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    confirmed_at: Mapped[datetime] = _now()
    created_at: Mapped[datetime] = _now()


class ReceiptReading(Base):
    """One distinct wording on a bank statement, read against one question.

    Keyed on the wording rather than on the row. A statement repeats itself -
    thirty-six lines carrying three wordings is an ordinary month - and reading
    each row separately would ask a model the same question hundreds of times
    and risk answering it differently each time. One reading per wording is
    cheaper and, more importantly, consistent: two identical descriptions
    cannot end up on opposite sides of the comparison.

    Keyed on the question as well, because the same wording answers differently
    depending on what is being asked. "Is this consideration for a supply" and
    "does this relate to imported services" are different questions of the same
    text, and a reading stored without the question would answer the second
    with the first's verdict.

    Keyed on the taxpayer, so the next period reviews only what is new.

    The fingerprint deliberately keeps digits. Masking them would merge a
    transfer from an account the taxpayer holds with one from an account nobody
    has established - which is precisely the distinction the accounts list
    exists to draw, and the one worth paying for.
    """

    __tablename__ = "receipt_readings"
    __table_args__ = (UniqueConstraint("taxpayer_id", "question", "fingerprint", name="uq_receipt_reading"),)

    id: Mapped[uuid.UUID] = _pk()
    taxpayer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("taxpayers.id", ondelete="CASCADE"), index=True)
    #: What was asked. A rule's code, so a second rule asking its own question
    #: of the same wording gets its own reading rather than inheriting this one.
    question: Mapped[str] = mapped_column(String(64), nullable=False)
    #: The wording in its comparable form: whitespace collapsed, case folded,
    #: and nothing else removed.
    fingerprint: Mapped[str] = mapped_column(Text, nullable=False)
    #: The wording as the file writes it, in whatever language it writes it.
    wording: Mapped[str] = mapped_column(Text, nullable=False, default="")
    #: What the classification said. Not a category - the answer to the question.
    label: Mapped[str] = mapped_column(String(16), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    #: The account the wording names, copied from it. Checked against the
    #: taxpayer's accounts; never parsed out by Python.
    account_reference: Mapped[str] = mapped_column(Text, nullable=False, default="")
    #: Which of the question's declared exclusions took this wording out, where
    #: one did. Empty for a wording that engages, one nobody could decide, and
    #: one no declared exclusion fits.
    #:
    #: Stored rather than derived from the reason, because the reason is free
    #: text a reader wrote and grouping on it produced "Insurance payout",
    #: "Insurance proceeds" and "Refund from insurer" as three headings for one
    #: thing. Stored rather than inferred by Python, because which exclusion
    #: applies is a reading of the description and no keyword list settles it.
    disqualifier: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    #: Which limb of the question's criteria this wording engaged, where the
    #: criteria have more than one. Empty on everything that does not engage,
    #: on a question with a single test, and on a wording that engages while
    #: fitting no declared limb - which is a group of its own rather than a
    #: silence, because a limb nobody could establish is a different fact from
    #: a question that has no limbs.
    #:
    #: Article 50 blocks seven kinds of expenditure and states a different
    #: exception against several of them. One heading over all seven is a
    #: population an auditor cannot work: the argument that rescues a catering
    #: line is a statutory obligation to feed staff at the workplace, and the
    #: one that rescues a motor policy is that the vehicle carries eleven
    #: people. Read from the description like the exclusion beside it, and
    #: whitelisted against what the question declared for the same reason.
    engaged_under: Mapped[str] = mapped_column(String(32), nullable=False, server_default="")
    #: The counterparty the wording names, copied from it.
    #:
    #: The companion to :attr:`account_reference`, and it exists because that
    #: column only answers half the question. A narrative reading "transfer to
    #: ABC Trading Co." names no account at all, so nothing could check it -
    #: and a deposit was taken out of the comparison against declared sales on
    #: the strength of the word "transfer", which is the taxpayer's own word
    #: about the taxpayer's own money. Copied by the reader, compared by Python
    #: against the names the taxpayer is established to trade under.
    counterparty_name: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    model: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    prompt_version: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    trace_id: Mapped[uuid.UUID | None] = mapped_column(PgUUID(as_uuid=True), nullable=True)
    #: Who gave the first reading of this wording: a model, or the auditor where
    #: no model reading existed - none was configured, or the call failed, or
    #: the wording arrived after the reading ran. The account roles have carried
    #: this since they were written; the wordings had no way to say it, so a
    #: reading only an auditor could give was a reading nobody could give.
    proposed_from: Mapped[RoleSource] = mapped_column(
        SAEnum(RoleSource, name="role_source"),
        nullable=False,
        default=RoleSource.MODEL,
        server_default="MODEL",
    )
    #: Nothing counts until an auditor has said the reading is right. The
    #: comparison this feeds is a Critical-level one, and a model's reading of
    #: four thousand narratives driving it unreviewed is the thing every other
    #: confirm gate on this platform exists to prevent.
    confirmed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)
    confirmed_by: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = _now()


class BankLine(Base):
    """One line of a bank statement.

    Parsed rather than held as an untyped row because twelve of the spec's rules
    reconcile deposits against sales, and none of them can run on text. Its text
    columns have no length, for the reason :class:`RegisterRow` gives.
    """

    __tablename__ = "bank_lines"

    id: Mapped[uuid.UUID] = _pk()
    dataset_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("datasets.id", ondelete="CASCADE"), index=True)
    row_number: Mapped[int] = mapped_column(Integer, nullable=False)
    transaction_date: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    counterparty_ref: Mapped[str | None] = mapped_column(Text, nullable=True)
    #: Kept as two columns rather than one signed amount. A statement that
    #: writes both in one column with a Dr/Cr marker is normalised into these;
    #: collapsing them would lose which convention the file used.
    deposit_amount: Mapped[Decimal | None] = _money(nullable=True)
    withdrawal_amount: Mapped[Decimal | None] = _money(nullable=True)
    running_balance: Mapped[Decimal | None] = _money(nullable=True)
    raw: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)

    @property
    def net_movement(self) -> Decimal:
        """What this line did to the balance."""
        return (self.deposit_amount or Decimal("0.00")) - (self.withdrawal_amount or Decimal("0.00"))


class BankLinePart(Base):
    """One part of a bank credit, placed by the auditor on its own.

    A reading is about words, and one credit can be two things the words do
    not separate: a deposit maturing comes back with its interest in one line,
    and the principal is the taxpayer's own money returning while the interest
    is consideration for a supply. No reading of the wording can put one line
    on both sides of rule 22's comparison, so the line stayed on neither - and
    the interest it carried could not be asked about at all.

    The parts are the auditor's answer about the line, kept apart from the
    reading of its wording for the reason :class:`ReadingRowOverride` is: the
    reading stays an answer about the text, and this is an answer about one
    transaction. Their amounts add to the credit exactly, which is checked in
    Python when they are written; the comparison then places each part as it
    would a line.

    Per case, not per taxpayer. What one credit was is a fact about that
    credit, and carrying the division into another period would divide a line
    nobody looked at.
    """

    __tablename__ = "bank_line_parts"
    __table_args__ = (UniqueConstraint("bank_line_id", "position", name="uq_bank_line_part"),)

    id: Mapped[uuid.UUID] = _pk()
    case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("audit_cases.id", ondelete="CASCADE"), index=True)
    bank_line_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("bank_lines.id", ondelete="CASCADE"), index=True
    )
    #: Its place in the line, from one, so the parts read back in the order
    #: the auditor wrote them.
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    #: The answers a reading gives, with the same vocabulary: a label, and the
    #: exclusion or the business it was filed under.
    label: Mapped[str] = mapped_column(String(16), nullable=False)
    disqualifier: Mapped[str] = mapped_column(String(32), nullable=False, server_default="")
    engaged_under: Mapped[str] = mapped_column(String(32), nullable=False, server_default="")
    #: The account a part claimed as a transfer between the taxpayer's own
    #: accounts came from. Checked against the accounts established as theirs,
    #: exactly as a reading's is - the claim is no stronger for being split.
    account_reference: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    reason: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    actor: Mapped[str] = mapped_column(String(255), nullable=False, server_default="")
    created_at: Mapped[datetime] = _now()


class LedgerAccount(Base):
    """One account of a trial balance.

    Fourteen spec rules reconcile the VAT control accounts, revenue and expense
    against the registers and the return, so the trial balance has to be data.
    Its text columns have no length, for the reason :class:`RegisterRow` gives.
    """

    __tablename__ = "ledger_accounts"

    id: Mapped[uuid.UUID] = _pk()
    dataset_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("datasets.id", ondelete="CASCADE"), index=True)
    row_number: Mapped[int] = mapped_column(Integer, nullable=False)
    gl_account_code: Mapped[str | None] = mapped_column(Text, nullable=True)
    account_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    account_type: Mapped[str | None] = mapped_column(Text, nullable=True)
    opening_debit: Mapped[Decimal | None] = _money(nullable=True)
    opening_credit: Mapped[Decimal | None] = _money(nullable=True)
    period_debit: Mapped[Decimal | None] = _money(nullable=True)
    period_credit: Mapped[Decimal | None] = _money(nullable=True)
    closing_debit: Mapped[Decimal | None] = _money(nullable=True)
    closing_credit: Mapped[Decimal | None] = _money(nullable=True)
    #: The period's movement where the file wrote it as one signed figure and
    #: said nothing about which side it fell on. Debit less credit.
    #:
    #: Kept out of the two columns above deliberately. A net movement is the
    #: two sides already cancelled against each other - an account billed a
    #: million and settled a million moved by nothing - and the comparisons
    #: that need one side alone read those columns precisely because a figure
    #: there was stated rather than inferred. Finding nothing, they decline and
    #: say the file states the movement net, which is true; finding a net
    #: figure written into them, they would report it as a gross one.
    period_net: Mapped[Decimal | None] = _money(nullable=True)
    raw: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)

    @property
    def period_movement(self) -> Decimal:
        """Debit less credit for the period, which is how a control account moves.

        From whichever of the two forms the file stated, because netting is all
        this asks for and a net column answers it as well as the pair does.
        """
        if self.period_debit is None and self.period_credit is None:
            return self.period_net or Decimal("0.00")
        return (self.period_debit or Decimal("0.00")) - (self.period_credit or Decimal("0.00"))

    @property
    def states_movement(self) -> bool:
        """Whether the file said anything at all about what moved this period."""
        return self.period_debit is not None or self.period_credit is not None or self.period_net is not None

    @property
    def description(self) -> str | None:
        """What this row describes, under the name every readable row uses.

        A trial balance states it as the account's name. The questions put to a
        description - what was this money for, is it the kind of thing this
        business buys - are the same questions whether the text came off an
        invoice line or off a chart of accounts, and an account called "gifts
        to customers" answers one of them as directly as any purchase does.

        Named rather than special-cased downstream so one reading pipeline can
        be put to both. A second pipeline for the books would be a second place
        for a judgement to hide, which is the defect the single pipeline
        exists to prevent.

        **The code leads, because the name alone is not distinct.** A reading is
        stored against a fingerprint of this text and applied back to every row
        carrying it, so two rows reading the same are one question with one
        answer. A live chart carried مصاريف اخرى twice - once at 1151010006,
        a landed cost held in the asset section, and once at 3211020027, an
        operating expense - and under the name alone those are one wording, read
        once, and whichever answer came back would be wrong about one of them.
        The code is also what makes the reading worth keeping: an account code is
        the same next period when the name has been retyped.
        """
        code = (self.gl_account_code or "").strip()
        name = (self.account_name or "").strip()
        if code and name:
            return f"{code} - {name}"
        return name or code or None


class CustomsDeclarationLine(Base):
    """One line of a customs register, in either direction.

    Imports and exports share this table the way the two invoice registers share
    theirs: a declaration has the same shape whichever way the goods went, and
    the dataset's kind says which way it was. Held as data rather than as an
    untyped row for the same reason a bank statement is - the questions asked of
    it are arithmetic, and none of them can be asked of text. Its text columns
    have no length, for the reason :class:`RegisterRow` gives.
    """

    __tablename__ = "customs_declarations"

    id: Mapped[uuid.UUID] = _pk()
    dataset_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("datasets.id", ondelete="CASCADE"), index=True)
    row_number: Mapped[int] = mapped_column(Integer, nullable=False)
    #: The declaration's number, and the provisional one some systems issue
    #: when it is lodged. Either identifies the movement; both are kept because
    #: a register carrying only one of them is still a register.
    declaration_number: Mapped[str | None] = mapped_column(Text, nullable=True)
    provisional_number: Mapped[str | None] = mapped_column(Text, nullable=True)
    declaration_date: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)
    #: The same date in the calendar it was filed under, as written. Text, and
    #: never converted: 1447/07/07 read as a Gregorian year is six centuries out.
    hijri_date: Mapped[str | None] = mapped_column(Text, nullable=True)
    #: "Importer/exporter" is one column on a real declaration. Stored under a
    #: name that does not pick a side.
    trader_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    trader_vatin: Mapped[str | None] = mapped_column(Text, nullable=True)
    origin_country: Mapped[str | None] = mapped_column(Text, nullable=True)
    destination_country: Mapped[str | None] = mapped_column(Text, nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    hs_code: Mapped[str | None] = mapped_column(Text, nullable=True)
    #: What the invoice behind the declaration was written in, and how much of
    #: the goods it covered. Recorded as stated: the value below is already in
    #: riyals, so nothing here converts anything.
    invoice_quantity: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    invoice_currency: Mapped[str | None] = mapped_column(Text, nullable=True)
    #: Weights, held at the precision the file stated them. Not money: rounding
    #: a weight to the minor unit of a currency states something the file did not.
    gross_weight: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    net_weight: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    customs_value: Mapped[Decimal | None] = _money(nullable=True)
    customs_duty: Mapped[Decimal | None] = _money(nullable=True)
    #: Imports only: duty and the VAT paid at the border, where the file states
    #: them. None means the file did not say, which is not the same as nothing
    #: having been paid. Nothing is charged on an export, so an export register
    #: leaves both empty and no check reads them.
    import_vat: Mapped[Decimal | None] = _money(nullable=True)
    #: Imports only: the VAT due on the declaration, where the file states it -
    #: what separates a deferred import from one that bore no tax.
    expected_vat: Mapped[Decimal | None] = _money(nullable=True)
    #: Whether the value was derived from the expected VAT at the standard rate
    #: because the file stated none. Carried so every figure built on it can say
    #: it rests on arithmetic rather than on a stated value.
    value_derived: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    raw: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)


class SpecException(Base):
    """One finding from the spec's rulebook, and the auditor's disposition of it.

    Two different things live in this row and it is worth being clear which is
    which. The finding - the rule, the evidence reference, the amount, the
    description - is computed, and re-running the rules over the same data
    reproduces it exactly. The disposition - the status, the owner, the note,
    the resolution - is the auditor's, entered by hand and belonging to nobody
    else.

    So a re-run must never overwrite the second while refreshing the first.
    The identity is (case, rule, evidence reference, ordinal), which is stable
    across runs because rules iterate rows in order: an auditor who marked
    INV-0412's rate exception ACCEPTED on Tuesday still sees it accepted after
    Wednesday's re-run, and a finding that has gone away is marked as no longer
    present rather than deleted, because "this was raised and then stopped
    firing" is itself something an auditor needs to be able to see.
    """

    __tablename__ = "spec_exceptions"
    __table_args__ = (
        UniqueConstraint("case_id", "rule_id", "evidence_ref", "ordinal", name="uq_spec_exception"),
    )

    id: Mapped[uuid.UUID] = _pk()
    case_id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), ForeignKey("audit_cases.id", ondelete="CASCADE"), nullable=False, index=True
    )

    # --- the finding, recomputed on every run
    rule_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    #: Which run of the rules produced this. 1 for standalone, 2 for cross-document.
    phase: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    domain: Mapped[str] = mapped_column(String(60), nullable=False, default="")
    evidence_ref: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    #: Distinguishes two findings the same rule raises against the same row.
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    amount_sar: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    severity: Mapped[Severity] = mapped_column(
        SAEnum(Severity, name="severity", create_type=False), nullable=False
    )
    required_documents: Mapped[list] = mapped_column(ARRAY(Text), nullable=False, default=list)
    #: Which document this finding is about, where it is about one.
    #:
    #: Distinct from ``required_documents``, which is the rule's list and the
    #: same on every finding the rule raises. This is the file the *row* came
    #: from, and without it the same fault found on the sales register and on
    #: the purchase register consolidates into one issue spanning both - one
    #: signal an auditor cannot act on in one place, and a request to the
    #: taxpayer naming rows from two documents at once.
    #:
    #: Empty on a comparison, and correctly so: a reconciliation between the
    #: return and a register is about neither on its own.
    document_kind: Mapped[str] = mapped_column(String(40), nullable=False, server_default="")
    remediation: Mapped[str] = mapped_column(Text, nullable=False, default="")
    #: The figures behind the finding, so the working can be shown.
    detail: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    row_id: Mapped[uuid.UUID | None] = mapped_column(PgUUID(as_uuid=True), nullable=True)

    # --- the auditor's, never touched by a re-run
    status: Mapped[ExceptionStatus] = mapped_column(
        SAEnum(ExceptionStatus, name="exception_status"), nullable=False, default=ExceptionStatus.OPEN
    )
    owner: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resolved_by: Mapped[str] = mapped_column(String(120), nullable=False, default="")

    # --- provenance
    #: False once the rule ran and did not raise it. Kept, not deleted: an
    #: exception that disappeared after a file was replaced is a thing to ask about.
    still_present: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    #: Set when the rule could not run at all this time. The finding stands and
    #: keeps blocking - a rule that could not look has not withdrawn anything -
    #: but the screen says the rule behind it could not re-confirm it, and why.
    unconfirmed_reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    first_seen_at: Mapped[datetime] = _now()
    last_seen_at: Mapped[datetime] = _now()


class RegulatorySweep(Base):
    """One pass of the corpus over one case's file.

    Pinned to a round like everything else here: the corpus has versions and the
    file has versions, and a sweep is a statement about one pairing of them.
    Re-running against a replaced register produces a new sweep rather than
    editing this one, so "what did we look at in round 2" stays answerable.
    """

    __tablename__ = "regulatory_sweeps"

    id: Mapped[uuid.UUID] = _pk()
    case_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("audit_cases.id", ondelete="CASCADE"), nullable=False, index=True
    )
    round_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("investigation_rounds.id", ondelete="CASCADE"), nullable=True, index=True
    )
    round_number: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    #: Which versions of which instruments were swept, from the resolver. A
    #: sweep whose version resolution was uncertain says so here rather than
    #: presenting its coverage as though the period were settled.
    version_resolution: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    articles_in_scope: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    articles_screened: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    #: Limitations of the pass itself - a truncated read, an unresolved period.
    notes: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    prompt_versions: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = _now()

    coverage: Mapped[list["ArticleCoverage"]] = relationship(
        back_populates="sweep", cascade="all, delete-orphan"
    )
    candidates: Mapped[list["RegulatoryCandidate"]] = relationship(
        back_populates="sweep", cascade="all, delete-orphan"
    )


class ArticleCoverage(Base):
    """What became of one article, including the articles that produced nothing.

    This table is the answer to "did you look at Article 50?", and it exists
    because the honest answer cannot come from a model's recollection. The
    findings screen shows candidates; an article that imposed no testable
    obligation, or one that did and could not be tested against this file, never
    reaches that screen and is exactly what an auditor will ask about.

    It is CLAUDE.md rule 2 turned on the corpus: an article never screened and
    an article screened and found silent look identical in an empty findings
    list, and only one of them means it was considered.
    """

    __tablename__ = "regulatory_article_coverage"
    __table_args__ = (
        UniqueConstraint("sweep_id", "citation_id", name="uq_article_coverage"),
        Index("ix_article_coverage_lookup", "case_id", "article_number"),
    )

    id: Mapped[uuid.UUID] = _pk()
    sweep_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("regulatory_sweeps.id", ondelete="CASCADE"), nullable=False, index=True
    )
    case_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("audit_cases.id", ondelete="CASCADE"), nullable=False, index=True
    )

    #: Minted at ingestion from the document's own structure. Never composed.
    citation_id: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    document_code: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    article_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    article_title: Mapped[str] = mapped_column(Text, nullable=False, default="")

    #: TESTABLE, NOT_TESTABLE, NO_OBLIGATION, NOT_SCREENED.
    verdict: Mapped[str] = mapped_column(String(16), nullable=False, default="NOT_SCREENED")
    #: What the article requires, in its own terms. Empty where it requires
    #: nothing of a taxpayer.
    obligation: Mapped[str] = mapped_column(Text, nullable=False, default="")
    #: Why this verdict - and for NOT_TESTABLE, the document or column missing.
    reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    #: READ_LINES or MEASURE, where one was derived.
    method: Mapped[str | None] = mapped_column(String(16), nullable=True)

    lines_examined: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    #: Lines the classifier could not decide. Carried beside the count that was
    #: examined, because a pass that could not read a third of the population
    #: is a different claim from one that read all of it.
    lines_unclear: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    produced_candidate: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    #: True where the article's text was cut for the screening call, so the
    #: record never implies more was read than was.
    text_truncated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    #: Who the taxpayer was when this verdict was reached: a digest of the
    #: registered activity, what the registers show the business doing, and the
    #: period. A change to any of it re-asks every verdict, because an article
    #: weighed against one business is not evidence about another.
    #:
    #: This and the column below used to be one digest of the whole file, which
    #: meant a case that gained a bank statement re-screened all 132 articles to
    #: reach the same answer about the 131 the statement had nothing to do with.
    #: Separating them is what lets a verdict be carried in the direction the
    #: new evidence cannot flip. See `app.ai.sweep.reusable`.
    evidence_premise: Mapped[str] = mapped_column(String(64), nullable=False, server_default="")
    #: What the file held when this verdict was reached: one digest per document
    #: and per file checksum. A set rather than a hash, because the question
    #: asked of it is whether the file only grew, and a hash cannot answer that.
    #:
    #: NULL where it was never recorded, which is every row written before this
    #: column existed and is not the same fact as a case holding nothing. Those
    #: are re-screened rather than carried on an unknown.
    evidence_holdings: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    #: True where this verdict was carried forward rather than re-asked. Shown,
    #: because "we decided this again today" and "we decided this in round one
    #: and nothing has changed since" are different claims.
    carried_forward: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")

    sweep: Mapped[RegulatorySweep] = relationship(back_populates="coverage")


class RegulatoryCandidate(Base):
    """Something worth an auditor's attention that no rule could have raised.

    A candidate, not a finding, and not a flag: it is what one article's own
    criteria found when applied to the lines. Whether the taxpayer breached the
    article turns on facts the register does not carry, which is why the
    exceptions the article states travel with it and why the route out is an
    auditor's decision, exactly as it is for an agent finding.

    Every figure below was computed in Python from ``engaged_rows``. The model
    that classified those rows was never shown an amount.
    """

    __tablename__ = "regulatory_candidates"

    id: Mapped[uuid.UUID] = _pk()
    sweep_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("regulatory_sweeps.id", ondelete="CASCADE"), nullable=False, index=True
    )
    case_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("audit_cases.id", ondelete="CASCADE"), nullable=False, index=True
    )

    citation_id: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    document_code: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    article_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    article_title: Mapped[str] = mapped_column(Text, nullable=False, default="")

    obligation: Mapped[str] = mapped_column(Text, nullable=False, default="")
    #: Which of the article's rules this candidate is about. An article commonly
    #: states several requirements with different conditions and different
    #: exceptions, and each is examined separately - so two candidates can share
    #: a citation and be two entirely different questions. Without this the
    #: screen would show them as one article repeated.
    rule: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    #: What marked a line as engaging the article, in the article's own terms.
    criteria: Mapped[str] = mapped_column(Text, nullable=False, default="")
    dataset: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    #: The article's own exceptions, which an auditor must weigh before this
    #: becomes a finding. An article applied without them produces wrong answers.
    disqualifying_facts: Mapped[list] = mapped_column(ARRAY(Text), nullable=False, default=list)
    what_would_settle_it: Mapped[str] = mapped_column(Text, nullable=False, default="")
    #: Where the rule turned on a quantity rather than on what things are: the
    #: question as the engine executed it, and what came back. Computed by the
    #: probe engine from parsed rows - the model proposed the question and was
    #: never shown a figure.
    measurement: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    measured: Mapped[Decimal | None] = _money(nullable=True)
    #: The probe that produced it, so the same question can be re-run and
    #: compared against the last time it was asked.
    probe_key: Mapped[str] = mapped_column(String(64), nullable=False, server_default="")

    #: The rows themselves, each with the reason the classifier gave. An
    #: auditor cannot open a statistic.
    engaged_rows: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    excluded_rows: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    unclear_rows: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)

    lines_examined: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    #: The whole register, so what was read is read against what was there.
    population: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    amount: Mapped[Decimal] = _money(nullable=False, default=Decimal("0.00"))
    #: VAT *recorded on* the engaged lines - not an assessment. One line may
    #: aggregate two supplies, and whether the deduction falls away turns on
    #: evidence the register does not hold.
    vat_at_risk: Mapped[Decimal] = _money(nullable=False, default=Decimal("0.00"))
    #: Which columns the two figures above were summed from, in the words the
    #: population states them in. The populations are not all registers: a
    #: provision can engage the books, the bank or a customs declaration, and
    #: an amount from an account's movement is a different claim from an amount
    #: from an invoice line. It also says where the population carries no VAT
    #: column, so the zero above reads as a column the file does not have
    #: rather than as tax that was measured and came to nothing.
    valued_on: Mapped[str] = mapped_column(Text, nullable=False, server_default="")

    created_at: Mapped[datetime] = _now()

    sweep: Mapped[RegulatorySweep] = relationship(back_populates="candidates")


class ReadingRowOverride(Base):
    """The auditor's answer about one transaction, where the reading is about words.

    A reading is keyed on the wording and applies to every row carrying it. That
    is what stops two identical descriptions being answered differently, and it
    is also why one row of eighteen cannot be argued with by changing the
    reading: eighteen catering lines may share a description word for word, and
    the seventeenth is the one with a contract behind it.

    So this is the other half. The reading stays the model's answer about the
    text; this is the auditor's answer about a row, and the two are kept apart
    so neither can be mistaken for the other. Excluding a row does not claim the
    description means something else - it says this decision is not about that
    row, with the reason on the record.

    **Per case, not per taxpayer.** The wording reading is held at taxpayer
    level because a phrase does not belong to a period. A transaction does. The
    contract that explains one catering invoice explains that invoice, and
    carrying the exclusion into next year's register would exclude a row nobody
    looked at.
    """

    __tablename__ = "reading_row_overrides"
    __table_args__ = (
        UniqueConstraint("case_id", "question", "source_row_id", name="uq_reading_row_override"),
    )

    id: Mapped[uuid.UUID] = _pk()
    case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("audit_cases.id", ondelete="CASCADE"), index=True)
    #: Which reading question this is an override under. The same row can be
    #: grouped by two questions - a purchase is read for Article 50 and again
    #: for Article 49 - and an exclusion from one says nothing about the other.
    question: Mapped[str] = mapped_column(String(64), nullable=False)
    #: Which table the row lives in. The id alone is ambiguous across tables,
    #: and an override pointing at the wrong one would silently exclude
    #: somebody else's row.
    source_kind: Mapped[ReadingSource] = mapped_column(
        SAEnum(ReadingSource, name="reading_source"), nullable=False
    )
    source_row_id: Mapped[uuid.UUID] = mapped_column(PgUUID(as_uuid=True), nullable=False, index=True)
    action: Mapped[OverrideAction] = mapped_column(
        SAEnum(OverrideAction, name="override_action"), nullable=False
    )
    #: Where it was moved to, on a move. Empty on an exclusion.
    to_group: Mapped[str] = mapped_column(String(64), nullable=False, server_default="")
    #: What the auditor decided about this transaction, on a DECIDE. Null on an
    #: exclusion and on a move, which are not answers about the row - they are
    #: statements about which decision it belongs to.
    #:
    #: Three of the four take the row out of the finding the group would raise,
    #: so the exclusion an auditor already had is what carries them. The verdict
    #: says which of the three it is, because "cleared it", "waiting on the
    #: taxpayer" and "still cannot tell" are three different states of a case
    #: and only the first is finished.
    verdict: Mapped[RowVerdict | None] = mapped_column(SAEnum(RowVerdict, name="row_verdict"), nullable=True)
    #: Required. "Excluded" with no account of it is not an audit trail, and
    #: this is the one place an auditor departs from what was read.
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    actor: Mapped[str] = mapped_column(String(120), nullable=False, server_default="")
    created_at: Mapped[datetime] = _now()


class ReadingGroupDecision(Base):
    """What the auditor decided about one population, and over which rows.

    The second of two acts, and it is not the first. Agreeing that a description
    means catering is a statement about words; deciding to raise a finding over
    seventeen catering transactions is a statement about the taxpayer. They were
    one act on the old screen and the second was never recorded, so a case with
    every reading settled still could not say what anybody had decided to do.

    ``members`` is the traceability. A later round re-reads the register and the
    group's membership changes; a decision that silently absorbed the new rows
    would claim the auditor decided about transactions they never saw. The rows
    it covered are frozen here, and what has arrived since is shown as having
    arrived since.

    ``recommendation_id`` is the whole of the request synchronisation. Where the
    decision was to ask the taxpayer, the request lives in the central evidence
    plan and this points at it - so there is one row and therefore one approval
    state. A copy of the state here would be a second one, and the two would
    disagree the first time either was approved from the other screen.
    """

    __tablename__ = "reading_group_decisions"
    __table_args__ = (UniqueConstraint("case_id", "question", "group_key", name="uq_reading_group_decision"),)

    id: Mapped[uuid.UUID] = _pk()
    case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("audit_cases.id", ondelete="CASCADE"), index=True)
    question: Mapped[str] = mapped_column(String(64), nullable=False)
    #: The limb, the exclusion, or one of the built-in group keys. Never a
    #: label: a decision filed under wording would be orphaned the first time
    #: the wording improved.
    group_key: Mapped[str] = mapped_column(String(64), nullable=False)
    decision: Mapped[GroupDecision] = mapped_column(
        SAEnum(GroupDecision, name="group_decision"), nullable=False
    )
    note: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    #: The rows the decision covered when it was taken, as source row ids.
    members: Mapped[list] = mapped_column(JSONB, nullable=False, server_default="[]")
    #: The evidence request this produced, where it produced one. Nullable
    #: because two of the three decisions produce none.
    recommendation_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("evidence_recommendations.id", ondelete="SET NULL"), nullable=True, index=True
    )
    actor: Mapped[str] = mapped_column(String(120), nullable=False, server_default="")
    decided_at: Mapped[datetime] = _now()
    updated_at: Mapped[datetime] = _now()


class RegisterDecision(Base):
    """ "Not a finding", on a Findings register item that keeps no decision of its own.

    Most of what the register lists already has a home for the auditor's word:
    an issue has its decisions, an observation its settled state, a rulebook
    exception its disposition, a reading group its decision. A platform check
    with no issue behind it, a comparison no issue carries, an agent's finding
    and a probe have none - and an item that can be confirmed but never set
    aside is a list that only grows, which an auditor stops reading.

    Keyed by the register item's own key rather than by any table's id, because
    those items are views over results a round re-creates: a decision filed
    against a row id would be orphaned by the next round, and one filed against
    the cause is still about the same thing. Confirming such an item is not
    recorded here - it writes a finding naming the item as the check it came
    from, and the finding is the record.
    """

    __tablename__ = "register_decisions"
    __table_args__ = (UniqueConstraint("case_id", "item_key", name="uq_register_decision"),)

    id: Mapped[uuid.UUID] = _pk()
    case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("audit_cases.id", ondelete="CASCADE"), index=True)
    item_key: Mapped[str] = mapped_column(String(160), nullable=False)
    decision: Mapped[str] = mapped_column(String(32), nullable=False, server_default="NOT_A_FINDING")
    reason: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    actor: Mapped[str] = mapped_column(String(120), nullable=False, server_default="")
    decided_at: Mapped[datetime] = _now()


class TaxpayerAlias(Base):
    """A name this taxpayer is established to trade under.

    The companion to :class:`TaxpayerBankAccount`, and it exists because that
    table answers only half the ownership question. A credit described as a
    transfer from account 800008 can be checked against the accounts. A credit
    described as "TRANSFER TO ABC TRADING CO" names no account at all, so
    nothing could check it - and the deposit left the comparison against
    declared sales on the strength of the word "transfer", which is the
    taxpayer's own word about the taxpayer's own money.

    With the names, the same information flips exactly as it does for accounts:

        on the list       an evidenced exclusion, and the auditor can see why
        not on the list   a description claiming internal that nothing supports.
                          A question, not a quiet exclusion

    Held at taxpayer level for the same reason the accounts are: a trading name
    belongs to the business and the next period asks about the same names.

    Nothing here transliterates. An entity writing itself in Arabic on one
    statement and in English on the next is two rows, both established, rather
    than one romanisation this platform invented - a transliteration convention
    chosen here would be a convention imposed on every name that follows.
    """

    __tablename__ = "taxpayer_aliases"
    __table_args__ = (UniqueConstraint("taxpayer_id", "normalised", name="uq_taxpayer_alias"),)

    id: Mapped[uuid.UUID] = _pk()
    taxpayer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("taxpayers.id", ondelete="CASCADE"), index=True)
    #: The name as it was recorded, in whatever script it was written in.
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    #: The form two names are compared in. Held rather than computed on read,
    #: so the comparison is an index lookup and so a change to the normaliser
    #: is a migration somebody has to make deliberately rather than a silent
    #: change to which deposits leave the comparison.
    normalised: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    source: Mapped[AliasSource] = mapped_column(SAEnum(AliasSource, name="alias_source"), nullable=False)
    confirmed_by: Mapped[str] = mapped_column(String(120), nullable=False, server_default="")
    created_at: Mapped[datetime] = _now()


class ActivityProfileEntry(Base):
    """One distinct description of a register, and the group it was placed in.

    Rule 16's other half. The reading beside this one says which individual
    lines an auditor would have to ask about; this says what the register looks
    like, which is the thing they want first - twelve lines flagged out of four
    hundred tells nobody whether the four hundred look like a retailer or a
    contractor.

    Keyed on the wording for the reason every reading is: a register repeats
    itself, and two identical descriptions must not land in two groups.

    **Per case rather than per taxpayer**, which is the one place this departs
    from the readings. A reading answers what a phrase means, and a phrase does
    not belong to a period. A profile is a statement about what a business did
    in one, and carrying last year's grouping onto this year's register would
    report the old shape over the new file.

    No share is stored. Every figure the screen shows is summed from the rows on
    read, so a grouping and the money beside it cannot drift - and so the model,
    which is never shown an amount, cannot be the source of one.
    """

    __tablename__ = "activity_profile_entries"
    __table_args__ = (UniqueConstraint("case_id", "side", "fingerprint", name="uq_activity_profile_entry"),)

    id: Mapped[uuid.UUID] = _pk()
    case_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("audit_cases.id", ondelete="CASCADE"), index=True)
    #: SALES or PURCHASES. Text rather than an enum, like the response and
    #: sufficiency columns it sits beside: the two registers are a property of
    #: this module and a third would not need a migration to try out.
    side: Mapped[str] = mapped_column(String(16), nullable=False)
    fingerprint: Mapped[str] = mapped_column(Text, nullable=False)
    wording: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    #: What the reading called this group, in its own words. Empty where nothing
    #: could place the description, which is a slice on the screen rather than a
    #: silence - a profile that dropped what it could not read would report the
    #: shape of the half of the register it happened to understand.
    group_label: Mapped[str] = mapped_column(String(120), nullable=False, server_default="")
    reason: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    model: Mapped[str] = mapped_column(String(120), nullable=False, server_default="")
    prompt_version: Mapped[str] = mapped_column(String(32), nullable=False, server_default="")
    trace_id: Mapped[uuid.UUID | None] = mapped_column(PgUUID(as_uuid=True), nullable=True)
    created_at: Mapped[datetime] = _now()


class CheckBasis(Base):
    """Which provision founds one check, established once against a corpus version.

    Not per case and not per round. Which article founds PR-BLK-001 has the same
    answer whichever taxpayer is being audited, and establishing it per round is
    how two runs over identical evidence came to cite differently - the defect
    this table exists to end. It is established once, read back afterwards, and
    re-established only when the corpus resolves to a different version.

    **A row is written whichever way it went.** A check the regulations do not
    found gets a row saying so, with the reason, because "no provision founds
    this" is an answer an auditor needs and is not the same as nobody having
    looked. A missing row means unestablished; a row with ``verdict`` other than
    FOUNDS means established as having none.

    **The auditor's answer outranks the retrieved one.** ``overridden_*`` carries
    a judgement somebody made and signed, and where it is set it is what the
    screens print. Retrieval proposes; a person decides; and which of the two a
    reader is looking at is on the row rather than inferred.
    """

    __tablename__ = "check_bases"
    __table_args__ = (UniqueConstraint("code", "version_key", name="uq_check_basis"),)

    id: Mapped[uuid.UUID] = _pk()
    #: What the platform files the check under - a rule id, a reconciliation
    #: key, a flag code, a schedule rule number.
    code: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    #: Which family it belongs to, so a screen can ask for its own.
    surface: Mapped[str] = mapped_column(String(32), nullable=False)
    #: A digest of the corpus versions the answer was reached against. Two
    #: periods that resolve to the same versions share a basis; one that
    #: resolves differently gets its own, because the law may have changed.
    version_key: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    verdict: Mapped[str] = mapped_column(String(24), nullable=False)
    #: The whole answer, as :meth:`app.investigation.basis.Basis.as_dict` writes
    #: it: the provisions with their citation identifiers and effective dates,
    #: the requirement, the reason, the retrieval grade and what it rested on.
    detail: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    model: Mapped[str] = mapped_column(String(120), nullable=False, server_default="")
    prompt_version: Mapped[str] = mapped_column(String(32), nullable=False, server_default="")
    established_at: Mapped[datetime] = _now()

    # ------------------------------------------------- the auditor's own answer
    #: Articles the auditor established themselves, as they wrote them. Where
    #: this is set it is the basis; the retrieved one stays on the row so the
    #: two can be compared.
    overridden_articles: Mapped[list] = mapped_column(JSONB, nullable=False, server_default="[]")
    overridden_reason: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    overridden_by: Mapped[str] = mapped_column(String(120), nullable=False, server_default="")
    overridden_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
