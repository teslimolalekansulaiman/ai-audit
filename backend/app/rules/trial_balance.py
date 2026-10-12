"""Checks over a trial balance, before anything is reconciled against it.

A trial balance is not a population. A register line is one transaction and a
trial balance line is a year of them added up, which is why these results sit
under a heading of their own: a finding about an account is not a finding about
the invoices inside it, and showing the two together would invite reading one as
the other.

What is asked here is whether the file is a trial balance at all, and whether
the figures on it can carry the reconciliations that read them:

    structure   is this export the shape the engine reads, and what is absent
    the walk    does each account's opening plus its movements reach its closing
    the controls do the debits equal the credits - at the opening position, on
                the period's own postings, and at the closing position
    one side   does any account state a balance on both sides at once
    identity    does every row name an account, and does one code mean one
                account all the way down
    duplicates  is an account on the file twice
    movement    can the period's activity be measured at all, or does the file
                carry balances only
    activity    which accounts carry a balance and no movement, or the reverse

The last is a measurement and no verdict. So, deliberately, is everything this
module does *not* do: what an account is for - revenue, VAT control, a fixed
asset, a clearing account - is not decided here. There is no standard chart of
accounts, an account called "Sales" may be a clearing account and one called
"Other" may be most of the turnover, and a keyword list guessing between them
would put a taxpayer's liabilities into their revenue silently. That mapping is
the auditor's to confirm, and the reconciliations that depend on it wait for it.
"""

from __future__ import annotations

from collections import defaultdict
from decimal import Decimal

from ..domain.documents import DocumentKind
from ..domain.money import ZERO, quantise
from ..investigation.enums import DatasetKind, RuleCategory, RuleStatus, Severity
from .registry import (
    ExceptionRecord,
    LedgerAccountView,
    LedgerView,
    RuleContext,
    RuleOutcome,
    RuleSpec,
    Subject,
    not_run,
    passed,
    rule,
)

#: Every trial balance check needs the trial balance and nothing else.
_REQUIRES = frozenset({DatasetKind.TRIAL_BALANCE})


def _view(ctx: RuleContext) -> tuple[LedgerView | None, RuleOutcome | None]:
    view = ctx.ledger()
    if view is None:
        return None, not_run("No trial balance has been provided in a form these checks can read.")
    if not view.accounts:
        return None, not_run("The trial balance contains no accounts.")
    return view, None


def _readable(field_name: str) -> str:
    return field_name.replace("_", " ")


def _opening(account: LedgerAccountView) -> Decimal | None:
    """The account's opening position, or None where the file states neither side."""
    if account.opening_debit is None and account.opening_credit is None:
        return None
    return (account.opening_debit or ZERO) - (account.opening_credit or ZERO)


def _closing(account: LedgerAccountView) -> Decimal | None:
    if account.closing_debit is None and account.closing_credit is None:
        return None
    return (account.closing_debit or ZERO) - (account.closing_credit or ZERO)


def _movement(account: LedgerAccountView) -> Decimal | None:
    """The period's movement, from whichever shape the file stated it in.

    Debit less credit where the two sides are stated, and the single signed
    column where that is all the file wrote. Every check reading this asks only
    what the account moved by, which a net column already answers; the checks
    that need the two sides apart read them directly and decline where they are
    not there.
    """
    if not account.states_movement:
        return None
    return account.period_movement


# --------------------------------------------------------------- the structure
def _structure(ctx: RuleContext) -> RuleOutcome:
    """What this export gave the engine, against what the schema declares.

    Both directions, and neither is a finding about the taxpayer. The absent
    side matters more here than on most documents: a trial balance supplying
    closing balances and no movements supports a different and much smaller set
    of questions than one supplying both, and which of the two arrived decides
    what every reconciliation below can say.
    """
    view, declined = _view(ctx)
    if declined is not None:
        return declined

    absent = sorted(view.missing_fields or ())
    extra = list(view.unmapped_columns or ())
    metrics = {
        "accounts": str(len(view.accounts)),
        "fields_absent": str(len(absent)),
        "columns_not_read": str(len(extra)),
        "total_debits": str(quantise(view.total_debits)),
        "total_credits": str(quantise(view.total_credits)),
    }
    if not absent and not extra:
        return passed(
            f"Every column the engine reads is present, and every column of the file is read "
            f"({len(view.accounts)} account(s)).",
            evaluated=len(view.accounts),
            **metrics,
        )

    exceptions = [
        ExceptionRecord(
            reference=f"Missing column: {_readable(name)}",
            computed={
                "field": _readable(name),
                "state": "Absent from the file",
                "consequence": "Checks reading this field cannot run against this file.",
            },
            dataset_id=view.dataset_id,
        )
        for name in absent
    ] + [
        ExceptionRecord(
            reference=f"Column not read: {header}",
            computed={
                "header": header,
                "state": "Read by no check",
                "consequence": "No canonical field was bound to this column, so nothing examines it.",
            },
            dataset_id=view.dataset_id,
        )
        for header in extra
    ]
    parts = []
    if absent:
        parts.append(f"{len(absent)} declared field(s) absent: {', '.join(_readable(n) for n in absent)}")
    if extra:
        parts.append(f"{len(extra)} column(s) read by nothing: {', '.join(extra)}")
    return RuleOutcome(
        RuleStatus.WARNING,
        f"The file differs from the trial balance schema - {'; '.join(parts)}.",
        records_evaluated=len(view.accounts),
        exceptions=exceptions,
        metrics=metrics,
        unit="column",
    )


