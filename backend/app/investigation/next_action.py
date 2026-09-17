"""What to do about one issue, and why. Derived, never asked of a model.

The panel gives an auditor four actions: confirm it as a finding, close it as
not a finding, ask the taxpayer for a document, or ask them a question. Four
buttons with nothing to choose between them is a worse screen than two, so each
issue arrives with one of them marked as the thing to do and a sentence saying
why.

Two rules govern how that sentence is produced, and both are the repository's.

**It is computed, not rated.** Every branch below reads something the round
already recorded - whether the population survived, whether what was asked for
came back, whether a document was proposed and what it would prove - and returns
an action with the reason that produced it. No model is consulted and no
confidence is attached. A "HIGH" is not something an auditor can disagree with;
"the invoices you asked for arrived and the population did not move" is.

**It recommends, and settles nothing.** The engine reaches three of the four,
and never CONFIRM_FINDING on its own authority - that is why
:class:`RecommendedAction` is a separate vocabulary from the decision. Marking
an action as recommended changes the order the auditor reads them in and
nothing else; every button stays live, and a recommendation that is ignored is
not an error.

The fifth answer is the one that keeps this honest. An issue with an ask
already outstanding gets AWAIT_REPLY: the thing to do about it has been done,
and recommending it again would have the auditor write to the taxpayer twice
about a question they have not had time to answer.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from ..domain.documents import DOCUMENT_KIND_LABELS, DocumentKind
from .enums import RecommendedAction, RecommendedOutcome
from .reassessment import Reassessment

__all__ = ["Proposed", "Recommendation", "recommend"]


@dataclass(frozen=True, slots=True)
class Proposed:
    """A document the evidence plan proposed for this issue, and what it shows.

    Passed in rather than queried here so this module stays a pure function of
    what it is given: the same inputs produce the same recommendation, which is
    what makes it testable without a database and reproducible in a report.
    """

    document_kind: DocumentKind
    proves: str = ""


@dataclass(frozen=True, slots=True)
class Recommendation:
    """One action, the reason for it, and the document it names where it names one."""

    action: RecommendedAction
    because: str
    #: Set only on ASK_FOR_DOCUMENT. What the auditor would be asking for, so
    #: the button can name it rather than opening an empty picker.
    document_kind: DocumentKind | None = None

    @property
    def is_an_ask(self) -> bool:
        return self.action in (
            RecommendedAction.ASK_FOR_DOCUMENT,
            RecommendedAction.ASK_FOR_INFORMATION,
        )


def _label(kind: DocumentKind) -> str:
    return DOCUMENT_KIND_LABELS.get(kind, kind.value)


def recommend(built: Reassessment, proposed: Sequence[Proposed] = ()) -> Recommendation:
    """The action to take on one issue, from what the round recorded about it.

    Read top to bottom: the branches are in the order an auditor would rule
    them out, and the first that holds wins.
    """
    # 1. The issue is not there any more. Whatever it was raised on has gone,
    #    and asking the taxpayer about a population of nothing wastes a round.
    if built.recommended is RecommendedOutcome.CLEAR_ISSUE:
        if built.delta.records_after == 0 and not built.first_seen:
            return Recommendation(
                RecommendedAction.NOT_A_FINDING,
                f"Nothing is left of this: it was raised on {built.delta.records_before} record(s) "
                "and none of them survives the current round.",
            )
        return Recommendation(
            RecommendedAction.NOT_A_FINDING,
            "This resolved between rounds, so there is nothing outstanding to put to the taxpayer.",
        )

    # 2. Something was asked and has not come back. The thing to do has been
    #    done, and doing it again is a second letter about the same question.
    waiting = [item for item in built.evidence if not item.answered]
    if waiting:
        named = ", ".join(dict.fromkeys(item.kind_label for item in waiting))
        return Recommendation(
            RecommendedAction.AWAIT_REPLY,
            f"Already asked, and the answer is not back yet: {named}.",
        )

    # 3. Everything asked about it arrived and the issue is still standing.
    #    That is the case for putting it to somebody - and only the auditor may.
    if built.recommended is RecommendedOutcome.PROPOSE_FINDING:
        return Recommendation(
            RecommendedAction.CONFIRM_FINDING,
            f"Everything asked about this came back and {built.delta.records_after} record(s) "
            "still stand outside what the evidence explains.",
        )

    # 4. Nothing has been asked yet. Which of the two asks it is turns on
    #    whether a document would settle it: where the evidence plan named one,
    #    that document is the shortest route, and where it named none the
    #    figures are established and what is missing is the reason for them.
    if proposed:
        first = proposed[0]
        proves = f" It would show {first.proves.rstrip('.').lower()}." if first.proves else ""
        return Recommendation(
            RecommendedAction.ASK_FOR_DOCUMENT,
            f"Nothing has been asked about this yet, and {_label(first.document_kind).lower()} "
            f"would settle it.{proves}",
            document_kind=first.document_kind,
        )

    return Recommendation(
        RecommendedAction.ASK_FOR_INFORMATION,
        "The figures are established and no document on the taxonomy would settle this. What is "
        "missing is the taxpayer's own account of it.",
    )
