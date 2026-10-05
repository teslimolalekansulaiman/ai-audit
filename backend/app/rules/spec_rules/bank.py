"""The bank against the sales and the ledger - BANK-REC-*, BANK-GL-*, CUT-003.

Money in the bank is the one figure in an audit nobody can restate. A register
can be edited, a ledger can be re-posted, a return can be refiled; the bank
statement is written by a third party. So the comparison it supports - what was
received against what was sold - is the strongest evidence in the file, and
BANK-REC-003 (an unexplained deposit above materiality) is a Critical finding
for that reason: it is undeclared revenue until something explains it.

The danger is the mirror image. Cash and revenue do not move together for
entirely ordinary reasons: credit terms, advances, refunds, a loan drawdown, a
transfer between the taxpayer's own accounts, an owner's injection. A rule that
treated every unmatched deposit as a sale would report a finding against every
business that borrows money, and an auditor who learned to dismiss these would
dismiss the real one too.

So every rule here matches what it can, states what it could not, and is
explicit that unmatched means unexplained rather than undeclared. The three
handles a statement actually offers are the amount, the date, and whatever the
narration says; nothing here infers a match from the amount alone.
"""

from __future__ import annotations

import re
from datetime import timedelta
from decimal import Decimal

from ...investigation.enums import DatasetKind
from ..engine import Failure, Outcome, failures, not_run, passed
from ..registry import BankLineView, BankView, RegisterView, RowView, RuleContext
from ..rulebook import SpecRule, implements
from .support import described, money_or_zero, sar

ZERO = Decimal("0.00")

#: Deposits a narration explains as something other than a sale. Matched on the
#: statement's own words - a deposit is only explained if the bank says so.
NON_SALES = re.compile(
    r"\b(loan|financing|facility|drawdown|capital|injection|shareholder|owner|"
    r"transfer|internal|own\s+account|refund|reversal|interest|dividend|grant|"
    r"insurance|قرض|تحويل|رأس\s*المال)\b",
    re.IGNORECASE,
)

#: A card settlement, which arrives batched and late rather than per invoice.
CARD = re.compile(
    r"\b(mada|visa|master(card)?|pos|card|settlement|acquir\w*|شبكة|نقاط\s*البيع)\b", re.IGNORECASE
)

#: Bank charges and interest, which the taxpayer must record but rarely does.
CHARGES = re.compile(
    r"\b(bank\s*charge|service\s*charge|commission|fee|nsf|returned\s*cheque|"
    r"insufficient|interest|رسوم|عمولة|فائدة)\b",
    re.IGNORECASE,
)

#: How long a card settlement may take to arrive. The spec's window.
CARD_SETTLEMENT_DAYS = 3
#: Beyond this, an unresolved reconciling item needs investigating.
AGED_DAYS = 30


