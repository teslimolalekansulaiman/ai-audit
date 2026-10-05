"""A conversation with the corpus, and the one place it can go wrong.

A retrieval system answers one question at a time because that is how retrieval
works: the corpus is searched with the question and nothing else. Put a second
question after the first and it breaks in exactly one place - "what about the
exceptions?" searches for exceptions to nothing, because the thing they are
exceptions to was two messages back.

So the follow-up is rewritten into a standalone question before anything is
searched for. Which introduces a failure worse than the one it fixes, and that
failure is most of what is tested here.

Asked to make "what about the exceptions?" stand on its own, a model will
happily return "what are the exceptions in Article 53(2)". That number then
drives the exact-match arm of retrieval, so what comes back is a real passage,
correctly cited, confidently explained - about a provision the auditor never
asked about and nobody in the conversation mentioned. Every downstream guard
passes it: the citation was retrieved, the identifier resolves, the text is
genuine. The only thing that catches it is refusing the rewrite.
"""

import json

import pytest

from app.rag import conversation
from app.rag.models import RegulationChatMessage

pytestmark = pytest.mark.usefixtures("clean_tables")


def turn(role: str, body: str, **kwargs) -> RegulationChatMessage:
    """One stored turn, as the resolver reads the history back."""
    return RegulationChatMessage(role=role, body=body, **kwargs)


def rewrite(question: str, carried: str = "") -> str:
    return json.dumps({"question": question, "carried": carried})


class TestTheRewriteMayNotInventAProvision:
    """The failure that makes a conversational layer worse than none.

    Everything downstream passes an invented article that was smuggled in here,
    because by then the passage is real and the citation resolves. The question
    was the wrong one and nothing else can tell."""

    def test_an_article_nobody_mentioned_is_refused(self):
        resolved = conversation.accept(
            rewrite("What are the exceptions in Article 53?"),
            question="What about the exceptions?",
            said="What has to appear on a tax invoice?\n\nWhat about the exceptions?",
        )
        assert resolved.question == "What about the exceptions?"
        assert "Article 53" in resolved.refused

    def test_and_the_question_is_searched_as_it_was_typed(self):
        resolved = conversation.accept(
            rewrite("Does Article 40 apply to imports?"),
            question="Does that apply to imports?",
            said="Does that apply to imports?",
        )
        assert resolved.question == "Does that apply to imports?"
        assert resolved.verbatim

    def test_an_article_the_auditor_named_may_be_carried(self):
        """The guard would be useless at exactly the moment it is asked a
        regulatory question if it refused this. An article somebody named is
        theirs to name, and carrying it forward is the rewrite's whole job."""
        resolved = conversation.accept(
            rewrite("What are the exceptions to Article 53?", carried="the article under discussion"),
            question="What about the exceptions?",
            said="What does Article 53 require?\n\nWhat about the exceptions?",
        )
        assert resolved.question == "What are the exceptions to Article 53?"
        assert not resolved.refused
        assert resolved.carried == "the article under discussion"

    def test_an_article_the_platform_named_may_be_carried_too(self):
        """It was retrieved to be said. A provision quoted in an answer is one
        this corpus holds, which is a stronger warrant than the auditor typing
        a number from memory."""
        resolved = conversation.accept(
            rewrite("What are the conditions in Article 49?"),
            question="What are its conditions?",
            said="Article 49 governs deduction.\n\nWhat are its conditions?",
        )
        assert resolved.question == "What are the conditions in Article 49?"
        assert not resolved.refused

    def test_the_refusal_is_reported_rather_than_swallowed(self):
        resolved = conversation.accept(
            rewrite("What are the exceptions in Article 77?"),
            question="What about the exceptions?",
            said="What about the exceptions?",
        )
        assert "discarded" in resolved.refused

    def test_a_paragraph_reference_is_not_read_as_a_second_article(self):
        """Article 53(5) names one provision. Reading the 5 as a second one
        would have the guard refusing the corpus's own reference format."""
        resolved = conversation.accept(
            rewrite("What does Article 53(5) require?"),
            question="What does that paragraph require?",
            said="Article 53 sets the invoice requirements.\n\nWhat does that paragraph require?",
        )
        assert not resolved.refused


