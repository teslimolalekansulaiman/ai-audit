"""The rule engine.

A rule is a declarative spec plus a pure function over parsed datasets. Rules
declare the datasets they need; the executor runs those whose inputs are present
and records the rest as ``NOT_RUN`` with the missing dataset named. A rule whose
input is absent never produces a pass or a failure.

Nothing here knows about HTTP, React or the database - the executor returns
outcomes and the caller persists them. That is what keeps rule logic out of the
UI, where it could not be tested.
"""

from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import TYPE_CHECKING, Protocol

from ..domain.accounts import AccountRole, family
from ..domain.documents import DocumentKind
from ..domain.money import ZERO, MaterialityPolicy, TolerancePolicy, quantise, standard_rate_on
from ..investigation.enums import REGISTER_DATASETS, DatasetKind, RuleCategory, RuleStatus, Severity
from .unsettled import Trusted, Unsettled

if TYPE_CHECKING:  # pragma: no cover - sign.py reads this module, so the cycle is real
    from .sign import Settlement


# ------------------------------------------------------------------- inputs
@dataclass(slots=True)
class RowView:
    """One register line, as a rule sees it."""

    row_id: object
    row_number: int
    invoice_number: str | None
    invoice_date: date | None
    counterparty_tax_id: str | None
    counterparty_name: str | None
    description: str | None
    amount_excl_vat: Decimal | None
    vat_charged: Decimal | None
    total_incl_vat: Decimal | None
    implied_vat_rate: Decimal | None
    #: The invoice this line adjusts, where it adjusts one. Only a credit note
    #: references an earlier document, which is what identifies it - the sign
    #: cannot, because both conventions for writing one are in use.
    original_invoice_number: str | None = None

    #: How the file says the supply was treated. Zero-rated and exempt are
    #: different treatments attracting different rules, and without this they
    #: are the same row.
    supply_category: str | None = None
    #: The rate as stated. Distinct from implied_vat_rate, which is what the
    #: arithmetic produces - the gap between them separates a wrong rate from a
    #: wrong base.
    vat_rate: Decimal | None = None
    payment_status: str | None = None
    #: Purchases. None means the file did not say, which is not the same as no.
    recoverable_flag: bool | None = None
    non_recoverable_amount: Decimal | None = None
    gl_account: str | None = None

    #: How much was supplied, in what unit, and what the file calls the line.
    #: Read where a file carries them and absent where it does not, which is
    #: most files - a rule that wants a unit price says it could not run rather
    #: than dividing by nothing.
    quantity: Decimal | None = None
    unit_of_measure: str | None = None
    line_type: str | None = None

    #: The currency the line was invoiced in, the rate it was converted to
    #: riyals at, and its figures before conversion - where the file says.
    invoice_currency: str | None = None
    exchange_rate: Decimal | None = None
    foreign_net_amount: Decimal | None = None
    foreign_vat: Decimal | None = None
    #: Where the other party is, as the file states it. Read beside the
    #: currency and the VAT charged as evidence of whether a purchase crossed
    #: the border; nothing concludes from it alone.
    counterparty_country: str | None = None
    #: Every cell the file filled on this line, as it wrote it, keyed by the
    #: column it was read into. What a check quotes when the value it needed is
    #: missing: an empty date and a date of "31/02/2025" are different findings,
    #: and the typed field above is None for both.
    cells: dict[str, str] = field(default_factory=dict)

    @property
    def reference(self) -> str:
        return self.invoice_number or f"row {self.row_number}"

    @property
    def is_credit_note(self) -> bool:
        return bool(self.original_invoice_number)

    def contributes(self, value: Decimal | None) -> Decimal | None:
        """What this line adds to the period. A note reduces it, either sign."""
        if value is None or not self.is_credit_note:
            return value
        return -abs(value)


@dataclass(slots=True)
class RegisterView:
    dataset_id: object
    kind: DatasetKind
    rows: list[RowView]
    missing_fields: list[str] = field(default_factory=list)
    #: Columns the file carried that no canonical field was bound to.
    unmapped_columns: list[str] = field(default_factory=list)
    total_amount: Decimal = Decimal("0.00")
    total_vat: Decimal = Decimal("0.00")
    total_gross: Decimal = Decimal("0.00")
    #: What the return settled about the way this register writes its amounts,
    #: where it settled anything. Set once when the context is built, before
    #: any rule runs, so a rule reads figures rather than signs. ``None`` is
    #: the ordinary answer and means the amounts are exactly as the file wrote
    #: them - see :mod:`app.rules.sign`.
    sign_settled: "Settlement | None" = None


@dataclass(frozen=True, slots=True)
class ReturnLineView:
    """One row of a return box as the form states it - see :class:`app.ingest.returns.ReturnLine`."""

    code: str
    label: str
    amount: Decimal | None
    adjustment: Decimal | None
    vat: Decimal | None
    #: The rate the row itself states, as a fraction; None where it states none.
    rate: Decimal | None = None
    #: "column" or "label" where a rate was stated, "" where none was.
    rate_source: str = ""
    row_number: int = 0
    #: True where the line is the box itself, because the return was read
    #: before its rows were kept apart. Its figures are the box's, and nothing
    #: about the rows behind them is known.
    whole_box: bool = False


def return_lines(stored: Sequence[Mapping] | None) -> tuple[ReturnLineView, ...]:
    """A box's rows as stored on it, read back as lines. Empty where none were kept."""

    def figure(value: object) -> Decimal | None:
        return None if value in (None, "") else Decimal(str(value))

    return tuple(
        ReturnLineView(
            code=str(entry.get("code") or ""),
            label=str(entry.get("label") or ""),
            amount=figure(entry.get("amount")),
            adjustment=figure(entry.get("adjustment")),
            vat=figure(entry.get("vat")),
            rate=figure(entry.get("rate")),
            rate_source=str(entry.get("rate_source") or ""),
            row_number=int(entry.get("row") or 0),
        )
        for entry in stored or ()
        if isinstance(entry, Mapping)
    )


