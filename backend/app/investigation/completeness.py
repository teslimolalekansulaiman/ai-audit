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

A workbook that went out with a letter is usually not a fourth thing asked for
but the layout of one of the three: "send the purchase register, in this form".
Which document a schedule is the layout of is read off the schedule's own
headings by the classifier every returned sheet goes through, and a schedule
that reads as a document the letter asks for belongs to that ask - its row, its
comparison, its gap. Counting it separately is how an email asking for four
documents with a layout for each was reported as eight asks with six missing.
What comes back is compared with the layout it was asked in, and where the
taxpayer sent their own export rather than the layout filled in, column by
column on what each column holds rather than on what it is called - an export
in another language carrying every column asked for has not come back short.

And one thing that is not a comparison of files at all. A taxpayer answers a
request in prose as often as in documents - explaining a movement, saying a
record is not held, promising a schedule next week - and an ask like "explain
the fall in output tax" can never be settled by a file arriving or not arriving.
Their reply is read too, behind the same auditor gate (see ``reply_review``),
and what it says is carried onto the ask it speaks to.

It is carried, not applied. A reply never turns a missing document into a
received one: a taxpayer writing "the bank statements are attached" has made a
statement, and whether the file is on the case is a question about the file. The
one thing a reply can settle by itself is an ask that was never a document, and
only where it actually answered it.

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

