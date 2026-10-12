"""The case as the investigator is first shown it.

Everything here is counted or read off a stored record; nothing is inferred.
The investigator reasons from this page and from what it asks to see, so the
page has to carry the two things a model cannot find out for itself by
looking: what the checks could not test, and what period each document
actually covers.

**The period is the case's, and each document's own span is set beside it.**
A statement whose last line is five days short of the period end, or a return
for a different quarter from the one under audit, changes what every
comparison built on it means - and only a reader shown both dates can see that
they differ. Working rule 2: facts about the file come from the case.

**What could not be tested is said.** A check that did not run is on this page
with its reason, because an investigator shown only what the checks found
reads silence as a clean result.

**What is already raised is listed,** so a question already open is built on
rather than asked again in vaguer words.

**The books are on the page.** A trial balance was "19 account(s)" here, so an
investigator could not see that a company with no sales was capitalising
hundreds of millions into work in progress, financed by a lender whose
interest sat on the exempt listing. Each account is set out with what it was
taken to be - confirmed by the auditor, proposed and not confirmed, or
neither - and what the file states for it, and the accounts are totalled by
role with confirmed and proposed kept apart. All of it is counted here.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..ai.context import CaseContext, RefKind
from ..rules.registry import RuleContext
from . import books, business_service, enquiry
from .enums import DatasetKind, RuleStatus
from .models import Dataset, InvestigationRound, RuleResult

#: Lines of each list the brief carries. The brief is read in full on every
#: reply of the conversation, so a list long enough to bury the case is a list
#: that costs every look after it.
CHECKS_SHOWN = 30
NOT_RUN_SHOWN = 25
WORDINGS_SHOWN = 15
RAISED_SHOWN = 25
#: Accounts named one by one. A chart longer than this is named by its largest
#: accounts, and every account is still in the totals by role and reachable
#: through the trial balance look.
ACCOUNTS_SHOWN = 40

_WORDING_CHARS = 140

#: How each kind is named on the page.
_NAMES: dict[DatasetKind, str] = {
    DatasetKind.SALES_REGISTER: "Sales register",
    DatasetKind.PURCHASE_REGISTER: "Purchase register",
    DatasetKind.BANK_STATEMENT: "Bank statement",
    DatasetKind.VAT_RETURN: "VAT return",
    DatasetKind.TRIAL_BALANCE: "Trial balance",
    DatasetKind.CUSTOMS_IMPORT: "Import declarations",
    DatasetKind.CUSTOMS_EXPORT: "Export declarations",
    DatasetKind.TAXPAYER_IMPORTS: "Imports, the taxpayer's own listing",
    DatasetKind.TAXPAYER_EXPORTS: "Exports, the taxpayer's own listing",
    DatasetKind.EXEMPT_PURCHASES: "Exempt purchases, the taxpayer's own listing",
    DatasetKind.REVERSE_CHARGE_PURCHASES: "Reverse-charge purchases, the taxpayer's own listing",
}


#: Where rule 22's comparison puts a wording's credits, as the brief says it.
_PLACED = {
    "COMPARABLE": "as read, the comparison would count it as payment for a supply",
    "EXCLUDED": "as read, the comparison would leave it out under an exclusion",
    "UNPLACED": "as read, it sits on neither side of the comparison: what it is has not been established",
}


@dataclass(frozen=True, slots=True)
class Brief:
    text: str
    #: Whether there is anything on the case to investigate at all.
    usable: bool
    #: The documents the return's lines call for, as ``<line>|<DOCUMENT>`` -
    #: the only things a decision in the report may name.
    candidates: tuple[str, ...] = ()
    #: The return's lines, by key - the only things evidence may be added for.
    populations: tuple[str, ...] = ()


async def build(
    session: AsyncSession,
    case_id: uuid.UUID,
    *,
    round_: InvestigationRound,
    context: CaseContext,
    rules: RuleContext,
    raised: Sequence[str] = (),
) -> Brief:
    """The page the investigator starts from."""
    datasets = (
        (
            await session.execute(
                select(Dataset).where(Dataset.case_id == case_id, Dataset.is_current.is_(True))
            )
        )
        .scalars()
        .all()
    )
    weighing, candidates, populations = _return_evidence(round_.evidence_assessment or {})
    sections = [
        _the_case(context, await business_service.read(session, case_id)),
        _documents(datasets, rules, context),
        enquiry.picture(rules).render(),
        _books(rules),
        _found(context),
        await _not_run(session, round_),
        _comparisons(context),
        await _readings(session, case_id),
        weighing,
        _raised(raised, context),
    ]
    text = "\n\n".join(section for section in sections if section)
    return Brief(text=text, usable=bool(datasets), candidates=candidates, populations=populations)


# ----------------------------------------------------------------- sections
#: Where the case stands on a document a line needs, as the brief says it.
_HOLDING = {
    "HELD": "on the case",
    "OUTSTANDING": "asked for and not yet received",
    "BELOW_THRESHOLD": "not asked for: the line is below the planning threshold",
    "SET_ASIDE": "set aside",
}


def _return_evidence(assessment: dict) -> tuple[str, tuple[str, ...], tuple[str, ...]]:
    """The documents the return's lines call for, as candidates to weigh.

    Read off the assessment the round made - every figure is the return's or
    the engine's - with each document the case does not hold named as a
    candidate the report can decide about, and each line by the key an
    addition must use.
    """
    populations = [entry for entry in assessment.get("populations") or [] if isinstance(entry, dict)]
    nil = [str(entry) for entry in assessment.get("nil") or []]
    if not populations and not nil:
        return "", (), ()
    lines = [
        "Evidence the return's lines call for",
        "Each line of the return is tested against its own evidence. The platform proposes the "
        "documents below from the lines alone; which of them this case actually needs is for you to "
        "weigh in the report's evidence section. A line is named by the key in square brackets.",
    ]
    if assessment.get("materiality"):
        lines.append(
            f"- Materiality: SAR {_as_money(assessment['materiality'])} "
            f"({assessment.get('materiality_basis') or 'as the platform sets it'}). A line whose tax at "
            "stake is below a quarter of it is listed and not asked about."
        )
    candidates: list[str] = []
    for population in populations:
        key = str(population.get("key") or "")
        figures = "; ".join(
            f"{name} SAR {_as_money(population[field])}"
            for field, name in (("amount", "value"), ("vat", "VAT"), ("adjustment", "adjustment"))
            if population.get(field) not in (None, "", "0", "0.00")
        )
        lines.append(
            f"- [{key}] {population.get('treatment_label') or population.get('treatment')}"
            + (f", worded '{population['label']}'" if population.get("label") else "")
            + (f": {figures}" if figures else "")
            + f". At stake SAR {_as_money(population.get('at_stake'))} ({population.get('at_stake_basis')}); "
            + f"priority {(population.get('priority') or 'none - below threshold').lower()}."
        )
        for need in population.get("needs") or []:
            state = need.get("state")
            if state == "TO_REQUEST":
                candidate = f"{key}|{need.get('document')}"
                candidates.append(candidate)
                lines.append(f"    candidate {candidate}: {need.get('label')} - {need.get('procedure')}")
            else:
                lines.append(f"    {need.get('label')}: {_HOLDING.get(state, str(state).lower())}")
    if nil:
        lines.append("- Nil on this return, so nothing to evidence: " + "; ".join(nil) + ".")
    return "\n".join(lines), tuple(candidates), tuple(str(p.get("key") or "") for p in populations)


def _as_money(value: object) -> str:
    """A stored figure, written as money - stored as text, so read as a decimal first."""
    try:
        return f"{Decimal(str(value)):,.2f}"
    except (ArithmeticError, ValueError):
        return str(value)


def _the_case(context: CaseContext, profile) -> str:
    facts = context.case
    lines = [
        "The case",
        f"- Case {facts.case_number}, taxpayer {facts.taxpayer_name or 'not named'}.",
        f"- Period under audit, as the case states it: {_period(facts.period_from, facts.period_to)}.",
    ]
    if facts.registered_activities:
        lines.append("- Registered activities: " + "; ".join(facts.registered_activities) + ".")
    if (facts.creation_reason or "").strip():
        lines.append(f"- Why the case was opened: {facts.creation_reason.strip()}")
    lines.append(
        "- What the business appears to do: " + "; ".join(business_service.premise(profile).splitlines())
    )
    return "\n".join(lines)


def _documents(datasets: Sequence[Dataset], rules: RuleContext, context: CaseContext) -> str:
    """Each document, the dates its own contents run between, and the case period beside them."""
    if not datasets:
        return "The documents\n- None has been read on this case."
    start, end = context.case.period_from, context.case.period_to
    lines = ["The documents, and the period each one covers"]
    for dataset in sorted(datasets, key=lambda item: item.kind.value):
        name = _NAMES.get(dataset.kind, dataset.kind.value.replace("_", " ").capitalize())
        if dataset.parse_status.value == "FAILED":
            lines.append(f"- {name}: could not be read, so nothing from it is below.")
            continue
        first, last, count, unit = _span(dataset, rules)
        parts = [f"- {name}: {count} {unit}"]
        if dataset.kind is DatasetKind.VAT_RETURN:
            # The one document whose period is a statement it makes rather
            # than the span of its rows.
            parts.append(
                f"filed for {_period(dataset.period_from, dataset.period_to)}"
                if dataset.period_from or dataset.period_to
                else "the period it was filed for is not stated on it"
            )
        elif first or last:
            parts.append(f"its own entries dated {_period(first, last)}")
        if dataset.kind is DatasetKind.BANK_STATEMENT:
            parts.extend(_statement_facts(dataset))
        lines.append(", ".join(parts) + ".")
        covered_from = first or dataset.period_from
        covered_to = last or dataset.period_to
        against = _against(covered_from, covered_to, start, end)
        if against:
            lines.append(f"  Against the case period: {against}")
    return "\n".join(lines)


def _span(dataset: Dataset, rules: RuleContext) -> tuple[date | None, date | None, int, str]:
    """When the document's own contents start and stop, and how many there are."""
    kind = dataset.kind
    dates: list[date] = []
    count, unit = 0, "row(s)"
    if kind is DatasetKind.BANK_STATEMENT and (bank := rules.bank()) is not None:
        dates = [line.transaction_date for line in bank.lines if line.transaction_date]
        count, unit = len(bank.lines), "line(s)"
    elif kind is DatasetKind.VAT_RETURN:
        return dataset.period_from, dataset.period_to, 1, "return"
    elif kind is DatasetKind.TRIAL_BALANCE and (ledger := rules.ledger()) is not None:
        count, unit = len(ledger.accounts), "account(s)"
    elif (
        kind in (DatasetKind.CUSTOMS_IMPORT, DatasetKind.CUSTOMS_EXPORT)
        and (customs := rules.customs(kind)) is not None
    ):
        dates = [line.declaration_date for line in customs.lines if line.declaration_date]
        count, unit = len(customs.lines), "declaration line(s)"
    elif (register := rules.register(kind)) is not None:
        dates = [row.invoice_date for row in register.rows if row.invoice_date]
        count, unit = len(register.rows), "line(s)"
    return (min(dates) if dates else None, max(dates) if dates else None, count, unit)


