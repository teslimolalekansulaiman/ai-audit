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
    #: Interest, profit or another return earned on money - a kind of other
    #: income, and a role of its own because it is the other income whose
    #: treatment most often decides whether input tax can be deducted whole.
    #: Kept as a kind rather than beside it, so a rule reading other income
    #: reads it too.
    FINANCE_INCOME = "FINANCE_INCOME"
    REVENUE_CONTRA = "REVENUE_CONTRA"
    #: Goods that came back, as the books carry them on the stock side. A
    #: child of the contra above because it is one, and separate because the
    #: comparison of stock released against supplies declared needs the
    #: returns that went back into the warehouse rather than the discount
    #: allowed on an invoice.
    SALES_RETURNS_INVENTORY = "SALES_RETURNS_INVENTORY"

    # --- the tax itself
    VAT_OUTPUT = "VAT_OUTPUT"
    VAT_INPUT = "VAT_INPUT"
    VAT_PAYABLE = "VAT_PAYABLE"
    VAT_RECEIVABLE = "VAT_RECEIVABLE"
    VAT_ADJUSTMENTS = "VAT_ADJUSTMENTS"
    VAT_SUSPENSE = "VAT_SUSPENSE"
    WITHHOLDING_TAX = "WITHHOLDING_TAX"
    #: Zakat and income tax. Not VAT, and the reason the distinction is worth a
    #: role of its own: an account called ضريبة that is not the tax under audit
    #: has to be somewhere the VAT comparisons will not read it.
    ZAKAT_AND_INCOME_TAX = "ZAKAT_AND_INCOME_TAX"

    # --- what things cost
    COST_OF_SALES = "COST_OF_SALES"
    EXPENSE_OPERATING = "EXPENSE_OPERATING"
    EXPENSE_BLOCKED = "EXPENSE_BLOCKED"
    #: What the business gave away rather than consumed. A role of its own
    #: because a whole audit rule is about it and nothing else: the books are
    #: asked whether they contain gifts or samples, and an account name is the
    #: only place a trial balance ever answers that.
    GIFTS_AND_SAMPLES = "GIFTS_AND_SAMPLES"
    DEPRECIATION = "DEPRECIATION"
    #: What borrowing costs - interest, profit and the charges on financing.
    #: Not an operating expense: a comparison of the financing taken against
    #: what it cost reads these, and nothing reading operating costs should.
    FINANCE_COSTS = "FINANCE_COSTS"

    # --- working capital
    RECEIVABLES = "RECEIVABLES"
    #: Customers at home and customers abroad, which the comparison against the
    #: return has to keep apart. A receivable rises by the invoice total, tax
    #: included - but an export is zero rated, so an exporter's receivable
    #: rises by the net. Billings summed across both and put against sales
    #: plus output tax reports the tax on the exports as a shortfall.
    RECEIVABLES_DOMESTIC = "RECEIVABLES_DOMESTIC"
    RECEIVABLES_EXPORT = "RECEIVABLES_EXPORT"
    #: Money owed by the people who work there - a salary advance, a temporary
    #: imprest, a travel float. Not a customer receivable, and the distinction
    #: is load bearing: what customers were billed is read off the receivable
    #: accounts, and an employee advance filed among them is added to what the
    #: taxpayer is taken to have invoiced.
    EMPLOYEE_RECEIVABLES = "EMPLOYEE_RECEIVABLES"
    PAYABLES = "PAYABLES"
    INVENTORY = "INVENTORY"
    #: Materials and finished goods, which the comparison of stock released
    #: against supplies declared has to keep apart. Crediting raw materials
    #: moves them into production; crediting finished goods sends them out of
    #: the door. Only the second is stock that left for a customer.
    INVENTORY_RAW_MATERIALS = "INVENTORY_RAW_MATERIALS"
    INVENTORY_FINISHED_GOODS = "INVENTORY_FINISHED_GOODS"
    #: Freight, duty and clearing costs sitting in the asset section until they
    #: are absorbed into the cost of the stock they belong to. Neither stock
    #: nor an expense while they are there.
    GOODS_IN_TRANSIT = "GOODS_IN_TRANSIT"
    CASH_AND_BANK = "CASH_AND_BANK"
    ADVANCES_RECEIVED = "ADVANCES_RECEIVED"
    ADVANCES_PAID = "ADVANCES_PAID"
    ACCRUALS = "ACCRUALS"
    #: Interest or profit owed on borrowing and not yet paid. A kind of accrual,
    #: kept apart so the cost of financing can be read beside the financing.
    INTEREST_PAYABLE = "INTEREST_PAYABLE"
    #: An estimate of an obligation whose amount or timing is not settled -
    #: end of service, leave, zakat. Separate from an accrual, which is a known
    #: amount for something already received, because the two answer different
    #: questions about what the books owe.
    PROVISIONS = "PROVISIONS"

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
    #: The broader role this one is a kind of, where it is a kind of one.
    #:
    #: The taxonomy is two deep and no deeper. A rule asks for the parent -
    #: every trade receivable, every kind of stock - and gets the children with
    #: it, so a rule written before a child existed keeps working when one is
    #: added. What the children buy is the cases where the parent is not
    #: precise enough to compute with: exports raise a receivable net of tax
    #: and domestic sales raise one gross, and raw materials leaving stock go
    #: into production rather than out of the door.
    #:
    #: An auditor may confirm either. A chart that does not separate them is
    #: answered at the parent and nothing is lost but the precision the file
    #: never had.
    parent: AccountRole | None = None

    @property
    def value(self) -> str:
        return self.role.value


