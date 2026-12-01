"""API shapes for the investigation workspace."""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, model_validator

from ..domain.documents import DocumentKind, EvidenceSufficiency, ValidationStatus
from .enums import (
    Applicability,
    AskKind,
    AuditorDecision,
    CorrespondenceOrigin,
    CorrespondenceStatus,
    CorrespondenceType,
    EvidenceGrade,
    EvidenceStatus,
    ExceptionStatus,
    ExplanationCategory,
    FindingOrigin,
    FindingStatus,
    FlagStatus,
    HypothesisState,
    IssueOutcome,
    LifecycleTransition,
    NonResponseTreatment,
    OutcomeStatus,
    ParseStatus,
    PenaltyLimb,
    PenaltyPosition,
    Priority,
    ProbeState,
    RecommendationStatus,
    RecommendedAction,
    RecommendedOutcome,
    ReconciliationKind,
    ReconciliationSide,
    ReconciliationStatus,
    ReportStatus,
    RequestItemStatus,
    RequestStatus,
    RoundStatus,
    RuleCategory,
    RuleStatus,
    Severity,
    SignalOrigin,
    SpecialistRole,
)
from .sla import Clock, ResponseState


class Model(BaseModel):
    model_config = ConfigDict(from_attributes=True)


def _as_said(value: object) -> object:
    """A stored basis record, rendered into the sentence an auditor reads.

    What the engines record is a count and a question's *key* - the words a
    question is asked with belong to :mod:`app.investigation.readings`, where
    the schedule's own vocabulary lives, and a second copy under ``app.rules``
    would drift from it the first time a question was sharpened.

    A validator rather than a conversion at each call site, because the same
    column is served by a rule result, a consolidated issue and a reconciliation
    and three screens rendering one record three ways is the drift this
    repository keeps finding. A list of strings passes through untouched, so a
    caller that has already composed the lines is not re-read.
    """
    if not value:
        # A column read off a row the server default has not reached yet is
        # None, not []. Coerced here rather than left to fail validation: the
        # field is "what this rested on" and nothing is a complete answer.
        return []
    if not isinstance(value, list) or all(isinstance(item, str) for item in value):
        return value
    # Imported here: the renderer is in the layer that reads these schemas.
    from .readings import what_was_trusted

    return list(what_was_trusted(value))


#: What a check read that nobody had settled, as sentences. See :func:`_as_said`.
RestedOn = Annotated[list[str], BeforeValidator(_as_said)]


# ------------------------------------------- the response clock, on a request
class RungDueOut(Model):
    """One rung of the ladder and the date it falls due."""

    rung: int
    label: str
    due_on: date


class ResponseClockOut(Model):
    """Where one request stands against the service standard.

    ``days`` is null wherever the clock could not run, and ``reason`` then says
    why and ``field`` names what stopped it. A client that renders a null as
    zero reports a request sent months ago as comfortably inside the standard,
    which is the whole defect this shape exists to make impossible.
    """

    request_id: uuid.UUID
    request_number: str
    state: ResponseState
    label: str
    days: int | None
    reason: str
    field: str

    sent_on: date | None
    #: The date the letter itself gave the taxpayer, which the auditor may have
    #: set to anything. Never conflated with the rungs below.
    due_on: date | None
    #: The whole ladder, in order: which rung, what it is called, when it falls
    #: due. A screen showing only the next step cannot say what comes after it,
    #: and what comes after an escalation to the taxpayer is a letter to their
    #: finance officer - which an auditor weighing an extension needs to see.
    rung_dates: list[RungDueOut]
    decision_due_on: date | None
    next_action_on: date | None
    #: The rung this clock is about: the one now due, or the last one sent.
    rung: int | None
    rung_label: str
    rung_tone: str
    rung_audience: str
    #: True where the rung now due writes to somebody the case does not hold an
    #: address for, so the screen asks for one rather than composing a letter
    #: with nowhere to send it.
    needs_an_address: bool

    outstanding: int
    total: int
    reminders_sent: list[int]
    #: Whether this puts a job in front of the auditor, as against a wait.
    actionable: bool

    extended_to: date | None
    extension_reason: str
    #: Set only while the deferral is still running. The state is unaffected.
    snoozed_until: date | None
    snooze_reason: str

    #: The standard in words, carried so no screen hard-codes the numbers and
    #: so none of them can read as a period the Regulations laid down.
    standard: str

    @classmethod
    def of(cls, clock: Clock, standard: str) -> "ResponseClockOut":
        return cls(
            request_id=clock.request_id,
            request_number=clock.request_number,
            state=clock.state,
            label=clock.label,
            days=clock.days,
            reason=clock.reason,
            field=clock.field,
            sent_on=clock.sent_on,
            due_on=clock.due_on,
            rung_dates=[
                RungDueOut(rung=number, label=label, due_on=due) for number, label, due in clock.rung_dates
            ],
            decision_due_on=clock.decision_due_on,
            next_action_on=clock.next_action_on,
            rung=clock.rung,
            rung_label=clock.rung_label,
            rung_tone=clock.rung_tone.value if clock.rung_tone else "",
            rung_audience=clock.rung_audience.value if clock.rung_audience else "",
            needs_an_address=clock.needs_an_address,
            outstanding=clock.outstanding,
            total=clock.total,
            reminders_sent=list(clock.reminders_sent),
            actionable=clock.actionable,
            extended_to=clock.extended_to,
            extension_reason=clock.extension_reason,
            snoozed_until=clock.snoozed_until,
            snooze_reason=clock.snooze_reason,
            standard=standard,
        )


# ------------------------------------------------------------ tab 1: data
class PackSheetOut(Model):
    """One worksheet of one attached workbook, and what it was taken to be."""

    id: uuid.UUID
    document_id: uuid.UUID
    filename: str
    sheet_name: str
    uploaded_at: datetime
    data_rows: int
    #: Rows this sheet actually contributed once parsed, when it is analysed.
    parsed_rows: int | None = None
    document_kind: DocumentKind | None = None
    kind_label: str | None = None
    detected_kind: DocumentKind | None = None
    detected_label: str | None = None
    detection_confidence: float | None = None
    detection_reason: str = ""
    alternatives: list[dict] = []
    assigned_by: str
    included: bool = True
    #: False for a kind the engine stores but has no rules for yet.
    analysed: bool = True
    #: Until this is true the sheet feeds nothing and no round can run.
    confirmed: bool = False
    confirmed_by: str = ""
    #: What the structural check said: CONSISTENT, UNVERIFIED or CONTRADICTED,
    #: with the reason and, where it contradicts, what it reads as instead.
    consistency: dict = {}
    override_reason: str = ""
    #: Treatments this sheet carries that no other sheet under the same kind
    #: does, where it shares none of theirs. Read into one population all the
    #: same - this says so, and says nothing about what the sheet is.
    treatments_apart: list[str] = []
    #: How many more there were than are named.
    treatments_apart_more: int = 0
    #: A column this sheet needs is waiting on the auditor - a field the
    #: mapper could not bind, or bound two ways. The card says so and points at
    #: the question, because the sheet's error and the panel that clears it
    #: are otherwise two places on the screen with nothing joining them.
    columns_open: bool = False
    #: What a model read on this sheet where the headings could not settle it:
    #: ``kind`` - what it read the sheet as, the cells it quoted, and what
    #: became of the reading - and ``columns`` - each field it placed with the
    #: check that accepted it, and each answer refused with the check that
    #: refused it. Empty where nothing was read.
    reading: dict = {}
    #: The files this one was put in the place of, by name. Each is kept for
    #: the rounds that read it and listed under the earlier versions.
    replaces: list[str] = []


class EarlierVersion(Model):
    """A file out of current data, kept because a round read it.

    Replaced by an updated version, or withdrawn with nothing in its place. No
    round after it reads it, and every round that did goes on showing it.
    """

    document_id: uuid.UUID
    filename: str
    uploaded_at: datetime
    #: The file that took its place. Empty where it was withdrawn.
    replaced_by: str = ""
    #: What its sheets were read as.
    read_as: list[str] = []
    #: The rounds that read it. Empty once the analysis was cleared and no
    #: round rests on it any more.
    read_by_rounds: list[int] = []


class ReturnBoxOut(Model):
    """One box of the return, as declared.

    Amount and VAT are separate because a box carries both on the sales and
    purchase sections and only a tax figure in the computation - box 16 has no
    value, and showing a blank there is what says so.
    """

    code: str
    label: str
    amount: Decimal | None = None
    vat: Decimal | None = None


class LedgerTierOut(Model):
    """One pair of a trial balance's columns, summed over its accounts.

    Named, because a debit and a credit total mean nothing until it is said
    which pair they are: the balance the year opened with, the movement in it,
    or the balance it closed on. A trial balance may carry any of the three.
    """

    tier: str
    label: str
    debit: Decimal
    credit: Decimal


class PackSlot(Model):
    """Everything attached under one kind, and what it adds up to.

    A slot holds any number of worksheets now: a quarter per file, or three
    tabs of one workbook. The totals are the combined population, which is what
    the rules see.
    """

    document_kind: DocumentKind
    label: str
    status: ValidationStatus
    #: One of the three the VAT arithmetic needs, so shown even when empty.
    core: bool = False
    #: Kept on the pack whether or not anything is attached to it. Every core
    #: kind, and the ones an auditor should be able to see they may supply -
    #: a slot that only appears once a file has been dropped on it is a slot
    #: nobody knows exists.
    pinned: bool = False
    analysed: bool = True
    sheets: list[PackSheetOut] = []
    document_id: uuid.UUID | None = None
    dataset_id: uuid.UUID | None = None
    filename: str | None = None
    uploaded_at: datetime | None = None
    period_from: date | None = None
    period_to: date | None = None
    parse_status: ParseStatus | None = None
    parse_error: str | None = None
    #: Registers only.
    invoice_count: int | None = None
    total_amount: Decimal | None = None
    total_vat: Decimal | None = None
    #: The second figure a population has, where it has one: a trial balance's
    #: credits against its debits, a statement's payments against its receipts.
    #: What it means is the document's, which is why the screen labels it by
    #: kind rather than calling every second figure the same thing.
    total_gross: Decimal | None = None
    missing_fields: list[str] = []
    #: Headers the file carried that no canonical field was bound to. The other
    #: direction of missing_fields, and the one a reader needs to tell "this
    #: file is short a column" from "this file is a different shape entirely".
    unmapped_columns: list[str] = []
    skipped_rows: int = 0
    #: Trial balance only: group headings the file lists above its accounts,
    #: each checked to be the sum of the accounts beneath it and so not counted
    #: again. Apart from skipped_rows, which are totals and notes.
    heading_rows: int = 0
    #: Trial balance only: each pair of columns the file carries, summed.
    ledger_tiers: list[LedgerTierOut] = []
    #: Import declarations only: the VAT the authority expected on them, beside
    #: total_vat, which is what was paid. Two figures, and the difference
    #: between them is the point - an extract showing nothing paid against
    #: tax expected read as an import carrying no VAT when only one was shown.
    expected_vat: Decimal | None = None
    #: Import declarations only: the value was worked out from the expected VAT
    #: at the rate in force on the declaration's date, the file stating none.
    value_derived: bool = False
    mapping_confidence: list[dict] = []
    #: VAT return only: the boxes the return is read for, in form order. The
    #: totals and the computation that follows them, which is what an auditor
    #: checks a return against before anything is run over it.
    return_boxes: list[ReturnBoxOut] = []


class DocumentKindOption(Model):
    """A kind the auditor can assign a sheet to."""

    value: DocumentKind
    label: str
    core: bool = False
    analysed: bool = True


class SheetAssignment(BaseModel):
    """Confirming what one worksheet is, or setting it aside.

    Naming a kind confirms it: there is no separate confirm step, because a
    two-step flow would leave sheets sitting named-but-unconfirmed, which is the
    ambiguous state the whole change exists to remove.
    """

    document_kind: DocumentKind | None = None
    included: bool | None = None
    assigned_by: str = "Auditor"
    #: Required when the structural check contradicts the chosen kind. The
    #: auditor may always overrule it, but the reason is part of the record.
    override_reason: str = ""


class SheetConfirmation(BaseModel):
    """Accepting the detected kinds for every sheet still awaiting one.

    The reason confirmation can be required without being tedious: a twelve-tab
    workbook the classifier read correctly is one action, not twelve.
    """

    sheet_ids: list[uuid.UUID] | None = None
    confirmed_by: str = "Auditor"


class SheetConfirmationResult(Model):
    confirmed: int
    #: Sheets left unconfirmed because the structure contradicts the detection.
    #: These need a decision, so they are never swept up by a bulk accept.
    needs_attention: list[PackSheetOut] = []
    datasets: dict = {}


class EvidenceDocument(Model):
    id: uuid.UUID
    document_kind: DocumentKind
    kind_label: str
    filename: str
    uploaded_at: datetime
    validation_status: ValidationStatus
    sufficiency: str | None = None
    request_number: str | None = None
    related_flags: list[str] = []
    row_count: int | None = None


class RoundSummary(Model):
    id: uuid.UUID
    round_number: int
    trigger: str
    status: RoundStatus
    started_at: datetime
    finished_at: datetime | None
    summary: dict
    #: Seconds per phase, in the order they ran. Empty on a round that ran
    #: before this was measured, which means not measured rather than instant.
    phase_seconds: dict = {}
    #: ``Planning`` or ``Round n``, from the number. Named here so no screen
    #: prints "Round 0" for the stage that is not one of the two.
    label: str = ""
    planning: bool = False

    @model_validator(mode="after")
    def _named(self) -> "RoundSummary":
        from .stages import PLANNING_ROUND, round_label

        self.label = round_label(self.round_number)
        self.planning = self.round_number == PLANNING_ROUND
        return self


class NextRunOut(Model):
    """What a run started now would be: planning, the next of the two rounds, or none."""

    round_number: int
    planning: bool
    label: str
    #: Why it is the one it is.
    reason: str
    #: Set where no run may start, saying why.
    refused: str = ""
    #: Of the two rounds, how many are still to run.
    rounds_left: int


class ReadingAnswer(Model):
    """One thing the auditor can say, and what it does to the check."""

    value: str
    label: str
    effect: str


class ReadingQuestionOut(Model):
    """One thing a rule asks of its rows, and what this case owes on it.

    A rule can ask more than one. Rules 24 and 26 state two consequences in a
    single sentence - Article 50 blocks the input tax, Article 49 raises an
    observation - and those are two questions of the same declarations with
    different answers. One pile of buttons for both would have an auditor
    settle two things with one press.
    """

    key: str
    #: What this question asks, in a clause.
    asking: str
    #: What it is put to, and the check that consumes the answers.
    population: str
    #: The population's own identifier, where the question has one. Carried
    #: beside the label because the label is prose an auditor reads and this is
    #: what tells two blocks apart: a rule can ask one question of two
    #: documents - Article 50 is put to the purchase register and to the chart
    #: of accounts - and the question key alone does not separate them.
    population_key: str = ""
    feeds: str
    #: Whether this question's reading is run by a service of its own rather
    #: than by the generic reader.
    #:
    #: True for rule 22's two questions, whose deposits carry accounts and a
    #: regime the generic runner knows nothing about. Said by the server rather
    #: than worked out by the screen, because the screen's own list of which
    #: panel settles which question is the same fact kept twice - and the first
    #: time they drifted, the populations block asked the generic route to read
    #: rule 22, the route refused as it is built to, and the refusal arrived on
    #: the card as "Rule 22 asks no question under 'RULE-22'" directly under the
    #: card that had just stated the question.
    read_elsewhere: bool = False
    #: Whether the rows are on this case, and why not where they are absent.
    available: bool = False
    unavailable_reason: str = ""
    awaiting: int = 0
    settled: int = 0
    answers: list[ReadingAnswer] = []
    #: What the check says would answer this, where it says anything.
    #:
    #: The ask control beside the rows reads it, so an auditor asking the
    #: taxpayer for a document is shown the one the question declares instead
    #: of a list of every kind the platform knows. Empty where the question
    #: declares none, and the picker is then what it always was.
    settled_by: list[DocumentKindOption] = []


class ReadingRuleOut(Model):
    """One rule that reaches its answer by reading the file's own words."""

    number: str
    #: Whether this is one of the schedule's rules, and so is cited by its
    #: number. False on the two cards that are not - their `number` is a code
    #: a route uses, and "Rule IMP-UNSTATED" would cite a rule nobody wrote.
    numbered: bool = True
    title: str
    #: What the schedule applies the rule to, in its own words. The column that
    #: tells two rules apart when their text does not - rules 24 and 26 state
    #: the same test word for word and differ only in whether the border
    #: collected the tax or deferred it.
    document: str = ""
    instrument: str
    article: str
    rule_text: str
    action: str
    #: What the rule covers beyond what these readings settle. Empty where the
    #: reading is the whole rule - said out loud rather than left for an
    #: auditor to discover that a green card covered one of three tests.
    caveat: str = ""
    #: Which part of the file the card is about, in the words an auditor would
    #: use: the books, purchases, the bank, imports. What the Readings tab lists
    #: its work under.
    area: str = ""
    #: What the card asks, in a plain clause. The title is what a request and a
    #: letter call the check; this is what the screen lists it as.
    heading: str = ""
    #: What the auditor is asked to do here and what it is for, without the
    #: schedule's vocabulary. The schedule's text is still carried above.
    summary: str = ""
    #: Every document its questions name, together. The ask at the foot of the
    #: card is about the rule rather than about one of its populations, so what
    #: would settle it is what would settle any of them.
    settled_by: list[DocumentKindOption] = []
    questions: list[ReadingQuestionOut] = []