import re
import uuid
from collections import Counter
from collections.abc import Container, Mapping, Sequence
from dataclasses import dataclass, field, replace
from enum import StrEnum

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..ai.quoting import flatten
from ..ai.reply import STANCE_LABELS, Stance
from ..domain.documents import DOCUMENT_KIND_LABELS, DocumentKind, DocumentPack
from ..ingest.canonical import TABULAR_KINDS
from ..ingest.classify import CONFIDENT, TIE, classify_sheet
from ..ingest.mapper import HEADER_SCAN, find_header_row, header_at, map_headers, normalise_header
from ..ingest.workbook import read_sheet
from ..models import CaseDocument
from ..rules.declared import DeclaredCheck
from .enums import REQUEST_KINDS, CorrespondenceStatus, CorrespondenceType, RequestStatus
from .matching import Arrival, arrivals_for
from .models import (
    Correspondence,
    CorrespondenceAskReading,
    CorrespondenceAttachment,
    CorrespondenceReplyReading,
    Dataset,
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
#: period line and a merged banner above the real thing - and the same depth the
#: upload reads a returned sheet to, so the two sides of one comparison cannot
#: disagree about where a table starts. They did: a bank statement's headings
#: sit on row 13 under its bank, account and period lines, and twelve rows read
#: its period line as its columns.
_HEADER_SCAN = HEADER_SCAN

#: Rows read to decide what a schedule we sent is the layout of. A blank
#: schedule is its headings and nothing else; one sent with a few example rows
#: is read on them too, which only ever helps tell a register's direction.
_LAYOUT_ROWS = 40

#: Below this share of a template's columns in common, two sheets are not the
#: same schedule and pairing them would report an entire layout as "changed".
_PAIR_THRESHOLD = 0.5

#: How a header was read. Stored beside the cached header row, because a cache
#: written by an earlier reading is an answer to a different question - a file
#: attached before two-tier headers were understood carries its title as its
#: only column, and trusting that would keep reporting the old answer forever.
_HEADER_VERSION = "3"

#: Where that marker is kept inside the cached map. A worksheet name cannot
#: contain a colon, so this can never be mistaken for a sheet.
_HEADER_VERSION_KEY = "::header-version"

#: Where what each sheet of a sent workbook is the layout of is kept, beside its
#: header rows and under the same version. See :class:`Layout`.
_LAYOUT_KEY = "::layout"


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
    #: Settled by what the taxpayer wrote rather than by a file. Reachable only
    #: for an ask no document answers - an explanation, a confirmation - and
    #: only where a confirmed reading of their reply says the reply answered it.
    #: A document ask never reaches this state however the reply is worded.
    ANSWERED_IN_REPLY = "ANSWERED_IN_REPLY"


ASK_STATE_LABELS = {
    AskState.RECEIVED: "Received",
    AskState.MISSING: "Missing",
    AskState.INCOMPLETE: "Incomplete",
    AskState.NEEDS_REVIEW: "Needs auditor review",
    AskState.ANSWERED_IN_REPLY: "Answered in their reply",
}


class ShapeBasis(StrEnum):
    """What the columns of an arrival were compared against.

    Two comparisons, and they make different claims. A schedule is measured
    against the blank workbook that went out, which is the taxpayer's own
    instruction and catches a column they removed. Everything else is measured
    against the canonical fields the engine reads, which catches a file the
    analysis cannot work with - and reaches the documents nobody sent a
    template for, which is most of them.

    Named rather than collapsed into a flag, because "it still has the columns
    we asked for" and "it has the columns we need" are not the same statement
    and an auditor acts on them differently. Rule 2 of this codebase in an
    enum: a check degrades to the strongest test the available columns support,
    and says which basis it used.
    """

    #: The blank schedule that went out with the request.
    TEMPLATE = "TEMPLATE"
    #: The canonical fields the analysis reads for this kind of document.
    SCHEMA = "SCHEMA"
    #: Neither was available - no schedule went out, and the file was not read
    #: as a kind the engine has a schema for. Not a pass and not a failure.
    NONE = "NONE"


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
    #: A file was put against this ask and its sheets read as something else.
    #: Different from NOT_RECEIVED in the only way that matters to the letter:
    #: they sent something, and asking again as though they sent nothing is how
    #: a chase reads as an accusation to a taxpayer who did answer.
    WRONG_KIND = "WRONG_KIND"
    #: The file arrived, was the right kind, and the columns the canonical
    #: schema requires are not in it.
    #:
    #: Measured against the schema rather than against a blank template, so it
    #: reaches the files nobody sent a template for - which is most of them.
    FIELDS_NOT_FOUND = "FIELDS_NOT_FOUND"
    #: A worksheet came back on a schedule that no sheet we sent accounts for.
    #:
    #: The mirror of SHEET_NOT_RETURNED. Not a shortfall: the taxpayer filled in
    #: the schedule and put something else beside it, which is ordinary, and the
    #: auditor decides whether it bears on anything.
    SHEET_ADDED = "SHEET_ADDED"
    #: The sheet carries more than one table, and only the first was read.
    #:
    #: The shape comparison beside this one reads a header band and cannot see
    #: it: a schedule returned with its own columns intact and somebody's
    #: working paper appended underneath is unchanged on row 1 and a different
    #: file everywhere else. Raised off the parse, which is the only thing that
    #: reads to the bottom of the sheet.
    SECOND_TABLE = "SECOND_TABLE"
    #: The document came back in the taxpayer's own layout rather than on the
    #: schedule that went out for it, and was compared with the schedule column
    #: by column on what each column holds.
    #:
    #: Not a shortfall in itself: an accounting system's own export is the
    #: ordinary answer to a request, and the headings it uses say nothing about
    #: whether it carries what was asked for. What it is missing is raised
    #: beside this as COLUMNS_REMOVED, against the schedule's own headings.
    OWN_LAYOUT = "OWN_LAYOUT"


#: The three comparisons this module draws, declared beside the code that draws
#: them so the catalogue can report them without a sentence being typed into it.
#: See :mod:`app.rules.declared`.
DECLARES: tuple[DeclaredCheck, ...] = (
    DeclaredCheck(
        code="COMP-ASKED-001",
        name="Asked for and never arrived",
        what_is_checked=(
            "Every item a confirmed reading of the outbound correspondence identified as "
            "requested, against what is attached to the case."
        ),
        means=(
            "A shortfall is a fact about the exchange, not about the taxpayer. A schedule may "
            "be in the post, refused for a reason they have given, or genuinely not held."
        ),
        settled_by=("The document itself, or the taxpayer's answer saying why it is not held",),
    ),
    DeclaredCheck(
        code="COMP-SHAPE-001",
        name="Returned in a different shape from the one sent",
        what_is_checked=(
            "Sheets and column headers of a returned workbook against the blank template that "
            "went out with the request, in both directions - what we sent that did not come "
            "back, and what came back that we did not send. A document returned in the "
            "taxpayer's own layout rather than on the template sent for it is compared column "
            "by column on the field each column reads as, not on its heading."
        ),
        means=(
            "Columns removed or a sheet missing mean the schedule came back narrower than it "
            "was asked for. A renamed tab, a reordered column, an added column, an added "
            "worksheet or the taxpayer's own layout carrying every column asked for are "
            "reported and are not shortfalls: the schedule came back whole."
        ),
        settled_by=("The schedule again, on the template that was sent",),
    ),
    DeclaredCheck(
        code="COMP-KIND-001",
        name="Received, but not the document that was asked for",
        what_is_checked=(
            "The document type each arrival was filed under, against what its worksheets "
            "were actually read as."
        ),
        means=(
            "They sent something and it is not what was requested - a return where the sales "
            "register was asked for. The item is still outstanding, but a chase written as "
            "though nothing arrived would be wrong about the exchange."
        ),
        settled_by=("The document that was asked for, or confirmation that this is it",),
    ),
    DeclaredCheck(
        code="COMP-SCHEMA-001",
        name="Returned without the columns the analysis needs",
        what_is_checked=(
            "The columns of every attached register, statement and listing against the "
            "canonical fields the engine reads, whether or not a template was ever sent."
        ),
        means=(
            "A required field no column could be bound to is a check that cannot run. It is "
            "reported here rather than as a finding against the taxpayer, because it is a "
            "property of the file."
        ),
        settled_by=("The same document carrying the missing column",),
    ),
    DeclaredCheck(
        code="COMP-TABLES-001",
        name="Returned with more than one table on a sheet",
        what_is_checked=(
            "Where the reading of each attached workbook stopped, against the rest of the sheet below it."
        ),
        means=(
            "A sheet holding a second table under its own header was read down to that line and "
            "no further. The rows below are in the file and in no figure drawn from it, so every "
            "total for this document is a total of the first table only."
        ),
        settled_by=("The same document with one table to a sheet, or what the second block is",),
    ),
    DeclaredCheck(
        code="COMP-UNASKED-001",
        name="Arrived without being asked for",
        what_is_checked="Documents attached to the case that answer none of the open requests.",
        means=(
            "Not a criticism and not a gap. A taxpayer sending more than was asked for is "
            "ordinary, and the auditor decides whether it bears on anything."
        ),
    ),
)


#: Differences that mean a file arrived but is not the file that was asked for.
#: A renamed sheet or a reordered column is not one of these: the schedule came
#: back whole, and chasing a taxpayer over the name of a tab is how a screen
#: teaches an auditor to stop reading it. An added column is not one either -
#: the taxpayer supplied more than was asked for, which is not a shortfall.
#: FIELDS_NOT_FOUND joins them: a register with no column anyone could read as
#: the invoice date is a register the engine cannot test dates on, and that is
#: the taxpayer's to fix rather than something to work around quietly. So does
#: SECOND_TABLE, for the same reason read the other way round: the columns were
#: all there and part of the sheet was never reached, and rows nothing read are
#: rows nothing can test.
_INCOMPLETE_CODES = frozenset(
    {
        GapCode.COLUMNS_REMOVED,
        GapCode.SHEET_NOT_RETURNED,
        GapCode.FIELDS_NOT_FOUND,
        GapCode.SECOND_TABLE,
    }
)


def ask_key(source: AskSource, what: str) -> str:
    """The handle for one ask. See :attr:`Asked.key`."""
    return f"{source.value}:{flatten(what)[:80]}"


@dataclass(frozen=True, slots=True)
class ReplyAnswer:
    """What the taxpayer's reply said about one ask, in their own words.

    Carried onto the ask rather than kept in a list of its own, because the
    question an auditor is asking when they read it is about that ask: "has
    anyone told me why this has not come?" A separate panel of replies makes
    them cross-reference two screens to find out.
    """

    stance: Stance
    #: The words from the reply, verbatim and in the language they were written.
    #: Verified against the reply before it was ever stored, and confirmed by an
    #: auditor before it reached here.
    quote: str
    #: The subject line of the reply it was read from.
    letter: str = ""

    @property
    def label(self) -> str:
        return STANCE_LABELS[self.stance]

    @property
    def settles_a_non_document_ask(self) -> bool:
        """Whether this alone can close an ask no file would answer.

        Only ANSWERED. A promise to send, a refusal, or a mention in passing all
        leave the ask open - they tell an auditor what to expect, which is worth
        having on the row and is not the same as an answer.
        """
        return self.stance is Stance.ANSWERED


@dataclass(frozen=True, slots=True)
class ReplyNote:
    """Something the taxpayer's reply raised that answers no ask.

    It settles nothing and moves no state. Shown, and that is all.
    """

    note: str
    quote: str
    #: The subject line of the reply it was read from.
    letter: str = ""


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
    #: Whether the columns of what arrived were compared against anything.
    #:
    #: It is carried explicitly because the alternative - a screen showing
    #: nothing under "shape" - looks exactly like a file that came back
    #: perfect, which is the false pass rule 2 exists to prevent.
    #:
    #: It used to be true only where a blank schedule went out, which is a
    #: minority of asks, so most arrivals reported "not checked" while the
    #: schema comparison beside it had in fact read every column they carried
    #: and had nowhere to say so.
    shape_checked: bool = False
    #: Which of the two it was compared against. Never inferred on the screen:
    #: what a verdict was measured against is part of the verdict.
    shape_basis: ShapeBasis = ShapeBasis.NONE
    #: What the taxpayer's reply said about this ask, where one has been
    #: recorded and an auditor has confirmed the reading of it.
    replies: tuple[ReplyAnswer, ...] = ()
    #: The schedules that went out as the layout to return this in - a
    #: workbook, or one sheet of it where it carried more than one.
    #:
    #: A schedule sent with a request is how the document should come back,
    #: not a second thing to send. It used to be counted as one: an email asking
    #: for four documents with a layout attached for each read as eight asks
    #: and six outstanding, each missing document twice over.
    layouts: tuple[str, ...] = ()

    @property
    def key(self) -> str:
        """A stable handle for this ask, so a difference can name the ask it is about.

        Built from what was asked and where it was asked, rather than a row id,
        because the asks are assembled from three records on every request and
        nothing about them is persisted. Two asks worded identically from the
        same source are the same ask - and would be one row on the screen
        either way.
        """
        return ask_key(self.source, self.what)

    @property
    def answered_in_reply(self) -> bool:
        """Whether their reply answered this outright.

        Never consulted for a document ask. A file is on the case or it is not,
        and no wording in a reply changes which.
        """
        return any(answer.settles_a_non_document_ask for answer in self.replies)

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
            # The only place a reply can settle anything. An explanation asked
            # for in words is answered in words or it is not, and no file
            # arriving would have told us either way.
            return AskState.ANSWERED_IN_REPLY if self.answered_in_reply else AskState.NEEDS_REVIEW
        if not self.answered_by:
            # Deliberately not softened by a reply. "The statements are
            # attached" and "we no longer hold them" are both worth reading -
            # and both leave the document missing. The words appear on the row;
            # they do not change the state.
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
    #: The ask this difference is about - ``Asked.key`` - so a screen can put it
    #: on that ask's row rather than in a second list beside it. Empty on a gap
    #: that belongs to no ask, which is what ARRIVED_UNASKED means by
    #: definition.
    ask_key: str = ""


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
    #: Items on a request that has been drafted and not yet sent. Not part of
    #: the comparison - nobody has been asked for them - and shown so a drafted
    #: request is not silently invisible.
    request_items_not_sent: int = 0
    documents_received: int = 0
    #: Replies from the taxpayer on the record.
    replies_recorded: int = 0
    #: Confirmed by an auditor, and so read onto the asks below.
    replies_confirmed: int = 0
    #: Recorded but not yet confirmed. Nothing in them reaches an ask.
    replies_awaiting_review: int = 0
    #: Why a reply could not be read, for the ones still awaiting review
    #: because of that. Shown as written.
    replies_reason: str = ""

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
    #: Confirmed answers from a reply that name an ask no longer on the list.
    #:
    #: Reachable when the file arrives between a reply being read and the
    #: reading being confirmed: the schedule row it named is folded into the
    #: document row it answers, and the key it was confirmed against is gone.
    #: Kept and shown rather than dropped - an auditor confirmed these words,
    #: and a confirmation that silently evaporates is worse than one shown in
    #: the wrong place.
    unplaced_replies: tuple[ReplyAnswer, ...] = ()
    #: What the taxpayer said that answered nothing anybody asked for, where an
    #: auditor has confirmed it. Carried here so it reaches the same screen the
    #: asks do - a remark that the accounting system changed mid-period is worth
    #: more to an auditor than most of what is on the ledger, and it would
    #: otherwise be visible only inside the reply's own review card.
    notes: tuple[ReplyNote, ...] = ()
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


def _reads_as_labels(row: Sequence[object]) -> bool:
    """Whether a row could be part of a header: words, and no figures."""
    cells = [cell for cell in row if cell is not None and str(cell).strip()]
    return bool(cells) and not any(_looks_like_a_figure(str(cell)) for cell in cells)


def _occupied(row: Sequence[object]) -> set[int]:
    """Which columns a row actually writes in."""
    return {index for index, cell in enumerate(row) if cell is not None and str(cell).strip()}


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

    "Widest" means the most cells written in, and it is compared against the
    same measure of the best row so far. It used to be compared against the
    *length of the stored row*, which is the width of the sheet - so the first
    acceptable row set a bar no later row could clear, and the answer was
    always the first one. A trial balance opening with a merged period banner
    therefore had its columns read as the period.
    """
    best: list[object] = []
    seen = 0
    for row in rows[:_HEADER_SCAN]:
        if not _reads_as_labels(row):
            continue
        written = len(_occupied(row))
        if written > seen:
            best, seen = list(row), written
    return best


def _banded(rows: Sequence[Sequence[object]]) -> tuple[Sequence[object], Sequence[object]] | None:
    """Two rows that are one header in two tiers, where a sheet has them.

    A schedule that reports a figure under more than one heading writes the
    headings once and the leaves under them: an opening balance, a movement and
    a closing balance, each split into debit and credit. Read as one row that is
    six columns called debit, credit, debit, credit, debit, credit - and the
    closing credit going missing is then invisible, because a *debit* is still
    present somewhere. Read as two, it is one named column: closing / credit.

    Found by occupancy rather than by merged cells, which the workbook reader
    does not expose - it opens sheets read-only, and a register is too large to
    open any other way for the sake of a header. Two adjacent label rows are
    tiers of one header when together they write in more columns than either
    does alone: that is what a group label spanning its leaves looks like from
    the values, and it is the same in any language. A title above a header row
    does not qualify, because the title writes where the header already does.
    """
    best: tuple[Sequence[object], Sequence[object]] | None = None
    reach = 0
    window = list(rows[:_HEADER_SCAN])
    for index in range(len(window) - 1):
        upper, lower = window[index], window[index + 1]
        if not (_reads_as_labels(upper) and _reads_as_labels(lower)):
            continue
        above, below = _occupied(upper), _occupied(lower)
        together = len(above | below)
        if together > len(above) and together > len(below) and together > reach:
            best, reach = (upper, lower), together
    return best


def _join(upper: Sequence[object], lower: Sequence[object]) -> list[str]:
    """One label per column, from a header written over two rows.

    A group label reaches the leaves beneath it and no further. It is carried
    rightwards only across columns the lower row writes in, which is where a
    merge would have put it; a column the lower row leaves empty keeps whatever
    the upper row wrote there and nothing else, which is how the columns that
    span both tiers - an account number, a name - come back as themselves
    rather than as the group to their left.
    """
    width = max(len(upper), len(lower))
    out: list[str] = []
    carried = ""
    for index in range(width):
        top = str(upper[index]).strip() if index < len(upper) and upper[index] is not None else ""
        leaf = str(lower[index]).strip() if index < len(lower) and lower[index] is not None else ""
        if top:
            carried = top
        if leaf:
            out.append(f"{carried} / {leaf}".strip(" /") if carried else leaf)
        else:
            out.append(top)
            carried = top if top else carried
    return [label for label in out if label]


def _header_band(rows: Sequence[Sequence[object]]) -> list[str]:
    """The column names of a sheet, with a two-tier header read as one."""
    pair = _banded(rows)
    if pair is not None:
        return _join(*pair)
    return [str(cell).strip() for cell in _header_row(rows) if cell is not None and str(cell).strip()]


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


def _current(document: CaseDocument) -> dict:
    """The reading cached with a sent workbook, made again where it is stale.

    And kept once it has been made again. A cache written by an earlier reading
    used to be passed over and the file re-read on every request without the
    answer being stored, so every workbook attached before a reading changed
    was opened each time this screen was - the cost the cache exists to remove,
    paid for ever on exactly the cases that had been running longest.
    """
    cached = document.sheet_headers or {}
    stamp = cached.get(_HEADER_VERSION_KEY) or [""]
    if str(stamp[0]) == _HEADER_VERSION:
        return cached
    fresh = cache_headers(document)
    document.sheet_headers = fresh
    return fresh


def _shapes(document: CaseDocument) -> list[SheetShape]:
    """Every sheet of one workbook, as its column names.

    Read from the cache the workbook was attached with where there is one. A
    blank schedule's header row cannot change after it has gone to the
    taxpayer, and computing it on demand meant opening and parsing every
    outbound workbook on the case every time this screen was opened - the only
    slow thing on it, repeated for an answer that was settled the day the file
    was sent.

    Falling back to the file is not a failure path: an empty entry means the
    header row could not be found rather than that the sheet has no columns,
    and a file that cannot be opened at all says so here, where the caller
    reports it.

    Reading the file opens an outbound document, which the storage rule for them
    forbids being done casually. That rule exists so an empty template is never
    *parsed* - never turned into a dataset, never counted as a population a rule
    could pass against. None of that happens here: the header row is read and
    the file is closed.
    """
    cached = _current(document)
    shapes: list[SheetShape] = []
    for name in document.sheet_names or [""]:
        sheet = name or "Sheet1"
        stored = [str(header) for header in cached.get(sheet, []) if str(header).strip()]
        if stored:
            shapes.append(SheetShape(sheet_name=sheet, headers=tuple(stored)))
            continue
        _, rows = read_sheet(document.data, name or None, max_rows=_HEADER_SCAN)
        shapes.append(SheetShape(sheet_name=sheet, headers=tuple(_header_band(rows))))
    return shapes


@dataclass(frozen=True, slots=True)
class Layout:
    """One sheet of a workbook we sent, read as the layout of a document.

    An auditor who asks for the purchase register and attaches the layout to
    return it in has asked for one thing, and the attachment says how. Which
    document a schedule is the layout of is read off the schedule itself, by
    the same classifier that reads every sheet the taxpayer sends back - its
    headings and its title - so a schedule and the file returned on it are
    judged by one reader and cannot be held to two standards.

    Read, never filed. Nothing here gives the schedule a document type, a slot
    or a dataset: a blank purchase register read as a purchase register with no
    invoices in it is exactly the empty population the storage rule for sent
    files exists to keep away from the rules. What the reading settles is which
    ask the schedule belongs to, and how its columns read for that kind.
    """

    sheet_name: str
    #: Every kind the sheet reads as equally well, best first. One, almost
    #: always; two where the sheet itself does not separate them - a register
    #: layout naming neither customer nor supplier - and none where it reads as
    #: nothing the engine knows, or not clearly enough to act on.
    kinds: tuple[DocumentKind, ...] = ()
    #: The sheet's columns as read for each of those kinds: the header row the
    #: mapper finds for that kind, a heading written over two rows read as one.
    #: The same reading a sheet returned on it gets, so the two are compared
    #: like for like.
    headers: tuple[tuple[DocumentKind, tuple[str, ...]], ...] = ()

    def headers_for(self, kind: DocumentKind) -> tuple[str, ...]:
        return next((found for read_as, found in self.headers if read_as is kind), ())

    def as_dict(self) -> dict:
        return {
            "kinds": [kind.value for kind in self.kinds],
            "headers": {kind.value: list(found) for kind, found in self.headers},
        }

    @classmethod
    def from_dict(cls, sheet_name: str, stored: object) -> Layout:
        if not isinstance(stored, dict):
            return cls(sheet_name=sheet_name)
        kinds: list[DocumentKind] = []
        for value in stored.get("kinds") or ():
            try:
                kinds.append(DocumentKind(value))
            except ValueError:
                continue
        headers = stored.get("headers") or {}
        return cls(
            sheet_name=sheet_name,
            kinds=tuple(kinds),
            headers=tuple(
                (kind, tuple(str(header) for header in headers.get(kind.value) or ())) for kind in kinds
            ),
        )


def _layout_kinds(name: str, rows: list[list[object]]) -> tuple[DocumentKind, ...]:
    """What a sheet we sent reads as, by the classifier the upload uses.

    Only a reading clear enough that the upload would act on it. A sheet two
    kinds read equally well as is both of them - which of the two it is can
    then be settled by which of them was asked for, and only that way. A sheet
    nothing reads as clearly is the layout of nothing, and keeps a row of its
    own rather than being attached to an ask on a guess.
    """
    reading = classify_sheet(name, rows)
    if reading.kind is not None:
        return (reading.kind,) if reading.confidence >= CONFIDENT else ()
    if not reading.alternatives:
        return ()
    leader = reading.alternatives[0][1]
    if leader < CONFIDENT:
        return ()
    return tuple(kind for kind, score in reading.alternatives if leader - score < TIE)


def _read_layout(name: str, rows: list[list[object]]) -> Layout:
    """One sheet of a sent workbook, read as the layout it is."""
    try:
        kinds = _layout_kinds(name, rows)
    except Exception:  # noqa: BLE001 - a sheet nothing could read is the layout of nothing
        return Layout(sheet_name=name)
    headers: list[tuple[DocumentKind, tuple[str, ...]]] = []
    for kind in kinds:
        row: Sequence[object] = []
        if kind in TABULAR_KINDS:
            index = find_header_row(rows, kind, scan=_HEADER_SCAN)
            if index is not None:
                row = header_at(rows, index, kind)
        found = (
            [str(cell).strip() for cell in row if cell is not None and str(cell).strip()]
            if row
            else _header_band(rows[:_HEADER_SCAN])
        )
        headers.append((kind, tuple(found)))
    return Layout(sheet_name=name, kinds=kinds, headers=tuple(headers))


def _layouts(document: CaseDocument) -> dict[str, Layout]:
    """What each sheet of a sent workbook is the layout of, by sheet."""
    stored = _current(document).get(_LAYOUT_KEY) or {}
    return {
        (name or "Sheet1"): Layout.from_dict(name or "Sheet1", stored.get(name or "Sheet1"))
        for name in document.sheet_names or [""]
    }


def cache_headers(document: CaseDocument) -> dict:
    """The header row of every sheet of a workbook, to store with it.

    And what each sheet is the layout of (see :class:`Layout`), read in the
    same pass for the same reason: a schedule cannot change after it has gone
    out, and reading it is the slow part.

    Called once when a file is attached. Returns the map rather than assigning
    it, so the caller decides whether a file that could not be opened is worth
    failing over - here it never is, and an unreadable workbook simply caches
    nothing and is read again next time.
    """
    headers: dict = {}
    layouts: dict[str, dict] = {}
    for name in document.sheet_names or [""]:
        try:
            _, read = read_sheet(document.data, name or None, max_rows=_LAYOUT_ROWS)
        except Exception:  # noqa: BLE001 - an unreadable sheet caches nothing
            continue
        rows = [list(row) for row in read]
        found = _header_band(rows[:_HEADER_SCAN])
        if found:
            headers[name or "Sheet1"] = found
        layouts[name or "Sheet1"] = _read_layout(name or "Sheet1", rows).as_dict()
    headers[_LAYOUT_KEY] = layouts
    # Stamped even when nothing could be read, so a workbook that caches no
    # header is not re-opened on every screen for the sake of finding that out
    # again - and so a cache from an earlier reading is never taken for this one.
    headers[_HEADER_VERSION_KEY] = [_HEADER_VERSION]
    return headers


@dataclass(frozen=True, slots=True)
class Returned:
    """One sheet the taxpayer sent back, as the comparison needs it."""

    filename: str
    shape: SheetShape
    #: What the sheet is analysed as, or what reading it proposed where nobody
    #: has settled it yet. None where neither has happened.
    kind: DocumentKind | None = None
    #: (canonical field, the heading it was read from), as the mapping the
    #: analysis ran on bound them. What lets a column be found by what it
    #: holds rather than by what it is called.
    fields: tuple[tuple[str, str], ...] = ()

    @property
    def where(self) -> str:
        return f"{self.filename} · {self.shape.sheet_name}"


def _bound_fields(sheet: PackSheet, kind: DocumentKind | None) -> tuple[tuple[str, str], ...]:
    """The fields the stored mapping bound on a sheet, with the heading of each.

    Only a mapping made for the kind the sheet is now read as. A sheet the
    auditor moved from one kind to another carries the old kind's mapping until
    it is read again, and its fields are another schema's.
    """
    mapping = sheet.mapping or {}
    if kind is None or mapping.get("document_kind") != kind.value:
        return ()
    return tuple(
        (str(binding.get("field")), str(binding.get("header")).strip())
        for binding in mapping.get("bindings") or ()
        if binding.get("column_index") is not None
        and binding.get("field")
        and str(binding.get("header") or "").strip()
    )


def _returned_shapes(sheets: Sequence[tuple[PackSheet, CaseDocument]]) -> list[Returned]:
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
    out: list[Returned] = []
    for sheet, document in sheets:
        kind = sheet.document_kind or sheet.detected_kind
        stored = [str(header) for header in (sheet.mapping or {}).get("headers", []) if str(header).strip()]
        headers = stored or _read_headers(document, sheet)
        if not headers:
            continue
        out.append(
            Returned(
                filename=document.filename,
                shape=SheetShape(sheet_name=sheet.sheet_name, headers=tuple(headers)),
                kind=kind,
                fields=_bound_fields(sheet, kind),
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
    if not row:
        return _header_band(rows)
    return [str(cell).strip() for cell in row if cell is not None and str(cell).strip()]


def _by_name(
    template: SheetShape, returned: Sequence[tuple[str, SheetShape]]
) -> tuple[str, SheetShape] | None:
    """The one returned sheet this template's name identifies, if it identifies one.

    A name is evidence of identity only where it tells two sheets apart. Every
    workbook a spreadsheet program creates is called Sheet1, in whatever
    language it was installed in, so on a case where two schedules went out and
    two came back the name matches everything and settles nothing - and the
    first match wins, which is how a trial balance came to be compared against
    an export schedule and reported as eleven columns removed.

    So the test is not "does a sheet carry this name" but "does exactly one".
    Stated that way it needs no list of the names a blank workbook is given,
    which would be a list in one language and a gap in every other.
    """
    wanted = normalise_header(template.sheet_name)
    matches = [entry for entry in returned if normalise_header(entry[1].sheet_name) == wanted]
    return matches[0] if len(matches) == 1 else None


def _overlap(template: SheetShape, returned: SheetShape) -> float:
    """What share of the template's own columns this sheet still carries."""
    wanted = set(template.keys)
    if not wanted:
        return 0.0
    return len(wanted & set(returned.keys)) / len(wanted)


def _shared_name(one: str, other: str) -> int:
    """How much two filenames have in common, as a count of shared word parts.

    A tie-break and nothing more. ``TP-TB-Structure`` and
    ``TP-TB wrong structure`` are plainly the same schedule to a person, and
    where two candidates are otherwise indistinguishable that is worth more
    than the order the files happen to be in. It never overrides the columns,
    because what a file is called is what somebody typed and what a file
    contains is what it is.
    """
    parts = {piece for piece in re.split(r"[^0-9A-Za-z]+", one.lower()) if len(piece) > 1}
    theirs = {piece for piece in re.split(r"[^0-9A-Za-z]+", other.lower()) if len(piece) > 1}
    return len(parts & theirs)


def _pair(
    template: SheetShape,
    returned: Sequence[tuple[str, SheetShape]],
    *,
    filename: str = "",
    taken: Container[tuple[str, str]] = (),
) -> tuple[str, SheetShape] | None:
    """The returned sheet that is this template, filled in.

    By name first, where the name identifies one sheet and not several. Failing
    that, by how many of the template's own columns the sheet still carries - a
    renamed tab with the same twelve columns is the same schedule, and reporting
    it as "not returned" alongside an unexplained arrival would hide the one
    change that did happen.

    ``taken`` holds the sheets already claimed by another template. One returned
    sheet is one filled-in schedule: without that, a single arrival answers every
    template that went out, and every other schedule reads as never returned.
    """
    live = [entry for entry in returned if (entry[0], entry[1].sheet_name) not in taken]

    # What a sheet contains outranks what it is called, always. A name is what
    # somebody typed and a column list is what the file is, so a name may
    # choose between candidates the columns already accept - it may not
    # overrule them. Without that, one arrival carrying the same default name
    # as the schedule answers it however unlike it is, and two unrelated
    # documents are diffed and the result reported as a shortfall.
    named = _by_name(template, live)
    if named is not None and _overlap(template, named[1]) >= _PAIR_THRESHOLD:
        return named

    best, best_share, best_name = None, 0.0, -1
    for entry in live:
        share = _overlap(template, entry[1])
        alike = _shared_name(filename, entry[0]) if filename else 0
        if (share, alike) > (best_share, best_name):
            best, best_share, best_name = entry, share, alike
    if best is not None and best_share >= _PAIR_THRESHOLD:
        return best

    # A template whose own columns could not be read has nothing to be tested
    # against, and the name is the only evidence there is. Reported as a pair
    # rather than as a schedule that never came back, because the second is a
    # statement about the taxpayer and this is a statement about the file we
    # sent - and only one of those is true.
    return named if not template.keys else None


def _surplus(these: Sequence[str], those: Sequence[str]) -> list[str]:
    """The entries of ``these`` that ``those`` does not also have, counting repeats.

    A column named twice on one side and once on the other is one column short,
    and set membership cannot see that.
    """
    pool = Counter(those)
    out: list[str] = []
    for key in these:
        if pool[key]:
            pool[key] -= 1
        else:
            out.append(key)
    return out


def compare_shape(template: SheetShape, filename: str, returned: SheetShape) -> list[Gap]:
    """What changed between the sheet we sent and the sheet we got back.

    Set differences first, then order, and each is reported separately: a
    dropped column and a reordered one are not the same problem, and rolling
    them into "the layout changed" makes an auditor open the file to find out
    which.

    Counted rather than set-tested, because a schedule may carry the same word
    more than once. Under set membership, a trial balance that dropped one of
    its three credit columns still has a column called credit, so the loss
    reads as no change at all - a false pass on the one thing this comparison
    exists to catch. Two of three is a difference, and this says so.
    """
    sent, back = list(template.keys), list(returned.keys)
    labels = dict(zip(back, returned.headers, strict=False))
    labels.update(dict(zip(sent, template.headers, strict=False)))

    gaps: list[Gap] = []
    where = f"{filename} · {returned.sheet_name}" if filename else returned.sheet_name

    removed = _surplus(sent, back)
    if removed:
        gaps.append(
            Gap(
                code=GapCode.COLUMNS_REMOVED,
                headline=(f"{len(removed)} column(s) on the schedule we sent are not in what came back"),
                detail=f"{where}, against the template {template.sheet_name}.",
                evidence=tuple(labels.get(key, key) for key in removed),
            )
        )

    added = _surplus(back, sent)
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


def _read_columns(headers: Sequence[str], kind: DocumentKind) -> dict[int, str]:
    """{column: the canonical field it reads as}, for one heading row read as a kind.

    A field the mapper could not settle between columns that read as it equally
    well is given to the first of them. Which of two is a question the mapping
    screen exists to settle on a file being analysed, and nobody settles it on
    a schedule; for a comparison of the schedule's columns with a file's, either
    answer finds and misses the same number of columns, and only which of the
    two is named could differ.
    """
    mapping = map_headers(list(headers), kind)
    columns = {binding.column_index: binding.field for binding in mapping.bindings if binding.bound}
    for binding in mapping.bindings:
        if binding.bound or not binding.candidates:
            continue
        best = max(candidate.confidence for candidate in binding.candidates)
        for candidate in sorted(binding.candidates, key=lambda candidate: candidate.column_index):
            if candidate.confidence >= best and candidate.column_index not in columns:
                columns[candidate.column_index] = binding.field
                break
    return {index: name for index, name in columns.items() if 0 <= index < len(headers)}


def compare_by_field(template: SheetShape, label: str, kind: DocumentKind, back: Returned) -> list[Gap]:
    """What a document returned in its own layout carries of the schedule sent for it.

    The ordinary answer to a request is the taxpayer's own export, not our
    schedule filled in: their accounting system writes its own headings, in its
    own order and its own language, and compared heading by heading a register
    carrying every column asked for reads as all of them removed and all of its
    own added. So each of the schedule's columns is looked for by what it holds
    - the canonical field its heading binds for this kind of document, against
    the field the returned sheet's own mapping bound - and only a column that
    binds no field is looked for by its heading.

    Both sides are read by the same mapper the analysis uses, so a column found
    here is one the analysis reads from that heading, and one missing here is
    missing for the analysis too. Nothing is inferred about why: a taxpayer
    whose system does not export a column has not removed it, and the gap says
    the column is not in what came back - not that anybody took it out.
    """
    field_at = _read_columns(template.headers, kind)
    theirs = dict(back.fields) or {
        name: back.shape.headers[index] for index, name in _read_columns(back.shape.headers, kind).items()
    }
    by_heading = {normalise_header(heading): heading for heading in back.shape.headers}

    found: list[tuple[str, str]] = []
    missing: list[str] = []
    used: set[str] = set()
    for index, heading in enumerate(template.headers):
        field_name = field_at.get(index)
        match = theirs.get(field_name) if field_name else None
        if match is None:
            match = by_heading.get(normalise_header(heading))
        if match is None:
            missing.append(heading)
            continue
        found.append((heading, match))
        used.add(normalise_header(match))
    added = [heading for heading in back.shape.headers if normalise_header(heading) not in used]

    total = len(template.headers)
    alike = sum(1 for sent, came in found if normalise_header(sent) == normalise_header(came))
    against = f"{back.where}, against the schedule {label}."
    gaps = [
        Gap(
            code=GapCode.OWN_LAYOUT,
            headline=(
                f"Came back in its own layout rather than on the schedule we sent - "
                f"{len(found)} of the schedule's {total} column(s) are in it"
            ),
            detail=(
                f"{against} It shares {alike} of the schedule's {total} headings, so it was "
                f"matched to the schedule by what it was read as - {_label(kind)} - and each of "
                "the schedule's columns was looked for by what it holds rather than by its heading."
            ),
            document_kind=kind,
            evidence=tuple(f"{sent} → {came}" for sent, came in found),
        )
    ]
    if missing:
        gaps.append(
            Gap(
                code=GapCode.COLUMNS_REMOVED,
                headline=(
                    f"{len(missing)} of the {total} column(s) on the schedule we sent are not in what "
                    "came back"
                ),
                detail=f"{against} Looked for by what each column holds, and by its heading.",
                document_kind=kind,
                evidence=tuple(missing),
            )
        )
    if added:
        gaps.append(
            Gap(
                code=GapCode.COLUMNS_ADDED,
                headline=f"{len(added)} column(s) came back that the schedule we sent did not have",
                detail=f"{against} Not a shortfall - the file carries more than the schedule asked for.",
                document_kind=kind,
                evidence=tuple(added),
            )
        )
    return gaps


# ------------------------------------------------------------------ the arrivals
def _label(kind: DocumentKind | None) -> str:
    return DOCUMENT_KIND_LABELS.get(kind, "an unnamed document") if kind else "an unnamed document"


def _misfiled(kind: DocumentKind | None, arrivals: Sequence[Arrival]) -> tuple[Arrival, ...]:
    """Files put against this kind whose sheets read as something else.

    Both halves of :class:`Arrival` earn their keep here. What the upload said
    a file was is a claim; what the sheets were settled as is a reading, and
    the disagreement between them is the finding this reports.

    An arrival whose sheets were never read at all is not one: `is_kind` falls
    back to the stated kind precisely so that an unclassified attachment is not
    called wrong on no evidence, and the same restraint applies here.
    """
    if kind is None:
        return ()
    return tuple(
        arrival
        for arrival in arrivals
        if arrival.stated_kind is kind and arrival.read_kinds and kind not in arrival.read_kinds
    )


def _read_as(arrival: Arrival) -> str:
    """What a misfiled arrival turned out to be, in an auditor's words."""
    return ", ".join(sorted(_label(kind) for kind in arrival.read_kinds))


async def _dataset_gaps(
    session: AsyncSession, case_id: uuid.UUID, asked: Sequence[Asked]
) -> tuple[list[Gap], set[str]]:
    """What the parse says about each attached file, as differences.

    Three comparisons, all drawn off the parse because the parse is the only
    thing that opens the whole sheet: the canonical columns it could not bind,
    the file's own columns it does not read, and the point at which it stopped
    reading. Between them they are the structural claim a document with no
    blank schedule behind it can carry, which is most documents on most cases.

    Read off the dataset rather than recomputed. The mapper already records
    what it could not bind when it parses, and a second opinion here would
    eventually disagree with the mapping screen the auditor settles it on.

    Against the schema, not against a template. The shape comparison beside
    this one can only speak where a blank workbook went out, which is a
    minority of documents on a minority of cases; every parsed file has a
    canonical schema behind it, so this reaches the opening pack too.
    """
    rows = (
        (
            await session.execute(
                select(Dataset).where(Dataset.case_id == case_id, Dataset.is_current.is_(True))
            )
        )
        .scalars()
        .all()
    )
    by_kind = {item.document_kind: item for item in asked if item.document_kind is not None}

    gaps: list[Gap] = []
    # Which asks this comparison was able to run over at all. Reported beside
    # the differences rather than inferred from them, because a file with every
    # column present produces no gap and a file nobody could parse produces no
    # gap either - and those are the two things this column exists to tell
    # apart. Without it, "checked and whole" and "never looked at" are one
    # blank cell.
    checked: set[str] = set()
    for dataset in rows:
        # Dataset kinds are a subset of document kinds, sharing their names.
        kind = DocumentKind(dataset.kind.value)
        item = by_kind.get(kind)
        if item is not None:
            checked.add(item.key)
        # A sheet that holds a second table was read down to that line and no
        # further, and the figures for this document are the first table's
        # alone. One gap for the dataset rather than one per sheet: the cause
        # is how the file was assembled, and a screen that says it three times
        # is three rows an auditor has to read to find out they are one thing.
        cut = [
            (str(source.get("filename") or ""), str(source.get("sheet_name") or ""), line)
            for source in (dataset.sources or [])
            if isinstance(line := source.get("second_table_row"), int)
        ]
        if cut:
            gaps.append(
                Gap(
                    code=GapCode.SECOND_TABLE,
                    headline=(
                        f"{_label(kind)}: {len(cut)} sheet(s) carry a second table, and the rows "
                        "below it were not read"
                    ),
                    detail=(
                        "The reading takes the table under the sheet's own header row and stops "
                        "where another one starts. Every total on this document is a total of the "
                        "first table, and the shape comparison reads a header row so it cannot "
                        "see this."
                    ),
                    document_kind=kind,
                    evidence=tuple(
                        f"{name} · {sheet}, from line {line}" if name else f"{sheet}, from line {line}"
                        for name, sheet, line in cut
                    ),
                    ask_key=item.key if item is not None else "",
                )
            )

        # Columns the file carries that no canonical field was bound to. The
        # template comparison already says this where a blank workbook went out,
        # and says it better - against what the taxpayer was actually given - so
        # this speaks only where that one could not. Saying it twice would put
        # one fact on a screen as two differences.
        #
        # Reported and never a shortfall, on the same reasoning COLUMNS_ADDED
        # carries there: a file with more in it than the analysis reads has not
        # come back short, and an export that carries a cost centre and a
        # running total is every export. What makes it worth a line is that
        # "has the columns needed" is a statement about the columns needed, and
        # an auditor reading it has no way to tell a file that matches the
        # schema from a file that matches it and has four more columns of
        # something nobody has looked at.
        spare = [str(header) for header in (dataset.unmapped_columns or []) if str(header).strip()]
        if spare and (item is None or item.shape_basis is not ShapeBasis.TEMPLATE):
            gaps.append(
                Gap(
                    code=GapCode.COLUMNS_ADDED,
                    headline=(
                        f"{_label(kind)}: {len(spare)} column(s) in the file are not read by the analysis"
                    ),
                    detail=(
                        "Measured against the columns the analysis reads, because no blank "
                        "schedule went out for this one. Not a shortfall - the file carries more "
                        "than the engine needs, and what is in them has not been assessed."
                    ),
                    document_kind=kind,
                    evidence=tuple(spare),
                    ask_key=item.key if item is not None else "",
                )
            )

        missing = [str(field) for field in (dataset.missing_fields or [])]
        # Where a schedule went out for it, what the file is missing has been
        # measured against what the taxpayer was actually asked for, and said
        # there in the schedule's own headings. The schema's list beside it
        # would put the same absence on the row twice, in two vocabularies, and
        # into the chase letter as columns nobody asked the taxpayer to supply:
        # a field the analysis reads that the schedule never carried is a
        # limit of the schedule, reported where the checks it costs are.
        if not missing or (item is not None and item.shape_basis is ShapeBasis.TEMPLATE):
            continue
        gaps.append(
            Gap(
                code=GapCode.FIELDS_NOT_FOUND,
                # Not "required". The parser stops on a required field it cannot
                # find, so what reaches this list is mostly the optional ones -
                # and calling a counterparty reference a required column is a
                # claim about the file this has no grounds for.
                headline=(
                    f"{_label(kind)}: {len(missing)} column(s) the analysis reads could not be found "
                    "in what was supplied"
                ),
                detail=(
                    "Measured against the columns the analysis reads, not against a schedule we "
                    "sent. Every check that needs one of these columns is held until it arrives."
                ),
                document_kind=kind,
                evidence=tuple(_field_label(name) for name in missing),
                ask_key=item.key if item is not None else "",
            )
        )
    return gaps, checked


def _field_label(name: str) -> str:
    """A canonical field name as a person would say it."""
    return name.replace("_", " ")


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
            Correspondence.kind.in_(REQUEST_KINDS),
        )
        .order_by(Correspondence.created_at)
    )
    return list(rows.scalars())


