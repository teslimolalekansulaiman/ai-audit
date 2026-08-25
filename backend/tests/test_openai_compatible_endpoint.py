"""OpenAI compatibility treated as a protocol, not as a hosting assumption.

A stub server stands in for any OpenAI-compatible host - which is exactly what
HUMAIN Path A is. The tests assert that base URL, model id, credentials, custom
headers and API version all reach the wire from configuration alone.
"""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from app.llm import LLMService, LLMSettings, ModelRole, user
from app.llm.adapters import build_adapter

pytest.importorskip("litellm", reason="LiteLLM backs the OpenAI-protocol adapter")

RECEIVED: list[dict] = []


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):  # noqa: N802 - http.server API
        length = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(length) or b"{}")
        # HTTP header names are case-insensitive; normalise so assertions are stable.
        headers = {key.lower(): value for key, value in self.headers.items()}
        RECEIVED.append({"path": self.path, "headers": headers, "body": body})

        if self.path.endswith("/embeddings"):
            payload = {
                "object": "list",
                "data": [{"object": "embedding", "index": 0, "embedding": [0.1, 0.2, 0.3]}],
                "model": body.get("model", ""),
                "usage": {"prompt_tokens": 4, "total_tokens": 4},
            }
        else:
            payload = {
                "id": "stub-1",
                "object": "chat.completion",
                "created": 0,
                "model": body.get("model", ""),
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": "stubbed answer"},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 11, "completion_tokens": 3, "total_tokens": 14},
            }

        encoded = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)

    def log_message(self, *args):  # Keep the test output clean.
        return


@pytest.fixture
def stub_server(monkeypatch):
    # The sandbox routes outbound HTTP through a proxy; localhost must bypass it.
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")

    RECEIVED.clear()
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}/v1"
    finally:
        server.shutdown()
        server.server_close()


def settings_for(base_url: str, **overrides) -> LLMSettings:
    base = {
        "llm_target": "openai_compatible",
        "openai_compatible_base_url": base_url,
        "openai_compatible_api_key": "configured-key",
        "llm_default_model": "custom-deployment-name",
        "llm_capabilities": "json_output,temperature",
        "llm_max_retries": 0,
    }
    return LLMSettings(**{**base, **overrides})


class TestOpenAICompatibleTransport:
    async def test_completion_reaches_the_configured_endpoint(self, stub_server):
        service = LLMService(settings_for(stub_server), trace_sink=None)
        result = await service.complete(role=ModelRole.AUDIT_REASONING, messages=[user("assess")])

        assert result.text == "stubbed answer"
        assert result.usage.input_tokens == 11 and result.usage.output_tokens == 3

        request = RECEIVED[0]
        assert request["path"] == "/v1/chat/completions"
        # The configured deployment name goes on the wire unprefixed; the
        # `openai/` routing prefix is an adapter detail.
        assert request["body"]["model"] == "custom-deployment-name"
        assert request["headers"]["authorization"] == "Bearer configured-key"

    async def test_model_and_endpoint_come_only_from_configuration(self, stub_server):
        """Repointing the deployment needs no code change."""
        service = LLMService(settings_for(stub_server, llm_default_model="another-deployment"))
        await service.complete(role=ModelRole.REPORT_GENERATION, messages=[user("draft")])
        assert RECEIVED[0]["body"]["model"] == "another-deployment"

    async def test_custom_headers_are_sent(self, stub_server):
        service = LLMService(
            settings_for(stub_server, openai_compatible_headers='{"X-Tenant": "zatca-audit"}')
        )
        await service.complete(role=ModelRole.AUDIT_REASONING, messages=[user("hi")])
        assert RECEIVED[0]["headers"].get("x-tenant") == "zatca-audit"

    async def test_inference_parameters_are_configuration_driven(self, stub_server):
        service = LLMService(settings_for(stub_server, llm_temperature=0.15, llm_max_output_tokens=512))
        await service.complete(role=ModelRole.AUDIT_REASONING, messages=[user("hi")])
        body = RECEIVED[0]["body"]
        assert body["temperature"] == 0.15
        assert body["max_tokens"] == 512

    async def test_json_output_is_requested_when_asked(self, stub_server):
        service = LLMService(settings_for(stub_server))
        await service.complete(role=ModelRole.AUDIT_REASONING, messages=[user("hi")], json_output=True)
        assert RECEIVED[0]["body"]["response_format"] == {"type": "json_object"}

    async def test_embeddings_use_the_embedding_role_and_endpoint(self, stub_server):
        service = LLMService(settings_for(stub_server, llm_embedding_model="custom-embedder"))
        result = await service.embed(texts=["a regulatory clause"])

        assert result.vectors == ((0.1, 0.2, 0.3),)
        request = RECEIVED[0]
        assert request["path"] == "/v1/embeddings"
        assert request["body"]["model"] == "custom-embedder"

    async def test_api_key_from_a_named_environment_variable(self, stub_server, monkeypatch):
        monkeypatch.setenv("PLATFORM_TOKEN", "from-env-var")
        service = LLMService(
            settings_for(
                stub_server, openai_compatible_api_key="", openai_compatible_api_key_env="PLATFORM_TOKEN"
            )
        )
        await service.complete(role=ModelRole.AUDIT_REASONING, messages=[user("hi")])
        assert RECEIVED[0]["headers"]["authorization"] == "Bearer from-env-var"


class TestHumainPathA:
    """The same protocol, selected as the HUMAIN target."""

    async def test_humain_openai_endpoint_is_driven_entirely_by_configuration(self, stub_server):
        settings = LLMSettings(
            llm_target="humain",
            humain_protocol="openai",
            humain_base_url=stub_server,
            humain_api_key="humain-key",
            humain_model="humain-deployment-1",
            llm_capabilities="json_output",
        )
        service = LLMService(settings)
        assert build_adapter(settings).name == "humain-openai"

        result = await service.complete(role=ModelRole.AUDIT_REASONING, messages=[user("assess")])

        assert result.text == "stubbed answer"
        request = RECEIVED[0]
        assert request["path"] == "/v1/chat/completions"
        assert request["body"]["model"] == "humain-deployment-1"
        assert request["headers"]["authorization"] == "Bearer humain-key"

    async def test_agents_run_unchanged_against_humain_path_a(self, stub_server):
        """The whole point: the agent code is identical to every other target."""
        from app.ai import VatInvestigationAgent

        service = LLMService(
            LLMSettings(
                llm_target="humain",
                humain_protocol="openai",
                humain_base_url=stub_server,
                humain_api_key="humain-key",
                humain_model="humain-deployment-1",
                llm_capabilities="json_output",
            )
        )
        output = await VatInvestigationAgent(service).run(
            case_id="VAT-2026-00001",
            creation_reason="refund pattern",
            tax_period="2025",
            activities="46",
            findings="none",
        )
        assert output == "stubbed answer"
        assert RECEIVED[0]["body"]["model"] == "humain-deployment-1"
