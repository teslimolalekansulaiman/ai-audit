"""Read and write operations behind the investigation workspace."""

import asyncio
import re
import uuid
from collections.abc import Sequence
from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import and_, delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import flag_modified

from ..ai.agents import hypothesis_reading
from ..ai.regulation import RegulationSource, is_configured, null_source
from ..domain.documents import (
    ATTACHABLE_KINDS,
    CORE_PACK,
    DOCUMENT_KIND_LABELS,
    PINNED_SLOTS,
    DocumentKind,
    DocumentPack,
    EvidenceSufficiency,
    ValidationStatus,
)
from ..domain.legal_basis import reference_for
from ..domain.money import MaterialityPolicy, quantise
from ..domain.spreadsheet import SpreadsheetError, checksum, inspect_workbook
from ..ingest.mapper import Mapping
from ..llm.config import get_llm_settings
from ..models import AuditCase, CaseDocument, Taxpayer
from ..rules import recon_bridges  # noqa: F401 - registers the builders this screen asks after
from ..rules.coverage import DocumentCoverage
from ..rules.profile import qualifies_for
from ..rules.recon_catalogue import CATALOGUE, Blocker, spec_for
from ..rules.recon_runner import builder_for, missing_documents, unmet
from ..rules.recon_runner import run as run_reconciliations
from ..rules.registry import RuleContext, get_rule
from ..rules.rulebook import Phase, Rulebook, fault_of, rulebook
from ..rules.transactions import Comparison
from ..rules.triangle import Triangle, in_a_sentence, triangle
from . import (
    basis_service,
    citing,
    clocks,
    completeness,
    deductibility_service,
    matching,
    next_action,
    pending_round,
    progress,
    readings,
    reassessment,
    receipts_service,
    stages,
    superseding,
)
from . import correspondence as corr
from . import exception_log as exception_log_service
from . import schemas as S
from .attribution import attribute
from .consolidation import ConsolidatedIssue, consolidate
from .enums import (
    CHASING_KINDS,
    CLEAN_STATUSES,
    RECONCILIATION_SIDES,
    REQUEST_KINDS,
    AskKind,
    AuditorDecision,
    CorrespondenceOrigin,
    CorrespondenceStatus,
    CorrespondenceType,
    DatasetKind,
    EventType,
    FindingOrigin,
    FindingStatus,
    FlagStatus,
    RecommendationOrigin,
    RecommendationStatus,
    ReconciliationKind,
    ReconciliationSide,
    ReconciliationStatus,
    RequestItemStatus,
    RequestStatus,
    ResponseState,
    RuleCategory,
    RuleStatus,
)
from .exception_lines import exceptions_out
from .flags import DEFINITIONS_BY_CODE, FLAG_DEFINITIONS
from .ingestion import DOCUMENT_TO_DATASET
from .models import (
    AuditFlag,
    CaseProbe,
    Correspondence,
    CorrespondenceAttachment,
    CustomsDeclarationLine,
    Dataset,
    EvidenceRecommendation,
    EvidenceSubmission,
    Finding,
    FindingAttachment,
    FlagDecision,
    FlagNarrative,
    FlagState,
    InvestigationEvent,
    InvestigationOutcome,
    InvestigationRound,
    LedgerAccount,
    PackSheet,
    ProbeResult,
    RecommendationIssue,
    RecommendationSample,
    Reconciliation,
    RegulatoryCitation,
    RequestItem,
    RoundInput,
    RuleException,
    RuleResult,
    TaxpayerRequest,
    VatReturnBox,
)
from .orchestrator import build_rule_context, datasets_read_by, ran_on_proposals, reads_what_is_current
from .recon_labels import BRIDGE_LABELS as _BRIDGE_LABELS
from .recon_labels import SIDE_LABELS as _SIDE_LABELS
from .shapes import DrawnSplit, Stored, measured_elsewhere, shapes_for, splits_for
from .sla import AUDIENCE_LABELS, Ladder, Tone

#: The document behind each parsed dataset, for reporting what is missing.
_DATASET_DOCUMENTS = {dataset: kind for kind, dataset in DOCUMENT_TO_DATASET.items()}

#: Which dataset each attachable kind produces, for the pack view.
_SLOT_DATASETS = {kind: dataset for kind, dataset in DOCUMENT_TO_DATASET.items() if kind in ATTACHABLE_KINDS}


async def _current_dataset(session: AsyncSession, case_id: uuid.UUID, kind: DatasetKind) -> Dataset | None:
    return await session.scalar(
        select(Dataset).where(Dataset.case_id == case_id, Dataset.kind == kind, Dataset.is_current.is_(True))
    )


async def resolve_round(
    session: AsyncSession, case_id: uuid.UUID, round_number: int | None
) -> InvestigationRound | None:
    query = select(InvestigationRound).where(InvestigationRound.case_id == case_id)
    if round_number is not None:
        query = query.where(InvestigationRound.round_number == round_number)
    return await session.scalar(query.order_by(InvestigationRound.round_number.desc()).limit(1))


# ------------------------------------------------------------ tab 1: data
#: The boxes a return is summarised by, in form order.
#:
#: The two totals, then the computation that follows from them. These are the
#: lines an auditor reads a return for - what was declared, and what it came to
#: - and the ones a reconciliation is checked against. The detail boxes remain
#: stored; this is the front of the return, not all of it.
_RETURN_HEADLINE_BOXES: tuple[str, ...] = (
    "total_sales",
    "total_purchases",
    "total_vat_due",
    "previous_period_corrections",
    "credit_carried_forward",
    "net_vat_due",
)


async def summary(session: AsyncSession, case_id: uuid.UUID) -> S.InvestigationSummary:
    """The pack as it stands: every worksheet attached, grouped by what it is.

    The three core kinds always appear, because their absence is what the
    readiness message has to explain. Everything else appears only once
    something has been assigned to it, so the tab reflects this case rather
    than a fixed list of slots.
    """
    sheets = (
        (
            await session.execute(
                select(PackSheet, CaseDocument)
                .join(CaseDocument, CaseDocument.id == PackSheet.document_id)
                .where(PackSheet.case_id == case_id, CaseDocument.superseded_by.is_(None))
                .order_by(CaseDocument.uploaded_at, CaseDocument.filename, PackSheet.position)
            )
        )
        .tuples()
        .all()
    )

    earlier, replaced = await _earlier_versions(session, case_id)
    grouped: dict[DocumentKind, list[tuple[PackSheet, CaseDocument]]] = {}
    unassigned: list[S.PackSheetOut] = []
    # Sheets nobody has decided about yet - unnamed, or named by the engine and
    # not yet accepted. This is the same set the round endpoint refuses on, and
    # it has to be, or the button offers something the API will reject.
    awaiting = 0
    for sheet, document in sheets:
        if sheet.confirmed_at is None:
            awaiting += 1
        if sheet.document_kind is None or not sheet.included:
            unassigned.append(_sheet_out(sheet, document, replaces=replaced.get(document.id, [])))
            continue
        grouped.setdefault(sheet.document_kind, []).append((sheet, document))

    ordered = [*PINNED_SLOTS, *(k for k in ATTACHABLE_KINDS if k not in PINNED_SLOTS and k in grouped)]
    slots: list[S.PackSlot] = []
    available: list[str] = []

    for kind in ordered:
        held = grouped.get(kind, [])
        analysed = kind in _SLOT_DATASETS
        if not held:
            slots.append(
                S.PackSlot(
                    document_kind=kind,
                    label=DOCUMENT_KIND_LABELS[kind],
                    status=ValidationStatus.NOT_UPLOADED,
                    core=kind in CORE_PACK,
                    pinned=kind in PINNED_SLOTS,
                    analysed=analysed,
                )
            )
            continue

        available.append(kind.value)
        dataset = await _current_dataset(session, case_id, _SLOT_DATASETS[kind]) if analysed else None
        parsed_rows = {
            (source.get("document_id"), source.get("sheet_name")): source.get("rows")
            for source in (dataset.sources or [] if dataset else [])
        }
        apart = {
            (source.get("document_id"), source.get("sheet_name")): (
                list(source.get("treatments_apart") or []),
                int(source.get("treatments_apart_more") or 0),
            )
            for source in (dataset.sources or [] if dataset else [])
            if source.get("treatments_apart")
        }
        mappings = [
            {"field": m.field, "source_header": m.source_header, "confidence": float(m.confidence)}
            for m in (dataset.mappings if dataset else [])
        ]
        return_boxes: list[S.ReturnBoxOut] = []
        if kind is DocumentKind.VAT_RETURN and dataset is not None:
            rows = (
                (
                    await session.execute(
                        select(VatReturnBox).where(
                            VatReturnBox.dataset_id == dataset.id,
                            VatReturnBox.box_key.in_(_RETURN_HEADLINE_BOXES),
                        )
                    )
                )
                .scalars()
                .all()
            )
            by_key = {row.box_key: row for row in rows}
            # Ordered by the form, not by whatever the query returned.
            return_boxes = [
                S.ReturnBoxOut(
                    code=by_key[key].box_code,
                    label=by_key[key].label,
                    amount=by_key[key].amount,
                    vat=by_key[key].vat,
                )
                for key in _RETURN_HEADLINE_BOXES
                if key in by_key
            ]
        ledger_tiers = (
            await _ledger_tiers(session, dataset.id)
            if kind is DocumentKind.TRIAL_BALANCE and dataset is not None
            else []
        )
        expected_vat, value_derived = (
            await _declared(session, dataset.id)
            if kind is DocumentKind.CUSTOMS_IMPORT and dataset is not None
            else (None, False)
        )
        skipped = list(dataset.skipped_rows or []) if dataset else []
        headings = sum(1 for entry in skipped if isinstance(entry, dict) and entry.get("kind") == "heading")
        # The slot is as healthy as its unhealthiest sheet.
        statuses = [document.validation_status for _, document in held]
        status = (
            ValidationStatus.ERROR
            if ValidationStatus.ERROR in statuses
            else ValidationStatus.PROCESSING
            if ValidationStatus.PROCESSING in statuses
            else statuses[0]
        )
        first_sheet, first_document = held[0]

        slots.append(
            S.PackSlot(
                document_kind=kind,
                label=DOCUMENT_KIND_LABELS[kind],
                status=status,
                core=kind in CORE_PACK,
                pinned=kind in PINNED_SLOTS,
                analysed=analysed,
                sheets=[
                    _sheet_out(
                        sheet,
                        document,
                        parsed_rows.get((str(document.id), sheet.sheet_name)),
                        apart.get((str(document.id), sheet.sheet_name)),
                        replaces=replaced.get(document.id, []),
                    )
                    for sheet, document in held
                ],
                document_id=first_document.id,
                dataset_id=dataset.id if dataset else None,
                filename=first_document.filename,
                uploaded_at=first_document.uploaded_at,
                period_from=dataset.period_from if dataset else None,
                period_to=dataset.period_to if dataset else None,
                parse_status=dataset.parse_status if dataset else None,
                parse_error=dataset.parse_error if dataset else None,
                invoice_count=dataset.row_count if dataset and kind is not DocumentKind.VAT_RETURN else None,
                total_amount=dataset.total_amount if dataset else None,
                total_vat=dataset.total_vat if dataset else None,
                total_gross=dataset.total_gross if dataset else None,
                missing_fields=list(dataset.missing_fields or []) if dataset else [],
                unmapped_columns=list(dataset.unmapped_columns or []) if dataset else [],
                skipped_rows=len(skipped) - headings,
                heading_rows=headings,
                ledger_tiers=ledger_tiers,
                expected_vat=expected_vat,
                value_derived=value_derived,
                mapping_confidence=mappings,
                return_boxes=return_boxes,
            )
        )
        del first_sheet

    evidence = await _additional_evidence(session, case_id)
    rounds = [
        S.RoundSummary.model_validate(r, from_attributes=True)
        for r in (
            await session.execute(
                select(InvestigationRound)
                .where(InvestigationRound.case_id == case_id)
                .order_by(InvestigationRound.round_number)
            )
        ).scalars()
    ]

    return S.InvestigationSummary(
        pack=slots,
        unassigned=unassigned,
        earlier_versions=earlier,
        kind_options=[
            S.DocumentKindOption(
                value=kind,
                label=DOCUMENT_KIND_LABELS[kind],
                core=kind in CORE_PACK,
                analysed=kind in _SLOT_DATASETS,
            )
            for kind in ATTACHABLE_KINDS
        ],
        additional_evidence=evidence,
        rounds=rounds,
        latest_round=rounds[-1].round_number if rounds else None,
        readiness=_readiness(available, bool(evidence), len(unassigned), awaiting),
        # Counted here rather than on the panels alone. Model-free by
        # construction, so drawing them on every summary costs queries and
        # never a model call.
        #
        # ``readings`` is the whole of what the Readings section is waiting on
        # and the two named queues are inside it. It is counted through the
        # readings module, which is where the screen's own counts come from, so
        # the number on the chip and the numbers under it cannot disagree.
        pending_decisions=S.PendingDecisions(
            purchase_descriptions=await deductibility_service.pending(session, case_id),
            bank_deposits=await receipts_service.pending(session, case_id),
            readings=await readings.outstanding(session, case_id),
        ),
        # The last round from the list already loaded, rather than a second
        # query for the same row: it carries the id and the start time, which
        # is the whole of what the preview reads off it.
        pending_round=_pending_round_out(
            await pending_round.preview(session, case_id, rounds[-1] if rounds else None)
        ),
        next_run=_next_run_out(await stages.next_run(session, case_id)),
    )


def _next_run_out(found: stages.NextRun) -> S.NextRunOut:
    return S.NextRunOut(
        round_number=found.round_number,
        planning=found.planning,
        label=found.label,
        reason=found.reason,
        refused=found.refused,
        rounds_left=found.rounds_left,
    )


def _pending_round_out(found: pending_round.Pending) -> S.PendingRound:
    """The preview as the screens read it, truncated and saying that it was.

    A list cut for length that does not say so reads as the whole list, which
    on this banner would be an auditor concluding four checks move when nine
    do.
    """
    shown = found.changes[: pending_round.SHOWN]
    return S.PendingRound(
        readings_since=found.readings_since,
        previewed=found.previewed,
        changes=[
            S.RoundChangeOut(
                rule_code=change.rule_code,
                rule_name=change.rule_name,
                was_status=change.was_status,
                was_records=change.was_records,
                was_vat_impact=change.was_vat_impact,
                status=change.status,
                records=change.records,
                vat_impact=change.vat_impact,
            )
            for change in shown
        ],
        more=len(found.changes) - len(shown),
    )


#: A trial balance's pairs of columns, as the card names them.
_TIERS = (
    ("opening", "Opening balance", "opening_debit", "opening_credit"),
    ("movement", "Movement in the period", "period_debit", "period_credit"),
    ("closing", "Closing balance", "closing_debit", "closing_credit"),
)


async def _ledger_tiers(session: AsyncSession, dataset_id: uuid.UUID) -> list[S.LedgerTierOut]:
    """Each pair of columns the trial balance carries, summed over its accounts.

    A pair is shown where any account states either side of it. The card used
    to show one debit and one credit total - the closing pair where there was
    one, the movement otherwise - without saying which, so a balance read off
    three pairs of columns came with nothing saying which pair it was.
    """
    columns = []
    for _, _, debit, credit in _TIERS:
        for name in (debit, credit):
            column = getattr(LedgerAccount, name)
            columns += [func.count(column), func.coalesce(func.sum(column), 0)]
    row = (await session.execute(select(*columns).where(LedgerAccount.dataset_id == dataset_id))).one()
    tiers = []
    for index, (tier, label, _, _) in enumerate(_TIERS):
        stated_debit, debit, stated_credit, credit = row[index * 4 : index * 4 + 4]
        if stated_debit or stated_credit:
            tiers.append(
                S.LedgerTierOut(tier=tier, label=label, debit=quantise(debit), credit=quantise(credit))
            )
    return tiers


async def _declared(session: AsyncSession, dataset_id: uuid.UUID) -> tuple[Decimal | None, bool]:
    """What import declarations say the authority expected, and whether any value was derived.

    None where no declaration states an expected figure: an extract without the
    column says nothing about it, which is not the same as expecting nothing.
    """
    stated, expected, derived = (
        await session.execute(
            select(
                func.count(CustomsDeclarationLine.expected_vat),
                func.coalesce(func.sum(CustomsDeclarationLine.expected_vat), 0),
                func.count().filter(CustomsDeclarationLine.value_derived.is_(True)),
            ).where(CustomsDeclarationLine.dataset_id == dataset_id)
        )
    ).one()
    return (quantise(expected) if stated else None), bool(derived)


def _sheet_out(
    sheet: PackSheet,
    document: CaseDocument,
    parsed_rows: int | None = None,
    apart: tuple[list[str], int] | None = None,
    *,
    replaces: list[str] | None = None,
) -> S.PackSheetOut:
    shown, more = apart or ([], 0)
    return S.PackSheetOut(
        id=sheet.id,
        document_id=document.id,
        filename=document.filename,
        sheet_name=sheet.sheet_name,
        uploaded_at=document.uploaded_at,
        data_rows=sheet.data_rows,
        parsed_rows=parsed_rows,
        document_kind=sheet.document_kind,
        kind_label=DOCUMENT_KIND_LABELS.get(sheet.document_kind) if sheet.document_kind else None,
        detected_kind=sheet.detected_kind,
        detected_label=DOCUMENT_KIND_LABELS.get(sheet.detected_kind) if sheet.detected_kind else None,
        detection_confidence=float(sheet.detection_confidence)
        if sheet.detection_confidence is not None
        else None,
        detection_reason=sheet.detection_reason,
        alternatives=list(sheet.alternatives or []),
        assigned_by=sheet.assigned_by.value,
        included=sheet.included,
        analysed=sheet.document_kind in _SLOT_DATASETS if sheet.document_kind else False,
        confirmed=sheet.confirmed_at is not None,
        confirmed_by=sheet.confirmed_by,
        consistency=dict(sheet.consistency or {}),
        override_reason=sheet.override_reason,
        treatments_apart=shown,
        treatments_apart_more=more,
        columns_open=_columns_open(sheet),
        reading=dict(sheet.reading or {}),
        replaces=list(replaces or []),
    )


async def _earlier_versions(
    session: AsyncSession, case_id: uuid.UUID
) -> tuple[list[S.EarlierVersion], dict[uuid.UUID, list[str]]]:
    """Files out of current data and kept for the rounds that read them.

    With, for each file that took another's place, the names of those it
    replaced - so the card it sits on can say so, and an auditor looking for
    the file round 1 read is told where it went.
    """
    retired = (
        await session.execute(
            select(
                CaseDocument.id, CaseDocument.filename, CaseDocument.uploaded_at, CaseDocument.superseded_by
            )
            .where(
                CaseDocument.case_id == case_id,
                CaseDocument.superseded_by.is_not(None),
                CaseDocument.pack != DocumentPack.OUTBOUND,
            )
            .order_by(CaseDocument.uploaded_at.desc(), CaseDocument.filename)
        )
    ).all()
    if not retired:
        return [], {}
    names = {
        document_id: filename
        for document_id, filename in (
            await session.execute(
                select(CaseDocument.id, CaseDocument.filename).where(
                    CaseDocument.id.in_({row.superseded_by for row in retired})
                )
            )
        ).all()
    }

    kinds: dict[uuid.UUID, set[DocumentKind]] = {}
    for document_id, kind in (
        await session.execute(
            select(PackSheet.document_id, PackSheet.document_kind).where(
                PackSheet.document_id.in_([row.id for row in retired])
            )
        )
    ).all():
        if kind is not None:
            kinds.setdefault(document_id, set()).add(kind)

    earlier: list[S.EarlierVersion] = []
    replaced: dict[uuid.UUID, list[str]] = {}
    for row in retired:
        withdrawn = row.superseded_by == row.id
        if not withdrawn:
            replaced.setdefault(row.superseded_by, []).append(row.filename)
        earlier.append(
            S.EarlierVersion(
                document_id=row.id,
                filename=row.filename,
                uploaded_at=row.uploaded_at,
                replaced_by="" if withdrawn else names.get(row.superseded_by, ""),
                read_as=sorted(DOCUMENT_KIND_LABELS[kind] for kind in kinds.get(row.id, ())),
                read_by_rounds=list(await superseding.rounds_that_read(session, row.id)),
            )
        )
    return earlier, replaced


def _columns_open(sheet: PackSheet) -> bool:
    """Whether the sheet's mapping has a question only the auditor can settle.

    The same test the column panel lists a sheet by, so a card never points at
    a question the panel is not asking.
    """
    mapping = Mapping.from_dict(sheet.mapping or {})
    return mapping is not None and not mapping.complete


def _readiness(available: list[str], has_evidence: bool, unassigned: int = 0, awaiting: int = 0) -> dict:
    """States plainly which analyses will run and which will be skipped.

    The lead line counts what is attached and nothing else. It used to read
    "1 of the 3 core documents attached", which asserts that an audit has three
    documents it is supposed to have - a claim about every taxpayer, every file
    and every engagement, made by a screen that has seen one of them. There is
    no such set. A case is whatever was sent, and what that supports is the two
    lists below, which name the checks rather than a quota.

    The lists are still built from what each analysis needs, because that is a
    fact about the arithmetic: a reconciliation compares a return against a
    register, and without one of them there is nothing to compare.
    """
    has_return = DocumentKind.VAT_RETURN.value in available
    has_sales = DocumentKind.SALES_REGISTER.value in available
    has_purchases = DocumentKind.PURCHASE_REGISTER.value in available

    will_run, will_skip = [], []
    # No "VAT return validation". The return is ZATCA's record of what was
    # filed, and the rules that re-derived its boxes from each other have been
    # removed - so there is nothing to offer to run against it. It still gates
    # the two reconciliations below, because those compare the registers to it.
    (will_run if has_sales else will_skip).append("Sales register validation")
    (will_run if has_purchases else will_skip).append("Purchase register validation")
    (will_run if has_return and has_sales else will_skip).append("Sales reconciliation")
    (will_run if has_return and has_purchases else will_skip).append("Purchase reconciliation")
    # Anything beyond the return and the two registers. Counted only to decide
    # whether the evidence-enabled rules have something to read - never reported
    # as a shortfall against a list nobody agreed to.
    extra = len([kind for kind in available if kind not in {k.value for k in CORE_PACK}])
    # Evidence-enabled rules read the supporting datasets, wherever those came
    # from: attached to the pack by the auditor, or received against a request.
    (will_run if has_evidence or extra else will_skip).append("Evidence-enabled analysis")
    if not available:
        message = "Attach any Excel workbooks to begin - the engine reads each sheet and says what it holds."
    else:
        message = f"{len(available)} dataset{'' if len(available) == 1 else 's'} attached."
    # One sentence, because an unnamed sheet is also an awaiting sheet and
    # reporting both counts reads as two separate problems.
    if awaiting:
        subject = "1 worksheet is" if awaiting == 1 else f"{awaiting} worksheets are"
        if unassigned >= awaiting:
            message += f" {subject} attached that the engine could not identify."
        elif unassigned:
            message += (
                f" {subject} waiting for you: {awaiting - unassigned} detected, "
                f"{unassigned} the engine could not identify."
            )
        else:
            what = "it holds" if awaiting == 1 else "they hold"
            message += f" {subject} waiting for you to confirm what {what}."

    return {
        # Nothing is analysed on an undecided sheet, so nothing runs while one
        # is outstanding. Offering the button and then refusing the request
        # would be the same omission, moved one click later.
        "can_run": bool(available) and awaiting == 0,
        "present": available,
        "unassigned": unassigned,
        "will_run": will_run,
        "will_skip": will_skip,
        "message": message,
    }


async def _additional_evidence(session: AsyncSession, case_id: uuid.UUID) -> list[S.EvidenceDocument]:
    documents = (
        (
            await session.execute(
                select(CaseDocument)
                .where(
                    CaseDocument.case_id == case_id,
                    CaseDocument.pack == DocumentPack.ADDITIONAL,
                    CaseDocument.superseded_by.is_(None),
                )
                .order_by(CaseDocument.uploaded_at.desc())
            )
        )
        .scalars()
        .all()
    )

    entries: list[S.EvidenceDocument] = []
    for document in documents:
        submission = await session.scalar(
            select(EvidenceSubmission).where(EvidenceSubmission.document_id == document.id)
        )
        request_number, flags = None, []
        if submission is not None:
            item = await session.get(RequestItem, submission.request_item_id)
            if item is not None:
                request = await session.get(TaxpayerRequest, item.request_id)
                request_number = request.request_number if request else None
                if item.flag_id:
                    flag = await session.get(AuditFlag, item.flag_id)
                    if flag:
                        flags = [flag.title]
        dataset = await session.scalar(select(Dataset).where(Dataset.document_id == document.id))
        entries.append(
            S.EvidenceDocument(
                id=document.id,
                document_kind=document.document_kind,
                kind_label=DOCUMENT_KIND_LABELS.get(document.document_kind, document.document_kind.value),
                filename=document.filename,
                uploaded_at=document.uploaded_at,
                validation_status=document.validation_status,
                sufficiency=submission.sufficiency if submission else None,
                request_number=request_number,
                related_flags=flags,
                row_count=dataset.row_count if dataset else None,
            )
        )
    return entries


# ------------------------------------------- tab 2: validation & calculations
#: Reconciliation has a tab of its own, so it is the one category left out
#: here. Everything else a round computes is shown, because a check that runs
#: and is never displayed is worse than one that was never written.
#: What to call a category whose results another screen owns.
_ELSEWHERE_LABELS = {RuleCategory.RECONCILIATION: "Reconciliation"}

_SECTIONS = (
    ("vat_return", "VAT Return", RuleCategory.VAT_RETURN, DatasetKind.VAT_RETURN),
    ("sales", "Sales Register", RuleCategory.SALES, DatasetKind.SALES_REGISTER),
    ("purchase", "Purchase Register", RuleCategory.PURCHASE, DatasetKind.PURCHASE_REGISTER),
    (
        "exempt_purchases",
        "Exempt Purchases",
        RuleCategory.EXEMPT_PURCHASES,
        DatasetKind.EXEMPT_PURCHASES,
    ),
    (
        "reverse_charge_purchases",
        "Reverse-Charge Purchases",
        RuleCategory.REVERSE_CHARGE_PURCHASES,
        DatasetKind.REVERSE_CHARGE_PURCHASES,
    ),
    ("imports", "Import Declarations", RuleCategory.IMPORTS, DatasetKind.CUSTOMS_IMPORT),
    ("exports", "Export Declarations", RuleCategory.EXPORTS, DatasetKind.CUSTOMS_EXPORT),
    ("bank", "Bank Statement", RuleCategory.BANK, DatasetKind.BANK_STATEMENT),
    ("ledger", "Trial Balance", RuleCategory.LEDGER, DatasetKind.TRIAL_BALANCE),
    ("analytical", "Analytical Review", RuleCategory.ANALYTICAL, None),
    ("pattern", "Pattern Review", RuleCategory.PATTERN, None),
    ("evidence", "Additional Evidence", RuleCategory.EVIDENCE, None),
)


async def _completeness(
    session: AsyncSession,
    case_id: uuid.UUID,
    round_: InvestigationRound,
    results: Sequence[RuleResult],
) -> S.Completeness:
    """What the round had to work with, and what it could not look at.

    Assembled rather than computed: every fact here is already on the case. It
    is gathered into one place because the counts alone read as a score, and an
    auditor needs to know what was *not* examined before they can rely on what
    was.
    """
    # The round pinned the dataset versions it analysed, so viewing an earlier
    # round shows that round's scope rather than what the case holds today.
    pinned = {
        kind: dataset_id
        for kind, dataset_id in (
            await session.execute(
                select(RoundInput.kind, RoundInput.dataset_id).where(RoundInput.round_id == round_.id)
            )
        ).tuples()
    }

    held: list[S.DatasetHeld] = []
    for kind in ATTACHABLE_KINDS:
        dataset_kind = _SLOT_DATASETS.get(kind)
        if dataset_kind is None or dataset_kind not in pinned:
            continue
        dataset = await session.get(Dataset, pinned[dataset_kind])
        if dataset is None:
            continue
        held.append(
            S.DatasetHeld(
                document_kind=kind,
                label=DOCUMENT_KIND_LABELS[kind],
                rows=dataset.row_count,
                sources=[
                    f"{source.get('filename', '')} / {source.get('sheet_name', '')}".strip(" /")
                    for source in (dataset.sources or [])
                ],
                period_from=dataset.period_from,
                period_to=dataset.period_to,
                parse_status=dataset.parse_status,
            )
        )

    # Requests are pinned to the round the same way the datasets are. A request
    # sent after a round was not known to it, and reporting today's answers
    # against an earlier round would say the audit had evidence it did not.
    #
    # Workbooks the auditor attached are never counted here. They are inputs to
    # the investigation, not answers to anything: nothing was asked for, so
    # there is no denominator for them to belong to.
    as_at = round_.finished_at or round_.started_at
    requests = list(
        (
            await session.execute(
                select(TaxpayerRequest).where(
                    TaxpayerRequest.case_id == case_id,
                    TaxpayerRequest.sent_at.is_not(None),
                    TaxpayerRequest.sent_at <= as_at,
                )
            )
        ).scalars()
    )
    progress = S.RequestProgress()
    overdue = 0
    for request in requests:
        request_progress = S.RequestProgress()
        for item in request.items:
            submissions = await _submissions_for(session, item.id, as_at=as_at)
            _count_item(request_progress, _status_as_at(item, submissions), submissions)
        for field in S.RequestProgress.model_fields:
            setattr(progress, field, getattr(progress, field) + getattr(request_progress, field))
        if _is_overdue(request, request_progress):
            overdue += 1

    gaps = [
        S.CoverageGap(
            rule_code=result.rule_code,
            rule_name=result.rule_name,
            reason=result.skipped_reason or result.summary or "No reason was recorded.",
        )
        for result in results
        if result.status is RuleStatus.NOT_RUN
    ]
    ran = len(results) - len(gaps)
    missing = _missing_inputs(results, {entry.document_kind for entry in held})

    return S.Completeness(
        datasets=held,
        requests_sent=len(requests),
        items_asked=progress.asked,
        items_received=progress.received,
        items_sufficient=progress.sufficient,
        items_awaiting_review=progress.awaiting_review,
        items_outstanding=progress.outstanding,
        items_withdrawn=progress.withdrawn,
        overdue_requests=overdue,
        checks_total=len(results),
        checks_ran=ran,
        gaps=gaps,
        statement=_scope_statement(held, gaps, missing, progress),
    )


