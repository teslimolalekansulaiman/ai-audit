"""Reference data: the GASTAT catalogue, workflow statuses, the roster, the rules."""

from fastapi import APIRouter

from ..domain.gastat import ACTIVITIES, SECTIONS
from ..domain.status import STATUS_LABELS, STATUS_ORDER, TAXPAYER_SIZE_LABELS
from ..domain.team import AUDIT_MANAGERS, AUDIT_OFFICERS, AUDIT_SUPERVISORS, auto_assign
from ..rules import spec_rules  # noqa: F401 - registers every implementation
from ..rules.catalogue import catalogue
from ..schemas import (
    ActivityCatalogueOut,
    ActivityOut,
    AuditTeam,
    SectionOut,
    StatusOut,
    TaxpayerSizeOut,
    TeamRosterOut,
    ValidationRuleCatalogueOut,
    ValidationRuleGroupOut,
    ValidationRuleOut,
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


@router.get("/validation-rules", response_model=ValidationRuleCatalogueOut)
async def get_validation_rules() -> ValidationRuleCatalogueOut:
    """Every deterministic check the platform can run, by the document it reads.

    Assembled from the registries the engine executes rather than from a list
    maintained beside them, so the page cannot describe a rule the engine no
    longer runs, or miss one it gained.
    """
    return ValidationRuleCatalogueOut(
        groups=[
            ValidationRuleGroupOut(
                document_kind=group.document_kind,
                label=group.label,
                rules=[
                    ValidationRuleOut(
                        code=rule.code,
                        name=rule.name,
                        what_is_checked=rule.what_is_checked,
                        expected_condition=rule.expected_condition,
                        tolerance=rule.tolerance,
                        severity=rule.severity,
                        category=rule.category,
                        source=rule.source,
                        also_requires=list(rule.also_requires),
                        requires_all=rule.requires_all,
                    )
                    for rule in group.rules
                ],
            )
            for group in catalogue()
        ]
    )