class ReadingsView(Model):
    rules: list[ReadingRuleOut] = []
    #: What each account in the trial balance is for, which five of the rules
    #: above stand behind: each reads the books by the role an auditor confirmed,
    #: so until this is settled all five decline.
    #:
    #: Carried in its own field rather than among the rules, in the same shape,
    #: because it is worked exactly as they are and is not one of them. The
    #: schedule has twenty-seven rules; a card drawn among them picks up a rule
    #: number in every place that cites one, and the platform would be citing a
    #: rule nobody wrote. Its `instrument` and `article` are empty, which is what
    #: says on the screen who its words belong to.
    classification: ReadingRuleOut | None = None
    #: The imports whose declarations state no VAT figure, asked rules 24 and
    #: 26's questions because neither rule can take them. Absent on a case
    #: holding none, where it would be a third empty card about imports - the
    #: two rules already say on their own faces where such a declaration goes.
    unstated_imports: ReadingRuleOut | None = None


class PendingDecisions(Model):
    """What is waiting on the auditor before an investigation is worth running.

    Here because the panels that hold these decisions each drew their own count
    and drew it nowhere else, so the only way to learn that sixty-seven
    descriptions were waiting was to scroll to the panel holding them. A queue
    nobody is told about is a queue nobody works, and the checks behind them
    report `NOT_RUN` for as long as it goes unworked - which reads on the screen
    as a limitation of the file rather than as a task.

    Every count includes what nothing has read yet. Unread and read-but-unagreed
    are different states of one thing: a decision the check needs and does not
    have.
    """

    #: Distinct purchase descriptions with no agreed deductibility reading.
    purchase_descriptions: int = 0
    #: Distinct bank deposit wordings with no agreed reading.
    bank_deposits: int = 0
    #: Every reading queue on this case, the two above among them: rule 16's
    #: coherence, both import regimes, the chart of accounts and the bank
    #: counterparties as well.
    #:
    #: The two fields above are kept because they name the queues an auditor
    #: recognises, and they are no longer what a screen adds up. Their sum was
    #: the badge and the section chip, which meant a case with four purchase
    #: descriptions outstanding and a hundred and eighteen unclassified accounts
    #: showed 4 - and the run control now states this number before running, so
    #: an understated one is a reassurance the file does not support.
    readings: int = 0

    @property
    def total(self) -> int:
        """Everything outstanding. The two named queues are inside it, not beside."""
        return self.readings


class RoundChangeOut(Model):
    """One check a round run now would report differently.

    Both sides travel together. A screen showing only what a check would become
    makes the reader hunt for its current figure elsewhere on the page and
    compare by eye, which is how a provisional number gets mistaken for a
    recorded one.
    """

    rule_code: str
    rule_name: str
    was_status: RuleStatus
    was_records: int = 0
    was_vat_impact: Decimal | None = None
    status: RuleStatus = RuleStatus.NOT_RUN
    records: int = 0
    vat_impact: Decimal | None = None


class PendingRound(Model):
    """Readings settled since the round ran, and what taking them up would do.

    The other half of :class:`PendingDecisions`. That one says how many
    decisions are waiting on the auditor; this one says how many the auditor
    has made that no check has yet taken up - and those are opposite states of
    the same queue, shown on the same screens, for the same reason: work nobody
    is told about is work nobody finishes.

    Nothing here is a finding and nothing here is stored. The round remains the
    only thing that produces either, which is why every field is named for what
    it *would* be.
    """

    #: Agreed readings the current round did not take up.
    readings_since: int = 0
    #: Whether the comparison ran at all. False where there is no round to
    #: compare against or the live pass could not be built - in which case the
    #: screen says a round is owed and claims nothing about what it would find.
    #: Without this, "no changes" and "we did not look" are one empty list.
    previewed: bool = False
    #: Checks that would conclude differently, most movement first. Empty while
    #: ``previewed`` is true is a real answer, not a missing one.
    changes: list[RoundChangeOut] = []
    #: How many were left out of ``changes`` for length. Silence about a
    #: truncation reads as a complete list.
    more: int = 0


class InvestigationSummary(Model):
    pack: list[PackSlot]
    #: Worksheets attached but not yet settled - nothing analyses them until
    #: the auditor says what they are.
    unassigned: list[PackSheetOut] = []
    #: Files out of current data and kept for the rounds that read them.
    earlier_versions: list[EarlierVersion] = []
    #: Every kind a sheet can be assigned to, for the auditor's picker.
    kind_options: list[DocumentKindOption] = []
    additional_evidence: list[EvidenceDocument]
    rounds: list[RoundSummary]
    latest_round: int | None
    #: Which analyses would run right now, and which would be skipped.
    readiness: dict
    #: What is waiting on the auditor, so the screen holding it can say so
    #: before they go looking.
    pending_decisions: PendingDecisions = PendingDecisions()
    #: And what the auditor has already settled that no round has taken up.
    #: Beside the decisions still owed, because a screen that shows one without
    #: the other tells an auditor what is left and never that the rest landed.
    pending_round: PendingRound = PendingRound()
    #: What the run button would start. Decided by the server, the same way the
    #: run itself decides, so the button cannot promise "Round 1" and start
    #: planning.
    next_run: NextRunOut | None = None


# ------------------------------------------- tab 2: validation & calculations
class RuleResultOut(Model):
    rule_code: str
    rule_name: str
    category: RuleCategory
    status: RuleStatus
    severity: Severity
    records_evaluated: int
    records_affected: int
    #: What one of ``records_affected`` is: a row, a pair, a missing column, a
    #: gap. The screen counts them in this word.
    unit: str = "row"
    amount_affected: Decimal | None
    vat_impact: Decimal | None
    #: The tax at stake only if the question the check raises is answered one
    #: way. Shown as that, beside a measured figure and never as one.
    conditional_vat: Decimal | None = None
    #: The lines it took issue with, where it named a line for every finding
    #: and there are few enough to list. What lets a screen see that a check
    #: and a cause above it are the same lines, found twice. Empty otherwise -
    #: an empty list says nothing about the lines, only that none were listed.
    line_ids: list[str] = []
    metrics: dict
    skipped_reason: str | None
    summary: str
    #: What a limitation of the file says about this finding. Shown with it, not
    #: elsewhere on the screen: an all-negative register and a Critical claiming
    #: a million riyals of over-declared tax are one fact and its artefact.
    qualified_by: list[str] = []
    #: What this check read that nobody had settled, in the words the engine
    #: recorded it with. A different statement from ``qualified_by`` and it has
    #: to stay one: that is a property of the file which makes a finding
    #: meaningless about the taxpayer, this is a finding the engine stands
    #: behind on a basis the auditor has not agreed yet.
    rested_on: RestedOn = []
    #: The rule's own statement of what it tests, carried so a screen can show
    #: it. A screen listing what passed needs this more than one listing what
    #: failed: a green row means nothing until the reader knows what it looked
    #: at, and "PR-IMP-001 passed" over a population of nought is a sentence
    #: that reads as a clean bill of health and is not one.
    what_is_checked: str = ""
    #: The documents this rule declares would settle an exception from it.
    #:
    #: Its own `evidence_hints`, which 92 of the 109 rules carry and which the
    #: Rules page has shown as "settled by" since it was written. The ask
    #: control had no way to read it, so an auditor requesting evidence against
    #: a rule that names the bank statement was given a list of twenty-two
    #: kinds with nothing chosen.
    settled_by: list[DocumentKindOption] = []


class LineFieldOut(Model):
    """One thing a line states, under the heading an auditor reads it by."""

    #: The same on every line of one kind, so a table can put the same field of
    #: each line in one column.
    key: str
    label: str
    #: As read. None where the file stated nothing that read.
    value: str | None = None
    #: What the file wrote in the cell where it did not read as the field's
    #: type - a date of "31/02/2025". An empty date and that one are different
    #: findings about a register, and a blank column cannot tell them apart.
    written: str | None = None
    #: An amount in riyals.
    money: bool = False
    #: Whether it is what a line is named by - an invoice, a date, who it is
    #: with - and leads when the line is read, rather than the detail after.
    lead: bool = False


class ExceptionLineOut(Model):
    """The line of the file an exception is about, as the file states it.

    Read from the stored line rather than from whatever the rule chose to copy
    into its figures. A check on missing dates recorded the row number and
    nothing else, so the screen could say that a line had no readable date and
    not which line it was, whose invoice, for how much, or what the date cell
    actually held - and the auditor had to open the workbook to find out what
    the platform had in front of it all along.
    """

    #: Which document it is on, as the validation screen names that document.
    document: str
    #: The workbook and sheet the line was read from. A population may be read
    #: from several - a year of monthly registers - and a row number means
    #: nothing until it is known which sheet it counts in.
    source: str = ""
    #: The row in that sheet, which is where the auditor goes to look.
    row_number: int
    #: What the line states, in the order an auditor reads such a line: what
    #: identifies it, then what it came to.
    fields: list[LineFieldOut] = []


class RuleExceptionOut(Model):
    reference: str
    #: What the rule measured on this line, in the order the rule wrote it.
    computed: dict
    amount: Decimal | None
    vat_impact: Decimal | None
    #: The line itself, where the exception is about one line of a register or
    #: a bank statement. Absent for what is not a line - an account, a group of
    #: lines, the file as a whole - which the reference and figures describe.
    line: ExceptionLineOut | None = None
    #: The other lines it is about, where it is about more than one - the
    #: earlier invoice of a pair, the other rows carrying a repeated reference -
    #: so the screen can show them together rather than one of them alone.
    with_lines: list[ExceptionLineOut] = []


class ValidationSection(Model):
    key: str
    label: str
    #: The population this section tests, where it tests one - empty on the
    #: sections that test the file as a whole. Carried so a screen can put a
    #: fact about a document on that document's own card without keeping its
    #: own copy of which key means which file; that copy drifts, and a document
    #: observation shown against the wrong register is worse than one not shown.
    document_kind: str = ""
    available: bool
    records_analysed: int
    passed: int
    warnings: int
    exceptions: int
    not_run: int
    results: list[RuleResultOut]


class DatasetHeld(Model):
    """One population this round analysed, and where it came from."""

    document_kind: DocumentKind
    label: str
    rows: int
    sources: list[str] = []
    period_from: date | None = None
    period_to: date | None = None
    parse_status: ParseStatus | None = None


class CoverageGap(Model):
    """A check that could not run, and what would let it."""

    rule_code: str
    rule_name: str
    reason: str


class Completeness(Model):
    """What this round had to work with, and what it could not look at.

    The counts on their own read as a score. Stated beside what was missing,
    they read as scope - which is the thing an audit has to be able to defend.
    """

    #: Populations analysed this round.
    datasets: list[DatasetHeld] = []
    #: Requests sent to the taxpayer, rolled up.
    requests_sent: int = 0
    items_asked: int = 0
    items_received: int = 0
    items_sufficient: int = 0
    items_awaiting_review: int = 0
    items_outstanding: int = 0
    items_withdrawn: int = 0
    overdue_requests: int = 0
    #: Checks in the catalogue, and how they fared.
    checks_total: int = 0
    checks_ran: int = 0
    #: Every check that did not run, with the reason it gave.
    gaps: list[CoverageGap] = []
    #: The sentence an auditor can put in the report.
    statement: str = ""


class ProbeRowOut(Model):
    """One line, or one group, behind a probe's measure."""

    reference: str
    values: dict[str, str] = {}
    amount: Decimal | None = None


class ProbeResultOut(Model):
    """A question asked of this case, and what the engine measured.

    A probe never asserts a finding. It reports a measure, the threshold it was
    judged against, and the rows behind it, with the origin of the question
    stated so a proposed one is never read as a catalogue check.
    """

    id: uuid.UUID
    key: str
    title: str
    question: str
    rationale: str
    origin: str
    document_kind: DocumentKind
    #: The spec, read back as a sentence, so it can be checked by eye.
    specification: str
    status: str
    summary: str
    measured: Decimal | None = None
    unit: str = "count"
    amount_matched: Decimal | None = None
    rows_matched: int = 0
    rows_evaluated: int = 0
    metrics: dict = {}
    detail: list[ProbeRowOut] = []
    skipped_reason: str | None = None
    #: Documents that would settle the question, when it needs settling.
    needs: list[DocumentKind] = []


class ProbeUpdate(BaseModel):
    """Accepting a proposed probe, or setting one aside."""

    status: ProbeState


class ValidationElsewhere(Model):
    """Results this round produced that a different screen owns.

    Named rather than folded silently into the totals. A headline that counts
    what the page cannot show is the one number an auditor cannot reconcile -
    and reconciliation results are counted by the round while living on the
    Reconciliation tab.
    """

    label: str
    passed: int = 0
    warnings: int = 0
    exceptions: int = 0
    not_run: int = 0

    @property
    def total(self) -> int:
        return self.passed + self.warnings + self.exceptions + self.not_run


class ValidationView(Model):
    #: Null where no round has run. Not 0: 0 is the planning stage, a round
    #: like any other on these screens.
    round_number: int | None
    sections: list[ValidationSection]
    #: The round's own summary, across every category it ran.
    totals: dict
    #: The same counts restricted to what this page displays, so the headline
    #: and the sections beneath it can never disagree.
    shown: dict = {}
    #: Counted by the round, shown on another screen.
    elsewhere: list[ValidationElsewhere] = []
    #: The round before this one, for reading the change. After a second round
    #: the question is not how many findings there are but whether the evidence
    #: settled any, and a bare count cannot answer it.
    previous: dict = {}
    completeness: Completeness = Completeness()
    #: Questions asked of this case's data, apart from the rule catalogue.
    probes: list[ProbeResultOut] = []


# ------------------------------------------------ settling a column mapping
class MappingCandidateOut(Model):
    """A column that could be the one, and how well it matched."""

    column_index: int
    header: str
    confidence: float


class FieldBindingOut(Model):
    """What became of one canonical field on one sheet."""

    field: str
    resolution: str
    column_index: int | None = None
    header: str = ""
    confidence: float = 0.0
    #: Populated when ambiguous, so the auditor picks rather than types. Making
    #: someone retype a header is how a typo becomes a silently wrong binding.
    candidates: list[MappingCandidateOut] = []
    #: Why it could not be settled, in words an auditor can act on.
    note: str = ""
    #: What the field is for. Empty where its name already says it; written for
    #: the ones an auditor could not be expected to know without being told.
    purpose: str = ""


class SheetMappingOut(Model):
    """One sheet's column binding, and what is still open on it."""

    sheet_id: uuid.UUID
    filename: str
    sheet_name: str
    document_kind: DocumentKind | None
    header_row: int | None
    headers: list[str]
    #: The hash of this header row. A confirmation is remembered against it, so
    #: the same layout resolves itself next quarter and a changed one does not.
    fingerprint: str
    complete: bool
    #: The Critical field-mapping failure, when a required column is unbound.
    failure: str | None = None
    bindings: list[FieldBindingOut] = []
    needs_confirmation: list[FieldBindingOut] = []
    #: How many layouts for this document kind have ever been confirmed.
    #:
    #: The difference between the two reasons this screen appears, which it could
    #: not previously state. Nothing stored means a file of a shape nobody has
    #: answered for - a first quarter, a new client, a new accounting system.
    #: Something stored that this header row did not match means the layout has
    #: moved since it was answered, which is the case the whole fingerprint
    #: exists to catch and the one worth a second look before answering: a column
    #: inserted or reordered is exactly what silently corrupts a quarter of
    #: analysis.
    known_layouts: int = 0


class MappingWorkView(Model):
    sheets: list[SheetMappingOut] = []
    #: How many sheets the mapper settled without asking.
    settled: int = 0
    #: Settled sheets whose columns a model placed, each listing those fields
    #: as its questions with the model's answers bound - for the auditor to
    #: keep or change. Nothing waits on them.
    read: list[SheetMappingOut] = []


class MappingConfirmation(BaseModel):
    """The auditor's answer for each field they were asked about.

    A column index binds the field. ``null`` means "this file does not carry
    that column", which is a real answer and is recorded as one rather than
    leaving the question open.
    """

    choices: dict[str, int | None]
    confirmed_by: str = ""


# ---------------------------------------------------- what the accounts are for
class AccountRoleOption(Model):
    """One role an auditor may pick, as the screen lists it."""

    value: str
    label: str
    account_class: str
    #: What the role covers. A picker that explains itself is one an auditor
    #: can disagree with, which is the whole point of putting it to them.
    describes: str


class AccountRoleOut(Model):
    """One account of the taxpayer's chart, and what it was taken to be."""

    account_code: str
    account_name: str
    proposed_role: str | None = None
    #: FILE, REMEMBERED, MODEL, AUDITOR or NONE. Not all equally strong, and an
    #: auditor reviewing a hundred accounts needs to know which they are looking
    #: at before they decide how hard to look.
    proposed_from: str = "NONE"
    proposed_reason: str = ""
    confirmed_role: str | None = None
    confirmed_by: str = ""
    confirmed_at: datetime | None = None


class AccountRoleWorkView(Model):
    """The classification screen: every account, and how much is settled."""

    accounts: list[AccountRoleOut] = []
    options: list[AccountRoleOption] = []
    #: Counts, so the screen can say what is outstanding without recomputing it
    #: and a caller can gate on the same numbers the rules gate on.
    total: int = 0
    confirmed: int = 0
    outstanding: int = 0
    #: What the outstanding ones are, which one figure cannot say. A chart
    #: carried forward from this taxpayer's last case and a chart nobody has
    #: ever looked at both read as "all of them still to confirm", and only one
    #: of those is a review.
    #:
    #: carried    settled on an earlier case for this taxpayer, waiting to be
    #:            accepted onto this one
    #: proposed   read from the file's account type column or by the model, and
    #:            never confirmed by anybody
    #: unproposed nothing proposed it at all. A question from scratch
    #:
    #: The three sum to ``outstanding``.
    carried: int = 0
    proposed: int = 0
    unproposed: int = 0
    #: Confirmed, and confirmed as nobody being able to tell. A real answer and
    #: a limitation every figure drawn from the books has to carry.
    unclassified: int = 0


class ConfirmAccountRolesBody(BaseModel):
    """What the auditor settled, as account code to role name.

    A role outside the taxonomy is refused rather than stored. Unlike a
    free-text correction there is no reading of it that could be right, and
    storing one would put a value in the books' classification that no rule
    understands.
    """

    choices: dict[str, str]
    confirmed_by: str = ""


