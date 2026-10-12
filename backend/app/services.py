"""Business logic for audit cases, sitting between the routers and the ORM."""

from datetime import UTC, datetime, time

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from .domain import team
from .domain.case_number import next_case_number
from .domain.ksa import normalise_digits
from .domain.status import STATUS_LABELS, STATUS_ORDER, TAXPAYER_SIZE_LABELS, CaseStatus
from .investigation.schemas import ResponseClockOut
from .models import AuditCase, CaseStatusEvent, Taxpayer, TaxpayerActivity
from .schemas import AuditCaseCreate, AuditCaseOut, AuditTeam, TaxpayerIn, TaxpayerOut


class ConflictError(Exception):
    """Raised when a request collides with existing state (duplicate ID, no-op move)."""


def days_since(moment: datetime) -> int:
    """Whole days between ``moment`` and today, floored at zero."""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return max(0, (datetime.now(UTC).date() - moment.astimezone(UTC).date()).days)


def serialize_case(case: AuditCase, response: ResponseClockOut | None = None) -> AuditCaseOut:
    """Builds the API representation, including server-computed fields.

    ``response`` is passed in rather than looked up, because the caseload needs
    every case's clock at once and a lookup here would make one screen fifty
    round trips. A caller with nothing to pass leaves it out and the case
    reports no response state, which is the honest answer for a case nobody has
    written to - not a reassuring one.
    """
    return AuditCaseOut(
        id=case.id,
        case_number=case.case_number,
        taxpayer=TaxpayerOut(
            id=case.taxpayer.id,
            name=case.taxpayer.name,
            contact_phone=case.taxpayer.contact_phone,
            contact_address=case.taxpayer.contact_address,
            activity_codes=case.taxpayer.activity_codes,
            tin=case.taxpayer.tin,
            vat_number=case.taxpayer.vat_number,
            email=case.taxpayer.email,
            size=case.taxpayer.size,
            size_label=TAXPAYER_SIZE_LABELS[case.taxpayer.size],
        ),
        status=case.status,
        status_label=STATUS_LABELS[case.status],
        created_at=case.created_at,
        last_status_update_at=case.last_status_update_at,
        days_since_status_update=days_since(case.last_status_update_at),
        response=response,
        audited_before=case.audited_before,
        previous_findings=case.previous_findings,
        creation_reason=case.creation_reason,
        tax_period_from=case.tax_period_from,
        tax_period_to=case.tax_period_to,
        tax_type=case.tax_type,
        place_of_audit=case.place_of_audit,
        team=AuditTeam(
            manager=case.audit_manager,
            supervisor=case.audit_supervisor,
            officer=case.audit_officer,
        ),
    )


async def list_cases(
    session: AsyncSession,
    *,
    status: CaseStatus | None = None,
    search: str | None = None,
    officer: str | None = None,
) -> list[AuditCase]:
    """Cases ordered by staleness, so the ones needing attention surface first."""
    query = select(AuditCase).join(Taxpayer).order_by(AuditCase.last_status_update_at.asc())

    if status is not None:
        query = query.where(AuditCase.status == status)

    # An officer sees their own caseload. Until real identities arrive this is a
    # name the caller states rather than one the server knows, which is a filter
    # and must not be mistaken for access control.
    if officer and officer.strip():
        query = query.where(AuditCase.audit_officer == officer.strip())

    if search and search.strip():
        term = f"%{search.strip()}%"
        conditions = [
            Taxpayer.name.ilike(term),
            AuditCase.case_number.ilike(term),
        ]
        digits = normalise_digits(search)
        if digits:
            conditions.append(Taxpayer.tin.like(f"%{digits}%"))
            conditions.append(Taxpayer.vat_number.like(f"%{digits}%"))
        query = query.where(or_(*conditions))

    result = await session.execute(query)
    return list(result.scalars().unique())


async def get_case(session: AsyncSession, case_id) -> AuditCase | None:
    return await session.get(AuditCase, case_id)


async def allocate_case_number(session: AsyncSession, year: int | None = None) -> str:
    """Next unused case number for the year, derived from what is already stored."""
    year = year or datetime.now(UTC).year
    result = await session.execute(
        select(AuditCase.case_number).where(AuditCase.case_number.like(f"VAT-{year}-%"))
    )
    return next_case_number(result.scalars().all(), year)


