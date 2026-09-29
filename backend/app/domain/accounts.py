"""What an account in a taxpayer's books is for.

A trial balance is a list of names and numbers, and nothing about the list says
what any of it means. There is no standard chart of accounts: one taxpayer's
`4100 - Sales` is their trading revenue and another's is a clearing account that
nets to nothing, one calls VAT on purchases `Input VAT` and the next calls it
`1440 - ضريبة المدخلات`, and an account named `Other income` is sometimes most of
the turnover. Every reconciliation that reads the books rests on knowing which
is which, and nothing in the file reliably says.

So this module declares the vocabulary and nothing else. It does not decide what
an account is - that is proposed by a model, corrected by an auditor, and
confirmed by them before anything relies on it. What is here is the closed set
of answers they may give, so that a role stored against an account is one the
engine understands rather than free text that reads well and means nothing.

Deliberately wider than the checks that need it today. The first caller is the
trial balance work, but a classification of a taxpayer's accounts is worth
having for reconciliation, for sampling, for deciding which ledger to ask for,
and for questions nobody has written yet - and a taxonomy cut down to the rules
of the moment would have to be re-confirmed with every taxpayer the moment one
more question was asked. Adding a role later is cheap; asking a taxpayer's
auditor to re-map a chart of accounts is not.

Three things each role carries, and all three are accounting rather than VAT:

    class           where the account sits in the statements
    natural balance which side it ordinarily stands on, so a revenue account in
                    debit can be noticed without anybody deciding it is wrong
    label           what an auditor calls it

Nothing here is KSA-specific except where the tax itself is, and nothing here
knows any accounting system's export format.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class AccountClass(StrEnum):
    """Where an account sits in the statements. The universal five."""

    ASSET = "ASSET"
    LIABILITY = "LIABILITY"
    EQUITY = "EQUITY"
    REVENUE = "REVENUE"
    EXPENSE = "EXPENSE"


class Side(StrEnum):
    """The side an account ordinarily stands on."""

    DEBIT = "DEBIT"
    CREDIT = "CREDIT"


class AccountRole(StrEnum):
    """What an account is for.

    One flat set rather than a tree, because an auditor picks one of these from
    a list and a tree would make them navigate to it. The class each belongs to
    is a property of the role, held in :data:`ROLES`.
    """

    # --- revenue
    REVENUE_TRADING = "REVENUE_TRADING"
    REVENUE_OTHER = "REVENUE_OTHER"
    REVENUE_CONTRA = "REVENUE_CONTRA"

    # --- the tax itself
    VAT_OUTPUT = "VAT_OUTPUT"
    VAT_INPUT = "VAT_INPUT"
    VAT_PAYABLE = "VAT_PAYABLE"
    VAT_RECEIVABLE = "VAT_RECEIVABLE"
    VAT_ADJUSTMENTS = "VAT_ADJUSTMENTS"
    VAT_SUSPENSE = "VAT_SUSPENSE"
    WITHHOLDING_TAX = "WITHHOLDING_TAX"

    # --- what things cost
    COST_OF_SALES = "COST_OF_SALES"
    EXPENSE_OPERATING = "EXPENSE_OPERATING"
    EXPENSE_BLOCKED = "EXPENSE_BLOCKED"
    DEPRECIATION = "DEPRECIATION"

    # --- working capital
    RECEIVABLES = "RECEIVABLES"
    PAYABLES = "PAYABLES"
    INVENTORY = "INVENTORY"
    CASH_AND_BANK = "CASH_AND_BANK"
    ADVANCES_RECEIVED = "ADVANCES_RECEIVED"
    ADVANCES_PAID = "ADVANCES_PAID"
    ACCRUALS = "ACCRUALS"

    # --- what the business is built on
    FIXED_ASSETS = "FIXED_ASSETS"
    ACCUMULATED_DEPRECIATION = "ACCUMULATED_DEPRECIATION"
    WORK_IN_PROGRESS = "WORK_IN_PROGRESS"
    INTANGIBLE_ASSETS = "INTANGIBLE_ASSETS"

    # --- financing and ownership
    LOANS_AND_BORROWINGS = "LOANS_AND_BORROWINGS"
    RELATED_PARTY = "RELATED_PARTY"
    EQUITY_CAPITAL = "EQUITY_CAPITAL"
    RETAINED_EARNINGS = "RETAINED_EARNINGS"

    # --- the ones that look like something they are not
    CLEARING_SUSPENSE = "CLEARING_SUSPENSE"
    INTERCOMPANY = "INTERCOMPANY"

    #: Not a failure to answer - an answer. An auditor who cannot tell what an
    #: account is says so, and every figure computed from the books reports how
    #: much of them sat here. A role guessed to avoid this is worse than this.
    UNCLASSIFIED = "UNCLASSIFIED"


@dataclass(frozen=True, slots=True)
class RoleSpec:
    """One role, and the three things every caller needs to know about it."""

    role: AccountRole
    account_class: AccountClass
    natural_side: Side
    label: str
    #: What the role covers, in the words the proposal and the screen both use.
    #: One sentence: a picker that explains itself is a picker an auditor can
    #: disagree with.
    describes: str

    @property
    def value(self) -> str:
        return self.role.value


def _spec(role, account_class, side, label, describes) -> RoleSpec:
    return RoleSpec(role, account_class, side, label, describes)


#: Every role, in the order an auditor reads a set of accounts: what the
#: business earned, what it owes in tax, what it spent, what it is owed and
#: owes, what it owns, how it is funded, and what has not been decided.
ROLES: tuple[RoleSpec, ...] = (
    _spec(
        AccountRole.REVENUE_TRADING,
        AccountClass.REVENUE,
        Side.CREDIT,
        "Trading revenue",
        "Income from the supplies the business is in business to make.",
    ),
    _spec(
        AccountRole.REVENUE_OTHER,
        AccountClass.REVENUE,
        Side.CREDIT,
        "Other income",
        "Income outside the main trade - rent, interest, disposals, recharges. "
        "May or may not be a taxable supply, which is why it is kept apart.",
    ),
    _spec(
        AccountRole.REVENUE_CONTRA,
        AccountClass.REVENUE,
        Side.DEBIT,
        "Sales returns and discounts",
        "Amounts reducing revenue: returns, rebates, discounts allowed.",
    ),
    _spec(
        AccountRole.VAT_OUTPUT,
        AccountClass.LIABILITY,
        Side.CREDIT,
        "Output VAT control",
        "VAT charged on supplies made, as the books record it.",
    ),
    _spec(
        AccountRole.VAT_INPUT,
        AccountClass.ASSET,
        Side.DEBIT,
        "Input VAT control",
        "VAT incurred on purchases, as the books record it.",
    ),
    _spec(
        AccountRole.VAT_PAYABLE,
        AccountClass.LIABILITY,
        Side.CREDIT,
        "VAT payable to the authority",
        "The net position owed after output and input are set against each other.",
    ),
    _spec(
        AccountRole.VAT_RECEIVABLE,
        AccountClass.ASSET,
        Side.DEBIT,
        "VAT reclaimable from the authority",
        "The net position owed to the taxpayer, where the books carry it separately.",
    ),
    _spec(
        AccountRole.VAT_ADJUSTMENTS,
        AccountClass.LIABILITY,
        Side.DEBIT,
        "VAT adjustments",
        "Corrections to the tax after it was first posted - a credit note, a bad debt relief, an "
        "apportionment, a prior-period correction. The net position the books carry is the output "
        "tax less the input tax and less these, so an account kept here and not read is a "
        "difference against the return that nothing explains.",
    ),
    _spec(
        AccountRole.VAT_SUSPENSE,
        AccountClass.LIABILITY,
        Side.CREDIT,
        "VAT suspense or clearing",
        "VAT posted somewhere temporary - unallocated, in transit, or awaiting a decision.",
    ),
    _spec(
        AccountRole.WITHHOLDING_TAX,
        AccountClass.LIABILITY,
        Side.CREDIT,
        "Withholding tax",
        "Tax withheld on payments. Not VAT, and must not be read as it.",
    ),
    _spec(
        AccountRole.COST_OF_SALES,
        AccountClass.EXPENSE,
        Side.DEBIT,
        "Cost of sales",
        "What the goods or services sold cost to provide.",
    ),
    _spec(
        AccountRole.EXPENSE_OPERATING,
        AccountClass.EXPENSE,
        Side.DEBIT,
        "Operating expenses",
        "Running costs of the business generally.",
    ),
    _spec(
        AccountRole.EXPENSE_BLOCKED,
        AccountClass.EXPENSE,
        Side.DEBIT,
        "Expenses with restricted input tax",
        "Costs on which input tax is restricted or blocked - entertainment, "
        "certain motor vehicles, employee benefits. Whether it is blocked is the "
        "law's question; this says only which accounts to look at.",
    ),
    _spec(
        AccountRole.DEPRECIATION,
        AccountClass.EXPENSE,
        Side.DEBIT,
        "Depreciation and amortisation",
        "A charge against assets held, carrying no VAT of its own.",
    ),
    _spec(
        AccountRole.RECEIVABLES,
        AccountClass.ASSET,
        Side.DEBIT,
        "Trade receivables",
        "What customers owe. The other side of a sale that has not been paid.",
    ),
    _spec(
        AccountRole.PAYABLES,
        AccountClass.LIABILITY,
        Side.CREDIT,
        "Trade payables",
        "What the business owes suppliers.",
    ),
    _spec(
        AccountRole.INVENTORY,
        AccountClass.ASSET,
        Side.DEBIT,
        "Inventory",
        "Stock held. A rise explains purchases that did not become sales.",
    ),
    _spec(
        AccountRole.CASH_AND_BANK,
        AccountClass.ASSET,
        Side.DEBIT,
        "Cash and bank",
        "Money held, in whatever account or till.",
    ),
    _spec(
        AccountRole.ADVANCES_RECEIVED,
        AccountClass.LIABILITY,
        Side.CREDIT,
        "Advances received and deferred revenue",
        "Money taken before the supply. The tax point can fall on the payment "
        "rather than on the invoice, so this is where timing questions live.",
    ),
    _spec(
        AccountRole.ADVANCES_PAID,
        AccountClass.ASSET,
        Side.DEBIT,
        "Advances paid and prepayments",
        "Money paid before the supply is received.",
    ),
    _spec(
        AccountRole.ACCRUALS,
        AccountClass.LIABILITY,
        Side.CREDIT,
        "Accruals and provisions",
        "Amounts recognised before an invoice exists. Rarely carries VAT.",
    ),
    _spec(
        AccountRole.FIXED_ASSETS,
        AccountClass.ASSET,
        Side.DEBIT,
        "Fixed assets",
        "Property, plant, equipment and vehicles held for use rather than resale.",
    ),
    _spec(
        AccountRole.ACCUMULATED_DEPRECIATION,
        AccountClass.ASSET,
        Side.CREDIT,
        "Accumulated depreciation",
        "The charge taken against fixed assets to date. An asset account that "
        "stands in credit, which is why it is not lumped with the assets it reduces.",
    ),
    _spec(
        AccountRole.WORK_IN_PROGRESS,
        AccountClass.ASSET,
        Side.DEBIT,
        "Capital work in progress",
        "Assets being built. Additions land here before they reach fixed assets.",
    ),
    _spec(
        AccountRole.INTANGIBLE_ASSETS,
        AccountClass.ASSET,
        Side.DEBIT,
        "Intangible assets",
        "Licences, software, goodwill and the like.",
    ),
    _spec(
        AccountRole.LOANS_AND_BORROWINGS,
        AccountClass.LIABILITY,
        Side.CREDIT,
        "Loans and borrowings",
        "Financing taken. Money in that is not consideration for a supply.",
    ),
    _spec(
        AccountRole.RELATED_PARTY,
        AccountClass.ASSET,
        Side.DEBIT,
        "Related party balances",
        "Owed to or by shareholders, directors or connected persons. Either side, "
        "and worth knowing about whichever it is.",
    ),
    _spec(
        AccountRole.EQUITY_CAPITAL,
        AccountClass.EQUITY,
        Side.CREDIT,
        "Share capital and contributions",
        "What the owners put in.",
    ),
    _spec(
        AccountRole.RETAINED_EARNINGS,
        AccountClass.EQUITY,
        Side.CREDIT,
        "Retained earnings",
        "Accumulated results of earlier periods.",
    ),
    _spec(
        AccountRole.CLEARING_SUSPENSE,
        AccountClass.ASSET,
        Side.DEBIT,
        "Clearing or suspense account",
        "A holding account that should net to nothing. Often named like a real "
        "account, and reading one as revenue is the mistake this whole "
        "classification exists to prevent.",
    ),
    _spec(
        AccountRole.INTERCOMPANY,
        AccountClass.ASSET,
        Side.DEBIT,
        "Intercompany balances",
        "Between entities of one group. Movements here are not third-party trade.",
    ),
    _spec(
        AccountRole.UNCLASSIFIED,
        AccountClass.ASSET,
        Side.DEBIT,
        "Not classified",
        "Nobody has decided what this account is. A complete answer, and a "
        "limitation every figure drawn from the books reports.",
    ),
)

_BY_ROLE: dict[AccountRole, RoleSpec] = {spec.role: spec for spec in ROLES}

#: Every role that is about the tax itself. The ones a VAT reconciliation reads
#: directly, as distinct from the ones it reads to explain a difference.
VAT_CONTROL_ROLES: frozenset[AccountRole] = frozenset(
    {
        AccountRole.VAT_OUTPUT,
        AccountRole.VAT_INPUT,
        AccountRole.VAT_PAYABLE,
        AccountRole.VAT_RECEIVABLE,
        AccountRole.VAT_ADJUSTMENTS,
        AccountRole.VAT_SUSPENSE,
    }
)

#: Roles whose movement is a candidate for the revenue a return declares. Both,
#: separately: what a business trades and what else it earns are different
#: questions, and adding them together before an auditor has looked is how a
#: disposal becomes undeclared turnover.
REVENUE_ROLES: frozenset[AccountRole] = frozenset({AccountRole.REVENUE_TRADING, AccountRole.REVENUE_OTHER})


def spec_for(role: AccountRole) -> RoleSpec:
    return _BY_ROLE[role]


def label_for(role: AccountRole) -> str:
    return _BY_ROLE[role].label


def class_of(role: AccountRole) -> AccountClass:
    return _BY_ROLE[role].account_class


def natural_side(role: AccountRole) -> Side:
    return _BY_ROLE[role].natural_side


def parse_role(value: object) -> AccountRole | None:
    """A role name as something outside the engine wrote it, or nothing.

    Returns ``None`` rather than raising and rather than guessing. A model that
    answers ``REVENUE`` or ``Sales Revenue`` or ``4100`` has not named a role in
    this taxonomy, and the caller turns that into UNCLASSIFIED explicitly so the
    count of what could not be classified stays visible.
    """
    text = str(value or "").strip().upper().replace(" ", "_").replace("-", "_")
    return AccountRole(text) if text in AccountRole.__members__ else None


def catalogue() -> str:
    """The taxonomy as a prompt and a picker both list it.

    One place, so the words an auditor chooses between and the words a model is
    offered are the same words. A model shown a different list from the screen
    would propose roles the auditor cannot confirm.
    """
    return "\n".join(f"{spec.value} - {spec.label}: {spec.describes}" for spec in ROLES)
