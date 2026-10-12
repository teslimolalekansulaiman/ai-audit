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
        residual, position = _settled(bridge)
        record = Reconciliation(
            round_id=round_.id,
            kind=result.kind,
            status=result.status,
            blocked_by=result.blocked.says if result.blocked else None,
            blocker=result.blocked.blocker.value if result.blocked else None,
            note=" ".join(note for note in result.notes if note) or None,
            label=result.spec.title[:160],
            declared=bridge.declared if bridge else None,
            reconstructed=bridge.reconstructed if bridge else None,
            explained=bridge.explained if bridge else 0,
            unexplained=residual,
            declared_source=bridge.declared_source if bridge else "",
            reconstructed_source=bridge.reconstructed_source if bridge else "",
            references=list(bridge.references) if bridge else [],
            sides=list((bridge.sides if bridge else None) or result.spec.sides or ()),
            rested_on=[took.to_json() for took in result.rested_on],
            located=_located(bridge),
            position=position,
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


def _settled(bridge) -> tuple[object, dict]:
    """The residual a comparison can stand behind, and the band it sits in.

    Where some of a side could not be placed, the residual is a band and only
    one end of it is established: the one that leaves the unplaced value out
    of the comparison. On a statement whose credit side is mostly a claimed
    transfer nobody has established, the other end counts that claim as
    customer receipts - and stored as *the* difference it read as hundreds of
    millions undeclared, which is a conclusion about money whose nature is the
    open question. So the end nearer nothing is stored as the residual, and
    the band and the value that widens it travel beside it, named.
    """
    if bridge is None:
        return None, {}
    position = dict(bridge.position)
    ends = bridge.band
    if ends is None:
        return bridge.unexplained, position
    nearer, wider = sorted(ends, key=abs)
    position["band"] = {
        "established": str(nearer) if bridge.concludes else "",
        "widest": str(wider),
        "nearest": str(nearer),
        "unplaced": str(bridge.uncertain),
    }
    # A band that straddles nothing has no established difference at all: one
    # end says one document exceeds the other and the other end says the
    # reverse. Storing either as the residual put a figure in red under a
    # comparison held for want of the very lines that decide its sign.
    return (nearer if bridge.concludes else None), position


def _located(bridge) -> dict:
    """A partition in the shape the screen and the breakdown read it.

    Written only where the alignment placed enough of the population to be read.
    A partition that keyed a handful of rows and found a difference on one of
    them has found something about those rows and nothing about the comparison,
    and storing it beside a residual it cannot account for would read as an
    answer to a question it never reached.
    """
    found = getattr(bridge, "partition", None) if bridge is not None else None
    if found is None or not found.speaks:
        return {}
    return {
        "key": found.key_label,
        "located": str(found.located),
        "unaligned": str(found.unaligned),
        "placed": found.placed,
        "unplaced": found.unplaced,
        "groups": [
            {
                "key": group.key,
                "declared": str(group.left),
                "reconstructed": str(group.right),
                "difference": str(group.difference),
                "declared_rows": group.left_rows,
                "reconstructed_rows": group.right_rows,
            }
            for group in found.disagreeing
        ],
        "only_declared": [
            {"key": g.key, "amount": str(g.left), "rows": g.left_rows} for g in found.only_left
        ],
        "only_reconstructed": [
            {"key": g.key, "amount": str(g.right), "rows": g.right_rows} for g in found.only_right
        ],
    }
