"""AI-assisted drafting, and what it is not allowed to touch.

The concession these tests pin down is narrow and deliberate. A model writes the
framing of a letter - why we are asking, how firmly, what to lead with - and it
writes a first pass at the report's narrative sections. It does not write
figures, deadlines, the items requested, or a finding as the auditor confirmed
it, and every one of these tests exists to show that it cannot.
"""

import json
from datetime import date
from decimal import Decimal

from app.ai import drafting
from app.ai.drafting import _check_no_new_figures, _rebuild
from app.domain.documents import DocumentKind
from app.investigation.correspondence import (
    BlockKind,
    CaseHeader,
    FindingLine,
    RequestLine,
    compose_findings_communication,
    compose_information_request,
)
from app.investigation.enums import FieldSource
from app.llm import InMemoryTraceSink, LLMService, LLMSettings
from app.llm.adapters.echo import EchoAdapter


def _case() -> CaseHeader:
    return CaseHeader(
        case_number="VAT-2026-00001",
        taxpayer_name="Example Trading Co",
        tax_period_from=date(2025, 1, 1),
        tax_period_to=date(2025, 3, 31),
        officer="A. Officer",
        manager="B. Manager",
    )


def _request_draft():
    return compose_information_request(
        _case(),
        [
            RequestLine(
                document_kind=DocumentKind.SALES_INVOICE,
                kind_label="Sales invoices",
                description="Copies of the ten highest-value invoices.",
                period_from=date(2025, 1, 1),
                period_to=date(2025, 3, 31),
                transaction_refs=["INV-0041", "INV-0092"],
            )
        ],
        due_at=date(2025, 5, 15),
        request_number="REQ-001",
    )


def _findings_draft():
    return compose_findings_communication(
        _case(),
        [
            FindingLine(
                title="Output VAT understated",
                statement="Output VAT of 44050.50 was not declared on standard-rated supplies.",
                amount=Decimal("293670.00"),
                vat_impact=Decimal("44050.50"),
                regulatory_reference="",
            )
        ],
        due_at=date(2025, 6, 1),
    )


class ScriptedAdapter:
    """A model that answers with whatever the test wants it to answer."""

    name = "scripted"

    def __init__(self, reply: dict) -> None:
        self._reply = reply
        self.prompts: list[str] = []

    async def complete(self, request):
        from app.llm.types import CompletionResult, TokenUsage

        self.prompts.append(request.messages[-1].content)
        return CompletionResult(text=json.dumps(self._reply), model=request.model, usage=TokenUsage(1, 1))

    async def embed(self, request):  # pragma: no cover
        raise NotImplementedError


def _service(adapter) -> LLMService:
    return LLMService(
        LLMSettings(llm_target="echo", llm_default_model="scripted", llm_capabilities="json_output"),
        adapter=adapter,
        trace_sink=InMemoryTraceSink(),
    )


async def _compose(reply: dict, draft=None):
    return await drafting.compose(
        draft or _request_draft(),
        case_number="VAT-2026-00001",
        letter_type="Information request",
        situation="Nothing has been requested from the taxpayer before now.",
        llm=_service(ScriptedAdapter(reply)),
    )


class TestWhatIsFrozen:
    """The line between what a letter asserts and how it is framed."""

    def test_the_ask_the_deadline_and_the_signature_are_assertions(self):
        keys = {block.key: block.kind for block in _request_draft().blocks}
        assert keys["items"] is BlockKind.ASSERTION
        assert keys["deadline"] is BlockKind.ASSERTION
        assert keys["signature"] is BlockKind.ASSERTION
        assert keys["salutation"] is BlockKind.ASSERTION, "naming the taxpayer is an assertion"

    def test_only_the_opening_and_closing_are_the_generator_to_write(self):
        free = {b.key for b in _request_draft().blocks if b.kind is BlockKind.FRAME}
        assert free == {"opening", "closing"}

    def test_a_confirmed_finding_is_frozen_whole(self):
        """Rewording an allegation is the single thing this must prevent."""
        blocks = {b.key: b for b in _findings_draft().blocks}
        assert blocks["finding_1"].kind is BlockKind.ASSERTION
        assert "44050.50" in blocks["finding_1"].text

    def test_an_auditor_note_is_theirs_not_ours_to_improve(self):
        draft = compose_information_request(
            _case(), [], auditor_note="Please call me if the format is a problem."
        )
        note = next(b for b in draft.blocks if b.key == "auditor_note")
        assert note.kind is BlockKind.ASSERTION

    def test_the_deterministic_body_is_unchanged_by_having_blocks(self):
        """It is still the fallback, so it has to still be a whole letter."""
        body = _request_draft().body
        assert body.startswith("Dear Example Trading Co,")
        assert "2025-05-15" in body
        assert body.rstrip().endswith("Zakat, Tax and Customs Authority")