async def _upsert_taxpayer(session: AsyncSession, payload: TaxpayerIn) -> Taxpayer:
    """Reuses the taxpayer registered under this TIN, refreshing their details.

    A taxpayer can be audited repeatedly, so the TIN - not the case - owns identity.
    """
    existing = await session.scalar(select(Taxpayer).where(Taxpayer.tin == payload.tin))

    if existing is None:
        clash = await session.scalar(select(Taxpayer).where(Taxpayer.vat_number == payload.vat_number))
        if clash is not None:
            raise ConflictError(f"VAT number {payload.vat_number} is already registered to TIN {clash.tin}.")
        taxpayer = Taxpayer(
            name=payload.name.strip(),
            tin=payload.tin,
            vat_number=payload.vat_number,
            contact_phone=payload.contact_phone,
            contact_address=payload.contact_address.strip(),
            email=str(payload.email),
            size=payload.size,
        )
        session.add(taxpayer)
    else:
        taxpayer = existing
        taxpayer.name = payload.name.strip()
        taxpayer.vat_number = payload.vat_number
        taxpayer.contact_phone = payload.contact_phone
        taxpayer.contact_address = payload.contact_address.strip()
        taxpayer.email = str(payload.email)
        taxpayer.size = payload.size
        # Flush the removals before re-inserting: within one flush SQLAlchemy can
        # order the INSERTs ahead of the DELETEs and trip uq_taxpayer_activity.
        taxpayer.activities.clear()
        await session.flush()

    if not payload.activity_codes:
        # The sector is optional, and a taxpayer registered without one still
        # needs the collection initialised: left untouched it stays unloaded,
        # and reading it while serialising the response would lazy-load from
        # outside the session's greenlet.
        taxpayer.activities = []

    for position, code in enumerate(payload.activity_codes):
        taxpayer.activities.append(TaxpayerActivity(activity_code=code, position=position))

    await session.flush()
    return taxpayer


async def create_case(session: AsyncSession, payload: AuditCaseCreate) -> AuditCase:
    """Registers the taxpayer, opens the case and records the opening event."""
    # When the case was opened, which is not always when somebody typed it in.
    # Midnight on the day given, because a day is what was given: inventing an
    # hour would be inventing precision the auditor did not supply.
    opened = (
        datetime.now(UTC)
        if payload.created_on is None
        else datetime.combine(payload.created_on, time.min, tzinfo=UTC)
    )
    # Numbered for the year it was opened in, not the year it was typed in. A
    # case opened in December and registered in January is a December case, and
    # VAT-2026-00001 sitting above a 2025 opening date is the first thing
    # anybody reading the caseload would query.
    case_number = payload.case_number or await allocate_case_number(session, opened.year)

    duplicate = await session.scalar(select(AuditCase.id).where(AuditCase.case_number == case_number))
    if duplicate is not None:
        raise ConflictError(f"Audit case ID {case_number} is already in use.")

    taxpayer = await _upsert_taxpayer(session, payload.taxpayer)

    # Segregation of caseload, checked before the case exists rather than
    # reported on a screen afterwards. An officer who works small and medium
    # taxpayers does not take a large one, and the reverse; a case opened
    # against the wrong officer is one somebody has to unpick later.
    if not team.may_audit(payload.team.officer, taxpayer.size):
        officer = team.find(payload.team.officer)
        allowed = team.CASELOAD_LABELS[officer.caseload] if officer and officer.caseload else ""
        raise ConflictError(
            f"{payload.team.officer} works {allowed.lower()} and cannot be assigned "
            f"a {TAXPAYER_SIZE_LABELS[taxpayer.size].lower()} taxpayer. "
            f"An auditor holds one segment or the other, never both."
        )

    now = opened

    case = AuditCase(
        case_number=case_number,
        # The object, not just its id: serialising the response reads
        # case.taxpayer, and an id alone leaves that relationship unloaded for
        # the session to fetch mid-response.
        taxpayer=taxpayer,
        status=CaseStatus.CASE_OPENED,
        created_at=now,
        last_status_update_at=now,
        audited_before=payload.audited_before,
        previous_findings=payload.previous_findings.strip(),
        creation_reason=payload.creation_reason.strip(),
        tax_period_from=payload.tax_period_from,
        tax_period_to=payload.tax_period_to,
        audit_manager=payload.team.manager,
        audit_supervisor=payload.team.supervisor,
        audit_officer=payload.team.officer,
    )
    session.add(case)
    await session.flush()

    session.add(
        CaseStatusEvent(
            case_id=case.id,
            from_status=None,
            to_status=CaseStatus.CASE_OPENED,
            changed_at=now,
            note="Case opened.",
        )
    )
    await session.flush()
    return case


