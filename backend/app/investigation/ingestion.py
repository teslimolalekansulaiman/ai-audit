"""Turning uploaded workbooks into versioned, queryable datasets.

Parsing happens on attachment, so every later round reads the same normalised
rows rather than re-reading a spreadsheet. Each parse produces a new dataset
version; earlier versions stay, because rounds are pinned to the version they
analysed.

A dataset is built from *every* worksheet assigned to its kind, not from one
file. An auditor who attaches twelve monthly sales registers gets one sales
dataset spanning the year, and the rules see a single population - which is what
makes a reconciliation against an annual return mean anything. The worksheets
that went into a version are recorded on it, so any figure can be traced back to
the file and tab it came from.
"""

import hashlib
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime
from decimal import Decimal
from typing import NamedTuple

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ..ai.sheet_reader import supports
from ..domain.documents import DocumentKind, ValidationStatus
from ..domain.money import money, quantise, total
from ..ingest import (
    VERIFIABLE,
    Consistency,
    classify_workbook,
    compatible,
    judge,
    parse_customs_register,
    parse_register,
    parse_vat_return,
    read_by_its_columns,
)
from ..ingest.statements import parse_bank_statement, parse_trial_balance
from ..ingest.workbook import read_sheet
from ..models import AuditCase, CaseDocument
from . import taxpayer_names
from .enums import REGISTER_DATASETS, ClassifiedBy, DatasetKind, ParseStatus
from .models import (
    BankLine,
    ColumnMapping,
    CustomsDeclarationLine,
    Dataset,
    EvidenceRow,
    LedgerAccount,
    PackSheet,
    RegisterRow,
    VatReturnBox,
)
from .sheet_reading import SheetReader, read_kinds, recorded, settles

#: Which parsed dataset a document kind produces. Kinds absent from this map are
#: stored and listed but enable no dataset-specific rules yet.
DOCUMENT_TO_DATASET: dict[DocumentKind, DatasetKind] = {
    DocumentKind.VAT_RETURN: DatasetKind.VAT_RETURN,
    DocumentKind.SALES_REGISTER: DatasetKind.SALES_REGISTER,
    DocumentKind.PURCHASE_REGISTER: DatasetKind.PURCHASE_REGISTER,
    DocumentKind.SALES_INVOICE: DatasetKind.SALES_INVOICE,
    DocumentKind.PURCHASE_INVOICE: DatasetKind.PURCHASE_INVOICE,
    DocumentKind.TRIAL_BALANCE: DatasetKind.TRIAL_BALANCE,
    DocumentKind.GENERAL_LEDGER: DatasetKind.GENERAL_LEDGER,
    DocumentKind.BANK_STATEMENT: DatasetKind.BANK_STATEMENT,
    DocumentKind.POS_REPORT: DatasetKind.POS_REPORT,
    DocumentKind.CUSTOMS_IMPORT: DatasetKind.CUSTOMS_IMPORT,
    DocumentKind.CUSTOMS_EXPORT: DatasetKind.CUSTOMS_EXPORT,
    DocumentKind.TAXPAYER_IMPORTS: DatasetKind.TAXPAYER_IMPORTS,
    DocumentKind.TAXPAYER_EXPORTS: DatasetKind.TAXPAYER_EXPORTS,
    DocumentKind.EXEMPT_PURCHASES: DatasetKind.EXEMPT_PURCHASES,
    DocumentKind.REVERSE_CHARGE_PURCHASES: DatasetKind.REVERSE_CHARGE_PURCHASES,
}


#: Row numbers are offset by this per source sheet, so a line in the fourth
#: workbook never collides with a line in the first.
_ROW_BLOCK = 1_000_000

#: What an invoice extract carries, under the canonical names the rest of the
#: engine reads. The date, VAT and counterparty were added for the line-level
#: comparison in `app/rules/transactions.py`: matching a register against
#: invoices on the reference alone answers which documents are missing and
#: nothing about whether the ones present agree. Absent columns stay absent -
#: an extract with no VAT column produces no VAT, and the comparison reports
#: that it could not test VAT rather than that VAT disagreed.
_INVOICE_ALIASES: dict[str, tuple[str, ...]] = {
    "invoice_number": ("invoice number", "invoice no", "invoice"),
    "tax_treatment": ("tax treatment", "treatment", "vat treatment"),
    "evidence_reference": ("evidence reference", "evidence", "proof", "customs declaration"),
    "amount_excl_vat": ("amount excl vat", "amount", "net amount", "taxable amount"),
    "vat_amount": ("vat amount", "vat", "tax amount", "vat charged"),
    "invoice_date": ("invoice date", "date", "document date", "issue date"),
    "counterparty_name": (
        "counterparty",
        "counterparty name",
        "customer",
        "customer name",
        "supplier",
        "supplier name",
    ),
}

#: Header aliases for evidence sheets, which are simpler than the registers.
_EVIDENCE_ALIASES: dict[DatasetKind, dict[str, tuple[str, ...]]] = {
    # Both invoice sides read the same way. The purchase side previously had no
    # aliases at all, so a purchase invoice extract parsed into rows carrying
    # nothing the rules could name - and every comparison that needed it
    # reported the source absent when the file was sitting right there.
    DatasetKind.SALES_INVOICE: _INVOICE_ALIASES,
    DatasetKind.PURCHASE_INVOICE: _INVOICE_ALIASES,
    DatasetKind.TRIAL_BALANCE: {
        "account_code": ("account code", "code", "account"),
        "account_name": ("account name", "name", "description"),
        "category": ("category", "type", "classification"),
        "debit": ("debit", "dr"),
        "credit": ("credit", "cr"),
    },
}


#: Evidence columns that carry money, and so are read through the same parser a
#: register's cells are. Everything else is left as written: an account code is
#: an identifier, and 4000 becoming 4000.00 would stop it matching anything.
_EVIDENCE_FIGURES: dict[DatasetKind, frozenset[str]] = {
    DatasetKind.SALES_INVOICE: frozenset({"amount_excl_vat", "vat_amount"}),
    DatasetKind.PURCHASE_INVOICE: frozenset({"amount_excl_vat", "vat_amount"}),
    DatasetKind.TRIAL_BALANCE: frozenset({"debit", "credit"}),
}


def evidence_value(kind: DatasetKind, field: str, value: object) -> str:
    """One evidence cell as it is stored.

    A figure is normalised here rather than where it is read, so every rule
    against every evidence type gets the same treatment a register already
    gets - separators, currency symbols and accounting brackets removed. A
    trial balance exported the ordinary way used to reach the rules as
    "61,000,000.00" and raise on the first arithmetic done to it.

    A figure that will not parse is stored as written. It is the auditor's
    document and the text is evidence of what arrived; the rules report it
    as unreadable rather than guessing at it.
    """
    if field in _EVIDENCE_FIGURES.get(kind, frozenset()):
        parsed = money(value)
        if parsed is not None:
            return str(parsed)
    return str(value)


async def _next_version(session: AsyncSession, case_id: uuid.UUID, kind: DatasetKind) -> int:
    result = await session.execute(
        select(Dataset.version).where(Dataset.case_id == case_id, Dataset.kind == kind)
    )
    versions = [row for row in result.scalars()]
    return (max(versions) + 1) if versions else 1