class TestGenerationCannotCorruptTheLetter:
    async def test_good_framing_is_used_and_the_assertions_survive(self):
        result = await _compose(
            {
                "opening": "We are reviewing your VAT return for the first quarter and need a "
                "small number of documents to complete it.",
                "closing": "If anything listed is unavailable, tell us and we will work with what you have.",
            }
        )
        assert result.generated
        assert "small number of documents" in result.body
        # Everything settled is still there, exactly.
        assert "Dear Example Trading Co," in result.body
        assert "1. Sales invoices" in result.body
        assert "INV-0041, INV-0092" in result.body
        assert "by 2025-05-15." in result.body

    async def test_framing_that_states_a_figure_is_rejected(self):
        """Every figure belongs to a settled block or to nowhere."""
        result = await _compose(
            {
                "opening": "Our review identified 44050.50 of unpaid VAT.",
                "closing": "Please respond.",
            }
        )
        assert not result.generated
        assert "44050.50" in result.fallback_reason
        assert result.body == _request_draft().body

    async def test_framing_carrying_internal_vocabulary_is_rejected(self):
        """Blocking here, where the deterministic path only records.

        In our own template a leak is a bug found once and fixed. In generated
        text it is a live failure on this particular letter.
        """
        result = await _compose(
            {
                "opening": "Our risk scoring raised several audit flags against your return.",
                "closing": "Please respond.",
            }
        )
        assert not result.generated
        assert "Internal terms" in result.fallback_reason

    async def test_an_empty_response_falls_back_rather_than_producing_a_stub(self):
        result = await _compose({"opening": "", "closing": ""})
        assert not result.generated
        assert result.body == _request_draft().body

    async def test_with_no_model_the_letter_is_exactly_what_it_was_before(self):
        """The feature degrades to the previous behaviour, not to nothing."""
        result = await drafting.compose(
            _request_draft(),
            case_number="VAT-2026-00001",
            letter_type="Information request",
            situation="First request.",
            llm=_service(EchoAdapter()),
        )
        assert not result.generated
        assert result.body == _request_draft().body
        assert "No model answered" in result.fallback_reason

    def test_the_letter_is_rebuilt_from_blocks_not_by_substitution(self):
        """Editing a finished letter is how a replacement lands in the wrong place.

        The word "opening" appears inside a finding's own text often enough that
        a find-and-replace over the rendered body would eventually corrupt one.
        """
        draft = _findings_draft()
        rebuilt = _rebuild(draft, opening="A new opening.", closing="A new closing.")
        for block in draft.blocks:
            if block.kind is BlockKind.ASSERTION:
                assert block.text.strip() in rebuilt

    def test_small_numbers_in_prose_are_not_treated_as_figures(self):
        assert _check_no_new_figures("We need 3 documents from you.", "").clean
        assert not _check_no_new_figures("The shortfall is 44050.50.", "").clean


class TestTheReportNarrative:
    async def test_it_will_not_write_from_nothing(self):
        result = await drafting.draft_narrative(
            case_number="VAT-2026-00001",
            tax_period="2025-01-01 to 2025-03-31",
            section_label="Basis of conclusion",
            guidance="",
            findings=[],
            scope="Desk audit.",
            llm=_service(ScriptedAdapter({"text": "Something."})),
        )
        assert not result.drafted
        assert "No findings were confirmed" in result.reason

    async def test_it_is_given_confirmed_findings_and_nothing_else(self):
        """The constraint is what reaches the function, not what it is asked.

        There is no path from here to a flag, a probe result or an agent
        finding, so no prompt can be talked into citing one.
        """
        adapter = ScriptedAdapter({"text": "The audit identified one matter requiring adjustment."})
        result = await drafting.draft_narrative(
            case_number="VAT-2026-00001",
            tax_period="2025-01-01 to 2025-03-31",
            section_label="Basis of conclusion",
            guidance="Explain what the conclusion rests on.",
            findings=[{"title": "Output VAT understated", "statement": "..."}],
            scope="Desk audit of the VAT return and registers.",
            llm=_service(adapter),
        )
        assert result.drafted
        prompt = adapter.prompts[0]
        assert "Output VAT understated" in prompt
        for absent in ("flag", "probe", "anomal", "hypothes"):
            assert absent not in prompt.lower(), f"the report drafter must not see {absent}"

    async def test_internal_vocabulary_in_a_section_is_refused(self):
        result = await drafting.draft_narrative(
            case_number="VAT-2026-00001",
            tax_period="2025-01-01 to 2025-03-31",
            section_label="Background",
            guidance="",
            findings=[{"title": "Output VAT understated"}],
            scope="Desk audit.",
            llm=_service(ScriptedAdapter({"text": "Several audit flags were raised by risk scoring."})),
        )
        assert not result.drafted

    def test_a_drafted_section_is_not_labelled_as_coming_from_the_case(self):
        """Distinct states, so nothing generated is read as recorded fact."""
        assert FieldSource.DRAFTED.value != FieldSource.POPULATED.value
        assert FieldSource.DRAFTED.value != FieldSource.NEEDS_AUDITOR_INPUT.value