@dataclass(slots=True)
class ReturnView:
    dataset_id: object
    amounts: dict[str, Decimal | None]
    vats: dict[str, Decimal | None]
    period_from: date | None = None
    period_to: date | None = None
    #: Rows the return states that no box on this platform's list matched.
    #:
    #: The difference between a box the taxpayer left blank and a box this
    #: could not find, which is the difference between a finding about them and
    #: a limitation of our reading. Without it they are the same absence: a real
    #: return stating standard-rated purchases of SAR 400,000 under a wording
    #: the list did not carry was reported as a Critical for leaving the box
    #: empty, and the two comparisons that needed the figure declined for want
    #: of a side the file had stated all along.
    unread: tuple[str, ...] = ()
    #: Each box's rows as the form states them, by box key. Empty for a box
    #: read before its rows were kept apart; :meth:`lines` then stands the box
    #: in for its one line.
    box_lines: dict[str, tuple[ReturnLineView, ...]] = field(default_factory=dict)
    #: Each box's adjustments, where the form carries an adjustment column.
    adjustments: dict[str, Decimal | None] = field(default_factory=dict)

    def amount(self, key: str) -> Decimal | None:
        return self.amounts.get(key)

    def vat(self, key: str) -> Decimal | None:
        return self.vats.get(key)

    def adjustment(self, key: str) -> Decimal | None:
        return self.adjustments.get(key)

    def lines(self, key: str) -> tuple[ReturnLineView, ...]:
        """The rows a box is made of, or the box itself where its rows were not kept.

        Never empty for a box the return states: a check reading lines reads
        the box as one line rather than reading nothing, and says so through
        :attr:`ReturnLineView.whole_box`.
        """
        kept = self.box_lines.get(key)
        if kept:
            return kept
        if key not in self.amounts and key not in self.vats:
            return ()
        return (
            ReturnLineView(
                code="",
                label=key.replace("_", " "),
                amount=self.amounts.get(key),
                adjustment=self.adjustments.get(key),
                vat=self.vats.get(key),
                whole_box=True,
            ),
        )

    @property
    def read_every_row(self) -> bool:
        """Whether every labelled row of the return reached a box."""
        return not self.unread


@dataclass(slots=True)
class BankLineView:
    """One bank transaction, as a rule sees it."""

    row_id: object
    row_number: int
    transaction_date: date | None
    description: str | None
    counterparty_ref: str | None
    deposit_amount: Decimal | None
    withdrawal_amount: Decimal | None
    running_balance: Decimal | None
    #: Every cell the file filled on this line, as it wrote it, keyed by the
    #: column it was read into. What a check quotes when the value it needed is
    #: missing: an empty date and a date of "31/02/2025" are different findings,
    #: and the typed field above is None for both.
    cells: dict[str, str] = field(default_factory=dict)

    @property
    def reference(self) -> str:
        parts = [self.transaction_date.isoformat() if self.transaction_date else "", self.description or ""]
        return " ".join(p for p in parts if p).strip() or f"row {self.row_number}"

    @property
    def net_movement(self) -> Decimal:
        return (self.deposit_amount or Decimal("0.00")) - (self.withdrawal_amount or Decimal("0.00"))

    @property
    def is_deposit(self) -> bool:
        return bool(self.deposit_amount and self.deposit_amount > 0)


@dataclass(slots=True)
class BankView:
    dataset_id: object
    lines: list[BankLineView]
    #: Which account this statement is for, where anybody has said. Absent on
    #: most exports and absent is not "unknown bank": it is a limit on what can
    #: be concluded from the file, and one the screen has to carry rather than
    #: have guessed from a header row.
    account_reference: str | None = None
    missing_fields: list[str] = field(default_factory=list)
    #: Columns the file carried that no canonical field was bound to.
    unmapped_columns: list[str] = field(default_factory=list)
    total_deposits: Decimal = Decimal("0.00")
    total_withdrawals: Decimal = Decimal("0.00")
    #: What the statement itself says its balance was at each end of the
    #: period. Absent on most exports, and absent is not zero: a statement that
    #: states neither cannot be walked, which is a limit on what can be said
    #: about it rather than a fault in it.
    opening_balance: Decimal | None = None
    closing_balance: Decimal | None = None

    def deposits(self) -> list[BankLineView]:
        return [line for line in self.lines if line.is_deposit]


@dataclass(slots=True)
class LedgerAccountView:
    """One trial balance account, as a rule sees it."""

    row_id: object
    row_number: int
    gl_account_code: str | None
    account_name: str | None
    account_type: str | None
    opening_debit: Decimal | None
    opening_credit: Decimal | None
    period_debit: Decimal | None
    period_credit: Decimal | None
    closing_debit: Decimal | None
    closing_credit: Decimal | None
    #: The period's movement where the file wrote it as one signed figure and
    #: said nothing about which side it fell on. Debit less credit.
    #:
    #: Held apart from the two columns above, and every rule here depends on
    #: that. A net movement is the two sides already cancelled against each
    #: other - an account billed a million and settled a million moved by
    #: nothing - so the checks needing one side alone find nothing here and say
    #: the file states the movement net. The checks that only need the netting
    #: read :attr:`period_movement`, which answers from either shape.
    period_net: Decimal | None = None
    #: What this round took the account to be, or None where it took nothing.
    #:
    #: The confirmed role, ordinarily - and a rule reading this still gets only
    #: what an auditor settled, because that is what a round takes unless it was
    #: told otherwise. Where the auditor chose to run without settling, this is
    #: the role a model proposed and :attr:`settled` is False.
    #:
    #: None stays the state the gate exists for: an account nothing has read and
    #: nobody has confirmed is not one a reconciliation may use, and a rule
    #: reading this declines rather than falling back to the account's name.
    role: AccountRole | None = None
    #: Whether :attr:`role` is what an auditor settled, as against what a model
    #: proposed and a round was told to proceed on.
    #:
    #: True on an account with no role at all, because nothing was taken on a
    #: proposal there either - the absence is the answer, and counting it as an
    #: unsettled basis would report a chart nobody has read as a chart somebody
    #: half-read.
    settled: bool = True
    #: What was proposed for this account and nobody has confirmed: a model's
    #: reading, the file's own type, or an earlier case's confirmation waiting
    #: to be accepted on this one. None where it is confirmed or nothing was
    #: proposed. Never read by :meth:`LedgerView.by_role` - a check sees
    #: :attr:`role` - and read only to say which accounts a held comparison is
    #: waiting on and what it would show on them, labelled as that.
    proposed: AccountRole | None = None
    #: Every cell the file filled on this line, as it wrote it, keyed by the
    #: column it was read into. What a check quotes about a row it cannot name:
    #: a line with no code and no name is a subtotal, a heading or an account
    #: somebody left unlabelled, and only what else it says tells them apart.
    cells: dict[str, str] = field(default_factory=dict)

    @property
    def reference(self) -> str:
        code, name = (self.gl_account_code or "").strip(), (self.account_name or "").strip()
        # A chart with no codes identifies an account by its own words, name
        # last - and the name is not worth saying twice.
        if name and (code == name or code.endswith(f" / {name}")):
            return code
        return " ".join(p for p in (code, name) if p) or f"row {self.row_number}"

    @property
    def period_movement(self) -> Decimal:
        """Debit less credit, from whichever shape the file stated.

        Netting is all this asks for, and a net column already is the netting.
        """
        if self.period_debit is None and self.period_credit is None:
            return self.period_net or Decimal("0.00")
        return (self.period_debit or Decimal("0.00")) - (self.period_credit or Decimal("0.00"))

    @property
    def states_movement(self) -> bool:
        """Whether the file said anything at all about what moved this period.

        Weaker than :attr:`states_both_sides` on purpose. This asks whether a
        figure for the period exists; that asks whether it can be taken apart.
        """
        return self.period_debit is not None or self.period_credit is not None or self.period_net is not None

    @property
    def states_both_sides(self) -> bool:
        """Whether the debits and the credits of the period are stated separately."""
        return self.period_debit is not None or self.period_credit is not None

    @property
    def closing_balance(self) -> Decimal:
        return (self.closing_debit or Decimal("0.00")) - (self.closing_credit or Decimal("0.00"))

    def matches(self, *words: str) -> bool:
        """Whether the account name or code mentions any of these words.

        Nothing in the application calls this, and nothing should. It was the
        first attempt at finding a VAT control account and it is the defect the
        confirmed role exists to replace: there is no standard chart of
        accounts, so a word list over the names works for exactly the charts it
        was written against and mis-maps every other one in silence. Kept only
        because removing a public helper is a separate change from the one that
        made it unnecessary; :attr:`role` is what a rule reads.
        """
        haystack = f"{self.gl_account_code or ''} {self.account_name or ''}".lower()
        return any(word.lower() in haystack for word in words)