class TestWhatElseTheRewriteCanReturn:
    def test_a_reply_that_is_not_the_shape_asked_for_keeps_the_question(self):
        resolved = conversation.accept("not json", question="And imports?", said="And imports?")
        assert resolved.question == "And imports?"
        assert resolved.refused

    def test_a_list_is_not_the_shape_either(self):
        resolved = conversation.accept('["a question"]', question="And imports?", said="And imports?")
        assert resolved.question == "And imports?"
        assert resolved.refused

    def test_an_empty_rewrite_keeps_the_question(self):
        resolved = conversation.accept(rewrite(""), question="And imports?", said="And imports?")
        assert resolved.question == "And imports?"
        assert "empty" in resolved.refused

    def test_a_question_that_already_stood_alone_is_marked_verbatim(self):
        """Nothing was carried, so nothing is shown as carried. A rewrite panel
        that reported "searched for: <the same sentence>" on every turn would
        teach an auditor to stop reading it."""
        resolved = conversation.accept(
            rewrite("What has to appear on a tax invoice?"),
            question="What has to appear on a tax invoice?",
            said="What has to appear on a tax invoice?",
        )
        assert resolved.verbatim
        assert not resolved.carried

    def test_whitespace_alone_is_not_a_rewrite(self):
        resolved = conversation.accept(
            rewrite("  What   has to appear on a tax invoice?  "),
            question="What has to appear on a tax invoice?",
            said="What has to appear on a tax invoice?",
        )
        assert resolved.verbatim


class TestWhatTheModelIsShown:
    """The conversation as the resolver and the answerer both read it."""

    def test_both_sides_are_named(self):
        rendered = conversation.render(
            [
                turn("auditor", "What does the invoice rule say?"),
                turn("platform", "It requires the following."),
            ]
        )
        assert "Auditor: What does the invoice rule say?" in rendered
        assert "Platform: It requires the following." in rendered

    def test_only_the_recent_turns(self):
        history = [turn("auditor", f"Question {index}") for index in range(20)]
        rendered = conversation.render(history)
        assert "Question 19" in rendered
        assert "Question 0" not in rendered

    def test_the_first_question_carries_no_conversation_heading(self):
        """A labelled empty section reads to a model as a conversation that
        happened and was withheld."""
        assert conversation._for_prompt([]) == ""

    def test_and_a_later_one_does(self):
        assert "The conversation so far:" in conversation._for_prompt([turn("auditor", "Anything")])


@pytest.mark.asyncio
class TestTheFirstQuestionCostsNoRewrite:
    async def test_it_is_already_standalone(self):
        """No history means nothing to resolve against, and a model call that
        can only either leave the question alone or damage it."""
        called = False

        class Never:
            async def complete(self, **kwargs):  # pragma: no cover - must not run
                nonlocal called
                called = True
                raise AssertionError("the first question needs no rewrite")

        resolved = await conversation.standalone(Never(), question="What is a tax invoice?", history=[])
        assert resolved.question == "What is a tax invoice?"
        assert resolved.verbatim
        assert not called


@pytest.mark.asyncio
class TestNoCorpusIsNotTheSameAsNoAnswer:
    """Two sentences that look alike and send an auditor to different places.

    "No provision was identified" means go and look somewhere else. "Nothing is
    loaded" means go and load an instrument. A deployment with an empty corpus
    would print the first for every question ever asked."""

    async def test_an_empty_corpus_says_so(self, session):
        reply = await conversation.converse(session, None, question="What is a tax invoice?")
        assert "No regulations are loaded" in reply.body
        assert not reply.answered

    async def test_and_spends_no_model_call_on_it(self, session):
        """``llm=None`` is the assertion: anything that reached a model here
        would raise rather than pass."""
        reply = await conversation.converse(session, None, question="Anything at all")
        assert reply.declined

    async def test_an_empty_question_is_declined_without_looking(self, session):
        reply = await conversation.converse(session, None, question="   ")
        assert "Ask me something" in reply.body


