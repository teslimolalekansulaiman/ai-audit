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
from ..domain.money import money, quantise, total
from .canonical import schema_for
from .hierarchy import totals
from .mapper import Mapping, Resolution
from .preamble import Preamble
from .tabular import ParsedTable, SkippedRow, parse_table

#: Markers a statement uses when it writes one amount column and puts the
#: direction beside it. Read from the row so a single-column statement does not
#: land with every movement as a deposit.
_DEBIT_MARKERS = re.compile(r"\b(dr|debit|withdrawal|paid out|out|مدين)\b", re.IGNORECASE)
_CREDIT_MARKERS = re.compile(r"\b(cr|credit|deposit|paid in|in|دائن)\b", re.IGNORECASE)

#: The same marker on a ledger, where the vocabulary is narrower. A trial
#: balance says debit or credit; "in", "out" and "deposit" are how money moves
#: through a bank account and not how a posting is described, and a ledger
#: reading them would take a row described as an inward transfer for a credit
#: on the strength of the word.
_LEDGER_DEBIT = re.compile(r"\b(dr|debit|مدين)\b", re.IGNORECASE)
_LEDGER_CREDIT = re.compile(r"\b(cr|credit|دائن)\b", re.IGNORECASE)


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
    #: What the rows above the table said about the account itself - whose it
    #: is, which one, and at which bank. The holder is what lets rule 22's
    #: inter-account exclusion be checked at all: a deposit claiming a transfer
    #: from "ABC" means nothing until there is something to put ABC beside.
    preamble: Preamble = field(default_factory=Preamble)
    #: The line where a second table begins, where the sheet carries one.
    #:
    #: Carried as a figure as well as in the skipped rows' reasons, because
    #: "this sheet holds more than one table" is a fact about the file that
    #: something has to be able to test, and reading it back out of prose is
    #: not testing it.
    second_table_row: int | None = None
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
    #: The period's movement where the file stated it as one signed figure and
    #: nothing said which side it fell on. Debit less credit, the sign
    #: convention every other column here uses.
    #:
    #: Held apart from the two columns above rather than written into them,
    #: which is the whole reason it exists. A net movement of 200 is 200
    #: debited, or a million debited against 999,800 credited, and the two are
    #: not the same fact. Writing it into ``period_debit`` would make the
    #: second read as the first everywhere a comparison needs one side alone -
    #: what customers were billed, what stock went out - and those comparisons
    #: read those columns precisely because a figure in them was stated by the
    #: file rather than inferred by us. So they find nothing here, decline, and
    #: say that the file states the movement net.
    period_net: Decimal | None = None
    raw: dict[str, str] = field(default_factory=dict)

    @property
    def period_movement(self) -> Decimal:
        """Debit less credit, from whichever of the two forms the file stated.

        Netting is all this asks for, so the net column answers it as well as
        the pair does.
        """
        if self.period_debit is None and self.period_credit is None:
            return self.period_net or Decimal("0.00")
        return (self.period_debit or Decimal("0.00")) - (self.period_credit or Decimal("0.00"))

    @property
    def states_movement(self) -> bool:
        """Whether the file said anything at all about what moved this period."""
        return self.period_debit is not None or self.period_credit is not None or self.period_net is not None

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
    #: What the sheet's own totals line said each column came to, by canonical
    #: column, and which line said it. Empty where the sheet stated no totals.
    stated_totals: dict[str, Decimal] = field(default_factory=dict)
    stated_totals_row: int | None = None
    #: The line where a second table begins, where the sheet carries one.
    #:
    #: Carried as a figure as well as in the skipped rows' reasons, because
    #: "this sheet holds more than one table" is a fact about the file that
    #: something has to be able to test, and reading it back out of prose is
    #: not testing it.
    second_table_row: int | None = None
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
    data: bytes, sheet_name: str | None = None, *, profile: dict[str, int | None] | None = None
) -> ParsedStatement:
    table = parse_table(data, DocumentKind.BANK_STATEMENT, sheet_name, profile=profile)
    if not table.ok:
        return ParsedStatement(
            kind=DocumentKind.BANK_STATEMENT,
            sheet_name=table.sheet_name,
            header_row=table.mapping.header_row if table.mapping else None,
            mapping=table.mapping,
            skipped=list(table.skipped),
            second_table_row=table.second_table_row,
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
        second_table_row=table.second_table_row,
        missing_fields=_unbound(table),
        unmapped_columns=table.unmapped_columns,
        opening_balance=opening,
        closing_balance=closing,
        preamble=table.preamble,
    )


