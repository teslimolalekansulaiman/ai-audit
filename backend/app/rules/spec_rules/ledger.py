"""Registers against the general ledger - REC-GL-*, REC-REV-*, REC-EXP-*.

The third corner of the triangle. The return says one thing, the registers say
another, and the ledger is where the business actually recorded the money. Two
of the three agreeing is common; all three agreeing is what compliance looks
like, and the pair that disagrees tells you where the error was introduced.

Finding the accounts is the whole difficulty. There is no standard chart of
accounts in KSA and no code that reliably means "output VAT", so every rule
here locates its accounts by name and reports honestly when it cannot. A rule
that guessed at an account and reconciled against the wrong balance would
produce a confident number that is simply about something else - which is worse
than reporting that the account could not be identified.

Sign convention: output VAT is a liability, so the ledger carries it as a
credit; input VAT is a receivable, carried as a debit. ``period_movement`` is
debits less credits, so an output VAT movement is negative and is compared on
its absolute value.
"""

from __future__ import annotations

from decimal import Decimal

from ...domain.accounts import REVENUE_ROLES
from ...investigation.enums import DatasetKind
from ..engine import Failure, Outcome, failures, not_run, passed
from ..registry import LedgerAccountView, LedgerView, RegisterView, RuleContext
from ..rulebook import SpecRule, implements
from .support import (
    described,
    is_exempt,
    is_out_of_scope,
    is_standard_rated,
    is_zero_rated,
    money_or_zero,
    sar,
)

ZERO = Decimal("0.00")

#: How each kind of account is recognised. Names, because codes vary by chart.
#:
#: The three sets are kept disjoint on purpose. "VAT payable" is the control
#: account, and having it in the output set as well made every chart that
#: carries both count the control balance as output VAT and reconcile against
#: roughly double what was charged - a confident number about the wrong thing.
OUTPUT_VAT_WORDS = ("output vat", "vat output", "output tax", "sales tax payable", "ضريبة المخرجات")
INPUT_VAT_WORDS = ("input vat", "vat receivable", "vat input", "vat recoverable", "ضريبة المدخلات")
CONTROL_WORDS = ("vat payable", "vat control", "vat liability", "vat clearing", "ضريبة مستحقة")
VAT_CONTROL_WORDS = OUTPUT_VAT_WORDS + INPUT_VAT_WORDS + CONTROL_WORDS
REVENUE_WORDS = ("revenue", "sales", "turnover", "income", "إيرادات", "مبيعات")
EXPENSE_WORDS = ("expense", "purchase", "cost of", "cogs", "مصروف", "مشتريات")


@implements("REC-GL-001", fault="Output VAT account does not match the sales register")
def rec_gl_001(ctx: RuleContext, rule: SpecRule) -> Outcome:
    """The output VAT account moved by what the sales register charged."""
    ledger, sales = _ledger_and_register(ctx, DatasetKind.SALES_REGISTER)
    if isinstance(ledger, Outcome):
        return ledger

    accounts, fallback = _output_accounts(ledger)
    if not accounts:
        return _no_account(ledger, "output VAT", OUTPUT_VAT_WORDS + CONTROL_WORDS)

    movement = abs(_movement(accounts))
    charged = sum((money_or_zero(row.vat_charged) for row in sales.rows), ZERO)
    return _compare(
        rule,
        ledger_figure=movement,
        register_figure=charged,
        label="Output VAT",
        accounts=accounts,
        register="the sales register",
        extra=fallback,
        note=(
            "Settlements to ZATCA and prior-period adjustments also move this account; a difference "
            "here is a question to put to the taxpayer, not yet a misstatement."
        ),
    )


