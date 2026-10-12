"""Enumerations for the investigation domain.

The three-way separation the whole platform rests on lives here: a rule
produces a :class:`RuleStatus`, a consolidated issue carries a
:class:`FlagStatus`, and only an :class:`AuditorDecision` of
``CONFIRM_FINDING`` creates a finding.
"""

from enum import StrEnum


class Severity(StrEnum):
    CRITICAL = "CRITICAL"
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"
    INFO = "INFO"


SEVERITY_ORDER: tuple[Severity, ...] = (
    Severity.CRITICAL,
    Severity.HIGH,
    Severity.MEDIUM,
    Severity.LOW,
    Severity.INFO,
)


class RuleStatus(StrEnum):
    PASSED = "PASSED"
    #: Passed, but only because the spec's tolerance absorbed a real difference.
    #: Not an exception - the spec says that much variance is acceptable - and
    #: not the same as agreeing exactly, which is what a bare PASSED claims. A
    #: register where every line is a halala out and one where every line is
    #: exact are different files, and reporting both as "passed" loses the only
    #: signal that would tell an auditor which they are reading.
    PASS_WITH_TOLERANCE = "PASS_WITH_TOLERANCE"
    WARNING = "WARNING"
    EXCEPTION = "EXCEPTION"
    #: Required input was absent. Never a pass, never a failure.
    NOT_RUN = "NOT_RUN"


#: Statuses that mean the rule ran and found nothing to report.
CLEAN_STATUSES: tuple[RuleStatus, ...] = (RuleStatus.PASSED, RuleStatus.PASS_WITH_TOLERANCE)

#: Statuses that mean the rule ran, whatever it concluded.
RAN_STATUSES: tuple[RuleStatus, ...] = (
    RuleStatus.PASSED,
    RuleStatus.PASS_WITH_TOLERANCE,
    RuleStatus.WARNING,
    RuleStatus.EXCEPTION,
)


class RoleSource(StrEnum):
    """Where an account's proposed role came from.

    Carried because the four are not equally strong evidence and an auditor
    reviewing a hundred accounts needs to know which is which. A role the file
    itself stated is the taxpayer's own assertion; one remembered from an
    earlier case is an auditor's own past decision; one a model proposed is a
    reading. None of them is relied on until it is confirmed, and after that the
    source says what was confirmed rather than guessed at.

    The readings of a file's wordings say the same thing with it, and so far
    only two of its values: a model read the wording first, or the auditor did
    because no model reading existed.
    """

    #: The trial balance carried an account type column and this is what it said.
    FILE = "FILE"
    #: Confirmed against this account on an earlier case for the same taxpayer.
    REMEMBERED = "REMEMBERED"
    #: Read from the account's code and name by a model.
    MODEL = "MODEL"
    #: Chosen or corrected by the auditor on this case.
    AUDITOR = "AUDITOR"
    #: Nothing proposed one. Not a failure - an account nobody could place.
    NONE = "NONE"


class RuleCategory(StrEnum):
    VAT_RETURN = "VAT_RETURN"
    SALES = "SALES"
    PURCHASE = "PURCHASE"
    RECONCILIATION = "RECONCILIATION"
    ANALYTICAL = "ANALYTICAL"
    #: A statutory limit or filing obligation, tested against whatever document
    #: happens to evidence it. Kept apart from the document categories because
    #: those name the thing being audited, and here the document is the evidence
    #: rather than the subject: the correction limit reads the VAT return, which
    #: is the authority's own record and not in doubt, to ask whether the
    #: taxpayer should have filed an amended one.
    COMPLIANCE = "COMPLIANCE"
    EVIDENCE = "EVIDENCE"
    #: Whether the population behaves the way genuine trading behaves, as
    #: distinct from whether each line is arithmetically correct.
    PATTERN = "PATTERN"
    #: Goods brought into the country: what customs assessed them at, and the
    #: tax paid at the border. Its own category rather than more purchase work,
    #: because the document is a declaration and not an invoice - it has no
    #: supplier invoice number, its value is assessed rather than charged, and
    #: reading its results under "Purchase Register" would put verdicts about
    #: one population under the heading of another.
    IMPORTS = "IMPORTS"
    #: Goods that left the country. The same document read the other way, and
    #: kept apart for the same reason: what an export register answers is
    #: whether a zero-rated sale actually left, which is not a question about
    #: the sales register it was invoiced on.
    EXPORTS = "EXPORTS"
    #: The money as the bank recorded it. Its own category because a statement
    #: is the one document on a case that the taxpayer did not write, and the
    #: questions asked of it are about the file's own integrity - does it walk,
    #: is a line on it twice - before any of them is about trading.
    BANK = "BANK"
    #: The accounts as the taxpayer's own books state them. Kept apart from the
    #: registers because a trial balance is a summary rather than a population:
    #: a register line is a transaction, and a trial balance line is a year of
    #: them added up, so a finding about one does not read as a finding about
    #: the other.
    LEDGER = "LEDGER"
    #: The purchases the taxpayer filed as exempt, as a population of their
    #: own. Not more purchase work: the questions asked of a listing differ - a
    #: check about tax the supplier charged has nothing to read on it and
    #: declines by name - and its results counted under the purchase register
    #: would put verdicts about one file under another's heading, against
    #: another file's count of lines.
    EXEMPT_PURCHASES = "EXEMPT_PURCHASES"
    #: The purchases whose tax the taxpayer accounts for themselves. Apart from
    #: the register for the same reasons, and from the exempt listing because
    #: what is owed on it is not nil.
    REVERSE_CHARGE_PURCHASES = "REVERSE_CHARGE_PURCHASES"


class DatasetKind(StrEnum):
    """What a parsed dataset represents. Drives which rules can run."""

    VAT_RETURN = "VAT_RETURN"
    SALES_REGISTER = "SALES_REGISTER"
    PURCHASE_REGISTER = "PURCHASE_REGISTER"
    TRIAL_BALANCE = "TRIAL_BALANCE"
    GENERAL_LEDGER = "GENERAL_LEDGER"
    BANK_STATEMENT = "BANK_STATEMENT"
    POS_REPORT = "POS_REPORT"
    CUSTOMS_IMPORT = "CUSTOMS_IMPORT"
    CUSTOMS_EXPORT = "CUSTOMS_EXPORT"
    #: The taxpayer's own import and export listings. Register-shaped, and kept
    #: as populations of their own rather than folded into the two registers:
    #: an export listing added to the sales register would count every export
    #: twice against the return, and a check reading the merged total would
    #: report a difference the taxpayer never made.
    TAXPAYER_IMPORTS = "TAXPAYER_IMPORTS"
    TAXPAYER_EXPORTS = "TAXPAYER_EXPORTS"
    #: The purchases the taxpayer treated as exempt, listed on their own. Also
    #: register-shaped, and separate for the same reason the two above are: a
    #: population carrying no recoverable tax merged into the purchase register
    #: is a share of an input-tax total nobody can single out again, and the
    #: exempt box on the return would have nothing to be put against.
    EXEMPT_PURCHASES = "EXEMPT_PURCHASES"
    #: And the purchases whose tax the taxpayer accounted for themselves, which
    #: is the same shape again and a different box: this one states tax, and
    #: the tax is on no line of the listing because no supplier charged it.
    REVERSE_CHARGE_PURCHASES = "REVERSE_CHARGE_PURCHASES"
    SALES_INVOICE = "SALES_INVOICE"
    PURCHASE_INVOICE = "PURCHASE_INVOICE"


#: Datasets read as a register: a row per invoice line, bound to the register
#: schema, presented as a RegisterView. Six rather than two, and named once so
#: the parser, the views and the probe engine cannot disagree about it - a list
#: restated in three places is a file parsed into rows no view ever presents.
REGISTER_DATASETS: tuple[DatasetKind, ...] = (
    DatasetKind.SALES_REGISTER,
    DatasetKind.PURCHASE_REGISTER,
    DatasetKind.TAXPAYER_IMPORTS,
    DatasetKind.TAXPAYER_EXPORTS,
    DatasetKind.EXEMPT_PURCHASES,
    DatasetKind.REVERSE_CHARGE_PURCHASES,
)


class ParseStatus(StrEnum):
    PARSED = "PARSED"
    NEEDS_MAPPING = "NEEDS_MAPPING"
    FAILED = "FAILED"


class RoundStatus(StrEnum):
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    #: Kept and visible, but marked as run against an input later withdrawn.
    SUPERSEDED = "SUPERSEDED"


class RoundTrigger(StrEnum):
    INITIAL = "INITIAL"
    ENHANCED = "ENHANCED"
    RERUN = "RERUN"
    #: The planning stage: run before the case holds anything a check can test
    #: line by line, and not one of the two rounds. See ``stages``.
    PLANNING = "PLANNING"


class FlagStatus(StrEnum):
    OPEN = "OPEN"
    EVIDENCE_REQUIRED = "EVIDENCE_REQUIRED"
    UNDER_REVIEW = "UNDER_REVIEW"
    POTENTIAL_FINDING = "POTENTIAL_FINDING"
    RESOLVED = "RESOLVED"
    NOT_APPLICABLE = "NOT_APPLICABLE"


