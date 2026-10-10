"""An issue says what the law says about it, and lays out the system's reading.

Two things an auditor reported on the issue panel.

**The article section had gone.** Which provision founds a check is established
by reading what the search returned against the check, and only a provision
that survives that reading is cited - rightly, because a passage sharing a
check's vocabulary is not the article governing it. But the passages that did
not survive were dropped, so on most issues the panel showed no article and no
reason: the same blank whether the regulations had been searched and said
nothing or had never been searched. A basis now keeps what it was read against,
and the issue always says which of those it is - the provision it rests on, or
what was retrieved and why none was established, or why nothing was retrieved.
Only the first is an article the issue rests on.

**The system's reading was a block of text.** Every explanation and everything
that would settle it ran together, and the documents arrived in Python's own
brackets, because the model answers with a list and the list was written out
with ``str()``. They are written one to a line now, and read back into their
parts - recorded readings in the old form included - so a screen can lay them
out.
"""

from __future__ import annotations

import uuid
from datetime import date
from types import SimpleNamespace

import pytest

from app.ai.agents import _hypothesis_prose, hypothesis_reading
from app.ai.parsing import parse_object
from app.investigation import basis, basis_service

pytestmark = pytest.mark.anyio


# ------------------------------------------------------------- the reading
class TestTheReadingIsWrittenAndReadBackInParts:
    ANSWER = (
        '{"hypotheses": ['
        '{"explanation": "The lines are zero-rated exports of goods.",'
        ' "evidence_that_would_settle_it": ["Commercial invoices and shipping documents.",'
        ' "Proof of export completion matching the invoice numbers."]},'
        '{"explanation": "The lines are exempt supplies.",'
        ' "evidence_that_would_settle_it": "The lease agreements."}],'
        ' "priority_question": "Were any of these supplies exported?"}'
    )

    def test_a_list_of_documents_is_written_one_to_a_line(self):
        prose = _hypothesis_prose(parse_object(self.ANSWER))
        assert "[" not in prose and "'" not in prose
        assert prose == (
            "Possible explanation: The lines are zero-rated exports of goods.\n"
            "What would settle it:\n"
            "- Commercial invoices and shipping documents.\n"
            "- Proof of export completion matching the invoice numbers.\n"
            "Possible explanation: The lines are exempt supplies.\n"
            "What would settle it: The lease agreements.\n"
            "Worth asking first: Were any of these supplies exported?"
        )

    def test_what_was_written_reads_back_into_its_parts(self):
        reading = hypothesis_reading(_hypothesis_prose(parse_object(self.ANSWER)))
        assert reading == {
            "explanations": [
                {
                    "explanation": "The lines are zero-rated exports of goods.",
                    "settled_by": [
                        "Commercial invoices and shipping documents.",
                        "Proof of export completion matching the invoice numbers.",
                    ],
                },
                {"explanation": "The lines are exempt supplies.", "settled_by": ["The lease agreements."]},
            ],
            "ask_first": "Were any of these supplies exported?",
        }

    def test_a_reading_recorded_with_python_s_brackets_reads_back_too(self):
        """What is already on file was written before the fix, and an auditor
        opening an issue now should not have to wait for another round."""
        recorded = (
            "Possible explanation: The lines are zero-rated exports of goods.\n"
            "What would settle it: ['Commercial invoices showing the goods left KSA.', "
            '"Proof of the customer\'s location outside KSA."]\n'
            "Worth asking first: Were any exported?"
        )
        reading = hypothesis_reading(recorded)
        assert reading["explanations"][0]["settled_by"] == [
            "Commercial invoices showing the goods left KSA.",
            "Proof of the customer's location outside KSA.",
        ]
        assert reading["ask_first"] == "Were any exported?"

    def test_text_that_is_not_a_reading_is_left_as_written(self):
        assert hypothesis_reading("The model wrote a paragraph instead.") is None
        assert hypothesis_reading("") is None

    def test_nothing_is_added_on_the_way_back(self):
        """Every word in the parts is a word the record holds."""
        prose = _hypothesis_prose(parse_object(self.ANSWER))
        reading = hypothesis_reading(prose)
        for entry in reading["explanations"]:
            assert entry["explanation"] in prose
            for item in entry["settled_by"]:
                assert item in prose


