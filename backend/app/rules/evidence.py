"""Evidence-enabled rules.

These stay dormant until the taxpayer supplies the dataset they need. Until
then the executor records them as NOT_RUN, naming what is missing, so the
auditor can see what an analysis would become rather than assuming it was done.
"""

from dataclasses import dataclass
from decimal import Decimal

from ..domain.accounts import REVENUE_ROLES, AccountRole, label_for
from ..domain.documents import DocumentKind
from ..domain.money import ZERO, money, quantise
from ..domain.money import total as sum_money
from ..domain.vat_return import INPUT_VAT_BOXES
from ..investigation.enums import DatasetKind, RuleCategory, RuleStatus, Severity
from .registry import (
    ExceptionRecord,
    LedgerAccountView,
    LedgerView,
    RuleContext,
    RuleOutcome,
    RuleSpec,
    not_run,
    passed,
    rule,
)

#: Treatments a sampled invoice may evidence. Anything else is not accepted as
#: resolving the question - an unrecognised label is not evidence.
_ACCEPTED_TREATMENTS = {"EXPORT", "ZERO_RATED", "EXEMPT", "OUT_OF_SCOPE", "STANDARD_RATED"}


@dataclass(frozen=True, slots=True)
class _Movement:
    """What a group of ledger accounts moved by, and which columns said so."""

    total: Decimal
    basis: str
    accounts: int


def _confirmed(ledger: LedgerView, *roles: AccountRole) -> list[LedgerAccountView] | RuleOutcome:
    """The accounts an auditor confirmed as one of these roles, or why there are none.

    On the confirmed role, never on the account name and no longer on the type
    the file states. A chart of accounts calls the same account a dozen things,
    so matching names works for whichever taxpayer the rule was written against;
    and a type column is the taxpayer's own assertion about their own books,
    which is evidence worth reading and is not somebody at the authority having
    looked. The classification screen puts the file's stated type up as the
    proposal, so confirming a file that types its own accounts is one click -
    but it is a click, and until it happens this declines.
    """
    if not ledger.accounts:
        return not_run("The trial balance holds no accounts.")
    found = ledger.by_role(*roles)
    if found:
        return found
    if ledger.none_of(*roles):
        # Every account settled and none of them this: the books record none,
        # and that is a figure to compare rather than a reason to decline. An
        # empty list says so to the caller, which reads it as nil.
        return []

    outstanding = len(ledger.awaiting_a_role)
    # In the order the roles are declared. They arrive from a set, and a set of
    # string enums iterates in a different order in every process, so the same
    # case said "trading revenue, other income" on one run and the reverse on
    # the next.
    order = list(AccountRole)
    named = ", ".join(label_for(role).lower() for role in sorted(roles, key=order.index))
    if outstanding:
        return not_run(
            f"{outstanding} of {len(ledger.accounts)} account(s) on this trial balance have not "
            f"been confirmed as anything yet, and none of the confirmed ones is {named}. Settle "
            "the account roles and this runs."
        )
    return not_run(f"No account on this trial balance was confirmed as {named}.")


def _movement(accounts: list[LedgerAccountView]) -> _Movement | None:
    """Credits less debits across these accounts, on the strongest basis stated.

    Two bases, in order of preference. The period's own movement is what a
    return covering that period should agree with. A trial balance that states
    only closing balances still answers the question for a first period, and
    testing that is weaker than the movement and far stronger than declining -
    so the basis used is returned with the figure rather than assumed, and the
    rule reports it.

    Credits less debits, not the debit-positive convention the view's own
    ``period_movement`` uses: revenue and an output VAT control account are
    credit-natured, and the figure an auditor compares against the return is
    the credit side.

    ``None`` where the accounts exist but state neither basis - which is a
    limitation of the file to report, not an absence to read as zero.
    """
    for basis, debit, credit in (
        ("period movement", "period_debit", "period_credit"),
        ("closing balance", "closing_debit", "closing_credit"),
    ):
        stated = [a for a in accounts if getattr(a, debit) is not None or getattr(a, credit) is not None]
        if stated:
            total = sum(
                ((getattr(a, credit) or ZERO) - (getattr(a, debit) or ZERO) for a in stated),
                start=Decimal(0),
            )
            return _Movement(quantise(total), basis, len(stated))
    # Between the two: a movement the file stated already netted. It is the
    # period's movement and not a balance, so it answers this question exactly;
    # what it cannot answer is what was posted each way, and nothing here asks.
    netted = [a for a in accounts if a.period_net is not None]
    if netted:
        total = sum((-a.period_movement for a in netted), start=Decimal(0))
        return _Movement(quantise(total), "period movement, stated net", len(netted))
    return None