OPEN_FLAG_STATUSES: tuple[FlagStatus, ...] = (
    FlagStatus.OPEN,
    FlagStatus.EVIDENCE_REQUIRED,
    FlagStatus.UNDER_REVIEW,
    FlagStatus.POTENTIAL_FINDING,
)


class IssueOutcome(StrEnum):
    """Where an issue stands, and who is allowed to put it there.

    The three the engine may reach are statements about evidence: enough of it
    to put an adverse conclusion to somebody, enough to drop the hypothesis, or
    not enough to do either. The two below them are statements about a decision,
    and a decision is a person's - the engine can propose a finding all day and
    it is not a finding until an auditor says it is.

    Keeping them in one vocabulary rather than two is the point. A screen that
    shows "resolved" and "unresolved" cannot say whether the resolution was the
    evidence answering the question or somebody deciding it had.
    """

    #: Evidence appears sufficient for an adverse conclusion. Awaiting a person.
    PROPOSED_FINDING = "PROPOSED_FINDING"
    #: The original hypothesis was resolved or refuted. Not a finding.
    CLEARED_ISSUE = "CLEARED_ISSUE"
    #: Evidence incomplete, invalid or insufficient. Neither of the above.
    OUTSTANDING_ISSUE = "OUTSTANDING_ISSUE"
    #: Auditor only. The final finding, eligible for the report.
    CONFIRMED_FINDING = "CONFIRMED_FINDING"
    #: Auditor only. They read the proposal and rejected it.
    NO_FINDING = "NO_FINDING"


#: The outcomes an auditor alone may reach. Named once, here, so the rule is
#: enforceable rather than a convention somebody remembers to follow.
AUDITOR_ONLY_OUTCOMES: frozenset[IssueOutcome] = frozenset(
    {IssueOutcome.CONFIRMED_FINDING, IssueOutcome.NO_FINDING}
)


class FindingOrigin(StrEnum):
    """Which route a finding took to get onto the file.

    Both are the auditor's - nothing here is written by the engine - but they
    are not the same claim. One says a check fired, the auditor read it and
    confirmed it; the other says the auditor saw something the checks do not
    look for and wrote it down themselves. A reader of the report is entitled
    to know which, because only the first has a rule, a population and a
    measured figure standing behind it, and presenting the second as though it
    did would overstate the evidence.
    """

    #: Confirmed from a flag the engine raised. Carries a flag and a decision.
    SYSTEM_CONFIRMED = "SYSTEM_CONFIRMED"
    #: Written by the auditor against no flag. Carries neither.
    AUDITOR_ADDED = "AUDITOR_ADDED"
    #: Confirmed from a hypothesis the investigation worked. Carries the
    #: hypothesis, and through it the signal it started from and every test
    #: that was run against it - which a flag alone does not, because the
    #: investigation reaches things no rule looks for. Kept apart from
    #: SYSTEM_CONFIRMED because the evidence behind them differs in kind: one
    #: is a rule firing on a population, the other is an explanation that
    #: survived being tested and challenged.
    INVESTIGATION_CONFIRMED = "INVESTIGATION_CONFIRMED"


class FindingStatus(StrEnum):
    """How settled a finding is.

    A system-confirmed finding is confirmed by construction: it exists because
    somebody confirmed it. An auditor-added one need not be - an auditor
    noticing something mid-audit is often recording a question rather than a
    conclusion, and forcing it to be a conclusion would either lose the note or
    inflate the assessment. So the status is carried, and only CONFIRMED
    reaches the report and the proposed assessment.
    """

    POTENTIAL_ISSUE = "POTENTIAL_ISSUE"
    CONFIRMED = "CONFIRMED"
    REQUIRES_FURTHER_INVESTIGATION = "REQUIRES_FURTHER_INVESTIGATION"


FINDING_STATUS_LABELS = {
    FindingStatus.POTENTIAL_ISSUE: "Potential issue",
    FindingStatus.CONFIRMED: "Confirmed",
    FindingStatus.REQUIRES_FURTHER_INVESTIGATION: "Requires further investigation",
}


class RecommendedOutcome(StrEnum):
    """What the engine would do with an issue, put to the auditor as advice.

    Deliberately a different vocabulary from IssueOutcome. A recommendation
    that shared its words with a decision would be read as one.
    """

    PROPOSE_FINDING = "PROPOSE_FINDING"
    CLEAR_ISSUE = "CLEAR_ISSUE"
    MORE_EVIDENCE_REQUIRED = "MORE_EVIDENCE_REQUIRED"


class RecommendedAction(StrEnum):
    """Which of the auditor's four actions the engine would take, and advice only.

    A narrower vocabulary than :class:`RecommendedOutcome`, which says where an
    issue *stands*. This says what to *do* about it, which is what an auditor is
    actually deciding when they look at the panel - and the two differ in the
    place that matters: "more evidence required" is not an action until somebody
    says whether the evidence is a file or an explanation, and those are two
    different letters to write.

    Derived in Python from what the round recorded. Never a model's, and never
    carrying a confidence: what an auditor can argue with is the action and the
    reason given for it, and a number attached to either is fake precision.
    """

    CONFIRM_FINDING = "CONFIRM_FINDING"
    NOT_A_FINDING = "NOT_A_FINDING"
    ASK_FOR_DOCUMENT = "ASK_FOR_DOCUMENT"
    ASK_FOR_INFORMATION = "ASK_FOR_INFORMATION"
    #: Already asked, and the answer has not come back. None of the four is
    #: recommended, because the thing to do about this issue has been done and
    #: recommending it again would have the auditor ask twice.
    AWAIT_REPLY = "AWAIT_REPLY"


class LifecycleTransition(StrEnum):
    """How a flag moved between one round and the next."""

    NEW = "NEW"
    UNCHANGED = "UNCHANGED"
    RESOLVED = "RESOLVED"
    PARTIALLY_RESOLVED = "PARTIALLY_RESOLVED"
    EVIDENCE_INSUFFICIENT = "EVIDENCE_INSUFFICIENT"
    POTENTIAL_FINDING = "POTENTIAL_FINDING"
    NOT_APPLICABLE = "NOT_APPLICABLE"


class EvidenceStatus(StrEnum):
    AVAILABLE = "AVAILABLE"
    ADDITIONAL_REQUIRED = "ADDITIONAL_REQUIRED"
    REQUESTED = "REQUESTED"
    RECEIVED = "RECEIVED"
    INSUFFICIENT = "INSUFFICIENT"


class Priority(StrEnum):
    CRITICAL = "CRITICAL"
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"


class RecommendationStatus(StrEnum):
    PROPOSED = "PROPOSED"
    APPROVED = "APPROVED"
    EDITED = "EDITED"
    REJECTED = "REJECTED"


class RecommendationOrigin(StrEnum):
    SYSTEM = "SYSTEM"
    AUDITOR = "AUDITOR"
    #: Proposed by the investigator after weighing the return, the taxpayer's
    #: activity and why the case was opened - evidence no dependency names.
    INVESTIGATION = "INVESTIGATION"


class RequestStatus(StrEnum):
    DRAFT = "DRAFT"
    APPROVED = "APPROVED"
    SENT = "SENT"
    PARTIALLY_RECEIVED = "PARTIALLY_RECEIVED"
    RECEIVED = "RECEIVED"
    CLOSED = "CLOSED"


class NonResponseTreatment(StrEnum):
    """What the auditor decided to do about a request nobody answered.

    Four positions, and no default anywhere that offers them. A pre-selected
    option is the system making the decision quietly, and this is the one
    decision on the case that has to be a person's.
    """

    #: Conclude the audit on what was actually provided.
    ASSESS_ON_AVAILABLE = "ASSESS_ON_AVAILABLE"
    #: What was provided supports no change to the declared position.
    NO_ADJUSTMENT = "NO_ADJUSTMENT"
    #: Hand it on for the further measures available where a taxable person
    #: does not cooperate by providing the information requested.
    REFER_ADDITIONAL_MEASURES = "REFER_ADDITIONAL_MEASURES"
    OTHER = "OTHER"


NON_RESPONSE_TREATMENT_LABELS: dict[NonResponseTreatment, str] = {
    NonResponseTreatment.ASSESS_ON_AVAILABLE: "Assess on the information available",
    NonResponseTreatment.NO_ADJUSTMENT: "Conclude with no adjustment",
    NonResponseTreatment.REFER_ADDITIONAL_MEASURES: "Refer for additional measures",
    NonResponseTreatment.OTHER: "Other",
}


class PenaltyPosition(StrEnum):
    """Whether a penalty is in play, as the auditor recorded it.

    ``TO_BE_DETERMINED`` is a real answer and not a missing one. An auditor who
    has not settled the point needs somewhere to say so; without it the only
    way to save the determination would be to assert one of the other two.
    """

    NOT_APPLICABLE = "NOT_APPLICABLE"
    TO_BE_DETERMINED = "TO_BE_DETERMINED"
    #: Referred for a penalty to be considered. Never "imposed": nothing here
    #: imposes anything, and no amount is computed anywhere in this platform.
    REFERRED = "REFERRED"