@implements("REC-GL-002", fault="Input VAT account does not match the purchase register")
def rec_gl_002(ctx: RuleContext, rule: SpecRule) -> Outcome:
    """The input VAT account moved by what the purchase register recovered."""
    ledger, purchases = _ledger_and_register(ctx, DatasetKind.PURCHASE_REGISTER)
    if isinstance(ledger, Outcome):
        return ledger

    accounts = ledger.find(*INPUT_VAT_WORDS)
    if not accounts:
        return _no_account(ledger, "input VAT", INPUT_VAT_WORDS)

    movement = abs(_movement(accounts))
    recoverable = ZERO
    for row in purchases.rows:
        if row.recoverable_flag is False:
            continue
        recoverable += money_or_zero(row.vat_charged) - money_or_zero(row.non_recoverable_amount)

    return _compare(
        rule,
        ledger_figure=movement,
        register_figure=recoverable,
        label="Input VAT",
        accounts=accounts,
        register="the purchase register",
        note="Reversals of previously claimed VAT also move this account.",
    )


@implements("REC-GL-003", fault="VAT payable balance does not reconcile")
def rec_gl_003(ctx: RuleContext, rule: SpecRule) -> Outcome:
    """The VAT payable balance is output less input, less what was paid.

    Exact: this is arithmetic within one ledger, between accounts closed off
    against each other. The reconciling items - payments to ZATCA and
    prior-period adjustments - are named in the ledger too, so where they can
    be found they are brought in rather than being an allowance to hide behind.
    """
    ledger = ctx.ledger()
    if ledger is None:
        return not_run("No trial balance has been attached.")
    if ctx.vat_return() is None:
        return not_run("No VAT return has been attached.")

    output = ledger.find(*OUTPUT_VAT_WORDS)
    inputs = ledger.find(*INPUT_VAT_WORDS)
    classified = {id(account) for account in output + inputs}
    payable = [account for account in ledger.find(*CONTROL_WORDS) if id(account) not in classified]
    if not payable:
        return _no_account(ledger, "VAT payable / VAT control", ("vat payable", "vat control"))
    if not output and not inputs:
        return not_run(
            "The trial balance names a VAT payable account but neither an output nor an input VAT "
            "account, so the balance cannot be decomposed."
        )

    balance = abs(_closing(payable))
    output_total = abs(_movement(output)) if output else ZERO
    input_total = abs(_movement(inputs)) if inputs else ZERO
    payments = ledger.find("zatca", "vat paid", "vat settlement", "هيئة الزكاة")
    settled = abs(_movement(payments)) if payments else ZERO

    expected = output_total - input_total - settled
    difference = balance - expected
    if rule.tolerance.allows(difference, abs(expected)):
        return passed(
            len(payable),
            balance=str(balance),
            output=str(output_total),
            input=str(input_total),
            settled=str(settled),
        )

    return failures(
        [
            Failure(
                description=(
                    "The VAT payable account does not hold what the ledger's own VAT movements "
                    f"come to. It closes at {sar(balance)}, while {sar(output_total)} of output VAT "
                    f"less {sar(input_total)} of input VAT less {sar(settled)} paid over to ZATCA "
                    f"gives {sar(expected)}, which is {sar(abs(difference))} apart. These are accounts "
                    "closed off against each other inside one ledger, so the balance is the "
                    "arithmetic of the other three; a gap is an entry posted to the control "
                    "account that none of them explains."
                ),
                evidence_ref=_names(payable),
                amount_sar=abs(difference),
                detail=described(
                    [
                        ("closing balance", balance),
                        ("output vat movement", output_total),
                        ("input vat movement", input_total),
                        ("settled to zatca", settled),
                        ("computes to", expected),
                    ]
                ),
                row_id=payable[0].row_id,
            )
        ],
        len(payable),
    )


@implements("REC-GL-004", fault="Manual entry posted to a VAT control account")
def rec_gl_004(ctx: RuleContext, rule: SpecRule) -> Outcome:
    """Nothing was posted to a VAT control account by hand.

    A manual journal straight into VAT control is how a reconciliation is made
    to balance without the underlying transactions changing - the single most
    direct way to move the VAT figure without touching a register.

    A trial balance carries balances, not the journals that produced them, so
    this cannot be answered from it. Saying so is the honest result: reporting
    a pass would be asserting an absence this document could not show.
    """
    ledger = ctx.ledger()
    if ledger is None:
        return not_run("No trial balance has been attached.")

    controls = ledger.find(*VAT_CONTROL_WORDS)
    if not controls:
        return _no_account(ledger, "VAT control", VAT_CONTROL_WORDS)

    return not_run(
        f"{len(controls)} VAT control account(s) were identified ({_names(controls)}), but a trial "
        "balance carries closing balances rather than the journal entries behind them. Whether any "
        "was posted manually requires the general ledger detail or the journal listing for the "
        "period."
    )