def parse_trial_balance(
    data: bytes, sheet_name: str | None = None, *, profile: dict[str, int | None] | None = None
) -> ParsedTrialBalance:
    table = parse_table(data, DocumentKind.TRIAL_BALANCE, sheet_name, profile=profile)
    if not table.ok:
        return ParsedTrialBalance(
            kind=DocumentKind.TRIAL_BALANCE,
            sheet_name=table.sheet_name,
            header_row=table.mapping.header_row if table.mapping else None,
            mapping=table.mapping,
            skipped=list(table.skipped),
            second_table_row=table.second_table_row,
            unmapped_columns=table.unmapped_columns,
            error=table.error,
        )

    bound = frozenset(binding.field for binding in table.mapping.bindings if binding.bound)
    named = {} if "gl_account_code" in bound else _identities(table)
    accounts = []
    for record in table.rows:
        opening_debit, opening_credit = _split_balance(record, "opening")
        closing_debit, closing_credit = _split_balance(record, "closing")
        period_debit, period_credit, period_net = _split_movement(record, bound)
        accounts.append(
            LedgerAccount(
                row_number=record.row_number,
                gl_account_code=record.get("gl_account_code") or named.get(record.row_number),
                account_name=record.get("account_name"),
                account_type=record.get("account_type"),
                opening_debit=opening_debit,
                opening_credit=opening_credit,
                period_debit=period_debit,
                period_credit=period_credit,
                closing_debit=closing_debit,
                closing_credit=closing_credit,
                period_net=period_net,
                raw=dict(record.raw),
            )
        )
    # An all-levels export carries each heading account as the sum of the
    # accounts beneath it, and those accounts too. Read through the leaves, so
    # nothing is counted once per level it sits under. See hierarchy.
    summed = totals(accounts)
    accounts = [account for account in accounts if account.row_number not in summed]
    set_aside = [
        SkippedRow(
            row,
            f"The total of account(s) {', '.join(codes)} beneath it on this sheet - an export "
            "listing every level of the chart. Read through those accounts rather than counted "
            "a second time.",
            kind="heading",
        )
        for row, codes in sorted(summed.items())
    ]
    return ParsedTrialBalance(
        kind=DocumentKind.TRIAL_BALANCE,
        sheet_name=table.sheet_name,
        header_row=table.mapping.header_row,
        mapping=table.mapping,
        accounts=accounts,
        skipped=list(table.skipped) + set_aside,
        second_table_row=table.second_table_row,
        missing_fields=_unbound(table),
        unmapped_columns=table.unmapped_columns,
        stated_totals=dict(table.stated_totals),
        stated_totals_row=table.stated_totals_row,
    )


def _identities(table: ParsedTable) -> dict[int, str]:
    """Each account's identity from the file's own words, where it carries no codes.

    The name, where every name on the sheet is different. Where names repeat -
    eight lines called "CWIP", one per kind of project cost - the name alone
    would make eight accounts one, and the classification remembered against
    it would land on all of them. Then the name is qualified by another column
    the file wrote on the row: the leftmost one no field reads that tells every
    row apart, "Interest expense / CWIP" beside "Bank Charges / CWIP". Nothing
    is composed beyond the file's own text, and where no column tells the rows
    apart the qualifier that tells most of them apart is used and the repeats
    are left for the identity check to report.
    """
    names = {record.row_number: str(record.get("account_name") or "").strip() for record in table.rows}
    if len(set(names.values())) == len(names):
        return {row: name for row, name in names.items() if name}

    columns = sorted({index for record in table.rows for index in record.unread})
    best: tuple[int, dict[int, str]] | None = None
    for index in columns:
        cells = {record.row_number: record.unread.get(index, "") for record in table.rows}
        if all(_looks_like_figure(cell) for cell in cells.values() if cell):
            continue
        composed = {
            row: f"{cells[row]} / {name}" if cells[row] and cells[row] != name else name
            for row, name in names.items()
        }
        repeats = len(composed) - len(set(composed.values()))
        if best is None or repeats < best[0]:
            best = (repeats, composed)
        if repeats == 0:
            break
    chosen = best[1] if best is not None else names
    return {row: identity for row, identity in chosen.items() if identity}


def _looks_like_figure(cell: str) -> bool:
    return money(cell) is not None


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