def _statement_facts(dataset: Dataset) -> list[str]:
    parts = []
    if dataset.statement_holder:
        parts.append(f"held by {dataset.statement_holder}")
    if dataset.statement_bank:
        parts.append(f"at {dataset.statement_bank}")
    parts.append(
        f"account {dataset.account_reference}" if dataset.account_reference else "account not stated"
    )
    parts.append(
        f"opening balance {_money(dataset.opening_balance)}"
        if dataset.opening_balance is not None
        else "opening balance not stated"
    )
    parts.append(
        f"closing balance {_money(dataset.closing_balance)}"
        if dataset.closing_balance is not None
        else "closing balance not stated"
    )
    return parts


def _against(first: date | None, last: date | None, start: date | None, end: date | None) -> str:
    """How a document's own dates sit against the case period, in days. Counted, not judged."""
    if not (first and last and start and end):
        return ""
    if last < start or first > end:
        return (
            f"none of it falls inside the period - it covers {_period(first, last)} "
            f"and the case period is {_period(start, end)}."
        )
    notes = []
    if first > start:
        notes.append(f"it starts {(first - start).days} day(s) after the period starts")
    if last < end:
        notes.append(f"it stops {(end - last).days} day(s) before the period ends")
    if first < start:
        notes.append(f"it reaches {(start - first).days} day(s) before the period")
    if last > end:
        notes.append(f"it runs {(last - end).days} day(s) past the period")
    return ("; ".join(notes) + ".") if notes else "it covers the whole period."


