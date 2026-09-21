"""Whether what a business buys is what a business selling those things buys.

Rule 16, Article 49. The schedule states it as:

    Assess whether the nature of the taxpayer's purchases is consistent with
    the nature of its supplies. For example, compare purchases with the
    business activity and related sales, identify subcontracting purchases with
    no corresponding sales through trend analysis, and assess material
    deviations in the current purchase ratio versus prior/comparable periods
    and sales.

    If the nature of purchases is not reflected in sales or is not proportionate
    to the level of sales, raise an observation.

Three tests in one sentence, and only one of them is a reading. The ratio
against prior periods is arithmetic over data this platform does not hold until
a second period is on the case, and the proportion against the level of sales
is arithmetic it can do without asking anybody. What no arithmetic settles is
the first: whether a line describes something this business would be buying at
all. That is what this question asks, and it says so rather than implying the
whole rule is covered.

**It is a different question from rule 15's, asked of the same words.** A
fire-alarm system is not restricted expenditure and is entirely coherent for a
school. A subcontract for building work is not restricted either, and on a
school's register it is the line worth asking about. Storing one answer for
both would settle each with the other's verdict.

**And it concludes nothing.** Article 49 raises an observation; it does not
disallow. A purchase that does not obviously relate to what a taxpayer sells
has an explanation more often than not - a new site, a line of business not yet
selling, a cost recharged to a related company. The reading says which lines
need that explanation asked for, which is what the rule asks an auditor to do.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import replace

from ..ai.criteria import Criteria
from .questions import COHERENCE_QUESTION_KEY

COHERENCE_QUESTION = Criteria(
    label=COHERENCE_QUESTION_KEY,
    obligation=(
        "A taxpayer's purchases are being read against what that taxpayer sells. Purchases that "
        "do not relate to the supplies a business makes are not evidence of wrongdoing and are "
        "not disallowed by this: they are the lines an auditor asks about, because the "
        "explanation for them is not in the register. This reading settles nothing. It says "
        "which lines have to be put to the taxpayer."
    ),
    criteria=(
        "The line describes something an auditor would have to ask about, because it is not "
        "what a business making these supplies would be expected to buy: goods or services of a "
        "kind that belong to a different trade; work bought in that no supply this taxpayer "
        "makes appears to use; something bought for premises, equipment or an activity that does "
        "not appear in what is sold; or a purchase that would only make sense if the business "
        "did something the sales do not show it doing."
    ),
    disqualifying=(
        "The line describes something plainly used in making the supplies this taxpayer sells, "
        "or in running the premises and staff that make them.",
        "The line describes an overhead any business of any kind incurs - utilities, rent, "
        "insurance, telephone, cleaning, security, professional fees, bank charges, software. "
        "These say nothing about what a business sells and are not what this rule is looking "
        "for.",
        "The line describes something the established facts below already account for, whether "
        "or not it appears in the sales.",
    ),
)


def question_for(
    activities: Iterable[str] = (), sells: Iterable[str] = (), shown: int = 0, total: int = 0
) -> Criteria:
    """The coherence question, told what this taxpayer actually does.

    The question is unanswerable without this. "Consistent with the nature of
    its supplies" asks a reader to compare a purchase against supplies they
    have not been shown, and a reader asked to apply a test against a fact
    nobody gave them can only answer by ignoring it - which is how seventy
    deposits whose own words said "internal transfer" came back as
    consideration for a supply.

    Two facts, because neither alone is enough. The registered activity says
    what the taxpayer is licensed to do, which can be years stale and is often
    a code nobody reads. The sales register says what they actually sold in
    this period, which is the thing the rule names - and which a registration
    code cannot substitute for.

    **The sample declares itself a sample.** A register of four thousand lines
    cannot be put in a prompt, so the largest distinct wordings go in and the
    count says how many were left out. A closed list presented as the whole of
    what a taxpayer sells would have the reader call every unlisted purchase
    incoherent, which is rule 1's failure mode with the vocabulary on the other
    side of the question.
    """
    named = tuple(dict.fromkeys(item.strip() for item in activities if item and item.strip()))
    sold = tuple(dict.fromkeys(item.strip() for item in sells if item and item.strip()))

    established: list[str] = []
    if named:
        established.append(f"The taxpayer is registered for these activities: {', '.join(named)}.")
    if sold:
        established.append(
            "What the sales register shows this taxpayer actually selling in the period"
            + (
                f", being the {shown} largest of {total} distinct descriptions - treat this as a "
                "sample and not as the whole of what they sell"
                if total > shown
                else ""
            )
            + f": {'; '.join(sold)}."
        )
    return replace(COHERENCE_QUESTION, established=tuple(established))


#: How many distinct sales wordings go into the prompt.
#:
#: Enough that a reader can see what this business does, few enough that a
#: register of four thousand lines does not crowd out the lines being read. The
#: largest by value, because what a business mostly sells is what makes a
#: purchase coherent or not - and whatever is left out is counted and said.
SALES_SHOWN = 40


async def asked_of(session, case_id) -> Criteria:
    """The coherence question for this case, with what the taxpayer sells.

    Returns the bare question where no sales register is attached. That is not
    a failure and it is not silent: the criteria say plainly that nothing is
    established, and the classifier is told a line turning on an unestablished
    fact is UNCLEAR - so a case with no sales register reports wordings it
    could not place rather than a page of confident incoherence findings drawn
    from a comparison nobody could make.
    """
    from ..models import AuditCase
    from . import receipts
    from .populations import SALES, rows_of

    case = await session.get(AuditCase, case_id)
    if case is None:
        return COHERENCE_QUESTION

    wordings = receipts.distinct(await rows_of(session, case_id, SALES))
    # Largest first: what a business mostly sells is what makes a purchase
    # coherent or not, and a sample taken off the top of the file would be
    # whatever the export happened to sort by.
    by_value = sorted(wordings, key=lambda w: abs(SALES.money(w.rows).amount), reverse=True)
    return question_for(
        await receipts.activities(session, case.taxpayer_id),
        [wording.text for wording in by_value[:SALES_SHOWN]],
        shown=min(len(by_value), SALES_SHOWN),
        total=len(by_value),
    )


__all__ = [
    "COHERENCE_QUESTION",
    "COHERENCE_QUESTION_KEY",
    "SALES_SHOWN",
    "asked_of",
    "question_for",
]
