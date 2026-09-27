"""An empty box, on a screen already holding everything the request needed.

Pressing "Ask the taxpayer" opened a textarea with a placeholder in it. Directly
above that box the panel was printing the finding's headline, one transaction
written out in full, what would resolve the matter in the rulebook's own words,
which documents would answer it, and how many rows it reached. On a case with
forty issues that is forty requests composed from nothing, with the material for
each one a centimetre above the cursor.

It was the same on every surface, including the investigation screen. That one
seeds the *document kind* from a recommendation and leaves the question empty
exactly as the others do; what it drafts is the letter at review-complete, which
is a later step and a different thing.

So the box opens written, and the split is the one this codebase uses
everywhere: structure in Python, prose in the model, and the model may not add
facts. The shape of an evidence request is deterministic - what was found, how
many rows, what is wanted, which document carries it - and that is composed from
the rulebook's own remediation text. Whether it reads like a letter is not, and
a model rewrites it where one is reachable. The rewrite is rejected if it
introduces a figure the draft did not carry, because this text goes to a
taxpayer under a statutory process and a number they are asked to account for on
no evidence is the worst thing this platform could produce.
"""

from __future__ import annotations

import json

from app.ai.drafting import _keeps_the_facts, polish_ask
from app.domain.documents import DocumentKind
from app.investigation.ask_drafting import RULE_TEXT, SUBJECT_ONLY, Material, compose
from app.investigation.schemas import AskKind
from app.llm import InMemoryTraceSink, LLMService, LLMSettings
from app.llm.adapters.base import LLMAdapter
from app.llm.types import CompletionResult, EmbeddingResult

#: One real finding, as the panel prints it. Kept verbatim from the screen that
#: prompted this so the drafted sentence can be read against what an auditor saw.
HEADLINE = (
    "Purchase 10006060 from Supplier 13 claims SAR 399.53 of input VAT, but the "
    "supplier's VAT number is shown as '30135'"
)
REMEDIATION = (
    "Obtain the supplier's tax invoice showing a valid VAT registration number. If none "
    "exists, the input VAT has to be disallowed - deduction rests on holding a valid tax invoice."
)


class Scripted(LLMAdapter):
    name = "scripted"

    def __init__(self, question: str) -> None:
        self._question = question
        self.calls = 0

    async def complete(self, request) -> CompletionResult:
        self.calls += 1
        return CompletionResult(text=json.dumps({"question": self._question}), model="scripted")

    async def embed(self, request) -> EmbeddingResult:  # pragma: no cover
        raise AssertionError


def _service(adapter: LLMAdapter) -> LLMService:
    return LLMService(
        LLMSettings(llm_target="echo", llm_default_model="m", llm_capabilities="json_output"),
        adapter=adapter,
        trace_sink=InMemoryTraceSink(),
    )


class TestTheDraftIsBuiltFromTheRule:
    def test_a_question_states_what_was_found_and_what_is_wanted(self):
        drafted = compose(
            Material(
                subject=HEADLINE,
                ask_kind=AskKind.INFORMATION,
                remediation=REMEDIATION,
                count=64,
            )
        )

        assert drafted.basis == RULE_TEXT
        assert not drafted.opener_only
        assert HEADLINE in drafted.question
        assert "This affects 64 transactions" in drafted.question
        assert "tax invoice showing a valid VAT registration number" in drafted.question

    def test_the_consequence_is_left_out(self):
        """Remediation is written for an auditor and carries the decision too -
        "if none exists, the input VAT has to be disallowed". That is the
        auditor's to make after the reply, and putting it to a taxpayer turns a
        question into a determination."""
        drafted = compose(Material(subject=HEADLINE, remediation=REMEDIATION, count=64))

        assert "disallowed" not in drafted.question

    def test_the_auditors_imperative_becomes_the_taxpayers_half_of_it(self):
        """ "Obtain the supplier's tax invoice" is the auditor's action. The
        request asks the taxpayer to provide the same thing."""
        drafted = compose(Material(subject=HEADLINE, remediation=REMEDIATION))

        assert "Please provide the supplier's tax invoice" in drafted.question
        assert "Obtain" not in drafted.question

    def test_case_is_not_flattened(self):
        """The first cut lower-cased the headline to fold it into a clause, and
        "SAR 399.53 of input VAT" became "sar 399.53 of input vat" - in a letter
        to a taxpayer, from a tax authority."""
        drafted = compose(Material(subject=HEADLINE, remediation=REMEDIATION, count=64))

        assert "SAR 399.53" in drafted.question
        assert "input VAT" in drafted.question

    def test_nothing_ends_in_a_doubled_full_stop(self):
        drafted = compose(Material(subject=HEADLINE, remediation=REMEDIATION, count=64))

        assert ".." not in drafted.question

    def test_a_document_ask_does_not_repeat_the_document_name(self):
        """The letter prints the document's own name as the heading above this
        line, so naming it again here reads as a stutter."""
        drafted = compose(
            Material(
                subject="The supplier's VAT number is not in a valid form",
                ask_kind=AskKind.DOCUMENT,
                remediation=REMEDIATION,
                count=64,
                document_kind=DocumentKind.PURCHASE_REGISTER,
            )
        )

        assert "For the 64 transactions identified" in drafted.question
        assert drafted.basis == RULE_TEXT

    def test_a_single_row_is_not_pluralised(self):
        drafted = compose(Material(subject=HEADLINE, remediation=REMEDIATION, count=1))

        assert "1 transaction." in drafted.question or "1 transaction " in drafted.question
        assert "1 transactions" not in drafted.question

    def test_a_large_count_is_grouped(self):
        drafted = compose(Material(subject=HEADLINE, remediation=REMEDIATION, count=12456))

        assert "12,456 transactions" in drafted.question


