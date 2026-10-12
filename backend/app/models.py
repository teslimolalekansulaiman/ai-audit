"""SQLAlchemy ORM models.

The KSA identifier rules are mirrored as CHECK constraints so a malformed TIN
or VAT number cannot enter the database even if it bypasses the API layer.
"""

import uuid
from datetime import date, datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy import (
    Enum as SAEnum,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.dialects.postgresql import UUID as PgUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base
from .domain.documents import DocumentKind, DocumentPack, ValidationStatus
from .domain.status import AssessmentKind, CaseStatus, PlaceOfAudit, TaxpayerSize, TaxType


def _uuid_pk() -> Mapped[uuid.UUID]:
    return mapped_column(PgUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)


class Taxpayer(Base):
    __tablename__ = "taxpayers"
    __table_args__ = (
        CheckConstraint("tin ~ '^3[0-9]{9}$'", name="ck_taxpayers_tin_format"),
        CheckConstraint("vat_number ~ '^3[0-9]{12}03$'", name="ck_taxpayers_vat_format"),
        CheckConstraint("left(vat_number, 10) = tin", name="ck_taxpayers_vat_matches_tin"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    tin: Mapped[str] = mapped_column(String(10), nullable=False, unique=True, index=True)
    vat_number: Mapped[str] = mapped_column(String(15), nullable=False, unique=True, index=True)
    contact_phone: Mapped[str] = mapped_column(String(32), nullable=False)
    contact_address: Mapped[str] = mapped_column(Text, nullable=False)
    email: Mapped[str] = mapped_column(String(255), nullable=False)
    size: Mapped[TaxpayerSize] = mapped_column(
        SAEnum(TaxpayerSize, name="taxpayer_size", native_enum=True),
        nullable=False,
        default=TaxpayerSize.SMALL,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    activities: Mapped[list["TaxpayerActivity"]] = relationship(
        back_populates="taxpayer",
        cascade="all, delete-orphan",
        order_by="TaxpayerActivity.position",
        lazy="selectin",
    )
    cases: Mapped[list["AuditCase"]] = relationship(back_populates="taxpayer")

    @property
    def activity_codes(self) -> list[str]:
        return [activity.activity_code for activity in self.activities]


class TaxpayerActivity(Base):
    """A GASTAT (ISIC Rev. 4) division registered against a taxpayer.

    ``position`` preserves the order the activities were entered in, so the
    first one can be shown as the taxpayer's primary sector.
    """

    __tablename__ = "taxpayer_activities"
    __table_args__ = (
        UniqueConstraint("taxpayer_id", "activity_code", name="uq_taxpayer_activity"),
        CheckConstraint("activity_code ~ '^[0-9]{2}$'", name="ck_activity_code_format"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    taxpayer_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("taxpayers.id", ondelete="CASCADE"), nullable=False, index=True
    )
    activity_code: Mapped[str] = mapped_column(String(2), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    taxpayer: Mapped[Taxpayer] = relationship(back_populates="activities")


class AuditCase(Base):
    __tablename__ = "audit_cases"
    __table_args__ = (
        CheckConstraint("case_number ~ '^VAT-[0-9]{4}-[0-9]{5}$'", name="ck_case_number_format"),
        CheckConstraint("tax_period_to >= tax_period_from", name="ck_case_tax_period_order"),
        CheckConstraint(
            "audited_before OR length(trim(previous_findings)) = 0",
            name="ck_case_findings_require_prior_audit",
        ),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    case_number: Mapped[str] = mapped_column(String(20), nullable=False, unique=True, index=True)
    taxpayer_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("taxpayers.id", ondelete="RESTRICT"), nullable=False, index=True
    )

    status: Mapped[CaseStatus] = mapped_column(
        SAEnum(CaseStatus, name="case_status", native_enum=True),
        nullable=False,
        default=CaseStatus.CASE_OPENED,
        index=True,
    )

    #: Date the case was opened, and the moment its status last changed.
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    last_status_update_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    audited_before: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    previous_findings: Mapped[str] = mapped_column(Text, nullable=False, default="")
    creation_reason: Mapped[str] = mapped_column(Text, nullable=False)

    tax_period_from: Mapped[date] = mapped_column(Date, nullable=False)
    tax_period_to: Mapped[date] = mapped_column(Date, nullable=False)

    tax_type: Mapped[TaxType] = mapped_column(
        SAEnum(TaxType, name="tax_type", native_enum=True), nullable=False, default=TaxType.VAT
    )
    place_of_audit: Mapped[PlaceOfAudit] = mapped_column(
        SAEnum(PlaceOfAudit, name="place_of_audit", native_enum=True),
        nullable=False,
        default=PlaceOfAudit.DESK_AUDIT,
    )

    audit_manager: Mapped[str] = mapped_column(String(120), nullable=False)
    audit_supervisor: Mapped[str] = mapped_column(String(120), nullable=False)
    audit_officer: Mapped[str] = mapped_column(String(120), nullable=False)

    taxpayer: Mapped[Taxpayer] = relationship(back_populates="cases", lazy="selectin")
    status_events: Mapped[list["CaseStatusEvent"]] = relationship(
        back_populates="case",
        cascade="all, delete-orphan",
        order_by="CaseStatusEvent.changed_at",
    )


class CaseStatusEvent(Base):
    """Append-only audit trail of status transitions.

    ``AuditCase.last_status_update_at`` is a denormalised copy of the newest
    event's timestamp, kept so the case list can be sorted without a join.
    """

    __tablename__ = "case_status_events"

    id: Mapped[uuid.UUID] = _uuid_pk()
    case_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("audit_cases.id", ondelete="CASCADE"), nullable=False, index=True
    )
    from_status: Mapped[CaseStatus | None] = mapped_column(
        SAEnum(CaseStatus, name="case_status", native_enum=True, create_type=False), nullable=True
    )
    to_status: Mapped[CaseStatus] = mapped_column(
        SAEnum(CaseStatus, name="case_status", native_enum=True, create_type=False), nullable=False
    )
    changed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")

    case: Mapped[AuditCase] = relationship(back_populates="status_events")


class LLMTraceRecord(Base):
    """Durable record of one model call.

    Written in its own transaction so the trace survives even when the business
    request that triggered it rolls back - an audit trail that disappears with
    the failure it should explain is no audit trail.

    The case is referenced by its case number rather than a foreign key, for the
    same reason: the trace must be writable before, or independently of, the row
    it relates to.

    Carries no API keys, prompt bodies or taxpayer content by construction.
    """

    __tablename__ = "llm_traces"

    id: Mapped[uuid.UUID] = _uuid_pk()

    #: What the application asked for, and what actually served it.
    role: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    target: Mapped[str] = mapped_column(String(32), nullable=False)
    adapter: Mapped[str] = mapped_column(String(64), nullable=False)
    model: Mapped[str] = mapped_column(String(128), nullable=False)
    model_version: Mapped[str | None] = mapped_column(String(128), nullable=True)

    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), index=True
    )
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    #: Business provenance.
    agent: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    case_reference: Mapped[str | None] = mapped_column(String(20), nullable=True, index=True)
    prompt_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    retrieval_sources: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False, default=list)

    #: Cost and outcome.
    input_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    output_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    total_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    fallback_used: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    #: Why the model stopped, and how much it wrote. Together they separate the
    #: faults that "the model did not answer in the shape asked for" collapses
    #: into one: "length" with nothing written is a budget spent reasoning,
    #: "stop" with something written is a model answering in another shape, and
    #: the two are fixed in opposite directions.
    finish_reason: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    response_chars: Mapped[int | None] = mapped_column(Integer, nullable=True)
    omitted_parameters: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False, default=list)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)


