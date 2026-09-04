"""What the taxpayer actually does, read out of what they invoiced.

A registered activity code says what the taxpayer told the authority they do.
It is the one statement about the business that the file cannot contradict by
being wrong - and it is also frequently years old, frequently one division of
several, and says nothing about what the business turned into. A construction
company whose sales register is entirely equipment hire is a real thing, and no
code catches it.

So the profile is read from the sales register, and the registration becomes a
cross-check rather than the answer. Both are useful and they are useful for
different reasons:

    derived from the file    current, specific, and as good as the lines read
    registered              stale, coarse, and impossible for the file to fake

**Sales, not purchases.** The profile describes what this business *sells*, and
the reason is that purchases are the population the profile will later be used
to test. Derive "what this business does" from purchases and a block of
entertainment invoices becomes part of the profile - the business apparently
does hospitality - and then nothing in it looks out of place. The circularity
is quiet and total, and the only defence is to build the profile from the other
side of the ledger.

**Blind, then compared.** The derivation never sees the registered activity.
Shown "41 - construction of buildings" and asked what the business does, a
model describes a construction company whatever the lines say, and the
comparison afterwards would be the registration compared with itself. Two
calls, in that order, is what makes the cross-check a check.

**A profile is a reading.** It is quoted back against the lines it came from,
it carries how much of the register it was read off, and an auditor can
overrule it - the same arrangement the column mapper, the sheet-kind detector
and the email ask-reading all stand behind. Nothing downstream may treat it as
a fact about the taxpayer.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from ..investigation.narrative import Gathering, Passage
from .agents import BusinessDivergenceAgent, BusinessProfileAgent
from .parsing import parse_object
from .quoting import verify

#: Sales lines read when deriving a profile. Larger than the per-question read:
#: a profile drawn off ten lines is a guess, and this is the one reading the
#: rest of the investigation will lean on.
PROFILE_LINES = 120


@dataclass(frozen=True, slots=True)
class Support:
    """One line the profile was read from, with the words themselves."""

    quote: str
    locator: str


@dataclass(frozen=True, slots=True)
class Profile:
    """What the register appears to show, and how far that reading goes."""

    read: bool
    #: What the business appears to do, in the reader's own words. Empty when
    #: the lines were too few or too vague to say - which is a real answer.
    activity: str = ""
    sells: tuple[str, ...] = ()
    customers: tuple[str, ...] = ()
    support: tuple[Support, ...] = ()
    #: Why nothing was read. Empty when something was.
    reason: str = ""
    #: How much of the register stands behind it, in the gatherer's words.
    basis: str = ""
    lines_read: int = 0
    #: Statements dropped because their quote is not in the lines.
    unquoted: int = 0

    @staticmethod
    def unread(reason: str) -> Profile:
        return Profile(read=False, reason=reason)

    @property
    def usable(self) -> bool:
        """Whether anything downstream may lean on this.

        A profile with no activity is not a weak profile - it is the reader
        saying the register did not tell it what this business does, and using
        it as a premise would put that non-answer behind every observation
        drawn against it.
        """
        return self.read and bool(self.activity.strip())


@dataclass(frozen=True, slots=True)
class Divergence:
    """Whether the registration and the register describe the same business."""

    compared: bool
    consistent: bool | None = None
    divergence: str = ""
    unregistered_activity: str = ""
    reason: str = ""

    @property
    def diverges(self) -> bool:
        return self.compared and self.consistent is False


def _lines_prompt(passages: Sequence[Passage]) -> str:
    return "\n".join(f"[{passage.locator}] {passage.text}" for passage in passages)


async def derive(agent: BusinessProfileAgent, gathering: Gathering, *, case_number: str) -> Profile:
    """Reads the sales lines and says what this business appears to sell."""
    passages = [passage for passage in gathering.passages if passage.locator.startswith("sales-register#")]
    if not passages:
        return Profile.unread(
            "No sales register with descriptions is held, so what this business sells could "
            "not be read from the file. Anything drawn against it would rest on the "
            "registration alone."
        )

    try:
        text = await agent.run(
            case_id=case_number,
            limitation=gathering.limitation() or "Every sales line carrying text was read.",
            lines=_lines_prompt(passages),
        )
    except Exception:  # noqa: BLE001 - a model being unreachable is an outcome, not a crash
        return Profile.unread(
            "The model could not be reached, so what this business sells was not read from the register."
        )

    payload = parse_object(text)
    if payload is None or payload.get("stand_in"):
        return Profile.unread(
            "No model is configured, so what this business sells was not read from the "
            "register. The registered activity is all that is known."
        )

    sources = [passage.text for passage in passages]
    known = {passage.locator for passage in passages}
    support: list[Support] = []
    unquoted = 0
    for entry in payload.get("evidence") or []:
        if not isinstance(entry, dict):
            unquoted += 1
            continue
        quote = str(entry.get("quote") or "").strip()
        locator = str(entry.get("locator") or "").strip()
        if locator not in known or not verify(quote, *sources):
            unquoted += 1
            continue
        support.append(Support(quote=quote, locator=locator))

    activity = str(payload.get("activity") or "").strip()[:600]
    # A description of the business with nothing quoted behind it is the one
    # shape this must not accept. The whole profile is a claim about the file,
    # and a claim about the file that cites none of it is a claim about
    # nothing - so it is dropped and the reading reports why.
    if activity and not support:
        return Profile(
            read=True,
            basis=gathering.limitation(),
            lines_read=len(passages),
            unquoted=unquoted or 1,
            reason=(
                "The reading could not be traced back to any line it claims to come from, so it was not kept."
            ),
        )

    return Profile(
        read=True,
        activity=activity,
        sells=_phrases(payload.get("sells")),
        customers=_phrases(payload.get("customers")),
        support=tuple(support),
        basis=gathering.limitation(),
        lines_read=len(passages),
        unquoted=unquoted,
    )


async def compare(
    agent: BusinessDivergenceAgent,
    profile: Profile,
    registered: Sequence[str],
    *,
    case_number: str,
) -> Divergence:
    """Whether what was registered and what the register shows are one business."""
    if not profile.usable:
        return Divergence(
            compared=False,
            reason="What the register shows could not be read, so there is nothing to compare.",
        )
    if not registered:
        return Divergence(
            compared=False,
            reason=(
                "The taxpayer has no registered activity on file, so what the register shows "
                "cannot be set against anything."
            ),
        )

    try:
        text = await agent.run(
            case_id=case_number,
            registered="\n".join(registered),
            derived=profile.activity,
            sells=", ".join(profile.sells) or "not stated",
        )
    except Exception:  # noqa: BLE001
        return Divergence(compared=False, reason="The model could not be reached.")

    payload = parse_object(text)
    if payload is None or payload.get("stand_in"):
        return Divergence(compared=False, reason="No model is configured.")

    consistent = payload.get("consistent")
    if not isinstance(consistent, bool):
        return Divergence(
            compared=False, reason="The model did not answer in the shape the prompt asked for."
        )
    return Divergence(
        compared=True,
        consistent=consistent,
        divergence=str(payload.get("divergence") or "").strip()[:600],
        unregistered_activity=str(payload.get("unregistered_activity") or "").strip()[:200],
    )


def _phrases(value: object) -> tuple[str, ...]:
    if not isinstance(value, (list, tuple)):
        return ()
    out: list[str] = []
    for item in value:
        text = str(item).strip()[:120]
        if text and text not in out:
            out.append(text)
    return tuple(out[:12])


#: What the profile looks like when handed to another prompt as a premise.
def as_premise(profile: Profile, registered: Sequence[str]) -> str:
    """The premise an observation is drawn against, written out in full.

    Written rather than summarised, and always carrying its basis, because the
    premise is the thing an auditor most needs to be able to reject. "This
    purchase is inconsistent with the business" is unarguable; "this purchase is
    inconsistent with a business that the sales register shows selling X, read
    off 120 of 4,200 lines" can be argued with in three different places.
    """
    lines: list[str] = []
    if registered:
        lines.append("Registered with the authority as: " + "; ".join(registered))
    if profile.usable:
        lines.append(f"What the sales register appears to show: {profile.activity}")
        if profile.sells:
            lines.append("Kinds of goods or services invoiced: " + ", ".join(profile.sells))
        if profile.customers:
            lines.append("Invoiced to: " + ", ".join(profile.customers))
        lines.append(f"Read from {profile.lines_read} sales line(s).")
        if profile.basis:
            lines.append(profile.basis)
    elif profile.reason:
        lines.append(f"What the sales register shows could not be read: {profile.reason}")
    return "\n".join(lines) or "Nothing is known about what this business does."


__all__ = [
    "PROFILE_LINES",
    "Divergence",
    "Profile",
    "Support",
    "as_premise",
    "compare",
    "derive",
]