@dataclass(slots=True)
class LedgerView:
    dataset_id: object
    accounts: list[LedgerAccountView]
    missing_fields: list[str] = field(default_factory=list)
    #: Columns the file carried that no canonical field was bound to.
    unmapped_columns: list[str] = field(default_factory=list)
    total_debits: Decimal = Decimal("0.00")
    total_credits: Decimal = Decimal("0.00")
    #: What the file's own totals line claimed each column came to, by canonical
    #: column. Empty where the file stated none, which is a real answer and the
    #: one a check comparing against it has to report rather than assume.
    stated_totals: dict[str, Decimal] = field(default_factory=dict)
    #: Where to record an account handed out on a role nobody settled. Wired in
    #: by :meth:`RuleContext.__post_init__`, so a view built for a test and read
    #: directly simply records nothing rather than failing.
    unsettled: Unsettled | None = None

    def find(self, *words: str) -> list[LedgerAccountView]:
        """Accounts whose name mentions a word. See :meth:`LedgerAccountView.matches`
        for why nothing calls this and nothing should."""
        return [account for account in self.accounts if account.matches(*words)]

    def by_role(self, *roles: AccountRole) -> list[LedgerAccountView]:
        """The accounts this round took to be one of these roles, or a kind of one.

        What an auditor confirmed, ordinarily, and an account whose role was
        proposed and not settled is absent - which is what makes a rule reading
        this decline rather than analyse on a reading nobody signed. The
        exception is a round the auditor told to proceed on proposals: then the
        proposed role is handed out too, each account still saying that nobody
        settled it, and every account handed out that way is recorded on
        :attr:`unsettled` so the finding built from it can say what it rested on.

        Asking for a role asks for its kinds with it - see
        :func:`app.domain.accounts.family`. A rule that wants every trade
        receivable says ``RECEIVABLES`` and reads the domestic and the export
        ones too; it does not have to be rewritten each time the taxonomy learns
        a distinction, and more to the point it does not silently start reading
        nothing the first time an auditor confirms the finer role.
        """
        return self._taken(family(*roles))

    def _taken(self, wanted: frozenset[AccountRole] | set[AccountRole]) -> list[LedgerAccountView]:
        """The accounts holding one of these roles exactly, recorded as read."""
        found = [account for account in self.accounts if account.role in wanted]
        if self.unsettled is not None:
            for account in found:
                if not account.settled:
                    self.unsettled.took_role(account.reference)
        return found

    def revenue_contra(self) -> list[LedgerAccountView]:
        """What reduces revenue on the revenue side: returns, rebates, discounts allowed.

        The contra family less its stock-side kind. Goods that came back reach
        the books twice - at the price they were sold at, against revenue, and
        at cost, back into stock - and only the first is revenue's to net. Read
        as one family, the cost entry was subtracted from revenue too: on a
        real chart the books stood 292,759.46 above the return, the returns
        account carried 292,759.43 of it, and the stock-side entry of 2,043.90
        left a residual nothing on the file explained. Every comparison of
        revenue with what was declared reads this, so they cannot disagree
        about which accounts came back.
        """
        return self._taken(family(AccountRole.REVENUE_CONTRA) - family(AccountRole.SALES_RETURNS_INVENTORY))

    @property
    def awaiting_a_role(self) -> list[LedgerAccountView]:
        """Accounts this round took nothing to be. What a declining rule counts."""
        return [account for account in self.accounts if account.role is None]

    def proposed_as(self, *roles: AccountRole) -> list[LedgerAccountView]:
        """Accounts nobody has confirmed whose proposal is one of these roles.

        The accounts a comparison held for want of confirmed roles is actually
        waiting on. Naming them is the difference between "no account has been
        classified" - true, and no help with four hundred of them - and "VAT,
        proposed as the input tax control, is waiting for you".
        """
        wanted = family(*roles)
        return [account for account in self.accounts if account.role is None and account.proposed in wanted]

    def on_proposals(self) -> "LedgerView":
        """This chart with each unconfirmed proposal taken as the account's role.

        For saying what a held comparison would show, never for concluding it.
        Every account taken this way is unsettled, so a figure summed from it
        says so; and the copy is detached from the recorder of the context it
        came from, so reading it leaves nothing on what the checks rested on.
        An account proposed as unclassified is left without a role, and travels
        as value nobody has placed, exactly as it does on the chart itself.
        """
        return replace(
            self,
            accounts=[
                replace(account, role=account.proposed, settled=False)
                if account.role is None
                and account.proposed is not None
                and account.proposed is not AccountRole.UNCLASSIFIED
                else account
                for account in self.accounts
            ],
            unsettled=None,
        )

    @property
    def taken_on_a_proposal(self) -> list[LedgerAccountView]:
        """Accounts whose role is a model's reading that nobody has settled.

        Empty on every round that was not told to proceed without the
        confirmations, which is every round by default. Where it is not empty,
        it is what a figure summed from this chart rested on and what an
        auditor still owes a decision about.
        """
        return [account for account in self.accounts if account.role is not None and not account.settled]

    @property
    def roles_confirmed(self) -> bool:
        """Whether every account on this trial balance has been settled.

        The strongest state, and no longer what any comparison waits on. A
        comparison waits on having something of its own to sum - see
        :meth:`reads_anything` - and reports the rest of the chart as value
        nobody has placed. Requiring this was the gate, and it meant an auditor
        who settled the five revenue accounts a comparison reads got nothing at
        all until they had also settled the hundred and fourteen it does not.
        """
        return bool(self.accounts) and not self.awaiting_a_role

    @property
    def chart_settled(self) -> bool:
        """Whether every account on the chart carries a role an auditor agreed.

        The one state in which a role nobody holds is a statement about the
        books rather than a gap in the reading. With every account settled and
        none of them revenue, the books record no revenue - and a return
        declaring sales against that is a comparison with an answer, not one to
        decline. Short of it - an account still unread, or one read only on a
        model's proposal - the absence may be the account nobody has placed, and
        the comparisons decline as before.
        """
        return self.roles_confirmed and not self.taken_on_a_proposal

    def none_of(self, *roles: AccountRole) -> bool:
        """Whether the books state that they hold none of these roles.

        True only on a settled chart with no account of any of them. A chart
        still being read says nothing about an absence; see :attr:`chart_settled`.
        """
        return self.chart_settled and not self.by_role(*roles)

    def reads_anything(self, *roles: AccountRole) -> bool:
        """Whether this chart has a confirmed account any of these roles covers.

        What a comparison over the books actually needs. Below this there is no
        population: a revenue comparison on a chart where nobody has confirmed a
        revenue account is not a weak comparison, it is an empty one, and the
        decline is the honest answer.

        Above it the comparison draws on what was confirmed and the unplaced
        remainder travels as :attr:`unplaced_movement` - which is how a figure
        that may be understated is reported as a band rather than as a result.
        """
        return bool(self.by_role(*roles))

    @property
    def unplaced_movement(self) -> Decimal:
        """What the accounts nobody has classified moved by, as a magnitude.

        The width an unclassified chart puts on every comparison over the books.
        An account nobody has placed could be on either side of any of them, and
        the two ways of guessing are wrong in opposite directions: left out, it
        understates the books and manufactures a clean match; put in, it
        overstates them and manufactures a difference. So it is carried apart
        and the answer becomes a band - the same treatment a bank narrative
        nobody could read already gets.

        Summed as absolute values rather than netted. Netting is what a
        comparison does to accounts whose side it knows; these are accounts
        whose side nobody knows, so a debit and a credit cancelling to nil would
        report a chart as fully placed when neither account has been looked at.
        """
        return quantise(
            sum((abs(account.period_movement) for account in self.awaiting_a_role), Decimal("0.00"))
        )

    @property
    def states_both_sides(self) -> bool:
        """Whether the file states the period's debits and credits separately.

        The gate for every comparison that needs one side of the movement on
        its own. Neither the difference between two balances nor a single net
        movement column can be taken apart into the two: a receivable billed a
        million and collected a million moved by nothing, and both shapes say
        so without saying what was billed. Asked of the file rather than of any
        one account, because a trial balance carries these columns or it does
        not.

        This was called ``states_movement``, and the two are now distinct
        questions: a file can state a movement and still not state its sides.
        """
        return any(account.states_both_sides for account in self.accounts)

    @property
    def states_movement(self) -> bool:
        """Whether any figure for the period can be taken from the file at all.

        True of a net movement column as well as of a pair, because the checks
        reading this only net the two against each other and a net column is
        already that.
        """
        return any(account.states_movement for account in self.accounts)