def _match_evidence_headers(headers: list[object], kind: DatasetKind) -> dict[str, int]:
    from ..ingest.mapping import normalise_header

    aliases = _EVIDENCE_ALIASES.get(kind, {})
    mapping: dict[str, int] = {}
    for index, header in enumerate(headers):
        cleaned = normalise_header(header)
        if not cleaned:
            continue
        for field, options in aliases.items():
            if field in mapping:
                continue
            if any(
                cleaned == normalise_header(option) or normalise_header(option) in cleaned
                for option in options
            ):
                mapping[field] = index
                break
    return mapping


async def sheets_for(
    session: AsyncSession, case_id: uuid.UUID, kind: DocumentKind
) -> list[tuple[PackSheet, CaseDocument]]:
    """Every confirmed, included worksheet assigned to a kind, in attachment order.

    Confirmation is a condition of being read at all. A sheet the auditor has
    not yet named contributes nothing rather than contributing on the strength
    of a detection nobody looked at - which is the difference between a pack
    whose contents are known and one whose contents were guessed.
    """
    rows = (
        await session.execute(
            select(PackSheet, CaseDocument)
            .join(CaseDocument, CaseDocument.id == PackSheet.document_id)
            .where(
                PackSheet.case_id == case_id,
                PackSheet.document_kind == kind,
                PackSheet.included.is_(True),
                PackSheet.confirmed_at.is_not(None),
                CaseDocument.superseded_by.is_(None),
            )
            # Files attached in one request share a timestamp to the
            # microsecond, so the filename settles the order - which reads
            # correctly for the way periods are usually named, and is at least
            # stable for everything else.
            .order_by(CaseDocument.uploaded_at, CaseDocument.filename, PackSheet.position)
        )
    ).all()
    return [(sheet, document) for sheet, document in rows]


def _name(kind: DocumentKind | None) -> str:
    return "unknown" if kind is None else kind.value.replace("_", " ").lower()


def _alternatives(found, stated_kind: DocumentKind | None) -> list[dict]:
    """The readings on offer, so a held sheet names both sides of the argument.

    A contradicted expectation is one of the choices even when it scored nothing
    -- it is what somebody thought the file was, and the auditor is being asked
    to settle exactly that.
    """
    options = [{"document_kind": kind.value, "confidence": score} for kind, score in found.alternatives]
    listed = {option["document_kind"] for option in options} | {found.kind.value if found.kind else None}
    if stated_kind is not None and stated_kind.value not in listed:
        options.append({"document_kind": stated_kind.value, "confidence": 0.0})
    return options


class CardVerdict(NamedTuple):
    """What a sheet dropped on a card was found to be, against the card."""

    contradicted: bool
    unsupported: bool
    reason: str
    #: What the sheet reads as instead, where it is contradicted.
    suggests: DocumentKind | None = None

    @property
    def held(self) -> bool:
        return self.contradicted or self.unsupported


def _against_the_card(data: bytes, found, stated_kind: DocumentKind) -> CardVerdict:
    """Whether a sheet dropped on a card is that kind: (contradicted, unsupported, why, instead).

    The judgement the consistency check applies when a kind is confirmed later -
    :func:`app.ingest.judge` on the scores the detection already produced, then
    :func:`app.ingest.read_by_its_columns` where the headings placed nothing - so
    the card a file is dropped on and the confirmation cannot disagree about one
    sheet. They used to: the upload held a sheet wherever the detection was
    confident about anything else, with no margin, and held one the headings
    could not place even where the kind's own parser read it.

    A kind with no expected layout is checked the way it always was: only a
    confident reading of something else holds it.
    """
    if stated_kind not in VERIFIABLE:
        if found.confident and not compatible(stated_kind, found.kind):
            return CardVerdict(
                True,
                False,
                f"Filed as {_name(stated_kind)}, but reads as a {_name(found.kind)}: "
                f"{found.reason}. Choose which it is.",
                found.kind,
            )
        return CardVerdict(False, False, found.reason)

    report = judge(found.scored, stated_kind)
    by_its_columns = None
    if report.verdict is Consistency.UNSUPPORTED:
        _, rows = read_sheet(data, found.sheet_name)
        by_its_columns = read_by_its_columns(found.sheet_name, rows, found.scored, stated_kind)
        report = by_its_columns or report

    if report.verdict is Consistency.CONTRADICTED:
        other = found.scored.get(report.suggests, (0.0, ""))[1]
        return CardVerdict(
            True,
            False,
            f"Filed as {_name(stated_kind)}, but reads as a {_name(report.suggests)}: {other}. "
            "Choose which it is.",
            report.suggests,
        )
    if report.verdict is Consistency.UNSUPPORTED:
        return CardVerdict(
            False,
            True,
            f"Filed as {_name(stated_kind)}, but nothing in this sheet's columns says it is one. "
            f"{found.reason or 'No expected column matched.'}",
        )
    if by_its_columns is not None:
        return CardVerdict(False, False, f"Filed as {_name(stated_kind)}. {by_its_columns.reason}")
    # Filed as stated. Where the detection also reads it as something else,
    # that is said beside it rather than acted on: the auditor chose the card.
    if found.kind is not None and not compatible(stated_kind, found.kind):
        return CardVerdict(
            False,
            False,
            f"Filed as {_name(stated_kind)}. Its headings read nearly as well as a "
            f"{_name(found.kind)} ({found.reason}) - change it if that is what it is.",
        )
    return CardVerdict(False, False, found.reason)


def _what_the_headings_said(found, verdict: CardVerdict) -> str:
    """The headings' half of a hold, without the question the hold asked."""
    if verdict.contradicted and verdict.suggests is not None:
        said = found.scored.get(verdict.suggests, (0.0, ""))[1]
        return f"Its headings read as a {_name(verdict.suggests)}" + (f" ({said})" if said else "")
    return "Nothing in its headings says what it is"


def _sentence(text: str) -> str:
    """A model's reason as a sentence: it may or may not have ended one."""
    text = text.strip()
    return text if text.endswith((".", "!", "?")) else f"{text}."


