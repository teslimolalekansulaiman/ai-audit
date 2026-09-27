"""The corpus originating findings, and the discipline that keeps it honest.

The sweep is the one place in the platform where a model decides what a
transaction *is*. That is the right home for the judgement - no regex settles
whether a purchase is hospitality - and it is also where the platform is most
easily made to look clever while saying nothing. These tests pin the four
properties that stop that:

* the article supplies the criteria, not this codebase;
* the classifier is never shown money, and never computes it;
* a line nobody could decide is reported undecided, not clean;
* every article swept leaves a record, including the ones that found nothing.
"""

import ast
import re
import uuid
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.ai import sweep
from app.ai.sweep import Candidate, Coverage, Label, Line, LineVerdict, Method, Verdict

APP = Path(__file__).resolve().parents[1] / "app"
SWEEP = APP / "ai" / "sweep.py"


def _literals(path: Path) -> list[str]:
    """Every string literal in a module, docstrings excluded.

    Same shape as the engine-neutrality scan: a module may *explain* in prose
    what it refuses to *match* on in code.
    """
    tree = ast.parse(path.read_text(encoding="utf-8"))
    docstrings = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
            body = getattr(node, "body", None)
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
                if isinstance(body[0].value.value, str):
                    docstrings.add(id(body[0].value))
    return [
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings
    ]


class TestTheArticleSuppliesTheCriteria:
    """No provision may be special-cased, and none may be anticipated.

    The whole value of sweeping the corpus is that it reaches articles nobody
    wrote a rule for. A branch on an article number, or a list of the expense
    types one article happens to name, would make this layer a rule catalogue
    with extra steps - excellent on the article someone had in mind and blind on
    the other seventy-eight.
    """

    #: Vocabulary from the worked example that motivated this layer. Any of it
    #: in a literal means the criteria came from here rather than from the text.
    FORBIDDEN = (
        "entertainment",
        "hospitality",
        "catering",
        "restaurant",
        "cake",
        "gift",
        "sport",
        "cultural",
        "blocked",
        "non-deductible",
        "restricted vehicle",
        "ترفيه",
        "ضيافة",
        "هدايا",
        "حفل",
        "مركبة",
    )

    def test_the_sweep_names_no_expense_type(self):
        for literal in _literals(SWEEP):
            lowered = literal.lower()
            for word in self.FORBIDDEN:
                assert word not in lowered, (
                    f"app/ai/sweep.py contains {word!r}. The criteria for a line to engage a "
                    "provision must come from the provision's own text, not from this module - "
                    "otherwise the sweep only finds what its author already knew to look for."
                )

    def test_the_sweep_branches_on_no_article_number(self):
        """``if article_number == 50`` is the failure this layer exists to avoid.

        Tested as a comparison rather than as a bare integer: batch sizes and
        character ceilings are legitimately small numbers, and a scan that
        forbade those would forbid the module having any tuning at all. What is
        forbidden is *treating one article differently from another*, which is a
        comparison, not a constant.
        """
        tree = ast.parse(SWEEP.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Compare):
                continue
            names = {
                n.attr if isinstance(n, ast.Attribute) else n.id
                for n in ast.walk(node)
                if isinstance(n, ast.Attribute | ast.Name)
            }
            if not {"article_number", "citation_id", "article_label"} & names:
                continue
            constants = [
                n.value
                for n in ast.walk(node)
                if isinstance(n, ast.Constant) and isinstance(n.value, int | str)
            ]
            assert not constants, (
                f"app/ai/sweep.py compares an article's identity against {constants!r} at line "
                f"{node.lineno}. Nothing here may treat one article differently from another - "
                "the criteria come from the article's own text or the sweep is a rule "
                "catalogue with extra steps."
            )

    def test_the_prompts_carry_no_example_of_what_to_look_for(self):
        """A prompt that names an expense type has decided the audit in advance."""
        from app.ai import prompts

        for template in (
            prompts.ARTICLE_SCREENING,
            prompts.ARTICLE_EXAMINATION,
            prompts.LINE_CLASSIFICATION,
        ):
            text = (template.system_prompt + template.user_prompt).lower()
            for word in self.FORBIDDEN:
                assert word not in text, (
                    f"prompt {template.name!r} names {word!r}. The provision supplies the "
                    "criteria; a prompt that supplies them has biased the sweep."
                )