# ------------------------------------------------------------------- the walk
def _walks(ctx: RuleContext) -> RuleOutcome:
    """Each account's opening, plus its movements, against its closing balance.

    Tested per account rather than in total, because a trial balance that
    balances overall can still hold accounts that do not walk, and those are the
    rows worth finding: one of them is where a mapping is wrong, a period is
    wrong, or a column has been read as the opposite of what it is.

    Declines where the file carries balances only, which is common. A file
    stating no movements has not failed this check; it has not been asked it.
    """
    view, declined = _view(ctx)
    if declined is not None:
        return declined

    testable = [
        account
        for account in view.accounts
        if _opening(account) is not None and _closing(account) is not None and _movement(account) is not None
    ]
    if not testable:
        return not_run(
            "No account on this trial balance states an opening balance, a period movement and a "
            "closing balance together, so none of them can be walked from one end to the other."
        )

    exceptions = []
    drift = ZERO
    for account in testable:
        walked = quantise((_opening(account) or ZERO) + (_movement(account) or ZERO))
        stated = quantise(_closing(account) or ZERO)
        difference = quantise(walked - stated)
        if ctx.tolerance.within_aggregate(difference):
            continue
        drift += abs(difference)
        exceptions.append(
            ExceptionRecord(
                reference=account.reference,
                computed={
                    "opening": str(quantise(_opening(account) or ZERO)),
                    "movement": str(quantise(_movement(account) or ZERO)),
                    "closing_computed": str(walked),
                    "closing_stated": str(stated),
                    "difference": str(difference),
                },
                amount=abs(difference),
                row_id=account.row_id,
                dataset_id=view.dataset_id,
            )
        )

    metrics = {
        "accounts_tested": str(len(testable)),
        "accounts_held": str(len(view.accounts)),
        "accounts_out": str(len(exceptions)),
        "drift": str(drift),
    }
    if not exceptions:
        return passed(
            f"Every one of {len(testable)} account(s) stating all three walks from its opening "
            "balance through its movements to the closing balance it states.",
            evaluated=len(testable),
            **metrics,
        )
    return RuleOutcome(
        RuleStatus.EXCEPTION,
        f"{len(exceptions)} of {len(testable)} account(s) do not walk from their opening balance "
        f"through their movements to the closing balance stated, by SAR {drift:,} in total. Either "
        "the file is malformed or a column has been read as the opposite of what it is.",
        records_evaluated=len(testable),
        exceptions=exceptions,
        amount_affected=drift,
        metrics=metrics,
    )