@dataclass(slots=True)
class CustomsLineView:
    """One customs declaration, as a rule sees it. Either direction."""

    row_id: object
    row_number: int
    declaration_number: str | None
    provisional_number: str | None
    declaration_date: date | None
    #: The declaration's own date in the calendar it was filed under, as text.
    hijri_date: str | None
    trader_name: str | None
    trader_vatin: str | None
    origin_country: str | None
    destination_country: str | None
    description: str | None
    hs_code: str | None
    invoice_quantity: Decimal | None
    invoice_currency: str | None
    gross_weight: Decimal | None
    net_weight: Decimal | None
    customs_value: Decimal | None
    #: Imports only. An export is charged neither, and its schema declares
    #: neither, so on an export register both are always None and nothing reads
    #: them. On an import, None means the file did not say - which is not the
    #: same as nothing having been paid.
    customs_duty: Decimal | None
    import_vat: Decimal | None
    #: Imports only: the VAT due on the declaration, where the file states it.
    expected_vat: Decimal | None = None
    #: Whether ``customs_value`` was derived from the expected VAT at the
    #: standard rate, the file stating no value.
    value_derived: bool = False
    #: Every cell the file filled on this line, as it wrote it, keyed by the
    #: column it was read into. What a check quotes when the value it needed is
    #: missing: an empty date and a date of "31/02/2025" are different findings,
    #: and the typed field above is None for both.
    cells: dict[str, str] = field(default_factory=dict)

    @property
    def reference(self) -> str:
        return self.declaration_number or self.provisional_number or f"row {self.row_number}"


@dataclass(slots=True)
class CustomsView:
    dataset_id: object
    #: Which way the goods went. The lines are identical either way, so nothing
    #: but this says whether a total belongs beside the return's import box or
    #: its export box.
    kind: DatasetKind = DatasetKind.CUSTOMS_IMPORT
    lines: list[CustomsLineView] = field(default_factory=list)
    missing_fields: list[str] = field(default_factory=list)
    #: Columns the file carried that no canonical field was bound to.
    unmapped_columns: list[str] = field(default_factory=list)
    #: Every invoice currency the file names. More than one is not an error -
    #: the value column is stated in riyals - but it is worth an auditor's eye.
    currencies: list[str] = field(default_factory=list)
    total_value: Decimal = Decimal("0.00")
    total_vat: Decimal = Decimal("0.00")
    total_duty: Decimal = Decimal("0.00")