# ------------------------------------------------- what a basis was read against
def _passage(citation_id: str, reference: str, text: str):
    return SimpleNamespace(
        citation_id=citation_id,
        reference=reference,
        document_title="VAT Implementing Regulations",
        document_code="VAT_IR",
        text=text,
        effective_from=date(2023, 1, 1),
        effective_to=None,
        article_title="Zero-rated supplies",
    )


def _retrieving(monkeypatch, verdict: dict):
    """Retrieval that returns two passages, and a reading that answers ``verdict``."""
    found = [
        _passage("VAT_IR-33", "Article 33", "A supply of goods exported outside the GCC is zero rated..."),
        _passage("VAT_IR-40", "Article 40", "The time of supply is..."),
    ]
    result = SimpleNamespace(evidence=found, versions=SimpleNamespace(version_ids=["v1"]), notes=[])
    package = SimpleNamespace(
        blocks=[1, 2], citation_ids=("VAT_IR-33", "VAT_IR-40"), notes=[], render=lambda: "context"
    )

    async def search(*args, **kwargs):
        return result

    async def build(*args, **kwargs):
        return package

    async def complete(*args, **kwargs):
        return verdict, "offline-test-model"

    monkeypatch.setattr(basis.retrieval, "search", search)
    monkeypatch.setattr(basis.context_builder, "build", build)
    monkeypatch.setattr(basis.answering, "grade_retrieval", lambda *a, **k: (basis.answering.Grade.NONE, ""))
    monkeypatch.setattr(basis.answering, "complete_grounded", complete)


SUBJECT = basis.Subject(code="ZERO-VAT", title="Zero-VAT sales", asks="a zero-rated supply is evidenced")


class TestABasisKeepsWhatItWasReadAgainst:
    async def test_passages_judged_unrelated_are_kept_and_not_cited(self, monkeypatch):
        _retrieving(monkeypatch, {"verdict": "UNRELATED", "citations": [], "reason": "None imposes it."})
        found = await basis.establish(None, None, SUBJECT)
        assert found.verdict is basis.Verdict.UNRELATED
        assert found.provisions == ()
        assert found.established is False
        assert [p.reference for p in found.retrieved] == ["Article 33", "Article 40"]
        shown = found.as_dict()
        assert shown["provisions"] == []
        assert [p["article"] for p in shown["retrieved_provisions"]] == ["Article 33", "Article 40"]
        assert shown["retrieved_provisions"][0]["title"] == "Zero-rated supplies"

    async def test_what_founds_it_is_cited_and_the_rest_still_kept(self, monkeypatch):
        _retrieving(
            monkeypatch,
            {
                "verdict": "FOUNDS",
                "citations": ["VAT_IR-33"],
                "reason": "It imposes it.",
                "requirement": "R.",
            },
        )
        found = await basis.establish(None, None, SUBJECT)
        assert found.established is True
        assert [p.reference for p in found.provisions] == ["Article 33"]
        assert [p.reference for p in found.retrieved] == ["Article 33", "Article 40"]

    def test_an_answer_that_kept_nothing_is_established_once_more(self):
        old = SimpleNamespace(verdict="UNRELATED", detail={"provisions": [], "reason": "None imposes it."})
        assert basis_service._kept_nothing_it_read(old) is True

    @pytest.mark.parametrize(
        ("verdict", "detail"),
        [
            ("UNRELATED", {"retrieved_provisions": []}),
            ("FOUNDS", {"provisions": [{"article": "Article 33"}]}),
            ("NOT_FOUND", {}),
            ("NO_CORPUS", {}),
        ],
    )
    def test_the_rest_are_left_as_they_are(self, verdict, detail):
        """The second round costing nothing is a promise, and only an answer
        that lost what it read is worth breaking it for."""
        assert basis_service._kept_nothing_it_read(SimpleNamespace(verdict=verdict, detail=detail)) is False


# ------------------------------------------------------------ the issue itself
async def _an_issue(client, case_id) -> dict:
    flags = (await client.get(f"/api/cases/{case_id}/investigation/flags")).json()["flags"]
    assert flags, "the pack raises issues"
    return flags[0]