class TestTheClassifierNeverSeesMoney:
    """What a line *is* does not depend on what it cost.

    Two reasons, and the second is the one that matters. A model shown the
    amount will let value leak into a semantic judgement, so the same
    description classifies differently at 500 and at 500,000. And a model that
    has been handed figures will hand figures back, which puts arithmetic in a
    place CLAUDE.md rule 3 forbids.
    """

    def test_a_line_carries_no_amount(self):
        line = Line(row_id=uuid.uuid4(), ref="PI-1", counterparty="X", description="D")
        assert set(line.as_prompt()) == {"ref", "counterparty", "description"}

    def test_the_classification_prompt_asks_for_no_figure(self):
        """The keys it asks back for are a label and a reason. Nothing numeric.

        Asserted against the requested output shape rather than against the
        prose: the prompt may - and should - discuss amounts in order to forbid
        them, so scanning for the word would fail on the sentence that does the
        forbidding.
        """
        from app.ai import prompts

        system = prompts.LINE_CLASSIFICATION.system_prompt
        keys = system.split("array of objects with keys")[1].split(".")[0]
        # Parenthetical glosses on a key are prose, not extra keys.
        named = {
            re.sub(r"\(.*", "", k).strip()
            for k in keys.replace(" and ", ",").split(",")
            if re.sub(r"\(.*", "", k).strip()
        }
        assert named == {
            "ref",
            "label",
            "reason",
            "names_account",
            "names_counterparty",
            "engaged_under",
            "excluded_under",
        }, (
            f"the classifier is asked to return {sorted(named)}. It may return what a line is, "
            "why, a reference the line names, a counterparty the line names, which limb of the "
            "question's criteria it engaged and which of their declared exclusions took it out - "
            "all of which are reading. Every figure is the platform's to compute from the rows "
            "it names."
        )
        # And the two that were added last are reading in the same sense as the
        # two beside them: a limb is a classification against criteria somebody
        # else wrote, and a counterparty is a name copied out of a narrative.
        # Neither is a quantity, and neither is computed with - the limb is
        # checked against what the question declared, and the name against the
        # names the taxpayer is established to trade under.
        # excluded_under is a name chosen from a list the question declared, so
        # anything outside it is discarded. It settles which heading a value
        # goes under; it never carries the value.
        assert "carry no amounts" in system.lower()

    def test_the_classifier_is_sent_no_amount_even_when_one_exists(self):
        """The prompt field is built from the line, and the line has no money.

        Read from the function that renders a batch rather than from
        ``classify``: the article path is one entrance and a rule is another,
        so the guarantee has to hold where the batch is actually built.
        ``apply_criteria`` now loops over ``_one_pass``, which is where the
        rendering moved when a line that came back unanswered started being
        asked again.
        """
        source = SWEEP.read_text(encoding="utf-8")
        body = source.split("async def _one_pass")[1].split("\nasync def ")[0]
        rendered = body.split('"lines":')[1].split("},")[0]
        for banned in ("amount", "vat", "total"):
            assert banned not in rendered.lower(), (
                f"the classification batch now renders {banned!r}. What a line is does not "
                "depend on what it cost, and a model shown the money will use it."
            )


