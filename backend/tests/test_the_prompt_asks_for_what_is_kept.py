"""What the prompt asks for, and what the coordinator keeps, are one number.

A model asked for three explanations when only two are ever read writes a third
that is generated, billed and discarded - and on a reasoning model the tokens
spent arriving at it are charged before the ones that write it. Nobody sees
that in behaviour: the answer is correct, the round is a little slower, and the
bill is a little larger.

Which is why this is a test and not a comment. The two numbers sit in different
files - `MAX_EXPLANATIONS` in the coordinator, the sentence in the prompt - and
they drifted apart once already.
"""

from __future__ import annotations

import re

from app.ai import prompts
from app.investigation.coordinator import MAX_EXPLANATIONS

#: How the prompt spells its own ceiling. Words rather than digits, because
#: that is how the sentence reads to the model being instructed by it.
NUMERALS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5}


def test_the_hypothesis_prompt_asks_for_no_more_than_are_kept() -> None:
    match = re.search(r"at most (\w+)", prompts.HYPOTHESIS.system_prompt)
    assert match is not None, (
        "The hypothesis prompt no longer states a maximum. Without one the model "
        "decides how many explanations to write and the coordinator silently "
        "discards the surplus."
    )
    asked = NUMERALS.get(match.group(1).lower())
    assert asked is not None, f"Unrecognised maximum in the prompt: {match.group(1)!r}"
    assert asked <= MAX_EXPLANATIONS, (
        f"The prompt asks for {asked} explanations and the coordinator keeps "
        f"{MAX_EXPLANATIONS}. The difference is written and thrown away on every "
        f"hypothesis call. Change one of the two."
    )