def _none_of(what: str) -> _Movement:
    """Nil, on a chart whose every account is confirmed and none of them is this."""
    return _Movement(
        ZERO,
        f"no account on the trial balance is {what}, and every account on it has been confirmed",
        0,
    )


class UnreadableFigure(ValueError):
    """A cell in a money column that will not read as a number."""


def _figure(data: dict, field: str) -> Decimal:
    """One money cell off an evidence row.

    Ingestion normalises these, so reaching here with something unreadable
    means the document itself carries text where a figure belongs. That is
    reported by name rather than raised: a check the auditor cannot see the
    reason for is a check they cannot act on.
    """
    raw = data.get(field)
    if raw is None or str(raw).strip() == "":
        return ZERO
    value = money(raw)
    if value is None:
        raise UnreadableFigure(f"{field} reads {str(raw)[:40]!r}")
    return value


@rule(
    RuleSpec(
        "EV-INV-001",
        "Sampled sales invoices establish the tax treatment of zero-VAT sales",
        RuleCategory.EVIDENCE,
        frozenset({DatasetKind.SALES_REGISTER, DatasetKind.SALES_INVOICE}),
        Severity.HIGH,
        "Each zero-VAT register line is matched to a supplied invoice, and the treatment it "
        "evidences is recorded. Lines with no matching invoice remain unresolved.",
        evidence_hints=(DocumentKind.SALES_INVOICE, DocumentKind.EXPORT_DOCUMENTATION),
        regulatory_tags=("zero rated", "export", "exempt"),
    )
)
def invoice_treatment(ctx: RuleContext) -> RuleOutcome:
    register = ctx.register(DatasetKind.SALES_REGISTER)
    evidence = ctx.datasets.get(DatasetKind.SALES_INVOICE)
    rows = getattr(evidence, "rows", [])

    supported: dict[str, dict] = {}
    for item in rows:
        data = item if isinstance(item, dict) else getattr(item, "data", {})
        reference = str(data.get("invoice_number") or "").strip().upper()
        treatment = str(data.get("tax_treatment") or "").strip().upper().replace(" ", "_")
        if reference and treatment in _ACCEPTED_TREATMENTS:
            supported[reference] = {
                "treatment": treatment,
                "evidence_ref": str(data.get("evidence_reference") or ""),
            }

    zero_rows = [
        r for r in register.rows if r.vat_charged is not None and r.vat_charged == 0 and r.amount_excl_vat
    ]
    if not zero_rows:
        return passed("No zero-VAT sales to establish.", evaluated=0)

    resolved, unresolved = [], []
    for row in zero_rows:
        key = (row.invoice_number or "").strip().upper()
        (resolved if key in supported else unresolved).append(row)

    resolved_value = sum_money(r.amount_excl_vat for r in resolved)
    unresolved_value = sum_money(r.amount_excl_vat for r in unresolved)
    metrics = {
        "zero_vat_lines": str(len(zero_rows)),
        "evidenced": str(len(resolved)),
        "unevidenced": str(len(unresolved)),
        "evidenced_value": str(resolved_value),
        "unevidenced_value": str(unresolved_value),
    }

    if not unresolved:
        return passed(
            f"All {len(zero_rows)} zero-VAT sales are evidenced.", evaluated=len(zero_rows), **metrics
        )

    return RuleOutcome(
        RuleStatus.EXCEPTION,
        f"{len(unresolved)} of {len(zero_rows)} zero-VAT sales remain unevidenced "
        f"(SAR {unresolved_value:,} of SAR {quantise(resolved_value + unresolved_value):,}).",
        records_evaluated=len(zero_rows),
        exceptions=[
            ExceptionRecord(
                r.reference,
                {
                    "amount_excl_vat": str(r.amount_excl_vat),
                    "description": r.description or "",
                    "treatment": "STILL UNVALIDATED",
                },
                amount=r.amount_excl_vat,
                row_id=r.row_id,
                dataset_id=register.dataset_id,
            )
            for r in unresolved
        ],
        amount_affected=unresolved_value,
        metrics=metrics,
    )


