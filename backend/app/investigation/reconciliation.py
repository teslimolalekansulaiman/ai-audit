"""Running the reconciliation catalogue for a round, and storing what it found.

Every comparison in the catalogue is attempted and every one of them is stored,
including the ones that could not be drawn. That is deliberate and it is the
change from how this worked before: a round that stored only the bridges with
figures could not tell an auditor that one more upload would buy them three more
comparisons, and on a thin case that is the most useful thing there is to say.

What is stored is the conclusion, not only the two numbers. A residual means
opposite things depending on whether the two sides measure the same supplies,
so the status carries that distinction and ``blocked_by`` carries what is in the
way when nothing ran.
"""

from sqlalchemy.ext.asyncio import AsyncSession

from ..rules import recon_bridges  # noqa: F401 - imported to register the builders
from ..rules.recon_runner import Result, run
from ..rules.registry import RuleContext
from .enums import ClassifiedBy, ReconciliationStatus
from .models import InvestigationRound, Reconciliation, ReconciliationItem


def build_bridges(ctx: RuleContext) -> list[Result]:
    """Every reconciliation the catalogue declares, against this case."""
    return run(ctx)


async def persist_bridges(session: AsyncSession, round_: InvestigationRound, results: list[Result]) -> int:
    """Stores each result and its explanation lines.

    Only structural differences the engine can prove are written as explained.
    Everything else stays unexplained until an auditor classifies it.

    A result that never ran is stored too, with its status and the reason.
    Storing only what ran would make the round's own record of itself less
    informative than the screen built from it, and a round has to be able to
    say afterwards what it could not do.
    """
    stored = 0
    for result in results:
        bridge = result.bridge
        record = Reconciliation(
            round_id=round_.id,
            kind=result.kind,
            status=result.status,
            blocked_by=result.blocked.says if result.blocked else None,
            label=result.spec.title[:160],
            declared=bridge.declared if bridge else None,
            reconstructed=bridge.reconstructed if bridge else None,
            explained=bridge.explained if bridge else 0,
            unexplained=bridge.unexplained if bridge else None,
            declared_source=bridge.declared_source if bridge else "",
            reconstructed_source=bridge.reconstructed_source if bridge else "",
            references=list(bridge.references) if bridge else [],
            rested_on=[took.to_json() for took in result.rested_on],
        )
        session.add(record)
        await session.flush()
        if bridge is not None:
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
        if result.status is not ReconciliationStatus.NOT_RUN:
            stored += 1
    return stored
