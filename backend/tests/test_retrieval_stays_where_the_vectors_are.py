"""Choosing the local models moves retrieval too, unless there is nothing there.

Generation served beside the application while retrieval still calls a hosted
service is not local, and the deployment that chose local is the one least able
to see it. So a profile may move the embeddings - and the three settings beside
them, because they are properties of the endpoint rather than preferences: this
deployment's gateway returns exactly one vector however many texts are sent, so
it embeds one at a time and sixteen at once, while the sidecar returns one per
input and wants the opposite. Moving the model alone would either embed a
sixty-fourth of the corpus looking perfectly ingested, or queue sixteen requests
at one process and call it parallelism.

The switch is allowed before the corpus has been embedded under the new model,
because refusing it would make a demonstration impossible and because the
back-fill is additive and can run afterwards. What is not allowed is doing that
quietly: a query embedded by a model no vector was produced by matches nothing,
retrieval returns no passages, and every component reports itself healthy. So
retrieval stays where the vectors are, and the fact that it did is carried out
to the screen.
"""

import json

import pytest

from app import model_profile
from app.llm.config import LLMSettings
from app.llm.errors import LLMConfigurationError

LOCAL = "On this deployment"

MOVES_EVERYTHING = {
    "llm_target": "openai_compatible",
    "llm_default_model": "gemma3:4b",
    "llm_capabilities": "json_output",
    "llm_embedding_model": "bge-m3",
    "embedding_target": "openai_compatible",
    "embedding_base_url": "http://localhost:11434/v1",
    "llm_embedding_batch_size": 64,
    "llm_embedding_concurrency": 1,
}


def settings(**profiles) -> LLMSettings:
    return LLMSettings(
        llm_target="anthropic",
        anthropic_api_key="test-key-not-a-real-one",
        llm_default_model="claude-opus-5-5",
        llm_capabilities="json_output,tool_calling",
        llm_embedding_model="gemini-embedding-2",
        llm_embedding_batch_size=1,
        llm_embedding_concurrency=16,
        openai_compatible_base_url="http://localhost:11434/v1",
        openai_compatible_api_key="ollama-local",
        llm_profiles=json.dumps(profiles) if profiles else "",
    )


@pytest.fixture(autouse=True)
def _forget_between_tests():
    model_profile.remember(None)
    yield
    model_profile.remember(None)


class TestTheyMoveAsASet:
    def test_the_whole_set_travels(self):
        chosen = settings(**{LOCAL: MOVES_EVERYTHING}).with_profile(LOCAL)

        assert chosen.llm_embedding_model == "bge-m3"
        assert chosen.llm_embedding_batch_size == 64
        assert chosen.llm_embedding_concurrency == 1

    def test_the_throughput_of_the_endpoint_it_left_is_not_carried_over(self):
        """One at a time and sixteen at once is what the gateway needs, and it
        is the wrong shape for a single process holding the weights."""
        configured = settings(**{LOCAL: MOVES_EVERYTHING})

        chosen = configured.with_profile(LOCAL)

        assert configured.llm_embedding_batch_size == 1
        assert chosen.llm_embedding_batch_size != configured.llm_embedding_batch_size

    def test_moving_them_without_naming_the_model_is_refused(self):
        """The model is what decides whether retrieval reaches anything; the
        rest describe the endpoint it moved to."""
        partial = {k: v for k, v in MOVES_EVERYTHING.items() if k != "llm_embedding_model"}

        with pytest.raises(LLMConfigurationError, match="without naming the model"):
            settings(**{LOCAL: partial}).profiles()

    def test_a_credential_is_still_refused(self):
        with pytest.raises(LLMConfigurationError, match="credential belongs in the environment"):
            settings(**{LOCAL: {**MOVES_EVERYTHING, "embedding_api_key": "no"}}).profiles()

    def test_a_profile_may_still_leave_them_alone(self):
        """Generation here, retrieval where it was: a legitimate arrangement,
        and the one that was deployed before any of this."""
        generation_only = {k: v for k, v in MOVES_EVERYTHING.items() if "embedding" not in k}

        chosen = settings(**{LOCAL: generation_only}).with_profile(LOCAL)

        assert chosen.llm_embedding_model == "gemini-embedding-2"


class TestWhenTheCorpusHasNothingUnderTheNewModel:
    def test_retrieval_stays_where_the_vectors_are(self):
        """Not refused, because the back-fill is additive and can run after -
        and not silent, because a query embedded under a model nothing was
        produced by matches nothing and reports no fault."""
        configured = settings(**{LOCAL: MOVES_EVERYTHING})
        model_profile.remember(LOCAL, embeddings_ready=False)

        serving = model_profile.settings_now(configured)

        assert serving.llm_embedding_model == "gemini-embedding-2"
        # The throughput follows the endpoint it is actually talking to.
        assert serving.llm_embedding_batch_size == 1
        assert serving.llm_embedding_concurrency == 16

    def test_generation_moves_anyway(self):
        """The half that works is not held back by the half that does not."""
        configured = settings(**{LOCAL: MOVES_EVERYTHING})
        model_profile.remember(LOCAL, embeddings_ready=False)

        serving = model_profile.settings_now(configured)

        assert serving.llm_default_model == "gemma3:4b"

    def test_the_shortfall_is_readable(self):
        model_profile.remember(LOCAL, embeddings_ready=False)

        assert model_profile.embeddings_ready() is False

    def test_once_the_corpus_is_there_retrieval_moves_too(self):
        configured = settings(**{LOCAL: MOVES_EVERYTHING})
        model_profile.remember(LOCAL, embeddings_ready=True)

        serving = model_profile.settings_now(configured)

        assert serving.llm_embedding_model == "bge-m3"
        assert serving.llm_embedding_batch_size == 64

    def test_a_profile_that_moves_nothing_never_falls_back(self):
        """There is nothing to fall back from, so readiness cannot strand it."""
        generation_only = {k: v for k, v in MOVES_EVERYTHING.items() if "embedding" not in k}
        configured = settings(**{LOCAL: generation_only})
        model_profile.remember(LOCAL, embeddings_ready=False)

        serving = model_profile.settings_now(configured)

        assert serving.llm_default_model == "gemma3:4b"
        assert serving.llm_embedding_model == "gemini-embedding-2"