async def set_activities(
    session: AsyncSession, case: AuditCase, codes: list[str], *, actor: str
) -> AuditCase:
    """Records what the taxpayer is registered to do, after the case was opened.

    The taxpayer's record, not the case's: a registration is one fact about one
    business, and every case on it reads the same activities. It is written on
    this case's history because this case is where it changed, and a reading
    confirmed before the change was asked of a different trade - which is
    something a reviewer of the readings needs to be able to see.
    """
    taxpayer = case.taxpayer
    before = list(taxpayer.activity_codes)
    if before == codes:
        return case

    # Removals flushed before the inserts, for the reason _upsert_taxpayer gives.
    taxpayer.activities.clear()
    await session.flush()
    for position, code in enumerate(codes):
        taxpayer.activities.append(TaxpayerActivity(activity_code=code, position=position))
    await session.flush()

    from .investigation.enums import EventType
    from .investigation.service import record_event

    await record_event(
        session,
        case_id=case.id,
        event_type=EventType.ACTIVITY_RECORDED,
        title="Business activity recorded" if codes else "Business activity cleared",
        detail={"activities": ", ".join(codes) or "none", "before": ", ".join(before) or "none"},
        actor=actor,
    )
    return case


async def update_status(
    session: AsyncSession, case: AuditCase, new_status: CaseStatus, note: str = ""
) -> AuditCase:
    """Moves the case to a new status and appends the transition to its trail."""
    if case.status == new_status:
        raise ConflictError(f"Case is already at status {STATUS_LABELS[new_status]}.")

    now = datetime.now(UTC)
    session.add(
        CaseStatusEvent(
            case_id=case.id,
            from_status=case.status,
            to_status=new_status,
            changed_at=now,
            note=note.strip(),
        )
    )
    case.status = new_status
    case.last_status_update_at = now
    await session.flush()
    return case


#: Points in the investigation that move the case's own workflow forward. The
#: case status stays the coarse six-stage workflow; the investigation drives it
#: rather than duplicating it.
INVESTIGATION_MILESTONES: dict[str, tuple[CaseStatus, str]] = {
    "PLANNING_COMPLETED": (
        CaseStatus.INITIAL_ASSESSMENT,
        "Planning performed: the return assessed and the evidence it calls for proposed.",
    ),
    "REQUEST_SENT": (
        CaseStatus.AUDITOR_REQUESTED_DOCUMENTS,
        "Information request sent to the taxpayer.",
    ),
    "EVIDENCE_RECEIVED": (
        CaseStatus.DOCUMENTS_RECEIVED_ANALYSIS,
        "Taxpayer documents received; completeness under review.",
    ),
    "ROUND_COMPLETED": (
        CaseStatus.TECHNICAL_ASSESSMENT,
        "Technical investigation performed.",
    ),
    "OUTCOME_FINALIZED": (
        CaseStatus.AUDIT_REPORT_CREATION,
        "Investigation finalized; audit report preparation begun.",
    ),
}


async def advance_status(session: AsyncSession, case: AuditCase, milestone: str) -> AuditCase:
    """Moves the case forward when the investigation reaches a milestone.

    Only ever forward: an audit that has reached technical assessment does not
    fall back to "documents requested" because a further request went out. The
    auditor can still set any status by hand.
    """
    target = INVESTIGATION_MILESTONES.get(milestone)
    if target is None:
        return case
    status, note = target
    order = list(CaseStatus)
    if order.index(case.status) >= order.index(status):
        return case
    return await update_status(session, case, status, note)


async def advance_status_for_report(session: AsyncSession, case: AuditCase) -> AuditCase:
    return await advance_status(session, case, "OUTCOME_FINALIZED")


async def case_counts_by_status(session: AsyncSession) -> dict[str, int]:
    """Case totals per status, with every status present even when empty."""
    result = await session.execute(
        select(AuditCase.status, func.count(AuditCase.id)).group_by(AuditCase.status)
    )
    counts = {status.value: 0 for status in STATUS_ORDER}
    for status, total in result.all():
        counts[status.value] = total
    return counts