class CaseAssessment(Base):
    """AI-produced assessment attached to a case.

    Provenance is stored alongside the content, not looked up later: a finding
    has to state which model produced it, under which prompt version, on which
    platform. That record must stay correct even after the configuration moves
    on to a different model.
    """

    __tablename__ = "case_assessments"

    id: Mapped[uuid.UUID] = _uuid_pk()
    case_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("audit_cases.id", ondelete="CASCADE"), nullable=False, index=True
    )
    kind: Mapped[AssessmentKind] = mapped_column(
        SAEnum(AssessmentKind, name="assessment_kind", native_enum=True), nullable=False
    )
    content: Mapped[str] = mapped_column(Text, nullable=False)

    #: Provenance, captured at the moment of generation.
    model_role: Mapped[str] = mapped_column(String(64), nullable=False)
    target: Mapped[str] = mapped_column(String(32), nullable=False)
    adapter: Mapped[str] = mapped_column(String(64), nullable=False)
    model: Mapped[str] = mapped_column(String(128), nullable=False)
    prompt_version: Mapped[str] = mapped_column(String(32), nullable=False)
    #: Set when the corresponding trace was persisted; traces are written
    #: independently, so this is advisory rather than a foreign key.
    trace_id: Mapped[uuid.UUID | None] = mapped_column(PgUUID(as_uuid=True), nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    case: Mapped[AuditCase] = relationship()


class CaseDocument(Base):
    """An Excel workbook attached to a case by the auditor.

    Bytes are kept in the database so evidence travels with the case and needs
    no separate object store for the PoC. The checksum makes attaching the same
    workbook twice to one case an explicit conflict rather than a silent
    duplicate in the evidence trail.
    """

    __tablename__ = "case_documents"
    __table_args__ = (
        # Identical bytes cannot be on the case twice *in the same direction*,
        # among documents that are still live.
        #
        # It used to be one constraint over the whole case, which made two
        # ordinary things impossible. A blank schedule the auditor sent to the
        # taxpayer and the same workbook coming back are one file by checksum
        # and two completely different facts, and the second was refused as a
        # duplicate of the first. And a document superseded by a re-upload went
        # on blocking its own bytes for ever, so attaching a corrected file and
        # then restoring the original could not be done.
        #
        # Partial indexes rather than columns in the key: OUTBOUND against
        # everything else is the distinction that matters, and adding `pack` to
        # the key would instead permit the same evidence in two inbound packs.
        Index(
            "uq_case_document_live_inbound",
            "case_id",
            "sha256",
            unique=True,
            postgresql_where=text("superseded_by IS NULL AND pack <> 'OUTBOUND'"),
        ),
        Index(
            "uq_case_document_live_outbound",
            "case_id",
            "sha256",
            unique=True,
            postgresql_where=text("superseded_by IS NULL AND pack = 'OUTBOUND'"),
        ),
        CheckConstraint("size_bytes > 0", name="ck_case_document_size"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    case_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("audit_cases.id", ondelete="CASCADE"), nullable=False, index=True
    )

    #: What this document is. Drives which slot it fills and which rules it enables.
    document_kind: Mapped[DocumentKind] = mapped_column(
        SAEnum(DocumentKind, name="document_kind"), nullable=False, default=DocumentKind.OTHER, index=True
    )
    pack: Mapped[DocumentPack] = mapped_column(
        SAEnum(DocumentPack, name="document_pack"),
        nullable=False,
        default=DocumentPack.ADDITIONAL,
        index=True,
    )
    validation_status: Mapped[ValidationStatus] = mapped_column(
        SAEnum(ValidationStatus, name="document_validation_status"),
        nullable=False,
        default=ValidationStatus.UPLOADED,
    )
    #: Set when this document is superseded by a re-upload of the same slot.
    superseded_by: Mapped[uuid.UUID | None] = mapped_column(PgUUID(as_uuid=True), nullable=True)

    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    content_type: Mapped[str] = mapped_column(String(128), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)

    #: Extracted on upload so the attachment list is informative.
    sheet_names: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False, default=list)
    #: The header row of each sheet, by sheet name, read once when the workbook
    #: was attached. {sheet_name: [header, ...]}.
    #:
    #: Cached because it cannot change. The completeness comparison needs the
    #: columns of every blank schedule that ever went out, and computing that on
    #: demand meant opening and parsing every outbound workbook on the case each
    #: time the screen was opened. Received sheets were already spared this by
    #: the mapping stored on PackSheet; the templates never were, because no
    #: round parses a blank file.
    #:
    #: Empty is a real state and is not a cache miss: a workbook attached before
    #: this column existed, or one whose header row could not be found, both read
    #: as absent and fall back to reading the file.
    sheet_headers: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default="{}", default=dict)
    total_rows: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    data: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    uploaded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    case: Mapped[AuditCase] = relationship()


