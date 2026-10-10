"""What the taxpayer is pointed to is the article of the law, never the rule.

A drafted request reached a taxpayer as "Under Rule 15 - Expenditure whose
input tax may be restricted - Catering, food & hospitality, this affects 1
transaction". Rule 15 is a line of the audit's working schedule. The taxpayer
has never seen it and cannot look it up; what they can look up is the article
the rule is written to, Implementing Regulations, Article 50(1)(b), and the
screen the auditor pressed the button on was showing it.

The same held for findings. A finding confirmed from a validation check carried
the check's registry code as the "related document or transaction", so the
findings screen and the audit report named the platform's own key for its work
where a finding is meant to say what it rests on - and carried no article.

What is locked in here:

    a request cites the article    where one is recorded - the population's
                                   own, the rule's, or the check's - and
                                   nothing at all where none is
    never a rule or a code         the drafter takes them out of what a screen
                                   sends, and the taxpayer-facing guard rejects
                                   any text carrying one
    a finding rests on an article  cited from the check it came from; the
                                   check itself is provenance, kept apart and
                                   never printed as what the finding is about
    nothing is invented            an article reaches a citation only from
                                   where the platform already records one

Every case and every file is built here.
"""

from __future__ import annotations

import pathlib
import uuid
from decimal import Decimal

import pytest

from app.investigation import ask_drafting, citing, report
from app.investigation.correspondence import (
    CaseHeader,
    FindingLine,
    compose_findings_communication,
    internal_leaks,
    rule_references,
    without_rule_references,
)
from app.investigation.schemas import AskKind

SCREEN = pathlib.Path("../frontend/src/components/investigation")

#: The subject the readings card sent, as it reached the taxpayer.
REPORTED = "Rule 15 - Expenditure whose input tax may be restricted - Catering, food & hospitality"
API = pathlib.Path("../frontend/src/investigation/api.ts")


# ------------------------------------------------------------- the guard itself
class TestWhatCountsAsTheRule:
    @pytest.mark.parametrize(
        "text",
        [
            "Under Rule 15 - Expenditure whose input tax may be restricted",
            "excluded under rule 22",
            "PR-BLK-001 - Purchases that may not be deductible",
            "BOOKS_REVENUE - Revenue in the books",
        ],
    )
    def test_the_platforms_own_names_are_caught(self, text):
        assert rule_references(text)
        assert internal_leaks(text), "taxpayer-facing text naming a rule must trip the guard"

    @pytest.mark.parametrize(
        "text",
        [
            "The records concerned are INV-2025-001 and PI-1041.",
            "Implementing Regulations, Article 50(1)(b)",
            "Please provide the purchase invoices listed below.",
            "Two items are unidentified.",
        ],
    )
    def test_the_taxpayers_own_references_and_the_law_are_not(self, text):
        """A guard that fired on an invoice number or on the article itself
        would reject every good request, and be switched off."""
        assert rule_references(text) == []
        assert internal_leaks(text) == []

    def test_a_heading_loses_the_rule_and_keeps_what_it_is_about(self):
        assert (
            without_rule_references("Rule 15 - Expenditure whose input tax may be restricted - Catering")
            == "Expenditure whose input tax may be restricted - Catering"
        )
        assert without_rule_references("PR-BLK-001 - Purchases that may not be deductible") == (
            "Purchases that may not be deductible"
        )


# ------------------------------------------------------------ the drafted ask
class TestTheDraftedRequest:
    def test_the_case_that_was_reported(self):
        drafted = ask_drafting.compose(
            ask_drafting.Material(
                subject=REPORTED,
                count=1,
                references=("36950",),
                unsettled=True,
                article="Implementing Regulations, Article 50(1)(b)",
            )
        )

        assert "Rule 15" not in drafted.question
        assert rule_references(drafted.question) == []
        assert "(Implementing Regulations, Article 50(1)(b))" in drafted.question
        assert "36950" in drafted.question

    def test_no_article_is_cited_where_none_is_recorded(self):
        """A request may cite nothing. It may not cite something nobody recorded."""
        drafted = ask_drafting.compose(
            ask_drafting.Material(subject="Rule 9 - Purchases with no tax invoice")
        )

        assert "Article" not in drafted.question
        assert "Rule 9" not in drafted.question

    def test_a_check_code_in_the_remediation_does_not_reach_the_taxpayer(self):
        drafted = ask_drafting.compose(
            ask_drafting.Material(
                subject="Purchases that may not be deductible",
                remediation="PR-BLK-001: obtain the invoice for each purchase.",
            )
        )

        assert "PR-BLK-001" not in drafted.question

    def test_a_document_request_cites_it_too(self):
        drafted = ask_drafting.compose(
            ask_drafting.Material(
                subject="Catering, food & hospitality",
                ask_kind=AskKind.DOCUMENT,
                article="Implementing Regulations, Article 50(1)(b)",
            )
        )

        assert "Article 50(1)(b)" in drafted.question


