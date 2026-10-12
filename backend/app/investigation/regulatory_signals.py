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
from collections.abc import Mapping

from sqlalchemy import select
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


#: How many of the engaged references the sentence itself names. Beyond this the
#: sentence says how many more there are and the detail carries them, because a
#: question that opens with forty invoice numbers is one nobody reads.
NAMED_IN_THE_SENTENCE = 6

#: How many reach the detail panel, where an auditor is looking for them.
NAMED_IN_THE_DETAIL = 40


def cite(candidate: RegulatoryCandidate, names: Mapping[str, str] | None = None) -> str:
    """The provision, as an auditor would write it at the front of a sentence.

    Composed only from what the corpus returned. Where the sweep recorded no
    article number the citation is the document alone rather than a number
    invented to fill the slot.

    The document is named as the corpus titles it - ``names`` maps each code to
    that title - because the code is the key it was filed under: a question
    reading "Under VAT_LAW Article 2" puts the database in front of an auditor.
    The code stands in only for a document the corpus no longer names.
    """
    code = (candidate.document_code or "").strip()
    document = ((names or {}).get(code) or code).strip()
    # Stored as a number, written as text. Composed here rather than formatted
    # at the call site so a missing number stays missing instead of becoming
    # "Article 0" or "Article None".
    article = str(candidate.article_number).strip() if candidate.article_number else ""
    if document and article:
        return f"{document} Article {article}"
    if article:
        return f"Article {article}"
    return document or "A provision of the corpus"


def _references(candidate: RegulatoryCandidate, limit: int) -> list[str]:
    """The taxpayer's own reference for each engaged line, in file order."""
    found: list[str] = []
    for row in candidate.engaged_rows or []:
        if not isinstance(row, dict):
            continue
        ref = str(row.get("ref") or "").strip()
        if ref and ref not in found:
            found.append(ref)
        if len(found) >= limit:
            break
    return found


def _statement(candidate: RegulatoryCandidate, names: Mapping[str, str] | None = None) -> str:
    """What the candidate says, in the article's terms and the sweep's figures.

    Written here rather than by a model. Every part of it is either quoted from
    what the examination recorded or counted from the rows it named, so the
    sentence an auditor reads is one that can be checked against the file.

    It opens with the provision because that is the order the question is
    actually asked in - an auditor reads "under Article 50, these invoices" and
    not "these invoices, and by the way Article 50". The references follow for
    the same reason: a question naming the lines it is about can be taken
    straight to the taxpayer, and one that only counts them cannot.
    """
    where = candidate.dataset.replace("_", " ").lower() or "the register"
    engaged = len(candidate.engaged_rows or [])
    obligation = (candidate.rule or candidate.obligation or "").rstrip(".").strip()

    opening = f"Under {cite(candidate, names)}"
    if obligation:
        opening += f" - {obligation}"
    parts = [f"{opening}. {engaged} line(s) in the {where} appear to engage it"]

    if candidate.criteria:
        parts.append(f" on the criteria: {candidate.criteria.rstrip('.')}")

    named = _references(candidate, NAMED_IN_THE_SENTENCE)
    if named:
        more = engaged - len(named)
        listed = ", ".join(named) + (f" and {more} more" if more > 0 else "")
        # Said as references. "The lines are 3" read as a count of lines; it
        # was the invoice number of the one line engaged.
        which = "It is the line" if engaged == 1 else "They are the lines"
        parts.append(f". {which} referenced {listed}")

    unclear = len(candidate.unclear_rows or [])
    if unclear:
        # Said in the statement rather than only in the detail. A classification
        # that could not decide a third of what it read is a different claim
        # from one that decided all of it, and the count of engaged lines hides
        # the difference completely.
        parts.append(f". A further {unclear} line(s) could not be decided either way from their descriptions")
    if candidate.valued_on and not candidate.vat_at_risk:
        # A population with no VAT column of its own. Said in the statement
        # rather than only in the detail, because the question sits in a list
        # ordered by tax at stake and a reader seeing it at the bottom would
        # otherwise conclude the tax had been measured and found to be nil.
        parts.append(f". The figures on it are {candidate.valued_on}")
    return "".join(parts).strip() + "."


def to_signal(candidate: RegulatoryCandidate, names: Mapping[str, str] | None = None) -> Signal | None:
    """One candidate as a question, or None where it is only a coverage record.

    ``names`` maps each corpus document's code to its title; see :func:`cite`.
    """
    if not candidate.engaged_rows:
        return None

    detail = {
        "article": cite(candidate, names),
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
    if candidate.valued_on:
        # Which columns the two figures came from. Shown beside them rather
        # than left to the reader, because the populations are not all
        # registers: an amount from an account's movement and an amount from an
        # invoice line are different claims, and on a population carrying no
        # VAT column at all the tax figure is not a measurement.
        detail["figures_summed_from"] = candidate.valued_on
    if candidate.rule:
        detail["rule"] = candidate.rule
    if candidate.disqualifying_facts:
        # The exceptions the provision itself states. Carried onto the question
        # because a provision applied without them produces wrong findings, and
        # the challenger is the one who most needs to see them.
        detail["exceptions_the_provision_states"] = "; ".join(candidate.disqualifying_facts)
    if candidate.what_would_settle_it:
        detail["would_settle_it"] = candidate.what_would_settle_it
    refs = _references(candidate, NAMED_IN_THE_DETAIL)
    if refs:
        remaining = len(candidate.engaged_rows or []) - len(refs)
        detail["lines"] = ", ".join(refs) + (f", and {remaining} more" if remaining > 0 else "")

    return Signal(
        origin=SignalOrigin.REGULATORY_CONDITION,
        key=_key(candidate),
        statement=_statement(candidate, names),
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

    candidates = await sweep_store.candidates(session, case_id)
    if not candidates:
        return []
    names = await document_names(session)
    found: list[Signal] = []
    for candidate in candidates:
        signal = to_signal(candidate, names)
        if signal is not None:
            found.append(signal)
    return found


async def document_names(session: AsyncSession) -> dict[str, str]:
    """Each corpus document's code, to the title an auditor would cite it by.

    The short title where one was given at ingestion, else the full title - the
    same name the retrieval layer writes into a reference.
    """
    from ..rag.models import RegulatoryDocument

    rows = await session.execute(
        select(RegulatoryDocument.code, RegulatoryDocument.short_title, RegulatoryDocument.title)
    )
    return {
        code: (short or title or "").strip()
        for code, short, title in rows.all()
        if code and (short or title or "").strip()
    }


__all__ = ["cite", "document_names", "signals_from_sweep", "to_signal"]
