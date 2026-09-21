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

#: Rule 16 - the same descriptions, read for whether what a business buys is
#: what a business selling those things would buy.
#:
#: A second key rather than a second label on the first, because they are
#: different questions of the same words and a reading stored under one would
#: answer the other with the wrong verdict. A fire-alarm system is not
#: restricted expenditure and is entirely coherent for a school; a subcontract
#: for building work is not restricted either, and on a school's register it is
#: the line worth asking about.
COHERENCE_QUESTION_KEY = "RULE-16"


# ------------------------------------------- what rule 22 takes out, and why
#
# "Calculate all bank deposits, excluding inter-account transfers, owners'
# deposits, and financing, and compare them with VAT-return sales including
# VAT." Three exclusions. They are here, beside the key, for the same reason
# the key is: the comparison that applies them lives in the rules layer, the
# question that asks for them lives in the AI layer, and neither should have to
# import the other to agree on what an exclusion is called.
INTERNAL_TRANSFER = "INTERNAL_TRANSFER"
OWNER_FUNDING = "OWNER_FUNDING"
FINANCING = "FINANCING"

#: Not one of the three, and that is the point of naming it.
#:
#: A deposit that is not payment for a supply and is none of the rule's three -
#: a refund, insurance proceeds, an asset sale - still has to come out of a
#: comparison against declared sales, but rule 22 does not say so. Taking it
#: out is a judgement, and it is shown as one rather than netted off beside the
#: three the rule authorises.
#:
#: It is also what keeps the list honest. A closed vocabulary of exclusions
#: would file everything it has no heading for under the nearest one; this
#: heading exists to be chosen, and the reading says what the line appears
#: to be.
OTHER_NON_SUPPLY = "OTHER_NON_SUPPLY"

#: The three the rule states, in the rule's own order.
STATED_EXCLUSIONS: tuple[str, ...] = (INTERNAL_TRANSFER, OWNER_FUNDING, FINANCING)

#: What each reads as on a screen and in a letter. The first three are the
#: rule's words; the fourth says plainly that the rule does not name it.
EXCLUSION_LABELS: dict[str, str] = {
    INTERNAL_TRANSFER: "Inter-account transfers",
    OWNER_FUNDING: "Owners' deposits",
    FINANCING: "Financing",
    OTHER_NON_SUPPLY: "Not payment for a supply, and not an exclusion rule 22 names",
}

__all__ = [
    "COHERENCE_QUESTION_KEY",
    "DEDUCTIBILITY_QUESTION_KEY",
    "EXCLUSION_LABELS",
    "FINANCING",
    "INTERNAL_TRANSFER",
    "OTHER_NON_SUPPLY",
    "OWNER_FUNDING",
    "RECEIPT_QUESTION_KEY",
    "STATED_EXCLUSIONS",
]