PENALTY_POSITION_LABELS: dict[PenaltyPosition, str] = {
    PenaltyPosition.NOT_APPLICABLE: "Not applicable",
    PenaltyPosition.TO_BE_DETERMINED: "To be determined",
    PenaltyPosition.REFERRED: "Referred for penalty",
}


class PenaltyLimb(StrEnum):
    """Which conduct the auditor characterised the non-response as.

    Descriptions of conduct, not citations. The provision behind each is
    retrieved from the corpus and shown beside it on the screen; where the
    retrieval returns nothing the limb keeps its description and carries no
    article number at all, because a number written into this file would be a
    citation nobody looked up - and the numbering is the Board's to change.

    Which limb applies, if any, is the auditor's characterisation. A silent
    non-response and an active obstruction are not obviously the same thing,
    and nothing here decides between them.
    """

    RECORDS_NOT_RETAINED = "RECORDS_NOT_RETAINED"
    OFFICIALS_OBSTRUCTED = "OFFICIALS_OBSTRUCTED"
    ANOTHER_PROVISION_BREACHED = "ANOTHER_PROVISION_BREACHED"


PENALTY_LIMB_LABELS: dict[PenaltyLimb, str] = {
    PenaltyLimb.RECORDS_NOT_RETAINED: ("Records not retained for the period prescribed in the Regulations"),
    PenaltyLimb.OFFICIALS_OBSTRUCTED: (
        "The Authority's employees prevented or obstructed in their official duties"
    ),
    PenaltyLimb.ANOTHER_PROVISION_BREACHED: (
        "Another provision of the Law or the Regulations breached, including the "
        "duty to cooperate with an examination and to provide the information requested"
    ),
}


class AskKind(StrEnum):
    """What one item on a request to the taxpayer is asking for.

    Two shapes of the same ask, deliberately kept on one request rather than in
    two flows. A taxpayer receiving two letters because the auditor pressed two
    different buttons is the thing the consolidation pass exists to prevent, and
    what settles an issue is often one of each - the bank statement *and* an
    explanation of what the Q3 transfer was for.

    They are separated here because what closes them is not the same. A document
    ask is closed by a file arriving and being read as the kind that was asked
    for; an information ask is closed by the taxpayer's own words, which arrive
    as prose and are read by the reply reader. An information item matched as
    though a file should have arrived against it would sit outstanding forever
    while its answer sat in the correspondence tab.
    """

    #: A file: a register, a statement, an invoice, a schedule.
    DOCUMENT = "DOCUMENT"
    #: A question, answered in the taxpayer's own words. Carries no document
    #: kind, which is why the column holding one had to become nullable.
    INFORMATION = "INFORMATION"


class RequestItemStatus(StrEnum):
    OUTSTANDING = "OUTSTANDING"
    RECEIVED = "RECEIVED"
    INSUFFICIENT = "INSUFFICIENT"
    WITHDRAWN = "WITHDRAWN"


class ResponseState(StrEnum):
    """Whether what was asked for arrived, and how much of it.

    A fact about the post rather than a judgement about the evidence, and the
    first of three axes that were previously one. PARTIAL is the state the
    single axis could not express at all: something came, it is genuinely
    responsive, and it does not reach everything the request named.
    """

    NOT_RECEIVED = "NOT_RECEIVED"
    RECEIVED = "RECEIVED"
    PARTIAL = "PARTIAL"
    #: Something arrived that cannot be placed against what was asked for.
    UNCLEAR = "UNCLEAR"


class ValidationState(StrEnum):
    """Whether what arrived is the thing that was asked for.

    Determinable from the file rather than from a person: it either parsed or
    it did not, and it either carries the kind of data the request named or it
    carries something else. Distinct from sufficiency, which no amount of
    reading the file can settle.
    """

    PENDING = "PENDING"
    VALID = "VALID"
    INVALID = "INVALID"


class AuditorDecision(StrEnum):
    """The only route to a finding.

    The system's assessment is advisory; a decision recorded here is what the
    audit stands on, and only CONFIRM_FINDING produces a finding.
    """

    CONFIRM_FINDING = "CONFIRM_FINDING"
    ACCEPT_EXPLANATION = "ACCEPT_EXPLANATION"
    #: The issue was answered by the investigation itself, not by an explanation.
    RESOLVE = "RESOLVE"
    #: The flag does not apply to this taxpayer or period.
    NOT_APPLICABLE = "NOT_APPLICABLE"
    KEEP_UNDER_REVIEW = "KEEP_UNDER_REVIEW"
    REQUEST_MORE_EVIDENCE = "REQUEST_MORE_EVIDENCE"
    CLOSE_WITHOUT_FINDING = "CLOSE_WITHOUT_FINDING"


#: Decisions that settle an issue for reporting purposes.
SETTLED_DECISIONS = frozenset(
    {
        AuditorDecision.CONFIRM_FINDING,
        AuditorDecision.ACCEPT_EXPLANATION,
        AuditorDecision.RESOLVE,
        AuditorDecision.NOT_APPLICABLE,
        AuditorDecision.CLOSE_WITHOUT_FINDING,
    }
)


class CorrespondenceType(StrEnum):
    """What one piece of correspondence on the case is.

    Five of them ask the taxpayer for something, and they are not the same ask.
    The opening request says what the audit needs to begin. A follow-up chases
    what that request asked for and did not get - the same items, named again.
    An additional request asks for something nobody had thought to ask for
    until the analysis ran, which is a different letter with a different reason
    behind it and a different thing to say if the taxpayer disputes it.

    The two escalations chase the same items as a follow-up and are not filed
    as one. They are what the sent list is scanned for: an auditor or a manager
    asking "how far has this gone" is asking whether anybody wrote to the chief
    executive, and a timeline showing five letters all headed "follow-up on
    information request" cannot answer that. The kinds separate what the tone
    and the recipient made different letters.

    They were one kind for a while, decided by whether any letter had gone out
    before. That answered "is this the first?" and nothing else, so a chase and
    a fresh ask arrived under the same heading, and the sent list could not say
    which of them the taxpayer had actually been sent.

    The findings communication is not a request at all: it reports a finalized
    outcome rather than asking for evidence, and the two are never merged.

    The last travels the other way. A taxpayer answers a request in prose as
    often as in files - "we do not hold separate bank statements for the branch",
    "the Q3 movement is the cancelled Aramco contract" - and until that reply is
    on the record the case file holds only half the exchange. It shares this
    table with the letters because the question an auditor asks is "what has
    passed between us", and an answer split across two tables is one they have
    to assemble themselves.
    """

    INFORMATION_REQUEST = "INFORMATION_REQUEST"
    FOLLOW_UP_REQUEST = "FOLLOW_UP_REQUEST"
    #: Documents the investigation turned out to need, which the opening request
    #: had no reason to ask for. Not a chase: nothing here was asked for before.
    ADDITIONAL_REQUEST = "ADDITIONAL_REQUEST"
    #: A chase that has stopped being gentle. It says what happens if nothing
    #: arrives and quotes the obligation to cooperate, which the reminders
    #: before it deliberately do not.
    ESCALATION = "ESCALATION"
    #: The same escalation addressed past the correspondence, to an officer of
    #: the company. A separate kind rather than a flag on the one above, because
    #: the question the sent list has to answer is who was written to - and a
    #: letter to the chief executive is the fact somebody scans that list for.
    EXECUTIVE_ESCALATION = "EXECUTIVE_ESCALATION"
    #: A notice about the taxpayer meant for publication rather than for them.
    #:
    #: It shares this table because the question the case file answers is what
    #: has gone out about this taxpayer, and an answer split across two tables
    #: is one an auditor has to assemble. What it does not share is a reader:
    #: it is drafted here, approved here, and marked sent when somebody has
    #: published it - which the platform does not do and does not claim to. A
    #: sent row says an auditor published it and is telling the case file so,
    #: exactly as it does for every letter this platform never posted either.
    PUBLIC_NOTICE = "PUBLIC_NOTICE"
    FINDINGS_COMMUNICATION = "FINDINGS_COMMUNICATION"
    #: What the taxpayer wrote back, pasted in by the auditor. Never sent by us.
    TAXPAYER_REPLY = "TAXPAYER_REPLY"

    @property
    def inbound(self) -> bool:
        """Whether this came from the taxpayer rather than going to them.

        Derived rather than stored. A direction column beside the kind could
        disagree with it, and there is no correspondence whose kind does not
        already settle which way it travelled.
        """
        return self is CorrespondenceType.TAXPAYER_REPLY


#: The letters that ask the taxpayer for something, and so the population every
#: completeness question is asked of. Defined once because it was written out
#: three times - in the comparison, in the review gate and in the composer - and
#: a fourth kind arriving is exactly when three copies drift apart.
REQUEST_KINDS: tuple[CorrespondenceType, ...] = (
    CorrespondenceType.INFORMATION_REQUEST,
    CorrespondenceType.FOLLOW_UP_REQUEST,
    CorrespondenceType.ADDITIONAL_REQUEST,
    CorrespondenceType.ESCALATION,
    CorrespondenceType.EXECUTIVE_ESCALATION,
)

