"""Claude as a configured target, not as an assumption in the code.

The platform names logical roles and capabilities; which model answers them is
configuration. These check that selecting Anthropic is exactly that - a target
with its own connection rules - and that the two places its API differs from an
OpenAI-shaped one are handled here rather than leaking upward: the system prompt
travels outside the message list, and the reasoning that precedes an answer is
not the answer.
"""

import pytest

from app.llm.adapters import build_adapter
from app.llm.adapters.anthropic_adapter import AnthropicAdapter, _split_system, _text_of
from app.llm.config import LLMSettings, LLMTarget
from app.llm.errors import LLMConfigurationError
from app.llm.roles import ModelRole
from app.llm.types import CompletionRequest, EmbeddingRequest, Message, Role, system, user


def settings(**overrides) -> LLMSettings:
    base = {"llm_target": "anthropic", "anthropic_api_key": "sk-ant-test", "llm_capabilities": "json_output"}
    return LLMSettings(**{**base, **overrides})


def request(*messages: Message, json_output: bool = False) -> CompletionRequest:
    return CompletionRequest(model="test-model", messages=tuple(messages), json_output=json_output)


class TestSelectingIt:
    def test_the_target_resolves_to_the_anthropic_adapter(self):
        assert build_adapter(settings()).name == "anthropic"

    def test_a_missing_key_is_refused_at_construction(self):
        """Not at the first call, halfway through an investigation."""
        with pytest.raises(LLMConfigurationError) as error:
            build_adapter(settings(anthropic_api_key=""))

        assert "ANTHROPIC_API_KEY" in str(error.value)

    def test_the_key_may_come_from_a_named_variable(self, monkeypatch):
        """So a secret manager can inject it without it landing in a file."""
        monkeypatch.setenv("SOME_VAULT_ENTRY", "sk-ant-from-vault")

        endpoint = settings(anthropic_api_key="", anthropic_api_key_env="SOME_VAULT_ENTRY").endpoint()

        assert endpoint.api_key == "sk-ant-from-vault"

    def test_the_key_is_never_in_the_redacted_config(self):
        redacted = settings().endpoint().redacted()

        assert redacted["api_key"] == "set"
        assert "sk-ant-test" not in str(redacted)


class TestWhichModelAnswers:
    def test_it_has_a_default_so_a_key_is_the_only_thing_needed(self):
        # Named empty on purpose. The test environment sets LLM_DEFAULT_MODEL,
        # and a default model an operator named outranks this one - which is
        # the whole point of a default and was, for a while, the opposite of
        # what happened.
        resolved = settings(llm_default_model="").resolve_model(ModelRole.AUDIT_REASONING)

        assert resolved.model == "claude-opus-5"

    def test_the_operator_can_name_another(self):
        resolved = settings(anthropic_model="claude-sonnet-5").resolve_model(ModelRole.AUDIT_REASONING)

        assert resolved.model == "claude-sonnet-5"

    def test_a_role_override_still_wins(self):
        """One role may run on a different model from the rest."""
        resolved = settings(llm_role_document_analysis_model="claude-haiku-4-5").resolve_model(
            ModelRole.DOCUMENT_ANALYSIS
        )

        assert resolved.model == "claude-haiku-4-5"


class TestTheGatewayIsNotInherited:
    def test_an_unrelated_anthropic_base_url_does_not_move_the_endpoint(self, monkeypatch):
        """Developer tooling sets ANTHROPIC_BASE_URL on the same machine.

        Reading it here would send audits through a host nobody configured, and
        the redacted config would report it as intended.
        """
        monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://someone-elses-gateway.example.com")

        assert settings().endpoint().base_url is None

    def test_a_gateway_is_used_when_it_is_asked_for(self):
        endpoint = settings(anthropic_gateway_url="https://gateway.example.com/").endpoint()

        assert endpoint.base_url == "https://gateway.example.com"


class TestTheSystemPromptTravelsSeparately:
    def test_it_is_lifted_out_of_the_message_list(self):
        """Claude carries it outside the conversation, unlike an OpenAI shape."""
        prompt, messages = _split_system(request(system("You are an auditor."), user("Case 1.")))

        assert prompt == "You are an auditor."
        assert messages == [{"role": "user", "content": "Case 1."}]

    def test_two_system_messages_keep_the_order_they_were_written_in(self):
        prompt, _ = _split_system(request(system("First."), system("Second."), user("Go.")))

        assert prompt == "First.\n\nSecond."

    def test_asking_for_json_says_so_in_the_system_prompt(self):
        prompt, _ = _split_system(request(system("Base."), user("Go."), json_output=True))

        assert "single JSON object" in prompt

    def test_the_conversation_keeps_its_own_roles(self):
        _, messages = _split_system(
            request(user("Question."), Message(Role.ASSISTANT, "Answer."), user("Follow up."))
        )

        assert [m["role"] for m in messages] == ["user", "assistant", "user"]


class TestTheAnswerIsNotTheReasoning:
    def test_thinking_blocks_are_left_out(self):
        """A model's working, returned as a finding, is a finding with no basis."""

        class Block:
            def __init__(self, type_: str, text: str) -> None:
                self.type, self.text = type_, text

        class Reply:
            content = [Block("thinking", "weighing it up"), Block("text", '{"risk":"low"}')]

        assert _text_of(Reply()) == '{"risk":"low"}'

    def test_a_reply_with_no_text_block_is_empty_rather_than_invented(self):
        class Reply:
            content = []

        assert _text_of(Reply()) == ""


class TestEmbeddings:
    async def test_it_refuses_rather_than_substituting_a_provider(self):
        """The corpus is bound to whatever embedded it; a silent swap is a rebuild."""
        adapter = AnthropicAdapter(settings().endpoint())

        with pytest.raises(LLMConfigurationError) as error:
            await adapter.embed(EmbeddingRequest(model="m", inputs=("text",)))

        assert "EMBEDDING_TARGET" in str(error.value)

    def test_the_embedding_target_is_selected_separately(self):
        """Generation on Claude, embeddings on whatever holds the corpus."""
        resolved = settings(embedding_target=LLMTarget.ECHO)

        assert resolved.embedding_target is LLMTarget.ECHO
