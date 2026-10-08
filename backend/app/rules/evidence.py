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
    named = ", ".join(label_for(role).lower() for role in roles)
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

    difference = quantise(declared - revenue)
    metrics = {
        "declared_sales": str(declared),
        "trial_balance_revenue": str(revenue),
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
        f"Declared sales differ from trial balance revenue by SAR {abs(difference):,}.",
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