# ---------------------------------------------------------------- the control
def _closing_control(ctx: RuleContext) -> RuleOutcome:
    """Whether the closing debits equal the closing credits.

    The check the document is named for, and one of three: the opening position
    and the period's postings are the other two, and a file can pass any one
    while failing another.

    This used to say the movement control was "the one the spec rulebook
    already runs". It is not, on the file that matters. ``DATA-004`` reads
    ``LedgerView.total_debits``, which is the closing figures where the file
    states them and the period's only otherwise - so on an export carrying both
    tiers, which is the ordinary shape, DATA-004 asks this same closing
    question and nothing asked the movement one. ``TB-BAL-004`` asks it.
    """
    view, declined = _view(ctx)
    if declined is not None:
        return declined

    stated = [account for account in view.accounts if _closing(account) is not None]
    if not stated:
        return not_run(
            "No account on this trial balance states a closing balance, so the two sides of it "
            "cannot be put against each other."
        )

    debits = quantise(sum((account.closing_debit or ZERO for account in stated), ZERO))
    credits = quantise(sum((account.closing_credit or ZERO for account in stated), ZERO))
    difference = quantise(debits - credits)
    metrics = {
        "accounts_tested": str(len(stated)),
        "accounts_held": str(len(view.accounts)),
        "closing_debits": str(debits),
        "closing_credits": str(credits),
        "difference": str(difference),
    }
    if ctx.tolerance.within_aggregate(difference):
        return passed(
            f"The closing balances of {len(stated)} account(s) balance: SAR {debits:,} of debits "
            f"against SAR {credits:,} of credits.",
            evaluated=len(stated),
            **metrics,
        )
    return RuleOutcome(
        RuleStatus.EXCEPTION,
        f"The closing balances do not balance: SAR {debits:,} of debits against SAR {credits:,} of "
        f"credits, a difference of SAR {difference:,}. Accounts are missing from this extract, or "
        "it holds only part of the ledger.",
        records_evaluated=len(stated),
        exceptions=[
            ExceptionRecord(
                reference="Closing balance control",
                computed=metrics,
                amount=abs(difference),
                dataset_id=view.dataset_id,
            )
        ],
        amount_affected=abs(difference),
        metrics=metrics,
    )


# ----------------------------------------------------------------- the identity
def _rows(numbers: list[int]) -> str:
    """The rows a name sits on: "row 4", or "rows 4, 9"."""
    return f"row {numbers[0]}" if len(numbers) == 1 else f"rows {', '.join(str(n) for n in numbers)}"


def _identity(ctx: RuleContext) -> RuleOutcome:
    """Whether every row names an account, and one code means one account.

    Not a question about the taxpayer's accounting. It is about whether this
    file can be mapped at all: an account with no code cannot be pointed at by a
    confirmed mapping, and a code appearing under two different names cannot be
    mapped to one role without picking which of the two the auditor meant.
    """
    view, declined = _view(ctx)
    if declined is not None:
        return declined

    nameless = [
        account
        for account in view.accounts
        if not (account.gl_account_code or "").strip() and not (account.account_name or "").strip()
    ]
    by_code: dict[str, set[str]] = defaultdict(set)
    rows_of: dict[tuple[str, str], list[int]] = defaultdict(list)
    lines_of: dict[str, list[LedgerAccountView]] = defaultdict(list)
    for account in view.accounts:
        code = (account.gl_account_code or "").strip()
        name = " ".join((account.account_name or "").split())
        if code and name:
            by_code[code].add(name)
            rows_of[(code, name)].append(account.row_number)
            lines_of[code].append(account)
    inconsistent = {code: names for code, names in by_code.items() if len(names) > 1}

    metrics = {
        "accounts": str(len(view.accounts)),
        "without_identity": str(len(nameless)),
        "codes_with_more_than_one_name": str(len(inconsistent)),
    }
    if not nameless and not inconsistent:
        return passed(
            f"Every one of {len(view.accounts)} account(s) names itself, and each code carries one "
            "name throughout.",
            evaluated=len(view.accounts),
            **metrics,
        )

    exceptions = [
        ExceptionRecord(
            reference=f"row {account.row_number}",
            computed={
                "state": "Names no account",
                # What else the row says, which is what tells a subtotal or a
                # heading from an account somebody left unlabelled.
                "what_the_row_states": "; ".join(
                    f"{column.replace('_', ' ')}: {cell}" for column, cell in account.cells.items()
                )
                or "nothing",
                "consequence": "Nothing can map this row to an account role.",
            },
            row_id=account.row_id,
            dataset_id=view.dataset_id,
        )
        for account in nameless
    ] + [
        ExceptionRecord(
            reference=code,
            computed={
                "names": " | ".join(f"{name} ({_rows(rows_of[(code, name)])})" for name in sorted(names)),
                "state": "One code, several names",
                "consequence": "A mapping confirmed against this code would not say which is meant.",
            },
            # Every row carrying the code, so the screen draws the names side
            # by side rather than leaving them to be found by row number.
            row_id=lines_of[code][0].row_id,
            with_rows=tuple(account.row_id for account in lines_of[code][1:]),
            dataset_id=view.dataset_id,
        )
        for code, names in sorted(inconsistent.items())
    ]
    parts = []
    if nameless:
        parts.append(f"{len(nameless)} row(s) name no account")
    if inconsistent:
        parts.append(f"{len(inconsistent)} code(s) appear under more than one name")
    return RuleOutcome(
        RuleStatus.WARNING,
        f"This trial balance cannot be mapped as it stands - {'; '.join(parts)}.",
        records_evaluated=len(view.accounts),
        exceptions=exceptions,
        metrics=metrics,
        # A code is counted once however many rows carry it. Where only rows
        # are at fault the count is of rows; where codes are too, it is of
        # what the check took issue with, which is both.
        unit="code" if not nameless else "row" if not inconsistent else "item",
    )