#: The letters that chase what an earlier request asked for, as against the
#: ones that ask for something new. Every rung of the escalation ladder is one:
#: they restate the same outstanding items in a different tone, to a different
#: reader, and none of them opens a request of its own - attaching to the one
#: being chased is what stops a taxpayer chased at day 21 reading as one asked
#: that morning.
CHASING_KINDS: tuple[CorrespondenceType, ...] = (
    CorrespondenceType.FOLLOW_UP_REQUEST,
    CorrespondenceType.ESCALATION,
    CorrespondenceType.EXECUTIVE_ESCALATION,
)


class CorrespondenceStatus(StrEnum):
    """A draft is never sent by the platform; the auditor approves and sends."""

    DRAFT = "DRAFT"
    IN_REVIEW = "IN_REVIEW"
    APPROVED = "APPROVED"
    #: Already gone to the taxpayer, and recorded here afterwards. The platform
    #: still sends nothing: this says an auditor sent it and is telling the case
    #: file so, which is a different fact from a draft somebody approved.
    SENT = "SENT"
    SUPERSEDED = "SUPERSEDED"


class CorrespondenceOrigin(StrEnum):
    """Who wrote the letter on the record.

    A composed draft is the platform's wording, built from approved request
    items and open to the auditor's edits. A recorded one is the email the
    auditor actually sent, pasted in afterwards with whatever went out with it.
    The two are kept apart because they answer different questions - what we
    propose to say, and what the taxpayer was actually told - and because a
    record of something already sent must never be superseded by a new draft.
    """

    COMPOSED = "COMPOSED"
    RECORDED = "RECORDED"


class OutcomeStatus(StrEnum):
    IN_PROGRESS = "IN_PROGRESS"
    READY_FOR_FINALIZATION = "READY_FOR_FINALIZATION"
    FINALIZED = "FINALIZED"
    #: A finalized outcome is never edited; reopening creates the next version.
    SUPERSEDED = "SUPERSEDED"


class ReportStatus(StrEnum):
    DRAFT = "DRAFT"
    IN_REVIEW = "IN_REVIEW"
    APPROVED = "APPROVED"
    SUPERSEDED = "SUPERSEDED"


class FieldSource(StrEnum):
    """Where a populated report field came from - never guessed."""

    #: Taken from case or investigation data.
    POPULATED = "POPULATED"
    #: The template asks for it but the case does not hold it.
    NEEDS_AUDITOR_INPUT = "NEEDS_AUDITOR_INPUT"
    #: The auditor typed or corrected it.
    AUDITOR_EDITED = "AUDITOR_EDITED"
    #: Drafted from auditor-approved findings, and awaiting their review. Kept
    #: distinct from POPULATED so nothing generated is ever mistaken for
    #: something the case record supplied.
    DRAFTED = "DRAFTED"
    #: The auditor recorded that this field does not apply, and why. §13 allows
    #: it "only with a valid basis", so the basis is stored with it - a field
    #: marked not applicable without a reason cannot be told from one somebody
    #: skipped, and the report is signed either way.
    NOT_APPLICABLE = "NOT_APPLICABLE"


class FieldType(StrEnum):
    """What kind of value a report field will accept.

    §13 asks for type validation and gives the case that matters: a date field
    cannot receive a narrative sentence. The failure is quiet and serious -
    "shortly after the period end" written into a report date reads, on the
    signed document, exactly like a date somebody established.

    A value that will not read as its type is refused rather than coerced.
    Parsing a sentence into a date means choosing which date it meant, and that
    is the auditor's to decide.
    """

    TEXT = "TEXT"
    DATE = "DATE"
    #: Two dates. A period written as one date is a period nobody can bound.
    DATE_RANGE = "DATE_RANGE"
    MONEY = "MONEY"
    #: Free prose. The default, and the only type that accepts anything.
    NARRATIVE = "NARRATIVE"


class ReconciliationSide(StrEnum):
    """Which half of the return a reconciliation belongs to.

    Sales value and output VAT are not two reconciliations. They are one, at
    two levels: the consideration, and the tax on it. Shown apart, an auditor
    reads two unrelated differences; shown together, the pair says which of the
    two is wrong - a base that differs with a tax that does not is a
    classification question, and a tax that differs with a base that does not is
    a rate question. The same holds for purchases and input VAT.
    """

    #: The net position the return actually declares: output less input.
    OVERVIEW = "OVERVIEW"
    SALES = "SALES"
    PURCHASES = "PURCHASES"
    #: What the taxpayer's own books say, put beside what they declared. Its own
    #: heading because a trial balance is independent evidence rather than
    #: another view of the return - the interesting case is the two disagreeing.
    BOOKS = "BOOKS"
    #: Goods across the border, either direction. Kept apart from purchases and
    #: sales because a declaration is not an invoice: its value is assessed
    #: rather than charged, and reading an import difference under "purchases"
    #: files a verdict about one population under the heading of another.
    BORDER = "BORDER"
    #: Money as the bank recorded it. Apart from everything else because a bank
    #: total compared directly with declared sales is the single most common way
    #: to manufacture a finding out of nothing.
    CASH = "CASH"


