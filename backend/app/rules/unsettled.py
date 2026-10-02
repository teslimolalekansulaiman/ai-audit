"""What a check read that nobody had settled, recorded as it reads it.

A round may be told to proceed on readings an auditor has not agreed. That is
the auditor's own decision, taken at the warning before the round, and the
alternative was worse: every check that depends on a reading declined, so a case
where nobody had worked through sixty-seven Arabic purchase descriptions
produced a screen of ``NOT_RUN`` and no findings at all.

What it cannot do is let the findings that come back read like findings on
settled facts. ``VAT-MATH-011`` computes blocked input VAT and is in the one
rule family that reaches CRITICAL, and on a round run this way the population it
computed over was chosen by a model's reading of what each description meant.
The arithmetic is still arithmetic. What was tested is not what the finding
would claim.

So the engine records it, and records it the only way that cannot overstate:
**as the check reads it, not as anybody declares it.** A rule asks
:meth:`~app.rules.registry.RuleContext.reading` for a wording or
:meth:`~app.rules.registry.LedgerView.by_role` for an account, and if what comes
back is something nobody settled, that is noted here. Between rules the record
is cleared, so what one check rested on is attributed to that check and to
nothing else - a register's VAT arithmetic reads no descriptions, and tagging it
would be a caveat that lets a real finding be discounted, which is working rule
2b's failure mode in the other direction.

**No sentence is built here.** The words a question is asked with live in
:mod:`app.investigation.readings`, where the screen reads them, and a second
copy in this layer would drift from the first the moment a question was
sharpened. :func:`says` takes those words as an argument and composes one line
from them; what travels with an outcome is the count and the question's key.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum

__all__ = ["Took", "Trusted", "Unsettled", "says"]


class Took(StrEnum):
    """What kind of unsettled answer a check read."""

    #: A distinct wording - a purchase description, a bank narrative - as a
    #: model read it against one question's criteria.
    WORDING = "WORDING"
    #: A trial balance account, as what a model proposed it was for.
    ROLE = "ROLE"


@dataclass(frozen=True, slots=True)
class Trusted:
    """One kind of unsettled answer one check read, and how much of it.

    A count rather than the wordings themselves. Which wordings are outstanding
    is the Readings group's subject and there can be hundreds of them per
    question; what a finding needs to carry is that it rested on some, how many,
    and which question they answered.
    """

    took: Took
    #: The reading question's key, where the answer was a wording. Empty for an
    #: account role, which is not filed under a question of the schedule.
    question: str = ""
    count: int = 0

    def to_json(self) -> dict[str, object]:
        return {"took": self.took.value, "question": self.question, "count": self.count}

    @staticmethod
    def from_json(raw: object) -> Trusted | None:
        """One stored row, or ``None`` where it is not one this version wrote.

        Tolerant on purpose. These are read back out of a round stored by
        whatever version ran it, and a shape this one does not recognise is a
        row to pass over rather than a reason to fail the page that was asking
        what the round found.
        """
        if not isinstance(raw, dict):
            return None
        try:
            took = Took(str(raw.get("took", "")))
        except ValueError:
            return None
        count = raw.get("count", 0)
        return Trusted(
            took=took,
            question=str(raw.get("question", "") or ""),
            count=count if isinstance(count, int) else 0,
        )


@dataclass(slots=True)
class Unsettled:
    """What the checks read that nobody had settled, as they read it.

    One of these per context, shared with the views the context holds, and
    cleared between checks by whichever engine is running them. Mutable and
    deliberately so: it is a record of what happened during a call, which is the
    same thing the evidence grade is derived from everywhere else in this
    repository.
    """

    #: Question key to the distinct wordings taken under it. A set because a
    #: rule reads the same wording once per row carrying it, and a register of
    #: four hundred lines describing eleven things rested on eleven readings.
    wordings: dict[str, set[str]] = field(default_factory=dict)
    #: Accounts taken to be what a model proposed, by their reference.
    roles: set[str] = field(default_factory=set)

    def took_wording(self, question: str, wording: str) -> None:
        self.wordings.setdefault(question, set()).add(wording)

    def took_role(self, reference: str) -> None:
        self.roles.add(reference)

    def clear(self) -> None:
        """Forget it, so the next check's record is the next check's."""
        self.wordings.clear()
        self.roles.clear()

    @property
    def anything(self) -> bool:
        return bool(self.wordings or self.roles)

    def trusted(self) -> tuple[Trusted, ...]:
        """What was taken, in the order it is read: the wordings, then the chart."""
        found = [
            Trusted(took=Took.WORDING, question=question, count=len(wordings))
            for question, wordings in sorted(self.wordings.items())
            if wordings
        ]
        if self.roles:
            found.append(Trusted(took=Took.ROLE, count=len(self.roles)))
        return tuple(found)


def says(trusted: Trusted, asking: str = "") -> str:
    """One line an auditor can read, given the question's own words.

    ``asking`` is the question as :mod:`app.investigation.readings` states it,
    passed in rather than looked up: this module is under ``app.rules`` and the
    questions belong to the layer that asks them. Absent, the line says the same
    thing without naming the question - thinner, and still true.
    """
    if trusted.took is Took.ROLE:
        return (
            f"{trusted.count} trial balance account(s) were taken to be what a model proposed "
            "they were for. Nobody has settled those."
        )
    said = f"{trusted.count} wording(s) were taken as a model read them"
    if asking:
        return f"{said}, on the question of {_mid_sentence(asking)}. Nobody has settled those."
    return f"{said}, and nobody has settled those."


def _mid_sentence(asking: str) -> str:
    """A question's clause, set inside another sentence rather than opening one.

    The first letter only, and only where it begins an ordinary word. A question
    is phrased "Whether its input tax is restricted", which reads wrong
    capitalised mid-sentence - and a blanket lower-casing would turn an article
    number or "VAT" in some later question into something that reads as though
    the platform did not know what either was. The same shallow treatment
    :func:`app.investigation.ask_drafting._asked_for` gives a remediation, for
    the same reason.
    """
    clause = " ".join(asking.split()).rstrip(".?!").strip()
    if clause[:2].isalpha() and not clause[:2].isupper():
        clause = clause[:1].lower() + clause[1:]
    return clause
