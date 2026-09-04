"""A provision that reaches this file, put to the investigation as a question.

The corpus sweep works the other direction from everything else: rather than
asking "a rule fired, which article speaks to it", it asks each article "do you
demand anything of this file, and what would you have to look at". That is what
reaches an obligation nobody wrote a rule for.

Its output has always gone to its own screen. So a candidate never met the
Challenger, never passed the gate, and sat in a different list from the
questions raised by everything else - which meant an auditor comparing "the
register does not reconcile" against "these lines appear to engage a provision"
was reading two screens with two vocabularies and no shared ordering. This is
the wire between them.

Three things it will not do.

**It does not re-run the sweep.** A sweep is the whole corpus against the whole
file, and an investigation pass that triggered one would be minutes of model
calls every time somebody pressed a button. It reads what the last sweep
recorded, exactly as the business-profile divergence does.

**It does not raise a candidate that engaged nothing.** An article examined and
found to reach no line is a coverage record - the answer to "what else did you
look at" - and turning it into a question would bury the ones that mean
something under seventy-eight that do not.

**It carries the article's own exceptions with it.** ``disqualifying_facts`` is
what the provision itself says would take a line back out of scope, and a
provision applied without them produces findings that are wrong. They travel on
the signal so the investigator proposing a test and the challenger arguing
against it both have them, rather than the exceptions living only on a screen
nobody read.
"""

from __future__ import annotations

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from ..ai.quoting import flatten
from .enums import Severity, SignalOrigin
from .models import RegulatoryCandidate
from .signals import Signal


def _key(candidate: RegulatoryCandidate) -> str:
    """Stable across sweeps, and distinct per rule within one article.

    Keyed on the citation and the rule rather than the citation alone, because
    an article states several requirements and each is a separate question. Two
    candidates sharing a citation would otherwise collapse into one and lose
    whichever was examined second.
    """
    rule = flatten(candidate.rule or "")[:60]
    return f"law:{candidate.citation_id}" + (f":{rule}" if rule else "")


def _statement(candidate: RegulatoryCandidate) -> str:
    """What the candidate says, in the article's terms and the sweep's figures.

    Written here rather than by a model. Every part of it is either quoted from
    what the examination recorded or counted from the rows it named, so the
    sentence an auditor reads is one that can be checked against the file.
    """
    where = candidate.dataset.replace("_", " ").lower() or "the register"
    engaged = len(candidate.engaged_rows or [])
    lead = candidate.rule or candidate.obligation or "A provision of the corpus"

    parts = [f"{lead.rstrip('.')}. {engaged} line(s) in the {where} appear to engage it"]
    if candidate.criteria:
        parts.append(f"on the criteria: {candidate.criteria.rstrip('.')}")
    unclear = len(candidate.unclear_rows or [])
    if unclear:
        # Said in the statement rather than only in the detail. A classification
        # that could not decide a third of what it read is a different claim
        # from one that decided all of it, and the count of engaged lines hides
        # the difference completely.
        parts.append(
            f", and {unclear} further line(s) could not be decided either way from their descriptions"
        )
    return "".join([parts[0], " ", *parts[1:]]).strip() + "."


def to_signal(candidate: RegulatoryCandidate) -> Signal | None:
    """One candidate as a question, or None where it is only a coverage record."""
    if not candidate.engaged_rows:
        return None

    detail = {
        "article": f"{candidate.document_code} article {candidate.article_number or '?'}".strip(),
        "citation": candidate.citation_id,
        "obligation": candidate.obligation,
        "criteria": candidate.criteria,
        "dataset": candidate.dataset,
        "lines_engaged": str(len(candidate.engaged_rows or [])),
        "lines_unclear": str(len(candidate.unclear_rows or [])),
        "lines_examined": str(candidate.lines_examined),
        "population": str(candidate.population),
        "amount_affected": f"{candidate.amount:.2f}",
        # Named vat_impact so the ordering in signals.collect finds it, and
        # described here for what it is: VAT *recorded on* those lines, not an
        # assessment. Whether the deduction actually falls away turns on
        # evidence the register does not hold.
        "vat_impact": f"{candidate.vat_at_risk:.2f}",
    }
    if candidate.rule:
        detail["rule"] = candidate.rule
    if candidate.disqualifying_facts:
        # The exceptions the provision itself states. Carried onto the question
        # because a provision applied without them produces wrong findings, and
        # the challenger is the one who most needs to see them.
        detail["exceptions_the_provision_states"] = "; ".join(candidate.disqualifying_facts)
    if candidate.what_would_settle_it:
        detail["would_settle_it"] = candidate.what_would_settle_it
    if candidate.engaged_rows:
        refs = [
            str(row.get("ref") or "")
            for row in candidate.engaged_rows[:20]
            if isinstance(row, dict) and row.get("ref")
        ]
        if refs:
            detail["lines"] = ", ".join(refs)

    return Signal(
        origin=SignalOrigin.REGULATORY_CONDITION,
        key=_key(candidate),
        statement=_statement(candidate),
        # Uniform, and for the reason severity is uniform on a read observation:
        # a provision is not more serious because the model sounded certain
        # about it. What separates these for an auditor is the money on them,
        # which was counted, and collect() already orders on that.
        severity=Severity.MEDIUM,
        amount=candidate.vat_at_risk or None,
        detail=detail,
    )


async def signals_from_sweep(session: AsyncSession, case_id: uuid.UUID) -> list[Signal]:
    """Every candidate the last sweep left, as questions.

    Reads what was recorded rather than sweeping again. No model is called
    here, which is what lets it sit in the same collection pass as the
    arithmetic - though the candidates themselves were a model's reading, and
    REGULATORY_CONDITION stays outside MEASURED_ORIGINS to say so.
    """
    from . import sweep_store

    found: list[Signal] = []
    for candidate in await sweep_store.candidates(session, case_id):
        signal = to_signal(candidate)
        if signal is not None:
            found.append(signal)
    return found


__all__ = ["signals_from_sweep", "to_signal"]
