"""Parsing bank statements and trial balances.

Both were held as untyped rows until now, which is why twenty-six of the rule
spec's sixty-three rules could not run: you cannot reconcile a deposit against a
sale, or a VAT control account against a register, on text.

The reading itself is the shared mapper-driven parser. What lives here is what
each document means once read - the conventions a bank uses to write a debit,
and the fact that a trial balance has to balance.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from ..domain.documents import DocumentKind
from ..domain.money import quantise, total
from .mapper import Mapping
from .tabular import ParsedTable, SkippedRow, parse_table

#: Markers a statement uses when it writes one amount column and puts the
#: direction beside it. Read from the row so a single-column statement does not
#: land with every movement as a deposit.
_DEBIT_MARKERS = re.compile(r"\b(dr|debit|withdrawal|paid out|out|مدين)\b", re.IGNORECASE)
_CREDIT_MARKERS = re.compile(r"\b(cr|credit|deposit|paid in|in|دائن)\b", re.IGNORECASE)


@dataclass(slots=True)
class BankLine:
    row_number: int
    transaction_date: date | None = None
    description: str | None = None
    counterparty_ref: str | None = None
    deposit_amount: Decimal | None = None
    withdrawal_amount: Decimal | None = None
    running_balance: Decimal | None = None
    raw: dict[str, str] = field(default_factory=dict)

    @property
    def net_movement(self) -> Decimal:
        return (self.deposit_amount or Decimal("0.00")) - (self.withdrawal_amount or Decimal("0.00"))

    @property
    def is_deposit(self) -> bool:
        return bool(self.deposit_amount and self.deposit_amount > 0)


@dataclass(slots=True)
class ParsedStatement:
    kind: DocumentKind
    sheet_name: str
    header_row: int | None
    lines: list[BankLine] = field(default_factory=list)
    skipped: list[SkippedRow] = field(default_factory=list)
    missing_fields: list[str] = field(default_factory=list)
    #: Headers the file carried that no canonical field was bound to.
    unmapped_columns: list[str] = field(default_factory=list)
    #: How the columns were bound, carried so the auditor can settle what the
    #: mapper could not. Without it a statement whose date column is one of two
    #: candidates is told to "confirm which column holds each" and offered no
    #: screen on which to confirm it - the error names the remedy and the
    #: remedy does not exist.
    mapping: Mapping | None = None
    opening_balance: Decimal | None = None
    closing_balance: Decimal | None = None
    error: str | None = None

    @property
    def total_deposits(self) -> Decimal:
        return total(line.deposit_amount for line in self.lines)

    @property
    def total_withdrawals(self) -> Decimal:
        return total(line.withdrawal_amount for line in self.lines)

    @property
    def period(self) -> tuple[date | None, date | None]:
        dates = sorted(line.transaction_date for line in self.lines if line.transaction_date)
        return (dates[0], dates[-1]) if dates else (None, None)

    def balance_walks(self) -> bool | None:
        """Whether opening plus movements reaches closing.

        None when the statement does not state both ends - which is common, and
        not a fault. A statement that states them and does not walk is either
        missing lines or carrying ones that are not movements, and every
        reconciliation built on it would inherit that.
        """
        if self.opening_balance is None or self.closing_balance is None:
            return None
        walked = self.opening_balance + total(line.net_movement for line in self.lines)
        return quantise(walked) == quantise(self.closing_balance)


@dataclass(slots=True)
class LedgerAccount:
    row_number: int
    gl_account_code: str | None = None
    account_name: str | None = None
    account_type: str | None = None
    opening_debit: Decimal | None = None
    opening_credit: Decimal | None = None
    period_debit: Decimal | None = None
    period_credit: Decimal | None = None
    closing_debit: Decimal | None = None
    closing_credit: Decimal | None = None
    raw: dict[str, str] = field(default_factory=dict)

    @property
    def period_movement(self) -> Decimal:
        return (self.period_debit or Decimal("0.00")) - (self.period_credit or Decimal("0.00"))

    @property
    def closing_balance(self) -> Decimal:
        return (self.closing_debit or Decimal("0.00")) - (self.closing_credit or Decimal("0.00"))


@dataclass(slots=True)
class ParsedTrialBalance:
    kind: DocumentKind
    sheet_name: str
    header_row: int | None
    accounts: list[LedgerAccount] = field(default_factory=list)
    skipped: list[SkippedRow] = field(default_factory=list)
    missing_fields: list[str] = field(default_factory=list)
    #: Headers the file carried that no canonical field was bound to.
    unmapped_columns: list[str] = field(default_factory=list)
    #: As on the statement above: carried so a binding the mapper could not
    #: settle has a screen to be settled on.
    mapping: Mapping | None = None
    error: str | None = None

    @property
    def total_debits(self) -> Decimal:
        """Closing debits where stated, period debits otherwise.

        Some exports carry only the movement columns and some only the closing
        ones. DATA-004 asks whether the thing balances, and it balances on
        whichever pair the file actually provides.
        """
        if any(account.closing_debit is not None for account in self.accounts):
            return total(account.closing_debit for account in self.accounts)
        return total(account.period_debit for account in self.accounts)

    @property
    def total_credits(self) -> Decimal:
        if any(account.closing_credit is not None for account in self.accounts):
            return total(account.closing_credit for account in self.accounts)
        return total(account.period_credit for account in self.accounts)

    @property
    def difference(self) -> Decimal:
        return quantise(self.total_debits - self.total_credits)

    def balances(self) -> bool:
        return self.difference == Decimal("0.00")


# ---------------------------------------------------------------------- parsing
def parse_bank_statement(
    data: bytes, sheet_name: str | None = None, *, profile: dict[str, int] | None = None
) -> ParsedStatement:
    table = parse_table(data, DocumentKind.BANK_STATEMENT, sheet_name, profile=profile)
    if not table.ok:
        return ParsedStatement(
            kind=DocumentKind.BANK_STATEMENT,
            sheet_name=table.sheet_name,
            header_row=table.mapping.header_row if table.mapping else None,
            mapping=table.mapping,
            skipped=list(table.skipped),
            unmapped_columns=table.unmapped_columns,
            error=table.error,
        )

    lines = []
    for record in table.rows:
        deposit = record.get("deposit_amount")
        withdrawal = record.get("withdrawal_amount")
        deposit, withdrawal = _split_direction(record, deposit, withdrawal)
        lines.append(
            BankLine(
                row_number=record.row_number,
                transaction_date=record.get("transaction_date"),
                description=record.get("description"),
                counterparty_ref=record.get("counterparty_ref"),
                deposit_amount=deposit,
                withdrawal_amount=withdrawal,
                running_balance=record.get("running_balance"),
                raw=dict(record.raw),
            )
        )

    opening, closing = _statement_ends(table)
    return ParsedStatement(
        kind=DocumentKind.BANK_STATEMENT,
        sheet_name=table.sheet_name,
        header_row=table.mapping.header_row,
        mapping=table.mapping,
        lines=lines,
        skipped=list(table.skipped),
        missing_fields=_unbound(table),
        unmapped_columns=table.unmapped_columns,
        opening_balance=opening,
        closing_balance=closing,
    )


def parse_trial_balance(
    data: bytes, sheet_name: str | None = None, *, profile: dict[str, int] | None = None
) -> ParsedTrialBalance:
    table = parse_table(data, DocumentKind.TRIAL_BALANCE, sheet_name, profile=profile)
    if not table.ok:
        return ParsedTrialBalance(
            kind=DocumentKind.TRIAL_BALANCE,
            sheet_name=table.sheet_name,
            header_row=table.mapping.header_row if table.mapping else None,
            mapping=table.mapping,
            skipped=list(table.skipped),
            unmapped_columns=table.unmapped_columns,
            error=table.error,
        )

    accounts = [
        LedgerAccount(
            row_number=record.row_number,
            gl_account_code=record.get("gl_account_code"),
            account_name=record.get("account_name"),
            account_type=record.get("account_type"),
            opening_debit=record.get("opening_debit"),
            opening_credit=record.get("opening_credit"),
            period_debit=record.get("period_debit"),
            period_credit=record.get("period_credit"),
            closing_debit=record.get("closing_debit"),
            closing_credit=record.get("closing_credit"),
            raw=dict(record.raw),
        )
        for record in table.rows
    ]
    return ParsedTrialBalance(
        kind=DocumentKind.TRIAL_BALANCE,
        sheet_name=table.sheet_name,
        header_row=table.mapping.header_row,
        mapping=table.mapping,
        accounts=accounts,
        skipped=list(table.skipped),
        missing_fields=_unbound(table),
        unmapped_columns=table.unmapped_columns,
    )


# --------------------------------------------------------------------- helpers
def _split_direction(
    record, deposit: Decimal | None, withdrawal: Decimal | None
) -> tuple[Decimal | None, Decimal | None]:
    """Resolves a statement that writes one amount column plus a direction.

    Plenty of banks export a single Amount column with Dr/Cr beside it, and some
    write withdrawals negative. Read naively, every movement lands as a deposit
    and the whole bank reconciliation is nonsense in one direction.
    """
    if deposit is not None and withdrawal is not None:
        return deposit, withdrawal

    amount = deposit if deposit is not None else withdrawal
    if amount is None:
        return deposit, withdrawal

    # A negative amount says its own direction, whichever column it sat in.
    if amount < 0:
        return None, -amount

    # The direction column, when the statement has one. Read from the mapped
    # field rather than by scanning the row: a description mentioning "paid out"
    # is not a direction marker, and treating it as one would silently flip a
    # receipt into a payment.
    marker = str(record.get("direction") or "")
    if marker:
        if _DEBIT_MARKERS.search(marker):
            return None, amount
        if _CREDIT_MARKERS.search(marker):
            return amount, None
    return (amount, None) if deposit is not None else (None, amount)


def _statement_ends(table: ParsedTable) -> tuple[Decimal | None, Decimal | None]:
    """Opening and closing balances, wherever the statement stated them.

    Usually one labelled cell above the table and one below, which the row
    parser already set aside as non-records - so they are read back off the rows
    that carried them rather than being lost with the summary lines.
    """
    opening = closing = None
    for record in table.rows:
        if opening is None:
            opening = record.get("opening_balance")
        found = record.get("closing_balance")
        if found is not None:
            closing = found

    if closing is None and table.rows:
        # A statement with a running balance states its close on the last line.
        trailing = [r.get("running_balance") for r in table.rows if r.get("running_balance") is not None]
        closing = trailing[-1] if trailing else None
    return opening, closing


def _unbound(table: ParsedTable) -> list[str]:
    if table.mapping is None:
        return []
    return [b.field for b in table.mapping.bindings if b.column_index is None]