#: How many lines a check may list for the screen to compare against a cause.
#: Beyond it nothing is listed: the comparison is between findings an auditor
#: reads one by one, and a check raising thousands is not one of those.
_LISTED_LINES = 500


async def _lines_taken_issue_with(
    session: AsyncSession, results: Sequence[RuleResult]
) -> dict[uuid.UUID, list[str]]:
    """Each check's lines, where every finding it raised names one.

    A finding about the file rather than a line - a missing column - leaves the
    check unlisted, because a set of lines that leaves findings out is not the
    set the check is about.
    """
    if not results:
        return {}
    rows = (
        await session.execute(
            select(
                RuleException.rule_result_id,
                RuleException.register_row_id,
                RuleException.bank_line_id,
                RuleException.customs_line_id,
                RuleException.ledger_account_id,
                RuleException.with_lines,
            ).where(RuleException.rule_result_id.in_([r.id for r in results]))
        )
    ).all()
    found: dict[uuid.UUID, set[str]] = {}
    unlisted: set[uuid.UUID] = set()
    for result_id, register_row, bank_line, customs_line, ledger_account, with_lines in rows:
        own = register_row or bank_line or customs_line or ledger_account
        if own is None:
            unlisted.add(result_id)
            continue
        named = found.setdefault(result_id, set())
        named.add(str(own))
        for entry in with_lines or []:
            if isinstance(entry, dict) and entry.get("id"):
                named.add(str(entry["id"]))
    return {
        result_id: sorted(named)
        for result_id, named in found.items()
        if result_id not in unlisted and len(named) <= _LISTED_LINES
    }


def _result_out(row, line_ids: list[str] | None = None) -> S.RuleResultOut:
    """One stored result, with its rule's statement of what it checks.

    Looked up rather than stored, because it is a property of the rule and not
    of the run: a result written last quarter should read against the rule as it
    is now, and a rule the catalogue no longer holds says nothing rather than
    something stale.
    """
    from ..rules.registry import get_rule

    out = S.RuleResultOut.model_validate(row, from_attributes=True)
    out.line_ids = list(line_ids or [])
    rule = get_rule(row.rule_code)
    if rule is not None:
        out.what_is_checked = rule.spec.what_is_checked
        # What the rule says would answer an exception from it. Looked up for
        # the same reason as the sentence above: it is the rule's, not the
        # run's, and a rule the catalogue no longer holds declares nothing
        # rather than something stale.
        out.settled_by = [
            S.DocumentKindOption(value=kind, label=DOCUMENT_KIND_LABELS[kind])
            for kind in rule.spec.evidence_hints
        ]
    return out


def _missing_inputs(results: Sequence[RuleResult], held: set[DocumentKind]) -> list[str]:
    """The documents the checks that did not run were asking for.

    Taken from each rule's own declaration rather than parsed back out of its
    message, so the list is the engine's, not a reading of prose.
    """
    from ..rules.registry import get_rule

    wanted: set[DocumentKind] = set()
    for result in results:
        if result.status is not RuleStatus.NOT_RUN:
            continue
        rule = get_rule(result.rule_code)
        if rule is None:
            continue
        for dataset_kind in rule.spec.requires:
            kind = _DATASET_DOCUMENTS.get(dataset_kind)
            if kind is not None and kind not in held:
                wanted.add(kind)
    return sorted(_mid_sentence(DOCUMENT_KIND_LABELS[kind]) for kind in wanted)


def _mid_sentence(label: str) -> str:
    """Lowercases a label for use inside a sentence, leaving acronyms alone."""
    return " ".join(word if word.isupper() else word.lower() for word in label.split())


def _scope_statement(
    held: list[S.DatasetHeld],
    gaps: list[S.CoverageGap],
    missing: list[str],
    progress: S.RequestProgress,
) -> str:
    """One sentence the auditor can put straight into the report.

    Names what was examined and what was not, because an audit is only
    defensible if its limits are stated as plainly as its findings.
    """
    if not held:
        return "Nothing has been analysed: no data is attached to this case."

    examined = _join([_mid_sentence(entry.label) for entry in held])
    sentence = f"This round examined the {examined}."

    if gaps:
        sentence += f" {len(gaps)} check(s) could not run"
        sentence += f", for want of the {_join(missing)}." if missing else "."

    if progress.outstanding:
        sentence += (
            f" {progress.outstanding} of {progress.asked - progress.withdrawn} item(s) requested "
            f"from the taxpayer remain outstanding."
        )
    elif progress.asked:
        sentence += " Everything requested from the taxpayer has been received."
    if progress.awaiting_review:
        sentence += f" {progress.awaiting_review} received document(s) have not yet been judged sufficient."
    return sentence


def _join(parts: list[str]) -> str:
    if not parts:
        return ""
    if len(parts) == 1:
        return parts[0]
    return f"{', '.join(parts[:-1])} and {parts[-1]}"


async def validation(session: AsyncSession, case_id: uuid.UUID, round_number: int | None) -> S.ValidationView:
    round_ = await resolve_round(session, case_id, round_number)
    if round_ is None:
        return S.ValidationView(round_number=None, sections=[], totals={})

    results = (
        (
            await session.execute(
                select(RuleResult).where(RuleResult.round_id == round_.id).order_by(RuleResult.rule_code)
            )
        )
        .scalars()
        .all()
    )

    # What this round read, not what the case holds now. A register replaced
    # after the round would otherwise put its own count under the round's
    # verdicts - an earlier round reporting it examined invoices it never saw.
    read = {dataset.kind: dataset for dataset in await datasets_read_by(session, round_.id)}
    raised = [r for r in results if r.status in (RuleStatus.WARNING, RuleStatus.EXCEPTION)]
    lines = await _lines_taken_issue_with(session, raised)
    sections: list[S.ValidationSection] = []
    for key, label, category, dataset_kind in _SECTIONS:
        subset = [r for r in results if r.category is category]
        if not subset:
            continue
        dataset = read.get(dataset_kind) if dataset_kind else None
        analysed = max((r.records_evaluated for r in subset), default=0)
        sections.append(
            S.ValidationSection(
                key=key,
                label=label,
                # Through the reverse map, not off the DatasetKind. The two
                # enums name their members identically today, so `.value` would
                # give the right string - and would go on giving a plausible
                # wrong one the day either of them gains a member the other
                # spells differently.
                document_kind=(
                    _DATASET_DOCUMENTS[dataset_kind].value if dataset_kind in _DATASET_DOCUMENTS else ""
                ),
                available=any(r.status is not RuleStatus.NOT_RUN for r in subset),
                records_analysed=dataset.row_count if dataset else analysed,
                passed=sum(1 for r in subset if r.status in CLEAN_STATUSES),
                warnings=sum(1 for r in subset if r.status is RuleStatus.WARNING),
                exceptions=sum(1 for r in subset if r.status is RuleStatus.EXCEPTION),
                not_run=sum(1 for r in subset if r.status is RuleStatus.NOT_RUN),
                results=[_result_out(r, lines.get(r.id)) for r in subset],
            )
        )

    # Computed from the sections rather than taken from the round, so the
    # headline counts exactly what is on the page. The round's own summary is
    # still carried, and what it counts beyond these sections is named below.
    shown = {
        "rules_passed": sum(section.passed for section in sections),
        "rules_warning": sum(section.warnings for section in sections),
        "rules_exception": sum(section.exceptions for section in sections),
        "rules_not_run": sum(section.not_run for section in sections),
    }

    shown_categories = {category for _, _, category, _ in _SECTIONS}
    elsewhere = [
        S.ValidationElsewhere(
            label=_ELSEWHERE_LABELS.get(category, category.value.title()),
            passed=sum(1 for r in rows if r.status in CLEAN_STATUSES),
            warnings=sum(1 for r in rows if r.status is RuleStatus.WARNING),
            exceptions=sum(1 for r in rows if r.status is RuleStatus.EXCEPTION),
            not_run=sum(1 for r in rows if r.status is RuleStatus.NOT_RUN),
        )
        for category, rows in (
            (category, [r for r in results if r.category is category])
            for category in RuleCategory
            if category not in shown_categories
        )
        if rows
    ]

    # The round before this one, if there is one. Its own stored summary, not a
    # recount: what the previous round concluded is what it concluded.
    previous_round = (
        await session.execute(
            select(InvestigationRound)
            .where(
                InvestigationRound.case_id == case_id,
                InvestigationRound.round_number < round_.round_number,
            )
            .order_by(InvestigationRound.round_number.desc())
            .limit(1)
        )
    ).scalar_one_or_none()

    return S.ValidationView(
        round_number=round_.round_number,
        sections=sections,
        totals=round_.summary,
        shown=shown,
        elsewhere=elsewhere,
        previous=previous_round.summary if previous_round else {},
        completeness=await _completeness(session, case_id, round_, results),
        probes=await _probe_results(session, round_),
    )


async def _probe_results(session: AsyncSession, round_: InvestigationRound) -> list[S.ProbeResultOut]:
    """What this case's own questions measured, in this round.

    Kept apart from the rule sections rather than mixed into them: a probe is a
    question asked of this case, and reading one as a catalogue check would
    misstate what the platform is standing behind.
    """
    from ..probes.spec import Probe, SpecError

    rows = (
        (
            await session.execute(
                select(ProbeResult, CaseProbe)
                .join(CaseProbe, CaseProbe.id == ProbeResult.probe_id)
                .where(ProbeResult.round_id == round_.id)
                .order_by(CaseProbe.created_at, CaseProbe.key)
            )
        )
        .tuples()
        .all()
    )

    out: list[S.ProbeResultOut] = []
    for result, record in rows:
        try:
            probe = Probe.from_json(record.spec)
            specification, unit, needs = probe.describe(), probe.unit, list(probe.needs)
        except SpecError:
            specification, unit, needs = "This question could not be read back.", "count", []
        out.append(
            S.ProbeResultOut(
                id=record.id,
                key=record.key,
                title=record.title,
                question=record.question,
                rationale=record.rationale,
                origin=record.origin.value,
                document_kind=_DATASET_DOCUMENTS.get(record.dataset_kind, DocumentKind.OTHER),
                specification=specification,
                status=result.status.value,
                summary=result.summary,
                measured=result.measured,
                unit=unit,
                amount_matched=result.amount_matched,
                rows_matched=result.rows_matched,
                rows_evaluated=result.rows_evaluated,
                metrics=dict(result.metrics or {}),
                detail=[
                    S.ProbeRowOut(
                        reference=entry.get("reference", ""),
                        values=entry.get("values", {}),
                        amount=Decimal(entry["amount"]) if entry.get("amount") else None,
                    )
                    for entry in (result.detail or [])
                ],
                skipped_reason=result.skipped_reason,
                needs=needs,
            )
        )
    return out


async def update_probe(
    session: AsyncSession, case_id: uuid.UUID, probe_id: uuid.UUID, payload: S.ProbeUpdate
) -> bool:
    """Accepts a proposed question, or sets one aside.

    Dismissing keeps the record: what the audit chose not to ask is part of how
    it reached its scope, and deleting it would leave that unanswerable.
    """
    record = await session.get(CaseProbe, probe_id)
    if record is None or record.case_id != case_id:
        return False
    record.status = payload.status
    session.add(
        InvestigationEvent(
            case_id=case_id,
            event_type=EventType.PROBE_UPDATED,
            title=f"Probe {payload.status.value.lower()}: {record.title}",
            detail={"key": record.key, "origin": record.origin.value, "status": payload.status.value},
            actor="Auditor",
        )
    )
    await session.flush()
    return True


async def rule_exceptions(
    session: AsyncSession, case_id: uuid.UUID, round_number: int | None, rule_code: str, limit: int = 200
) -> list[S.RuleExceptionOut]:
    """The lines one check took issue with, in the order it raised them.

    Each with the line itself where it is about one, so the screen says which
    line and what was on it rather than a count of lines and a total.
    """
    round_ = await resolve_round(session, case_id, round_number)
    if round_ is None:
        return []
    result = await session.scalar(
        select(RuleResult).where(RuleResult.round_id == round_.id, RuleResult.rule_code == rule_code)
    )
    if result is None:
        return []
    rows = (
        await session.execute(
            select(RuleException)
            .where(RuleException.rule_result_id == result.id)
            .order_by(RuleException.position.nulls_last(), RuleException.reference)
            .limit(limit)
        )
    ).scalars()
    return await exceptions_out(session, list(rows))


# --------------------------------------------------- tab 3: reconciliation
_NOTICES = (
    "VAT appearing in the purchase register is not necessarily deductible input VAT. Import and "
    "reverse-charge VAT are added as reconciling items because neither appears on an invoice line.",
    "A transaction carrying no VAT cannot be classified as zero-rated, exempt, export or out of scope: "
    "the registers have no tax-treatment field. Treatment requires validation.",
    "Differences are not classified automatically. Anything not explained by a structural reconciling "
    "item remains unexplained until an auditor classifies it.",
)


async def reconciliation_view(
    session: AsyncSession, case_id: uuid.UUID, round_number: int | None
) -> S.ReconciliationView:
    round_ = await resolve_round(session, case_id, round_number)
    if round_ is None:
        return S.ReconciliationView(round_number=None, reconciliations=[], notices=list(_NOTICES))
    records = (
        (await session.execute(select(Reconciliation).where(Reconciliation.round_id == round_.id)))
        .scalars()
        .all()
    )
    entries = [S.ReconciliationOut.model_validate(r, from_attributes=True) for r in records]
    for entry in entries:
        entry.measures = _MEASURES.get(entry.kind, "")
        # Named at serve time rather than read from the row. The label was
        # stored when the round ran, so wording alone would otherwise need a
        # re-run to reach a case that has already been analysed.
        entry.label = _BRIDGE_LABELS.get(entry.kind, entry.label)
        entry.guidance = _guidance(entry.kind)

    # On the round's own basis, for the same reason the exception log re-runs on
    # it: these figures are compared against what the stored round concluded,
    # and a live check reading less than the round read reports every books
    # comparison as about to change when nothing has.
    #
    # And on the round's own files. The comparisons below are the round's, so
    # they are drawn from the datasets it pinned: a register replaced since
    # would otherwise put its figures into an earlier round's picture.
    basis = await ran_on_proposals(session, case_id, round_number)
    ctx = await build_rule_context(session, case_id, on_proposals=basis, read_by=round_.id)

    # Split by what would fix it, which is the whole of how this screen decides
    # what to show. A comparison waiting on a document the case does not hold
    # never becomes a row: it is counted under the upload that would buy it,
    # because "eight did not run" is not something an auditor can act on and
    # "the trial balance buys you seven" is. Everything else keeps its place on
    # the side it belongs to, including the ones that could not be drawn -
    # silence there would be the false pass the engine exists to refuse.
    waiting: dict[ReconciliationKind, tuple[DocumentKind, ...]] = {}
    for entry in entries:
        if entry.unexplained is not None:
            continue
        spec = spec_for(entry.kind)
        absent = missing_documents(ctx, spec) if spec is not None else ()
        if absent:
            waiting[entry.kind] = absent

    shown = [entry for entry in entries if entry.kind not in waiting and _on_a_side(entry)]

    # What the next round would conclude, on the readings agreed since this one.
    # The next round reads what the case holds now, so this one preview does
    # too - the same context only where nothing has been replaced since.
    agreed = await pending_round.agreed_since(session, case_id, round_)
    if agreed:
        now = (
            ctx
            if await reads_what_is_current(session, case_id, round_.id)
            else await build_rule_context(session, case_id, on_proposals=basis)
        )
        _mark_what_a_round_would_change(entries, now, agreed)

    # The three-way sits beside the bridges rather than replacing them: a bridge
    # explains one difference in full - declared, reconstructed, explained, what
    # is left - while the triangle says which of its sources to believe. Built
    # from the documents the round read, like everything else on this screen.
    stored = {
        entry.kind: Stored(
            kind=entry.kind,
            status=entry.status,
            unexplained=entry.unexplained,
            blocked_by=entry.blocked_by or "",
            note=entry.note or "",
        )
        for entry in entries
    }
    attached = set(ctx.datasets)

    sides = _sides(shown, waiting)
    case = await session.get(AuditCase, case_id)
    for side in sides:
        # Sales and purchases keep the e-invoice triangle, which computes its
        # own figures because two of its three edges have no bridge behind
        # them. Every other loop takes its figures from the round, so the
        # picture and the tiles under it cannot disagree.
        found = triangle(ctx, side.side)
        side.triangles = [
            *([_triangle_out(found)] if found is not None else []),
            *(_triangle_out(shape) for shape in shapes_for(side.side, attached, stored)),
        ]
        forks = splits_for(side.side, attached, stored)
        side.splits = [_split_out(fork) for fork in forks]
        side.residuals, tail = open_on_side(side.side, side.entries, forks)
        side.reading += tail

        # What accounts for the difference, tested against the rows rather than
        # asserted. Taken from the tax bridge: the tax is the money, and the
        # value moves with it on every hypothesis worth reporting.
        tax_entry = next((e for e in side.entries if e.measures == "tax"), None)
        if tax_entry is not None and case is not None:
            record = next((r for r in records if r.kind == tax_entry.kind), None)
            if record is not None:
                found_attribution = await attribute(
                    session,
                    round_,
                    record,
                    period_from=case.tax_period_from,
                    period_to=case.tax_period_to,
                )
                if found_attribution is not None:
                    side.attribution = S.AttributionOut.model_validate(found_attribution.as_dict())

    return S.ReconciliationView(
        round_number=round_.round_number,
        sides=sides,
        reconciliations=entries,
        notices=list(_NOTICES),
        readiness=_sources_readiness(sides),
        net_reading=_net_reading(sides),
        unlocks=_unlocks(waiting),
        causes=_causes(ctx, shown),
    )


def _on_a_side(entry: S.ReconciliationOut) -> bool:
    """Whether a stored comparison belongs on the screen at all.

    Two never do. A comparison a wider one replaced on this case is that one's
    part, and drawn beside it the part contradicted the whole. And one the
    platform has no builder for says nothing about this taxpayer: it is our
    backlog, and on a case it read as a check that had been held - or asked for
    readings that would unlock nothing.
    """
    return entry.blocker != Blocker.SUPERSEDED.value and builder_for(entry.kind) is not None


def _mark_what_a_round_would_change(entries: list[S.ReconciliationOut], ctx, agreed_since: int) -> None:
    """Attach, to each comparison that would move, what it would move to.

    A confirmed reading does not reach a finding until a round runs. An auditor
    who settles sixty-seven readings, opens this screen and sees the figures
    they saw before concludes their work was discarded - and the next auditor
    does not do the work at all.

    It is free to compute: this screen already builds a live rule context on
    every request, and that context reads confirmed readings, so running the
    catalogue against it is exactly what the next round would find. Nothing is
    written, nothing becomes a finding, and the round stays the only thing that
    produces either.

    Only a real difference is attached. A provisional figure equal to the
    stored one is noise on every row of a screen that has nothing to say.
    """
    if not agreed_since:
        return
    try:
        provisional = {result.kind: result for result in run_reconciliations(ctx)}
    except Exception:  # pragma: no cover - a preview must never break the screen
        # The stored round is the record and it is already on the page. A
        # preview that fails is a preview nobody sees, not a screen that fails.
        return
    for entry in entries:
        result = provisional.get(entry.kind)
        # Only where the live run drew figures. A comparison this context
        # cannot draw - because a document has since been withdrawn, or because
        # the round held something the live view does not - has nothing to say
        # about what agreeing a reading would do, and previewing it as NOT_RUN
        # would tell an auditor their agreement is about to un-run a comparison
        # that it has no bearing on at all.
        #
        # The bridge is the discriminator and not the status. This asked for a
        # concluded status too, which is a stricter test than it reads as: a
        # comparison that was drawn and had its conclusion *withheld* - the
        # figures stand, and the answer turns on value nobody has placed - has
        # more to say than almost any other row, and it said nothing. An
        # auditor who agrees seventy readings of one wording and moves this
        # comparison from "SAR 366m unexplained" to "cannot conclude until
        # somebody says whose account that money came from" needs to be told
        # that, and under the old test the screen went quiet instead, which is
        # the impression this whole preview exists to prevent.
        if result is None or result.bridge is None:
            continue
        would = result.bridge.unexplained
        if would == entry.unexplained and result.status is entry.status:
            continue
        entry.would_become = S.ProvisionalOut(
            status=result.status,
            unexplained=would,
            was_unexplained=entry.unexplained,
            was_status=entry.status,
            readings_since=agreed_since,
        )


def _guidance(kind: ReconciliationKind) -> S.ReconGuidanceOut:
    """The catalogue's fixed reading of one comparison.

    Read from the catalogue at serve time rather than stored with the round,
    for the same reason the label is: wording improved after a case was
    analysed should reach that case without re-running it.
    """
    spec = spec_for(kind)
    if spec is None:
        return S.ReconGuidanceOut()
    return S.ReconGuidanceOut(
        why=spec.why,
        means=spec.means,
        explains=list(spec.explains),
        next_step=spec.next_step,
        request_if_unresolved=spec.request_if_unresolved,
        legal=list(spec.legal),
        sides=list(spec.sides or ()),
    )


def _unlocks(waiting: dict[ReconciliationKind, tuple[DocumentKind, ...]]) -> list[S.UnlockOut]:
    """What one more document would open, by document.

    Ordered by how much each buys, because that is the order an auditor decides
    in. A comparison waiting on two documents is counted under both: attaching
    either one alone does not open it, and the screen says which by naming the
    comparison under each.
    """
    grouped: dict[DocumentKind, list[str]] = {}
    for kind, documents in waiting.items():
        for document in documents:
            grouped.setdefault(document, []).append(_BRIDGE_LABELS.get(kind, kind.value))

    return [
        S.UnlockOut(
            document=document,
            label=DOCUMENT_KIND_LABELS.get(document, document.value),
            count=len(titles),
            titles=sorted(titles),
        )
        for document, titles in sorted(grouped.items(), key=lambda pair: (-len(pair[1]), pair[0].value))
    ]


def _causes(ctx: RuleContext, entries: list[S.ReconciliationOut]) -> list[S.HeldCauseOut]:
    """Why comparisons were held back, one entry per cause rather than per row.

    A mapping and a missing capability are the only two that reach here, and
    the difference between them is the whole point: one is the auditor's to
    settle in an afternoon, the other is ours to build and must never turn into
    a letter asking the taxpayer for a document they already sent.
    """
    grouped: dict[str, tuple[Blocker, list[str]]] = {}
    for entry in entries:
        if entry.status is not ReconciliationStatus.NOT_COMPARABLE:
            continue
        spec = spec_for(entry.kind)
        condition = unmet(ctx, spec) if spec is not None else None
        # The obstacle the round itself found, where it was kept. Worked out
        # again from the case as it stands, a comparison held because its
        # answer turned on value nobody had placed has no unmet precondition
        # and read as a capability the platform lacks - never the auditor's to
        # settle, which is exactly what it is.
        if entry.blocker and condition is None:
            blocker = Blocker(entry.blocker)
        else:
            blocker = condition.blocker if condition is not None else Blocker.CAPABILITY
        says = (condition.says if condition is not None else entry.blocked_by) or ""
        if not says:
            continue
        grouped.setdefault(says, (blocker, []))[1].append(_BRIDGE_LABELS.get(entry.kind, entry.kind.value))

    return [
        S.HeldCauseOut(
            blocker=blocker.value,
            says=says,
            titles=sorted(titles),
            clearable=blocker is Blocker.MAPPING,
        )
        for says, (blocker, titles) in sorted(
            grouped.items(), key=lambda pair: (pair[1][0] is not Blocker.MAPPING, -len(pair[1][1]))
        )
    ]


def _sources_readiness(sides: list[S.ReconciliationSideOut]) -> S.ReconciliationReadiness:
    """What could be compared at all, gathered from the triangles.

    First on the screen because it governs the weight of everything under it.
    Two sources can say the figures differ; three can say which of them is
    wrong, and a difference reported without saying which was not possible is a
    screen overstating what it knows.
    """
    triangles = [shape for side in sides for shape in side.triangles]

    held: list[str] = []
    missing: list[str] = []
    for shape in triangles:
        for source in shape.sources:
            # Unusable counts as held, not missing: the document is attached,
            # and listing it as not attached would send the auditor after a
            # file they already have.
            bucket = missing if source.absent else held
            if source.label not in bucket:
                bucket.append(source.label)

    # A source held on one side and absent on the other is absent: the side that
    # lacks it is the side that cannot draw its comparisons.
    held = [label for label in held if label not in missing]

    possible = sum(len(t.legs) for t in triangles)
    drawn = sum(1 for t in triangles for leg in t.legs if not leg.blocked and not leg.held)

    if not triangles:
        reading = "Nothing is attached to reconcile."
    elif not missing:
        reading = (
            "Every source is attached, so a difference can be attributed to one of them "
            "rather than only reported."
        )
    else:
        names = ", ".join(missing)
        reading = (
            f"{names} {'is' if len(missing) == 1 else 'are'} not attached. "
            f"{drawn} of {possible} comparisons could be drawn; a difference can be "
            f"reported but not attributed to a source."
        )

    return S.ReconciliationReadiness(
        held=held, missing=missing, drawn=drawn, possible=possible, reading=reading
    )


def _source_out(source) -> S.SourceOut:
    return S.SourceOut(
        key=source.key.value,
        label=source.label,
        net=source.net,
        vat=source.vat,
        lines=source.lines,
        absent=source.absent,
        unusable=source.unusable,
    )


def _leg_out(leg) -> S.LegOut:
    return S.LegOut(
        left=leg.left.value,
        right=leg.right.value,
        label=leg.label,
        meaning=leg.meaning,
        net_difference=leg.net_difference,
        vat_difference=leg.vat_difference,
        difference=leg.difference,
        blocked=leg.blocked,
        held=leg.held,
        kind=leg.kind,
        agrees=leg.agrees,
        question=leg.question,
    )


def _split_out(fork: DrawnSplit) -> S.SplitOut:
    """One fork of a divided population, as the API states it."""
    return S.SplitOut(
        side=fork.side,
        key=fork.key,
        label=fork.label,
        reading=fork.reading(),
        sums_to=fork.sums_to,
        whole=_source_out(fork.whole),
        counterpart=_source_out(fork.counterpart),
        parts=[S.SplitPartOut(name=name, leg=_leg_out(leg)) for name, leg in fork.parts],
    )


def _triangle_out(found: Triangle) -> S.TriangleOut:
    """One closed loop of sources and the edges between them, as the API states it."""
    odd = found.odd_one_out()
    return S.TriangleOut(
        side=found.side,
        key=found.key,
        label=found.label,
        reading=found.reading(),
        odd_one_out=odd.value if odd is not None else None,
        sources=[_source_out(source) for source in found.sources],
        legs=[_leg_out(leg) for leg in found.legs],
        lines=_lines_out(found.lines),
    )


#: How many pairings the line-level comparison sends to the screen. A register
#: of two thousand invoices produces two thousand pairings, and the auditor
#: needs the ones that did not agree - the count of those that did is enough.
_PAIRING_LIMIT = 200


def _lines_out(found: Comparison | None) -> S.LineComparisonOut | None:
    """The transaction-level comparison, worst first and capped.

    Everything except the matched lines that agree: a screen listing two
    thousand agreements hides the six that did not, and the six are the audit.
    """
    if found is None:
        return None

    interesting = [*found.ambiguous, *found.differing, *found.only_left, *found.only_right]
    return S.LineComparisonOut(
        left_label=found.left_label,
        right_label=found.right_label,
        reading=found.reading(),
        matched=len(found.matched),
        differing=len(found.differing),
        only_left=len(found.only_left),
        only_right=len(found.only_right),
        ambiguous=len(found.ambiguous),
        pairs=[
            S.PairingOut(
                reference=pair.reference,
                state=pair.state.value,
                key_fields=list(pair.key_fields),
                left_rows=[line.row_number for line in pair.left if line.row_number],
                right_rows=[line.row_number for line in pair.right if line.row_number],
                differences=[
                    S.LineDifferenceOut(
                        field=difference.field,
                        label=difference.label,
                        left=str(difference.left),
                        right=str(difference.right),
                        delta=difference.delta,
                    )
                    for difference in pair.differences
                ],
                reason=pair.reason,
            )
            for pair in interesting[:_PAIRING_LIMIT]
        ],
    )


