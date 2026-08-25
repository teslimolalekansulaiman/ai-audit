"""Reference data: the GASTAT catalogue, workflow statuses and the staff roster."""

from fastapi import APIRouter

from ..domain.gastat import ACTIVITIES, SECTIONS
from ..domain.status import STATUS_LABELS, STATUS_ORDER, TAXPAYER_SIZE_LABELS
from ..domain.team import AUDIT_MANAGERS, AUDIT_OFFICERS, AUDIT_SUPERVISORS, auto_assign
from ..schemas import (
    ActivityCatalogueOut,
    ActivityOut,
    AuditTeam,
    SectionOut,
    StatusOut,
    TaxpayerSizeOut,
    TeamRosterOut,
)

router = APIRouter(tags=["reference"])


@router.get("/activities", response_model=ActivityCatalogueOut)
async def get_activities() -> ActivityCatalogueOut:
    """GASTAT (ISIC Rev. 4) sections and divisions."""
    return ActivityCatalogueOut(
        sections=[SectionOut(code=code, label=label) for code, label in SECTIONS.items()],
        activities=[
            ActivityOut(
                code=activity.code,
                label=activity.label,
                section=activity.section,
                section_label=activity.section_label,
            )
            for activity in ACTIVITIES
        ],
    )


@router.get("/statuses", response_model=list[StatusOut])
async def get_statuses() -> list[StatusOut]:
    """Workflow statuses in order, with their display labels."""
    return [
        StatusOut(value=status, label=STATUS_LABELS[status], step=index + 1)
        for index, status in enumerate(STATUS_ORDER)
    ]


@router.get("/taxpayer-sizes", response_model=list[TaxpayerSizeOut])
async def get_taxpayer_sizes() -> list[TaxpayerSizeOut]:
    """Enterprise size classifications offered when registering a taxpayer."""
    return [TaxpayerSizeOut(value=size, label=label) for size, label in TAXPAYER_SIZE_LABELS.items()]


@router.get("/team/roster", response_model=TeamRosterOut)
async def get_team_roster() -> TeamRosterOut:
    return TeamRosterOut(
        managers=list(AUDIT_MANAGERS),
        supervisors=list(AUDIT_SUPERVISORS),
        officers=list(AUDIT_OFFICERS),
    )


@router.get("/team/auto-assign", response_model=AuditTeam)
async def get_auto_assigned_team() -> AuditTeam:
    """Suggests an audit team for a new case."""
    return AuditTeam(**auto_assign())