@dataclass(frozen=True, slots=True)
class LinePart:
    """One part of a bank credit the auditor divided, and what it was placed as.

    ``reading`` has the shape of a stored reading of a wording - a label, the
    exclusion or the business it was filed under, an account it names - so the
    comparison places a part exactly as it places a line.
    """

    amount: Decimal
    reading: object


@dataclass(slots=True)
class RuleContext:
    """Everything a rule may read. Policies are snapshotted per round."""

    datasets: dict[DatasetKind, object]
    tolerance: TolerancePolicy
    materiality: MaterialityPolicy
    round_number: int
    period_from: date | None = None
    period_to: date | None = None
    #: Who is being audited, as the registration states it. Read by the checks
    #: that ask whether a document is about this taxpayer at all - a customs
    #: declaration names its trader, and a register of declarations filed by
    #: somebody else supports nothing on this case. Absent on a context built
    #: without a case behind it, and a check that needs it says so rather than
    #: comparing against nothing.
    taxpayer_tin: str | None = None
    taxpayer_vat_number: str | None = None
    #: Bank accounts established to be the taxpayer's, with their separators
    #: taken out. A fact about the taxpayer rather than about any one document,
    #: which is why it sits here beside the tax numbers: a credit described as
    #: a transfer from one of them is a transfer, and the same credit described
    #: the same way from an account nobody has established is a claim.
    taxpayer_accounts: frozenset[str] = frozenset()
    #: Names the taxpayer is established to trade under, normalised. The other
    #: half of the same fact, and here for the same reason: a narrative reading
    #: "transfer to ABC Trading Co." names no account at all, so the accounts
    #: alone could not check it - and the comparison read it as established
    #: anyway, because a line that named nothing passed a test that only looked
    #: at accounts. Held as references rather than as the rows that established
    #: them; a rule has no business with an ORM row.
    taxpayer_names: frozenset[str] = frozenset()
    #: What each distinct wording was read as, for the questions that have been
    #: asked of them, keyed question then wording fingerprint.
    #:
    #: Confirmed readings, unless :attr:`on_proposals` - then every reading
    #: there is, each still carrying whether anybody agreed it. A comparison
    #: built on proposals reports a figure nobody has stood behind, which is
    #: why that is a decision an auditor takes rather than a default.
    receipt_readings: dict[str, dict[str, object]] = field(default_factory=dict)
    #: Every reading there is, agreed or not, for the one thing a check may do
    #: with a proposal on an ordinary round: say what it *would* show, labelled
    #: as resting on readings nobody has agreed, beside the conclusion it
    #: declined to draw. Never read by :meth:`reading`, so nothing a check
    #: concludes can rest on it.
    proposed_readings: dict[str, dict[str, object]] = field(default_factory=dict)
    #: Bank credits the auditor divided, by the line's row id: each part with
    #: what it was placed as, in the reading's own shape.
    #:
    #: A reading is about words and one credit can be two things they do not
    #: separate - a deposit maturing with its interest. Where a line is here,
    #: its parts are placed instead of its wording's reading.
    line_parts: dict[object, tuple[LinePart, ...]] = field(default_factory=dict)
    #: Whether this round was told to proceed on readings nobody has settled.
    #:
    #: False is the default and the ordinary case: a check sees what an auditor
    #: agreed, and declines where they have agreed nothing. True is the
    #: auditor's own decision, taken at the warning before the round, and it
    #: changes what a check may read and nothing else - no reading becomes
    #: confirmed, no role is written, and every account and wording taken this
    #: way still says that nobody settled it.
    on_proposals: bool = False
    #: Documents attached to the case that could not be read, by the dataset
    #: each would have become, with what the reading said.
    #:
    #: Both an unattached document and an unreadable one reach a check as an
    #: absent dataset, and both used to be reported as "has not been provided" -
    #: which, about a file the auditor uploaded, is false, and sends them after a
    #: document they already gave instead of to the reason it was not read.
    unreadable: dict[DatasetKind, str] = field(default_factory=dict)
    #: What the checks read that nobody had settled, recorded as they read it.
    #:
    #: Written by :meth:`reading` and by :meth:`LedgerView.by_role`, cleared
    #: between checks by whichever engine is running them, and read off onto the
    #: outcome so a finding can say what it rested on. Empty on every ordinary
    #: round, because an ordinary round is handed confirmed answers only.
    unsettled: Unsettled = field(default_factory=Unsettled)

    def reading(self, question: str, wording: str | None) -> object | None:
        """What one wording was read as, for one question.

        Records the read where what comes back is a reading nobody has agreed.
        Here rather than in each rule because there are five call sites and one
        of them is the Critical half of a pair: a check that silently rests on a
        proposal is the thing this records against.
        """
        from ..investigation.receipts import fingerprint

        found = self.receipt_readings.get(question, {}).get(fingerprint(wording))
        if found is not None and not getattr(found, "confirmed", True):
            self.unsettled.took_wording(question, fingerprint(wording))
        return found

    def __post_init__(self) -> None:
        """Settle how each register writes its amounts, before any rule looks.

        Here rather than in the orchestrator because there are two places that
        build a context and a third that builds one for tests, and a guarantee
        honoured in two of three is not a guarantee. A rule cannot opt out of
        this and a rule written tomorrow inherits it, which is the difference
        between fixing the class of defect and fixing six of its instances.

        The same argument puts the recorder's wiring here. A view that was never
        given one records nothing, which on a round running on proposals is a
        finding that does not say what it rested on - silently, and only on the
        path that builds a context the other way.
        """
        from .sign import apply as _apply_sign
        from .sign import settle as _settle_sign

        ledger = self.ledger()
        if ledger is not None:
            ledger.unsettled = self.unsettled

        declared = self.vat_return()
        # Every register the case can hold. Named as two for as long as there
        # were two, which quietly meant a listing filed apart was never settled
        # even once the settlement knew how to - the list REGISTER_DATASETS
        # exists to stop being restated is restated here.
        for kind in REGISTER_DATASETS:
            view = self.register(kind)
            if view is None or view.sign_settled is not None:
                continue
            settlement = _settle_sign(view, declared, self.tolerance)
            if settlement is not None:
                _apply_sign(view, settlement)

    def has(self, *kinds: DatasetKind) -> bool:
        return all(kind in self.datasets for kind in kinds)

    def register(self, kind: DatasetKind) -> RegisterView | None:
        value = self.datasets.get(kind)
        return value if isinstance(value, RegisterView) else None

    def vat_return(self) -> ReturnView | None:
        value = self.datasets.get(DatasetKind.VAT_RETURN)
        return value if isinstance(value, ReturnView) else None

    def bank(self) -> BankView | None:
        value = self.datasets.get(DatasetKind.BANK_STATEMENT)
        return value if isinstance(value, BankView) else None

    def ledger(self) -> LedgerView | None:
        value = self.datasets.get(DatasetKind.TRIAL_BALANCE)
        return value if isinstance(value, LedgerView) else None

    def customs(self, kind: DatasetKind) -> CustomsView | None:
        """The customs register for one direction, if this case holds it."""
        value = self.datasets.get(kind)
        return value if isinstance(value, CustomsView) else None

    def imports(self) -> CustomsView | None:
        return self.customs(DatasetKind.CUSTOMS_IMPORT)

    def exports(self) -> CustomsView | None:
        return self.customs(DatasetKind.CUSTOMS_EXPORT)

    @property
    def standard_rate(self) -> Decimal:
        """The rate in force for the period under audit, not today's rate."""
        anchor = self.period_to or self.period_from or date.today()
        return standard_rate_on(anchor)