class ModelProfileChoice(Base):
    """Which set of models this deployment is answering on, and who said so.

    Append-only: the latest row is the choice, and the ones before it are how it
    got there. An UPDATE would make the current state cheap to read and the
    history impossible to reconstruct, which is the wrong trade here - a finding
    raised by a model served next to the platform is a different claim from the
    same finding raised by a hosted one, and the only way to tell afterwards
    which was running is to have written down when it changed.

    Holds a name and nothing else. What the name means lives in the deployment's
    own configuration, so this table can never be the place a model, an endpoint
    or a credential is set from - a row that could do that would be a
    configuration anything able to write to the database could change.

    No row is a real state and not a missing one: it means the deployment's own
    configuration, which is what a fresh database, a restored one and a new
    environment all start from.
    """

    __tablename__ = "model_profile_choices"

    id: Mapped[uuid.UUID] = _uuid_pk()

    #: A name the deployment's LLM_PROFILES offers. Not validated here: the
    #: profiles a deployment offers change with the deployment, and a row that
    #: named one it no longer offers is a fact about the past rather than a
    #: broken constraint.
    profile: Mapped[str] = mapped_column(String(128), nullable=False)
    chosen_by: Mapped[str] = mapped_column(String(320), nullable=False)
    chosen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), index=True
    )
