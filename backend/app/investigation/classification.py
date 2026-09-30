"""What each account in a trial balance is for, asked as a reading.

Every comparison against the books reads accounts by the role an auditor
confirmed them as, so this is the question the five trial balance rules all stand
behind. Until it is answered each of them declines, and says so - which is
correct and is not much use to anybody.

**The taxonomy is the criteria's limbs, and that is the whole design.** A reading
comes back naming one limb, and a limb outside the declared list was invented and
is dropped rather than stored. Which means the guarantee the account roles need -
a role outside the taxonomy never reaches an auditor as though it were one - is
the guarantee the reading pipeline already gives every question asked of every
document, rather than a second check written for this one. The list belongs to
whoever is asking; here whoever is asking is :mod:`app.domain.accounts`.

Three things follow from being a reading rather than a screen of its own:

- **One pipeline.** The question, the batching, the re-ask for lines nobody
  answered, the store keyed by wording, the confirm gate and the groups are the
  ones rule 15 and rule 22 already use. A second pipeline for the books would be
  a second place for a judgement to hide.
- **Read once, per wording.** A chart of a hundred and nineteen accounts holds
  far fewer distinct namings than that, and the ones it repeats are read once.
  The wording is the code and the name together, because a live chart carried
  ``مصاريف اخرى`` under two codes meaning two different things.
- **"Could not tell" is an answer.** The population is every account, so a chart
  is never fully classified by pretending: an account whose name says too little
  comes back UNCLEAR and lands on UNCLASSIFIED, the taxonomy's own name for
  exactly that, and every figure computed from the books reports how much of them
  sat there. A role guessed to avoid this is worse than this.

What this does *not* do is decide anything. The model proposes, an auditor
confirms, and only a confirmed role is read by a rule - because a model wrong
about an account is one line on a screen somebody corrects in a second, and a
model allowed to decide would put a taxpayer's liabilities into their revenue and
produce a figure that is arithmetically perfect and about nothing.
"""

from __future__ import annotations

from ..ai.criteria import Criteria, Engager, Label, LineVerdict
from ..domain.accounts import ROLES, AccountRole, parse_role
from .questions import ACCOUNT_ROLE_QUESTION_KEY

__all__ = [
    "ACCOUNT_ROLE_QUESTION",
    "ACCOUNT_ROLE_QUESTION_KEY",
    "limbs",
    "role_of",
]


def limbs() -> tuple[Engager, ...]:
    """The taxonomy as the limbs of a question, one role per limb.

    Built from :data:`app.domain.accounts.ROLES` rather than written out, so a
    role added to the taxonomy is offered to the model and to the auditor in the
    same breath. Two lists of the same thing is the drift that makes a picker and
    a prompt disagree about what an auditor is allowed to say.

    ``UNCLASSIFIED`` is not among them, and that is not an omission. It is what
    the taxonomy calls an account nobody could place, and the reading vocabulary
    already has a way to say that - ``UNCLEAR``, which every question on this
    platform has to offer. Offering it as a limb too would give the model two
    ways to say the same thing and the answers would split between them.
    """
    return tuple(
        Engager(f"{spec.label}: {spec.describes}", spec.value)
        for spec in ROLES
        if spec.role is not AccountRole.UNCLASSIFIED
    )


ACCOUNT_ROLE_QUESTION = Criteria(
    label=ACCOUNT_ROLE_QUESTION_KEY,
    obligation=(
        "A taxpayer's chart of accounts is being read for what each account is for, so that the "
        "comparisons against their books know which accounts hold their revenue, which hold the "
        "tax, and which hold what customers owe. Nothing is decided by this reading and nothing "
        "is disallowed: it says which accounts a figure should be summed from, and an auditor "
        "confirms every one of them before any figure is summed."
    ),
    criteria=(
        "Every account engages, because every account is for something. Read the code and the "
        "name and name the one role below that the account holds. The code carries information "
        "the name does not: charts are numbered in blocks, so an account sitting among the "
        "assets is unlikely to be an expense whatever it is called, and a code's neighbours are "
        "evidence about it. Where the name and the code point different ways, say so in reason.\n"
        "\n"
        "What the account is called is evidence and is not the answer. There is no standard "
        "chart of accounts: one called Sales is sometimes a clearing account, one called Other "
        "is sometimes most of the turnover, one called tax is as often withholding or income tax "
        "as it is VAT. Read the name in whichever language it is written and do not translate it "
        "into the nearest role."
    ),
    disqualifying=(
        # No exclusions, and the reason is worth stating: an exclusion is a fact
        # that takes a line back out of a population, and there is no out here.
        # An account this cannot place is UNCLEAR, which is a different answer
        # from "the criteria reached it and something rescued it".
        "Nothing takes an account out of this question. An account whose name and code do not "
        "say enough to place it is one you could not decide - answer UNCLEAR and say what is "
        "missing. Do not choose the nearest role to avoid answering: an account placed wrongly "
        "is summed into a figure that is then reported as the taxpayer's, and one left unplaced "
        "is reported as unplaced.",
    ),
    engaging=limbs(),
)


def role_of(verdict: LineVerdict | object) -> AccountRole:
    """The role a reading proposes, or UNCLASSIFIED.

    One function, so every caller turns a reading into a role the same way and
    the three ways of failing to name one all land in the same place:

    - a limb outside the taxonomy, which the pipeline has already dropped, so
      what arrives here is an empty ``engaged_under``;
    - ``UNCLEAR`` - the name and the code do not say enough;
    - ``NOT_ENGAGED`` - which cannot be true of an account, since every account
      is for something, and is read as the model declining rather than as an
      answer about the account.

    All three are ``UNCLASSIFIED``, which is the taxonomy's own name for an
    account nobody could place and not a failure to answer. The reason the
    reading carries is what tells them apart, and it is what an auditor reads.
    """
    label = getattr(verdict, "label", None)
    if label is not Label.ENGAGES:
        return AccountRole.UNCLASSIFIED
    return parse_role(getattr(verdict, "engaged_under", "")) or AccountRole.UNCLASSIFIED
