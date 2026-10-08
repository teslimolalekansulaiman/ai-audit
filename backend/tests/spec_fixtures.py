"""Builders for rule tests.

Constructed data rather than the demo pack: a rule's behaviour should be stated
by the test, not inferred from whatever the generator happened to plant. Every
builder starts from a clean, internally consistent document, so a test names
only the thing it is about and everything else is known to be right.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from app.domain.money import MaterialityPolicy, TolerancePolicy
from app.investigation.enums import CLEAN_STATUSES, DatasetKind, RuleStatus
from app.rules.engine import run
from app.rules.registry import (
    BankLineView,
    BankView,
    CustomsLineView,
    CustomsView,
    LedgerAccountView,
    LedgerView,
    RegisterView,
    ReturnView,
    RowView,
    RuleContext,
)

PERIOD = (date(2025, 1, 1), date(2025, 3, 31))


def row(number: str | None = "INV-0001", **kwargs) -> RowView:
    """One clean standard-rated line: 1000 net, 150 VAT, 1150 gross."""
    defaults = dict(
        row_id=None,
        row_number=2,
        invoice_number=number,
        invoice_date=date(2025, 1, 15),
        counterparty_tax_id="300000000000003",
        counterparty_name="Acme Trading",
        description="Goods",
        amount_excl_vat=Decimal("1000.00"),
        vat_charged=Decimal("150.00"),
        total_incl_vat=Decimal("1150.00"),
        implied_vat_rate=Decimal("0.15"),
        original_invoice_number=None,
        supply_category="Standard rated",
        vat_rate=Decimal("0.15"),
        payment_status=None,
        recoverable_flag=None,
        non_recoverable_amount=None,
        gl_account=None,
    )
    defaults.update(kwargs)
    return RowView(**defaults)


def credit_note(number="CN-0001", against="INV-0001", **kwargs) -> RowView:
    """A note reducing an invoice, carried as negative amounts."""
    defaults = dict(
        invoice_number=number,
        original_invoice_number=against,
        amount_excl_vat=Decimal("-1000.00"),
        vat_charged=Decimal("-150.00"),
        total_incl_vat=Decimal("-1150.00"),
    )
    defaults.update(kwargs)
    return row(**defaults)


def register(rows, kind=DatasetKind.SALES_REGISTER) -> RegisterView:
    """A register with its totals, computed the way ingestion computes them.

    The totals were left at zero here for a long time, which quietly meant every
    test comparing a register against a return was comparing against nothing.
    A credit note reduces the population rather than adding to it, which is what
    ``contributes`` decides, so the sum has to go through it.
    """
    lines = list(rows)
    return RegisterView(
        dataset_id=None,
        kind=kind,
        rows=lines,
        total_amount=_total(r.contributes(r.amount_excl_vat) for r in lines),
        total_vat=_total(r.contributes(r.vat_charged) for r in lines),
        total_gross=_total(r.contributes(r.total_incl_vat) for r in lines),
    )


def _total(values) -> Decimal:
    return sum((value for value in values if value is not None), Decimal("0.00"))


def vat_return(*, amounts=None, vats=None, period=PERIOD) -> ReturnView:
    """A return stating whatever the test needs it to state.

    Defaults to the single standard-rated invoice ``row()`` produces, so a test
    about a mismatch changes one number rather than building the whole form.
    """
    return ReturnView(
        dataset_id=None,
        amounts={"standard_rated_sales": Decimal("1000.00"), **(amounts or {})},
        vats={"standard_rated_sales": Decimal("150.00"), **(vats or {})},
        period_from=period[0],
        period_to=period[1],
    )


def bank_line(**kwargs) -> BankLineView:
    defaults = dict(
        row_id=None,
        row_number=2,
        transaction_date=date(2025, 1, 20),
        description="Payment INV-0001",
        counterparty_ref=None,
        deposit_amount=Decimal("1150.00"),
        withdrawal_amount=None,
        running_balance=Decimal("1150.00"),
    )
    defaults.update(kwargs)
    return BankLineView(**defaults)


def bank(lines, *, opening=None, closing=None, missing=(), unmapped=()) -> BankView:
    """A statement. It states its two balances only when a test says it does.

    Absent by default because that is what most exports carry, and because a
    default that stated them would mean the roll-forward check was tested
    against a file shape it rarely meets.
    """
    lines = list(lines)
    return BankView(
        dataset_id=None,
        lines=lines,
        missing_fields=list(missing),
        unmapped_columns=list(unmapped),
        total_deposits=sum((line.deposit_amount or Decimal("0.00") for line in lines), Decimal("0.00")),
        total_withdrawals=sum((line.withdrawal_amount or Decimal("0.00") for line in lines), Decimal("0.00")),
        opening_balance=opening,
        closing_balance=closing,
    )


def account(code="4000", name="Sales revenue", *, debit=None, credit=None, **kwargs) -> LedgerAccountView:
    """One trial balance account, its movement stated as a debit or a credit."""
    defaults = dict(
        row_id=None,
        row_number=2,
        gl_account_code=code,
        account_name=name,
        account_type=None,
        opening_debit=None,
        opening_credit=None,
        period_debit=debit,
        period_credit=credit,
        closing_debit=debit,
        closing_credit=credit,
    )
    defaults.update(kwargs)
    return LedgerAccountView(**defaults)


def ledger(accounts, *, missing=(), unmapped=()) -> LedgerView:
    accounts = list(accounts)
    return LedgerView(
        dataset_id=None,
        accounts=accounts,
        missing_fields=list(missing),
        unmapped_columns=list(unmapped),
        total_debits=_total(a.period_debit for a in accounts),
        total_credits=_total(a.period_credit for a in accounts),
    )


def declaration(number="BAY-0001", **kwargs) -> CustomsLineView:
    """One clean declaration: 10,000 assessed, 1,500 paid at the border.

    An export carries neither duty nor VAT, so a test about the way out passes
    ``customs_duty=None, import_vat=None`` - the same line, minus what is only
    charged on the way in.
    """
    defaults = dict(
        row_id=None,
        row_number=2,
        declaration_number=number,
        provisional_number=None,
        declaration_date=date(2025, 1, 20),
        hijri_date="1446/07/20",
        trader_name="Acme Trading",
        trader_vatin="300000000000003",
        origin_country="DE",
        destination_country="SA",
        description="Goods",
        hs_code="8477.10",
        invoice_quantity=Decimal("25"),
        invoice_currency="SAR",
        gross_weight=Decimal("1300"),
        net_weight=Decimal("1280"),
        customs_value=Decimal("10000.00"),
        customs_duty=Decimal("0.00"),
        import_vat=Decimal("1500.00"),
    )
    defaults.update(kwargs)
    return CustomsLineView(**defaults)


def customs_register(lines, kind=DatasetKind.CUSTOMS_IMPORT, *, missing=(), unmapped=()) -> CustomsView:
    lines = list(lines)
    return CustomsView(
        dataset_id=None,
        kind=kind,
        lines=lines,
        missing_fields=list(missing),
        unmapped_columns=list(unmapped),
        currencies=[c for c in dict.fromkeys(line.invoice_currency for line in lines) if c],
        total_value=_total(line.customs_value for line in lines),
        total_vat=_total(line.import_vat for line in lines),
        total_duty=_total(line.customs_duty for line in lines),
    )


def import_register(lines, **kwargs) -> CustomsView:
    return customs_register(lines, DatasetKind.CUSTOMS_IMPORT, **kwargs)


def export_register(lines, **kwargs) -> CustomsView:
    return customs_register(lines, DatasetKind.CUSTOMS_EXPORT, **kwargs)


#: The taxpayer these fixtures are about. The same number the fixture
#: declaration names as its trader, so a case built from them is a case whose
#: documents are the taxpayer's own - and a test about a declaration filed by
#: somebody else says so by passing a different one.
TIN = "3000000000"
VAT_NUMBER = "300000000000003"


def context(
    *,
    period=PERIOD,
    materiality=None,
    tin=TIN,
    vat_number=VAT_NUMBER,
    accounts=(),
    names=(),
    readings=None,
    parts=None,
    **datasets,
) -> RuleContext:
    """A context over whichever documents the test names.

    ``accounts``, ``names`` and ``readings`` are the facts about the taxpayer
    that are established outside the documents - which bank accounts are
    theirs, which names they trade under, and what each distinct bank wording
    has been agreed to mean. All default to nothing, so a test that says none
    of them is testing a case where nobody has settled any, which is where
    every case starts.
    """
    from app.domain.identity import normalise as normalise_name
    from app.investigation.bank_accounts import normalise

    return RuleContext(
        datasets=datasets,
        tolerance=TolerancePolicy(),
        materiality=materiality or MaterialityPolicy(),
        round_number=1,
        period_from=period[0],
        period_to=period[1],
        taxpayer_tin=tin,
        taxpayer_vat_number=vat_number,
        taxpayer_accounts=frozenset(normalise(a) for a in accounts),
        taxpayer_names=frozenset(normalise_name(n) for n in names),
        receipt_readings=readings or {},
        line_parts=parts or {},
    )


def case(
    *,
    accounts=(),
    names=(),
    readings=None,
    parts=None,
    sales=None,
    purchases=None,
    returned=None,
    statement=None,
    books=None,
    declarations=None,
    exports=None,
    exempt=None,
    reverse_charge=None,
    imports=None,
    period=PERIOD,
    materiality=None,
    tin=TIN,
    vat_number=VAT_NUMBER,
) -> RuleContext:
    """A case holding whichever documents the test names, and no others.

    Passing nothing for a document means it was never uploaded, which is what
    makes "this rule reports NOT_RUN" testable. ``exempt`` and
    ``reverse_charge`` are the two purchase listings, as rows, and ``imports``
    the taxpayer's own import listing.
    """
    datasets = {}
    if sales is not None:
        datasets[DatasetKind.SALES_REGISTER] = register(sales)
    if purchases is not None:
        datasets[DatasetKind.PURCHASE_REGISTER] = register(purchases, DatasetKind.PURCHASE_REGISTER)
    if exempt is not None:
        datasets[DatasetKind.EXEMPT_PURCHASES] = register(exempt, DatasetKind.EXEMPT_PURCHASES)
    if reverse_charge is not None:
        datasets[DatasetKind.REVERSE_CHARGE_PURCHASES] = register(
            reverse_charge, DatasetKind.REVERSE_CHARGE_PURCHASES
        )
    if imports is not None:
        datasets[DatasetKind.TAXPAYER_IMPORTS] = register(imports, DatasetKind.TAXPAYER_IMPORTS)
    if returned is not None:
        datasets[DatasetKind.VAT_RETURN] = returned
    if statement is not None:
        datasets[DatasetKind.BANK_STATEMENT] = (
            statement if isinstance(statement, BankView) else bank(statement)
        )
    if books is not None:
        datasets[DatasetKind.TRIAL_BALANCE] = books if isinstance(books, LedgerView) else ledger(books)
    if declarations is not None:
        datasets[DatasetKind.CUSTOMS_IMPORT] = (
            declarations if isinstance(declarations, CustomsView) else import_register(declarations)
        )
    if exports is not None:
        datasets[DatasetKind.CUSTOMS_EXPORT] = (
            exports if isinstance(exports, CustomsView) else export_register(exports)
        )
    return context(
        period=period,
        materiality=materiality,
        tin=tin,
        vat_number=vat_number,
        accounts=accounts,
        names=names,
        readings=readings,
        parts=parts,
        **datasets,
    )


# ------------------------------------------------------------------ assertions
def outcome_of(ctx: RuleContext, rule_id: str):
    result = run(ctx, only=[rule_id])
    assert result.outcomes, f"{rule_id} did not run - pending: {[p.rule_id for p in result.pending]}"
    return result.outcomes[0]


def fires(ctx: RuleContext, rule_id: str, expected: int | None = None):
    outcome = outcome_of(ctx, rule_id)
    assert outcome.status is RuleStatus.EXCEPTION, (
        f"{rule_id} reported {outcome.status.value} when it should have fired"
        f"{': ' + outcome.skipped_reason if outcome.skipped_reason else ''}"
    )
    if expected is not None:
        assert outcome.count == expected, [f.description for f in outcome.failures]
    return outcome


def tolerated(ctx: RuleContext, rule_id: str):
    """Passed, and only because the spec's tolerance absorbed a real difference.

    A distinct assertion from :func:`clean`, because they are distinct claims: a
    register that agrees exactly and one that is a halala out on every line are
    different files, and a test that accepts either has stopped checking which.
    """
    outcome = outcome_of(ctx, rule_id)
    assert outcome.status is RuleStatus.PASS_WITH_TOLERANCE, outcome.skipped_reason or [
        f.description for f in outcome.failures
    ]
    assert "within_tolerance" in outcome.metrics
    return outcome


def clean(ctx: RuleContext, rule_id: str):
    """Ran and found nothing - whether exactly, or within what the spec allows."""
    outcome = outcome_of(ctx, rule_id)
    assert outcome.status in CLEAN_STATUSES, outcome.skipped_reason or [
        f.description for f in outcome.failures
    ]
    return outcome


def not_run_for(ctx: RuleContext, rule_id: str, *because: str):
    """The rule could not look, and said why in words that name the gap."""
    outcome = outcome_of(ctx, rule_id)
    assert outcome.status is RuleStatus.NOT_RUN, (
        f"{rule_id} reported {outcome.status.value}; a rule that cannot run must never pass"
    )
    assert outcome.skipped_reason, f"{rule_id} reported NOT_RUN without saying why"
    for word in because:
        assert word.lower() in outcome.skipped_reason.lower(), outcome.skipped_reason
    return outcome
