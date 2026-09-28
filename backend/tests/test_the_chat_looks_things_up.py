"""The chat answers over as many rounds of looking as the question needs.

An auditor asked why the conversational panel could not do what a general
assistant does with the same documents attached, and the answer was mechanical
rather than architectural. Nine read-only tools sat in the chat's allow-list with
schemas written for them. ``schemas_for`` had no caller anywhere in the codebase.
One model call went out with no tools declared, and two of the nine were reached
by a Python pre-pass that ran before the question was read. The other seven were
dead code.

So the panel could only report what a round had already computed. Asked what the
exports came to, it described the reconciliation the catalogue happened to hold.
Asked what Article 50 requires, it was told by its own prompt to search the
regulation first - and had nothing to search with, while the guard downstream
rejected any answer that named an article no search had returned. The prompt
asked for something the code could not do and the guard punished not doing it.

What a loop is: the model may answer, or it may ask to look something up. Asking
puts its request and the results back into the conversation and asks again. That
is the entire difference, and it is what makes the tools reachable at all.

Bounded, because an auditor is waiting. Three rounds of looking, four tools in
each, two answers - and the bound is structural: once the rounds are spent the
tools are no longer offered, so asking for one stops being expressible rather
than being refused in prose a model may argue with.
"""

from __future__ import annotations

import inspect
import json
import pathlib
import uuid
from dataclasses import dataclass
from decimal import Decimal

from app.ai import chat
from app.ai.context import CaseContext, CaseFacts, DocumentFacts, EvidenceRef, Observation, RefKind, Unit
from app.ai.prompts import CASE_CHAT
from app.ai.regulation import RegulationHit
from app.ai.tools import Capability as ToolCapability
from app.ai.tools import ToolCall, schemas_for, tools_for
from app.llm import InMemoryTraceSink, LLMService, LLMSettings, ToolRequest
from app.llm.adapters.base import LLMAdapter
from app.llm.types import CompletionResult, EmbeddingResult

# No database. Every test drives the loop with a scripted adapter and the two
# tools that read no tables, so the whole file runs in well under a second - and
# a fixture that truncates tables would make it the slowest in the suite for
# nothing.


