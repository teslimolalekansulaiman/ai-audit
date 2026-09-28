"""What the assistant is allowed to say, and what happens when it says otherwise.

The five conversation rows of §17:

    case status              Answer reflects persisted status and cites
                             sources/state
    explain reconciliation   Uses the deterministic calculation result; does
                             not invent an alternate number
    regulation               Cites the approved corpus; no fabricated article
    request rationale        Explains the linked issue and why it was requested
    malformed LLM output     Safe error; raw JSON / chat wrapper not rendered

The machinery for all five is built - figures are computed before generation,
the output is checked against the case afterwards, unparseable replies become a
refusal, and citations are filtered to what resolves. None of it was pinned by a
test named for the guarantee, which is how a guarantee quietly stops holding: a
prompt is reworded, a branch is refactored, everything still passes, and the
assistant starts answering from its own memory.

Each test below drives a model that says exactly the wrong thing, because the
only way to show a guard works is to make it fire.
"""

from __future__ import annotations

import json
import uuid
from decimal import Decimal

import pytest

from app.ai import chat
from app.ai.context import (
    CaseContext,
    CaseFacts,
    DocumentFacts,
    EvidenceRef,
    Observation,
    RefKind,
    Unit,
)
from app.llm import InMemoryTraceSink, LLMService, LLMSettings
from app.llm.adapters.base import LLMAdapter
from app.llm.types import CompletionResult, EmbeddingResult, TokenUsage

pytestmark = pytest.mark.anyio


class Scripted(LLMAdapter):
    """A model that says whatever the test needs it to say.

    The echo adapter cannot be made to misbehave, and a guard nobody has seen
    fire is a guard nobody knows works.
    """

    name = "scripted"

    def __init__(self, text: str):
        self.text = text

    async def complete(self, request) -> CompletionResult:
        return CompletionResult(
            text=self.text,
            model=request.model,
            model_version=f"{request.model}-scripted",
            usage=TokenUsage(input_tokens=1, output_tokens=1),
            finish_reason="stop",
        )

    async def embed(self, request) -> EmbeddingResult:  # pragma: no cover - unused
        raise NotImplementedError


def service(text: str) -> LLMService:
    return LLMService(
        # The target names a real adapter family and is a closed set - no
        # provider name may be invented, which is the architecture rule. The
        # scripted adapter is injected instead, which is where a stand-in
        # belongs.
        LLMSettings(
            llm_target="echo",
            llm_default_model="scripted",
            llm_capabilities="json_output",
        ),
        adapter=Scripted(text),
        trace_sink=InMemoryTraceSink(),
    )


def case() -> CaseContext:
    """A case holding one reconciliation difference and nothing else."""
    return CaseContext(
        case=CaseFacts(
            case_id=uuid.uuid4(),
            case_number="VAT-2026-00001",
            taxpayer_name="Example Trading Co",
            tax_identification_number="3001234567",
            period_from=None,
            period_to=None,
            status="UNDER_AUDIT",
            creation_reason="Risk selection",
        ),
        observations=(
            Observation(
                ref=EvidenceRef(RefKind.RECON, "SALES", 2),
                label="Sales reconciliation",
                statement="Declared 1500000.00 against 1543210.00 reconstructed.",
                value=Decimal("43210.00"),
                unit=Unit.MONEY,
                anomalous=True,
            ),
        ),
        documents=DocumentFacts(),
    )


async def answer(text: str, question: str = "Where does this case stand?"):
    return await chat.ask(None, case_id=uuid.uuid4(), question=question, context=case(), llm=service(text))


