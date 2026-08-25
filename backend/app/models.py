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
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy import (
    Enum as SAEnum,
)
from sqlalchemy.dialects.postgresql import UUID as PgUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base
from .domain.status import CaseStatus, PlaceOfAudit, TaxpayerSize, TaxType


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
