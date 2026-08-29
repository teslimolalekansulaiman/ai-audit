"""Architecture acceptance tests.

These enforce the separation itself rather than any behaviour: they parse the
source of the VAT audit application and fail if provider knowledge leaks into
it. Comments and docstrings are excluded from the literal scans (the AST omits
comments, and docstrings are filtered), so a file may *describe* LiteLLM or
HUMAIN while being forbidden from *using* them.
"""

import ast
from pathlib import Path

import pytest

from app.ai import DocumentAnalysisAgent, VatInvestigationAgent
from app.llm import (
    InMemoryTraceSink,
    LLMService,
    LLMSettings,
    ModelRole,
    PendingHumainSpecification,
    UnsupportedCapabilityError,
)
from app.llm.adapters import build_adapter
from app.llm.adapters.echo import EchoAdapter

APP = Path(__file__).resolve().parents[1] / "app"

#: The AI application layer: agents, prompts, RAG orchestration.
AI_LAYER = sorted((APP / "ai").glob("*.py"))

#: The VAT audit business logic and its API surface.
VAT_LAYER = [
    APP / "services.py",
    APP / "assessments.py",
    APP / "documents.py",
    APP / "observability.py",
    APP / "models.py",
    APP / "schemas.py",
    APP / "routers" / "cases.py",
    APP / "routers" / "reference.py",
    APP / "routers" / "documents.py",
    APP / "routers" / "assessments.py",
    APP / "routers" / "investigation.py",
    *sorted((APP / "domain").glob("*.py")),
    # The investigation workspace and its rule engine: the largest body of
    # business logic, and the one most likely to reach for a model directly.
    *sorted((APP / "investigation").glob("*.py")),
    *sorted((APP / "rules").glob("*.py")),
    # Probes are the one thing a model will be allowed to author into, so the
    # package that defines and executes them is held to the same guarantees as
    # the rule engine: no provider, no model name, no way out to the network.
    *sorted((APP / "probes").glob("*.py")),
    *sorted((APP / "ingest").glob("*.py")),
    # The regulatory knowledge layer. It resolves an embedding model and a
    # generation model through LLMService and must know nothing about either -
    # a corpus is expensive to rebuild, so the ability to move the embedding
    # model by configuration alone is the whole reason its binding is explicit.
    *sorted((APP / "rag").rglob("*.py")),
    APP / "routers" / "rag.py",
]

APPLICATION_FILES = AI_LAYER + VAT_LAYER

#: SDKs and abstraction layers that must never appear above the adapter layer.
FORBIDDEN_MODULES = {
    "litellm",
    "openai",
    "anthropic",
    "google",
    "google.generativeai",
    "genai",
    "boto3",
    "botocore",
    "cohere",
    "mistralai",
    "ollama",
    "groq",
    "replicate",
    "together",
    "huggingface_hub",
    "transformers",
    "langchain",
    "llama_index",
    # Direct HTTP would mean an agent talking to a model itself.
    "httpx",
    "requests",
    "aiohttp",
    "urllib.request",
}

#: Substrings that betray a hardcoded model identifier.
MODEL_NAME_MARKERS = (
    "gpt-",
    "claude-",
    "gemini-",
    "llama-",
    "mistral-",
    "text-embedding",
    "deepseek",
    "command-r",
    "titan-",
    "o1-",
    "o3-",
    "o4-",
)

#: Provider/platform names that must not appear as literals in application code
#: (a literal is how `if provider == "humain":` would be written).
PROVIDER_LITERALS = {
    "openai",
    "anthropic",
    "gemini",
    "google",
    "bedrock",
    "azure",
    "litellm",
    "humain",
    "groq",
    "cohere",
    "ollama",
}


def parse(path: Path) -> ast.Module:
    return ast.parse(path.read_text(), filename=str(path))


def imported_modules(tree: ast.Module) -> set[str]:
    """Absolute module names imported by a file (relative imports excluded)."""
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            modules.add(node.module)
    return modules


def string_literals(tree: ast.Module) -> list[str]:
    """Every string literal except docstrings."""
    docstring_ids: set[int] = set()
    for node in ast.walk(tree):
        body = getattr(node, "body", None)
        if isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef) and body:
            first = body[0]
            if (
                isinstance(first, ast.Expr)
                and isinstance(first.value, ast.Constant)
                and isinstance(first.value.value, str)
            ):
                docstring_ids.add(id(first.value))
    return [
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstring_ids
    ]