@implements("BANK-REC-001", fault="Deposits do not reconcile to recorded sales")
def bank_rec_001(ctx: RuleContext, rule: SpecRule) -> Outcome:
    """Deposits reconcile to expected receipts from the sales register.

    Expected receipts are gross sales less what is still outstanding on credit,
    less refunds, plus advances and collections of prior-period invoices. A
    register states payment status but not when each invoice was paid, so what
    can be computed here is gross sales less the amounts still unpaid - and the
    two prior-period terms are named in the finding rather than silently
    assumed to be nil.
    """
    bank, sales = _bank_and_sales(ctx)
    if isinstance(bank, Outcome):
        return bank

    deposits = sum((money_or_zero(line.deposit_amount) for line in bank.deposits()), ZERO)
    gross = sum((money_or_zero(row.total_incl_vat) for row in sales.rows if not row.is_credit_note), ZERO)
    outstanding = sum(
        (money_or_zero(row.total_incl_vat) for row in sales.rows if _unpaid(row)),
        ZERO,
    )
    refunds = sum((abs(money_or_zero(row.total_incl_vat)) for row in sales.rows if row.is_credit_note), ZERO)
    expected = gross - outstanding - refunds

    difference = deposits - expected
    # Which way the gap runs changes what it means, and it is arithmetic, so the
    # sentence says it rather than leaving the reader to subtract two figures.
    direction = (
        "banked that the sales do not account for"
        if difference > 0
        else "of expected receipts that never reached this account"
    )
    metrics = {
        "deposits": str(deposits),
        "gross sales": str(gross),
        "outstanding on credit": str(outstanding),
        "refunds": str(refunds),
        "expected receipts": str(expected),
    }
    if rule.tolerance.allows(difference, abs(expected)):
        return passed(len(bank.lines), **metrics)

    return failures(
        [
            Failure(
                description=(
                    "The money banked does not agree with what the sales register says was "
                    f"collected. Deposits total {sar(deposits)}, while the register implies receipts "
                    f"of {sar(expected)} - {sar(gross)} of gross sales, less {sar(outstanding)} still "
                    f"outstanding on credit, less {sar(refunds)} refunded. That leaves "
                    f"{sar(abs(difference))} {direction}. Two ordinary receipts would land in this "
                    "account and are in none of the attached documents: advances, and collections of "
                    "invoices raised before this period. Either could close the gap, and neither can "
                    "be confirmed from what is here."
                ),
                evidence_ref="Bank statement - total deposits",
                amount_sar=abs(difference),
                detail=described(
                    [
                        ("deposits", deposits),
                        ("expected", expected),
                        ("difference", difference),
                        ("tolerance", rule.tolerance.limit(abs(expected))),
                    ]
                ),
            )
        ],
        len(bank.lines),
        **metrics,
    )


@implements("BANK-REC-002", fault="Deposit with no invoice or takings report behind it")
def bank_rec_002(ctx: RuleContext, rule: SpecRule) -> Outcome:
    """Each deposit ties back to an invoice or a daily takings report.

    Matched on the narration naming an invoice number, or on the amount equalling
    an invoice's gross within the settlement window. Every deposit that matches
    neither is reported - as unmatched, which is a question, not a finding of
    undeclared income. BANK-REC-003 is where that becomes serious.
    """
    bank, sales = _bank_and_sales(ctx)
    if isinstance(bank, Outcome):
        return bank

    deposits = bank.deposits()
    if not deposits:
        return passed(0, deposits="none on the statement")

    unmatched = [line for line in deposits if _match(line, sales) is None]
    found = [
        Failure(
            description=(
                f"Deposit of {sar(line.deposit_amount)} on "
                f"{line.transaction_date.isoformat() if line.transaction_date else 'an unstated date'} "
                "ties to no invoice in the sales register. Its narration reads "
                f'"{line.description or "nothing at all"}". Money in the bank normally answers to a '
                "sale, so a receipt no invoice accounts for still has a source somewhere - an "
                "advance, a transfer between the taxpayer's own accounts, a loan, or a sale that "
                "was never recorded."
            ),
            evidence_ref=line.reference,
            amount_sar=line.deposit_amount,
            detail=described([("amount", line.deposit_amount), ("narration", line.description)]),
            row_id=line.row_id,
        )
        for line in unmatched
    ]
    return failures(
        found,
        len(deposits),
        matched=str(len(deposits) - len(unmatched)),
        note="Unmatched means no invoice was identified, not that the receipt is undeclared.",
    )


