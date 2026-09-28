"""The corpus over HTTP.

The endpoints that matter here are the two that let someone check the system
rather than use it: the preview, which says what an ingestion *would* do before
anything is stored, and the search, which shows every stage of retrieval
without a reasoning model in the way.
"""

import pytest

from app.rag import ingestion
from tests.rag_fixtures import ARABIC_REGULATION, extraction

pytestmark = pytest.mark.usefixtures("clean_tables")


@pytest.fixture(autouse=True)
def offline_pdf(monkeypatch):
    """Uploads are parsed from the fixture rather than from a real PDF."""
    monkeypatch.setattr(ingestion.pdf, "extract", lambda data: extraction(ARABIC_REGULATION))


def upload(**overrides):
    data = {
        "code": "TEST_REG",
        "title": "لائحة تجريبية",
        "short_title": "Test Regulation",
        "document_type": "REGULATION",
        "language": "ar",
        "version": "1",
        **overrides,
    }
    return {"data": data, "files": [("file", ("reg.pdf", b"%PDF-fixture", "application/pdf"))]}


async def ingest(client, **overrides):
    response = await client.post("/api/regulations/ingest", **upload(**overrides))
    assert response.status_code == 201, response.text
    return response.json()


class TestIngestionEndpoint:
    async def test_the_report_comes_back_with_the_upload(self, client):
        body = await ingest(client)
        report = body["report"]
        assert report["articles_detected"] == 3
        assert report["verdict"] == "OK"
        assert any(check["name"] == "Legal structure" for check in report["checks"])

    async def test_a_preview_stores_nothing(self, client):
        response = await client.post("/api/regulations/preview", **upload())
        assert response.status_code == 200
        assert len(response.json()["articles"]) == 3

        listed = await client.get("/api/regulations")
        assert listed.json()["documents"] == []

    async def test_the_same_file_twice_is_a_conflict(self, client):
        await ingest(client)
        response = await client.post("/api/regulations/ingest", **upload(version="2"))
        assert response.status_code == 409
        assert "already loaded" in response.json()["detail"]

    async def test_an_empty_upload_is_rejected(self, client):
        response = await client.post(
            "/api/regulations/ingest",
            data={"code": "X", "title": "X"},
            files=[("file", ("empty.pdf", b"", "application/pdf"))],
        )
        assert response.status_code == 400


class TestBrowsingTheCorpus:
    async def test_the_listing_carries_every_version_and_its_report(self, client):
        await ingest(client, effective_from="2024-01-01")
        body = (await client.get("/api/regulations")).json()
        document = body["documents"][0]
        assert document["code"] == "TEST_REG"
        version = document["versions"][0]
        assert version["effective_from"] == "2024-01-01"
        assert version["report"]["articles_detected"] == 3
        assert body["corpus"]["articles"] == 3

    async def test_articles_can_be_read_one_at_a_time(self, client):
        version_id = (await ingest(client))["version_id"]
        listing = (await client.get(f"/api/regulations/{version_id}/articles")).json()
        assert [item["number"] for item in listing["articles"]] == [1, 2, 3]

        article = (await client.get(f"/api/regulations/{version_id}/articles/3")).json()
        assert article["article_number"] == 3
        assert any("الفواتير الضريبية" in provision["title"] for provision in article["provisions"])
        assert article["chunks"]

    async def test_an_article_that_was_not_extracted_says_so(self, client):
        version_id = (await ingest(client))["version_id"]
        response = await client.get(f"/api/regulations/{version_id}/articles/99")
        assert response.status_code == 404
        assert "ingestion report" in response.json()["detail"]

    async def test_a_citation_resolves_to_its_passage_and_its_article(self, client):
        version_id = (await ingest(client))["version_id"]
        article = (await client.get(f"/api/regulations/{version_id}/articles/3")).json()
        citation = article["chunks"][0]["citation_id"]

        resolved = (await client.get(f"/api/rag/chunks/{citation}")).json()
        assert resolved["citation_id"] == citation
        assert resolved["article_number"] == 3
        assert len(resolved["article_text"]) >= len(resolved["text"])

    async def test_an_unknown_citation_does_not_resolve(self, client):
        assert (await client.get("/api/rag/chunks/MADE_UP_ART99")).status_code == 404

    async def test_removing_a_version_removes_what_it_indexed(self, client):
        version_id = (await ingest(client))["version_id"]
        assert (await client.delete(f"/api/regulations/{version_id}")).status_code == 204
        assert (await client.get("/api/regulations")).json()["corpus"]["chunks"] == 0


