"""Bank receipts whose counterparty the sales register does not know.

Rule 22's second question, and it is a second question rather than a rule of its
own because the schedule has twenty-seven rules and all twenty-seven numbers are
used. Adding a twenty-eighth would be inventing a rule the approved document does
not contain, which is the same fabrication the citations layer exists to refuse.
It sits under rule 22 - same document, same Article 14 - and being a second
question buys the sequencing for nothing, because a second question is only put
to what the first one left in.

That sequencing is the whole design:

    every credit on the case's statements
      minus deposits the first question settled as not payment for a supply,
            where the exclusion is supported - a transfer whose ownership is
            established, an owner's funding, a loan, a refund
      = receipts that are potential sales, or that nothing has settled

So an owner's five hundred thousand never reaches this check, and a transfer
resting on the word "internal" and nothing else does. Which is the right way
round: the first is explained, and the second is exactly what needs explaining.

**Nothing here calls a model.** The counterparty was read when the deposit was
read; this is set membership and arithmetic over what the reading already
produced and what the register already holds. Which is also why it costs
nothing to re-run.

**And nothing here is a finding.** A receipt from a customer the register does not
know is a receipt that needs an explanation, and the explanation is as often
financing, a refund, a reimbursement or an account nobody listed as it is a sale
that went undeclared. The check reports what it could not trace; the auditor
asks. Amounts are never compared for that reason too - one receipt settles
several invoices, one invoice is paid in instalments, and a "difference" between
them would be a number inviting exactly the conclusion this refuses to draw.
"""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..domain import identity
from ..domain.money import ZERO, quantise
from ..models import AuditCase
from . import bank_accounts, group_store, ownership, reading_groups, receipts, taxpayer_names
from .enums import DatasetKind, MatchState, ReadingSource
from .models import BankLine, Dataset, RegisterRow
from .questions import INTERNAL_TRANSFER

#: The handle this question's answers are stored under.
#:
#: Its own key rather than rule 22's, because it is a different question of the
#: same lines and a reading stored under one would answer the other with the
#: wrong verdict - the same reason rules 15 and 16 have two keys for one
#: register.
COUNTERPARTY_QUESTION_KEY = "RULE-22-CP"

#: What the platform calls the check. Ours, not the schedule's - the schedule
#: does not contain it.
CHECK_CODE = "BANK-CP-001"


@dataclass(frozen=True, slots=True)
class Customer:
    """One party the sales register knows, and what it says they bought."""

    name: str
    key: str
    tax_id: str = ""
    invoiced: Decimal = ZERO
    invoices: int = 0


@dataclass(frozen=True, slots=True)
class Receipt:
    """One credit this question was put to."""

    row_id: uuid.UUID | None
    row_number: int
    described: str
    named: str
    amount: Decimal = ZERO
    occurred_on: date | None = None


@dataclass(frozen=True, slots=True)
class Traced:
    """One counterparty, its receipts, and what the register knows of it."""

    name: str
    key: str
    state: MatchState
    receipts: tuple[Receipt, ...] = ()
    #: The register customer this was traced to, where it was.
    customer: str = ""
    #: What the register says that customer was invoiced. Carried beside the
    #: receipts and never subtracted from them: one receipt settles several
    #: invoices, one invoice is paid in instalments, and a figure labelled
    #: "difference" invites the conclusion this check refuses to draw.
    invoiced: Decimal = ZERO
    invoices: int = 0
    basis: str = ""

    @property
    def received(self) -> Decimal:
        return quantise(sum((r.amount for r in self.receipts), ZERO))

    @property
    def count(self) -> int:
        return len(self.receipts)


@dataclass(slots=True)
class Population:
    """What this question was put to, and what it was not.

    Carried out loud because a check that quietly narrowed its own population
    is the false pass the engine refuses one layer down: "31 of 187 credits
    matched" means nothing without "and 124 were taken out by settled readings".
    """

    credits: int = 0
    considered: int = 0
    excluded: int = 0
    #: How many came out under each of rule 22's headings, so the narrowing is
    #: checkable rather than a single number.
    excluded_under: dict[str, int] = field(default_factory=dict)
    reason: str = ""


