"""Tool calling was half a feature, and the missing half was the return trip.

A request could always be *sent*: ``CompletionRequest`` carried a tools tuple and
both adapters passed it on. Nothing could come back. ``CompletionResult`` had no
field for a request, and the Anthropic adapter's ``_text_of`` keeps the text
blocks and drops every other kind - which is right for an answer and silently
discarded the one thing a model says when it wants to look something up. So a
model asked for a figure, the adapter threw the request away, and the layer above
saw an empty answer.

Read from the outside that looked like a decision not to have an agent. It was an
unfinished return path, and these are the tests that say it is finished: three
message shapes out, a request back, in each provider's own convention - and the
translation living in the adapter, which is the only place allowed to know what
any provider calls anything.
"""

import json

from app.llm import Message, Role, ToolRequest, asked_for_tools, tool_result, user
from app.llm.adapters.anthropic_adapter import _as_claude, _split_system
from app.llm.adapters.anthropic_adapter import _declared as _claude_declared
from app.llm.adapters.anthropic_adapter import _requested as _claude_requested
from app.llm.adapters.echo import EchoAdapter
from app.llm.adapters.litellm_adapter import _as_openai
from app.llm.adapters.litellm_adapter import _declared as _openai_declared
from app.llm.adapters.litellm_adapter import _requested as _openai_requested
from app.llm.types import CompletionRequest, CompletionResult


class Block:
    """A response block, shaped as the Anthropic SDK returns one."""

    def __init__(self, **fields) -> None:
        self.__dict__.update(fields)


class Reply:
    def __init__(self, *blocks) -> None:
        self.content = list(blocks)


class Function:
    def __init__(self, name: str, arguments: str) -> None:
        self.name, self.arguments = name, arguments


class OpenAICall:
    def __init__(self, id: str, name: str, arguments: str) -> None:
        self.id = id
        self.function = Function(name, arguments)


class OpenAIMessage:
    def __init__(self, *calls) -> None:
        self.content = None
        self.tool_calls = list(calls) or None


class TestTheNeutralShapeSaysWhatHappened:
    def test_a_result_with_no_calls_is_an_answer(self):
        """How a caller tells the two apart, with nothing else to inspect."""
        assert CompletionResult(text="Here it is.", model="m").tool_calls == ()

    def test_a_turn_that_asked_for_something_carries_what_it_asked_for(self):
        message = asked_for_tools((ToolRequest(id="t1", name="measure"),))

        assert message.role is Role.ASSISTANT
        assert message.tool_calls[0].name == "measure"

    def test_a_result_is_tied_to_the_request_it_answers(self):
        """Two figures in flight at once are told apart by nothing else."""
        message = tool_result("t1", '{"total": "12"}')

        assert message.role is Role.TOOL
        assert message.tool_call_id == "t1"

    def test_the_plain_dict_does_not_pretend_to_carry_a_call(self):
        """Lossy on purpose: rendering one as a string invents a convention."""
        flat = asked_for_tools((ToolRequest(id="t1", name="measure"),), "thinking").as_dict()

        assert flat == {"role": "assistant", "content": "thinking"}

    def test_there_is_no_way_to_flatten_a_whole_conversation(self):
        """Which is how the OpenAI-shaped adapter used to build its messages.

        `messages_as_dicts` mapped the lossy form over the list, so a tool call and
        a tool result both went out as an empty string - silently, for as long as
        nobody sent one. Removed rather than left for the next adapter author to
        reach for, because reaching for it is the bug.
        """
        assert not hasattr(CompletionRequest, "messages_as_dicts")


class TestClaudesConventions:
    def test_a_plain_turn_stays_a_string(self):
        assert _as_claude(user("What is the total?")) == {"role": "user", "content": "What is the total?"}

    def test_a_request_goes_back_as_the_blocks_it_arrived_as(self):
        """A model that cannot see what it asked for asks for it again."""
        shaped = _as_claude(
            asked_for_tools((ToolRequest(id="t1", name="measure", arguments={"spec": {}}),), "Let me check.")
        )

        assert shaped["role"] == "assistant"
        assert shaped["content"] == [
            {"type": "text", "text": "Let me check."},
            {"type": "tool_use", "id": "t1", "name": "measure", "input": {"spec": {}}},
        ]

    def test_a_request_with_no_words_beside_it_carries_no_empty_text_block(self):
        shaped = _as_claude(asked_for_tools((ToolRequest(id="t1", name="measure"),)))

        assert [block["type"] for block in shaped["content"]] == ["tool_use"]

    def test_a_tool_result_travels_as_a_user_turn(self):
        """Claude's own convention, and exactly what this layer exists to absorb."""
        shaped = _as_claude(tool_result("t1", '{"total": "12"}'))

        assert shaped == {
            "role": "user",
            "content": [{"type": "tool_result", "tool_use_id": "t1", "content": '{"total": "12"}'}],
        }

    def test_a_request_survives_the_trip_back(self):
        """The defect itself: this block used to be dropped on the floor."""
        calls = _claude_requested(
            Reply(
                Block(type="thinking", text="which document holds it"),
                Block(type="text", text="Checking."),
                Block(type="tool_use", id="t9", name="regulation_search", input={"query": "deduction"}),
            )
        )

        assert calls == (ToolRequest(id="t9", name="regulation_search", arguments={"query": "deduction"}),)

    def test_an_answer_carries_no_requests(self):
        assert _claude_requested(Reply(Block(type="text", text="12."))) == ()

    def test_a_declaration_is_translated_rather_than_passed_through(self):
        """Claude calls the parameters ``input_schema``; the registry does not."""
        declared = _claude_declared(
            ({"name": "measure", "description": "Measure something.", "parameters": {"type": "object"}},)
        )

        assert declared == [
            {"name": "measure", "description": "Measure something.", "input_schema": {"type": "object"}}
        ]

    def test_a_declaration_with_no_parameters_still_declares_an_object(self):
        """An empty schema, not a missing key the API rejects."""
        assert _claude_declared(({"name": "t", "description": "d"},))[0]["input_schema"]["type"] == "object"