# ---------------------------------------------------------------- duplicates
def _duplicates(ctx: RuleContext) -> RuleOutcome:
    """The same account twice, with the same figures.

    A code can legitimately repeat where the extract carries a dimension the
    schema does not - a cost centre, a branch, an entity - and those rows differ
    from each other. So what is reported is repetition where the balances repeat
    too, which is the shape of a file appended to itself and double-counts
    everything on it.
    """
    view, declined = _view(ctx)
    if declined is not None:
        return declined
    identified = [account for account in view.accounts if (account.gl_account_code or "").strip()]
    if not identified:
        return not_run("No account on this trial balance carries an account code.")

    grouped: dict[tuple, list[LedgerAccountView]] = defaultdict(list)
    for account in identified:
        grouped[
            (
                (account.gl_account_code or "").strip().upper(),
                str(_opening(account)),
                str(_movement(account)),
                str(_closing(account)),
            )
        ].append(account)
    repeated = {key: rows for key, rows in grouped.items() if len(rows) > 1}

    if not repeated:
        return passed(
            f"No account code repeats with the same figures across {len(identified)} row(s).",
            evaluated=len(identified),
            accounts_tested=str(len(identified)),
        )

    exposure = ZERO
    exceptions = []
    for (code, *_), rows in sorted(repeated.items()):
        doubled = quantise(sum((abs(_closing(row) or ZERO) for row in rows[1:]), ZERO))
        exposure += doubled
        exceptions.append(
            ExceptionRecord(
                reference=code,
                computed={
                    "occurrences": str(len(rows)),
                    "rows": ", ".join(str(row.row_number) for row in rows),
                    "closing_each": str(quantise(_closing(rows[0]) or ZERO)),
                    "value_repeated": str(doubled),
                },
                amount=doubled,
                row_id=rows[1].row_id,
                # The row it repeats, and any further repeats: the finding is
                # about all of them together.
                with_rows=(rows[0].row_id, *(row.row_id for row in rows[2:])),
                dataset_id=view.dataset_id,
            )
        )
    return RuleOutcome(
        RuleStatus.WARNING,
        f"{len(exceptions)} account code(s) appear more than once with the same figures, repeating "
        f"SAR {exposure:,} of closing balance. An extract carrying a dimension the schema does not "
        "read would look the same, so this says what repeats rather than that it is wrong.",
        records_evaluated=len(identified),
        exceptions=exceptions,
        amount_affected=exposure,
        metrics={"accounts_tested": str(len(identified)), "value_repeated": str(exposure)},
        unit="code",
    )