@implements("REC-REV-001", fault="Revenue in the ledger does not match the sales register")
def rec_rev_001(ctx: RuleContext, rule: SpecRule) -> Outcome:
    """Revenue in the ledger is the sales register's consideration, all treatments.

    All of it: taxable, zero-rated, exempt and out-of-scope revenue are one
    figure in the ledger and four in the return. Comparing only the taxable
    part would report a difference on every business that makes an exempt
    supply.
    """
    ledger, sales = _ledger_and_register(ctx, DatasetKind.SALES_REGISTER)
    if isinstance(ledger, Outcome):
        return ledger

    recorded = sum((money_or_zero(row.amount_excl_vat) for row in sales.rows), ZERO)
    if ledger.reads_anything(*REVENUE_ROLES):
        return _revenue_by_role(rule, ctx, ledger, recorded)

    # The word list is the fast path for a chart nobody has classified, and
    # only that. On a classified one it is wrong in a way no list can fix: a
    # name saying "sales" is revenue, the output VAT on sales and the cost of
    # sales alike, and on a real chart this compared the last two with the
    # register and reported the gap as revenue.
    accounts = [
        account
        for account in ledger.find(*REVENUE_WORDS)
        if not account.matches(*VAT_CONTROL_WORDS) and not account.matches("receivable", "deferred")
    ]
    if not accounts:
        return _no_account(ledger, "revenue", REVENUE_WORDS)

    booked = abs(_movement(accounts))
    return _compare(
        rule,
        ledger_figure=booked,
        register_figure=recorded,
        label="Revenue",
        accounts=accounts,
        register="the sales register",
        extra={"basis": "accounts found by name; no revenue account has been classified"},
    )


def _revenue_by_role(rule: SpecRule, ctx: RuleContext, ledger: LedgerView, recorded: Decimal) -> Outcome:
    """Revenue as the classified chart states it, against everything that should explain it.

    The accounts confirmed as revenue, net of the revenue side of what came
    back - the register is net of its returns, and the books carry them in
    accounts of their own. And exports beside the register where the case holds
    them: the books record them as revenue and a domestic register does not
    carry them, which is how the comparison of the two on the reconciliation
    screen reads the same chart.
    """
    revenue = ledger.by_role(*REVENUE_ROLES)
    contra = ledger.revenue_contra()
    booked = -_movement(revenue + contra)
    exports = ctx.exports()
    exported = exports.total_value if exports is not None and exports.total_value else ZERO
    extra = {"basis": "accounts classified as revenue, net of sales returns and discounts"}
    if contra:
        extra["sales returns and discounts"] = str(_movement(contra))
    if exported:
        extra["exports"] = str(exported)
    return _compare(
        rule,
        ledger_figure=booked,
        register_figure=recorded + exported,
        label="Revenue",
        accounts=revenue + contra,
        register="the sales register" + (" and the export declarations" if exported else ""),
        extra=extra,
    )


@implements("REC-EXP-001", fault="Expenditure in the ledger does not match purchases")
def rec_exp_001(ctx: RuleContext, rule: SpecRule) -> Outcome:
    """Expenditure in the ledger is net purchases plus the VAT that could not be recovered.

    Non-recoverable VAT is part of the cost, so the ledger figure should exceed
    the register's net by exactly that amount. Comparing against net alone
    would report a difference on every blocked expense.
    """
    ledger, purchases = _ledger_and_register(ctx, DatasetKind.PURCHASE_REGISTER)
    if isinstance(ledger, Outcome):
        return ledger

    accounts = [
        account
        for account in ledger.find(*EXPENSE_WORDS)
        if not account.matches(*VAT_CONTROL_WORDS) and not account.matches("payable", "prepaid")
    ]
    if not accounts:
        return _no_account(ledger, "expense", EXPENSE_WORDS)

    booked = abs(_movement(accounts))
    net = sum((money_or_zero(row.amount_excl_vat) for row in purchases.rows), ZERO)
    blocked = sum((money_or_zero(row.non_recoverable_amount) for row in purchases.rows), ZERO)
    return _compare(
        rule,
        ledger_figure=booked,
        register_figure=net + blocked,
        label="Expenditure",
        accounts=accounts,
        register="the purchase register",
        extra={"net purchases": str(net), "non-recoverable vat in cost": str(blocked)},
    )