async def attach_document(
    session: AsyncSession,
    document: CaseDocument,
    *,
    stated_kind: DocumentKind | None = None,
    reader: SheetReader | None = None,
) -> list[PackSheet]:
    """Records what each worksheet of a newly attached workbook is.

    With no kind stated the sheets are classified, which is how an auditor can
    drop whatever the taxpayer sent and have the engine work out what it holds.

    A stated kind is an *expectation*, not a reading: it comes from the pack
    card the file was dropped on, or from the request item it answers - which
    means the taxpayer chose the file and nobody on this side has looked at it.

    So the expectation has to be supported by the sheet, not merely escape being
    contradicted by it. Two things hold a sheet for a person:

    * the detection is confident and reads it as something else, or
    * the sheet's own columns say nothing that supports the card it was dropped
      on, measured at the same bar :func:`check_consistency` uses.

    The second is the one that used to pass. A VAT return whose tab is named
    "Sheet1" reads as nothing in particular - the words "sales" and "purchases"
    in its box descriptions score the two registers equally and neither wins -
    so no confident reading contradicted the card and it was filed as a sales
    register in silence. A weak detection protected nobody, which is the wrong
    way round: a drop target is a guess about a file nobody has opened, and it
    is exactly when the engine cannot see what a file is that the guess needs
    checking rather than trusting.

    Only where there was something to check against. A kind with no structural
    signature - a contract, a payment confirmation - is filed as stated, because
    inventing a shape for it would block legitimate uploads.

    Stating the kind *is* the choosing, so those sheets are confirmed here and
    are readable immediately - asking someone to confirm the type they just
    selected is ceremony, not control. A detected kind is only ever a proposal:
    it is recorded, shown with its reason, and contributes to nothing until a
    person accepts it.

    Where the headings cannot settle a sheet, ``reader`` reads its rows - see
    :mod:`app.investigation.sheet_reading`. A sheet held against its card is
    read blind, and filed on the card where the reading lands there; a sheet
    dropped on no card is read beside the vocabulary, and a disagreement
    between the two is left for the auditor rather than proposed.
    """
    classifications = classify_workbook(document.data)
    verdicts = (
        {found.sheet_name: _against_the_card(document.data, found, stated_kind) for found in classifications}
        if stated_kind is not None
        else {}
    )
    # What the model reads: a sheet held against the card it was dropped on,
    # and - where nobody named a card - every sheet with lines in it. A sheet
    # the auditor and the headings agree about is not read at all.
    wanted = [
        found.sheet_name
        for found in classifications
        if found.data_rows and (verdicts[found.sheet_name].held if stated_kind is not None else True)
    ]
    readings = await read_kinds(reader, document.data, wanted) if reader is not None and wanted else {}
    sheets: list[PackSheet] = []

    for found in classifications:
        assigned: DocumentKind | None
        reason = found.reason
        reading, rows = readings.get(found.sheet_name, (None, []))
        if reading is not None and reading.stand_in:
            reading = None
        record: dict = {}
        alternatives = _alternatives(found, stated_kind)
        # A sheet held against the card it was dropped on keeps which card that
        # was. The auditor said one thing and the sheet reads as another, and
        # that is theirs to settle: the bulk accept of detected kinds would
        # otherwise settle it for them, filing a purchase register as the
        # sales register its headings read as - the very error the hold is for.
        held_against: dict = {}
        if stated_kind is not None:
            verdict = verdicts[found.sheet_name]
            reason = verdict.reason
            settled = verdict.held and settles(reading, stated_kind, rows)
            held = verdict.held and not settled
            assigned = None if held else (stated_kind if found.data_rows else None)
            if settled:
                # The auditor's card, and a blind reading of the rows that lands
                # on it, against the headings. The headings lose, and the record
                # says what each of the three said.
                reason = (
                    f"Filed as {_name(stated_kind)}. {_what_the_headings_said(found, verdict)}, and the "
                    f"model read its rows as a {_name(reading.kind)}: {_sentence(reading.reason)}"
                )
            elif held and reading is not None and reading.read and reading.kind is not None:
                # Said before the question rather than after it, so the hold
                # still ends on what the auditor has to do.
                asked = " Choose which it is."
                reason = (
                    f"{verdict.reason.removesuffix(asked)} The model read its rows as a "
                    f"{_name(reading.kind)}: {_sentence(reading.reason)}{asked}"
                )
            if held:
                held_against = {
                    "verdict": (
                        Consistency.CONTRADICTED if verdict.contradicted else Consistency.UNSUPPORTED
                    ).value,
                    "stated": stated_kind.value,
                    "reason": reason,
                    "suggests": verdict.suggests.value if verdict.suggests else None,
                }
            if reading is not None:
                record = recorded(
                    reading,
                    rows,
                    "SETTLED" if settled else "HELD",
                    against={
                        "stated": stated_kind.value,
                        "reason": verdict.reason,
                        "suggests": verdict.suggests.value if verdict.suggests else None,
                    },
                )
        else:
            assigned = found.kind if found.confident else None
            read = reading.kind if reading is not None and reading.read else None
            if read is not None and not supports(read, rows):
                read = None
            outcome = "UNREAD"
            if read is not None and found.confident and not compatible(found.kind, read):
                # Two readings of one sheet that disagree, and nobody has said
                # which it is. Neither is proposed: a one-click accept would
                # settle it for whichever happened to be proposed.
                assigned = None
                outcome = "DISPUTES"
                reason = (
                    f"Its headings read as a {_name(found.kind)} ({found.reason}), but the model read its "
                    f"rows as a {_name(read)}: {_sentence(reading.reason)} Choose which it is."
                )
            elif read is not None and not found.confident:
                assigned = read
                outcome = "PROPOSED"
                reason = f"Read by the model as a {_name(read)}: {_sentence(reading.reason)}"
            elif read is not None:
                outcome = "AGREES"
            if reading is not None:
                record = recorded(reading, rows, outcome)
        if (
            record
            and record.get("kind")
            and record["kind"] not in {option["document_kind"] for option in alternatives}
        ):
            alternatives.append({"document_kind": record["kind"], "confidence": 0.0, "read": True})

        stated = stated_kind is not None and assigned is not None
        sheet = PackSheet(
            case_id=document.case_id,
            document_id=document.id,
            sheet_name=found.sheet_name,
            position=found.position,
            document_kind=assigned,
            detected_kind=found.kind,
            detection_confidence=Decimal(str(found.confidence)),
            detection_reason=reason,
            alternatives=alternatives,
            assigned_by=ClassifiedBy.AUDITOR_CONFIRMED if stated else ClassifiedBy.SYSTEM_PROPOSED,
            included=assigned is not None,
            data_rows=found.data_rows,
            confirmed_at=datetime.now(UTC) if stated else None,
            confirmed_by="Auditor" if stated else "",
            consistency=held_against,
            reading={"kind": record} if record else {},
        )
        session.add(sheet)
        sheets.append(sheet)

    # The workbook is labelled by whatever most of its data is, so the document
    # list still reads sensibly for a file holding more than one thing.
    assigned_kinds = [s.document_kind for s in sheets if s.document_kind is not None]
    if assigned_kinds:
        document.document_kind = max(set(assigned_kinds), key=assigned_kinds.count)
    elif stated_kind is not None:
        document.document_kind = stated_kind

    await session.flush()
    return sheets