def _spec(role, account_class, side, label, describes, parent=None) -> RoleSpec:
    return RoleSpec(role, account_class, side, label, describes, parent)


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
        AccountRole.FINANCE_INCOME,
        AccountClass.REVENUE,
        Side.CREDIT,
        "Finance income",
        "Interest, profit or another return earned on money deposited, lent or invested.",
        AccountRole.REVENUE_OTHER,
    ),
    _spec(
        AccountRole.REVENUE_CONTRA,
        AccountClass.REVENUE,
        Side.DEBIT,
        "Sales returns and discounts",
        "Amounts reducing revenue: returns, rebates, discounts allowed.",
    ),
    _spec(
        AccountRole.SALES_RETURNS_INVENTORY,
        AccountClass.REVENUE,
        Side.DEBIT,
        "Sales returns, on the stock side",
        "Goods that came back, as the books put them back into stock. The kind "
        "of return the comparison of stock released against supplies declared "
        "adds back, as distinct from a discount allowed on an invoice.",
        AccountRole.REVENUE_CONTRA,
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
        AccountRole.ZAKAT_AND_INCOME_TAX,
        AccountClass.EXPENSE,
        Side.DEBIT,
        "Zakat and income tax",
        "Zakat, income tax and their provisions. Not VAT, and kept apart for "
        "the reason withholding is: an account called ضريبة that is not the tax "
        "under audit must not be read into the VAT comparisons.",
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
        AccountRole.GIFTS_AND_SAMPLES,
        AccountClass.EXPENSE,
        Side.DEBIT,
        "Gifts and samples",
        "What the business gave away rather than consumed - a gift, a free "
        "sample, a promotional giveaway. Whether a deemed supply arises is the "
        "law's question; this says which accounts to put it to.",
    ),
    _spec(
        AccountRole.DEPRECIATION,
        AccountClass.EXPENSE,
        Side.DEBIT,
        "Depreciation and amortisation",
        "A charge against assets held, carrying no VAT of its own.",
    ),
    _spec(
        AccountRole.FINANCE_COSTS,
        AccountClass.EXPENSE,
        Side.DEBIT,
        "Finance costs",
        "Interest, profit and charges paid for money borrowed or financed.",
    ),
    _spec(
        AccountRole.RECEIVABLES,
        AccountClass.ASSET,
        Side.DEBIT,
        "Trade receivables",
        "What customers owe. The other side of a sale that has not been paid.",
    ),
    _spec(
        AccountRole.RECEIVABLES_DOMESTIC,
        AccountClass.ASSET,
        Side.DEBIT,
        "Trade receivables - domestic customers",
        "Customers in the Kingdom, whose invoices carry output tax, so the "
        "receivable rises by the total including it.",
        AccountRole.RECEIVABLES,
    ),
    _spec(
        AccountRole.RECEIVABLES_EXPORT,
        AccountClass.ASSET,
        Side.DEBIT,
        "Trade receivables - customers abroad",
        "Customers outside the Kingdom. An export is zero rated, so the "
        "receivable rises by the net - which is why the two are not summed "
        "before being put against sales plus the tax on them.",
        AccountRole.RECEIVABLES,
    ),
    _spec(
        AccountRole.EMPLOYEE_RECEIVABLES,
        AccountClass.ASSET,
        Side.DEBIT,
        "Owed by employees",
        "A salary advance, a temporary imprest, a travel float. A receivable, "
        "and not a customer's: what customers were billed is read off the trade "
        "accounts, and an employee advance among them is added to what the "
        "taxpayer is taken to have invoiced.",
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
        AccountRole.INVENTORY_RAW_MATERIALS,
        AccountClass.ASSET,
        Side.DEBIT,
        "Inventory - raw materials",
        "Materials waiting to be made into something. Credited when they go "
        "into production, which is not stock leaving for a customer.",
        AccountRole.INVENTORY,
    ),
    _spec(
        AccountRole.INVENTORY_FINISHED_GOODS,
        AccountClass.ASSET,
        Side.DEBIT,
        "Inventory - finished goods",
        "Stock ready to sell. Credited when it goes out of the door, which is "
        "the movement a supply is expected to stand behind.",
        AccountRole.INVENTORY,
    ),
    _spec(
        AccountRole.GOODS_IN_TRANSIT,
        AccountClass.ASSET,
        Side.DEBIT,
        "Goods in transit and landed costs",
        "Freight, duty and clearing charges held in the asset section until "
        "they are absorbed into the cost of the stock they belong to. Neither "
        "stock nor an expense while they sit there.",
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
        AccountRole.INTEREST_PAYABLE,
        AccountClass.LIABILITY,
        Side.CREDIT,
        "Interest payable",
        "Interest or profit owed on borrowing and not yet paid.",
        AccountRole.ACCRUALS,
    ),
    _spec(
        AccountRole.PROVISIONS,
        AccountClass.LIABILITY,
        Side.CREDIT,
        "Provisions",
        "An estimate of an obligation whose amount or timing is not settled - "
        "end of service, leave, zakat. An accrual is a known amount for "
        "something already received; this is not, and the two answer different "
        "questions about what the books owe.",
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


#: For every role that has kinds, the kinds. Built from the specs so a new child
#: is a one-line change in one place and every rule that asks for its parent
#: picks it up.
_CHILDREN: dict[AccountRole, tuple[AccountRole, ...]] = {}
for _spec_entry in ROLES:
    if _spec_entry.parent is not None:
        _CHILDREN[_spec_entry.parent] = (*_CHILDREN.get(_spec_entry.parent, ()), _spec_entry.role)


def family(*roles: AccountRole) -> frozenset[AccountRole]:
    """The roles asked for, and every kind of them.

    A rule asks for what it means - every trade receivable, every kind of stock
    - and does not have to know which kinds exist. This is the whole reason the
    taxonomy has two levels: a rule written when ``RECEIVABLES`` was the only
    receivable role keeps reading every receivable when an auditor starts
    separating exports from domestic sales, instead of silently reading none.

    Asking for a child is asking for that child alone. A rule that needs the
    domestic half of a receivables balance - because those are the ones that
    carry tax - asks for ``RECEIVABLES_DOMESTIC`` and gets exactly the accounts
    an auditor confirmed as domestic. It does not get the ones still sitting at
    the parent, because those are the ones nobody has separated yet, and a rule
    that quietly counted them as domestic would report a number the file does
    not support.
    """
    return frozenset({role for requested in roles for role in (requested, *_CHILDREN.get(requested, ()))})


def parent_of(role: AccountRole) -> AccountRole | None:
    """The broader role this one is a kind of, where it is a kind of one."""
    return _BY_ROLE[role].parent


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
