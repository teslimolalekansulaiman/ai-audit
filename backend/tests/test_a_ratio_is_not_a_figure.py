"""A small decimal is prose unless something makes it a claim.

Third of three breaches on one reported reply, and the smallest: "It quoted 1.2,
which is not a figure this case holds." A token under the threshold was exempt
from the figure check only if it carried no decimal point, so "a ratio of 1.2",
"1.5 times the declared total" and "0.7 of the lines" were each examined as
though they were money - and one breach withholds the whole answer, so a phrase
anybody would write cost the reply.

Two things that look the same and are not, so both stay checked at any size. A
rate is computed, and the engine computes it: a model that arrived at "rose 12.5
percent" by itself has made a claim about the taxpayer, and the smallness of the
percentage says nothing about how wrong it is. And a scale word makes a token
under a hundred name a figure over a million; exempting "1.2 million" by
magnitude would let the largest figure in an answer through for being written
the shortest way.

The change only ever skips more than before. An integer under the threshold was
already prose whatever followed it, so nothing that passed can become a breach.
"""

from __future__ import annotations

import pytest

from app.ai.guards import SMALL_NUMBER, _figures


@pytest.mark.parametrize(
    "sentence",
    [
        "a ratio of 1.2 against the declared figure",
        "1.5 times the register total",
        "0.7 of the lines carried no reference",
        "the standard rate is 15.00",
        "the first of three issues",
    ],
)
def test_a_small_decimal_on_its_own_is_prose(sentence: str) -> None:
    assert _figures(sentence) == [], (
        f"{sentence!r} was examined as a figure. One breach withholds the whole "
        "answer, so a phrase like this costs the reply."
    )


@pytest.mark.parametrize(
    "sentence,token",
    [
        ("purchases rose 12.5 percent", "12.5"),
        ("purchases rose 12.5%", "12.5"),
        ("purchases rose 12.5 per cent", "12.5"),
        ("a shortfall of 1.2 million", "1.2"),
        ("SAR 3.4 billion moved through the account", "3.4"),
        ("input tax fell 8.5 pp", "8.5"),
    ],
)
def test_a_rate_or_a_scaled_figure_is_still_checked(sentence: str, token: str) -> None:
    """Both are claims about the taxpayer, and neither is made smaller by its
    magnitude. A rate the engine did not compute is invented; a scale word means
    the token under a hundred is the largest figure in the sentence."""
    assert token in _figures(sentence), (
        f"{sentence!r} stopped being checked. A percentage nobody computed and a "
        "figure in millions are exactly what this guard is for."
    )


@pytest.mark.parametrize(
    "sentence,token",
    [
        ("declared 351,350.58 against the register", "351,350.58"),
        ("purchases rose 155.9 percent", "155.9"),
        ("it quoted 987654.32", "987654.32"),
    ],
)
def test_nothing_above_the_threshold_changed(sentence: str, token: str) -> None:
    assert token in _figures(sentence)


def test_a_decimal_at_the_threshold_is_still_a_figure() -> None:
    """The boundary, stated so a later change to SMALL_NUMBER is deliberate."""
    assert _figures(f"a total of {SMALL_NUMBER}.50") == [f"{SMALL_NUMBER}.50"]
    assert _figures(f"a ratio of {SMALL_NUMBER - 1}.50") == []


def test_a_year_is_still_not_a_figure() -> None:
    assert _figures("in 2025, output tax fell") == []


def test_an_attached_scale_suffix_is_invisible_to_this_check() -> None:
    """Recorded rather than claimed as working, because it does not.

    `_NUMBER` will not match a number followed immediately by a letter, so
    "SAR 3.4bn" carries no token for any of this to examine - the figure is not
    admitted, it is never seen. That predates this change and is unaffected by
    it; the spaced form is checked. Written down so the gap is a known one rather
    than something a future reader infers from a passing suite.
    """
    assert _figures("SAR 3.4bn moved through the account") == []
    assert "3.4" in _figures("SAR 3.4 bn moved through the account")


class TestAShareIsNotAFigure:
    """A percentage that is a share of something, against one that is a rate.

    Reported from the panel after the change above shipped: "What are the
    exceptions" came back withheld because the answer quoted 100, and a case
    does not generally hold the number one hundred. It was 100% - every line of
    a three-line register, which is how anybody says *all*.

    A hundred is not below the small-number threshold, it *is* the threshold, so
    it was never covered by it. And the change above made this worse before it
    made it better: keeping percentages checked at any size meant "50% of the
    lines" became a breach where an integer under the threshold had always been
    prose. The commit claimed the change could only ever skip more. It could
    not, and this is the correction.

    The line drawn here is what the number can mean. A whole number from nought
    to a hundred is a share and has nowhere above a hundred to go. Fractional,
    or above a hundred, and it is a measurement somebody computed.
    """

    @pytest.mark.parametrize(
        "sentence",
        [
            "100% of the lines had no description",
            "all 3 of 3 lines (100%)",
            "50% of the lines",
            "25 percent of rows",
            "0 per cent of the register",
        ],
    )
    def test_a_share_is_prose(self, sentence: str) -> None:
        assert _figures(sentence) == [], (
            f"{sentence!r} was examined as a figure. A share of something is not "
            "a total anybody fabricated, and withholding an answer over it costs "
            "the whole reply."
        )

    @pytest.mark.parametrize(
        "sentence,token",
        [
            ("purchases rose 155.9 percent", "155.9"),
            ("purchases rose 12.5 percent", "12.5"),
            ("input tax covered 100.50 percent of the base", "100.50"),
            ("it grew 101 percent", "101"),
        ],
    )
    def test_a_rate_is_still_a_figure(self, sentence: str, token: str) -> None:
        """Above a hundred or carrying a fraction: computed, and the engine
        computes it. A model that arrived at one by itself has made a claim."""
        assert token in _figures(sentence), (
            f"{sentence!r} stopped being checked. A rate nobody computed is exactly what this guard is for."
        )

    def test_a_percentage_sign_alone_does_not_excuse_a_total(self) -> None:
        """The marker has to follow the number, not merely appear nearby."""
        assert "351,350.58" in _figures("351,350.58 against a 15% rate")
