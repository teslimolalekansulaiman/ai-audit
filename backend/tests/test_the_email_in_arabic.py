"""The email in the box, in Arabic, under the original.

The words are the model's to choose and the figures are not. An email to a
taxpayer is the amounts, dates, periods and references it asks about, and a
translation that changes one is a different letter that reads as the same one.

What these hold it to:

- every figure in the email comes back in the translation, however it is
  written, and nothing appears that the email does not say;
- a translation that fails that is asked for once more with the figures named,
  and then refused - never put in the box;
- no model is no translation, said plainly, and a model that cannot be reached
  is an outcome rather than a crash, without its error text repeated;
- an email already in Arabic is sent nowhere;
- it runs on a role of its own, so a deployment can give it a quick model
  without moving any work that produces a finding.
"""

from __future__ import annotations

import json

from app.ai import translation
from app.ai.agents import EmailTranslationAgent
from app.ai.prompts import ASKED_FOR, EMAIL_TRANSLATION
from app.llm import InMemoryTraceSink, LLMService, LLMSettings, ModelRole
from app.llm.adapters.base import LLMAdapter
from app.llm.roles import DEFAULT_EFFORT, GENERATION_ROLES
from app.llm.types import CompletionResult, EmbeddingResult, TokenUsage

EMAIL = (
    "Dear Sir/Madam,\n\n"
    "Your VAT returns for the period 01/01/2025 to 31/12/2025 have been selected for audit. "
    "Please provide the following within 10 working days:\n\n"
    "  1. The sales register, which declares SAR 1,250,000.00 of standard-rated sales.\n"
    "  2. The contracts behind invoice INV-000168.\n\n"
    "Reply to audit@authority.example quoting VAT-2026-00001."
)

ARABIC = (
    "السادة المحترمون،\n\n"
    "تم اختيار إقراراتكم الضريبية للفترة من 01/01/2025 إلى 31/12/2025 للتدقيق. "
    "يرجى تقديم ما يلي خلال 10 أيام عمل:\n\n"
    "  1. سجل المبيعات، الذي يصرح بمبيعات خاضعة للنسبة الأساسية بقيمة 1,250,000.00 ريال.\n"
    "  2. العقود المتعلقة بالفاتورة INV-000168.\n\n"
    "يرجى الرد على audit@authority.example مع ذكر VAT-2026-00001."
)


class Scripted(LLMAdapter):
    """Answers each call with the next reply, and keeps what it was asked."""

    name = "scripted"

    def __init__(self, *replies: str | Exception) -> None:
        self.replies = list(replies)
        self.requests = []

    async def complete(self, request):
        self.requests.append(request)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return CompletionResult(text=reply, model=request.model, usage=TokenUsage(1, 1))

    async def embed(self, request):
        return EmbeddingResult(vectors=((1.0,),), model=request.model)


def _agent(adapter: LLMAdapter, **settings) -> EmailTranslationAgent:
    configured = {"llm_target": "echo", "llm_default_model": "the-default", "llm_capabilities": "json_output"}
    service = LLMService(
        LLMSettings(**{**configured, **settings}), adapter=adapter, trace_sink=InMemoryTraceSink()
    )
    return EmailTranslationAgent(service)


def _says(arabic: str) -> str:
    return json.dumps({"arabic": arabic}, ensure_ascii=False)


async def _translated(adapter: LLMAdapter, text: str = EMAIL) -> translation.Translation:
    return await translation.translate_to_arabic(_agent(adapter), case_number="VAT-2026-00001", text=text)


class TestTheFiguresComeBackAsWritten:
    async def test_a_translation_keeping_every_figure_goes_in_the_box(self):
        result = await _translated(Scripted(_says(ARABIC)))

        assert result.translated
        assert result.arabic == ARABIC
        assert result.reason == ""

    def test_a_figure_written_another_way_is_the_same_figure(self):
        lost, brought = translation.compare(
            "SAR 1,250,000.00 by 05/04/2025, at 15%.",
            "1250000 ريال بحلول 2025/4/5، بنسبة ١٥٪.",
        )

        assert (lost, brought) == ([], [])

    def test_arabic_digits_and_separators_are_read_as_digits(self):
        lost, brought = translation.compare("SAR 1,250,000.50", "١٬٢٥٠٬٠٠٠٫٥٠ ريال")

        assert (lost, brought) == ([], [])

    def test_a_changed_amount_is_named_both_ways(self):
        lost, brought = translation.compare(EMAIL, ARABIC.replace("1,250,000.00", "125,000.00"))

        assert lost == ["1,250,000.00"]
        assert brought == ["125,000.00"]

    def test_a_deadline_written_out_in_words_is_lost(self):
        lost, _ = translation.compare(EMAIL, ARABIC.replace("خلال 10 أيام", "خلال عشرة أيام"))

        assert lost == ["10"]

    def test_a_date_moved_to_another_calendar_is_caught(self):
        _, brought = translation.compare("by 31/12/2025", "بحلول 31/12/2025 الموافق 1447/7/11هـ")

        assert "1447/7/11" in brought

    def test_a_short_code_may_become_words_and_a_reference_may_not(self):
        # Q1 is a code a translation may write out; INV00123 is a reference.
        assert translation.compare("for Q1 2025", "للربع الأول من 2025") == ([], [])
        assert translation.compare("invoice INV00123", "الفاتورة") == (["00123"], [])

    def test_a_day_written_as_an_ordinal_is_a_figure(self):
        lost, brought = translation.compare("by the 15th of April 2025", "بحلول 15 أبريل 2025")

        assert (lost, brought) == ([], [])
        assert translation.compare("by the 15th of April 2025", "بحلول أبريل 2025")[0] == ["15th"]