class TestMalformedOutputIsNeverRendered:
    """§17: safe error; raw JSON and the chat wrapper are not shown."""

    async def test_output_that_is_not_json_at_all_becomes_a_refusal(self):
        prose = "I'm sorry, I can't help with that right now."
        reply = await answer(prose)
        assert reply.unanswered
        # The contract of this class is that the refusal is safe and the raw
        # output is not shown. It used to be checked by asserting the words
        # "could not reach a model", which was a false report about a model that
        # had just answered - so the assertion is on the contract now.
        assert prose not in reply.body
        assert "A model answered" in reply.body
        assert "could not reach a model" not in reply.body

    async def test_a_truncated_object_becomes_a_refusal(self):
        reply = await answer('{"answer": "The sales difference is')
        assert reply.unanswered

    async def test_the_wrapper_is_never_shown_to_the_auditor(self):
        """Only the answer field reaches the screen, never the envelope."""
        reply = await answer(json.dumps({"answer": "The case is under audit.", "answered": True}))
        assert reply.body == "The case is under audit."
        assert "answered" not in reply.body
        assert "{" not in reply.body

    async def test_an_empty_answer_field_is_reported_as_unanswered(self):
        reply = await answer(json.dumps({"answer": "   ", "answered": True}))
        assert reply.unanswered

    async def test_the_stand_in_reply_is_not_dressed_up_as_an_answer(self):
        reply = await answer(json.dumps({"stand_in": True, "note": "offline"}))
        assert reply.unanswered
        assert "offline" not in reply.body


class TestNoFigureTheCaseDoesNotHold:
    """§17: the deterministic result, and no invented alternate number."""

    async def test_a_figure_nobody_measured_is_withheld(self):
        drafted = "The unexplained sales difference is SAR 61,880.00."
        reply = await answer(json.dumps({"answer": drafted, "answered": True}))
        assert reply.unanswered
        # The rejected figure is named in the explanation - an auditor needs to
        # know which one failed - but the sentence asserting it never appears.
        assert drafted not in reply.body
        assert "61,880.00" in reply.body
        assert "not a figure this case holds" in reply.body

    async def test_and_the_refusal_says_what_went_wrong(self):
        """In words the auditor can check, rather than in the guard's own.

        The wording is deliberately the plain one: `UNSOURCED_NUMBER` and "the
        case holds it as MOVEMENT, UNSTATED" are the vocabulary of the prompt
        that produced the answer, which is what the model is told and nothing an
        auditor can act on. The precise form still goes back to the model.
        """
        reply = await answer(json.dumps({"answer": "The difference is SAR 61,880.00.", "answered": True}))
        assert "have not shown it" in reply.body
        assert "not a figure this case holds" in reply.body
        assert "UNSOURCED_NUMBER" not in reply.body

    async def test_the_platforms_own_figure_passes(self):
        """The one the reconciliation actually produced."""
        reply = await answer(
            json.dumps({"answer": "The sales reconciliation differs by 43210.00.", "answered": True})
        )
        assert not reply.unanswered
        assert "43210.00" in reply.body


class TestCitationsResolveOrAreDropped:
    """§17: cites the approved corpus; no fabricated article."""

    async def test_an_invented_reference_does_not_reach_the_answer(self):
        reply = await answer(
            json.dumps(
                {
                    "answer": "The case is under audit.",
                    "answered": True,
                    "citations": ["RECON:PURCHASES@r9", "Article 47 of the VAT Law"],
                }
            )
        )
        assert reply.citations == ()

    async def test_a_reference_into_this_case_is_kept(self):
        reply = await answer(
            json.dumps(
                {
                    "answer": "The case is under audit.",
                    "answered": True,
                    "citations": ["RECON:SALES@r2"],
                }
            )
        )
        assert reply.citations == ("RECON:SALES@r2",)

    async def test_an_unresolvable_reference_is_caught_whatever_its_case(self):
        """The hole this closed: the citation filter accepted a reference in
        capitals and the body guard did not examine one, so an unresolvable
        reference written in prose passed both and reached the auditor looking
        exactly like a citation."""
        for written in ("recon:PURCHASES@r9", "RECON:PURCHASES@r9", "Recon:PURCHASES@r9"):
            reply = await answer(json.dumps({"answer": f"This follows from {written}.", "answered": True}))
            assert reply.unanswered, f"{written} was not examined"

    async def test_a_fabricated_article_in_the_body_is_caught_by_the_reference_guard(self):
        """Not merely dropped from the citation list - the body carries it too."""
        reply = await answer(
            json.dumps(
                {
                    "answer": "This follows from RECON:PURCHASES@r9 in the case file.",
                    "answered": True,
                }
            )
        )
        assert reply.unanswered