# ------------------------------------------------------------------ outputs
@dataclass(slots=True)
class ExceptionRecord:
    reference: str
    computed: dict[str, str]
    amount: Decimal | None = None
    vat_impact: Decimal | None = None
    row_id: object = None
    dataset_id: object = None
    #: The other lines this exception is about, beside ``row_id``.
    #:
    #: A pair is one finding about two lines, and a repeated reference one
    #: about every row carrying it. Recorded against one of them, the screen
    #: showed that line alone with its partner reduced to a date in the figures
    #: - six pairs read as six unrelated invoices of six different amounts.
    with_rows: tuple[object, ...] = ()

    def __post_init__(self) -> None:
        # A figure the line did not state reached the screen as the word
        # "None" - a negative line's VAT, a bank line's empty column - because
        # a rule wrote ``str()`` of a value that was not there. Said once here
        # for every rule, in the words the rest of the engine uses for it.
        self.computed = {
            key: "not stated" if value is None or value == "None" else value
            for key, value in (self.computed or {}).items()
        }


@dataclass(slots=True)
class RuleOutcome:
    status: RuleStatus
    summary: str = ""
    records_evaluated: int = 0
    exceptions: list[ExceptionRecord] = field(default_factory=list)
    amount_affected: Decimal | None = None
    vat_impact: Decimal | None = None
    metrics: dict[str, str] = field(default_factory=dict)
    #: What this would come to as tax, if something the file has not settled
    #: turns out one way. Kept apart from ``vat_impact`` because it is not tax
    #: owed and must never be added to any figure that is: a supply carrying no
    #: VAT may be correctly zero rated, and the arithmetic of what it would
    #: attract if it were not is still worth an auditor's ranking. The condition
    #: itself is declared by the flag rather than repeated by every rule.
    conditional_vat: Decimal | None = None
    skipped_reason: str | None = None
    #: What a limitation of the file says about this finding. Not a caveat the
    #: rule wrote about itself: it is established before any rule runs, by
    #: looking at the document rather than at a row, and attached here so the
    #: explanation arrives with the finding instead of sitting elsewhere on the
    #: screen while a Critical claims a million riyals beside it.
    qualified_by: tuple[str, ...] = ()
    #: What this check read that nobody had settled, where it read any.
    #:
    #: A different statement from ``qualified_by`` and it must stay one. A
    #: limitation is a property of the file that makes a finding meaningless
    #: about the taxpayer; this is a finding the engine stands behind on a basis
    #: an auditor has not agreed - real, worth acting on, and not yet something
    #: to put to a taxpayer as established. Empty on every ordinary round.
    rested_on: tuple[Trusted, ...] = ()
    #: What one of ``exceptions`` is, in the word the screen counts them by.
    #:
    #: Most are rows. A check on the file's columns raises one per missing
    #: column, a pair check one per pair, a sequence check one per gap - and
    #: counted under "rows it took issue with", a statement of six rows read
    #: seven missing columns as seven rows out of six.
    unit: str = "row"

    @property
    def records_affected(self) -> int:
        return len(self.exceptions)

    @property
    def reports_a_figure(self) -> bool:
        """Whether this outcome puts a money figure in front of an auditor.

        The test a sign convention turns on. An outcome reporting a figure from
        a register whose amounts all point one way is reporting a number nobody
        has confirmed the meaning of; one reporting no figure - every line
        carries an invoice number - is untouched by which way they point.
        """
        return (
            self.amount_affected is not None
            or self.vat_impact is not None
            or self.conditional_vat is not None
        )


def passed(summary: str, evaluated: int = 0, **metrics: str) -> RuleOutcome:
    """Ran over a population and found nothing wrong in it.

    A pass is a statement about rows that were examined. Where none were, this
    returns NOT_RUN carrying the rule's own account of why - see
    :func:`examined_nothing`. The spec engine has kept that promise since it
    was written; this registry did not, and three of its rules returned a pass
    over an empty population with "rows examined: 0" beside it. Working rule 2
    is a property of the platform, not of whichever engine a rule happens to
    live on.
    """
    if evaluated <= 0:
        return not_run(examined_nothing(metrics, summary))
    return RuleOutcome(RuleStatus.PASSED, summary, records_evaluated=evaluated, metrics=metrics)


def not_run(reason: str) -> RuleOutcome:
    return RuleOutcome(RuleStatus.NOT_RUN, summary=reason, skipped_reason=reason)


def dataset_name(kind: DatasetKind) -> str:
    """A dataset as a sentence names it: ``BANK_STATEMENT`` as "Bank Statement"."""
    return kind.value.replace("_", " ").title()


