"""The lead, the points, and who decides how they read.

Reported twice from the panel: the answers are hard to follow. They were. A
correct and complete account of a case arrived as one paragraph of two hundred
and fifty words with three findings inside semicolons - and it read the
platform's own enum values at the auditor: SALES_REGISTER, TECHNICAL_ASSESSMENT,
UNSTATED.

Telling the model to lay it out was tried at two versions of the wording and
failed both times. It is being asked to hold a formatting rule in mind while it
reasons about an audit, and it loses. So the division moved: the model says what
the points *are*, in a field, and Python says how they read. The same split as
everywhere else here - the model chooses the question, the engine answers it -
and a rule that cannot be forgotten beats one that is merely stated.

The panel then needs no parser and no markdown. A line behind the marker Python
writes is a point; everything else is prose.
"""

from __future__ import annotations

import pathlib

from app.ai.chat import MAX_POINTS, POINT, _laid_out
from app.ai.prompts import CASE_CHAT

PANEL = (
    pathlib.Path(__file__).resolve().parents[2]
    / "frontend"
    / "src"
    / "components"
    / "investigation"
    / "CaseChat.tsx"
)


class TestPythonLaysItOut:
    def test_the_lead_and_the_points_become_one_body(self) -> None:
        body = _laid_out(
            {
                "answer": "The case is under technical assessment.",
                "points": ["The bank statement is outside the audit period.", "Nothing is requested yet."],
            }
        )
        assert body.splitlines()[0] == "The case is under technical assessment."
        assert f"{POINT}The bank statement is outside the audit period." in body
        assert f"{POINT}Nothing is requested yet." in body

    def test_a_lead_on_its_own_stays_a_sentence(self) -> None:
        """Not every question has parts, and a one-line answer in a list of one
        reads as though something were missing."""
        assert _laid_out({"answer": "No round has run.", "points": []}) == "No round has run."

    def test_markup_the_model_added_itself_is_stripped(self) -> None:
        """It is told not to. A dash it adds anyway would arrive doubled."""
        body = _laid_out(
            {"answer": "Lead.", "points": ["- dashed", "* starred", "1. numbered", "• bulleted"]}
        )
        for text in ("dashed", "starred", "numbered", "bulleted"):
            assert f"{POINT}{text}" in body
        assert f"{POINT}- " not in body
        assert f"{POINT}* " not in body

    def test_a_point_repeating_the_lead_is_dropped(self) -> None:
        body = _laid_out({"answer": "Said once.", "points": ["Said once.", "And something else."]})
        assert body.count("Said once.") == 1

    def test_points_are_bounded(self) -> None:
        """Past a dozen the auditor is reading a list rather than an answer."""
        body = _laid_out({"answer": "Lead.", "points": [f"point {n}" for n in range(40)]})
        assert body.count(POINT) == MAX_POINTS

    def test_a_missing_points_field_is_not_an_error(self) -> None:
        """Older stored answers, and a model that answered in one sentence."""
        assert _laid_out({"answer": "Just this."}) == "Just this."
        assert _laid_out({"answer": "Just this.", "points": "not a list"}) == "Just this."


class TestThePromptAsksForContentAndNotLayout:
    def test_the_points_are_a_field_rather_than_a_formatting_instruction(self) -> None:
        prompt = CASE_CHAT.system_prompt
        assert "points (array of short strings" in prompt
        assert "Everything else goes in 'points'" in prompt

    def test_it_forbids_the_model_formatting_its_own_answer(self) -> None:
        """Because Python does it, and a character added for emphasis reaches
        the auditor as that character."""
        assert "Write no formatting of your own" in CASE_CHAT.system_prompt

    def test_it_names_the_enum_values_not_to_say(self) -> None:
        """The failure an auditor sees: an answer written in the platform's
        vocabulary rather than theirs."""
        prompt = CASE_CHAT.system_prompt
        for internal in ("SALES_REGISTER", "TECHNICAL_ASSESSMENT", "UNSTATED"):
            assert internal in prompt, f"{internal} is no longer named as something not to say"
        assert "never this platform's internal names" in prompt

    def test_it_asks_for_the_few_that_matter(self) -> None:
        """Rule 4 on the surface an auditor reads. Defining what a point is and
        never saying how many left the cap in Python doing the choosing, and a
        dozen points hands the ranking back to the person it was meant to spare.
        """
        prompt = CASE_CHAT.system_prompt
        assert "Give the few that matter, not everything that is true" in prompt
        assert "share a cause are one point" in prompt

    def test_identifiers_belong_in_the_citations_rather_than_the_prose(self) -> None:
        assert "Keep rule and reference identifiers out of your sentences" in CASE_CHAT.system_prompt

    def test_a_figure_it_could_not_obtain_is_not_worked_out(self) -> None:
        """Two lookups came back empty, the model divided one figure by another,
        and every guard caught it - correctly, and at the cost of the reply."""
        prompt = CASE_CHAT.system_prompt
        assert "A figure you could not obtain is a figure you do not state" in prompt
        assert "withheld in full" in prompt


class TestThePanelRendersWhatPythonWrote:
    def test_it_reads_the_marker_python_writes(self) -> None:
        """The two halves of one format, in two languages in two directories."""
        source = PANEL.read_text()
        assert f"const POINT = '{POINT.strip()} '" in source, (
            "The panel's point marker no longer matches app.ai.chat.POINT, so every "
            "point arrives as prose with a stray dash in front of it."
        )

    def test_the_points_render_as_a_list(self) -> None:
        """Real list semantics, so five findings are announced as five."""
        source = PANEL.read_text()
        assert "<ul" in source and "<li" in source

    def test_nothing_interprets_markdown(self) -> None:
        """The prompt tells the model its characters arrive as themselves. If a
        renderer appears here that stops being true."""
        source = PANEL.read_text()
        for renderer in ("ReactMarkdown", "react-markdown", "marked", "dangerouslySetInnerHTML"):
            assert renderer not in source, f"The panel now interprets markup via {renderer}"

    def test_the_wait_is_shown_where_the_answer_will_be(self) -> None:
        """A question takes tens of seconds, and one line of grey text for the
        whole of it is hard to tell from a panel that has stopped."""
        source = PANEL.read_text()
        assert "function Thinking()" in source
        assert 'role="status"' in source
        assert "sr-only" in source, "The wait is announced visually only."


def test_the_version_moved_with_the_wording() -> None:
    """A prompt changed without its version makes two answers indistinguishable
    in the traces. The exact version is asserted once, elsewhere."""
    assert CASE_CHAT.version > "1.6.0"
