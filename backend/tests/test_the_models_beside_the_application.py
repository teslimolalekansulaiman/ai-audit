"""The deployment offers the models served beside it, as a second choice.

Both endpoints are configured at once and the profile decides which is used, so
moving between them is a row in a table rather than six minutes of build. That
costs something whether or not anybody picks it - the sidecar's image carries
the weights and its memory is reserved on every revision - and the point of
these checks is the things that would be wrong in ways nobody would see.

The first is the one that would look like it worked. A profile that moves the
target but leaves a role naming a hosted model would ask the local model for
claude-haiku-5-5: the switch appears to take, and every call fails on a model
that is not there. Every role is cleared by name, and this counts them.

The second is capabilities. A small model does not do what the hosted ones do,
and a capability declared against one that cannot is an error on every call
rather than a quieter answer - which is the failure the deployment file already
warns about for reasoning_controls.

The third is that no credential may be written into a profile. Keys stay in the
environment, where they always were; a profile selects between endpoints and
carries nothing it would be dangerous to store.
"""

import pathlib
import re

from app.llm.config import LLMSettings
from app.llm.roles import GENERATION_ROLES

DEPLOY = pathlib.Path(__file__).resolve().parents[2] / "deploy"
ENVIRONMENTS = (DEPLOY / "environments.sh").read_text()
RENDERER = (DEPLOY / "render-and-deploy.sh").read_text()
BUILD = (DEPLOY / "cloudbuild.sidecar.yaml").read_text()


def declared(name: str) -> list[str]:
    return re.findall(rf"^    {name}=(.*)$", ENVIRONMENTS, re.M)


#: The environments the file declares, read from it rather than listed here.
#:
#: Naming them in this file is how these checks went stale: they asked about
#: `dev` and `stable` after the deployment had been collapsed to one
#: environment, so three of them failed on a file that was correct. The set is
#: the deployment's to decide; what is checked is that each one holds together.
DECLARED: tuple[str, ...] = tuple(re.findall(r"^  ([a-z0-9]+)\)$", ENVIRONMENTS, re.M))


class TestEveryEnvironmentDecidesDeliberately:
    def test_each_one_says_whether_it_offers_them(self):
        """Blank has to be deliberate: a variable passed empty replaces a
        build's default rather than falling back to it."""
        blocks = re.findall(r"^  [a-z]+\)$", ENVIRONMENTS, re.M)

        assert len(declared("LOCAL_MODELS")) == len(blocks)

    def test_an_environment_that_offers_them_names_a_model(self):
        for index, offered in enumerate(declared("LOCAL_MODELS")):
            if offered.strip().strip('"') == "true":
                assert declared("LOCAL_GENERATION_MODEL")[index].strip().strip('"')

    def test_an_environment_that_offers_them_names_both_choices(self):
        """The configured models need a name too, or the screen can offer the
        local ones and nothing to go back to."""
        for index, offered in enumerate(declared("LOCAL_MODELS")):
            if offered.strip().strip('"') == "true":
                assert declared("LOCAL_PROFILE_NAME")[index].strip().strip('"')
                assert declared("HOSTED_PROFILE_NAME")[index].strip().strip('"')


