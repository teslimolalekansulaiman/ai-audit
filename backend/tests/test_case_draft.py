"""A drafted case is a suggestion on a form, never a record.

Two properties matter. The model writes the judgement - a name, a sector, a
reason - and nothing it writes reaches the auditor unchecked: an activity code
outside the GASTAT catalogue is dropped rather than shown. And when no model
answered, the draft says so instead of producing a taxpayer that would be
indistinguishable from a real suggestion.
"""

import json
import logging

from app.ai.agents import CaseDraftAgent
from app.ai.case_draft import draft_case
from app.domain.gastat import ACTIVITIES_BY_CODE
from app.domain.ksa import validate_ksa_phone, validate_tin, validate_vat_number
from app.llm import InMemoryTraceSink, LLMService, LLMSettings
from app.llm.adapters.base import LLMAdapter
from app.llm.adapters.echo import EchoAdapter
from app.llm.errors import LLMRequestError
from app.llm.types import CompletionResult, TokenUsage

CAPABILITIES = "json_output,document_understanding,temperature"


class ScriptedAdapter(LLMAdapter):
    """Returns one prepared reply, so the draft path runs without a model."""

    name = "scripted"

    def __init__(self, payload: dict) -> None:
        self._payload = payload

    async def complete(self, request) -> CompletionResult:
        return CompletionResult(
            text=json.dumps(self._payload),
            model=request.model,
            model_version="scripted",
            usage=TokenUsage(input_tokens=1, output_tokens=1),
            finish_reason="stop",
        )

    async def embed(self, request):  # pragma: no cover - not used here
        raise NotImplementedError


class FailingAdapter(LLMAdapter):
    """Raises the way a gateway that cannot be reached does."""

    name = "failing"

    #: Written to look like the thing a gateway quotes back: the request's own
    #: authorization header. Nothing in this test may reproduce it.
    SECRET = "Authorization: Bearer sk-live-must-never-be-logged"

    async def complete(self, request) -> CompletionResult:
        raise LLMRequestError(f"502 from upstream. Sent: {self.SECRET}")

    async def embed(self, request):  # pragma: no cover - not used here
        raise NotImplementedError


def service(adapter: LLMAdapter) -> LLMService:
    base = {"llm_target": "echo", "llm_default_model": "base-model", "llm_capabilities": CAPABILITIES}
    return LLMService(LLMSettings(**base), adapter=adapter, trace_sink=InMemoryTraceSink())


GOOD = {
    "name": "Najd Building Materials Company",
    "address": "King Abdullah Road, Al Olaya, Riyadh",
    "activity_codes": ["46", "47"],
    "size": "MEDIUM",
    "creation_reason": "Input VAT deduction ratio above the sector benchmark for three consecutive periods.",
    "audited_before": True,
    "previous_findings": "Under-declared output tax on a zero-rated export claim.",
}


class TestWhatTheModelWrites:
    async def test_a_draft_carries_the_narrative_fields(self):
        draft = await draft_case(CaseDraftAgent(service(ScriptedAdapter(GOOD))), seed=1)

        assert draft.drafted is True
        assert draft.reason is None
        assert draft.name == GOOD["name"]
        assert draft.creation_reason == GOOD["creation_reason"]
        assert draft.previous_findings == GOOD["previous_findings"]

    async def test_identifiers_pass_the_validators_the_form_enforces(self):
        draft = await draft_case(CaseDraftAgent(service(ScriptedAdapter(GOOD))), seed=7)

        # Built in Python rather than asked for, so they are valid by construction.
        assert validate_tin(draft.tin) == draft.tin
        assert validate_vat_number(draft.vat_number, draft.tin) == draft.vat_number
        assert validate_ksa_phone(draft.phone) == draft.phone
        assert "@" in draft.email

    async def test_previous_findings_are_dropped_when_never_audited(self):
        payload = {**GOOD, "audited_before": False}
        draft = await draft_case(CaseDraftAgent(service(ScriptedAdapter(payload))), seed=1)

        assert draft.audited_before is False
        # A finding from an audit that did not happen would be a fabricated fact.
        assert draft.previous_findings == ""


