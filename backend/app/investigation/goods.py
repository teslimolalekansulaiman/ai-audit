"""What an imported line is, so a comparison can say where it should have landed.

An import declaration states a value, the tax the border collected and a
description of the goods. What it does not state is what the goods were *for*,
and that is the fact three comparisons need before they can run: machinery,
raw materials and goods for resale arrive through the same column of the same
file and belong against three different parts of the books. Capital equipment
should appear as an addition to fixed assets; raw materials should be consumed
into cost of sales or held as stock; goods for resale should be sold.

`recon_runner` has carried `GOODS_CLASSIFIED` as an unsatisfiable precondition
since the catalogue was written - "a semantic classification this platform does
not perform yet" - and `BOOKS_FIXED_ASSETS` is gated on it, so that comparison
has never once run. This is that classification.

**It is a reading, not a rule.** A keyword list over the descriptions would be
a list in one language and a gap in every other; "pump" is capital to the
company that installs it and stock to the company that sells it, and the same
words justify either answer. So the question goes to the model with the
taxpayer's own declared activities beside it, comes back as a proposal, and an
auditor confirms every line before a single riyal is computed from it - the
same gate the account roles and the purchase descriptions already stand behind.

**Three kinds and a fourth answer.** The three are the ones the precondition
names. A line describing something that is none of them - freight, insurance,
a service billed on the same declaration - is NOT_ENGAGED rather than forced
under the nearest kind, and a line whose description does not say is UNCLEAR.
Both are reported as what they are: rule 1 of this codebase says a closed
vocabulary must declare itself incomplete, and the population it could not
place is how this one does.
"""

from __future__ import annotations

from ..ai.criteria import Criteria, Engager
from .questions import GOODS_QUESTION_KEY

#: Plant, machinery, equipment and anything else held to be used rather than
#: sold or consumed. The kind the fixed-asset comparison is about.
CAPITAL_EQUIPMENT = "CAPITAL_EQUIPMENT"

#: Inputs that go into what the business makes. Consumed into cost of sales or
#: held as work in progress, and never sold in the form they arrived in.
RAW_MATERIALS = "RAW_MATERIALS"

#: Bought to be sold on as they are. Stock, and the comparison that reads them
#: is the one against sales.
GOODS_FOR_RESALE = "GOODS_FOR_RESALE"

#: The three, in the order the precondition names them.
KINDS: tuple[str, ...] = (CAPITAL_EQUIPMENT, RAW_MATERIALS, GOODS_FOR_RESALE)

#: What each reads as on a screen and in a letter.
KIND_LABELS: dict[str, str] = {
    CAPITAL_EQUIPMENT: "Capital equipment",
    RAW_MATERIALS: "Raw materials",
    GOODS_FOR_RESALE: "Goods for resale",
}

GOODS_QUESTION = Criteria(
    label=GOODS_QUESTION_KEY,
    obligation=(
        "These lines are goods the taxpayer imported. Each is being placed against the part of "
        "the books it should have landed in: equipment held to be used, materials consumed into "
        "what the business makes, or stock bought to be sold on as it is. Nothing here decides "
        "whether any tax was correctly treated - it decides which comparison the line belongs to."
    ),
    criteria=(
        "The line describes goods the business imported for its own activity. Place it under the "
        "kind its description supports, read against what this taxpayer actually does: the same "
        "goods are equipment to the business that uses them and stock to the business that sells "
        "them, so the activity decides as much as the words do. Where the line describes "
        "something that is not goods at all - freight, insurance, a duty or a service billed on "
        "the declaration - it does not engage. Where the description does not say enough to "
        "choose between the kinds, that is unclear, and unclear is a complete answer."
    ),
    engaging=(
        Engager(
            "Plant, machinery, equipment, vehicles, tooling, fittings and anything else bought to "
            "be used in the business rather than sold on or consumed into a product.",
            CAPITAL_EQUIPMENT,
        ),
        Engager(
            "Inputs bought to go into what the business makes - materials, components, "
            "ingredients, packaging - consumed in production rather than sold as they arrived.",
            RAW_MATERIALS,
        ),
        Engager(
            "Finished goods bought to be sold on in the form they arrived in, whether or not they "
            "are repackaged or relabelled first.",
            GOODS_FOR_RESALE,
        ),
    ),
)