async def _replies(session: AsyncSession, case_id: uuid.UUID) -> list[Correspondence]:
    """What the taxpayer wrote back, in the order it was recorded.

    Not filtered on status. A letter's status says whether *we* have sent it,
    which is a question about our own workflow; a reply is on the record because
    it arrived, and there is no draft of somebody else's email.
    """
    rows = await session.execute(
        select(Correspondence)
        .where(
            Correspondence.case_id == case_id,
            Correspondence.kind == CorrespondenceType.TAXPAYER_REPLY,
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


#: Requests that have actually reached the taxpayer. The states below SENT
#: describe a request working its way towards being sent by us, which is our own
#: workflow and not something anybody has been asked for.
_SENT_REQUESTS: tuple[RequestStatus, ...] = (
    RequestStatus.SENT,
    RequestStatus.PARTIALLY_RECEIVED,
    RequestStatus.RECEIVED,
    RequestStatus.CLOSED,
)


async def _request_items(session: AsyncSession, case_id: uuid.UUID) -> list[tuple[RequestItem, str]]:
    """Items on a request that has gone to the taxpayer, with its request number.

    Filtered on the request's status, the same rule `_letters` applies to
    correspondence and for the same reason: a draft is a plan, and nobody has
    been told it.

    This was the whole of a real defect. Without the filter an auditor who had
    emailed asking for two registers, and had a draft request sitting beside it
    carrying three items the platform had recommended, was told that five things
    were asked for and three had not arrived - none of the five being the two
    they had actually asked for. The screen was reporting the taxpayer had
    failed to provide documents nobody had requested.
    """
    rows = await session.execute(
        select(RequestItem, TaxpayerRequest.request_number)
        .join(TaxpayerRequest, TaxpayerRequest.id == RequestItem.request_id)
        .where(
            TaxpayerRequest.case_id == case_id,
            TaxpayerRequest.status.in_(_SENT_REQUESTS),
        )
        .order_by(TaxpayerRequest.created_at, RequestItem.description)
    )
    return [(item, number) for item, number in rows.all()]


async def _unsent_request_items(session: AsyncSession, case_id: uuid.UUID) -> int:
    """How many items sit on requests that have not gone out.

    Counted rather than dropped. A drafted request is the thing an auditor is
    most likely to send next, and a screen that simply omitted it would be
    hiding work rather than declining to judge it.
    """
    total = await session.scalar(
        select(func.count())
        .select_from(RequestItem)
        .join(TaxpayerRequest, TaxpayerRequest.id == RequestItem.request_id)
        .where(
            TaxpayerRequest.case_id == case_id,
            TaxpayerRequest.status.not_in(_SENT_REQUESTS),
        )
    )
    return int(total or 0)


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
@dataclass(slots=True)
class _Laid:
    """What the schedules sent as one requested document's layout came to."""

    layouts: list[str] = field(default_factory=list)
    #: Whether anything that came back as the document was compared with them.
    compared: bool = False
    #: Whether what came back is short of them.
    short: bool = False


def _layout_for(layout: Layout | None, documents: Sequence[Asked], subject: str) -> Asked | None:
    """The requested document a sheet we sent is the layout of, where it is one.

    By kind: the sheet reads as a kind, and a document of that kind was asked
    for. A sheet two kinds read equally well as is settled by which of the two
    was asked for, and only that way - where both were, it keeps a row of its
    own rather than being attached to one of them on a coin toss. Where one
    kind was asked for twice, on the request and in the email, the ask made on
    the letter the schedule went out with is the one it belongs to.
    """
    if layout is None or not layout.kinds:
        return None
    candidates = [item for item in documents if item.document_kind in layout.kinds]
    if len({item.document_kind for item in candidates}) != 1:
        return None
    same_letter = [item for item in candidates if item.origin == subject]
    return (same_letter or candidates)[0]


def _one_per_cause(found: Sequence[tuple[str, Sequence[Gap]]]) -> list[Gap]:
    """Files that came back alike, as one difference rather than one per file.

    Twelve monthly registers exported by one system come back in one layout,
    and what happened is that the layout differs from the schedule - once.
    """
    merged: dict[tuple[GapCode, tuple[str, ...]], tuple[Gap, list[str]]] = {}
    for filename, gaps in found:
        for gap in gaps:
            merged.setdefault((gap.code, gap.evidence), (gap, []))[1].append(filename)
    out: list[Gap] = []
    for gap, files in merged.values():
        others = [name for name in dict.fromkeys(files) if name != files[0]]
        if others:
            gap = replace(
                gap,
                detail=f"{gap.detail} The same in {len(others)} other file(s): {', '.join(others)}.",
            )
        out.append(gap)
    return out


def _against_its_layout(
    template: SheetShape,
    label: str,
    kind: DocumentKind,
    returned: Sequence[Returned],
    claimed: set[tuple[str, str]],
) -> tuple[list[Gap], list[str]]:
    """Everything that came back as a document, against the schedule sent as its layout.

    Every sheet read as that kind, not one: a register returned as twelve
    monthly files is twelve sheets of the one document asked for. A sheet that
    carries most of the schedule's own headings is the schedule filled in, and
    is compared heading by heading as a schedule always has been; anything else
    is the taxpayer's own layout, and is compared by what each column holds.

    Returns the differences and the files compared.
    """
    candidates = [
        back
        for back in returned
        if back.kind is kind and (back.filename, back.shape.sheet_name) not in claimed
    ]
    found: list[tuple[str, list[Gap]]] = []
    for back in candidates:
        claimed.add((back.filename, back.shape.sheet_name))
        # A kind with no canonical columns has nothing to match on but its
        # headings, and is compared on them whatever layout it came back in.
        if _overlap(template, back.shape) >= _PAIR_THRESHOLD or kind not in TABULAR_KINDS:
            found.append((back.filename, compare_shape(template, back.filename, back.shape)))
        else:
            found.append((back.filename, compare_by_field(template, label, kind, back)))
    return _one_per_cause(found), [back.filename for back in candidates]


def _template_gaps(
    templates: Sequence[tuple[CaseDocument, str]],
    returned: Sequence[Returned],
    documents: Sequence[Asked] = (),
) -> tuple[list[Gap], list[Asked], int, list[str], dict[str, _Laid]]:
    """Every blank schedule that went out, against what came back on it.

    A sheet that is the layout of a document asked for belongs to that ask. It
    is compared with what came back as that document, its differences go on
    that ask's row, and it is not an ask of its own: an auditor who asks for
    four documents and attaches the layout of each has asked for four things,
    and the screen used to count eight - each missing document twice over, and
    each layout "never came back" beside a document that had.

    Every other sheet is the schedule it always was: an ask of its own, paired
    to what came back by its columns.

    The layouts are settled first, across every workbook, because what they
    claim is known by kind and what the rest claim is inferred from headings. A
    schedule nobody asked for in words must not take the returned purchase
    register by its headings before the purchase register's own layout has been
    compared with it.
    """
    gaps: list[Gap] = []
    asked: list[Asked] = []
    read = 0
    unreadable: list[str] = []
    laid: dict[str, _Laid] = {}

    # One returned sheet answers one schedule. Two blank workbooks that both
    # went out as "Sheet1" would otherwise both pair to the first arrival, and
    # the second arrival - compared against nothing - reads as not checked.
    claimed: set[tuple[str, str]] = set()
    # {filename: the ask the schedule it came back on answers}. Kept because a
    # sheet added to a returned schedule belongs to that ask, and without it
    # the difference would be raised against nothing an auditor can act on.
    answering: dict[str, str] = {}
    rest: list[tuple[CaseDocument, str, list[SheetShape]]] = []

    for document, subject in templates:
        try:
            shapes = _shapes(document)
            layouts = _layouts(document)
        except Exception as error:  # noqa: BLE001 - an unreadable template is reported, not fatal
            unreadable.append(f"{document.filename}: {type(error).__name__}")
            continue
        read += 1

        unlaid: list[SheetShape] = []
        for shape in shapes:
            layout = layouts.get(shape.sheet_name)
            target = _layout_for(layout, documents, subject)
            if layout is None or target is None or target.document_kind is None:
                unlaid.append(shape)
                continue
            kind = target.document_kind
            label = document.filename if len(shapes) == 1 else f"{document.filename} · {shape.sheet_name}"
            entry = laid.setdefault(target.key, _Laid())
            entry.layouts.append(label)
            sent = SheetShape(sheet_name=shape.sheet_name, headers=layout.headers_for(kind) or shape.headers)
            found, files = _against_its_layout(sent, label, kind, returned, claimed)
            entry.compared = entry.compared or bool(files)
            entry.short = entry.short or any(gap.code in _INCOMPLETE_CODES for gap in found)
            gaps.extend(replace(gap, ask_key=target.key) for gap in found)
            for filename in files:
                answering.setdefault(filename, target.key)
        if unlaid:
            rest.append((document, subject, unlaid))

    pairs = [(back.filename, back.shape) for back in returned]
    for document, subject, shapes in rest:
        what = f"The schedule {document.filename}, filled in and returned"
        key = ask_key(AskSource.TEMPLATE, what)

        answered: list[str] = []
        mine: list[Gap] = []
        for shape in shapes:
            paired = _pair(shape, pairs, filename=document.filename, taken=claimed)
            if paired is not None:
                claimed.add((paired[0], paired[1].sheet_name))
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
                        ask_key=key,
                    )
                )
                continue
            filename, back = paired
            answered.append(filename)
            mine.extend(replace(gap, ask_key=key) for gap in compare_shape(shape, filename, back))

        if not answered:
            mine.append(
                Gap(
                    code=GapCode.TEMPLATE_NOT_RETURNED,
                    headline=f"The schedule {document.filename} has not come back",
                    detail=f"Sent with '{subject}'. Nothing received matches any sheet on it.",
                    evidence=(document.filename,),
                    ask_key=key,
                )
            )

        for filename in answered:
            answering.setdefault(filename, key)

        asked.append(
            Asked(
                source=AskSource.TEMPLATE,
                document_kind=None,
                what=what,
                origin=subject,
                answered_by=tuple(dict.fromkeys(answered)),
                incomplete=any(gap.code in _INCOMPLETE_CODES for gap in mine),
                shape_checked=True,
                shape_basis=ShapeBasis.TEMPLATE,
            )
        )
        gaps.extend(mine)

    # A sheet of a kind somebody asked for answers that ask, whatever workbook
    # it came back in, and is not a worksheet added to a schedule: one file
    # carrying the purchase register and the trial balance on two tabs has
    # answered two asks, not one ask and an extra tab.
    wanted = {item.document_kind for item in documents if item.document_kind is not None}
    extra = [(back.filename, back.shape) for back in returned if back.kind is None or back.kind not in wanted]
    gaps.extend(_sheets_added(extra, claimed, answering))
    return gaps, asked, read, unreadable, laid