def relative(path: Path) -> str:
    """The path as the assertions below write it: forward slashes on every OS.

    ``str()`` on a Path yields backslashes on Windows, which no literal here
    matches - the confinement tests then fail on the developer's machine and
    pass in CI, which is the wrong way round for a guard rail.
    """
    return path.relative_to(APP.parent).as_posix()


# ---------------------------------------------------------------- 1, 2, 5, 10
@pytest.mark.parametrize("path", APPLICATION_FILES, ids=relative)
def test_application_layer_imports_no_provider_sdk(path: Path):
    """(1) Agents never instantiate provider clients. (2) They never call LiteLLM."""
    offenders = set()
    for module in imported_modules(parse(path)):
        root = module.split(".")[0]
        if module in FORBIDDEN_MODULES or root in FORBIDDEN_MODULES:
            offenders.add(module)
    assert not offenders, f"{relative(path)} imports provider/transport modules: {sorted(offenders)}"


@pytest.mark.parametrize("path", APPLICATION_FILES, ids=relative)
def test_application_layer_never_imports_an_adapter(path: Path):
    """Application code depends on LLMService, never on a concrete adapter."""
    text = path.read_text()
    tree = parse(path)
    imports = imported_modules(tree)
    assert not any("adapters" in module for module in imports), f"{relative(path)} imports an adapter module"
    # Relative imports are not captured above, so check the source form too.
    assert "llm.adapters" not in text and "from .adapters" not in text, (
        f"{relative(path)} reaches into the adapter layer"
    )


#: XML namespace URIs identify a schema; nothing is ever fetched from them, so
#: they are not endpoints. Named individually rather than exempting all URLs.
XML_NAMESPACES = (
    "http://schemas.openxmlformats.org/",
    "http://schemas.microsoft.com/",
    "http://www.w3.org/",
    "http://purl.org/",
)


@pytest.mark.parametrize("path", APPLICATION_FILES, ids=relative)
def test_no_hardcoded_model_names_endpoints_or_credentials(path: Path):
    """(11) No model names, credentials or provider URLs in business logic."""
    for literal in string_literals(parse(path)):
        lowered = literal.lower()
        if lowered.startswith(XML_NAMESPACES):
            continue
        assert not lowered.startswith(("http://", "https://")), (
            f"{relative(path)} hardcodes an endpoint: {literal!r}"
        )
        for marker in MODEL_NAME_MARKERS:
            assert marker not in lowered, f"{relative(path)} hardcodes a model name ({marker!r}): {literal!r}"
        assert not lowered.startswith("sk-"), f"{relative(path)} contains an API-key-shaped literal"


@pytest.mark.parametrize("path", APPLICATION_FILES, ids=relative)
def test_no_provider_branching_in_application_code(path: Path):
    """(10) No `if provider == ...` anywhere in the AI or VAT layers."""
    offenders = {
        literal for literal in string_literals(parse(path)) if literal.strip().lower() in PROVIDER_LITERALS
    }
    assert not offenders, (
        f"{relative(path)} contains provider literals (provider branching?): {sorted(offenders)}"
    )


def test_litellm_is_confined_to_one_file():
    """LiteLLM stays an implementation detail: swapping it means editing one file."""
    importers = [
        relative(path)
        for path in sorted(APP.rglob("*.py"))
        if any(module.split(".")[0] == "litellm" for module in imported_modules(parse(path)))
        or "import litellm" in path.read_text()
    ]
    assert importers == ["app/llm/adapters/litellm_adapter.py"], f"litellm referenced by: {importers}"


def test_the_anthropic_sdk_is_confined_to_one_file():
    """Claude is a target, not the architecture: one file may import its SDK."""
    importers = [
        relative(path)
        for path in sorted(APP.rglob("*.py"))
        if any(module.split(".")[0] == "anthropic" for module in imported_modules(parse(path)))
    ]
    assert importers == ["app/llm/adapters/anthropic_adapter.py"], f"anthropic referenced by: {importers}"


def humain_references_in_code(tree: ast.Module) -> set[str]:
    """HUMAIN mentions in executable code: imports, literals and identifiers.

    Docstrings and comments are excluded on purpose - a module may explain that
    HUMAIN is the deployment target while carrying no dependency on it.
    """
    found = {module for module in imported_modules(tree) if "humain" in module.lower()}
    found |= {literal for literal in string_literals(tree) if "humain" in literal.lower()}
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and "humain" in node.id.lower():
            found.add(node.id)
        elif isinstance(node, ast.Attribute) and "humain" in node.attr.lower():
            found.add(node.attr)
    return found