async def _on_file(code: str, verdict: str, detail: dict) -> None:
    """A basis as a round leaves it, against the corpus this suite resolves to."""
    from app.db import SessionLocal
    from app.investigation.models import CheckBasis

    async with SessionLocal() as session:
        key = await basis_service.key_for(session, period_start=None, period_end=None)
        session.add(
            CheckBasis(code=code, surface="INVESTIGATION", version_key=key, verdict=verdict, detail=detail)
        )
        await session.commit()


PASSAGE = {
    "citation_id": "VAT_IR-33",
    "article": "Article 33",
    "title": "Zero-rated supplies",
    "document": "VAT Implementing Regulations",
    "document_code": "VAT_IR",
    "extract": "A supply of goods exported outside the GCC is zero rated...",
    "effective_from": "2023-01-01",
    "effective_to": "",
}
OTHER = {**PASSAGE, "citation_id": "VAT_IR-40", "article": "Article 40", "title": "Time of supply"}


class TestTheIssueSaysWhatTheLawSays:
    async def _detail(self, client, case_id, issue) -> dict:
        response = await client.get(f"/api/cases/{case_id}/investigation/flags/{issue['flag_id']}")
        assert response.status_code == 200, response.text
        return response.json()

    async def test_what_was_retrieved_is_shown_and_is_not_the_basis(self, client, investigated):
        issue = await _an_issue(client, investigated)
        await _on_file(
            issue["flag_code"],
            "UNRELATED",
            {
                "verdict": "UNRELATED",
                "established": False,
                "articles": [],
                "reason": "None of them imposes the requirement this check tests.",
                "provisions": [],
                "retrieved_provisions": [PASSAGE, OTHER],
            },
        )
        found = (await self._detail(client, investigated, issue))["basis"]
        assert found["established"] is False
        assert found["articles"] == []
        assert [p["article"] for p in found["retrieved"]] == ["Article 33", "Article 40"]
        assert found["reason"] == "None of them imposes the requirement this check tests."

    async def test_a_provision_that_founds_it_is_the_basis(self, client, investigated):
        issue = await _an_issue(client, investigated)
        await _on_file(
            issue["flag_code"],
            "FOUNDS",
            {
                "verdict": "FOUNDS",
                "established": True,
                "articles": ["Article 33"],
                "requirement": "Evidence that the goods left the Kingdom.",
                "reason": "It imposes the requirement.",
                "provisions": [PASSAGE],
                "retrieved_provisions": [PASSAGE, OTHER],
            },
        )
        found = (await self._detail(client, investigated, issue))["basis"]
        assert found["established"] is True
        assert found["source"] == "RETRIEVED"
        assert found["articles"] == ["Article 33"]
        assert [p["article"] for p in found["provisions"]] == ["Article 33"]
        # The founding passage is not listed a second time as a search result.
        assert [p["article"] for p in found["retrieved"]] == ["Article 40"]

    async def test_an_issue_nobody_looked_up_says_so(self, client, investigated):
        issue = await _an_issue(client, investigated)
        found = (await self._detail(client, investigated, issue))["basis"]
        assert found["established"] is False
        assert found["retrieved"] == []
        assert found["reason"]

    async def test_the_reading_comes_with_its_parts(self, client, investigated):
        from app.db import SessionLocal
        from app.investigation.models import FlagNarrative

        issue = await _an_issue(client, investigated)
        async with SessionLocal() as session:
            session.add(
                FlagNarrative(
                    flag_state_id=uuid.UUID(issue["state_id"]),
                    kind="HYPOTHESIS",
                    content=(
                        "Possible explanation: The lines are zero-rated exports.\n"
                        "What would settle it: ['Export declarations.', 'Bills of lading.']\n"
                        "Worth asking first: Were any exported?"
                    ),
                    model_role="AUDIT_REASONING",
                    target="test",
                    adapter="test",
                    model="offline-test-model",
                    prompt_version="1.0.0",
                )
            )
            await session.commit()

        [narrative] = (await self._detail(client, investigated, issue))["narratives"]
        assert narrative["reading"] == {
            "explanations": [
                {
                    "explanation": "The lines are zero-rated exports.",
                    "settled_by": ["Export declarations.", "Bills of lading."],
                }
            ],
            "ask_first": "Were any exported?",
        }