class TestASurfaceWithNoRuleTextStillFillsTheBox:
    def test_an_opener_names_the_subject(self):
        """A reconciliation that would not close and a reading awaiting
        agreement have no remediation written for them. Leaving those empty
        would mean the feature worked on the screen that prompted it and
        nowhere else."""
        drafted = compose(Material(subject="Sales reconciliation — declared against reconstructed"))

        assert drafted.basis == SUBJECT_ONLY
        assert drafted.opener_only
        assert "Sales reconciliation" in drafted.question
        assert "Please explain the position" in drafted.question

    def test_it_says_it_is_only_an_opener(self):
        """So the screen can say so. A starting line presented as the platform's
        own account of the matter is one somebody sends unedited."""
        assert compose(Material(subject="Anything at all")).opener_only

    def test_a_draft_from_the_rule_is_not_an_opener(self):
        assert not compose(Material(subject=HEADLINE, remediation=REMEDIATION)).opener_only

    def test_nothing_on_screen_produces_nothing_rather_than_a_template(self):
        """A sentence with a hole where a subject should be is worse than an
        empty box, because it looks finished."""
        drafted = compose(Material(subject="   "))

        assert drafted.question == ""


class TestTheModelMayRewriteAndMayNotAdd:
    async def test_a_faithful_rewrite_is_preferred(self):
        adapter = Scripted(
            "Our review of the purchase register identified 64 transactions where the "
            "supplier's VAT registration number is not in a valid form. Please provide the "
            "supplier's tax invoices showing a valid registration number, or explain the position."
        )
        polished = await polish_ask(
            _service(adapter),
            case_number="VAT-1",
            ask_kind="an explanation",
            subject=HEADLINE,
            draft="Something plainer, carrying 64 transactions.",
        )

        assert "Our review of the purchase register" in polished
        assert adapter.calls == 1

    async def test_a_rewrite_that_invented_a_figure_is_refused(self):
        """The one failure that matters. A taxpayer asked to account for SAR
        900,000 the case never computed is a letter the authority withdraws."""
        draft = "We identified 64 transactions. Please provide the supplier's tax invoices."
        invented = "We identified 64 transactions totalling SAR 900,000.00. Please provide them."
        polished = await polish_ask(
            _service(Scripted(invented)),
            case_number="VAT-1",
            ask_kind="an explanation",
            subject=HEADLINE,
            draft=draft,
        )

        assert polished == draft

    async def test_no_model_leaves_the_draft_standing(self):
        """Which is the whole reason the draft is composed first. A deployment
        with no model gets a plainer sentence, not an empty box."""

        class Dead(LLMAdapter):
            name = "dead"

            async def complete(self, request):
                raise RuntimeError("nothing is listening")

            async def embed(self, request):  # pragma: no cover
                raise AssertionError

        draft = "We identified 64 transactions. Please provide the supplier's tax invoices."
        assert (
            await polish_ask(
                _service(Dead()), case_number="VAT-1", ask_kind="an explanation", subject="", draft=draft
            )
            == draft
        )

    async def test_an_empty_rewrite_leaves_the_draft_standing(self):
        draft = "We identified 64 transactions."
        assert (
            await polish_ask(
                _service(Scripted("   ")),
                case_number="VAT-1",
                ask_kind="an explanation",
                subject="",
                draft=draft,
            )
            == draft
        )

    async def test_nothing_is_asked_of_a_model_when_there_is_no_draft(self):
        adapter = Scripted("anything")
        await polish_ask(
            _service(adapter), case_number="VAT-1", ask_kind="an explanation", subject="", draft=""
        )

        assert adapter.calls == 0

    def test_a_figure_the_draft_carries_may_be_rewritten_around(self):
        assert _keeps_the_facts(
            "We identified 64 transactions, SAR 225,127.46.",
            "Our review found SAR 225,127.46 across 64 transactions.",
        ).clean

    def test_internal_vocabulary_is_refused_the_same_way(self):
        """It blocks here rather than being recorded, as in the letter: this is
        text a taxpayer reads, not a note about our own template."""
        assert not _keeps_the_facts(
            "Please provide the supplier's tax invoices.",
            "This is a critical audit flag raised against our hypothesis.",
        ).clean


class TestTheEndpoint:
    async def test_it_drafts_without_storing_anything(self, client, case_id):
        """Nothing is recorded until the auditor presses Add. A draft that
        created a request item would put an unedited sentence into the letter of
        anyone who opened the box and changed their mind."""
        response = await client.post(
            f"/api/cases/{case_id}/investigation/ask/draft",
            json={
                "ask_kind": "INFORMATION",
                "subject": HEADLINE,
                "remediation": REMEDIATION,
                "count": 64,
            },
        )

        assert response.status_code == 200
        body = response.json()
        assert HEADLINE in body["question"]
        assert body["basis"]
        assert body["opener_only"] is False

        status = await client.get(f"/api/cases/{case_id}/investigation/review-status")
        assert status.json()["pending_questions"] == 0

    async def test_a_subject_alone_still_comes_back_with_a_sentence(self, client, case_id):
        response = await client.post(
            f"/api/cases/{case_id}/investigation/ask/draft",
            json={"ask_kind": "INFORMATION", "subject": "Sales reconciliation"},
        )

        body = response.json()
        assert body["opener_only"] is True
        assert "Sales reconciliation" in body["question"]

    async def test_an_unknown_case_is_refused(self, client):
        import uuid

        response = await client.post(
            f"/api/cases/{uuid.uuid4()}/investigation/ask/draft",
            json={"ask_kind": "INFORMATION", "subject": "Anything"},
        )

        assert response.status_code == 404