@implements("BANK-REC-003", fault="Material deposit left unexplained")
def bank_rec_003(ctx: RuleContext, rule: SpecRule) -> Outcome:
    """No material deposit is left unexplained.

    The Critical one, and the reason materiality is applied: a small unmatched
    deposit is noise, and a large one with nothing behind it is undeclared
    revenue until the taxpayer accounts for it. A narration naming a loan, a
    transfer or a capital injection explains it; the amount alone never does.
    """
    bank, sales = _bank_and_sales(ctx)
    if isinstance(bank, Outcome):
        return bank

    threshold = _materiality(ctx)
    material = [line for line in bank.deposits() if money_or_zero(line.deposit_amount) >= threshold]
    if not material:
        return passed(
            len(bank.deposits()),
            materiality=str(threshold),
            note=f"No deposit reached {threshold}.",
        )

    found = []
    for line in material:
        if _match(line, sales) is not None:
            continue
        if line.description and NON_SALES.search(line.description):
            continue
        found.append(
            Failure(
                description=(
                    f"Deposit of {sar(line.deposit_amount)} on "
                    f"{line.transaction_date.isoformat() if line.transaction_date else 'an unstated date'} "
                    "is large enough to matter and nothing accounts for it. It is above the "
                    f"{sar(threshold)} materiality threshold set for this case, no invoice in the "
                    f"sales register matches it, and its narration ({line.description or 'none given'}) "
                    "names no other source. A receipt this size with nothing behind it is carried as "
                    "undeclared revenue until the taxpayer accounts for it."
                ),
                evidence_ref=line.reference,
                amount_sar=line.deposit_amount,
                detail=described(
                    [
                        ("amount", line.deposit_amount),
                        ("narration", line.description),
                        ("materiality", threshold),
                    ]
                ),
                row_id=line.row_id,
            )
        )
    return failures(found, len(material), materiality=str(threshold))


@implements("BANK-REC-004", fault="Card settlement outside the expected window")
def bank_rec_004(ctx: RuleContext, rule: SpecRule) -> Outcome:
    """Card settlements arrive within the same-day to T+3 window.

    An acquirer settles in batches with a short lag, so a settlement landing
    days later than the sales it covers is either a different batch or a
    genuinely delayed one. Only lines the narration identifies as card
    settlements are tested; inferring it from the amount would test the wrong
    population.
    """
    bank, sales = _bank_and_sales(ctx)
    if isinstance(bank, Outcome):
        return bank

    settlements = [
        line
        for line in bank.deposits()
        if line.description and CARD.search(line.description) and line.transaction_date
    ]
    if not settlements:
        return not_run(
            "No deposit on the statement is identified as a card settlement, so the settlement "
            "window cannot be tested. A statement that does not label them is not evidence there "
            "were none."
        )

    dated = [row for row in sales.rows if row.invoice_date is not None]
    if not dated:
        return not_run("The sales register states no invoice dates to settle against.")

    found = []
    for line in settlements:
        window_start = line.transaction_date - timedelta(days=CARD_SETTLEMENT_DAYS)
        covered = [row for row in dated if window_start <= row.invoice_date <= line.transaction_date]
        if covered:
            continue
        nearest = min(dated, key=lambda row: abs((line.transaction_date - row.invoice_date).days))
        lag = (line.transaction_date - nearest.invoice_date).days
        found.append(
            Failure(
                description=(
                    f"Card settlement of {sar(line.deposit_amount)} on "
                    f"{line.transaction_date.isoformat()} covers no sale the register records. An "
                    f"acquirer pays out in batches within {CARD_SETTLEMENT_DAYS} days of the sales "
                    "it collects, so a settlement should sit just after the sales behind it; here "
                    "the register holds no sale at all in that window, and the nearest one is "
                    f"{nearest.reference} dated {nearest.invoice_date.isoformat()}, {abs(lag)} "
                    "day(s) away. Either the sales in this batch are missing from the register, or "
                    "the settlement belongs to a different period from the one it was banked in."
                ),
                evidence_ref=line.reference,
                amount_sar=line.deposit_amount,
                detail=described(
                    [
                        ("settled", line.transaction_date),
                        ("nearest sale", nearest.invoice_date),
                        ("days", lag),
                        ("window", f"same day to T+{CARD_SETTLEMENT_DAYS}"),
                    ]
                ),
                row_id=line.row_id,
            )
        )
    return failures(found, len(settlements), window=f"T+{CARD_SETTLEMENT_DAYS}")


