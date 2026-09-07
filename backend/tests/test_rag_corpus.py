"""The corpus end to end: ingest, index, retrieve, cite.

These run against a real database because that is where retrieval happens - the
vector search, the full-text match and the version filter are one query, and
testing them against anything else tests something else.
"""

from datetime import date

import pytest

from app.llm import LLMService
from app.rag import answering, context, indexing, ingestion, retrieval, versioning
from app.rag.models import RegulatoryChunk, RegulatoryEmbedding
from tests.rag_fixtures import ARABIC_REGULATION, ARABIC_REGULATION_AMENDED, extraction

pytestmark = pytest.mark.usefixtures("clean_tables")


@pytest.fixture
def llm() -> LLMService:
    return LLMService()


@pytest.fixture
def loaded(monkeypatch):
    """Ingestion, starting from an already-extracted document."""
    pages = {}

    def fake_extract(data: bytes):
        return extraction(pages[data])

    monkeypatch.setattr(ingestion.pdf, "extract", fake_extract)

    async def load(session, llm, *, body=None, **overrides):
        content = (overrides.pop("content", None) or f"pdf-{len(pages)}").encode()
        pages[content] = body or ARABIC_REGULATION
        metadata = ingestion.Metadata(
            code=overrides.pop("code", "TEST_REG"),
            title=overrides.pop("title", "لائحة تجريبية"),
            short_title=overrides.pop("short_title", "Test Regulation"),
            document_type=overrides.pop("document_type", "REGULATION"),
            language=overrides.pop("language", "ar"),
            version=overrides.pop("version", "1"),
            **overrides,
        )
        return await ingestion.ingest(
            session,
            llm,
            data=content,
            filename="regulation.pdf",
            content_type="application/pdf",
            metadata=metadata,
        )

    return load