def _onto_its_layouts(item: Asked, laid: _Laid | None) -> Asked:
    """A requested document, with the schedules sent as its layout and what they found."""
    if laid is None:
        return item
    return replace(
        item,
        layouts=tuple(dict.fromkeys(laid.layouts)),
        shape_basis=ShapeBasis.TEMPLATE,
        # Only where something came back to compare. A layout whose document has
        # not arrived has measured nothing, and must not read as unchanged.
        shape_checked=laid.compared,
        incomplete=item.incomplete or laid.short,
    )


def _sheets_added(
    returned: Sequence[tuple[str, SheetShape]],
    claimed: Container[tuple[str, str]],
    answering: Mapping[str, str],
) -> list[Gap]:
    """Worksheets on a returned schedule that answer no sheet we sent.

    The mirror of SHEET_NOT_RETURNED, and for a long time it did not exist.
    ``claimed`` was a local variable of the pairing loop, thrown away at the
    end of it, so a returned sheet that paired with no template was simply
    never looked at again - and a taxpayer who filled in the schedule and added
    a summary tab, a workings tab or a second quarter beside it changed the
    structure of the file in a way the screen reported nowhere.

    Narrowed to files that answered a schedule, which is what ``answering``
    holds. Every other received sheet belongs to a document nobody sent a
    template for, and calling it an addition would report a bank statement as
    an unexpected worksheet on a sales register.

    Run after the whole loop rather than inside it, because two schedules may
    be answered by one workbook: a sheet claimed by the second template is
    unclaimed from where the first one stands, and reporting from inside the
    loop would call it added on the strength of not having got there yet.

    Reported and never a shortfall. A taxpayer who sends more than was asked
    for has not come back short, and the auditor decides whether it bears on
    anything - which is the same judgement COLUMNS_ADDED leaves them.
    """
    extra: dict[str, list[str]] = {}
    for filename, shape in returned:
        if filename not in answering or (filename, shape.sheet_name) in claimed:
            continue
        extra.setdefault(filename, []).append(shape.sheet_name)

    # One difference per schedule naming every sheet, not one per sheet: what
    # happened is that this workbook came back with more in it, once.
    return [
        Gap(
            code=GapCode.SHEET_ADDED,
            headline=(
                f"{filename} came back with {len(sheets)} worksheet(s) the schedule we sent did not have"
            ),
            detail=(
                "Matched to the schedule by its other sheets. These carry no sheet we sent and "
                "nothing has been read out of them against this ask."
            ),
            evidence=tuple(sheets),
            ask_key=answering[filename],
        )
        for filename, sheets in extra.items()
    ]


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


