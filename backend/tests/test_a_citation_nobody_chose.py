"""Which article founds a check, and the two ways of getting it wrong.

An auditor reported that many of the articles on screen were not the right
ones. They were not: a flag's regulatory basis was the top two hits of a vector
search over its topic words, written straight onto the finding. Nothing read
them against the flag, so a passage sharing vocabulary with a check was cited as
readily as the provision governing it - and two runs over identical evidence
could cite differently.

The codebase had already diagnosed exactly this. `app/domain/legal_basis.py`
records it, with the worked example: "a zero-rating evidence question was cited
against the rule on time of supply, because both mention exports". The fix was
applied to confirmed findings and the retrieval path was left running on the
flags, which is the half that reaches the screen.

So two kinds of test, and they fail for different reasons.

**The guard.** Retrieval decides what may be cited; something has to decide
whether any of it founds the check. A citation produced by a bare search has
skipped that step, and this fails the day somebody writes another one - which is
the regression that caused this, so it is the one worth locking.

**The coverage.** Every check on every surface either carries an article from a
source that can be named, or says it has none. Counted per surface, because a
number that moves is visible and a surface that quietly stops reporting is not.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from app.investigation import basis, basis_store, checks

APP = Path(__file__).resolve().parents[1] / "app"


class TestNoCitationComesFromSimilarityAlone:
    """Retrieval finds candidates. It does not choose the basis."""

    def test_the_tag_search_that_produced_them_is_gone(self):
        """`retrieve_for_tags` embedded a flag's topic words and returned the
        top two as its articles. Nothing may call it, and nothing may bring it
        back under another name."""
        source = (APP / "investigation" / "service.py").read_text(encoding="utf-8")
        assert "retrieve_for_tags" not in source
        assert "_citations(" not in source

    def test_enrichment_reaches_retrieval_only_through_the_judging_path(self):
        """A citation on a flag must have been read against that flag.

        The whole defect in one property: `retrieval.search` is for showing an
        auditor a passage, and a finding's basis goes through `basis.establish`,
        which retrieves and then asks whether what came back founds the check.
        """
        source = (APP / "investigation" / "service.py").read_text(encoding="utf-8")
        assert "retrieval.search" not in source
        assert "basis_service.ensure" in source

    def test_the_basis_module_judges_what_it_retrieved(self):
        """Retrieve, judge, cite only what survives - in that order, with
        nothing able to skip the middle."""
        source = (APP / "investigation" / "basis.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        establish = next(
            node
            for node in ast.walk(tree)
            if isinstance(node, ast.AsyncFunctionDef) and node.name == "establish"
        )
        called = {
            node.func.attr
            for node in ast.walk(establish)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
        }
        assert "search" in called, "it must retrieve"
        assert "complete_grounded" in called, "and something must read what came back"
        assert "validate_citations" in called, "and nothing invented may survive"

    def test_an_invented_citation_cannot_become_a_basis(self):
        """The model may only cite what it was given."""
        from app.rag.answering import validate_citations

        kept, rejected = validate_citations(["VAT_IR-33", "VAT_IR-99"], ("VAT_IR-33", "VAT_IR-45"))
        assert kept == ["VAT_IR-33"]
        assert rejected == ["VAT_IR-99"]

    def test_a_verdict_of_founds_with_no_surviving_citation_is_not_a_basis(self):
        """Downgraded rather than shown with the invented article removed and
        the verdict left standing, which reads as one the platform forgot to
        print."""
        found = basis.Basis(subject="X", verdict=basis.Verdict.FOUNDS, provisions=())
        assert found.established is False
        assert found.sentence() == basis.NOT_ESTABLISHED


class TestEveryCheckAnswersOneWayOrTheOther:
    def test_every_check_the_platform_declares_is_catalogued(self):
        """Read from the platform's own catalogue, not re-derived beside it.

        A second enumeration drifts, and a check missing from one of them is a
        check whose basis nobody can ask about. The first attempt at this
        counted 132 by walking four registries by hand and missed ninety-three -
        including PR-BLK-001, which is the rule the whole Article 50 screen
        rests on.
        """
        from app.rules.catalogue import every_check

        catalogued = {check.code for check in checks.catalogue()}
        for check in every_check():
            assert check.code in catalogued, f"{check.code} runs and has no basis to ask about"
        assert "PR-BLK-001" in catalogued

    def test_the_surfaces_add_up(self):
        counted = {surface: len(checks.by_surface(surface)) for surface in basis_store.SURFACES}
        assert sum(counted.values()) == len(checks.catalogue())
        assert all(count for count in counted.values()), counted

    def test_every_check_asks_a_question_about_a_requirement(self):
        """Not a bag of topic words. "input tax, non-deductible, blocked
        expenses" retrieves everything about input tax; a question about a
        requirement is what the pipeline's first stage is built to read."""
        for check in checks.catalogue():
            question = check.subject.question
            assert question.startswith("Which provision"), check.code
            assert len(check.asks) > 3, f"{check.code} asks nothing: {check.asks!r}"

    def test_a_check_with_no_declared_article_says_so(self):
        """The validation rules and the flags carry none, and each records that
        rather than leaving an empty column to be read as an oversight."""
        for surface in ("VALIDATION", "INVESTIGATION"):
            for check in checks.by_surface(surface):
                assert not check.has_declared_basis, check.code
                assert check.notes, f"{check.code} is silent about having no article"

    def test_the_schedule_is_carried_verbatim_and_its_blanks_with_it(self):
        """Five of the twenty-seven rules carry no article. That is the
        schedule's answer, and filling it in would be inventing one."""
        readings = checks.by_surface("READINGS")
        with_article = [c for c in readings if c.has_declared_basis]
        assert len(with_article) == 22
        assert len(readings) - len(with_article) == 5
        rule15 = checks.by_code("SCHEDULE-15")
        assert rule15.declared_numbers == (50,)
        assert "rule schedule" in rule15.declared_source.lower()

    def test_a_flag_is_never_founded_on_its_own_topic_words(self):
        """The trap in the catalogue this reads from.

        `CatalogueCheck.regulatory_tags` carries articles for a reconciliation
        and topic words for a flag - the same field, two meanings. A caller that
        read it as articles either way would report ZERO-VAT-TREATMENT as
        founded on "zero rated, exempt, export, evidence", which is the original
        defect wearing a different hat.
        """
        from app.rules.catalogue import every_check

        tagged = {c.code: c.regulatory_tags for c in every_check() if c.source == "investigation"}
        assert tagged, "no flags in the catalogue means this guard is testing nothing"
        for code, tags in tagged.items():
            check = checks.by_code(code)
            assert check is not None, code
            assert check.declared == (), f"{code} took its topic words {tags} as articles"

    def test_a_reconciliations_articles_do_survive(self):
        """The other half: reading the field carefully is not reading it never."""
        sales = checks.by_code("SALES")
        assert sales is not None and sales.declared_numbers == (14,)

    def test_a_declared_article_reads_the_same_whichever_way_it_was_written(self):
        """The schedule writes "Article 50" and the reconciliation catalogue
        writes "Art. 14". A comparison that treated those as different strings
        would report every reconciliation as disagreeing with itself."""
        assert checks.article_numbers(("Article 50",)) == (50,)
        assert checks.article_numbers(("Art. 14", "Art. 45")) == (14, 45)
        assert checks.article_numbers(("art 33",)) == (33,)
        assert checks.article_numbers(()) == ()

    def test_a_check_nobody_has_looked_at_is_not_a_check_with_no_basis(self):
        """The distinction the whole engine rests on, at this layer: nothing has
        been established, and nothing founds it, are different answers."""
        unlooked = basis_store.read(None, "PR-BLK-001")
        assert unlooked["established"] is False
        assert "has not been looked for" in unlooked["reason"]

        looked = basis.unestablished("PR-BLK-001", basis.Verdict.UNRELATED).as_dict()
        assert looked["established"] is False
        assert "read against this check" in looked["reason"]
        assert looked["reason"] != unlooked["reason"]

    def test_a_missing_corpus_is_not_a_check_without_a_basis(self):
        answer = basis.unestablished("X", basis.Verdict.NO_CORPUS).as_dict()
        assert "No regulatory corpus is loaded" in answer["reason"]
        assert "not about the check" in answer["reason"]