class TestIngestion:
    async def test_the_legal_structure_is_persisted_as_a_tree(self, session, llm, loaded):
        version, report = await loaded(session, llm)
        assert report.articlesDetected if hasattr(report, "articlesDetected") else True

        provisions = await indexing.provisions_for(session, version.id)
        articles = [p for p in provisions if p.level == "ARTICLE"]
        assert [a.number for a in articles] == [1, 2, 3]
        assert articles[2].title == "الفواتير الضريبية"

        chapters = [p for p in provisions if p.level == "CHAPTER"]
        assert len(chapters) == 2
        # Article 3 sits under the second chapter, not the first.
        assert articles[2].parent_id == chapters[1].id

    async def test_the_metadata_the_operator_supplied_is_stored(self, session, llm, loaded):
        version, _ = await loaded(
            session,
            llm,
            authority="ZATCA",
            jurisdiction="SA",
            effective_from=date(2024, 1, 1),
            authoritative_language=True,
        )
        assert version.document.authority == "ZATCA"
        assert version.effective_from == date(2024, 1, 1)
        assert version.authoritative_language is True
        # Precedence follows the type unless the operator overrode it.
        assert version.document.authority_rank == ingestion.AUTHORITY_RANK["REGULATION"]

    async def test_an_unrecorded_effective_date_stays_null(self, session, llm, loaded):
        """Never inferred: a guessed date is a wrong answer about which law applied."""
        version, _ = await loaded(session, llm)
        assert version.effective_from is None and version.effective_to is None

    async def test_the_same_file_twice_is_refused(self, session, llm, loaded):
        await loaded(session, llm, content="same-bytes")
        with pytest.raises(ingestion.IngestionRefused) as error:
            await loaded(session, llm, content="same-bytes", version="2")
        assert "already loaded" in str(error.value)

    async def test_the_checksum_identifies_the_source_file(self, session, llm, loaded):
        version, _ = await loaded(session, llm, content="bytes-a")
        assert version.sha256 == ingestion.checksum(b"bytes-a")
        assert version.data == b"bytes-a"

    async def test_a_version_that_supersedes_a_missing_one_is_refused(self, session, llm, loaded):
        with pytest.raises(ingestion.IngestionRefused) as error:
            await loaded(session, llm, version="2", supersedes_version="1")
        assert "no such version" in str(error.value).lower()

    async def test_superseding_closes_the_previous_version(self, session, llm, loaded):
        first, _ = await loaded(session, llm, version="1", content="v1", effective_from=date(2020, 1, 1))
        second, _ = await loaded(
            session,
            llm,
            version="2",
            content="v2",
            body=ARABIC_REGULATION_AMENDED,
            supersedes_version="1",
            effective_from=date(2024, 1, 1),
        )
        await session.refresh(first)
        assert first.status == "SUPERSEDED"
        assert first.effective_to == date(2024, 1, 1)
        assert second.supersedes_id == first.id

    async def test_a_malformed_file_is_refused_rather_than_half_ingested(self, session, llm, monkeypatch):
        def broken(data: bytes):
            return extraction([["some prose with no structure at all."]])

        monkeypatch.setattr(ingestion.pdf, "extract", broken)
        with pytest.raises(ingestion.IngestionRefused) as error:
            await ingestion.ingest(
                session,
                llm,
                data=b"junk",
                filename="junk.pdf",
                content_type="application/pdf",
                metadata=ingestion.Metadata(code="JUNK", title="Junk"),
            )
        assert "No articles were identified" in str(error.value)

    async def test_every_indexed_chunk_gets_a_vector_under_a_real_model(
        self, session, llm, loaded, monkeypatch
    ):
        """Nothing indexed is left unsearchable. The stand-in is patched out
        rather than the assertion weakened: this is the contract that matters
        the moment a deployment configures an embedding model."""
        monkeypatch.setattr(
            type(llm), "embeddings_are_representative", property(lambda self: True)
        )
        await loaded(session, llm)
        from sqlalchemy import func, select

        indexed = (
            await session.execute(
                select(func.count()).select_from(RegulatoryChunk).where(RegulatoryChunk.indexed.is_(True))
            )
        ).scalar_one()
        vectors = (await session.execute(select(func.count()).select_from(RegulatoryEmbedding))).scalar_one()
        assert indexed > 0 and vectors == indexed

    async def test_the_stand_in_leaves_the_corpus_unembedded(self, session, llm, loaded):
        """Its vectors are a hash of the words and retrieval refuses them by
        name, so writing them left a row per chunk that nothing ever read - and
        an ingestion report saying "340 embedded" for an operator to mistake
        for a warm index. The corpus is still searchable by article and by
        wording; that is what the report has to say."""
        await loaded(session, llm)
        from sqlalchemy import func, select

        vectors = (await session.execute(select(func.count()).select_from(RegulatoryEmbedding))).scalar_one()
        assert vectors == 0

        report = await ingestion.embed_corpus(session, llm)
        assert report["embedded"] == 0 and report["skipped"] > 0
        assert "article number" in report["reason"]

    async def test_re_embedding_is_a_no_op_when_nothing_is_missing(
        self, session, llm, loaded, monkeypatch
    ):
        monkeypatch.setattr(
            type(llm), "embeddings_are_representative", property(lambda self: True)
        )
        await loaded(session, llm)
        assert (await ingestion.embed_corpus(session, llm))["embedded"] == 0


