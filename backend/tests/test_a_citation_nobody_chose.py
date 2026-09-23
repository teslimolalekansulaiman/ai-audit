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
    def test_every_surface_is_catalogued(self):
        """A surface nobody catalogued is a surface whose articles nobody can
        check, which is how this went unnoticed."""
        counted = {surface: len(checks.by_surface(surface)) for surface in basis_store.SURFACES}
        assert counted == {
            "VALIDATION": 63,
            "RECONCILIATION": 27,
            "INVESTIGATION": 15,
            "READINGS": 27,
        }, counted

    def test_every_check_asks_a_question_about_a_requirement(self):
        """Not a bag of topic words. "input tax, non-deductible, blocked
        expenses" retrieves everything about input tax; a question about a
        requirement is what the pipeline's first stage is built to read."""
        for check in checks.catalogue():
            question = check.subject.question
            assert question.startswith("Which provision"), check.code
            assert len(check.asks) > 3, f"{check.code} asks nothing: {check.asks!r}"

    def test_a_check_with_no_declared_article_says_so(self):
        """The 63 validation rules and the 15 flags carry none, and each one
        records that rather than leaving an empty column to be read as an
        oversight."""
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
        assert len(cases) == len(checks.with_declared_basis()) == 48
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
