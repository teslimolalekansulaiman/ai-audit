"""Asking the corpus questions, in a conversation rather than one at a time.

The retrieval console could already answer a question about the regulations.
What it could not do is take a second one. *Does Article 53 require the
supplier's name?* returns a grounded answer; *what about the exceptions?*
returns nothing, because the corpus is searched with that sentence and nothing
else, and that sentence is about exceptions to nothing.

Which is the whole problem this module solves, and the reason it is not thirty
lines of history-threading. A conversation over a retrieval system fails in one
place - the follow-up - and everything here is about that place.

**A follow-up is turned into a standalone question before anything is
searched.** Resolving "it" against what was said two turns ago is a language
task, so a model does it; deciding what may then be searched for is not, so
Python does that. The rewrite is one cheap call whose entire output is a
question, and it is shown to the auditor rather than kept behind the answer -
when the wrong provision comes back, the first thing worth knowing is whether
the platform went looking for the wrong thing.

**The rewrite may not introduce a provision nobody named.** This is the failure
that makes a conversational layer worse than no conversational layer. Asked to
make *what about the exceptions?* standalone, a model will happily produce
*what are the exceptions in Article 53(2)* - and that number then drives the
exact-match arm of retrieval, so the answer is grounded, cited, confidently
correct about a provision the auditor never asked about and nobody mentioned.
So the rewrite is checked against what was actually said, with the same
function the case chat uses on its own answers, and a rewrite that reaches for
a new article is discarded in favour of the question as typed.

**Continuity is not evidence.** Earlier turns are sent for readability, and
every regulatory statement still has to come from an extract retrieved for the
question being answered now. An article quoted three questions ago is
conversation, not a source, and the citation gate is the same one
:mod:`app.rag.answering` applies everywhere else - reused rather than
reimplemented, because it is the last thing between an auditor and an invented
article number.

**There is no case here, and the answer says so.** This asks what the law says.
Nothing about a taxpayer is in front of it, no figure is computed, and no
conclusion about compliance is available to it - those live on a case, behind
the guards that a case has. What it will say is which version of an instrument
it read, because with no audit period to bind to, "the regulations" means
whichever text is currently in force, and that is a fact about the answer
rather than a detail.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..ai import prompts
from ..ai.guards import provisions
from ..llm import CallContext, LLMService, ModelRole
from . import answering, indexing, retrieval
from .config import RagSettings
from .models import RegulationChatMessage

#: Turns of the conversation the model is shown. Six, matching the case chat:
#: enough to follow a follow-up, not so much that the first answer keeps
#: shaping the eighth.
HISTORY_TURNS = 6

#: Passages retrieved for one question. Larger than the console's default,
#: because a conversation asks broader questions than a targeted lookup and the
#: cost of retrieving one provision too many is a longer prompt, while the cost
#: of one too few is an answer that says the corpus does not cover something it
#: does.
TOP_K = 8

#: Said when the corpus holds nothing. Distinct from a question the corpus does
#: not answer, and the difference is the whole point of saying it: one means go
#: and look somewhere else, the other means go and load an instrument.
NO_CORPUS = (
    "No regulations are loaded, so there is nothing here to answer from. Load an instrument on "
    "the 'Load a regulation' tab and its articles become answerable here."
)

#: Openers, for a thread with nothing in it yet.
#:
#: Deliberately about the shape of a question rather than about any provision. A
#: suggestion naming an article would be this module asserting the corpus holds
#: it, on a screen whose entire purpose is to say what the corpus does and does
#: not hold - and the suggestion would read as a fact on a deployment where that
#: instrument was never loaded.
SUGGESTIONS: tuple[str, ...] = (
    "What has to appear on a tax invoice?",
    "When is input tax not deductible?",
    "How is the place of supply decided for services?",
    "What are the rules on issuing a credit note?",
)


@dataclass(slots=True)
class Resolved:
    """A question as it will be searched for, and what was done to it."""

    question: str
    #: What the rewrite says it brought across from the conversation. Empty
    #: where the question already stood on its own.
    carried: str = ""
    #: True where the question reached here unchanged - either because it
    #: needed nothing, or because the rewrite was refused.
    verbatim: bool = True
    #: Why a rewrite was discarded, where one was. Reported rather than
    #: swallowed: a model reaching for an article nobody named is a defect
    #: worth seeing.
    refused: str = ""


@dataclass(slots=True)
class Reply:
    """One answer, and everything an auditor needs to weigh it."""

    question: str
    asked_as: Resolved
    answer: answering.Answer | None = None
    #: Present where the reply was produced without a model call at all.
    declined: str = ""
    notes: list[str] = field(default_factory=list)

    @property
    def body(self) -> str:
        if self.declined:
            return self.declined
        return self.answer.text if self.answer else answering.NO_SUPPORT

    @property
    def answered(self) -> bool:
        return bool(self.answer and self.answer.answered)


# ------------------------------------------------------- making it standalone
def render(history: Sequence[RegulationChatMessage]) -> str:
    """The recent conversation, oldest first, as the model reads it."""
    recent = list(history)[-HISTORY_TURNS:]
    return "\n\n".join(f"{_who(message.role)}: {message.body}" for message in recent)


def _who(role: str) -> str:
    return "Auditor" if role == "auditor" else "Platform"


def accept(raw: str, *, question: str, said: str) -> Resolved:
    """The rewritten question, or the original where the rewrite overreached.

    Separate from the call so the guard can be tested against a reply without a
    model - which is the only way to establish that a rewrite reaching for an
    article nobody named is actually discarded rather than merely discouraged
    in a prompt.

    ``said`` is everything the auditor and the platform have put in the
    conversation, including this question. A provision named there is one
    somebody named, and carrying it into the rewrite is the rewrite doing its
    job. A provision named nowhere is one the model supplied, and it would go
    straight into the exact-match arm of retrieval.
    """
    try:
        payload = json.loads(raw)
    except (TypeError, ValueError):
        return Resolved(question=question, refused="The rewrite could not be read as the shape asked for.")
    if not isinstance(payload, dict):
        return Resolved(question=question, refused="The rewrite could not be read as the shape asked for.")

    rewritten = " ".join(str(payload.get("question") or "").split())
    if not rewritten:
        return Resolved(question=question, refused="The rewrite came back empty.")

    introduced = sorted(provisions(rewritten) - provisions(said))
    if introduced:
        named = ", ".join(f"Article {number}" for number in introduced)
        return Resolved(
            question=question,
            refused=(
                f"The question was rewritten to name {named}, which nothing in this conversation "
                "mentioned. The rewrite was discarded and the question searched as it was typed."
            ),
        )

    if rewritten.casefold() == " ".join(question.split()).casefold():
        return Resolved(question=rewritten)
    return Resolved(
        question=rewritten,
        carried=" ".join(str(payload.get("carried") or "").split())[:200],
        verbatim=False,
    )


async def standalone(
    llm: LLMService,
    *,
    question: str,
    history: Sequence[RegulationChatMessage],
) -> Resolved:
    """Turns a follow-up into something the corpus can be searched with.

    The first question in a conversation is already standalone and costs no
    call. Every later one gets the rewrite, because whether a question needs one
    is not decidable by looking at it: *and the penalty?* obviously does, *does
    that apply to imports too?* obviously does, and *what does Article 53 say*
    asked as a fourth turn obviously does not - but so does *what about
    services*, which reads standalone and is not.
    """
    text = " ".join((question or "").split())
    if not history:
        return Resolved(question=text)

    transcript = render(history)
    try:
        result = await llm.complete(
            role=ModelRole.RAG_GENERATION,
            messages=prompts.REGULATORY_FOLLOW_UP.render(conversation=transcript, question=text),
            json_output=True,
            context=CallContext(
                agent=prompts.REGULATORY_FOLLOW_UP.name,
                case_id=None,
                prompt_version=prompts.REGULATORY_FOLLOW_UP.version,
            ),
        )
    except Exception:  # noqa: BLE001 - the transport's own failures, whatever they are
        # A failed rewrite costs the rewrite and not the answer. The question as
        # typed still retrieves something on any turn that did not need
        # resolving, and a standalone question is most of them - so letting this
        # raise would turn a degraded follow-up into no answer at all, on
        # questions the platform could have answered.
        return Resolved(
            question=text,
            refused=(
                "The follow-up could not be read against the conversation, so it was searched as "
                "it was typed. A question that relied on an earlier turn may have retrieved less "
                "than it should."
            ),
        )
    return accept(result.text, question=text, said=f"{transcript}\n\n{text}")


# ------------------------------------------------------------------ answering
async def converse(
    session: AsyncSession,
    llm: LLMService,
    *,
    question: str,
    history: Sequence[RegulationChatMessage] = (),
    settings: RagSettings | None = None,
    period_start: date | None = None,
    period_end: date | None = None,
) -> Reply:
    """One turn: make the question standalone, retrieve for it, answer from that.

    No period by default, and that is the honest default rather than a missing
    feature. A question asked on this screen is about the regulations rather than
    about a case, so there is no audit period to bind to, and
    :func:`app.rag.versioning.resolve` already says what it does with none - it
    takes the version currently in force and reports which. A case's own
    questions go through the case chat, which binds to that case's period.
    """
    text = " ".join((question or "").split())
    if not text:
        return Reply(
            question="",
            asked_as=Resolved(question=""),
            declined="Ask me something about the regulations this platform holds.",
        )

    # Checked before the rewrite, not after the retrieval. An empty corpus
    # already degrades honestly further down - nothing is retrieved, so nothing
    # is cited - but what it says there is `NO_SUPPORT`, which means "no
    # provision was identified for this question". On a deployment with nothing
    # loaded that sentence is true and useless: it reads as a gap in the law
    # rather than a gap in the installation, and it would say the same thing to
    # every question ever asked.
    if not await indexing.all_versions(session):
        return Reply(question=text, asked_as=Resolved(question=text), declined=NO_CORPUS)

    asked_as = await standalone(llm, question=text, history=history)
    request = retrieval.Request(
        query=asked_as.question,
        tax_period_start=period_start,
        tax_period_end=period_end,
        top_k=TOP_K,
    )
    reply = Reply(question=text, asked_as=asked_as)
    if asked_as.refused:
        reply.notes.append(asked_as.refused)

    reply.answer = await answering.answer(
        session,
        llm,
        request,
        settings=settings,
        template=prompts.REGULATORY_CHAT,
        extra_fields={"conversation": _for_prompt(history)},
    )
    reply.notes.extend(reply.answer.notes)
    return reply


def _for_prompt(history: Sequence[RegulationChatMessage]) -> str:
    """The conversation as a prompt field, or nothing at all.

    Empty on the first question rather than a heading with nothing under it: a
    labelled empty section reads to a model as a conversation that happened and
    was withheld.
    """
    if not history:
        return ""
    return f"The conversation so far:\n{render(history)}\n\n"


# ---------------------------------------------------------------- persistence
async def history(session: AsyncSession, *, limit: int = 60) -> list[RegulationChatMessage]:
    """The conversation, oldest first.

    One conversation rather than one per auditor, and kept in the database
    rather than the browser. What the corpus was asked and what it answered is
    how the platform's regulatory layer was checked: an answer that turned out
    to be wrong has to be findable afterwards, together with the provisions it
    rested on.
    """
    rows = (
        (
            await session.execute(
                select(RegulationChatMessage).order_by(RegulationChatMessage.seq.desc()).limit(limit)
            )
        )
        .scalars()
        .all()
    )
    return list(reversed(rows))


def record(session: AsyncSession, reply: Reply, *, actor: str = "Auditor") -> None:
    """Both halves of one exchange, as two rows.

    The question is stored as the auditor typed it and the rewrite beside it, so
    the thread reads back as the conversation that happened rather than as the
    queries the platform composed from it.
    """
    session.add(
        RegulationChatMessage(
            role="auditor",
            body=reply.question,
            asked_as="" if reply.asked_as.verbatim else reply.asked_as.question,
            carried=reply.asked_as.carried,
            actor=actor or "Auditor",
        )
    )
    answer = reply.answer
    session.add(
        RegulationChatMessage(
            role="platform",
            body=reply.body,
            answered=reply.answered,
            citations=list(answer.citations) if answer else [],
            cited=_cited(answer),
            rejected_citations=list(answer.rejected_citations) if answer else [],
            stated_versus_inferred=list(answer.stated_versus_inferred) if answer else [],
            retrieval_confidence=answer.retrieval_confidence.value if answer else "NONE",
            retrieval_basis=answer.retrieval_basis if answer else "",
            versions=_versions(answer),
            notes=list(reply.notes),
            model=answer.model if answer else "",
            prompt_version=answer.prompt_version if answer else "",
            actor="Platform",
        )
    )


async def clear(session: AsyncSession) -> None:
    """Empties the thread. The corpus and its record of what was loaded stay."""
    await session.execute(delete(RegulationChatMessage))


def _cited(answer: answering.Answer | None) -> list[dict]:
    """The provisions the answer relied on, as an auditor refers to them.

    Stored beside the identifiers rather than instead of them, and stored rather
    than resolved when the thread is read. Both halves matter.

    A citation identifier is what makes an answer checkable - it resolves to the
    exact passage, in that language, in that version - and it is unreadable:
    ``VAT_IR_ART3_P1_AR_V2025`` on a screen asks an auditor to decode a string
    to find out which article they were just told about. The reference is the
    same fact in their own words, and it was on every retrieved passage all
    along.

    Kept on the row because the corpus moves. An instrument can be reloaded, a
    version superseded, an article renumbered by an amendment - and a reference
    resolved at read time would then describe a passage this answer never saw.
    The same reason the version is stored: what the answer rested on is a fact
    about the answer, not a lookup.
    """
    if answer is None or answer.result is None:
        return []
    kept = set(answer.citations)
    return [
        {
            "citation_id": evidence.citation_id,
            "reference": evidence.reference,
            "article": evidence.article_label or str(evidence.article_number or ""),
            "document": evidence.document_title or evidence.document_code,
        }
        for evidence in answer.result.evidence
        if evidence.citation_id in kept
    ]


def _versions(answer: answering.Answer | None) -> list[dict]:
    """Which text the answer was read out of, per instrument.

    Carried onto the row because it is the one thing about a corpus answer that
    is not recoverable from the answer: the same question against the 2021 and
    the 2024 text of one instrument can have two correct answers, and a thread
    that does not say which was searched cannot be checked six months later.
    """
    if answer is None or answer.result is None:
        return []
    return [
        {
            "document": choice.document_code,
            "title": choice.document_title,
            "version": choice.version,
            "language": choice.language,
            "basis": choice.basis,
            "uncertain": choice.uncertain,
        }
        for choice in answer.result.versions.choices
    ]