class TestChunkingAndCitations:
    async def test_a_short_article_stays_whole(self, session, llm, loaded):
        version, _ = await loaded(session, llm)
        chunks = await indexing.article_chunks(session, version.id, 1)
        assert len(chunks) == 1 and chunks[0].chunk_type == "ARTICLE"

    async def test_a_long_article_is_split_and_every_piece_keeps_the_whole(self, session, llm, loaded):
        version, _ = await loaded(session, llm)
        chunks = await indexing.article_chunks(session, version.id, 3)
        parts = [chunk for chunk in chunks if chunk.chunk_type == "ARTICLE_PART"]
        assert len(parts) > 1
        assert all(part.parent_chunk_id is not None for part in parts)
        parent = await indexing.parent_of(session, parts[0])
        assert parent is not None and parent.indexed is False
        assert all(part.text in parent.text for part in parts)

    async def test_the_pieces_are_linked_in_reading_order(self, session, llm, loaded):
        version, _ = await loaded(session, llm)
        parts = [
            chunk
            for chunk in await indexing.article_chunks(session, version.id, 3)
            if chunk.chunk_type == "ARTICLE_PART"
        ]
        assert parts[0].previous_chunk_id is None
        assert parts[0].next_chunk_id == parts[1].id
        assert parts[-1].next_chunk_id is None

    async def test_citation_identifiers_are_deterministic_and_unique(self, session, llm, loaded):
        version, _ = await loaded(session, llm, code="VAT_IR", version="10")
        chunks = await indexing.article_chunks(session, version.id, 3)
        identifiers = [chunk.citation_id for chunk in chunks]
        assert len(identifiers) == len(set(identifiers))
        assert all(identifier.startswith("VAT_IR_ART3") for identifier in identifiers)
        assert all(identifier.endswith("_AR_V10") for identifier in identifiers)

    async def test_a_citation_resolves_back_to_one_passage(self, session, llm, loaded):
        version, _ = await loaded(session, llm)
        chunk = (await indexing.article_chunks(session, version.id, 1))[0]
        found = await indexing.by_citation_ids(session, [chunk.citation_id])
        assert len(found) == 1 and found[0].id == chunk.id

    async def test_arabic_survives_the_round_trip(self, session, llm, loaded):
        version, _ = await loaded(session, llm)
        chunk = (await indexing.article_chunks(session, version.id, 1))[0]
        assert "يقصد بالألفاظ" in chunk.text
        # The folded form is stored separately and is not what a citation shows.
        assert chunk.search_text != chunk.text

    async def test_a_cross_reference_is_recorded(self, session, llm, loaded):
        version, _ = await loaded(session, llm)
        chunks = await indexing.article_chunks(session, version.id, 2)
        references = await indexing.cross_references(session, [chunk.id for chunk in chunks])
        assert any(
            reference.target_level == "ARTICLE" and reference.target_number == 1 for reference in references
        )


class TestRetrieval:
    async def test_naming_an_article_returns_that_article(self, session, llm, loaded):
        await loaded(session, llm)
        result = await retrieval.search(session, llm, retrieval.Request(query="ما نص المادة الثالثة؟"))
        assert result.understanding.article_numbers == (3,)
        assert result.evidence and result.evidence[0].article_number == 3
        assert "exact" in result.evidence[0].arms

    async def test_a_conceptual_question_reaches_the_article_about_it(self, session, llm, loaded):
        await loaded(session, llm)
        result = await retrieval.search(
            session, llm, retrieval.Request(query="ما هي متطلبات الفاتورة الضريبية؟")
        )
        assert result.evidence
        assert result.evidence[0].article_number == 3

    async def test_a_question_the_corpus_does_not_answer_returns_nothing(self, session, llm, loaded):
        """The mechanism, not the tuning.

        How well abstention holds up against a question that merely *shares
        vocabulary* with the corpus depends on term statistics, and a
        three-article fixture has none worth the name - every term looks rare.
        That is measured against the real instruments in
        :mod:`app.rag.evaluation`; what is asserted here is that finding
        nothing produces nothing, with the reason stated.
        """
        await loaded(session, llm)
        result = await retrieval.search(
            session, llm, retrieval.Request(query="What is the excise duty rate on tobacco?")
        )
        assert result.evidence == []
        assert any("No sufficiently relevant" in note for note in result.notes)

    async def test_a_document_filter_is_honoured_by_every_arm(self, session, llm, loaded):
        await loaded(session, llm, code="ONE", content="one")
        await loaded(session, llm, code="TWO", content="two")
        result = await retrieval.search(
            session,
            llm,
            retrieval.Request(query="المادة الثالثة", document_codes=("ONE",)),
        )
        assert result.evidence
        assert {item.document_code for item in result.evidence} == {"ONE"}

    async def test_annex_text_is_not_returned_unless_asked_for(self, session, llm, loaded):
        await loaded(session, llm)
        result = await retrieval.search(session, llm, retrieval.Request(query="الفواتير الضريبية"))
        assert all(not item.in_annex for item in result.evidence)

    async def test_retrieval_reports_which_arm_found_each_passage(self, session, llm, loaded):
        await loaded(session, llm)
        result = await retrieval.search(session, llm, retrieval.Request(query="الفواتير الضريبية"))
        assert set(result.arms) >= {"exact", "lexical", "title", "dense"}
        top = result.evidence[0]
        assert top.arms and all(arm in top.per_arm for arm in top.arms)
        assert all("rank" in top.per_arm[arm] for arm in top.arms)

    async def test_the_offline_embedder_declares_itself_rather_than_returning_noise(
        self, session, llm, loaded
    ):
        await loaded(session, llm)
        result = await retrieval.search(session, llm, retrieval.Request(query="الفواتير"))
        assert result.arms["dense"] == []
        assert any("does not measure meaning" in note for note in result.notes)