class ReconciliationKind(StrEnum):
    """One reconciliation. The identity an auditor cites and a round stores.

    Five of these existed when the only comparison the platform drew was the
    return against the registers it should have been compiled from. The rest
    came from the reconciliation catalogue, which asks a wider question: not
    "does the return match its own working papers" but "do the independent
    pieces of evidence on this case tell a coherent story".
    """

    SALES = "SALES"
    PURCHASE = "PURCHASE"
    OUTPUT_VAT = "OUTPUT_VAT"
    INPUT_VAT = "INPUT_VAT"
    #: Output less input - the figure the taxpayer pays or reclaims.
    NET_VAT = "NET_VAT"

    # --- the books, once an auditor has said what the accounts are for
    BOOKS_REVENUE = "BOOKS_REVENUE"
    #: The books' own account of what they earned, against the return rather
    #: than against the register. Distinct from BOOKS_REVENUE, which asks
    #: whether the sales register carries everything the books recorded; this
    #: asks whether the return declares it. A register can be complete against
    #: the books and still not be what was filed, and a return can be filed
    #: from something other than the register.
    #:
    #: The books' side is the three populations together - revenue, money taken
    #: before the supply, and other income - because the tax point on an
    #: advance falls on the payment while the accounts hold it as a liability,
    #: and because income the books call "other" is not for that reason outside
    #: the scope of the tax.
    BOOKS_REVENUE_VS_RETURN = "BOOKS_REVENUE_VS_RETURN"
    BOOKS_OUTPUT_VAT = "BOOKS_OUTPUT_VAT"
    BOOKS_INPUT_VAT = "BOOKS_INPUT_VAT"
    BOOKS_NET_VAT = "BOOKS_NET_VAT"
    BOOKS_FIXED_ASSETS = "BOOKS_FIXED_ASSETS"
    BOOKS_INVENTORY = "BOOKS_INVENTORY"
    BOOKS_OTHER_INCOME = "BOOKS_OTHER_INCOME"
    #: What customers were billed, read off the receivables account rather than
    #: off any register. The one comparison here that needs the period's debits
    #: on their own: a receivable's net movement is billings less collections,
    #: and collections have nothing to do with what was declared.
    BOOKS_RECEIVABLES = "BOOKS_RECEIVABLES"
    #: Stock that left, against supplies declared. Distinct from BOOKS_INVENTORY,
    #: which asks whether purchases became cost of sales; this asks whether the
    #: goods that went out the door were sold to somebody the return knows about.
    BOOKS_INVENTORY_VS_SALES = "BOOKS_INVENTORY_VS_SALES"

    # --- goods across the border
    EXPORTS_VS_RETURN = "EXPORTS_VS_RETURN"
    EXPORTS_VS_SALES = "EXPORTS_VS_SALES"
    IMPORT_VAT_VS_RETURN = "IMPORT_VAT_VS_RETURN"
    IMPORTS_VS_PURCHASES = "IMPORTS_VS_PURCHASES"
    #: The two import regimes, each against the box that declares it.
    #:
    #: They are two comparisons and not one because the return holds two boxes
    #: and the tax moves differently through each: VAT collected at the border
    #: is paid and then reclaimed, VAT deferred is declared and reclaimed in
    #: the same return and never leaves the taxpayer's hands. A single
    #: comparison against both boxes together would net one regime's shortfall
    #: against the other's excess and report a case that ties.
    #:
    #: Which regime a declaration is under is read from whether the border
    #: collected tax on it, which is a figure in the file rather than a
    #: judgement about it.
    IMPORTS_PAID_VS_RETURN = "IMPORTS_PAID_VS_RETURN"
    IMPORTS_DEFERRED_VS_RETURN = "IMPORTS_DEFERRED_VS_RETURN"
    #: The whole import population against both import boxes together, for the
    #: files where the two above cannot be drawn.
    #:
    #: Splitting by regime needs the VAT each declaration carried, and a customs
    #: extract may state only the value assessed - the one in front of us names
    #: the declaration, the goods, the weights and the value, and no tax at all.
    #: The split then cannot be made, and both regime comparisons decline.
    #:
    #: What they decline to say is that goods crossed the border. A taxpayer
    #: declaring nothing under either box while the customs system holds a
    #: hundred declarations is the plainest finding on this side, and it needs
    #: no split: whichever regime those goods were under, the return declares
    #: nothing for either. So this is drawn only where the split is unavailable,
    #: and it nets the two boxes deliberately - the objection to netting is that
    #: one regime's shortfall hides the other's excess, and with no way to tell
    #: the regimes apart there are no two figures to hide anything.
    IMPORTS_VALUE_VS_RETURN = "IMPORTS_VALUE_VS_RETURN"

    # --- the taxpayer's own account of what crossed the border
    #
    # Their listing is not the customs file and not the register, and until
    # these it was compared with neither: the two slots were added to the pack,
    # parsed, and reached by nothing. So a case could hold the taxpayer's own
    # export listing and the platform's only answer about exports was about
    # customs declarations - a different document, filed by a different party.
    #
    # Against customs it asks whether their account of what left matches what
    # the border cleared. Against the register it asks whether what they say
    # they exported is in what they say they sold. Two questions, because a
    # listing agreeing with customs and disagreeing with the register is a
    # bookkeeping gap, and the reverse is a declaration gap.
    TAXPAYER_EXPORTS_VS_CUSTOMS = "TAXPAYER_EXPORTS_VS_CUSTOMS"
    TAXPAYER_EXPORTS_VS_SALES = "TAXPAYER_EXPORTS_VS_SALES"
    TAXPAYER_IMPORTS_VS_CUSTOMS = "TAXPAYER_IMPORTS_VS_CUSTOMS"
    TAXPAYER_IMPORTS_VS_PURCHASES = "TAXPAYER_IMPORTS_VS_PURCHASES"

    # --- the money
    BANK_RECEIPTS_VS_SALES = "BANK_RECEIPTS_VS_SALES"
    BANK_PAYMENTS_VS_PURCHASES = "BANK_PAYMENTS_VS_PURCHASES"
    #: Receipts against the return rather than against the register.
    #:
    #: Its own comparison because the two answer different questions. The
    #: register is the taxpayer's working paper and the return is what they
    #: filed, and money received that reaches neither is a different finding
    #: from money received that reaches the books and not the declaration.
    BANK_RECEIPTS_VS_RETURN = "BANK_RECEIPTS_VS_RETURN"

    # --- populations the registers themselves single out
    REVERSE_CHARGE_VS_RETURN = "REVERSE_CHARGE_VS_RETURN"
    RESTRICTED_INPUT_VS_RETURN = "RESTRICTED_INPUT_VS_RETURN"
    OUT_OF_PERIOD_PURCHASES = "OUT_OF_PERIOD_PURCHASES"
    CREDIT_NOTES_VS_SALES = "CREDIT_NOTES_VS_SALES"
    #: The exempt box against the listing the taxpayer filed behind it.
    #:
    #: It belongs with the three above rather than with the border block: no
    #: border is crossed, and the exempt box sits in the purchases section of
    #: the return. What makes it a comparison of its own is that the taxpayer
    #: has already done the classifying - the population is a document they
    #: sent, not a subset something here had to identify - so unlike its
    #: neighbours it needs no confirmed treatment before it can run.
    EXEMPT_PURCHASES_VS_RETURN = "EXEMPT_PURCHASES_VS_RETURN"
    #: The reverse-charge box against the listing filed behind it, which is not
    #: the comparison two above.
    #:
    #: That one reads the lines a purchase register marks as reverse charge and
    #: waits on something able to read a register's treatment words; this one
    #: reads a document whose whole content is that population, because the
    #: taxpayer filed it as one. Two questions, and a listing agreeing with the
    #: box while the register's marked lines do not is a bookkeeping gap rather
    #: than a declaration gap - which is the distinction the pair exists for.
    REVERSE_CHARGE_LISTING_VS_RETURN = "REVERSE_CHARGE_LISTING_VS_RETURN"
    #: Box 9 against everything that belongs in it: the services on the
    #: reverse-charge listing and the goods the import declarations deferred to
    #: the return. Each was compared with the box alone, and a box short of the
    #: goods matched the services exactly.
    REVERSE_CHARGE_BOX_VS_SOURCES = "REVERSE_CHARGE_BOX_VS_SOURCES"
    #: The tax box 9 declares against the tax its sources owe - the listing's
    #: base at the rate in force on each line's date, and the tax due on the
    #: deferred declarations. Nothing put a tax against the box before, because
    #: the listing states none: the supplier charges nothing.
    REVERSE_CHARGE_TAX_VS_RETURN = "REVERSE_CHARGE_TAX_VS_RETURN"
    #: Every purchase file the case holds against every other, for the same
    #: purchase on more than one. Each file was compared with its own box and
    #: with nothing else, so a purchase on two of them was supported twice and
    #: no comparison said so. Not a residual between two figures: what it
    #: measures is the value stated more than once, and it concludes as an
    #: overlap rather than as a difference.
    PURCHASE_POPULATION_OVERLAP = "PURCHASE_POPULATION_OVERLAP"


class ReconciliationStatus(StrEnum):
    """What a reconciliation concluded. Six, and the last two are not failures.

    The distinction that matters most is between a difference and an inability
    to compare. A screen that reports SAR 4m unexplained when the truth is that
    the two populations measure different things has not found anything; it has
    invented something, and an auditor who acts on it wastes a round.

    An overlap is a third thing, and neither of those. The files were put
    against each other and the comparison found something - the same purchase
    on two of them - so it is not an inability to compare; and nothing is short
    of anything, so it is not a difference. Reported as either it would be
    misread as the other.
    """

    #: The comparable populations agree within tolerance.
    MATCHED = "MATCHED"
    #: They differ, and evidence already on the case accounts for the whole of
    #: it - timing, credit notes, exports, an import that carries no VAT on its
    #: invoice line.
    EXPLAINED = "EXPLAINED"
    #: A residual survives every explanation the case can offer. This opens a
    #: question, never a finding: what it proves is that the story does not yet
    #: tie, and why is the investigation's to establish.
    UNEXPLAINED = "UNEXPLAINED"
    #: The same purchase is on more than one of the files that should each hold
    #: it alone. What it means is a question with four answers - present on two
    #: listings legitimately, classified twice, one file the detail of the
    #: other, or claimed twice - and finding it establishes none of them.
    OVERLAPPING = "OVERLAPPING"
    #: The two sides do not measure the same economic event, or cannot be
    #: aligned yet. Zero-rated sales against customs exports before the goods
    #: and the services have been separated is the standing example.
    NOT_COMPARABLE = "NOT_COMPARABLE"
    #: Evidence, a confirmed mapping or an analytical capability is missing.
    #: Says which, because the auditor's next action depends on it.
    NOT_RUN = "NOT_RUN"


class ReconciliationAvailability(StrEnum):
    """Whether this comparison can be drawn from the evidence this phase holds.

    The catalogue is deliberately wider than what runs. A reconciliation
    declared and never executed is an honest statement of what the platform
    would test given the document; one quietly absent from the catalogue is a
    coverage claim nobody can check.
    """

    #: Runs today on the documents an auditor can attach.
    READY = "READY"
    #: Runs today in part. The full bridge needs evidence not yet supported -
    #: a fixed asset register, an inventory ledger - and what runs now is the
    #: half of it the current documents can support.
    PARTIAL = "PARTIAL"
    #: Declared, not executed. Waiting on a document kind the platform does not
    #: read yet.
    FUTURE = "FUTURE"