class TestSearchEndpoint:
    async def test_search_returns_the_working_and_calls_no_model(self, client):
        await ingest(client)
        response = await client.post("/api/rag/search", json={"query": "ما هي متطلبات الفاتورة الضريبية؟"})
        assert response.status_code == 200
        body = response.json()

        assert body["understanding"]["language"] == "ar"
        assert body["understanding"]["normalised_terms"]
        assert set(body["candidates_by_arm"]) >= {"exact", "lexical", "title", "dense"}
        assert body["fusion"]
        assert body["retrieved_provisions"][0]["article_number"] == 3
        assert body["context_preview"]
        assert body["retrieval_confidence"] in {"HIGH", "MEDIUM", "LOW", "NONE"}

    async def test_naming_an_article_returns_it_deterministically(self, client):
        await ingest(client)
        body = (await client.post("/api/rag/search", json={"query": "المادة الثانية"})).json()
        assert body["understanding"]["article_numbers"] == [2]
        assert body["retrieved_provisions"][0]["article_number"] == 2
        assert "exact" in body["retrieved_provisions"][0]["matched_by"]

    async def test_an_audit_period_restricts_which_text_is_searched(self, client):
        await ingest(client, effective_from="2024-01-01")
        body = (
            await client.post(
                "/api/rag/search",
                json={
                    "query": "الفواتير الضريبية",
                    "tax_period_start": "2019-01-01",
                    "tax_period_end": "2019-03-31",
                },
            )
        ).json()
        assert body["retrieved_provisions"] == []
        assert any("was in force" in note for note in body["notes"])

    async def test_every_returned_provision_carries_what_a_citation_needs(self, client):
        await ingest(client, effective_from="2024-01-01")
        body = (await client.post("/api/rag/search", json={"query": "المادة الأولى"})).json()
        provision = body["retrieved_provisions"][0]
        for field in ("citation_id", "document", "article", "pages", "version", "language"):
            assert provision[field], f"{field} is missing from a citation"
        assert provision["effective_from"] == "2024-01-01"

    async def test_an_answer_comes_back_with_the_evidence_it_could_have_used(self, client):
        """An answer nobody can check against its evidence is the thing this
        whole layer is arranged to avoid, so the query endpoint returns the
        retrieval and the exact text the model was given."""
        await ingest(client)
        body = (
            await client.post("/api/rag/query", json={"query": "ما هي متطلبات الفاتورة الضريبية؟"})
        ).json()
        assert body["retrieval"]["retrieved_provisions"]
        assert body["context_preview"]
        assert body["citations"] == []  # the offline model cites nothing
        assert body["answered"] is False

    async def test_the_configuration_is_visible(self, client):
        await ingest(client)
        body = (await client.get("/api/rag/config")).json()
        assert body["retrieval"]["top_k"]
        assert body["embedding_model"]
        assert body["corpus"]["articles"] == 3


