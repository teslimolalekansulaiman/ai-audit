"""A gateway offered beside the models served inside the deployment.

The mirror image of offering local models beside a hosted deployment, and the
inversion is where the mistakes are. There, hosted is configured and the
sidecar is the alternative; here the sidecar is configured and a gateway is the
alternative - so every assumption that the configured thing is the remote one
is wrong by exactly one step.

Four things would be wrong in ways nobody would see until a round failed.

The first is the one that cost a deploy before and would cost it again by a
route the existing warning does not cover. A deployment serving everything from
the sidecar reaches nothing public, so the egress mode is computed as
all-traffic - every packet through a VPC with no Cloud NAT. Offer a gateway as
a profile and the switch takes, the screen agrees, and every call fails with
"Network is unreachable". Egress is fixed at deploy time and no profile can
correct it, so the computation has to know a profile exists.

The second is the target. Both endpoints speak the OpenAI protocol, so putting
both on ``openai_compatible`` is the obvious thing - and a profile may move
``llm_target`` and the model, may not move a target's base URL, and may never
carry a credential. One target is one base URL, so the two would be
indistinguishable. HUMAIN is a second endpoint slot, not a second provider.

The third is retrieval. The corpus is found only by a query embedded under the
model that produced its vectors, so a profile naming an embedding field would
move retrieval to a model the corpus has nothing under - no passages, no error,
every component healthy.

The fourth is the roles. A role left naming the sidecar's model would ask the
gateway for gemma3:4b: the switch appears to work and every call fails on a
model that is not there.
"""

import json
import pathlib
import re
import subprocess

from app.llm.config import HumainProtocol, LLMSettings
from app.llm.roles import GENERATION_ROLES, ModelRole

DEPLOY = pathlib.Path(__file__).resolve().parents[2] / "deploy"
ENVIRONMENTS = (DEPLOY / "environments.sh").read_text()
RENDERER = (DEPLOY / "render-and-deploy.sh").read_text()

#: Read out of the file rather than listed, for the reason the sibling checks
#: learned: naming environments here is how they went stale.
DECLARED: tuple[str, ...] = tuple(re.findall(r"^  ([a-z0-9]+)\)$", ENVIRONMENTS, re.M))


def profile_json_built_in(block: str) -> str:
    """The lines of ``block`` that build the LLM_PROFILES value.

    Extracted by matching the assignments rather than by slicing between two
    landmarks, which is how the first version of this passed while looking at
    nothing: the opening landmark was ``PROFILES=`` and the closing one was
    ``LLM_PROFILES``, and a comment above the assignments mentions
    LLM_PROFILES - so the slice ran end-before-start and returned "". An empty
    string contains no credential and no embedding field, so every check
    agreed.
    """
    lines = re.findall(r'^\s*PROFILES="[^\n]*$', block, re.M)
    assert lines, "no PROFILES assignments found, so nothing below is checked"
    return "\n".join(lines)


WANTED = (
    "REMOTE_PROFILE_NAME",
    "REMOTE_BASE_URL",
    "REMOTE_SECRET",
    "REMOTE_GENERATION_MODEL",
    "REMOTE_CAPABILITIES",
    "REMOTE_MAX_OUTPUT_TOKENS",
    "REMOTE_MAX_CONCURRENCY",
    "HOSTED_PROFILE_NAME",
    "EMBEDDING_MODEL",
)