# ------------------------------------------- the spec's rulebook and its log
class SpecExceptionOut(Model):
    """One row of the exception log, as the spec defines it.

    The computed half and the auditor's half are both here because the screen
    needs both, but they are written by different things: everything down to
    ``detail`` comes from re-running the rule, everything from ``status`` down
    is what a person decided.
    """

    id: uuid.UUID
    rule_id: str
    phase: int
    domain: str
    description: str
    amount_sar: Decimal | None
    severity: Severity
    required_documents: list[str]
    remediation: str
    evidence_ref: str
    detail: dict = {}
    row_id: uuid.UUID | None = None

    status: ExceptionStatus
    owner: str = ""
    note: str = ""
    resolved_at: datetime | None = None
    resolved_by: str = ""

    #: False once the rule ran and stopped raising it. Kept on screen when an
    #: auditor had touched it, because their work must not disappear.
    still_present: bool = True
    #: Set when the rule could not run this time. The finding stands and keeps
    #: blocking - a rule that could not look has withdrawn nothing - but the
    #: screen says the check behind it could not re-confirm it, and why.
    unconfirmed_reason: str = ""
    first_seen_at: datetime | None = None
    last_seen_at: datetime | None = None


class DocumentObservationOut(Model):
    """A fact about a document that changes how its findings read.

    Not an exception. It does not fire, it does not block, and it carries no
    VAT impact. What it does is explain: an issue whose cause is this is shown
    with the explanation attached, so the auditor reads the cause rather than
    working through the symptom row by row.
    """

    kind: str
    document: DocumentKind
    statement: str
    #: What it means for the findings beneath it.
    consequence: str
    detail: dict[str, str] = {}
    #: Rules whose findings this explains rather than contradicts.
    qualifies: list[str] = []
    #: How many rows the limitation covers, where it covers rows rather than
    #: the whole document.
    covers: int = 0
    #: Whether findings on the covered rows are withheld rather than explained.
    #: A scrubbed identifier withholds; a sign convention only explains.
    suppresses: bool = False


class ConsolidatedIssueOut(Model):
    """One cause, and every transaction it affected.

    What an auditor works from. The individual exceptions are still there and
    still carry their own dispositions; this is the level above them, so that
    78 rows saying one thing read as one thing.
    """

    key: str
    rule_id: str
    domain: str
    severity: Severity
    phase: int
    #: The cause, with the parts that name a single row generalised away.
    description: str
    #: That cause plus how much of the file it touched. The line to show first.
    headline: str
    #: The fault alone, with no scale after it. What the request to the
    #: taxpayer is about: the draft states the count itself, so a subject
    #: carrying one too would say it twice.
    fault: str = ""
    #: One member's own sentence, unaltered - something the auditor can open.
    example: str = ""
    remediation: str
    required_documents: list[str] = []
    #: Which document this issue is about, so the screen files it under that
    #: file's own section. Empty on a comparison, which belongs to neither of
    #: the documents it reads and groups with the other cross-document ones.
    document_kind: str = ""

    #: How many transactions this one cause affected.
    count: int
    #: What they add up to, as magnitudes, where they carry an amount.
    exposure: Decimal | None = None
    #: How many of them carried one. An exposure over 3 of 78 is not an exposure.
    priced: int = 0

    status: ExceptionStatus
    open_count: int = 0
    owners: list[str] = []
    still_present: bool = True
    unconfirmed_reason: str = ""

    #: Document-level observations that explain why this fired at all. More
    #: than one can apply: a scrubbed identifier is why the rule fired, and a
    #: negative register is why its amounts read the way they do.
    qualified_by: list[str] = []
    #: What the check behind this read that nobody had settled. The finding
    #: stands; what it rested on is a reading, and the thing to do about it is
    #: to ask the taxpayer rather than to confirm it.
    rested_on: RestedOn = []
    #: A sample of the affected records. Drill into the issue for all of them.
    references: list[str] = []
    #: The exception ids underneath, so a decision can be applied to all at once.
    member_ids: list[uuid.UUID] = []
    #: The lines it is about, where every member names one. What lets a screen
    #: see that a check listed beneath it took issue with the same lines - the
    #: same cause found twice, once by each engine.
    line_ids: list[str] = []


class IssueDecision(BaseModel):
    """An auditor's decision about a whole issue, applied to every row under it.

    Accepting 78 transactions one at a time is not review, it is data entry -
    and the reason recorded would be the same 78 times. The decision is made
    once, against the cause, and written to every exception it covers.
    """

    status: ExceptionStatus
    owner: str = ""
    note: str = ""

    @model_validator(mode="after")
    def _reason_for_accepting(self):
        if self.status is ExceptionStatus.ACCEPTED and not self.note.strip():
            raise ValueError("Accepting an issue requires a reason.")
        return self


class PendingRuleOut(Model):
    """A rule that cannot run yet, and what would let it.

    ``needs_all`` is the difference between "upload any one of these" and
    "upload all of these", which is the difference between a useful prompt and
    a wall.
    """

    rule_id: str
    domain: str
    severity: Severity
    formula: str = ""
    waiting_for: list[DocumentKind]
    needs_all: bool = True
    #: Those of ``waiting_for`` already attached that could not be read, with
    #: what the reading said - a reason to look at, not an upload to make.
    unreadable: dict[DocumentKind, str] = {}


class RuleOutcomeOut(Model):
    """What one rule did, including deciding it could not look.

    ``skipped_reason`` is the field that keeps this honest. A rule that could
    not run reports why in words, and the screen shows that instead of a tick.
    """

    rule_id: str
    domain: str
    phase: int
    severity: Severity
    formula: str
    tolerance: str
    status: RuleStatus
    evaluated: int = 0
    exceptions: int = 0
    metrics: dict[str, str] = {}
    skipped_reason: str | None = None
    #: What a limitation of the file says about this finding.
    qualified_by: list[str] = []
    #: What this rule read that nobody had settled, where it read any.
    rested_on: RestedOn = []


class FieldCoverageOut(Model):
    """One canonical field, and how much of it the file supplied."""

    #: The spec's name for the field, which is what an auditor asking the
    #: taxpayer to resupply it should call it.
    name: str
    type: str
    required: bool
    #: COMPLETE, PARTIAL, EMPTY, ABSENT or NOT_IN_REGISTER.
    state: str
    populated: int
    rows: int
    #: The same fact in a sentence, so the screen need not teach the states.
    statement: str
    #: Rules that declined because this field was not there to read.
    costs: list[str] = []


class DocumentCoverageOut(Model):
    """What one attached document gave the rules to work with.

    The population every verdict on this document is a statement about. A
    register carrying nine of its fourteen fields will pass a great many checks,
    and each of those passes covers a narrower file than it appears to.
    """

    document: DocumentKind
    rows: int
    #: One line: how much of the declared schema this file actually supplied.
    headline: str
    fields: list[FieldCoverageOut] = []
    #: Columns the file carried that no canonical field was bound to. Nothing
    #: above examines these, and an auditor comparing an export against the
    #: structure the engine expects needs to see them named.
    extra_columns: list[str] = []


class ExceptionLogView(Model):
    """Everything the rulebook has to say about a case at one moment."""

    #: Which pass this is: 1 validates a document, 2 reconciles documents.
    phase: int | None = None
    documents_held: list[DocumentKind] = []
    #: What kind of file this is, established before anything judged its
    #: contents. Read first: an anonymised extract explains a whole screen.
    observations: list[DocumentObservationOut] = []
    #: What each attached document supplied, field by field. Read alongside the
    #: verdicts: a check that passed says nothing about a column that is absent.
    coverage: list[DocumentCoverageOut] = []
    #: One entry per underlying cause. What the screen leads with.
    issues: list[ConsolidatedIssueOut] = []
    exceptions: list[SpecExceptionOut] = []
    pending: list[PendingRuleOut] = []
    outcomes: list[RuleOutcomeOut] = []
    counts: dict[str, int] = {}
    #: Open Critical exceptions. Non-empty means sign-off is refused until the
    #: investigation confirms a finding, and each one still standing then is
    #: recorded on the finalized version as carried open.
    blocking: list[SpecExceptionOut] = []


class ExceptionUpdate(BaseModel):
    """An auditor's decision about one exception.

    A note is required to accept one. Accepting a Critical finding is a
    decision to sign off a return the rulebook says is wrong; a decision of
    that kind with no reason recorded is not one anybody can stand behind later.
    """

    status: ExceptionStatus
    owner: str = ""
    note: str = ""

    @model_validator(mode="after")
    def _reason_for_accepting(self):
        """Checked on the model, not the field.

        A field validator would not run at all when the caller simply omits
        ``note`` - which is precisely the request this rejects.
        """
        if self.status is ExceptionStatus.ACCEPTED and not self.note.strip():
            raise ValueError("Accepting an exception requires a reason.")
        return self


# --------------------------------------------------- tab 3: reconciliation
class ReconciliationItemOut(Model):
    category: ExplanationCategory
    label: str
    amount: Decimal
    classified_by: str
    source: str


class ReconGuidanceOut(Model):
    """What the catalogue says about a comparison, whatever this case's figures.

    Fixed text, the same on every case, so it can be cited in a report and
    argued with - which a sentence generated per case could not be. It travels
    with the figures rather than sitting in a separate reference screen,
    because the moment an auditor needs to know what a residual means is the
    moment they are looking at one.
    """

    why: str = ""
    means: str = ""
    explains: list[str] = []
    next_step: str = ""
    request_if_unresolved: str = ""
    #: Provisions the result may engage. Never a citation on a finding by
    #: itself: the law does not say "reconcile document A to document B".
    legal: list[str] = []
    #: What the two figures are, as their columns are headed, where they are
    #: not a declaration and a reconstruction - the trial balance is neither.
    #: Empty where they are.
    sides: list[str] = []


class ProvisionalOut(Model):
    """What a comparison would conclude on the readings agreed since the round.

    A confirmed reading does not reach a finding until a round runs. So an
    auditor who settles sixty-seven readings and then looks at the
    reconciliation screen sees exactly what they saw before, and concludes the
    platform threw their work away - which is the one impression that stops
    anybody doing the work at all.

    Nothing here is stored and nothing here is a finding. The round is still
    what produces those, and this says only what the next one would find,
    computed from the same live context the screen is already building. It is
    labelled as provisional everywhere it is shown, because a figure that looks
    like a result and was never recorded against a round is worse than no
    figure: an auditor cannot cite it and nobody can reproduce it.
    """

    status: ReconciliationStatus
    unexplained: Decimal | None = None
    #: What the round recorded, carried alongside so the screen can show the
    #: move rather than a figure the reader compares by eye against another
    #: part of the page.
    was_unexplained: Decimal | None = None
    was_status: ReconciliationStatus = ReconciliationStatus.NOT_RUN
    #: How many agreed readings the current round has not taken up. What makes
    #: this a difference to act on rather than a number that drifted.
    readings_since: int = 0


class ReconciliationOut(Model):
    kind: ReconciliationKind
    label: str
    declared: Decimal | None
    reconstructed: Decimal | None
    #: How much of the difference has a known cause. The third of the four
    #: figures a bridge is argued in, and the one whose absence made a
    #: SAR 30,818 import-VAT item read as if it were not there.
    explained: Decimal = Decimal(0)
    unexplained: Decimal | None
    declared_source: str
    reconstructed_source: str
    #: What the two figures are, as their columns are headed, as the round
    #: recorded them. Empty on a round stored before they were kept, and where
    #: they are a declaration and a reconstruction; the catalogue's names in
    #: :attr:`guidance` stand in on the first.
    sides: Annotated[list[str], BeforeValidator(lambda v: v or [])] = []
    #: The accounts this was drawn from, as the chart names them. What a request
    #: about this comparison names, so the taxpayer knows which ones to open.
    references: list[str] = []
    items: list[ReconciliationItemOut]
    #: Whether this is the consideration, the tax on it, or a movement in the
    #: books. The first pair read together says which of the two a difference
    #: is in.
    measures: str = ""
    #: What this comparison concluded, which is not the same question as what
    #: its figures were: a residual and an inability to compare are different
    #: answers that look identical on a screen showing only numbers.
    status: ReconciliationStatus = ReconciliationStatus.NOT_RUN
    #: What is in the way, where nothing ran. Stored nullable, because "nothing
    #: was in the way" is genuinely an absence - and served as a string, because
    #: the screen renders it as one. Coerced here rather than left as `str |
    #: None` so no caller has to decide what null means.
    blocked_by: Annotated[str, BeforeValidator(lambda v: v or "")] = ""
    #: Which obstacle that was, as the round found it: EVIDENCE, MAPPING or
    #: CAPABILITY. Empty on rounds stored before it was kept.
    blocker: Annotated[str, BeforeValidator(lambda v: v or "")] = ""
    #: Why a residual left standing is not a question, where the comparison
    #: concludes in one direction only.
    note: Annotated[str, BeforeValidator(lambda v: v or "")] = ""
    #: Figures shown beside the comparison that are not part of it: the tax
    #: per rate, what each source contributed.
    position: Annotated[dict, BeforeValidator(lambda v: v or {})] = {}
    #: The catalogue's fixed reading of this comparison.
    guidance: ReconGuidanceOut = ReconGuidanceOut()
    #: What this comparison read that nobody had settled. The chart, where it
    #: reads the books: a residual built from accounts a model proposed roles
    #: for is a real difference on a basis the auditor has not agreed, so it is
    #: something to settle or put to the taxpayer rather than to reassess on.
    rested_on: RestedOn = []
    #: What this comparison would say if a round ran now, where that differs
    #: from what it says. None where nothing has changed since the round.
    would_become: ProvisionalOut | None = None


class BreakdownLineOut(Model):
    """One transaction contributing to a summed figure."""

    row_id: uuid.UUID
    row_number: int
    reference: str
    invoice_date: str
    counterparty: str
    description: str
    amount: Decimal | None
    #: The line's other half - the net beside the VAT, or the VAT beside the
    #: net - because a line that looks wrong is usually wrong in the pair.
    counterpart: Decimal | None


class BreakdownBoxOut(Model):
    box_code: str
    label: str
    amount: Decimal | None
    vat: Decimal | None


class BreakdownItemOut(Model):
    category: str
    label: str
    amount: Decimal
    classified_by: str
    source: str


class BreakdownOut(Model):
    """What one figure on the reconciliation screen is made of.

    The four figures of a bridge are behind in different ways and this says
    which: a declared figure is boxes on a form with no transactions behind it
    at all, a reconstructed one is a population that can be listed, an explained
    one is the reconciling items, and an unexplained one is a residual that
    nothing stands behind - which is the whole reason it needs evidence.
    """

    kind: ReconciliationKind
    figure: str
    label: str
    amount: Decimal | None
    #: ROWS, BOXES, ITEMS, RESIDUAL or DERIVED.
    source: str
    #: One sentence saying how this number came to be.
    basis: str
    lines: list[BreakdownLineOut] = []
    #: Every contributing line, not only the listed ones.
    line_count: int = 0
    #: What the lines add up to, stated separately so a capped list is never
    #: read as the whole population.
    line_total: Decimal | None = None
    boxes: list[BreakdownBoxOut] = []
    items: list[BreakdownItemOut] = []


class SourceOut(Model):
    """One assertion of a side's figures, and whether it is available at all."""

    key: str
    label: str
    net: Decimal | None = None
    vat: Decimal | None = None
    lines: int = 0
    #: Empty when present; otherwise why this source could not be read.
    absent: str = ""
    #: Empty unless the source is attached and still cannot be used. Drawn
    #: differently from absent because no upload would clear it.
    unusable: str = ""


class LegOut(Model):
    """One edge of the triangle, drawn or explicitly not drawn."""

    left: str
    right: str
    label: str
    #: What a difference on this particular edge points at - which is different
    #: for each of the three, and is the reason for drawing three.
    meaning: str
    net_difference: Decimal | None = None
    vat_difference: Decimal | None = None
    #: The one figure this edge turns on - the tax where it measures tax, the
    #: consideration where it measures consideration.
    difference: Decimal | None = None
    #: Empty when drawn; otherwise which source was missing.
    blocked: str = ""
    #: Empty unless both sources are here and the comparison cannot be made.
    #: An upload answers `blocked` and answers nothing here.
    held: str = ""
    #: The comparison behind this edge, where it is one of the catalogue's.
    kind: ReconciliationKind | None = None
    #: Whether the two sources agree within tolerance; None where the edge was
    #: not drawn. Stated rather than left to the screen to work out, because
    #: the screen was printing what a disagreement would mean under an edge
    #: that agreed.
    agrees: bool | None = None
    #: Whether a difference on this edge is a question at all. False where the
    #: comparison concluded that the direction it fell in is an ordinary one.
    question: bool = True


class LineDifferenceOut(Model):
    """One field on which two matched transactions disagree."""

    field: str
    label: str
    left: str = ""
    right: str = ""
    delta: Decimal | None = None


class PairingOut(Model):
    """One transaction reference, and what the two populations say about it."""

    reference: str
    state: str
    #: Longer than one field means the reference alone did not identify a line.
    key_fields: list[str] = []
    left_rows: list[int] = []
    right_rows: list[int] = []
    differences: list[LineDifferenceOut] = []
    #: Why it could not be resolved, where it could not.
    reason: str = ""


class LineComparisonOut(Model):
    """The register against the invoices, transaction by transaction.

    The aggregate legs answer how much. This answers which, and two populations
    can agree to the riyal while describing different documents.
    """

    left_label: str = ""
    right_label: str = ""
    reading: str = ""
    matched: int = 0
    differing: int = 0
    only_left: int = 0
    only_right: int = 0
    ambiguous: int = 0
    #: The pairings worth an auditor's attention: everything except the matched
    #: lines that agree. A screen listing two thousand agreements hides the six.
    pairs: list[PairingOut] = []


class TriangleOut(Model):
    """One side of the return, seen from every source that can speak to it.

    Two sources say the numbers differ. Three can say which of them is wrong,
    because when two agree and one does not, the odd one out is where the error
    is - and no pair of two-way reconciliations reaches that conclusion.
    """

    side: ReconciliationSide
    #: Which of the side's loops this is. The border makes two.
    key: str = ""
    label: str
    #: What the triangle establishes, or why it could not be closed.
    reading: str
    #: The source the other two disagree with, where all three edges were drawn.
    odd_one_out: str | None = None
    sources: list[SourceOut] = []
    legs: list[LegOut] = []
    #: Present only where both the register and the invoices are attached.
    lines: LineComparisonOut | None = None


