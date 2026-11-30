"""A deployment may name a different provider for generation and embeddings.

It has to. Anthropic serves no embedding endpoint, so an environment that puts
generation on Anthropic and leaves embeddings to follow it has configured a
corpus that cannot be searched - and the failure arrives as a configuration
error on the first retrieval, hours after the deploy reported success.

So the two are named separately, and the properties below are the ones that
cannot be read off a running service in time to matter:

- every environment says where generation runs, rather than inheriting it;
- an Anthropic environment names the key it will be refused without;
- embeddings are pinned to something that embeds, never left to follow a
  target that does not;
- and no Anthropic environment declares ``temperature``, which current models
  reject with a 400 rather than ignore.

Checked by reading the deployment file, because nothing else would notice any
of them going wrong: each one produces a service that starts, reports itself
healthy, and fails later.
"""

import pathlib
import re

DEPLOY = pathlib.Path(__file__).resolve().parents[2] / "deploy" / "environments.sh"
RENDER = pathlib.Path(__file__).resolve().parents[2] / "deploy" / "render-and-deploy.sh"

#: Targets that can produce the vectors a corpus is retrieved by. The one that
#: cannot is the whole reason this file exists.
EMBEDS = {"openai_compatible", "echo", "humain"}

_BLOCK = re.compile(r"^  ([a-z]+)\)$")
_ASSIGN = re.compile(r"^    ([A-Z_]+)=(.*)$")


def environments() -> dict[str, dict[str, str]]:
    """Each named environment's assignments, as the deploy script sets them."""
    found: dict[str, dict[str, str]] = {}
    current: dict[str, str] | None = None
    for line in DEPLOY.read_text().splitlines():
        block = _BLOCK.match(line)
        if block:
            current = found.setdefault(block.group(1), {})
            continue
        assignment = _ASSIGN.match(line)
        if assignment and current is not None:
            current[assignment.group(1)] = assignment.group(2).strip().strip('"')
    return found


class TestEveryEnvironmentSaysWhereGenerationRuns:
    def test_the_parser_finds_the_environments_to_check(self):
        """Not a count of them - that is the deployment's to decide, and this
        asked for two after the file had been collapsed to one.

        What it guards is the failure that would make every check below pass
        without looking: a parser that matched nothing loops over nothing and
        reports a clean file. Which is the same false pass the engine's own
        rule about empty populations exists to prevent.
        """
        assert environments(), "the parser found no environments to check"

    def test_the_target_is_named_and_not_inherited(self):
        """A target left to a default is a target nobody chose - and the
        default is the one that was right before Anthropic was an option."""
        for name, settings in environments().items():
            assert settings.get("LLM_TARGET"), f"{name} names no LLM_TARGET"


class TestAnthropicNamesWhatItNeeds:
    def test_a_key_is_named_wherever_the_target_is_anthropic(self):
        """The renderer refuses without one, several minutes into a build."""
        for name, settings in environments().items():
            if settings.get("LLM_TARGET") == "anthropic":
                assert settings.get("LLM_SECRET"), f"{name} is on anthropic and names no secret"

    def test_temperature_is_not_declared_against_it(self):
        """Current Anthropic models reject the parameter with a 400 rather
        than ignoring it, so declaring it fails every call rather than tuning
        one. The service drops an undeclared temperature and traces the
        omission, which is why removing it costs nothing."""
        for name, settings in environments().items():
            if settings.get("LLM_TARGET") == "anthropic":
                assert "temperature" not in settings.get("CAPABILITIES", ""), (
                    f"{name} declares temperature against a model that refuses it"
                )


class TestEmbeddingsArePinnedToSomethingThatEmbeds:
    def test_no_environment_leaves_them_following_a_target_that_cannot(self):
        """``resolved_embedding_target`` falls back to ``llm_target``, so an
        unset embedding target on Anthropic resolves to Anthropic - and every
        retrieval raises instead of returning passages."""
        for name, settings in environments().items():
            if settings.get("LLM_TARGET") in EMBEDS:
                continue
            # Generation is on a target that does not embed, so embeddings must
            # be sent somewhere of their own.
            assert settings.get("EMBEDDING_BASE_URL"), (
                f"{name} puts generation on {settings['LLM_TARGET']}, which serves no "
                "embeddings, and gives embeddings no host of their own"
            )

    def test_a_separate_host_is_given_its_own_key(self):
        """Left to fall back, the embedding host is sent the generation key -
        which for two providers is the wrong credential, not a missing one."""
        for name, settings in environments().items():
            host = settings.get("EMBEDDING_BASE_URL", "")
            if not host or host == settings.get("LLM_BASE_URL", ""):
                continue
            assert settings.get("EMBEDDING_SECRET"), f"{name} embeds at {host} on the generation key"


class TestTheRendererActsOnTheTarget:
    def test_it_emits_the_anthropic_credential_rather_than_a_gateways(self):
        body = RENDER.read_text()

        assert "ANTHROPIC_API_KEY" in body
        # The generation target is rendered rather than written in. Scoped to
        # the LLM_TARGET line: the embeddings fragment pins its own target to
        # openai_compatible as a literal, which is correct and has to stay -
        # the first version of this test forbade the string everywhere and
        # failed on exactly that.
        assert "value: ${LLM_TARGET}" in body
        assert not re.search(r"name: LLM_TARGET\s*\n\s*value: openai_compatible", body), (
            "the generation target is still a literal"
        )

    def test_remoteness_is_asked_once_and_not_read_off_the_url(self):
        """Anthropic is remote with no base URL, so the sidecar and egress
        decisions cannot read the URL: one attached a multi-gigabyte sidecar to
        serve nothing, the other left the service unable to reach the API."""
        body = RENDER.read_text()

        assert "GENERATION_REMOTE" in body
        assert 'if [ -z "${LLM_BASE_URL}" ] || [ -z "${EMBEDDING_BASE_URL}" ]' not in body