def _books(rules: RuleContext) -> str:
    """The trial balance, account by account, and totalled by role.

    Every account says whose word its role rests on. A proposal is a model's
    reading until the auditor confirms it, and the totals keep the two apart,
    so a figure built from proposals can never read as the books' own.
    """
    ledger = rules.ledger()
    if ledger is None or not ledger.accounts:
        return ""
    held = [books.standing(account)[1] for account in ledger.accounts]
    counted = (
        f"{held.count(books.Standing.CONFIRMED)} confirmed by the auditor, "
        f"{held.count(books.Standing.PROPOSED)} proposed and not confirmed, "
        f"{held.count(books.Standing.NONE)} with no role proposed or confirmed"
    )
    lines = [
        f"The books: the trial balance, account by account ({len(ledger.accounts)} account(s): {counted})",
        "- Each account is written as [its code, exactly] then its name. A proposed role is a reading "
        "nobody has agreed: a comparison over the books reads only the roles the auditor confirmed, "
        "while a relationship that names an account by its code reads it whatever its role. The "
        "trial_balance look shows any account with its figures.",
    ]
    shown = ledger.accounts
    if len(shown) > ACCOUNTS_SHOWN:
        largest = set(map(id, sorted(shown, key=books.activity, reverse=True)[:ACCOUNTS_SHOWN]))
        shown = [account for account in shown if id(account) in largest]
    for account in shown:
        role, standing = books.standing(account)
        figures = _sentence("; ".join(books.figures_of(account)) or "the file states no figures for it")
        lines.append(f"- {_named(account)}: {books.described(role, standing)}. {figures}.")
    if len(shown) < len(ledger.accounts):
        lines.append(
            f"- and {len(ledger.accounts) - len(shown)} smaller account(s), in the totals below and "
            "in the trial_balance look."
        )
    lines.append("Totals by role (confirmed and proposed kept apart):")
    for found in books.totals_by_role(ledger.accounts):
        figures = "; ".join(found.figures()) or "no figures stated"
        lines.append(f"- {found.label}, {found.accounts} account(s): {figures}.")
    return "\n".join(lines)