class SplitPartOut(Model):
    """One part of a divided population, and the edge that draws it."""

    name: str
    leg: LegOut


class SplitOut(Model):
    """One population divided into parts, each answering to its own counterpart.

    Not a triangle and not a single pair. Where one document divides into parts
    that each answer to a different part of another - the import register split
    by regime, against the two boxes the return holds for it - drawing two
    unrelated two-way comparisons loses the fact that the parts add up, which
    is the most useful thing about the picture.
    """

    side: ReconciliationSide
    key: str
    label: str
    #: What the pattern of the parts points at, in words.
    reading: str
    #: What the parts add up to. A sentence about the arithmetic, never a figure.
    sums_to: str = ""
    whole: SourceOut
    counterpart: SourceOut
    parts: list[SplitPartOut] = []


class ContributorOut(Model):
    """One transaction behind a difference."""

    reference: str
    invoice_date: date | None = None
    counterparty: str = ""
    amount: Decimal | None = None
    vat: Decimal | None = None


class AttributionOut(Model):
    """What accounts for a difference, worked out from the rows behind it.

    A gap of one invoice and a gap of four hundred small variances are the same
    number and different audits. This says which, or says plainly that nothing
    accounts for it - which is itself the finding, and the reason evidence gets
    requested.
    """

    #: PERIOD, MONTH, DOCUMENTS or UNATTRIBUTED.
    basis: str = "UNATTRIBUTED"
    reading: str = ""
    closes_gap: bool = False
    count: int = 0
    contributors: list[ContributorOut] = []


class SideVerdict(Model):
    """Which of the four questions a side is, and which way its tax points.

    Derived from the two figures rather than written per case: whether the
    consideration differs, whether the tax on it differs, and the sign of the
    tax difference are all arithmetic, and arithmetic is where a finding an
    auditor will defend should come from.
    """

    #: RECONCILED, RATE, CLASSIFICATION or POPULATION.
    question: str = "RECONCILED"
    #: The tax difference, signed as the return understates or overstates.
    tax_gap: Decimal | None = None
    #: UNDERSTATED, OVERSTATED or AGREES - what the return did with the tax.
    direction: str = "AGREES"
    #: The effective rate each source implies, for reading a rate question.
    declared_rate: Decimal | None = None
    reconstructed_rate: Decimal | None = None


class ReconciliationReadiness(Model):
    """What can be compared at all, before anything is compared.

    Three sources can say which of them is wrong; two can only say they differ.
    Stated first because it governs how much weight every figure below it
    carries, and a screen that reports a difference without saying it could not
    attribute it is overstating what it knows.
    """

    #: Sources held, by key.
    held: list[str] = []
    #: Sources named by the schema and not attached.
    missing: list[str] = []
    #: Comparisons that could be drawn, of those possible with all sources.
    drawn: int = 0
    possible: int = 0
    #: One sentence: what this permits and what it does not.
    reading: str = ""


class ReconciliationSideOut(Model):
    """One half of the return, reconciled at both levels at once.

    Sales value and output VAT are not two reconciliations; they are one, seen
    at the consideration and at the tax. Which of the two carries the difference
    is the first thing an auditor needs, and four flat panels never said it.
    """

    side: ReconciliationSide
    label: str
    #: What the pair of figures below jointly indicates. Derived in Python from
    #: which of them differs, never asserted where the evidence is one-sided.
    reading: str
    #: What accounts for this side's difference, tested against the rows.
    attribution: AttributionOut | None = None
    #: The same conclusion as data: which of the four questions this is, which
    #: way the tax points, and the rate each source implies. A sentence cannot
    #: be sorted, coloured or counted, and the screen does all three.
    verdict: SideVerdict = SideVerdict()
    #: Every closed loop of sources this side makes. Empty on the net position
    #: and on cash, and that is a statement rather than an omission: nothing in
    #: the catalogue closes a third edge between the bank, the books and the
    #: registers, and drawing one would invent a comparison the engine does not
    #: make. The border makes two loops - imports and exports - which are
    #: separate pictures, not one picture drawn twice.
    triangles: list[TriangleOut] = []
    #: Forks: one population divided into parts that each answer to their own
    #: counterpart. Empty for a side that divides nothing.
    splits: list[SplitOut] = []
    #: The net difference this side leaves unexplained, at the tax level, which
    #: is the only level that is money.
    unexplained_vat: Decimal | None = None
    #: How many residuals drawn on this side someone has to account for - its
    #: own comparisons', and any part of its pictures measured by a comparison
    #: on another side. What decides whether the side may be headed
    #: "Reconciles": a headline that agrees says nothing about the rest of the
    #: side, and case 7's purchases read "Reconciles" twice above two
    #: reverse-charge residuals.
    residuals: int = 0
    entries: list[ReconciliationOut] = []


class UnlockOut(Model):
    """One document, and the comparisons attaching it would open.

    The most useful thing there is to say on a thin case. Not "eight
    comparisons did not run" - which an auditor cannot act on - but "the trial
    balance buys you seven", which they can. Only evidence appears here: a
    mapping and a missing capability are not bought with an upload, and a
    request sent because the engine is short of a feature arrives as a question
    the taxpayer cannot answer.
    """

    document: DocumentKind
    label: str
    count: int
    #: Each comparison by name, so the auditor can judge whether it is worth
    #: the ask rather than trusting a number.
    titles: list[str] = []


class HeldCauseOut(Model):
    """One reason several comparisons could not be drawn, stated once.

    Grouped by cause rather than listed per comparison, for the same reason the
    consolidation layer groups findings: six identical rows hide whatever is
    not identical, and the auditor has one thing to do about all six.
    """

    #: MAPPING or CAPABILITY. Evidence never reaches here - it is an upload.
    blocker: str
    says: str
    titles: list[str] = []
    #: Whether the auditor can clear this themselves. True for a mapping.
    clearable: bool = False


class ReconciliationView(Model):
    round_number: int | None
    #: Grouped for reading: the net position, then each side.
    sides: list[ReconciliationSideOut] = []
    #: Every bridge, flat, as the API has always returned them.
    reconciliations: list[ReconciliationOut]
    #: Standing caveats the auditor must see beside the numbers.
    notices: list[str]
    #: What could be compared, and what was not attached to compare with.
    readiness: ReconciliationReadiness = ReconciliationReadiness()
    #: The whole case in one line: which way the return is wrong, and by how
    #: much once both sides are taken together.
    net_reading: str = ""
    #: What one more document would open. Checked against the documents held
    #: now rather than against the round, because it is a live question: the
    #: auditor is deciding what to ask for today.
    unlocks: list[UnlockOut] = []
    #: Why comparisons were held back, one entry per cause.
    causes: list[HeldCauseOut] = []


# ------------------------------------------------------- tab 4: audit flags
class FlagRow(Model):
    flag_id: uuid.UUID
    state_id: uuid.UUID
    flag_code: str
    title: str
    severity: Severity
    status: FlagStatus
    transition: LifecycleTransition
    evidence_status: EvidenceStatus
    records_affected: int
    amount_affected: Decimal | None
    vat_impact: Decimal | None
    explained_amount: Decimal | None
    first_raised_round: int
    round_number: int
    supporting_rules: int
    #: What was detected, in one sentence. Carried on the row rather than only
    #: on the detail because the issue card states it without being opened -
    #: a list of titles alone makes the auditor open every card to find out
    #: which one is worth opening.
    #: What the figure would come to as tax if the flag's stated condition
    #: holds, where one can be computed and is not owed. Carried with the
    #: sentence that completes it, because a number on a card without the
    #: condition beside it reads as an assessment.
    conditional_vat: Decimal | None = None
    conditional_condition: str = ""
    observation: str = ""
    recommended_step: str = ""
    #: Which kinds of check reached this issue. Carried on the row because three
    #: of them against one issue is the visible form of the collapse: the same
    #: gap used to arrive as three separate questions beside it, and an auditor
    #: who cannot see they were one thing reads the row as a quarter of a story.
    found_by: list[str] = []


class EvidenceSeenOut(Model):
    """One request made about an issue, and how far the answer got."""

    kind_label: str
    response_state: str
    status: RequestItemStatus
    missing: list[str] = []
    reason: str = ""


class ReassessmentOut(Model):
    """One issue, seen again after the evidence came back.

    The round-1 figures sit beside the round-2 ones because the delta is the
    thing an auditor is looking for and a screen showing only the current
    number makes them go and find the old one.
    """

    flag_id: uuid.UUID
    flag_code: str
    title: str
    previous_status: str = ""
    transition: LifecycleTransition
    first_seen: bool = False

    records_before: int = 0
    records_after: int = 0
    amount_before: Decimal | None = None
    amount_after: Decimal | None = None
    amount_cleared: Decimal | None = None

    what_changed: str = ""
    evidence: list[EvidenceSeenOut] = []
    still_missing: list[str] = []
    #: Empty until a model is connected. Never produced in Python.
    alternative_explanations: list[str] = []

    #: What the engine would do. Advice, in its own vocabulary.
    recommended: RecommendedOutcome
    #: Where the issue stands. The last two require a recorded decision.
    outcome: IssueOutcome
    decided_by: str = ""
    settled_by_auditor: bool = False

    #: Which of the auditor's four actions the engine would take, and why.
    #: Advice: every action stays available whatever this says, and a
    #: recommendation that is ignored is not an error. AWAIT_REPLY marks none of
    #: the four, which is the honest answer on an issue already asked about.
    recommended_action: RecommendedAction = RecommendedAction.AWAIT_REPLY
    #: The reason, in one sentence, composed from what the round recorded. Never
    #: a model's, and never carrying a confidence - what an auditor argues with
    #: is the reason, and a number attached to it is fake precision.
    recommended_because: str = ""
    #: Named only where the recommendation is to ask for a document, so the
    #: button says which one rather than opening an empty picker.
    recommended_document_kind: DocumentKind | None = None


class ExplanationOut(Model):
    """One possible explanation the system offered, and what would settle it."""

    explanation: str
    #: The documents or facts that would confirm or eliminate it, one each.
    settled_by: list[str] = []


class ReadingOut(Model):
    """The system's reading of an issue, in the parts it was written in.

    The same sentences as ``content`` and nothing else - read back into their
    parts so a screen can lay them out, because one block of them is a page an
    auditor has to take apart before they can work it.
    """

    explanations: list[ExplanationOut] = []
    ask_first: str = ""


class NarrativeOut(Model):
    kind: str
    content: str
    model: str
    target: str
    prompt_version: str
    #: ``content`` in its parts, where it reads as a hypothesis does. Absent
    #: where it does not, and the screen shows the text as written.
    reading: ReadingOut | None = None


class BasisProvisionOut(Model):
    """One provision cited as founding a check, or read against one.

    Carries its own identifier and effective dates so a reader can resolve it
    back to a page of a specific version rather than take the reference on
    trust. A citation nobody can resolve is a claim, not a reference.

    Named apart from :class:`ProvisionOut`, which is a provision as the corpus
    returned it for a question. The difference is the dates: a basis has to say
    which version was in force, because a provision that did not govern the
    period does not found a check over it.
    """

    citation_id: str = ""
    article: str = ""
    #: The article's own heading, where the corpus gives it one.
    title: str = ""
    document: str = ""
    document_code: str = ""
    extract: str = ""
    effective_from: str = ""
    effective_to: str = ""


class IssueBasisOut(Model):
    """Which provision an issue rests on, and what the search returned for it.

    Two lists, kept apart because a tax authority has to keep them apart.
    ``provisions`` founds the issue: it was read against the check and found to
    impose the requirement the check tests, or a person recorded it. ``retrieved``
    is what the search returned and was read against it - the passages an
    auditor can read for themselves, which may be the governing article and may
    only share its vocabulary. Only the first is an article the issue rests on.
    """

    established: bool
    #: Where the answer came from: RETRIEVED (read against the check), DECLARED
    #: (recorded in the rule schedule), AUDITOR (an auditor's answer), or
    #: NOT_ESTABLISHED (nobody has looked yet).
    source: str
    verdict: str
    articles: list[str] = []
    #: What the founding provisions require, in their own terms.
    requirement: str = ""
    #: Why they found the issue, or why nothing does.
    reason: str = ""
    provisions: list[BasisProvisionOut] = []
    retrieved: list[BasisProvisionOut] = []


class CitationOut(Model):
    """One retrieved passage, with enough provenance to go and check it.

    An auditor who cannot resolve a citation back to a specific paragraph of a
    specific version has been given a claim, not a reference.
    """

    source_document: str
    article: str
    extract: str
    relevance: str
    applicability: Applicability
    corpus_name: str
    corpus_version: str = ""
    #: The corpus's identifier for the passage. Empty for citations recorded
    #: before the corpus existed.
    citation_id: str = ""
    #: Both the Arabic and English texts are authoritative and can be read
    #: differently, so which one was retrieved is part of the citation.
    language: str = ""
    paragraph: str = ""


class FlagDetail(Model):
    row: FlagRow
    observation: str
    why_flagged: str
    recommended_step: str
    evidence_available: list[str]
    evidence_missing: list[str]
    supporting: list[RuleResultOut]
    exceptions: list[RuleExceptionOut]
    reconciliation: ReconciliationOut | None
    narratives: list[NarrativeOut]
    citations: list[CitationOut]
    decision: dict | None
    #: The provision this issue rests on, or what the search returned for it
    #: and why none was established. Always present, so the screen can say
    #: which of those it is rather than leave a blank.
    basis: IssueBasisOut | None = None


class FlagsView(Model):
    round_number: int | None
    flags: list[FlagRow]
    counts: dict
    #: Each issue seen against the round before it. Empty in round 1, where
    #: there is nothing to compare against and saying so beats an empty delta.
    reassessments: list[ReassessmentOut] = []


# --------------------------------------------------- tab 5: evidence requests
class SampleOut(Model):
    reference: str
    amount: Decimal | None
    vat_amount: Decimal | None
    selection_reason: str
    rank: int


class RecommendationIssueOut(Model):
    """One issue this request would help resolve, and how much of it it covers."""

    flag_code: str
    flag_title: str
    covers: int


class RecommendationOut(Model):
    id: uuid.UUID
    document_kind: DocumentKind
    kind_label: str
    flag_code: str
    flag_title: str
    proves: str
    #: What decision becomes possible if this evidence is sufficient. A
    #: different question from what the document proves, and the one an auditor
    #: uses to decide whether the request is worth making.
    expected_resolution: str = ""
    #: What the case already holds that bears on this request. Non-empty on a
    #: request that was withheld for that reason.
    evidence_held: str = ""
    #: The auditor's narrowing or widening of the ask, in their own words. It
    #: reaches the letter, so it has to be readable back - a form that reopens
    #: on an empty box is a form that erases it on the next unrelated edit.
    scope_note: str = ""
    #: period, transaction refs, counterparties, accounts.
    scope: dict = {}
    #: Every issue this would resolve, which survives consolidation.
    issues: list[RecommendationIssueOut] = []
    #: Each auditor change, with what it replaced.
    edits: list[dict] = []
    rationale: str
    population_count: int
    population_value: Decimal | None
    sample_count: int
    sample_value: Decimal | None
    sampling_method: str
    sampling_criteria: list[str]
    priority: Priority
    status: RecommendationStatus
    origin: str
    auditor_comment: str
    samples: list[SampleOut]


class SubmissionOut(Model):
    """One document the taxpayer sent against one request item.

    Arrival and sufficiency are separate facts: a document can be here and
    still not answer the question it was asked to answer.
    """

    id: uuid.UUID
    document_id: uuid.UUID
    filename: str
    received_at: datetime
    sufficiency: str
    reviewed_by: str | None = None
    review_note: str = ""


class RequestItemOut(Model):
    id: uuid.UUID
    #: DOCUMENT or INFORMATION. Both arrive in one letter; they are told apart
    #: because a file closes one and the taxpayer's own words close the other.
    ask_kind: AskKind = AskKind.DOCUMENT
    #: Absent on a question. A screen showing "-" against an information ask is
    #: correct; one showing a document kind would be naming a file nobody asked
    #: the taxpayer for.
    document_kind: DocumentKind | None = None
    kind_label: str
    description: str
    status: RequestItemStatus
    transaction_refs: list[str]
    #: Kept for the places that only need the names.
    received_documents: list[str] = []
    submissions: list[SubmissionOut] = []
    #: Whether this item is still waiting on the taxpayer.
    outstanding: bool = True

    # ------------------------------------------------- what came back, read
    #: Did it arrive, and does it reach what the request named.
    response_state: str = "NOT_RECEIVED"
    #: Is it the kind of document that was asked for, and could it be read.
    validation_state: str = "PENDING"
    #: The references this item asked for that nothing received reaches. What
    #: turns a partial response from a label into something to chase.
    missing_components: list[str] = []
    #: How the two states above were arrived at, in the auditor's terms.
    match_reason: str = ""
    requires_auditor_review: bool = False


class RequestProgress(Model):
    """What was asked for against what has actually come back."""

    asked: int = 0
    received: int = 0
    sufficient: int = 0
    insufficient: int = 0
    outstanding: int = 0
    withdrawn: int = 0
    #: Items still awaiting a sufficiency judgement from the auditor.
    awaiting_review: int = 0


class TaxpayerRequestOut(Model):
    id: uuid.UUID
    request_number: str
    status: RequestStatus
    created_at: datetime
    sent_at: datetime | None
    due_at: date | None = None
    closed_at: datetime | None = None
    overdue: bool = False
    items: list[RequestItemOut]
    related_flags: list[str]
    progress: RequestProgress = RequestProgress()