#: Which side each reconciliation belongs under.
RECONCILIATION_SIDES: dict[ReconciliationKind, ReconciliationSide] = {
    ReconciliationKind.NET_VAT: ReconciliationSide.OVERVIEW,
    ReconciliationKind.SALES: ReconciliationSide.SALES,
    ReconciliationKind.OUTPUT_VAT: ReconciliationSide.SALES,
    ReconciliationKind.PURCHASE: ReconciliationSide.PURCHASES,
    ReconciliationKind.INPUT_VAT: ReconciliationSide.PURCHASES,
    ReconciliationKind.CREDIT_NOTES_VS_SALES: ReconciliationSide.SALES,
    ReconciliationKind.REVERSE_CHARGE_VS_RETURN: ReconciliationSide.PURCHASES,
    ReconciliationKind.RESTRICTED_INPUT_VS_RETURN: ReconciliationSide.PURCHASES,
    ReconciliationKind.OUT_OF_PERIOD_PURCHASES: ReconciliationSide.PURCHASES,
    ReconciliationKind.BOOKS_REVENUE: ReconciliationSide.BOOKS,
    ReconciliationKind.BOOKS_REVENUE_VS_RETURN: ReconciliationSide.BOOKS,
    ReconciliationKind.BOOKS_OUTPUT_VAT: ReconciliationSide.BOOKS,
    ReconciliationKind.BOOKS_INPUT_VAT: ReconciliationSide.BOOKS,
    ReconciliationKind.BOOKS_NET_VAT: ReconciliationSide.BOOKS,
    ReconciliationKind.BOOKS_FIXED_ASSETS: ReconciliationSide.BOOKS,
    ReconciliationKind.BOOKS_INVENTORY: ReconciliationSide.BOOKS,
    ReconciliationKind.BOOKS_INVENTORY_VS_SALES: ReconciliationSide.BOOKS,
    ReconciliationKind.BOOKS_OTHER_INCOME: ReconciliationSide.BOOKS,
    ReconciliationKind.BOOKS_RECEIVABLES: ReconciliationSide.BOOKS,
    ReconciliationKind.EXPORTS_VS_RETURN: ReconciliationSide.BORDER,
    ReconciliationKind.EXPORTS_VS_SALES: ReconciliationSide.BORDER,
    ReconciliationKind.IMPORT_VAT_VS_RETURN: ReconciliationSide.BORDER,
    ReconciliationKind.IMPORTS_VS_PURCHASES: ReconciliationSide.BORDER,
    ReconciliationKind.IMPORTS_PAID_VS_RETURN: ReconciliationSide.BORDER,
    ReconciliationKind.IMPORTS_DEFERRED_VS_RETURN: ReconciliationSide.BORDER,
    ReconciliationKind.IMPORTS_VALUE_VS_RETURN: ReconciliationSide.BORDER,
    ReconciliationKind.BANK_RECEIPTS_VS_SALES: ReconciliationSide.CASH,
    ReconciliationKind.BANK_RECEIPTS_VS_RETURN: ReconciliationSide.CASH,
    ReconciliationKind.BANK_PAYMENTS_VS_PURCHASES: ReconciliationSide.CASH,
    ReconciliationKind.TAXPAYER_EXPORTS_VS_CUSTOMS: ReconciliationSide.BORDER,
    ReconciliationKind.TAXPAYER_EXPORTS_VS_SALES: ReconciliationSide.BORDER,
    ReconciliationKind.TAXPAYER_IMPORTS_VS_CUSTOMS: ReconciliationSide.BORDER,
    ReconciliationKind.TAXPAYER_IMPORTS_VS_PURCHASES: ReconciliationSide.BORDER,
    ReconciliationKind.EXEMPT_PURCHASES_VS_RETURN: ReconciliationSide.PURCHASES,
    ReconciliationKind.REVERSE_CHARGE_LISTING_VS_RETURN: ReconciliationSide.PURCHASES,
    ReconciliationKind.REVERSE_CHARGE_BOX_VS_SOURCES: ReconciliationSide.PURCHASES,
    ReconciliationKind.REVERSE_CHARGE_TAX_VS_RETURN: ReconciliationSide.PURCHASES,
    ReconciliationKind.PURCHASE_POPULATION_OVERLAP: ReconciliationSide.PURCHASES,
}


class AccountSource(StrEnum):
    """How the platform came to believe an account is the taxpayer's.

    It matters because the whole weight of a transfer exclusion rests on it. A
    credit described as an internal transfer is excluded from rule 22 only
    because the account it came from is the taxpayer's own - and in an audit the
    taxpayer wrote that description. Where the belief rests on a statement the
    case holds, the exclusion is evidenced. Where it rests on somebody's word,
    it is still a reasonable thing to accept and the screen has to say which.
    """

    #: A bank statement attached to a case is for this account.
    STATEMENT = "STATEMENT"
    #: The auditor said so, with no statement for it on the case.
    AUDITOR = "AUDITOR"
    #: The taxpayer said so, in a reply the auditor confirmed.
    TAXPAYER = "TAXPAYER"


class ExplanationCategory(StrEnum):
    """Why part of a difference is explained. Never assigned automatically."""

    TIMING = "TIMING"
    ADJUSTMENT = "ADJUSTMENT"
    CREDIT_NOTE = "CREDIT_NOTE"
    CLASSIFICATION = "CLASSIFICATION"
    MISSING_TRANSACTION = "MISSING_TRANSACTION"
    DATA_QUALITY = "DATA_QUALITY"
    REVERSE_CHARGE = "REVERSE_CHARGE"
    UNRESOLVED = "UNRESOLVED"


class ProbeOrigin(StrEnum):
    """Who asked a probe's question. Never inferred, and never hidden."""

    CATALOGUE = "CATALOGUE"
    AUDITOR = "AUDITOR"
    MODEL_PROPOSED = "MODEL_PROPOSED"


class ProbeState(StrEnum):
    """Whether a probe runs on this case."""

    #: Proposed and not yet acted on. Nothing executes it.
    PROPOSED = "PROPOSED"
    ACCEPTED = "ACCEPTED"
    DISMISSED = "DISMISSED"


class ProbeOutcome(StrEnum):
    """How a probe's measure came out."""

    WITHIN = "WITHIN"
    FLAGGED = "FLAGGED"
    MEASURED = "MEASURED"
    NOT_RUN = "NOT_RUN"


class ClassifiedBy(StrEnum):
    SYSTEM_PROPOSED = "SYSTEM_PROPOSED"
    AUDITOR_CONFIRMED = "AUDITOR_CONFIRMED"


class Applicability(StrEnum):
    """How far a retrieved passage has been established to bear on an issue.

    Retrieval establishes relevance and never that a condition is met, so the
    ladder runs from "nobody has looked" upwards and the engine may only climb
    the first rung of it.

    NOT_ASSESSED is the one the platform spends most of its time in and had no
    word for. With no corpus bound there is nothing to retrieve, and an issue's
    regulatory position is not "insufficient evidence" - that would say the law
    was consulted and did not settle it. Nobody consulted anything.
    """

    #: No corpus was searched, or none is configured. The default and honest
    #: state, and distinct from having looked and found nothing.
    NOT_ASSESSED = "NOT_ASSESSED"
    #: Retrieved as relevant. Says nothing yet about whether it is satisfied.
    POTENTIALLY_APPLICABLE = "POTENTIALLY_APPLICABLE"
    #: The evidence in the case meets what the passage requires.
    SUPPORTED = "SUPPORTED"
    #: The evidence contradicts it. Retained beyond the specification's list
    #: because "the condition was tested and failed" and "the passage does not
    #: govern this at all" are different findings and collapsing them loses one.
    NOT_SUPPORTED = "NOT_SUPPORTED"
    #: Looked at, and the case does not carry enough to decide either way.
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"
    #: The passage does not govern this issue, this taxpayer or this period.
    NOT_APPLICABLE = "NOT_APPLICABLE"


class EventType(StrEnum):
    """What happened to the case, in the order it happened.

    The history is the answer to "how did this case reach that conclusion",
    asked by somebody who was not there - a reviewer, a tribunal, the auditor
    themselves eight months later. A step that leaves no line here did not
    happen as far as that question is concerned, so the test is not whether an
    action was interesting but whether its absence would make the sequence
    unreadable.

    That test failed for most of the auditor's own decisions for a while. The
    engine's work was recorded in detail - every flag, every round, every
    recommendation - and the judgements a person made about it were not. A case
    could show fifteen Criticals raised and nothing about the fourteen an
    auditor had accepted with a reason, which is the half a reviewer is
    actually there to check.
    """

    DOCUMENT_UPLOADED = "DOCUMENT_UPLOADED"
    #: A worksheet named as a document kind, or set aside. Its own type rather
    #: than another upload: nothing arrived, somebody decided what had.
    SHEET_ASSIGNED = "SHEET_ASSIGNED"
    #: A file taken off the case, with the rows it fed.
    DOCUMENT_REMOVED = "DOCUMENT_REMOVED"
    #: Which column of the file is which field. Every rule reads through it, so
    #: a verdict before it was confirmed and one after are different verdicts.
    MAPPING_CONFIRMED = "MAPPING_CONFIRMED"
    ROUND_STARTED = "ROUND_STARTED"
    ROUND_COMPLETED = "ROUND_COMPLETED"
    FLAG_RAISED = "FLAG_RAISED"
    FLAG_UPDATED = "FLAG_UPDATED"
    EVIDENCE_RECOMMENDED = "EVIDENCE_RECOMMENDED"
    REQUEST_CREATED = "REQUEST_CREATED"
    REQUEST_SENT = "REQUEST_SENT"
    EVIDENCE_RECEIVED = "EVIDENCE_RECEIVED"
    #: A reviewer judged whether what arrived answers what was asked.
    EVIDENCE_REVIEWED = "EVIDENCE_REVIEWED"
    REQUEST_CLOSED = "REQUEST_CLOSED"
    #: An item withdrawn, or the deadline moved. Not the request being sent or
    #: closed, which are the two ends of it.
    REQUEST_UPDATED = "REQUEST_UPDATED"
    DECISION_RECORDED = "DECISION_RECORDED"
    #: An auditor accepted a rule exception with a reason, or marked it
    #: resolved. This is what the sign-off gate counts, and it was the largest
    #: thing the history did not carry.
    EXCEPTION_DECIDED = "EXCEPTION_DECIDED"
    #: A question the investigation opened, settled by a person. Distinct from
    #: DECISION_RECORDED, which is a decision about a flag.
    HYPOTHESIS_DECIDED = "HYPOTHESIS_DECIDED"
    #: An auditor confirmed what a model read - out of a sent email, out of the
    #: taxpayer's reply, or off the invoices as a business profile. Nothing a
    #: model reads counts until this happens, so the confirmation is the step,
    #: not the reading.
    READING_CONFIRMED = "READING_CONFIRMED"
    RECOMMENDATION_EDITED = "RECOMMENDATION_EDITED"
    CORRESPONDENCE_DRAFTED = "CORRESPONDENCE_DRAFTED"
    #: An auditor recorded correspondence they had already sent.
    CORRESPONDENCE_RECORDED = "CORRESPONDENCE_RECORDED"
    CORRESPONDENCE_UPDATED = "CORRESPONDENCE_UPDATED"
    CORRESPONDENCE_APPROVED = "CORRESPONDENCE_APPROVED"
    FINDING_EDITED = "FINDING_EDITED"
    OUTCOME_FINALIZED = "OUTCOME_FINALIZED"
    OUTCOME_REOPENED = "OUTCOME_REOPENED"
    REPORT_DRAFTED = "REPORT_DRAFTED"
    REPORT_UPDATED = "REPORT_UPDATED"
    REPORT_APPROVED = "REPORT_APPROVED"
    PROBE_UPDATED = "PROBE_UPDATED"
    #: The investigative agent ran, or could not.
    INVESTIGATION_RUN = "INVESTIGATION_RUN"
    #: An auditor set one of its findings aside, or brought it back.
    AGENT_FINDING_REVIEWED = "AGENT_FINDING_REVIEWED"
    #: The regulation corpus was swept for provisions this case could be tested
    #: against. Recorded even when it finds nothing, because "we looked and the
    #: corpus is empty" and "nobody looked" are different states of a case.
    REGULATORY_SWEEP = "REGULATORY_SWEEP"
    #: The credit side of a bank statement was read, or could not be. Its own
    #: kind rather than part of the round, because the deposits can be read on
    #: their own and because the four things that can come of it - read, no
    #: statement, nothing outstanding, no model - were previously one silence.
    DEPOSITS_READ = "DEPOSITS_READ"
    #: A purchase register's descriptions were read, or could not be. Kept apart
    #: from the deposits for the same reason they are kept apart from the round:
    #: the two are asked of different documents, either can be attempted on its
    #: own, and a screen that showed one silence for both taught nobody anything.
    PURCHASES_READ = "PURCHASES_READ"
    #: The analysis was thrown away and the documents kept. The rounds restart
    #: from one, and without this line the numbering restarts unexplained.
    ANALYSIS_CLEARED = "ANALYSIS_CLEARED"
    #: The taxpayer's registered activities were recorded or changed. Every
    #: reading is asked against them, so one confirmed before this line was
    #: asked of a different trade from one confirmed after it.
    ACTIVITY_RECORDED = "ACTIVITY_RECORDED"