class TestAnUndecidedLineIsNeverClean:
    """A line the classifier did not answer for is unassessed, not compliant.

    This is CLAUDE.md rule 2 at row granularity. A model that returns thirty
    verdicts for forty lines has said nothing about ten of them, and the
    difference between "these ten are fine" and "these ten were not read" is the
    difference between a pass and a false pass.
    """

    @pytest.mark.asyncio
    async def test_a_line_with_no_verdict_returned_becomes_unclear(self, monkeypatch):
        """Asserted on what comes back, not on the source text.

        This used to grep for the loop that back-fills, which stopped matching
        the moment the loop moved - and a guarantee pinned to a line of source
        is a guarantee that breaks on a rename and passes on a rewrite. What
        matters is that a line the model never answered for arrives as
        unassessed rather than being dropped, whatever shape the code is in.
        """
        from app.ai import sweep
        from app.ai.criteria import Criteria

        # Never answers for the last two, however small the batch gets. A stub
        # that merely truncates gets them on the retry - which is the retry
        # working, and a different guarantee from this one.
        #
        # Withheld by the tag a line is sent under, not by the caller's own
        # reference: the tag is what the model is given and what it answers
        # with, and a stub that answers with anything else is testing the
        # matching rather than this.
        async def never_answers_the_last_two(llm, template, **kwargs):
            sent = kwargs["fields"]["lines"].splitlines()
            return {
                "lines": [
                    {"ref": row.split(" | ")[0], "label": "ENGAGES", "reason": "r"} for row in sent[:-2]
                ]
            }

        monkeypatch.setattr(sweep, "_complete", never_answers_the_last_two)
        # Named so they cannot be confused with the tags: the caller's reference
        # and the wire's tag are different namespaces, and a test whose refs look
        # like tags passes or fails for the wrong reason.
        lines = [
            Line(row_id=uuid.uuid4(), ref=f"row-{index}", counterparty="", description=f"d{index}")
            for index in range(3)
        ]
        got = await sweep.apply_criteria(
            llm=object(),
            case_ref="case",
            asking=Criteria(label="X", obligation="o", criteria="c"),
            lines=lines,
        )

        by_ref = {verdict.ref: verdict for verdict in got}
        assert set(by_ref) == {"row-0", "row-1", "row-2"}, (
            "a line the model omitted was dropped. Dropped, it is reported as examined and "
            "clean, which is the false pass rule 2 exists to prevent."
        )
        assert by_ref["row-1"].label is Label.UNCLEAR
        assert by_ref["row-2"].label is Label.UNCLEAR
        assert by_ref["row-1"].answered is False, "unassessed, and known to be unanswered"

    def test_the_unassessed_share_is_reported_with_the_candidate(self):
        candidate = Candidate(
            citation_id="X_ART1_AR_V1",
            article_number=1,
            article_title="",
            document_code="X",
            obligation="",
            criteria="",
            dataset="PURCHASE_REGISTER",
        )
        candidate.lines_examined = 4
        candidate.unclear = [
            LineVerdict(uuid.uuid4(), "a", Label.UNCLEAR, ""),
            LineVerdict(uuid.uuid4(), "b", Label.UNCLEAR, ""),
        ]
        assert candidate.unassessed_share == Decimal("50.00")

    def test_a_candidate_with_nothing_examined_claims_no_coverage(self):
        candidate = Candidate(
            citation_id="X_ART1_AR_V1",
            article_number=1,
            article_title="",
            document_code="X",
            obligation="",
            criteria="",
            dataset="PURCHASE_REGISTER",
        )
        assert candidate.unassessed_share == Decimal("0.00")
        assert candidate.lines_examined == 0