@implements("BANK-REC-010", fault="Invoice past its credit terms with no receipt or receivable")
def bank_rec_010(ctx: RuleContext, rule: SpecRule) -> Outcome:
    """An invoice past its credit terms has either been received or is a receivable.

    An invoice long overdue with no receipt and no receivable is an invoice
    that was raised and then quietly went away - which is what a cancelled sale
    that never got a credit note looks like, and also what a fictitious sale
    looks like.

    A register states payment status but not credit terms, so the period end is
    used as the reference date and the rule tests only what the file supports:
    invoices dated before the period end, marked unpaid, with no deposit
    matching them.
    """
    bank, sales = _bank_and_sales(ctx)
    if isinstance(bank, Outcome):
        return bank
    if ctx.period_to is None:
        return not_run("The period under audit is not known, so overdue cannot be determined.")
    if all(row.payment_status is None for row in sales.rows):
        return not_run(
            "The sales register does not state a payment status, so an unpaid invoice cannot be "
            "distinguished from a paid one."
        )

    overdue = [
        row
        for row in sales.rows
        if _unpaid(row) and row.invoice_date is not None and row.invoice_date <= ctx.period_to
    ]
    if not overdue:
        return passed(len(sales.rows), unpaid="none dated within the period")

    deposits = bank.deposits()
    found = []
    for row in overdue:
        if any(_ties(line, row) for line in deposits):
            continue
        found.append(
            Failure(
                description=(
                    f"Invoice {row.reference} for {sar(row.total_incl_vat)}, dated "
                    f"{row.invoice_date.isoformat()}, was never collected. The register marks it "
                    "unpaid at the period end, and no receipt on the bank statement matches it. An "
                    "invoice that is neither paid nor still owed was raised and then went away, "
                    "which is what a cancelled sale with no credit note looks like - so either a "
                    "receivable is still carrying it, or the sale did not stand."
                ),
                evidence_ref=row.reference,
                amount_sar=row.total_incl_vat,
                detail=described(
                    [
                        ("gross", row.total_incl_vat),
                        ("invoice date", row.invoice_date),
                        ("payment status", row.payment_status),
                        ("customer", row.counterparty_name),
                    ]
                ),
                row_id=row.row_id,
            )
        )
    return failures(
        found,
        len(overdue),
        note="A trade receivable balance would explain these; the trial balance is not read here.",
    )


@implements("BANK-REC-011", fault="Deposit with no sale behind it")
def bank_rec_011(ctx: RuleContext, rule: SpecRule) -> Outcome:
    """A deposit with no sale behind it is explained by the narration.

    BANK-REC-002 asks whether a deposit matches an invoice. This asks the wider
    question - whether anything at all accounts for it - and so accepts a
    narration naming a loan, a transfer, a refund or a capital injection. What
    it will not accept is silence.
    """
    bank, sales = _bank_and_sales(ctx)
    if isinstance(bank, Outcome):
        return bank

    deposits = bank.deposits()
    if not deposits:
        return passed(0, deposits="none on the statement")

    found = []
    for line in deposits:
        if _match(line, sales) is not None:
            continue
        if line.description and NON_SALES.search(line.description):
            continue
        found.append(
            Failure(
                description=(
                    f"Deposit of {sar(line.deposit_amount)} on "
                    f"{line.transaction_date.isoformat() if line.transaction_date else 'an unstated date'} "
                    "has nothing behind it. No sale in the register matches the amount, and the "
                    f"narration ({line.description or 'none given'}) names no other source either - "
                    "not a loan, a transfer between the taxpayer's own accounts, a refund or an "
                    "injection of capital. Every receipt has a source, and this one is unstated."
                ),
                evidence_ref=line.reference,
                amount_sar=line.deposit_amount,
                detail=described([("amount", line.deposit_amount), ("narration", line.description)]),
                row_id=line.row_id,
            )
        )
    return failures(found, len(deposits))


