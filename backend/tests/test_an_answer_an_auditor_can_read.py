"""The shape of an answer, and the one thing the panel can render.

Reported from the panel: the answers are hard to follow. They were. A correct
and complete account of a case arrived as a single paragraph of two hundred and
fifty words, the figures inside semicolons, and described the platform's own
machinery - "all register-vs-return reconciliations uninformative" - where the
question had been about a taxpayer.

"Briefly" was the whole of the instruction, and brevity is not shape. An answer
an auditor cannot take in is one they will not act on, which costs as much as a
wrong answer and looks like nothing.

What can be asked for is bounded by what the panel does with the text, and the
panel interprets nothing: `CaseChat.tsx` renders the body in one paragraph under
`whitespace-pre-wrap`, so line breaks survive and every markup character arrives
as itself. A prompt asking for a heading would put a hash on the auditor's
screen. These two facts live in different languages in different directories,
so this test holds them together.
"""

from __future__ import annotations

import pathlib
import re

from app.ai.prompts import CASE_CHAT

PANEL = (
    pathlib.Path(__file__).resolve().parents[2]
    / "frontend"
    / "src"
    / "components"
    / "investigation"
    / "CaseChat.tsx"
)


def test_the_panel_still_keeps_line_breaks_and_interprets_nothing() -> None:
    """The premise of everything the prompt asks for below."""
    source = PANEL.read_text()
    assert "whitespace-pre-wrap" in source, (
        "The answer body is no longer rendered with line breaks preserved. The "
        "prompt asks for one line per point, which now arrives as one run-on "
        "paragraph - see CASE_CHAT in app/ai/prompts.py."
    )
    for renderer in ("ReactMarkdown", "react-markdown", "marked", "dangerouslySetInnerHTML"):
        assert renderer not in source, (
            f"The panel now renders markdown via {renderer}, so the prompt's "
            "statement that nothing is interpreted is false and an answer will "
            "be written in the wrong language for the screen."
        )


def test_the_prompt_asks_for_a_shape_rather_than_only_brevity() -> None:
    prompt = CASE_CHAT.system_prompt
    assert "Lead with the answer" in prompt
    assert "own line beginning with a dash" in prompt


def test_the_prompt_does_not_ask_for_markup_the_panel_would_print() -> None:
    """A hash or an asterisk reaches the auditor as itself."""
    prompt = CASE_CHAT.system_prompt.lower()
    assert "markdown" not in prompt or "not" in prompt
    assert re.search(r"line breaks are all the formatting", prompt) is not None


def test_the_answer_is_about_the_taxpayer_and_not_the_platform() -> None:
    """The failure was "reconciliations uninformative" where the auditor had
    asked what is known about a file."""
    assert "never about this platform" in CASE_CHAT.system_prompt


def test_a_figure_it_could_not_obtain_is_not_worked_out() -> None:
    """The case that had whole answers withheld: two lookups came back empty,
    so the model divided one number by another and every guard caught it."""
    prompt = CASE_CHAT.system_prompt
    assert "A figure you could not obtain is a figure you do not state" in prompt
    assert "withheld in full" in prompt


def test_the_version_moved_with_the_wording() -> None:
    """A prompt changed without its version makes two different answers
    indistinguishable in the traces.

    Past 1.5.0 rather than pinned to a number. The exact version is asserted
    once, in `test_the_chat_looks_things_up.py`; asserting it twice means a
    wording change fails in two files at once, and the second failure reads as
    an unrelated breakage.
    """
    assert CASE_CHAT.version > "1.5.0"
