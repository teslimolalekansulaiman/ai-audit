"""Persisting the reconciliation bridges a round produced."""

from sqlalchemy.ext.asyncio import AsyncSession

from ..rules.reconciliation import BRIDGE_BUILDERS, Bridge
from ..rules.registry import RuleContext
from .enums import ClassifiedBy
from .models import InvestigationRound, Reconciliation, ReconciliationItem


def build_bridges(ctx: RuleContext) -> list[Bridge]:
    return [bridge for builder in BRIDGE_BUILDERS if (bridge := builder(ctx)) is not None]


async def persist_bridges(session: AsyncSession, round_: InvestigationRound, bridges: list[Bridge]) -> int:
    """Stores each bridge and its explanation lines.

    Only structural differences the engine can prove are written as explained.
    Everything else stays unexplained until an auditor classifies it.
    """
    stored = 0
    for bridge in bridges:
        if bridge.declared is None and bridge.reconstructed is None:
            continue
        record = Reconciliation(
            round_id=round_.id,
            kind=bridge.kind,
            label=bridge.label,
            declared=bridge.declared,
            reconstructed=bridge.reconstructed,
            explained=bridge.explained,
            unexplained=bridge.unexplained,
            declared_source=bridge.declared_source,
            reconstructed_source=bridge.reconstructed_source,
        )
        session.add(record)
        await session.flush()
        for item in bridge.items:
            session.add(
                ReconciliationItem(
                    reconciliation_id=record.id,
                    category=item.category,
                    label=item.label,
                    amount=item.amount,
                    classified_by=ClassifiedBy.SYSTEM_PROPOSED,
                    source=item.source,
                )
            )
        stored += 1
    return stored
