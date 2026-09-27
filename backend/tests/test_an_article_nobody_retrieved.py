"""A provision the model supplied from memory.

The corpus is real and it is bound to the case's own audit period, so *which
rule says that* is a question this platform can answer properly. The failure
worth catching is the one where it does not bother: asked about deduction, a
model will produce an article number fluently, often the wrong one, and every
other guard lets it through - the figures are real, the references resolve, and
`check_citation` only ever looked at a structured field the conversational path
does not fill.

What the guard establishes is that somebody retrieved it, not that the model
read it correctly. Nothing here can tell whether Article 50 has been described
accurately; the prompt is what asks for the search, and this is what makes
skipping it visible.
"""

import json
import uuid
from decimal import Decimal

from app.ai import chat
from app.ai.context import CaseContext, CaseFacts, EvidenceRef, FindingFacts, RefKind
from app.ai.guards import GuardKind, check_regulation, provisions
from app.llm.types import CompletionResult


def _context(**kwargs) -> CaseContext:
    return CaseContext(
        case=CaseFacts(
            case_id=uuid.uuid4(),
            case_number="VAT-2026-00001",
            taxpayer_name="Example Trading Co",
            tax_identification_number="3001234567",
            period_from=None,
            period_to=None,
            status="UNDER_AUDIT",
            creation_reason="Risk selection",
        ),
        **kwargs,
    )


class TestWhatCountsAsHavingBeenShown:
    async def test_an_article_out_of_nowhere_is_refused(self):
        report = check_regulation("Article 50 blocks the input tax here.", "nothing relevant")

        assert not report.clean
        assert report.breaches[0].kind is GuardKind.UNRETRIEVED_PROVISION
        assert "Article 50" in report.breaches[0].detail

    async def test_one_the_corpus_returned_may_be_named(self):
        retrieved = json.dumps(
            {"hits": [{"reference": "VAT Implementing Regulations - Article 50", "article": "50"}]}
        )

        assert check_regulation("Article 50 blocks the input tax here.", retrieved).clean

    async def test_one_the_auditor_named_may_be_named_back(self):
        """Otherwise the guard fails exactly when it is asked a regulatory
        question, which is how a guard gets turned off.

        "Does Article 50 apply here?" is a question about Article 50. Refusing
        to let the answer say so would leave the auditor with a refusal in
        place of an answer every time they asked about a provision by name.
        """
        assert check_regulation("Article 50 applies to these imports.", "Does Article 50 apply?").clean

    async def test_one_the_case_already_carries_may_be_named(self):
        """A finding's own regulatory basis was retrieved when it was made."""
        context = _context(
            findings=(
                FindingFacts(
                    ref=EvidenceRef(RefKind.FINDING, str(uuid.uuid4())),
                    title="Input tax on blocked expenditure",
                    statement="Recovered in full.",
                    amount=Decimal("674530.00"),
                    vat_impact=Decimal("101179.50"),
                    regulatory_reference="VAT Implementing Regulations - Article 50",
                    round_number=1,
                ),
            )
        )
        shown = json.dumps(context.as_prompt_dict(), default=str)

        assert check_regulation("Article 50 is the basis for that finding.", shown).clean

    async def test_only_the_invented_one_is_named_when_several_are_cited(self):
        report = check_regulation("Articles 49 and 50 apply.", "the corpus returned Article 49")

        assert len(report.breaches) == 1
        assert "Article 50" in report.breaches[0].detail


class TestTheGuardIsNotSoBluntItGetsTurnedOff:
    async def test_prose_that_names_no_provision_passes(self):
        assert check_regulation("The article of association is irrelevant here.", "").clean

    async def test_a_paragraph_is_not_a_second_article(self):
        """The corpus writes its own references as `Article 53(5)`.

        Reading the 5 as a second provision would have the guard rejecting its
        own citation format.
        """
        assert provisions("Article 53(5)") == frozenset({"53"})
        assert check_regulation("Article 53(5) covers it.", "Article 53 was retrieved").clean

    async def test_a_year_beside_an_article_is_not_an_article(self):
        assert provisions("Article 14, 2025 version") == frozenset({"14"})

    async def test_a_range_checks_the_ends_it_can_read(self):
        assert provisions("Articles 24 to 26") == frozenset({"24", "26"})


def _service():
    from app.llm import InMemoryTraceSink, LLMService, LLMSettings
    from app.llm.adapters.echo import EchoAdapter

    return LLMService(
        LLMSettings(llm_target="echo", llm_default_model="stand-in", llm_capabilities="json_output"),
        adapter=EchoAdapter(),
        trace_sink=InMemoryTraceSink(),
    )


class TestTheOtherPathThatWritesProse:
    """A finding becomes a letter to the taxpayer.

    `check_citation` reads the one structured field a finding cites from. The
    statement beside it is prose, and an article named there travels just as
    far with nothing checking it.
    """

    async def test_a_finding_may_not_name_an_article_nobody_retrieved(self):
        from app.ai.guards import check_generated

        payload = {"title": "Blocked input tax", "statement": "Article 50 disallows this."}

        assert not check_generated(payload, _context()).clean
        assert check_generated(
            payload, _context(), citations_allowed=["Implementing Regulations - Article 50"]
        ).clean


def _reply(payload: dict) -> CompletionResult:
    """One model reply carrying an answer and no tool request.

    A result rather than a parsed object, because a reply may now be a request to
    look something up instead of an answer, and the caller has to be able to tell
    the two apart before anything is parsed.
    """
    return CompletionResult(text=json.dumps(payload), model="test-model")


class TestOnThePathAnAnswerActuallyTakes:
    async def test_an_answer_citing_an_unretrieved_article_is_not_shown(self, monkeypatch):
        async def _answer(*args, correction="", **kwargs):
            return _reply({"answer": "Article 50 blocks the input tax on this.", "citations": []})

        monkeypatch.setattr(chat, "_complete", _answer)
        result = await chat.ask(
            None,
            case_id=uuid.uuid4(),
            question="Can they recover the input tax on the staff dinners?",
            context=_context(),
            llm=_service(),
        )

        assert result.unanswered
        assert "Article 50" in result.body

    async def test_the_same_answer_stands_when_the_auditor_asked_about_it(self, monkeypatch):
        async def _answer(*args, correction="", **kwargs):
            return _reply({"answer": "Article 50 blocks the input tax on this.", "citations": []})

        monkeypatch.setattr(chat, "_complete", _answer)
        result = await chat.ask(
            None,
            case_id=uuid.uuid4(),
            question="Does Article 50 block the input tax on staff dinners?",
            context=_context(),
            llm=_service(),
        )

        assert not result.unanswered
        assert "Article 50" in result.body