@rule(
    RuleSpec(
        "EV-INV-002",
        "Sampled invoice amounts agree with the register",
        RuleCategory.EVIDENCE,
        frozenset({DatasetKind.SALES_REGISTER, DatasetKind.SALES_INVOICE}),
        Severity.HIGH,
        "Where an invoice was supplied, its amount matches the register line.",
        evidence_hints=(DocumentKind.SALES_INVOICE,),
    )
)
def invoice_amounts(ctx: RuleContext) -> RuleOutcome:
    register = ctx.register(DatasetKind.SALES_REGISTER)
    evidence = ctx.datasets.get(DatasetKind.SALES_INVOICE)
    rows = getattr(evidence, "rows", [])
    by_reference = {(r.invoice_number or "").strip().upper(): r for r in register.rows}

    exceptions, evaluated = [], 0
    for item in rows:
        data = item if isinstance(item, dict) else getattr(item, "data", {})
        reference = str(data.get("invoice_number") or "").strip().upper()
        row = by_reference.get(reference)
        amount = data.get("amount_excl_vat")
        if row is None or amount is None:
            continue
        evaluated += 1
        try:
            supplied = _figure(data, "amount_excl_vat")
        except UnreadableFigure:
            continue  # One unreadable invoice is a gap in the sample, not a failed check.
        difference = quantise(supplied - (row.amount_excl_vat or ZERO))
        if ctx.tolerance.within_line(difference):
            continue
        exceptions.append(
            ExceptionRecord(
                reference,
                {
                    "register_amount": str(row.amount_excl_vat),
                    "invoice_amount": str(supplied),
                    "difference": str(difference),
                    "tolerance": str(ctx.tolerance.line),
                },
                amount=difference,
                row_id=row.row_id,
                dataset_id=register.dataset_id,
            )
        )

    if not evaluated:
        return not_run("No supplied invoice could be matched to a register line.")
    if not exceptions:
        return passed(f"All {evaluated} supplied invoices agree with the register.", evaluated=evaluated)
    return RuleOutcome(
        RuleStatus.EXCEPTION,
        f"{len(exceptions)} supplied invoice(s) disagree with the register.",
        records_evaluated=evaluated,
        exceptions=exceptions,
        amount_affected=sum_money(e.amount for e in exceptions),
    )