# ----------------------------------------------------------------- the movement
def _movement_available(ctx: RuleContext) -> RuleOutcome:
    """Whether the period's activity can be measured from this file at all.

    The question every reconciliation against a trial balance rests on, asked
    once here so the answer is on the screen rather than repeated as a decline
    inside each of them. A closing balance is not a period's revenue: on an
    account that was not reset it is several periods of it, and comparing it
    with one quarter's return would report a difference that is an artefact of
    the file.

    Three answers, not two, because a file can state a movement and still not
    state its sides. A movement written as one signed column is the taxpayer's
    own netting: it measures the period exactly, and it cannot be taken apart
    into what was billed and what was collected. Reporting that as a pass would
    be silent about two comparisons that will decline; reporting it as the
    balances case would understate a file that did state its movement.
    """
    view, declined = _view(ctx)
    if declined is not None:
        return declined

    both_sides = [account for account in view.accounts if account.states_both_sides]
    with_movement = [account for account in view.accounts if _movement(account) is not None]
    with_balances = [
        account
        for account in view.accounts
        if _opening(account) is not None and _closing(account) is not None
    ]
    metrics = {
        "accounts": str(len(view.accounts)),
        "stating_a_movement": str(len(with_movement)),
        "stating_both_sides": str(len(both_sides)),
        "stating_both_balances": str(len(with_balances)),
    }
    if both_sides:
        metrics["basis"] = "period movement, as stated"
        return passed(
            f"{len(both_sides)} of {len(view.accounts)} account(s) state the period's debits and "
            "credits separately, so activity is measured from the file rather than inferred and "
            "either side of it can be read on its own.",
            evaluated=len(view.accounts),
            **metrics,
        )
    if with_movement:
        metrics["basis"] = "period movement, stated net of its two sides"
        return RuleOutcome(
            RuleStatus.WARNING,
            f"{len(with_movement)} of {len(view.accounts)} account(s) state the period's movement "
            "as a single net figure. What each account moved by is measured from the file, but "
            "what was posted each way is not: an account billed a million and settled a million "
            "moved by nothing. The comparisons needing one side alone - what customers were "
            "billed, what stock went out - cannot run on this extract.",
            records_evaluated=len(view.accounts),
            exceptions=[
                ExceptionRecord(
                    reference="Period movement",
                    computed={
                        "state": "STATED NET",
                        "available": "one signed movement column",
                        "consequence": (
                            "The period's debits and credits cannot be read apart from each other."
                        ),
                    },
                    dataset_id=view.dataset_id,
                )
            ],
            metrics=metrics,
        )
    if with_balances:
        metrics["basis"] = "the difference between two balances"
        return RuleOutcome(
            RuleStatus.WARNING,
            f"No account on this trial balance states a movement. Activity can only be taken as "
            f"the difference between the opening and closing balances of {len(with_balances)} "
            "account(s), which is the period's activity only where the account was reset at the "
            "start of it.",
            records_evaluated=len(view.accounts),
            exceptions=[
                ExceptionRecord(
                    reference="Period movement",
                    computed={
                        "state": "NOT STATED",
                        "available": "opening and closing balances",
                        "consequence": (
                            "Any figure for the period is a difference of balances, not a movement."
                        ),
                    },
                    dataset_id=view.dataset_id,
                )
            ],
            metrics=metrics,
        )
    metrics["basis"] = "none"
    return RuleOutcome(
        RuleStatus.WARNING,
        "This trial balance states neither a movement nor both balances for any account, so no "
        "figure for the period can be taken from it.",
        records_evaluated=len(view.accounts),
        exceptions=[
            ExceptionRecord(
                reference="Period movement",
                computed={
                    "state": "NOT STATED",
                    "available": "neither movements nor a pair of balances",
                    "consequence": "Nothing reconciles against this file until a fuller one arrives.",
                },
                dataset_id=view.dataset_id,
            )
        ],
        metrics=metrics,
    )


# ----------------------------------------------------------------- the activity
def _activity(ctx: RuleContext) -> RuleOutcome:
    """Accounts holding a balance and no movement, or a movement and no balance.

    A measurement, and a weak signal at that: a dormant account is perfectly
    ordinary, and an account that nets to nothing after a busy period is too.
    What makes it worth producing is that a whole file of one or the other
    usually means the extract covers a different period than the one asked for.
    """
    view, declined = _view(ctx)
    if declined is not None:
        return declined
    testable = [
        account
        for account in view.accounts
        if _movement(account) is not None and _closing(account) is not None
    ]
    if not testable:
        return not_run(
            "No account on this trial balance states both a movement and a closing balance, so "
            "neither can be read against the other."
        )

    still = [a for a in testable if (_movement(a) or ZERO) == ZERO and (_closing(a) or ZERO) != ZERO]
    flat = [a for a in testable if (_movement(a) or ZERO) != ZERO and (_closing(a) or ZERO) == ZERO]
    metrics = {
        "accounts_tested": str(len(testable)),
        "balance_without_movement": str(len(still)),
        "movement_without_balance": str(len(flat)),
    }
    if not still and not flat:
        return passed(
            f"Every one of {len(testable)} account(s) stating both carries a movement and a "
            "closing balance together.",
            evaluated=len(testable),
            **metrics,
        )
    return RuleOutcome(
        RuleStatus.WARNING,
        f"{len(still)} account(s) carry a balance and no movement this period, and {len(flat)} "
        "carry a movement and no closing balance. Both are ordinary on their own; a file made "
        "mostly of either usually covers a different period than the one asked for.",
        records_evaluated=len(testable),
        exceptions=[
            ExceptionRecord(
                reference=account.reference,
                computed={
                    "movement": str(quantise(_movement(account) or ZERO)),
                    "closing": str(quantise(_closing(account) or ZERO)),
                    "state": "BALANCE, NO MOVEMENT" if account in still else "MOVEMENT, NO BALANCE",
                },
                amount=abs(_closing(account) or _movement(account) or ZERO),
                row_id=account.row_id,
                dataset_id=view.dataset_id,
            )
            for account in (*still, *flat)
        ],
        metrics=metrics,
    )