class UnsolicitedDocument(Model):
    """A document the taxpayer sent that answers no request item.

    Kept and shown rather than discarded: it may be exactly what settles an
    issue, and it may be an answer to a question nobody asked. Either way the
    auditor decides, and they cannot decide about a file they never see.
    """

    document_id: uuid.UUID
    filename: str
    #: What the sheets were read as. Empty where nothing could be identified.
    read_as: list[str] = []
    received_at: datetime | None = None
    #: Whether it produced anything the rules could read.
    parsed: bool = False


class EvidenceView(Model):
    round_number: int | None
    recommendations: list[RecommendationOut]
    requests: list[TaxpayerRequestOut]
    #: What arrived against nothing that was asked for.
    unsolicited: list[UnsolicitedDocument] = []
    #: ``Planning`` or ``Round n``; empty where no round has run.
    round_label: str = ""
    planning: bool = False
    #: What the return declares, line by line, and where the case stands on the
    #: evidence each line needs - as the round saw it. Empty where the round
    #: had no return to read.
    assessment: dict = {}


# ------------------------------------------------------------ tabs 6, 7, 8
class RegulatoryEntry(Model):
    flag_code: str
    flag_title: str
    facts_established: list[str]
    potential_treatment: str
    conditions: list[str]
    evidence_available: list[str]
    evidence_missing: list[str]
    citations: list[CitationOut]
    applicability: Applicability


class RegulatoryView(Model):
    round_number: int | None
    corpus_loaded: bool
    corpus_name: str | None
    entries: list[RegulatoryEntry]


class AssessmentIssue(Model):
    flag_id: uuid.UUID
    flag_code: str
    title: str
    severity: Severity
    status: FlagStatus
    observation: str
    investigation_performed: list[str]
    reconciliation: ReconciliationOut | None
    evidence_requested: list[str]
    evidence_received: list[str]
    remaining_difference: Decimal | None
    vat_impact: Decimal | None
    regulatory: list[CitationOut]
    ai_assessment: str | None
    decision: dict | None


class AssessmentView(Model):
    round_number: int | None
    materiality: dict
    issues: list[AssessmentIssue]
    findings: list[dict]
    confirmed_vat_impact: Decimal | None


class TimelineEntry(Model):
    id: uuid.UUID
    round_number: int | None
    event_type: str
    title: str
    detail: dict
    actor: str
    occurred_at: datetime


class TimelineView(Model):
    entries: list[TimelineEntry]


# --------------------------------------------------------------- requests in
class OutstandingOut(BaseModel):
    """One queue of confirmations, and what it is holding up."""

    #: DOCUMENT_KIND, CASE_FACT or READING.
    kind: str
    label: str
    waiting: int
    unlocks: str = ""
    #: Where it is settled, in the words the tab bar uses.
    settled_on: str = ""
    #: And the same place as a value, so the screen can offer a way there
    #: rather than directions to it. RECEIVED_DOCUMENTS, READINGS or CASE_DETAILS.
    settle_at: str = ""
    #: True only for a worksheet nobody has named. Everything else is a warning.
    blocks_the_round: bool = False


class PendingOut(BaseModel):
    """What the case is waiting on, before a round is run.

    Read before running so the auditor decides knowing what is outstanding,
    rather than running and reading a screen of declines afterwards.
    """

    items: list[OutstandingOut] = []
    waiting: int = 0
    #: Whether a round can be run at all. False only while a sheet is unnamed.
    may_run: bool = True
    settled: bool = True


class RunRoundRequest(BaseModel):
    trigger: str = "INITIAL"
    #: Run on readings a model proposed and nobody has agreed.
    #:
    #: The auditor's decision, taken at the warning and recorded on the round.
    #: It does not make those readings confirmed: a confirmation is remembered
    #: at taxpayer level and reused across that taxpayer's later cases, so one
    #: recorded that nobody gave is provenance no later round can tell from the
    #: real thing. The round proceeds on them and says that it did.
    on_proposals: bool = False


class RecommendationUpdate(BaseModel):
    """Any part of a recommendation the auditor may change before approving."""

    status: RecommendationStatus | None = None
    priority: Priority | None = None
    sample_count: int | None = None
    auditor_comment: str | None = None
    #: What the item is asking the taxpayer to produce.
    proves: str | None = None
    document_kind: DocumentKind | None = None
    #: A narrowing or widening of the ask, in the auditor's words.
    scope_note: str | None = None
    #: Replaces the sampled transaction references outright.
    sample_references: list[str] | None = None


class RecommendationCreate(BaseModel):
    """An item the auditor adds that the system did not recommend."""

    document_kind: DocumentKind
    proves: str
    flag_id: uuid.UUID | None = None
    priority: Priority = Priority.MEDIUM
    scope_note: str = ""
    sample_references: list[str] = []
    auditor_comment: str = ""


class CreateRequestBody(BaseModel):
    recommendation_ids: list[uuid.UUID]
    notes: str = ""


class RequestStatusUpdate(BaseModel):
    status: RequestStatus


class SufficiencyReview(BaseModel):
    """The reviewer's judgement on one submitted document.

    Separate from receiving it, and never inferred: a document is sufficient
    only because a person said so.
    """

    sufficiency: EvidenceSufficiency
    reviewed_by: str = "Auditor"
    review_note: str = ""


class RequestItemUpdate(BaseModel):
    """Withdrawing an item the auditor no longer needs."""

    status: RequestItemStatus
    note: str = ""


class DecisionBody(BaseModel):
    decision: AuditorDecision
    rationale: str
    decided_by: str = "Auditor"


class IssueAskBody(BaseModel):
    """The auditor asking the taxpayer something about one issue.

    Not sent here. It joins the case's pending request and waits there until the
    auditor says the review is done, which is what turns a screen's worth of
    individual asks into one letter.
    """

    ask_kind: AskKind
    #: What is being asked, in the auditor's words. For a document ask this
    #: narrows what is wanted - which period, which supplier - and for a
    #: question it is the question.
    question: str
    #: Required for a document ask and refused on a question. The route rejects
    #: the mismatch rather than guessing, because a document kind quietly
    #: attached to a question puts a file into the matching pass that nobody
    #: asked the taxpayer for.
    document_kind: DocumentKind | None = None
    #: Recorded with the decision. What the auditor thought, in their words.
    rationale: str = ""
    decided_by: str = "Auditor"
    #: The records concerned, as the file names them, where the screen had
    #: them. The draft named them in prose and the item it became carried none,
    #: so a request drafted as "invoices SI-0041, SI-0042 and 6 more" went out
    #: with no list behind it for the reply to be matched against.
    references: list[str] = []
    period_from: date | None = None
    period_to: date | None = None


class UndecidedIssueOut(Model):
    """One issue nobody has said anything about yet."""

    flag_id: uuid.UUID
    flag_code: str
    title: str
    severity: Severity


class ReviewStatusOut(Model):
    """How far the auditor has got, and what a letter would carry if sent now.

    The counts are the point. A review that is 17 of 21 done and one that is
    finished produce identical letters from the items that exist, and only one
    of them is a letter anybody should send.
    """

    total: int = 0
    decided: int = 0
    confirmed: int = 0
    not_findings: int = 0
    awaiting_taxpayer: int = 0
    #: Named, not counted. "Four are undecided" sends an auditor back through
    #: twenty-one cards looking for them.
    undecided: list[UndecidedIssueOut] = []
    #: Asks accumulated across every issue, waiting to leave together.
    pending_documents: int = 0
    pending_questions: int = 0
    #: Whether the review-complete step would run. False while anything is
    #: undecided, whatever the asks look like.
    can_complete: bool = False
    #: Why not, where it would not. Empty when it would.
    blocked_reason: str = ""
    #: What is still waiting elsewhere on this case - the reading queues, and a
    #: worksheet nobody has named.
    #:
    #: Carried on the review rather than left to the screen that owns each
    #: queue, because the letter is the case's one letter and it goes out from
    #: wherever the auditor happens to be standing. Finishing from the Readings
    #: tab while four comparisons are still undecided is a decision somebody is
    #: entitled to make, and not one they should make without being told.
    #:
    #: None of it blocks: these are settled by the auditor, not owed by them,
    #: and a letter that waited for every queue would never be sent on a case
    #: with a long chart.
    outstanding: list[OutstandingOut] = []


class CompleteReviewBody(BaseModel):
    """Finishing the review, and sending the accumulated asks out as one letter."""

    #: When the taxpayer's answer is wanted by. Carried onto the letter.
    due_at: date | None = None
    #: The auditor's own words, placed in the letter unedited.
    auditor_note: str = ""
    #: Set where the auditor was shown what is still undecided and chose to
    #: draft anyway.
    #:
    #: The refusal used to be absolute, and the button that triggers it was
    #: disabled until it would pass - so an auditor mid-review saw a greyed-out
    #: control and no statement of what was holding it. A screen that will not
    #: say why it is refusing teaches nothing; one that names what is
    #: outstanding and asks whether to go anyway leaves the judgement where it
    #: belongs, which is with the person who has been reading the file.
    #:
    #: What it does not do is make the outstanding items disappear. They are
    #: counted onto the event, so a letter drafted over four undecided issues is
    #: distinguishable afterwards from one drafted over none - which is the
    #: whole of what the refusal was protecting.
    even_though_undecided: bool = False


class ReviewCompletedOut(Model):
    """What finishing the review produced."""

    status: ReviewStatusOut
    #: The letter drafted from the accumulated asks, where there were any. A
    #: review that confirmed everything and asked for nothing is complete and
    #: drafts no letter, which is not a failure.
    correspondence_id: uuid.UUID | None = None
    request_number: str = ""
    items_drafted: int = 0


class IssueAskOut(Model):
    """What the ask became, and what is now waiting to go out."""

    request_item_id: uuid.UUID
    request_number: str
    ask_kind: AskKind
    document_kind: DocumentKind | None = None
    question: str
    #: How many asks are now pending on this case, across every issue. The
    #: number the auditor is accumulating towards one letter.
    pending_items: int = 0


class AskDraftBody(BaseModel):
    """What the screen knows about the thing the auditor is asking about.

    Everything optional but the subject, because the six surfaces carrying an
    ask control know different amounts. A validation issue has the rule's own
    remediation text and a row count; a reconciliation has a label and a gap; a
    reading has a wording awaiting agreement. The draft is composed from
    whatever arrived rather than refused for what did not.
    """

    ask_kind: AskKind
    #: What was on screen. The finding's headline, the check's name, the
    #: reconciliation's label - whatever the auditor was looking at.
    subject: str
    #: The rulebook's own words on what would settle it, where the surface has
    #: them. Sent from the screen because that is where it is already displayed;
    #: it is the same text the panel shows under "What would resolve it".
    remediation: str = ""
    #: Rows the finding reached, so the request says the size of what is being
    #: put to the taxpayer instead of leaving them to infer it.
    count: int = 0
    #: The records concerned, as the file names them: invoice numbers from a
    #: register, account codes and names from a chart. Sent from the screen for
    #: the same reason the remediation is - it is already displayed there.
    #:
    #: A sample is expected rather than the whole population. The draft names a
    #: few and says how many more there are, which is what `count` is for.
    references: list[str] = []
    document_kind: DocumentKind | None = None
    #: What the check itself declares would answer this. Sent from the screen
    #: for the same reason the remediation is - the surface is already holding
    #: it, because it is what the picker beside this box was filled from.
    settled_by: list[DocumentKind] = []
    #: True where the finding rested on a reading nobody has settled. Sent from
    #: the screen because the screen is where it is shown; it changes what the
    #: draft asks for, from explaining a position to saying what the
    #: transactions were for.
    unsettled: bool = False
    #: The provision this is asked under, where the screen holds one recorded
    #: for exactly what is being asked about - a population's own citation is
    #: narrower than its rule's. Cited in the request; never a rule.
    article: str = ""
    #: The check this is about, where there is one, so the article recorded for
    #: it can be cited when the screen holds none. Never written into the
    #: request itself: a check's code is the platform's name for its own work.
    check_code: str = ""


class AskDraftOut(Model):
    """A drafted request line, and how much to trust it."""

    question: str
    #: Where the words came from, so an auditor knows whether the platform built
    #: this from the rule that raised the issue or from a title on a screen.
    basis: str
    #: True where nothing but the subject was available. The screen says so,
    #: rather than presenting an opener as the platform's own account.
    opener_only: bool = False
    #: True where a model rewrote the deterministic draft. False on every
    #: deployment with no model, which is a thinner sentence and not a failure.
    polished: bool = False


# --------------------------------------------------------------- findings
class FindingAttachmentOut(Model):
    """One document on the case that a finding cites.

    Always a document that is already here - nothing is uploaded against a
    finding. What stands behind a finding is what the taxpayer produced, and
    letting the auditor add files at this point would put something they made
    themselves into the same list as something they were given.
    """

    document_id: uuid.UUID
    filename: str
    size_bytes: int
    note: str = ""
    uploaded_at: datetime


class FindingOut(Model):
    """A finding as the auditor has left it, whichever route it took here."""

    id: uuid.UUID
    #: Both null on an auditor-added finding: there is no flag behind it.
    flag_id: uuid.UUID | None = None
    flag_code: str = ""
    origin: FindingOrigin = FindingOrigin.SYSTEM_CONFIRMED
    status: FindingStatus = FindingStatus.CONFIRMED
    status_label: str = ""
    round_number: int
    title: str
    statement: str
    rationale: str
    category: RuleCategory | None = None
    period_from: date | None = None
    period_to: date | None = None
    related_reference: str = ""
    related_document_id: uuid.UUID | None = None
    #: The check it was confirmed from, where it came from one. Provenance for
    #: the auditor's screen; never what the finding cites - that is
    #: ``regulatory_reference``, the article, where one is recorded.
    source_check: str = ""
    amount: Decimal | None
    vat_impact: Decimal | None
    regulatory_reference: str
    regulation_version_id: uuid.UUID | None = None
    regulation_article: str = ""
    supporting_evidence: list[str]
    attachments: list[FindingAttachmentOut] = []
    auditor_comment: str
    auditor_edited: bool
    created_by: str = ""
    updated_at: datetime


class FindingCreate(BaseModel):
    """A finding the auditor writes themselves, against no flag.

    Only the title and the description are required. Everything else the audit
    may not know yet - a VAT impact that has not been quantified is left unset
    rather than entered as zero, because zero is a measurement and "we have not
    worked it out" is not.
    """

    title: str
    statement: str
    status: FindingStatus = FindingStatus.POTENTIAL_ISSUE
    category: RuleCategory | None = None
    rationale: str = ""
    amount: Decimal | None = None
    vat_impact: Decimal | None = None
    period_from: date | None = None
    period_to: date | None = None
    related_reference: str = ""
    related_document_id: uuid.UUID | None = None
    regulatory_reference: str = ""
    regulation_version_id: uuid.UUID | None = None
    regulation_article: str = ""
    supporting_evidence: list[str] = []
    #: Documents already on the case that stand behind this finding.
    attachment_document_ids: list[uuid.UUID] = []
    auditor_comment: str = ""
    created_by: str = "Auditor"
    #: The check this finding is confirmed from, where it is one. Kept as the
    #: finding's provenance and used to refuse a finding from a check that did
    #: not run - and never written where the finding names what it rests on.
    #: Where the auditor gives no regulatory reference, the article recorded
    #: for this check is cited, if one is.
    check_code: str = ""


class FindingUpdate(BaseModel):
    """Every reportable attribute is the auditor's to set.

    An omitted field is left alone; an optional field sent as ``null`` is
    erased. The two arrive as the same Python value and mean opposite things,
    so the distinction is drawn from what the request actually contained -
    reading a null ``period_from`` as "not supplied" is what made clearing one
    end of a period silently do nothing.
    """

    title: str | None = None
    statement: str | None = None
    status: FindingStatus | None = None
    category: RuleCategory | None = None
    rationale: str | None = None
    amount: Decimal | None = None
    vat_impact: Decimal | None = None
    period_from: date | None = None
    period_to: date | None = None
    related_reference: str | None = None
    related_document_id: uuid.UUID | None = None
    regulatory_reference: str | None = None
    regulation_version_id: uuid.UUID | None = None
    regulation_article: str | None = None
    supporting_evidence: list[str] | None = None
    attachment_document_ids: list[uuid.UUID] | None = None
    auditor_comment: str | None = None
    #: The same clearing, for a caller that would rather say so than send the
    #: whole state of the finding back. ``clear_regulation`` has no null of its
    #: own to send: it empties three fields at once.
    clear_amount: bool = False
    clear_vat_impact: bool = False
    clear_period: bool = False
    clear_category: bool = False
    clear_regulation: bool = False


# --------------------------------------------------------- correspondence
class CorrespondenceAttachmentOut(Model):
    """One workbook that went out with a letter."""

    document_id: uuid.UUID
    filename: str
    size_bytes: int
    #: The tabs it holds, read when it was stored. The platform does not parse
    #: an outbound file any further: a blank template has nothing to parse, and
    #: reading one as a register would put an empty population behind the checks.
    sheet_names: list[str] = []
    note: str = ""
    uploaded_at: datetime


class CorrespondenceOut(Model):
    id: uuid.UUID
    kind: CorrespondenceType
    kind_label: str
    status: CorrespondenceStatus
    #: Composed by the platform, or recorded by the auditor after sending it.
    origin: CorrespondenceOrigin = CorrespondenceOrigin.COMPOSED
    #: Who it was addressed to, and when it went out. Both empty on a draft.
    recipient: str = ""
    sent_at: datetime | None = None
    attachments: list[CorrespondenceAttachmentOut] = []
    version: int
    round_number: int | None
    subject: str
    body: str
    generated_body: str
    due_at: date | None
    auditor_edited: bool
    approved_by: str
    approved_at: datetime | None
    request_id: uuid.UUID | None
    request_number: str
    outcome_id: uuid.UUID | None
    #: What the draft was composed from - the audit trail for the wording.
    provenance: dict
    #: Flags the request behind this letter relates to. Internal only.
    related_flags: list[str]
    created_at: datetime
    updated_at: datetime


class CorrespondenceView(Model):
    items: list[CorrespondenceOut]


class TranslationIn(Model):
    """The email in the box, as it stands, without any Arabic already under it."""

    #: A long information request is a few thousand characters.
    text: str = Field(min_length=1, max_length=12_000)


