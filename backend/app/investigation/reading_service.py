"""Putting one question to one population, once per wording, for one round.

The pipeline every semantic check on this platform shares: take the rows,
reduce them to the distinct wordings they carry, drop the ones this taxpayer
already has an answer for, put the rest to the classifier, and write back what
came of it - unconfirmed, because nothing counts until an auditor agrees it.

It was written twice before this, once for the purchase register and once for a
bank statement's credit side, and rules 16, 24 and 26 would have made it five.
That is not a tidiness argument. The defect this whole layer exists to correct
was a judgement living somewhere it should not have been - a regular expression
of seven English words, reporting a pass over seventy-eight Arabic lines it had
not read - and five pipelines are five places for the next one to hide.

What varies is the question and the rows, and both arrive as arguments. What
does not vary is the part worth guarding: one reading per wording so two
identical descriptions cannot come back with opposite answers, a confirm gate
so nothing a model proposed counts on its own, and a line that came back with
no answer at all left unstored so a later round asks again instead of finding
it already "read".
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import replace
from decimal import Decimal
from enum import StrEnum

from sqlalchemy.ext.asyncio import AsyncSession

from ..ai.criteria import Criteria
from ..ai.investigator import StandInError
from ..ai.sweep import apply_criteria
from ..domain import article_50
from ..llm.service import LLMService
from ..models import AuditCase
from . import group_store, reading_groups, receipts
from .populations import Population, rows_of, why_empty


class Outcome(StrEnum):
    """What came of asking for a population to be read.

    Named rather than left as a count, because three of the four produce no
    readings at all and until they were named a screen could not tell "nothing
    has asked yet" from "there is nothing to read" from "they all already have
    answers" from "no model is connected". Only the last is a fault, and only
    the first resolves itself by waiting.
    """

    READ = "READ"
    #: The case holds none of these rows, so there is nothing to read.
    NOTHING_TO_READ = "NOTHING_TO_READ"
    #: Every wording already carries a reading, from this case or an earlier one.
    NOTHING_OUTSTANDING = "NOTHING_OUTSTANDING"
    #: The model layer did not deliver a readable answer. Two faults share this
    #: bucket because the screen treats them alike - both mean nothing was read
    #: - but the reason line says which: the offline adapter answered, or a
    #: model answered and what came back could not be read. They are fixed in
    #: different places, so the distinction is carried in words rather than a
    #: second value the frontend would not flag.
    NO_MODEL = "NO_MODEL"
    #: A model was reached, was asked, and answered for none of them.
    #:
    #: The fifth, because the four above could not say it and the screen read
    #: it as the first. Sixty-seven Arabic purchase descriptions went out, at
    #: forty a call and then at ten and at two, and nothing usable came back for
    #: any of them - so the pass returned READ with nothing read, the panel went
    #: on saying "reading the descriptions now, the groups below fill in when it
    #: finishes", and a check that had failed looked like one still running over
    #: a register of gifts and an Eid ice-cream cart.
    #:
    #: It is its own outcome and not NO_MODEL: a model that is not there is a
    #: deployment nobody configured, and a model that answers nothing is one
    #: that cannot do what it was asked. They are fixed in different places.
    ANSWERED_NOTHING = "ANSWERED_NOTHING"


def _first_reason(verdicts: list) -> str:
    """The reason the classifier gave for the lines nobody answered.

    One of them, not all: they share a cause, and rule 4 of this codebase is
    that a screen of identical sentences hides the one that is not identical.
    """
    for verdict in verdicts:
        if not getattr(verdict, "answered", True) and getattr(verdict, "reason", ""):
            return str(verdict.reason)
    return "The model configured for classification could not answer the question it was asked."


def _named(population: Population) -> str:
    """A population's label inside a sentence: its first letter lowered and no
    other, so a name carrying "VAT" does not come out as "vat"."""
    return population.label[:1].lower() + population.label[1:]


async def run(
    session: AsyncSession,
    llm: LLMService,
    case_id: uuid.UUID,
    question: Criteria,
    population: Population,
) -> dict:
    """Reads whatever wordings this population carries and nobody has answered."""
    case = await session.get(AuditCase, case_id)
    if case is None:
        raise LookupError("case not found")

    rows = await rows_of(session, case_id, population)
    if not rows:
        return {
            "ran": False,
            "outcome": Outcome.NOTHING_TO_READ.value,
            "reason": await why_empty(session, case_id, population),
            "read": 0,
            "wordings": 0,
        }

    wordings = receipts.distinct(rows)
    held = await receipts.held_for(session, case.taxpayer_id, question.label)
    outstanding = receipts.unread(wordings, held)
    if not outstanding:
        return {
            "ran": True,
            "outcome": Outcome.NOTHING_OUTSTANDING.value,
            "read": 0,
            "wordings": len(wordings),
            "awaiting_review": len(held.awaiting),
            "reason": "Every description in this population already has a reading.",
        }

    try:
        verdicts = await apply_criteria(
            llm,
            str(case.case_number),
            question,
            receipts.as_lines(outstanding),
            await receipts.activities(session, case.taxpayer_id),
        )
    except StandInError as error:
        return {
            "ran": False,
            "outcome": Outcome.NO_MODEL.value,
            "read": 0,
            "wordings": len(wordings),
            "outstanding": len(outstanding),
            "awaiting_review": len(held.awaiting),
            "reason": (
                # Which of the two, rather than the rarer one for both. A model
                # that answered unreadably and no model at all send an operator
                # to different places, and reporting the second for the first
                # means checking a gateway that is working.
                (
                    f"No model is connected, so {_named(population)} cannot be read. "
                    "Until one is, the check that needs these readings reports how much of "
                    "the population it could not classify."
                )
                if error.stand_in
                else (
                    "A model was called and answered, but what came back could not be read, "
                    f"so {_named(population)} were not classified. {error}"
                )
            ),
        }

    by_key = {verdict.ref: verdict for verdict in verdicts}
    written = 0
    unanswered = 0
    for wording in outstanding:
        verdict = by_key.get(wording.key)
        if verdict is None:
            continue
        # A reading nobody answered is not a reading, and storing it would be
        # the false pass rule 2 exists to prevent - one layer up. A stored
        # reading is what `unread` skips and what `record` refuses to
        # overwrite, so an UNCLEAR written because nothing came back would
        # claim the wording had been read and no later round would ever ask
        # again. Left unstored it stays outstanding, which is what it is.
        if not getattr(verdict, "answered", True):
            unanswered += 1
            continue
        if await receipts.record(
            session,
            case.taxpayer_id,
            question.label,
            wording,
            verdict,
            prompt_version=_prompt_version(),
        ):
            written += 1

    after = await receipts.held_for(session, case.taxpayer_id, question.label)
    # Asked, and nothing came back for any of them. Reported as its own outcome
    # rather than as a read that read nothing: the screen showed the second as
    # work still in progress, so a pass that had finished and failed sat behind
    # "the groups below fill in when it finishes" - which they never would.
    nothing_answered = written == 0 and unanswered == len(outstanding)
    return {
        "ran": True,
        "outcome": (Outcome.ANSWERED_NOTHING if nothing_answered else Outcome.READ).value,
        "read": written,
        "wordings": len(wordings),
        "outstanding": len(outstanding),
        "awaiting_review": len(after.awaiting),
        "lines": len(rows),
        # What nothing answered for, even after asking again. Counted and said
        # out loud: a silent shortfall between "67 outstanding" and "37 read"
        # is the kind of gap an auditor discovers by subtracting.
        "unanswered": unanswered,
        "reason": (
            (
                f"Nothing was read. All {unanswered} description(s) went to the model and none "
                "came back with an answer that could be applied to a row, after asking again "
                "at a quarter of the batch size and again at a quarter of that. This check has "
                "not run over this register - it has not found the register clean. " + _first_reason(verdicts)
                # Why, in the classifier's own terms rather than in a guess made
                # here. "The model would not answer" and "the model answered and
                # the answers named nothing we sent" are one screen and two
                # different places to go and look, and only the second is ours.
            )
            if nothing_answered
            else (
                f"{written} of {len(outstanding)} unread description(s) were read, and are "
                "waiting for you to agree or change them."
                + (
                    f" {unanswered} came back with no answer even after asking again, and are "
                    "still outstanding - nothing was recorded for them."
                    if unanswered
                    else ""
                )
            )
        ),
    }


async def sub_read(
    session: AsyncSession,
    llm: LLMService,
    case_id: uuid.UUID,
    question: Criteria,
    population: Population,
) -> dict:
    """Splits limb (g) into the kinds an auditor argues about separately.

    A second reading of the same words, asked only of the wordings the first one
    put under Article 50(1)(g). It has to be second because it cannot be first:
    which lines are (g) is not known until the first reading has answered.

    (g) is the limb that collects. The other six name what they are about;
    (g) is "anything designated for personal use, or for purposes other than the
    purposes of the economic activity", so on a real register it holds gifts, an
    employee's phone bill, a staff party and a dozen things that fit none of
    those. Twenty transactions under one heading is twenty arguments.

    Nothing here is a finding and nothing here is a provision. A gift is not
    non-deductible for being a gift - the chapeau's re-supply exception reaches
    it like anything else - and "gifts" is not a limb of Article 50, so the
    citation on every row stays (g). This says which argument the auditor is
    having, which is what the limbs do one level up.
    """
    case = await session.get(AuditCase, case_id)
    if case is None:
        raise LookupError("case not found")

    from .deductibility import DEDUCTIBILITY_QUESTION, LIMB_QUESTION, NON_BUSINESS_QUESTION

    rows = await rows_of(session, case_id, population)
    if not rows:
        return {"ran": False, "outcome": Outcome.NOTHING_TO_READ.value, "read": 0, "wordings": 0}

    # The wordings the first reading placed under (g), and only those. A
    # wording it has not answered has no limb yet and is not this question's to
    # ask about; one it placed elsewhere is a different argument entirely.
    first = await receipts.held_for(session, case.taxpayer_id, DEDUCTIBILITY_QUESTION.label)

    # The limbs, before (g) can be divided. Placing a line under a limb is a
    # separate reading from deciding that it engages at all, and it has to be:
    # bundled into one reply the pair asked for a label, a reason, two copied
    # names, a named exclusion and one of seven limbs, and the model on dev
    # answered none of it - sixty-seven of sixty-seven descriptions, at forty
    # lines a call and at ten and at two. The finding does not wait on the
    # grouping now; the grouping happens here, over the lines already found.
    placed = await _place_limbs(session, llm, case, rows, first)

    limbs = await receipts.held_for(session, case.taxpayer_id, LIMB_QUESTION.label)
    wordings = [
        wording
        for wording in receipts.distinct(rows)
        if (read := limbs.readings.get(wording.key)) is not None
        and read.engaged_limb == article_50.NON_BUSINESS_LIMB
    ]
    if not wordings:
        return {
            "ran": True,
            "outcome": Outcome.NOTHING_TO_READ.value,
            "read": 0,
            "wordings": 0,
            "limbs_placed": placed,
            "reason": (
                "No description on this register has been read as expenditure Article 50(1)(g) "
                "reaches, so there is no population to divide."
            ),
        }

    held = await receipts.held_for(session, case.taxpayer_id, NON_BUSINESS_QUESTION.label)
    outstanding = receipts.unread(wordings, held)
    if not outstanding:
        return {
            "ran": True,
            "outcome": Outcome.NOTHING_OUTSTANDING.value,
            "read": 0,
            "wordings": len(wordings),
            "reason": "Every description under (g) already carries a kind.",
        }

    try:
        verdicts = await apply_criteria(
            llm,
            str(case.case_number),
            NON_BUSINESS_QUESTION,
            receipts.as_lines(outstanding),
            await receipts.activities(session, case.taxpayer_id),
        )
    except StandInError as error:
        return {
            "ran": False,
            "outcome": Outcome.NO_MODEL.value,
            "read": 0,
            "wordings": len(wordings),
            "reason": (
                "No model is connected, so the non-business lines cannot be divided into kinds."
                if error.stand_in
                else f"A model answered, but what came back could not be read. {error}"
            ),
        }

    by_key = {verdict.ref: verdict for verdict in verdicts}
    written = 0
    for wording in outstanding:
        verdict = by_key.get(wording.key)
        if verdict is None or not getattr(verdict, "answered", True):
            continue
        if await receipts.record(
            session,
            case.taxpayer_id,
            NON_BUSINESS_QUESTION.label,
            wording,
            verdict,
            prompt_version=_prompt_version(),
        ):
            written += 1
    return {
        "ran": True,
        "outcome": Outcome.READ.value,
        "read": written,
        "wordings": len(wordings),
        "outstanding": len(outstanding),
        "limbs_placed": placed,
    }


async def _place_limbs(session, llm, case, rows, first) -> int:
    """Which limb of Article 50 each engaging line falls under.

    Imported inside, like the questions in ``sub_read`` above and for the same
    reason: the criteria pull in the AI layer, which pulls in the rulebook,
    which reads the question keys back.

    The middle of three readings, and the one that used to be a rider on the
    first. Asked only of the wordings already read as engaging, which is a much
    smaller population than the register and a much simpler question than the one
    it was bundled with: place this line under one of seven named limbs, or under
    none.

    Everything it cannot do leaves the finding standing. No model, an unreadable
    reply, a line it never reaches, a line it reaches and places nowhere - all of
    them end with the line flagged and unplaced, because whether an auditor has
    to look at a purchase is settled by the reading before this one. Grouping
    must not be able to decide whether something is found, which is exactly what
    it could do while the two were one question.
    """
    from .deductibility import LIMB_QUESTION

    engaging = [
        wording
        for wording in receipts.distinct(rows)
        if (read := first.readings.get(wording.key)) is not None and read.engages
    ]
    if not engaging:
        return 0

    held = await receipts.held_for(session, case.taxpayer_id, LIMB_QUESTION.label)
    outstanding = receipts.unread(engaging, held)
    if not outstanding:
        return 0

    try:
        verdicts = await apply_criteria(
            llm,
            str(case.case_number),
            LIMB_QUESTION,
            receipts.as_lines(outstanding),
            await receipts.activities(session, case.taxpayer_id),
        )
    except StandInError:
        # The lines stay flagged and unplaced. A limb nobody established is a
        # division that did not happen, never a finding that did not.
        return 0

    by_key = {verdict.ref: verdict for verdict in verdicts}
    written = 0
    for wording in outstanding:
        verdict = by_key.get(wording.key)
        if verdict is None or not getattr(verdict, "answered", True):
            continue
        if await receipts.record(
            session,
            case.taxpayer_id,
            LIMB_QUESTION.label,
            wording,
            verdict,
            prompt_version=_prompt_version(),
        ):
            written += 1
    return written


async def wordings(
    session: AsyncSession, case_id: uuid.UUID, population: Population
) -> list[receipts.Wording]:
    """Every distinct wording one population of this case carries."""
    return receipts.distinct(await rows_of(session, case_id, population))


async def view(session: AsyncSession, case_id: uuid.UUID, question: Criteria, population: Population) -> dict:
    """The readings for this case, for the screen that settles them.

    One row per wording, with how many lines carry it, what they come to and
    what tax rides on them - because the argument an auditor will have is about
    the money, and thirty descriptions sorted by what they cost is a different
    screen from thirty sorted by accident.
    """
    case = await session.get(AuditCase, case_id)
    if case is None:
        raise LookupError("case not found")

    rows = await rows_of(session, case_id, population)
    wordings = receipts.distinct(rows)
    held = await receipts.held_for(session, case.taxpayer_id, question.label)

    described = []
    for wording in wordings:
        read = held.readings.get(wording.key)
        money = population.money(wording.rows)
        described.append(
            {
                "key": wording.key,
                "wording": wording.text,
                "lines": wording.count,
                "amount": str(money.amount),
                # Empty, not a nil, where the rows state no tax: the zero the
                # money sums to is a figure the file never gave.
                "vat": str(money.tax) if population.states_tax else "",
                "label": read.label.value if read else "",
                "reason": read.reason if read else "",
                "confirmed": bool(read and read.confirmed),
            }
        )

    # Ordered by the tax riding on each, because that is the order an auditor
    # wants to argue in: the medical-insurance contract before the
    # coffee-machine refill, whatever order the file happens to list them.
    # By the value where the rows state no tax, which is the money they do state.
    ranked = "vat" if population.states_tax else "amount"
    described.sort(key=lambda row: abs(Decimal(row[ranked])), reverse=True)
    return {
        "wordings": described,
        "awaiting_review": sum(1 for row in described if row["label"] and not row["confirmed"]),
        "unread": sum(1 for row in described if not row["label"]),
        "not_classified": sum(1 for row in described if not row["confirmed"]),
        "lines": len(rows),
    }


async def groups(
    session: AsyncSession,
    case_id: uuid.UUID,
    question: Criteria,
    population: Population,
    *,
    regroup: Callable[[str, object | None], str] | None = None,
    kinds: dict[str, reading_groups.Kind] | None = None,
    labels: dict[str, str] | None = None,
) -> list[reading_groups.Group]:
    """This population, divided the way the question divides it.

    The same rows :func:`view` describes, assembled into the populations an
    auditor argues about instead of the list of descriptions they are made of.
    Both are kept: a reading is settled per wording, because that is what stops
    two identical descriptions being answered differently, and a decision is
    taken per group, because that is the unit the taxpayer is written to about.

    The money is Python's, as everywhere: the reading says what a line is and
    the rows say what it came to.

    The three keyword arguments are one thing in three parts, passed straight
    through to :func:`reading_groups.assemble`: a question whose own answers are
    not the headings an auditor works says so here. The classification of a chart
    of accounts is the case that needs it - its answers are forty-one roles and
    its headings are the nine comparisons that read them - and it passes them
    rather than getting a branch in this function, because a branch here is how
    the next such question gets a second grouping pipeline.
    """
    case = await session.get(AuditCase, case_id)
    if case is None:
        raise LookupError("case not found")

    rows = await rows_of(session, case_id, population)
    held = await receipts.held_for(session, case.taxpayer_id, question.label)
    # The limb is a reading of its own, read onto the engagement reading so the
    # groups still ask one object which limb it engaged. Only rule 15 has limbs;
    # the other questions are one test and carry none.
    from .deductibility import DEDUCTIBILITY_QUESTION, LIMB_QUESTION

    if question.label == DEDUCTIBILITY_QUESTION.label:
        held = receipts.with_limbs(
            held, await receipts.held_for(session, case.taxpayer_id, LIMB_QUESTION.label)
        )
    overrides = await group_store.overrides_for(session, case_id, question.label)

    def member(row: object, *, wording_key: str = "", reason: str = "") -> reading_groups.Member:
        money = population.money([row])
        return reading_groups.Member(
            row_id=getattr(row, "id", None),
            source_kind=population.source_kind.value,
            # What the row is called on the document it came from. An invoice
            # has a number; an account has a code, and the code is what an
            # evidence request for the entries behind it has to name.
            reference=str(getattr(row, "invoice_number", "") or getattr(row, "gl_account_code", "") or ""),
            occurred_on=getattr(row, "invoice_date", None),
            counterparty=str(getattr(row, "counterparty_name", "") or ""),
            description=str(getattr(row, "description", "") or ""),
            amount=money.amount,
            tax=money.tax,
            wording_key=wording_key,
            reason=reason,
        )

    members: list[tuple[reading_groups.Member, object | None]] = []
    described: set[int] = set()
    for wording in receipts.distinct(rows):
        read = held.readings.get(wording.key)
        for row in wording.rows:
            described.add(id(row))
            members.append(
                (
                    member(row, wording_key=wording.key, reason=read.reason if read else ""),
                    read,
                )
            )

    # Rows the register carries that describe nothing. Not unread - nothing
    # could read them, and no amount of reading will - so they are shown as
    # their own answer rather than counted as work waiting on somebody.
    for row in rows:
        if id(row) in described:
            continue
        members.append(
            (
                replace(
                    member(row, reason="The line carries no description, so nothing can read it."),
                    undescribed=True,
                ),
                None,
            )
        )

    # The limbs, the order and the headings for the keys this module's own
    # question introduces. Rule 15 is the one question whose limbs were
    # established by a second reading rather than declared on the question being
    # grouped, and without saying so here every line the second reading placed
    # under one of Article 50's seven paragraphs collapses into a single heading -
    # which is what it did.
    placed: tuple[str, ...] | None = None
    sequence = None
    if question.label == DEDUCTIBILITY_QUESTION.label:
        from .deductibility import NOT_REACHED_LABELS

        placed = LIMB_QUESTION.limb_keys
        # The article's own order, so the screen reads (a) to (g) as the
        # provision states them rather than largest-first. Everything the article
        # does not state sorts after everything it does.
        sequence = article_50.order_of
        labels = {**NOT_REACHED_LABELS, **(labels or {})}

    groups = reading_groups.assemble(
        question,
        members,
        overrides=overrides,
        regroup=regroup,
        kinds=kinds,
        limbs=placed,
        order=sequence,
        # Where `assemble` looks for the heading of a key it did not produce
        # itself. Named for rule 22's exclusions, which were the first such keys.
        exclusions=labels,
    )

    # Limb (g), divided into the kinds its rows fall into - where a second
    # reading has said what they are. Only for the question that has a (g):
    # rule 16 and rule 22 ask about other things entirely, and a divider that
    # ran over any question would be looking for a limb they do not state.
    if question.label == DEDUCTIBILITY_QUESTION.label:
        from .deductibility import NON_BUSINESS_QUESTION

        kinds = await receipts.held_for(session, case.taxpayer_id, NON_BUSINESS_QUESTION.label)
        by_wording = {
            wording.key: read.engaged_limb
            for wording in receipts.distinct(rows)
            if (read := kinds.readings.get(wording.key)) is not None
        }

        def kind_of(row: reading_groups.Member) -> str:
            """Which kind of (g) this transaction is, or nothing.

            Nothing covers two states and they stay one heading apart from the
            named kinds: a wording the sub-reading has not reached, and one it
            read as engaging (g) without any kind fitting. The first keeps the
            limb's own heading; the second is the residual, which the reading
            names itself.
            """
            found = by_wording.get(row.wording_key)
            if found is None:
                return ""
            if found in article_50.kind_keys():
                return found
            # Read, and none of the named kinds fitted. That is an answer, and
            # it has a heading of its own so it is never mistaken for a line
            # nobody has looked at.
            return article_50.NON_BUSINESS_OTHER

        groups = reading_groups.divide(groups, article_50.NON_BUSINESS_LIMB, kind_of)
    return groups


async def pending(
    session: AsyncSession, case_id: uuid.UUID, question: Criteria, population: Population
) -> int:
    """How many distinct wordings are waiting on the auditor.

    Unread and read-but-unconfirmed are both decisions this case needs and does
    not have, so both count. A screen that counted only the second reported
    nobody waiting on anything over a register nothing had looked at.
    """
    case = await session.get(AuditCase, case_id)
    if case is None:
        return 0
    rows = await rows_of(session, case_id, population)
    if not rows:
        return 0
    held = await receipts.held_for(session, case.taxpayer_id, question.label)
    waiting = 0
    for wording in receipts.distinct(rows):
        read = held.readings.get(wording.key)
        if read is None or not read.confirmed:
            waiting += 1
    return waiting


def _prompt_version() -> str:
    from ..ai import prompts

    return prompts.LINE_CLASSIFICATION.version


__all__ = ["Outcome", "groups", "pending", "run", "view"]