class TestTheMeasurementSet:
    """What makes the accuracy question answerable at all."""

    def test_the_checks_with_a_known_answer_become_benchmark_cases(self):
        from app.investigation import basis_eval

        cases = basis_eval.cases()
        # The figure moves whenever a check is added with a basis declared, and
        # it is pinned rather than derived so that a check losing its basis
        # silently - which would shrink the benchmark and raise the score -
        # fails here instead. 55 since the reverse-charge listing gained a
        # comparison of its own: it engages the deduction article its sibling
        # against the register already cites, which is the same subject read
        # off a different document. Its exempt neighbour added none and could
        # not - the corpus this platform reads covers no exempt supply, and an
        # article invented to fill the field would be scored as a right answer.
        assert len(cases) == len(checks.with_declared_basis()) == 55
        assert all(case.expected for case in cases), "a case with no expectation measures nothing"

    def test_a_rule_the_schedule_left_blank_is_excluded_not_scored_as_silence(self):
        """The benchmark reads an empty expectation as "the corpus should
        return nothing". A blank column does not say that - it says nobody
        recorded an article - and scoring those as abstentions would reward
        retrieval for finding nothing about rules that may well be founded."""
        from app.investigation import basis_eval

        scored = {case.id for case in basis_eval.cases()}
        assert "SCHEDULE-2" not in scored
        assert "SCHEDULE-15" in scored

    def test_the_cases_are_derived_so_they_cannot_drift(self):
        """A file of expected answers would go stale against the checks it
        claims to measure, silently."""
        from app.investigation import basis_eval

        by_id = {case.id: case for case in basis_eval.cases()}
        assert by_id["SCHEDULE-15"].expected == [("VAT_IR", 50)]
        assert by_id["SCHEDULE-22"].expected == [("VAT_IR", 14)]