class TranslationOut(Model):
    """The Arabic for the box, or why there is none. Nothing is stored."""

    translated: bool
    arabic: str = ""
    #: Why nothing was translated. Empty when it was.
    reason: str = ""


# ------------------------------------------------------------- completeness
class ReplyNoteOut(Model):
    """Something the reply raises that answers no ask, and is worth knowing.

    It settles nothing and moves nothing. A note is a reason for an auditor to
    look at something, and no state anywhere turns on one.
    """

    #: What it is, in a short line.
    note: str
    #: The taxpayer's own words, verified against the reply before storage.
    quote: str


class ReplyAnswerOut(Model):
    """What the taxpayer's reply said about one ask, in their own words."""

    #: ANSWERED, SENDING, WITHHELD or ADDRESSED. Never a judgement about
    #: whether the answer is a good one - that is the audit.
    stance: str
    stance_label: str
    #: The words from the reply, verbatim and in the language they were
    #: written. Verified against the reply, then confirmed by an auditor.
    quote: str
    #: The subject line of the reply it was read from.
    letter: str


class AskedOut(Model):
    """One thing the taxpayer was asked to send, and what answered it."""

    source: str
    source_label: str
    document_kind: str | None
    document_label: str
    what: str
    #: For an emailed ask, the words it was read from - verbatim, in the
    #: language they were written in, and verified against the email.
    quote: str
    origin: str
    answered_by: list[str]
    arrived: bool
    #: Where this ask stands. RECEIVED, MISSING, INCOMPLETE, NEEDS_REVIEW and
    #: ANSWERED_IN_REPLY. The pair that earns its place is INCOMPLETE against
    #: NEEDS_REVIEW - one is a defect the taxpayer must fix, the other is the
    #: check saying it cannot decide, and a chase written from the second
    #: should not have been sent.
    state: str
    state_label: str
    #: This ask's handle, so a difference can be shown on its row rather than
    #: in a second list beside it.
    key: str
    #: Whether the columns of what arrived were compared against anything.
    #:
    #: Sent explicitly because a screen showing nothing under "shape" looks
    #: exactly like a file that came back perfect, and those are opposite
    #: answers.
    shape_checked: bool
    #: What they were compared against: TEMPLATE, SCHEMA or NONE.
    #:
    #: The two claims must not be drawn as one. "It still has every column of
    #: the schedule we sent" is the taxpayer's own instruction kept; "it has the
    #: columns the analysis reads" is a weaker statement about a file nobody
    #: sent a schedule for, and an auditor chases them differently.
    shape_basis: str = "NONE"
    #: What the taxpayer's reply said about this ask, where one is recorded and
    #: an auditor has confirmed the reading of it.
    replies: list[ReplyAnswerOut]
    #: The schedules that went out as the layout to return this in. A layout
    #: is how the document should come back, not a second thing asked for, so
    #: it is carried on the document's row rather than given one of its own.
    layouts: list[str] = []


class GapOut(Model):
    """One difference between what was asked for and what came back.

    No severity and no score. What a gap means is the auditor's to decide, and
    a number here would be the platform deciding it for them.
    """

    code: str
    headline: str
    detail: str
    document_kind: str | None
    evidence: list[str]
    #: The ask this difference is about - ``AskedOut.key``. Empty where it
    #: belongs to no ask, which is what ARRIVED_UNASKED means by definition.
    ask_key: str


class CompletenessBasisOut(Model):
    """What the comparison could read. Shown beside the result, never behind it."""

    letters_recorded: int
    letters_confirmed: int
    letters_awaiting_review: int
    letters_reason: str
    quotes_discarded: int
    templates_sent: int
    templates_read: int
    templates_unreadable: list[str]
    request_items: int
    #: Items on a request drafted and not yet sent. Not compared - nobody has
    #: been asked for them - and reported so a draft is not invisible.
    request_items_not_sent: int
    documents_received: int
    #: Replies from the taxpayer on the record.
    replies_recorded: int
    #: Confirmed by an auditor, and so read onto the asks.
    replies_confirmed: int
    #: Recorded but not yet confirmed. Nothing in them reaches an ask.
    replies_awaiting_review: int
    replies_reason: str


class CompletenessView(Model):
    """What was asked for on this case, against what the taxpayer sent."""

    asked: list[AskedOut]
    gaps: list[GapOut]
    received: list[str]
    basis: CompletenessBasisOut
    #: Confirmed answers naming an ask that is no longer on the list. Shown
    #: rather than dropped: an auditor confirmed these words.
    unplaced_replies: list[ReplyAnswerOut]
    #: What the taxpayer said that answered nothing anybody asked for.
    notes: list[ReplyNoteOut]
    #: Set when there was nothing to compare, with the reason. A screen with no
    #: gaps and no reason means the comparison ran and found none; one with a
    #: reason means it did not run.
    not_run: str


class AskReadingItemOut(Model):
    """One thing a model's reading of an email said was asked for."""

    what: str
    #: The words it was read from, verified against the email before storage.
    quote: str
    document_kind: str | None
    document_label: str


class AskReadingOut(Model):
    """A model's reading of one letter, and where it stands with the auditor.

    ``proposed_items`` is the model's own answer and never changes once
    stored. ``confirmed_items`` is null until an auditor confirms this letter,
    and is what the completeness comparison reads from that point on - never
    the proposal, however long it has stood unconfirmed.
    """

    correspondence_id: uuid.UUID
    subject: str
    sent_at: datetime | None
    read: bool
    #: Why it could not be read, when it was not.
    reason: str
    proposed_items: list[AskReadingItemOut]
    #: Quotes the model returned that were not in the email, discarded before
    #: ever reaching proposed_items.
    discarded: int
    #: Items whose stated document kind was not a real one.
    unclassified: int
    confirmed: bool
    confirmed_items: list[AskReadingItemOut] | None
    confirmed_by: str
    confirmed_at: datetime | None


class ConfirmAskReadingItem(Model):
    what: str
    quote: str = ""
    document_kind: str | None = None


class ConfirmAskReadingBody(Model):
    items: list[ConfirmAskReadingItem] = []
    confirmed_by: str = "Auditor"


# ------------------------------------------------------ the taxpayer's reply
class RecordReplyBody(Model):
    """What the taxpayer wrote back, as the auditor pastes it in.

    Kept verbatim. Any files that came with it are attached the way any other
    evidence is - through the documents tab, where they are classified and
    read - because a file on the case is a file on the case however it arrived,
    and routing it through here would give it a second, weaker path in.
    """

    subject: str = ""
    body: str
    #: Who it came from, in the auditor's words. Free text: a reply arrives from
    #: a person, an agent or an accounting firm, and the platform has no
    #: register of who may answer for a taxpayer.
    sender: str = ""
    #: When it arrived. Defaults to now, and is the auditor's to correct.
    received_at: datetime | None = None


class ReplyReadingItemOut(Model):
    """One thing a model read the taxpayer's reply as saying about one ask."""

    #: The ask this points at - ``AskedOut.key``.
    ask: str
    #: The words of that ask, for a screen that has only this object.
    ask_label: str
    stance: str
    stance_label: str
    #: The words from the reply, verified against it before storage.
    quote: str
    #: Whether the case has moved past this line since it was read. A promise to
    #: send a document that is now on the case is the one this catches, and it
    #: is not a claim the model misread: the reply said what it said, and then
    #: the file arrived.
    #:
    #: Derived here rather than asked of the model. Whether a file is on the
    #: case is a fact the case holds, and a reading proposed against Tuesday's
    #: state is not re-read every time something arrives.
    overtaken: bool = False
    #: Why, in the words the screen shows. Empty where nothing overtook it.
    overtaken_reason: str = ""


class ReplyReadingOut(Model):
    """A model's reading of one reply, and where it stands with the auditor.

    Same gate as the outbound reading, and the same rule: ``confirmed_items``
    is null until an auditor confirms, and is what the completeness comparison
    reads from that point on - never the proposal, however long it has stood.
    """

    correspondence_id: uuid.UUID
    subject: str
    #: Who it came from, as recorded.
    sender: str
    received_at: datetime | None
    read: bool
    #: Why it could not be read, when it was not.
    reason: str
    proposed_items: list[ReplyReadingItemOut]
    #: Things it raised that answer no ask. See ReplyNoteOut.
    proposed_notes: list[ReplyNoteOut]
    #: Quotes the model returned that are not in the reply, discarded before
    #: ever reaching proposed_items.
    discarded: int
    #: Items naming an ask that was never put to this taxpayer.
    unmatched: int
    confirmed: bool
    confirmed_items: list[ReplyReadingItemOut] | None
    confirmed_notes: list[ReplyNoteOut] | None
    confirmed_by: str
    confirmed_at: datetime | None


class ConfirmReplyReadingItem(Model):
    ask: str
    stance: str = "ADDRESSED"
    quote: str = ""


class ConfirmReplyReadingNote(Model):
    note: str
    quote: str = ""


class ConfirmReplyReadingBody(Model):
    items: list[ConfirmReplyReadingItem] = []
    notes: list[ConfirmReplyReadingNote] = []
    confirmed_by: str = "Auditor"


class DraftRequestBody(BaseModel):
    """Draft a letter for one already-created taxpayer request."""

    request_id: uuid.UUID
    due_at: date | None = None
    auditor_note: str = ""


# ----------------------------------------- the decision at the end of the standard
class ProvisionOut(Model):
    """One provision, as the corpus returned it. Never composed here."""

    topic: str
    reference: str
    title: str
    text: str
    citation_id: str


class CostOut(Model):
    """What the information not provided cost the audit.

    Facts about the file, in checks rather than adjectives. "They did not
    answer" is not something an auditor can weigh; "nine checks could not run,
    and all nine needed only the purchase register" is.
    """

    checks_total: int
    checks_not_run: int
    waiting_on: list[dict]
    #: True where nothing has been measured at all. Distinct from a round that
    #: ran and found nothing blocked, which a zero would otherwise look like.
    unmeasured: bool
    #: The effect in one paragraph, as a limitation of the audit rather than a
    #: failing of the taxpayer. Seeded for the auditor to edit.
    statement: str


class DecisionProspectOut(Model):
    """Everything the day-60 screen shows, and nothing it decides."""

    request_id: uuid.UUID
    request_number: str
    days_elapsed: int
    items_asked: int
    items_received: int
    outstanding: list[str]
    reminders: list[tuple[int, str]]
    cost: CostOut
    provisions: list[ProvisionOut]
    #: Why no provision is shown, where none is. A screen that simply omitted
    #: the section would read as "there is no such obligation".
    provisions_note: str
    already_decided: bool


class RecordDeterminationBody(BaseModel):
    """The position the auditor took at the end of the standard.

    Nothing here has a default. A pre-selected treatment or penalty position is
    the system making the decision quietly, and this is the one decision on a
    case that has to be a person's.

    There is no amount field, and there will not be one. Whether a penalty
    arises is a characterisation; what it comes to follows a published
    classification and a decision this platform is no part of.
    """

    #: Why it is reasonable to conclude now. Required, and never seeded: an
    #: assessment has to state the basis on which it was calculated, and a
    #: basis the platform wrote is not the auditor's.
    basis: str = Field(min_length=1)
    #: The narrative, seeded from the coverage figures and then edited. Empty
    #: falls back to the derived sentence rather than to nothing.
    effect: str = ""
    treatment: NonResponseTreatment
    treatment_note: str = ""
    penalty_position: PenaltyPosition
    #: Required only where a penalty is referred. Which limb applies, if any,
    #: is the auditor's characterisation and the system proposes none.
    penalty_limb: PenaltyLimb | None = None
    penalty_note: str = ""
    #: Citation ids the auditor ticked. Anything not actually retrieved is
    #: dropped rather than stored: a reference in a report is a thing somebody
    #: will look up.
    citation_ids: list[str] = Field(default_factory=list)


class DeterminationOut(Model):
    """What was recorded, read back."""

    id: uuid.UUID
    request_id: uuid.UUID
    days_elapsed: int
    outstanding: list[str]
    reminders: list[dict]
    coverage: dict
    effect: str
    basis: str
    treatment: NonResponseTreatment
    treatment_label: str
    treatment_note: str
    penalty_position: PenaltyPosition
    penalty_position_label: str
    penalty_limb: PenaltyLimb | None
    penalty_limb_label: str
    penalty_note: str
    citations: list[dict]
    decided_by: str
    decided_at: datetime


class DraftReminderBody(BaseModel):
    """Draft the reminder that is next due on one request.

    No reminder number. Which rung is next is a fact the record already holds,
    and a caller choosing it could ask for a second reminder before a first -
    which is a letter the taxpayer can dispute on its face.

    No item list either, for the reason the follow-up gives: what is
    outstanding is measured, not chosen.
    """

    #: Defaults to the next rung's own date, so the letter and the standard
    #: agree without anybody retyping either.
    due_at: date | None = None
    auditor_note: str = ""
    #: Where an executive rung's letter goes. Required for those rungs and
    #: ignored on the rest: the taxpayer's own address is on the case, and a
    #: finance officer's is not a fact this platform holds about a company.
    recipient: str = ""


class GrantExtensionBody(BaseModel):
    """Agree a later date with the taxpayer, and move every rung to match."""

    until: date
    #: Required. "Extended" with no account of it is not an audit trail, and
    #: the question anybody asks afterwards is who agreed to this and why.
    reason: str = Field(min_length=1)


class DeferFlagBody(BaseModel):
    """Stop the flag interrupting. It does not resolve anything."""

    until: date
    reason: str = Field(min_length=1)


class RecordContactBody(BaseModel):
    """A contact that happened outside the platform - a call, a visit."""

    occurred_on: date
    #: How, with whom, and what was agreed.
    note: str = Field(min_length=1)
    #: Applied as an extension where one was agreed. Where none was, the clock
    #: is untouched: a call that settled no date has bought no time.
    new_date: date | None = None


class DraftFollowUpBody(BaseModel):
    """Draft a chase letter from what the completeness comparison found open.

    No item list. What is outstanding is a measured fact about the case, and a
    caller choosing which of it to chase would let a letter be composed from the
    platform's authority over a list somebody typed.
    """

    due_at: date | None = None
    auditor_note: str = ""


class DraftFindingsBody(BaseModel):
    """Draft the findings letter from the finalized outcome."""

    due_at: date | None = None
    auditor_note: str = ""
    #: Confirmed findings to include. Empty means every confirmed finding.
    finding_ids: list[uuid.UUID] = []


class NoticeRequestOut(Model):
    """One request a notice would rest on, and what went out chasing it."""

    request_number: str
    sent_on: date | None
    items_asked: int
    items_outstanding: int
    #: The rung's name and the day it was sent. Named rather than counted:
    #: "five letters" and "two reminders, an escalation and two letters to
    #: officers of the company" are the same number and not the same record.
    letters: list[tuple[str, date]] = []
    decided: bool = False


class NoticeBasisOut(Model):
    """That a decision on one request's silence was recorded, and when."""

    request_number: str
    decided_on: date | None
    decided_by: str = ""


class PublicNoticeProspectOut(Model):
    """What a notice on this case could rest on, before one is composed.

    Returned whether or not it may be composed. An auditor told only "not yet"
    learns nothing about how far the case has got, and the list of what went
    out is what tells them which request to take a decision on.
    """

    available: bool
    #: Why not, where it may not. Empty where it may.
    reason: str = ""
    requests: list[NoticeRequestOut] = []
    basis: list[NoticeBasisOut] = []
    #: Requests with no decision recorded. Shown, never a veto.
    undecided: list[str] = []
    already_drafted: int = 0
    already_published: int = 0


class DraftPublicNoticeBody(BaseModel):
    """Compose the notice about the taxpayer that somebody else publishes.

    One field, and it is required. The platform assembles the record - what was
    asked, what went out, what is outstanding, that a decision was recorded -
    and does not write the sentence saying what the taxpayer is said to have
    failed to do. That is a judgement about a named company in public, so it is
    the auditor's, and it is reproduced in the notice without a word changed.
    """

    allegation: str = Field(min_length=1)


class CorrespondenceUpdate(BaseModel):
    subject: str | None = None
    body: str | None = None
    due_at: date | None = None
    status: CorrespondenceStatus | None = None
    approved_by: str | None = None
    #: Recorded correspondence only: who it went to and when. Correcting either
    #: is an edit to the record of what was sent, not to a draft of it.
    recipient: str | None = None
    sent_at: datetime | None = None


# ---------------------------------------------------- investigation outcome
class OutcomeCounters(Model):
    open_flags: int
    resolved_flags: int
    findings: int
    outstanding_evidence: int
    potential_vat_impact: Decimal | None
    confirmed_vat_impact: Decimal | None
    investigation_rounds: int


class ReconciliationSummaryRow(Model):
    kind: ReconciliationKind
    label: str
    declared: Decimal | None
    reconstructed: Decimal | None
    unexplained: Decimal | None
    #: True only where the comparison concluded and found nothing open. A
    #: comparison that was never drawn is not one that reconciles, and the
    #: report used to print "reconciles" over every one of those: its residual
    #: was None, None read as nothing, and nothing was within tolerance.
    reconciles: bool
    #: Defaulted, because outcomes finalized before these were stored carry
    #: neither, and the snapshot is read back as it was written.
    status: ReconciliationStatus = ReconciliationStatus.NOT_RUN
    #: Why it did not conclude, where it did not. Printed on the report in
    #: place of a verdict the comparison never reached.
    blocked_by: str = ""


class FinalizeWarning(Model):
    """A reason to pause before finalizing. Never a hard block on its own."""

    code: str
    message: str
    count: int


class FinalizeBlocker(Model):
    """A reason finalizing is refused, rather than merely questioned.

    An open Critical refuses while the investigation has concluded nothing.
    There is no acknowledge-and-continue past that: a version frozen over a
    screen nobody has read is an auditor's name against no conclusion. The ways
    past it are all decisions about the audit rather than a checkbox at the
    end - confirm the finding the investigation reached, or deal with the
    exception itself by correcting the error and marking it resolved, or accept
    it with a reason recorded against the auditor accepting it.

    Once a finding is confirmed the Criticals still standing are the auditor's
    to weigh, and they move to the warnings rather than staying here. They are
    not dropped: finalizing puts them back to the auditor by name, and the
    version records each one as carried open.
    """

    code: str
    message: str
    count: int
    #: What to open to clear it.
    rule_ids: list[str] = []