@pytest.mark.asyncio
class TestTheThreadIsKept:
    """What the corpus was asked and what it answered, as a record.

    Not for the same reason the case chat keeps its turns. Those are part of how
    one audit was conducted; these are part of how the regulatory layer itself
    was checked - an answer that turns out to be wrong about what an article
    says needs the question, the passages and the version, months later."""

    async def test_both_halves_of_an_exchange_are_stored(self, session):
        reply = conversation.Reply(
            question="What about the exceptions?",
            asked_as=conversation.Resolved(
                question="What are the exceptions to the invoice requirements?",
                carried="the invoice requirements",
                verbatim=False,
            ),
            declined="Nothing came back.",
        )
        conversation.record(session, reply)
        await session.flush()

        stored = await conversation.history(session)
        assert [message.role for message in stored] == ["auditor", "platform"]

    async def test_the_question_is_kept_as_typed_and_as_searched(self, session):
        """A thread holding only the rewrite would read back as a conversation
        that did not happen. One holding only what was typed cannot tell a bad
        answer from a good answer to the wrong question."""
        conversation.record(
            session,
            conversation.Reply(
                question="And imports?",
                asked_as=conversation.Resolved(
                    question="Do the invoice requirements apply to imports?",
                    carried="the invoice requirements",
                    verbatim=False,
                ),
                declined="Nothing came back.",
            ),
        )
        await session.flush()

        asked = (await conversation.history(session))[0]
        assert asked.body == "And imports?"
        assert asked.asked_as == "Do the invoice requirements apply to imports?"
        assert asked.carried == "the invoice requirements"

    async def test_a_question_that_needed_no_rewrite_stores_none(self):
        """Stored empty rather than duplicated. The panel shows this field when
        it is filled, and a field equal to the question above it is a line
        every turn that says nothing."""
        reply = conversation.Reply(
            question="What is a tax invoice?",
            asked_as=conversation.Resolved(question="What is a tax invoice?"),
            declined="Nothing came back.",
        )
        assert reply.asked_as.verbatim

    async def test_the_order_survives_one_transaction(self, session):
        """``created_at`` cannot give the order: both rows are written in one
        transaction and now() returns the transaction's own time."""
        for index in range(3):
            conversation.record(
                session,
                conversation.Reply(
                    question=f"Question {index}",
                    asked_as=conversation.Resolved(question=f"Question {index}"),
                    declined="Nothing came back.",
                ),
            )
        await session.flush()

        bodies = [message.body for message in await conversation.history(session)]
        assert bodies == [
            "Question 0",
            "Nothing came back.",
            "Question 1",
            "Nothing came back.",
            "Question 2",
            "Nothing came back.",
        ]

    async def test_clearing_empties_the_thread(self, session):
        conversation.record(
            session,
            conversation.Reply(
                question="Anything",
                asked_as=conversation.Resolved(question="Anything"),
                declined="Nothing came back.",
            ),
        )
        await session.flush()
        await conversation.clear(session)
        assert await conversation.history(session) == []


class TestNothingHereRatesItself:
    """Working rule 3: no confidence number from a model. A corpus answer
    carries a retrieval grading derived in Python and nothing the model says
    about how sure it is."""

    def test_the_versions_of_a_reply_with_no_retrieval_are_empty(self):
        assert conversation._versions(None) == []

    def test_suggestions_name_no_article(self):
        """A suggested question naming an article would assert the corpus holds
        it, on the one screen whose job is to say what the corpus does and does
        not hold."""
        from app.ai.guards import provisions

        for suggestion in conversation.SUGGESTIONS:
            assert not provisions(suggestion), suggestion


