"""Finding questions in the descriptions, with no question already in hand.

Every other reading in this platform answers something: a rule fired, what do
the records say about it. This one asks the register what is worth asking about,
and it is the only path that can reach an issue on a file where every
deterministic check passes. A register of blocked expenses foots perfectly,
computes VAT at the right rate, reconciles to the riyal, and says what it is in
the description column.

Four things hold it to something an auditor can argue with rather than a screen
of vague unease.

**It has a premise, and the premise is stated.** The sweep runs against what
the business appears to do - read from its own sales register, cross-checked
against the registration, and correctable by the auditor. Without one this is
"find anything interesting", which has no criteria, therefore no denominator,
therefore no way to say what it did not find. :func:`sweep` refuses to run
without a usable premise and says so rather than producing observations nobody
can weigh.

**The model groups; it does not enumerate.** It returns observations with lines
under them, so eleven lines standing out for one reason arrive as one question.
Rule 4 enforced where the rows are still together, rather than by consolidating
eleven findings afterwards.

**The model classifies; Python quantifies.** The lines it reads carry
descriptions and no amounts. How many rows, how much value, how much VAT - all
summed here, from the rows it named, after it has answered. A model that never
saw a figure cannot assert one.

**Nothing it produces is a finding.** Each observation becomes a signal, which
opens a question, which goes through the same gate, the same Challenger and the
same auditor decision as a rule firing. What the sweep buys is that the question
gets asked at all.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..ai.agents import DescriptionSweepAgent
from ..ai.parsing import parse_object
from ..ai.quoting import flatten, verify
from ..llm import LLMService
from . import narrative
from .enums import REGISTER_DATASETS, DatasetKind, Severity, SignalOrigin
from .models import BusinessProfile, Dataset, RegisterRow
from .signals import Signal

#: Lines the sweep reads in one pass. Larger than a per-question read and
#: smaller than a register: the cap is not the interesting number, what the
#: coverage says about it is.
SWEEP_LINES = 200

#: Lines per model call. A batch that overflows the context truncates its tail
#: silently, which reports unread lines as read.
BATCH = 40

#: Observations kept from one sweep. A sweep returning fifteen groups has
#: stopped grouping, and the auditor is back to doing the reading themselves.
MAX_OBSERVATIONS = 6

#: Which locator prefixes name a register the platform holds priced rows for.
#:
#: A quantification question, and for a while it was answered as a reading
#: question too: the sweep filtered its passages down to these before the model
#: saw any of them, so the bank statement, the ledger, the trial balance and
#: both customs registers were collected and thrown away unread. Whether a row
#: can be priced has nothing to do with whether its words are worth reading -
#: an account called "entertainment" is exactly the kind of thing this sweep
#: exists to notice - and :func:`_quantify` has always left the money absent
#: on a locator it cannot price rather than estimating one.
#:
#: Built from the register datasets rather than listed, so a register the
#: platform learns to read is priceable the day it is readable. The prefix is
#: the one :func:`_passages` writes, and a locator whose prefix is absent from
#: here leaves the money absent rather than estimating one.
_QUANTIFIABLE: dict[str, DatasetKind] = {
    kind.value.lower().replace("_", "-"): kind for kind in REGISTER_DATASETS
}

_LOCATOR = re.compile(r"^([a-z-]+)#row-(\d+)$")


@dataclass(slots=True)
class Observation:
    """One thing the sweep noticed, and the lines it noticed it on."""

    observation: str
    why: str
    locators: list[str] = field(default_factory=list)
    quotes: list[str] = field(default_factory=list)

    #: Computed here, never returned by the model.
    rows: int = 0
    amount: Decimal | None = None
    vat: Decimal | None = None

    @property
    def key(self) -> str:
        """Stable across rounds and across batches within one round.

        Derived from the observation's own words rather than from the rows,
        because the rows are what changes when a corrected register arrives and
        the question is the same question.
        """
        return f"read:{flatten(self.observation)[:120]}"


@dataclass(slots=True)
class Sweep:
    """What one sweep found, and whether it ran at all."""

    ran: bool
    observations: list[Observation] = field(default_factory=list)
    #: Why it did not run, or could not finish. Empty when it did.
    reason: str = ""
    lines_read: int = 0
    basis: str = ""
    #: Which populations the reading reached, and how much of each. A clean
    #: sweep means nothing without it: the same "nothing found" covers a full
    #: pack read end to end and a case carrying one register.
    populations: tuple[str, ...] = ()
    #: Observations dropped because they named no line we sent.
    misplaced: int = 0
    #: Observations dropped because nothing they quoted is in the lines.
    unquoted: int = 0
    #: Observations the ceiling cut, after everything else had been kept.
    crowded_out: int = 0

    @staticmethod
    def refused(reason: str) -> Sweep:
        return Sweep(ran=False, reason=reason)

    def limitations(self) -> str:
        """What this sweep produced less of than it found, and why.

        Three counts that were all kept and none of which were ever said. A
        reading that returned nine groups and showed six is a shorter list, not
        a cleaner register, and the difference between those two is the whole
        value of the sweep. The two drop counts are the same argument from the
        other end: an observation discarded for naming a line nobody sent is a
        model being held to the evidence, and how often that happens is worth
        knowing before trusting what survived.
        """
        said = []
        if self.crowded_out:
            said.append(
                f"{self.crowded_out} further observation(s) were found and not shown - the reading "
                f"keeps {MAX_OBSERVATIONS}, and past that it has stopped grouping."
            )
        if self.misplaced:
            said.append(f"{self.misplaced} were discarded for naming no line that was read.")
        if self.unquoted:
            said.append(f"{self.unquoted} were discarded for quoting words that are not in the file.")
        return " ".join(said)


async def sweep(
    session: AsyncSession,
    *,
    case_id: uuid.UUID,
    case_number: str,
    profile: BusinessProfile | None,
    llm: LLMService,
    limit: int = SWEEP_LINES,
) -> Sweep:
    """Reads the registers against what the business appears to do.

    Refuses rather than degrades where there is no premise. A sweep with
    nothing to compare against produces observations whose reason is "this
    looked odd to me", and an auditor cannot argue with that, cannot reproduce
    it and cannot tell it from noise.
    """
    from .business_service import premise as render_premise
    from .business_service import usable

    if not usable(profile):
        return Sweep.refused(
            "What this business does could not be established, so the registers were not "
            "read against it. An observation with no premise behind it is one nobody can "
            "argue with."
        )

    gathering = await narrative.gather(session, case_id, limit=limit)
    passages = list(gathering.passages)
    if not passages:
        return Sweep.refused(
            "Nothing attached to this case carries text to read - no description, no "
            "counterparty, no account name - so there is nothing to read against what this "
            "business does."
        )

    agent = DescriptionSweepAgent(llm)
    stated = render_premise(profile)
    limitation = gathering.limitation() or "Every register line carrying text was read."

    found: dict[str, Observation] = {}
    misplaced = unquoted = 0
    for start in range(0, len(passages), BATCH):
        batch = passages[start : start + BATCH]
        try:
            text = await agent.run(
                case_id=case_number,
                premise=stated,
                limitation=limitation,
                lines="\n".join(f"[{item.locator}] {item.text}" for item in batch),
            )
        except Exception:  # noqa: BLE001 - a model being unreachable is an outcome
            return Sweep.refused(
                "The model could not be reached, so the registers were not read against what "
                "this business does."
            )

        payload = parse_object(text)
        if payload is None or payload.get("stand_in"):
            return Sweep.refused(
                "No model is configured, so the registers were not read against what this "
                "business does. Everything the deterministic layer measured still stands."
            )

        accepted, dropped_place, dropped_quote = _accept(payload.get("observations"), batch)
        misplaced += dropped_place
        unquoted += dropped_quote
        for item in accepted:
            # Merged on the observation's own words rather than on its rows, so
            # a reason that recurs across two batches arrives as one question
            # with both sets of lines under it. Rule 4 across the batching, not
            # only within a call.
            existing = found.get(item.key)
            if existing is None:
                found[item.key] = item
                continue
            existing.locators = list(dict.fromkeys([*existing.locators, *item.locators]))
            existing.quotes = list(dict.fromkeys([*existing.quotes, *item.quotes]))[:6]

    # The ceiling is a statement about grouping - past six, the reading has
    # stopped doing the job that makes it worth having - so it stays. What does
    # not stay is taking it silently: a list cut from nine to six and a reading
    # that genuinely found six are the same six rows on the screen, and only one
    # of them means the register had nothing else to say.
    grouped = list(found.values())
    observations = grouped[:MAX_OBSERVATIONS]
    for item in observations:
        await _quantify(session, case_id, item)

    return Sweep(
        ran=True,
        observations=observations,
        lines_read=len(passages),
        basis=gathering.limitation(),
        populations=_populations(passages),
        misplaced=misplaced,
        unquoted=unquoted,
        crowded_out=len(grouped) - len(observations),
    )


def _populations(passages: Sequence[narrative.Passage]) -> tuple[str, ...]:
    """Which populations the reading actually reached, worst case first.

    Stated because the sweep now reads whatever the case carries rather than a
    fixed pair, so "the registers were read" stopped being true either way: on
    a case with only a trial balance it claimed too much, and on a full pack it
    claimed too little. What a reading covered is the thing a clean result has
    to be weighed against.
    """
    seen: dict[str, int] = {}
    for passage in passages:
        prefix = passage.locator.split("#")[0]
        seen[prefix] = seen.get(prefix, 0) + 1
    return tuple(
        f"{name.replace('-', ' ')} ({count} line(s))"
        for name, count in sorted(seen.items(), key=lambda pair: (-pair[1], pair[0]))
    )


def _accept(raw: object, batch: Sequence[narrative.Passage]) -> tuple[list[Observation], int, int]:
    """Everything that survives verification, and a count of what did not.

    Two guards, and the second is the one that is easy to leave out. A quote
    proves the words exist somewhere in what was sent; a locator we recognise
    proves the observation is about a row that exists. An observation with a
    real quote and an invented locator sends an auditor to a line that does not
    say what they were told - and they find real text there, so they have no
    reason to doubt the rest of it.
    """
    if not isinstance(raw, list):
        return [], 0, 0

    known = {passage.locator: passage for passage in batch}
    sources = [passage.text for passage in batch]

    kept: list[Observation] = []
    misplaced = unquoted = 0
    for entry in raw:
        if not isinstance(entry, dict):
            misplaced += 1
            continue
        statement = str(entry.get("observation") or "").strip()[:400]
        if not statement:
            misplaced += 1
            continue

        locators = [locator for locator in _strings(entry.get("locators")) if locator in known]
        if not locators:
            misplaced += 1
            continue

        quotes = [quote for quote in _strings(entry.get("quotes")) if verify(quote, *sources)]
        if not quotes:
            unquoted += 1
            continue

        kept.append(
            Observation(
                observation=statement,
                why=str(entry.get("why") or "").strip()[:600],
                locators=list(dict.fromkeys(locators)),
                quotes=list(dict.fromkeys(quotes))[:6],
            )
        )
    return kept, misplaced, unquoted


async def _quantify(session: AsyncSession, case_id: uuid.UUID, item: Observation) -> None:
    """Sums the rows the model named. The model never saw these figures.

    Where a locator names a register the platform holds rows for, the amount
    and the VAT come from those rows. Where it does not - a ledger account, a
    customs line - the row count still stands and the money is left absent
    rather than estimated, because an absent figure is a smaller lie than a
    wrong one.
    """
    by_kind: dict[DatasetKind, list[int]] = {}
    for locator in item.locators:
        match = _LOCATOR.match(locator)
        if match is None:
            continue
        kind = _QUANTIFIABLE.get(match.group(1))
        if kind is not None:
            by_kind.setdefault(kind, []).append(int(match.group(2)))

    item.rows = len(item.locators)
    amount = vat = Decimal("0")
    seen = False
    for kind, numbers in by_kind.items():
        dataset = await session.scalar(
            select(Dataset).where(
                Dataset.case_id == case_id, Dataset.kind == kind, Dataset.is_current.is_(True)
            )
        )
        if dataset is None:
            continue
        rows = (
            (
                await session.execute(
                    select(RegisterRow).where(
                        RegisterRow.dataset_id == dataset.id,
                        RegisterRow.row_number.in_(numbers),
                    )
                )
            )
            .scalars()
            .all()
        )
        for row in rows:
            seen = True
            amount += row.amount_excl_vat or Decimal("0")
            vat += row.vat_charged or Decimal("0")

    if seen:
        item.amount = amount
        item.vat = vat


def to_signals(found: Sweep) -> list[Signal]:
    """One signal per observation, carrying the figures Python computed.

    Severity is deliberately uniform and middling. A reading is not graded by
    how confident the reader sounded, and ranking these against each other by
    anything the model said would be the confidence score rule 3 forbids
    wearing a different hat. What separates them for an auditor is the money,
    which is computed, and the ordering in :func:`app.investigation.signals
    .collect` already sorts on that.
    """
    signals: list[Signal] = []
    for item in found.observations:
        detail = {
            "why": item.why,
            "lines": ", ".join(item.locators[:20]),
            "rows": str(item.rows),
            # Named rather than counted. A question raised off the trial
            # balance and one raised off the purchase register are answered by
            # different documents, and "60 register line(s)" said neither which
            # register nor, once the sweep read more than two, whether a
            # register was involved at all.
            "read_from": ", ".join(found.populations) or f"{found.lines_read} line(s)",
        }
        if item.quotes:
            detail["quoted"] = " | ".join(item.quotes[:3])
        if found.basis:
            detail["basis"] = found.basis
        if item.amount is not None:
            detail["amount_affected"] = f"{item.amount:.2f}"
        if item.vat is not None:
            detail["vat_impact"] = f"{item.vat:.2f}"

        signals.append(
            Signal(
                origin=SignalOrigin.DOCUMENT_READING,
                key=item.key,
                statement=f"{item.observation} {item.why}".strip(),
                severity=Severity.MEDIUM,
                # VAT where there is any, and the value beneath it where there
                # is not. A reading of three hundred thousand riyals of
                # zero-rated lines has a nil VAT figure and is not a nil
                # exposure, and reading it as one would rank it last and then
                # let materiality remove it on a figure that was never its
                # measure. The same order signals._amount_from applies, for the
                # same reason.
                amount=item.vat if item.vat else item.amount,
                detail=detail,
            )
        )
    return signals


def _strings(value: object) -> list[str]:
    if isinstance(value, str):
        return [value.strip()] if value.strip() else []
    if isinstance(value, (list, tuple)):
        return [str(item).strip() for item in value if str(item).strip()]
    return []


__all__ = [
    "BATCH",
    "MAX_OBSERVATIONS",
    "SWEEP_LINES",
    "Observation",
    "Sweep",
    "sweep",
    "to_signals",
]
