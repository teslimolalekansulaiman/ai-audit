"""Planning, then two rounds: which one a run is, decided in one place.

A case's first run used to be Round 1 whatever the case held. With only the
return on the case there is almost nothing a check can read, so the run's real
output is the evidence to ask for - and spending the first of the two taxpayer
rounds on asking for the registers left whatever the taxpayer then sent one
round of testing and no re-test.

So a run made before the case holds anything a check can test line by line is
the planning stage. It runs every check the documents on the case support,
assesses what the return declares and proposes the evidence each population
needs - and it is not one of the two rounds. It is recorded as round 0, below
the first rather than beside it, so Round 1 and Round 2 keep their numbers and
every rule reading "the round before this one" reads planning as what came
before the first.

Run again, planning replaces itself: it is a working view of what to ask for,
not the record of a test, and two plans side by side would be two answers to
one question. The first run once the case holds a transaction-level document
is Round 1, and from then on the two rounds run as they always have.

Decided here and nowhere else, because three places need the answer before the
run happens - the round itself, the button that starts it, and the relationship
cards that must not promise a round that will never come.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from .enums import DatasetKind, ParseStatus
from .models import Dataset, InvestigationRound

#: The rounds this platform implements. Round 1 assesses what is held and plans
#: the evidence to request; Round 2 assesses the response and re-tests the same
#: issues with it. Neither is a repeat of the other, and there is no third.
#: Planning is not counted: it asks for the documents a test needs, and tests
#: nothing the taxpayer was asked about.
MAX_ROUNDS = 2

#: The planning stage's round number.
PLANNING_ROUND = 0

#: Documents that state totals rather than transactions. A case holding only
#: these has nothing a check can test line by line, so its run is planning.
SUMMARY_KINDS: frozenset[DatasetKind] = frozenset({DatasetKind.VAT_RETURN, DatasetKind.TRIAL_BALANCE})


#: What the questions panel says when planning raised nothing for the
#: investigation to explain - which on a case holding only the return is the
#: ordinary result, not a clean bill.
NOTHING_IN_PLANNING = (
    "Nothing measured on the documents on the case fell outside its expected band. On a case "
    "holding only the return that is the ordinary result of planning, not a clean bill: the "
    "registers give the investigation something to read, and the evidence the return calls for "
    "is in the plan."
)


def round_label(number: int | None) -> str:
    """``Planning`` or ``Round n``, and nothing for no round at all."""
    if number is None:
        return ""
    return "Planning" if number == PLANNING_ROUND else f"Round {number}"


def in_round(number: int | None) -> str:
    """``in planning`` or ``in round n``, for the middle of a sentence."""
    if number is None:
        return ""
    return "in planning" if number == PLANNING_ROUND else f"in round {number}"


@dataclass(frozen=True, slots=True)
class NextRun:
    """What a run started now would be."""

    round_number: int
    planning: bool
    #: Numbered rounds already run.
    ran: int
    #: Why it is the one it is, in the auditor's terms.
    reason: str
    #: Set where no run may start, saying why.
    refused: str = ""

    @property
    def label(self) -> str:
        return round_label(self.round_number)

    @property
    def rounds_left(self) -> int:
        return max(0, MAX_ROUNDS - self.ran)


async def numbered_rounds(session: AsyncSession, case_id: uuid.UUID) -> int:
    """How many of the two rounds this case has run. Planning is not one of them."""
    return (
        await session.scalar(
            select(func.count(InvestigationRound.id)).where(
                InvestigationRound.case_id == case_id,
                InvestigationRound.round_number > PLANNING_ROUND,
            )
        )
        or 0
    )


async def testable(session: AsyncSession, case_id: uuid.UUID) -> list[DatasetKind]:
    """The documents on the case a check can test line by line.

    Only what parsed: a register attached and unreadable gives a check nothing
    to read, and a round spent on it would test nothing the taxpayer sent.
    """
    kinds = (
        await session.execute(
            select(Dataset.kind).where(
                Dataset.case_id == case_id,
                Dataset.is_current.is_(True),
                Dataset.parse_status == ParseStatus.PARSED,
            )
        )
    ).scalars()
    return sorted({kind for kind in kinds if kind not in SUMMARY_KINDS})


async def next_run(session: AsyncSession, case_id: uuid.UUID) -> NextRun:
    """Planning, the next of the two rounds, or nothing - and why."""
    ran = await numbered_rounds(session, case_id)
    if ran >= MAX_ROUNDS:
        return NextRun(
            round_number=ran + 1,
            planning=False,
            ran=ran,
            reason="",
            refused=(
                f"This case has already run its {MAX_ROUNDS} rounds. Where evidence is still "
                f"insufficient after the second, that is the outcome to record - further evidence "
                f"required - rather than another round."
            ),
        )
    if ran == 0 and not await testable(session, case_id):
        return NextRun(
            round_number=PLANNING_ROUND,
            planning=True,
            ran=ran,
            reason=(
                "Nothing on the case can be tested line by line yet, so this run is planning: it runs "
                "every check the documents on the case support and proposes the evidence the return "
                "calls for. It is not one of the two rounds."
            ),
        )
    return NextRun(
        round_number=ran + 1,
        planning=False,
        ran=ran,
        reason=f"Round {ran + 1} of {MAX_ROUNDS}.",
    )


__all__ = [
    "MAX_ROUNDS",
    "NOTHING_IN_PLANNING",
    "PLANNING_ROUND",
    "SUMMARY_KINDS",
    "NextRun",
    "in_round",
    "next_run",
    "numbered_rounds",
    "round_label",
    "testable",
]
