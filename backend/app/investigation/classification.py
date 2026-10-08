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

from dataclasses import dataclass

from ..ai.criteria import Criteria, Engager, Label, LineVerdict
from ..domain.accounts import ROLES, VAT_CONTROL_ROLES, AccountRole, family, parse_role
from . import reading_groups
from .enums import ReconciliationKind
from .questions import ACCOUNT_ROLE_QUESTION_KEY

__all__ = [
    "ACCOUNT_ROLE_QUESTION",
    "ACCOUNT_ROLE_QUESTION_KEY",
    "CAPITAL",
    "CUSTOMER_BALANCES",
    "GIVEN_AWAY",
    "GROUPINGS",
    "KINDS",
    "LABELS",
    "NOT_COMPARED",
    "RESTRICTED",
    "REVENUE",
    "STOCK",
    "UNPLACED",
    "VAT_CONTROL",
    "Grouping",
    "grouping_for",
    "grouping_of",
    "roles_for",
    "limbs",
    "regroup",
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


# --------------------------------------------------- the groups an auditor works
#
# A hundred and nineteen accounts listed one per row is a screen nobody can
# start, and forty-one headings one per role is worse: thirty-six of them hold
# nothing and the five that matter are scattered among them. So the roles are
# grouped by the comparison that reads them, because that is the auditor's actual
# question - which accounts have to be settled before the books can be put
# against the return, and what does settling them buy.


@dataclass(frozen=True, slots=True)
class Grouping:
    """One population of accounts an auditor settles in one decision."""

    #: What the group is filed under. Never a role value: a decision filed under
    #: a role would have to move the day a role is added to the group.
    key: str
    label: str
    #: What confirming this group lets run. Empty where nothing arithmetic waits
    #: on it, which is true of two of them and is said rather than dressed up.
    opens: tuple[ReconciliationKind, ...] = ()
    #: The roles that land here. A role appears in exactly one grouping.
    roles: frozenset[AccountRole] = frozenset()
    #: What the auditor is looking at, for ordering and for what may be decided.
    kind: reading_groups.Kind = reading_groups.Kind.ENGAGED
    #: Why this group matters, where the comparisons it opens do not say it.
    note: str = ""


#: Every account that could be on the revenue side of the return.
#:
#: Sales returns are here with the revenue they reduce rather than with the stock
#: they come back into, because both comparisons read them from this role and the
#: auditor's question about them - is this account a reduction of revenue - is a
#: revenue question.
REVENUE = "REVENUE"
VAT_CONTROL = "VAT_CONTROL"
#: Deliberately not ``RECEIVABLES``, which is a role. A group key and a role value
#: share one namespace once a decision is filed under either, and a collision there
#: is a decision about a group answering for a single role or the reverse.
CUSTOMER_BALANCES = "CUSTOMER_BALANCES"
STOCK = "STOCK"
CAPITAL = "CAPITAL"
#: Expenditure whose input tax may be restricted. No comparison reads it: what
#: reads it is the Article 50 question, which is put to every account's name.
RESTRICTED = "RESTRICTED"
#: What the business gave away. A different question from the one above and
#: deliberately its own group: a giveaway may be a supply the taxpayer has to
#: account for tax on, which is the output side, and restricted expenditure is
#: about a deduction on the input side. One heading over both would put two
#: arguments under one decision.
GIVEN_AWAY = "GIVEN_AWAY"
#: Classified, and nothing compares against it.
NOT_COMPARED = "NOT_COMPARED"
#: Nobody could place it - read and undecidable, read and named nothing the
#: taxonomy has, or not read at all.
UNPLACED = "UNPLACED"

GROUPINGS: tuple[Grouping, ...] = (
    Grouping(
        key=REVENUE,
        label="Revenue, other income and advances received",
        opens=(
            ReconciliationKind.BOOKS_REVENUE_VS_RETURN,
            ReconciliationKind.BOOKS_REVENUE,
            ReconciliationKind.BOOKS_OTHER_INCOME,
            # Not only the revenue comparisons. Stock released against supplies
            # declared adds sales returns back so both sides count the goods that
            # went out, and it reads them from the contra role - so this group is
            # part of what that comparison waits on, and says so rather than
            # letting an auditor settle it and wonder why nothing moved.
            ReconciliationKind.BOOKS_INVENTORY_VS_SALES,
        ),
        roles=frozenset(
            {
                AccountRole.REVENUE_TRADING,
                AccountRole.REVENUE_OTHER,
                AccountRole.FINANCE_INCOME,
                AccountRole.REVENUE_CONTRA,
                AccountRole.SALES_RETURNS_INVENTORY,
                AccountRole.ADVANCES_RECEIVED,
            }
        ),
    ),
    Grouping(
        key=VAT_CONTROL,
        label="The VAT control accounts",
        opens=(
            ReconciliationKind.BOOKS_NET_VAT,
            ReconciliationKind.BOOKS_OUTPUT_VAT,
            ReconciliationKind.BOOKS_INPUT_VAT,
        ),
        roles=frozenset(VAT_CONTROL_ROLES),
        note=(
            "An account called ضريبة or tax is as often withholding or income tax as it is VAT, "
            "and reading one of those into the VAT comparison moves a figure that has nothing to "
            "do with this audit."
        ),
    ),
    Grouping(
        key=CUSTOMER_BALANCES,
        label="What customers owe",
        opens=(ReconciliationKind.BOOKS_RECEIVABLES,),
        roles=family(AccountRole.RECEIVABLES),
        note=(
            "Separating customers abroad from customers in the Kingdom is worth doing where the "
            "chart does it: an export is zero rated, so that receivable rises by the net, and "
            "putting it against sales plus the tax on them charges it with tax it never carried."
        ),
    ),
    Grouping(
        key=STOCK,
        label="Stock, cost of sales and work in progress",
        opens=(
            ReconciliationKind.BOOKS_INVENTORY_VS_SALES,
            ReconciliationKind.BOOKS_INVENTORY,
        ),
        roles=family(AccountRole.INVENTORY)
        | {
            AccountRole.COST_OF_SALES,
            AccountRole.WORK_IN_PROGRESS,
            AccountRole.GOODS_IN_TRANSIT,
        },
        note=(
            "Raw materials and finished goods are worth separating where the chart does it. "
            "Crediting raw materials moves them into production; crediting finished goods moves "
            "them out of the door, and only the second is a release a supply should stand behind."
        ),
    ),
    Grouping(
        key=CAPITAL,
        label="Capital assets and their depreciation",
        opens=(ReconciliationKind.BOOKS_FIXED_ASSETS,),
        roles=frozenset(
            {
                AccountRole.FIXED_ASSETS,
                AccountRole.ACCUMULATED_DEPRECIATION,
                AccountRole.INTANGIBLE_ASSETS,
                AccountRole.DEPRECIATION,
            }
        ),
    ),
    Grouping(
        key=RESTRICTED,
        label="Expenditure whose input tax may be restricted",
        roles=frozenset({AccountRole.EXPENSE_BLOCKED}),
        note=(
            "No comparison reads this. What reads it is the Article 50 question, which is put to "
            "the account names themselves - and an account confirmed here is where that question "
            "starts rather than where it ends: a trial balance says what an account is called and "
            "what it moved by, and neither settles whether the tax on what is in it was "
            "recoverable."
        ),
    ),
    Grouping(
        key=GIVEN_AWAY,
        label="Gifts, samples and promotional giveaways",
        roles=frozenset({AccountRole.GIFTS_AND_SAMPLES}),
        note=(
            "Whether a deemed supply arises on what a business gives away is the law's question. "
            "This says which accounts to put it to, and no arithmetic over a trial balance will "
            "ever find them - the answer is in the names."
        ),
    ),
    Grouping(
        key=NOT_COMPARED,
        label="Classified, and no comparison against the books reads it",
        roles=frozenset(),
        kind=reading_groups.Kind.ORDINARY,
        note=(
            "Settled and counted, which is what makes the coverage figure real. An account nothing "
            "compares against is not an account nobody looked at, and the two must not read the "
            "same."
        ),
    ),
    Grouping(
        key=UNPLACED,
        label="Could not be placed",
        roles=frozenset({AccountRole.UNCLASSIFIED}),
        kind=reading_groups.Kind.UNSETTLED,
        note=(
            "An account whose name and code do not say enough, one that named a role the taxonomy "
            "does not have, and one nothing has read. All three are accounts no figure was summed "
            "from, and every figure taken from the books reports how much of them sat here - which "
            "is what stops a partial classification reading as a whole one."
        ),
    ),
)

_BY_KEY: dict[str, Grouping] = {group.key: group for group in GROUPINGS}

#: Which grouping each role lands in. Built from the table so a role can only be
#: in one, and the test below is what makes sure it is in one at all.
_OF_ROLE: dict[AccountRole, str] = {role: group.key for group in GROUPINGS for role in group.roles}

#: What each grouping is, for `reading_groups.kind_of`, which cannot derive the
#: sort of a key this module introduced.
KINDS: dict[str, reading_groups.Kind] = {group.key: group.kind for group in GROUPINGS}

#: What each grouping's heading reads, for `reading_groups.label_for`, which looks
#: a key up in three places and shows an unknown one as itself.
LABELS: dict[str, str] = {group.key: group.label for group in GROUPINGS}


def grouping_for(key: str) -> Grouping | None:
    """One grouping by its key, or nothing where the key is not one."""
    return _BY_KEY.get(key)


def roles_for(kind: ReconciliationKind) -> frozenset[AccountRole]:
    """The roles one comparison reads, from the groups that declare they open it.

    Read off this table rather than declared a second time beside the
    comparison, because a declaration beside it is the thing that drifts - and
    this one is already guarded in both directions by
    ``tests/test_the_groups_are_shaped_like_the_comparisons``: every role a
    bridge sums is in a group that names the comparison, and no group claims a
    comparison reading none of its roles. So the set this returns is the set the
    builder actually reads, checked by the build rather than by memory.

    The union across groups, because a comparison can read two of them: stock
    released against supplies declared adds sales returns back so both sides
    count the goods that went out, and that role sits with the revenue it
    reduces.
    """
    return frozenset(role for group in GROUPINGS if kind in group.opens for role in group.roles)


def grouping_of(role: AccountRole) -> str:
    """Which grouping an account confirmed as this role belongs to.

    Everything the table does not name lands in NOT_COMPARED, and that is the
    honest answer rather than a gap: an account classified as a payable, a loan or
    an equity balance is settled, and no comparison against the books reads it.
    Filing it with the accounts nobody could place would report work that was done
    as work that was not.
    """
    return _OF_ROLE.get(role, NOT_COMPARED)


#: The keys `key_of` produces that are not an answer about an account.
#:
#: Three of the four are headings written for a question about purchases, and on
#: this question they are not merely unhelpful - they are wrong in the direction
#: that matters. "Ordinary business input" and "reached by the criteria, but an
#: exception applies" both read as settled, and an account nobody placed filed
#: under a settled heading is a chart that looks classified and is not. The fourth
#: is Article 50's own key for a limb nobody established, which is a provision
#: this question has nothing to do with.
#:
#: What they all are, here, is an account the reading did not place - which is
#: what :func:`role_of` independently makes of the same readings. The two have to
#: agree, and this is the half of that agreement the grouping is responsible for.
_NOT_AN_ANSWER: frozenset[str] = frozenset(
    {
        reading_groups.ENGAGED_UNPLACED,
        reading_groups.ENGAGED,
        reading_groups.ORDINARY,
        reading_groups.RESCUED,
    }
)


def regroup(key: str, reading: object | None = None) -> str:
    """The hook `reading_groups.assemble` calls: a role's key becomes a grouping's.

    Three things arrive here:

    - a role value, because the roles are this question's declared limbs. It maps
      to the grouping that reads it.
    - a key that is not an answer about an account - see :data:`_NOT_AN_ANSWER`.
      All of them are accounts nobody placed, and they are filed as such rather
      than under a heading that reads as settled.
    - ``UNCLEAR`` or ``UNREAD``, which pass straight through. Both are accounts no
      figure was summed from, so both are unsettled, and they are kept apart
      because they are different work: one is an account somebody has to look at
      and the other is an account nothing has looked at yet. Folding them together
      would hide which.
    """
    if key in _NOT_AN_ANSWER:
        return UNPLACED
    role = parse_role(key)
    return grouping_of(role) if role is not None else key