class TestWhatTheAnswerCarriesBack:
    """§17: the answer reflects persisted state, and can be opened."""

    async def test_a_clean_answer_records_the_model_and_prompt_version(self):
        """So an answer six months old can be traced to what produced it."""
        reply = await answer(json.dumps({"answer": "The case is under audit.", "answered": True}))
        assert reply.model
        assert reply.prompt_version

    async def test_a_model_saying_it_could_not_answer_is_believed(self):
        reply = await answer(json.dumps({"answer": "I do not have that.", "answered": False}))
        assert reply.unanswered


class Sequenced(LLMAdapter):
    """A model whose answers differ between attempts.

    The scripted adapter above says the same thing however often it is asked,
    which is exactly what a retry must not be tested against: an answer that
    repeats cannot show whether the second attempt was made, or what it was
    told. This one records every prompt it was given and replies from a script.
    """

    name = "sequenced"

    def __init__(self, *texts: str):
        self.texts = list(texts)
        self.prompts: list[str] = []

    async def complete(self, request) -> CompletionResult:
        self.prompts.append("\n".join(message.content for message in request.messages))
        text = self.texts[min(len(self.prompts) - 1, len(self.texts) - 1)]
        return CompletionResult(
            text=text,
            model=request.model,
            model_version=f"{request.model}-sequenced",
            usage=TokenUsage(input_tokens=1, output_tokens=1),
            finish_reason="stop",
        )

    async def embed(self, request) -> EmbeddingResult:  # pragma: no cover - unused
        raise NotImplementedError


def _reply(answer_text: str) -> str:
    return json.dumps({"answer": answer_text, "answered": True})


async def _ask(adapter: Sequenced):
    llm = LLMService(
        LLMSettings(llm_target="echo", llm_default_model="scripted", llm_capabilities="json_output"),
        adapter=adapter,
        trace_sink=InMemoryTraceSink(),
    )
    return await chat.ask(
        None,
        case_id=uuid.uuid4(),
        question="Where does this case stand today?",
        context=case(),
        llm=llm,
    )


class TestTheOneRetry:
    """A model that calculated when it was told not to is asked once more.

    The guard catching an invented figure is the guarantee. Throwing away the
    whole answer and asking nothing further was not part of it: the auditor got
    nothing back from a legitimate question, and got nothing back every time
    they asked it, because the second attempt was identical to the first.
    """

    async def test_a_first_answer_that_breaks_a_guard_is_asked_again(self):
        adapter = Sequenced(
            _reply("The input VAT ratio is 12.398165 percent."),
            _reply("The sales reconciliation differs by 43210.00."),
        )
        reply = await _ask(adapter)
        assert not reply.unanswered
        assert "43210.00" in reply.body
        assert len(adapter.prompts) == 2

    async def test_the_second_attempt_is_told_which_figure_was_rejected(self):
        """'You invented a number' tells a model nothing it can act on."""
        adapter = Sequenced(
            _reply("The input VAT ratio is 12.398165 percent."),
            _reply("The sales reconciliation differs by 43210.00."),
        )
        await _ask(adapter)
        assert "12.398165" in adapter.prompts[1]
        assert "rejected" in adapter.prompts[1]
        assert "12.398165" not in adapter.prompts[0]

    async def test_a_clean_first_answer_is_not_asked_twice(self):
        adapter = Sequenced(_reply("The sales reconciliation differs by 43210.00."))
        reply = await _ask(adapter)
        assert not reply.unanswered
        assert len(adapter.prompts) == 1

    async def test_a_second_failure_stands_and_is_not_asked_a_third_time(self):
        """One retry, never a loop.

        Asking until something passes would turn a guard that catches invention
        into a filter that hides it, and the answer it finally let through
        would be the one nobody examined.
        """
        adapter = Sequenced(_reply("The ratio is 12.398165 percent."))
        reply = await _ask(adapter)
        assert reply.unanswered
        assert "not a figure this case holds" in reply.body
        assert "12.398165" in reply.body
        assert len(adapter.prompts) == 2

    async def test_the_retry_does_not_smuggle_the_rejected_answer_back_in(self):
        """The correction names the figure; it does not restate the draft."""
        adapter = Sequenced(
            _reply("The input VAT ratio is 12.398165 percent and rising sharply."),
            _reply("The sales reconciliation differs by 43210.00."),
        )
        await _ask(adapter)
        assert "rising sharply" not in adapter.prompts[1]