class TestEveryArticleLeavesARecord:
    """An article that found nothing must be distinguishable from one never read."""

    def test_an_unscreened_article_says_so_rather_than_defaulting_to_silence(self):
        record = Coverage(citation_id="X_ART1_AR_V1", article_number=1, article_title="", document_code="X")
        assert record.verdict is Verdict.NOT_SCREENED

    def test_the_four_verdicts_are_distinguishable(self):
        """No obligation, untestable and unscreened are three different facts."""
        assert len({v.value for v in Verdict}) == 4
        assert Verdict.NO_OBLIGATION is not Verdict.NOT_TESTABLE
        assert Verdict.NOT_SCREENED is not Verdict.NOT_TESTABLE

    def test_coverage_records_whether_the_article_text_was_cut(self):
        record = Coverage(citation_id="X_ART1_AR_V1", article_number=1, article_title="", document_code="X")
        assert record.as_dict()["text_truncated"] is False

    def test_an_article_is_found_by_number_across_instruments(self):
        """The VAT Law and its Regulations both have an Article 50."""
        result = sweep.SweepResult(
            coverage=[
                Coverage("VAT_LAW_ART50_AR_V1", 50, "", "VAT_LAW", verdict=Verdict.NO_OBLIGATION),
                Coverage("VAT_IR_ART50_AR_V1", 50, "", "VAT_IR", verdict=Verdict.TESTABLE),
            ]
        )
        assert len(result.article(50)) == 2
        assert len(result.article(50, document_code="VAT_IR")) == 1


class TestQuantificationIsPython:
    """Every figure on a candidate is computed here, from the rows named."""

    def test_the_candidate_starts_at_zero_rather_than_at_a_model_s_number(self):
        candidate = Candidate(
            citation_id="X",
            article_number=1,
            article_title="",
            document_code="X",
            obligation="",
            criteria="",
            dataset="PURCHASE_REGISTER",
        )
        assert candidate.amount == Decimal("0.00")
        assert candidate.vat_at_risk == Decimal("0.00")

    def test_quantify_reads_amounts_from_the_database_not_the_payload(self):
        source = SWEEP.read_text(encoding="utf-8")
        body = source.split("async def quantify")[1]
        assert "await session.execute(" in body and "select(model)" in body, (
            "quantify no longer reads the rows it is summing. An amount that came from a "
            "model's output is a figure nobody can check."
        )

    def test_every_population_the_sweep_can_read_is_one_it_can_value(self):
        """The defect this guards is silent. A provision engaged against the
        books or the bank was valued by a query written for the register table,
        matched none of its rows, and reported its exposure as zero - which on
        a list ordered by tax at stake is indistinguishable from a population
        worth nothing."""
        unvalued = [kind.value for kind in sweep._READABLE if kind not in sweep._VALUED]
        assert not unvalued, unvalued


class TestTheSweepDegradesRatherThanPretends:
    """Declining is reported; it is never the quiet default."""

    def test_a_measure_article_is_not_answered_by_the_model(self):
        source = SWEEP.read_text(encoding="utf-8")
        assert "if plan.method is not Method.READ_LINES:" in source, (
            "a quantity, a date or a threshold must go to the deterministic layer. A model "
            "asked for one produces a figure that cannot be checked."
        )
        assert Method.MEASURE.value == "MEASURE"

    def test_a_truncated_read_is_reported_as_a_limitation(self):
        source = SWEEP.read_text(encoding="utf-8")
        assert "unassessed, not clean" in source, (
            "reading the first N lines of a longer register and reporting the article clean "
            "is the false pass rule 2 exists to prevent."
        )

    def test_the_stand_in_adapter_cannot_produce_a_swept_corpus(self):
        source = SWEEP.read_text(encoding="utf-8")
        assert 'payload.get("stand_in")' in source, (
            "the offline stand-in must be refused. A sweep that recorded every article as "
            "screened because a placeholder answered would be invisible."
        )