#: Whether a bridge reconciles the consideration, the tax charged on it, or a
#: movement in the books. The first two read as a pair - a base that differs
#: with a tax that does not is a classification question - and the third is
#: neither: a stock or asset movement has no tax on it to compare.
_MEASURES: dict[ReconciliationKind, str] = {
    ReconciliationKind.SALES: "base",
    ReconciliationKind.PURCHASE: "base",
    ReconciliationKind.OUTPUT_VAT: "tax",
    ReconciliationKind.INPUT_VAT: "tax",
    ReconciliationKind.NET_VAT: "tax",
    ReconciliationKind.IMPORTS_VS_PURCHASES: "base",
    ReconciliationKind.IMPORT_VAT_VS_RETURN: "tax",
    # Value, not tax. The import VAT comparison above already measures the tax;
    # these two measure what it was charged on, which is where an excess
    # deduction shows up and where the VAT comparison cannot see it.
    ReconciliationKind.IMPORTS_PAID_VS_RETURN: "base",
    ReconciliationKind.IMPORTS_DEFERRED_VS_RETURN: "base",
    # The same measure as those two, drawn in their place where the register
    # states no tax column and the regimes cannot be told apart.
    ReconciliationKind.IMPORTS_VALUE_VS_RETURN: "base",
    ReconciliationKind.EXPORTS_VS_RETURN: "base",
    ReconciliationKind.EXPORTS_VS_SALES: "base",
    ReconciliationKind.TAXPAYER_EXPORTS_VS_CUSTOMS: "base",
    ReconciliationKind.TAXPAYER_EXPORTS_VS_SALES: "base",
    ReconciliationKind.TAXPAYER_IMPORTS_VS_CUSTOMS: "base",
    ReconciliationKind.TAXPAYER_IMPORTS_VS_PURCHASES: "base",
    ReconciliationKind.BOOKS_REVENUE: "base",
    ReconciliationKind.BOOKS_REVENUE_VS_RETURN: "base",
    ReconciliationKind.BOOKS_OTHER_INCOME: "base",
    ReconciliationKind.BOOKS_OUTPUT_VAT: "tax",
    ReconciliationKind.BOOKS_INPUT_VAT: "tax",
    ReconciliationKind.BOOKS_NET_VAT: "tax",
    ReconciliationKind.BOOKS_FIXED_ASSETS: "movement",
    ReconciliationKind.BOOKS_INVENTORY: "movement",
    # Both read one side of an account's movement against the return. Not a
    # base and not a tax: what customers were billed carries its tax inside it,
    # and stock released is stated at cost, so neither pairs with a tax-level
    # comparison the way a base does.
    ReconciliationKind.BOOKS_RECEIVABLES: "movement",
    ReconciliationKind.BOOKS_INVENTORY_VS_SALES: "movement",
    ReconciliationKind.BANK_RECEIPTS_VS_SALES: "base",
    # Consideration, not tax. The receipts side is money in, which carries
    # the tax inside it rather than beside it, so the declared side is the
    # return's sales with their output tax added to match.
    ReconciliationKind.BANK_RECEIPTS_VS_RETURN: "base",
    ReconciliationKind.BANK_PAYMENTS_VS_PURCHASES: "base",
    ReconciliationKind.REVERSE_CHARGE_VS_RETURN: "tax",
    ReconciliationKind.RESTRICTED_INPUT_VS_RETURN: "tax",
    ReconciliationKind.OUT_OF_PERIOD_PURCHASES: "tax",
    ReconciliationKind.CREDIT_NOTES_VS_SALES: "base",
    # The value, and there is no tax edge to draw beside it: the population is
    # defined by carrying none, so a tax comparison here would put nothing
    # against nothing and report a match.
    ReconciliationKind.EXEMPT_PURCHASES_VS_RETURN: "base",
    # The value again, and for a sharper reason than its neighbour's. Box 9
    # states a tax where box 11 states none, so a tax edge here would not put
    # nothing against nothing - it would put the whole of the declared
    # reverse-charge VAT against a column of dashes and report it unaccounted
    # for, on every correctly prepared file. The supplier charges no tax on a
    # reverse-charge supply: the listing is evidence of the base and cannot be
    # evidence of the tax, because no document the taxpayer could send carries
    # it.
    ReconciliationKind.REVERSE_CHARGE_LISTING_VS_RETURN: "base",
    ReconciliationKind.REVERSE_CHARGE_BOX_VS_SOURCES: "base",
    ReconciliationKind.REVERSE_CHARGE_TAX_VS_RETURN: "tax",
    # The value stated on more than one file. A tax figure would add nothing:
    # the files that carry no tax are most of the ones being compared.
    ReconciliationKind.PURCHASE_POPULATION_OVERLAP: "base",
}

#: The comparison whose residual is the side's headline figure. Named rather
#: than guessed, because a side with three tax-level comparisons has no obvious
#: "the tax one" and picking the first would make the pill depend on ordering.
_HEADLINE: dict[ReconciliationSide, ReconciliationKind] = {
    ReconciliationSide.OVERVIEW: ReconciliationKind.NET_VAT,
    ReconciliationSide.SALES: ReconciliationKind.OUTPUT_VAT,
    ReconciliationSide.PURCHASES: ReconciliationKind.INPUT_VAT,
    ReconciliationSide.BORDER: ReconciliationKind.IMPORT_VAT_VS_RETURN,
    ReconciliationSide.BOOKS: ReconciliationKind.BOOKS_NET_VAT,
}

#: Where each comparison sits in the catalogue, so a side reads in the order the
#: catalogue declares rather than in the order the round happened to store.
_CATALOGUE_ORDER: dict[ReconciliationKind, int] = {spec.kind: index for index, spec in enumerate(CATALOGUE)}


#: An amount below which a difference is rounding rather than a discrepancy.
_NOISE = Decimal("1.00")


def _sides(
    entries: list[S.ReconciliationOut],
    waiting: dict[ReconciliationKind, tuple[DocumentKind, ...]] | None = None,
) -> list[S.ReconciliationSideOut]:
    """The bridges grouped into the two halves of the return, and the net.

    Ordered so the money comes first. The net position is the only figure here
    that is tax rather than a subtotal, and reading it before the workings is
    the difference between "four numbers disagree" and "the return understates
    by this much".

    ``waiting`` is what this screen does not place on a side because it waits
    on a document the case does not hold. Each side's sentence counts its own,
    so it never says every document it needs is here when one is not.
    """
    waiting = waiting or {}
    grouped: dict[ReconciliationSide, list[S.ReconciliationOut]] = {}
    for entry in entries:
        side = RECONCILIATION_SIDES.get(entry.kind)
        if side is not None:
            grouped.setdefault(side, []).append(entry)

    built = []
    for side in _SIDE_ORDER:
        found = grouped.get(side)
        if not found:
            continue
        # The catalogue's order, which puts the consideration before the tax on
        # it the way the return is written, and keeps the three books
        # comparisons in the sequence an auditor works them.
        found.sort(key=lambda e: _CATALOGUE_ORDER.get(e.kind, len(_CATALOGUE_ORDER)))
        built.append(
            S.ReconciliationSideOut(
                side=side,
                label=_SIDE_LABELS[side],
                reading=_reading(
                    side,
                    found,
                    waiting=sum(1 for kind in waiting if RECONCILIATION_SIDES.get(kind) is side),
                )
                + _overlap_tail(found),
                verdict=_verdict(side, found),
                unexplained_vat=_headline(side, found),
                entries=found,
            )
        )
    return built


#: The money first. The net position is the only figure on the screen that is
#: tax rather than a subtotal, and reading it before the workings is the
#: difference between "four numbers disagree" and "the return understates by
#: this much". After it, the return's own two halves, then the independent
#: evidence in the order it usually arrives.
_SIDE_ORDER: tuple[ReconciliationSide, ...] = (
    ReconciliationSide.OVERVIEW,
    ReconciliationSide.SALES,
    ReconciliationSide.PURCHASES,
    ReconciliationSide.BORDER,
    ReconciliationSide.BOOKS,
    ReconciliationSide.CASH,
)


def _headline(side: ReconciliationSide, entries: list[S.ReconciliationOut]) -> Decimal | None:
    """The residual that stands for this side, where one of them does.

    The side's named comparison, or - on a side with no named one, which is cash
    - the largest residual it carries. Never a sum: adding a bank difference to
    a purchase difference would produce a figure that is not a quantity of
    anything.
    """
    named = _HEADLINE.get(side)
    if named is not None:
        chosen = next((e for e in entries if e.kind is named), None)
        if chosen is not None:
            return chosen.unexplained

    open_figures = [e.unexplained for e in entries if e.unexplained is not None]
    return max(open_figures, key=abs) if open_figures else None


def _rate(tax: Decimal | None, base: Decimal | None) -> Decimal | None:
    """The rate one source implies. None where either figure is absent or zero."""
    if tax is None or base is None or base == 0:
        return None
    return (tax / base * 100).quantize(Decimal("0.01"))


#: The two comparisons a paired side's diagnosis is drawn from.
#:
#: Named for the reason :data:`_HEADLINE` is named, and that comment is this
#: one's other half: a side carrying more than one comparison at a level has no
#: obvious "the base one", and taking the first makes the diagnosis depend on
#: where the catalogue happens to declare things.
#:
#: It stopped being hypothetical the moment a register population could be
#: filed as a document of its own. The purchases side carried exactly one
#: base-measure comparison for as long as there was one register behind box 12;
#: an exempt listing makes two. On a return leaving box 12 blank the first one
#: carrying a figure is then the listing, and the panel offered a declared rate
#: of 26% for a population the return itself says bears no tax. The two
#: selectors did not even agree which comparison that was - one skipped a
#: comparison with nothing on one side and the other took it - so the verdict
#: and the sentence printed under it could be drawn from different rows.
#:
#: Read off the flag that is the issue for the side rather than listed here a
#: second time: the pair a side is diagnosed from and the pair whose
#: disagreement the flag collapses are one fact, and two tables stating it
#: are two tables to keep in step.
_DIAGNOSED_FROM: dict[ReconciliationSide, tuple[ReconciliationKind, ...]] = {
    side: definition.covers_reconciliations
    for definition in FLAG_DEFINITIONS
    for side in definition.covers_sides
    if definition.covers_reconciliations
}

#: The two sides where a consideration and the tax on it are two levels of one
#: supply, and the 2x2 means something. Everywhere else a base-measure and a
#: tax-measure comparison are simply two comparisons: import VAT against the
#: return and the declarations against the purchase register both sit on the
#: border, and neither is the tax on the other. Reading them as a pair would
#: answer "classification question" for a case where nothing was classified.
#:
#: Derived from the pairs above rather than listed again, so a side cannot be
#: read as a pair without naming which two comparisons the pair is.
_PAIRED_SIDES = frozenset(_DIAGNOSED_FROM)


def _levels(
    side: ReconciliationSide, entries: list[S.ReconciliationOut]
) -> tuple[S.ReconciliationOut | None, S.ReconciliationOut | None]:
    """The base and the tax a paired side is diagnosed from, both or neither.

    One lookup, because the verdict and the sentence under it are two readings
    of the same two rows and two selectors are two chances to pick different
    ones.

    A level carrying no figure comes back absent rather than agreeing. A base
    whose declared side the return never stated has not agreed with anything,
    and letting it through would answer "the VAT differs while the total
    agrees" about a total nobody declared.
    """
    pair = _DIAGNOSED_FROM.get(side)
    if pair is None:
        return None, None
    found = {entry.kind: entry for entry in entries}
    drawn = tuple(
        entry if entry is not None and entry.unexplained is not None else None
        for entry in (found.get(pair[0]), found.get(pair[1]))
    )
    return drawn[0], drawn[1]


def _verdict(side: ReconciliationSide, entries: list[S.ReconciliationOut]) -> S.SideVerdict:
    """Which question this side is, and which way its tax points.

    The four cases are the same ones :func:`_reading` puts into words. Returned
    as data as well, because a sentence cannot be sorted, coloured or counted,
    and the screen needs to do all three.
    """
    paired = side in _PAIRED_SIDES
    base, named = _levels(side, entries)
    # A side that is not a pair has no base to read a tax against, and reports
    # the difference from whichever of its comparisons states one. Unchanged:
    # what the naming above settles is which two rows a *pair* is read from.
    tax = (
        named
        if paired
        else next((e for e in entries if e.measures == "tax" and e.unexplained is not None), None)
    )
    if tax is None or tax.unexplained is None:
        # No tax level with a figure. The four questions are about how a base
        # and the tax on it relate, and answering one from a single level would
        # be a verdict the figures do not support - so none is offered.
        return S.SideVerdict(question="")

    gap = tax.unexplained
    tax_differs = abs(gap) >= _NOISE
    base_differs = base is not None and base.unexplained is not None and abs(base.unexplained) >= _NOISE

    if side is ReconciliationSide.OVERVIEW:
        # The net position is a tax figure with no consideration under it. The
        # four questions are about how a base and its tax relate, and asking
        # them here would answer "rate" for every net difference there is.
        return S.SideVerdict(
            question="NET",
            tax_gap=gap,
            direction="AGREES" if not tax_differs else ("UNDERSTATED" if gap < 0 else "OVERSTATED"),
        )

    if base is None:
        # A tax comparison standing alone says how much and not what kind. The
        # difference and its direction are real and are reported; the 2x2 is
        # not, because there is no consideration of the same supply to read it
        # against.
        return S.SideVerdict(
            question="",
            tax_gap=gap,
            direction="AGREES" if not tax_differs else ("UNDERSTATED" if gap < 0 else "OVERSTATED"),
        )

    if not tax_differs and not base_differs:
        question = "RECONCILED"
    elif base_differs and not tax_differs:
        question = "CLASSIFICATION"
    elif tax_differs and not base_differs:
        question = "RATE"
    else:
        question = "POPULATION"

    # Signed from the return's point of view: a reconstructed figure larger than
    # the declared one means the return stated less tax than the documents
    # support, whichever side it sits on.
    direction = "AGREES"
    if tax_differs:
        direction = "UNDERSTATED" if gap < 0 else "OVERSTATED"

    return S.SideVerdict(
        question=question,
        tax_gap=gap,
        direction=direction,
        declared_rate=_rate(tax.declared, base.declared if base else None),
        reconstructed_rate=_rate(tax.reconstructed, base.reconstructed if base else None),
    )


def _net_reading(sides: list[S.ReconciliationSideOut]) -> str:
    """The whole case in one line, including which way it points.

    The size of a difference is already on the screen. Which way it points is
    the difference between an assessment and a refund the taxpayer failed to
    claim, and no figure on the page says it.
    """
    by_side = {side.side: side for side in sides}
    sales = by_side.get(ReconciliationSide.SALES)
    purchases = by_side.get(ReconciliationSide.PURCHASES)
    overview = by_side.get(ReconciliationSide.OVERVIEW)
    if overview is None or overview.verdict.tax_gap is None:
        return ""

    net = overview.verdict.tax_gap
    if (
        abs(net) < _NOISE
        and not (sales and sales.verdict.tax_gap)
        and not (purchases and purchases.verdict.tax_gap)
    ):
        return "The net tax declared is what the documents support."

    parts: list[str] = []
    if sales is not None and sales.verdict.direction != "AGREES":
        way = "understates" if sales.verdict.direction == "UNDERSTATED" else "overstates"
        parts.append(f"{way} output tax by SAR {abs(sales.verdict.tax_gap or 0):,.2f}")
    if purchases is not None and purchases.verdict.direction != "AGREES":
        way = "under-claims" if purchases.verdict.direction == "UNDERSTATED" else "over-claims"
        parts.append(f"{way} input tax by SAR {abs(purchases.verdict.tax_gap or 0):,.2f}")

    if not parts:
        return f"The net tax differs from the documents by SAR {abs(net):,.2f}."

    # The part worth saying: two differences of opposite sign partly cancel, and
    # a filing assembled from different documents looks nothing like an
    # assessment even when the net figure is similar.
    opposing = (
        sales is not None
        and purchases is not None
        and sales.verdict.direction != "AGREES"
        and purchases.verdict.direction != "AGREES"
        and sales.verdict.direction == purchases.verdict.direction
    )
    tail = (
        f" The two partly cancel: corrected, the net moves by SAR {abs(net):,.2f} "
        f"in the taxpayer's {'favour' if net > 0 else 'disfavour'}."
        if opposing
        else f" Together they move the net position by SAR {abs(net):,.2f}."
    )
    return "The return " + " and ".join(parts) + "." + tail


def _reading(side: ReconciliationSide, entries: list[S.ReconciliationOut], *, waiting: int = 0) -> str:
    """What the base and the tax jointly say, which neither says alone.

    The whole reason for putting them on one panel. A base that differs while
    the tax agrees is a classification question - the same money, sorted into
    the wrong boxes. A tax that differs while the base agrees is a rate
    question. Both differing in proportion is a population question: lines the
    return counted and the register does not, or the reverse.

    Silent where the evidence is one-sided. A reading drawn from one figure
    would be a guess dressed as a diagnosis.
    """
    base, named = _levels(side, entries)
    tax = named if side in _PAIRED_SIDES else next((e for e in entries if e.measures == "tax"), None)

    if side is ReconciliationSide.OVERVIEW:
        if tax is None or tax.unexplained is None:
            return "The net position cannot be stated from what is attached."
        gap = tax.unexplained
        if abs(gap) < _NOISE:
            return "The net VAT declared is what the two registers support."
        direction = "more" if gap > 0 else "less"
        return (
            f"The return declares SAR {abs(gap):,.2f} {direction} net VAT than the registers "
            f"support. Read the two sides below to see which of them carries it."
        )

    if side not in _PAIRED_SIDES:
        return _one_level_reading(entries, waiting=waiting)

    # The diagnosis reads two comparisons. A side carrying more says what the
    # rest found as well: "the total and the VAT on it both agree" above three
    # comparisons on the same side that each left a residual read as a side
    # with nothing on it.
    rest = _residual_tail([e for e in entries if e is not base and e is not tax])
    if base is None or tax is None or base.unexplained is None or tax.unexplained is None:
        # A side that is a consideration and the tax on it, missing one of the
        # two. Not the same as a side that was never a pair: here the reader is
        # owed the fact that the diagnosis they usually get is unavailable.
        return (
            "Only one of the two levels could be reconciled, so neither explains the other."
            + rest
            + _undrawn_tail(entries)
            + _waiting_tail(waiting)
        )

    base_differs = abs(base.unexplained) >= _NOISE
    tax_differs = abs(tax.unexplained) >= _NOISE

    if not base_differs and not tax_differs:
        diagnosis = "The total and the VAT on it both agree with the return."
    elif base_differs and not tax_differs:
        diagnosis = (
            "The total differs while the VAT on it agrees, which is what a "
            "classification difference looks like: the same money declared under different "
            "boxes rather than money missing."
        )
    elif tax_differs and not base_differs:
        diagnosis = (
            "The VAT differs while the total agrees, which points at the rate applied "
            "rather than at the population - the same supplies, taxed differently."
        )
    else:
        diagnosis = (
            "Both the total and the VAT on it differ, which points at the population "
            "rather than at how it was treated: lines the return counts and the register does "
            "not, or the reverse."
        )

    # The diagnosis speaks for two comparisons. A side now carries up to five,
    # and the ones that could not be drawn have to be counted somewhere or the
    # sentence describes the side while omitting most of it.
    return diagnosis + rest + _undrawn_tail(entries) + _waiting_tail(waiting)


def _one_level_reading(entries: list[S.ReconciliationOut], *, waiting: int = 0) -> str:
    """What a side says when it is not a consideration-and-tax pair.

    The border, the books and cash each compare several things that are not two
    levels of one supply, so the four questions do not apply to them. What an
    auditor needs instead is plainer: how many of this side's comparisons could
    be drawn, how many of those left a residual, and - the part that must never
    be silent - how many could not be drawn and why.

    Nothing here asserts what it has not counted. It used to open "every
    document this side needs is attached ... no upload would clear it" whenever
    nothing on the side was drawn, beside a picture of the side whose missing
    sales register would have drawn two of its edges.
    """
    drawn = [e for e in entries if e.unexplained is not None]

    if not drawn:
        lead = (
            f"None of the {len(entries)} comparisons on this side could be drawn. What holds each "
            "is stated below it."
            if len(entries) > 1
            else "The one comparison on this side could not be drawn. What holds it is stated below it."
        )
        return lead + _waiting_tail(waiting)

    open_ones = [e for e in drawn if _asks(e)]
    ordinary = [e for e in drawn if _ordinary(e)]
    if open_ones:
        lead = f"{len(open_ones)} of the {len(drawn)} comparisons drawn on this side leave a residual."
    elif ordinary:
        lead = (
            f"None of the {len(drawn)} comparisons drawn on this side leaves a residual to ask about."
            if len(drawn) > 1
            else "The one comparison drawn on this side leaves no residual to ask about."
        )
    else:
        lead = (
            f"All {len(drawn)} comparisons drawn on this side meet within tolerance."
            if len(drawn) > 1
            else "The one comparison drawn on this side meets within tolerance."
        )
    if ordinary:
        lead += (
            f" {len(ordinary)} {'differs' if len(ordinary) == 1 else 'differ'} only in the direction "
            f"that is not a question, as stated under {'it' if len(ordinary) == 1 else 'each'}."
        )
    return lead + _undrawn_tail(entries) + _waiting_tail(waiting)


def open_on_side(
    side: ReconciliationSide, entries: list[S.ReconciliationOut], forks: list[DrawnSplit]
) -> tuple[int, str]:
    """How many residuals a side draws that someone has to account for, and what to add to its sentence.

    Its own comparisons that left one, and any part of its pictures measured by
    a comparison on another side. Case 7's border was headed "Reconciles", its
    sentence said nothing on it left a residual to ask about, and its own
    picture of the import regimes showed -540,847.53 in red - the deferred
    goods, measured against box 9 on the purchases side. The part is counted
    here as well as there, and the sentence says where it is measured.
    """
    elsewhere = [
        (fork, name, leg)
        for fork in forks
        for name, leg in fork.parts
        if leg.drawn and leg.agrees is False and leg.question and measured_elsewhere(side, leg)
    ]
    tail = "".join(
        f" One part of “{fork.label.lower()}” differs - {in_a_sentence(name)}{measured_elsewhere(side, leg)}."
        for fork, name, leg in elsewhere
    )
    return sum(1 for entry in entries if _asks(entry)) + len(elsewhere), tail


def _asks(entry: S.ReconciliationOut) -> bool:
    """Whether this comparison left a residual somebody has to account for."""
    return (
        entry.status is ReconciliationStatus.UNEXPLAINED
        and entry.unexplained is not None
        and abs(entry.unexplained) >= _NOISE
    )


def _ordinary(entry: S.ReconciliationOut) -> bool:
    """Whether its residual fell the way the comparison says is not a question.

    The comparison concludes one way only and the figures fell the other: a
    purchase register above the import declarations holds what was bought at
    home. A figure, said as one, and never counted as a residual to work.
    """
    return (
        entry.status is ReconciliationStatus.EXPLAINED
        and bool(entry.note)
        and entry.unexplained is not None
        and abs(entry.unexplained) >= _NOISE
    )


def _residual_tail(entries: list[S.ReconciliationOut]) -> str:
    """The other comparisons on a side that left a residual, named."""
    open_ones = [entry for entry in entries if _asks(entry)]
    if not open_ones:
        return ""
    named = "; ".join(entry.label for entry in open_ones)
    if len(open_ones) == 1:
        return f" 1 more comparison on this side leaves a residual: {named}."
    return f" {len(open_ones)} more comparisons on this side leave a residual: {named}."


def _waiting_tail(waiting: int) -> str:
    """How many of this side's comparisons wait on a document the case does not hold."""
    if not waiting:
        return ""
    return f" {waiting} more {'waits' if waiting == 1 else 'wait'} on a document this case does not hold."


def _overlap_tail(entries: list[S.ReconciliationOut]) -> str:
    """Files on this side sharing a purchase, said beside the diagnosis.

    Not part of it. The diagnosis reads a base against the tax on it, and an
    overlap is neither - but a sentence about the side that leaves out two of
    its files carrying the same purchase describes less than the side, and the
    figure it would otherwise read as is a residual, which this is not.
    """
    if not any(entry.status is ReconciliationStatus.OVERLAPPING for entry in entries):
        return ""
    return (
        " The same purchase is on more than one of the purchase files. That is not a difference "
        "between them; what it means is the question below."
    )


def _undrawn_tail(entries: list[S.ReconciliationOut]) -> str:
    """What else on this side could not be drawn, counted rather than omitted.

    A sentence that diagnoses two comparisons on a side carrying five has
    described the side while leaving most of it out, and an auditor reading
    "the consideration and the tax both agree" has no way to know that three
    further comparisons on the same evidence never ran.
    """
    # Held is what stands in the way, whichever status carried it: a period
    # card declining for a case period no document falls in is held for
    # something the auditor settles, and "had nothing on one side to compare
    # against" would send them looking for a figure that is there.
    held = [
        e
        for e in entries
        if e.status is ReconciliationStatus.NOT_COMPARABLE
        or (e.unexplained is None and e.blocker in (Blocker.MAPPING.value, Blocker.CAPABILITY.value))
    ]
    holding = {id(e) for e in held}
    stalled = [e for e in entries if e.unexplained is None and id(e) not in holding]
    said = ""
    # Both, where both are there. Counting only the held ones said "1 more
    # could not be drawn" above two cards that had not been.
    if held:
        said += (
            f" {len(held)} more could not be drawn, for the reason stated on "
            f"{'it' if len(held) == 1 else 'each'}."
        )
    if stalled:
        said += f" {len(stalled)} more had nothing on one side to compare against."
    return said


# ------------------------------------------------------- tab 4: audit flags
async def _flag_rows(session: AsyncSession, round_: InvestigationRound) -> list[tuple[FlagState, AuditFlag]]:
    result = await session.execute(
        select(FlagState, AuditFlag)
        .join(AuditFlag, AuditFlag.id == FlagState.flag_id)
        .where(FlagState.round_id == round_.id)
    )
    rows = result.all()
    return sorted(rows, key=lambda pair: worst_first(pair[0]))


#: Where an issue sits in the list, worst first.
_SEVERITY_ORDER = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3, "INFO": 4}


def worst_first(state) -> tuple:
    """The order an auditor reads the issues in.

    Severity, then tax owed, then a figure that is only tax if something the
    file has not settled turns out one way. Tiered rather than summed on
    purpose: an issue carrying a real assessment must never be pushed down the
    list by a question, and a question carrying a computable figure must not
    sort as though it were worth nothing - which is where the zero-VAT issue
    sat, last in its own severity band under the words "not calculable", with
    the arithmetic for it already done two layers below.

    A module-level function rather than a lambda inside the query, so the order
    can be asserted without a database standing in the way of it.
    """
    severity = getattr(state.severity, "value", state.severity)
    return (
        _SEVERITY_ORDER.get(severity, 9),
        -(state.vat_impact or Decimal(0)),
        -(state.conditional_vat or Decimal(0)),
    )


def _to_row(state: FlagState, flag: AuditFlag) -> S.FlagRow:
    return S.FlagRow(
        flag_id=flag.id,
        state_id=state.id,
        flag_code=flag.flag_code,
        title=flag.title,
        severity=state.severity,
        status=state.status,
        transition=state.transition,
        evidence_status=state.evidence_status,
        records_affected=state.records_affected,
        amount_affected=state.amount_affected,
        vat_impact=state.vat_impact,
        conditional_vat=state.conditional_vat,
        conditional_condition=(
            DEFINITIONS_BY_CODE[flag.flag_code].conditional_vat_condition
            if flag.flag_code in DEFINITIONS_BY_CODE
            else ""
        ),
        explained_amount=state.explained_amount,
        first_raised_round=flag.first_raised_round,
        round_number=state.round_number,
        supporting_rules=len(state.rule_links),
        observation=state.observation,
        recommended_step=state.recommended_step,
        found_by=_found_by(flag.flag_code, bool(state.rule_links)),
    )


def _found_by(flag_code: str, has_rules: bool) -> list[str]:
    """Which kinds of check reached one issue, from what the registry declares.

    Conservative on purpose. A rule is claimed only where rule results are
    actually linked, and a reconciliation only where the flag declares it covers
    that side - which is a statement the registry makes about itself rather than
    a guess about what ran. The triangle is left off here: whether it drew turns
    on the case holding three sources, which the row does not know, and a badge
    that is right most of the time is a badge an auditor cannot rely on.
    """
    found = ["Rule"] if has_rules else []
    definition = DEFINITIONS_BY_CODE.get(flag_code)
    if definition is not None and (definition.covers_sides or definition.covers_reconciliations):
        found.append("Reconciliation")
    return found


async def flags_view(session: AsyncSession, case_id: uuid.UUID, round_number: int | None) -> S.FlagsView:
    round_ = await resolve_round(session, case_id, round_number)
    if round_ is None:
        return S.FlagsView(round_number=None, flags=[], counts={})
    rows = await _flag_rows(session, round_)
    flags = [_to_row(state, flag) for state, flag in rows]
    counts: dict[str, int] = {}
    for row in flags:
        counts[row.severity.value] = counts.get(row.severity.value, 0) + 1
        counts[row.status.value] = counts.get(row.status.value, 0) + 1
    counts["total"] = len(flags)
    return S.FlagsView(
        round_number=round_.round_number,
        flags=flags,
        counts=counts,
        reassessments=await _reassessments(session, case_id, round_.id),
    )