@rule(
    RuleSpec(
        "EV-TB-001",
        "Trial balance revenue agrees with declared sales",
        RuleCategory.EVIDENCE,
        frozenset({DatasetKind.VAT_RETURN, DatasetKind.TRIAL_BALANCE}),
        Severity.HIGH,
        "Revenue per the trial balance against total sales on the return.",
        evidence_hints=(DocumentKind.TRIAL_BALANCE, DocumentKind.GENERAL_LEDGER),
        regulatory_tags=("taxable supplies",),
    )
)
def trial_balance_revenue(ctx: RuleContext) -> RuleOutcome:
    vat_return = ctx.vat_return()
    ledger = ctx.ledger()
    if ledger is None:
        return not_run("No trial balance has been attached.")

    accounts = _confirmed(ledger, *REVENUE_ROLES)
    if isinstance(accounts, RuleOutcome):
        return accounts
    movement = _movement(accounts) if accounts else _none_of("revenue")
    if movement is None:
        return not_run(
            f"The {len(accounts)} revenue account(s) in the trial balance state neither a "
            "period movement nor a closing balance."
        )

    revenue = movement.total
    declared = vat_return.amount("total_sales")
    if declared is None:
        return not_run("Total sales is not present in the return.")

    # Net of what came back, as the return is. Revenue is booked gross and the
    # returns sit in their own accounts, so read alone it put a case's sales
    # returns - 292,759.43, the books' own figure - in front of an auditor as
    # sales the return had not declared, beside a reconciliation that already
    # named them. The revenue side of the returns only: the entry putting the
    # goods back into stock at cost is not revenue's to net.
    contra = ledger.revenue_contra()
    returned = _movement(contra) if contra else None
    returns = returned.total if returned is not None else ZERO
    revenue = quantise(revenue + returns)

    difference = quantise(declared - revenue)
    metrics = {
        "declared_sales": str(declared),
        "trial_balance_revenue": str(revenue),
        "sales_returns_and_discounts": str(quantise(-returns)),
        "difference": str(difference),
        "tolerance": str(ctx.tolerance.aggregate),
        # Which columns the figure came from. A trial balance stating only
        # closing balances and one stating the period's movement answer a
        # slightly different question, and an auditor reading the difference
        # has to know which was available.
        "basis": movement.basis,
        "revenue_accounts": str(movement.accounts),
    }
    if ctx.tolerance.within_aggregate(difference):
        return passed("Declared sales agree with trial balance revenue.", evaluated=1, **metrics)
    return RuleOutcome(
        RuleStatus.EXCEPTION,
        f"Declared sales differ from trial balance revenue, net of sales returns and discounts, "
        f"by SAR {abs(difference):,}.",
        records_evaluated=1,
        exceptions=[ExceptionRecord("Revenue", metrics, amount=difference)],
        amount_affected=difference,
        metrics=metrics,
    )


@rule(
    RuleSpec(
        "EV-TB-002",
        "Trial balance output VAT account agrees with the return",
        RuleCategory.EVIDENCE,
        frozenset({DatasetKind.VAT_RETURN, DatasetKind.TRIAL_BALANCE}),
        Severity.HIGH,
        "The output VAT control account against output VAT declared on the return.",
        evidence_hints=(DocumentKind.TRIAL_BALANCE, DocumentKind.GENERAL_LEDGER),
        regulatory_tags=("output vat", "vat control account"),
    )
)
def trial_balance_output_vat(ctx: RuleContext) -> RuleOutcome:
    vat_return = ctx.vat_return()
    ledger = ctx.ledger()
    if ledger is None:
        return not_run("No trial balance has been attached.")

    accounts = _confirmed(ledger, AccountRole.VAT_OUTPUT)
    if isinstance(accounts, RuleOutcome):
        return accounts
    movement = _movement(accounts) if accounts else _none_of("an output VAT control account")
    if movement is None:
        return not_run(
            f"The {len(accounts)} output VAT control account(s) in the trial balance state "
            "neither a period movement nor a closing balance."
        )

    control = movement.total
    declared = vat_return.vat("standard_rated_sales")
    if declared is None:
        return not_run("Output VAT is not present in the return.")

    difference = quantise(declared - control)
    metrics = {
        "declared_output_vat": str(declared),
        "control_account": str(control),
        "difference": str(difference),
        "tolerance": str(ctx.tolerance.aggregate),
        "basis": movement.basis,
        "control_accounts": str(movement.accounts),
    }
    if ctx.tolerance.within_aggregate(difference):
        return passed("Output VAT agrees with the control account.", evaluated=1, **metrics)
    return RuleOutcome(
        RuleStatus.EXCEPTION,
        f"Output VAT differs from the control account by SAR {abs(difference):,}.",
        records_evaluated=1,
        exceptions=[
            ExceptionRecord("Output VAT control account", metrics, amount=difference, vat_impact=difference)
        ],
        amount_affected=difference,
        vat_impact=difference,
        metrics=metrics,
    )