class EvidenceGrade(StrEnum):
    """How well an agent finding is actually evidenced.

    Ordinal, and derived in Python from the run's tool-call record rather than
    stated by the model. A model asked how confident it is produces a
    plausible-looking number that is calibrated to nothing, and an auditor
    reading "85%" on a screen will treat it as though it were - and later cite
    it as the reason they did not look harder. What can honestly be reported is
    what was tested and what came back, so that is what this says.
    """

    #: A prediction held, and documents outside the platform's own data support it.
    CORROBORATED = "CORROBORATED"
    #: A prediction held, on the registers and return alone.
    SUPPORTED = "SUPPORTED"
    #: Nothing on hand could test it. Not weak evidence - no evidence.
    UNTESTED = "UNTESTED"
    #: The challenge produced an alternative the available evidence does not exclude.
    CONTESTED = "CONTESTED"


class AgentRunStatus(StrEnum):
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class ExceptionStatus(StrEnum):
    """Where an auditor has got to with one exception.

    The spec's four states. The distinction that matters is between RESOLVED
    and ACCEPTED: the first says the underlying error was corrected, the second
    says it was not and the auditor decided to live with it. Collapsing them
    into "closed" would lose the only record of a deliberate decision to accept
    a misstatement.
    """

    OPEN = "OPEN"
    IN_PROGRESS = "IN_PROGRESS"
    RESOLVED = "RESOLVED"
    ACCEPTED = "ACCEPTED"


# ------------------------------------------------------------- investigation
class SignalOrigin(StrEnum):
    """Where the thing worth investigating came from.

    Four, and the ordering is not decorative: the first two need no model at
    all. A deterministic exception is a rule that fired, and a cross-document
    observation is two files disagreeing - both are arithmetic, both are
    reproducible, and neither waits on a model being configured. Recording the
    origin on the hypothesis is what lets a reader tell an investigation that
    started from a measurement from one that started from somebody's judgement,
    which the report has to be able to say.

    A signal is not a finding, an exception or an accusation. It is a reason to
    look.
    """

    #: A rule in the spec rulebook or the registry engine raised an exception.
    DETERMINISTIC_EXCEPTION = "DETERMINISTIC_EXCEPTION"
    #: Two documents that should agree do not, or one says something the other
    #: does not carry. Computed, not read.
    CROSS_DOCUMENT_OBSERVATION = "CROSS_DOCUMENT_OBSERVATION"
    #: A reconciliation left an amount it could not explain.
    RECONCILIATION_DIFFERENCE = "RECONCILIATION_DIFFERENCE"
    #: Something read in the documents' own text: a description that does not
    #: fit what this business appears to do, a registration that does not match
    #: what the register shows. The first origin that needs a model, and the
    #: first that can raise a question with every deterministic check passing -
    #: which is the whole reason it exists. A register of blocked expenses foots
    #: perfectly, computes VAT at the right rate and reconciles to the riyal.
    DOCUMENT_READING = "DOCUMENT_READING"
    #: A provision in the corpus that imposes a condition this file could be
    #: tested against. Comes from the regulations rather than from the data, so
    #: it reaches obligations no rule in the spec was written for.
    REGULATORY_CONDITION = "REGULATORY_CONDITION"
    #: A relationship between figures that nothing predefined tests, put as a
    #: question. The origin that exists because every other one needs somebody
    #: to have written the question down first: a rule, a bridge, an article, a
    #: description worth reading. Purchases running well above sales breaks no
    #: rule and reconciles to the riyal, and whether stock was being built or
    #: sales were not declared is exactly the question an auditor would ask on
    #: seeing the two totals side by side.
    #:
    #: It asks and never answers. The figures it is shown are Python's, it
    #: returns no amount of its own, and what it opens goes through the same
    #: gate as everything else - a test that has to execute, a challenger, and
    #: an auditor.
    ANALYTICAL_ENQUIRY = "ANALYTICAL_ENQUIRY"
    #: A pattern the investigator found by reading the case as a whole and
    #: exploring it with the platform's own measurements - who the money came
    #: from and went to, whether it stays, what the documents together imply.
    #: Every figure behind it came back from a measurement it asked for; the
    #: pattern, and what it might mean, are a model's reasoning. So it is not
    #: measured, and it carries the ordinary explanations that would also fit
    #: and the evidence that would tell them apart.
    CASE_INVESTIGATION = "CASE_INVESTIGATION"
    #: The auditor saw something and said so. Needs no other justification.
    AUDITOR_RAISED = "AUDITOR_RAISED"


#: The origins that are arithmetic: they reproduce, and they stand up on a
#: deployment with no model configured at all. Named once so the distinction is
#: enforceable rather than a comment somebody has to remember.
#:
#: A reconciliation difference belongs here with the other two. It is a
#: statement about a bridge rather than about a population, which changes how it
#: reads and not whether it was measured.
#:
#: DOCUMENT_READING and REGULATORY_CONDITION deliberately do not, however
#: carefully their readings are quoted and verified. A quotation proves the
#: words exist; that a description is inconsistent with this business, or that a
#: provision reaches this file, is a judgement. Putting either in this set would
#: let a model's reading be reported to an auditor as a measurement.
MEASURED_ORIGINS: frozenset[SignalOrigin] = frozenset(
    {
        SignalOrigin.DETERMINISTIC_EXCEPTION,
        SignalOrigin.CROSS_DOCUMENT_OBSERVATION,
        SignalOrigin.RECONCILIATION_DIFFERENCE,
    }
)

#: The origins a model produced. Distinct from "not measured", which also
#: catches the auditor: a screen has three things to tell apart, not two.
READ_ORIGINS: frozenset[SignalOrigin] = frozenset(
    {
        SignalOrigin.DOCUMENT_READING,
        SignalOrigin.REGULATORY_CONDITION,
        SignalOrigin.ANALYTICAL_ENQUIRY,
    }
)


class HypothesisState(StrEnum):
    """How far one candidate explanation has got.

    A lifecycle rather than a label, because the useful question about a
    hypothesis is not what it says but what has been done to it. The three
    middle states are statements about testing and the engine may reach them;
    the last two are statements about a decision and only an auditor may.

    ``UNRESOLVED`` is the state this vocabulary exists for. Without it a
    hypothesis nothing could test has to be recorded as either supported or
    refuted, and both are lies - one inflates the assessment and the other
    quietly drops a real question. It is the same guarantee rule 2 makes about
    a check that did not look, applied to an explanation nothing measured.
    """

    #: Raised from a signal. Nothing has been asked of it yet.
    PROPOSED = "PROPOSED"
    #: A test was chosen and is being run.
    TESTING = "TESTING"
    #: A test ran and the evidence is consistent with it.
    SUPPORTED = "SUPPORTED"
    #: A test ran and the evidence contradicts it.
    REFUTED = "REFUTED"
    #: Nothing on hand could settle it. Not weak evidence - no evidence.
    UNRESOLVED = "UNRESOLVED"
    #: Auditor only. This is an issue, and it goes to the findings.
    CONFIRMED = "CONFIRMED"
    #: Auditor only. They read it and it is not an issue.
    DISMISSED = "DISMISSED"