async def _reassessments(
    session: AsyncSession, case_id: uuid.UUID, round_id: uuid.UUID
) -> list[S.ReassessmentOut]:
    """Every issue in this round, read against the round before it.

    §7's requirement stated as data: the second round reassesses the first
    round's issues rather than raising its own, so what an auditor gets is a
    delta against something they have already looked at.
    """
    items = await reassessment.for_round(session, case_id, round_id)
    proposed = await _proposed_documents(session, [item.flag_id for item in items])
    advice = {item.flag_id: next_action.recommend(item, proposed.get(item.flag_id, ())) for item in items}
    return [
        S.ReassessmentOut(
            flag_id=item.flag_id,
            flag_code=item.flag_code,
            title=item.title,
            previous_status=item.previous_status,
            transition=item.transition,
            first_seen=item.first_seen,
            records_before=item.delta.records_before,
            records_after=item.delta.records_after,
            amount_before=item.delta.amount_before,
            amount_after=item.delta.amount_after,
            amount_cleared=item.delta.amount_cleared,
            what_changed=item.what_changed,
            evidence=[
                S.EvidenceSeenOut(
                    kind_label=seen.kind_label,
                    response_state=seen.response_state.value,
                    status=seen.status,
                    missing=list(seen.missing),
                    reason=seen.reason,
                )
                for seen in item.evidence
            ],
            still_missing=list(item.still_missing),
            alternative_explanations=list(item.alternative_explanations),
            recommended=item.recommended,
            outcome=item.outcome,
            decided_by=item.decided_by,
            settled_by_auditor=item.settled_by_auditor,
            recommended_action=advice[item.flag_id].action,
            recommended_because=advice[item.flag_id].because,
            recommended_document_kind=advice[item.flag_id].document_kind,
        )
        for item in items
    ]


async def _proposed_documents(
    session: AsyncSession, flag_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, list[next_action.Proposed]]:
    """Documents the evidence plan named for each issue, worst priority first.

    Rejected proposals are left out: a document an auditor has already turned
    down is not the shortest route to settling anything, and recommending it
    back to them is the screen arguing with a decision they made.
    """
    found: dict[uuid.UUID, list[next_action.Proposed]] = {}
    if not flag_ids:
        return found
    rows = (
        await session.execute(
            select(EvidenceRecommendation, FlagState.flag_id)
            .join(FlagState, FlagState.id == EvidenceRecommendation.flag_state_id)
            .where(
                FlagState.flag_id.in_(flag_ids),
                EvidenceRecommendation.status != RecommendationStatus.REJECTED,
            )
            .order_by(EvidenceRecommendation.priority, EvidenceRecommendation.id)
        )
    ).all()
    for record, flag_id in rows:
        found.setdefault(flag_id, []).append(
            next_action.Proposed(document_kind=record.document_kind, proves=record.proves)
        )
    return found


async def flag_detail(
    session: AsyncSession, case_id: uuid.UUID, flag_id: uuid.UUID, round_number: int | None
) -> S.FlagDetail | None:
    round_ = await resolve_round(session, case_id, round_number)
    if round_ is None:
        return None
    state = await session.scalar(
        select(FlagState).where(FlagState.flag_id == flag_id, FlagState.round_id == round_.id)
    )
    flag = await session.get(AuditFlag, flag_id)
    if state is None or flag is None:
        return None

    supporting, exceptions = [], []
    for link in state.rule_links:
        result = await session.get(RuleResult, link.rule_result_id)
        if result is None:
            continue
        supporting.append(S.RuleResultOut.model_validate(result, from_attributes=True))
        rows = (
            await session.execute(
                select(RuleException)
                .where(RuleException.rule_result_id == result.id)
                .order_by(RuleException.position.nulls_last(), RuleException.reference)
                .limit(60)
            )
        ).scalars()
        exceptions.extend(await exceptions_out(session, list(rows)))

    # The comparison the flag is the issue for, read off the definition rather
    # than named here: a flag raised by a residual no rule measured carries its
    # comparison the same way the register flags carry theirs.
    reconciliation = None
    definition = DEFINITIONS_BY_CODE.get(flag.flag_code)
    kinds = definition.covers_reconciliations if definition is not None else ()
    if kinds:
        records = {
            record.kind: record
            for record in (
                await session.execute(
                    select(Reconciliation).where(
                        Reconciliation.round_id == round_.id, Reconciliation.kind.in_(kinds)
                    )
                )
            ).scalars()
        }
        record = next((records[kind] for kind in kinds if kind in records), None)
        if record is not None:
            reconciliation = S.ReconciliationOut.model_validate(record, from_attributes=True)
            # Named as the reconciliation screen names it, so the issue says
            # which document each of its figures came from in the same words.
            reconciliation.label = _BRIDGE_LABELS.get(reconciliation.kind, reconciliation.label)
            reconciliation.guidance = _guidance(reconciliation.kind)

    narratives = [
        S.NarrativeOut(
            kind=n.kind,
            content=n.content,
            model=n.model,
            target=n.target,
            prompt_version=n.prompt_version,
            reading=hypothesis_reading(n.content) if n.kind == "HYPOTHESIS" else None,
        )
        for n in (
            await session.execute(select(FlagNarrative).where(FlagNarrative.flag_state_id == state.id))
        ).scalars()
    ]
    citations = [
        S.CitationOut.model_validate(c, from_attributes=True)
        for c in (
            await session.execute(
                select(RegulatoryCitation).where(RegulatoryCitation.flag_state_id == state.id)
            )
        ).scalars()
    ]

    decision = await session.scalar(
        select(FlagDecision)
        .where(FlagDecision.flag_id == flag_id)
        .order_by(FlagDecision.decided_at.desc())
        .limit(1)
    )
    return S.FlagDetail(
        basis=await _issue_basis(session, case_id, flag.flag_code),
        row=_to_row(state, flag),
        observation=state.observation,
        why_flagged=state.why_flagged,
        recommended_step=state.recommended_step,
        evidence_available=list(state.evidence_available or []),
        evidence_missing=list(state.evidence_missing or []),
        supporting=supporting,
        exceptions=exceptions[:60],
        reconciliation=reconciliation,
        narratives=narratives,
        citations=citations,
        decision=_decision_dict(decision),
    )


async def _issue_basis(session: AsyncSession, case_id: uuid.UUID, code: str) -> S.IssueBasisOut:
    """The provision an issue rests on, and what the search returned for it.

    Read back, never established here: opening an issue must not put a model
    call behind a page load. What a round established is on file against the
    corpus the case's period resolves to, and where nothing is the answer says
    so - which is itself something the screen has to be able to show.
    """
    from . import regulatory as reg

    period_start, period_end = await reg.period_for(session, case_id)
    answer = (
        await basis_service.read_all(session, [code], period_start=period_start, period_end=period_end)
    ).get(code) or {}
    provisions = [S.BasisProvisionOut.model_validate(item) for item in answer.get("provisions") or []]
    cited = {item.citation_id for item in provisions if item.citation_id}
    return S.IssueBasisOut(
        established=bool(answer.get("established")),
        source=str(answer.get("source") or "NOT_ESTABLISHED"),
        verdict=str(answer.get("verdict") or ""),
        articles=[str(item) for item in answer.get("articles") or [] if str(item).strip()],
        requirement=str(answer.get("requirement") or ""),
        reason=str(answer.get("reason") or ""),
        provisions=provisions,
        # What the search returned beside what founds it - never the same
        # passage twice, once as the basis and once as a search result.
        retrieved=[
            S.BasisProvisionOut.model_validate(item)
            for item in answer.get("retrieved_provisions") or []
            if item.get("citation_id") not in cited
        ],
    )


def _decision_dict(decision: FlagDecision | None) -> dict | None:
    if decision is None:
        return None
    return {
        "decision": decision.decision.value,
        "rationale": decision.rationale,
        "decided_by": decision.decided_by,
        "decided_at": decision.decided_at.isoformat(),
        "round_number": decision.round_number,
    }


# --------------------------------------------------- tab 5: evidence requests
# --------------------------------------------------- evidence completeness
#: Arrival and sufficiency are separate facts, and only one of them is a
#: judgement. Nothing here infers a judgement from an arrival.
_ANSWERED = (RequestItemStatus.RECEIVED,)


async def _submissions_for(
    session: AsyncSession, item_id: uuid.UUID, *, as_at: datetime | None = None
) -> list[S.SubmissionOut]:
    """What has come back against one request item.

    ``as_at`` restricts the answer to what had arrived by a moment in time, so a
    round can report what it knew rather than what the case holds today.
    Without it the answer is what the case holds today: a file replaced or
    withdrawn since is kept for the rounds that read it, and answers nothing
    now - its replacement is listed in its place.
    """
    query = (
        select(EvidenceSubmission, CaseDocument.filename)
        .join(CaseDocument, CaseDocument.id == EvidenceSubmission.document_id)
        .where(EvidenceSubmission.request_item_id == item_id)
        .order_by(EvidenceSubmission.received_at)
    )
    if as_at is not None:
        query = query.where(EvidenceSubmission.received_at <= as_at)
    else:
        query = query.where(CaseDocument.superseded_by.is_(None))
    rows = (await session.execute(query)).tuples().all()
    return [
        S.SubmissionOut(
            id=submission.id,
            document_id=submission.document_id,
            filename=filename,
            received_at=submission.received_at,
            sufficiency=submission.sufficiency,
            reviewed_by=submission.reviewed_by,
            review_note=submission.review_note or "",
        )
        for submission, filename in rows
    ]


def _count_item(
    progress: S.RequestProgress, status: RequestItemStatus, submissions: list[S.SubmissionOut]
) -> None:
    progress.asked += 1
    if status is RequestItemStatus.WITHDRAWN:
        progress.withdrawn += 1
        return
    if submissions:
        progress.received += 1
    judgements = {s.sufficiency for s in submissions}
    if EvidenceSufficiency.SUFFICIENT.value in judgements:
        progress.sufficient += 1
    elif EvidenceSufficiency.INSUFFICIENT.value in judgements:
        progress.insufficient += 1
    elif submissions:
        progress.awaiting_review += 1
    if status in (RequestItemStatus.OUTSTANDING, RequestItemStatus.INSUFFICIENT):
        progress.outstanding += 1


def _status_as_at(item: RequestItem, submissions: list[S.SubmissionOut]) -> RequestItemStatus:
    """An item's status from what had arrived by a given moment.

    Withdrawal is the auditor's decision and carries no history, so it is read
    as it stands. Everything else follows from the submissions in hand.
    """
    if item.status is RequestItemStatus.WITHDRAWN:
        return RequestItemStatus.WITHDRAWN
    if not submissions:
        return RequestItemStatus.OUTSTANDING
    judgements = {submission.sufficiency for submission in submissions}
    if EvidenceSufficiency.INSUFFICIENT.value in judgements:
        if EvidenceSufficiency.SUFFICIENT.value not in judgements:
            return RequestItemStatus.INSUFFICIENT
    return RequestItemStatus.RECEIVED


def _is_overdue(request: TaxpayerRequest, progress: S.RequestProgress) -> bool:
    """Past its date with something still outstanding.

    Nothing is overdue once everything asked for has come back, and a request
    the auditor has not sent cannot be late.
    """
    if request.due_at is None or not progress.outstanding:
        return False
    if request.status in (RequestStatus.DRAFT, RequestStatus.APPROVED, RequestStatus.CLOSED):
        return False
    return request.due_at < datetime.now(UTC).date()


def _request_status(current: RequestStatus, items: list[RequestItem]) -> RequestStatus:
    """How far through a sent request is, from its items.

    Only ever moves a request that has been sent. Draft and closed are the
    auditor's own states and are left where they put them.
    """
    if current in (RequestStatus.DRAFT, RequestStatus.APPROVED, RequestStatus.CLOSED):
        return current
    live = [item for item in items if item.status is not RequestItemStatus.WITHDRAWN]
    if not live:
        return current
    answered = [item for item in live if item.status in _ANSWERED]
    if len(answered) == len(live):
        return RequestStatus.RECEIVED
    return RequestStatus.PARTIALLY_RECEIVED if answered else RequestStatus.SENT


async def resettle_request(session: AsyncSession, item: RequestItem) -> None:
    """Recomputes an item and its request after the facts behind them change.

    The match is recomputed first, because the item's status now follows from
    what actually came back rather than from the fact that something did. A
    document is read here, not trusted: it either is the kind that was asked
    for or it is not, and the item says which.
    """
    submissions = list(
        (
            await session.execute(
                select(EvidenceSubmission).where(EvidenceSubmission.request_item_id == item.id)
            )
        ).scalars()
    )
    request = await session.get(TaxpayerRequest, item.request_id)
    if request is not None:
        await settle_match(session, request.case_id, item, submissions)
    item.status = matching.item_status(item.status, submissions, ResponseState(item.response_state))
    if request is None:
        return
    items = list(
        (await session.execute(select(RequestItem).where(RequestItem.request_id == request.id))).scalars()
    )
    request.status = _request_status(request.status, items)
    await session.flush()


async def settle_match(
    session: AsyncSession,
    case_id: uuid.UUID,
    item: RequestItem,
    submissions: list[EvidenceSubmission],
) -> None:
    """Reads what came back against this item and records the two states it can.

    The third - whether the evidence answers the question - is never written
    here. A document can be the right kind, cover every transaction named and
    still not explain the treatment, and no amount of counting settles that.
    """
    arrivals = await matching.arrivals_for(session, case_id, [s.document_id for s in submissions])
    result = matching.match_item(item, arrivals)

    item.response_state = result.response_state.value
    item.validation_state = result.validation_state.value
    item.missing_components = list(result.missing_components)
    item.match_reason = result.reasoning
    item.requires_auditor_review = result.requires_auditor_review
    item.matched_at = datetime.now(UTC)


async def review_submission(
    session: AsyncSession, case_id: uuid.UUID, submission_id: uuid.UUID, payload: S.SufficiencyReview
) -> S.SubmissionOut | None:
    """Records whether a received document actually answers what was asked.

    This is the judgement the platform has always distinguished from receipt and
    could not, until now, record. It is a person's, and it is attributed.
    """
    submission = await session.get(EvidenceSubmission, submission_id)
    if submission is None:
        return None
    item = await session.get(RequestItem, submission.request_item_id)
    request = await session.get(TaxpayerRequest, item.request_id) if item else None
    if item is None or request is None or request.case_id != case_id:
        return None

    submission.sufficiency = payload.sufficiency.value
    submission.reviewed_by = payload.reviewed_by
    submission.review_note = payload.review_note
    await session.flush()
    await resettle_request(session, item)

    document = await session.get(CaseDocument, submission.document_id)
    filename = document.filename if document else ""
    session.add(
        InvestigationEvent(
            case_id=case_id,
            event_type=EventType.EVIDENCE_REVIEWED,
            title=f"Evidence {payload.sufficiency.value.lower().replace('_', ' ')}: {filename}",
            detail={
                "filename": filename,
                "sufficiency": payload.sufficiency.value,
                "request_number": request.request_number,
                "item": item.description,
            },
            actor=payload.reviewed_by,
        )
    )
    await session.flush()
    return S.SubmissionOut(
        id=submission.id,
        document_id=submission.document_id,
        filename=filename,
        received_at=submission.received_at,
        sufficiency=submission.sufficiency,
        reviewed_by=submission.reviewed_by,
        review_note=submission.review_note or "",
    )


async def update_request_item(
    session: AsyncSession, case_id: uuid.UUID, item_id: uuid.UUID, payload: S.RequestItemUpdate
) -> S.RequestItemOut | None:
    """Withdraws an item, or puts a withdrawn one back.

    Withdrawing says the audit no longer needs this - which is a different thing
    from the taxpayer failing to supply it, and the completeness figures count
    it separately for exactly that reason.
    """
    item = await session.get(RequestItem, item_id)
    request = await session.get(TaxpayerRequest, item.request_id) if item else None
    if item is None or request is None or request.case_id != case_id:
        return None

    item.status = payload.status
    await session.flush()
    if payload.status is not RequestItemStatus.WITHDRAWN:
        await resettle_request(session, item)
    else:
        request.status = _request_status(
            request.status,
            list(
                (
                    await session.execute(select(RequestItem).where(RequestItem.request_id == request.id))
                ).scalars()
            ),
        )
    session.add(
        InvestigationEvent(
            case_id=case_id,
            # Withdrawing an item is a change to the ask, not a judgement about
            # something that arrived. It read as the latter until there was a
            # type for the former.
            event_type=EventType.REQUEST_UPDATED,
            title=f"Request item {payload.status.value.lower()}: {item.description[:60]}",
            detail={
                "request_number": request.request_number,
                "status": payload.status.value,
                "note": payload.note,
            },
            actor="Auditor",
        )
    )
    await session.flush()
    submissions = await _submissions_for(session, item.id)
    return S.RequestItemOut(
        id=item.id,
        ask_kind=item.ask_kind,
        document_kind=item.document_kind,
        kind_label=_item_label(item),
        description=item.description,
        status=item.status,
        transaction_refs=list(item.transaction_refs or []),
        received_documents=[s.filename for s in submissions],
        submissions=submissions,
        outstanding=item.status in (RequestItemStatus.OUTSTANDING, RequestItemStatus.INSUFFICIENT),
        response_state=item.response_state,
        validation_state=item.validation_state,
        missing_components=list(item.missing_components or []),
        match_reason=item.match_reason,
        requires_auditor_review=item.requires_auditor_review,
    )


def _item_label(item: RequestItem) -> str:
    """What one request item is called on a screen.

    A question names no document kind, so the label is what it is: a question.
    Falling back to a document kind here would put a file on the screen the
    taxpayer was never asked for, and an auditor chasing it would find nothing
    was ever due.
    """
    if item.document_kind is None:
        return "Information requested"
    return DOCUMENT_KIND_LABELS.get(item.document_kind, item.document_kind.value)


async def _requests_view(session: AsyncSession, case_id: uuid.UUID) -> list[S.TaxpayerRequestOut]:
    """Every request on the case, with how far each item has got.

    Lifted out of :func:`evidence_view` because the two halves are scoped
    differently and reading them as one thing produced a bug: a
    recommendation belongs to the round that proposed it, but a request is
    sent to the taxpayer and outlives every round. The early return for a
    case with no round was dropping requests that exist.
    """
    requests: list[S.TaxpayerRequestOut] = []
    for request in (
        await session.execute(
            select(TaxpayerRequest)
            .where(TaxpayerRequest.case_id == case_id)
            .order_by(TaxpayerRequest.created_at)
        )
    ).scalars():
        items, flags = [], set()
        progress = S.RequestProgress()
        for item in request.items:
            submissions = await _submissions_for(session, item.id)
            if item.flag_id:
                flag = await session.get(AuditFlag, item.flag_id)
                if flag:
                    flags.add(flag.title)
            items.append(
                S.RequestItemOut(
                    id=item.id,
                    ask_kind=item.ask_kind,
                    document_kind=item.document_kind,
                    kind_label=_item_label(item),
                    description=item.description,
                    status=item.status,
                    transaction_refs=list(item.transaction_refs or []),
                    received_documents=[s.filename for s in submissions],
                    submissions=submissions,
                    outstanding=item.status
                    in (RequestItemStatus.OUTSTANDING, RequestItemStatus.INSUFFICIENT),
                    response_state=item.response_state,
                    validation_state=item.validation_state,
                    missing_components=list(item.missing_components or []),
                    match_reason=item.match_reason,
                    requires_auditor_review=item.requires_auditor_review,
                )
            )
            _count_item(progress, item.status, submissions)

        requests.append(
            S.TaxpayerRequestOut(
                id=request.id,
                request_number=request.request_number,
                status=request.status,
                created_at=request.created_at,
                sent_at=request.sent_at,
                due_at=request.due_at,
                closed_at=request.closed_at,
                overdue=_is_overdue(request, progress),
                items=items,
                related_flags=sorted(flags),
                progress=progress,
            )
        )
    return requests


async def evidence_view(
    session: AsyncSession, case_id: uuid.UUID, round_number: int | None
) -> S.EvidenceView:
    round_ = await resolve_round(session, case_id, round_number)
    if round_ is None:
        # Recommendations belong to a round and there is none, but requests do
        # not: one is sent to the taxpayer and outlives whatever round proposed
        # it. Returning an empty list here dropped requests that genuinely
        # exist, and the endpoint that had just created one then could not
        # find it in the view.
        return S.EvidenceView(
            round_number=None,
            recommendations=[],
            requests=await _requests_view(session, case_id),
            unsolicited=await _unsolicited(session, case_id),
        )

    records = (
        (
            await session.execute(
                select(EvidenceRecommendation).where(EvidenceRecommendation.round_id == round_.id)
            )
        )
        .scalars()
        .all()
    )

    recommendations: list[S.RecommendationOut] = []
    for record in records:
        state = (
            await session.get(FlagState, record.flag_state_id) if record.flag_state_id is not None else None
        )
        flag = await session.get(AuditFlag, state.flag_id) if state else None
        recommendations.append(
            S.RecommendationOut(
                id=record.id,
                document_kind=record.document_kind,
                kind_label=DOCUMENT_KIND_LABELS.get(record.document_kind, record.document_kind.value),
                flag_code=flag.flag_code if flag else "",
                flag_title=flag.title if flag else "",
                proves=record.proves,
                expected_resolution=record.expected_resolution,
                evidence_held=record.evidence_held,
                scope_note=record.scope_note,
                scope=dict(record.scope or {}),
                issues=await _request_issues(session, record.id),
                edits=list(record.edits or []),
                rationale=record.rationale,
                population_count=record.population_count,
                population_value=record.population_value,
                sample_count=record.sample_count,
                sample_value=record.sample_value,
                sampling_method=record.sampling_method,
                sampling_criteria=list(record.sampling_criteria or []),
                priority=record.priority,
                status=record.status,
                origin=record.origin.value,
                auditor_comment=record.auditor_comment,
                samples=[S.SampleOut.model_validate(s, from_attributes=True) for s in record.samples],
            )
        )

    priority_order = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}
    recommendations.sort(key=lambda r: (priority_order.get(r.priority.value, 9), -(r.population_value or 0)))

    requests = await _requests_view(session, case_id)

    return S.EvidenceView(
        round_number=round_.round_number,
        round_label=stages.round_label(round_.round_number),
        planning=round_.round_number == stages.PLANNING_ROUND,
        recommendations=recommendations,
        requests=requests,
        unsolicited=await _unsolicited(session, case_id),
        assessment=dict(round_.evidence_assessment or {}),
    )


async def _unsolicited(session: AsyncSession, case_id: uuid.UUID) -> list[S.UnsolicitedDocument]:
    """What the taxpayer sent that answers nothing that was asked.

    Shown rather than filed away. A document nobody requested is the one an
    auditor is least likely to go looking for and the one most likely to have
    been sent because the taxpayer thought it mattered.
    """
    found = await matching.match(session, case_id)
    if not found.unsolicited:
        return []

    documents = {
        document.id: document
        for document in (
            await session.execute(
                select(CaseDocument).where(CaseDocument.id.in_([a.document_id for a in found.unsolicited]))
            )
        ).scalars()
    }
    return [
        S.UnsolicitedDocument(
            document_id=arrival.document_id,
            filename=arrival.filename,
            read_as=sorted(DOCUMENT_KIND_LABELS.get(kind, kind.value) for kind in arrival.read_kinds),
            received_at=getattr(documents.get(arrival.document_id), "uploaded_at", None),
            parsed=arrival.parsed,
        )
        for arrival in found.unsolicited
    ]


# ------------------------------------------------------------ tabs 6, 7, 8
async def regulatory_view(
    session: AsyncSession, case_id: uuid.UUID, round_number: int | None
) -> S.RegulatoryView:
    from . import regulatory as reg

    round_ = await resolve_round(session, case_id, round_number)
    loaded = await reg.corpus_loaded(session)
    name = await reg.corpus_name(session)
    if round_ is None:
        return S.RegulatoryView(round_number=None, corpus_loaded=loaded, corpus_name=name, entries=[])

    entries: list[S.RegulatoryEntry] = []
    for state, flag in await _flag_rows(session, round_):
        citations = [
            S.CitationOut.model_validate(c, from_attributes=True)
            for c in (
                await session.execute(
                    select(RegulatoryCitation).where(RegulatoryCitation.flag_state_id == state.id)
                )
            ).scalars()
        ]
        narrative = await session.scalar(
            select(FlagNarrative).where(FlagNarrative.flag_state_id == state.id).limit(1)
        )
        applicability = citations[0].applicability if citations else "INSUFFICIENT_EVIDENCE"
        entries.append(
            S.RegulatoryEntry(
                flag_code=flag.flag_code,
                flag_title=flag.title,
                facts_established=list(state.evidence_available or []),
                potential_treatment=(
                    narrative.content[:400] if narrative else "No hypothesis recorded for this flag."
                ),
                conditions=list(state.evidence_missing or []),
                evidence_available=list(state.evidence_available or []),
                evidence_missing=list(state.evidence_missing or []),
                citations=citations,
                applicability=applicability,
            )
        )
    return S.RegulatoryView(
        round_number=round_.round_number,
        corpus_loaded=loaded,
        corpus_name=name,
        entries=entries,
    )


async def assessment_view(
    session: AsyncSession, case_id: uuid.UUID, round_number: int | None
) -> S.AssessmentView:
    round_ = await resolve_round(session, case_id, round_number)
    materiality = MaterialityPolicy()
    if round_ is None:
        return S.AssessmentView(
            round_number=None,
            materiality=materiality.describe(),
            issues=[],
            findings=[],
            confirmed_vat_impact=None,
        )

    issues: list[S.AssessmentIssue] = []
    for state, flag in await _flag_rows(session, round_):
        # Only what is material, or already carries a decision, reaches here.
        decision = await session.scalar(
            select(FlagDecision)
            .where(FlagDecision.flag_id == flag.id)
            .order_by(FlagDecision.decided_at.desc())
            .limit(1)
        )
        material = materiality.is_material(state.amount_affected) or materiality.is_material(state.vat_impact)
        if not material and decision is None:
            continue

        detail = await flag_detail(session, case_id, flag.id, round_.round_number)
        requested = (
            (
                await session.execute(
                    select(RequestItem.description)
                    .join(TaxpayerRequest)
                    .where(TaxpayerRequest.case_id == case_id, RequestItem.flag_id == flag.id)
                )
            )
            .scalars()
            .all()
        )
        received = (
            (
                await session.execute(
                    select(CaseDocument.filename)
                    .join(EvidenceSubmission, EvidenceSubmission.document_id == CaseDocument.id)
                    .join(RequestItem, RequestItem.id == EvidenceSubmission.request_item_id)
                    .where(RequestItem.flag_id == flag.id, CaseDocument.superseded_by.is_(None))
                )
            )
            .scalars()
            .all()
        )

        issues.append(
            S.AssessmentIssue(
                flag_id=flag.id,
                flag_code=flag.flag_code,
                title=flag.title,
                severity=state.severity,
                status=state.status,
                observation=state.observation,
                investigation_performed=list(state.evidence_available or []),
                reconciliation=detail.reconciliation if detail else None,
                evidence_requested=list(requested),
                evidence_received=list(received),
                remaining_difference=state.amount_affected,
                vat_impact=state.vat_impact,
                regulatory=detail.citations if detail else [],
                ai_assessment=detail.narratives[0].content if detail and detail.narratives else None,
                decision=_decision_dict(decision),
            )
        )

    # The assessment is what is being proposed against the taxpayer, so only
    # findings the auditor has settled belong in it. One they wrote down as a
    # potential issue is a note to themselves, and adding its figure here would
    # assess a question.
    findings = [
        f
        for f in (await session.execute(select(Finding).where(Finding.case_id == case_id))).scalars().all()
        if f.status is FindingStatus.CONFIRMED
    ]
    confirmed = quantise(sum((f.vat_impact or Decimal(0) for f in findings), start=Decimal(0)))
    return S.AssessmentView(
        round_number=round_.round_number,
        materiality=materiality.describe(),
        issues=issues,
        findings=[
            {
                "flag_id": str(f.flag_id) if f.flag_id else "",
                "origin": f.origin.value,
                "statement": f.statement,
                "vat_impact": str(f.vat_impact or ""),
                "round_number": f.round_number,
            }
            for f in findings
        ],
        confirmed_vat_impact=confirmed if findings else None,
    )


async def timeline(session: AsyncSession, case_id: uuid.UUID) -> S.TimelineView:
    entries = (
        await session.execute(
            select(InvestigationEvent)
            .where(InvestigationEvent.case_id == case_id)
            .order_by(InvestigationEvent.occurred_at, InvestigationEvent.id)
        )
    ).scalars()
    return S.TimelineView(
        entries=[
            S.TimelineEntry(
                id=e.id,
                round_number=e.round_number,
                event_type=e.event_type.value,
                title=e.title,
                detail=e.detail,
                actor=e.actor,
                occurred_at=e.occurred_at,
            )
            for e in entries
        ]
    )


# ------------------------------------------------------------------ writes
async def record_event(
    session: AsyncSession,
    *,
    case_id: uuid.UUID,
    event_type: EventType,
    title: str,
    detail: dict | None = None,
    round_number: int | None = None,
    actor: str = "Auditor",
) -> InvestigationEvent:
    """Appends one entry to the case timeline. The trail is never rewritten."""
    event = InvestigationEvent(
        case_id=case_id,
        round_number=round_number,
        event_type=event_type,
        title=title,
        detail=detail or {},
        actor=actor,
    )
    session.add(event)
    await session.flush()
    return event


