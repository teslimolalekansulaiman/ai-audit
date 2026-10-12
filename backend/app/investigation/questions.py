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

#: Rule 15 again, over the lines its first reading read as engaging.
#:
#: Which limb of Article 50 a line engages, asked on its own rather than in the
#: same breath as whether it engages at all. The two were one question for four
#: days and the cost was the whole check: a reply had to carry a label, a
#: reason, two copied names, a named exclusion *and* one of Article 50's seven
#: limbs, and the model deployed on dev could not produce it. Sixty-seven of
#: sixty-seven descriptions came back unusable - at forty lines a call, at ten
#: and at two - so nothing was classified, so the rule reported NOT_RUN over a
#: register whose Arabic lines describe an Eid ice-cream cart, a coffee-machine
#: refill and an employee's phone bill.
#:
#: The limb is worth having and it is not worth that. It is a harder question
#: than the one it was bundled with, asked of a much smaller population, and it
#: is the second of three rather than a rider on the first - the same shape the
#: (g) division below already has.
LIMB_QUESTION_KEY = "PR-BLK-LIMB"

#: Rule 15 a third time, over the lines the limb reading put under Article 50(1)(g).
#:
#: A second question of the same words rather than more limbs on the first, and
#: for the same reason (g) needs splitting at all. (g) is the limb that
#: collects - "anything for personal use, or for purposes other than the
#: activity's" - so on a real register it holds gifts, an employee's phone bill,
#: a staff party and a dozen things that fit none of those. Twenty rows under
#: one heading is twenty arguments.
#:
#: Asked second because it can only be asked second: which lines are (g) is not
#: known until the first reading has answered, and putting the kinds among
#: Article 50's own limbs would file "gifts" as a provision the article does not
#: state. The limb is the citation; this is the shape of the population under it.
NON_BUSINESS_QUESTION_KEY = "PR-BLK-G"

#: The trial balance - what each account is for, in the taxonomy's own words.
#:
#: Not a rule of the schedule, and deliberately not numbered like one. Every
#: comparison against the books reads accounts by the role an auditor confirmed
#: them as, so this is the question the five trial balance rules all stand
#: behind - and until it is answered every one of them declines. The schedule has
#: twenty-seven rules and this is none of them: it is what the platform has to
#: establish before the rules it does contain can be put to the books.
#:
#: A reading question rather than a screen of its own because it is the same
#: question in a different vocabulary. What is this account for is what was this
#: money for, asked of a name in a chart instead of a line on an invoice, and the
#: answers come back as one of the taxonomy's roles for the same reason a
#: purchase reading comes back as one of Article 50's limbs: the list belongs to
#: whoever is asking, and a name outside it was invented and is dropped.
ACCOUNT_ROLE_QUESTION_KEY = "TB-ROLE"

#: Rules 24 and 26 - what the imported goods were, so a comparison knows which
#: part of the books they should have landed in.
#:
#: Machinery, raw materials and goods for resale arrive through the same column
#: of the same file and belong against three different parts of the ledger.
#: `GOODS_CLASSIFIED` has been an unsatisfiable precondition since the
#: reconciliation catalogue was written, and `BOOKS_FIXED_ASSETS` is gated on
#: it - so that comparison has never run on any case.
#:
#: A third question of the import declarations rather than a fourth label on
#: the two they already carry. What a line *is* and whether Article 50 reaches
#: it are different questions of the same words: a forklift is capital and
#: entirely deductible, and a reading stored under one key would answer the
#: other with the wrong verdict.
GOODS_QUESTION_KEY = "IMP-GOODS"

#: Which suppliers on the purchase records sell the taxpayer goods from abroad.
#:
#: Asked of a supplier rather than of a line or a wording, because that is the
#: unit the evidence comes in: where the supplier is, the currency it invoices
#: in, whether it charges the Kingdom's VAT and what its lines describe are
#: read together, and no one of them settles it. A supplier abroad may sell
#: services, and a supplier at home may invoice in dollars and charge VAT on
#: every line.
#:
#: Not a rule of the schedule. It is what matching the customs declarations to
#: the purchase records stands behind: a declaration is looked for among the
#: lines of suppliers the auditor agreed sell goods from abroad, and nowhere
#: else. The one check that asked before - whether a purchase carrying no VAT
#: was an import - read it off four English words in the description.
IMPORT_SUPPLIER_QUESTION_KEY = "IMP-SUPPLIER"

#: The questions whose agreed readings are loaded onto the rule context.
#:
#: One list, read by the orchestrator when it builds the context and by the
#: test that checks every rule reading a question against it. It was a literal
#: tuple inside the orchestrator, and a rule reading a question the tuple did
#: not name read nothing - confirmed or not, with no report that it had. The
#: goods question sat behind a gate for the whole of its existence that way.
#:
#: The limb reading is not here because it does not reach the context on its
#: own: it is read onto the deductibility reading it qualifies.
CONTEXT_QUESTION_KEYS: tuple[str, ...] = (
    RECEIPT_QUESTION_KEY,
    DEDUCTIBILITY_QUESTION_KEY,
    GOODS_QUESTION_KEY,
    IMPORT_SUPPLIER_QUESTION_KEY,
)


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
#: a refund, insurance proceeds, a grant - still has to come out of a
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
#: rule's words; the fourth says plainly that it is none of them. Not by naming
#: the rule: "not an exclusion rule 22 names" was the platform's schedule
#: talking, on a screen an auditor reads and in a letter a taxpayer does.
EXCLUSION_LABELS: dict[str, str] = {
    INTERNAL_TRANSFER: "Inter-account transfers",
    OWNER_FUNDING: "Owners' deposits",
    FINANCING: "Financing",
    OTHER_NON_SUPPLY: "Other receipts that are not payment for a supply",
}

# ---------------------------------- which business a deposit paid for a supply of
#
# Both stay in rule 22's comparison: declared sales are every supply the return
# declares, and a supply outside the taxpayer's trade is declared on it like any
# other. They are told apart for what follows from a return that declares no
# exempt supply at all. Interest earned on a deposit, the proceeds of an asset
# sold and rent are supplies a business makes besides the one it trades in, and
# the question whether any of them carries no tax is the one that decides
# whether its input tax can be deducted whole. Which of them does is not
# decided here or by the reader - it is asked.
IN_THE_TRADE = "IN_THE_TRADE"
OUTSIDE_THE_TRADE = "OUTSIDE_THE_TRADE"

#: What each reads as on a screen.
SUPPLY_LABELS: dict[str, str] = {
    IN_THE_TRADE: "A supply in the course of its trade",
    OUTSIDE_THE_TRADE: "A supply outside its trade",
}

__all__ = [
    "ACCOUNT_ROLE_QUESTION_KEY",
    "COHERENCE_QUESTION_KEY",
    "CONTEXT_QUESTION_KEYS",
    "DEDUCTIBILITY_QUESTION_KEY",
    "LIMB_QUESTION_KEY",
    "EXCLUSION_LABELS",
    "FINANCING",
    "GOODS_QUESTION_KEY",
    "INTERNAL_TRANSFER",
    "IN_THE_TRADE",
    "NON_BUSINESS_QUESTION_KEY",
    "OTHER_NON_SUPPLY",
    "OUTSIDE_THE_TRADE",
    "OWNER_FUNDING",
    "RECEIPT_QUESTION_KEY",
    "STATED_EXCLUSIONS",
    "SUPPLY_LABELS",
]