@dataclass(slots=True)
class View:
    """Everything the screen shows for this question."""

    ran: bool
    population: Population
    traced: list[Traced] = field(default_factory=list)
    customers: int = 0
    reason: str = ""


def _sales_index(rows: list[RegisterRow]) -> dict[str, Customer]:
    """The register's customers, in the form a bank narrative is compared in."""
    found: dict[str, Customer] = {}
    for row in rows:
        key = identity.normalise(row.counterparty_name)
        if not key:
            continue
        held = found.get(key)
        found[key] = Customer(
            name=(held.name if held else (row.counterparty_name or "").strip()),
            key=key,
            tax_id=(held.tax_id if held and held.tax_id else (row.counterparty_tax_id or "")),
            invoiced=(held.invoiced if held else ZERO) + (row.total_incl_vat or row.amount_excl_vat or ZERO),
            invoices=(held.invoices if held else 0) + 1,
        )
    return found


def _invoice_numbers(rows: list[RegisterRow]) -> dict[str, str]:
    """Every invoice number the register holds, to the customer it was issued to."""
    found: dict[str, str] = {}
    for row in rows:
        number = (row.invoice_number or "").strip()
        if number:
            found.setdefault(number.casefold(), (row.counterparty_name or "").strip())
    return found


def trace(
    named: str,
    described: str,
    customers: dict[str, Customer],
    invoices: dict[str, str],
) -> tuple[MatchState, str, str, str]:
    """One counterparty against the register. Returns state, customer, basis, key.

    Four ways of answering, tried strongest first. An invoice number quoted in a
    narrative is the strongest of all - it names the supply, not just the party -
    and a name that merely resembles a customer is the weakest and is never an
    answer, only a question.
    """
    key = identity.normalise(named)
    if not key:
        return (
            MatchState.NOT_READ,
            "",
            ("The narrative names no counterparty, so there was nothing to look for in the sales register."),
            "",
        )

    found = customers.get(key)
    if found is not None:
        return (
            MatchState.MATCHED,
            found.name,
            f'"{named}" is a customer in the sales register.',
            key,
        )

    # An invoice number written into the narrative. Compared against the numbers
    # the register holds rather than searched for by pattern: an invoice number
    # is whatever a taxpayer's accounting system calls one, and a pattern for it
    # would be a pattern for one system's numbering.
    haystack = (described or "").casefold()
    for number, customer in invoices.items():
        if len(number) >= 4 and number in haystack:
            return (
                MatchState.MATCHED,
                customer,
                f"The narrative quotes invoice {number}, which the sales register holds.",
                key,
            )

    if found is None:
        for customer in customers.values():
            if customer.tax_id and customer.tax_id.strip() and customer.tax_id.strip() in (described or ""):
                return (
                    MatchState.MATCHED,
                    customer.name,
                    f"The narrative quotes the tax identifier of {customer.name}.",
                    key,
                )

    best: tuple[Customer, identity.Resemblance] | None = None
    for customer in customers.values():
        close = identity.resembles(named, customer.name)
        if close.close and (best is None or close.ratio > best[1].ratio):
            best = (customer, close)
    if best is not None:
        return (
            MatchState.PARTIAL,
            best[0].name,
            f'"{named}" resembles "{best[0].name}" in the sales register. Whether they are the '
            "same customer is not established.",
            key,
        )

    return (
        MatchState.UNMATCHED,
        "",
        f'Receipts from "{named}" were identified on the bank statement, and no corresponding '
        "customer or identifiable transaction was found in the sales register.",
        key,
    )