async def _request_issues(
    session: AsyncSession, recommendation_id: uuid.UUID
) -> list[S.RecommendationIssueOut]:
    """Every issue one request would help resolve.

    Read from the link table rather than from the request's originating flag,
    because consolidation is what makes a plan small and this is what stops it
    also making the plan opaque: an auditor approving one request needs to see
    the three questions it would settle.
    """
    rows = (
        await session.execute(
            select(RecommendationIssue, FlagState, AuditFlag)
            .join(FlagState, FlagState.id == RecommendationIssue.flag_state_id)
            .join(AuditFlag, AuditFlag.id == FlagState.flag_id)
            .where(RecommendationIssue.recommendation_id == recommendation_id)
        )
    ).all()
    return [
        S.RecommendationIssueOut(flag_code=flag.flag_code, flag_title=flag.title, covers=link.covers)
        for link, _state, flag in rows
    ]


async def update_recommendation(
    session: AsyncSession,
    recommendation_id: uuid.UUID,
    payload: S.RecommendationUpdate,
    *,
    actor: str = "Auditor",
) -> EvidenceRecommendation | None:
    """Applies the auditor's changes before the item is asked for.

    Anything the system proposed may be rewritten: what it asks for, the
    document kind, the scope, and the sampled transactions. A recommendation
    the auditor has altered is marked EDITED rather than APPROVED, so the
    request shows which items came from the system unchanged.

    Every change keeps what it replaced. A request that reached the taxpayer in
    a narrower form than the engine proposed is a decision somebody made, and
    six months later the question is not what was sent but who narrowed it and
    from what - which the sent letter alone cannot answer.
    """
    record = await session.get(EvidenceRecommendation, recommendation_id)
    if record is None:
        return None

    changes: list[dict] = []

    def changed(field: str, before, after) -> None:
        changes.append({"field": field, "before": _plain(before), "after": _plain(after)})

    edited = False
    if payload.priority is not None and payload.priority != record.priority:
        changed("priority", record.priority, payload.priority)
        record.priority = payload.priority
    if payload.auditor_comment is not None:
        record.auditor_comment = payload.auditor_comment
    if payload.proves is not None and payload.proves != record.proves:
        changed("proves", record.proves, payload.proves)
        record.proves = payload.proves
        edited = True
    if payload.document_kind is not None and payload.document_kind != record.document_kind:
        changed("document_kind", record.document_kind, payload.document_kind)
        record.document_kind = payload.document_kind
        edited = True
    if payload.scope_note is not None and payload.scope_note != record.scope_note:
        changed("scope_note", record.scope_note, payload.scope_note)
        record.scope_note = payload.scope_note
        edited = True
    if payload.sample_count is not None and payload.sample_count >= 0:
        # The auditor may widen the scope, up to the full population.
        capped = min(payload.sample_count, record.population_count)
        edited = edited or capped != record.sample_count
        record.sample_count = capped

    if payload.sample_references is not None:
        await _replace_samples(session, record, payload.sample_references)
        record.sample_count = len(payload.sample_references)
        record.sampling_method = "Auditor-selected transactions"
        edited = True

    if payload.status is not None:
        if payload.status != record.status:
            changed("status", record.status, payload.status)
        record.status = payload.status
    elif edited and record.status is RecommendationStatus.PROPOSED:
        record.status = RecommendationStatus.EDITED

    if changes:
        record.edits = [
            *(record.edits or []),
            {
                "at": datetime.now(UTC).isoformat(),
                "by": actor,
                "changes": changes,
            },
        ]

    await session.flush()
    return record


def _plain(value) -> str:
    """A field's value as it goes into the edit record."""
    if value is None:
        return ""
    return getattr(value, "value", str(value))


async def _replace_samples(
    session: AsyncSession, record: EvidenceRecommendation, references: list[str]
) -> None:
    """Swaps the sampled transactions for the auditor's own selection."""
    await session.execute(
        delete(RecommendationSample).where(RecommendationSample.recommendation_id == record.id)
    )
    for index, reference in enumerate(references):
        session.add(
            RecommendationSample(
                recommendation_id=record.id,
                reference=reference,
                # An auditor-chosen reference carries no system-computed amount.
                amount=None,
                selection_reason="Selected by the auditor",
                rank=index,
            )
        )
    await session.flush()
    # The bulk delete bypasses the identity map, so the loaded collection would
    # otherwise still hold the rows that are now gone.
    session.expire(record, ["samples"])


async def create_recommendation(
    session: AsyncSession, case_id: uuid.UUID, payload: S.RecommendationCreate
) -> EvidenceRecommendation | None:
    """An item the auditor adds that the system did not propose."""
    round_ = await resolve_round(session, case_id, None)
    if round_ is None:
        return None

    # Not every ask traces to a flag. Some come from the auditor's judgement and
    # some from a Readings group, which is a population under a rule rather than
    # a flag - and the column is nullable so that those can say so.
    #
    # It used to fall back to whichever flag state the round happened to hold
    # first, which put a request on the trace of an unrelated finding, and then
    # to return nothing at all where the round held none: an auditor pressed the
    # button on a clean case and the platform did nothing and said nothing.
    flag_state_id = None
    if payload.flag_id is not None:
        flag_state_id = await session.scalar(
            select(FlagState.id)
            .where(FlagState.flag_id == payload.flag_id, FlagState.round_id == round_.id)
            .limit(1)
        )

    record = EvidenceRecommendation(
        round_id=round_.id,
        flag_state_id=flag_state_id,
        document_kind=payload.document_kind,
        proves=payload.proves,
        rationale="Added by the auditor.",
        population_count=len(payload.sample_references),
        population_value=None,
        sample_count=len(payload.sample_references),
        sample_value=None,
        sampling_method="Auditor-selected transactions" if payload.sample_references else "Auditor judgement",
        sampling_criteria=[],
        priority=payload.priority,
        status=RecommendationStatus.APPROVED,
        origin=RecommendationOrigin.AUDITOR,
        scope_note=payload.scope_note,
        auditor_comment=payload.auditor_comment,
    )
    session.add(record)
    await session.flush()
    if payload.sample_references:
        await _replace_samples(session, record, payload.sample_references)

    await record_event(
        session,
        case_id=case_id,
        round_number=round_.round_number,
        event_type=EventType.RECOMMENDATION_EDITED,
        title=f"Auditor added an evidence request: {payload.document_kind.value}",
        detail={"proves": payload.proves, "origin": "AUDITOR"},
    )
    return record


async def delete_recommendation(session: AsyncSession, recommendation_id: uuid.UUID) -> bool:
    """Removes an item from the ask.

    A system recommendation is rejected rather than deleted, so the round keeps
    the record of what was proposed; only an auditor's own item is removed.
    """
    record = await session.get(EvidenceRecommendation, recommendation_id)
    if record is None:
        return False
    removed = record.origin is RecommendationOrigin.AUDITOR
    what = record.scope_note or record.document_kind.value
    # A recommendation belongs to the round that proposed it, not to the case,
    # so the case is reached through the round rather than read off the row.
    round_ = await session.get(InvestigationRound, record.round_id)
    if round_ is None:
        # Nothing to file the decision against. Deleting the row and losing the
        # line is still better than refusing the delete over its own audit
        # trail, but it should not happen.
        if removed:
            await session.delete(record)
        else:
            record.status = RecommendationStatus.REJECTED
        await session.flush()
        return True

    # Deciding not to ask for something is a decision, and on a case where the
    # answer later turns on a document nobody has, it is the decision somebody
    # will want to read.
    session.add(
        InvestigationEvent(
            case_id=round_.case_id,
            round_number=round_.round_number,
            event_type=EventType.RECOMMENDATION_EDITED,
            title=f"Evidence {'removed' if removed else 'rejected'}: {what}",
            detail={
                "document": record.document_kind.value,
                "outcome": "removed" if removed else "rejected",
            },
            actor="Auditor",
        )
    )
    if removed:
        await session.delete(record)
    else:
        record.status = RecommendationStatus.REJECTED
    await session.flush()
    return True


async def _next_request_number(session: AsyncSession, case_id: uuid.UUID) -> str:
    """The next free REQ number on this case.

    Derived from the highest number already there, not from how many there are.
    The count was right only while the numbers ran unbroken from one, and a
    single gap - a request removed, or one allocated by another path - made the
    next allocation collide with a number in use. It surfaced the moment a
    recorded letter could open a request without anybody asking for one:
    `uq_request_number` refused the insert and the auditor lost the letter they
    were filing.
    """
    numbers = await session.execute(
        select(TaxpayerRequest.request_number).where(TaxpayerRequest.case_id == case_id)
    )
    highest = 0
    for (number,) in numbers.all():
        match = re.fullmatch(r"REQ-(\d+)", (number or "").strip())
        if match:
            highest = max(highest, int(match.group(1)))
    return f"REQ-{highest + 1:03d}"


async def create_request(
    session: AsyncSession, case_id: uuid.UUID, payload: S.CreateRequestBody
) -> TaxpayerRequest | None:
    approved = []
    for recommendation_id in payload.recommendation_ids:
        record = await session.get(EvidenceRecommendation, recommendation_id)
        if record is not None and record.status in (
            RecommendationStatus.APPROVED,
            RecommendationStatus.EDITED,
        ):
            approved.append(record)
    if not approved:
        return None

    request = TaxpayerRequest(
        case_id=case_id,
        request_number=await _next_request_number(session, case_id),
        status=RequestStatus.DRAFT,
        notes=payload.notes,
    )
    session.add(request)
    await session.flush()

    for record in approved:
        state = (
            await session.get(FlagState, record.flag_state_id) if record.flag_state_id is not None else None
        )
        samples = [s.reference for s in record.samples]
        session.add(
            RequestItem(
                request_id=request.id,
                recommendation_id=record.id,
                flag_id=state.flag_id if state else None,
                # Everything the evidence plan proposes is a document: it works
                # from document kinds the case does or does not hold. A question
                # reaches a request the other way, from a decision on an issue.
                ask_kind=AskKind.DOCUMENT,
                document_kind=record.document_kind,
                description=f"{DOCUMENT_KIND_LABELS.get(record.document_kind, record.document_kind.value)} - "
                f"{record.proves}",
                transaction_refs=samples,
                status=RequestItemStatus.OUTSTANDING,
            )
        )

    session.add(
        InvestigationEvent(
            case_id=case_id,
            round_number=None,
            event_type=EventType.REQUEST_CREATED,
            title=f"Taxpayer Request {request.request_number} created",
            detail={"items": len(approved)},
            actor="Auditor",
        )
    )
    await session.flush()
    return request


async def update_request_status(
    session: AsyncSession,
    request_id: uuid.UUID,
    status: RequestStatus,
    *,
    when: datetime | None = None,
) -> TaxpayerRequest | None:
    """Moves a request to a state, recording the move.

    ``when`` is the moment it actually went out, for the caller that knows it.
    Recording an email sent last Tuesday and stamping the request with today
    would start the response clock three days late, and the clock is what the
    reminders and the whole service standard are measured against.
    """
    request = await session.get(TaxpayerRequest, request_id)
    if request is None:
        return None
    request.status = status
    if status is RequestStatus.SENT and request.sent_at is None:
        request.sent_at = when or datetime.now(UTC)
        session.add(
            InvestigationEvent(
                case_id=request.case_id,
                event_type=EventType.REQUEST_SENT,
                title=f"Taxpayer Request {request.request_number} sent",
                detail={"items": len(request.items)},
                actor="Auditor",
            )
        )
    if status is RequestStatus.CLOSED:
        request.closed_at = datetime.now(UTC)
        session.add(
            InvestigationEvent(
                case_id=request.case_id,
                event_type=EventType.REQUEST_CLOSED,
                title=f"Taxpayer Request {request.request_number} closed",
                detail={"items": len(request.items)},
                actor="Auditor",
            )
        )
    elif status is not RequestStatus.SENT:
        # Anything between the two ends. Not much on its own; the sequence is
        # the point, and a request that went from sent to partially received
        # and back is a thing that happened to this taxpayer.
        became = status.value.lower().replace("_", " ")
        session.add(
            InvestigationEvent(
                case_id=request.case_id,
                event_type=EventType.REQUEST_UPDATED,
                title=f"Taxpayer Request {request.request_number} is now {became}",
                detail={"status": status.value},
                actor="Auditor",
            )
        )
    await session.flush()
    return request


async def record_decision(
    session: AsyncSession, case_id: uuid.UUID, flag_id: uuid.UUID, payload: S.DecisionBody, round_number: int
) -> FlagDecision | None:
    flag = await session.get(AuditFlag, flag_id)
    if flag is None or flag.case_id != case_id:
        return None

    decision = FlagDecision(
        flag_id=flag_id,
        round_number=round_number,
        decision=payload.decision,
        rationale=payload.rationale,
        decided_by=payload.decided_by,
    )
    session.add(decision)
    await session.flush()

    # A finding exists only because an auditor confirmed one.
    if payload.decision is AuditorDecision.CONFIRM_FINDING:
        state = await session.scalar(
            select(FlagState)
            .where(FlagState.flag_id == flag_id)
            .order_by(FlagState.round_number.desc())
            .limit(1)
        )
        existing = await session.scalar(select(Finding).where(Finding.flag_id == flag_id))
        if existing is None:
            # Seeded from the flag so the auditor has somewhere to start. Every
            # field is theirs to rewrite afterwards, and once they do the
            # engine never writes over it.
            #
            # The legal basis comes from the reviewed table and from nowhere
            # else. It was taken from the highest-scoring retrieved passage,
            # which nobody had chosen and which could differ between two runs
            # over the same evidence. Where the table has no entry the finding
            # carries no basis and the auditor supplies one.
            evidence = (
                (
                    await session.execute(
                        select(CaseDocument.filename)
                        .join(EvidenceSubmission, EvidenceSubmission.document_id == CaseDocument.id)
                        .join(RequestItem, RequestItem.id == EvidenceSubmission.request_item_id)
                        .where(RequestItem.flag_id == flag_id, CaseDocument.superseded_by.is_(None))
                    )
                )
                .scalars()
                .all()
            )
            session.add(
                Finding(
                    case_id=case_id,
                    flag_id=flag_id,
                    decision_id=decision.id,
                    round_number=round_number,
                    title=flag.title,
                    statement=state.observation if state else flag.title,
                    rationale=payload.rationale,
                    amount=state.amount_affected if state else None,
                    vat_impact=state.vat_impact if state else None,
                    # The reviewed table first; where it is silent, the article
                    # recorded as founding the issue - what the issue's own panel
                    # cites in its title. Never the rule, and never a passage the
                    # search only returned.
                    regulatory_reference=(
                        reference_for(flag.flag_code)
                        or await citing.article_for(session, case_id, flag.flag_code)
                    ),
                    supporting_evidence=sorted(set(evidence)),
                )
            )
        else:
            # Re-confirming points the finding at the current decision without
            # touching anything the auditor has written.
            existing.decision_id = decision.id
            existing.round_number = round_number
    else:
        # The latest decision wins. A confirmed issue the auditor now decides
        # otherwise is no longer a finding, and the finding its confirmation
        # wrote is withdrawn with it - which is what the findings route has
        # always told an auditor trying to delete one ("reversed by deciding
        # the flag again"). Left in place it stayed in the count and in the
        # report while the issue sat under some other outcome.
        confirmed = await session.scalar(
            select(Finding).where(
                Finding.flag_id == flag_id, Finding.origin == FindingOrigin.SYSTEM_CONFIRMED
            )
        )
        if confirmed is not None:
            await session.delete(confirmed)

    session.add(
        InvestigationEvent(
            case_id=case_id,
            round_number=round_number,
            event_type=EventType.DECISION_RECORDED,
            title=f"{flag.title} - {payload.decision.value.replace('_', ' ').title()}",
            detail={"flag_code": flag.flag_code, "decision": payload.decision.value},
            actor=payload.decided_by,
        )
    )
    await session.flush()
    return decision


#: Decisions that mean the auditor has finished with an issue for this pass.
#: REQUEST_MORE_EVIDENCE is among them: asking the taxpayer *is* a decision, and
#: the issue is settled for the auditor's purposes until an answer arrives.
_REVIEWED = frozenset(
    {
        AuditorDecision.CONFIRM_FINDING,
        AuditorDecision.ACCEPT_EXPLANATION,
        AuditorDecision.RESOLVE,
        AuditorDecision.NOT_APPLICABLE,
        AuditorDecision.CLOSE_WITHOUT_FINDING,
        AuditorDecision.REQUEST_MORE_EVIDENCE,
    }
)


async def review_status(session: AsyncSession, case_id: uuid.UUID) -> S.ReviewStatusOut:
    """How far the auditor has got through the issues, and what is waiting.

    The reason this exists rather than a bare count: a letter drafted from a
    review that is seventeen of twenty-one done looks exactly like one drafted
    from a finished review. Both carry whatever asks happen to exist, both read
    as complete to the taxpayer, and only one of them is a letter anybody should
    send. So the undecided are named, not counted - "four are undecided" sends
    an auditor back through twenty-one cards looking for them.
    """
    from .pending import what_is_pending

    status = S.ReviewStatusOut()
    # What else the case is waiting on, from the one place that counts the
    # queues - the same function the round's pre-flight is built from, so the
    # two screens cannot come to disagree about how much work is left.
    status.outstanding = [
        S.OutstandingOut(
            kind=item.kind.value,
            label=item.label,
            waiting=item.waiting,
            unlocks=item.unlocks,
            settled_on=item.settled_on,
            settle_at=item.settle_at.value,
            blocks_the_round=item.blocks_the_round,
        )
        for item in (await what_is_pending(session, case_id)).items
    ]
    # Counted before the round is looked for, because an ask does not need one.
    # The ask control is on every surface - a reading awaiting agreement, a
    # reconciliation that would not close - and an auditor who worked those and
    # nothing else has real work waiting to go out. Returning early on "no
    # round" reported none of it, so the screen showed nothing held and the
    # letter drafted nothing.
    await _count_the_asks(session, case_id, status)

    round_ = await resolve_round(session, case_id, None)
    if round_ is None:
        status.can_complete = status.pending_questions + status.pending_documents > 0
        if not status.can_complete:
            status.blocked_reason = "No round has run, so there is nothing to review."
        return status

    rows = await _flag_rows(session, round_)
    status.total = len(rows)

    latest: dict[uuid.UUID, AuditorDecision] = {}
    for decision in (
        await session.execute(
            select(FlagDecision)
            .join(AuditFlag, AuditFlag.id == FlagDecision.flag_id)
            .where(AuditFlag.case_id == case_id)
            .order_by(FlagDecision.decided_at)
        )
    ).scalars():
        # Last one wins. Deciding again replaces the decision rather than
        # adding to it, which is what the panel tells the auditor it does.
        latest[decision.flag_id] = decision.decision

    for state, flag in rows:
        decision = latest.get(flag.id)
        if decision not in _REVIEWED:
            status.undecided.append(
                S.UndecidedIssueOut(
                    flag_id=flag.id,
                    flag_code=flag.flag_code,
                    title=flag.title,
                    severity=state.severity,
                )
            )
            continue
        status.decided += 1
        if decision is AuditorDecision.CONFIRM_FINDING:
            status.confirmed += 1
        elif decision is AuditorDecision.REQUEST_MORE_EVIDENCE:
            status.awaiting_taxpayer += 1
        else:
            status.not_findings += 1

    # An ask held is work waiting to go out, and it is the only thing a letter
    # is drafted from. So a review with asks on it can be finished whether or
    # not the round raised anything to decide: it used to need a flag, which
    # left an auditor who asked eleven things off the reading cards of a clean
    # round with eleven asks recorded, a screen telling them to finish the
    # review, and a refusal saying there was nothing to review.
    pending = status.pending_questions + status.pending_documents
    status.can_complete = not status.undecided and (status.total > 0 or pending > 0)
    if status.total == 0 and pending == 0:
        status.blocked_reason = "This round raised no issues, so there is nothing to review."
    elif status.undecided:
        named = ", ".join(item.flag_code for item in status.undecided[:6])
        more = len(status.undecided) - 6
        status.blocked_reason = (
            f"{len(status.undecided)} of {status.total} issue(s) have no decision: {named}"
            + (f" and {more} more" if more > 0 else "")
            + ". A letter drafted now would read as a finished review."
        )
    return status


async def _count_the_asks(session: AsyncSession, case_id: uuid.UUID, status: S.ReviewStatusOut) -> None:
    """How much is held on this case's one pending request, by kind.

    Its own function because it is read in two places now - before the round is
    resolved and after the issues are counted - and two copies of a count is how
    two screens come to disagree about how much work is waiting.
    """
    request = await session.scalar(
        select(TaxpayerRequest)
        .where(TaxpayerRequest.case_id == case_id, TaxpayerRequest.status == RequestStatus.DRAFT)
        .order_by(TaxpayerRequest.created_at.desc())
        .limit(1)
    )
    if request is None:
        return
    for item in request.items:
        if item.ask_kind is AskKind.INFORMATION:
            status.pending_questions += 1
        else:
            status.pending_documents += 1


async def complete_review(
    session: AsyncSession, case_id: uuid.UUID, payload: S.CompleteReviewBody
) -> S.ReviewCompletedOut:
    """Finishes the review and sends the accumulated asks out as one letter.

    Refuses while anything is undecided, and the refusal is the feature. Every
    other branch here is bookkeeping.

    A review that confirmed everything and asked for nothing completes and
    drafts no letter. That is not a failure and it must not read as one: there
    is no letter because there is nothing to ask, which is the best outcome a
    round can have.

    ``even_though_undecided`` is the auditor overruling the refusal, having
    been shown what is outstanding. It is not a way round the check: what was
    undecided is counted onto the event either way, so a letter sent over four
    open issues can be told apart afterwards from one sent over none.
    """
    status = await review_status(session, case_id)
    if not status.can_complete and not payload.even_though_undecided:
        return S.ReviewCompletedOut(status=status)

    request = await session.scalar(
        select(TaxpayerRequest)
        .where(TaxpayerRequest.case_id == case_id, TaxpayerRequest.status == RequestStatus.DRAFT)
        .order_by(TaxpayerRequest.created_at.desc())
        .limit(1)
    )
    items = list(request.items) if request is not None else []
    if request is None or not items:
        session.add(
            InvestigationEvent(
                case_id=case_id,
                round_number=None,
                event_type=EventType.DECISION_RECORDED,
                title="Issue review completed with nothing to ask",
                detail={
                    "issues": str(status.total),
                    "confirmed": str(status.confirmed),
                    # Counted whichever way it went. A review finished over
                    # open issues is a different record from one finished over
                    # none, and the difference has to survive the click.
                    "undecided": str(len(status.undecided)),
                },
                actor="Auditor",
            )
        )
        await session.flush()
        return S.ReviewCompletedOut(status=status)

    record = await draft_request_letter(
        session,
        case_id,
        S.DraftRequestBody(
            request_id=request.id,
            due_at=payload.due_at,
            auditor_note=payload.auditor_note,
        ),
    )
    # The request leaves DRAFT whether or not the letter composed, because the
    # auditor has finished with it either way and a second review must not add
    # to a batch that has already been worked.
    request.status = RequestStatus.APPROVED
    session.add(
        InvestigationEvent(
            case_id=case_id,
            round_number=None,
            event_type=EventType.REQUEST_CREATED,
            title=f"Issue review completed - {request.request_number} drafted",
            detail={
                "issues": str(status.total),
                "documents": str(status.pending_documents),
                "questions": str(status.pending_questions),
                "undecided": str(len(status.undecided)),
            },
            actor="Auditor",
        )
    )
    await session.flush()
    return S.ReviewCompletedOut(
        status=status,
        correspondence_id=record.id if record is not None else None,
        request_number=request.request_number,
        items_drafted=len(items),
    )


async def pending_request(session: AsyncSession, case_id: uuid.UUID) -> TaxpayerRequest:
    """The case's open draft request, created on first use.

    One per case at a time, because the point of holding asks back until the
    review is finished is that they leave together. A second draft would be a
    second letter, which is the thing this whole arrangement exists to avoid.
    """
    existing = await session.scalar(
        select(TaxpayerRequest)
        .where(TaxpayerRequest.case_id == case_id, TaxpayerRequest.status == RequestStatus.DRAFT)
        .order_by(TaxpayerRequest.created_at.desc())
        .limit(1)
    )
    if existing is not None:
        return existing

    request = TaxpayerRequest(
        case_id=case_id,
        request_number=await _next_request_number(session, case_id),
        status=RequestStatus.DRAFT,
        notes="",
    )
    session.add(request)
    await session.flush()
    return request


async def ask_about_flag(
    session: AsyncSession,
    case_id: uuid.UUID,
    flag_id: uuid.UUID | None,
    payload: S.IssueAskBody,
    round_number: int,
) -> S.IssueAskOut | None:
    """The auditor asks the taxpayer something, about one issue or about none.

    Where an issue is named, three things happen together and they belong
    together. The decision is recorded as REQUEST_MORE_EVIDENCE, so the issue's
    history says what the auditor did rather than going quiet between "raised"
    and "confirmed". The ask joins the case's pending request, where it waits
    with every other ask until the review is finished. And the issue moves to
    EVIDENCE_REQUIRED, which is the state it is actually in: neither confirmed
    nor dismissed, but waiting on somebody else.

    Where none is named, only the middle step happens. An auditor who noticed
    something the checks and the reading both missed has nowhere to hang the
    ask, and forcing them to attach it to the nearest issue that half fits is
    how a case ends up with an evidence request filed against a rule that was
    never the point.

    Nothing is sent either way. An auditor working down a list of twenty issues
    would otherwise send twenty letters, and the taxpayer would answer none.
    """
    flag = await session.get(AuditFlag, flag_id) if flag_id is not None else None
    if flag_id is not None and (flag is None or flag.case_id != case_id):
        return None

    if flag is not None:
        session.add(
            FlagDecision(
                flag_id=flag_id,
                round_number=round_number,
                decision=AuditorDecision.REQUEST_MORE_EVIDENCE,
                rationale=payload.rationale or f"The auditor asked the taxpayer: {payload.question.strip()}",
                decided_by=payload.decided_by,
            )
        )

    request = await pending_request(session, case_id)
    wanted = payload.question.strip()

    # The same ask, made twice, is one ask.
    #
    # An auditor working down the findings meets the same missing register
    # behind four of them and presses the same button on each, which is the
    # right thing to do - the ask belongs to every one of those findings. What
    # it must not do is put the sentence into the letter four times. The
    # taxpayer reads "Trial Balance - the trial balance for the period" three
    # times in one list, which reads as carelessness and invites the reply that
    # asks us which one we meant.
    #
    # Identical only: same kind, same document, same words. Two *different*
    # sentences about the same register stay two lines, because the words are
    # the auditor's and folding them together would send a request neither of
    # them made. Rule 4's "one issue per cause" as it reaches the taxpayer -
    # and the same reason: a list that repeats itself hides the items that do
    # not repeat.
    already = await session.scalar(
        select(RequestItem).where(
            RequestItem.request_id == request.id,
            RequestItem.ask_kind == payload.ask_kind,
            RequestItem.document_kind == payload.document_kind,
            func.lower(func.trim(RequestItem.description)) == wanted.lower(),
        )
    )
    item = already
    references = list(dict.fromkeys(ref.strip() for ref in payload.references if ref and ref.strip()))
    if item is None:
        item = RequestItem(
            request_id=request.id,
            flag_id=flag_id,
            ask_kind=payload.ask_kind,
            document_kind=payload.document_kind,
            description=wanted,
            status=RequestItemStatus.OUTSTANDING,
            transaction_refs=references,
            period_from=payload.period_from,
            period_to=payload.period_to,
        )
        session.add(item)
    elif references:
        # One ask, and every record either press named. The second press is
        # usually from a finding that reached rows the first did not.
        item.transaction_refs = list(dict.fromkeys([*(item.transaction_refs or []), *references]))

    if flag is not None:
        state = await session.scalar(
            select(FlagState)
            .where(FlagState.flag_id == flag_id)
            .order_by(FlagState.round_number.desc())
            .limit(1)
        )
        if state is not None:
            state.status = FlagStatus.EVIDENCE_REQUIRED

    session.add(
        InvestigationEvent(
            case_id=case_id,
            round_number=round_number,
            event_type=EventType.DECISION_RECORDED,
            title=(
                f"{flag.title} - asked the taxpayer"
                if flag is not None
                else "The auditor asked the taxpayer something no check raised"
            ),
            detail={
                "flag_code": flag.flag_code if flag is not None else "",
                "decision": AuditorDecision.REQUEST_MORE_EVIDENCE.value,
                "ask_kind": payload.ask_kind.value,
            },
            actor=payload.decided_by,
        )
    )
    await session.flush()

    pending = await session.scalar(
        select(func.count(RequestItem.id)).where(RequestItem.request_id == request.id)
    )
    return S.IssueAskOut(
        request_item_id=item.id,
        request_number=request.request_number,
        ask_kind=item.ask_kind,
        document_kind=item.document_kind,
        question=item.description,
        pending_items=pending or 0,
    )