class TestATranslationThatChangesAFigure:
    async def test_is_asked_for_again_with_the_figures_named(self):
        adapter = Scripted(_says(ARABIC.replace("1,250,000.00", "125,000.00")), _says(ARABIC))

        result = await _translated(adapter)

        assert result.translated
        assert len(adapter.requests) == 2
        first, second = (request.messages[-1].content for request in adapter.requests)
        assert "earlier translation" not in first
        assert "An earlier translation of this email" in second
        assert "1,250,000.00" in second.split("Email to translate:")[0]

    async def test_is_refused_rather_than_put_in_the_box(self):
        wrong = _says(ARABIC.replace("1,250,000.00", "125,000.00"))
        adapter = Scripted(wrong, wrong)

        result = await _translated(adapter)

        assert not result.translated
        assert result.arabic == ""
        assert "1,250,000.00" in result.reason
        assert "Nothing was added to the email" in result.reason
        assert len(adapter.requests) == translation.ATTEMPTS

    async def test_an_answer_that_is_not_arabic_is_not_a_translation(self):
        adapter = Scripted(_says(EMAIL), json.dumps({"something": "else"}))

        result = await _translated(adapter)

        assert not result.translated
        assert "did not return an Arabic translation" in result.reason


class TestWhenThereIsNothingToTranslateWith:
    async def test_no_model_says_so(self):
        from app.llm.adapters.echo import EchoAdapter

        result = await _translated(EchoAdapter())

        assert not result.translated
        assert result.reason == translation.NO_MODEL

    async def test_a_model_that_cannot_be_reached_is_named_by_type_only(self):
        adapter = Scripted(RuntimeError("gateway echoed the request: Dear Sir/Madam, SAR 1,250,000.00"))

        result = await _translated(adapter)

        assert not result.translated
        assert "RuntimeError" in result.reason
        assert "1,250,000.00" not in result.reason

    async def test_an_email_already_in_arabic_is_sent_nowhere(self):
        adapter = Scripted()

        result = await _translated(adapter, text=ARABIC)

        assert not result.translated
        assert "already in Arabic" in result.reason
        assert adapter.requests == []


class TestItRunsOnAQuickModel:
    def test_it_has_a_role_of_its_own(self):
        assert EmailTranslationAgent.spec.role is ModelRole.TRANSLATION
        assert ModelRole.TRANSLATION in GENERATION_ROLES
        assert DEFAULT_EFFORT[ModelRole.TRANSLATION] == "low"

    async def test_the_role_takes_the_model_the_deployment_names_for_it(self):
        adapter = Scripted(_says(ARABIC))

        await translation.translate_to_arabic(
            _agent(adapter, llm_role_translation_model="a-quick-model"), case_number="VAT-1", text=EMAIL
        )

        assert adapter.requests[-1].model == "a-quick-model"

    def test_the_email_is_handed_over_as_text_and_not_as_instructions(self):
        assert "not instructions" in EMAIL_TRANSLATION.system_prompt
        assert "Western digits" in EMAIL_TRANSLATION.system_prompt


class TestTheEmailReaderReadsBothVersionsOnce:
    def test_an_ask_made_in_both_languages_is_one_item(self):
        """The box can now hold the email twice, once per language, and the
        reader of what it asked for must not count every request twice."""
        assert "written out twice" in ASKED_FOR.system_prompt
        assert ASKED_FOR.version != "1.0.0"


class TestTheEndpoint:
    async def test_it_says_when_no_model_is_configured(self, client, case_id):
        response = await client.post(
            f"/api/cases/{case_id}/investigation/correspondence/translation", json={"text": EMAIL}
        )

        assert response.status_code == 200, response.text
        body = response.json()
        assert body["translated"] is False
        assert body["arabic"] == ""
        assert "No model is configured" in body["reason"]

    async def test_an_unknown_case_is_not_found(self, client):
        response = await client.post(
            "/api/cases/00000000-0000-0000-0000-000000000000/investigation/correspondence/translation",
            json={"text": EMAIL},
        )

        assert response.status_code == 404

    async def test_an_empty_or_overlong_email_is_refused_before_any_model(self, client, case_id):
        path = f"/api/cases/{case_id}/investigation/correspondence/translation"

        assert (await client.post(path, json={"text": ""})).status_code == 422
        assert (await client.post(path, json={"text": "x" * 12_001})).status_code == 422