def test_humain_specifics_are_confined_to_the_llm_layer():
    """(7) HUMAIN integration stays inside the infrastructure layer."""
    offenders = {
        relative(path): sorted(references)
        for path in sorted(APP.rglob("*.py"))
        if not relative(path).startswith("app/llm/")
        and (references := humain_references_in_code(parse(path)))
    }
    assert not offenders, f"HUMAIN referenced in code outside app/llm/: {offenders}"


def test_only_the_adapter_registry_branches_on_target():
    """The single permitted branch on platform lives in the adapter registry."""
    offenders = [
        relative(path)
        for path in sorted((APP / "llm").rglob("*.py"))
        if "LLMTarget." in path.read_text()
        and relative(path)
        not in {
            "app/llm/config.py",
            "app/llm/adapters/__init__.py",
            "app/llm/service.py",
        }
    ]
    assert not offenders, f"target branching leaked into: {offenders}"


# ------------------------------------------------------------------ 3, 4, 12
class TestConfigurationDrivesSelection:
    @staticmethod
    def _service(sink, **overrides) -> LLMService:
        base = {
            "llm_target": "echo",
            "llm_default_model": "shared-model",
            "llm_capabilities": "json_output,document_understanding",
        }
        return LLMService(LLMSettings(**{**base, **overrides}), adapter=EchoAdapter(), trace_sink=sink)

    async def test_generation_model_changes_with_configuration_alone(self):
        """(3, 4) Same agent class, different model, zero code change."""
        traces = []
        for model in ("humain-a", "humain-b"):
            sink = InMemoryTraceSink()
            agent = VatInvestigationAgent(self._service(sink, llm_role_audit_reasoning_model=model))
            await agent.run(
                case_id="VAT-2026-00001",
                creation_reason="r",
                tax_period="2025",
                activities="46",
                findings="f",
            )
            traces.append(sink.traces[0].model)
        assert traces == ["humain-a", "humain-b"]

    async def test_embedding_model_is_configured_independently(self):
        """(5) Generation and embedding move separately.

        Exercised through the embedding gateway rather than through the corpus:
        the property is about which model a role resolves to, and the database
        is not part of it.
        """
        from app.rag import embeddings

        sink = InMemoryTraceSink()
        service = self._service(
            sink, llm_embedding_model="embed-x", llm_role_rag_generation_model="gen-y"
        )
        result = await embeddings.embed(service, ["a passage"], purpose="test")
        assert result.binding.model == "embed-x"
        assert sink.traces[-1].model == "embed-x"
        assert service.model_for(ModelRole.RAG_GENERATION).model == "gen-y"

    async def test_the_embedding_platform_can_differ_from_the_generation_one(self):
        """A corpus is bound to its embedding model and expensive to rebuild, so
        that model has to be movable without touching where reasoning runs."""
        from app.llm.adapters import build_adapter, build_embedding_adapter

        shared = LLMSettings(llm_target="echo", llm_default_model="m")
        assert build_embedding_adapter(shared) is None

        split = LLMSettings(
            llm_target="echo",
            llm_default_model="m",
            embedding_target="openai_compatible",
            embedding_base_url="https://embeddings.example/v1",
        )
        assert build_adapter(split).name == "echo"
        assert build_embedding_adapter(split) is not None

    async def test_all_roles_on_one_model_then_split(self):
        """(12) Both configurations work against identical application code."""
        shared = InMemoryTraceSink()
        await DocumentAnalysisAgent(self._service(shared)).run(case_id="c", document_text="d")
        assert shared.traces[0].model == "shared-model"

        split = InMemoryTraceSink()
        await DocumentAnalysisAgent(
            self._service(split, llm_role_document_analysis_model="dedicated-vision")
        ).run(case_id="c", document_text="d")
        assert split.traces[0].model == "dedicated-vision"