async def rebuild_dataset(session: AsyncSession, case_id: uuid.UUID, kind: DocumentKind) -> Dataset | None:
    """Reparses every sheet assigned to a kind into one new dataset version.

    Called whenever the sheets behind a kind change - a file attached, a sheet
    reassigned, a workbook detached - so the current dataset always reflects
    exactly what is on the case. Earlier versions are left alone; a round that
    analysed one keeps it.
    """
    dataset_kind = DOCUMENT_TO_DATASET.get(kind)
    if dataset_kind is None:
        return None

    sources = await sheets_for(session, case_id, kind)
    # Nothing left under this kind: retire the dataset rather than leave a stale
    # one current, so a round cannot analyse rows the pack no longer holds.
    if not sources:
        await session.execute(
            update(Dataset)
            .where(Dataset.case_id == case_id, Dataset.kind == dataset_kind)
            .values(is_current=False)
        )
        return None

    version = await _next_version(session, case_id, dataset_kind)
    await session.execute(
        update(Dataset)
        .where(Dataset.case_id == case_id, Dataset.kind == dataset_kind)
        .values(is_current=False)
    )

    dataset = Dataset(
        case_id=case_id,
        document_id=sources[0][1].id,
        kind=dataset_kind,
        version=version,
        checksum=_combined_checksum(sources),
        parse_status=ParseStatus.PARSED,
        sources=[
            {
                "document_id": str(document.id),
                "filename": document.filename,
                "sheet_name": sheet.sheet_name,
                "rows": 0,
            }
            for sheet, document in sources
        ],
        is_current=True,
    )
    session.add(dataset)
    await session.flush()

    if dataset_kind is DatasetKind.VAT_RETURN:
        _ingest_vat_return(session, dataset, sources)
    elif dataset_kind in REGISTER_DATASETS:
        await _ingest_registers(session, dataset, sources, kind)
    elif dataset_kind is DatasetKind.BANK_STATEMENT:
        await _ingest_bank_statement(session, dataset, sources)
    elif dataset_kind is DatasetKind.TRIAL_BALANCE:
        await _ingest_trial_balance(session, dataset, sources)
    elif dataset_kind in (DatasetKind.CUSTOMS_IMPORT, DatasetKind.CUSTOMS_EXPORT):
        await _ingest_customs_register(session, dataset, sources, kind)
    else:
        _ingest_evidence(session, dataset, sources, dataset_kind)

    failed = dataset.parse_status is ParseStatus.FAILED
    status = ValidationStatus.ERROR if failed else ValidationStatus.VALIDATED
    for _, document in sources:
        document.validation_status = status
    await session.flush()
    return dataset


def _combined_checksum(sources: Sequence[tuple[PackSheet, CaseDocument]]) -> str:
    """What a round pins itself to: every contributing file and tab, in order.

    A single file's own hash is not enough once a dataset can span several, and
    the tab matters too - the same workbook read two different ways is two
    different populations.
    """
    if len(sources) == 1:
        return sources[0][1].sha256
    digest = hashlib.sha256()
    for sheet, document in sources:
        digest.update(document.sha256.encode())
        digest.update(sheet.sheet_name.encode())
    return digest.hexdigest()


def _note_rows(dataset: Dataset, index: int, rows: int, *, second_table: int | None = None) -> None:
    """Records what one source contributed, and where its table stopped.

    Rebuilt and reassigned rather than mutated in place: SQLAlchemy does not
    see a change made inside a JSONB value, so an in-place write would be
    dropped at flush and every sheet would report nothing.

    ``second_table`` is the line another table began on, where the sheet
    carried one. It is written beside the row count rather than left in the
    skipped rows' reasons because the completeness screen has to be able to
    ask whether this happened, and a sentence is not something to ask.
    """
    sources = [dict(source) for source in dataset.sources or []]
    if index < len(sources):
        sources[index]["rows"] = rows
        if second_table is not None:
            sources[index]["second_table_row"] = second_table
    dataset.sources = sources


def treatments_apart(per_source: Sequence[dict[str, str]]) -> dict[int, tuple[str, ...]]:
    """The sheets of one population whose treatments no other sheet of it carries.

    Every sheet put under one register is read into one population, which is
    right for a quarter sent a month to a tab and wrong for a register sent with
    its reverse-charge listing beside it - and nothing in the parse can tell the
    two apart, because both are the same columns. What can be told is whether
    the sheets have a treatment in common. Months of one register share their
    standard rate; a listing of one treatment shares nothing with the register
    it was filtered from. So this says which sheets stand apart, and says
    nothing about what they are: that is for the auditor, who may know the
    quarter's purchases really were all from abroad.

    ``per_source`` holds each source's treatments in order, the normalised form
    against the first spelling met. A source with none - no treatment column,
    or one left empty - says nothing either way and is left out on both sides.
    """
    stated = [(index, own) for index, own in enumerate(per_source) if own]
    apart: dict[int, tuple[str, ...]] = {}
    for index, own in stated:
        others = {treatment for other, theirs in stated if other != index for treatment in theirs}
        if others and others.isdisjoint(own):
            apart[index] = tuple(own.values())
    return apart


#: How many of a sheet's own treatments its card names. The rest are counted:
#: the point is that the sheets share none, and three examples make it.
_TREATMENTS_SHOWN = 3


def _note_treatments_apart(dataset: Dataset, apart: dict[int, tuple[str, ...]]) -> None:
    """Records, beside each sheet's row count, the treatments only it carries.

    On the source rather than as a parse error: nothing failed, and the
    population is exactly what was put under this kind. What the auditor needs
    is to see it on the sheet, before a round reads the lines of one listing
    as part of another population.
    """
    if not apart:
        return
    sources = [dict(source) for source in dataset.sources or []]
    for index, own in apart.items():
        if index < len(sources):
            sources[index]["treatments_apart"] = list(own[:_TREATMENTS_SHOWN])
            sources[index]["treatments_apart_more"] = max(len(own) - _TREATMENTS_SHOWN, 0)
    dataset.sources = sources


def _ingest_vat_return(
    session: AsyncSession, dataset: Dataset, sources: Sequence[tuple[PackSheet, CaseDocument]]
) -> None:
    """The return itself. Several returns for one period cannot be added up, so
    the first is parsed and the rest are reported rather than merged."""
    sheet, document = sources[0]
    parsed = parse_vat_return(document.data, sheet.sheet_name)
    dataset.sheet_name = sheet.sheet_name
    dataset.period_from, dataset.period_to = parsed.period_from, parsed.period_to
    dataset.row_count = len(parsed.boxes)
    _note_rows(dataset, 0, len(parsed.boxes))
    # Lines that carried a figure and named no box. The form's equivalent of a
    # column nothing reads, and dropped in silence until now: a box worded in a
    # way the vocabulary does not cover leaves its figure out of every
    # reconciliation, and the reconciliation reports the difference as the
    # taxpayer's.
    dataset.unmapped_columns = list(parsed.unmatched_rows)
    if parsed.error:
        dataset.parse_status = ParseStatus.FAILED
        dataset.parse_error = parsed.error
        return
    for key, entry in parsed.boxes.items():
        session.add(
            VatReturnBox(
                dataset_id=dataset.id,
                box_code=entry.box.code,
                box_key=key,
                label=entry.box.label,
                section=entry.box.section.value,
                amount=entry.amount,
                vat=entry.vat,
                raw_label=entry.raw_label,
                adjustment=entry.adjustment,
                lines=[line.to_json() for line in entry.lines],
            )
        )
    dataset.total_amount = parsed.amount("total_sales")
    dataset.total_vat = parsed.vat("standard_rated_sales")
    if len(sources) > 1:
        extra = ", ".join(f"{d.filename} / {s.sheet_name}" for s, d in sources[1:])
        dataset.parse_status = ParseStatus.NEEDS_MAPPING
        dataset.parse_error = (
            f"Only {document.filename} / {sheet.sheet_name} was read. Two returns for one period "
            f"cannot be added together, so {extra} was left out. Reassign or exclude it."
        )