class TestWhatIsCheckedBeforeItIsShown:
    async def test_an_invented_activity_code_is_dropped(self):
        payload = {**GOOD, "activity_codes": ["46", "ZZ", "9999"]}
        draft = await draft_case(CaseDraftAgent(service(ScriptedAdapter(payload))), seed=1)

        assert draft.activity_codes == ["46"]
        assert all(code in ACTIVITIES_BY_CODE for code in draft.activity_codes)

    async def test_a_size_outside_the_three_is_replaced(self):
        payload = {**GOOD, "size": "ENORMOUS"}
        draft = await draft_case(CaseDraftAgent(service(ScriptedAdapter(payload))), seed=1)

        assert draft.size in {"SMALL", "MEDIUM", "LARGE"}

    async def test_a_draft_with_no_name_is_not_offered(self):
        payload = {**GOOD, "name": "   "}
        draft = await draft_case(CaseDraftAgent(service(ScriptedAdapter(payload))), seed=1)

        assert draft.drafted is False
        assert draft.name == ""


class TestWhenNoModelAnswered:
    async def test_the_offline_stand_in_says_so_and_invents_nothing(self):
        draft = await draft_case(CaseDraftAgent(service(EchoAdapter())), seed=1)

        assert draft.drafted is False
        assert draft.reason and "No model is configured" in draft.reason
        # The distinguishing property: nothing that looks like a suggestion.
        assert draft.name == "" and draft.tin == "" and draft.creation_reason == ""


class TestWhenTheModelCouldNotBeReached:
    """The other half of "no draft": the call was made and it failed.

    A model that is not configured and a gateway that refused produce two
    different sentences, and for a while they did not: both arrived as "the
    model could not be reached" with nothing to look up, so an operator could
    not tell a key that had expired from a gateway that was down. The failure
    type is the smallest fact that separates them, and it is the most that can
    be said - the message is the gateway's own text, and that can carry the
    request back.
    """

    async def test_the_reason_names_the_failure_type(self):
        draft = await draft_case(CaseDraftAgent(service(FailingAdapter())), seed=1)

        assert draft.drafted is False
        assert draft.reason and "LLMRequestError" in draft.reason
        # Still distinguishable from the branch above it.
        assert "No model is configured" not in draft.reason

    async def test_the_failure_type_is_logged(self, caplog):
        with caplog.at_level(logging.WARNING, logger="app.ai.case_draft"):
            await draft_case(CaseDraftAgent(service(FailingAdapter())), seed=1)

        assert any("LLMRequestError" in record.getMessage() for record in caplog.records)

    async def test_the_gateways_own_words_reach_neither_the_form_nor_the_log(self, caplog):
        with caplog.at_level(logging.WARNING, logger="app.ai.case_draft"):
            draft = await draft_case(CaseDraftAgent(service(FailingAdapter())), seed=1)

        # Rule 7. The type is actionable; the message is the request quoted back.
        assert FailingAdapter.SECRET not in (draft.reason or "")
        assert all(FailingAdapter.SECRET not in record.getMessage() for record in caplog.records)

    async def test_nothing_that_looks_like_a_suggestion_is_offered(self):
        draft = await draft_case(CaseDraftAgent(service(FailingAdapter())), seed=1)

        assert draft.name == "" and draft.tin == "" and draft.creation_reason == ""


class TestTheEndpoint:
    async def test_it_returns_a_draft_shaped_reply(self, client):
        response = await client.post("/api/cases/draft")

        assert response.status_code == 200
        body = response.json()
        assert set(body) >= {"drafted", "reason", "name", "activity_codes", "tin"}
        assert isinstance(body["drafted"], bool)

    async def test_it_writes_no_case(self, client):
        before = (await client.get("/api/cases")).json()
        await client.post("/api/cases/draft")
        after = (await client.get("/api/cases")).json()

        assert len(after) == len(before)