async def view(session: AsyncSession, case_id: uuid.UUID) -> View:
    """Every counterparty this case's traceable receipts name, and what came of it."""
    case = await session.get(AuditCase, case_id)
    if case is None:
        raise LookupError("case not found")

    credits = await _credits(session, case_id)
    if not credits:
        return View(
            ran=False,
            population=Population(),
            reason="No bank statement is attached to this case.",
        )

    held = await receipts.held_for(session, case.taxpayer_id, receipts.RECEIPT_QUESTION_KEY)
    accounts = await bank_accounts.known(session, case.taxpayer_id)
    trading = await taxpayer_names.known(session, case.taxpayer_id)

    population = Population(credits=len(credits))
    considered: list[BankLine] = []
    for line in credits:
        read = held.of(line.description)
        settled = _settled_elsewhere(read, accounts, trading)
        if settled:
            population.excluded += 1
            population.excluded_under[settled] = population.excluded_under.get(settled, 0) + 1
            continue
        considered.append(line)
    population.considered = len(considered)
    population.reason = _population_reason(population)

    sales = await _sales_rows(session, case_id)
    customers = _sales_index(sales)
    invoices = _invoice_numbers(sales)

    # Keyed by whether a party was named *and* by the normalised name. The flag
    # is what collapses every receipt naming nobody into one entry, and keying
    # on the name alone would have done the same thing - it is empty for all of
    # them. This keyed on the row instead, so each unnamed receipt became its
    # own counterparty.
    #
    # :data:`UNNAMED` has always said why one entry is correct, and the group
    # layer has always done it. The view the screen reads did not, so a
    # statement with seventy-eight unnamed credits drew one group and
    # seventy-eight identical cards saying the same sentence - which is the
    # screen CLAUDE.md rule 4 exists to prevent, and it buried the three
    # counterparties the check is actually about.
    #
    # The pair also keeps the customer lookup honest: it is done on the name,
    # never on the bucket, so a sales register carrying a blank customer name
    # cannot be found by the receipts that name nobody.
    grouped: dict[tuple[bool, str], list[Receipt]] = {}
    answers: dict[tuple[bool, str], tuple[MatchState, str, str]] = {}
    labels: dict[tuple[bool, str], str] = {}
    for line in considered:
        read = held.of(line.description)
        named = (line.counterparty_ref or "").strip() or (
            (read.counterparty_name if read else "") or ""
        ).strip()
        state, customer, basis, key = trace(named, line.description or "", customers, invoices)
        bucket = (state is not MatchState.NOT_READ, key)
        grouped.setdefault(bucket, []).append(
            Receipt(
                row_id=line.id,
                row_number=line.row_number,
                described=line.description or "",
                named=named,
                amount=line.deposit_amount or ZERO,
                occurred_on=line.transaction_date,
            )
        )
        answers.setdefault(bucket, (state, customer, basis))
        labels.setdefault(bucket, named)

    traced = []
    for bucket, rows in grouped.items():
        identified, key = bucket
        state, customer, basis = answers[bucket]
        known = customers.get(key) if identified else None
        traced.append(
            Traced(
                # Empty on the unnamed entry whatever the first receipt carried.
                # A narrative reading "شركة" and nothing else normalises away to
                # nothing and names no party, and putting it at the head would
                # label every unnamed receipt after one of them.
                name=labels[bucket] if identified else "",
                key=key if identified else "",
                state=state,
                receipts=tuple(rows),
                customer=customer,
                invoiced=quantise(known.invoiced) if known is not None else ZERO,
                invoices=known.invoices if known is not None else 0,
                basis=basis,
            )
        )
    # Worst first, then by what came in. An auditor works the largest receipt
    # nobody can explain, not the first one the statement happened to list.
    order = {
        MatchState.UNMATCHED: 0,
        MatchState.PARTIAL: 1,
        MatchState.NOT_READ: 2,
        MatchState.MATCHED: 3,
    }
    traced.sort(key=lambda t: (order[t.state], -abs(t.received)))

    return View(
        ran=True,
        population=population,
        traced=traced,
        customers=len(customers),
        reason=(
            "The sales register holds no customer names, so nothing could be traced to it."
            if not customers
            else ""
        ),
    )


