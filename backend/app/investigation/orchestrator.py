"""Running an investigation round.

A round is an immutable analysis of a pinned set of inputs:

1. pin the current dataset versions and snapshot the policy
2. execute every rule whose inputs are present; record the rest as not run
3. build the reconciliation bridges
4. consolidate rule results into flags, and compare with the previous round
5. recommend evidence for the flags still open
6. record the timeline

Running a new round never modifies an earlier one.
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..domain.documents import DocumentKind
from ..domain.money import MaterialityPolicy, TolerancePolicy, quantise
from ..ingest.canonical import cells_by_column
from ..models import AuditCase, Taxpayer
from ..probes import catalogue
from ..probes import execute as run_probe
from ..probes.spec import Probe, SpecError
from ..rules import RegisterView, ReturnView, RowView, RuleContext, execute
from ..rules.registry import (
    BankLineView,
    BankView,
    CustomsLineView,
    CustomsView,
    ExecutedRule,
    LedgerAccountView,
    LedgerView,
    return_lines,
)
from . import authored_rules, bank_accounts, line_parts, receipts, taxpayer_names
from .account_roles import roles_taken
from .enums import (
    CLEAN_STATUSES,
    REGISTER_DATASETS,
    DatasetKind,
    EventType,
    EvidenceStatus,
    FlagStatus,
    LifecycleTransition,
    ProbeOrigin,
    ProbeOutcome,
    ProbeState,
    RecommendationOrigin,
    RecommendationStatus,
    RoundStatus,
    RoundTrigger,
    RuleStatus,
)
from .evidence_plan import Candidate, plan
from .flags import ConsolidatedFlag, consolidate, consolidate_residuals, transition_for
from .models import (
    AuditFlag,
    BankLine,
    CaseProbe,
    CustomsDeclarationLine,
    Dataset,
    EvidenceRecommendation,
    EvidenceRow,
    FlagRuleLink,
    FlagState,
    InvestigationEvent,
    InvestigationRound,
    LedgerAccount,
    ProbeResult,
    RecommendationIssue,
    RecommendationSample,
    RegisterRow,
    RequestItem,
    RoundInput,
    RuleException,
    RuleResult,
    VatReturnBox,
)
from .questions import CONTEXT_QUESTION_KEYS, DEDUCTIBILITY_QUESTION_KEY, LIMB_QUESTION_KEY
from .reconciliation import build_bridges, persist_bridges
from .sampling import select_sample
from .stages import PLANNING_ROUND, next_run, round_label


class RoundLimitReached(Exception):
    """Raised when a case asks for a round beyond the two that are defined."""


#: Dataset kinds that are registers, and so become a RegisterView. Imported
#: rather than restated: the ingestion side decides what is read as a register,
#: and a list here that disagreed with it would parse a file into rows no view
#: ever presented.
_REGISTER_KINDS = REGISTER_DATASETS

#: Dataset kinds that are customs declarations. Both directions read the same
#: way; which box their total belongs beside is the view's own kind.
_CUSTOMS_KINDS = (DatasetKind.CUSTOMS_IMPORT, DatasetKind.CUSTOMS_EXPORT)


def _document_of(kind: DatasetKind) -> DocumentKind | None:
    """The document a population was read from, whose schema names its cells."""
    from .ingestion import DOCUMENT_TO_DATASET

    return next((document for document, dataset in DOCUMENT_TO_DATASET.items() if dataset is kind), None)


def _stated_currencies(lines) -> list[str]:
    """Every invoice currency a customs register names, in the order it names them.

    Carried to the rules rather than counted there: what the file says it was
    invoiced in is a fact about the file, and the check that reports it should
    not have to walk the population to find out.
    """
    seen: list[str] = []
    for line in lines:
        stated = (line.invoice_currency or "").strip()
        if stated and stated not in seen:
            seen.append(stated)
    return seen


@dataclass(slots=True)
class EvidenceRowsView:
    """Evidence datasets are read as named keys, not fixed columns."""

    dataset_id: uuid.UUID
    rows: list[dict]


async def _current_datasets(session: AsyncSession, case_id: uuid.UUID) -> list[Dataset]:
    result = await session.execute(
        select(Dataset).where(Dataset.case_id == case_id, Dataset.is_current.is_(True))
    )
    return list(result.scalars())


async def datasets_read_by(session: AsyncSession, round_id: uuid.UUID) -> list[Dataset]:
    """The dataset versions a round pinned: what it read, whatever the case holds now."""
    result = await session.execute(
        select(Dataset)
        .join(RoundInput, RoundInput.dataset_id == Dataset.id)
        .where(RoundInput.round_id == round_id)
    )
    return list(result.scalars())


async def reads_what_is_current(session: AsyncSession, case_id: uuid.UUID, round_id: uuid.UUID) -> bool:
    """Whether a round read exactly the datasets the case holds now."""
    pinned = set(
        (
            await session.execute(select(RoundInput.dataset_id).where(RoundInput.round_id == round_id))
        ).scalars()
    )
    current = {dataset.id for dataset in await _current_datasets(session, case_id)}
    return pinned == current


def _unreadable(datasets: list[Dataset]) -> dict[DatasetKind, str]:
    """The documents attached that could not be read, with what the reading said.

    A kind read from any of its files is not unreadable: the checks have it.
    Only a kind every current file of which failed reaches a check as absent,
    and that check has to be able to say it was attached.
    """
    read = {dataset.kind for dataset in datasets if dataset.parse_status.value != "FAILED"}
    return {
        dataset.kind: dataset.parse_error or "The file did not parse."
        for dataset in datasets
        if dataset.parse_status.value == "FAILED" and dataset.kind not in read
    }


async def _build_views(
    session: AsyncSession, datasets: list[Dataset], *, on_proposals: bool = False
) -> dict[DatasetKind, object]:
    views: dict[DatasetKind, object] = {}
    for dataset in datasets:
        if dataset.parse_status.value == "FAILED":
            continue

        if dataset.kind is DatasetKind.VAT_RETURN:
            boxes = (
                await session.execute(select(VatReturnBox).where(VatReturnBox.dataset_id == dataset.id))
            ).scalars()
            amounts, vats, adjustments, kept = {}, {}, {}, {}
            for box in boxes:
                amounts[box.box_key] = box.amount
                vats[box.box_key] = box.vat
                adjustments[box.box_key] = box.adjustment
                kept[box.box_key] = return_lines(box.lines)
            views[dataset.kind] = ReturnView(
                dataset.id,
                amounts,
                vats,
                dataset.period_from,
                dataset.period_to,
                # What the return said that nothing on our list recognised,
                # carried so a check can tell a box the taxpayer left blank
                # from one this platform could not find.
                unread=tuple(dataset.unmapped_columns or ()),
                box_lines={key: lines for key, lines in kept.items() if lines},
                adjustments=adjustments,
            )

        elif dataset.kind in _REGISTER_KINDS:
            document = _document_of(dataset.kind)
            rows = (
                await session.execute(
                    select(RegisterRow)
                    .where(RegisterRow.dataset_id == dataset.id)
                    .order_by(RegisterRow.row_number)
                )
            ).scalars()
            views[dataset.kind] = RegisterView(
                dataset_id=dataset.id,
                kind=dataset.kind,
                rows=[
                    RowView(
                        r.id,
                        r.row_number,
                        r.invoice_number,
                        r.invoice_date,
                        r.counterparty_tax_id,
                        r.counterparty_name,
                        r.description,
                        r.amount_excl_vat,
                        r.vat_charged,
                        r.total_incl_vat,
                        r.implied_vat_rate,
                        r.original_invoice_number,
                        r.supply_category,
                        r.vat_rate,
                        r.payment_status,
                        r.recoverable_flag,
                        r.non_recoverable_amount,
                        r.gl_account,
                        r.quantity,
                        r.unit_of_measure,
                        r.line_type,
                        invoice_currency=r.invoice_currency,
                        exchange_rate=r.exchange_rate,
                        foreign_net_amount=r.foreign_net_amount,
                        foreign_vat=r.foreign_vat,
                        counterparty_country=r.counterparty_country,
                        cells=cells_by_column(document, r.raw),
                    )
                    for r in rows
                ],
                missing_fields=list(dataset.missing_fields or []),
                unmapped_columns=list(dataset.unmapped_columns or []),
                total_amount=dataset.total_amount or Decimal("0.00"),
                total_vat=dataset.total_vat or Decimal("0.00"),
                total_gross=dataset.total_gross or Decimal("0.00"),
            )
        elif dataset.kind is DatasetKind.BANK_STATEMENT:
            lines = (
                await session.execute(
                    select(BankLine).where(BankLine.dataset_id == dataset.id).order_by(BankLine.row_number)
                )
            ).scalars()
            views[dataset.kind] = BankView(
                dataset_id=dataset.id,
                lines=[
                    BankLineView(
                        line.id,
                        line.row_number,
                        line.transaction_date,
                        line.description,
                        line.counterparty_ref,
                        line.deposit_amount,
                        line.withdrawal_amount,
                        line.running_balance,
                        cells=cells_by_column(DocumentKind.BANK_STATEMENT, line.raw),
                    )
                    for line in lines
                ],
                missing_fields=list(dataset.missing_fields or []),
                unmapped_columns=list(dataset.unmapped_columns or []),
                total_deposits=dataset.total_amount or Decimal("0.00"),
                total_withdrawals=dataset.total_gross or Decimal("0.00"),
                opening_balance=dataset.opening_balance,
                closing_balance=dataset.closing_balance,
                account_reference=dataset.account_reference,
            )

        elif dataset.kind is DatasetKind.TRIAL_BALANCE:
            accounts = (
                await session.execute(
                    select(LedgerAccount)
                    .where(LedgerAccount.dataset_id == dataset.id)
                    .order_by(LedgerAccount.row_number)
                )
            ).scalars()
            # What each account was taken to be, and whether anybody settled
            # it. Confirmed only unless the auditor chose to run without the
            # confirmations - and then the model's proposal, carried with the
            # fact that it is one. Nothing is written either way: the store
            # keeps proposals as proposals, because a confirmation is
            # remembered for this taxpayer and reused on their later cases.
            roles = await roles_taken(session, dataset.case_id, on_proposals=on_proposals)
            # What was proposed and not confirmed, for the one thing a check may
            # do with it on an ordinary round: say what a held comparison is
            # waiting on and what it would show, labelled as resting on it.
            offered = await roles_taken(session, dataset.case_id, on_proposals=True)
            views[dataset.kind] = LedgerView(
                dataset_id=dataset.id,
                accounts=[
                    LedgerAccountView(
                        row_id=a.id,
                        row_number=a.row_number,
                        gl_account_code=a.gl_account_code,
                        account_name=a.account_name,
                        account_type=a.account_type,
                        opening_debit=a.opening_debit,
                        opening_credit=a.opening_credit,
                        period_debit=a.period_debit,
                        period_credit=a.period_credit,
                        closing_debit=a.closing_debit,
                        closing_credit=a.closing_credit,
                        period_net=a.period_net,
                        role=_role_of(roles, a.gl_account_code),
                        settled=_settled(roles, a.gl_account_code),
                        proposed=_proposed(offered, a.gl_account_code),
                        cells=cells_by_column(DocumentKind.TRIAL_BALANCE, a.raw),
                    )
                    for a in accounts
                ],
                missing_fields=list(dataset.missing_fields or []),
                unmapped_columns=list(dataset.unmapped_columns or []),
                total_debits=dataset.total_amount or Decimal("0.00"),
                total_credits=dataset.total_gross or Decimal("0.00"),
                stated_totals=_stated(dataset.stated_totals),
            )

        elif dataset.kind in _CUSTOMS_KINDS:
            declarations = list(
                (
                    await session.execute(
                        select(CustomsDeclarationLine)
                        .where(CustomsDeclarationLine.dataset_id == dataset.id)
                        .order_by(CustomsDeclarationLine.row_number)
                    )
                ).scalars()
            )
            views[dataset.kind] = CustomsView(
                dataset_id=dataset.id,
                kind=dataset.kind,
                lines=[
                    CustomsLineView(
                        line.id,
                        line.row_number,
                        line.declaration_number,
                        line.provisional_number,
                        line.declaration_date,
                        line.hijri_date,
                        line.trader_name,
                        line.trader_vatin,
                        line.origin_country,
                        line.destination_country,
                        line.description,
                        line.hs_code,
                        line.invoice_quantity,
                        line.invoice_currency,
                        line.gross_weight,
                        line.net_weight,
                        line.customs_value,
                        line.customs_duty,
                        line.import_vat,
                        expected_vat=line.expected_vat,
                        value_derived=line.value_derived,
                        cells=cells_by_column(_document_of(dataset.kind), line.raw),
                    )
                    for line in declarations
                ],
                missing_fields=list(dataset.missing_fields or []),
                unmapped_columns=list(dataset.unmapped_columns or []),
                currencies=_stated_currencies(declarations),
                total_value=dataset.total_amount or Decimal("0.00"),
                total_vat=dataset.total_vat or Decimal("0.00"),
                total_duty=dataset.total_gross or Decimal("0.00"),
            )

        else:
            rows = (
                await session.execute(
                    select(EvidenceRow)
                    .where(EvidenceRow.dataset_id == dataset.id)
                    .order_by(EvidenceRow.row_number)
                )
            ).scalars()
            views[dataset.kind] = EvidenceRowsView(dataset.id, [row.data for row in rows])
    return views


async def _flags_with_received_evidence(session: AsyncSession, case_id: uuid.UUID) -> set[str]:
    """Flag codes for which a requested document has actually been received."""
    from ..models import CaseDocument
    from .models import EvidenceSubmission, RequestItem

    result = await session.execute(
        select(AuditFlag.flag_code)
        .join(RequestItem, RequestItem.flag_id == AuditFlag.id)
        .join(EvidenceSubmission, EvidenceSubmission.request_item_id == RequestItem.id)
        .join(CaseDocument, CaseDocument.id == EvidenceSubmission.document_id)
        .where(AuditFlag.case_id == case_id, CaseDocument.superseded_by.is_(None))
    )
    return set(result.scalars())


async def _previous_states(
    session: AsyncSession, case_id: uuid.UUID, round_number: int
) -> dict[str, FlagState]:
    """The most recent state of every flag before this round."""
    result = await session.execute(
        select(FlagState, AuditFlag)
        .join(AuditFlag, AuditFlag.id == FlagState.flag_id)
        .where(AuditFlag.case_id == case_id, FlagState.round_number < round_number)
        .order_by(FlagState.round_number)
    )
    latest: dict[str, FlagState] = {}
    for state, flag in result.all():
        latest[flag.flag_code] = state
    return latest


async def _audit_period(
    session: AsyncSession, case_id: uuid.UUID, vat_return: ReturnView | None
) -> tuple[date | None, date | None]:
    """The period the rules measure against.

    The case has carried its period since it was opened; the VAT return is one
    document that happens to restate it. Reading the period off the return meant
    that a case with a register and no return had no period at all, and every
    rule that asks when something happened - a tax point, a cut-off, an invoice
    outside the quarter - declined to run on data that could have answered it.
    The case is the authority; the return is corroboration, and is used only
    where the case somehow has none.
    """
    case = await session.get(AuditCase, case_id)
    if case is not None and case.tax_period_from and case.tax_period_to:
        return case.tax_period_from, case.tax_period_to
    return getattr(vat_return, "period_from", None), getattr(vat_return, "period_to", None)


async def _taxpayer(session: AsyncSession, case_id: uuid.UUID) -> tuple[str | None, str | None]:
    """Who the case is against, as the registration states it.

    From the case rather than from any document, for the reason the period is:
    a document is what is being tested, and testing it against a figure read
    out of itself tests nothing. A customs register naming a different trader
    is the case this exists for, and it can only be noticed against an
    identifier that did not come from that register.
    """
    case = await session.get(AuditCase, case_id)
    if case is None:
        return None, None
    taxpayer = await session.get(Taxpayer, case.taxpayer_id)
    if taxpayer is None:
        return None, None
    return taxpayer.tin, taxpayer.vat_number


#: Each table an exception's ``row_id`` can point into, and the column of
#: ``rule_exceptions`` that records it.
_LINE_TABLES = (
    ("register_row_id", RegisterRow),
    ("bank_line_id", BankLine),
    ("customs_line_id", CustomsDeclarationLine),
    ("ledger_account_id", LedgerAccount),
)


async def _lines_behind(session: AsyncSession, executed: list[ExecutedRule]) -> dict[uuid.UUID, str]:
    """Which table each row these exceptions point at lives in, by the column that records it.

    ``rule_exceptions.register_row_id`` is a foreign key into ``register_rows``
    and means what it says, but a rule may attach any row it read - a bank
    transaction, a trial balance account, a customs declaration - and writing
    one of those into that column fails the constraint and takes the whole round
    down with it. It was latent for as long as only the registers had rules that
    named a row; the first customs or bank exception to fire would have hit it.

    So the ids are resolved rather than assumed, once per round and only for the
    ids that actually appear, against each table an exception can point into.
    An exception about anything else keeps its reference and its computed
    figures, which is what the drill-down shows; what it does not do is claim a
    line behind it that is not one.
    """
    wanted = {
        row_id
        for item in executed
        for exception in item.outcome.exceptions
        for row_id in (exception.row_id, *exception.with_rows)
        if isinstance(row_id, uuid.UUID)
    }
    found: dict[uuid.UUID, str] = {}
    for column, model in _LINE_TABLES:
        left = wanted - found.keys()
        if not left:
            break
        rows = await session.execute(select(model.id).where(model.id.in_(left)))
        found.update((row_id, column) for row_id in rows.scalars())
    return found


#: Where a round records what its checks were allowed to read.
BASIS = "basis"

#: The round was told to proceed on readings nobody had settled.
PROPOSALS_INCLUDED = "PROPOSALS_INCLUDED"

#: The ordinary case: the checks saw what an auditor agreed, and declined where
#: they had agreed nothing.
CONFIRMED_ONLY = "CONFIRMED_ONLY"


async def ran_on_proposals(
    session: AsyncSession, case_id: uuid.UUID, round_number: int | None = None
) -> bool:
    """Whether the round being read was told to proceed on unsettled readings.

    Asked because several screens re-run the checks rather than reading the
    stored result - which is right, since a stored verdict against a file that
    has been replaced is worse than a slow page - and a re-run on a different
    basis from the round it is showing is a screen that disagrees with itself.
    Every books comparison would read "this would change if a round ran now",
    on every row, because the re-run saw a chart the round had been told it
    could read and it could not.

    False where nothing has run and where the round recorded no basis at all,
    which is the ordinary case and the safe one: a check that sees only what an
    auditor agreed declines rather than concluding, and declining is visible.
    """
    round_ = await session.scalar(
        select(InvestigationRound)
        .where(
            InvestigationRound.case_id == case_id,
            *([InvestigationRound.round_number == round_number] if round_number is not None else []),
        )
        .order_by(InvestigationRound.round_number.desc())
        .limit(1)
    )
    if round_ is None:
        return False
    return (round_.policy or {}).get(BASIS) == PROPOSALS_INCLUDED


async def build_rule_context(
    session: AsyncSession,
    case_id: uuid.UUID,
    *,
    round_number: int = 0,
    tolerance: TolerancePolicy | None = None,
    materiality: MaterialityPolicy | None = None,
    on_proposals: bool = False,
    read_by: uuid.UUID | None = None,
) -> RuleContext:
    """The same context a round runs under, built outside a round.

    Exists so a probe proposed after the fact - by an auditor, or by the
    investigator testing a hypothesis - is measured against exactly what the
    rules were measured against. Two ways of assembling the datasets would be
    two ways of getting a different number from the same question.

    ``read_by`` names a round whose pinned datasets are read in place of the
    current ones. A round's own screen shows what that round read: a file
    replaced or withdrawn after it ran is still what it read, and the file that
    took its place is not.
    """
    datasets = (
        await datasets_read_by(session, read_by)
        if read_by is not None
        else await _current_datasets(session, case_id)
    )
    views = await _build_views(session, datasets, on_proposals=on_proposals)
    vat_return = views.get(DatasetKind.VAT_RETURN)
    period_from, period_to = await _audit_period(session, case_id, vat_return)
    tin, vat_number = await _taxpayer(session, case_id)
    return RuleContext(
        datasets=views,
        tolerance=tolerance or TolerancePolicy(),
        materiality=materiality or MaterialityPolicy(),
        round_number=round_number,
        period_from=period_from,
        period_to=period_to,
        taxpayer_tin=tin,
        taxpayer_vat_number=vat_number,
        taxpayer_accounts=await _taxpayer_accounts(session, case_id),
        taxpayer_names=await _taxpayer_names(session, case_id),
        receipt_readings=await _receipt_readings(session, case_id, on_proposals=on_proposals),
        proposed_readings=await _receipt_readings(session, case_id, on_proposals=True),
        line_parts=line_parts.taken(await line_parts.held(session, case_id)),
        on_proposals=on_proposals,
        unreadable=_unreadable(datasets),
    )


def _stated(totals: dict | None) -> dict[str, Decimal]:
    """What the file claimed its columns came to, read back as money.

    Stored as strings because JSON has no decimal, and read back here rather
    than wherever a rule happens to use them - a float would reach the
    comparison with a rounding error of its own, and the whole point of this
    figure is that it is tested for exact agreement.
    """
    found: dict[str, Decimal] = {}
    for column, figure in (totals or {}).items():
        try:
            found[str(column)] = Decimal(str(figure))
        except (ArithmeticError, ValueError):
            # A figure that will not read back is not a claim this can test,
            # and dropping it leaves the rule saying the file stated none -
            # which is weaker than the truth and never stronger.
            continue
    return found


def _role_of(taken: dict, code: str | None) -> object | None:
    """The role this round took one account to be, by its code."""
    found = taken.get((code or "").strip())
    return found[0] if found else None


def _proposed(offered: dict, code: str | None) -> object | None:
    """The role proposed for one account and not confirmed, where there is one."""
    found = offered.get((code or "").strip())
    return found[0] if found and not found[1] else None


def _settled(taken: dict, code: str | None) -> bool:
    """Whether that role is one an auditor agreed.

    True where nothing was taken at all: the absence is the answer there, and
    counting it as an unsettled basis would report a chart nobody has read as
    one somebody half-read.
    """
    found = taken.get((code or "").strip())
    return found[1] if found else True


async def _receipt_readings(
    session: AsyncSession, case_id: uuid.UUID, *, on_proposals: bool = False
) -> dict[str, dict]:
    """The wordings an auditor has agreed a reading for, by question.

    More than one question is asked of a taxpayer's documents now - what a bank
    deposit is, and what a purchase line is - and they are kept apart by the key
    they are stored under rather than by having a store each.

    Confirmed only, unless the auditor chose to run without the confirmations.
    A reading the model produced and nobody checked is a proposal, and a
    comparison built on proposals puts a figure on the screen that nobody has
    stood behind - so that is a decision somebody takes at the warning before
    the round, never a default, and it is recorded on the round.

    Even then nothing becomes confirmed. Each reading carries whether anybody
    agreed it, so what rested on a proposal can say so; the store is untouched,
    because a confirmation is remembered for this taxpayer and reused on their
    later cases, and one written that nobody gave is a fact no later round
    could tell from the real thing.
    """
    case = await session.get(AuditCase, case_id)
    if case is None:
        return {}
    found: dict[str, dict] = {}
    for question in CONTEXT_QUESTION_KEYS:
        held = await receipts.held_for(session, case.taxpayer_id, question)
        if question == DEDUCTIBILITY_QUESTION_KEY:
            # The limb comes from its own reading now, and is read onto this one
            # so the rule still asks a reading which limb it engaged. It used to
            # ride on the same reply, which is what stopped any reply arriving.
            held = receipts.with_limbs(
                held, await receipts.held_for(session, case.taxpayer_id, LIMB_QUESTION_KEY)
            )
        found[question] = held.taken(on_proposals=on_proposals)
    return found


async def _taxpayer_accounts(session: AsyncSession, case_id: uuid.UUID) -> frozenset[str]:
    """The bank accounts established to be this taxpayer's.

    Reads only. Adoption of the accounts a case's statements declare happens
    where writes belong - at the start of a round - because this builder is
    also how a probe proposed after the fact gets its context, and a context
    builder that quietly wrote rows would make two callers of one function do
    different things.
    """
    case = await session.get(AuditCase, case_id)
    if case is None:
        return frozenset()
    return frozenset((await bank_accounts.known(session, case.taxpayer_id)).accounts)


async def _taxpayer_names(session: AsyncSession, case_id: uuid.UUID) -> frozenset[str]:
    """The names established to be this taxpayer's own, normalised.

    The companion to :func:`_taxpayer_accounts`, and reads only for the same
    reason. A credit narrative naming a party rather than an account number is
    the ordinary case on a real statement, and without these the comparison
    could check the claim against nothing at all.
    """
    case = await session.get(AuditCase, case_id)
    if case is None:
        return frozenset()
    return frozenset((await taxpayer_names.known(session, case.taxpayer_id)).names)


async def run_round(
    session: AsyncSession,
    case_id: uuid.UUID,
    *,
    trigger: RoundTrigger = RoundTrigger.INITIAL,
    tolerance: TolerancePolicy | None = None,
    materiality: MaterialityPolicy | None = None,
    on_proposals: bool = False,
) -> InvestigationRound:
    """Executes one complete investigation round.

    Two rounds, and no third. They are not the same analysis run twice: the
    first works from what the auditor already holds and ends in a request for
    the minimum extra evidence that would settle what is open; the second starts
    by asking whether the taxpayer actually sent that, and re-tests the same
    issues with whatever did arrive. A third has no defined meaning here, and
    creating one silently would turn "we still do not know" - which is a real
    audit outcome - into an invitation to keep running until something changes.

    Before either, where the case holds nothing a check can test line by line,
    the run is planning (round 0): the same steps over what there is, ending in
    the evidence the return calls for, and not one of the two. A planning run
    replaces the one before it. :mod:`.stages` decides which a run is.
    """
    tolerance = tolerance or TolerancePolicy()
    materiality = materiality or MaterialityPolicy()

    stage = await next_run(session, case_id)
    if stage.refused:
        raise RoundLimitReached(stage.refused)
    round_number = stage.round_number
    if stage.planning:
        trigger = RoundTrigger.PLANNING
        await _replace_planning(session, case_id)
    elif trigger is RoundTrigger.PLANNING:
        # Asked for planning on a case that can already be tested: the stage is
        # decided by what the case holds, not by the button that was pressed.
        trigger = RoundTrigger.INITIAL if stage.ran == 0 else RoundTrigger.ENHANCED

    round_ = InvestigationRound(
        case_id=case_id,
        round_number=round_number,
        trigger=trigger,
        status=RoundStatus.RUNNING,
        policy={
            "tolerance": tolerance.describe(),
            "materiality": materiality.describe(),
            # What the checks were allowed to read. Beside the tolerance
            # because it is the same kind of fact - a condition of this round,
            # fixed before it ran - and because the question "what did round 2
            # rest on" is asked months later about a round nobody remembers.
            BASIS: PROPOSALS_INCLUDED if on_proposals else CONFIRMED_ONLY,
        },
    )
    session.add(round_)
    await session.flush()

    # Declared from the first migration and never once written, so the history
    # showed rounds completing that had never begun. On a round that fails
    # halfway the start is the only line there is.
    session.add(
        InvestigationEvent(
            case_id=case_id,
            round_number=round_number,
            event_type=EventType.ROUND_STARTED,
            title=f"{round_label(round_number)} started",
            detail={"trigger": trigger.value},
        )
    )

    # 1 - pin the inputs
    datasets = await _current_datasets(session, case_id)
    # A return read before its rows were kept apart is read again from its
    # file, so the lines of a box - and the evidence each needs - are seen.
    from .ingestion import reread_return_lines

    for dataset in datasets:
        await reread_return_lines(session, dataset)
    for dataset in datasets:
        session.add(
            RoundInput(
                round_id=round_.id, dataset_id=dataset.id, kind=dataset.kind, checksum=dataset.checksum
            )
        )
    views = await _build_views(session, datasets, on_proposals=on_proposals)

    # A bank statement the auditor obtained under the audit establishes the
    # account it is for without anybody confirming it again, so the round takes
    # the case's statements onto the taxpayer's list before anything reads it.
    # Both halves of it: the account the header states and the holder it names.
    # Rule 22 excludes a transfer between the taxpayer's own accounts, and a
    # line naming a company rather than an account had nothing to be checked
    # against while only the first of the two was read.
    case = await session.get(AuditCase, case_id)
    if case is not None:
        await bank_accounts.adopt_from_statements(session, case_id, case.taxpayer_id)
        await taxpayer_names.adopt_from_statements(session, case_id, case.taxpayer_id)

    vat_return = views.get(DatasetKind.VAT_RETURN)
    period_from, period_to = await _audit_period(session, case_id, vat_return)
    tin, vat_number = await _taxpayer(session, case_id)
    ctx = RuleContext(
        datasets=views,
        tolerance=tolerance,
        materiality=materiality,
        round_number=round_number,
        period_from=period_from,
        period_to=period_to,
        taxpayer_tin=tin,
        taxpayer_vat_number=vat_number,
        taxpayer_accounts=await _taxpayer_accounts(session, case_id),
        taxpayer_names=await _taxpayer_names(session, case_id),
        receipt_readings=await _receipt_readings(session, case_id, on_proposals=on_proposals),
        proposed_readings=await _receipt_readings(session, case_id, on_proposals=True),
        line_parts=line_parts.taken(await line_parts.held(session, case_id)),
        on_proposals=on_proposals,
        unreadable=_unreadable(datasets),
    )

    # 2 - execute, with what the files themselves are already known to be.
    # The registry had no limitation machinery at all, which is why two of the
    # four findings an all-negative register explains could not be reached even
    # by naming them: they live here rather than in the spec engine.
    from ..rules.profile import profile

    executed = execute(ctx, limitations=profile(ctx))
    lines_behind = await _lines_behind(session, executed)
    result_ids: dict[str, uuid.UUID] = {}
    exception_ids: dict[str, list[uuid.UUID]] = {}
    for item in executed:
        record = RuleResult(
            round_id=round_.id,
            rule_code=item.rule.spec.code,
            rule_name=item.rule.spec.name,
            category=item.rule.spec.category,
            status=item.outcome.status,
            severity=item.rule.spec.severity,
            records_evaluated=item.outcome.records_evaluated,
            records_affected=item.outcome.records_affected,
            unit=item.outcome.unit,
            amount_affected=item.outcome.amount_affected,
            vat_impact=item.outcome.vat_impact,
            conditional_vat=item.outcome.conditional_vat,
            metrics=dict(item.outcome.metrics),
            skipped_reason=item.outcome.skipped_reason,
            summary=item.outcome.summary,
            qualified_by=list(item.outcome.qualified_by),
            rested_on=[took.to_json() for took in item.outcome.rested_on],
        )
        session.add(record)
        await session.flush()
        result_ids[item.rule.spec.code] = record.id

        ids: list[uuid.UUID] = []
        for position, exception in enumerate(item.outcome.exceptions):
            behind = lines_behind.get(exception.row_id) if isinstance(exception.row_id, uuid.UUID) else None
            entry = RuleException(
                rule_result_id=record.id,
                position=position,
                dataset_id=exception.dataset_id if isinstance(exception.dataset_id, uuid.UUID) else None,
                **({behind: exception.row_id} if behind else {}),
                with_lines=[
                    {"column": lines_behind[other], "id": str(other)}
                    for other in exception.with_rows
                    if isinstance(other, uuid.UUID) and other in lines_behind
                ],
                reference=exception.reference[:160],
                computed=exception.computed,
                amount=exception.amount,
                vat_impact=exception.vat_impact,
            )
            session.add(entry)
            await session.flush()
            ids.append(entry.id)
        exception_ids[item.rule.spec.code] = ids

    # 2b - probes: the case's own questions, executed over the same pinned data
    await _run_probes(session, case_id, round_, ctx)

    # 3 - reconciliation bridges
    bridges = build_bridges(ctx)
    await persist_bridges(session, round_, bridges)

    # 4 - consolidate into flags: what the rules raised, then what only a
    # comparison saw (a material residual no rule measured), one per figure.
    consolidated = consolidate(executed)
    consolidated += consolidate_residuals(bridges, raised=consolidated, materiality=materiality)
    previous = await _previous_states(session, case_id, round_number)
    # Which flags evidence actually arrived for - a flag nobody was asked about
    # has not had "insufficient" evidence.
    flags_with_evidence = await _flags_with_received_evidence(session, case_id)

    states: list[tuple[ConsolidatedFlag, FlagState]] = []
    for flag_data in consolidated:
        definition = flag_data.definition
        flag = await session.scalar(
            select(AuditFlag).where(AuditFlag.case_id == case_id, AuditFlag.flag_code == definition.code)
        )
        if flag is None:
            flag = AuditFlag(
                case_id=case_id,
                flag_code=definition.code,
                discriminator="",
                title=definition.title,
                first_raised_round=round_number,
            )
            session.add(flag)
            await session.flush()
        # The title follows the definition rather than freezing at the round
        # that first raised the flag. The three fields below are written into a
        # fresh state every round, so a title left at whatever wording was
        # current when the flag was opened produces a new body under an old
        # heading - on the card, in the finding, and in the letter it becomes.
        flag.title = definition.title

        prior = previous.get(definition.code)
        transition = transition_for(prior, flag_data, definition.code in flags_with_evidence)
        explained = None
        if (
            transition is LifecycleTransition.PARTIALLY_RESOLVED
            and prior
            and prior.amount_affected is not None
        ):
            explained = quantise(
                (prior.amount_affected or Decimal(0)) - (flag_data.amount_affected or Decimal(0))
            )

        status = flag_data.status
        if transition is LifecycleTransition.EVIDENCE_INSUFFICIENT:
            status = FlagStatus.EVIDENCE_REQUIRED
        elif definition.strategies:
            status = FlagStatus.EVIDENCE_REQUIRED if prior is None else flag_data.status

        state = FlagState(
            flag_id=flag.id,
            round_id=round_.id,
            round_number=round_number,
            severity=flag_data.severity,
            status=status,
            transition=transition,
            evidence_status=flag_data.evidence_status,
            records_affected=flag_data.records_affected,
            amount_affected=flag_data.amount_affected,
            vat_impact=flag_data.vat_impact,
            conditional_vat=flag_data.conditional_vat,
            explained_amount=explained,
            observation=definition.observation,
            why_flagged=definition.why_flagged,
            recommended_step=definition.recommended_step,
            evidence_available=[
                *(f"{r.rule.spec.code}: {r.outcome.summary}" for r in flag_data.supporting),
                *flag_data.evidence,
            ],
            evidence_missing=list(definition.evidence_missing),
        )
        session.add(state)
        await session.flush()
        for supporting in flag_data.supporting:
            session.add(
                FlagRuleLink(flag_state_id=state.id, rule_result_id=result_ids[supporting.rule.spec.code])
            )
        states.append((flag_data, state))

        session.add(
            InvestigationEvent(
                case_id=case_id,
                round_number=round_number,
                event_type=EventType.FLAG_RAISED if prior is None else EventType.FLAG_UPDATED,
                title=f"{definition.title} - {transition.value.replace('_', ' ').lower()}",
                detail={
                    "flag_code": definition.code,
                    "severity": flag_data.severity.value,
                    "amount_affected": str(flag_data.amount_affected or ""),
                    "vat_impact": str(flag_data.vat_impact or ""),
                },
            )
        )

    # A flag that fired before and does not now has been resolved by the evidence.
    for code, prior in previous.items():
        if any(f.definition.code == code for f in consolidated):
            continue
        flag = await session.scalar(
            select(AuditFlag).where(AuditFlag.case_id == case_id, AuditFlag.flag_code == code)
        )
        if flag is None:
            continue
        session.add(
            FlagState(
                flag_id=flag.id,
                round_id=round_.id,
                round_number=round_number,
                severity=prior.severity,
                status=FlagStatus.RESOLVED,
                transition=LifecycleTransition.RESOLVED,
                evidence_status=EvidenceStatus.RECEIVED,
                records_affected=0,
                amount_affected=Decimal("0.00"),
                vat_impact=None,
                explained_amount=prior.amount_affected,
                observation=prior.observation,
                why_flagged=prior.why_flagged,
                recommended_step=(
                    "No further action: the evidence supplied explains the original observation."
                ),
                evidence_available=prior.evidence_available,
                evidence_missing=[],
            )
        )

    # 5 - evidence recommendations for what is still open
    recommendations = await _recommend_evidence(session, round_, states, exception_ids, result_ids)
    # 5b - and for what the return declares that nothing on the case can test
    recommendations += await _recommend_for_return(session, round_, ctx)
    if stage.planning:
        await _carry_plan_decisions(session, round_)

    # 6 - close the round
    counts = _summarise(executed, states)
    counts["recommendations"] = recommendations
    round_.summary = counts
    round_.status = RoundStatus.COMPLETED
    round_.finished_at = datetime.now(UTC)

    session.add(
        InvestigationEvent(
            case_id=case_id,
            round_number=round_number,
            event_type=EventType.ROUND_COMPLETED,
            title=f"Investigation {round_label(round_number)}",
            detail=counts,
        )
    )
    await session.flush()
    return round_


async def _replace_planning(session: AsyncSession, case_id: uuid.UUID) -> None:
    """Removes the planning run a new one replaces.

    Its results, flag states, bridges and proposals go with it - every table
    hanging off a round is deleted with the round - while what outlives a round
    stays: the issues themselves and the auditor's decisions on them, the
    questions opened, and any request already made from the old plan, which is
    still outstanding and which the new plan therefore does not ask for again.

    An auditor's decision on a proposal that never became a request is carried
    onto the same document in the new plan by :func:`_carry_plan_decisions`,
    and so is an ask the auditor added to the plan themselves, so planning
    again after the trial balance arrives does not undo the review. One already
    made into a request is not: the request is what carries it now.
    """
    old = await session.scalar(
        select(InvestigationRound).where(
            InvestigationRound.case_id == case_id, InvestigationRound.round_number == PLANNING_ROUND
        )
    )
    if old is None:
        return
    proposed = select(EvidenceRecommendation).where(EvidenceRecommendation.round_id == old.id)
    records = (await session.execute(proposed)).scalars().all()
    requested = set(
        (
            await session.execute(
                select(RequestItem.recommendation_id).where(
                    RequestItem.recommendation_id.in_([record.id for record in records])
                )
            )
        ).scalars()
    )
    flags = {
        state.id: state.flag_id
        for state in (await session.execute(select(FlagState).where(FlagState.round_id == old.id))).scalars()
    }
    session.info.setdefault("carried_plan", {})[case_id] = {
        "decisions": {
            record.document_kind: {
                "status": record.status,
                "priority": record.priority,
                "scope_note": record.scope_note,
                "auditor_comment": record.auditor_comment,
                "edits": list(record.edits or []),
                "proves": record.proves,
            }
            for record in records
            if record.origin is not RecommendationOrigin.AUDITOR
            and record.status is not RecommendationStatus.PROPOSED
            and record.id not in requested
        },
        "added": [
            {
                "flag_id": flags.get(record.flag_state_id),
                "fields": {
                    column: getattr(record, column)
                    for column in (
                        "document_kind",
                        "proves",
                        "rationale",
                        "expected_resolution",
                        "evidence_held",
                        "scope",
                        "scope_note",
                        "edits",
                        "population_count",
                        "population_value",
                        "sample_count",
                        "sample_value",
                        "sampling_method",
                        "sampling_criteria",
                        "priority",
                        "status",
                        "origin",
                        "auditor_comment",
                    )
                },
                "samples": [
                    {
                        "register_row_id": sample.register_row_id,
                        "reference": sample.reference,
                        "amount": sample.amount,
                        "vat_amount": sample.vat_amount,
                        "selection_reason": sample.selection_reason,
                        "rank": sample.rank,
                    }
                    for sample in record.samples
                ],
            }
            for record in records
            if record.origin is RecommendationOrigin.AUDITOR and record.id not in requested
        ],
    }
    await session.delete(old)
    await session.flush()


async def _carry_plan_decisions(session: AsyncSession, round_: InvestigationRound) -> None:
    """The auditor's work on the last plan, onto this one.

    A decision - approved, edited or rejected - goes onto the proposal for the
    same document, where the new plan still makes one. A proposal the new plan
    no longer makes is not revived: the documents changed, and the plan that
    would have asked for it no longer does. An ask the auditor added is theirs
    rather than the plan's, so it is added again as it was, against the same
    issue where the new run raised it.
    """
    carried = session.info.get("carried_plan", {}).pop(round_.case_id, None)
    if not carried:
        return
    decisions = carried["decisions"]
    proposals = select(EvidenceRecommendation).where(EvidenceRecommendation.round_id == round_.id)
    for record in (await session.execute(proposals)).scalars():
        decision = decisions.get(record.document_kind)
        if decision is None or record.status is not RecommendationStatus.PROPOSED:
            continue
        record.status = decision["status"]
        record.priority = decision["priority"]
        record.scope_note = decision["scope_note"]
        record.auditor_comment = decision["auditor_comment"]
        record.edits = decision["edits"]
        if decision["status"] is RecommendationStatus.EDITED:
            record.proves = decision["proves"]

    raised = select(FlagState).where(FlagState.round_id == round_.id)
    states = {state.flag_id: state.id for state in (await session.execute(raised)).scalars()}
    for added in carried["added"]:
        record = EvidenceRecommendation(
            round_id=round_.id,
            flag_state_id=states.get(added["flag_id"]) if added["flag_id"] else None,
            **added["fields"],
        )
        session.add(record)
        await session.flush()
        for sample in added["samples"]:
            session.add(RecommendationSample(recommendation_id=record.id, **sample))
    await session.flush()


async def _run_probes(session: AsyncSession, case_id: uuid.UUID, round_: InvestigationRound, ctx) -> None:
    """Executes every probe accepted on this case, over the round's own data.

    A probe is a question asked of this case rather than a rule in the
    catalogue, so it lives on the case and is executed from its stored spec -
    never from the Python object that first described it. That is what makes
    the number reproducible after whatever proposed the question has moved on.
    """
    await _ensure_catalogue_probes(session, case_id)
    # And the rules an auditor wrote and published. Materialised the same way
    # and for the same reason - written once per case, so the case keeps the
    # question as it was asked - which is also what makes a published rule's
    # version hold: the key carries it, so a case already running v1 is not
    # moved onto v2 by somebody revising the rule.
    await authored_rules.materialise(session, case_id)
    accepted = (
        (
            await session.execute(
                select(CaseProbe)
                .where(CaseProbe.case_id == case_id, CaseProbe.status == ProbeState.ACCEPTED)
                .order_by(CaseProbe.created_at, CaseProbe.key)
            )
        )
        .scalars()
        .all()
    )

    for record in accepted:
        # A step whose input is a decision somebody has still to make. Not run,
        # and the reason names the decision - because a measure over accounts
        # nobody has classified reads zero accounts and reports a clean zero,
        # which is the false pass the whole engine refuses. The next round runs
        # it, which is also how such a rule resumes with nobody re-publishing.
        if record.waits_for:
            open_, why = await authored_rules.gate_is_open(session, case_id, record.waits_for)
            if not open_:
                session.add(
                    ProbeResult(
                        round_id=round_.id,
                        probe_id=record.id,
                        status=ProbeOutcome.NOT_RUN,
                        summary="Waiting on a decision this measure reads.",
                        skipped_reason=why,
                    )
                )
                continue

        try:
            probe = Probe.from_json(record.spec)
        except SpecError as error:
            # A spec that cannot be executed exactly as written is not run at
            # all: a probe that quietly means something else is worse than none.
            session.add(
                ProbeResult(
                    round_id=round_.id,
                    probe_id=record.id,
                    status=ProbeOutcome.NOT_RUN,
                    summary="The stored question could not be read back.",
                    skipped_reason=str(error),
                )
            )
            continue

        outcome = run_probe(probe, ctx)
        # A published rule that measured outside its threshold, where what
        # would settle it is not on the case, asks for it. Only for the rules
        # an auditor published: a catalogue probe's evidence is the flag
        # layer's business, and asking twice for one gap is how a letter comes
        # to repeat itself.
        if record.origin is ProbeOrigin.AUDITOR:
            await authored_rules.ask_for_what_would_settle_it(
                session,
                case_id,
                probe=probe,
                # Converted rather than compared: the runner has its own status
                # enum and the stored one is built from it the same way two
                # lines below. `is` across two enums is quietly always False.
                flagged=ProbeOutcome(outcome.status.value) is ProbeOutcome.FLAGGED,
                measured=outcome.measured,
                round_number=round_.round_number,
            )
        session.add(
            ProbeResult(
                round_id=round_.id,
                probe_id=record.id,
                status=ProbeOutcome(outcome.status.value),
                measured=outcome.measured,
                amount_matched=outcome.amount_matched,
                rows_matched=outcome.rows_matched,
                rows_evaluated=outcome.rows_evaluated,
                summary=outcome.summary,
                skipped_reason=outcome.skipped_reason,
                metrics=dict(outcome.metrics),
                detail=[
                    {
                        "reference": row.reference,
                        "values": row.values,
                        "amount": str(row.amount) if row.amount is not None else None,
                    }
                    for row in outcome.detail
                ],
            )
        )
    await session.flush()


async def _ensure_catalogue_probes(session: AsyncSession, case_id: uuid.UUID) -> None:
    """Puts the shipped probes on a case that has not seen them yet.

    Written once per case rather than read from code at run time, so a case
    keeps the question exactly as it was asked even if the catalogue moves on.
    Anything the auditor has dismissed stays dismissed.
    """
    held = set((await session.execute(select(CaseProbe.key).where(CaseProbe.case_id == case_id))).scalars())
    for probe in catalogue():
        if probe.key in held:
            continue
        session.add(
            CaseProbe(
                case_id=case_id,
                key=probe.key,
                title=probe.title,
                question=probe.question,
                rationale=probe.rationale,
                dataset_kind=probe.dataset,
                spec=probe.to_json(),
                origin=ProbeOrigin.CATALOGUE,
                status=ProbeState.ACCEPTED,
            )
        )
    await session.flush()


def _summarise(executed: list[ExecutedRule], states) -> dict:
    statuses = [item.outcome.status for item in executed]
    open_flags = [
        s
        for _, s in states
        if s.status in (FlagStatus.OPEN, FlagStatus.EVIDENCE_REQUIRED, FlagStatus.UNDER_REVIEW)
    ]
    impact = quantise(sum((s.vat_impact or Decimal(0) for _, s in states), start=Decimal(0)))
    return {
        "rules_executed": len([s for s in statuses if s is not RuleStatus.NOT_RUN]),
        # A tolerance pass is a pass for counting purposes; the distinction is
        # carried on the rule's own result, where an auditor can act on it.
        "rules_passed": sum(statuses.count(status) for status in CLEAN_STATUSES),
        "rules_warning": statuses.count(RuleStatus.WARNING),
        "rules_exception": statuses.count(RuleStatus.EXCEPTION),
        "rules_not_run": statuses.count(RuleStatus.NOT_RUN),
        "flags_total": len(states),
        "flags_open": len(open_flags),
        "flags_resolved": len([s for _, s in states if s.status is FlagStatus.RESOLVED]),
        "vat_impact_under_review": str(impact),
    }


async def _recommend_evidence(session, round_, states, exception_ids, result_ids) -> int:
    """Turns each open issue's strategies into the smallest plan that would settle them.

    Two passes, and the split matters. The first builds a candidate per issue
    per strategy with a real population and a real sample - deterministic work
    the engine must do, because a sample nobody can reproduce is a sample nobody
    can defend. The second asks what the plan should be: what the case already
    holds and therefore need not be asked for again, and which candidates are
    one request to a taxpayer rather than several.

    Without the second pass a letter arrives asking for everything that could
    conceivably help, including documents already sitting in the case, which is
    how a taxpayer learns their responses are not being read.
    """
    candidates, workings = await _candidates(session, round_, states, exception_ids)
    built = await plan(session, round_.case_id, candidates)

    created = 0
    for request in built.requests:
        work = workings.get(request.document_kind, [])
        sample = [item for _, items in work for item in items][: max(len(work), 1) * 12]
        population_value = request.population_value

        record = EvidenceRecommendation(
            round_id=round_.id,
            # The issue that raised it first, kept because the column is not
            # nullable and every request still has an origin. Every issue it
            # serves is on the link table below.
            flag_state_id=next(iter(request.issues)),
            document_kind=request.document_kind,
            proves=request.proves,
            expected_resolution=request.expected_resolution,
            evidence_held=request.evidence_held,
            scope=request.scope,
            rationale=(
                request.withheld
                or f"Raised by {'; '.join(request.issue_titles)}. "
                f"{request.population_count} affected transaction(s) identified."
            ),
            population_count=request.population_count,
            population_value=population_value or None,
            sample_count=len(sample),
            sample_value=quantise(
                sum((abs(item.exception.amount or Decimal(0)) for item in sample), start=Decimal(0))
            )
            or None,
            sampling_method=request.sampling_method,
            sampling_criteria=list(request.sampling_criteria),
            priority=request.priority,
            # A request the plan withheld is put to the auditor as rejected with
            # its reason rather than hidden: "we did not ask because we already
            # have it" is a decision they may disagree with.
            status=(RecommendationStatus.REJECTED if request.withheld else RecommendationStatus.PROPOSED),
            origin=RecommendationOrigin.SYSTEM,
        )
        session.add(record)
        await session.flush()

        for state_id, covers in request.issues.items():
            session.add(
                RecommendationIssue(recommendation_id=record.id, flag_state_id=state_id, covers=covers)
            )

        for item in sample:
            session.add(
                RecommendationSample(
                    recommendation_id=record.id,
                    register_row_id=item.exception.register_row_id,
                    reference=item.exception.reference,
                    amount=item.exception.amount,
                    vat_amount=item.exception.vat_impact,
                    selection_reason=item.reason,
                    rank=item.rank,
                )
            )

        if not request.withheld:
            created += 1
            session.add(
                InvestigationEvent(
                    case_id=round_.case_id,
                    round_number=round_.round_number,
                    event_type=EventType.EVIDENCE_RECOMMENDED,
                    title=f"Recommended: {request.label()}",
                    detail={
                        "issues": len(request.issues),
                        "population": request.population_count,
                        "sample": len(sample),
                        "priority": request.priority,
                    },
                )
            )

    for note in built.notes:
        session.add(
            InvestigationEvent(
                case_id=round_.case_id,
                round_number=round_.round_number,
                event_type=EventType.EVIDENCE_RECOMMENDED,
                title="Evidence plan",
                detail={"note": note},
            )
        )
    return created


async def _recommend_for_return(session: AsyncSession, round_: InvestigationRound, ctx: RuleContext) -> int:
    """The evidence the return's own populations need, where the case cannot test them yet.

    Every round, whatever else the case holds: a case with every register and
    no export declarations still declares exports nothing can test. A document
    the issues already asked for in this round is one request, so the
    population is added to it rather than asked for twice; a document the case
    holds or is waiting on is not asked for at all. The assessment is kept on
    the round, so the screen shows what this round saw.
    """
    from . import return_evidence

    vat_return = ctx.vat_return()
    if vat_return is None:
        round_.evidence_assessment = {}
        return 0
    assessment = return_evidence.assess(
        vat_return, when=ctx.period_to or ctx.period_from, policy=ctx.materiality
    )
    available = await return_evidence.availability(session, round_.case_id)
    round_.evidence_assessment = return_evidence.as_json(assessment, available)

    existing = {
        record.document_kind: record
        for record in (
            await session.execute(
                select(EvidenceRecommendation).where(EvidenceRecommendation.round_id == round_.id)
            )
        ).scalars()
    }
    period = {
        "from": ctx.period_from.isoformat() if ctx.period_from else None,
        "to": ctx.period_to.isoformat() if ctx.period_to else None,
    }
    created = 0
    for entry in return_evidence.plan(assessment, available):
        populations = entry.scope_populations()
        tested = ", ".join(population.name for population in entry.populations)
        record = existing.get(entry.document)
        if record is not None:
            # The issues already asked for this document. One request serves both.
            record.scope = {**(record.scope or {}), "populations": populations}
            record.priority = return_evidence.higher(record.priority, entry.priority)
            record.expected_resolution = (
                f"{record.expected_resolution} Also lets {tested} be tested against the return."
            ).strip()
            continue
        session.add(
            EvidenceRecommendation(
                round_id=round_.id,
                flag_state_id=None,
                document_kind=entry.document,
                proves=entry.proves,
                expected_resolution=f"Lets {tested} be tested against the return.",
                rationale=entry.rationale,
                scope={"populations": populations, "period": period},
                population_count=0,
                population_value=None,
                sample_count=0,
                sampling_method="FULL_POPULATION",
                sampling_criteria=["PERIOD"],
                priority=entry.priority,
                status=RecommendationStatus.PROPOSED,
                origin=RecommendationOrigin.SYSTEM,
            )
        )
        created += 1
        session.add(
            InvestigationEvent(
                case_id=round_.case_id,
                round_number=round_.round_number,
                event_type=EventType.EVIDENCE_RECOMMENDED,
                title=f"Recommended: {entry.label()}",
                detail={"populations": [population.key for population in entry.populations]},
            )
        )
    await session.flush()
    return created


async def _candidates(session, round_, states, exception_ids):
    """One candidate per open issue per strategy, with its population and sample.

    Deterministic throughout: which transactions, how many, worth how much, and
    which of them the sampling method picked. Nothing here is a judgement, which
    is why none of it is asked of a model.
    """
    candidates: list[Candidate] = []
    workings: dict[DocumentKind, list] = {}

    for flag_data, state in states:
        if state.status in (FlagStatus.RESOLVED, FlagStatus.NOT_APPLICABLE):
            continue
        for strategy in flag_data.definition.strategies:
            source_rules = strategy.population_rules or tuple(r.rule.spec.code for r in flag_data.supporting)
            population: list[RuleException] = []
            for code in source_rules:
                for exception_id in exception_ids.get(code, []):
                    entry = await session.get(RuleException, exception_id)
                    if entry is not None:
                        population.append(entry)

            population_value = quantise(
                sum((abs(e.amount or Decimal(0)) for e in population), start=Decimal(0))
            )
            sample = select_sample(population, strategy.sampling.criteria, strategy.sampling.max_items)

            candidates.append(
                Candidate(
                    flag_state_id=state.id,
                    issue_title=flag_data.definition.title,
                    document_kind=strategy.document_kind,
                    proves=strategy.proves,
                    # The title is quoted rather than folded into the sentence.
                    # Lowercasing it to read mid-sentence also lowercased the
                    # proper nouns inside it, and "vat return" is not a thing
                    # anyone would sign their name under.
                    expected_resolution=(
                        f'Settles "{flag_data.definition.title}" for the transactions it '
                        f"covers, or shows the treatment was right."
                    ),
                    priority=strategy.priority,
                    population_count=len(population),
                    population_value=population_value or None,
                    references=tuple(item.exception.reference for item in sample),
                    counterparties=await _counterparties(session, sample),
                    sampling_method=strategy.sampling.method,
                    sampling_criteria=tuple(strategy.sampling.criteria),
                )
            )
            workings.setdefault(strategy.document_kind, []).append((state.id, sample))
    return candidates, workings


async def _counterparties(session, sample) -> tuple[str, ...]:
    """The names behind the sampled transactions, where the register carries them.

    A request naming the supplier is one the taxpayer can act on; a list of
    internal references is one they have to decode first. Empty where the
    register carries no counterparty - a real state of a real file, and not a
    reason to guess at one from the description.
    """
    names: list[str] = []
    for item in sample:
        row_id = item.exception.register_row_id
        if row_id is None:
            continue
        row = await session.get(RegisterRow, row_id)
        name = (row.counterparty_name or "").strip() if row is not None else ""
        if name:
            names.append(name)
    return tuple(dict.fromkeys(names))