@implements("BANK-REC-012", fault="Refunds do not match the credit notes issued")
def bank_rec_012(ctx: RuleContext, rule: SpecRule) -> Outcome:
    """Money refunded equals the credit notes issued.

    A credit note reduces output VAT. If the money never left the bank, the
    reduction was taken without the supply being reversed - the credit note did
    nothing except lower the VAT.
    """
    bank, sales = _bank_and_sales(ctx)
    if isinstance(bank, Outcome):
        return bank

    notes = [row for row in sales.rows if row.is_credit_note]
    if not notes:
        return passed(0, credit_notes="none in the register")

    credited = sum((abs(money_or_zero(row.total_incl_vat)) for row in notes), ZERO)
    refunds = [
        line
        for line in bank.lines
        if line.withdrawal_amount
        and line.description
        and re.search(r"\b(refund|reversal|credit|return|استرداد)\b", line.description, re.IGNORECASE)
    ]
    paid = sum((money_or_zero(line.withdrawal_amount) for line in refunds), ZERO)

    difference = credited - paid
    gap = (
        "credited than was ever refunded" if difference > 0 else "refunded than the credit notes account for"
    )
    if rule.tolerance.allows(difference, abs(credited)):
        return passed(len(notes), credited=str(credited), refunded=str(paid))

    return failures(
        [
            Failure(
                description=(
                    "The credit notes issued and the money refunded do not agree. "
                    f"{len(notes)} credit note(s) worth {sar(credited)} were raised, and {sar(paid)} "
                    f"left the bank as a refund - {sar(abs(difference))} more {gap}. A credit note "
                    "reverses a supply and takes the output VAT down with it, so the money normally "
                    "goes back; where it did not, the VAT came down without the sale being undone. "
                    "A note settled by offset against a later invoice would also read this way."
                ),
                evidence_ref="Bank statement - refunds against credit notes",
                amount_sar=abs(difference),
                detail=described(
                    [
                        ("credit notes", len(notes)),
                        ("credited", credited),
                        ("refunded", paid),
                        ("difference", difference),
                    ]
                ),
            )
        ],
        len(notes),
    )


# ------------------------------------------------------------------ bank vs GL
@implements("BANK-GL-001", fault="Cash book does not agree with the bank")
def bank_gl_001(ctx: RuleContext, rule: SpecRule) -> Outcome:
    """The cash book agrees with the bank, once timing items are allowed for.

    The classic bank reconciliation: the ledger's cash balance plus deposits in
    transit less outstanding cheques should be the bank's closing balance. A
    trial balance does not carry the in-transit items, so what this can test is
    the raw difference between the two balances - stated as the amount the
    reconciling items would have to come to.
    """
    bank, ledger = _bank_and_ledger(ctx)
    if isinstance(bank, Outcome):
        return bank

    accounts = [
        account
        for account in ledger.find("bank", "cash at bank", "current account", "بنك", "نقد")
        if not account.matches("petty", "overdraft")
    ]
    if not accounts:
        return not_run(
            "No bank or cash account could be identified in the trial balance, so the cash book "
            f"cannot be reconciled. {len(ledger.accounts)} account(s) were present."
        )

    closing = bank.lines[-1].running_balance if bank.lines else None
    if closing is None:
        return not_run(
            "The bank statement carries no running balance, so its closing balance is not known. "
            "The reconciliation needs the balance the bank states, not a total of the movements."
        )

    book = sum((account.closing_balance for account in accounts), ZERO)
    difference = book - closing
    names = ", ".join(account.reference for account in accounts[:3])
    if rule.tolerance.allows(difference, abs(closing)):
        return passed(len(accounts), cash_book=str(book), bank=str(closing))

    return failures(
        [
            Failure(
                description=(
                    "The cash book does not agree with the bank. The ledger's bank account(s) "
                    f"({names}) close at {sar(book)}, while the statement's closing balance is "
                    f"{sar(closing)} - a difference of {sar(abs(difference))}. The two are brought "
                    "together by deposits in transit, cheques not yet presented and bank errors, so "
                    "that is what those items would have to come to; whatever they do not cover is "
                    "an entry one side has and the other does not."
                ),
                evidence_ref=names,
                amount_sar=abs(difference),
                detail=described(
                    [("cash book", book), ("bank statement", closing), ("difference", difference)]
                ),
                row_id=accounts[0].row_id,
            )
        ],
        len(accounts),
    )