async def reread_return_lines(session: AsyncSession, dataset: Dataset) -> bool:
    """Fills in the rows of a return read before its rows were kept apart.

    A return parsed earlier holds each box as one figure, so a sale to a
    government body and an ordinary sale at 15% are one number to it. The file
    is still on the case, so it is read again and the rows written onto the
    boxes it already holds - only where every box comes back exactly as it was,
    because a round that analysed this dataset must keep reading the figures it
    read. Anything else is left as it is, and the boxes stand in for their rows.
    """
    if dataset.kind is not DatasetKind.VAT_RETURN or dataset.parse_status is ParseStatus.FAILED:
        return False
    boxes = list(
        (await session.execute(select(VatReturnBox).where(VatReturnBox.dataset_id == dataset.id))).scalars()
    )
    if not boxes or any(box.lines for box in boxes):
        return False
    source = next(iter(dataset.sources or []), {}) or {}
    try:
        document_id = uuid.UUID(str(source.get("document_id") or dataset.document_id))
    except (TypeError, ValueError):
        return False
    document = await session.get(CaseDocument, document_id)
    if document is None:
        return False
    try:
        parsed = parse_vat_return(document.data, source.get("sheet_name") or dataset.sheet_name)
    except Exception:  # noqa: BLE001 - a file that no longer reads keeps its boxes as they are
        return False
    if parsed.error:
        return False

    def same(left: Decimal | None, right: Decimal | None) -> bool:
        if left is None or right is None:
            return left is right
        return quantise(left) == quantise(right)

    for box in boxes:
        entry = parsed.boxes.get(box.box_key)
        if entry is None or not same(entry.amount, box.amount) or not same(entry.vat, box.vat):
            return False
    for box in boxes:
        entry = parsed.boxes[box.box_key]
        box.lines = [line.to_json() for line in entry.lines]
        box.adjustment = entry.adjustment
    await session.flush()
    return True


#: How each tabular kind is read. One entry per kind whose file is a table with
#: a header row, which is every kind the column mapper speaks for. The VAT
#: return is deliberately absent: a return is a form, not a table, and has no
#: columns to bind.
_TABULAR: dict[DocumentKind, object] = {
    DocumentKind.SALES_REGISTER: parse_register,
    DocumentKind.PURCHASE_REGISTER: parse_register,
    DocumentKind.BANK_STATEMENT: parse_bank_statement,
    DocumentKind.TRIAL_BALANCE: parse_trial_balance,
    DocumentKind.CUSTOMS_IMPORT: parse_customs_register,
    DocumentKind.CUSTOMS_EXPORT: parse_customs_register,
    DocumentKind.TAXPAYER_IMPORTS: parse_register,
    DocumentKind.TAXPAYER_EXPORTS: parse_register,
    DocumentKind.EXEMPT_PURCHASES: parse_register,
    DocumentKind.REVERSE_CHARGE_PURCHASES: parse_register,
}


def _parse_sheet(data: bytes, kind: DocumentKind, sheet_name: str, profile: dict | None = None):
    """One sheet, read as its kind. The two customs parsers and the register
    parser take the kind as well, because one function serves both directions."""
    parser = _TABULAR[kind]
    if parser is parse_register or parser is parse_customs_register:
        return parser(data, kind, sheet_name, profile=profile)
    return parser(data, sheet_name, profile=profile)


async def _parse_with_profile(
    session: AsyncSession,
    data: bytes,
    kind: DocumentKind,
    sheet_name: str,
    *,
    reading: dict | None = None,
    count: bool = True,
):
    """Parses a sheet, applying a mapping an auditor settled for this layout.

    Two passes, and only when the first one left something open. The mapper
    resolves most files on its own, and a stored profile is keyed on a hash of
    the header row - so the file has to be read before there is anything to
    look up. A file that maps cleanly never touches the profile store at all,
    and one whose layout has changed misses the hash and comes back to be
    confirmed, which is exactly the moment a column has moved.

    Every tabular kind goes through this, not only the two registers. A
    statement, a trial balance and a customs register put the same question to
    the auditor and stored the same answer; the answer just went nowhere,
    because nothing on the way back in ever looked it up.

    ``reading`` is what a model read on this sheet (``PackSheet.reading``):
    the fields it placed that the checks accepted, for this kind and this
    header row. Applied after an auditor's layout and never over it - a field
    the auditor settled is theirs - and labelled as read by the model rather
    than as confirmed. ``count`` is False for a look that is not a read, so a
    stored layout's use is counted once per read of the file.
    """
    from ..ingest.mapper import read_by_model
    from ..ingest.profiles import _valid_bindings, lookup
    from .sheet_reading import columns_read

    parsed = _parse_sheet(data, kind, sheet_name)
    mapping = parsed.mapping
    if mapping is None or mapping.complete or not mapping.fingerprint:
        return parsed

    # The same reading of a stored layout the mapping screen uses, so a column
    # out of range or given to two fields is dropped here too, and an auditor's
    # "not in this file" is kept rather than asked again on every read.
    bindings: dict[str, int | None] = {}
    stored = await lookup(session, mapping.fingerprint, kind)
    if stored is not None:
        bindings = _valid_bindings(stored, len(mapping.headers))
        if bindings and count:
            stored.times_used += 1
            stored.last_used_at = datetime.now(UTC)

    read = {
        name: answer
        for name, answer in columns_read(reading, kind, mapping.fingerprint).items()
        if name not in bindings
    }
    if not bindings and not read:
        return parsed

    parsed = _parse_sheet(
        data, kind, sheet_name, profile={**bindings, **{name: column for name, (column, _) in read.items()}}
    )
    if read and parsed.mapping is not None:
        parsed.mapping = read_by_model(parsed.mapping, {name: reason for name, (_, reason) in read.items()})
    return parsed