def not_held(
    ctx: RuleContext,
    kinds: Iterable[DatasetKind],
    *,
    name: Callable[[DatasetKind], str] = dataset_name,
) -> str:
    """Why a check could not read what it needs, document by document.

    A document nobody attached and one attached that could not be read are
    different facts, with different remedies - an upload, or a look at why the
    file did not read - and they used to share one sentence: "has not been
    provided", which about the second is simply untrue. Each is now said as
    what it is, the unreadable one with the reason the reading gave.
    """
    wanted = list(dict.fromkeys(kinds))
    absent = [kind for kind in wanted if kind not in ctx.unreadable]
    said: list[str] = []
    if absent:
        names = ", ".join(sorted(name(kind) for kind in absent))
        said.append(f"Requires {names}, which has not been provided.")
    for kind in wanted:
        if kind in ctx.unreadable:
            reason = _sentence(ctx.unreadable[kind])
            said.append(f"Requires {name(kind)}, which is attached but could not be read: {reason}")
    return " ".join(said)


def _sentence(text: str) -> str:
    """A reason as the end of a sentence: stripped, and closed."""
    text = " ".join(str(text or "").split()) or "the file did not parse"
    return text if text[-1] in ".!?" else f"{text}."


def examined_nothing(metrics: Mapping[str, str], stated: str = "") -> str:
    """Why a rule that examined no rows examined no rows.

    The metrics a rule was already passing alongside its result usually say it
    outright - ``credit_notes="none in the register"`` - so they are read as the
    reason rather than discarded, and so is the sentence the rule wrote as its
    summary where it wrote one. Where a rule offered neither, the honest
    fallback still says what happened rather than implying a clean result.

    Shared by both engines, and defined here because the spec engine imports
    this module and not the other way round.
    """
    said = [stated.strip()] if stated and stated.strip() else []
    said += [
        f"{name.replace('_', ' ')}: {value}"
        for name, value in metrics.items()
        if value and not str(value).replace(".", "", 1).replace("-", "", 1).isdigit()
    ]
    tail = f" ({'; '.join(said)})" if said else ""
    return (
        "No row met this rule's preconditions, so nothing was tested. This is not a pass: "
        "the register may not carry the column the rule reads, or no line in it is of the "
        f"kind the rule applies to.{tail}"
    )


# ------------------------------------------------------------- concentration
@dataclass(frozen=True, slots=True)
class Concentration:
    """Who moved the most value, ranked by how much and not by which way.

    A concentration answers how much of a file sits with how few names, and
    that is a question about size. Ranking by signed total answers a different
    question, and on a register written entirely on the credit side it answers
    it backwards: the largest signed total is the least negative one, which is
    the smallest contributor. A purchase register of 78 credit lines reported
    its largest supplier as a SAR 52.17 line of gift bags at 0.0% of value, on
    a file whose largest supplier carried SAR 151,680.00 - 26.5% of it, and a
    sampling decision made off that figure looks at the wrong supplier.

    It is not a property of negative files. Any register mixing charges with
    reversals ranks wrong by signed total, and a denominator that nets the two
    off returns shares above 100% or below zero. So the ordering and the
    denominator both take the size, while the totals themselves keep the signs
    the taxpayer wrote: what a negative means here - a credit convention, a
    quarter of reversals - is not something a ranking gets to decide.
    """

    #: Contributors and their totals, largest first by size of total. Ties are
    #: broken by name so the same file always ranks the same way.
    ranked: tuple[tuple[str, Decimal], ...]
    #: The sum of the sizes of those totals, which is what a share is out of.
    size: Decimal

    @property
    def negatives(self) -> int:
        return sum(1 for _, total in self.ranked if total < 0)

    def share(self, count: int = 1) -> Decimal:
        """The share of the file's size carried by the largest ``count``."""
        if not self.size:
            return ZERO
        top = sum((abs(total) for _, total in self.ranked[:count]), ZERO)
        return top / self.size

    def says(self, subject: str) -> str:
        """What the ranking assumed, said only where a sign could change it.

        On the ordinary file every total points the same way and the basis is
        the only one available, so saying it would be noise. Where some do not,
        the reader is told what was ranked and told that this document does not
        settle what the negatives are.
        """
        if not self.negatives:
            return ""
        if self.negatives == len(self.ranked):
            counted = f"Every {subject} total here is negative"
        else:
            verb = "is" if self.negatives == 1 else "are"
            counted = f"{self.negatives} of these {len(self.ranked)} {subject} totals {verb} negative"
        return (
            f"{counted}, so the ranking is by size of value rather than by sign; what the "
            "negatives are is not settled by this document."
        )


def concentrated(totals: Mapping[str, Decimal]) -> Concentration:
    """Ranks contributors by the size of what each moved."""
    ranked = tuple(sorted(totals.items(), key=lambda item: (-abs(item[1]), item[0])))
    return Concentration(ranked=ranked, size=sum((abs(total) for _, total in ranked), ZERO))


@dataclass(frozen=True, slots=True)
class Repeats:
    """References on more than one row, read against the grain of the file.

    The second shared primitive here, and for the same reason as the first: two
    rule registries both ask whether an invoice number recurs, and only one of
    them learned what a recurrence means. A number appearing three times is one
    invoice covering three items on a register exported at line level, and an
    invoice issued three times on one exported at invoice level - the ordinary
    case and the serious one, indistinguishable from the number alone.
    """

    #: Rows sharing a reference and disagreeing about something an invoice has
    #: one of. Two invoices wearing one number, on any register.
    conflicting: tuple[tuple[tuple[object, ...], tuple[str, ...]], ...] = ()
    #: How many references are spread over several lines of one invoice.
    spread: int = 0
    #: Groups identical in every field: a duplicate on an invoice-grained file
    #: and unsettleable on a line-grained one, where two identical items on one
    #: invoice look exactly like one item entered twice.
    identical: tuple[tuple[object, ...], ...] = ()
    references: int = 0

    @property
    def line_grained(self) -> bool:
        """Read off the file rather than assumed, and only from positive evidence."""
        return self.spread > 0

    @property
    def grain(self) -> str:
        return "line" if self.line_grained else "invoice"

    @property
    def on_several_rows(self) -> int:
        return self.spread + len(self.identical) + len(self.conflicting)