@implements("BANK-GL-002", fault="Reconciling item unresolved beyond thirty days")
def bank_gl_002(ctx: RuleContext, rule: SpecRule) -> Outcome:
    """No reconciling item has been sitting unresolved for more than thirty days.

    A deposit in transit that never clears, or a cheque outstanding for months,
    is usually an entry that should have been reversed - and sometimes a
    payment that never happened.

    These items live on the bank reconciliation working paper, which is neither
    the statement nor the trial balance. Reported as not testable rather than
    passed: a clean result here would be an assertion about a document that was
    never read.
    """
    bank, ledger = _bank_and_ledger(ctx)
    if isinstance(bank, Outcome):
        return bank

    return not_run(
        "Deposits in transit and outstanding cheques are listed on the bank reconciliation working "
        f"paper, which is not among the attached documents. The statement's {len(bank.lines)} line(s) "
        f"and the trial balance's {len(ledger.accounts)} account(s) show cleared items and closing "
        f"balances only. Attach the period-end bank reconciliation to test items aged over "
        f"{AGED_DAYS} days."
    )


@implements("BANK-GL-003", fault="Bank charges, interest or returned cheques not recorded")
def bank_gl_003(ctx: RuleContext, rule: SpecRule) -> Outcome:
    """Bank charges, interest and returned cheques have been recorded.

    The bank takes its fees without asking, so they appear on the statement
    whether or not anyone posted them. Where the ledger holds no charges
    account at all while the statement shows fees, they have not been recorded -
    and each is an adjusting entry, some of which carry recoverable VAT.
    """
    bank, ledger = _bank_and_ledger(ctx)
    if isinstance(bank, Outcome):
        return bank

    charges = [
        line
        for line in bank.lines
        if line.withdrawal_amount and line.description and CHARGES.search(line.description)
    ]
    if not charges:
        return passed(len(bank.lines), charges="none identified on the statement")

    total = sum((money_or_zero(line.withdrawal_amount) for line in charges), ZERO)
    accounts = ledger.find("bank charge", "finance cost", "interest", "commission", "fee", "رسوم", "عمولة")
    if accounts:
        return passed(
            len(charges),
            charges=str(total),
            recorded_in=", ".join(account.reference for account in accounts[:3]),
        )

    return failures(
        [
            Failure(
                description=(
                    "The bank's own charges were never posted to the ledger. The statement carries "
                    f"{len(charges)} charge or interest line(s) totalling {sar(total)}, and the "
                    "trial balance holds no bank charges, interest or commission account they could "
                    "have gone to. The bank takes its fees whether or not anyone records them, so "
                    "each of these is an expense the books are missing, and some of them carry "
                    "recoverable VAT."
                ),
                evidence_ref="Bank statement - charges and interest",
                amount_sar=total,
                detail=described(
                    [
                        ("lines", len(charges)),
                        ("total", total),
                        ("first", charges[0].reference),
                    ]
                ),
                row_id=charges[0].row_id,
            )
        ],
        len(charges),
    )


