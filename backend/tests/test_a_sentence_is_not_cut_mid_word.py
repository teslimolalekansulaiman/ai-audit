"""A model's field is kept in whole sentences, and a cut says it is one.

Case 8's observation ended "...or the October register has not been supplied
and nothing on file evidences the period actua". Every field of the
investigator's report was capped at 900 characters by slicing, so the one
statement that ran longer lost its last words mid-word, and nothing on the
screen told the auditor that anything had been cut.
"""

from app.ai import case_investigator
from app.ai.parsing import CUT, clip

CASE_8 = (
    "The two purchase reconciliation gaps are a cumulative-register artefact. The register total is "
    "simply cumulative: 1,026,086.96 + 1,347,826.09 = 2,373,913.05 and 153,913.04 + 202,173.91 = "
    "356,086.95 - in each case the opening balance of the ledger account plus the period movement. "
    "The register is the year-to-date position while the return and the ledger movements are the "
    "period's, so those two findings should not be pursued as undeclared purchases. What does remain "
    "open is that every line on that register is dated 2026-04-24 to 2026-06-29 while the case period "
    "is stated as 2026-10-01 to 2026-10-22, and the ledger movements match the register's last line "
    "rather than anything in October. Either the register and return belong to the second quarter and "
    "the case period is mislabelled, or the October register has not been supplied and nothing on file "
    "evidences the period actually under audit."
)


class TestClip:
    def test_text_within_the_cap_is_untouched(self):
        assert clip("  One   sentence.\n", 100) == "One sentence."

    def test_a_long_text_is_cut_where_a_sentence_ends(self):
        text = "First sentence here. Second sentence here. Third sentence is the long one that runs on."
        got = clip(text, 50)
        assert got == "First sentence here. Second sentence here." + CUT

    def test_with_no_sentence_end_in_reach_it_is_cut_between_words(self):
        got = clip("word " * 40, 33)
        assert got.endswith(CUT)
        assert all(part == "word" for part in got.removesuffix(CUT).split())

    def test_it_is_never_longer_than_the_cap(self):
        for limit in (10, 33, 50, 120):
            assert len(clip(CASE_8, limit)) <= limit

    def test_an_arabic_question_mark_ends_a_sentence(self):
        question = "هل هذا صحيح أم أن هناك خطأ في الفاتورة؟"
        assert clip(question + " " + "كلمة " * 30, 60) == question + CUT

    def test_a_cut_is_always_marked(self):
        assert clip(CASE_8, 300).endswith(CUT)


class TestTheInvestigatorsStatement:
    def test_case_8s_statement_arrives_whole(self):
        lead = case_investigator._lead({"title": "The register is cumulative", "statement": CASE_8}, [])
        assert lead.statement == CASE_8
        assert lead.statement.endswith("the period actually under audit.")

    def test_a_statement_past_the_cap_ends_on_a_sentence(self):
        lead = case_investigator._lead(
            {"title": "Long", "statement": " ".join([CASE_8] * 4)},
            [],
        )
        assert lead.statement.endswith("." + CUT)

    def test_a_long_title_is_cut_between_words(self):
        lead = case_investigator._lead({"title": "A title " * 40, "statement": "Short."}, [])
        assert len(lead.title) <= 200
        assert lead.title.endswith(CUT)
        assert lead.title.removesuffix(CUT).split()[-1] in {"A", "title"}