def _context() -> CaseContext:
    return CaseContext(
        case=CaseFacts(
            case_id=uuid.uuid4(),
            case_number="VAT-2026-00042",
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


@dataclass
class Turn:
    """One scripted reply: either an answer or a request to look something up."""

    text: str = ""
    calls: tuple[ToolRequest, ...] = ()


class Scripted(LLMAdapter):
    """A model that says what the test told it to say, in order.

    Records what it was handed on every call, because the assertions worth making
    are about the conversation the loop builds rather than about the reply.
    """

    name = "scripted"

    def __init__(self, *turns: Turn) -> None:
        self._turns = list(turns)
        self.requests: list = []

    async def complete(self, request) -> CompletionResult:
        self.requests.append(request)
        turn = self._turns[min(len(self.requests) - 1, len(self._turns) - 1)]
        return CompletionResult(text=turn.text, model="scripted", tool_calls=turn.calls)

    async def embed(self, request) -> EmbeddingResult:  # pragma: no cover - never called
        raise AssertionError("the chat does not embed")


class Corpus:
    """A regulation source that holds one article, so a search can succeed."""

    def __init__(self) -> None:
        self.queries: list[str] = []

    async def search(self, query: str, *, top_k: int = 3) -> list[RegulationHit]:
        self.queries.append(query)
        return [
            RegulationHit(
                reference="Article 50",
                title="Deduction of input tax",
                excerpt="Input tax may be deducted where the supply is used for taxable supplies.",
                source="KSA VAT Implementing Regulations",
                citation_id="REG-050-1",
                article="50",
            )
        ]

    def describe(self) -> str:
        return "A test corpus is configured"

    def subject(self) -> str:
        return "The test corpus"


def _service(*turns: Turn, tool_calling: bool = True) -> tuple[LLMService, Scripted]:
    adapter = Scripted(*turns)
    capabilities = "json_output,tool_calling" if tool_calling else "json_output"
    return (
        LLMService(
            LLMSettings(
                llm_target="echo",
                llm_default_model="scripted-model",
                llm_capabilities=capabilities,
            ),
            adapter=adapter,
            trace_sink=InMemoryTraceSink(),
        ),
        adapter,
    )


def _answer(body: str, **extra) -> Turn:
    return Turn(text=json.dumps({"answer": body, "citations": [], **extra}))


def _prompt(sent) -> str:
    """The user prompt of one call. Always second: render gives system then user,
    and the tool exchange is appended after both."""
    return sent.messages[1].content


async def _ask(service: LLMService, question: str, regulation=None) -> chat.Answer:
    return await chat.ask(
        None,
        case_id=uuid.uuid4(),
        question=question,
        context=_context(),
        llm=service,
        regulation=regulation,
    )


class TestTheToolsAreReachableAtAll:
    def test_the_declarations_reach_the_model(self):
        """`schemas_for` had no caller. Nine tools, none of them offered."""
        assert "schemas_for(ToolCapability.CHAT)" in inspect.getsource(chat.ask)

    async def test_every_tool_the_capability_allows_is_declared(self):
        """Not a subset somebody chose. The allow-list is the decision; this is
        just whether the model is told about what it already may call."""
        service, adapter = _service(_answer("It stands under audit."))
        await _ask(service, "Where does this case stand?")

        declared = {tool["name"] for tool in adapter.requests[0].tools}
        assert declared == {tool.name for tool in tools_for(ToolCapability.CHAT)}
        assert len(declared) >= 9

    async def test_a_model_that_cannot_take_tools_is_not_sent_any(self):
        """Capabilities are configuration here - a deployment cannot be asked.

        Sending tools to a model that has not declared them is a failed call, and
        a failed call is the whole panel dark. So the weaker path is taken on
        purpose rather than the strong one being attempted and lost.
        """
        service, adapter = _service(_answer("It stands under audit."), tool_calling=False)
        answer = await _ask(service, "Where does this case stand?")

        assert adapter.requests[0].tools == ()
        assert not answer.unanswered

    async def test_the_weaker_path_says_it_is_weaker(self):
        """Rule 2's other half. A deployment that cannot look things up answers
        from the snapshot, and the model is told that is what is happening rather
        than being left to answer as though it had looked."""
        service, adapter = _service(_answer("It stands under audit."), tool_calling=False)
        await _ask(service, "Where does this case stand?")

        handed = _prompt(adapter.requests[0])
        assert "No tools are available on this deployment" in handed
        assert "'measurements'" in handed


class TestItLooksAndThenAnswers:
    async def test_a_request_is_run_and_the_answer_comes_after_it(self):
        service, adapter = _service(
            Turn(calls=(ToolRequest(id="t1", name="regulation_search", arguments={"query": "deduction"}),)),
            _answer("Article 50 permits deduction where the supply is used for taxable supplies."),
        )
        corpus = Corpus()

        answer = await _ask(service, "What does Article 50 require?", regulation=corpus)

        assert corpus.queries == ["deduction"]
        assert [call.tool for call in answer.tool_calls] == ["regulation_search"]
        assert "Article 50" in answer.body
        assert not answer.unanswered

    async def test_the_request_goes_back_verbatim_with_its_result(self):
        """A model that cannot see what it asked for asks for it again, and one
        that cannot see what came back answers as though it never asked."""
        service, adapter = _service(
            Turn(
                text="Let me check.",
                calls=(ToolRequest(id="t1", name="regulation_search", arguments={"query": "deduction"}),),
            ),
            _answer("Article 50 permits deduction."),
        )

        await _ask(service, "What does Article 50 require?", regulation=Corpus())

        second = adapter.requests[1].messages
        asked, returned = second[-2], second[-1]
        assert asked.tool_calls[0].name == "regulation_search"
        assert asked.content == "Let me check."
        assert returned.tool_call_id == "t1"
        assert "Article 50" in returned.content

    async def test_a_result_already_in_the_conversation_is_not_also_in_the_prompt(self):
        """Stated twice, a result is one a model reads as two - and the place that
        reliably matters is a count."""
        service, adapter = _service(
            Turn(calls=(ToolRequest(id="t1", name="regulation_search", arguments={"query": "deduction"}),)),
            _answer("Article 50 permits deduction."),
        )

        await _ask(service, "What does Article 50 require?", regulation=Corpus())

        # The citation id came back from the search, so it is in the conversation.
        # Finding it in the prompt as well would mean the result arrived twice.
        assert "REG-050-1" in adapter.requests[1].messages[-1].content
        assert "REG-050-1" not in _prompt(adapter.requests[1])

    async def test_it_may_look_more_than_once(self):
        """The question that needs two searches is the ordinary case, not the
        exotic one: what the provision says, then what the lines under it come to."""
        service, adapter = _service(
            Turn(calls=(ToolRequest(id="t1", name="regulation_search", arguments={"query": "deduction"}),)),
            Turn(calls=(ToolRequest(id="t2", name="regulation_search", arguments={"query": "input tax"}),)),
            _answer("Article 50 permits deduction."),
        )
        corpus = Corpus()

        answer = await _ask(service, "What does Article 50 require?", regulation=corpus)

        assert corpus.queries == ["deduction", "input tax"]
        assert len(answer.tool_calls) == 2
        assert not answer.unanswered

    async def test_the_precomputed_arithmetic_still_reaches_a_model_that_never_asked(self):
        """It runs before the first call, so nothing in the conversation carries
        it. The prompt is the only place it can arrive."""
        service, adapter = _service(_answer("The two figures differ by the credit notes."))

        answer = await _ask(service, "I calculated 1500000 * 0.15 and got 225000.00. Is that right?")

        assert [call.tool for call in answer.tool_calls] == ["check_arithmetic"]
        assert "check_arithmetic" in _prompt(adapter.requests[0])


class TestARefusalReachesTheModel:
    async def test_a_tool_this_capability_may_not_call_comes_back_as_a_refusal(self):
        """`run_probe` writes, and only the investigator has it. The model is told
        what it may call instead of the turn failing."""
        service, adapter = _service(
            Turn(calls=(ToolRequest(id="t1", name="run_probe", arguments={"key": "k"}),)),
            _answer("I cannot measure that here."),
        )

        answer = await _ask(service, "Measure the exports.")

        refused = answer.tool_calls[0]
        assert not refused.ok
        assert "not available here" in refused.error
        assert "not available here" in adapter.requests[1].messages[-1].content, (
            "the refusal has to reach the model, or it answers as though it had looked"
        )

    async def test_a_refusal_is_not_shaped_like_an_empty_result(self):
        """Which a model reports as an absence in the case rather than as a
        question it failed to ask."""
        refused = ToolCall(tool="t", arguments={}, ok=False, error="no such thing")
        refusal = json.loads(chat._as_answer(refused))
        empty = json.loads(chat._as_answer(ToolCall(tool="t", arguments={}, ok=True, result={})))

        assert refusal == {"ok": False, "error": "no such thing"}
        assert empty == {"ok": True, "result": {}}


class TestTheBoundIsStructural:
    async def test_looking_stops_after_the_rounds_are_spent(self):
        """And the answer is still produced, from what was gathered."""
        looking = Turn(calls=(ToolRequest(id="t1", name="regulation_search", arguments={"query": "q"}),))
        service, adapter = _service(looking, looking, looking, looking, looking)

        answer = await _ask(service, "What does Article 50 require?", regulation=Corpus())

        assert len(answer.tool_calls) == chat.LOOKUPS_PER_QUESTION
        assert answer.unanswered, "nothing was ever answered, and it says so"

    async def test_the_tools_stop_being_offered_rather_than_being_refused_in_prose(self):
        """The bound a model cannot argue with. Told 'no more searches' it asks
        again; handed no tools it cannot express the request at all."""
        looking = Turn(calls=(ToolRequest(id="t1", name="regulation_search", arguments={"query": "q"}),))
        service, adapter = _service(looking, looking, looking, looking)

        await _ask(service, "What does Article 50 require?", regulation=Corpus())

        offered = [bool(sent.tools) for sent in adapter.requests]
        assert offered[: chat.LOOKUPS_PER_QUESTION] == [True] * chat.LOOKUPS_PER_QUESTION
        assert offered[chat.LOOKUPS_PER_QUESTION] is False

    async def test_the_model_is_told_how_much_looking_is_left(self):
        """So it spends the rounds on the question rather than discovering the
        ceiling by hitting it."""
        looking = Turn(calls=(ToolRequest(id="t1", name="regulation_search", arguments={"query": "q"}),))
        service, adapter = _service(looking, _answer("Article 50 permits deduction."))

        await _ask(service, "What does Article 50 require?", regulation=Corpus())

        assert f"Rounds of looking left, including this one: {chat.LOOKUPS_PER_QUESTION}" in _prompt(
            adapter.requests[0]
        )
        assert f"including this one: {chat.LOOKUPS_PER_QUESTION - 1}" in _prompt(adapter.requests[1])

    async def test_a_spent_round_is_not_reported_as_a_deployment_without_tools(self):
        """Three states, not two, and the third was being told the first.

        No tools on this deployment and no rounds left on this question are the
        same empty tuple on the wire and mean opposite things. Told the first when
        the second held, a model answers as though the case data were all there
        was - having already looked three times, with the results in front of it.
        """
        looking = Turn(calls=(ToolRequest(id="t1", name="regulation_search", arguments={"query": "q"}),))
        service, adapter = _service(looking, looking, looking, _answer("Article 50 permits deduction."))

        await _ask(service, "What does Article 50 require?", regulation=Corpus())

        spent = _prompt(adapter.requests[chat.LOOKUPS_PER_QUESTION])
        assert "used every round of looking things up" in spent
        assert "No tools are available on this deployment" not in spent

    async def test_every_request_in_a_round_is_answered_even_past_the_cap(self):
        """A provider handed four requests and three answers rejects the whole
        conversation. So a cap that dropped the surplus would not slow a talkative
        model down - it would lose the question entirely, and only on the
        questions that needed the most looking.
        """
        many = tuple(
            ToolRequest(id=f"t{n}", name="regulation_search", arguments={"query": f"q{n}"})
            for n in range(chat.TOOLS_PER_LOOKUP + 2)
        )
        service, adapter = _service(Turn(calls=many), _answer("Article 50 permits deduction."))

        answer = await _ask(service, "What does Article 50 require?", regulation=Corpus())

        answered = [m.tool_call_id for m in adapter.requests[1].messages if m.tool_call_id]
        assert answered == [request.id for request in many]
        assert len(answer.tool_calls) == len(many), "the surplus is recorded, not dropped"

    async def test_the_surplus_is_refused_and_says_why(self):
        """The trail under the answer shows the ceiling being reached. Showing
        nothing would leave an auditor reading a thinner answer than they asked
        for with no account of why."""
        many = tuple(
            ToolRequest(id=f"t{n}", name="regulation_search", arguments={"query": f"q{n}"})
            for n in range(chat.TOOLS_PER_LOOKUP + 2)
        )
        service, _ = _service(Turn(calls=many), _answer("Article 50 permits deduction."))

        answer = await _ask(service, "What does Article 50 require?", regulation=Corpus())

        ran = answer.tool_calls[: chat.TOOLS_PER_LOOKUP]
        surplus = answer.tool_calls[chat.TOOLS_PER_LOOKUP :]
        assert all(call.ok for call in ran)
        assert all(not call.ok for call in surplus)
        assert str(chat.TOOLS_PER_LOOKUP) in surplus[0].error

    async def test_looking_does_not_spend_the_guard_budget(self):
        """A question that needed two searches would otherwise get one attempt at
        being right, which is the retry paid for by the research."""
        source = inspect.getsource(chat.ask)
        looking = source.index("looked += 1")
        answering = source.index("attempted += 1")

        assert "attempted" not in source[looking : looking + 200]
        assert looking < answering

    def test_the_ceiling_is_small_enough_that_an_auditor_waits_once(self):
        """Five model calls and twelve tool runs is the worst case. A probe over
        a whole register is not free, and a panel that thinks for two minutes is
        one an auditor stops asking."""
        assert chat.LOOKUPS_PER_QUESTION * chat.TOOLS_PER_LOOKUP <= 12
        assert chat.LOOKUPS_PER_QUESTION + chat.ANSWERS_PER_QUESTION <= 5


class TestTheGuardsStillRun:
    async def test_a_figure_a_tool_returned_is_quotable(self):
        """What the loop is for. The guard allows what a tool produced, so an
        answer carrying a measured figure passes and one carrying an invented
        figure does not."""
        service, _ = _service(
            Turn(calls=(ToolRequest(id="t1", name="check_arithmetic", arguments={"expression": "100 * 3"}),)),
            _answer("The three lines come to 300."),
        )

        answer = await _ask(service, "What do the three lines come to?")

        assert not answer.unanswered
        assert "300" in answer.body

    async def test_an_article_no_search_returned_is_still_refused(self):
        """The loop makes the search possible; it does not make the guard optional.

        This is the failure the guard exists for and the one the loop could most
        easily have hidden: a model that looked something up and then cited
        something else, with a real tool call in the trail behind it.
        """
        service, _ = _service(
            Turn(calls=(ToolRequest(id="t1", name="regulation_search", arguments={"query": "deduction"}),)),
            _answer("Article 79 settles this."),
            _answer("Article 79 settles this."),
        )

        answer = await _ask(service, "Which rule covers the deduction?", regulation=Corpus())

        assert answer.unanswered
        assert "not shown" in answer.body

    async def test_an_article_the_search_did_return_is_allowed(self):
        service, _ = _service(
            Turn(calls=(ToolRequest(id="t1", name="regulation_search", arguments={"query": "deduction"}),)),
            _answer("Article 50 permits deduction where the supply is used for taxable supplies."),
        )

        answer = await _ask(service, "Which rule covers the deduction?", regulation=Corpus())

        assert not answer.unanswered
        assert "Article 50" in answer.body


class TestWhatThePromptNowAsksFor:
    def test_it_names_the_search_it_requires(self):
        """It always demanded one. Now there is one to make."""
        assert "regulation_search" in CASE_CHAT.system_prompt

    def test_it_says_to_look_rather_than_decline(self):
        assert "Look rather than decline" in CASE_CHAT.system_prompt

    def test_it_says_not_to_ask_the_same_thing_twice(self):
        """A round spent re-asking is a round the answer needed."""
        assert "Do not ask for the same thing twice" in CASE_CHAT.system_prompt

    def test_the_version_moved(self):
        """Findings stay attributable to the wording that produced them.

        The current version, in one place. It was pinned here and again in
        `test_an_answer_an_auditor_can_read.py`, which meant a prompt change
        failed two tests in two files and invited whoever was in a hurry to
        loosen one of them.
        """
        assert CASE_CHAT.version == "1.7.1"


class TestNothingHereWrites:
    def test_no_tool_the_chat_may_call_mutates(self):
        """The loop widened what the chat can reach from two tools to nine, which
        is exactly the change that would let a conversation dismiss a flag by
        accident - recorded in the trail as the auditor's own act."""
        assert all(not tool.mutates for tool in tools_for(ToolCapability.CHAT))

    def test_the_declarations_offered_are_the_read_only_ones(self):
        names = {schema["name"] for schema in schemas_for(ToolCapability.CHAT)}

        assert "run_probe" not in names


class TestItCanReadTheRegulationItIsToldToCite:
    """The prompt always demanded a search. Nothing could perform one.

    The chat's system prompt has said "never name an article you have not
    retrieved" since it was written, and `check_regulation` rejected any answer
    that named one nowhere in the snapshot or the tool record. Both were correct.
    Between them sat a tool the chat was allowed to call and nothing called, so the
    only way to pass the guard was to never mention a provision - on the panel
    whose most common question is which rule says that.
    """

    def test_the_search_is_offered_to_the_chat(self):
        assert "regulation_search" in {tool.name for tool in tools_for(ToolCapability.CHAT)}

    async def test_a_question_about_a_provision_reaches_the_corpus(self):
        service, _ = _service(
            Turn(
                calls=(
                    ToolRequest(
                        id="t1",
                        name="regulation_search",
                        arguments={"query": "Article 50 deduction of input tax"},
                    ),
                )
            ),
            _answer("Article 50 allows deduction where the supply is used for taxable supplies."),
        )
        corpus = Corpus()

        answer = await _ask(service, "Which rule lets them deduct this?", regulation=corpus)

        assert corpus.queries == ["Article 50 deduction of input tax"]
        assert not answer.unanswered

    def test_the_tool_says_to_name_the_article_in_the_query(self):
        """Because the retrieval layer acts on it: a query naming an article is
        read out in document order, and one that does not is matched by
        similarity - the wrong instrument for "what does Article 50 say"."""
        search = next(t for t in tools_for(ToolCapability.CHAT) if t.name == "regulation_search")
        described = search.parameters["properties"]["query"]["description"]

        assert "number in the query" in described

    def test_a_named_article_is_read_out_rather_than_searched_for(self):
        """The half of the chain below the tool, which was already right. Worth a
        test here because the tool's description now promises it."""
        from app.rag.query import understand

        assert understand("Article 50 deduction of input tax").article_numbers == (50,)
        assert understand("deduction of input tax").article_numbers == ()

    async def test_with_no_corpus_the_model_is_told_to_cite_nothing(self):
        """The designed consequence of an absent corpus, unchanged by the loop: an
        issue is allowed to have no regulatory basis, and not allowed to have one
        the platform invented."""
        service, adapter = _service(
            Turn(calls=(ToolRequest(id="t1", name="regulation_search", arguments={"query": "deduction"}),)),
            _answer("The case data does not settle which provision applies."),
        )

        answer = await _ask(service, "Which rule covers this?")

        assert answer.tool_calls[0].ok
        assert answer.tool_calls[0].result["hits"] == []
        assert "without a regulatory reference" in adapter.requests[1].messages[-1].content

    async def test_the_guard_reads_what_the_search_returned(self):
        """Which is the connection that makes the loop worth having. Without it a
        retrieved article is rejected exactly as an invented one is, and the
        search changes nothing."""
        # The guards moved into `_check`, which judges the lead and each point
        # separately so one bad point can be dropped without costing the answer.
        # What this test is about did not move: the retrieved results are still
        # what `check_regulation` is given, and `ask` is still what gathers them.
        assert 'check_regulation(text, f"{shown}\\n{retrieved}")' in inspect.getsource(chat._check)
        assert "retrieved = json.dumps([call.as_dict() for call in tools.calls]" in inspect.getsource(
            chat.ask
        )


class TestTheTrailAnAuditorReads:
    async def test_every_call_the_loop_made_is_on_the_answer(self):
        """The panel shows them. A figure with no call behind it is one an auditor
        cannot check, and the whole argument for measuring rather than asserting
        is that they can."""
        service, _ = _service(
            Turn(calls=(ToolRequest(id="t1", name="regulation_search", arguments={"query": "a"}),)),
            Turn(calls=(ToolRequest(id="t2", name="regulation_search", arguments={"query": "b"}),)),
            _answer("Article 50 permits deduction."),
        )

        answer = await _ask(service, "Which rule covers this?", regulation=Corpus())

        assert [call.arguments["query"] for call in answer.tool_calls] == ["a", "b"]

    async def test_a_question_answered_without_looking_carries_no_calls(self):
        """So a trail of nine tools on every answer does not teach an auditor to
        stop reading it."""
        service, _ = _service(_answer("It stands under audit."))

        answer = await _ask(service, "Where does this case stand?")

        assert answer.tool_calls == []


class TestTheAuditorCanSeeWhatWasLookedAt:
    """A measured figure that arrives looking exactly like a recalled one has
    given up the whole argument for measuring it.

    The panel showed the answer and its citations and nothing about the calls
    behind it. That was harmless while two tools existed and one of them ran only
    on a question containing a literal sum. It stops being harmless the moment the
    answer can rest on three probes and a regulation search, because the auditor's
    recourse - go and check - needs to know what there is to check.

    Read out of the component's source rather than rendered, for the reason the
    reachability rule is: there is no frontend test runner, and standing one up to
    hold a rule this size would cost more than the rule is worth.
    """

    PANEL = (
        pathlib.Path(__file__).resolve().parents[2]
        / "frontend"
        / "src"
        / "components"
        / "investigation"
        / "CaseChat.tsx"
    )

    def test_the_panel_renders_the_trail(self):
        assert "<Lookups calls={message.toolCalls} />" in self.PANEL.read_text()

    def test_every_tool_the_chat_may_call_has_a_name_an_auditor_reads(self):
        """A tool added to the allow-list and not here falls back to its own name,
        which is legible but not English. Caught rather than left, because the
        fallback is the kind of thing nobody notices until a screenshot."""
        source = self.PANEL.read_text()
        labels = source[source.index("const LOOKUP_NAMES") :]

        missing = [tool.name for tool in tools_for(ToolCapability.CHAT) if f"{tool.name}:" not in labels]
        assert not missing, f"no auditor-facing name for: {', '.join(missing)}"

    def test_a_refusal_is_not_shown_as_a_result(self):
        """Displayed the same way, a question that could not be put reads as an
        absence in the case."""
        source = self.PANEL.read_text()

        assert "call.ok ? null :" in source
        assert "could not be answered" in source