def _fold_templates(asked: Sequence[Asked], gaps: Sequence[Gap]) -> tuple[list[Asked], list[Gap]]:
    """One row where a schedule we sent and a document we asked for are one file.

    A purchase register is routinely asked for twice over: once as an item on
    the request, and once as the blank workbook that went out to be filled in.
    They are two records and they were two rows, so the answer to "did the
    purchase register arrive, and is it intact" sat in two places and the shape
    of the file was reported against a row named after a template filename.

    They are merged only where the *same file* answers both, which is measured
    rather than guessed: `_pair` established which returned sheet is the filled-in
    schedule by its columns, and `_answers` established which arrivals read as the
    requested kind. A filename in both is one file doing both jobs. Where no
    filename is shared, nothing links them and the schedule keeps its own row -
    which is the honest answer, not a failure to match.
    """
    documents = [item for item in asked if item.source is not AskSource.TEMPLATE]
    kept: list[Asked] = []
    # {template ask key: the document ask key its differences move to}
    remap: dict[str, str] = {}
    folded: dict[str, Asked] = {item.key: item for item in documents}

    for template in asked:
        if template.source is not AskSource.TEMPLATE:
            continue
        landed = next(
            (
                item
                for item in documents
                if item.answered_by and set(item.answered_by) & set(template.answered_by)
            ),
            None,
        )
        if landed is None:
            kept.append(template)
            continue
        remap[template.key] = landed.key
        current = folded[landed.key]
        folded[landed.key] = replace(
            current,
            shape_checked=True,
            shape_basis=ShapeBasis.TEMPLATE,
            # Either record can be the one that found the shortfall.
            incomplete=current.incomplete or template.incomplete,
            # Every file that answered either record. A schedule can be paired
            # to a sheet in a second workbook, and dropping that filename here
            # would leave it answering nothing on the record - which _unasked
            # would then report as an unsolicited arrival.
            answered_by=tuple(dict.fromkeys(current.answered_by + template.answered_by)),
        )

    # Keyed, because the key is what a row is identified by from here on. Two
    # asks worded identically from the same source are the same ask, which is
    # what `Asked.key` already says they are.
    merged: dict[str, Asked] = {}
    for item in documents:
        merged.setdefault(item.key, folded[item.key])
    for item in kept:
        merged.setdefault(item.key, item)
    return list(merged.values()), [replace(gap, ask_key=remap.get(gap.ask_key, gap.ask_key)) for gap in gaps]