# ------------------------------------------------- supplies the return is silent on
@dataclass(frozen=True, slots=True)
class _Seen:
    """What one source said about income outside the trade, and on what basis."""

    #: Income found, where some was. Zero where the source was read and held none.
    found: Decimal | None
    said: str
    #: False where the source could not be read far enough to say there is none.
    looked: bool = True
    #: Whether the case holds the document at all. One that is held and not yet
    #: read is evidence on the case nobody has looked at, and a pass beside it
    #: would be the green screen working rule 2 exists to prevent; one that is
    #: not held leaves the other source as the strongest test there is.
    held: bool = True


def _deducted(vat_return) -> Decimal | None:
    """The input tax the return deducts, across every box that carries any."""
    stated = [vat_return.vat(box) for box in INPUT_VAT_BOXES]
    if all(figure is None for figure in stated):
        return None
    return quantise(sum((figure for figure in stated if figure is not None), ZERO))


def _in_the_books(ctx: RuleContext) -> _Seen:
    """Income the trial balance carries on accounts confirmed as other income."""
    ledger = ctx.ledger()
    if ledger is None:
        return _Seen(None, "no trial balance is on the case", looked=False, held=False)
    accounts = _confirmed(ledger, AccountRole.REVENUE_OTHER)
    if isinstance(accounts, RuleOutcome):
        return _Seen(None, accounts.skipped_reason or "the account roles are not settled", looked=False)
    if not accounts:
        return _Seen(
            ZERO, "no account on the trial balance is other income, and every account on it is confirmed"
        )
    movement = _movement(accounts)
    if movement is None:
        return _Seen(
            None,
            f"the {len(accounts)} other income account(s) state neither a period movement nor a "
            "closing balance",
            looked=False,
        )
    if movement.total > ZERO:
        return _Seen(
            movement.total,
            f"the trial balance carries SAR {movement.total:,} on {len(accounts)} account(s) "
            f"confirmed as other income ({movement.basis})",
        )
    unread = len(ledger.awaiting_a_role)
    if unread:
        return _Seen(
            None,
            f"the accounts confirmed as other income carry none, and {unread} account(s) on the "
            "trial balance are not classified yet",
            looked=False,
        )
    return _Seen(
        ZERO, f"the {len(accounts)} account(s) confirmed as other income carry none ({movement.basis})"
    )


def _at_the_bank(ctx: RuleContext) -> _Seen:
    """Money the statement received for supplies the reading put outside the trade."""
    from .recon_bridges import bank_receipts

    received = bank_receipts(ctx)
    if received is None:
        return _Seen(None, "no bank statement is on the case", looked=False, held=False)
    if not received.lines:
        return _Seen(ZERO, "the statement records no money in")
    if received.outside_the_trade > ZERO:
        return _Seen(
            received.outside_the_trade,
            f"the bank received SAR {received.outside_the_trade:,} on "
            f"{received.outside_the_trade_lines} credit(s) read as payment for a supply outside "
            "the trade",
        )
    open_lines = received.unplaced_lines + received.unsorted_lines
    if open_lines:
        return _Seen(
            None,
            f"{open_lines} credit(s), SAR {quantise(received.unplaced + received.unsorted):,}, are "
            "not yet read as a supply in the trade or outside it",
            looked=False,
        )
    return _Seen(
        ZERO,
        f"none of the {received.lines} credit(s) on the statement was read as a supply outside the trade",
    )


