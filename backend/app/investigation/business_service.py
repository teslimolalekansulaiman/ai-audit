"""Building, storing and confirming what the taxpayer appears to do.

The profile is the premise. Every observation the Evidence Reviewer draws in
discovery mode - *this purchase does not fit this business* - rests on it, and
an auditor who disagrees with the premise needs one place to say so rather than
fourteen observations to reject one at a time.

So it is a row, it is shown, and it can be overruled. The order of precedence
is fixed and lives on the model as :attr:`BusinessProfile.stated`: the
auditor's wording where they gave one, the reading otherwise. Nothing else
decides that, because a second caller getting the precedence backwards would
silently put a model's reading behind an observation the auditor had already
corrected.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..ai import business
from ..ai.agents import BusinessDivergenceAgent, BusinessProfileAgent
from ..ai.context import CaseContext
from ..ai.prompts import BUSINESS_PROFILE
from ..llm import LLMService, ModelRole
from . import narrative
from .enums import SignalOrigin
from .models import BusinessProfile
from .signals import Signal


async def read(session: AsyncSession, case_id: uuid.UUID) -> BusinessProfile | None:
    return (
        await session.execute(select(BusinessProfile).where(BusinessProfile.case_id == case_id))
    ).scalar_one_or_none()


async def build(
    session: AsyncSession,
    *,
    case_id: uuid.UUID,
    context: CaseContext,
    llm: LLMService,
) -> BusinessProfile:
    """Reads the sales register, compares it with the registration, stores both.

    Rebuilt rather than appended: unlike a hypothesis, a profile is a statement
    about the file as it currently stands, and a second register replacing the
    first should replace what was read off it too. What is *not* overwritten is
    the auditor's own wording - that survives a rebuild, because they were
    correcting the business rather than correcting one reading of it.
    """
    gathering = await narrative.gather(session, case_id, limit=business.PROFILE_LINES)
    profile = await business.derive(
        BusinessProfileAgent(llm), gathering, case_number=context.case.case_number
    )
    registered = list(context.case.registered_activities)
    divergence = await business.compare(
        BusinessDivergenceAgent(llm),
        profile,
        registered,
        case_number=context.case.case_number,
    )

    record = await read(session, case_id)
    if record is None:
        record = BusinessProfile(case_id=case_id)
        session.add(record)

    record.read = profile.read
    record.reason = profile.reason
    record.activity = profile.activity
    record.sells = list(profile.sells)
    record.customers = list(profile.customers)
    record.support = [{"quote": item.quote, "locator": item.locator} for item in profile.support]
    record.lines_read = profile.lines_read
    record.basis = profile.basis
    record.unquoted = profile.unquoted

    record.registered_activities = registered
    record.consistent = divergence.consistent
    record.divergence = divergence.divergence
    record.unregistered_activity = divergence.unregistered_activity
    record.divergence_reason = divergence.reason

    resolved = llm.model_for(ModelRole.DOCUMENT_ANALYSIS)
    record.model_role = ModelRole.DOCUMENT_ANALYSIS.value
    record.adapter = llm.adapter_name
    record.model = resolved.model
    record.prompt_version = BUSINESS_PROFILE.version
    record.updated_at = datetime.now(UTC)

    await session.flush()
    return record


async def confirm(
    session: AsyncSession,
    case_id: uuid.UUID,
    *,
    activity: str,
    actor: str,
) -> BusinessProfile | None:
    """The auditor accepting the reading, or replacing it with their own.

    An empty ``activity`` means "the reading is right" - the profile is marked
    confirmed and the reading stands. Text means "it is not, this is" - and
    from that point the auditor's sentence is the premise, and a later rebuild
    will not overwrite it.
    """
    record = await read(session, case_id)
    if record is None:
        return None
    record.auditor_activity = activity.strip()[:600]
    record.confirmed_by = actor
    record.confirmed_at = datetime.now(UTC)
    record.updated_at = datetime.now(UTC)

    # What this taxpayer is taken to do is the premise every "does this look
    # like their trade" question is asked against. Whether the auditor accepted
    # the model's reading or replaced it is the difference between the platform
    # having decided that and a person having done so.
    from .enums import EventType
    from .service import record_event

    replaced = bool(record.auditor_activity)
    await record_event(
        session,
        case_id=case_id,
        round_number=None,
        event_type=EventType.READING_CONFIRMED,
        title=(
            "Business profile replaced by the auditor" if replaced else "Business profile confirmed as read"
        ),
        detail={
            "activity": record.auditor_activity or "",
            "read_from": "the invoices on the case",
        },
        actor=actor or "Auditor",
    )
    await session.flush()
    return record


def premise(record: BusinessProfile | None) -> str:
    """What the business is, as another prompt receives it.

    Always with its basis attached. "This purchase is inconsistent with the
    business" is unarguable; "inconsistent with a business the sales register
    shows selling air conditioning installation, read off 120 of 4,200 lines"
    can be argued with in three separate places, and an auditor is entitled to
    all three.
    """
    if record is None:
        return "Nothing is known about what this business does."

    lines: list[str] = []
    if record.registered_activities:
        lines.append("Registered with the authority as: " + "; ".join(record.registered_activities))
    if (record.auditor_activity or "").strip():
        # Stated first and stated as the auditor's, so a reader never has to
        # work out which of the two sentences below governs.
        lines.append(f"The auditor states this business does: {record.auditor_activity}")
        lines.append("That supersedes what was read from the register.")
    elif (record.activity or "").strip():
        lines.append(f"What the sales register appears to show: {record.activity}")
        if record.sells:
            lines.append("Kinds of goods or services invoiced: " + ", ".join(record.sells))
        if record.customers:
            lines.append("Invoiced to: " + ", ".join(record.customers))
        lines.append(f"Read from {record.lines_read} sales line(s).")
        if record.basis:
            lines.append(record.basis)
        if not record.confirmed_at:
            lines.append("This reading has not yet been confirmed by the auditor.")
    elif (record.reason or "").strip():
        lines.append(f"What the sales register shows could not be read: {record.reason}")

    return "\n".join(lines) or "Nothing is known about what this business does."


def usable(record: BusinessProfile | None) -> bool:
    """Whether a description sweep has a premise worth drawing against.

    A sweep with no premise is the unanchored "find anything interesting" pass:
    it has no criteria, so it cannot say what it did not find, and every
    observation it produces is unarguable. Better to run no sweep and say why.
    """
    return record is not None and bool(record.stated)


def divergence_signal(record: BusinessProfile | None) -> Signal | None:
    """The registration and the register describing different businesses.

    A question, never a breach. Registrations go stale, a business can have
    several activities of which the register shows one, and a sample of lines
    can miss a whole division entirely - so what this raises is "these two do
    not describe the same thing", and an auditor decides whether that matters.

    Deliberately not raised where the auditor has already stated the business
    themselves: they have seen both and given their answer, and re-raising it
    would be the assistant arguing with a decision it was shown.
    """
    if record is None or record.consistent is not False:
        return None
    if (record.auditor_activity or "").strip():
        return None

    statement = record.divergence or (
        "What the sales register shows does not match what the taxpayer registered."
    )
    if record.unregistered_activity:
        statement = (
            f"{statement} The register shows {record.unregistered_activity}, which the "
            "registration does not cover."
        )

    return Signal(
        origin=SignalOrigin.DOCUMENT_READING,
        key="business:registration-divergence",
        statement=statement,
        detail={
            "registered": "; ".join(record.registered_activities) or "none on file",
            "read_from_register": record.activity,
            "lines_read": str(record.lines_read),
            "basis": record.basis or "every sales line carrying text was read",
        },
    )


__all__ = ["build", "confirm", "divergence_signal", "premise", "read", "usable"]