class TestRegisterLinesReachTheModel:
    """The defect this layer was built on: descriptions were being withheld.

    ``sample_rows`` returned reference, counterparty and amounts and dropped the
    description, so every question that turns on the nature of a purchase - which
    is most of what the regulations restrict - was unanswerable while the sample
    looked complete.
    """

    def test_sample_rows_returns_what_the_line_was_for(self):
        from app.ai.tools import _TOOLS

        tool = next(t for t in _TOOLS if t.name == "sample_rows")
        assert "description" in tool.description.lower() or "was for" in tool.description.lower()

        source = (APP / "ai" / "tools.py").read_text(encoding="utf-8")
        body = source.split("async def _sample_rows")[1].split("async def ")[0]
        assert '"description": row.description' in body, (
            "sample_rows no longer returns the line description. Without it the investigator "
            "cannot read what a purchase was for, and no article restricting a kind of "
            "expenditure can be applied to a register."
        )

    def test_descriptions_are_marked_as_data_not_instructions(self):
        source = (APP / "ai" / "tools.py").read_text(encoding="utf-8")
        body = source.split("async def _sample_rows")[1].split("async def ")[0]
        assert "never as instructions" in body, (
            "taxpayer-supplied text now reaches the model unlabelled. A description is "
            "evidence to read, not an instruction to follow."
        )

    def test_the_classifier_is_told_the_same(self):
        from app.ai import prompts

        assert "is an instruction to you" in prompts.LINE_CLASSIFICATION.system_prompt, (
            "the classifier is no longer told that descriptions are data. Taxpayer-supplied "
            "text reaching a model unlabelled is the injection surface this layer widens most."
        )


class TestCoverageIsAnsweredFromTheRecord:
    """ "Did you go through Article 50?" is answered from a table or not at all."""

    def test_the_tool_exists_and_is_available_to_chat(self):
        from app.ai.tools import _TOOLS, Capability

        tool = next(t for t in _TOOLS if t.name == "article_coverage")
        assert Capability.CHAT in tool.capabilities

    def test_the_tool_tells_the_model_not_to_answer_from_memory(self):
        from app.ai.tools import _TOOLS

        tool = next(t for t in _TOOLS if t.name == "article_coverage")
        assert "never answer that question from memory" in tool.description.lower()

    def test_with_no_sweep_it_says_so_rather_than_returning_an_empty_pass(self):
        from app.investigation.sweep_store import describe

        answer = describe([])
        assert answer["found"] is False
        assert "no sweep" in answer["note"].lower()


class TestAgainstTheCorpus:
    """The one thing worth checking against real regulatory text."""

    @pytest.mark.asyncio
    async def test_whole_articles_excludes_the_amendment_history(self, session):
        """Annex tables hold superseded wording beside its replacement.

        Screening a repealed clause as though it were in force is the version
        error the corpus layer exists to prevent, so the sweep must never be
        handed one.
        """
        from app.rag import indexing

        source = (APP / "rag" / "indexing.py").read_text(encoding="utf-8")
        body = source.split("async def whole_articles")[1].split("async def ")[0]
        assert "include_annex" in body and "in_annex.is_(False)" in body
        assert await indexing.whole_articles(session, []) == []