@rule(
    RuleSpec(
        "EV-EXM-001",
        "Income outside the trade, against a return declaring no exempt supply",
        RuleCategory.EVIDENCE,
        frozenset({DatasetKind.VAT_RETURN}),
        Severity.MEDIUM,
        "Where the return declares no exempt supply and deducts input tax: the income the books "
        "carry outside the trade, and the money the bank received for supplies outside it. Whether "
        "any of it carries no tax decides whether the deduction can be whole, and it is asked "
        "rather than decided here.",
        evidence_hints=(DocumentKind.GENERAL_LEDGER, DocumentKind.TRIAL_BALANCE, DocumentKind.BANK_STATEMENT),
        regulatory_tags=("exempt supplies", "input tax"),
    )
)
def income_outside_the_trade(ctx: RuleContext) -> RuleOutcome:
    """Supplies besides the trade, on a return that declares none of them exempt.

    A business that earns interest on its deposits, lets a property or sells an
    asset makes supplies besides the one it trades in, and a supply carrying no
    tax is the one fact that stops input tax being deducted whole. A return that
    declares no exempt supply and deducts every riyal of input tax is a return
    filed on the footing that there is none - and the books and the bank can say
    whether income outside the trade exists to put that footing to the test.

    Detected, never decided. Which of these supplies is exempt is the law's
    question about each of them, and how a deduction is divided once one is
    exempt is a method the regulation states and the corpus does not yet hold -
    so no figure of tax is computed, and the finding is the question. The
    amount is the larger of the two sources rather than their sum, because the
    interest the books carry and the interest the bank received are one income
    seen twice.
    """
    vat_return = ctx.vat_return()
    exempt = vat_return.amount("exempt_sales")
    if exempt is None:
        return not_run("The return does not state exempt sales, so whether it declares any cannot be read.")
    deducted = _deducted(vat_return)
    if deducted is None or deducted <= ZERO:
        return not_run(
            "The return deducts no input tax, so no deduction turns on whether any supply is exempt."
        )
    metrics = {"exempt_sales_declared": str(exempt), "input_tax_deducted": str(deducted)}
    if exempt != ZERO:
        return passed(
            f"The return declares exempt supplies of SAR {exempt:,}, so its deduction is not claimed "
            "as though every supply were taxed. How the input tax was divided between them is not "
            "tested here.",
            evaluated=1,
            **metrics,
        )

    books, bank = _in_the_books(ctx), _at_the_bank(ctx)
    sources = (books, bank)
    metrics |= {"books": books.said, "bank": bank.said}
    found = [(name, seen) for name, seen in (("Books", books), ("Bank", bank)) if seen.found]
    looked = [seen for seen in sources if seen.looked]
    if not found:
        unread = [seen for seen in sources if seen.held and not seen.looked]
        if unread or not looked:
            return not_run(
                "Whether there is income outside the trade cannot be said yet: "
                + "; ".join(seen.said for seen in sources)
                + "."
            )
        return passed(
            "No income outside the trade was found: " + "; ".join(seen.said for seen in sources) + ".",
            evaluated=len(looked),
            **metrics,
        )

    largest = max(seen.found for _, seen in found)
    said = " and ".join(seen.said for _, seen in found)
    return RuleOutcome(
        RuleStatus.WARNING,
        f"The return declares no exempt supply and deducts SAR {deducted:,} of input tax in full, "
        f"while {said}. Whether any of it is a supply carrying no tax is what decides whether the "
        "deduction can be whole: ask what the income is.",
        records_evaluated=len(looked),
        exceptions=[
            ExceptionRecord(
                f"{name} - income outside the trade",
                {"found": str(seen.found), "basis": seen.said, **metrics},
                amount=seen.found,
            )
            for name, seen in found
        ],
        amount_affected=largest,
        metrics=metrics,
    )