def _settled_elsewhere(
    read: object | None,
    accounts: bank_accounts.Known,
    trading: taxpayer_names.Known,
) -> str:
    """The rule 22 heading that already explains this receipt, or empty.

    Three things have to be true before a receipt is taken out: the reading says
    it is not payment for a supply, an auditor has agreed that reading, and the
    heading it went under is supported. The third is what stops a transfer
    resting on the word "internal" from being explained away twice - once out of
    rule 22's comparison and once out of this check.
    """
    if read is None or not read.confirmed or not read.is_excluded:
        return ""
    under = read.excluded_under
    if not under:
        return ""
    if under == INTERNAL_TRANSFER:
        return under if ownership.read(read, accounts, trading).supports_exclusion else ""
    return under


def _population_reason(population: Population) -> str:
    """What was put to this question, and what was taken out of it, in words."""
    if not population.excluded:
        return (
            f"Put to all {population.credits} credit(s): none has a settled reading explaining "
            "it as something other than payment for a supply."
        )
    from .questions import EXCLUSION_LABELS

    parts = ", ".join(
        f"{count} {EXCLUSION_LABELS.get(key, key).lower()}"
        for key, count in sorted(population.excluded_under.items(), key=lambda kv: -kv[1])
    )
    return (
        f"Put to {population.considered} of {population.credits} credit(s). "
        f"{population.excluded} were taken out by settled readings under rule 22 ({parts}). "
        "A claimed inter-account transfer whose ownership nobody established is not among "
        "them - it stays here, because that is the receipt that needs explaining."
    )


async def _credits(session: AsyncSession, case_id: uuid.UUID) -> list[BankLine]:
    datasets = (
        (
            await session.execute(
                select(Dataset.id).where(
                    Dataset.case_id == case_id,
                    Dataset.kind == DatasetKind.BANK_STATEMENT,
                    Dataset.is_current.is_(True),
                )
            )
        )
        .scalars()
        .all()
    )
    if not datasets:
        return []
    rows = (
        (
            await session.execute(
                select(BankLine)
                .where(BankLine.dataset_id.in_(list(datasets)))
                .order_by(BankLine.dataset_id, BankLine.row_number)
            )
        )
        .scalars()
        .all()
    )
    return [row for row in rows if (row.deposit_amount or 0) > 0]


async def _sales_rows(session: AsyncSession, case_id: uuid.UUID) -> list[RegisterRow]:
    datasets = (
        (
            await session.execute(
                select(Dataset.id).where(
                    Dataset.case_id == case_id,
                    Dataset.kind == DatasetKind.SALES_REGISTER,
                    Dataset.is_current.is_(True),
                )
            )
        )
        .scalars()
        .all()
    )
    if not datasets:
        return []
    return list(
        (await session.execute(select(RegisterRow).where(RegisterRow.dataset_id.in_(list(datasets)))))
        .scalars()
        .all()
    )


async def pending(session: AsyncSession, case_id: uuid.UUID) -> int:
    """How many counterparties are waiting on the auditor.

    The unmatched and the partially matched. A matched one needs nothing, and a
    receipt naming nobody is a limitation of the statement rather than a
    decision somebody owes.
    """
    found = await view(session, case_id)
    return sum(1 for row in found.traced if row.state in (MatchState.UNMATCHED, MatchState.PARTIAL))


#: The group a receipt naming nobody goes in.
#:
#: One group rather than one per receipt. A statement whose narratives carry no
#: party is one limitation of one file, and forty headings saying so would bury
#: the three counterparties that are the point of the check.
UNNAMED = "CP-NOT-NAMED"

#: How much of a counterparty's normalised name a group key carries before the
#: digest. Enough to recognise it in the database, short enough that the key
#: fits the column a decision is filed under.
_KEY_ROOM = 44