def _named(account) -> str:
    """An account as [its code] and its name, the code exactly as the file wrote it."""
    code = (account.gl_account_code or "").strip()
    name = (account.account_name or "").strip()
    if not code:
        return f"[no code] {name or f'row {account.row_number}'}"
    return f"[{code}]" if not name or name == code else f"[{code}] {name}"


def _sentence(text: str) -> str:
    return text[:1].upper() + text[1:]


def _found(context: CaseContext) -> str:
    anomalous = [
        observation
        for observation in context.observations
        if observation.anomalous and observation.ref.kind is not RefKind.RECON
    ]
    if not anomalous:
        return "What the checks found\n- No check raised an exception or a warning."
    order = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3, "INFO": 4}
    anomalous.sort(key=lambda item: order.get(item.severity.value if item.severity else "", 5))
    lines = ["What the checks found"]
    for observation in anomalous[:CHECKS_SHOWN]:
        severity = observation.severity.value if observation.severity else "-"
        lines.append(f"- [{severity}] {observation.ref}: {observation.label}. {observation.statement}")
    if len(anomalous) > CHECKS_SHOWN:
        lines.append(f"- and {len(anomalous) - CHECKS_SHOWN} more, less severe.")
    return "\n".join(lines)


async def _not_run(session: AsyncSession, round_: InvestigationRound) -> str:
    """The checks that tested nothing, grouped by why."""
    results = (
        (
            await session.execute(
                select(RuleResult)
                .where(RuleResult.round_id == round_.id, RuleResult.status == RuleStatus.NOT_RUN)
                .order_by(RuleResult.rule_code)
            )
        )
        .scalars()
        .all()
    )
    if not results:
        return ""
    by_reason: dict[str, list[str]] = {}
    for result in results:
        reason = " ".join((result.skipped_reason or result.summary or "no reason recorded").split())
        by_reason.setdefault(reason, []).append(result.rule_code)
    lines = [f"What the checks could not test ({len(results)} check(s) did not run)"]
    for reason, codes in sorted(by_reason.items(), key=lambda item: -len(item[1]))[:NOT_RUN_SHOWN]:
        named = ", ".join(codes[:8]) + (f" and {len(codes) - 8} more" if len(codes) > 8 else "")
        lines.append(f"- {reason} ({named})")
    return "\n".join(lines)