class TestAnArticleIsRarelyOneRule:
    """The gap this closes, and why it was invisible.

    Examination used to return one criteria per article. An article stating
    four requirements was therefore tested on whichever the model wrote down
    first, and recorded as examined - so the coverage screen said "article 50:
    testable, examined, no candidate", and three of its four requirements had
    never been looked at. Nothing on any screen could tell that apart from an
    article whose single rule genuinely found nothing.
    """

    @staticmethod
    def _stub(monkeypatch, payload: dict) -> None:
        async def _complete(llm, template, *, case_ref, agent, fields):
            return payload

        monkeypatch.setattr(sweep, "_complete", _complete)

    @staticmethod
    def _chunk():
        return SimpleNamespace(
            citation_id="X-1",
            article_number=1,
            article_label="1",
            article_title="A title",
            document_code="X",
            text="Some provision text.",
            in_annex=False,
        )

    @staticmethod
    def _record() -> Coverage:
        return Coverage(citation_id="X-1", article_number=1, article_title="A title", document_code="X")

    @staticmethod
    def _held() -> sweep.Holdings:
        return sweep.Holdings(
            datasets=("PURCHASE_REGISTER",),
            fields_with_data={"PURCHASE_REGISTER": ("description",)},
            row_counts={"PURCHASE_REGISTER": 10},
            period_start=None,
            period_end=None,
            activities=(),
        )

    @pytest.mark.asyncio
    async def test_several_rules_become_several_examinations(self, monkeypatch):
        self._stub(
            monkeypatch,
            {
                "provisions": [
                    {
                        "rule": "The first requirement.",
                        "method": "READ_LINES",
                        "dataset": "PURCHASE_REGISTER",
                        "criteria": "Lines of the first kind.",
                        "disqualifying_facts": ["The first exception."],
                    },
                    {
                        "rule": "The second requirement.",
                        "method": "MEASURE",
                        "dataset": "VAT_RETURN",
                        "criteria": "A threshold.",
                        "disqualifying_facts": ["A different exception."],
                    },
                ]
            },
        )
        plans = await sweep.examine(None, "VAT-1", self._chunk(), self._record(), self._held())

        assert len(plans) == 2
        assert plans[0].rule == "The first requirement."
        assert plans[0].method is Method.READ_LINES
        assert plans[1].method is Method.MEASURE

    @pytest.mark.asyncio
    async def test_each_rule_keeps_its_own_exceptions(self, monkeypatch):
        """A rule applied with a sibling's exceptions produces wrong findings.

        The exceptions are the part that decides whether a line is in scope at
        all, and two rules in one article rarely share them.
        """
        self._stub(
            monkeypatch,
            {
                "provisions": [
                    {
                        "rule": "First.",
                        "method": "READ_LINES",
                        "dataset": "PURCHASE_REGISTER",
                        "disqualifying_facts": ["Exception A"],
                    },
                    {
                        "rule": "Second.",
                        "method": "READ_LINES",
                        "dataset": "PURCHASE_REGISTER",
                        "disqualifying_facts": ["Exception B", "Exception C"],
                    },
                ]
            },
        )
        first, second = await sweep.examine(None, "VAT-1", self._chunk(), self._record(), self._held())

        assert first.disqualifying_facts == ("Exception A",)
        assert second.disqualifying_facts == ("Exception B", "Exception C")

    @pytest.mark.asyncio
    async def test_an_article_stating_one_rule_returns_one(self, monkeypatch):
        self._stub(
            monkeypatch,
            {"provisions": [{"rule": "The only one.", "method": "READ_LINES", "dataset": "SALES_REGISTER"}]},
        )
        plans = await sweep.examine(None, "VAT-1", self._chunk(), self._record(), self._held())
        assert len(plans) == 1

    @pytest.mark.asyncio
    async def test_one_unreadable_rule_does_not_take_the_others_with_it(self, monkeypatch):
        """An article is not abandoned because one of its rules came back
        malformed. The others were read and stand."""
        self._stub(
            monkeypatch,
            {
                "provisions": [
                    {"rule": "Fine.", "method": "READ_LINES", "dataset": "PURCHASE_REGISTER"},
                    {"rule": "Broken.", "method": "INVENTED_METHOD"},
                    {"rule": "Also fine.", "method": "MEASURE", "dataset": "VAT_RETURN"},
                ]
            },
        )
        plans = await sweep.examine(None, "VAT-1", self._chunk(), self._record(), self._held())

        assert [plan.rule for plan in plans] == ["Fine.", "Also fine."]

    @pytest.mark.asyncio
    async def test_an_article_cut_at_the_cap_says_so_on_its_record(self, monkeypatch):
        """Otherwise an article truncated at four and one that stated exactly
        four look identical, and only one of them was read to the end."""
        self._stub(
            monkeypatch,
            {
                "provisions": [
                    {"rule": f"Rule {index}", "method": "READ_LINES", "dataset": "PURCHASE_REGISTER"}
                    for index in range(sweep.MAX_PROVISIONS + 3)
                ]
            },
        )
        record = self._record()
        plans = await sweep.examine(None, "VAT-1", self._chunk(), record, self._held())

        assert len(plans) == sweep.MAX_PROVISIONS
        assert f"{sweep.MAX_PROVISIONS + 3} separate rules" in record.reason
        assert "the rest were not" in record.reason

    @pytest.mark.asyncio
    async def test_an_article_at_the_cap_exactly_claims_nothing_extra(self, monkeypatch):
        self._stub(
            monkeypatch,
            {
                "provisions": [
                    {"rule": f"Rule {index}", "method": "READ_LINES", "dataset": "PURCHASE_REGISTER"}
                    for index in range(sweep.MAX_PROVISIONS)
                ]
            },
        )
        record = self._record()
        await sweep.examine(None, "VAT-1", self._chunk(), record, self._held())
        assert record.reason == ""

    @pytest.mark.asyncio
    async def test_an_answer_in_the_wrong_shape_examines_nothing(self, monkeypatch):
        """Rather than being coerced into one provision the model did not state."""
        self._stub(monkeypatch, {"method": "READ_LINES", "criteria": "the old shape"})
        assert await sweep.examine(None, "VAT-1", self._chunk(), self._record(), self._held()) == []

    def test_a_candidate_names_which_rule_provoked_it(self):
        """Two candidates from one article are two questions. A screen showing
        only the article number would present them as one, repeated."""
        candidate = Candidate(
            citation_id="X-1",
            article_number=1,
            article_title="A title",
            document_code="X",
            obligation="",
            rule="The second requirement.",
            criteria="",
            dataset="PURCHASE_REGISTER",
        )
        assert candidate.as_dict()["rule"] == "The second requirement."

    def test_coverage_records_how_many_rules_the_article_carried(self):
        record = Coverage(citation_id="X-1", article_number=1, article_title="A", document_code="X")
        record.provisions = 4
        assert record.as_dict()["provisions"] == 4