def group_key(key: str) -> str:
    """A group key for one counterparty, bounded to what a decision row holds.

    Derived from the normalised name rather than stored, so the same
    counterparty is the same group on every read. The digest is what keeps two
    long names that share their first forty-four characters apart; the name
    itself is kept in front of it so somebody reading the table can tell whose
    decision it is.
    """
    if not key:
        return UNNAMED
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:8]
    return f"CP-{key[:_KEY_ROOM]}-{digest}"


#: What sort of group each match state makes.
#:
#: Unmatched and partial are both the population the observation is about: a
#: name that merely resembles a customer is a question and not an answer, and
#: filing it with the traced receipts would settle it on a similarity score.
_KINDS: dict[MatchState, reading_groups.Kind] = {
    MatchState.UNMATCHED: reading_groups.Kind.ENGAGED,
    MatchState.PARTIAL: reading_groups.Kind.ENGAGED,
    MatchState.MATCHED: reading_groups.Kind.ORDINARY,
    MatchState.NOT_READ: reading_groups.Kind.UNSETTLED,
}


async def groups(session: AsyncSession, case_id: uuid.UUID) -> list[reading_groups.Group]:
    """One group per counterparty, in the order an auditor works them.

    The grouping axis is the party rather than the reading, which is what makes
    this question different from every other one on the tab: the same narrative
    can name two payers and two narratives can name one, so a group here is a
    name and not a wording. Everything downstream is the same - the auditor
    takes rows out, the decision covers what is left, the request names it.

    Receipts whose narrative names nobody are collected into one group. They are
    a property of the statement, not of a counterparty, and they cannot be
    traced by anything until somebody supplies the name.
    """
    found = await view(session, case_id)
    overrides = await group_store.overrides_for(session, case_id, COUNTERPARTY_QUESTION_KEY)

    collected: dict[str, tuple[Traced, list[reading_groups.Member]]] = {}
    for traced in found.traced:
        key = group_key(traced.key)
        held = collected.get(key)
        rows = held[1] if held is not None else []
        for receipt in traced.receipts:
            override = overrides.get(receipt.row_id) if receipt.row_id is not None else None
            rows.append(
                reading_groups.Member(
                    row_id=receipt.row_id,
                    source_kind=ReadingSource.BANK_LINE.value,
                    reference=f"Row {receipt.row_number}",
                    occurred_on=receipt.occurred_on,
                    counterparty=receipt.named,
                    description=receipt.described,
                    amount=quantise(receipt.amount),
                    # A bank statement states no tax, and this check never
                    # computes one: what a receipt would have carried is the
                    # question the auditor is asking, not something to assert.
                    tax=ZERO,
                    reason=traced.basis,
                    excluded_by_auditor=bool(override and override.excluded),
                    exclusion_reason=override.reason if override else "",
                )
            )
        if held is None:
            collected[key] = (traced, rows)

    groups = [
        reading_groups.Group(
            key=key,
            label=traced.name or "Receipts whose narrative names no counterparty",
            kind=_KINDS[traced.state],
            members=tuple(rows),
        )
        for key, (traced, rows) in collected.items()
    ]
    # The same order the view uses, derived the same way: worst first, then by
    # what rides on it.
    order = {
        reading_groups.Kind.ENGAGED: 0,
        reading_groups.Kind.UNSETTLED: 1,
        reading_groups.Kind.RESCUED: 2,
        reading_groups.Kind.ORDINARY: 3,
    }
    groups.sort(key=lambda g: (order[g.kind], -abs(g.amount), g.label))
    return groups


__all__ = [
    "CHECK_CODE",
    "COUNTERPARTY_QUESTION_KEY",
    "UNNAMED",
    "Customer",
    "Population",
    "Receipt",
    "Traced",
    "View",
    "group_key",
    "groups",
    "pending",
    "trace",
    "view",
]