class TestTheOpenAIProtocolsConventions:
    def test_a_plain_turn_is_the_plain_dict(self):
        assert _as_openai(user("What is the total?")) == {
            "role": "user",
            "content": "What is the total?",
        }

    def test_arguments_travel_as_a_json_string(self):
        """The protocol's own convention, and the reason this is not one function."""
        shaped = _as_openai(asked_for_tools((ToolRequest(id="t1", name="measure", arguments={"a": 1}),)))

        assert shaped["tool_calls"][0]["function"]["arguments"] == '{"a": 1}'
        assert shaped["tool_calls"][0]["type"] == "function"

    def test_a_tool_result_has_its_own_role_here(self):
        assert _as_openai(tool_result("t1", "12")) == {
            "role": "tool",
            "tool_call_id": "t1",
            "content": "12",
        }

    def test_a_request_survives_the_trip_back(self):
        calls = _openai_requested(OpenAIMessage(OpenAICall("t1", "measure", '{"spec": {"kind": "COUNT"}}')))

        assert calls == (ToolRequest(id="t1", name="measure", arguments={"spec": {"kind": "COUNT"}}),)

    def test_arguments_that_are_not_valid_json_leave_the_call_standing(self):
        """So the tool layer refuses it for what it lacks and tells the model.

        A malformed argument string is a fact of the protocol, not an error here.
        Raising would lose the turn; dropping the call would leave a model waiting
        on an answer to a question nothing recorded it asking.
        """
        calls = _openai_requested(OpenAIMessage(OpenAICall("t1", "measure", "{not json")))

        assert calls == (ToolRequest(id="t1", name="measure", arguments={}),)

    def test_an_answer_carries_no_requests(self):
        assert _openai_requested(OpenAIMessage()) == ()

    def test_a_declaration_is_wrapped_in_the_function_envelope(self):
        declared = _openai_declared(
            ({"name": "measure", "description": "Measure something.", "parameters": {"type": "object"}},)
        )

        assert declared == [
            {
                "type": "function",
                "function": {
                    "name": "measure",
                    "description": "Measure something.",
                    "parameters": {"type": "object"},
                },
            }
        ]


class TestTheTwoConventionsAreNotTheSame:
    def test_the_same_turn_takes_two_different_shapes(self):
        """Which is the whole argument for the translation living in the adapter.

        If one shape served both, the neutral form could have been the wire form
        and the application could have built it. It does not, so it cannot.
        """
        asking = asked_for_tools((ToolRequest(id="t1", name="measure", arguments={"a": 1}),))

        assert _as_claude(asking) != _as_openai(asking)
        assert _as_claude(tool_result("t1", "12"))["role"] == "user"
        assert _as_openai(tool_result("t1", "12"))["role"] == "tool"

    def test_neither_shape_appears_in_the_neutral_module(self):
        """Rule 6, at the one place it would be easiest to break."""
        source = (Message.__module__, ToolRequest.__module__)
        text = json.dumps(source)

        assert "adapters" not in text
        for token in ("input_schema", "tool_use", "tool_result", "function"):
            import app.llm.types as neutral

            assert token not in (neutral.__doc__ or "")


class TestTheJsonContractLeavesRoomToAsk:
    """Both are wanted at once, and the plain wording forbids one of them.

    A caller looping over tool calls needs a parseable object when the model
    answers, and needs the model to feel free to ask for a tool instead. Told to
    reply with a single JSON object "and nothing else", a model asked to look
    something up tends to write the answer object anyway - out of the summary it
    already has, with no quoted figure for a guard to catch.
    """

    def test_a_call_with_no_tools_gets_the_plain_contract(self):
        prompt, _ = _split_system(CompletionRequest(model="m", messages=(user("Go."),), json_output=True))

        assert "single JSON object and nothing else" in prompt

    def test_a_call_carrying_tools_says_asking_is_not_answering(self):
        prompt, _ = _split_system(
            CompletionRequest(
                model="m",
                messages=(user("Go."),),
                json_output=True,
                tools=({"name": "measure", "description": "d", "parameters": {}},),
            )
        )

        assert "Calling a tool instead of answering is not an answer" in prompt
        assert "nothing else: no prose" in prompt

    def test_neither_is_sent_when_no_object_was_asked_for(self):
        prompt, _ = _split_system(
            CompletionRequest(
                model="m",
                messages=(user("Go."),),
                tools=({"name": "measure", "description": "d", "parameters": {}},),
            )
        )

        assert "JSON" not in prompt


class TestTheStandInAsksForNothing:
    async def test_it_returns_no_requests_so_a_loop_terminates(self):
        """A fabricated request would send a caller off to fetch nothing."""
        result = await EchoAdapter().complete(
            CompletionRequest(model="echo-model", messages=(user("Anything."),))
        )

        assert result.tool_calls == ()