class OutcomeView(Model):
    status: OutcomeStatus
    status_label: str
    version: int
    round_number: int | None
    materiality: dict
    counters: OutcomeCounters
    #: What was reviewed: datasets, rounds and evidence received.
    investigation_performed: list[str]
    reconciliation_summary: list[ReconciliationSummaryRow]
    #: Material issues, split by where the investigation left them.
    issues: list[AssessmentIssue]
    resolved_issues: list[AssessmentIssue]
    unresolved_issues: list[AssessmentIssue]
    findings: list[FindingOut]
    #: The same issues under §8's vocabulary, which says who put each one
    #: where. Resolved/unresolved cannot: they report that an issue is settled
    #: without saying whether the evidence settled it or a person did.
    outcomes: list[ReassessmentOut] = []
    regulatory_summary: list[str]
    evidence_reviewed: list[str]
    warnings: list[FinalizeWarning]
    #: Hard stops, as distinct from warnings. Non-empty means can_finalize is
    #: false and no acknowledgement gets past it.
    blockers: list[FinalizeBlocker] = []
    can_finalize: bool
    finalized_by: str
    finalized_at: datetime | None
    #: Earlier finalized versions, newest first. Never overwritten.
    history: list[dict]


class FinalizeBody(BaseModel):
    """Explicit confirmation. Warnings are shown first, then acknowledged."""

    finalized_by: str = "Auditor"
    #: Must be true when warnings are outstanding.
    acknowledge_warnings: bool = False
    note: str = ""


class ReopenBody(BaseModel):
    reason: str
    reopened_by: str = "Auditor"


# ------------------------------------------------------------- audit report
class ReportBlock(Model):
    key: str
    label: str
    value: str
    source: str
    #: Where the value would have come from, as against ``source``, which is
    #: the block's state. Carried to the screen so it can say which field on
    #: this template holds a thing - the templates are the client's to replace,
    #: and a screen keyed on a block key would be reading one document's
    #: spelling. Defaulted for reports drafted before it was recorded.
    field_source: str = ""
    #: Set when the template asks for something the case does not hold.
    guidance: str = ""


class ReportSection(Model):
    key: str
    title: str
    guidance: str
    blocks: list[ReportBlock]


class TemplateOut(Model):
    key: str
    name: str
    source_filename: str
    is_default: bool
    section_count: int


class ReportOut(Model):
    id: uuid.UUID
    outcome_id: uuid.UUID
    outcome_version: int
    template_key: str
    template_name: str
    status: ReportStatus
    version: int
    sections: list[ReportSection]
    #: Finding id -> flag, rules, transactions, evidence, regulation.
    traceability: dict
    fields_needing_input: int
    #: The penalty as the auditor set it before this version was generated.
    #: Carried on the report rather than looked up, so a file holding two drafts
    #: says what each of them stated.
    penalty_position: PenaltyPosition
    penalty_amount: Decimal | None
    penalty_reason: str
    approved_by: str
    approved_at: datetime | None
    created_at: datetime
    updated_at: datetime


class ReportDraftBody(BaseModel):
    """What generating the report needs, and every field of it is optional.

    Recorded at generation rather than stored on the case beforehand: the
    penalty is the last thing an auditor settles, and a field sitting empty on a
    case for six weeks is a field somebody fills in to make a screen stop
    asking. Which is also why none of it is required to draft - demanding it in
    front of the report produces exactly the answer that makes the demand go
    away. An empty body is a draft with "to be determined" on its face.

    The amount is the auditor's. This platform computes none, proposes none and
    holds no schedule to check one against - what it does is keep what it was
    told, and label it as theirs in the report.
    """

    template_key: str | None = None
    penalty_position: PenaltyPosition = PenaltyPosition.TO_BE_DETERMINED
    #: Meaningful only under REFERRED. Given under any other position it is
    #: stored and withheld from the document, never refused - see
    #: ``report.check_penalty``.
    penalty_amount: Decimal | None = None
    #: Wanted with an amount. A figure with nothing behind it reads as the
    #: platform's, and the platform worked nothing out.
    penalty_reason: str = ""


class ReportUpdate(BaseModel):
    """One edited block, or a status change."""

    section_key: str | None = None
    block_key: str | None = None
    value: str | None = None
    status: ReportStatus | None = None
    approved_by: str | None = None
    #: Marks the field as not applicable rather than writing a value into it.
    not_applicable: bool | None = None
    #: Required with the above. §13 allows the state "only with a valid basis",
    #: and a field cleared without a reason reads like one nobody filled in.
    basis: str | None = None


# ------------------------------------------------- the investigative agent
class AgentPrediction(Model):
    """A test the investigator proposed, and whether it actually ran."""

    prediction: str = ""
    probe: dict | None = None
    ran: bool = False
    result: dict | None = None


class AgentFindingOut(Model):
    """What the investigator concluded, with everything it rests on.

    Every field an auditor needs in order to disagree with it: what it started
    from, what was tested, what argues the other way, and what is missing.
    """

    id: uuid.UUID
    round_number: int
    title: str
    statement: str
    cluster: str = ""
    #: References to the measured values this started from, never figures.
    anomaly_refs: list[str] = []
    hypothesis: str = ""
    predictions: list[AgentPrediction] = []
    supporting: list[str] = []
    contradicting: list[str] = []
    alternative_explanation: str = ""
    #: Derived from the run's tool calls, not stated by the model.
    evidence_grade: str
    grade_reason: str = ""
    #: DocumentKinds, so this can populate a request rather than sit in prose.
    missing_evidence: list[str] = []
    regulatory_basis: str | None = None
    recommended_action: str = ""
    #: False when no adversarial pass ran, so nothing looks tested that was not.
    challenged: bool = False
    dismissed: bool = False
    dismissed_by: str = ""
    created_at: datetime


class AgentRunOut(Model):
    id: uuid.UUID
    round_number: int
    status: str
    model: str = ""
    adapter: str = ""
    prompt_versions: dict = {}
    anomalies_considered: int = 0
    clusters: int = 0
    hypotheses: int = 0
    tool_calls: list = []
    guard_report: dict = {}
    #: True when no model answered and the offline stand-in did.
    stand_in: bool = False
    error: str | None = None
    started_at: datetime
    finished_at: datetime | None = None
    findings: list[AgentFindingOut] = []


class InvestigatorView(Model):
    """The investigation panel: the latest run, and what it produced."""

    run: AgentRunOut | None = None
    #: Anomalies in this round that no run has examined - the honest denominator
    #: beside any finding count.
    anomalies_open: int = 0
    #: Says plainly why nothing can run, when nothing can.
    unavailable_reason: str | None = None


class AgentFindingUpdate(BaseModel):
    """Setting an agent finding aside. The auditor's call, always."""

    dismissed: bool = True
    dismissed_by: str = "Auditor"


class RunInvestigationBody(BaseModel):
    """Which round to investigate. Defaults to the latest."""

    round_number: int | None = None
    actor: str = "Auditor"


# ---------------------------------------------------- case-aware conversation
class ChatMessageOut(Model):
    """One turn, with what the answer was built from."""

    id: uuid.UUID
    role: str
    body: str
    round_number: int | None = None
    #: References into the case, so an answer can be opened rather than trusted.
    citations: list[str] = []
    tool_calls: list = []
    #: True when the platform declined because the case does not hold it.
    unanswered: bool = False
    actor: str = "Auditor"
    created_at: datetime


class ChatView(Model):
    messages: list[ChatMessageOut] = []
    #: Questions worth asking of this case specifically, given its state.
    suggestions: list[str] = []


class AskBody(BaseModel):
    question: str
    round_number: int | None = None
    actor: str = "Auditor"


# ------------------------------------------------------------- investigation
class AssessmentOut(Model):
    """One specialist's answer, as the panel shows it.

    Shown per specialist rather than merged, for the same reason it is stored
    that way: once the challenger's objection and the investigator's claim are
    one paragraph, a reader cannot tell whether the alternative was genuinely
    considered or written in order to be dismissed.
    """

    id: uuid.UUID
    specialist: SpecialistRole
    content: dict = {}
    accepted: bool = True
    disposition: str = ""
    model_role: str = ""
    adapter: str = ""
    model: str = ""
    prompt_version: str = ""
    created_at: datetime


class EvidenceObservationOut(Model):
    """Something read in a document's own text, with the words it came from."""

    id: uuid.UUID
    locator: str = ""
    reading: str
    quote: str = ""
    verified: bool = False
    bearing: str = "NEUTRAL"
    created_at: datetime


class HypothesisMove(Model):
    """One entry in a hypothesis's history, including the refused ones.

    ``applied`` is the field worth having. A move the gate refused is part of
    how the investigation was conducted - a model that repeatedly proposes
    conclusions it has not earned should be visible, not merely blocked.
    """

    at: str = ""
    actor: str = ""
    from_state: str = ""
    to_state: str = ""
    applied: bool = False
    reason: str = ""


class InvestigatedEvidenceOut(Model):
    """One thing the investigator cites, and what it says that look showed."""

    look: str
    shows: str = ""


class InvestigatedLookOut(Model):
    """A look the investigator asked for, as it asked for it."""

    ref: str
    tool: str
    arguments: dict[str, Any] = {}
    why: str = ""


class InvestigatedOut(Model):
    """What the investigator found, as it reported it, for a question it opened.

    Structured rather than flattened into the signal's detail strings, because
    the three things that make it arguable - what it rests on, what else would
    explain it and what would tell them apart - are each lists, and a list
    turned into one sentence is a list nobody can check item by item.
    """

    title: str = ""
    nature: str = ""
    nature_label: str = ""
    statement: str = ""
    evidence: list[InvestigatedEvidenceOut] = []
    alternatives: list[str] = []
    would_settle_it: str = ""
    documents: list[str] = []
    at_stake: str | None = None
    at_stake_from: str = ""
    looks: list[InvestigatedLookOut] = []


class ProposedAskOut(Model):
    """Something the investigator proposes asking the taxpayer for.

    A priority and a reason, and no confidence: both are things an auditor can
    argue with. Nothing is sent - the auditor adds it to the request, or not.
    """

    ask: str
    kind: str = "INFORMATION"
    document: str | None = None
    why: str = ""
    priority: str = "MEDIUM"


class FramingEvidenceOut(Model):
    """What one look, or the brief, shows behind a framing fact."""

    look: str
    shows: str


class FramingFactOut(Model):
    """A fact that frames the case, with what shows it - never an explanation."""

    fact: str
    evidence: list[FramingEvidenceOut] = []
    #: The question it leads to, by the title the investigator gave it.
    raises: str = ""


class ProposedRelationshipOut(Model):
    """A relationship the investigator proposed, as filed for the auditor."""

    title: str
    question: str = ""
    why: str = ""
    #: The comparison, read back from the parsed spec.
    measures: str = ""
    key: str = ""
    #: PROPOSED, ACCEPTED or DISMISSED - where it stands now it is filed.
    state: str = ""
    #: False where the case already measured the same two sides.
    new: bool = True


class InvestigatorReportOut(Model):
    """What the investigator reported on the latest round it ran."""

    round_number: int
    status: str
    summary: str = ""
    context: list[FramingFactOut] = []
    relationships: list[ProposedRelationshipOut] = []
    requests: list[ProposedAskOut] = []
    hypotheses: int = 0
    looks: int = 0
    #: Why no report came back, where none did.
    declined: str = ""
    stand_in: bool = False
    withheld: int = 0
    withheld_because: str = ""
    model: str = ""
    finished_at: datetime | None = None


class HypothesisOut(Model):
    """One question the investigation is working, and everything done to it."""

    id: uuid.UUID
    origin: SignalOrigin
    signal_key: str = ""
    signal_statement: str = ""
    signal_refs: list[str] = []
    #: What the signal carried, as whatever raised it recorded it. Open because
    #: a rule, a provision and a description sweep record different things.
    detail: dict[str, str] = {}
    #: What the investigator found, where it opened this question.
    investigated: InvestigatedOut | None = None
    flag_id: uuid.UUID | None = None
    opened_round: int = 0

    statement: str = ""
    prediction: str = ""
    state: HypothesisState
    state_reason: str = ""

    evidence_grade: EvidenceGrade | None = None
    grade_reason: str = ""
    would_settle_it: list[str] = []
    amount_at_stake: Decimal | None = None
    priority: Priority | None = None
    priority_reason: str = ""

    #: True where the question stands on arithmetic alone. What the panel uses
    #: to say which questions survive a deployment with no model configured.
    measured: bool = True
    history: list[HypothesisMove] = []
    assessments: list[AssessmentOut] = []
    observations: list[EvidenceObservationOut] = []

    created_by: str = "System"
    created_at: datetime
    settled_at: datetime | None = None
    settled_by: str = ""


class InvestigationView(Model):
    """The Investigation section: every open question, worst first."""

    hypotheses: list[HypothesisOut] = []
    #: Counts by state, so the panel can say what was asked and what was settled
    #: without the reader totalling a list.
    counts: dict[str, int] = {}
    #: Signals arithmetic raised that no question has been opened for yet.
    signals_open: int = 0
    #: How many the materiality threshold held back, and what the threshold
    #: was. Stated rather than dropped: a list shortened in silence cannot be
    #: told apart from a file that had less to say, and the auditor who set the
    #: threshold is the one entitled to decide whether it was set too high.
    signals_immaterial: int = 0
    materiality_threshold: str = ""
    #: Says plainly why nothing can run, when nothing can.
    unavailable_reason: str | None = None
    #: What the last pass could not do. Empty when it did everything.
    note: str = ""
    #: Whether the reading that happens beyond the deterministic checks has
    #: completed on this case. An empty list otherwise means either "nothing has
    #: looked yet" or "it looked and found nothing", and those are opposite.
    read_beyond_the_checks: bool = False
    #: What the investigator reported when it last read the case as a whole.
    investigator: InvestigatorReportOut | None = None


class RaiseHypothesisBody(BaseModel):
    """The auditor opening a question themselves.

    Needs no rule behind it. An audit reaches things the rulebook does not look
    for, and a platform with nowhere to put that pushes the auditor to force it
    into the nearest check that half fits.
    """

    statement: str
    would_settle_it: list[DocumentKind] = []
    actor: str = "Auditor"


class HypothesisDecisionBody(BaseModel):
    """The auditor settling a question. The only route to CONFIRMED."""

    state: HypothesisState
    reason: str
    actor: str = "Auditor"


class RunInvestigationPass(BaseModel):
    round_number: int | None = None
    actor: str = "Auditor"


# ------------------------------------------- one page, six groups (option B)
#
# The consolidated findings page. A parallel presentation of what the five
# analysis sections already show, added beside them rather than replacing any
# of them: the shapes below read from the same services, and nothing on this
# page can disagree with the section it came from without the section being
# wrong first.
class RowsOut(Model):
    """The transactions an item is about, named rather than counted."""

    kind: Literal["ROWS"] = "ROWS"
    columns: list[str] = []
    rows: list[list[str]] = []
    #: How many there are in all, so a truncated table says so.
    total: int = 0


class CornerOut(Model):
    label: str
    figure: Decimal | None = None
    source: str = ""


class EdgeOut(Model):
    left: str
    right: str
    difference: Decimal | None = None
    explained: Decimal = Decimal(0)
    within: bool = False
    note: str = ""


class ComparisonOut(Model):
    """A reconciliation, drawn rather than described."""

    kind: Literal["COMPARISON"] = "COMPARISON"
    corners: list[CornerOut] = []
    edges: list[EdgeOut] = []
    measures: str = ""
    means: str = ""
    explains: list[str] = []


class CoverageOut(Model):
    """What the checks could reach, and the checks the gap cost."""

    kind: Literal["COVERAGE"] = "COVERAGE"
    reached: Decimal | None = None
    lines: list[tuple[str, str]] = []
    cost: list[tuple[str, str]] = []


class ReadingDetailOut(Model):
    """What was read, keyed by wording, and what settling it would feed."""

    kind: Literal["READING"] = "READING"
    asking: str = ""
    population: str = ""
    feeds: str = ""
    document: str = ""
    article: str = ""
    instrument: str = ""
    awaiting: int = 0
    settled: int = 0
    #: The vocabulary of answers, not the population. Which wordings are
    #: still outstanding is a drill-down of its own.
    answers: list[ReadingAnswer] = []
    unavailable_reason: str = ""


class EnquiryLegOut(Model):
    """One thing for an enquiry, against it, or left open.

    Named for the enquiry rather than called ``LegOut``, which is already the
    leg of a reconciliation triangle further up this file. Two different things
    under one name in one module is a shadowing bug that type checks.
    """

    stance: str
    text: str


class EnquiryOut(Model):
    kind: Literal["ENQUIRY"] = "ENQUIRY"
    statement: str = ""
    prediction: str = ""
    legs: list[EnquiryLegOut] = []
    state: str = ""
    state_reason: str = ""


class LimitationOut(Model):
    """A property of the export, and what it costs the checks."""

    kind: Literal["LIMITATION"] = "LIMITATION"
    statement: str = ""
    consequence: str = ""
    document: str = ""
    covers: int = 0
    suppresses: bool = False
    qualifies: list[str] = []


#: Discriminated on ``kind`` so the panel switches on one field rather than
#: sniffing which keys are present.
FindingDetailOut = Annotated[
    RowsOut | ComparisonOut | CoverageOut | ReadingDetailOut | EnquiryOut | LimitationOut,
    Field(discriminator="kind"),
]