async def _ingest_registers(
    session: AsyncSession,
    dataset: Dataset,
    sources: Sequence[tuple[PackSheet, CaseDocument]],
    kind: DocumentKind,
) -> None:
    """Every register sheet of this kind, read into one population.

    Row numbers are made unique across files so an exception can still be traced
    to its line, and each row keeps the file and tab it came from.
    """
    names: list[str] = []
    errors: list[str] = []
    missing: set[str] = set()
    unmapped: list[str] = []
    skipped: list[dict] = []
    header_row: int | None = None
    mapped = False
    invoices = 0
    amounts: list[Decimal] = []
    vats: list[Decimal] = []
    gross: list[Decimal] = []
    periods: list[tuple] = []

    treatments: list[dict[str, str]] = []

    for index, (sheet, document) in enumerate(sources):
        parsed = await _parse_with_profile(
            session, document.data, kind, sheet.sheet_name, reading=sheet.reading
        )
        label = f"{document.filename} / {sheet.sheet_name}"
        # Row numbers are per sheet, so each source gets its own block and an
        # exception still points at a line the auditor can find.
        offset = index * _ROW_BLOCK
        names.append(sheet.sheet_name)
        treatments.append({})

        # Recorded before the parse is judged. A file that failed for want of a
        # required column is precisely the file the confirmation screen exists
        # for, and storing the mapping after the error check meant it was the
        # one file that never reached it.
        #
        # A sheet that already carries a mapping keeps it unless this read
        # succeeded: the stored one may be an auditor's answer, and a failed
        # re-read must not overwrite the answer with the question.
        if parsed.mapping is not None and (not sheet.mapping or not parsed.error):
            sheet.mapping = parsed.mapping.as_dict()
            sheet.mapping_fingerprint = parsed.mapping.fingerprint

        if parsed.error:
            errors.append(f"{label}: {parsed.error}")
            continue
        if header_row is None:
            header_row = parsed.header_row
        missing.update(parsed.missing_fields)
        for header in parsed.unmapped_columns:
            if header not in unmapped:
                unmapped.append(header)
        skipped.extend({"row": s.row_number, "reason": s.reason, "source": label} for s in parsed.skipped)

        if not mapped:
            for match in parsed.matches:
                session.add(
                    ColumnMapping(
                        dataset_id=dataset.id,
                        field=match.field,
                        source_header=match.source_header,
                        column_index=match.column_index,
                        confidence=Decimal(str(match.confidence)),
                    )
                )
            mapped = True

        for row in parsed.rows:
            if stated := " ".join((row.supply_category or "").split()):
                treatments[index].setdefault(stated.casefold(), stated)
            raw = dict(row.raw)
            raw["_source_file"] = document.filename
            raw["_source_sheet"] = sheet.sheet_name
            session.add(
                RegisterRow(
                    dataset_id=dataset.id,
                    row_number=offset + row.row_number,
                    invoice_number=row.invoice_number,
                    original_invoice_number=row.original_invoice_number,
                    invoice_date=row.invoice_date,
                    counterparty_tax_id=row.counterparty_tax_id,
                    counterparty_name=row.counterparty_name,
                    description=row.description,
                    amount_excl_vat=row.amount_excl_vat,
                    vat_charged=row.vat_charged,
                    total_incl_vat=row.total_incl_vat,
                    implied_vat_rate=row.implied_vat_rate,
                    supply_category=row.supply_category,
                    vat_rate=row.vat_rate,
                    payment_status=row.payment_status,
                    recoverable_flag=row.recoverable_flag,
                    non_recoverable_amount=row.non_recoverable_amount,
                    gl_account=row.gl_account,
                    quantity=row.quantity,
                    unit_of_measure=row.unit_of_measure,
                    line_type=row.line_type,
                    invoice_currency=row.invoice_currency,
                    exchange_rate=row.exchange_rate,
                    foreign_net_amount=row.foreign_net_amount,
                    foreign_vat=row.foreign_vat,
                    counterparty_country=row.counterparty_country,
                    raw=raw,
                )
            )
        _note_rows(dataset, index, parsed.invoice_count, second_table=parsed.second_table_row)
        invoices += parsed.invoice_count
        amounts.append(parsed.total_amount)
        vats.append(parsed.total_vat)
        gross.append(parsed.total_gross)
        if any(parsed.period):
            periods.append(parsed.period)

    dataset.sheet_name = ", ".join(names)
    dataset.header_row = header_row
    dataset.missing_fields = sorted(missing)
    dataset.unmapped_columns = unmapped
    dataset.skipped_rows = skipped
    dataset.row_count = invoices
    _note_treatments_apart(dataset, treatments_apart(treatments))
    dataset.total_amount = total(amounts)
    dataset.total_vat = total(vats)
    dataset.total_gross = total(gross)
    starts = [p[0] for p in periods if p[0]]
    ends = [p[1] for p in periods if p[1]]
    dataset.period_from = min(starts) if starts else None
    dataset.period_to = max(ends) if ends else None

    if errors and not invoices:
        dataset.parse_status = ParseStatus.FAILED
        dataset.parse_error = "; ".join(errors)
    elif errors:
        dataset.parse_status = ParseStatus.NEEDS_MAPPING
        dataset.parse_error = "; ".join(errors)
    # Nothing degrades the status here any more. A required field that could
    # not be bound has already failed the parse outright; what remains in
    # `missing` is the optional fields, which say which rules will not run
    # rather than that the file needs attention.