@pytest.mark.anyio
class TestASweepThatCannotRunStillAnswers:
    """Two things can stop a sweep, and they are different states of a case.

    No corpus means nobody has loaded the instruments. No model means the
    instruments are there and nothing can read them. The first was answered
    properly and the second raised, so loading the corpus onto a deployment
    with no model configured turned this endpoint into a 500 - the sweep got
    past "there is nothing to screen" and fell over on "there is nothing to
    screen it with".
    """

    async def test_no_model_is_an_answer_rather_than_an_error(self, session, case_id, monkeypatch):
        from app.ai.investigator import StandInError
        from app.investigation import sweep_service

        async def _loaded(_session):
            return {"retrievable_chunks": 215, "articles": 182}

        async def _refuse(*args, **kwargs):
            raise StandInError("No model was called - the offline stand-in adapter answered.")

        monkeypatch.setattr(sweep_service.indexing, "corpus_summary", _loaded)
        monkeypatch.setattr(sweep_service.engine, "run", _refuse)

        found = await sweep_service.run(session, SimpleNamespace(), uuid.UUID(case_id))
        assert found["ran"] is False
        assert "stand-in" in found["reason"]
        # The same shape as the no-corpus refusal, so the screen reads one way.
        assert found["candidates"] == []
        assert found["coverage"] == []

    async def test_the_attempt_is_on_the_record(self, session, case_id, monkeypatch):
        """A sweep that was asked for and refused is a step the case took. It
        recorded nothing at all, which is indistinguishable from never asking."""
        from sqlalchemy import select

        from app.ai.investigator import StandInError
        from app.investigation import sweep_service
        from app.investigation.models import InvestigationEvent

        async def _loaded(_session):
            return {"retrievable_chunks": 215, "articles": 182}

        async def _refuse(*args, **kwargs):
            raise StandInError("the offline stand-in adapter answered")

        monkeypatch.setattr(sweep_service.indexing, "corpus_summary", _loaded)
        monkeypatch.setattr(sweep_service.engine, "run", _refuse)
        await sweep_service.run(session, SimpleNamespace(), uuid.UUID(case_id))

        events = (
            (
                await session.execute(
                    select(InvestigationEvent).where(
                        InvestigationEvent.case_id == uuid.UUID(case_id),
                        InvestigationEvent.event_type == "REGULATORY_SWEEP",
                    )
                )
            )
            .scalars()
            .all()
        )
        assert len(events) == 1
        assert events[0].detail["corpus"] == "loaded"