class TestTheDraftOverHTTP:
    async def _draft(self, client, case_id, **body) -> dict:
        response = await client.post(
            f"/api/cases/{case_id}/investigation/ask/draft",
            json={"ask_kind": "INFORMATION", **body},
        )
        assert response.status_code == 200, response.text
        return response.json()

    async def test_the_population_s_own_article_is_cited(self, client, case_id):
        drafted = await self._draft(
            client,
            case_id,
            subject=REPORTED,
            article="Implementing Regulations, Article 50(1)(b)",
            count=1,
            references=["36950"],
        )

        assert "Rule 15" not in drafted["question"]
        assert "Article 50(1)(b)" in drafted["question"]

    async def test_the_article_recorded_for_the_check_is_cited_where_the_screen_holds_none(
        self, client, case_id
    ):
        """The schedule records Article 50 against its fifteenth rule."""
        drafted = await self._draft(
            client, case_id, subject="Expenditure whose input tax may be restricted", check_code="SCHEDULE-15"
        )

        assert "Implementing Regulations, Article 50" in drafted["question"]
        assert "SCHEDULE-15" not in drafted["question"]

    async def test_a_check_with_nothing_recorded_cites_nothing(self, client, case_id):
        drafted = await self._draft(
            client, case_id, subject="Purchases that may not be deductible", check_code="PR-BLK-001"
        )

        assert "Article" not in drafted["question"]
        assert "PR-BLK-001" not in drafted["question"]

    async def test_the_documents_the_check_names_reach_the_draft(self, client, case_id):
        """They were sent by the screen and dropped on the way, so every request
        asked for "any supporting documentation"."""
        drafted = await self._draft(
            client,
            case_id,
            subject="Catering, food & hospitality",
            settled_by=["PURCHASE_INVOICE"],
        )

        assert "Purchase invoices" in drafted["question"]


class TestARewriteMayNotBringTheRuleBack:
    def test_a_polished_sentence_naming_a_rule_is_refused(self):
        from app.ai.drafting import _keeps_the_facts

        draft = (
            "Catering, food & hospitality (Implementing Regulations, Article 50(1)(b)). "
            "This affects 1 transaction."
        )
        polished = "Under Rule 15, please explain the 1 transaction on catering, food & hospitality."

        assert not _keeps_the_facts(draft, polished, ["Implementing Regulations, Article 50(1)(b)"]).clean

    def test_and_so_is_one_that_drops_the_article(self):
        from app.ai.drafting import _keeps_the_facts

        draft = "Catering (Implementing Regulations, Article 50(1)(b)). This affects 1 transaction."
        polished = "Please explain the 1 transaction relating to catering."

        assert not _keeps_the_facts(draft, polished, ["Implementing Regulations, Article 50(1)(b)"]).clean


# ------------------------------------------------------------------ citing
class TestWhatIsCited:
    def test_a_written_down_basis_is_cited_as_it_was_written(self):
        answer = {
            "established": True,
            "articles": ["Art. 49", "Art. 50"],
            "instrument": "Implementing Regulations",
            "provisions": [],
        }

        assert citing.citation(answer) == "Implementing Regulations, Art. 49, Art. 50"

    def test_an_established_provision_is_cited_with_its_document(self):
        answer = {
            "established": True,
            "provisions": [{"article": "Article 50", "document": "VAT Implementing Regulations"}],
        }

        assert citing.citation(answer) == "VAT Implementing Regulations, Article 50"

    def test_a_passage_only_retrieved_is_never_cited(self):
        answer = {
            "established": False,
            "provisions": [],
            "retrieved_provisions": [{"article": "Article 9", "document": "VAT Law"}],
        }

        assert citing.citation(answer) == ""

    def test_the_schedule_s_own_column(self):
        assert citing.schedule_article("15") == "Implementing Regulations, Article 50"
        assert citing.schedule_article("2") == "", "the schedule records no article against rule 2"
        assert citing.schedule_article("999") == ""

    def test_a_check_code_is_recognised_whole_and_only_whole(self):
        assert citing.is_check_code("PR-BLK-001")
        assert not citing.is_check_code("INV-1")
        assert not citing.is_check_code("PR-BLK-001 and INV-1")