class TestTheFileCanActuallyBeRead:
    """Sourced, not parsed. `bash -n` reads this file as syntactically valid
    whatever is in it, and the thing that broke a deploy was syntactically
    perfect: a value with spaces and no quotes around it assigns the first word
    and runs the rest as a command. The build failed in forty-seven seconds
    with "this: command not found", and nothing before it had looked.
    """

    #: Read back by name rather than by eval: the point is to run the file, not
    #: to write another shell puzzle on top of it.
    WANTED = (
        "LOCAL_MODELS",
        "LOCAL_GENERATION_MODEL",
        "LOCAL_CAPABILITIES",
        "LOCAL_PROFILE_NAME",
        "HOSTED_PROFILE_NAME",
        "LOCAL_EMBEDDING_MODEL",
        "LOCAL_EMBEDDING_BATCH_SIZE",
        "LOCAL_EMBEDDING_CONCURRENCY",
        "GENERATION_MODEL",
        "EMBEDDING_MODEL",
        # The other thing that can be offered beside the configured models.
        # Named here because the pairing below is about whether anything is
        # offered at all, not about local models in particular.
        "REMOTE_PROFILE_NAME",
    )

    def environment(self, name: str) -> dict[str, str]:
        """Runs the assignments and reads the variables back.

        Only as far as `esac`: the tail of the file asks gcloud for the project
        and exits where there is none, which would take this shell with it. The
        assignments are what broke and the assignments are what this runs.
        """
        import subprocess

        body = ENVIRONMENTS[: ENVIRONMENTS.index("\nesac") + len("\nesac")]
        echoes = "\n".join(f'printf "{v}=%s\\n" "${{{v}-}}"' for v in self.WANTED)
        done = subprocess.run(
            ["bash", "-c", f"set -u\nENVIRONMENT={name}\n{body}\n{echoes}\n"],
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert done.returncode == 0, done.stderr
        return dict(line.split("=", 1) for line in done.stdout.splitlines() if "=" in line)

    def test_every_declared_environment_reads_back(self):
        """Sourcing under ``set -u`` leaves every variable above defined.

        That covers both faults that have actually broken a deploy here. One is
        a value with spaces and no quotes, which assigns the first word and
        runs the rest as a command - the file stays syntactically valid, so
        ``bash -n`` passes it and the build fails in forty-seven seconds. The
        other is a variable left out altogether, which reaches a build empty
        and replaces its default rather than falling back to it.
        """
        for name in DECLARED:
            values = self.environment(name)

            missing = [v for v in self.WANTED if v not in values]
            assert not missing, f"{name} leaves {missing} undefined"

    def test_a_name_with_a_space_survives_being_read(self):
        """The regression itself, wherever a deployment still names one.

        An unquoted value loses everything after its first word, and the first
        word alone looks plausible - "On" where "On this deployment" was meant.
        So the file's own text is compared against what sourcing returns, and
        a value that arrived truncated fails here rather than at a deploy.

        Where an environment offers nothing beside itself every name is blank
        and there is nothing to quote. What is still asserted is the pairing,
        in the only direction that matters: anything offered needs the
        configured models named too, or the screen shows one choice and no way
        back to what is actually deployed.

        "Anything" rather than "local models": this asked about
        LOCAL_PROFILE_NAME alone, and failed the moment an environment offered
        a gateway instead - correctly, since the invariant had been written
        when local was the only alternative there was.
        """
        for index, name in enumerate(DECLARED):
            values = self.environment(name)
            local, hosted = values["LOCAL_PROFILE_NAME"], values["HOSTED_PROFILE_NAME"]
            offered = local or values["REMOTE_PROFILE_NAME"]

            if offered:
                assert hosted, f"{name} offers {offered!r} and nothing to go back to"
            for variable, read_back in (
                ("LOCAL_PROFILE_NAME", local),
                ("HOSTED_PROFILE_NAME", hosted),
            ):
                in_the_file = declared(variable)[index].strip().strip('"')
                assert read_back == in_the_file, (
                    f"{name} declares {variable}={in_the_file!r} and reads back {read_back!r}"
                )


class TestTheImageHoldsWhatIsOffered:
    """A model offered but not in the image is the worst shape of failure here.

    The switch takes, the screen agrees, and every call fails on a model that
    is not there - which reads as the local models being broken rather than as
    an image built without them. The two are set in different files and nothing
    but this connects them.
    """

    WANTED = (
        "SIDECAR_MODELS",
        "LOCAL_MODELS",
        "LOCAL_GENERATION_MODEL",
        "LOCAL_EMBEDDING_MODEL",
        "LLM_TARGET",
        "LLM_BASE_URL",
        "GENERATION_MODEL",
        "EMBEDDING_BASE_URL",
        "EMBEDDING_MODEL",
    )

    def environment(self, name: str) -> dict[str, str]:
        import subprocess

        body = ENVIRONMENTS[: ENVIRONMENTS.index("\nesac") + len("\nesac")]
        echoes = "\n".join(f'printf "{v}=%s\\n" "${{{v}-}}"' for v in self.WANTED)
        done = subprocess.run(
            ["bash", "-c", f"set -u\nENVIRONMENT={name}\n{body}\n{echoes}\n"],
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert done.returncode == 0, done.stderr
        return dict(line.split("=", 1) for line in done.stdout.splitlines() if "=" in line)

    def test_every_environment_says_what_its_image_holds(self):
        blocks = re.findall(r"^  [a-z]+\)$", ENVIRONMENTS, re.M)

        assert len(re.findall(r"^    SIDECAR_MODELS=", ENVIRONMENTS, re.M)) == len(blocks)

    def test_the_models_an_environment_names_are_in_the_image(self):
        """Two ways a model reaches the sidecar, and both are checked.

        It can be *offered* beside a hosted deployment, which the LOCAL_ block
        describes. Or it can be what the environment runs on outright, which is
        LLM_TARGET on the OpenAI protocol with no base URL - localhost, and
        localhost is this image. The second case is the one the earlier version
        of this test could not see, because it asked two environments by name
        and neither of them was the one that serves from the sidecar.

        Either way the failure is identical and invisible: the deploy succeeds,
        the screen agrees, and every call fails on a model that is not there.
        """
        for name in DECLARED:
            values = self.environment(name)
            held = values["SIDECAR_MODELS"].split()

            if values["LOCAL_MODELS"] == "true":
                assert values["LOCAL_GENERATION_MODEL"] in held, f"{name} offers a model it lacks"
                assert values["LOCAL_EMBEDDING_MODEL"] in held, f"{name} offers a model it lacks"

            # Generation on the sidecar: the OpenAI protocol pointed at no host
            # of its own. An Anthropic environment also leaves LLM_BASE_URL
            # blank - the SDK needs none - so the target is what distinguishes
            # them, not the absence of a URL.
            if values["LLM_TARGET"] == "openai_compatible" and not values["LLM_BASE_URL"]:
                assert values["GENERATION_MODEL"] in held, (
                    f"{name} generates with {values['GENERATION_MODEL']}, which is not in its image"
                )

            # Embeddings have no fallback to a provider: given no host they are
            # the sidecar's, whatever generation does.
            if not values["EMBEDDING_BASE_URL"]:
                assert values["EMBEDDING_MODEL"] in held, (
                    f"{name} embeds with {values['EMBEDDING_MODEL']}, which is not in its image"
                )

    def test_the_image_is_what_the_build_is_given(self):
        """Per environment, not one default for both - stable serves from this
        image and dev only offers from it, and they hold different models."""
        assert "_MODELS=${SIDECAR_MODELS}" in (DEPLOY / "deploy.sh").read_text()


class TestWhatTheRendererWrites:
    def test_every_generation_role_is_cleared_by_name(self):
        """The failure this prevents looks like success: a role left set asks
        the local model for a hosted model's id."""
        cleared = re.search(r"for ROLE in ([A-Z_ \\\n ]+); do", RENDERER)
        assert cleared, "the roles are not cleared in a loop any more"
        named = set(cleared.group(1).replace("\\", "").split())
        assert named == {role.name for role in GENERATION_ROLES}

    def test_the_configured_models_are_offered_as_an_empty_profile(self):
        """Empty because it must resolve to the environment field for field;
        repeating the values here is how a screen drifts from a deployment."""
        assert '"${HOSTED_PROFILE_NAME}\\": {}' in RENDERER

    def test_no_credential_is_written_into_a_profile(self):
        """Read as the assignments, not as a slice between two landmarks.

        It was the slice, opening at ``PROFILES=`` and closing at
        ``LLM_PROFILES`` - and a comment above the assignments mentions
        LLM_PROFILES, so the slice ran end-before-start and returned "". The
        check has been agreeing with an empty string.
        """
        lines = re.findall(r'^\s*PROFILES="[^\n]*$', RENDERER, re.M)
        assert lines, "no PROFILES assignments found, so this checks nothing"
        profiles = "\n".join(lines)

        assert "api_key" not in profiles.lower()
        assert "SECRET" not in profiles

    def test_the_sidecar_is_attached_where_they_are_offered(self):
        """Offered and not selected still needs it running: a choice that takes
        a deploy to make available is the thing this replaced."""
        assert '|| [ "${LOCAL_MODELS}" = "true" ]' in RENDERER

    def test_the_image_is_built_where_they_are_offered(self):
        """The guard that skips the weights exists for deployments that serve
        nothing locally, and this one serves nothing locally until asked."""
        assert '[ "${_LOCAL_MODELS}" = "true" ]' in BUILD


class TestWhatTheRenderedProfilesResolveTo:
    """Built the way the renderer builds it, and resolved the way the app does."""

    def rendered(self) -> str:
        roles = ", ".join(f'"llm_role_{role.name.lower()}_model": ""' for role in GENERATION_ROLES)
        return (
            '{"Hosted": {}, "On this deployment": {"llm_target": "openai_compatible", '
            '"llm_default_model": "gemma3:4b", "llm_capabilities": "json_output", ' + roles + "}}"
        )

    def settings(self) -> LLMSettings:
        return LLMSettings(
            llm_target="anthropic",
            anthropic_api_key="test-key-not-a-real-one",
            llm_default_model="claude-opus-5-5",
            llm_capabilities="json_output,document_understanding,tool_calling,reasoning_controls",
            llm_role_classification_model="claude-haiku-5-5",
            llm_role_challenge_model="claude-haiku-5-5",
            llm_role_hypothesis_model="claude-sonnet-5-5",
            llm_embedding_model="gemini-embedding-2",
            openai_compatible_base_url="http://localhost:11434/v1",
            openai_compatible_api_key="ollama-local",
            llm_profiles=self.rendered(),
        )

    def test_the_local_profile_leaves_no_hosted_model_behind(self):
        chosen = self.settings().with_profile("On this deployment")

        served = {chosen.resolve_model(role).model for role in GENERATION_ROLES}
        assert served == {"gemma3:4b"}

    def test_the_named_configured_profile_is_what_is_deployed(self):
        configured = self.settings()

        assert configured.with_profile("Hosted").model_dump() == configured.model_dump()

    def test_the_narrower_capabilities_travel_with_it(self):
        chosen = self.settings().with_profile("On this deployment")

        capabilities = chosen.resolve_model(GENERATION_ROLES[0]).capabilities
        assert "reasoning_controls" not in capabilities
        assert "tool_calling" not in capabilities

    def test_the_embeddings_do_not_move(self):
        """Not yet, and deliberately: the corpus is bound to the model that
        produced its vectors, and a switch that moved them would leave
        retrieval returning nothing with everything reporting healthy."""
        configured = self.settings()

        chosen = configured.with_profile("On this deployment")

        assert chosen.llm_embedding_model == configured.llm_embedding_model