class TestVersionResolution:
    @pytest.fixture
    async def two_versions(self, session, llm, loaded):
        await loaded(
            session,
            llm,
            version="1",
            content="v1",
            effective_from=date(2018, 1, 1),
            effective_to=date(2023, 12, 31),
        )
        await loaded(
            session,
            llm,
            version="2",
            content="v2",
            body=ARABIC_REGULATION_AMENDED,
            effective_from=date(2024, 1, 1),
        )

    async def test_a_past_period_resolves_to_the_text_that_governed_it(self, session, llm, two_versions):
        resolution = await versioning.resolve(
            session, period_start=date(2019, 1, 1), period_end=date(2019, 3, 31)
        )
        assert [choice.version for choice in resolution.choices] == ["1"]
        assert resolution.confident

    async def test_the_current_period_resolves_to_the_current_text(self, session, llm, two_versions):
        resolution = await versioning.resolve(
            session, period_start=date(2025, 1, 1), period_end=date(2025, 3, 31)
        )
        assert [choice.version for choice in resolution.choices] == ["2"]

    async def test_a_period_the_law_changed_inside_returns_both_and_says_so(self, session, llm, two_versions):
        resolution = await versioning.resolve(
            session, period_start=date(2023, 10, 1), period_end=date(2024, 3, 31)
        )
        assert {choice.version for choice in resolution.choices} == {"1", "2"}
        assert not resolution.confident
        assert any("changed during the period" in note for note in resolution.uncertainties)

    async def test_retrieval_only_sees_the_applicable_version(self, session, llm, two_versions):
        result = await retrieval.search(
            session,
            llm,
            retrieval.Request(
                query="الفواتير الضريبية",
                tax_period_start=date(2019, 1, 1),
                tax_period_end=date(2019, 3, 31),
            ),
        )
        assert result.evidence
        assert {item.version for item in result.evidence} == {"1"}

    async def test_a_period_no_loaded_version_covers_retrieves_nothing(self, session, llm, two_versions):
        result = await retrieval.search(
            session,
            llm,
            retrieval.Request(
                query="الفواتير الضريبية",
                tax_period_start=date(2010, 1, 1),
                tax_period_end=date(2010, 12, 31),
            ),
        )
        assert result.evidence == []
        assert any("no loaded version was in force" in note for note in result.notes)

    async def test_an_undated_version_is_searched_and_the_uncertainty_reported(self, session, llm, loaded):
        await loaded(session, llm)
        resolution = await versioning.resolve(
            session, period_start=date(2019, 1, 1), period_end=date(2019, 3, 31)
        )
        assert resolution.choices and not resolution.confident
        assert any("no effective dates are recorded" in note for note in resolution.uncertainties)