async def _confirmed_reply_readings(
    session: AsyncSession, case_id: uuid.UUID
) -> dict[uuid.UUID, CorrespondenceReplyReading]:
    """Every reading of a taxpayer reply on this case, by the reply it belongs to."""
    rows = await session.execute(
        select(CorrespondenceReplyReading).where(CorrespondenceReplyReading.case_id == case_id)
    )
    return {reading.correspondence_id: reading for reading in rows.scalars()}


def _stance(value: object) -> Stance | None:
    try:
        return Stance(str(value or "").strip().upper())
    except ValueError:
        return None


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

    Both directions of the correspondence count, and both stand behind the same
    gate. An email's ask counts only once an auditor has confirmed a model's
    reading of it (``ask_review``); what a taxpayer's reply says about an ask
    counts only once an auditor has confirmed that reading too
    (``reply_review``). This function never calls a model itself and never
    guesses at what an unconfirmed reading might have meant: anything still
    awaiting review contributes nothing and is reported as awaiting it, the same
    shape as one no model could read at all.

    What a reply may do is bounded here rather than in the prompt. It can settle
    an ask no document would have answered, and only where it actually answered
    it. It can never fill a missing document, however it is worded - that is a
    question about the file, and the arrivals answer it.
    """
    letters = await _letters(session, case_id)
    replies = await _replies(session, case_id)
    templates = await _templates(session, case_id)
    items = await _request_items(session, case_id)
    arrivals = await _received(session, case_id)
    returned = _returned_shapes(await _returned_sheets(session, case_id))
    readings = await _confirmed_readings(session, case_id)
    reply_readings = await _confirmed_reply_readings(session, case_id)

    basis_counts = {
        "letters_recorded": len(letters),
        "templates_sent": len(templates),
        "request_items": len(items),
        "request_items_not_sent": await _unsent_request_items(session, case_id),
        "documents_received": len(arrivals),
        "replies_recorded": len(replies),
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
    #
    # A schedule that is the layout of a document asked for is that ask's, not
    # an ask of its own; see _template_gaps.
    template_gaps, template_asks, templates_read, unreadable, laid = _template_gaps(
        templates, returned, documents=asked
    )
    asked = [_onto_its_layouts(item, laid.get(item.key)) for item in asked]
    asked.extend(template_asks)
    gaps.extend(template_gaps)

    # --- one row where a schedule and a requested document are one file ---
    asked, gaps = _fold_templates(asked, gaps)

    # --- what the taxpayer said, on the asks it speaks to -----------------
    #
    # Read after the fold, because the fold is what settles which asks exist.
    # Confirmed readings only, for the same reason the outbound ones are: a
    # model reading a reply is a proposal until an auditor has looked at it.
    answers: dict[str, list[ReplyAnswer]] = {}
    notes: list[ReplyNote] = []
    replies_confirmed, replies_reason = 0, ""
    for reply in replies:
        reading = reply_readings.get(reply.id)
        if reading is None or not reading.confirmed:
            if reading is not None and not reading.read:
                replies_reason = replies_reason or reading.reason
            continue
        replies_confirmed += 1
        for entry in reading.confirmed_notes or []:
            note = str(entry.get("note") or "").strip()
            quote = str(entry.get("quote") or "").strip()
            if note and quote:
                notes.append(ReplyNote(note=note, quote=quote, letter=reply.subject))
        for entry in reading.confirmed_items or []:
            stance = _stance(entry.get("stance"))
            quote = str(entry.get("quote") or "").strip()
            if stance is None or not quote:
                continue
            answers.setdefault(str(entry.get("ask") or ""), []).append(
                ReplyAnswer(stance=stance, quote=quote, letter=reply.subject)
            )
    replies_awaiting = len(replies) - replies_confirmed

    keys = {item.key for item in asked}
    asked = [replace(item, replies=tuple(answers.get(item.key, ()))) for item in asked]
    unplaced = tuple(answer for key, found in answers.items() if key not in keys for answer in found)

    # --- and the arithmetic over all of it -------------------------------
    #
    # The internal kinds are deliberately not excluded here. They are excluded
    # from _unasked, where the claim is "nothing on the record asked for this";
    # an ask is the opposite - somebody wrote it down - and suppressing a VAT
    # return an auditor did explicitly request would hide a real gap to enforce
    # a rule about a request they did not make.
    # --- the columns the analysis needs, against every parsed file --------
    schema_gaps, schema_checked = await _dataset_gaps(session, case_id, asked)
    gaps.extend(schema_gaps)
    # Every arrival the engine could parse has now had its columns read against
    # the fields the analysis needs. An ask a blank schedule went out for keeps
    # that stronger basis - it was measured against what the taxpayer was
    # actually given - and everything else reports this one rather than
    # reporting nothing, which is what "not checked" used to mean on a file
    # whose every column had in fact been read.
    asked = [
        replace(item, shape_checked=True, shape_basis=ShapeBasis.SCHEMA)
        if item.key in schema_checked and item.shape_basis is ShapeBasis.NONE
        else item
        for item in asked
    ]
    # Only the differences that mean the file is not whole, which is the same
    # test `_template_gaps` applies - not every difference this draws. A file
    # carrying four columns the analysis does not read has come back with more
    # in it than was needed, and marking that ask INCOMPLETE would put it in the
    # chase letter as a shortfall and ask the taxpayer to resupply a file that
    # was never short.
    short_of_schema = {gap.ask_key for gap in schema_gaps if gap.ask_key and gap.code in _INCOMPLETE_CODES}
    if short_of_schema:
        # The word an auditor reads and the gap it came from must not drift,
        # which is why `incomplete` is carried on the ask rather than worked
        # out on the screen. A file short of the schema arrived and is not
        # whole, which is what INCOMPLETE means.
        asked = [
            replace(item, incomplete=True) if item.key in short_of_schema and item.arrived else item
            for item in asked
        ]

    for item in asked:
        if item.arrived or not item.checkable:
            continue
        if item.source is AskSource.TEMPLATE:
            continue  # already reported as its own gap, with the sheets named

        # Something was put against this ask and turned out to be something
        # else. Still outstanding, but not the same fact as silence, and a
        # letter written from the wrong one is a letter an auditor apologises
        # for to a taxpayer who did answer.
        misfiled = _misfiled(item.document_kind, arrivals)
        if misfiled:
            gaps.append(
                Gap(
                    code=GapCode.WRONG_KIND,
                    headline=(
                        f"{misfiled[0].filename} was filed against this, and reads as {_read_as(misfiled[0])}"
                    ),
                    detail=(f"Asked for on {item.origin}. " if item.origin else "")
                    + f"Nothing on the case reads as {_label(item.document_kind)}.",
                    document_kind=item.document_kind,
                    evidence=tuple(arrival.filename for arrival in misfiled),
                    ask_key=item.key,
                )
            )
            continue

        gaps.append(
            Gap(
                code=GapCode.NOT_RECEIVED,
                headline=f"Nothing has arrived against: {item.what}",
                detail=(f"Asked for on {item.origin}." if item.origin else "Asked for on the record.")
                + (
                    ""
                    if item.document_kind is None
                    else f" Nothing on the case reads as {_label(item.document_kind)}."
                )
                + (
                    f" The schedule to return it on went out as {', '.join(item.layouts)}."
                    if item.layouts
                    else ""
                )
                + (
                    # What the taxpayer has already said about it, so a chase
                    # written from this gap is not written into an answer that
                    # is already on the record.
                    f" The taxpayer has replied about this: {item.replies[0].label.lower()}."
                    if item.replies
                    else ""
                ),
                document_kind=item.document_kind,
                evidence=(item.quote,) if item.quote else (),
                ask_key=item.key,
            )
        )

    # Only where every letter's ask is settled. See _unasked.
    if awaiting_review == 0:
        gaps.extend(_unasked(asked, arrivals))

    return Completeness(
        asked=tuple(asked),
        gaps=tuple(gaps),
        received=tuple(arrival.filename for arrival in arrivals),
        unplaced_replies=unplaced,
        notes=tuple(notes),
        basis=Basis(
            **basis_counts,
            letters_confirmed=letters_confirmed,
            letters_awaiting_review=awaiting_review,
            letters_reason=reason,
            quotes_discarded=discarded,
            templates_read=templates_read,
            templates_unreadable=tuple(unreadable),
            replies_confirmed=replies_confirmed,
            replies_awaiting_review=replies_awaiting,
            replies_reason=replies_reason,
        ),
    )
