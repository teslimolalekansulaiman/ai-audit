"""The rules that reach their answer by reading, and the provisions behind them.

Several checks on this platform cannot conclude from arithmetic. Whether a
purchase is hospitality, whether a deposit is a movement between the taxpayer's
own accounts - none of that is in a column, and the keyword list that pretended
otherwise read a register of seventy-eight Arabic descriptions and matched none
of them. So the reading is done, the auditor settles it, and only then does the
check speak.

**Nothing here is written from memory.** The rule number, its text, what
follows where it applies and the articles behind it all come from
:mod:`app.domain.rule_schedule`, which is a transcription of the schedule an
auditor works to and names the document it was copied from. This module adds
only what the schedule cannot know: which population the platform puts the rule
to, which check consumes the answers, and what each answer does to that check.

That division is the whole of why :mod:`app.domain.legal_basis` is empty.
Citations used to be made by searching the corpus for a flag's topic words, and
two runs over identical evidence cited differently: a zero-rating evidence
question was founded on the rule about time of supply, because both mention
exports. A citation is a legal judgement, made once, by the people who wrote the
schedule. What is absent from the schedule stays absent here.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import cache

from ..domain import rule_schedule
from .questions import DEDUCTIBILITY_QUESTION_KEY, RECEIPT_QUESTION_KEY

#: Where every citation below comes from, recorded so the transcription can be
#: checked against its source rather than taken on trust.
SCHEDULE = rule_schedule.SOURCE


@dataclass(frozen=True, slots=True)
class Answer:
    """One thing the auditor can say, and what it does to the check.

    The effect is the half that was missing. Three buttons that state no
    consequence are three buttons pressed at random, and an auditor who agrees
    sixty-seven readings without being told that a round has to run afterwards
    concludes the platform ignored them.
    """

    value: str
    label: str
    effect: str


@dataclass(frozen=True, slots=True)
class ReadingRule:
    """One rule an auditor knows by number, and the question behind it.

    The rule half is the schedule's row, held rather than copied, so a screen
    cannot drift from the document it claims to be quoting. The rest is what
    this platform does with it.
    """

    #: The schedule's own row: the number, the text, the action, the articles.
    row: rule_schedule.ScheduleRow
    #: The question key its readings are stored under.
    key: str
    #: What the platform calls the check. Ours, not the schedule's.
    title: str
    #: What the criteria are read against, and the check the readings feed.
    population: str
    feeds: str
    answers: tuple[Answer, ...]

    @property
    def number(self) -> str:
        return self.row.number

    @property
    def instrument(self) -> str:
        return rule_schedule.INSTRUMENT if self.row.articles else ""

    @property
    def article(self) -> str:
        """The articles as one phrase, or nothing where the schedule names none."""
        if not self.row.articles:
            return ""
        if len(self.row.articles) == 1:
            return self.row.articles[0]
        numbers = [a.removeprefix("Article ") for a in self.row.articles]
        return f"Articles {' and '.join(numbers)}"

    @property
    def rule_text(self) -> str:
        return self.row.rule

    @property
    def action(self) -> str:
        return self.row.action

    @property
    def reference(self) -> str:
        """The citation as it appears on screen and in a letter."""
        return self.row.reference


_SETTLE = (
    Answer(
        "ENGAGES",
        "Worth looking at",
        "Joins the finding, with its value and the tax on it.",
    ),
    Answer(
        "NOT_ENGAGED",
        "Ordinary business input",
        "Counted as examined and clean, which is what makes the check's pass real.",
    ),
    Answer(
        "UNCLEAR",
        "Could not tell",
        "Counted neither way. The check reports it as something it could not classify.",
    ),
)

_DEPOSITS = (
    Answer(
        "ENGAGES",
        "Payment for a supply",
        "Stays in the comparison against declared sales.",
    ),
    Answer(
        "NOT_ENGAGED",
        "Not a supply",
        "Comes out of the comparison, under what it was read as.",
    ),
    Answer(
        "UNCLEAR",
        "Could not tell",
        "Neither compared nor excluded. It becomes the width of the band the bridge reports.",
    ),
)


@cache
def rules() -> tuple[ReadingRule, ...]:
    """The rules that are settled by reading, in the schedule's own order.

    Every rule the platform can put to an auditor is here whether or not this
    case holds its population; :func:`view` is what says which of them this case
    can work. A rule dropped from the list because its document is missing would
    be a check nobody can see was not run, which is the false pass the whole
    engine is built to refuse.
    """
    return (
        ReadingRule(
            row=rule_schedule.row("15"),
            key=DEDUCTIBILITY_QUESTION_KEY,
            title="Purchases whose input tax may be restricted",
            population="Purchase register descriptions, one reading per distinct wording",
            feeds="PR-BLK-001, which raises the issue 'Purchases that may not be deductible'",
            answers=_SETTLE,
        ),
        ReadingRule(
            row=rule_schedule.row("22"),
            key=RECEIPT_QUESTION_KEY,
            title="Bank deposits compared with declared sales",
            population="Bank statement credit descriptions, one reading per distinct wording",
            feeds="The deposits-against-sales bridge on the Reconciliation tab",
            answers=_DEPOSITS,
        ),
    )


def rule_for(key: str) -> ReadingRule | None:
    """The rule a question key belongs to, or nothing where none claims it."""
    return next((rule for rule in rules() if rule.key == key), None)


__all__ = ["Answer", "ReadingRule", "SCHEDULE", "rule_for", "rules"]


async def view(session, case_id) -> list:
    """Each rule with this case's counts, and why one cannot be worked.

    Model-free by construction: it reads what is stored and asks nothing.

    **The counts are the services' own.** How many decisions are outstanding is
    ``pending()``, the same function the tab badge and the section chip call,
    rather than a third tally computed here from the rows. Recomputing it looked
    harmless and is not: one of the two has a rule this screen could not have
    guessed - a deposit reading that names an account nobody has established is
    outstanding even though the reading itself is agreed, which is how a screen
    once said "All settled" over five such accounts and three hundred and
    sixty-eight million riyals. Numbers that disagree across screens are worse
    than a number nobody shows.

    A rule whose population is not on the case is shown, not hidden, and says
    which document would buy it. "No bank statement is attached" is something an
    auditor can act on; a rule quietly absent is a coverage claim nobody can
    check.
    """
    from . import deductibility_service, receipts_service
    from . import schemas as S

    # What settles each rule, and what its absence means. The service owns both
    # the count and the rows; this only says which service belongs to which rule.
    services = {
        DEDUCTIBILITY_QUESTION_KEY: (
            deductibility_service,
            "No purchase register is attached to this case.",
        ),
        RECEIPT_QUESTION_KEY: (
            receipts_service,
            "No bank statement is attached to this case.",
        ),
    }

    found = []
    for rule in rules():
        service, absent = services.get(rule.key, (None, ""))
        held = await service.view(session, case_id) if service else {}
        wordings = held.get("wordings") or []
        found.append(
            S.ReadingRuleOut(
                number=rule.number,
                key=rule.key,
                title=rule.title,
                instrument=rule.instrument,
                article=rule.article,
                rule_text=rule.rule_text,
                action=rule.action,
                population=rule.population,
                feeds=rule.feeds,
                available=bool(wordings),
                unavailable_reason="" if wordings else absent,
                awaiting=await service.pending(session, case_id) if service else 0,
                settled=sum(1 for row in wordings if row.get("confirmed")),
                answers=[
                    S.ReadingAnswer(value=a.value, label=a.label, effect=a.effect) for a in rule.answers
                ],
            )
        )
    return found