def _split_balance(record, tier: str) -> tuple[Decimal | None, Decimal | None]:
    """A tier's balance as a debit and a credit, from either way it was written.

    There is no standard trial balance. Plenty of systems present each tier as
    two columns and plenty present it as one signed figure, and a parser that
    reads only the first reports an ordinary export as one it cannot read.

    A signed balance loses nothing, which is why this conversion is safe where
    the movement's is not: a balance is a position and a position stands on one
    side, so -5,000 is a credit of 5,000 and there is no second reading. Zero is
    a stated balance of zero and lands on the debit side, because an account
    that stated nothing and an account that stated nothing owing are different
    answers and the checks downstream separate them by whether the column is
    None.
    """
    debit = record.get(f"{tier}_debit")
    credit = record.get(f"{tier}_credit")
    if debit is not None or credit is not None:
        return debit, credit
    balance = record.get(f"{tier}_balance")
    if balance is None:
        return None, None
    return (None, -balance) if balance < 0 else (balance, None)


def _split_movement(record, bound: frozenset[str]) -> tuple[Decimal | None, Decimal | None, Decimal | None]:
    """The period's debits, its credits, and its net - whichever the file stated.

    Four shapes arrive and three of them are lossless. Two movement columns are
    read exactly as they are. One column with a Dr/Cr marker beside it is the
    ledger's version of what a bank does with a single Amount column, and the
    marker separates it precisely. One column headed for a side - an export
    writing only مدين - is that side, with a negative figure in it meaning the
    other, the way a withdrawal written negative in a deposits column does.

    The fourth is a single unmarked signed column, and it is the one that has to
    stay apart. It says what the account moved by and not what was posted
    through it, and no arithmetic recovers the second from the first. So it
    lands in ``period_net``, where the comparisons that need one side alone will
    not find it and will say why rather than reading a net figure as a gross
    one.

    Which shape a file is in is a fact about the file, so it is read from the
    mapping rather than from the row. A two-column export leaving the credit
    cell of a reversal blank is not a one-column export, and a negative debit on
    such a row is what the taxpayer's own system wrote in the column it
    labelled; only where a single column is carrying both sides does its sign
    stand in for a direction nothing else states.
    """
    debit = record.get("period_debit")
    credit = record.get("period_credit")
    two_columns = "period_debit" in bound and "period_credit" in bound
    if two_columns and (debit is not None or credit is not None):
        return debit, credit, None

    amount = debit if debit is not None else credit
    headed = amount is not None
    if not headed:
        amount = record.get("period_movement")
    if amount is None:
        return None, None, None

    # The marker decides wherever it is legible, and takes the magnitude with
    # it. It is the file's own statement of the side; a sign is an inference
    # from a convention the file never declared, so where the two disagree the
    # statement wins.
    marker = str(record.get("movement_direction") or "")
    if marker:
        if _LEDGER_DEBIT.search(marker):
            return abs(amount), None, None
        if _LEDGER_CREDIT.search(marker):
            return None, abs(amount), None

    if headed:
        on_debit = debit is not None
        if amount < 0:
            on_debit = not on_debit
        return (abs(amount), None, None) if on_debit else (None, abs(amount), None)
    return None, None, amount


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
    """Fields the schema declares that this file did not answer.

    Two kinds of unbound field are not absences, and reporting either tells an
    auditor that a perfectly ordinary export is short of columns.

    ``NOT_NEEDED`` is the mapper's own finding that the field is redundant here:
    the columns that make it so are bound, and nothing downstream reads it. A
    six-column trial balance does not want its single-column variants listed as
    missing.

    And a field another bound column stands in for is one the parser derives
    rather than one the file omitted. This is the same statement from the other
    end, and it is what keeps the two shapes of a trial balance symmetrical: a
    file writing one signed balance per tier is not missing four columns, it
    wrote them as two.

    What a stand-in cannot carry is a separate question, and not this one's. A
    signed movement column answers how much the account moved and not how much
    was posted each way, and the checks that need the second decline and name
    it. An absence reported here would say the file failed to supply a column;
    what is true is that it supplied a weaker one.
    """
    if table.mapping is None:
        return []
    bound = {b.field for b in table.mapping.bindings if b.bound}
    derived = {
        name
        for canonical in schema_for(table.kind)
        if canonical.name in bound
        for name in canonical.substitutes
    }
    return [
        b.field
        for b in table.mapping.bindings
        if not b.bound and b.resolution is not Resolution.NOT_NEEDED and b.field not in derived
    ]