# ------------------------------------------------------------------- findings
class TestAFindingRestsOnTheArticle:
    async def _finding(self, client, case_id, **body) -> dict:
        response = await client.post(
            f"/api/cases/{case_id}/investigation/findings",
            json={"title": "Input VAT on the return", "statement": "It does not agree.", **body},
        )
        assert response.status_code == 201, response.text
        return response.json()

    async def test_one_confirmed_from_a_check_cites_the_check_s_article(self, client, case_id):
        """INPUT_VAT is a comparison whose catalogue records Articles 49 and 50."""
        finding = await self._finding(client, case_id, status="CONFIRMED", check_code="INPUT_VAT")

        assert finding["regulatory_reference"] == "Implementing Regulations, Art. 49, Art. 50"
        assert finding["related_reference"] == ""
        assert finding["source_check"] == "INPUT_VAT"

    async def test_the_check_code_is_never_its_related_document(self, client, case_id):
        """The shape screens used to send. Read as the check, not as a document."""
        finding = await self._finding(client, case_id, related_reference="PR-BLK-001")

        assert finding["related_reference"] == ""
        assert finding["source_check"] == "PR-BLK-001"

    async def test_the_auditor_s_own_citation_stands(self, client, case_id):
        finding = await self._finding(
            client,
            case_id,
            check_code="INPUT_VAT",
            regulatory_reference="VAT Law, Article 45",
        )

        assert finding["regulatory_reference"] == "VAT Law, Article 45"

    async def test_a_document_reference_is_still_one(self, client, case_id):
        finding = await self._finding(client, case_id, related_reference="INV-88213")

        assert finding["related_reference"] == "INV-88213"
        assert finding["source_check"] == ""

    async def test_a_finding_recorded_before_any_of_this_reads_the_same(self, client, session, case_id):
        """Written straight to the table as the old screen wrote it: the code in
        the related reference and no citation. Read back, it names the article
        and not the code."""
        from app.investigation.enums import FindingOrigin, FindingStatus
        from app.investigation.models import Finding
        from app.investigation.outcome import findings_for

        session.add(
            Finding(
                case_id=uuid.UUID(case_id),
                origin=FindingOrigin.AUDITOR_ADDED,
                status=FindingStatus.CONFIRMED,
                round_number=0,
                title="Input VAT on the return",
                statement="It does not agree.",
                related_reference="INPUT_VAT",
                supporting_evidence=[],
            )
        )
        await session.flush()

        [finding] = await findings_for(session, uuid.UUID(case_id))

        assert finding.related_reference == ""
        assert finding.source_check == "INPUT_VAT"
        assert finding.regulatory_reference == "Implementing Regulations, Art. 49, Art. 50"


class TestWhereAFindingIsRead:
    def test_the_report_does_not_print_a_check_code_as_a_document(self):
        text = report._findings_text(
            [
                {"title": "Input VAT", "statement": "It does not agree.", "related_reference": "PR-BLK-001"},
                {"title": "Sales", "statement": "Late.", "related_reference": "INV-88213"},
            ]
        )

        assert "PR-BLK-001" not in text
        assert "Related document or transaction: INV-88213" in text

    def test_the_findings_letter_carries_the_article_and_no_rule(self):
        draft = compose_findings_communication(
            CaseHeader(
                case_number="C-1",
                taxpayer_name="Example Trading Co.",
                tax_period_from=None,
                tax_period_to=None,
            ),
            [
                FindingLine(
                    title="Expenditure whose input tax is restricted",
                    statement="Input tax was claimed on hospitality.",
                    amount=Decimal("4434.78"),
                    vat_impact=Decimal("665.22"),
                    regulatory_reference="Implementing Regulations, Article 50(1)(b)",
                )
            ],
        )

        assert "Relevant VAT requirement:\nImplementing Regulations, Article 50(1)(b)" in draft.body
        assert internal_leaks(draft.body) == []


# ------------------------------------------------------------------ the screens
class TestTheScreensSendTheArticleNotTheRule:
    def test_the_readings_card_asks_by_what_the_rule_is_about(self):
        text = (SCREEN / "ReadingsTab.tsx").read_text(encoding="utf-8")

        assert "const label = rule.title" in text
        assert "article={article}" in text

    def test_a_population_cites_its_own_article_first(self):
        text = (SCREEN / "ReadingGroups.tsx").read_text(encoding="utf-8")

        assert "article={group.citation || ruleArticle}" in text

    def test_no_check_code_is_printed_into_an_ask_or_a_finding(self):
        text = (SCREEN / "ValidationFindings.tsx").read_text(encoding="utf-8")

        assert "${result.ruleCode} - ${result.ruleName}" not in text
        assert "relatedReference: result.ruleCode" not in text
        assert "checkCode: result.ruleCode" in text

    def test_the_client_sends_what_the_draft_cites_from(self):
        text = API.read_text(encoding="utf-8")

        assert "settled_by: about.settledBy" in text
        assert "article: about.article" in text
        assert "check_code: about.checkCode" in text