async def _ingest_bank_statement(
    session: AsyncSession,
    dataset: Dataset,
    sources: Sequence[tuple[PackSheet, CaseDocument]],
) -> None:
    """Every statement sheet, read into one population of transactions.

    Held as parsed lines rather than untyped rows because twelve of the rule
    spec's checks reconcile deposits against sales, and none of them can run on
    text. Several months of statements are one population, the same way several
    files of a register are.
    """
    names, errors, skipped = [], [], []
    unmapped: list[str] = []
    lines = 0
    deposits: list[Decimal] = []
    withdrawals: list[Decimal] = []
    periods: list[tuple] = []
    missing: set[str] = set()
    opening: Decimal | None = None
    closing: Decimal | None = None
    # What the header block said about the account itself. Read because rule
    # 22's inter-account exclusion had nothing to check a claimed transfer
    # against: the holder is the other side of that comparison and the file
    # states it three lines above its own table.
    holder = account = bank = ""
    unread: list[dict] = []

    for index, (sheet, document) in enumerate(sources):
        parsed = await _parse_with_profile(
            session, document.data, DocumentKind.BANK_STATEMENT, sheet.sheet_name, reading=sheet.reading
        )
        label = f"{document.filename} / {sheet.sheet_name}"
        offset = index * _ROW_BLOCK
        names.append(sheet.sheet_name)

        # As on the register above, and for the same reason: the case the
        # confirmation screen exists for is the file that failed for want of a
        # required column, so the mapping is recorded before the parse is
        # judged.
        if parsed.mapping is not None and (not sheet.mapping or not parsed.error):
            sheet.mapping = parsed.mapping.as_dict()
            sheet.mapping_fingerprint = parsed.mapping.fingerprint
        if parsed.error:
            errors.append(f"{label}: {parsed.error}")
            continue
        if dataset.header_row is None:
            dataset.header_row = parsed.header_row
        missing.update(parsed.missing_fields)
        for header in parsed.unmapped_columns:
            if header not in unmapped:
                unmapped.append(header)
        skipped.extend({"row": s.row_number, "reason": s.reason, "source": label} for s in parsed.skipped)

        for line in parsed.lines:
            raw = dict(line.raw)
            raw["_source_file"] = document.filename
            raw["_source_sheet"] = sheet.sheet_name
            session.add(
                BankLine(
                    dataset_id=dataset.id,
                    row_number=offset + line.row_number,
                    transaction_date=line.transaction_date,
                    description=line.description,
                    counterparty_ref=line.counterparty_ref,
                    deposit_amount=line.deposit_amount,
                    withdrawal_amount=line.withdrawal_amount,
                    running_balance=line.running_balance,
                    raw=raw,
                )
            )
        _note_rows(dataset, index, len(parsed.lines), second_table=parsed.second_table_row)
        lines += len(parsed.lines)
        deposits.append(parsed.total_deposits)
        withdrawals.append(parsed.total_withdrawals)
        # The period's opening is the first sheet's and its closing the last:
        # the sheets arrive in the order they were attached, which is the order
        # the auditor put them in, and that is the only ordering there is.
        if parsed.opening_balance is not None and opening is None:
            opening = parsed.opening_balance
        if parsed.closing_balance is not None:
            closing = parsed.closing_balance
        if any(parsed.period):
            periods.append(parsed.period)
        # The first sheet that says so wins. Several months of statements are
        # one population and they are one account: a later sheet naming a
        # different holder is a different account filed under one dataset, and
        # taking the last would attribute the whole of it to whichever file the
        # auditor happened to attach second.
        if not holder and parsed.preamble.holder:
            holder = parsed.preamble.holder
        if not account and parsed.preamble.account:
            account = parsed.preamble.account
        if not bank and parsed.preamble.bank:
            bank = parsed.preamble.bank
        # Which file and tab each one came off, because a pack of twelve
        # monthly statements that all state the holder under a label nobody
        # listed is one gap to close, and one that only one of them states is
        # a different thing to look at.
        unread.extend(
            {"label": said, "value": meant, "source": label} for said, meant in parsed.preamble.unread
        )

    dataset.sheet_name = ", ".join(names)
    dataset.missing_fields = sorted(missing)
    dataset.unmapped_columns = unmapped
    dataset.skipped_rows = skipped
    dataset.row_count = lines
    # Deposits are the side the reconciliations read, so that is the figure the
    # pack card shows. Withdrawals are kept on the lines themselves.
    dataset.total_amount = total(deposits)
    dataset.total_gross = total(withdrawals)
    # What the file says its balance was at each end, where it says so. Kept
    # from the first sheet that states them, because several months of
    # statements are one population and the period's opening is the first
    # month's - and read at all because the roll-forward check has nothing to
    # test without them.
    dataset.opening_balance = opening
    dataset.closing_balance = closing
    # Truncated to what the column holds rather than refused. A header naming a
    # holder longer than the column is still a header that named one, and the
    # comparison it feeds is against a normalised form of it.
    dataset.statement_holder = holder[:255]
    dataset.statement_bank = bank[:255]
    dataset.preamble_unread = unread
    # The account the header states, into the field that already means it. The
    # column had no writer at all, so the path from a statement to the
    # taxpayer's established accounts - declared_by_statements, then
    # adopt_from_statements - could never carry anything: it read a field
    # nothing filled. An auditor's entry is left alone, because a parse does
    # not get to revise a decision somebody made.
    if account and not (dataset.account_reference or "").strip():
        dataset.account_reference = account[:64]
    # And the holder onto the taxpayer's established names, now rather than at
    # the next round. The round adopts too - that is what carries a statement
    # ingested before this platform could read a header - but the screens that
    # settle these deposits read the list without writing to it, so a holder
    # established only at round time would be invisible on a case whose
    # wordings are all read and whose next round has not run.
    case = await session.get(AuditCase, dataset.case_id)
    if case is not None:
        await taxpayer_names.adopt_from_statements(session, dataset.case_id, case.taxpayer_id)
    if periods:
        dataset.period_from = min(start for start, _ in periods if start)
        dataset.period_to = max(end for _, end in periods if end)
    _finish(dataset, errors, missing, parsed_any=bool(lines))


async def _ingest_trial_balance(
    session: AsyncSession,
    dataset: Dataset,
    sources: Sequence[tuple[PackSheet, CaseDocument]],
) -> None:
    """Trial balance sheets, read as accounts.

    Fourteen spec rules reconcile the VAT control accounts, revenue and expense
    against the registers and the return, so this has to be data rather than
    rows of text.
    """
    names, errors, skipped = [], [], []
    unmapped: list[str] = []
    accounts = 0
    debits: list[Decimal] = []
    credits: list[Decimal] = []
    missing: set[str] = set()
    # What the sheets claimed their own columns came to, added up across them,
    # and whether every sheet that contributed accounts made that claim.
    #
    # The second half is what keeps the first honest. A trial balance arriving
    # as three sheets of which two carry a totals line has a partial claim, and
    # comparing it against the whole population would manufacture a shortfall
    # out of a file that states nothing wrong. Partial is therefore no claim at
    # all, and the rule says the file stated none.
    stated: dict[str, Decimal] = {}
    every_sheet_stated = True

    for index, (sheet, document) in enumerate(sources):
        parsed = await _parse_with_profile(
            session, document.data, DocumentKind.TRIAL_BALANCE, sheet.sheet_name, reading=sheet.reading
        )
        label = f"{document.filename} / {sheet.sheet_name}"
        offset = index * _ROW_BLOCK
        names.append(sheet.sheet_name)

        # As on the statement above, and for the same reason: the trial balance
        # is a pinned slot an auditor can reach today, and it sent them to a
        # confirmation screen that had nothing to confirm.
        if parsed.mapping is not None and (not sheet.mapping or not parsed.error):
            sheet.mapping = parsed.mapping.as_dict()
            sheet.mapping_fingerprint = parsed.mapping.fingerprint

        if parsed.error:
            errors.append(f"{label}: {parsed.error}")
            continue
        if dataset.header_row is None:
            dataset.header_row = parsed.header_row
        missing.update(parsed.missing_fields)
        for header in parsed.unmapped_columns:
            if header not in unmapped:
                unmapped.append(header)
        skipped.extend(
            {"row": s.row_number, "reason": s.reason, "source": label, **({"kind": s.kind} if s.kind else {})}
            for s in parsed.skipped
        )

        for account in parsed.accounts:
            raw = dict(account.raw)
            raw["_source_file"] = document.filename
            raw["_source_sheet"] = sheet.sheet_name
            session.add(
                LedgerAccount(
                    dataset_id=dataset.id,
                    row_number=offset + account.row_number,
                    gl_account_code=account.gl_account_code,
                    account_name=account.account_name,
                    account_type=account.account_type,
                    opening_debit=account.opening_debit,
                    opening_credit=account.opening_credit,
                    period_debit=account.period_debit,
                    period_credit=account.period_credit,
                    closing_debit=account.closing_debit,
                    closing_credit=account.closing_credit,
                    period_net=account.period_net,
                    raw=raw,
                )
            )
        _note_rows(dataset, index, len(parsed.accounts), second_table=parsed.second_table_row)
        accounts += len(parsed.accounts)
        debits.append(parsed.total_debits)
        credits.append(parsed.total_credits)
        if parsed.accounts and not parsed.stated_totals:
            every_sheet_stated = False
        for column, figure in parsed.stated_totals.items():
            stated[column] = stated.get(column, Decimal("0.00")) + figure

    dataset.sheet_name = ", ".join(names)
    dataset.missing_fields = sorted(missing)
    dataset.unmapped_columns = unmapped
    dataset.skipped_rows = skipped
    dataset.row_count = accounts
    dataset.total_amount = total(debits)
    dataset.total_gross = total(credits)
    dataset.stated_totals = (
        {column: str(quantise(figure)) for column, figure in sorted(stated.items())}
        if stated and every_sheet_stated
        else {}
    )
    _finish(dataset, errors, missing, parsed_any=bool(accounts))