@implements("REC-EXP-002", fault="Recoverable VAT sitting inside an expense account")
def rec_exp_002(ctx: RuleContext, rule: SpecRule) -> Outcome:
    """Recoverable VAT is not also sitting inside an expense account.

    The double count: VAT reclaimed from ZATCA and simultaneously carried as a
    cost. It inflates expenditure and understates profit, and it shows up as an
    expense balance closer to the register's gross than to its net.
    """
    ledger, purchases = _ledger_and_register(ctx, DatasetKind.PURCHASE_REGISTER)
    if isinstance(ledger, Outcome):
        return ledger

    accounts = [
        account
        for account in ledger.find(*EXPENSE_WORDS)
        if not account.matches(*VAT_CONTROL_WORDS) and not account.matches("payable", "prepaid")
    ]
    if not accounts:
        return _no_account(ledger, "expense", EXPENSE_WORDS)

    recoverable = ZERO
    for row in purchases.rows:
        if row.recoverable_flag is False:
            continue
        recoverable += money_or_zero(row.vat_charged) - money_or_zero(row.non_recoverable_amount)
    if recoverable == ZERO:
        return passed(len(accounts), recoverable_input_vat="none claimed")

    booked = abs(_movement(accounts))
    net = sum((money_or_zero(row.amount_excl_vat) for row in purchases.rows), ZERO)
    blocked = sum((money_or_zero(row.non_recoverable_amount) for row in purchases.rows), ZERO)
    expected = net + blocked
    with_vat = expected + recoverable

    to_expected = abs(booked - expected)
    to_with_vat = abs(booked - with_vat)
    if to_expected <= to_with_vat:
        return passed(len(accounts), expense_gl=str(booked), expected=str(expected))

    return failures(
        [
            Failure(
                description=(
                    "Input VAT looks to have been reclaimed and charged to expenses as well. The "
                    f"expense accounts moved {sar(booked)}, which is closer to what the purchase "
                    f"register costs including recoverable VAT ({sar(with_vat)}) than to what it "
                    f"costs excluding it ({sar(expected)}) - and {sar(recoverable)} of input VAT "
                    "was claimed on that register. VAT reclaimed from ZATCA is not a cost of the "
                    "business, so carrying it in expenses as well counts it twice: expenditure is "
                    "overstated and profit understated by that amount."
                ),
                evidence_ref=_names(accounts),
                amount_sar=recoverable,
                detail=described(
                    [
                        ("expense gl", booked),
                        ("cost excluding recoverable vat", expected),
                        ("cost including it", with_vat),
                        ("recoverable input vat", recoverable),
                    ]
                ),
                row_id=accounts[0].row_id,
            )
        ],
        len(accounts),
    )


# --------------------------------------------------------------------- helpers
def _ledger_and_register(ctx: RuleContext, kind: DatasetKind):
    ledger = ctx.ledger()
    if ledger is None:
        return not_run("No trial balance has been attached."), None
    register = ctx.register(kind)
    if register is None:
        label = "sales" if kind is DatasetKind.SALES_REGISTER else "purchase"
        return not_run(f"No {label} register has been attached."), None
    return ledger, register