class TestABasisBelongsToTheCheck:
    def test_two_periods_on_one_corpus_share_an_answer(self):
        """Which article founds a check does not depend on whose books are
        being audited, and establishing it per round is how two rounds came to
        cite differently."""
        assert basis_store.version_key(["b", "a"]) == basis_store.version_key(["a", "b"])

    def test_no_corpus_is_its_own_key(self):
        """A basis established with nothing loaded must not be read back as one
        established against the regulations."""
        assert basis_store.version_key([]) == "no-corpus"
        assert basis_store.version_key(["a"]) != "no-corpus"

    @pytest.mark.asyncio
    async def test_a_declared_article_is_never_re_derived(self, session):
        """Retrieval is measured against the schedule, not asked for a second
        opinion about it."""
        from app.investigation import basis_service

        # `llm` is None on purpose: a declared article must be answered without
        # anything being asked of a model, and passing one that would raise is
        # a weaker statement than passing one that cannot be called at all.
        found = await basis_service.ensure(session, None, ["SCHEDULE-15"])
        assert found["SCHEDULE-15"]["source"] == "DECLARED"
        assert found["SCHEDULE-15"]["articles"] == ["Article 50"]
        assert found["SCHEDULE-15"]["established"] is True

    @pytest.mark.asyncio
    async def test_a_code_the_platform_does_not_know_still_answers(self, session):
        """A screen asking about it otherwise shows nothing and says nothing."""
        from app.investigation import basis_service

        found = await basis_service.ensure(session, None, ["NOT-A-CHECK"])
        assert found["NOT-A-CHECK"]["established"] is False
        assert found["NOT-A-CHECK"]["sentence"] == basis.NOT_ESTABLISHED