async def _ingest_customs_register(
    session: AsyncSession,
    dataset: Dataset,
    sources: Sequence[tuple[PackSheet, CaseDocument]],
    kind: DocumentKind,
) -> None:
    """Every customs sheet of one direction, read into one population.

    Several files are one population, the same way several months of a register
    are: a year of declarations routinely arrives as twelve exports of a customs
    system, and reconciling them one file at a time against an annual return
    would answer a question nobody asked.

    The totals kept are the value customs assessed and, on the way in, the duty
    and VAT stated at the border. All are read from the file; none is derived
    from another. A register with no VAT column reports no VAT and says the
    column was absent, because computing the standard rate over the values would
    invent the very figure the auditor came here to check.
    """
    names: list[str] = []
    errors: list[str] = []
    skipped: list[dict] = []
    missing: set[str] = set()
    unmapped: list[str] = []
    declarations = 0
    values: list[Decimal] = []
    vats: list[Decimal] = []
    duties: list[Decimal] = []
    periods: list[tuple] = []

    for index, (sheet, document) in enumerate(sources):
        parsed = await _parse_with_profile(
            session, document.data, kind, sheet.sheet_name, reading=sheet.reading
        )
        label = f"{document.filename} / {sheet.sheet_name}"
        offset = index * _ROW_BLOCK
        names.append(sheet.sheet_name)

        # As on the statement and the trial balance above, and for the same
        # reason: a customs register is a pinned slot, so a file whose columns
        # the mapper could not settle is reachable today and was sent to a
        # confirmation screen that had nothing on it.
        if parsed.mapping is not None and (not sheet.mapping or not parsed.error):
            sheet.mapping = parsed.mapping.as_dict()
            sheet.mapping_fingerprint = parsed.mapping.fingerprint

        if parsed.error:
            errors.append(f"{label}: {parsed.error}")
            continue
        if dataset.header_row is None:
            dataset.header_row = parsed.header_row
        missing.update(parsed.missing_fields)
        for header in parsed.unmapped_columns:
            if header not in unmapped:
                unmapped.append(header)
        skipped.extend({"row": s.row_number, "reason": s.reason, "source": label} for s in parsed.skipped)

        for line in parsed.declarations:
            raw = dict(line.raw)
            raw["_source_file"] = document.filename
            raw["_source_sheet"] = sheet.sheet_name
            session.add(
                CustomsDeclarationLine(
                    dataset_id=dataset.id,
                    row_number=offset + line.row_number,
                    declaration_number=line.declaration_number,
                    provisional_number=line.provisional_number,
                    declaration_date=line.declaration_date,
                    hijri_date=line.hijri_date,
                    trader_name=line.trader_name,
                    trader_vatin=line.trader_vatin,
                    origin_country=line.origin_country,
                    destination_country=line.destination_country,
                    description=line.description,
                    hs_code=line.hs_code,
                    invoice_quantity=line.invoice_quantity,
                    invoice_currency=line.invoice_currency,
                    gross_weight=line.gross_weight,
                    net_weight=line.net_weight,
                    customs_value=line.customs_value,
                    customs_duty=line.customs_duty,
                    import_vat=line.import_vat,
                    expected_vat=line.expected_vat,
                    value_derived=line.value_derived,
                    raw=raw,
                )
            )
        _note_rows(dataset, index, parsed.declaration_count, second_table=parsed.second_table_row)
        declarations += parsed.declaration_count
        values.append(parsed.total_value)
        vats.append(parsed.total_vat)
        duties.append(parsed.total_duty)
        if any(parsed.period):
            periods.append(parsed.period)

    dataset.sheet_name = ", ".join(names)
    dataset.missing_fields = sorted(missing)
    dataset.unmapped_columns = unmapped
    dataset.skipped_rows = skipped
    dataset.row_count = declarations
    dataset.total_amount = total(values)
    dataset.total_vat = total(vats)
    dataset.total_gross = total(duties)
    starts = [start for start, _ in periods if start]
    ends = [end for _, end in periods if end]
    dataset.period_from = min(starts) if starts else None
    dataset.period_to = max(ends) if ends else None
    _finish(dataset, errors, missing, parsed_any=bool(declarations))


def _finish(dataset: Dataset, errors: list[str], missing: set[str], *, parsed_any: bool) -> None:
    """The parse status the same way every ingestion path decides it."""
    if errors and not parsed_any:
        dataset.parse_status = ParseStatus.FAILED
        dataset.parse_error = "; ".join(errors)
    elif errors:
        dataset.parse_status = ParseStatus.NEEDS_MAPPING
        dataset.parse_error = "; ".join(errors)


def _ingest_evidence(
    session: AsyncSession,
    dataset: Dataset,
    sources: Sequence[tuple[PackSheet, CaseDocument]],
    kind: DatasetKind,
) -> None:
    names: list[str] = []
    errors: list[str] = []
    count = 0

    for index, (sheet, document) in enumerate(sources):
        names.append(sheet.sheet_name)
        label = f"{document.filename} / {sheet.sheet_name}"
        offset = index * _ROW_BLOCK
        try:
            _, rows = read_sheet(document.data, sheet.sheet_name)
        except Exception as error:
            errors.append(f"{label}: {error}")
            continue
        if not rows:
            errors.append(f"{label}: the sheet is empty.")
            continue

        header_index, mapping = None, {}
        for position, row in enumerate(rows[:10]):
            candidate = _match_evidence_headers(row, kind)
            if len(candidate) > len(mapping):
                header_index, mapping = position, candidate
        if not mapping or header_index is None:
            errors.append(f"{label}: no recognisable columns were found for this evidence type.")
            continue

        if dataset.header_row is None:
            dataset.header_row = header_index
        rows_here = 0
        for line, row in enumerate(rows[header_index + 1 :], start=header_index + 2):
            record = {
                field: row[position]
                for field, position in mapping.items()
                if position < len(row) and row[position] is not None
            }
            if not record:
                continue
            session.add(
                EvidenceRow(
                    dataset_id=dataset.id,
                    row_number=offset + line,
                    data={
                        **{k: evidence_value(kind, k, v) for k, v in record.items()},
                        "_source_file": document.filename,
                        "_source_sheet": sheet.sheet_name,
                    },
                )
            )
            rows_here += 1
        _note_rows(dataset, index, rows_here)
        count += rows_here

    dataset.sheet_name = ", ".join(names)
    dataset.row_count = count
    if errors and not count:
        dataset.parse_status = ParseStatus.FAILED
        dataset.parse_error = "; ".join(errors)
    elif errors:
        dataset.parse_status = ParseStatus.NEEDS_MAPPING
        dataset.parse_error = "; ".join(errors)


async def discard_document_sheets(session: AsyncSession, document: CaseDocument) -> set[DocumentKind]:
    """Removes a workbook's sheets and reports which kinds now need rebuilding."""
    kinds = {
        kind
        for kind in (
            await session.execute(select(PackSheet.document_kind).where(PackSheet.document_id == document.id))
        ).scalars()
        if kind is not None
    }
    await session.execute(delete(PackSheet).where(PackSheet.document_id == document.id))
    return kinds
