"""The handles a reading is stored and looked up under.

Two strings, in a module that imports nothing, because everything else about a
question is entangled with the layer that asks it: the criteria need
:mod:`app.ai.criteria`, which pulls in the agents, the prompts, the probes and
the rulebook - and the rulebook imports these keys back. A module that only
needs to find a stored reading, or to say which rule a key belongs to, should
not have to start the AI layer to do it.

Kept apart from the criteria for the same reason the criteria are kept apart
from each other: the key is what a reading is filed under and must never move,
while the text it is asked with is revised whenever the question is sharpened.
A reading keyed on the question's wording would be lost every time the wording
improved.
"""

from __future__ import annotations

#: Rule 22 - bank deposits, read for whether each is consideration for a supply.
RECEIPT_QUESTION_KEY = "RULE-22"

#: Rule 15 - purchase descriptions, read for expenditure whose deductibility
#: has to be established before the input tax on it is allowed.
DEDUCTIBILITY_QUESTION_KEY = "PR-BLK"

__all__ = ["DEDUCTIBILITY_QUESTION_KEY", "RECEIPT_QUESTION_KEY"]