#: The states an auditor alone may put a hypothesis into.
AUDITOR_ONLY_STATES: frozenset[HypothesisState] = frozenset(
    {HypothesisState.CONFIRMED, HypothesisState.DISMISSED}
)

#: The states from which nothing further follows automatically.
SETTLED_STATES: frozenset[HypothesisState] = frozenset({HypothesisState.CONFIRMED, HypothesisState.DISMISSED})

#: The states that mean testing has finished, whatever it concluded.
TESTED_STATES: frozenset[HypothesisState] = frozenset(
    {HypothesisState.SUPPORTED, HypothesisState.REFUTED, HypothesisState.UNRESOLVED}
)


class SpecialistRole(StrEnum):
    """Which task mode produced an assessment.

    Not agents in the autonomous sense and deliberately not named as such:
    each is one prompt bound to one of the model roles the adapter layer
    already resolves, asked one question, answering once. They never call each
    other and never call a tool on their own; a Python coordinator asks each
    separately and does everything with the answers. Recorded so an assessment
    on the file says which question was being answered when it was written.
    """

    #: Proposes explanations and the measurement that would test each.
    INVESTIGATOR = "INVESTIGATOR"
    #: Argues the hypothesis is wrong, from its own context.
    CHALLENGER = "CHALLENGER"
    #: Reads the narrative text in the case's documents - every kind of them,
    #: not only invoices - and reports what it says.
    EVIDENCE_REVIEWER = "EVIDENCE_REVIEWER"
    #: Retrieves the regulatory position from the ingested corpus. Never states
    #: one that is not in it.
    VAT_LAWYER = "VAT_LAWYER"


class GroupDecision(StrEnum):
    """What an auditor decided about one population under one reading question.

    Three, and they are not the reading's three. Agreeing that a description
    means catering is a statement about words; deciding to raise a finding over
    seventeen catering transactions is a statement about the taxpayer. They
    were one act on the old screen and the second was never recorded, so a
    round that had settled every reading still could not say what anyone had
    decided to do about any of them.

    Which of the three a question offers is the question's to declare. Rule 16
    raises an observation and never disallows, so CONFIRM_FINDING is not on it -
    enforced where the decision is written, not only on the screen that draws
    the buttons.
    """

    #: The population is a finding, over the rows still selected.
    CONFIRM_FINDING = "CONFIRM_FINDING"
    #: Put it to the taxpayer. Creates one evidence request in the central plan,
    #: and reads its state from there rather than keeping a second one.
    REQUEST_INFORMATION = "REQUEST_INFORMATION"
    #: Looked at, and not pursued. Recorded with a reason, because deciding not
    #: to pursue a population is a decision somebody will want to read.
    DISREGARD = "DISREGARD"


class OverrideAction(StrEnum):
    """What an auditor did to one row of a group.

    The row-level half of a group decision. A reading is keyed on the wording
    and applies to every row carrying it, which is what stops two identical
    descriptions being answered differently - and which is exactly why one row
    of eighteen cannot be argued with by changing the reading. This is where
    that argument goes.
    """

    #: Out of this decision, and no other consequence. The classification is
    #: untouched: the words still mean what the reading says they mean.
    EXCLUDE = "EXCLUDE"
    #: Filed under a different group. The auditor disagreeing about one row
    #: rather than about the words.
    MOVE = "MOVE"
    #: Answered. The auditor looked at this transaction and reached one of the
    #: four verdicts below, which is a different act from taking a row out of a
    #: decision: excluding says this decision is not about that row, and
    #: deciding says what the row is.
    DECIDE = "DECIDE"


class RowVerdict(StrEnum):
    """The auditor's answer about one transaction, once they have looked at it.

    The other half of a group decision, and the half an auditor spends their
    day on: a population of twelve is approved together where it is all one
    argument, and worked row by row where it is not. Both, on the same group -
    eight confirmed in bulk, two not findings, one to ask about, one they still
    cannot settle.

    :attr:`UNDETERMINED` is deliberately not the same thing as the reading's
    own "could not determine", and the two must never be added together. The
    reading's is a statement about a description that does not say enough, and
    it is work nobody has started. This one is an auditor who has read the
    description, the amount and the counterparty and still cannot settle it,
    which is work finished that now needs the taxpayer. A screen showing "12
    could not determine" over both would be unreadable, and the second is the
    one that needs a letter.
    """

    #: A finding, on this row. It stays in the population a finding is about.
    CONFIRMED = "CONFIRMED"
    #: Looked at and cleared. Out of the finding, and the reason is on it.
    NOT_A_FINDING = "NOT_A_FINDING"
    #: The auditor wants the taxpayer's answer before deciding.
    ASK_TAXPAYER = "ASK_TAXPAYER"
    #: Looked at, and still not settled from what is in the file.
    UNDETERMINED = "UNDETERMINED"


#: The verdicts that take a row out of the finding the group would raise.
#:
#: Only the first keeps it in. The other three are all "not a finding yet", for
#: three different reasons, and a bulk confirm that swept them back in would
#: overwrite the row-by-row work an auditor had just done.
VERDICTS_OUT: frozenset[RowVerdict] = frozenset(
    {RowVerdict.NOT_A_FINDING, RowVerdict.ASK_TAXPAYER, RowVerdict.UNDETERMINED}
)

ROW_VERDICT_LABELS: dict[RowVerdict, str] = {
    RowVerdict.CONFIRMED: "Confirmed",
    RowVerdict.NOT_A_FINDING: "Not a finding",
    RowVerdict.ASK_TAXPAYER: "Ask the taxpayer",
    RowVerdict.UNDETERMINED: "Could not determine",
}


class ReadingSource(StrEnum):
    """Which table a grouped row came from.

    Carried because the row id alone is ambiguous across tables, and an override
    that pointed at the wrong table would silently exclude somebody else's row.
    """

    REGISTER_ROW = "REGISTER_ROW"
    BANK_LINE = "BANK_LINE"
    LEDGER_ACCOUNT = "LEDGER_ACCOUNT"


class AliasSource(StrEnum):
    """How a name came to be established as the taxpayer's.

    The same shape as :class:`AccountSource`, and for the same reason: an
    exclusion that rests on a name matching the taxpayer is only as good as the
    evidence for the name, and a reader checking a clean result is entitled to
    know which. Registration and a statement's account holder are documents;
    an auditor's own entry is a judgement they made.
    """

    #: The name the case's own taxpayer record carries.
    REGISTRATION = "REGISTRATION"
    #: A trade name an auditor established and entered, or a close name they
    #: confirmed is the same entity. A judgement, and marked as one.
    AUDITOR = "AUDITOR"
    #: The account holder printed on a bank statement the case holds.
    #:
    #: The strongest of the three, because it is the bank's own record of whose
    #: account it is rather than a name somebody typed or a record somebody
    #: opened the case under. There was no value here for a long time, and the
    #: reason was honest while it lasted: nothing parsed one, and a member
    #: nobody can produce reads on a screen as evidence the platform holds and
    #: does not. :mod:`app.ingest.preamble` produces one now.
    STATEMENT = "STATEMENT"


class OwnershipVerdict(StrEnum):
    """Whether a counterparty is established to be the taxpayer itself.

    Three, and the third is the one that matters. A description reading
    "internal transfer" is the taxpayer's own word about the taxpayer's own
    money, and taking a deposit out of the comparison against declared sales on
    the strength of it is taking their word for it. Established means something
    checked; not established means something checked and disagreed; unknown
    means nothing could be checked, and it is neither of the other two.
    """

    #: The account is on the taxpayer's list, or the counterparty is one of the
    #: names the taxpayer is established to trade under.
    ESTABLISHED = "ESTABLISHED"
    #: A counterparty was named and it is neither.
    NOT_ESTABLISHED = "NOT_ESTABLISHED"
    #: Nothing was named, so nothing could be compared.
    UNKNOWN = "UNKNOWN"


class MatchState(StrEnum):
    """Whether a bank counterparty could be traced to the sales register.

    Four, and the fourth is the one a three-state answer would have hidden. A
    receipt whose narrative names nobody is not unmatched - nothing was looked
    for - and reporting it beside the receipts that were looked for and not
    found would inflate the population the auditor has to explain.

    None of them is a finding. An unmatched receipt is a receipt that needs an
    explanation, and the explanation is as likely to be financing, a refund or a
    reimbursement as it is to be a sale nobody declared.
    """

    #: The counterparty is a customer in the register, or the narrative quotes
    #: an invoice the register holds.
    MATCHED = "MATCHED"
    #: A customer resembles it closely enough to be worth asking about, and no
    #: more than that.
    PARTIAL = "PARTIAL"
    #: A counterparty was read, and the register holds nothing like it.
    UNMATCHED = "UNMATCHED"
    #: The narrative named nobody, so there was nothing to look for.
    NOT_READ = "NOT_READ"