# ------------------------------------------------------------------ registration
# ------------------------------------------------------- the controls by tier
def _net_control(
    ctx: RuleContext,
    view: LedgerView,
    netted: list[LedgerAccountView],
    net: str,
    tier: str,
    means: str,
) -> RuleOutcome:
    """The same control, on a file that stated its movement already netted.

    Double entry says the debits of a complete ledger equal its credits, so the
    net movements of every account in it add to nothing. The columns to check
    that against are absent here; the statement it makes is not.
    """
    total = quantise(sum((getattr(account, net) or ZERO for account in netted), ZERO))
    metrics = {
        "accounts_tested": str(len(netted)),
        "accounts_held": str(len(view.accounts)),
        "basis": f"{tier} stated net of its two sides",
        f"{tier}_net": str(total),
        "difference": str(total),
    }
    if ctx.tolerance.within_aggregate(total):
        return passed(
            f"The {tier} of {len(netted)} account(s) nets to nothing, which is what double entry "
            "requires of a complete ledger. This file states the movement as a single signed "
            "figure per account, so what was posted each way is not tested - only that the two "
            "sides of the period cancel.",
            evaluated=len(netted),
            **metrics,
        )
    return RuleOutcome(
        RuleStatus.EXCEPTION,
        f"The {tier} of {len(netted)} account(s) does not net to nothing: SAR {total:,} is left "
        f"over. {means}",
        records_evaluated=len(netted),
        exceptions=[
            ExceptionRecord(
                reference=f"{tier.capitalize()} control, stated net",
                computed=metrics,
                amount=abs(total),
                dataset_id=view.dataset_id,
            )
        ],
        amount_affected=abs(total),
        metrics=metrics,
    )


def _tier_control(
    ctx: RuleContext,
    *,
    debit: str,
    credit: str,
    tier: str,
    nothing: str,
    means: str,
    net: str = "",
) -> RuleOutcome:
    """One tier of the trial balance, debits against credits.

    A trial balance has three of these and they are three different questions.
    The opening position asks whether the books were in balance when the period
    began - a difference there was carried in and belongs to a period nobody is
    auditing. The period's postings ask whether what was booked balances, which
    is the control double entry is *for*. The closing position asks whether what
    they leave behind balances.

    A file can pass any one and fail another, and each failure sends an auditor
    somewhere different: to last period, to the journals, or to the extract.
    Written once because the three differ in nothing but which pair of columns
    they add up, and three copies of this would be three behaviours drifting.

    ``net`` names a single signed column to fall back on where the pair states
    nothing, and is the difference between declining and asking a weaker
    question. The control is that the two sides of the period are equal, and on
    a file that netted them per account the same control survives as a sum: a
    complete ledger's net movements add to nothing, because every debit in it
    was somebody's credit. That tests strictly less than the pair - two errors
    cancelling within an account are invisible to it - and far more than
    silence, so it says which of the two it used.
    """
    view, declined = _view(ctx)
    if declined is not None:
        return declined

    stated = [
        account
        for account in view.accounts
        if getattr(account, debit) is not None or getattr(account, credit) is not None
    ]
    if not stated and net:
        netted = [a for a in view.accounts if getattr(a, net) is not None]
        if netted:
            return _net_control(ctx, view, netted, net, tier, means)
    if not stated:
        return not_run(nothing)

    debits = quantise(sum((getattr(account, debit) or ZERO for account in stated), ZERO))
    credits = quantise(sum((getattr(account, credit) or ZERO for account in stated), ZERO))
    difference = quantise(debits - credits)
    metrics = {
        "accounts_tested": str(len(stated)),
        "accounts_held": str(len(view.accounts)),
        f"{tier}_debits": str(debits),
        f"{tier}_credits": str(credits),
        "difference": str(difference),
    }
    if ctx.tolerance.within_aggregate(difference):
        return passed(
            f"The {tier} debits and credits of {len(stated)} account(s) balance: SAR {debits:,} "
            f"against SAR {credits:,}.",
            evaluated=len(stated),
            **metrics,
        )
    return RuleOutcome(
        RuleStatus.EXCEPTION,
        f"The {tier} debits and credits do not balance: SAR {debits:,} of debits against "
        f"SAR {credits:,} of credits, a difference of SAR {difference:,}. {means}",
        records_evaluated=len(stated),
        exceptions=[
            ExceptionRecord(
                reference=f"{tier.capitalize()} control",
                computed=metrics,
                amount=abs(difference),
                dataset_id=view.dataset_id,
            )
        ],
        amount_affected=abs(difference),
        metrics=metrics,
    )