async def flag_status_counts(session: AsyncSession, case_id: uuid.UUID) -> dict[str, int]:
    round_ = await resolve_round(session, case_id, None)
    if round_ is None:
        return {}
    rows = await _flag_rows(session, round_)
    counts: dict[str, int] = {}
    for state, _ in rows:
        counts[state.status.value] = counts.get(state.status.value, 0) + 1
    counts["open"] = sum(
        v
        for k, v in counts.items()
        if k in (FlagStatus.OPEN.value, FlagStatus.EVIDENCE_REQUIRED.value, FlagStatus.UNDER_REVIEW.value)
    )
    return counts


#: How many hypotheses may be in flight at once.
#:
#: Bounded rather than unbounded: the work is embarrassingly parallel and a
#: gateway is not, and sixty simultaneous requests is how an enrichment turns
#: into a rate-limit error that reads as a model with nothing to say.
#:
#: Twelve rather than the sweep's six because the populations differ: a sweep
#: screens every article in a corpus and a round enriches the flags one case
#: raised, so the same bound costs a round a second wave for no reason. If the
#: gateway starts refusing, this is the number to lower, and the refusals will
#: be visible as errors against AUDIT_REASONING_MODEL rather than as silence.
HYPOTHESIS_CONCURRENCY = 12


async def _hypotheses(
    agent, rows, *, case_id: uuid.UUID, case_number: str
) -> dict[uuid.UUID, tuple[str, uuid.UUID | None]]:
    """One hypothesis per flag, asked for all at once rather than in turn.

    This is where a round spent its time. Each call averages around a hundred
    seconds against a reasoning model, and eleven flags run one after another
    is eighteen minutes - long enough to pass the platform's own request
    timeout, at which point the work is killed and thrown away having been paid
    for. The flags are independent: no hypothesis reads another's.

    Each task reads back its *own* trace id rather than the sink's most recent
    one, which stops meaning "mine" the moment two calls overlap. See
    :func:`app.observability.current_trace_id`.

    A model that fails on one flag costs that flag its hypothesis and nothing
    else - the round stands, and the citations below are retrieved regardless.
    """
    from ..observability import current_trace_id

    gate = asyncio.Semaphore(get_llm_settings().at_most(HYPOTHESIS_CONCURRENCY))
    done = 0

    async def ask(state, flag) -> tuple[uuid.UUID, str, uuid.UUID | None]:
        nonlocal done
        async with gate:
            try:
                # Aggregates only - no register rows are sent to the model.
                content = await agent.run(
                    case_id=case_number,
                    flag_title=flag.title,
                    observation=state.observation,
                    why_flagged=state.why_flagged,
                    records_affected=state.records_affected,
                    amount_affected=str(state.amount_affected or "not calculable"),
                    supporting="\n".join(state.evidence_available or []),
                )
                trace_id = current_trace_id()
            except Exception:  # noqa: BLE001 - the round stands without a hypothesis
                content, trace_id = "", None
        # Counted as each finishes rather than by position, because with
        # several in flight there is no "third of eleven" to report.
        done += 1
        progress.step(
            case_id,
            "enrich",
            "Explaining each finding",
            done=done,
            total=len(rows),
        )
        return state.id, content, trace_id

    results = await asyncio.gather(*(ask(state, flag) for state, flag in rows))
    return {state_id: (content, trace_id) for state_id, content, trace_id in results}


async def enrich_round(
    session: AsyncSession, case_id: uuid.UUID, round_: InvestigationRound, llm, sink, case_number: str
) -> dict[str, int]:
    """Adds the AI and regulatory layers on top of a completed round.

    Both are strictly additive: the deterministic result is already stored and
    is never modified here. A failure in either layer leaves the round intact,
    because an audit must not depend on a model being reachable.
    """
    from ..ai import FlagHypothesisAgent
    from . import regulatory as reg
    from .enums import Applicability

    narratives = citations = 0
    agent = FlagHypothesisAgent(llm)
    rows = await _flag_rows(session, round_)
    total_flags = len(rows)
    # The period comes from the case, so version resolution has the dates it
    # needs even when no return has been uploaded.
    period_start, period_end = await reg.period_for(session, case_id)
    corpus_name = await reg.corpus_name(session) or ""

    # Both at once, because neither reads the other: a hypothesis explains what
    # a flag measured, and which provision founds the flag is a fact about the
    # flag rather than about this case. Run in turn, the second's time is spent
    # after the hypotheses have finished; run together it disappears inside them.
    #
    # And the second is free after the first round. A basis is established once
    # against a corpus version and read back afterwards, so a case whose flags
    # have all been asked about pays nothing - which is also what stops two
    # rounds over identical evidence citing differently.
    hypotheses, bases = await asyncio.gather(
        _hypotheses(agent, rows, case_id=case_id, case_number=case_number),
        basis_service.ensure(
            session,
            llm,
            [flag.flag_code for _, flag in rows],
            period_start=period_start,
            period_end=period_end,
            case_reference=case_number,
        ),
    )

    for index, (state, flag) in enumerate(rows, start=1):
        progress.step(
            case_id,
            "enrich",
            "Recording what was found",
            done=index,
            total=total_flags,
        )
        content, trace_id = hypotheses[state.id]
        # An empty hypothesis is a model that did not answer in the shape
        # the prompt asked for. A narrative row carrying nothing renders as
        # an "Assessment" heading with silence beneath it, which reads as
        # the model having considered the issue and found nothing to say.
        #
        # Guarded rather than skipped: the citations below are retrieved for
        # the flag's regulatory tags and have nothing to do with whether a
        # model produced a hypothesis for it.
        if content.strip():
            spec = llm.model_for(agent.spec.role)
            session.add(
                FlagNarrative(
                    flag_state_id=state.id,
                    kind="HYPOTHESIS",
                    content=content,
                    model_role=agent.spec.role.value,
                    target=llm.target_name,
                    adapter=llm.adapter_name,
                    model=spec.model,
                    prompt_version=agent.spec.prompt.version,
                    trace_id=trace_id if sink else None,
                )
            )
            narratives += 1

        # The provision this flag is founded on, established rather than
        # ranked. What stood here retrieved the top two passages for the flag's
        # topic words and wrote both onto it as its article; nothing read them
        # against the flag, so a passage sharing vocabulary with it was cited
        # as readily as the provision governing it.
        #
        # `basis.establish` puts the same corpus the same question through the
        # same pipeline and then does the step that was missing: something
        # reads what came back and answers whether it founds the check. Only
        # what survives that is cited, and where nothing does the flag says so.
        answer = bases.get(flag.flag_code) or {}
        for provision in answer.get("provisions", []):
            session.add(
                RegulatoryCitation(
                    flag_state_id=state.id,
                    source_document=provision.get("document", ""),
                    article=provision.get("article", ""),
                    citation_id=provision.get("citation_id", ""),
                    extract=provision.get("extract", ""),
                    # What it was established on, not what it was searched for.
                    relevance=answer.get("reason", ""),
                    # Still the first rung, and deliberately. What has been
                    # established is that this provision founds the check - not
                    # that this taxpayer's evidence meets it. Those are the two
                    # confidences `app.rag.answering` exists to keep apart: an
                    # article can be the right one and say nothing at all about
                    # whether it was complied with. Climbing to SUPPORTED here
                    # would answer the audit from a retrieval.
                    applicability=Applicability.POTENTIALLY_APPLICABLE,
                    retrieval_score=None,
                    corpus_name=corpus_name,
                    corpus_version=provision.get("corpus_version", ""),
                    language=provision.get("language", ""),
                    paragraph=provision.get("paragraph", ""),
                )
            )
            citations += 1

    await session.flush()
    return {"narratives": narratives, "citations": citations}


# ------------------------------------------------- taxpayer correspondence
#: What each kind is called on the screen the auditor writes it on. The names
#: are the auditor's, not the schema's: the letter carrying the outcome of the
#: audit is an audit outcome to the person sending it, and calling it a
#: "findings communication" made the one button that produces it hard to find.
#: What each composer drew on, said the way an auditor would say it.
DRAFT_SOURCES = {
    "approved_request_items": "the approved request items",
    "completeness_comparison": "what the completeness check found outstanding",
    "confirmed_findings": "the confirmed findings",
}

#: What each kind is called, wherever a letter is named to a person.
#:
#: Every kind, and a test says so. It is read with ``[]`` in three places - the
#: sent list, the event log and the letter framing - so a kind added without an
#: entry here does not degrade, it raises, on the first letter of that kind
#: anybody drafts.
CORRESPONDENCE_LABELS = {
    CorrespondenceType.INFORMATION_REQUEST: "Information request",
    CorrespondenceType.FOLLOW_UP_REQUEST: "Follow-up on information request",
    CorrespondenceType.ADDITIONAL_REQUEST: "Additional documents requested",
    CorrespondenceType.ESCALATION: "Escalation",
    CorrespondenceType.EXECUTIVE_ESCALATION: "Escalation to an officer of the company",
    CorrespondenceType.PUBLIC_NOTICE: "Notice for publication",
    CorrespondenceType.FINDINGS_COMMUNICATION: "Audit outcome",
    CorrespondenceType.TAXPAYER_REPLY: "Reply from the taxpayer",
}


async def _case_header(session: AsyncSession, case_id: uuid.UUID) -> corr.CaseHeader | None:
    case = await session.get(AuditCase, case_id)
    if case is None:
        return None
    taxpayer = await session.get(Taxpayer, case.taxpayer_id)
    return corr.CaseHeader(
        case_number=case.case_number,
        taxpayer_name=taxpayer.name if taxpayer else "Taxpayer",
        tax_period_from=case.tax_period_from,
        tax_period_to=case.tax_period_to,
        manager=case.audit_manager or "",
        officer=case.audit_officer or "",
        supervisor=case.audit_supervisor or "",
    )


def _letter_date(letter: Correspondence) -> str:
    """When a letter went out, or when it was approved to go.

    A recorded letter states the day it was sent; an approved draft states the
    day it was cleared to send. Reporting the second as though it were the first
    would date the audit trail by the wrong event, so each says which it is.
    """
    if letter.sent_at is not None:
        return f"sent {letter.sent_at.date().isoformat()}"
    if letter.approved_at is not None:
        return f"approved {letter.approved_at.date().isoformat()}"
    return "draft"


async def _attachment_links(
    session: AsyncSession, correspondence_id: uuid.UUID
) -> list[CorrespondenceAttachment]:
    """The attachment rows for one letter, in the order they were added.

    Queried rather than read off the relationship. A letter this request just
    created has nothing loaded on it, and touching a relationship lazily inside
    async code raises instead of loading - which took down the drafting path
    the moment the attachment list was added to every letter's output.
    """
    return list(
        (
            await session.execute(
                select(CorrespondenceAttachment)
                .where(CorrespondenceAttachment.correspondence_id == correspondence_id)
                .order_by(CorrespondenceAttachment.created_at)
            )
        )
        .scalars()
        .all()
    )


async def _attachments_out(
    session: AsyncSession, record: Correspondence
) -> list[S.CorrespondenceAttachmentOut]:
    """What went out with a letter, without loading the files themselves."""
    links = await _attachment_links(session, record.id)
    if not links:
        return []
    rows = (
        await session.execute(
            select(
                CaseDocument.id,
                CaseDocument.filename,
                CaseDocument.size_bytes,
                CaseDocument.sheet_names,
                CaseDocument.uploaded_at,
            ).where(CaseDocument.id.in_([link.document_id for link in links]))
        )
    ).all()
    found = {row.id: row for row in rows}
    return [
        S.CorrespondenceAttachmentOut(
            document_id=row.id,
            filename=row.filename,
            size_bytes=row.size_bytes,
            sheet_names=list(row.sheet_names or []),
            note=link.note,
            uploaded_at=row.uploaded_at,
        )
        for link in links
        if (row := found.get(link.document_id)) is not None
    ]


async def _correspondence_out(session: AsyncSession, record: Correspondence) -> S.CorrespondenceOut:
    request_number, related = "", []
    if record.request_id is not None:
        request = await session.get(TaxpayerRequest, record.request_id)
        if request is not None:
            request_number = request.request_number
            related = sorted(
                {
                    code
                    for code in (
                        await session.execute(
                            select(AuditFlag.flag_code)
                            .join(RequestItem, RequestItem.flag_id == AuditFlag.id)
                            .where(RequestItem.request_id == request.id)
                        )
                    ).scalars()
                    if code
                }
            )
    return S.CorrespondenceOut(
        id=record.id,
        kind=record.kind,
        kind_label=CORRESPONDENCE_LABELS[record.kind],
        status=record.status,
        origin=record.origin,
        recipient=record.recipient,
        sent_at=record.sent_at,
        attachments=await _attachments_out(session, record),
        version=record.version,
        round_number=record.round_number,
        subject=record.subject,
        body=record.body,
        generated_body=record.generated_body,
        due_at=record.due_at,
        auditor_edited=record.auditor_edited,
        approved_by=record.approved_by,
        approved_at=record.approved_at,
        request_id=record.request_id,
        request_number=request_number,
        outcome_id=record.outcome_id,
        provenance=record.provenance or {},
        related_flags=related,
        created_at=record.created_at,
        updated_at=record.updated_at,
    )


async def correspondence_view(session: AsyncSession, case_id: uuid.UUID) -> S.CorrespondenceView:
    """The letters that went to the taxpayer, newest first.

    Their replies are correspondence too and share the table, but they are not
    listed here. This screen is built around what a letter can have done to it -
    drafted, edited, approved, recorded as sent - and none of it applies to
    somebody else's email. Replies are recorded and read on the completeness
    screen, where the question they answer is asked. Including them is one
    clause, if that turns out to be what an auditor wants.
    """
    records = (
        await session.execute(
            select(Correspondence)
            .where(
                Correspondence.case_id == case_id,
                Correspondence.kind != CorrespondenceType.TAXPAYER_REPLY,
            )
            .order_by(Correspondence.created_at.desc())
        )
    ).scalars()
    return S.CorrespondenceView(items=[await _correspondence_out(session, r) for r in records])


# ------------------------------------------------ correspondence already sent
#: One file the auditor sent to the taxpayer: what they called it, what the
#: browser said it was, and its bytes. A tuple rather than an upload object so
#: nothing in this layer knows about HTTP.
OutboundFile = tuple[str, str, bytes]


async def _store_outbound(
    session: AsyncSession, case_id: uuid.UUID, filename: str, content_type: str, data: bytes
) -> CaseDocument:
    """Files one workbook as having gone *to* the taxpayer.

    Deliberately not the inbound path. Nothing is classified and no dataset is
    built: the file is usually a blank template, and a blank sales-register
    template reads as a sales register carrying no invoices - a population of
    nothing, behind which every check would report a clean file.

    Sending the same template again is not a new document. The checksum guard
    that stops evidence being attached twice would otherwise refuse the
    follow-up email that legitimately encloses the same blank schedule, so an
    identical outbound file is reused and linked to both letters.

    An identical file that arrived as *evidence* used to be refused here, on the
    reasoning that the two directions must not be confused in the record. They
    are not confused: they are two rows, in two packs, and the one thing that
    made the rule untenable is that a taxpayer returning a blank schedule
    untouched is a real and meaningful event that could not be recorded at all.
    Uniqueness is per direction, and this looks only at its own side - the
    inbound path does the same, so the pair of actions no longer succeeds or
    fails depending on which was done first.
    """
    info = inspect_workbook(filename, data)  # raises SpreadsheetError on anything else
    digest = checksum(data)

    existing = await session.scalar(
        select(CaseDocument).where(
            CaseDocument.case_id == case_id,
            CaseDocument.sha256 == digest,
            CaseDocument.superseded_by.is_(None),
            CaseDocument.pack == DocumentPack.OUTBOUND,
        )
    )
    if existing is not None:
        return existing

    document = CaseDocument(
        case_id=case_id,
        document_kind=DocumentKind.OTHER,
        pack=DocumentPack.OUTBOUND,
        # Nothing will validate it, so nothing may claim it was validated.
        validation_status=ValidationStatus.UPLOADED,
        filename=filename,
        content_type=content_type or "application/octet-stream",
        size_bytes=len(data),
        sha256=digest,
        sheet_names=list(info.sheet_names),
        total_rows=info.total_rows,
        data=data,
    )
    # The header row of a blank schedule cannot change once it has gone to the
    # taxpayer, and the completeness comparison needs it every time it runs.
    # Read once here rather than by reopening every outbound workbook on the
    # case each time that screen is opened. An unreadable file caches nothing
    # and is simply read again - see completeness._shapes.
    document.sheet_headers = completeness.cache_headers(document)
    session.add(document)
    await session.flush()
    return document


async def _link_outbound(
    session: AsyncSession,
    record: Correspondence,
    files: Sequence[OutboundFile],
) -> list[dict]:
    """Attaches each file to a letter, reporting the ones that could not be."""
    rejected: list[dict] = []
    linked = {link.document_id for link in await _attachment_links(session, record.id)}
    for filename, content_type, data in files:
        try:
            document = await _store_outbound(session, record.case_id, filename, content_type, data)
        except SpreadsheetError as error:
            rejected.append({"filename": filename, "reason": str(error)})
            continue
        if document.id in linked:
            continue
        session.add(CorrespondenceAttachment(correspondence_id=record.id, document_id=document.id))
        linked.add(document.id)
    await session.flush()
    return rejected


#: States that already mean the taxpayer has the request. Recording another
#: letter about one of these - a reminder, a correction - must not restate when
#: it went out or walk its progress backwards.
_REACHED_THE_TAXPAYER: frozenset[RequestStatus] = frozenset(
    {
        RequestStatus.SENT,
        RequestStatus.PARTIALLY_RECEIVED,
        RequestStatus.RECEIVED,
        RequestStatus.CLOSED,
    }
)


#: Kinds of recorded letter that open a request of their own.
#:
#: A follow-up is excluded on the enum's own reading of itself: it "chases what
#: that request asked for and did not get - the same items, named again". Opened
#: as a request it would restart the clock on its own date, which is the one
#: thing a chase must never do - the taxpayer's silence would be measured from
#: the day we complained about it.
_OPENS_A_REQUEST: tuple[CorrespondenceType, ...] = (
    CorrespondenceType.INFORMATION_REQUEST,
    CorrespondenceType.ADDITIONAL_REQUEST,
)


async def _open_request_on(session: AsyncSession, case_id: uuid.UUID) -> TaxpayerRequest | None:
    """The oldest request on this case that is still waiting on the taxpayer.

    Oldest, because a chase recorded today is chasing the ask that has been
    outstanding longest - and because the alternative, newest, would let a
    second request silence the first request's overdue rung.
    """
    return await session.scalar(
        select(TaxpayerRequest)
        .where(
            TaxpayerRequest.case_id == case_id,
            # Sent, and not yet everything. RECEIVED and CLOSED are answered;
            # DRAFT and APPROVED never went out, and a chase of a letter nobody
            # sent is a chase of nothing.
            TaxpayerRequest.status.in_((RequestStatus.SENT, RequestStatus.PARTIALLY_RECEIVED)),
            TaxpayerRequest.closed_at.is_(None),
        )
        .order_by(TaxpayerRequest.created_at)
        .limit(1)
    )


async def _request_behind(
    session: AsyncSession, record: Correspondence
) -> tuple[TaxpayerRequest | None, int | None]:
    """The request a recorded letter carries, opening one where it opened one.

    The gap this closes. Everything about the service standard - the day count,
    both reminder rungs, the decision at day 60, the caseload column that says
    who is waiting - hangs on a :class:`TaxpayerRequest`, and a request is only
    ever built by the review: raise the asks, finish the review, send the letter
    the platform drafts. An auditor who instead writes their own email and files
    it here got a correspondence row and nothing else, so a case with a request
    demonstrably out the door and sitting in its own sent list reported that
    nothing had been asked of the taxpayer, for as long as it took anybody to
    notice. Eighty-eight days, in the case that found this.

    That is rule 2 arriving through the letters: a clock that never ran and a
    taxpayer who answered on time are the same empty screen, and only one of
    them is the truth.

    Two shapes, because a letter that asks and a letter that chases are not the
    same fact:

    * An opening or additional request **opens** a request, dated from the
      email. It carries no itemised asks - nobody built any - and says so
      rather than reporting nothing outstanding, which would be the false pass
      one layer up.
    * A chase - a reminder or either escalation - **attaches** to the request it
      is chasing as the next rung that has not been satisfied. Opening one
      instead would date the ask to the day we chased it, and a taxpayer chased
      at day 21 would show as having been asked that morning.

    A chase with nothing to chase is left unlinked: the platform has no record
    of the ask it refers to, and inventing one would put a date on a letter
    nobody filed.
    """
    if record.request_id is not None or record.kind not in REQUEST_KINDS:
        return None, None

    if record.kind in CHASING_KINDS:
        chasing = await _open_request_on(session, record.case_id)
        if chasing is None:
            return None, None
        sent = await clocks.for_case(session, record.case_id)
        standing = next((c for c in sent if c.request_id == chasing.id), None)
        already = set(standing.reminders_sent) if standing else set()
        # The next unsent rung of the configured ladder, not of a pair written
        # here. This counted to two while the standard had two rungs, and an
        # escalation an auditor sent themselves would have satisfied nothing
        # from the third rung on - the ladder would have gone on reporting a
        # letter as overdue after it had gone out.
        step = next((rung for rung in Ladder.configured().rungs if rung.number not in already), None)
        return chasing, step.number if step else None

    request = TaxpayerRequest(
        case_id=record.case_id,
        request_number=await _next_request_number(session, record.case_id),
        status=RequestStatus.DRAFT,
        notes=(
            "Opened from an email the auditor recorded as sent. What it asked for is not "
            "itemised here - it is in the email itself."
        ),
    )
    # Stated rather than left unloaded. A request built here has no items and
    # never will, and reading the collection off a freshly added instance
    # lazy-loads from outside the session's greenlet - which is what happens
    # immediately, because marking it sent counts them.
    request.items = []
    session.add(request)
    await session.flush()
    return request, None


async def record_sent_correspondence(
    session: AsyncSession,
    case_id: uuid.UUID,
    *,
    kind: CorrespondenceType,
    subject: str,
    body: str,
    recipient: str,
    sent_at: datetime | None,
    files: Sequence[OutboundFile] = (),
    actor: str = "Auditor",
    draft_id: uuid.UUID | None = None,
) -> tuple[Correspondence, list[dict]]:
    """Records an email the auditor has already sent, and what went with it.

    The platform sends nothing and this does not pretend otherwise: it is the
    auditor's account of what the taxpayer was told, filed where the answers to
    it will be. Kept verbatim - no drafting, no reformatting and no check for
    internal vocabulary, because that guard exists to stop *the platform*
    putting flag codes into a letter, and this letter has already gone.

    Where the auditor started from a draft the platform composed, that draft
    *becomes* the sent letter rather than leaving an orphan beside a copy of
    itself. One email that went to the taxpayer is one row: two would mean the
    case file could not answer whether the wording was drafted here or typed,
    and an abandoned draft of a letter that was actually sent reads, on the
    screen, exactly like one that never went.
    """
    if draft_id is not None:
        record = await _send_draft(
            session,
            case_id,
            draft_id,
            subject=subject,
            body=body,
            recipient=recipient,
            sent_at=sent_at,
            actor=actor,
        )
    else:
        round_ = await resolve_round(session, case_id, None)
        record = Correspondence(
            case_id=case_id,
            kind=kind,
            status=CorrespondenceStatus.SENT,
            origin=CorrespondenceOrigin.RECORDED,
            round_number=round_.round_number if round_ else None,
            subject=subject.strip(),
            body=body,
            generated_body="",
            recipient=recipient.strip(),
            sent_at=sent_at or datetime.now(UTC),
            # The audit trail for a recorded letter is who filed it and when.
            # There is no composition to account for: nothing here was generated.
            provenance={"recorded_by": actor},
            auditor_edited=False,
        )
        session.add(record)
        await session.flush()

    # A letter the auditor wrote themselves still asks for something.
    #
    # Everything downstream reads the request, not the letter, so a recorded
    # email that carried no request left the case with nothing for the clock to
    # run on - and the reminders, the day count and the caseload column all
    # hang off that clock. Opened here, from the letter, so that filing what
    # you sent is enough.
    if record.request_id is None:
        carried_by, rung = await _request_behind(session, record)
        if carried_by is not None:
            record.request_id = carried_by.id
            if rung is not None:
                record.reminder_number = rung
            await session.flush()

    # The ask reached the taxpayer when the email did.
    #
    # Nothing used to say so. The request stayed at APPROVED however many
    # letters carrying it went out, and everything downstream reads the
    # request's state rather than the letter's: the completeness comparison
    # counts an unsent request's items as not asked for, the response clock
    # runs from `sent_at`, and the reminders hang off the clock. So an auditor
    # who did exactly the right thing - finish the review, send the letter,
    # record it - was told by the chase that "everything asked for on the
    # record has arrived", which was not true and was not even a claim about
    # the taxpayer: nothing had been counted. That is the false pass the
    # engine refuses one layer down, arriving through the letters instead.
    #
    # Only forwards, and only from the letter that carries the request. A
    # reminder on a request already sent says nothing new about when it went,
    # and a request the taxpayer has already answered is not un-answered by
    # another letter about it.
    if record.request_id is not None:
        carried = await session.get(TaxpayerRequest, record.request_id)
        if carried is not None and carried.status not in _REACHED_THE_TAXPAYER:
            await update_request_status(session, carried.id, RequestStatus.SENT, when=record.sent_at)

    rejected = await _link_outbound(session, record, files)
    await record_event(
        session,
        case_id=case_id,
        round_number=record.round_number,
        event_type=EventType.CORRESPONDENCE_RECORDED,
        title=f"{CORRESPONDENCE_LABELS[record.kind]} recorded as sent",
        detail={
            "subject": record.subject,
            "recipient": record.recipient,
            "attachments": len(await _attachment_links(session, record.id)),
            # Which of the two routes it took. An auditor reading the history
            # later cannot otherwise tell a letter this platform worded from
            # one they wrote themselves, and only the first is ours to answer
            # for.
            "wording": (
                "edited from the drafted letter"
                if record.origin is CorrespondenceOrigin.COMPOSED and record.auditor_edited
                else "the drafted letter, unchanged"
                if record.origin is CorrespondenceOrigin.COMPOSED
                else "written by the auditor"
            ),
        },
        actor=actor,
    )
    return record, rejected


async def _send_draft(
    session: AsyncSession,
    case_id: uuid.UUID,
    draft_id: uuid.UUID,
    *,
    subject: str,
    body: str,
    recipient: str,
    sent_at: datetime | None,
    actor: str,
) -> Correspondence:
    """Turns a composed draft into the record of what was sent.

    The origin stays COMPOSED because that is what happened: the platform wrote
    the first version. What changes is that it is now a statement about the
    past, and ``auditor_edited`` says whether the words that went out are the
    ones it generated - which is the question anyone auditing the audit asks.
    """
    record = await session.get(Correspondence, draft_id)
    if record is None or record.case_id != case_id:
        raise ValueError("No draft with that id is on this case.")
    if record.status is CorrespondenceStatus.SENT:
        raise ValueError("That letter is already recorded as sent.")
    if record.origin is not CorrespondenceOrigin.COMPOSED:
        raise ValueError("That letter is already a record of something sent, not a draft.")

    if subject.strip() != record.subject or body != record.generated_body:
        record.auditor_edited = True
    record.subject = subject.strip()
    record.body = body
    record.recipient = recipient.strip()
    record.sent_at = sent_at or datetime.now(UTC)
    record.status = CorrespondenceStatus.SENT
    record.updated_at = datetime.now(UTC)
    record.provenance = {**(record.provenance or {}), "recorded_by": actor}
    await session.flush()
    return record


async def record_taxpayer_reply(
    session: AsyncSession,
    case_id: uuid.UUID,
    *,
    subject: str,
    body: str,
    sender: str,
    received_at: datetime | None,
    actor: str = "Auditor",
) -> Correspondence:
    """Files what the taxpayer wrote back, verbatim.

    The other half of an exchange the case file only ever held one side of. An
    auditor pastes the reply in; nothing is drafted, reformatted or checked for
    internal vocabulary, because none of those guards is about somebody else's
    words.

    No attachments. Files that came with a reply go in through the documents
    tab, where they are classified, read and turned into datasets - the same
    path every other piece of evidence takes. A second, weaker route in would
    put a register on the case that no rule had looked at.
    """
    round_ = await resolve_round(session, case_id, None)
    record = Correspondence(
        case_id=case_id,
        kind=CorrespondenceType.TAXPAYER_REPLY,
        # SENT is the taxpayer's act, not ours. There is no draft of an email
        # somebody else wrote, and the statuses below SENT all describe a letter
        # working its way towards being sent by us.
        status=CorrespondenceStatus.SENT,
        origin=CorrespondenceOrigin.RECORDED,
        round_number=round_.round_number if round_ else None,
        subject=subject.strip(),
        body=body,
        generated_body="",
        # The column holds the other party either way: who a letter went to, or
        # who a reply came from.
        recipient=sender.strip(),
        sent_at=received_at or datetime.now(UTC),
        provenance={"recorded_by": actor, "direction": "from_taxpayer"},
        auditor_edited=False,
    )
    session.add(record)
    await session.flush()

    await record_event(
        session,
        case_id=case_id,
        round_number=record.round_number,
        event_type=EventType.CORRESPONDENCE_RECORDED,
        title="Reply from the taxpayer recorded",
        detail={"subject": record.subject, "from": record.recipient},
        actor=actor,
    )
    return record