# ---------------------------------------------------------------------- 7, 9
class TestHumainIsolation:
    async def test_agents_are_unaware_of_the_humain_native_adapter(self):
        """(7) Selecting Path B changes the adapter and nothing above it.

        The pending-specification error surfaces through the normal LLM error
        channel; the agent contains no HUMAIN handling of any kind.
        """
        settings = LLMSettings(
            llm_target="humain",
            humain_protocol="native",
            humain_base_url="https://humain.example",
            humain_model="humain-1",
            llm_capabilities="json_output,document_understanding",
        )
        service = LLMService(settings, trace_sink=InMemoryTraceSink())
        assert service.adapter_name == "humain-native"

        with pytest.raises(PendingHumainSpecification) as error:
            await DocumentAnalysisAgent(service).run(case_id="c", document_text="d")
        assert "docs/HUMAIN-INTEGRATION.md" in str(error.value)

    def test_switching_protocol_only_changes_the_adapter(self):
        common = {
            "llm_target": "humain",
            "humain_base_url": "https://humain.example/v1",
            "humain_model": "humain-1",
        }
        path_a = LLMSettings(**common, humain_protocol="openai")
        path_b = LLMSettings(**common, humain_protocol="native")

        assert build_adapter(path_a).name == "humain-openai"
        assert build_adapter(path_b).name == "humain-native"
        # The role mapping the application sees is identical either way.
        assert {r: path_a.resolve_model(r).model for r in ModelRole} == {
            r: path_b.resolve_model(r).model for r in ModelRole
        }


class TestExplicitFailures:
    async def test_unsupported_capability_fails_rather_than_degrading(self):
        """(9) No silent downgrade when the model cannot do what is required."""
        service = LLMService(
            LLMSettings(llm_target="echo", llm_default_model="m", llm_capabilities="json_output"),
            adapter=EchoAdapter(),
            trace_sink=InMemoryTraceSink(),
        )
        with pytest.raises(UnsupportedCapabilityError):
            await DocumentAnalysisAgent(service).run(case_id="c", document_text="d")


class TestSubstrateBoundaries:
    """(10) What the shared AI substrate is allowed to reach.

    The AI layer is now something several capabilities are built on rather than
    four agents nobody calls, so the boundaries have to hold as structure rather
    than as convention. Each of these is a property a reviewer would otherwise
    have to re-establish by reading every capability that gets added later.
    """

    def test_the_case_snapshot_cannot_carry_register_rows(self):
        """A prompt never sees the taxpayer's transactions.

        Enforced by what the module imports: the snapshot is built from computed
        results, and the row tables are not among the names it can reach. A
        capability that wants lines has to go through a tool, which bounds the
        sample and records that it asked.
        """
        source = ast.parse((APP / "ai" / "context.py").read_text())
        imported = {
            alias.name
            for node in ast.walk(source)
            if isinstance(node, ast.ImportFrom)
            for alias in node.names
        }
        assert "RegisterRow" not in imported
        assert "EvidenceRow" not in imported

    def test_tool_schemas_name_no_provider_format(self):
        """Tool declarations are ours, not a copy of one vendor's schema."""
        from app.ai.tools import Capability as ToolCapability
        from app.ai.tools import schemas_for

        rendered = repr([schemas_for(c) for c in ToolCapability]).lower()
        for token in ("openai", "anthropic", "gemini", "bedrock", "azure", "litellm", "humain"):
            assert token not in rendered

    def test_a_capability_cannot_call_a_tool_it_was_not_granted(self):
        """The allow-list is checked at invocation, not only at declaration.

        Declaring a narrow tool set is not a control if the dispatcher will run
        anything it is handed - which is exactly what a prompt injection would
        try. The refusal has to happen where the call is made.
        """
        import asyncio

        from app.ai.tools import Capability as ToolCapability
        from app.ai.tools import ToolContext, invoke

        ctx = ToolContext(session=None, case_id=None)
        call = asyncio.run(invoke(ctx, ToolCapability.CHAT, "run_probe", {"key": "x", "spec": {}}))
        assert not call.ok
        assert "not available" in (call.error or "")
        # And the refusal is recorded rather than silently dropped.
        assert ctx.calls == [call]

    async def test_regulation_is_reached_through_a_port(self):
        """No capability holds a corpus; they hold whatever is configured.

        This is what let the RAG layer connect without the investigator, chat
        or the drafter changing: they depend on the protocol, and the null
        implementation is a legitimate binding rather than a placeholder. The
        corpus-backed implementation satisfies the same protocol.
        """
        from app.ai.regulation import NullRegulationSource, RegulationSource, is_configured
        from app.rag.source import CorpusRegulationSource

        source = NullRegulationSource()
        assert isinstance(source, RegulationSource)
        assert await source.search("zero rating", top_k=5) == []
        assert isinstance(CorpusRegulationSource, type)
        assert hasattr(CorpusRegulationSource, "search")
        assert not is_configured(source)