@pytest.mark.asyncio
class TestARowNothingRetrievedSaysSo:
    async def test_a_declined_reply_grades_itself_as_nothing_retrieved(self, session):
        """NONE rather than LOW. Nothing was searched, so there is no retrieval
        to grade - and a LOW on a row where retrieval never ran would read as a
        weak answer rather than as no answer."""
        conversation.record(
            session,
            conversation.Reply(
                question="Anything",
                asked_as=conversation.Resolved(question="Anything"),
                declined=conversation.NO_CORPUS,
            ),
        )
        await session.flush()

        answered = (await conversation.history(session))[1]
        assert answered.retrieval_confidence == "NONE"
        assert answered.answered is False
        assert answered.citations == []


@pytest.mark.asyncio
class TestAFailedRewriteCostsTheRewriteNotTheAnswer:
    """A follow-up that could not be resolved still has a question in it.

    Most turns are standalone already, and those retrieve perfectly well from
    what was typed. Letting the resolver's failure propagate would turn a
    degraded follow-up into no answer at all, on questions the platform could
    have answered - so the failure is reported on the turn and the question goes
    through as it was written."""

    async def test_a_gateway_failure_keeps_the_question(self):
        class Broken:
            async def complete(self, **kwargs):
                raise RuntimeError("the gateway refused the call")

        resolved = await conversation.standalone(
            Broken(),
            question="And imports?",
            history=[turn("auditor", "What does the invoice rule say?")],
        )
        assert resolved.question == "And imports?"
        assert "searched as it was typed" in resolved.refused

    async def test_and_says_the_answer_may_be_thinner_for_it(self):
        """Not silent. A question that relied on an earlier turn retrieved less
        than it should have, and an auditor reading the answer has no other way
        to know."""

        class Broken:
            async def complete(self, **kwargs):
                raise RuntimeError("no")

        resolved = await conversation.standalone(
            Broken(), question="And that?", history=[turn("auditor", "Anything")]
        )
        assert "retrieved less" in resolved.refused


class TestTheProvisionIsNamedTheWayAnAuditorRefersToIt:
    """An identifier makes an answer checkable and is unreadable.

    ``VAT_IR_ART3_P1_AR_V2025`` resolves to the exact passage, in that language,
    in that version - which is the whole point of it. It is also a string an
    auditor has to decode to find out which article they were just told about,
    and the reference they would write in a letter - "VAT Implementing
    Regulations - Article 3(1)" - was on every retrieved passage all along."""

    def test_a_cited_provision_carries_its_reference(self):
        from types import SimpleNamespace

        answer = SimpleNamespace(
            citations=["VAT_IR_ART3_P1_AR_V2025"],
            result=SimpleNamespace(
                evidence=[
                    SimpleNamespace(
                        citation_id="VAT_IR_ART3_P1_AR_V2025",
                        reference="VAT Implementing Regulations - Article 3(1)",
                        article_label="الثالثة",
                        article_number=3,
                        document_title="VAT Implementing Regulations",
                        document_code="VAT_IR",
                    )
                ]
            ),
        )
        (cited,) = conversation._cited(answer)
        assert cited["reference"] == "VAT Implementing Regulations - Article 3(1)"
        assert cited["citation_id"] == "VAT_IR_ART3_P1_AR_V2025"

    def test_a_retrieved_provision_the_answer_did_not_cite_is_left_out(self):
        """Retrieved is not relied on. Listing every passage that came back as
        though the answer rested on it is the overstatement this whole layer is
        arranged against."""
        from types import SimpleNamespace

        def evidence(citation_id):
            return SimpleNamespace(
                citation_id=citation_id,
                reference=f"Reg - {citation_id}",
                article_label="",
                article_number=1,
                document_title="Reg",
                document_code="REG",
            )

        answer = SimpleNamespace(
            citations=["KEPT"],
            result=SimpleNamespace(evidence=[evidence("KEPT"), evidence("RETRIEVED_ONLY")]),
        )
        assert [item["citation_id"] for item in conversation._cited(answer)] == ["KEPT"]

    def test_nothing_retrieved_carries_nothing(self):
        assert conversation._cited(None) == []