def _comparisons(context: CaseContext) -> str:
    """The comparisons that drew figures, and a count of those that could not.

    A comparison with one side missing says only that the side is missing, and
    the checks that could not run already say which documents are absent - so
    thirty lines of "one side was not available" would bury the two that say
    something.
    """
    recons = [observation for observation in context.observations if observation.ref.kind is RefKind.RECON]
    if not recons:
        return ""
    drawn = [
        observation
        for observation in recons
        if observation.detail.get("declared") not in (None, "not stated")
        and observation.detail.get("reconstructed") not in (None, "not computed")
    ]
    # Held for want of confirmed account roles, and drawn again on the roles
    # as proposed: the figures the investigator most needs about the books,
    # said as resting on proposals.
    on_proposals = [
        observation
        for observation in recons
        if observation not in drawn and observation.detail.get("on_proposed_roles_difference")
    ]
    lines = ["The comparisons between documents"]
    lines.extend(f"- {observation.ref}: {observation.statement}" for observation in drawn)
    lines.extend(f"- {observation.ref}: {observation.statement}" for observation in on_proposals)
    rest = len(recons) - len(drawn) - len(on_proposals)
    if rest:
        lines.append(
            f"- {rest} other comparison(s) could not be drawn: a side they need is not on the case, or "
            "they wait on an answer the auditor has not given."
        )
    return "\n".join(lines)


async def _readings(session: AsyncSession, case_id: uuid.UUID) -> str:
    """How the bank credits were read, and whether anybody has agreed it.

    The reading is a model's until an auditor confirms it, and what it claims
    - that a credit is a transfer between the taxpayer's own accounts, say -
    stands only where something established it. Both are said beside every
    wording, because the comparison the readings feed rests on them.
    """
    from . import receipts_service

    try:
        view = await receipts_service.view(session, case_id)
    except LookupError:
        return ""
    rows = list(view.get("wordings") or [])
    if not rows:
        return ""
    rows.sort(key=lambda row: -Decimal(str(row.get("amount") or "0")))
    lines = [f"How the bank credits were read ({len(rows)} distinct wording(s), largest first)"]
    for row in rows[:WORDINGS_SHOWN]:
        wording = " ".join(str(row.get("wording") or "").split())[:_WORDING_CHARS]
        read = (
            row.get("excluded_under_label")
            or row.get("engaged_under_label")
            or row.get("label")
            or "not read"
        )
        notes = [f"read as: {read}", "confirmed by the auditor" if row.get("confirmed") else "not confirmed"]
        notes.append(_PLACED.get(str(row.get("placed_as") or ""), "not placed"))
        lines.append(f'- "{wording}" - {row.get("lines")} line(s), {row.get("amount")}; ' + "; ".join(notes))
    if len(rows) > WORDINGS_SHOWN:
        lines.append(f"- and {len(rows) - WORDINGS_SHOWN} smaller wording(s).")
    return "\n".join(lines)


def _raised(raised: Sequence[str], context: CaseContext) -> str:
    seen: list[str] = []
    for text in [*raised, *(record.signal for record in context.hypotheses)]:
        text = " ".join(str(text or "").split())
        if text and text not in seen:
            seen.append(text)
    if not seen:
        return ""
    lines = [
        "Already raised on this case, as questions of their own - build on them, do not raise them again"
    ]
    lines.extend(f"- {text}" for text in seen[:RAISED_SHOWN])
    if len(seen) > RAISED_SHOWN:
        lines.append(f"- and {len(seen) - RAISED_SHOWN} more.")
    return "\n".join(lines)


# ------------------------------------------------------------------ helpers
def _period(start: date | None, end: date | None) -> str:
    if start and end:
        return f"{start.isoformat()} to {end.isoformat()}"
    if start:
        return f"from {start.isoformat()}"
    if end:
        return f"to {end.isoformat()}"
    return "not stated"


def _money(value: Decimal | None) -> str:
    return "not stated" if value is None else f"{value:,.2f}"