def _opening_control(ctx: RuleContext) -> RuleOutcome:
    """Whether the opening debits equal the opening credits."""
    return _tier_control(
        ctx,
        debit="opening_debit",
        credit="opening_credit",
        tier="opening",
        nothing=(
            "No account on this trial balance states an opening balance, so the two sides of the "
            "opening position cannot be put against each other."
        ),
        means=(
            "The books did not balance at the start of the period under audit, or this extract "
            "does not carry every account that was open. Either way the difference was carried "
            "in rather than created here, and a movement measured from this opening inherits it."
        ),
    )


def _movement_control(ctx: RuleContext) -> RuleOutcome:
    """Whether the period's debits equal the period's credits.

    The control double entry exists for, and until now the one tier nothing
    tested. ``DATA-004`` reads ``total_debits``, which is documented as the
    closing figures *where the file states them and the period's otherwise* - so
    on any export carrying both, which is the ordinary case, it asks the closing
    question and the movement one is never put. This asks it.
    """
    return _tier_control(
        ctx,
        debit="period_debit",
        credit="period_credit",
        net="period_net",
        tier="movement",
        nothing=(
            "No account on this trial balance states the period's debits and credits, nor a "
            "movement for it in any other form, so what was posted during the period cannot be "
            "put against itself. A file of balances states where the accounts stand and not what "
            "moved them."
        ),
        means=(
            "What was posted during the period does not balance. Double entry makes that "
            "impossible in a complete ledger, so this extract is part of one - a cost centre, a "
            "branch, or a range of accounts - rather than the whole."
        ),
    )


# --------------------------------------------------------------- the two sides
def _one_sided(ctx: RuleContext) -> RuleOutcome:
    """Accounts stating a balance on both sides at once.

    A balance is a position and a position has one side: an account is either
    owed to or owed by. Both columns filled on the same account at the same
    date is two answers to one question, and whichever a later comparison picks
    up decides the figure it reports.

    Asked of the opening and closing tiers only. A *movement* on both sides is
    ordinary and expected - an account posted to and from during a period has
    debits and credits both - so testing it would report every working account
    on a normally kept ledger.
    """
    view, declined = _view(ctx)
    if declined is not None:
        return declined

    tiers = (("opening", "opening_debit", "opening_credit"), ("closing", "closing_debit", "closing_credit"))
    testable = [
        account
        for account in view.accounts
        if any(
            getattr(account, debit) is not None or getattr(account, credit) is not None
            for _, debit, credit in tiers
        )
    ]
    if not testable:
        return not_run(
            "No account on this trial balance states an opening or closing balance, so no account "
            "can be holding one on both sides."
        )

    exceptions = []
    at_stake = ZERO
    for account in testable:
        both = [
            (tier, getattr(account, debit), getattr(account, credit))
            for tier, debit, credit in tiers
            if getattr(account, debit) and getattr(account, credit)
        ]
        if not both:
            continue
        smaller = min(min(abs(debit), abs(credit)) for _, debit, credit in both)
        at_stake += smaller
        exceptions.append(
            ExceptionRecord(
                reference=account.reference,
                computed={
                    "tiers": ", ".join(tier for tier, _, _ in both),
                    **{
                        f"{tier}_{side}": str(quantise(value))
                        for tier, debit, credit in both
                        for side, value in (("debit", debit), ("credit", credit))
                    },
                },
                amount=smaller,
                dataset_id=view.dataset_id,
                row_id=account.row_id,
            )
        )

    metrics = {
        "accounts_tested": str(len(testable)),
        "accounts_on_both_sides": str(len(exceptions)),
        "smaller_side_total": str(quantise(at_stake)),
    }
    if not exceptions:
        return passed(
            f"Every one of {len(testable)} account(s) states its balance on one side.",
            evaluated=len(testable),
            **metrics,
        )
    return RuleOutcome(
        RuleStatus.EXCEPTION,
        f"{len(exceptions)} of {len(testable)} account(s) state a balance on both the debit and "
        "the credit side at the same date. A balance has one side, so each of these is two "
        "answers to one question - and which of the two a comparison reads decides the figure it "
        "reports. Usually a column has been read as the wrong one, or two ledgers have been put "
        "side by side under one heading.",
        records_evaluated=len(testable),
        exceptions=exceptions,
        amount_affected=quantise(at_stake),
        metrics=metrics,
    )


def _spec(code: str, name: str, severity: Severity, what: str, **extra) -> RuleSpec:
    return RuleSpec(
        code,
        name,
        RuleCategory.LEDGER,
        _REQUIRES,
        severity,
        what,
        evidence_hints=(DocumentKind.TRIAL_BALANCE, DocumentKind.GENERAL_LEDGER),
        **extra,
    )