class TestTheConversation:
    """Asking the corpus a question, and then a second one.

    The offline model answers nothing, which is what makes these worth having:
    the route has to come back with a readable thread, the version it searched
    and an honest "not answered" rather than falling over on the way. Whether
    the prose is any good needs a real model and is not testable here; whether
    the thread, the rewrite and the grading survive the trip is.
    """

    async def test_an_empty_corpus_says_that_rather_than_that_it_found_nothing(self, client):
        """Two sentences that look alike and send an auditor to different
        places: one means look elsewhere, the other means load an instrument."""
        body = (await client.post("/api/rag/chat", json={"question": "ما هي الفاتورة الضريبية؟"})).json()
        answer = body["messages"][-1]
        assert "No regulations are loaded" in answer["body"]
        assert answer["answered"] is False

    async def test_the_thread_comes_back_with_both_halves(self, client):
        await ingest(client)
        body = (await client.post("/api/rag/chat", json={"question": "ما هي متطلبات الفاتورة؟"})).json()
        assert [message["role"] for message in body["messages"]] == ["auditor", "platform"]
        assert body["messages"][0]["body"] == "ما هي متطلبات الفاتورة؟"

    async def test_the_answer_names_which_text_it_read(self, client):
        """With no audit period, "the regulations" means whichever version is in
        force - and the same question against two versions of one instrument can
        have two correct answers."""
        await ingest(client)
        body = (await client.post("/api/rag/chat", json={"question": "الفواتير الضريبية"})).json()
        versions = body["messages"][-1]["versions"]
        assert versions and versions[0]["document"] == "TEST_REG"

    async def test_the_retrieval_grading_is_carried_not_the_models_opinion(self, client):
        await ingest(client)
        body = (await client.post("/api/rag/chat", json={"question": "الفواتير الضريبية"})).json()
        answer = body["messages"][-1]
        assert answer["retrieval_confidence"] in {"HIGH", "MEDIUM", "LOW", "NONE"}
        assert answer["retrieval_basis"]

    async def test_the_passages_it_was_given_come_back_with_it(self, client):
        await ingest(client)
        body = (await client.post("/api/rag/chat", json={"question": "الفواتير الضريبية"})).json()
        assert body["context_preview"]

    async def test_the_thread_survives_a_reload(self, client):
        await ingest(client)
        await client.post("/api/rag/chat", json={"question": "الفواتير الضريبية"})
        body = (await client.get("/api/rag/chat")).json()
        assert len(body["messages"]) == 2
        assert body["documents_loaded"] == 1

    async def test_a_second_question_keeps_the_first_exchange(self, client):
        await ingest(client)
        await client.post("/api/rag/chat", json={"question": "الفواتير الضريبية"})
        body = (await client.post("/api/rag/chat", json={"question": "وماذا عن الاستثناءات؟"})).json()
        assert [message["role"] for message in body["messages"]] == [
            "auditor",
            "platform",
            "auditor",
            "platform",
        ]

    async def test_openers_are_offered_until_something_is_asked(self, client):
        await ingest(client)
        assert (await client.get("/api/rag/chat")).json()["suggestions"]
        await client.post("/api/rag/chat", json={"question": "الفواتير الضريبية"})
        assert (await client.get("/api/rag/chat")).json()["suggestions"] == []

    async def test_the_thread_can_be_emptied_without_touching_the_corpus(self, client):
        await ingest(client)
        await client.post("/api/rag/chat", json={"question": "الفواتير الضريبية"})
        assert (await client.delete("/api/rag/chat")).status_code == 204
        body = (await client.get("/api/rag/chat")).json()
        assert body["messages"] == []
        assert body["documents_loaded"] == 1

    async def test_an_empty_question_is_refused_by_the_route(self, client):
        assert (await client.post("/api/rag/chat", json={"question": ""})).status_code == 422

    async def test_the_answer_names_the_article_readably_not_only_by_identifier(self, client):
        """The one thing an auditor asks of a regulatory answer: which article.

        Checked through the search endpoint because the offline model cites
        nothing, so there is no `cited` list to read on the chat row - what this
        establishes is that the readable reference exists on the passage the
        model is shown, which is where the chat takes it from."""
        await ingest(client)
        body = (await client.post("/api/rag/search", json={"query": "متطلبات الفاتورة الضريبية"})).json()
        provision = body["retrieved_provisions"][0]
        assert "Article" in provision["reference"], provision["reference"]
        assert provision["citation_id"] != provision["reference"]

    async def test_and_the_model_is_shown_that_reference_with_every_passage(self, client):
        """It cannot name an article it was never given the name of."""
        await ingest(client)
        body = (await client.post("/api/rag/chat", json={"question": "متطلبات الفاتورة الضريبية"})).json()
        assert "Article" in body["context_preview"]

    async def test_a_turn_carries_a_place_for_the_readable_references(self, client):
        await ingest(client)
        body = (await client.post("/api/rag/chat", json={"question": "متطلبات الفاتورة"})).json()
        assert body["messages"][-1]["cited"] == []  # the offline model cites nothing