class TestTheBasisReachesTheApi:
    """A basis nobody can see is a basis that changes nothing."""

    async def test_every_check_is_listed_with_what_founds_it(self, client):
        got = await client.get("/api/checks")
        assert got.status_code == 200, got.text
        body = got.json()
        assert body["total"] == len(checks.catalogue())
        assert len(body["checks"]) == body["total"]
        assert all(row["basis"]["sentence"] for row in body["checks"]), "a blank basis says nothing"

    async def test_a_surface_can_be_asked_for_on_its_own(self, client):
        got = await client.get("/api/checks", params={"surface": "VALIDATION"})
        body = got.json()
        assert body["total"] == len(checks.by_surface("VALIDATION"))
        assert {row["surface"] for row in body["checks"]} == {"VALIDATION"}

    async def test_a_surface_nobody_has_is_refused(self, client):
        got = await client.get("/api/checks", params={"surface": "ACCOUNTING"})
        assert got.status_code == 422

    async def test_the_declared_ones_come_back_declared(self, client):
        got = await client.get("/api/checks/SCHEDULE-15")
        body = got.json()
        assert body["basis"]["source"] == "DECLARED"
        assert body["basis"]["articles"] == ["Article 50"]
        assert body["basis"]["established"] is True

    async def test_the_rest_say_they_are_not_established(self, client):
        got = await client.get("/api/checks/PR-BLK-001")
        body = got.json()
        assert body["basis"]["established"] is False
        assert body["basis"]["sentence"] == basis.NOT_ESTABLISHED
        assert body["basis"]["source"] == "NOT_ESTABLISHED"

    async def test_listing_them_calls_no_model(self, client, monkeypatch):
        """Two hundred and fifty-two checks on a page load must not be two
        hundred and fifty-two model calls charged to whoever opened it first."""
        import app.llm.service as llm_service

        async def refuse(*args, **kwargs):  # pragma: no cover - must not run
            raise AssertionError("listing the checks reached a model")

        monkeypatch.setattr(llm_service.LLMService, "complete", refuse, raising=False)
        assert (await client.get("/api/checks")).status_code == 200

    async def test_a_check_nobody_has_is_a_404(self, client):
        assert (await client.get("/api/checks/NOT-A-CHECK")).status_code == 404


class TestTheAuditorsOwnAnswer:
    async def test_the_schedules_answer_is_not_overruled_from_a_screen(self, client):
        """A platform that let it be would hold two answers to a question the
        approved document already settles."""
        got = await client.post(
            "/api/checks/SCHEDULE-15/basis/override",
            json={"articles": ["Article 33"], "reason": "I think it is 33."},
        )
        assert got.status_code == 409
        assert "approved document" in got.json()["detail"]

    async def test_an_article_with_no_reason_is_refused(self, client):
        got = await client.post(
            "/api/checks/PR-BLK-001/basis/override",
            json={"articles": ["Article 50"], "reason": "  "},
        )
        assert got.status_code == 422
        assert "reason" in got.json()["detail"].lower()

    async def test_naming_no_article_is_refused(self, client):
        """Leaving it unestablished is a real answer, and it is not this."""
        got = await client.post(
            "/api/checks/PR-BLK-001/basis/override",
            json={"articles": [], "reason": "Nothing founds it."},
        )
        assert got.status_code == 422

    async def test_there_must_be_something_to_overrule(self, client):
        """An override is a judgement about what retrieval found, and on a
        check nothing has been established for there is no retrieval to judge."""
        got = await client.post(
            "/api/checks/PR-BLK-001/basis/override",
            json={"articles": ["Article 50"], "reason": "Article 50 restricts it."},
        )
        assert got.status_code == 409
        assert "Establish one first" in got.json()["detail"]

    async def test_an_override_outranks_retrieval_and_keeps_it(self, session):
        """Both stay on the row, so a reader can see that somebody disagreed
        and with what."""
        from app.investigation import basis_store

        key = basis_store.version_key(["v1"])
        retrieved = basis.Basis(
            subject="PR-BLK-001",
            verdict=basis.Verdict.FOUNDS,
            provisions=(
                basis.Provision(
                    citation_id="VAT_IR-33",
                    reference="Article 33",
                    document_title="Implementing Regulations",
                    document_code="VAT_IR",
                    extract="...",
                ),
            ),
        )
        await basis_store.remember(session, retrieved, surface="VALIDATION", key=key)
        row = await basis_store.override(
            session,
            "PR-BLK-001",
            key,
            articles=["Article 50"],
            reason="Article 33 is about exports. Article 50 is the restriction.",
            by="auditor@example.invalid",
        )
        shown = basis_store.read(row, "PR-BLK-001")
        assert shown["source"] == "AUDITOR"
        assert shown["articles"] == ["Article 50"]
        assert shown["retrieved"]["articles"] == ["Article 33"]
        assert shown["overridden_by"] == "auditor@example.invalid"