def sourced(environment: str) -> dict[str, str]:
    """Runs the file's own case statement and reads the variables back.

    Only as far as ``esac``: the tail asks gcloud for the project and exits
    where there is none, which would take this process with it.
    """
    body = ENVIRONMENTS[: ENVIRONMENTS.index("\nesac") + len("\nesac")]
    echoes = "\n".join(f'printf "{v}=%s\\n" "${{{v}-}}"' for v in WANTED)
    done = subprocess.run(
        ["bash", "-c", f"set -u\nENVIRONMENT={environment}\n{body}\n{echoes}\n"],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert done.returncode == 0, done.stderr
    return dict(line.split("=", 1) for line in done.stdout.splitlines() if "=" in line)


def offering() -> list[tuple[str, dict[str, str]]]:
    """The environments that offer a gateway, with their values."""
    found = []
    for name in DECLARED:
        values = sourced(name)
        if values.get("REMOTE_PROFILE_NAME"):
            found.append((name, values))
    return found


class TestWhatAnOfferingEnvironmentMustName:
    def test_at_least_one_environment_offers_one(self):
        """Anti-vacuity. Every check below loops over the offering
        environments, so none of them look at anything if there are none."""
        assert offering(), "no environment offers a gateway, so nothing below is checked"

    def test_it_names_a_host_and_a_secret(self):
        """A gateway reached over the network needs both, and the renderer
        refuses without either - which is better found here than in a build."""
        for name, values in offering():
            assert values["REMOTE_BASE_URL"].startswith("https://"), name
            assert values["REMOTE_SECRET"], f"{name} names no secret for its gateway"

    def test_it_names_a_model_and_what_that_model_can_do(self):
        for name, values in offering():
            assert values["REMOTE_GENERATION_MODEL"], name
            assert values["REMOTE_CAPABILITIES"], f"{name} declares no capabilities"

    def test_the_configured_models_have_a_name_to_go_back_to(self):
        """A gateway offered with nothing beside it is a screen with one row
        and no way back to what the deployment is actually configured as."""
        for name, values in offering():
            assert values["HOSTED_PROFILE_NAME"], f"{name} offers a gateway and no way back"

    def test_no_reasoning_controls_are_declared(self):
        """Declared against a model that refuses the parameter, a capability
        fails every call rather than tuning one."""
        for name, values in offering():
            assert "reasoning_controls" not in values["REMOTE_CAPABILITIES"], name


class TestTheEgressThatLetsItBeReached:
    """The failure that would look like the gateway being broken."""

    def test_a_remote_profile_counts_toward_private_ranges_only(self):
        # Bounded to the egress block by its own assignment and the line that
        # reports it. GENERATION_REMOTE is tested in three places - egress, the
        # sidecar, and the image - and matching the first one checked the
        # wrong decision while passing.
        start = RENDERER.index('EGRESS="${VPC_EGRESS}"')
        block = RENDERER[start : RENDERER.index('echo "VPC egress:', start)]

        assert "private-ranges-only" in block, "the egress block is not where this expects it"
        assert "REMOTE_BASE_URL" in block, (
            "a deployment serving generation locally and offering a gateway as a "
            "profile would be given all-traffic egress, and every call through "
            "that profile would fail with Network is unreachable"
        )


class TestWhatTheRendererWrites:
    def test_the_gateway_goes_on_its_own_target(self):
        """Not openai_compatible, which the sidecar already holds: one target
        is one base URL, and a profile may not move it."""
        block = RENDERER[RENDERER.index('if [ -n "${REMOTE_PROFILE_NAME}" ]') :]
        assert '"llm_target\\": \\"humain\\"' in block or '\\"humain\\"' in block

    def test_the_credential_is_an_environment_variable_and_not_a_profile(self):
        block = RENDERER[RENDERER.index('if [ -n "${REMOTE_PROFILE_NAME}" ]') :]
        profiles = profile_json_built_in(block)

        assert "api_key" not in profiles.lower()
        assert "SECRET" not in profiles
        # And the key does reach the container, from the secret, by name.
        assert "HUMAIN_API_KEY" in block
        assert "secretKeyRef" in block

    def test_no_embedding_field_is_written_into_the_profile(self):
        """Retrieval stays where the corpus is, and this is where that is
        decided.

        Its sibling below resolves a profile that names no embedding field and
        confirms retrieval does not move - but it builds that profile itself,
        so it would agree with a renderer that wrote one. This reads what the
        renderer actually writes. The fields come from the settings class, so
        one added there is covered here without being listed twice.
        """
        block = RENDERER[RENDERER.index('if [ -n "${REMOTE_PROFILE_NAME}" ]') :]
        profiles = profile_json_built_in(block)

        for field in sorted(LLMSettings.EMBEDDING_FIELDS):
            assert field not in profiles, (
                f"the profile names {field}, which moves retrieval to a model the "
                "corpus has no vectors under - no passages, no error, every "
                "component reporting healthy"
            )

    def test_it_refuses_rather_than_offering_something_unreachable(self):
        block = RENDERER[RENDERER.index('if [ -n "${REMOTE_PROFILE_NAME}" ]') :]

        for missing in ("REMOTE_BASE_URL", "REMOTE_SECRET", "HOSTED_PROFILE_NAME"):
            assert f'if [ -z "${{{missing}}}" ]; then' in block, (
                f"a profile offered without {missing} is accepted"
            )

    def test_every_generation_role_is_cleared_by_name(self):
        block = RENDERER[RENDERER.index('if [ -n "${REMOTE_PROFILE_NAME}" ]') :]
        cleared = re.search(r"for ROLE in ([A-Z_ \\\n ]+); do", block)
        assert cleared, "the roles are not cleared in a loop any more"
        named = set(cleared.group(1).replace("\\", "").split())
        assert named == {role.name for role in GENERATION_ROLES}


class TestWhatTheRenderedProfileResolvesTo:
    """Built the way the renderer builds it, resolved the way the app does."""

    def rendered(self, values: dict[str, str]) -> str:
        return json.dumps(
            {
                # Empty, because the configured deployment must resolve field
                # for field to itself. Repeating its values here is how a
                # screen drifts from what is deployed.
                values["HOSTED_PROFILE_NAME"]: {},
                values["REMOTE_PROFILE_NAME"]: {
                    "llm_target": "humain",
                    "llm_default_model": values["REMOTE_GENERATION_MODEL"],
                    "llm_capabilities": values["REMOTE_CAPABILITIES"],
                    "llm_max_output_tokens": int(values["REMOTE_MAX_OUTPUT_TOKENS"]),
                    "llm_max_concurrency": int(values["REMOTE_MAX_CONCURRENCY"]),
                    **{f"llm_role_{role.name.lower()}_model": "" for role in GENERATION_ROLES},
                },
            }
        )

    def settings(self, values: dict[str, str]) -> LLMSettings:
        return LLMSettings(
            # As the deployment is configured: the sidecar.
            llm_target="openai_compatible",
            openai_compatible_base_url="http://localhost:11434/v1",
            openai_compatible_api_key="ollama-local",
            llm_default_model="gemma3:4b",
            llm_capabilities="json_output,document_understanding,temperature,tool_calling",
            llm_embedding_model=values["EMBEDDING_MODEL"],
            # And the gateway, in the environment where a profile cannot reach it.
            humain_base_url=values["REMOTE_BASE_URL"],
            humain_api_key="test-key-not-a-real-one",
            llm_profiles=self.rendered(values),
        )

    def test_the_configured_profile_is_what_is_deployed(self):
        for _name, values in offering():
            configured = self.settings(values)

            named = configured.with_profile(values["HOSTED_PROFILE_NAME"])

            assert named.model_dump() == configured.model_dump()
            assert named.resolve_model(ModelRole.AUDIT_REASONING).model == "gemma3:4b"

    def test_choosing_the_gateway_moves_every_role_to_it(self):
        for _name, values in offering():
            chosen = self.settings(values).with_profile(values["REMOTE_PROFILE_NAME"])

            served = {chosen.resolve_model(role).model for role in GENERATION_ROLES}
            assert served == {values["REMOTE_GENERATION_MODEL"]}, (
                "a role left set would ask the gateway for the sidecar's model"
            )

    def test_it_builds_the_adapter_the_gateway_speaks(self):
        """HUMAIN on the OpenAI protocol is the same LiteLLM adapter
        openai_compatible builds - a second endpoint, not a second provider."""
        for _name, values in offering():
            chosen = self.settings(values).with_profile(values["REMOTE_PROFILE_NAME"])

            assert chosen.is_humain
            assert chosen.humain_protocol is HumainProtocol.OPENAI
            assert chosen.endpoint().base_url == values["REMOTE_BASE_URL"].rstrip("/")

    def test_the_narrower_capabilities_travel_with_it(self):
        for _name, values in offering():
            chosen = self.settings(values).with_profile(values["REMOTE_PROFILE_NAME"])

            capabilities = chosen.resolve_model(GENERATION_ROLES[0]).capabilities
            assert "reasoning_controls" not in capabilities

    def test_retrieval_does_not_move(self):
        """The one that fails silently. A corpus is found only by a query
        embedded under the model that produced its vectors."""
        for _name, values in offering():
            configured = self.settings(values)

            chosen = configured.with_profile(values["REMOTE_PROFILE_NAME"])

            assert chosen.llm_embedding_model == configured.llm_embedding_model
            assert chosen.embedding_base_url == configured.embedding_base_url