class GradeOut(Model):
    """A severity and the three measurements that produced it.

    ``severity`` is null where the item is not graded at all, which is not the
    same as LOW and must never be drawn as one.
    """

    severity: Severity | None = None
    band: str
    certainty: str
    share: Decimal | None = None
    tax_at_risk: Decimal | None = None
    coverage: Decimal | None = None
    capped: bool = False
    #: What the check rested on that nobody settled. Set and graded, which is
    #: the difference from ``ungraded_because``: the finding stands, and the
    #: certainty it stands at is *indicated* rather than *established*.
    rested_on: list[str] = []
    #: True where that basis held the certainty below the one the rule family
    #: carries, so the screen can say the grade was held back rather than
    #: leaving the auditor to compare the grid themselves.
    held_back: bool = False
    ungraded_because: str = ""
    #: One line per input, for the "why this is High" block.
    because: list[str] = []


class AdviceOut(Model):
    """The one action recommended, and the sentence that produced it.

    Advice only. Every button stays live whatever this says, and it carries no
    confidence - what an auditor can argue with is the reason.
    """

    action: RecommendedAction
    because: str
    document: str = ""


class FindingItemOut(Model):
    """One thing on the page, whichever engine noticed it."""

    key: str
    source: str
    kind: str
    state: str
    title: str
    subtitle: str = ""
    reference: str = ""
    grade: GradeOut
    advice: AdviceOut | None = None
    #: What the item puts in question, whatever that figure measures.
    at_stake: Decimal | None = None
    #: What `at_stake` is: "tax", "base", "movement", or empty where whatever
    #: produced the figure did not say. Only a tax figure is read as a share of
    #: net VAT, and the screen labels the others by what they are.
    measures: str = ""
    settles_it: list[str] = []
    #: What the check behind this read that nobody had settled. Carried on the
    #: item as well as on the grade, because the panel states it as a fact about
    #: the finding and the grade block states it as a reason for the severity.
    rested_on: list[str] = []
    documents: list[str] = []
    #: The middle block of the panel, discriminated on its own ``kind``.
    #:
    #: Named ``shows`` and not ``detail`` on purpose. The web client keeps a
    #: list of keys whose values are opaque data dictionaries and must not have
    #: their inner keys camelised - ``metrics``, ``summary``, ``detail`` - and a
    #: field called ``detail`` would arrive with ``unavailable_reason`` and
    #: ``state_reason`` still in snake case while every other key on the item
    #: had been converted. Nothing would throw; the panel would just render
    #: blanks.
    shows: FindingDetailOut | None = None


class FindingGroupOut(Model):
    source: str
    label: str
    blurb: str
    items: list[FindingItemOut] = []
    tax_at_risk: Decimal = Decimal(0)


class FindingsPageOut(Model):
    """Everything the round produced, in six groups and one shape."""

    round_number: int | None = None
    #: The denominator every exposure share is read against. Null where no VAT
    #: return has been attached, and then nothing on the page is banded.
    net_vat: Decimal | None = None
    groups: list[FindingGroupOut] = []
    tax_at_risk: Decimal = Decimal(0)
    counts: dict[str, int] = {}


# ------------------------------------------------- the Findings register
class RegisterPartOut(Model):
    """One output under a register item, with the buttons it can take."""

    kind: str
    key: str
    source: str
    source_label: str
    title: str
    summary: str = ""
    reference: str = ""
    severity: Severity | None = None
    amount: Decimal | None = None
    #: Tax, where the figure is tax. A base and a tax are never added.
    vat: Decimal | None = None
    state: str = ""
    bucket: str
    decided: bool = False
    below: bool = False
    #: Re-measured on this view rather than read from the last round.
    live: bool = False
    #: Made of other comparisons' figures; never added to a total.
    derived: bool = False
    note: str = ""
    ids: dict[str, str] = {}
    actions: list[str] = []
    workbench: str = ""


class RegisterItemOut(Model):
    """One cause, and everything that found it, lead first."""

    key: str
    kind: str
    bucket: str
    bucket_label: str
    #: Why it is in that bucket, in a sentence.
    why: str
    below: bool = False
    sources: list[str]
    source_labels: list[str]
    title: str
    summary: str = ""
    reference: str = ""
    severity: Severity | None = None
    amount: Decimal | None = None
    vat: Decimal | None = None
    live: bool = False
    derived: bool = False
    #: The return's own position (a refund claimed), shown but never added up.
    position: bool = False
    actions: list[str] = []
    workbench: str = ""
    parts: list[RegisterPartOut] = []


class RegisterEntryOut(Model):
    output: str
    ref: str
    placed: str
    item: str = ""
    reason: str = ""


class RegisterOut(Model):
    """Everything the case raised, one item per cause, and where every output went."""

    round_number: int | None = None
    net_vat: Decimal | None = None
    #: The materiality threshold the below group is split at.
    threshold: Decimal
    items: list[RegisterItemOut] = []
    #: Differences and measurements under the threshold, each its own item.
    below: list[RegisterItemOut] = []
    #: Limits of the file: never graded, never about the taxpayer.
    limits: list[RegisterPartOut] = []
    #: Positions taken on requests nobody answered, for the whole case.
    determinations: list[dict] = []
    counts: dict[str, int] = {}
    totals: dict[str, Decimal] = {}
    #: How many outputs went where - the register's account of itself.
    accounted: dict[str, int] = {}
    ledger: list[RegisterEntryOut] = []
    bucket_labels: dict[str, str] = {}
    source_labels: dict[str, str] = {}


class RegisterDecisionBody(BaseModel):
    """One decision on one part of a register item, with the auditor's reason."""

    part_key: str
    #: CONFIRM, NOT_A_FINDING or REOPEN.
    action: str
    reason: str = ""


class RegisterDecisionOut(Model):
    recorded: str


# ------------------------------------------ readings, grouped into populations
class GroupMemberOut(Model):
    """One transaction under a group, with everything its trace needs.

    Every field the brief asks to be traceable about a row: what it is in the
    file, what the reading said about it, and what the auditor did with it. A
    screen that showed the classification without the source row would be a
    conclusion nobody could check against the document it came from.
    """

    row_id: uuid.UUID | None = None
    #: Which table it came from, so an override names it unambiguously.
    source_kind: str = ""
    reference: str = ""
    occurred_on: date | None = None
    counterparty: str = ""
    description: str = ""
    amount: Decimal = Decimal(0)
    tax: Decimal = Decimal(0)
    #: The wording whose reading placed it here. Empty where the grouping is not
    #: by wording - the counterparty question groups by the party.
    wording_key: str = ""
    #: Why the reading put it here, in the reader's words.
    reason: str = ""
    #: What the auditor decided about this transaction, where they worked the
    #: group row by row. Empty on a row nobody has answered, which is not the
    #: same as one answered "could not determine" - the first is work not
    #: started and the second is work finished that needs the taxpayer.
    verdict: str = ""
    #: The auditor's answer about this row, which is not the reading's answer
    #: about the words. Excluding a row takes it out of the decision and out of
    #: the figures; it does not claim the description means something else.
    excluded_by_auditor: bool = False
    exclusion_reason: str = ""
    moved_from: str = ""
    #: The chart of accounts only: the role the account sits under - the one an
    #: auditor confirmed, or else the one its reading names - and whether an
    #: auditor has confirmed it. Empty on every other question, where a row is a
    #: transaction and has no role.
    role: str = ""
    role_confirmed: bool = False
    #: What the reading behind this row answered - ENGAGES, NOT_ENGAGED,
    #: EXCLUDED or UNCLEAR - and empty where nothing has read it.
    label: str = ""
    #: Whether an auditor has agreed that reading. Per row, so a group with a
    #: row taken out is settled once the rows still in it are - the group's own
    #: count includes the row the auditor removed.
    settled: bool = False


class RoleChoiceOut(Model):
    """One role an account can be given, and the group that files it under.

    The group is said beside the role because choosing one is how an account
    moves between groups: an auditor picking a role should see where the
    account will land before it lands there.
    """

    value: str
    label: str
    describes: str = ""
    group: str
    group_label: str


class ReadingGroupOut(Model):
    """One population under one question, and what the auditor may do with it."""

    key: str
    label: str
    #: ENGAGED, RESCUED, ORDINARY or UNSETTLED. What the auditor is looking at,
    #: as distinct from which provision it is.
    kind: str
    #: Whether a decision may be taken about this group at all. Derived from the
    #: kind rather than from the screen: there is nothing to confirm about a
    #: population the criteria never reached, and nothing to do about one nobody
    #: has read except read it.
    decidable: bool = False
    #: Whether this group can be approved in one action: every account under it
    #: confirmed at the role its own reading names.
    #:
    #: Separate from `decidable`, and not the same set. A decision is taken about
    #: a population a rule has something to allege about; an approval settles what
    #: a population *is* before any rule reads it. So the accounts no comparison
    #: reads are approvable and not decidable - they are classified, they have to
    #: be confirmed for the coverage figure to mean anything, and there is nothing
    #: to allege about them - while a group nobody could place is neither.
    approvable: bool = False
    #: What the provision says would take this group back out. Empty where the
    #: question states none, which is most groups.
    exception: str = ""
    #: The provision this group is, where it is one. Never inferred.
    citation: str = ""
    #: The group this one divides, where it divides one. Empty on a group that
    #: stands on its own. A child carries its parent's citation rather than one
    #: of its own: "gifts" is not a limb of Article 50, and the limb is what
    #: reaches the expenditure.
    parent: str = ""
    #: Identified, still selected, and taken out by the auditor. All three,
    #: because a decision over seventeen of eighteen has to say so.
    total: int = 0
    selected: int = 0
    excluded: int = 0
    #: What the auditor has decided across this population, by verdict. Only
    #: what somebody answered: a row nobody has reached is absent rather than
    #: counted, because the group already says how many it holds and a residual
    #: reached by subtraction cannot be mistaken for an answer.
    tally: dict[str, int] = {}
    #: Transactions carrying a verdict, however the auditor reached it.
    answered: int = 0
    #: Rows whose reading an auditor has agreed. Distinct from ``answered``,
    #: which counts the rows they worked one at a time: this says how much of
    #: the group is settled however it was settled, and it is what lets a group
    #: that has been confirmed stop drawing as one that is waiting.
    settled: int = 0
    #: The one answer every reading under the group gave, where they all gave
    #: the same one: what agreeing with the group would agree to. Empty where
    #: they differ or nothing has read them, and then there is nothing to agree
    #: with - only an answer of the auditor's own.
    proposed: str = ""
    #: How many distinct descriptions the population is made of - whether forty
    #: rows are forty arguments or one reading applied forty times.
    wordings: int = 0
    #: What the **selected** rows come to. Never the population's total: the
    #: figure beside a heading is what the decision would be about.
    amount: Decimal = Decimal(0)
    tax: Decimal = Decimal(0)
    members: list[GroupMemberOut] = []
    #: What was decided, where anything was. Absent means undecided, which is
    #: not the same as disregarded.
    decision: str = ""
    decision_note: str = ""
    decided_by: str = ""
    decided_at: str = ""
    #: The request this raised, and its state in the central evidence plan. Read
    #: from the recommendation and never copied, so there is one approval state.
    recommendation_id: str = ""
    request_status: str = ""
    #: A request the auditor deleted from the plan while the decision stands.
    request_withdrawn: bool = False
    #: Rows that have arrived in, or gone from, the group since the decision was
    #: taken. Shown rather than absorbed: a finding confirmed over seventeen is
    #: not a finding over nineteen.
    arrived_since: int = 0
    gone_since: int = 0


class ReadingGroupsOut(Model):
    """Every group of one question, with what the rule permits over them."""

    rule: str = ""
    question: str = ""
    asking: str = ""
    #: What the rule's own action is, so a screen cannot offer a finding where
    #: the provision raises an observation.
    decisions: list[str] = []
    groups: list[ReadingGroupOut] = []
    #: Why there is nothing, where there is nothing. A question whose population
    #: is not on the case says so rather than drawing an empty page.
    available: bool = True
    reason: str = ""
    #: The chart of accounts only: every role an account can be given, in the
    #: order of the groups they file it under. What a row's picker offers.
    roles: list[RoleChoiceOut] = []


class GroupAnswerBody(Model):
    """One answer for every description under a group."""

    #: AGREE, to agree the readings as they stand; or ENGAGES, NOT_ENGAGED or
    #: UNCLEAR, the auditor's own answer for each of them.
    answer: str
    #: Why, where the answer is the auditor's own. Kept on each reading it
    #: writes, as the per-description answer keeps it.
    reason: str = ""


class GroupAnsweredOut(Model):
    """What answering one group did, description by description.

    Counted apart, because they are different acts: a reading agreed as the
    reader proposed it, and one the auditor answered differently, are both
    settled and only the second is a disagreement with the reader.
    """

    group: str
    #: Readings agreed as they stood.
    agreed: int = 0
    #: Descriptions given the auditor's own answer.
    answered: int = 0
    #: Descriptions nothing has read, where the answer was to agree: there was
    #: no reading to agree with, and nothing was written for them.
    unread: int = 0


class GroupApprovedOut(Model):
    """What approving one group of accounts actually did.

    Four counts rather than one, because they answer four different questions and
    a single "confirmed: 14" answers none of them. An auditor who approves twenty
    accounts and is told fourteen has to be able to tell whether six repeated a
    naming already settled, six could not be placed, or six were ones they took
    out themselves.
    """

    group: str
    #: Accounts whose role this confirmed.
    confirmed: int = 0
    #: Readings this agreed. Fewer than the accounts wherever a naming repeats,
    #: which is the point of reading per wording rather than per row.
    agreed: int = 0
    #: Accounts in the group with no role to confirm. They stay unclassified
    #: rather than inheriting the group's heading.
    unplaced: int = 0
    #: Rows the auditor took out of this decision. Their answer about a row, so it
    #: is honoured and counted rather than folded into the total.
    withheld: int = 0


class GroupDecisionBody(Model):
    """What the auditor decided about one group."""

    decision: str
    note: str = ""
    #: What the taxpayer is asked for, where the decision is to ask. Omitted
    #: lets the question choose what settles it.
    document_kind: DocumentKind | None = None


class RowOverrideBody(Model):
    """The auditor taking one row out of a decision, or moving it.

    The reason is required on the API as it is in the database. "Excluded" with
    no account of it is not an audit trail, and the row would come back in a
    report with nothing to say for itself.
    """

    action: Literal["EXCLUDE", "MOVE", "DECIDE"] = "EXCLUDE"
    #: Required on an exclusion and a move, optional on a decision - the verdict
    #: is itself the account of a decision, and making an auditor type one for
    #: each of twelve rows would buy nothing and cost the review.
    reason: str = ""
    #: Which group it was moved to, on a move. Must be a group the question
    #: currently produces.
    to_group: str = ""
    #: What the auditor decided about this transaction, on a decision.
    verdict: Literal["CONFIRMED", "NOT_A_FINDING", "ASK_TAXPAYER", "UNDETERMINED"] | None = None


class ActivitySliceOut(Model):
    """One group of a register, and what it comes to."""

    label: str
    wordings: int = 0
    lines: int = 0
    amount: Decimal = Decimal(0)
    tax: Decimal = Decimal(0)
    #: Python's, from the rows. The model is never shown an amount.
    share: float = 0.0
    #: Whether this is a group the reading named, or one of the two residues.
    placed: bool = True


class ActivityProfileOut(Model):
    """One register, grouped by what its descriptions say."""

    side: str
    slices: list[ActivitySliceOut] = []
    lines: int = 0
    wordings: int = 0
    amount: Decimal = Decimal(0)
    available: bool = False
    reason: str = ""


class ActivityProfilesOut(Model):
    """Both registers side by side, and what that leaves to the auditor."""

    sales: ActivityProfileOut
    purchases: ActivityProfileOut
    #: Written in Python. A model-authored summary of two figures it did not
    #: compute would be prose about arithmetic it never saw.
    note: str = ""


class TaxpayerAliasBody(Model):
    """A trading name the auditor is establishing as the taxpayer's."""

    name: str
    note: str = ""


# ------------------------------------- which provision founds a check, and how
class CheckBasisOut(Model):
    """What founds one check, or the reason nothing does."""

    subject: str
    #: FOUNDS, UNRELATED, NOT_FOUND, NO_CORPUS or NO_MODEL. The last three are
    #: all "no basis" for different reasons, and an auditor does something
    #: different about each.
    verdict: str = ""
    established: bool = False
    #: The one line a screen prints: the articles, or "No regulatory basis
    #: established". Never blank.
    sentence: str = ""
    articles: list[str] = []
    #: What the cited provisions require, in their own terms.
    requirement: str = ""
    #: Why it founds the check, or why nothing does.
    reason: str = ""
    #: DECLARED (somebody wrote it down), RETRIEVED (found in the corpus and
    #: read against the check), AUDITOR (overruled), or NOT_ESTABLISHED.
    #: Where an article came from is what a reader needs in order to judge it.
    source: str = ""
    #: How well the corpus answered. Never how sure a model is that the
    #: taxpayer broke the rule - those are different things and the second is
    #: not established here at all.
    retrieval_confidence: str = ""
    confidence_basis: str = ""
    provisions: list[BasisProvisionOut] = []
    #: Identifiers a model produced that were never retrieved. Shown because a
    #: model reaching for one is worth seeing, not swallowing.
    rejected_citations: list[str] = []
    notes: list[str] = []
    model: str = ""
    prompt_version: str = ""
    instrument: str = ""
    overridden_by: str = ""
    overridden_at: str = ""
    #: What retrieval had said, where an auditor overruled it. Both stay, so a
    #: reader can see that somebody disagreed and with what.
    retrieved: dict = {}


class CheckOut(Model):
    """One check the platform runs, with what founds it."""

    code: str
    surface: str
    title: str
    #: What it tests, completing "whether ...".
    asks: str
    population: str = ""
    basis: CheckBasisOut


class ChecksView(Model):
    """Every check on a surface, and how many of them rest on anything."""

    checks: list[CheckOut] = []
    #: Counted rather than left to be scrolled for. A surface where nothing is
    #: established is a fact about the platform that should be visible without
    #: reading a hundred rows.
    established: int = 0
    total: int = 0


class BasisOverrideBody(Model):
    """The auditor's own answer about which provision founds a check."""

    articles: list[str]
    reason: str