rule(
    _spec(
        "TB-STR-001",
        "The trial balance is the shape the engine reads",
        Severity.MEDIUM,
        "Every field the canonical schema declares for a trial balance against what the file "
        "bound, in both directions. Which columns arrived decides what everything below can say: "
        "a file of closing balances supports a much smaller set of questions than one carrying the "
        "period's movements too.",
        about=Subject.FILE,
    )
)(_structure)

rule(
    _spec(
        "TB-BAL-001",
        "Each account walks from its opening balance to its closing balance",
        Severity.CRITICAL,
        "Per account: the opening balance plus the period's movements against the closing balance "
        "stated. Tested one account at a time because a trial balance that balances in total can "
        "still hold rows that do not walk, and those rows are where a column has been read as the "
        "opposite of what it is.",
        regulatory_tags=("books and records", "trial balance"),
    )
)(_walks)

rule(
    _spec(
        "TB-BAL-002",
        "Closing debits equal closing credits",
        Severity.CRITICAL,
        "The sum of the closing debit column against the sum of the closing credit column. Distinct "
        "from the movement control: that asks whether the period's postings balance, this asks "
        "whether the positions they leave behind do, and a file can pass either while failing the "
        "other.",
        regulatory_tags=("books and records", "trial balance"),
    )
)(_closing_control)

rule(
    _spec(
        "TB-BAL-003",
        "Opening debits equal opening credits",
        Severity.HIGH,
        "The sum of the opening debit column against the sum of the opening credit column. A "
        "difference here was carried into the period rather than created in it: it belongs to a "
        "period nobody is auditing, and every movement measured from this opening inherits it.",
        regulatory_tags=("books and records", "trial balance"),
    )
)(_opening_control)

rule(
    _spec(
        "TB-BAL-004",
        "The period's debits equal the period's credits",
        Severity.CRITICAL,
        "The sum of the period's debit column against the sum of its credit column - the control "
        "double entry exists for. Double entry makes a difference impossible in a complete "
        "ledger, so one means this extract is part of a ledger rather than the whole of it, and "
        "every population drawn from it is part of a population. On a file stating the movement "
        "as one signed figure per account there are no columns to put against each other, and the "
        "same control survives as a weaker one: the net movements of a complete ledger add to "
        "nothing. The check says which of the two it used.",
        regulatory_tags=("books and records", "trial balance"),
    )
)(_movement_control)

rule(
    _spec(
        "TB-SID-001",
        "A balance is stated on one side, not both",
        Severity.HIGH,
        "Accounts carrying a figure in the debit and the credit column of the same tier at the "
        "same date. A balance is a position and a position has one side, so both filled is two "
        "answers to one question - and which of them a later comparison reads decides the figure "
        "it reports. Asked of the opening and closing balances only: a movement on both sides is "
        "an ordinary account posted to and from during the period.",
    )
)(_one_sided)

rule(
    _spec(
        "TB-ACC-001",
        "Every row names an account, and a code means one account",
        Severity.HIGH,
        "Rows carrying neither an account code nor a name, and codes appearing under more than one "
        "name. Both block mapping rather than breaking arithmetic: a row nothing can point at "
        "cannot be given a role, and a code with two names cannot be given one without choosing "
        "which the auditor meant.",
        about=Subject.FILE,
    )
)(_identity)

rule(
    _spec(
        "TB-DUP-001",
        "An account appears once",
        Severity.HIGH,
        "Account codes appearing on more than one row with the same figures. An extract carrying a "
        "cost centre or entity the schema does not read looks the same, so what is reported is "
        "what repeats rather than that repeating is wrong.",
    )
)(_duplicates)

rule(
    _spec(
        "TB-MOV-001",
        "The period's activity can be measured from this file",
        Severity.HIGH,
        "Whether the accounts state the period's debits and credits separately, or the movement "
        "as one net figure, or only balances at each end, or none of those - and which of the "
        "four every later comparison is therefore working from. A closing balance is not a "
        "period's activity unless the account was reset at the start of it, and comparing one "
        "with a quarter's return reports a difference that is an artefact of the file. A net "
        "movement is the period's activity and is not either side of it, so the comparisons "
        "asking what was billed or what went out cannot be drawn from it.",
        regulatory_tags=("books and records",),
    )
)(_movement_available)

rule(
    _spec(
        "TB-ACT-001",
        "Balances without movement, and movement without balances, are measured",
        Severity.LOW,
        "Accounts holding a closing balance and no movement for the period, and accounts with a "
        "movement that closes at nothing. Both are ordinary one at a time; a file made mostly of "
        "either usually covers a different period than the one that was asked for.",
    )
)(_activity)