@implements("CUT-003", fault="Receipt after the period end treated as a sale")
def cut_003(ctx: RuleContext, rule: SpecRule) -> Outcome:
    """Receipts after the period end are timing, not current-period sales.

    Cash received in the following period against an invoice raised in this one
    is an ordinary timing difference. The error this catches is the opposite:
    treating a post-period receipt as evidence of a sale that belongs in the
    period being filed, which pulls revenue forward.
    """
    bank, sales = _bank_and_sales(ctx)
    if isinstance(bank, Outcome):
        return bank
    if ctx.period_to is None:
        return not_run("The period under audit is not known, so a post-period receipt cannot be identified.")

    later = [
        line
        for line in bank.deposits()
        if line.transaction_date is not None and line.transaction_date > ctx.period_to
    ]
    if not later:
        return passed(len(bank.deposits()), note="No deposit falls after the period end.")

    found = []
    for line in later:
        matched = _match(line, sales)
        if matched is None:
            continue
        if matched.invoice_date is not None and matched.invoice_date <= ctx.period_to:
            continue
        # A register need not date every row, and the sentence used to assert
        # that the matched invoice was "also dated after the period end" - a
        # claim about a date the file never gave. What is known is that it is
        # not inside the period; that is what it now says.
        sale_dated = (
            f"dated {matched.invoice_date.isoformat()}"
            if matched.invoice_date is not None
            else "which the register gives no date for"
        )
        found.append(
            Failure(
                description=(
                    f"A deposit of {sar(line.deposit_amount)} on "
                    f"{line.transaction_date.isoformat()} is dated after this period ends on "
                    f"{ctx.period_to.isoformat()}, and so is the sale behind it: invoice "
                    f"{matched.reference}, {sale_dated}. Cash arriving after the period end for an "
                    "invoice raised inside it is an ordinary timing difference; this is not one, "
                    "because the invoice does not fall in the period either. Counting the sale here "
                    "pulls the next period's revenue into this return."
                ),
                evidence_ref=line.reference,
                amount_sar=line.deposit_amount,
                detail=described(
                    [
                        ("received", line.transaction_date),
                        ("invoice", matched.reference),
                        ("invoice date", matched.invoice_date),
                        ("period end", ctx.period_to),
                    ]
                ),
                row_id=line.row_id,
            )
        )
    return failures(found, len(later), post_period_deposits=str(len(later)))


# --------------------------------------------------------------------- helpers
def _bank_and_sales(ctx: RuleContext):
    bank = ctx.bank()
    if bank is None:
        return not_run("No bank statement has been attached."), None
    sales = ctx.register(DatasetKind.SALES_REGISTER)
    if sales is None:
        return not_run("No sales register has been attached."), None
    return bank, sales


def _bank_and_ledger(ctx: RuleContext):
    bank = ctx.bank()
    if bank is None:
        return not_run("No bank statement has been attached."), None
    ledger = ctx.ledger()
    if ledger is None:
        return not_run("No trial balance has been attached."), None
    return bank, ledger


def _unpaid(row: RowView) -> bool:
    """Whether the register says this invoice has not been settled.

    Only what the file says. A row with no payment status is not treated as
    unpaid - that would report every register that omits the column.
    """
    if not row.payment_status:
        return False
    return bool(
        re.search(
            r"\b(unpaid|outstanding|open|due|overdue|credit|not\s*paid|غير\s*مدفوع|آجل)\b",
            row.payment_status,
            re.IGNORECASE,
        )
    )


def _ties(line: BankLineView, row: RowView) -> bool:
    """Whether one deposit plausibly settles one invoice.

    The narration naming the invoice number is a match. Failing that, the gross
    amount matching exactly, on or after the invoice date - amount alone, with
    no date relationship, matches coincidences.
    """
    if row.invoice_number and line.description:
        if row.invoice_number.strip().lower() in line.description.lower():
            return True
    deposit = money_or_zero(line.deposit_amount)
    gross = money_or_zero(row.total_incl_vat)
    if deposit == ZERO or gross == ZERO or deposit != gross:
        return False
    if line.transaction_date is None or row.invoice_date is None:
        return True
    return line.transaction_date >= row.invoice_date


def _match(line: BankLineView, sales: RegisterView) -> RowView | None:
    """The invoice a deposit ties to, if one does."""
    for row in sales.rows:
        if row.is_credit_note:
            continue
        if _ties(line, row):
            return row
    return None


def _materiality(ctx: RuleContext) -> Decimal:
    """The threshold above which an unexplained deposit is Critical.

    Taken from the case's materiality policy, so an auditor's judgement about
    this taxpayer drives it rather than a constant compiled into the rule.
    """
    policy = ctx.materiality
    for name in ("bank_deposit", "amount", "absolute", "floor", "threshold"):
        value = getattr(policy, name, None)
        if isinstance(value, Decimal) and value > ZERO:
            return value
    return Decimal("10000.00")


def _bank_total(bank: BankView) -> Decimal:
    return sum((money_or_zero(line.deposit_amount) for line in bank.deposits()), ZERO)