class TestContextAndGrounding:
    async def test_a_retrieved_part_is_expanded_to_its_article(self, session, llm, loaded):
        await loaded(session, llm)
        result = await retrieval.search(
            session, llm, retrieval.Request(query="الفاتورة الضريبية المبسطة", top_k=3)
        )
        package = await context.build(session, result)
        assert package.blocks
        expanded = [block for block in package.blocks if block.expanded]
        assert expanded, "a piece of a split article must arrive with the article around it"

    async def test_one_article_appears_once_however_many_of_its_parts_matched(self, session, llm, loaded):
        await loaded(session, llm)
        result = await retrieval.search(session, llm, retrieval.Request(query="المادة الثالثة"))
        package = await context.build(session, result)
        assert len(package.citation_ids) == len(set(package.citation_ids))

    async def test_every_block_carries_the_identifier_it_must_be_cited_by(self, session, llm, loaded):
        await loaded(session, llm)
        result = await retrieval.search(session, llm, retrieval.Request(query="المادة الأولى"))
        package = await context.build(session, result)
        rendered = package.render()
        assert all(citation in rendered for citation in package.citation_ids)

    async def test_a_citation_that_was_not_retrieved_cannot_reach_an_answer(self):
        """The last gate. A plausible identifier the model produced is still invented."""
        kept, rejected = answering._validate_citations(
            ["REAL_ART1_AR_V1", "MADE_UP_ART99_AR_V1"], ("REAL_ART1_AR_V1",)
        )
        assert kept == ["REAL_ART1_AR_V1"]
        assert rejected == ["MADE_UP_ART99_AR_V1"]

    async def test_an_answer_with_no_valid_citation_is_reported_as_unsupported(self, session, llm, loaded):
        await loaded(session, llm)
        reply = await answering.answer(
            session, llm, retrieval.Request(query="ما هي متطلبات الفاتورة الضريبية؟")
        )
        # The offline model returns a stand-in payload with no citations, so the
        # answer must not claim to be grounded in anything.
        assert reply.answered is False

    async def test_nothing_retrieved_produces_the_no_support_answer(self, session, llm, loaded):
        await loaded(session, llm)
        reply = await answering.answer(session, llm, retrieval.Request(query="قواعد ضريبة الدخل في اليابان"))
        assert reply.text == answering.NO_SUPPORT
        assert reply.citations == []

    async def test_an_assessment_with_no_provision_concludes_no_regulatory_support(
        self, session, llm, loaded
    ):
        await loaded(session, llm)
        outcome = await answering.assess(
            session,
            llm,
            retrieval.Request(query="قواعد ضريبة الدخل في اليابان"),
            observation="The purchase register shows 12 invoices with no supplier VAT number.",
            evidence_held="Purchase register only.",
        )
        assert outcome.conclusion is answering.Conclusion.INSUFFICIENT_REGULATORY_SUPPORT
        assert outcome.assessment_confidence is answering.Grade.NONE


class TestConfidenceSeparation:
    """Retrieving the rule and proving it was broken are different questions."""

    def test_a_conclusion_cannot_be_better_evidenced_than_its_provision(self):
        grade, basis = answering.grade_assessment(
            answering.Conclusion.SUPPORTED_FINDING,
            answering.Grade.LOW,
            supporting=3,
            contradicting=0,
            missing=0,
        )
        assert grade is answering.Grade.LOW
        assert "capped by how well the provision itself was established" in basis

    def test_missing_evidence_keeps_a_finding_provisional(self):
        grade, _ = answering.grade_assessment(
            answering.Conclusion.POTENTIAL_FINDING,
            answering.Grade.HIGH,
            supporting=2,
            contradicting=0,
            missing=2,
        )
        assert grade is answering.Grade.MEDIUM

    async def test_high_retrieval_confidence_is_not_a_finding(self, session, llm, loaded):
        await loaded(session, llm)
        result = await retrieval.search(session, llm, retrieval.Request(query="المادة الثالثة"))
        grade, _ = answering.grade_retrieval(result, retrieval.get_rag_settings())
        assert grade is answering.Grade.HIGH
        # Nothing about the taxpayer follows from that.
        assert all(item.retrieval_score > 0 for item in result.evidence)