async def add_correspondence_attachments(
    session: AsyncSession,
    case_id: uuid.UUID,
    correspondence_id: uuid.UUID,
    files: Sequence[OutboundFile],
) -> tuple[Correspondence | None, list[dict]]:
    """Adds files to a letter already on the record."""
    record = await session.get(Correspondence, correspondence_id)
    if record is None or record.case_id != case_id:
        return None, []
    return record, await _link_outbound(session, record, files)


async def remove_correspondence_attachment(
    session: AsyncSession, case_id: uuid.UUID, correspondence_id: uuid.UUID, document_id: uuid.UUID
) -> Correspondence | None:
    """Detaches one file, and discards it if no other letter enclosed it."""
    record = await session.get(Correspondence, correspondence_id)
    if record is None or record.case_id != case_id:
        return None

    await session.execute(
        delete(CorrespondenceAttachment).where(
            CorrespondenceAttachment.correspondence_id == correspondence_id,
            CorrespondenceAttachment.document_id == document_id,
        )
    )
    await session.flush()
    await _discard_unlinked_outbound(session, case_id, document_id)
    return record


async def delete_correspondence_record(
    session: AsyncSession, case_id: uuid.UUID, correspondence_id: uuid.UUID
) -> bool:
    """Removes a letter the auditor recorded, or a draft they never sent.

    Two things are deletable and one is not.

    A letter the auditor typed in themselves is their own note, and a note can
    be filed on the wrong case. A draft still sitting in the composer is a
    sentence somebody chose not to write; the auditor works one letter at a
    time there and has to be able to put down the one they decided against.

    What is never deletable is a letter the platform composed and the auditor
    then sent. That is two facts at once - a step the audit took, and what the
    taxpayer was actually told - and neither stops being true because we would
    word it differently now.
    """
    record = await session.get(Correspondence, correspondence_id)
    if record is None or record.case_id != case_id:
        return False
    auditors_own_note = record.origin is CorrespondenceOrigin.RECORDED
    unsent_draft = (
        record.origin is CorrespondenceOrigin.COMPOSED and record.status is CorrespondenceStatus.DRAFT
    )
    if not (auditors_own_note or unsent_draft):
        return False

    # A discarded draft leaves the history holding "drafted" and nothing else,
    # which reads as a letter that went out. Saying it was put down is the only
    # thing that closes it, and the row itself is about to be gone.
    if unsent_draft:
        await record_event(
            session,
            case_id=case_id,
            round_number=record.round_number,
            event_type=EventType.CORRESPONDENCE_UPDATED,
            title=f"{CORRESPONDENCE_LABELS[record.kind]} draft discarded, never sent",
            detail={"subject": record.subject, "version": record.version},
        )
    return await _delete_letter(session, case_id, record)


async def _delete_letter(session: AsyncSession, case_id: uuid.UUID, record: Correspondence) -> bool:
    """Drops the letter and any file nothing else encloses."""
    documents = [link.document_id for link in await _attachment_links(session, record.id)]
    await session.delete(record)
    await session.flush()
    for document_id in documents:
        await _discard_unlinked_outbound(session, case_id, document_id)
    return True


async def _discard_unlinked_outbound(
    session: AsyncSession, case_id: uuid.UUID, document_id: uuid.UUID
) -> None:
    """Deletes an outbound file no letter encloses any more.

    Scoped to outbound documents on purpose: everything else on the case is
    evidence, and evidence is never removed as a side effect of editing a
    letter.
    """
    still_linked = await session.scalar(
        select(func.count())
        .select_from(CorrespondenceAttachment)
        .where(CorrespondenceAttachment.document_id == document_id)
    )
    if still_linked:
        return
    document = await session.scalar(
        select(CaseDocument).where(
            CaseDocument.id == document_id,
            CaseDocument.case_id == case_id,
            CaseDocument.pack == DocumentPack.OUTBOUND,
        )
    )
    if document is not None:
        await session.delete(document)
        await session.flush()


async def draft_request_letter(
    session: AsyncSession, case_id: uuid.UUID, payload: S.DraftRequestBody
) -> Correspondence | None:
    """Composes a request letter from one taxpayer request's approved items.

    A second draft for the same request supersedes the first rather than
    editing it, so what was previously drafted stays on the record.
    """
    request = await session.get(TaxpayerRequest, payload.request_id)
    if request is None or request.case_id != case_id:
        return None
    header = await _case_header(session, case_id)
    if header is None:
        return None

    # Grouped by what is being asked for, then by what was said about it.
    #
    # The order was the item's uuid, which is random - so two asks about the
    # same register, made a minute apart, landed at opposite ends of the list
    # and the taxpayer read the letter as a jumble. There is no created_at on
    # the row to sort by, and this is the ordering the reader wants anyway: a
    # letter asking for three things about the purchase register says so in one
    # place. It is stable, which the uuid ordering was not.
    items = (
        (
            await session.execute(
                select(RequestItem)
                .where(RequestItem.request_id == request.id)
                .order_by(RequestItem.document_kind, RequestItem.description, RequestItem.id)
            )
        )
        .scalars()
        .all()
    )
    if not items:
        return None

    lines = []
    for item in items:
        scope = ""
        if item.recommendation_id is not None:
            recommendation = await session.get(EvidenceRecommendation, item.recommendation_id)
            if recommendation is not None:
                scope = recommendation.scope_note
        lines.append(
            corr.RequestLine(
                document_kind=item.document_kind,
                # Empty on a question: the letter lists those under their own
                # heading and the question itself is the line, so a label here
                # would print a document name above a sentence asking for none.
                kind_label=(
                    ""
                    if item.document_kind is None
                    else DOCUMENT_KIND_LABELS.get(item.document_kind, item.document_kind.value)
                ),
                description=item.description,
                period_from=item.period_from,
                period_to=item.period_to,
                transaction_refs=list(item.transaction_refs or []),
                scope_note=scope,
                is_question=item.ask_kind is AskKind.INFORMATION,
            )
        )

    # Whether the audit has asked this taxpayer for anything before. Counted
    # over the requests only: a completeness chase is a letter about the
    # request that preceded it, and letting one turn the first real request
    # letter into a "later" one made the opening ask of the audit arrive under
    # the heading of a follow-up.
    asked_before = await session.scalar(
        select(func.count(Correspondence.id)).where(
            Correspondence.case_id == case_id,
            Correspondence.request_id.is_not(None),
            Correspondence.request_id != request.id,
        )
    )
    # A later request is not a chase. The opening request says what the audit
    # needs to begin; this one asks for what the analysis turned out to need,
    # which nobody had a reason to ask for until it ran. Chasing what was
    # already asked for is FOLLOW_UP_REQUEST, and it is composed elsewhere -
    # from the completeness comparison, which is the only thing that knows what
    # is outstanding.
    kind = CorrespondenceType.ADDITIONAL_REQUEST if asked_before else CorrespondenceType.INFORMATION_REQUEST

    round_ = await resolve_round(session, case_id, None)
    # The deadline the taxpayer is actually given is the one in the letter, so
    # that is the one the request is measured against.
    if payload.due_at is not None:
        request.due_at = payload.due_at
    draft = corr.compose_information_request(
        header,
        lines,
        kind=kind,
        due_at=payload.due_at or request.due_at,
        request_number=request.request_number,
        round_number=round_.round_number if round_ else None,
        auditor_note=payload.auditor_note,
    )

    return await _store_draft(
        session,
        case_id=case_id,
        kind=kind,
        draft=draft,
        round_number=round_.round_number if round_ else None,
        request_id=request.id,
        due_at=payload.due_at or request.due_at,
        supersede_filter=Correspondence.request_id == request.id,
    )


#: Which of a taxpayer's answers shapes the sentence we write back, when they
#: gave more than one on the same item. Ordered by how much it changes what
#: should be said: a stated refusal changes the letter most, a passing mention
#: least.
_STANCE_PRIORITY = ("WITHHELD", "SENDING", "ANSWERED", "ADDRESSED")


def _already_said(item: completeness.Asked) -> str:
    """The stance to acknowledge for this item, where the taxpayer gave one."""
    stances = {answer.stance.value for answer in item.replies}
    return next((stance for stance in _STANCE_PRIORITY if stance in stances), "")


def _chase_lines(result: completeness.Completeness) -> list[corr.ChaseLine]:
    """What a chasing letter asks for, out of the completeness comparison.

    One builder for every letter that chases - the follow-up and both reminders
    - because the one thing a reminder must never get wrong is what is still
    outstanding. A second copy of this would drift from the first, and the
    letter that drifts is the one that goes out after two missed deadlines
    asking again for a register that arrived in August.

    Two states are deliberately never chased. An ask the checker could not
    decide is one it says so about, and a letter written from the platform's
    own uncertainty is one the auditor has to apologise for. An ask the taxpayer
    answered in writing has been answered; whether that answer holds is the
    audit, not a completeness chase.
    """
    columns: dict[str, list[str]] = {}
    where: dict[str, str] = {}
    #: Asks something arrived against that turned out to be another document,
    #: with the file named so the taxpayer can find it on their side.
    misfiled: dict[str, tuple[str, str]] = {}
    for gap in result.gaps:
        if not gap.ask_key:
            continue
        if gap.code is completeness.GapCode.COLUMNS_REMOVED:
            columns.setdefault(gap.ask_key, []).extend(gap.evidence)
        elif gap.code is completeness.GapCode.FIELDS_NOT_FOUND:
            # The same sentence in the letter as a schedule that came back
            # short, because to the taxpayer it is the same job: the file is
            # there and a column the analysis needs is not in it. Where it was
            # measured from is the auditor's business, and it is on the screen.
            columns.setdefault(gap.ask_key, []).extend(gap.evidence)
        elif gap.code is completeness.GapCode.SHEET_NOT_RETURNED and gap.evidence:
            where.setdefault(gap.ask_key, gap.evidence[0])
        elif gap.code is completeness.GapCode.WRONG_KIND and gap.evidence:
            misfiled.setdefault(gap.ask_key, (gap.evidence[0], gap.headline))

    lines: list[corr.ChaseLine] = []
    for item in result.asked:
        if item.state is completeness.AskState.MISSING:
            arrived = misfiled.get(item.key)
            if arrived is not None:
                filename, headline = arrived
                lines.append(
                    corr.ChaseLine(
                        what=item.what,
                        reason=corr.ChaseReason.WRONG_DOCUMENT,
                        arrived=filename,
                        # Read back off the headline the comparison wrote
                        # rather than composed again here: two sentences for
                        # one fact drift, and the screen and the letter would
                        # then disagree about what the file turned out to be.
                        reads_as=headline.partition("reads as ")[2],
                        already_said=_already_said(item),
                    )
                )
                continue
            lines.append(
                corr.ChaseLine(
                    what=item.what,
                    reason=corr.ChaseReason.NOT_RECEIVED,
                    already_said=_already_said(item),
                )
            )
        elif item.state is completeness.AskState.INCOMPLETE:
            lines.append(
                corr.ChaseLine(
                    what=item.what,
                    reason=corr.ChaseReason.RETURNED_SHORT,
                    columns=columns.get(item.key, []),
                    where=where.get(item.key) or ", ".join(item.answered_by),
                    already_said=_already_said(item),
                )
            )

    return lines


#: What the second reminder asks the corpus for.
#:
#: A question about an obligation, never an article number. The provision that
#: answers it is whatever the corpus holds for the period under audit, and a
#: number written here would be a citation nobody looked up - the numbering is
#: the Board's to change, and 64(1) and 64(2) were themselves amended in 2024.
#: Where the retrieval answers nothing, the letter carries no such paragraph,
#: which is the correct answer rather than a gap to be filled.
COOPERATION_QUERY = (
    "the taxable person's obligation to cooperate with an examination conducted by the "
    "Authority, and to provide the information, records and accounting documents "
    "requested during that examination"
)

#: How many provisions a reminder quotes. Two, because a letter that recites an
#: entire article is one nobody reads, and the obligation is stated in two
#: places - the duty itself, and the duty to hand over the files.
_PROVISIONS_QUOTED = 2


async def _cooperation_provisions(
    regulation: RegulationSource | None,
) -> list[corr.RetrievedProvision]:
    """The obligation to cooperate, as the corpus states it.

    Returns nothing where no corpus is configured, where the retrieval finds
    nothing, or where a hit carries no reference to quote it under. All three
    are the same answer to the letter: no such paragraph. Nothing is composed
    from parts to fill the space.
    """
    source = regulation or null_source()
    if not is_configured(source):
        return []
    hits = await source.search(COOPERATION_QUERY, top_k=_PROVISIONS_QUOTED)
    return [
        corr.RetrievedProvision(
            reference=hit.reference,
            text=hit.excerpt.strip(),
            citation_id=hit.citation_id,
        )
        for hit in hits
        if hit.reference and hit.excerpt.strip()
    ]


async def draft_reminder(
    session: AsyncSession,
    case_id: uuid.UUID,
    request_id: uuid.UUID,
    *,
    due_at: date | None = None,
    auditor_note: str = "",
    #: Where an executive rung's letter goes. The auditor supplies it: a finance
    #: officer's address is not a fact this platform holds about a company.
    recipient: str = "",
    regulation: RegulationSource | None = None,
) -> tuple[Correspondence | None, str]:
    """Drafts the letter for the rung that is next due on one request.

    The rung is derived rather than asked for. An auditor cannot send the
    escalation before the reminders, and a screen that let them pick would make
    that possible by mistyping; the next unsent rung is a fact the record
    already holds. Past the last rung there is no further letter - the auditor
    is asked to decide instead, which is the point of the standard.

    The two executive rungs go to somebody this platform holds no address for,
    so ``recipient`` is required for them and refused with a reason where it is
    missing. It is not asked for on the taxpayer rungs, whose address is on the
    case: demanding one there would be asking the auditor to retype what the
    platform already knows.

    Composed, never sent. It lands in the composer as a draft and travels the
    approval path every other letter travels. Nothing in this platform puts a
    letter in front of a taxpayer without a person approving it.

    The deadline defaults to the next rung's own date, so the letter and the
    standard agree without anybody retyping either.

    Returns the draft and, where none was composed, the reason - which is a
    real answer and says which of the four situations applies.
    """
    header = await _case_header(session, case_id)
    if header is None:
        return None, "This case has no taxpayer or period recorded, so no letter can be addressed."

    request = await session.get(TaxpayerRequest, request_id)
    if request is None or request.case_id != case_id:
        return None, "That request is not on this case."

    found = [c for c in await clocks.for_case(session, case_id) if c.request_id == request_id]
    if not found:
        return None, "That request has no response clock."
    standing = found[0]

    if standing.days is None:
        # The clock could not run, and a reminder that cannot say what it is
        # chasing against is one the taxpayer can dispute on its face.
        return None, standing.reason

    ladder = Ladder.configured()
    sent = set(standing.reminders_sent)
    step = next((rung for rung in ladder.rungs if rung.number not in sent), None)
    if step is None:
        return None, (
            "Every rung of the escalation has been sent on this request. What is left is the "
            "decision at the end of the standard, which is the auditor's to make."
        )
    if step.executive and not recipient.strip():
        return None, (
            f"{step.label} goes to {AUDIENCE_LABELS[step.audience]}, whose address is not on this "
            "case. Supply one and the letter will be drafted."
        )

    result = await completeness.assess(session, case_id)
    if result.not_run:
        return None, result.not_run
    lines = _chase_lines(result)
    if not lines:
        return None, (
            "Everything asked for on the record has arrived, and nothing came back short. "
            "There is nothing outstanding to remind them of."
        )

    # A gentle reminder carries no regulatory reference, and this is where that
    # is decided rather than in the composer. At the first rung the likeliest
    # cause is a letter that reached the wrong mailbox; opening a first chase
    # with a legal provision reads as a threat over an administrative slip, and
    # spends the escalation the later rungs need.
    #
    # Keyed on the tone rather than on the number, because the ladder is
    # configuration: a department that drops a gentle rung would otherwise
    # silently change which letter carries the provisions.
    provisions = await _cooperation_provisions(regulation) if step.tone is not Tone.GENTLE else []

    draft = corr.compose_reminder(
        header,
        lines,
        number=step.number,
        name=step.label,
        tone=step.tone,
        audience=step.audience,
        request_number=request.request_number,
        request_sent_on=standing.sent_on,
        previous_reminders=standing.reminders_on,
        due_at=due_at or standing.next_action_on,
        provisions=provisions,
        auditor_note=auditor_note,
    )
    record = await _store_draft(
        session,
        case_id=case_id,
        kind=_kind_for(step.tone),
        draft=draft,
        round_number=None,
        request_id=request_id,
        due_at=due_at or standing.next_action_on,
        reminder_number=step.number,
        recipient=recipient.strip(),
        # Superseding only an unsent draft of the same rung on the same
        # request. Two things it deliberately does not touch: the first
        # reminder, which was sent and is part of what the taxpayer was told,
        # and the same rung on another request - a case runs one clock per
        # request, and drafting for the second ask must not quietly discard the
        # letter still waiting to go on the first.
        supersede_filter=and_(
            Correspondence.reminder_number == step.number,
            Correspondence.request_id == request_id,
        ),
    )
    return record, ""


#: What a rung's letter is filed as, by the tone it was written in.
#:
#: The tone decides both, so they cannot disagree: a letter that reads as an
#: escalation and files as a follow-up would be findable under neither heading
#: an auditor looks for.
_KIND_FOR_TONE: dict[Tone, CorrespondenceType] = {
    Tone.GENTLE: CorrespondenceType.FOLLOW_UP_REQUEST,
    Tone.ESCALATION: CorrespondenceType.ESCALATION,
    Tone.EXECUTIVE: CorrespondenceType.EXECUTIVE_ESCALATION,
}


def _kind_for(tone: Tone) -> CorrespondenceType:
    return _KIND_FOR_TONE.get(tone, CorrespondenceType.FOLLOW_UP_REQUEST)


async def _request_on_case(
    session: AsyncSession, case_id: uuid.UUID, request_id: uuid.UUID
) -> TaxpayerRequest | None:
    request = await session.get(TaxpayerRequest, request_id)
    return request if request is not None and request.case_id == case_id else None


async def grant_extension(
    session: AsyncSession,
    case_id: uuid.UUID,
    request_id: uuid.UUID,
    payload: S.GrantExtensionBody,
    actor: str,
) -> tuple[TaxpayerRequest | None, str]:
    """Agrees a later date with the taxpayer, and moves every rung to match.

    A taxpayer who asked for two more weeks and was given them is not a
    non-responder. Escalating them anyway records nothing true, and eventually
    produces a determination about a silence that never happened.

    The reason is required beside the date. "Extended" with no account of it is
    not an audit trail, and the one question anybody asks afterwards is who
    agreed to this.
    """
    request = await _request_on_case(session, case_id, request_id)
    if request is None:
        return None, "That request is not on this case."
    if request.sent_at is None:
        return None, (
            "This request carries no sent date, so there is no period to extend. Record when it "
            "was sent first."
        )
    if payload.until <= datetime.now(UTC).date():
        return None, "An extension has to run to a date in the future."

    request.extension_until = payload.until
    request.extension_reason = payload.reason.strip()
    await record_event(
        session,
        case_id=case_id,
        round_number=None,
        event_type=EventType.CORRESPONDENCE_DRAFTED,
        title=f"Extension granted on request {request.request_number} to {payload.until.isoformat()}",
        detail={
            "request_number": request.request_number,
            "until": payload.until.isoformat(),
            "reason": request.extension_reason,
        },
        actor=actor,
    )
    await session.flush()
    return request, ""


async def defer_response_flag(
    session: AsyncSession,
    case_id: uuid.UUID,
    request_id: uuid.UUID,
    payload: S.DeferFlagBody,
    actor: str,
) -> tuple[TaxpayerRequest | None, str]:
    """Stops the flag interrupting, and changes nothing else.

    Not an extension and not a resolution. The state is untouched, the case
    keeps its place in the counts an audit manager reads, and the flag returns
    on the date given - which is the whole of what the auditor agreed to when
    they pressed "not now". A deferral that cleared the state would quietly
    resolve the thing it was only postponing, and the case would disappear from
    the screen that exists to stop that happening.
    """
    request = await _request_on_case(session, case_id, request_id)
    if request is None:
        return None, "That request is not on this case."
    if payload.until <= datetime.now(UTC).date():
        return None, "A deferral has to run to a date in the future."

    request.snoozed_until = payload.until
    request.snooze_reason = payload.reason.strip()
    await record_event(
        session,
        case_id=case_id,
        round_number=None,
        event_type=EventType.CORRESPONDENCE_DRAFTED,
        title=f"Response flag deferred on request {request.request_number} to {payload.until.isoformat()}",
        detail={
            "request_number": request.request_number,
            "until": payload.until.isoformat(),
            "reason": request.snooze_reason,
            # Recorded so nobody reading the history later mistakes a deferral
            # for a decision: the state it was deferred at is still the state.
            "state_unchanged": True,
        },
        actor=actor,
    )
    await session.flush()
    return request, ""


async def record_contact(
    session: AsyncSession,
    case_id: uuid.UUID,
    request_id: uuid.UUID,
    payload: S.RecordContactBody,
    actor: str,
) -> tuple[TaxpayerRequest | None, str]:
    """Records a contact that happened outside the platform.

    A telephone call is most of how this process actually runs, and a case file
    that holds only the letters is one where the auditor looks unresponsive and
    the taxpayer looks silent. Stored as correspondence, because the question
    the file has to answer is what has passed between us, and an answer split
    across two tables is one somebody has to assemble.

    Where a new date was agreed it is applied as an extension, because that is
    what it is. Where none was, the clock is untouched: a call that did not
    settle a date has not bought the taxpayer any time.
    """
    request = await _request_on_case(session, case_id, request_id)
    if request is None:
        return None, "That request is not on this case."

    record = Correspondence(
        case_id=case_id,
        request_id=request_id,
        kind=CorrespondenceType.TAXPAYER_REPLY,
        status=CorrespondenceStatus.SENT,
        origin=CorrespondenceOrigin.RECORDED,
        sent_at=datetime.combine(payload.occurred_on, datetime.min.time(), tzinfo=UTC),
        subject=f"Contact recorded - request {request.request_number}",
        body=payload.note.strip(),
        provenance={"recorded_by": actor, "channel": "outside_the_platform"},
    )
    session.add(record)

    if payload.new_date is not None:
        request.extension_until = payload.new_date
        request.extension_reason = payload.note.strip()

    await record_event(
        session,
        case_id=case_id,
        round_number=None,
        event_type=EventType.CORRESPONDENCE_RECORDED,
        title=f"Contact recorded on request {request.request_number}",
        detail={
            "request_number": request.request_number,
            "occurred_on": payload.occurred_on.isoformat(),
            "new_date": payload.new_date.isoformat() if payload.new_date else None,
        },
        actor=actor,
    )
    await session.flush()
    return request, ""


async def draft_completeness_follow_up(
    session: AsyncSession,
    case_id: uuid.UUID,
    payload: S.DraftFollowUpBody,
) -> tuple[Correspondence | None, str]:
    """Composes a follow-up from what the completeness comparison found outstanding.

    Returns the draft and, where none was composed, the reason - which is a
    real answer and the common one on a case where everything has arrived.

    Two states are deliberately never chased. An ask the checker could not
    decide is one it says so about, and a letter written from the platform's own
    uncertainty is one the auditor has to apologise for. An ask the taxpayer
    answered in writing has been answered; whether the answer holds is the
    audit, not a completeness chase.
    """
    header = await _case_header(session, case_id)
    if header is None:
        return None, "This case has no taxpayer or period recorded, so no letter can be addressed."

    result = await completeness.assess(session, case_id)
    if result.not_run:
        return None, result.not_run

    lines = _chase_lines(result)

    if not lines:
        return None, (
            "Everything asked for on the record has arrived, and nothing came back short. "
            "There is nothing outstanding to chase."
        )

    round_ = await resolve_round(session, case_id, None)
    draft = corr.compose_completeness_follow_up(
        header,
        lines,
        due_at=payload.due_at,
        round_number=round_.round_number if round_ else None,
        auditor_note=payload.auditor_note,
    )
    record = await _store_draft(
        session,
        case_id=case_id,
        kind=CorrespondenceType.FOLLOW_UP_REQUEST,
        draft=draft,
        round_number=round_.round_number if round_ else None,
        due_at=payload.due_at,
        # Superseding only its own predecessor. A follow-up composed from the
        # comparison is not a new version of the request letter that started the
        # round - that one asked for eleven things and this one chases three.
        supersede_filter=Correspondence.provenance["composed_from"].astext == "completeness_comparison",
    )
    return record, ""


async def draft_findings_letter(
    session: AsyncSession,
    case_id: uuid.UUID,
    payload: S.DraftFindingsBody,
    findings: list[S.FindingOut],
    outcome_id: uuid.UUID | None,
    outcome_version: int | None,
) -> Correspondence | None:
    """Composes the findings letter from confirmed findings only."""
    header = await _case_header(session, case_id)
    if header is None:
        return None

    chosen = findings
    if payload.finding_ids:
        wanted = set(payload.finding_ids)
        chosen = [f for f in findings if f.id in wanted]

    # Confirmed only, which is what this letter has always said it was and
    # never checked. `findings_for` returns every finding on the case, so a
    # potential issue an auditor was still thinking about - and anything they
    # marked as needing further investigation - went to the taxpayer as a
    # settled allegation. The enum has said since it was written that only
    # CONFIRMED reaches the report; this is the surface that was not reading it.
    confirmed = [f for f in chosen if f.status is FindingStatus.CONFIRMED]
    if chosen and not confirmed:
        return None

    draft = corr.compose_findings_communication(
        header,
        [
            corr.FindingLine(
                title=f.title,
                statement=f.statement,
                amount=f.amount,
                vat_impact=f.vat_impact,
                regulatory_reference=f.regulatory_reference,
            )
            for f in confirmed
        ],
        outcome_version=outcome_version,
        due_at=payload.due_at,
        auditor_note=payload.auditor_note,
    )

    return await _store_draft(
        session,
        case_id=case_id,
        kind=CorrespondenceType.FINDINGS_COMMUNICATION,
        draft=draft,
        round_number=None,
        outcome_id=outcome_id,
        due_at=payload.due_at,
        supersede_filter=Correspondence.kind == CorrespondenceType.FINDINGS_COMMUNICATION,
    )


async def _frame_letter(
    session: AsyncSession,
    case_id: uuid.UUID,
    kind: CorrespondenceType,
    draft: corr.Draft,
):
    """Asks a model to write the framing, and falls back if anything is off.

    The situation it is given is what makes tone possible at all: a first
    request to a taxpayer who has answered everything and a third after two
    missed deadlines should not read identically, and the only way a generator
    knows which it is writing is to be told.
    """
    from ..ai import drafting
    from ..observability import build_traced_llm_service

    case = await session.get(AuditCase, case_id)
    llm, _ = build_traced_llm_service()
    return await drafting.compose(
        draft,
        case_number=case.case_number if case else "",
        letter_type=CORRESPONDENCE_LABELS[kind],
        situation=await _situation(session, case_id),
        llm=llm,
    )


async def _situation(session: AsyncSession, case_id: uuid.UUID) -> str:
    """How this audit has actually gone, in a sentence.

    Deliberately factual: what was asked, what arrived, what is late. Nothing
    about the taxpayer's character, because a letter that characterises the
    recipient is one the platform should never have helped write.
    """
    requests = (
        (
            await session.execute(
                select(TaxpayerRequest).where(
                    TaxpayerRequest.case_id == case_id, TaxpayerRequest.sent_at.is_not(None)
                )
            )
        )
        .scalars()
        .all()
    )
    if not requests:
        return "Nothing has been requested from the taxpayer before now."

    today = datetime.now(UTC).date()
    overdue = [
        r
        for r in requests
        if r.due_at
        and r.due_at < today
        and any(item.status is RequestItemStatus.OUTSTANDING for item in r.items)
    ]
    answered = [r for r in requests if r.status in (RequestStatus.RECEIVED, RequestStatus.CLOSED)]

    parts = [f"{len(requests)} request(s) have been sent."]
    if answered:
        parts.append(f"{len(answered)} were answered in full.")
    if overdue:
        parts.append(f"{len(overdue)} passed their date with items still outstanding.")
    else:
        parts.append("Nothing is currently past its date.")
    return " ".join(parts)