def _output_accounts(ledger: LedgerView) -> tuple[list[LedgerAccountView], dict[str, str]]:
    """The accounts holding output VAT, and a note if they had to be inferred.

    A chart with a dedicated output VAT account is unambiguous. A simpler one
    posts output VAT straight to VAT payable, and reporting "no output account"
    there would be useless when the balance is plainly sitting in front of us.
    So the control account is used as a fallback - and the result says so,
    because a reconciliation against an account the rule chose for itself is
    only trustworthy if the reader knows it made that choice.
    """
    accounts = ledger.find(*OUTPUT_VAT_WORDS)
    if accounts:
        return accounts, {}
    control = [account for account in ledger.find(*CONTROL_WORDS) if not account.matches(*INPUT_VAT_WORDS)]
    if not control:
        return [], {}
    return control, {
        "account_inferred": (
            "No dedicated output VAT account exists in this chart, so the VAT control account was "
            "used. Confirm it holds output VAT alone."
        )
    }


def _movement(accounts: list[LedgerAccountView]) -> Decimal:
    return sum((account.period_movement for account in accounts), ZERO)


def _closing(accounts: list[LedgerAccountView]) -> Decimal:
    return sum((account.closing_balance for account in accounts), ZERO)


def _names(accounts: list[LedgerAccountView]) -> str:
    return ", ".join(account.reference for account in accounts[:3]) + (
        f" and {len(accounts) - 3} more" if len(accounts) > 3 else ""
    )


def _no_account(ledger: LedgerView, what: str, words: tuple[str, ...]) -> Outcome:
    """No account of this kind could be found, said plainly.

    Named rather than guessed at. The auditor can then either point the rule at
    the right account or conclude the taxpayer does not maintain one, and both
    are useful; a reconciliation against an arbitrary account is neither.
    """
    return not_run(
        f"No {what} account could be identified in the trial balance. The account names were "
        f"searched for {', '.join(repr(word) for word in words[:4])}; "
        f"{len(ledger.accounts)} account(s) were present. Confirm which account holds it."
    )


def _compare(
    rule: SpecRule,
    *,
    ledger_figure: Decimal,
    register_figure: Decimal,
    label: str,
    accounts: list[LedgerAccountView],
    register: str,
    note: str = "",
    extra: dict[str, str] | None = None,
) -> Outcome:
    """A ledger figure against a register figure, with the accounts named."""
    difference = ledger_figure - register_figure
    metrics = {
        "ledger": str(ledger_figure),
        "register": str(register_figure),
        "accounts": _names(accounts),
        **(extra or {}),
    }
    if rule.tolerance.allows(difference, abs(register_figure)):
        return passed(len(accounts), **metrics)

    tail = f" {note}" if note else ""
    return failures(
        [
            Failure(
                description=(
                    f"{label} in the ledger does not agree with {register}. The account(s) "
                    f"{_names(accounts)} moved {sar(ledger_figure)} over the period, against "
                    f"{sar(register_figure)} on the register - {sar(abs(difference))} apart. The "
                    "ledger and the register record the same transactions from two directions, so "
                    "a difference is either a posting the register does not carry or a line the "
                    f"ledger never received.{tail}"
                ),
                evidence_ref=_names(accounts),
                amount_sar=abs(difference),
                detail=described(
                    [
                        ("ledger", ledger_figure),
                        ("register", register_figure),
                        ("difference", difference),
                        ("tolerance", rule.tolerance.limit(abs(register_figure))),
                    ]
                ),
                row_id=accounts[0].row_id,
            )
        ],
        len(accounts),
        **metrics,
    )


def _treatment_totals(register: RegisterView) -> dict[str, Decimal]:
    """Consideration split by the treatment the file states."""
    totals = {"standard": ZERO, "zero": ZERO, "exempt": ZERO, "out_of_scope": ZERO, "unstated": ZERO}
    for row in register.rows:
        net = money_or_zero(row.amount_excl_vat)
        category = row.supply_category
        if is_standard_rated(category):
            totals["standard"] += net
        elif is_zero_rated(category):
            totals["zero"] += net
        elif is_exempt(category):
            totals["exempt"] += net
        elif is_out_of_scope(category):
            totals["out_of_scope"] += net
        else:
            totals["unstated"] += net
    return totals
