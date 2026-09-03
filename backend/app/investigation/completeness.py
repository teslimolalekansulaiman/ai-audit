"""What was asked for, against what came back.

Two records sit either side of this module and were never read against each
other. On one side is what the taxpayer was told: the email the auditor sent,
kept verbatim, and the blank workbooks that went out with it. On the other is
what arrived and was attached to the case. Between them is the question an
auditor asks before reading a single figure - *did we get what we asked for* -
and until now the answer lived in their head.

Three comparisons, and they are three because they fail in three different ways:

    asked and never arrived    three things were requested and one came back
    returned in another shape  the schedule came back with columns removed,
                               renamed or added, so the file no longer matches
                               the one that was sent
    arrived unasked            something came back that answers nothing

None of it is a finding about the taxpayer. A register that arrived with two
columns missing is a fact about the file, and what it means - an export
limitation, a different accounting system, an evasion - is the auditor's to
decide. So this reports and stops. Nothing here raises an exception, changes a
severity or touches the sign-off gate.

The division of labour follows the working rules. Structure is deterministic
and lives here: sheet names, header rows, which columns went missing, what
arrived and what it was read as. Meaning is not, and the one genuinely semantic
question - what does this email, in whatever language it was written, actually
ask the taxpayer to send - goes to the model. What the model returns is
checked against the email before it is even stored (see ``app.ai.asked_for``),
and checked again by an auditor before it counts here at all: this module
reads confirmed readings only, from ``ask_review``, and never calls a model
itself. An email recorded but not yet confirmed contributes nothing - not
because it was unread, necessarily, but because nobody has said the reading
was right. The model chooses the items and an auditor confirms them; Python
does every comparison and every count.

And where it could not look, it says so. A case with no correspondence recorded
has not been checked and must not show a clean screen; nor has one whose only
emails are still awaiting review. Both report what stopped them, next to what
the absence cost.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import StrEnum

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..domain.documents import DOCUMENT_KIND_LABELS, DocumentKind, DocumentPack
from ..ingest.mapper import find_header_row, header_at, normalise_header
from ..ingest.workbook import read_sheet
from ..models import CaseDocument
from .enums import CorrespondenceStatus, CorrespondenceType
from .matching import Arrival, arrivals_for
from .models import (
    Correspondence,
    CorrespondenceAskReading,
    CorrespondenceAttachment,
    PackSheet,
    RequestItem,
    TaxpayerRequest,
)

#: Documents the auditor holds already and never asks the taxpayer for. Their
#: absence from a request is not a gap, and their arrival is not unsolicited -
#: they came from the tax authority's own records, not from the taxpayer.
#: A workflow fact about this platform, not an assumption about any taxpayer.
INTERNAL_KINDS: tuple[DocumentKind, ...] = (DocumentKind.VAT_RETURN,)

#: Rows to scan for a blank template's header. Deep enough for a title block, a
#: period line and a merged banner above the real thing.
_HEADER_SCAN = 12

#: Below this share of a template's columns in common, two sheets are not the
#: same schedule and pairing them would report an entire layout as "changed".
_PAIR_THRESHOLD = 0.5


class AskSource(StrEnum):
    """Where the knowledge that something was asked for comes from.

    Three routes, and the difference is worth keeping: one is structured and
    was approved item by item, one was read out of prose by a model, and one is
    a file the auditor physically sent to be filled in. An auditor weighing a
    gap needs to know which, because they carry different certainty.
    """

    #: An approved item on a taxpayer request. The auditor built it.
    REQUEST_ITEM = "REQUEST_ITEM"
    #: Read out of the recorded email by the model, and quoted back from it.
    EMAIL = "EMAIL"
    #: A blank workbook that went out to be filled in and returned.
    TEMPLATE = "TEMPLATE"


class AskState(StrEnum):
    """Where one ask stands, in the four words the solution design settles on.

    The distinction that earns its place is the last two. INCOMPLETE is a
    defect the taxpayer has to fix - the schedule came back, and came back
    short. NEEDS_REVIEW is the checker saying it cannot decide, which is a
    different message to send and a different letter to write: a chase written
    from the second should not have been sent.
    """

    RECEIVED = "RECEIVED"
    MISSING = "MISSING"
    INCOMPLETE = "INCOMPLETE"
    NEEDS_REVIEW = "NEEDS_REVIEW"


ASK_STATE_LABELS = {
    AskState.RECEIVED: "Received",
    AskState.MISSING: "Missing",
    AskState.INCOMPLETE: "Incomplete",
    AskState.NEEDS_REVIEW: "Needs auditor review",
}


class GapCode(StrEnum):
    """What kind of difference this is. Never a severity - that is not ours."""

    NOT_RECEIVED = "NOT_RECEIVED"
    TEMPLATE_NOT_RETURNED = "TEMPLATE_NOT_RETURNED"
    SHEET_NOT_RETURNED = "SHEET_NOT_RETURNED"
    COLUMNS_REMOVED = "COLUMNS_REMOVED"
    COLUMNS_ADDED = "COLUMNS_ADDED"
    COLUMNS_REORDERED = "COLUMNS_REORDERED"
    SHEET_RENAMED = "SHEET_RENAMED"
    ARRIVED_UNASKED = "ARRIVED_UNASKED"


#: Differences that mean a file arrived but is not the file that was asked for.
#: A renamed sheet or a reordered column is not one of these: the schedule came
#: back whole, and chasing a taxpayer over the name of a tab is how a screen
#: teaches an auditor to stop reading it. An added column is not one either -
#: the taxpayer supplied more than was asked for, which is not a shortfall.
_INCOMPLETE_CODES = frozenset({GapCode.COLUMNS_REMOVED, GapCode.SHEET_NOT_RETURNED})


@dataclass(frozen=True, slots=True)
class Asked:
    """One thing the taxpayer was asked to send."""

    source: AskSource
    #: What it is, where that could be established. None is a real answer: an
    #: email may ask for something the document catalogue has no kind for.
    document_kind: DocumentKind | None
    #: What was asked for, in words an auditor reads.
    what: str
    #: For an emailed ask, the sentence it was read from, verbatim and in the
    #: language it was written in. Checked against the email before it is kept.
    quote: str = ""
    #: Where the ask is recorded: a request number, or the email's subject.
    origin: str = ""
    #: Filenames that answer it. Empty means nothing arrived against it.
    answered_by: tuple[str, ...] = ()

    @property
    def arrived(self) -> bool:
        return bool(self.answered_by)

    #: Set on a template ask whose schedule came back short. Carried here
    #: rather than derived on the screen, so the word an auditor reads and the
    #: gap it came from cannot drift apart.
    incomplete: bool = False

    @property
    def checkable(self) -> bool:
        """Whether the documents on the case can settle this ask at all.

        An email asks for an explanation, a meeting, a confirmation - things no
        attached file answers, and no absence of a file disproves. Reporting
        those as never received would put a gap on the screen that can never be
        closed and that the auditor cannot act on, which is how a screen stops
        being read. They are listed, and left for the auditor.
        """
        return self.document_kind is not None or self.source is AskSource.TEMPLATE

    @property
    def state(self) -> AskState:
        if not self.checkable:
            return AskState.NEEDS_REVIEW
        if not self.answered_by:
            return AskState.MISSING
        return AskState.INCOMPLETE if self.incomplete else AskState.RECEIVED


@dataclass(frozen=True, slots=True)
class Gap:
    """One difference between what was asked for and what came back."""

    code: GapCode
    #: One line an auditor can act on, with the figures already in it.
    headline: str
    #: What it was measured from: the file, the sheet, the columns.
    detail: str
    document_kind: DocumentKind | None = None
    #: Filenames, sheet names or column names - whatever the gap is about.
    evidence: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Basis:
    """What this comparison could read, and what it could not.

    The half of the screen that stops a clean result being read as a complete
    one. A case with nothing recorded and a case where everything matched both
    show no gaps, and only one of them means anything.
    """

    letters_recorded: int = 0
    #: Confirmed by an auditor and used in the comparison below.
    letters_confirmed: int = 0
    #: Recorded but not yet confirmed - proposed and waiting on the review
    #: screen, or one no model could read at all. Either way, nothing in it
    #: reaches the comparison until an auditor confirms it.
    letters_awaiting_review: int = 0
    #: Why a reading could not be produced, for the letters where that is why
    #: they are still awaiting review. Shown as written.
    letters_reason: str = ""
    #: Items a model returned that do not appear in the email it was given.
    #: Discarded, and counted, because a quotation nobody can find in the
    #: source is exactly what "nothing is invented" exists to catch.
    quotes_discarded: int = 0
    templates_sent: int = 0
    templates_read: int = 0
    #: Why a template could not be opened, per file.
    templates_unreadable: tuple[str, ...] = ()
    request_items: int = 0
    documents_received: int = 0

    @property
    def compared_anything(self) -> bool:
        """Whether either side of the comparison had something in it."""
        return bool(self.letters_recorded or self.templates_sent or self.request_items)


@dataclass(frozen=True, slots=True)
class Completeness:
    """The whole answer: what was asked, what came, and what differs."""

    asked: tuple[Asked, ...] = ()
    gaps: tuple[Gap, ...] = ()
    received: tuple[str, ...] = ()
    basis: Basis = field(default_factory=Basis)
    #: Set when nothing could be compared. The reason, in the auditor's terms.
    not_run: str = ""

    @property
    def outstanding(self) -> tuple[Asked, ...]:
        return tuple(item for item in self.asked if not item.arrived)


# --------------------------------------------------------------- the templates
@dataclass(frozen=True, slots=True)
class SheetShape:
    """One worksheet reduced to the thing that can be compared: its columns."""

    sheet_name: str
    headers: tuple[str, ...]

    @property
    def keys(self) -> tuple[str, ...]:
        """The headers normalised, so decoration is not read as a change.

        One key per header, positionally, and never filtered: `compare_shape`
        zips the two together to name a difference in the words the file uses,
        and dropping an entry here would label the wrong column. Blanks are
        excluded when a shape is built, not here.
        """
        return tuple(normalise_header(header) for header in self.headers)


def _header_row(rows: Sequence[Sequence[object]]) -> list[object]:
    """The row a blank template carries its column names on.

    Chosen by counting rather than by position: a schedule sent to a taxpayer
    routinely opens with a title, the period and an instruction line, and
    taking the first non-empty row would compare an instruction against a
    header row and report every column as changed.

    A template has no data under it to test a guess against, and the kind it is
    for was never settled - it is deliberately unclassified - so the mapper's
    scored search cannot be used. What is left is structural and says so: the
    widest row of the first few that reads as labels rather than figures.
    """
    best: list[object] = []
    for row in rows[:_HEADER_SCAN]:
        cells = [cell for cell in row if cell is not None and str(cell).strip()]
        if not cells or any(_looks_like_a_figure(str(cell)) for cell in cells):
            continue
        if len(cells) > len(best):
            best = list(row)
    return best


def _looks_like_a_figure(text: str) -> bool:
    """Whether a cell reads as a number rather than a label."""
    stripped = text.strip().replace(",", "").replace("%", "").lstrip("+-")
    if not stripped:
        return False
    try:
        float(stripped)
    except ValueError:
        return False
    return True


def _shapes(document: CaseDocument) -> list[SheetShape]:
    """Every sheet of one workbook, as its column names.

    This opens an outbound file, which is the one thing the storage rule for
    them forbids being done casually. The rule exists so an empty template is
    never *parsed* - never classified, never turned into a dataset, never
    counted as a population a rule could pass against. None of that happens
    here: the header row is read and the file is closed. What is being asked is
    what shape we sent, which is a question only the file can answer.
    """
    shapes: list[SheetShape] = []
    for name in document.sheet_names or [""]:
        _, rows = read_sheet(document.data, name or None, max_rows=_HEADER_SCAN)
        header = _header_row(rows)
        shapes.append(
            SheetShape(
                sheet_name=name or "Sheet1",
                headers=tuple(str(cell).strip() for cell in header if cell is not None and str(cell).strip()),
            )
        )
    return shapes


def _returned_shapes(sheets: Sequence[tuple[PackSheet, CaseDocument]]) -> list[tuple[str, SheetShape]]:
    """What came back, as columns.

    Three sources, in descending order of authority, and the order is the point.
    What the round actually used comes first: a mapping stored against the sheet
    is the header row the analysis was built on, and comparing against anything
    else would be comparing against a file the audit did not read.

    Where no round has run yet there is no stored mapping, and the mapper is
    asked the same question the ingestion asks it - which row binds the most of
    this kind's schema. That is the same code and the same answer, computed a
    little earlier.

    Only where the sheet's kind is not settled does this fall back to the
    structural guess used for a blank template, because the mapper's scored
    search has no schema to score against without a kind.
    """
    out: list[tuple[str, SheetShape]] = []
    for sheet, document in sheets:
        stored = [str(header) for header in (sheet.mapping or {}).get("headers", []) if str(header).strip()]
        headers = stored or _read_headers(document, sheet)
        if not headers:
            continue
        out.append(
            (
                document.filename,
                SheetShape(sheet_name=sheet.sheet_name, headers=tuple(headers)),
            )
        )
    return out


def _read_headers(document: CaseDocument, sheet: PackSheet) -> list[str]:
    """The header row of a received sheet, read the way the ingestion reads it."""
    kind = sheet.document_kind or sheet.detected_kind
    try:
        _, rows = read_sheet(document.data, sheet.sheet_name or None, max_rows=_HEADER_SCAN)
    except Exception:  # noqa: BLE001 - an unreadable arrival is reported by the rules, not here
        return []
    row: Sequence[object] = []
    if kind is not None:
        index = find_header_row(list(rows), kind, scan=_HEADER_SCAN)
        if index is not None:
            row = header_at(list(rows), index, kind)
    return [
        str(cell).strip() for cell in (row or _header_row(rows)) if cell is not None and str(cell).strip()
    ]


def _pair(template: SheetShape, returned: Sequence[tuple[str, SheetShape]]) -> tuple[str, SheetShape] | None:
    """The returned sheet that is this template, filled in.

    By name first, because that is what a taxpayer filling in a schedule
    normally leaves alone. Failing that, by how many of the template's own
    columns the sheet still carries - a renamed tab with the same twelve
    columns is the same schedule, and reporting it as "not returned" alongside
    an unexplained arrival would hide the one change that did happen.
    """
    wanted = normalise_header(template.sheet_name)
    for entry in returned:
        if normalise_header(entry[1].sheet_name) == wanted:
            return entry

    if not template.keys:
        return None
    best, best_share = None, 0.0
    for entry in returned:
        common = len(set(template.keys) & set(entry[1].keys))
        share = common / len(set(template.keys))
        if share > best_share:
            best, best_share = entry, share
    return best if best_share >= _PAIR_THRESHOLD else None


def compare_shape(template: SheetShape, filename: str, returned: SheetShape) -> list[Gap]:
    """What changed between the sheet we sent and the sheet we got back.

    Set differences first, then order, and each is reported separately: a
    dropped column and a reordered one are not the same problem, and rolling
    them into "the layout changed" makes an auditor open the file to find out
    which.
    """
    sent, back = list(template.keys), list(returned.keys)
    labels = dict(zip(back, returned.headers, strict=False))
    labels.update(dict(zip(sent, template.headers, strict=False)))

    gaps: list[Gap] = []
    where = f"{filename} · {returned.sheet_name}" if filename else returned.sheet_name

    removed = [key for key in sent if key not in set(back)]
    if removed:
        gaps.append(
            Gap(
                code=GapCode.COLUMNS_REMOVED,
                headline=(f"{len(removed)} column(s) on the schedule we sent are not in what came back"),
                detail=f"{where}, against the template {template.sheet_name}.",
                evidence=tuple(labels.get(key, key) for key in removed),
            )
        )

    added = [key for key in back if key not in set(sent)]
    if added:
        gaps.append(
            Gap(
                code=GapCode.COLUMNS_ADDED,
                headline=f"{len(added)} column(s) came back that the schedule we sent did not have",
                detail=f"{where}, against the template {template.sheet_name}.",
                evidence=tuple(labels.get(key, key) for key in added),
            )
        )

    if not removed and not added and sent != back:
        gaps.append(
            Gap(
                code=GapCode.COLUMNS_REORDERED,
                headline="The columns came back in a different order",
                detail=(
                    f"{where}, against the template {template.sheet_name}. No column was added or removed."
                ),
                evidence=tuple(returned.headers),
            )
        )

    if normalise_header(template.sheet_name) != normalise_header(returned.sheet_name):
        gaps.append(
            Gap(
                code=GapCode.SHEET_RENAMED,
                headline=f"The sheet was renamed to '{returned.sheet_name}'",
                detail=(
                    f"Matched to the template sheet '{template.sheet_name}' by its columns, not by its name."
                ),
                evidence=(template.sheet_name, returned.sheet_name),
            )
        )
    return gaps


# ------------------------------------------------------------------ the arrivals
def _label(kind: DocumentKind | None) -> str:
    return DOCUMENT_KIND_LABELS.get(kind, "an unnamed document") if kind else "an unnamed document"


def _answers(kind: DocumentKind | None, arrivals: Sequence[Arrival]) -> tuple[str, ...]:
    """Filenames that answer an ask for one kind.

    What the sheets were read as, never the filename and never what the upload
    form claimed - the same rule the request matcher applies, for the same
    reason: a file called sales_register.xlsx is a claim, not a document kind.
    """
    if kind is None:
        return ()
    return tuple(arrival.filename for arrival in arrivals if arrival.is_kind(kind))


async def _received(session: AsyncSession, case_id: uuid.UUID) -> list[Arrival]:
    """Everything the taxpayer put on the case. Outbound files are not that."""
    return [
        arrival
        for arrival in await arrivals_for(session, case_id)
        if arrival.pack is not DocumentPack.OUTBOUND
    ]


# ------------------------------------------------------------------- the record
async def _letters(session: AsyncSession, case_id: uuid.UUID) -> list[Correspondence]:
    """Letters that actually went to the taxpayer and asked for something.

    A findings communication is excluded because it asks for nothing; a draft
    is excluded because nobody has been told it. What is left is the ask, in
    the auditor's own words.
    """
    rows = await session.execute(
        select(Correspondence)
        .where(
            Correspondence.case_id == case_id,
            Correspondence.status == CorrespondenceStatus.SENT,
            Correspondence.kind.in_(
                (CorrespondenceType.INFORMATION_REQUEST, CorrespondenceType.FOLLOW_UP_REQUEST)
            ),
        )
        .order_by(Correspondence.created_at)
    )
    return list(rows.scalars())


async def _templates(session: AsyncSession, case_id: uuid.UUID) -> list[tuple[CaseDocument, str]]:
    """Every blank workbook that went out, with the letter it went out on."""
    rows = await session.execute(
        select(CaseDocument, Correspondence.subject)
        .join(CorrespondenceAttachment, CorrespondenceAttachment.document_id == CaseDocument.id)
        .join(Correspondence, Correspondence.id == CorrespondenceAttachment.correspondence_id)
        .where(
            CaseDocument.case_id == case_id,
            CaseDocument.pack == DocumentPack.OUTBOUND,
            Correspondence.status == CorrespondenceStatus.SENT,
        )
        .order_by(CaseDocument.uploaded_at, CaseDocument.filename)
    )
    seen: set[uuid.UUID] = set()
    templates: list[tuple[CaseDocument, str]] = []
    for document, subject in rows.all():
        # The same blank schedule is deliberately reused across a request and
        # its follow-up. It is one template and is compared once.
        if document.id in seen:
            continue
        seen.add(document.id)
        templates.append((document, subject))
    return templates


async def _request_items(session: AsyncSession, case_id: uuid.UUID) -> list[tuple[RequestItem, str]]:
    """Approved request items, with the request number each belongs to."""
    rows = await session.execute(
        select(RequestItem, TaxpayerRequest.request_number)
        .join(TaxpayerRequest, TaxpayerRequest.id == RequestItem.request_id)
        .where(TaxpayerRequest.case_id == case_id)
        .order_by(TaxpayerRequest.created_at, RequestItem.description)
    )
    return [(item, number) for item, number in rows.all()]


async def _returned_sheets(session: AsyncSession, case_id: uuid.UUID) -> list[tuple[PackSheet, CaseDocument]]:
    """Sheets of received workbooks, with the file each was read out of."""
    rows = await session.execute(
        select(PackSheet, CaseDocument)
        .join(CaseDocument, CaseDocument.id == PackSheet.document_id)
        .where(
            PackSheet.case_id == case_id,
            PackSheet.included.is_(True),
            CaseDocument.pack != DocumentPack.OUTBOUND,
            CaseDocument.superseded_by.is_(None),
        )
        .order_by(PackSheet.position)
    )
    return [(sheet, document) for sheet, document in rows.all()]


# ------------------------------------------------------------------ the compare
def _template_gaps(
    templates: Sequence[tuple[CaseDocument, str]],
    returned: Sequence[tuple[str, SheetShape]],
) -> tuple[list[Gap], list[Asked], int, list[str]]:
    """Every blank schedule that went out, against what came back on it."""
    gaps: list[Gap] = []
    asked: list[Asked] = []
    read = 0
    unreadable: list[str] = []

    for document, subject in templates:
        try:
            shapes = _shapes(document)
        except Exception as error:  # noqa: BLE001 - an unreadable template is reported, not fatal
            unreadable.append(f"{document.filename}: {type(error).__name__}")
            continue
        read += 1

        answered: list[str] = []
        mine: list[Gap] = []
        for shape in shapes:
            paired = _pair(shape, returned)
            if paired is None:
                mine.append(
                    Gap(
                        code=GapCode.SHEET_NOT_RETURNED,
                        headline=f"Nothing came back on the '{shape.sheet_name}' schedule we sent",
                        detail=(
                            f"Sent as {document.filename} with '{subject}'. No received sheet "
                            "carries its name or enough of its columns to be it."
                        ),
                        evidence=(document.filename, shape.sheet_name),
                    )
                )
                continue
            filename, back = paired
            answered.append(filename)
            mine.extend(compare_shape(shape, filename, back))

        if not answered:
            mine.append(
                Gap(
                    code=GapCode.TEMPLATE_NOT_RETURNED,
                    headline=f"The schedule {document.filename} has not come back",
                    detail=f"Sent with '{subject}'. Nothing received matches any sheet on it.",
                    evidence=(document.filename,),
                )
            )

        asked.append(
            Asked(
                source=AskSource.TEMPLATE,
                document_kind=None,
                what=f"The schedule {document.filename}, filled in and returned",
                origin=subject,
                answered_by=tuple(dict.fromkeys(answered)),
                incomplete=any(gap.code in _INCOMPLETE_CODES for gap in mine),
            )
        )
        gaps.extend(mine)
    return gaps, asked, read, unreadable


def _unasked(asked: Sequence[Asked], arrivals: Sequence[Arrival]) -> list[Gap]:
    """Documents that came back against nothing anybody asked for.

    Kept rather than discarded, and never called an error: a taxpayer who sends
    something useful nobody thought to request has still sent something useful.
    The internal kinds are not in this - the auditor put those on the case
    themselves, so of course nothing asked for them.

    Only ever called with the whole ask in hand. "Nothing on the record asks for
    this" is a claim about a record, and an email nobody could read is a record
    this has not seen: asserting it there would report every file the taxpayer
    sent as unasked, on the strength of not having looked.
    """
    wanted = {item.document_kind for item in asked if item.document_kind is not None}
    named = {name for item in asked for name in item.answered_by}
    gaps: list[Gap] = []
    for arrival in arrivals:
        kinds = arrival.read_kinds or frozenset({arrival.stated_kind})
        if arrival.filename in named:
            continue
        if any(kind in INTERNAL_KINDS for kind in kinds):
            continue
        if wanted & kinds:
            continue
        gaps.append(
            Gap(
                code=GapCode.ARRIVED_UNASKED,
                headline=f"{arrival.filename} answers nothing that was asked for",
                detail=(
                    f"Read as {', '.join(sorted(_label(kind) for kind in kinds))}. It is on the "
                    "case and is not being set aside - nothing on the record asks for it."
                ),
                document_kind=next(iter(kinds), None),
                evidence=(arrival.filename,),
            )
        )
    return gaps


async def _confirmed_readings(
    session: AsyncSession, case_id: uuid.UUID
) -> dict[uuid.UUID, CorrespondenceAskReading]:
    """Every reading recorded on this case, by the letter it belongs to."""
    rows = await session.execute(
        select(CorrespondenceAskReading).where(CorrespondenceAskReading.case_id == case_id)
    )
    return {reading.correspondence_id: reading for reading in rows.scalars()}


async def assess(session: AsyncSession, case_id: uuid.UUID) -> Completeness:
    """What was asked for on this case, against what the taxpayer sent back.

    An email's ask counts only once an auditor has confirmed a model's reading
    of it - see ``ask_review``. This function never calls a model itself and
    never guesses at what an unconfirmed reading might have meant; a letter
    still awaiting review contributes nothing to the comparison and is
    reported as awaiting it, the same shape as a letter no model could read at
    all. Confirming is done from the review screen, not from here.
    """
    letters = await _letters(session, case_id)
    templates = await _templates(session, case_id)
    items = await _request_items(session, case_id)
    arrivals = await _received(session, case_id)
    returned = _returned_shapes(await _returned_sheets(session, case_id))
    readings = await _confirmed_readings(session, case_id)

    basis_counts = {
        "letters_recorded": len(letters),
        "templates_sent": len(templates),
        "request_items": len(items),
        "documents_received": len(arrivals),
    }
    if not (letters or templates or items):
        return Completeness(
            received=tuple(arrival.filename for arrival in arrivals),
            basis=Basis(**basis_counts),
            not_run=(
                "Nothing has been asked of this taxpayer on the record, so there is nothing to "
                "compare what arrived against. Record the email you sent under Correspondence to "
                "taxpayer, with the workbooks that went out on it."
            ),
        )

    asked: list[Asked] = []
    gaps: list[Gap] = []

    # --- what the structured request asked for ---------------------------
    for item, number in items:
        asked.append(
            Asked(
                source=AskSource.REQUEST_ITEM,
                document_kind=item.document_kind,
                what=item.description,
                origin=number,
                answered_by=_answers(item.document_kind, arrivals),
            )
        )

    # --- what the emails asked for, where an auditor has confirmed it -----
    letters_confirmed, discarded, reason = 0, 0, ""
    for letter in letters:
        reading = readings.get(letter.id)
        if reading is None or not reading.confirmed:
            if reading is not None and not reading.read:
                reason = reason or reading.reason
            continue
        letters_confirmed += 1
        discarded += reading.discarded
        for entry in reading.confirmed_items or []:
            raw_kind = entry.get("document_kind")
            kind = DocumentKind(raw_kind) if raw_kind else None
            asked.append(
                Asked(
                    source=AskSource.EMAIL,
                    document_kind=kind,
                    what=entry.get("what", ""),
                    quote=entry.get("quote", ""),
                    origin=letter.subject,
                    answered_by=_answers(kind, arrivals),
                )
            )
    awaiting_review = len(letters) - letters_confirmed

    # --- what the blank schedules asked for ------------------------------
    template_gaps, template_asks, templates_read, unreadable = _template_gaps(templates, returned)
    asked.extend(template_asks)
    gaps.extend(template_gaps)

    # --- and the arithmetic over all of it -------------------------------
    #
    # The internal kinds are deliberately not excluded here. They are excluded
    # from _unasked, where the claim is "nothing on the record asked for this";
    # an ask is the opposite - somebody wrote it down - and suppressing a VAT
    # return an auditor did explicitly request would hide a real gap to enforce
    # a rule about a request they did not make.
    for item in asked:
        if item.arrived or not item.checkable:
            continue
        if item.source is AskSource.TEMPLATE:
            continue  # already reported as its own gap, with the sheets named
        gaps.append(
            Gap(
                code=GapCode.NOT_RECEIVED,
                headline=f"Nothing has arrived against: {item.what}",
                detail=(f"Asked for on {item.origin}." if item.origin else "Asked for on the record.")
                + (
                    ""
                    if item.document_kind is None
                    else f" Nothing on the case reads as {_label(item.document_kind)}."
                ),
                document_kind=item.document_kind,
                evidence=(item.quote,) if item.quote else (),
            )
        )

    # Only where every letter's ask is settled. See _unasked.
    if awaiting_review == 0:
        gaps.extend(_unasked(asked, arrivals))

    return Completeness(
        asked=tuple(asked),
        gaps=tuple(gaps),
        received=tuple(arrival.filename for arrival in arrivals),
        basis=Basis(
            **basis_counts,
            letters_confirmed=letters_confirmed,
            letters_awaiting_review=awaiting_review,
            letters_reason=reason,
            quotes_discarded=discarded,
            templates_read=templates_read,
            templates_unreadable=tuple(unreadable),
        ),
    )