async def _store_draft(
    session: AsyncSession,
    *,
    case_id: uuid.UUID,
    kind: CorrespondenceType,
    draft: corr.Draft,
    round_number: int | None,
    supersede_filter,
    request_id: uuid.UUID | None = None,
    outcome_id: uuid.UUID | None = None,
    due_at=None,
    reminder_number: int | None = None,
    #: Where the letter goes, where the auditor named somewhere the case does
    #: not already hold. Empty on everything addressed to the taxpayer.
    recipient: str = "",
) -> Correspondence:
    """Writes a new version, marking any earlier unapproved draft superseded."""
    previous = (
        (
            await session.execute(
                select(Correspondence).where(
                    Correspondence.case_id == case_id,
                    Correspondence.status != CorrespondenceStatus.SUPERSEDED,
                    # A record of what was actually sent is not a draft and is
                    # never replaced by one. Superseding it would rewrite what
                    # the taxpayer was told because we later worded it better.
                    #
                    # The test is the send date, not who did the wording. A
                    # draft the auditor edited and sent keeps its COMPOSED
                    # origin - that is the truth about where the words came
                    # from - so reading the origin here would have quietly
                    # superseded letters the taxpayer already has.
                    Correspondence.status != CorrespondenceStatus.SENT,
                    Correspondence.origin == CorrespondenceOrigin.COMPOSED,
                    supersede_filter,
                )
            )
        )
        .scalars()
        .all()
    )
    version = 1
    for record in previous:
        version = max(version, record.version + 1)
        record.status = CorrespondenceStatus.SUPERSEDED

    # A composed draft that trips the internal-vocabulary guard is a bug in the
    # composer, so the check is recorded rather than silently passed over.
    leaks = corr.internal_leaks(draft.body)
    provenance = dict(draft.provenance)
    provenance["internal_terms_check"] = "clean" if not leaks else f"flagged: {', '.join(leaks)}"

    # The framing is written by a model where one is available, around blocks it
    # cannot change. Every failure - no model, a rejected check, an empty
    # response - lands on the deterministic wording, which is still right and
    # still there.
    composition = await _frame_letter(session, case_id, kind, draft)
    provenance |= composition.as_provenance()

    record = Correspondence(
        case_id=case_id,
        request_id=request_id,
        outcome_id=outcome_id,
        kind=kind,
        status=CorrespondenceStatus.DRAFT,
        round_number=round_number,
        reminder_number=reminder_number,
        recipient=recipient,
        version=version,
        subject=draft.subject,
        body=composition.body,
        generated_body=composition.body,
        due_at=due_at,
        provenance=provenance,
    )
    session.add(record)
    await session.flush()

    await record_event(
        session,
        case_id=case_id,
        round_number=round_number,
        event_type=EventType.CORRESPONDENCE_DRAFTED,
        title=f"{CORRESPONDENCE_LABELS[kind]} drafted (version {version})",
        detail={
            "subject": draft.subject,
            "kind": kind.value,
            # In the auditor's words, not the composer's key. The history is
            # read by someone reconstructing why a letter went out, and
            # "completeness_comparison" is not an answer to that.
            "drafted_from": DRAFT_SOURCES.get(str(provenance.get("composed_from", "")), "the case record"),
            **provenance,
        },
    )
    return record


async def update_correspondence(
    session: AsyncSession, correspondence_id: uuid.UUID, payload: S.CorrespondenceUpdate
) -> Correspondence | None:
    """Saves the auditor's edits. The generated draft is kept for comparison."""
    record = await session.get(Correspondence, correspondence_id)
    if record is None:
        return None

    edited = False
    if payload.subject is not None and payload.subject != record.subject:
        record.subject = payload.subject
        edited = True
    if payload.body is not None and payload.body != record.body:
        record.body = payload.body
        edited = True
    if payload.due_at is not None:
        record.due_at = payload.due_at
    # The record of what was sent, corrected. Not an edit to a draft's wording,
    # so it does not mark the letter auditor-edited.
    if payload.recipient is not None:
        record.recipient = payload.recipient.strip()
    if payload.sent_at is not None:
        record.sent_at = payload.sent_at
    if edited:
        record.auditor_edited = True
    record.updated_at = datetime.now(UTC)

    approving = payload.status is CorrespondenceStatus.APPROVED
    if payload.status is not None:
        record.status = payload.status
    if approving:
        record.approved_by = payload.approved_by or "Auditor"
        record.approved_at = datetime.now(UTC)

    await session.flush()

    # Typing in a draft is not a step the audit took. The composer saves as the
    # auditor writes, so recording each save would fill the history with a
    # dozen "edited" lines for one letter and bury the two that matter: that it
    # was drafted, and that it went. What the auditor changed is carried by the
    # letter itself - it keeps the generated wording beside theirs - and the
    # record of sending says whether the words that went out were ours.
    #
    # An edit to a letter already on the record is different, and still logged:
    # correcting the address or the date on something the taxpayer received is
    # a change to a statement about the past.
    still_a_draft = (
        record.origin is CorrespondenceOrigin.COMPOSED and record.status is CorrespondenceStatus.DRAFT
    )
    if approving or not still_a_draft:
        await record_event(
            session,
            case_id=record.case_id,
            round_number=record.round_number,
            event_type=(EventType.CORRESPONDENCE_APPROVED if approving else EventType.CORRESPONDENCE_UPDATED),
            title=(
                f"{CORRESPONDENCE_LABELS[record.kind]} approved"
                if approving
                else f"{CORRESPONDENCE_LABELS[record.kind]} edited"
            ),
            detail={"version": record.version, "auditor_edited": record.auditor_edited},
            actor=record.approved_by or "Auditor",
        )
    return record


# ------------------------------------------------------------ findings
async def finding_attachment_links(session: AsyncSession, finding_id: uuid.UUID) -> list[FindingAttachment]:
    """The attachment rows for one finding, in the order they were added.

    Queried rather than read off the relationship, for the reason the letter
    attachments are: a record this request just created has nothing loaded on
    it, and touching a relationship lazily inside async code raises.
    """
    return list(
        (
            await session.execute(
                select(FindingAttachment)
                .where(FindingAttachment.finding_id == finding_id)
                .order_by(FindingAttachment.created_at)
            )
        )
        .scalars()
        .all()
    )


async def finding_attachments_for(
    session: AsyncSession, finding_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, list[S.FindingAttachmentOut]]:
    """The files behind several findings at once, without loading the files.

    Batched rather than asked per finding: the findings list is rebuilt on every
    refresh of the outcome, and a query pair per row turns a screen of twenty
    findings into forty round trips for information the auditor barely reads.
    """
    if not finding_ids:
        return {}
    links = list(
        (
            await session.execute(
                select(FindingAttachment)
                .where(FindingAttachment.finding_id.in_(list(finding_ids)))
                .order_by(FindingAttachment.created_at)
            )
        )
        .scalars()
        .all()
    )
    if not links:
        return {}
    rows = (
        await session.execute(
            select(
                CaseDocument.id,
                CaseDocument.filename,
                CaseDocument.size_bytes,
                CaseDocument.uploaded_at,
            ).where(CaseDocument.id.in_([link.document_id for link in links]))
        )
    ).all()
    found = {row.id: row for row in rows}

    out: dict[uuid.UUID, list[S.FindingAttachmentOut]] = {}
    for link in links:
        row = found.get(link.document_id)
        if row is None:
            continue
        out.setdefault(link.finding_id, []).append(
            S.FindingAttachmentOut(
                document_id=row.id,
                filename=row.filename,
                size_bytes=row.size_bytes,
                note=link.note,
                uploaded_at=row.uploaded_at,
            )
        )
    return out


async def _link_finding_documents(
    session: AsyncSession,
    record: Finding,
    document_ids: Sequence[uuid.UUID],
    *,
    replace: bool,
) -> None:
    """Points a finding at documents already on the case.

    Only ever a link. Nothing is uploaded here and nothing is copied - the
    evidence behind a finding is a document the taxpayer sent, sitting where it
    already sits, and a document id naming something on another case is dropped
    rather than linked: a finding must not cite a file this taxpayer never had.
    """
    links = await finding_attachment_links(session, record.id)
    wanted = list(dict.fromkeys(document_ids))
    if wanted:
        on_case = set(
            (
                await session.execute(
                    select(CaseDocument.id).where(
                        CaseDocument.case_id == record.case_id, CaseDocument.id.in_(wanted)
                    )
                )
            )
            .scalars()
            .all()
        )
        wanted = [document_id for document_id in wanted if document_id in on_case]

    if replace:
        keeping = [link for link in links if link.document_id in wanted]
        for link in links:
            if link not in keeping:
                await session.delete(link)
        links = keeping

    held = {link.document_id for link in links}
    for document_id in wanted:
        if document_id not in held:
            session.add(FindingAttachment(finding_id=record.id, document_id=document_id))
            held.add(document_id)
    await session.flush()


class NothingToConfirm(ValueError):
    """A finding was offered against a check that never looked at anything."""


async def _check_that_did_not_run(session: AsyncSession, case_id: uuid.UUID, code: str) -> str:
    """Why the named check could not run on this case, or "" if it ran.

    The validation screen writes a finding from a check by copying what the
    check said, which is right for a check that examined rows and wrong for one
    that did not: a rule missing a document reports the document it is missing,
    and that sentence went out to the taxpayer as "Observation: Requires Sales
    Invoice, which has not been provided." A limitation of the file, addressed
    to the taxpayer as an allegation about them.

    Rule 2 says a check that did not look never reports a pass. It does not
    report a finding either, and this is where that is enforced - in Python,
    against the stored result, rather than by the screen choosing not to offer
    the button.
    """
    if not code.strip():
        return ""
    result = await session.scalar(
        select(RuleResult)
        .join(InvestigationRound, InvestigationRound.id == RuleResult.round_id)
        .where(InvestigationRound.case_id == case_id, RuleResult.rule_code == code.strip())
        .order_by(InvestigationRound.round_number.desc())
        .limit(1)
    )
    if result is None or result.status is not RuleStatus.NOT_RUN:
        return ""
    return result.skipped_reason or result.summary or "No reason was recorded."


async def create_finding(session: AsyncSession, case_id: uuid.UUID, payload: S.FindingCreate) -> Finding:
    """Records a finding the auditor found themselves, against no flag.

    It carries no flag, no decision and no round the engine ran, because none
    of those exist - the audit saw something the rulebook does not look for.
    What it does carry is who wrote it and that they wrote it, so nothing
    downstream can present it as a measured result of a check.

    Refused where it names a check that did not run. An auditor is still free
    to find the same thing themselves and write it in their own words - what
    they cannot do is attribute it to a check that examined nothing, because
    the report and the letter both present such a finding as measured.
    """
    # The check a finding comes from is named separately from what it is about.
    # It used to arrive as the "related document or transaction", which is how
    # a registry code reached the findings screen and the report where the
    # finding was meant to say what it rests on. A reference that is itself a
    # check code - from a screen not yet sending it apart - is read as the check.
    source = payload.check_code.strip()
    related = payload.related_reference.strip()
    if not source and citing.is_check_code(related):
        source, related = related, ""
    blocked = await _check_that_did_not_run(session, case_id, source or related)
    if blocked:
        raise NothingToConfirm(
            f"{(source or related)} did not run on this case: {blocked} A check that "
            "could not look has found nothing to confirm. Ask the taxpayer for what it needs, or "
            "record what you found in your own words without naming this check."
        )
    # What it rests on: the auditor's citation where they gave one, otherwise
    # the article recorded for the check it came from, otherwise nothing.
    regulatory = payload.regulatory_reference.strip() or await citing.article_for(session, case_id, source)
    round_ = await resolve_round(session, case_id, None)
    record = Finding(
        case_id=case_id,
        flag_id=None,
        decision_id=None,
        origin=FindingOrigin.AUDITOR_ADDED,
        status=payload.status,
        # The round the case was on when it was written. Zero before any round
        # has run, which is a legitimate moment to notice something.
        round_number=round_.round_number if round_ else 0,
        title=payload.title.strip(),
        statement=payload.statement.strip(),
        rationale=payload.rationale.strip(),
        category=payload.category,
        period_from=payload.period_from,
        period_to=payload.period_to,
        related_reference=related,
        source_check=source,
        related_document_id=payload.related_document_id,
        amount=payload.amount,
        vat_impact=payload.vat_impact,
        regulatory_reference=regulatory,
        regulation_version_id=payload.regulation_version_id,
        regulation_article=payload.regulation_article.strip(),
        supporting_evidence=[line for line in payload.supporting_evidence if line.strip()],
        auditor_comment=payload.auditor_comment.strip(),
        # Nothing was seeded, so there is nothing the auditor has overridden.
        auditor_edited=False,
        created_by=payload.created_by or "Auditor",
    )
    session.add(record)
    await session.flush()

    if payload.attachment_document_ids:
        await _link_finding_documents(session, record, payload.attachment_document_ids, replace=False)

    await record_event(
        session,
        case_id=case_id,
        round_number=record.round_number,
        event_type=EventType.FINDING_EDITED,
        title=f"Finding added by the auditor: {record.title}",
        detail={
            "finding_id": str(record.id),
            "origin": record.origin.value,
            "status": record.status.value,
        },
        actor=record.created_by,
    )
    return record


async def delete_finding(session: AsyncSession, record: Finding) -> None:
    """Removes a finding the auditor wrote, and only the finding.

    Only an auditor-added one. A system-confirmed finding is the record of a
    decision somebody made on a flag, and removing it would leave the decision
    standing with nothing to show for it - that one is reversed by deciding the
    flag again, not by deleting the trail.

    The documents it cited are untouched. They are the taxpayer's, they were on
    the case before this finding and they stay on it after: deleting a finding
    is not a route to deleting evidence.
    """
    case_id, title, round_number = record.case_id, record.title, record.round_number
    await session.delete(record)
    await session.flush()
    await record_event(
        session,
        case_id=case_id,
        round_number=round_number,
        event_type=EventType.FINDING_EDITED,
        title=f"Auditor-added finding removed: {title}",
        detail={"deleted": True},
    )


async def update_finding(
    session: AsyncSession, finding_id: uuid.UUID, payload: S.FindingUpdate
) -> Finding | None:
    """The auditor's wording and figures win over anything the system seeded."""
    record = await session.get(Finding, finding_id)
    if record is None:
        return None

    # An omitted field means "leave it"; a field sent as null means "erase it".
    # The distinction is the request's own, not the value's: both arrive here as
    # None, and treating them alike is what made clearing one end of a period
    # silently do nothing while clearing both worked.
    sent = payload.model_fields_set

    for field in (
        "title",
        "statement",
        "rationale",
        "regulatory_reference",
        "regulation_article",
        "related_reference",
        "auditor_comment",
    ):
        value = getattr(payload, field)
        if value is not None:
            setattr(record, field, value)
    if payload.status is not None:
        record.status = payload.status
    if payload.supporting_evidence is not None:
        record.supporting_evidence = list(payload.supporting_evidence)
        # A JSON column assigned a list SQLAlchemy considers equal to the one it
        # holds would not be written; saying so explicitly removes the doubt.
        flag_modified(record, "supporting_evidence")
    # Not status: the column is not nullable, and there is no such thing as a
    # finding with no state. Sending it as null leaves it where it was.
    for field in (
        "category",
        "amount",
        "vat_impact",
        "period_from",
        "period_to",
        "related_document_id",
        "regulation_version_id",
    ):
        if field in sent:
            setattr(record, field, getattr(payload, field))

    # The flags stay, because they let a caller clear a figure without also
    # having to say what every other field should be.
    if payload.clear_amount:
        record.amount = None
    if payload.clear_vat_impact:
        record.vat_impact = None
    if payload.clear_period:
        record.period_from = record.period_to = None
    if payload.clear_category:
        record.category = None
    if payload.clear_regulation:
        record.regulatory_reference = ""
        record.regulation_version_id = None
        record.regulation_article = ""
    if payload.attachment_document_ids is not None:
        await _link_finding_documents(session, record, payload.attachment_document_ids, replace=True)

    record.auditor_edited = True
    record.updated_at = datetime.now(UTC)
    await session.flush()

    await record_event(
        session,
        case_id=record.case_id,
        round_number=record.round_number,
        event_type=EventType.FINDING_EDITED,
        title=f"Finding edited: {record.title or record.statement[:60]}",
        detail={"finding_id": str(record.id)},
    )
    return record


async def outcome_version_for(session: AsyncSession, outcome_id: uuid.UUID) -> int:
    """The version of the outcome a report was built from."""
    record = await session.get(InvestigationOutcome, outcome_id)
    return record.version if record else 0


def _asked_for(item: RequestItem) -> str:
    """What one item of a request asked for, named for the shape it is.

    An information ask carries no document kind, on purpose: a question about
    the Q3 transfer names no document, and inventing one so the column could
    stay non-nullable would put a file into the matching pass nobody asked for.
    This read the kind unconditionally and took `.value` off it to build the
    fallback label - and Python evaluates that fallback before the lookup it is
    a fallback for, so every case carrying a single information ask failed the
    whole audit report with an AttributeError.

    The question's own words are what such an item has, and they are what it
    asked for. Trimmed, because a request line is a line.
    """
    if item.document_kind is not None:
        return DOCUMENT_KIND_LABELS.get(item.document_kind, item.document_kind.value)
    asked = " ".join((item.description or "").split())
    if not asked:
        return "An information request"
    return asked if len(asked) <= 120 else f"{asked[:117]}..."


async def report_extras(session: AsyncSession, case_id: uuid.UUID, round_number: int | None = None) -> dict:
    """Case facts the report template asks for that live outside the outcome.

    For the round the outcome was finalized on, where the caller names one.
    The procedures line was drawn from the latest round whatever the outcome
    was built from, so a report drafted after a further round had been run
    counted checks the finalized outcome never saw.
    """
    letters = (
        (
            await session.execute(
                select(Correspondence)
                .where(
                    Correspondence.case_id == case_id,
                    Correspondence.status.in_((CorrespondenceStatus.APPROVED, CorrespondenceStatus.SENT)),
                )
                .order_by(Correspondence.created_at)
            )
        )
        .scalars()
        .all()
    )
    correspondence = [
        f"{CORRESPONDENCE_LABELS[letter.kind]} - {letter.subject} ({_letter_date(letter)})"
        for letter in letters
    ]

    # What the engine actually ran, named by rule category rather than by code.
    round_ = await resolve_round(session, case_id, round_number)
    procedures: list[str] = []
    if round_ is not None:
        rows = (
            await session.execute(
                select(RuleResult.category, func.count(RuleResult.id))
                .where(RuleResult.round_id == round_.id, RuleResult.status != RuleStatus.NOT_RUN)
                .group_by(RuleResult.category)
            )
        ).all()
        for category, count in sorted(rows, key=lambda r: r[0].value):
            label = category.value.replace("_", " ").lower()
            procedures.append(f"{count} {label} check(s) performed.")
    # What was asked for and what came back, for the template's documentation row.
    documents: list[str] = []
    requests = (
        (
            await session.execute(
                select(TaxpayerRequest)
                .where(TaxpayerRequest.case_id == case_id)
                .order_by(TaxpayerRequest.created_at)
            )
        )
        .scalars()
        .all()
    )
    for request in requests:
        items = (
            (await session.execute(select(RequestItem).where(RequestItem.request_id == request.id)))
            .scalars()
            .all()
        )
        for item in items:
            documents.append(
                f"{_asked_for(item)} - requested {request.request_number}, {item.status.value.lower()}"
            )

    attached = (
        (
            await session.execute(
                select(CaseDocument.filename)
                .where(CaseDocument.case_id == case_id, CaseDocument.superseded_by.is_(None))
                .order_by(CaseDocument.uploaded_at)
            )
        )
        .scalars()
        .all()
    )
    documents.extend(f"{name} - obtained" for name in attached)

    return {
        "correspondence": correspondence,
        "procedures": procedures,
        "documents": documents,
    }


# ------------------------------------------------- the spec's rulebook and log
async def exception_log(
    session: AsyncSession,
    case_id: uuid.UUID,
    *,
    phase: int | None = None,
    rerun: bool = True,
) -> S.ExceptionLogView:
    """The rulebook's view of a case: what fired, what passed, what cannot run.

    Re-runs by default, because the log is only as current as the last time the
    rules looked at the data, and a screen showing yesterday's exceptions
    against today's file is worse than one showing none. ``rerun=False`` reads
    the stored log without touching it, for callers that only need the auditor's
    dispositions.
    """
    wanted = Phase(str(phase)) if phase is not None else None

    if rerun:
        # On the basis the round ran on, not on the default. A round the auditor
        # told to proceed on unsettled readings produced the findings this
        # screen is showing; re-running it confirmed-only would show the
        # declines instead, so the auditor's own decision at the pre-flight
        # would have had no visible effect on the page they took it for.
        ctx = await build_rule_context(
            session, case_id, on_proposals=await ran_on_proposals(session, case_id)
        )
        ledger = await exception_log_service.rebuild(session, case_id, ctx, phase=wanted)
        found, result, held = ledger.exceptions, ledger.result, ledger.documents
        counts = ledger.counts()
        observed = ledger.observations
        covered = ledger.coverage
    else:
        found = await exception_log_service.read(session, case_id, phase=wanted)
        result, held, counts, observed, covered = None, set(), {}, [], []

    book = rulebook()
    issues = consolidate(found)
    explains = _explains(issues, observed, book)
    rested = _rested(result)
    view = S.ExceptionLogView(
        phase=phase,
        documents_held=sorted(held, key=lambda kind: kind.value),
        observations=[S.DocumentObservationOut.model_validate(o.as_dict()) for o in observed],
        coverage=[_coverage_out(document) for document in covered],
        issues=[_issue_out(issue, explains, rested) for issue in issues],
        exceptions=[
            S.SpecExceptionOut.model_validate(row, from_attributes=True)
            for row in exception_log_service.for_display(found)
        ],
        counts=counts,
    )
    if result is None:
        return view

    view.pending = [
        S.PendingRuleOut(
            rule_id=waiting.rule_id,
            domain=waiting.domain,
            severity=waiting.severity,
            formula=getattr(book.get(waiting.rule_id), "formula", ""),
            waiting_for=list(waiting.waiting_for),
            needs_all=waiting.needs_all,
            unreadable=dict(waiting.unreadable),
        )
        for waiting in result.pending
    ]
    view.outcomes = [
        S.RuleOutcomeOut(
            rule_id=outcome.rule_id,
            domain=rule.domain,
            phase=int(rule.phase.value),
            severity=rule.severity,
            formula=rule.formula,
            tolerance=rule.tolerance.describe(),
            status=outcome.status,
            evaluated=outcome.evaluated,
            exceptions=outcome.count,
            metrics={key: str(value) for key, value in outcome.metrics.items()},
            skipped_reason=outcome.skipped_reason,
            qualified_by=list(outcome.qualified_by),
            rested_on=list(readings.what_was_trusted(outcome.rested_on)),
        )
        for outcome in result.outcomes
        if (rule := book.get(outcome.rule_id)) is not None
    ]
    blocking_ids = {row.id for row in exception_log_service.Ledger(found, result, held).blocking}
    view.blocking = [row for row in view.exceptions if row.id in blocking_ids]
    return view


async def decide_exception(
    session: AsyncSession,
    case_id: uuid.UUID,
    exception_id: uuid.UUID,
    payload: S.ExceptionUpdate,
    *,
    actor: str = "",
) -> S.SpecExceptionOut | None:
    """Records what the auditor decided about one exception."""
    found = await exception_log_service.set_status(
        session,
        exception_id,
        status=payload.status,
        owner=payload.owner,
        note=payload.note,
        actor=actor or payload.owner,
    )
    if found is None or found.case_id != case_id:
        return None

    # The judgement, not the rule. What the engine found was recorded when it
    # ran; that an auditor looked at it and accepted it with a reason is a
    # different fact, and it is the one a reviewer is there to check.
    await record_event(
        session,
        case_id=case_id,
        round_number=None,
        event_type=EventType.EXCEPTION_DECIDED,
        title=f"{found.rule_id} {humanised_status(payload.status)}",
        detail={
            "rule": found.rule_id,
            "status": payload.status.value,
            # The reason is the disposition. An acceptance without one is not a
            # decision anybody can review, and the history is where it is read.
            "reason": payload.note or "",
            "reference": found.evidence_ref or "",
        },
        actor=actor or payload.owner or "Auditor",
    )
    return S.SpecExceptionOut.model_validate(found, from_attributes=True)


def humanised_status(status) -> str:
    """The disposition as a sentence rather than a token."""
    return str(getattr(status, "value", status)).lower().replace("_", " ")


def _coverage_out(found: DocumentCoverage) -> S.DocumentCoverageOut:
    """What one document supplied, as the API states it.

    Ordered so the gaps come first: a field the file did not carry is the part
    an auditor can do something about, and burying it under nine that were fine
    is how a partial file reads as a complete one.
    """
    ordered = [*found.missing, *found.carried]
    return S.DocumentCoverageOut(
        document=found.document,
        rows=found.rows,
        headline=found.headline(),
        fields=[
            S.FieldCoverageOut(
                name=entry.name,
                type=entry.type,
                required=entry.required,
                state=str(entry.state),
                populated=entry.populated,
                rows=entry.rows,
                statement=entry.statement(),
                costs=list(entry.costs),
            )
            for entry in ordered
        ],
        extra_columns=list(found.extra_columns),
    )


def _explains(
    issues: Sequence[ConsolidatedIssue], limitations: Sequence[object], book: Rulebook
) -> dict[str, list[str]]:
    """What the file's own limitations say about each issue on the log.

    An issue whose rule fires because of what the file is, rather than what the
    taxpayer did, is shown with that explanation on it. More than one can apply
    - a scrubbed identifier is why the rule fired at all, a negative register is
    why its amounts read the way they do - so they accumulate rather than the
    last one winning.

    This used to read the observation's own list of rule ids, which is the half
    of the problem that could not be fixed by keeping the list better: the
    all-negative register explains any finding that reports a figure, and which
    findings those are is decided when the finding is made. So the selection is
    asked for per issue, through the same function the two rule registries use,
    and an issue is matched on the documents its rule actually read - by
    document for a spec rule, by dataset for a rulebook one, because the two
    registries name their inputs differently and a map between them would be
    one more thing to keep in step.
    """
    explains: dict[str, list[str]] = {}
    for issue in issues:
        spec_rule = book.get(issue.rule_id)
        rulebook_rule = get_rule(issue.rule_id)
        for limitation in qualifies_for(
            limitations,
            rule_id=issue.rule_id,
            documents=spec_rule.required_documents if spec_rule is not None else frozenset(),
            datasets=rulebook_rule.spec.requires if rulebook_rule is not None else frozenset(),
            reports_a_figure=issue.exposure is not None,
        ):
            said = explains.setdefault(issue.key, [])
            if limitation.consequence not in said:
                said.append(limitation.consequence)
    return explains


def _rested(result) -> dict[str, list[str]]:
    """What each rule of one run read that nobody had settled, by rule id.

    Read off the run rather than out of storage, because this view re-runs the
    rulebook every time it is asked - so the record of what the checks rested on
    has to come from the run the issues on screen came out of. A stored one
    would belong to a different run, on a different basis, and would be read as
    though it belonged to this one.
    """
    if result is None:
        return {}
    return {
        outcome.rule_id: list(readings.what_was_trusted(outcome.rested_on))
        for outcome in result.outcomes
        if outcome.rested_on
    }


def _issue_out(
    issue: ConsolidatedIssue,
    explains: dict[str, list[str]] | None = None,
    rested: dict[str, list[str]] | None = None,
) -> S.ConsolidatedIssueOut:
    """One consolidated cause, as the API states it."""
    return S.ConsolidatedIssueOut(
        key=issue.key,
        rule_id=issue.rule_id,
        domain=issue.domain,
        severity=issue.severity,
        phase=issue.phase,
        description=issue.description,
        headline=issue.headline(),
        fault=fault_of(issue.rule_id),
        example=issue.example,
        remediation=issue.remediation,
        required_documents=list(issue.required_documents),
        document_kind=issue.document_kind,
        count=issue.count,
        exposure=issue.exposure,
        priced=issue.priced,
        status=issue.status,
        open_count=issue.open_count,
        owners=list(issue.owners),
        still_present=issue.still_present,
        unconfirmed_reason=issue.unconfirmed_reason,
        qualified_by=list((explains or {}).get(issue.key, ())),
        # By rule rather than by issue key: what a check rested on is a
        # property of the check, and consolidation groups several findings of
        # one rule into one cause. Every cause from that rule rested on the
        # same reading, because the rule read it once.
        rested_on=list((rested or {}).get(issue.rule_id, ())),
        references=list(issue.references),
        member_ids=[m.id for m in issue.members],
        # Every member on a line, or none listed: a cause some of whose
        # findings are about no line is not the same lines as anything.
        line_ids=(
            sorted({str(m.row_id) for m in issue.members})
            if issue.members and all(m.row_id is not None for m in issue.members)
            else []
        ),
    )


async def decide_issue(
    session: AsyncSession,
    case_id: uuid.UUID,
    key: str,
    payload: S.IssueDecision,
) -> S.ConsolidatedIssueOut | None:
    """Applies one decision to every transaction under one cause.

    The decision is the auditor's judgement about the cause, so it is recorded
    against each row it covers rather than against the group - the exception
    log stays the record, and re-running the rules still preserves it row by
    row.
    """
    stored = await exception_log_service.read(session, case_id)
    issues = {issue.key: issue for issue in consolidate(stored)}
    issue = issues.get(key)
    if issue is None:
        return None

    for member in issue.members:
        await exception_log_service.set_status(
            session,
            member.id,
            status=payload.status,
            owner=payload.owner,
            note=payload.note,
            actor=payload.owner,
        )
    # One line for the cause, not one per row. The decision was made once about
    # one thing; writing it out 156 times would bury the other four decisions
    # the auditor made that day.
    await record_event(
        session,
        case_id=case_id,
        round_number=None,
        event_type=EventType.EXCEPTION_DECIDED,
        title=f"{issue.rule_id} {humanised_status(payload.status)}",
        detail={
            "rule": issue.rule_id,
            "status": payload.status.value,
            "reason": payload.note or "",
            "transactions": len(issue.members),
            "cause": issue.headline(),
        },
        actor=payload.owner or "Auditor",
    )

    refreshed = {i.key: i for i in consolidate(await exception_log_service.read(session, case_id))}
    settled = refreshed.get(key)
    return _issue_out(settled) if settled else None