def repeated(rows: Iterable[object], *, key, singular, content) -> Repeats:
    """Groups rows by reference and sorts each group into the three answers.

    ``key`` identifies the invoice, ``singular`` names the fields one invoice
    has one of, and ``content`` is what a line of it may legitimately differ in.
    Each registry supplies its own, because what identifies a sales invoice is
    not what identifies a purchase one, and neither is a property of this.
    """
    seen: dict[tuple, list] = defaultdict(list)
    for row in rows:
        if not getattr(row, "invoice_number", None):
            continue
        seen[key(row)].append(row)

    conflicting, identical, spread = [], [], 0
    for group in seen.values():
        if len(group) < 2:
            continue
        disagrees = tuple(name for name, stated in singular if len({stated(r) for r in group}) > 1)
        if disagrees:
            conflicting.append((tuple(group), disagrees))
        elif len({content(r) for r in group}) > 1:
            spread += 1
        else:
            identical.append(tuple(group))
    return Repeats(
        conflicting=tuple(conflicting),
        spread=spread,
        identical=tuple(identical),
        references=len(seen),
    )


@dataclass(frozen=True, slots=True)
class SwitchedOff:
    """A check somebody turned off, and the record of who and why.

    Not a boolean, because the interesting half of "this rule is off" is never
    the bit - it is the sentence beside it. An auditor reading a clean case a
    year later needs to know that the duplicate check was off and that it was
    off because the taxpayer's system reissues numbers per branch, and a flag
    with no reason tells them the first half of that and hides the second.
    """

    reason: str
    by: str
    at: date

    def says(self) -> str:
        return f"Switched off by {self.by} on {self.at.isoformat()} - {self.reason}"


# -------------------------------------------------------------------- specs
class Subject(StrEnum):
    """What a rule's finding is a statement about.

    Most rules judge what the taxpayer did, and their findings are questions
    worth investigating. A few judge the document instead - whether the export
    carries the columns the checks read, whether every row names an account -
    and what they find is a property of the file, true whatever the taxpayer
    did. Rule 2b: a limitation of the file is not a finding about the taxpayer,
    and it is not a question for the investigator either, because nothing the
    taxpayer could say explains a column the export did not carry.
    """

    TAXPAYER = "TAXPAYER"
    FILE = "FILE"


@dataclass(frozen=True, slots=True)
class RuleSpec:
    code: str
    name: str
    category: RuleCategory
    #: Datasets without which this rule cannot run.
    requires: frozenset[DatasetKind]
    severity: Severity
    what_is_checked: str
    #: Document kinds that would help resolve an exception from this rule.
    evidence_hints: tuple[DocumentKind, ...] = ()
    #: Tags used to retrieve regulation for flags built from this rule.
    regulatory_tags: tuple[str, ...] = ()
    #: What a finding of this rule is about. See :class:`Subject`. Declared on
    #: the rule rather than kept as a list of codes somewhere downstream,
    #: because a list of codes is exactly the thing a new structure check is
    #: written without being added to.
    about: Subject = Subject.TAXPAYER


class RuleFn(Protocol):
    def __call__(self, ctx: RuleContext) -> RuleOutcome: ...


@dataclass(frozen=True, slots=True)
class Rule:
    spec: RuleSpec
    evaluate: RuleFn


_REGISTRY: dict[str, Rule] = {}


def rule(spec: RuleSpec) -> Callable[[RuleFn], RuleFn]:
    """Registers a rule. Duplicate codes are a programming error, not a warning."""

    def decorator(fn: RuleFn) -> RuleFn:
        if spec.code in _REGISTRY:
            raise ValueError(f"Duplicate rule code {spec.code}")
        _REGISTRY[spec.code] = Rule(spec=spec, evaluate=fn)
        return fn

    return decorator


def all_rules() -> list[Rule]:
    return sorted(_REGISTRY.values(), key=lambda r: r.spec.code)


def get_rule(code: str) -> Rule | None:
    return _REGISTRY.get(code)


# ----------------------------------------------------------------- executor
@dataclass(slots=True)
class ExecutedRule:
    rule: Rule
    outcome: RuleOutcome


def _qualified(rule: "Rule", outcome: RuleOutcome, limitations) -> RuleOutcome:
    """The outcome, with whatever a limitation of the file says about it.

    Imported here rather than at the top because the profile reads this
    module: the two halves of the arrangement are that one establishes what the
    file is and the other judges what is in it, and the dependency has to run
    that way round.
    """
    if not limitations:
        return outcome
    from .profile import qualifying

    said = qualifying(
        limitations,
        rule_id=rule.spec.code,
        datasets=frozenset(rule.spec.requires),
        reports_a_figure=outcome.reports_a_figure,
    )
    if said:
        outcome.qualified_by = said
    return outcome


def execute(
    ctx: RuleContext,
    rules: Iterable[Rule] | None = None,
    switched_off: Mapping[str, SwitchedOff] | None = None,
    limitations: Sequence[object] | None = None,
) -> list[ExecutedRule]:
    """Runs every rule whose inputs are present; records the others as not run.

    A switched-off rule is one of the "others". It is executed as ``NOT_RUN``
    carrying who switched it off and why, and is never dropped from the list -
    dropping it is the failure the second working rule exists to prevent. A
    check that vanishes leaves a screen that looks exactly like a clean file,
    and the auditor signing it has no way to tell the two apart.
    """
    results: list[ExecutedRule] = []
    off = switched_off or {}
    for candidate in rules if rules is not None else all_rules():
        switch = off.get(candidate.spec.code)
        if switch is not None:
            results.append(ExecutedRule(candidate, not_run(switch.says())))
            continue
        missing = [kind for kind in candidate.spec.requires if kind not in ctx.datasets]
        if missing:
            results.append(ExecutedRule(candidate, not_run(not_held(ctx, missing))))
            continue
        try:
            # Cleared immediately before the rule and read immediately after,
            # so what one check rested on belongs to that check. Accumulating
            # across the loop would tag a register's VAT arithmetic with a
            # reading it never asked for, and a caveat on a finding that does
            # not need one is how a real finding comes to be discounted.
            ctx.unsettled.clear()
            outcome = _qualified(candidate, candidate.evaluate(ctx), limitations)
            outcome.rested_on = ctx.unsettled.trusted()
            results.append(ExecutedRule(candidate, outcome))
        except Exception as error:  # noqa: BLE001 - one bad rule must not stop a round
            results.append(
                ExecutedRule(
                    candidate,
                    RuleOutcome(
                        RuleStatus.NOT_RUN,
                        summary=f"Rule did not complete: {type(error).__name__}: {error}",
                        skipped_reason=f"Rule error: {type(error).__name__}",
                    ),
                )
            )
    return results
