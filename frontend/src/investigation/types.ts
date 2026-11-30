/** Types for the VAT investigation workspace, mirroring the backend API. */

// Imported rather than restated. The report carries the same three answers the
// determination screen offers, because it is the same question, and two
// vocabularies for one question is how a file comes to disagree with itself.
import type { PenaltyPosition } from '../types'

export type Severity = 'CRITICAL' | 'HIGH' | 'MEDIUM' | 'LOW' | 'INFO'
export type RuleStatus =
  | 'PASSED'
  /** Passed only because the spec's tolerance absorbed a real difference. */
  | 'PASS_WITH_TOLERANCE'
  | 'WARNING'
  | 'EXCEPTION'
  | 'NOT_RUN'
export type FlagStatus =
  | 'OPEN' | 'EVIDENCE_REQUIRED' | 'UNDER_REVIEW' | 'POTENTIAL_FINDING' | 'RESOLVED' | 'NOT_APPLICABLE'
export type Transition =
  | 'NEW' | 'UNCHANGED' | 'RESOLVED' | 'PARTIALLY_RESOLVED'
  | 'EVIDENCE_INSUFFICIENT' | 'POTENTIAL_FINDING' | 'NOT_APPLICABLE'
export type EvidenceStatus =
  | 'AVAILABLE' | 'ADDITIONAL_REQUIRED' | 'REQUESTED' | 'RECEIVED' | 'INSUFFICIENT'
export type Priority = 'CRITICAL' | 'HIGH' | 'MEDIUM' | 'LOW'
export type ValidationStatus = 'NOT_UPLOADED' | 'UPLOADED' | 'PROCESSING' | 'VALIDATED' | 'ERROR'
export type RequestStatus =
  | 'DRAFT' | 'APPROVED' | 'SENT' | 'PARTIALLY_RECEIVED' | 'RECEIVED' | 'CLOSED'
export type RecommendationStatus = 'PROPOSED' | 'APPROVED' | 'EDITED' | 'REJECTED'
export type Applicability =
  | 'NOT_ASSESSED' | 'POTENTIALLY_APPLICABLE' | 'SUPPORTED' | 'NOT_SUPPORTED'
  | 'INSUFFICIENT_EVIDENCE' | 'NOT_APPLICABLE'
export type AuditorDecisionKind =
  | 'CONFIRM_FINDING' | 'ACCEPT_EXPLANATION' | 'RESOLVE' | 'NOT_APPLICABLE'
  | 'REQUEST_MORE_EVIDENCE' | 'KEEP_UNDER_REVIEW' | 'CLOSE_WITHOUT_FINDING'

/** One worksheet of one attached workbook, and what it was taken to be. */
export interface PackSheet {
  id: string; documentId: string; filename: string; sheetName: string
  uploadedAt: string; dataRows: number; parsedRows: number | null
  documentKind: string | null; kindLabel: string | null
  detectedKind: string | null; detectedLabel: string | null
  detectionConfidence: number | null; detectionReason: string
  alternatives: { documentKind: string; confidence: number }[]
  assignedBy: string; included: boolean; analysed: boolean
  /** Until this is true the sheet feeds nothing and no round can run. */
  confirmed: boolean; confirmedBy: string
  consistency: SheetConsistency | Record<string, never>
  overrideReason: string
  /** Treatments only this sheet carries, where it shares none with the other
   *  sheets read into the same population. Says so; says nothing of what it is. */
  treatmentsApart: string[]; treatmentsApartMore: number
  /** A column this sheet needs is waiting on the auditor's answer. */
  columnsOpen: boolean
  /** What a model read where the headings could not settle the sheet. */
  reading: SheetReading
  /** The files this one was put in the place of. Each is kept for the rounds
   *  that read it, and listed under the earlier versions. */
  replaces: string[]
}

/** A file out of current data, kept because a round read it. */
export interface EarlierVersion {
  documentId: string; filename: string; uploadedAt: string
  /** The file that took its place; empty where it was withdrawn. */
  replacedBy: string
  readAs: string[]
  /** The rounds that read it - empty once the analysis was cleared. */
  readByRounds: number[]
}

/** What taking a file off, or putting another in its place, did. */
export interface DocumentChange {
  /** The rounds that read the file, which keep it. Empty where it was deleted. */
  keptForRounds: number[]
  /** What happened, in a sentence for the auditor. */
  message: string
}

/** What a model read on a sheet, and whether each part of it counted. Every
 *  part was checked before it was used: a quote against the cell it names, a
 *  column against its cells' shape and the rows' own sums. */
export interface SheetReading {
  kind?: SheetKindReading
  columns?: SheetColumnReading
}

export interface SheetKindReading {
  /** False where nothing usable came back - see ``note``. */
  read: boolean
  kind: string | null
  reason: string
  evidence: { cell: string; quote: string }[]
  /** Quotes refused for not being in the cell they named. */
  discarded: number
  note: string
  /** Whether the sheet has the shape the kind's own reader needs. */
  supported: boolean
  /** SETTLED filed it on the card it was dropped on; HELD left the card in
   *  dispute; PROPOSED, AGREES and DISPUTES are a sheet dropped on no card,
   *  read beside its headings. */
  outcome: 'SETTLED' | 'HELD' | 'PROPOSED' | 'AGREES' | 'DISPUTES' | 'UNREAD'
}

export interface SheetColumnReading {
  kind: string
  read: boolean
  accepted: {
    field: string
    column: number | null
    header: string
    reason: string
    /** What the check rested on: the rows' sums, the cells' shape, or an
     *  optional field the sheet does not carry. */
    basis: 'arithmetic' | 'shape' | 'absent'
  }[]
  rejected: { field: string; column: string; why: string }[]
  unanswered: string[]
  note: string
}

/** What the sheet's own columns say about the kind chosen for it - or, on a
 *  sheet held on upload, about the card it was dropped on (``stated``). */
export interface SheetConsistency {
  verdict: 'CONSISTENT' | 'UNVERIFIED' | 'UNSUPPORTED' | 'CONTRADICTED'
  stated: string
  reason: string
  suggests: string | null
}

/** Everything attached under one kind, and what it adds up to. */
export interface PackSlot {
  documentKind: string; label: string; status: ValidationStatus
  core: boolean; analysed: boolean; sheets: PackSheet[]
  /** Kept on the pack whether or not anything is attached to it. */
  pinned: boolean
  documentId: string | null; filename: string | null; uploadedAt: string | null
  periodFrom: string | null; periodTo: string | null
  parseStatus: string | null; parseError: string | null
  invoiceCount: number | null; totalAmount: string | null; totalVat: string | null
  /** The population's second figure, where it has one: credits, payments. */
  totalGross: string | null
  missingFields: string[]; skippedRows: number
  /** Trial balance only: group headings above the accounts, each checked to be
   *  the sum of the accounts beneath it, so not counted again. */
  headingRows: number
  /** Trial balance only: each pair of columns the file carries, summed. */
  ledgerTiers: LedgerTier[]
  /** Import declarations only: the VAT the authority expected, beside the VAT
   *  paid (totalVat). Null where the file states no expected figure. */
  expectedVat: string | null
  /** Import declarations only: the value was worked out from the expected VAT. */
  valueDerived: boolean
  /** Headers the file carried that no canonical field was bound to. */
  unmappedColumns: string[]
  mappingConfidence: { field: string; source_header: string; confidence: number }[]
  /** VAT return only: the totals and the computation, in form order. */
  returnBoxes: ReturnBox[]
}

/** One pair of a trial balance's columns: opening, movement or closing. */
export interface LedgerTier {
  tier: string; label: string
  debit: string; credit: string
}

/** One box of the return as declared, carrying a value, a tax figure, or both. */
export interface ReturnBox {
  code: string; label: string
  amount: string | null; vat: string | null
}

/** One phase of a running round, as the backend reports it. */
export interface RoundStep {
  key: string; label: string
  /** Set only where a phase repeats over a known number of items. */
  done: number; total: number
  /** How long this phase has taken, climbing while it is the one running. */
  seconds: number
}

export interface RoundProgress {
  running: boolean
  steps: RoundStep[]
}

export interface ConfirmationResult {
  confirmed: number
  needsAttention: PackSheet[]
  datasets: Record<string, number>
}

/** A test the investigator proposed, and whether it actually ran. */
export interface AgentPrediction {
  prediction: string
  probe: Record<string, unknown> | null
  ran: boolean
  result: Record<string, unknown> | null
}

/** How well evidenced a finding is. Derived from the run, not stated. */
export type EvidenceGrade = 'CORROBORATED' | 'SUPPORTED' | 'UNTESTED' | 'CONTESTED'

/** What the investigator concluded, with everything it rests on. */
export interface AgentFinding {
  id: string
  roundNumber: number
  title: string
  statement: string
  cluster: string
  anomalyRefs: string[]
  hypothesis: string
  predictions: AgentPrediction[]
  supporting: string[]
  contradicting: string[]
  alternativeExplanation: string
  evidenceGrade: EvidenceGrade
  gradeReason: string
  missingEvidence: string[]
  regulatoryBasis: string | null
  recommendedAction: string
  challenged: boolean
  dismissed: boolean
  dismissedBy: string
  createdAt: string
}

export interface AgentRun {
  id: string
  roundNumber: number
  status: 'RUNNING' | 'COMPLETED' | 'FAILED'
  model: string
  adapter: string
  promptVersions: Record<string, string>
  anomaliesConsidered: number
  clusters: number
  hypotheses: number
  toolCalls: Record<string, unknown>[]
  guardReport: Record<string, unknown>
  /** True when no model answered and the offline stand-in did. */
  standIn: boolean
  error: string | null
  startedAt: string
  finishedAt: string | null
  findings: AgentFinding[]
}

export interface InvestigatorView {
  run: AgentRun | null
  anomaliesOpen: number
  unavailableReason: string | null
}

/**
 * One thing the platform looked at while answering.
 *
 * `ok` separates a tool that ran from one that refused, and the two cannot be
 * shown the same way: a refusal displayed as a result reads as an absence in the
 * case rather than as a question that was not answered.
 */
export interface ChatLookup {
  tool: string
  ok: boolean
  error: string | null
}

/**
 * A request line the platform wrote before the auditor opened the box.
 *
 * `basis` says where the words came from and `openerOnly` says the platform had
 * little to go on - both shown, because a drafted sentence an auditor cannot
 * weigh is one they either over-trust or stop reading.
 */
export interface AskDraft {
  question: string
  basis: string
  openerOnly: boolean
  polished: boolean
}

/** One turn of a conversation about a case. */
export interface ChatMessage {
  id: string
  role: 'auditor' | 'platform'
  body: string
  roundNumber: number | null
  /** References into the case, so an answer can be opened rather than trusted. */
  citations: string[]
  /** What was looked up to answer, so a figure can be traced to a call. */
  toolCalls: ChatLookup[]
  /** True when the platform declined because the case does not hold it. */
  unanswered: boolean
  actor: string
  createdAt: string
}

export interface ChatView {
  messages: ChatMessage[]
  suggestions: string[]
}

export interface DocumentKindOption {
  value: string; label: string; core: boolean; analysed: boolean
}

/** What the engine made of one sheet the auditor has just attached. */
export interface SheetDetection {
  filename: string; sheetName: string
  documentKind: string | null; kindLabel: string | null
  confidence: number; reason: string; rows: number
}

export interface UploadResult {
  accepted: { id: string; filename: string; documentKind: string; sheets: number; assigned: number }[]
  rejected: { filename: string; reason: string }[]
  detected: SheetDetection[]
  datasets: {
    documentKind: string; kindLabel: string; parseStatus: string
    rowCount: number; sources: number; parseError: string | null
  }[]
}

export interface EvidenceDocument {
  id: string; documentKind: string; kindLabel: string; filename: string
  uploadedAt: string; validationStatus: ValidationStatus; sufficiency: string | null
  requestNumber: string | null; relatedFlags: string[]; rowCount: number | null
}

export interface RoundSummary {
  id: string; roundNumber: number; trigger: string; status: string
  startedAt: string; finishedAt: string | null; summary: Record<string, string | number>
  /** Seconds per phase, in the order they ran. Empty on a round that ran
   *  before this was measured - which means not measured, not instant. */
  phaseSeconds: Record<string, number>
  /** "Planning" or "Round n", from the server. */
  label: string
  /** The planning stage, round 0: not one of the two rounds. */
  planning: boolean
}

/** What the run button would start, decided by the server the way the run itself decides. */
export interface NextRun {
  roundNumber: number; planning: boolean; label: string
  /** Why it is the one it is. */
  reason: string
  /** Set where no run may start, saying why. */
  refused: string
  /** Of the two rounds, how many are still to run. */
  roundsLeft: number
}

export interface Readiness {
  can_run: boolean; present: string[]; unassigned: number
  will_run: string[]; will_skip: string[]; message: string
}

export interface InvestigationSummary {
  pack: PackSlot[]; unassigned: PackSheet[]; kindOptions: DocumentKindOption[]
  /** Files out of current data, kept for the rounds that read them. */
  earlierVersions: EarlierVersion[]
  additionalEvidence: EvidenceDocument[]
  rounds: RoundSummary[]; latestRound: number | null; readiness: Readiness
  /** What is waiting on the auditor, so a screen can say so before they look. */
  pendingDecisions: PendingDecisions
  /** And what they have already settled that no round has taken up. */
  pendingRound: PendingRound
  /** Planning, the next of the two rounds, or none. */
  nextRun: NextRun | null
}

export interface RuleResult {
  ruleCode: string; ruleName: string; category: string; status: RuleStatus; severity: Severity
  recordsEvaluated: number; recordsAffected: number
  /** What one of `recordsAffected` is - row, pair, column, gap, reference,
      group, transaction - so the count is said in the word true of it. */
  unit: string
  amountAffected: string | null; vatImpact: string | null
  /** The tax at stake only if the question the check raises is answered one
      way - two suppliers' identical milestones being one piece of work. */
  conditionalVat?: string | null
  /** The lines it took issue with, where every finding named one and there
      were few enough to list. How a screen sees two entries are one cause. */
  lineIds?: string[]
  metrics: Record<string, string>; skippedReason: string | null; summary: string
  /**
   * What a limitation of the file says about this finding - established before
   * any rule ran, by looking at the document rather than at a row. Shown with
   * the finding, because an all-negative register and a Critical claiming a
   * million riyals of over-declared tax are one fact and its artefact.
   */
  qualifiedBy: string[]
  /**
   * What this check read that nobody had settled.
   *
   * A different statement from `qualifiedBy` and it has to stay one: that is a
   * property of the file which makes a finding meaningless about the taxpayer,
   * this is a finding the engine stands behind on a basis nobody has agreed.
   */
  restedOn: string[]
  /**
   * The rule's own statement of what it tests. The screen listing what passed
   * needs it more than the one listing what failed - a green row means nothing
   * until the reader knows what it looked at.
   */
  whatIsChecked: string
  /**
   * The documents this rule declares would settle an exception from it.
   *
   * Its own, written beside the check: 92 of the 109 rules carry one, and the
   * Rules page has shown them as "settled by" since it was written. The ask
   * control could not read it, so an auditor requesting evidence against a
   * rule that names the bank statement was handed a list of twenty-two kinds
   * with nothing chosen.
   */
  settledBy: DocumentKindOption[]
}

/** One thing a line states, under the heading an auditor reads it by. */
export interface LineField {
  /** The same on every line of one kind, so one column holds it for each. */
  key: string
  label: string
  /** As read; null where the file stated nothing that read. */
  value: string | null
  /** What the file wrote in the cell where it did not read as the field's
      type - a date of "31/02/2025". An empty date and that one are different
      findings, and a blank cell cannot show which. */
  written: string | null
  /** An amount in riyals. */
  money: boolean
  /** What the line is named by - an invoice, a date, who it is with - read
      first, ahead of the detail. */
  lead: boolean
}

/**
 * The line of the file an exception is about, as the file states it.
 *
 * Read from the stored line rather than from what the rule copied into its
 * figures, which for most rules was nothing: a check on undated invoices could
 * say that one line had no readable date and not which line, whose, or for how
 * much.
 */
export interface ExceptionLine {
  document: string
  /** The workbook and sheet the line was read from. */
  source: string
  /** The row in that sheet. */
  rowNumber: number
  /** What the line states, in the order an auditor reads such a line. */
  fields: LineField[]
}

export interface RuleExceptionRow {
  reference: string
  /** What the rule measured on this line, in the order the rule wrote it. */
  computed: Record<string, string>
  amount: string | null; vatImpact: string | null
  /** Absent where the exception is not about one line - an account, a group
      of lines, the file as a whole. */
  line: ExceptionLine | null
  /** The other lines it is about, where it is about more than one: the
      earlier invoice of a pair, the other rows carrying a repeated reference. */
  withLines: ExceptionLine[]
}

export interface ValidationSection {
  key: string; label: string; available: boolean; recordsAnalysed: number
  /** The population this section tests, where it tests one - empty on the
      sections that test the file as a whole. It is what lets a fact about a
      document be shown on that document's own card without this screen
      keeping its own copy of which key means which file. */
  documentKind: string
  passed: number; warnings: number; exceptions: number; notRun: number; results: RuleResult[]
}

/** One population this round analysed, and where it came from. */
export interface DatasetHeld {
  documentKind: string; label: string; rows: number; sources: string[]
  periodFrom: string | null; periodTo: string | null; parseStatus: string | null
}

/** A check that could not run, and what would let it. */
export interface CoverageGap {
  ruleCode: string; ruleName: string; reason: string
}

/** What this round had to work with, and what it could not look at. */
export interface Completeness {
  datasets: DatasetHeld[]
  requestsSent: number; itemsAsked: number; itemsReceived: number
  itemsSufficient: number; itemsAwaitingReview: number
  itemsOutstanding: number; itemsWithdrawn: number; overdueRequests: number
  checksTotal: number; checksRan: number
  gaps: CoverageGap[]
  statement: string
}

/** One line, or one group, behind a probe's measure. */
export interface ProbeRow {
  reference: string; values: Record<string, string>; amount: string | null
}

/** A question asked of this case, and what the engine measured. */
export interface ProbeResult {
  id: string; key: string; title: string; question: string; rationale: string
  origin: 'CATALOGUE' | 'AUDITOR' | 'MODEL_PROPOSED'
  documentKind: string; specification: string
  status: 'WITHIN' | 'FLAGGED' | 'MEASURED' | 'NOT_RUN'
  summary: string; measured: string | null; unit: string
  amountMatched: string | null; rowsMatched: number; rowsEvaluated: number
  metrics: Record<string, string>; detail: ProbeRow[]
  skippedReason: string | null; needs: string[]
}

/** A column that could be the one, and how well it matched. */
export interface MappingCandidate {
  columnIndex: number; header: string; confidence: number
}

/** What became of one canonical field on one sheet. */
export interface FieldBinding {
  field: string
  resolution:
    | 'MATCHED'
    | 'PROFILE'
    | 'CONFIRMED'
    | 'PROVED'
    | 'READ_BY_MODEL'
    | 'AMBIGUOUS'
    | 'UNRESOLVED'
    | 'NOT_NEEDED'
  columnIndex: number | null
  header: string
  confidence: number
  /** Populated when ambiguous, so the auditor picks a column rather than typing one. */
  candidates: MappingCandidate[]
  note: string
  /** What the field is for. Empty where the name already says it. */
  purpose: string
}

export interface SheetMapping {
  sheetId: string; filename: string; sheetName: string
  documentKind: string | null
  headerRow: number | null
  headers: string[]
  /** The hash of this header row. A confirmation is remembered against it. */
  fingerprint: string
  complete: boolean
  /** The Critical field-mapping failure, when a required column is unbound. */
  failure: string | null
  bindings: FieldBinding[]
  needsConfirmation: FieldBinding[]
  /**
   * How many layouts of this document kind have ever been confirmed. None means
   * a shape nobody has answered for; some means this header row missed them all,
   * so a column has moved since the layout was settled.
   */
  knownLayouts: number
}

export interface MappingWorkView {
  sheets: SheetMapping[]
  /** How many sheets the mapper settled without asking. */
  settled: number
  /** Settled sheets whose columns a model placed: its answers are the
   *  questions' choices, for the auditor to keep or change. Nothing waits. */
  read: SheetMapping[]
}

/** One role an auditor may give an account, as the picker lists it. */
export interface AccountRoleOption {
  value: string
  label: string
  accountClass: string
  /** What the role covers. A picker that explains itself is one you can argue with. */
  describes: string
}

/** One account of the taxpayer's chart, and what it was taken to be. */
export interface AccountRoleRow {
  accountCode: string
  accountName: string
  proposedRole: string | null
  /**
   * Where the proposal came from: FILE, REMEMBERED, MODEL, AUDITOR or NONE.
   * Not all equally strong, and worth seeing before deciding how hard to look.
   */
  proposedFrom: string
  proposedReason: string
  confirmedRole: string | null
  confirmedBy: string
  confirmedAt: string | null
}

/** The classification screen: every account, and how much is settled. */
export interface AccountRoleWorkView {
  accounts: AccountRoleRow[]
  options: AccountRoleOption[]
  total: number
  confirmed: number
  outstanding: number
  /**
   * What the outstanding ones are. A chart carried forward from this taxpayer's
   * last case and one nobody has ever looked at both read as "all of them still
   * to confirm", and only one of those is a review. The three sum to
   * `outstanding`.
   */
  carried: number
  proposed: number
  unproposed: number
  /** Confirmed as nobody being able to tell. A real answer and a limitation. */
  unclassified: number
}

/**
 * One row of the exception log the rules spec defines.
 *
 * Everything down to `detail` is recomputed each time the rules run. Everything
 * from `status` down is the auditor's, and a re-run never touches it.
 */
export interface SpecException {
  id: string; ruleId: string; phase: number; domain: string
  description: string; amountSar: string | null; severity: Severity
  requiredDocuments: string[]; remediation: string; evidenceRef: string
  detail: Record<string, string>; rowId: string | null
  status: ExceptionStatus; owner: string; note: string
  resolvedAt: string | null; resolvedBy: string
  /** False once the rule ran and stopped raising it. */
  stillPresent: boolean
  /**
   * Set when the rule could not run this time. The finding stands and keeps
   * blocking - a rule that could not look has withdrawn nothing - but the
   * screen must say the check behind it could not re-confirm it.
   */
  unconfirmedReason: string
  firstSeenAt: string | null; lastSeenAt: string | null
}

export type ExceptionStatus = 'OPEN' | 'IN_PROGRESS' | 'RESOLVED' | 'ACCEPTED'

/** A rule that cannot run yet, and what would let it. */
export interface PendingRule {
  ruleId: string; domain: string; severity: Severity; formula: string
  waitingFor: string[]
  /** False means any one of `waitingFor` would start it, not all of them. */
  needsAll: boolean
  /** Those of `waitingFor` already attached that could not be read, keyed by
   *  document kind, with what the reading said. A reason, not an upload. */
  unreadable: Record<string, string>
}

/** What one rule did, including deciding it could not look. */
export interface RuleOutcome {
  ruleId: string; domain: string; phase: number; severity: Severity
  formula: string; tolerance: string; status: RuleStatus
  evaluated: number; exceptions: number
  metrics: Record<string, string>; skippedReason: string | null
}

/** A fact about a document that changes how its findings read. */
export interface DocumentObservation {
  kind: string
  document: string
  statement: string
  /** What it means for the findings beneath it. */
  consequence: string
  detail: Record<string, string>
  /** Rules whose findings this explains rather than contradicts. */
  qualifies: string[]
  /** How many rows the limitation covers, where it covers rows. */
  covers: number
  /** Whether findings on the covered rows are withheld rather than merely explained. */
  suppresses: boolean
}

/**
 * One cause, and every transaction it affected.
 *
 * What an auditor works from. The individual exceptions are still there and
 * still carry their own dispositions; this is the level above them.
 */
export interface ConsolidatedIssue {
  key: string
  ruleId: string
  domain: string
  severity: Severity
  phase: number
  description: string
  /** The cause plus how much of the file it touched. The line to read first. */
  headline: string
  /**
   * The fault alone, with nothing after it. What a request to the taxpayer is
   * about - the draft states the count itself, so a subject carrying one too
   * would say it twice.
   */
  fault: string
  /**
   * Which document this issue is about, so it files under that file's own
   * section. Empty on a comparison between two documents, which belongs to
   * neither of them and groups with the other cross-document signals.
   */
  documentKind: string
  /** One member's own unaltered sentence - something to go and look at. */
  example: string
  remediation: string
  requiredDocuments: string[]
  count: number
  exposure: string | null
  /** How many members carried an amount. An exposure over 3 of 78 is not one. */
  priced: number
  status: ExceptionStatus
  openCount: number
  owners: string[]
  stillPresent: boolean
  unconfirmedReason: string
  /** Document-level observations explaining why this fired at all. */
  qualifiedBy: string[]
  /**
   * What the check behind this read that nobody had settled. The finding
   * stands; the basis under it is a reading, so the thing to do is to settle it
   * or ask the taxpayer rather than to confirm it.
   */
  restedOn: string[]
  references: string[]
  memberIds: string[]
  /** The lines it is about, where every member names one. */
  lineIds?: string[]
}

/** One canonical field, and how much of it the file supplied. */
export interface FieldCoverage {
  /** The spec's name for it - what to call it when asking for it again. */
  name: string
  type: string
  required: boolean
  /** COMPLETE, PARTIAL, EMPTY, ABSENT or NOT_IN_REGISTER. */
  state: string
  populated: number
  rows: number
  /** The same fact in a sentence, so the screen need not teach the states. */
  statement: string
  /** Rules that declined because this field was not there to read. */
  costs: string[]
}

/**
 * What one attached document gave the rules to work with.
 *
 * The population every verdict on this document is a statement about. A
 * register carrying nine of its fourteen fields will pass a great many checks,
 * and each of those passes covers a narrower file than it appears to.
 */
export interface DocumentCoverage {
  document: string
  rows: number
  headline: string
  fields: FieldCoverage[]
  /** Columns the file carried that no check reads. */
  extraColumns: string[]
}

/** Everything the rulebook has to say about a case at one moment. */
export interface ExceptionLogView {
  phase: number | null
  documentsHeld: string[]
  /** What kind of file this is, established before anything judged its contents. */
  observations: DocumentObservation[]
  /** What each document supplied, field by field. A pass says nothing about an absent column. */
  coverage: DocumentCoverage[]
  /** One entry per underlying cause. What the screen leads with. */
  issues: ConsolidatedIssue[]
  exceptions: SpecException[]
  pending: PendingRule[]
  outcomes: RuleOutcome[]
  counts: Record<string, number>
  /** Open Critical exceptions. Non-empty refuses sign-off until a finding is
   *  confirmed; any still standing then are recorded as carried open. */
  blocking: SpecException[]
}

export interface ValidationView {
  roundNumber: number | null; sections: ValidationSection[]; totals: Record<string, string | number>
  /** The same counts restricted to what this page displays, so the headline
      and the sections beneath it can never disagree. */
  shown: Record<string, number>
  /** Counted by the round, shown on another screen. */
  elsewhere: {
    label: string; passed: number; warnings: number; exceptions: number; notRun: number
  }[]
  /** The round before this one, for reading the change. */
  previous: Record<string, number>
  completeness: Completeness
  probes: ProbeResult[]
}

export interface ReconciliationItem {
  category: string; label: string; amount: string; classifiedBy: string; source: string
}

export interface ReconGuidance {
  why: string
  means: string
  explains: string[]
  nextStep: string
  requestIfUnresolved: string
  legal: string[]
  /** What the two figures are, where they are not a declaration and a
      reconstruction - a trial balance is neither. Empty where they are. */
  sides?: string[]
}
/** One line of a comparison's position: what one source contributed. */
export interface ReconPositionRow {
  label: string; lines?: number; base?: string; rate?: string; tax?: string
}
/** One file's statement of a purchase found on more than one. */
export interface OverlapSighting {
  file: string; lines: number; amount: string
  /** The treatment this file gives it: a listing by being that listing, a
   *  register by what its lines say, where they say anything. */
  treatment: string
}
/** A purchase on more than one purchase file, as the overlap comparison names it. */
export interface OverlapPurchase {
  supplier: string; references: string[]; matchedOn: string; countedMoreThanOnce: string
  /** Whether the files state different treatments for it. Read off what each
   *  file says, never off the figures, and not a conclusion: which of the four
   *  readings the overlap is stays the auditor's. */
  treatmentsDiffer: boolean
  where: OverlapSighting[]
}
/** One purchase on the purchase records, as the import matching names it. */
export interface MatchedPurchase {
  document: string; file: string; supplier: string; reference: string
  dated: string | null; amount: string; currencies: string[]; countries: string[]
  lines: number
  /** What its supplier was read as: IMPORTED, NOT_IMPORTED, UNCLEAR, UNREAD or UNNAMED. */
  standing: string
}
/** One customs declaration, and how it was found on the purchase records. */
export interface MatchedDeclaration {
  reference: string; cleared: string | null; value: string
  valueDerived: boolean; valueUnstated: boolean
  vatDue: string | null; deferred: boolean; origins: string[]
  /** BY_REFERENCE, BY_VALUE, NOT_TIED, NOT_YET or NO_RECORD. */
  found: string; says: string
  /** What it was found against - or, where it was not, what could be its record. */
  purchases: MatchedPurchase[]
}
/** Purchase-record lines by what their supplier was read as. */
export interface StandingCounts {
  imported: number; notImported: number; unclear: number; unread: number; unnamed: number
}
/** Each declaration looked for on the purchase records, and the other direction. */
export interface ImportMatching {
  declarations: MatchedDeclaration[]; moreDeclarations: number
  /** Import purchases no number or value tied to a declaration. */
  untied: MatchedPurchase[]; moreUntied: number; untiedValue: string
  /** Whether those are established as having no declaration: true only where
   *  no declaration is left open that they could be. */
  unrecorded: boolean
  unplacedValue: string
  lines: StandingCounts
  byDocument: (StandingCounts & { document: string; file: string; lines: number })[]
  suppliers: number; basis: string
}
/** Why the declarations were put against the register's total instead of matched. */
export interface MatchingHeld {
  says: string; suppliers: number
  onProposals?: {
    basis: string; reading: string; noRecord: number; noRecordValue: string; noRecordVat: string
    importedLines: number; lines: number
  }
}
export interface ReconPosition {
  title: string; measure: string; rows: ReconPositionRow[]
  declared?: { base: string; tax: string }
  /** What the count column counts, where it is not lines. */
  counts?: string
  /** The purchases behind the rows, largest first, where the comparison names them. */
  purchases?: OverlapPurchase[]
  /** How many more there are than the list names. */
  more?: number
  /** What the rows say together, where arithmetic alone says it - the box is
   *  one of its sources to the riyal, so the other is what it leaves out. */
  reading?: string
  /** The import declarations, each looked for on the purchase records. */
  matching?: ImportMatching
}
export interface Reconciliation {
  kind: string; label: string; declared: string | null; reconstructed: string | null
  /** How much of the difference has a known cause - the third of the four. */
  explained: string | null
  unexplained: string | null
  declaredSource: string; reconstructedSource: string; items: ReconciliationItem[]
  /** What the two figures are, as the round recorded them, where they are not
      a declaration and a reconstruction. Empty on rounds stored before. */
  sides?: string[]
  /**
   * The accounts this comparison was drawn from, as the chart names them.
   *
   * The two source sentences say how many and on what basis; these say which.
   * A request about this comparison names them, so the taxpayer knows which
   * accounts to open rather than which count to guess at.
   */
  references: string[]
  /** "base" for the consideration, "tax" for the VAT on it, "movement" for
   *  a stock or asset movement, which has no tax on it to pair with. */
  measures: string
  /** What this concluded, which is not the same question as what its figures
   *  were: a residual and an inability to compare look identical on a screen
   *  showing only numbers. */
  status: string
  blockedBy: string
  /** Which obstacle held it back, as the round found it: EVIDENCE, MAPPING or
   *  CAPABILITY. Empty on rounds stored before it was kept. */
  blocker: string
  /** Why a residual left standing is not a question, where the comparison
   *  concludes in one direction only. */
  note: string
  /** Figures shown beside the comparison that are not part of it - the tax per
   *  rate, what each source contributed. Empty on most comparisons. */
  position: ReconPosition | Record<string, never>
  /**
   * What this comparison read that nobody had settled - the chart, where it
   * reads the books. A residual built from accounts a model proposed roles for
   * is a real difference on a basis nobody agreed, so it could move either way
   * once they are settled.
   */
  restedOn: string[]
  guidance: ReconGuidance
  /** What this would conclude if a round ran now, where that differs from what
   *  the round recorded. Null where nothing has changed since - most rows,
   *  most of the time, which is what makes a row that has one worth reading. */
  wouldBecome: Provisional | null
}

/**
 * What a comparison would conclude on the readings agreed since the round.
 *
 * A confirmed reading does not reach a finding until a round runs, so an
 * auditor who settles sixty-seven readings and opens this screen sees the
 * figures they saw before - and concludes the platform threw the work away.
 * This is the answer to that, and it is labelled as provisional wherever it
 * appears: a figure that looks like a result and was never recorded against a
 * round is worse than no figure, because nobody can cite it.
 */
export interface Provisional {
  status: string
  unexplained: string | null
  /** What the round recorded, so the move reads on one line. */
  wasUnexplained: string | null
  wasStatus: string
  /** Agreed readings the current round has not taken up. What makes this a
   *  difference to act on rather than a number that drifted. */
  readingsSince: number
}

/** One transaction contributing to a summed figure. */
export interface BreakdownLine {
  rowId: string; rowNumber: number; reference: string; invoiceDate: string
  counterparty: string; description: string
  amount: string | null
  /** The line's other half - the net beside the VAT, or the VAT beside the net. */
  counterpart: string | null
}

export interface BreakdownBox {
  boxCode: string; label: string; amount: string | null; vat: string | null
}

export interface BreakdownItem {
  category: string; label: string; amount: string; classifiedBy: string; source: string
}

/**
 * What one figure on the reconciliation screen is made of.
 *
 * The four figures of a bridge are behind in different ways and `source` says
 * which: a declared figure is boxes on a form with no transactions behind it at
 * all, a reconstructed one is a population that can be listed, an explained one
 * is the reconciling items, and an unexplained one is a residual that nothing
 * stands behind - which is the whole reason it needs evidence.
 */
export interface Breakdown {
  kind: string
  figure: string
  label: string
  amount: string | null
  /** ROWS, BOXES, ITEMS, RESIDUAL or DERIVED. */
  source: string
  basis: string
  lines: BreakdownLine[]
  lineCount: number
  lineTotal: string | null
  boxes: BreakdownBox[]
  items: BreakdownItem[]
}

/** One assertion of a side's figures, and whether it is available at all. */
export interface ReconciliationSource {
  key: string
  label: string
  net: string | null
  vat: string | null
  lines: number
  /** Empty when present; otherwise why this source could not be read. */
  absent: string
  /** Empty unless the source is attached and still cannot be used. Drawn
   *  differently from absent because no upload would clear it. */
  unusable: string
}

/** One edge of the triangle, drawn or explicitly not drawn. */
export interface ReconciliationLeg {
  left: string
  right: string
  label: string
  /** What a difference on this edge points at - different for each of the three. */
  meaning: string
  netDifference: string | null
  vatDifference: string | null
  /** The one figure this edge turns on - the tax where it measures tax, the
   *  consideration where it measures consideration. */
  difference: string | null
  /** Empty when drawn; otherwise which source was missing. */
  blocked: string
  /** Empty unless both sources are here and the comparison cannot be made.
   *  An upload answers `blocked` and answers nothing here. */
  held: string
  kind: string | null
  /** Whether the two sources agree within tolerance; null where the edge was
   *  not drawn. Stated by the engine rather than worked out here, because the
   *  edge's meaning is written for a disagreement and was printed under edges
   *  that agreed. */
  agrees: boolean | null
  /** Whether a difference on this edge is a question at all. False where the
   *  comparison concluded that the direction it fell in is an ordinary one -
   *  a purchase register above the import declarations holds what was bought
   *  at home. */
  question: boolean
}

/**
 * One side of the return, seen from every source that can speak to it.
 *
 * Two sources say the numbers differ. Three can say which of them is wrong,
 * because when two agree and one does not, the odd one out is where the error
 * is - and no pair of two-way reconciliations reaches that conclusion.
 */
/** What became of one reference across the two populations. */
export type MatchState = 'MATCHED' | 'AMBIGUOUS' | 'ONLY_LEFT' | 'ONLY_RIGHT'

export interface LineDifference {
  field: string; label: string; left: string; right: string; delta: string | null
}

export interface Pairing {
  reference: string; state: MatchState
  /** More than one field means the reference alone did not identify a line. */
  keyFields: string[]
  leftRows: number[]; rightRows: number[]
  differences: LineDifference[]
  reason: string
}

/** The register against the invoices, transaction by transaction. */
export interface LineComparison {
  leftLabel: string; rightLabel: string; reading: string
  matched: number; differing: number
  onlyLeft: number; onlyRight: number; ambiguous: number
  /** Everything except the matched lines that agree. */
  pairs: Pairing[]
}

/** One part of a divided population, and the edge that draws it. */
export interface SplitPart {
  name: string
  leg: ReconciliationLeg
}

/**
 * One population divided into parts, each answering to its own counterpart.
 *
 * Not a triangle and not a single pair. Where one document divides into parts
 * that each answer to a different part of another - the import register split
 * by regime, against the two boxes the return holds for it - drawing two
 * unrelated two-way comparisons loses the fact that the parts add up, which is
 * the most useful thing about the picture.
 */
export interface Split {
  side: string
  key: string
  label: string
  /** What the pattern of the parts points at, in words. */
  reading: string
  /** What the parts add up to. A sentence about the arithmetic, never a figure. */
  sumsTo: string
  whole: ReconciliationSource
  counterpart: ReconciliationSource
  parts: SplitPart[]
}

export interface Triangle {
  side: string
  /** Which of the side's loops this is. The border makes two. */
  key: string
  label: string
  reading: string
  /** The source the other two disagree with, where all three edges were drawn. */
  oddOneOut: string | null
  sources: ReconciliationSource[]
  legs: ReconciliationLeg[]
  /** Present only where both the register and the invoices are attached. */
  lines: LineComparison | null
}

/**
 * One half of the return, reconciled at both levels at once.
 *
 * Sales value and output VAT are not two reconciliations; they are one, seen at
 * the consideration and at the tax. Which of the two carries a difference is
 * the first thing an auditor needs, and four flat panels never said it.
 */
/** One transaction behind a difference. */
export interface Contributor {
  reference: string
  invoiceDate: string | null
  counterparty: string
  amount: string | null
  vat: string | null
}

/** What accounts for a difference, worked out from the rows behind it. */
export interface Attribution {
  /** PERIOD, MONTH, DOCUMENTS or UNATTRIBUTED. */
  basis: string
  reading: string
  closesGap: boolean
  count: number
  contributors: Contributor[]
}

/** Which of the four questions a side is, and which way its tax points. */
export interface SideVerdict {
  /** NET, RECONCILED, RATE, CLASSIFICATION or POPULATION. */
  question: string
  taxGap: string | null
  /** UNDERSTATED, OVERSTATED or AGREES - what the return did with the tax. */
  direction: string
  declaredRate: string | null
  reconstructedRate: string | null
}

export interface ReconciliationSide {
  side: string
  label: string
  /** What the pair of figures jointly indicates. Derived in Python. */
  reading: string
  /** The same conclusion as data, so it can be sorted, coloured and counted. */
  verdict: SideVerdict
  /** What accounts for this side's difference, tested against the rows. */
  attribution: Attribution | null
  /** What this side leaves unexplained at the comparison that stands for it. */
  unexplainedVat: string | null
  /** How many residuals drawn on this side someone has to account for, its
      own and any part of its pictures measured on another side. */
  residuals?: number
  entries: Reconciliation[]
  /** Every closed loop of sources this side makes. Empty on the net position
   *  and on cash, which is a statement rather than an omission: nothing joins
   *  the bank, the books and the registers in a third edge. The border makes
   *  two - imports and exports - which are separate pictures. */
  triangles: Triangle[]
  /** Forks: one population divided into parts that each answer to their own
   *  counterpart. Empty for a side that divides nothing. */
  splits: Split[]
}

/** What can be compared at all, before anything is compared. */
export interface ReconciliationReadiness {
  held: string[]
  missing: string[]
  drawn: number
  possible: number
  reading: string
}

export interface ReconciliationView {
  roundNumber: number | null
  /** Grouped for reading: the net position, then each side. */
  sides: ReconciliationSide[]
  reconciliations: Reconciliation[]
  notices: string[]
  readiness: ReconciliationReadiness
  /** The whole case in one line: which way the return is wrong, and by how much. */
  netReading: string
  /** What one more document would open, checked against what is held now. */
  unlocks: Unlock[]
  /** Why comparisons were held back, one entry per cause. */
  causes: HeldCause[]
}
export interface Unlock {
  document: string
  label: string
  count: number
  titles: string[]
}
export interface HeldCause {
  /** MAPPING or CAPABILITY. Evidence never reaches here - it is an upload. */
  blocker: string
  says: string
  titles: string[]
  /** Whether the auditor can clear this themselves. True for a mapping. */
  clearable: boolean
}

export interface FlagRow {
  flagId: string; stateId: string; flagCode: string; title: string
  severity: Severity; status: FlagStatus; transition: Transition; evidenceStatus: EvidenceStatus
  recordsAffected: number; amountAffected: string | null; vatImpact: string | null
  explainedAmount: string | null; firstRaisedRound: number; roundNumber: number; supportingRules: number
  /**
   * What the figure would come to as tax if the condition beside it holds.
   *
   * Never tax owed, and never to be added to `vatImpact` - the two answer
   * different questions. It exists because an issue with no figure at all
   * sorted last and read "not calculable", which was untrue: the arithmetic
   * was done, it just had nowhere on the card to go.
   */
  conditionalVat: string | null; conditionalCondition: string
  /** What was detected, in one sentence. Stated without opening the card. */
  observation: string; recommendedStep: string
  /** Which kinds of check reached this issue: Rule, Reconciliation, and so on. */
  foundBy: string[]
}

/** One possible explanation the system offered, and what would settle it. */
export interface NarrativeExplanation {
  explanation: string
  /** The documents or facts that would confirm or eliminate it, one each. */
  settledBy: string[]
}

/** The system's reading of an issue, in the parts it was written in. */
export interface NarrativeReading {
  explanations: NarrativeExplanation[]
  askFirst: string
}

export interface Narrative {
  kind: string; content: string; model: string; target: string; promptVersion: string
  /** `content` in its parts, where it reads as a hypothesis does; null where
      it does not, and the screen shows the text as written. */
  reading: NarrativeReading | null
}

/** One provision of the regulations, as the corpus holds it. */
export interface IssueProvision {
  citationId: string
  /** The article as the corpus writes it. */
  article: string
  /** Its own heading, where the corpus gives it one. */
  title: string
  document: string
  extract: string
  effectiveFrom: string
  effectiveTo: string
}

/**
 * Which provision an issue rests on, and what the search returned for it.
 *
 * `provisions` founds the issue - read against it and found to impose the
 * requirement it tests, or recorded by a person. `retrieved` is what the
 * search returned and was read against it: passages an auditor can read for
 * themselves, which may govern the issue or may only share its vocabulary.
 * Only the first is an article the issue rests on.
 */
export interface IssueBasis {
  established: boolean
  /** RETRIEVED, DECLARED, AUDITOR or NOT_ESTABLISHED. */
  source: string
  verdict: string
  articles: string[]
  requirement: string
  reason: string
  provisions: IssueProvision[]
  retrieved: IssueProvision[]
}

export interface Citation {
  sourceDocument: string; article: string; extract: string
  relevance: string; applicability: Applicability; corpusName: string
  /** Enough to resolve the citation back to a specific passage of a version. */
  corpusVersion: string; language: string; paragraph: string
  /**
   * The corpus's own identifier for the passage. Stable across re-ingestion,
   * so a citation recorded today still resolves later; empty for citations
   * recorded before the corpus existed.
   */
  citationId: string
}

export interface FlagDetail {
  row: FlagRow; observation: string; whyFlagged: string; recommendedStep: string
  evidenceAvailable: string[]; evidenceMissing: string[]
  supporting: RuleResult[]; exceptions: RuleExceptionRow[]
  reconciliation: Reconciliation | null; narratives: Narrative[]; citations: Citation[]
  decision: Record<string, string> | null
  /** The provision this issue rests on, or what the search returned for it and
      why none was established. */
  basis: IssueBasis | null
}

/** Where an issue stands. The last two require a recorded auditor decision. */
export type IssueOutcome =
  | 'PROPOSED_FINDING' | 'CLEARED_ISSUE' | 'OUTSTANDING_ISSUE'
  | 'CONFIRMED_FINDING' | 'NO_FINDING'

/** What the engine would do about it. Advice, in its own vocabulary. */
export type RecommendedOutcome = 'PROPOSE_FINDING' | 'CLEAR_ISSUE' | 'MORE_EVIDENCE_REQUIRED'

/** One request made about an issue, and how far the answer got. */
export interface EvidenceSeen {
  kindLabel: string; responseState: ResponseState; status: string
  missing: string[]; reason: string
}

/** One issue, seen again after the evidence came back. */
export interface Reassessment {
  flagId: string; flagCode: string; title: string
  previousStatus: string; transition: string; firstSeen: boolean
  recordsBefore: number; recordsAfter: number
  amountBefore: string | null; amountAfter: string | null; amountCleared: string | null
  whatChanged: string
  evidence: EvidenceSeen[]; stillMissing: string[]
  /** Empty until a model is connected. Never produced in Python. */
  alternativeExplanations: string[]
  recommended: RecommendedOutcome; outcome: IssueOutcome
  decidedBy: string; settledByAuditor: boolean
  /**
   * Which of the four actions the engine would take, and why. Advice: every
   * action stays available whatever this says. AWAIT_REPLY marks none of them,
   * which is the honest answer on an issue already asked about.
   */
  recommendedAction: RecommendedAction
  recommendedBecause: string
  /** Named only where the recommendation is to ask for a document. */
  recommendedDocumentKind: string | null
}

/** What the engine would do about an issue. Advice, never a decision. */
export type RecommendedAction =
  | 'CONFIRM_FINDING' | 'NOT_A_FINDING'
  | 'ASK_FOR_DOCUMENT' | 'ASK_FOR_INFORMATION'
  | 'AWAIT_REPLY'

/** The two shapes one item on a request to the taxpayer can take. */
export type AskKind = 'DOCUMENT' | 'INFORMATION'

/** One issue nobody has said anything about yet. */
export interface UndecidedIssue {
  flagId: string; flagCode: string; title: string; severity: Severity
}

/** How far the auditor has got, and what a letter would carry if sent now. */
export interface ReviewStatus {
  total: number; decided: number
  confirmed: number; notFindings: number; awaitingTaxpayer: number
  /** Named, not counted: "four are undecided" sends an auditor back through
   *  twenty-one cards looking for them. */
  undecided: UndecidedIssue[]
  pendingDocuments: number; pendingQuestions: number
  canComplete: boolean; blockedReason: string
  /**
   * What is still waiting elsewhere on the case - the reading queues, and a
   * worksheet nobody has named.
   *
   * Carried on the review because the letter is the case's one letter and it
   * goes out from wherever the auditor is standing. None of it blocks: these
   * are settled by the auditor rather than owed by them, and a letter that
   * waited for every queue would never be sent on a case with a long chart.
   */
  outstanding: Outstanding[]
}

/** What finishing the review produced. */
export interface ReviewCompleted {
  status: ReviewStatus
  /** Null where the review asked for nothing, which is not a failure. */
  correspondenceId: string | null
  requestNumber: string; itemsDrafted: number
}

/** What an ask became, and how many are now waiting to go out together. */
export interface IssueAsk {
  requestItemId: string; requestNumber: string
  askKind: AskKind; documentKind: string | null; question: string
  pendingItems: number
}

export interface FlagsView {
  roundNumber: number | null; flags: FlagRow[]; counts: Record<string, number>
  reassessments: Reassessment[]
}

export interface SampleItem {
  reference: string; amount: string | null; vatAmount: string | null
  selectionReason: string; rank: number
}

/** One open issue a request would help settle, and how much of it it reaches. */
export interface RecommendationIssue {
  flagCode: string; flagTitle: string; covers: number
}

/** One auditor change to a proposed request, with what it replaced. */
export interface RecommendationEdit {
  at: string; by: string
  changes: { field: string; before: string; after: string }[]
}

/** What is being asked for, narrowly enough to be actionable. */
export interface RecommendationScope {
  transactionRefs?: string[]; counterparties?: string[]
  populationCount?: number; samplingMethod?: string; samplingCriteria?: string[]
  /** The return's lines this document lets be tested, where the return asked for it. */
  populations?: Omit<ReturnPopulation, 'needs'>[]
  period?: { from: string | null; to: string | null }
  /** Set where the investigation judged the document not required on this case. */
  setAside?: { why: string; by: string }
  /** Set where the investigation moved the priority, with what it was. */
  priorityChange?: { from: string; to: string; why: string }
}

export interface Recommendation {
  id: string; documentKind: string; kindLabel: string; flagCode: string; flagTitle: string
  proves: string; rationale: string
  /** What decision becomes possible if the evidence is sufficient. */
  expectedResolution: string
  /** What the case already holds that bears on this. Set where a request was withheld. */
  evidenceHeld: string
  /** The auditor's narrowing or widening of the ask, in their own words. */
  scopeNote: string
  scope: RecommendationScope
  /** Every issue this serves. More than one means candidates were consolidated. */
  issues: RecommendationIssue[]
  edits: RecommendationEdit[]
  populationCount: number; populationValue: string | null
  sampleCount: number; sampleValue: string | null
  samplingMethod: string; samplingCriteria: string[]
  priority: Priority; status: RecommendationStatus; origin: string
  auditorComment: string; samples: SampleItem[]
}

/** One document the taxpayer sent against one request item. */
export interface Submission {
  id: string; documentId: string; filename: string; receivedAt: string
  sufficiency: 'PENDING_REVIEW' | 'SUFFICIENT' | 'INSUFFICIENT'
  reviewedBy: string | null; reviewNote: string
}

/** What was asked for against what has actually come back. */
export interface RequestProgress {
  asked: number; received: number; sufficient: number; insufficient: number
  outstanding: number; withdrawn: number; awaitingReview: number
}

/** Did it arrive, and does it reach what the request named. */
export type ResponseState = 'NOT_RECEIVED' | 'RECEIVED' | 'PARTIAL' | 'UNCLEAR'
/** Is it the kind of document asked for, and could it be read. */
export type ValidationState = 'PENDING' | 'VALID' | 'INVALID'

export interface RequestItem {
  id: string; documentKind: string; kindLabel: string; description: string
  status: string; transactionRefs: string[]; receivedDocuments: string[]
  submissions: Submission[]; outstanding: boolean
  responseState: ResponseState; validationState: ValidationState
  /** The references asked for that nothing received reaches. */
  missingComponents: string[]
  matchReason: string; requiresAuditorReview: boolean
}

/** A document the taxpayer sent that answers no request item. */
export interface UnsolicitedDocument {
  documentId: string; filename: string; readAs: string[]
  receivedAt: string | null; parsed: boolean
}

export interface TaxpayerRequest {
  id: string; requestNumber: string; status: RequestStatus; createdAt: string
  sentAt: string | null; dueAt: string | null; closedAt: string | null; overdue: boolean
  items: RequestItem[]; relatedFlags: string[]; progress: RequestProgress
}

export interface EvidenceView {
  roundNumber: number | null; recommendations: Recommendation[]; requests: TaxpayerRequest[]
  unsolicited: UnsolicitedDocument[]
  /** "Planning" or "Round n"; empty where no round has run. */
  roundLabel: string
  planning: boolean
  /** What the return declares, line by line, and the evidence each line needs, as the round saw it. */
  assessment: ReturnAssessment | Record<string, never>
}

/** Where the case stands on one document a population of the return needs. */
export type NeedState = 'HELD' | 'OUTSTANDING' | 'TO_REQUEST' | 'BELOW_THRESHOLD' | 'SET_ASIDE'

export interface PopulationNeed {
  document: string; label: string
  /** The audit procedure the document lets run. */
  procedure: string
  state: NeedState
  /** Why it stands where it does: held, asked for in which request, below threshold. */
  note: string
  /** Whether the investigator weighed this dependency, and what it said. */
  weighed: boolean; why: string
  /** Proposed by the investigation for this line, where no dependency names it. */
  added?: boolean
  /** A priority the investigation gave it, with the reason in `why`. */
  priority?: Priority
}

/** One line of the return - or one fact about the position - with the tax that turns on it. */
export interface ReturnPopulation {
  key: string; box: string; line: string; label: string
  treatment: string; treatmentLabel: string
  amount: string | null; vat: string | null; adjustment: string | null
  atStake: string; atStakeBasis: string
  /** Null below the planning threshold, where nothing is asked for. */
  priority: Priority | null
  priorityReason: string
  needs: PopulationNeed[]
}

export interface ReturnAssessment {
  materiality: string; materialityBasis: string
  populations: ReturnPopulation[]
  /** Lines the return states as nil: nothing to evidence. */
  nil: string[]
  /** Rows the return states that no box on the form matched. */
  notRead: string[]
  /** False where the return was read before its lines were kept apart. */
  linesKept: boolean
  /** What the investigator made of the dependencies, or why it did not weigh them. */
  weighing?: { weighed: boolean; note: string }
}

export interface RegulatoryEntry {
  flagCode: string; flagTitle: string; factsEstablished: string[]; potentialTreatment: string
  conditions: string[]; evidenceAvailable: string[]; evidenceMissing: string[]
  citations: Citation[]; applicability: Applicability
}

export interface RegulatoryView {
  roundNumber: number | null; corpusLoaded: boolean; corpusName: string | null; entries: RegulatoryEntry[]
}

export interface AssessmentIssue {
  flagId: string; flagCode: string; title: string; severity: Severity; status: FlagStatus
  observation: string; investigationPerformed: string[]; reconciliation: Reconciliation | null
  evidenceRequested: string[]; evidenceReceived: string[]
  remainingDifference: string | null; vatImpact: string | null
  regulatory: Citation[]; aiAssessment: string | null; decision: Record<string, string> | null
}

export interface AssessmentView {
  roundNumber: number | null; materiality: Record<string, string>; issues: AssessmentIssue[]
  findings: Record<string, string>[]; confirmedVatImpact: string | null
}

export interface TimelineEntry {
  id: string; roundNumber: number | null; eventType: string; title: string
  /**
   * Whatever the event recorded about itself. Open, because what a document
   * upload records is not what a regulatory sweep records.
   *
   * `unknown`, not `string | number`. It was declared as scalars and the
   * events have always carried nested values - a list of the sheets a workbook
   * held, the guard's verdict on a drafted letter - so the screen printed
   * `[object Object]` where the truth was one string interpolation away. A
   * type that promises more than the wire delivers is how that goes unnoticed.
   */
  detail: Record<string, unknown>; actor: string; occurredAt: string
}

/* -------------------------------------------------- taxpayer correspondence */
export type CorrespondenceKind =
  | 'INFORMATION_REQUEST'
  | 'FOLLOW_UP_REQUEST'
  /** Documents the investigation turned out to need. Not a chase: the opening
      request had no reason to ask for these, so nothing here is outstanding. */
  | 'ADDITIONAL_REQUEST'
  /** A chase that has stopped being gentle: it says what happens if nothing
      arrives and quotes the obligation to cooperate. */
  | 'ESCALATION'
  /** The same, addressed past the correspondence to an officer of the company.
      Its own kind because "has anybody written to the chief executive" is the
      question a sent list gets scanned for. */
  | 'EXECUTIVE_ESCALATION'
  /** A notice about the taxpayer meant for publication rather than for them.
      Drafted and approved here; marked sent once somebody has published it,
      which this platform does not do and does not claim to. */
  | 'PUBLIC_NOTICE'
  | 'FINDINGS_COMMUNICATION'

/** One request a public notice would rest on, and what went out chasing it. */
export interface NoticeRequestRow {
  requestNumber: string
  sentOn: string | null
  itemsAsked: number
  itemsOutstanding: number
  /** The rung's name and the day it was sent, in order. */
  letters: [string, string][]
  decided: boolean
}

/** That a decision on one request's silence was recorded, and when. */
export interface NoticeBasisRow {
  requestNumber: string
  decidedOn: string | null
  decidedBy: string
}

/**
 * What a notice about this taxpayer could rest on, before one is composed.
 *
 * Answered whether or not one may be composed. A screen told only "not yet"
 * cannot say how far the case has got, and the list of requests with no
 * decision against them is what says how to get there.
 */
export interface PublicNoticeProspect {
  available: boolean
  reason: string
  requests: NoticeRequestRow[]
  basis: NoticeBasisRow[]
  undecided: string[]
  alreadyDrafted: number
  alreadyPublished: number
}

export type CorrespondenceState =
  | 'DRAFT' | 'IN_REVIEW' | 'APPROVED'
  /** Already sent, and recorded here afterwards. The platform sends nothing. */
  | 'SENT'
  | 'SUPERSEDED'

/** Composed by the platform, or recorded by the auditor after they sent it. */
export type CorrespondenceOrigin = 'COMPOSED' | 'RECORDED'

/** One workbook that went out with a letter. */
export interface CorrespondenceAttachment {
  documentId: string
  filename: string
  sizeBytes: number
  /** The tabs it holds. An outbound file is stored, never parsed. */
  sheetNames: string[]
  note: string
  uploadedAt: string
}

export interface Correspondence {
  id: string
  kind: CorrespondenceKind
  kindLabel: string
  status: CorrespondenceState
  origin: CorrespondenceOrigin
  /** Who it went to, and when. Both empty on a draft nobody has sent. */
  recipient: string
  sentAt: string | null
  attachments: CorrespondenceAttachment[]
  version: number
  roundNumber: number | null
  subject: string
  body: string
  /** The draft as first composed, so auditor edits stay visible. */
  generatedBody: string
  dueAt: string | null
  auditorEdited: boolean
  approvedBy: string
  approvedAt: string | null
  requestId: string | null
  requestNumber: string
  outcomeId: string | null
  provenance: Record<string, unknown>
  /** Internal only: the flags the request behind this letter relates to. */
  relatedFlags: string[]
  createdAt: string
  updatedAt: string
}

export interface CorrespondenceView {
  items: Correspondence[]
}

/** The email in the box, in Arabic - or why there is none. Nothing is stored. */
export interface EmailTranslation {
  translated: boolean
  arabic: string
  /** Why nothing was translated: no model, or a figure that did not come back as written. */
  reason: string
}

/* ------------------------------------------------------ investigation outcome */
export type OutcomeState = 'IN_PROGRESS' | 'READY_FOR_FINALIZATION' | 'FINALIZED' | 'SUPERSEDED'

/**
 * Which route a finding took onto the file.
 *
 * Both are the auditor's - nothing here is written by the engine - but they are
 * not the same claim. One was confirmed from a check that measured a
 * population; the other the auditor wrote themselves, about something the
 * rulebook does not look for. The screen says which, because only the first has
 * a rule and a figure standing behind it.
 */
export type FindingOrigin = 'SYSTEM_CONFIRMED' | 'AUDITOR_ADDED' | 'INVESTIGATION_CONFIRMED'

/** How settled a finding is. Only CONFIRMED reaches the report. */
export type FindingStatus = 'POTENTIAL_ISSUE' | 'CONFIRMED' | 'REQUIRES_FURTHER_INVESTIGATION'

/** A document already on the case that a finding cites. Never an upload. */
export interface FindingAttachment {
  documentId: string
  filename: string
  sizeBytes: number
  note: string
  uploadedAt: string
}

export interface Finding {
  id: string
  /** Both empty on an auditor-added finding: there is no flag behind it. */
  flagId: string | null
  flagCode: string
  origin: FindingOrigin
  status: FindingStatus
  statusLabel: string
  roundNumber: number
  title: string
  statement: string
  rationale: string
  category: string | null
  periodFrom: string | null
  periodTo: string | null
  relatedReference: string
  /** The check it was confirmed from, where it came from one. Shown as where
   *  it came from; the finding cites its article, never this. */
  sourceCheck: string
  relatedDocumentId: string | null
  amount: string | null
  vatImpact: string | null
  regulatoryReference: string
  regulationVersionId: string | null
  regulationArticle: string
  supportingEvidence: string[]
  attachments: FindingAttachment[]
  auditorComment: string
  auditorEdited: boolean
  createdBy: string
  updatedAt: string
}

/** What the auditor fills in on the Add finding form. */
export interface FindingDraft {
  title: string
  statement: string
  status: FindingStatus
  category: string | null
  rationale: string
  amount: string | null
  vatImpact: string | null
  periodFrom: string | null
  periodTo: string | null
  relatedReference: string
  relatedDocumentId: string | null
  regulatoryReference: string
  regulationVersionId: string | null
  regulationArticle: string
  supportingEvidence: string[]
  attachmentDocumentIds: string[]
  auditorComment: string
  /** The check this finding is confirmed from, where it is one. Provenance,
   *  and the key the server reads the check's recorded article by - never
   *  what the finding cites, which is the article itself. */
  checkCode?: string
}

export interface OutcomeCounters {
  openFlags: number
  resolvedFlags: number
  findings: number
  outstandingEvidence: number
  potentialVatImpact: string | null
  confirmedVatImpact: string | null
  investigationRounds: number
}

export interface ReconciliationSummaryRow {
  kind: string
  label: string
  declared: string | null
  reconstructed: string | null
  explained: string | null
  unexplained: string | null
  /** True only where the comparison concluded with nothing open. */
  reconciles: boolean
  status: string
  /** Why it did not conclude, where it did not. */
  blockedBy: string
}

export interface FinalizeWarning {
  code: string
  message: string
  count: number
}

/**
 * A reason finalizing is refused rather than merely questioned.
 *
 * The way past one is to deal with the exception it names - correct it and mark
 * it resolved, or accept it with a reason - not to acknowledge it here.
 */
export interface FinalizeBlocker {
  code: string
  message: string
  count: number
  /** What to open to clear it. */
  ruleIds: string[]
}

export interface OutcomeVersion {
  version: number
  status: string
  roundNumber: number
  finalizedBy: string
  finalizedAt: string | null
  reopenedAt: string | null
  reopenedReason: string
  unresolvedCount: number
  findings: number
}

export interface OutcomeView {
  status: OutcomeState
  statusLabel: string
  version: number
  roundNumber: number | null
  materiality: Record<string, string>
  counters: OutcomeCounters
  investigationPerformed: string[]
  reconciliationSummary: ReconciliationSummaryRow[]
  issues: AssessmentIssue[]
  resolvedIssues: AssessmentIssue[]
  unresolvedIssues: AssessmentIssue[]
  findings: Finding[]
  /** The same issues under the five-state vocabulary, worst first. */
  outcomes: Reassessment[]
  regulatorySummary: string[]
  evidenceReviewed: string[]
  warnings: FinalizeWarning[]
  /** Hard stops. Non-empty means canFinalize is false. */
  blockers: FinalizeBlocker[]
  canFinalize: boolean
  finalizedBy: string
  finalizedAt: string | null
  history: OutcomeVersion[]
}

/* -------------------------------------------------------------- completeness */

/** Where the knowledge that something was asked for came from. */
export type AskSource = 'REQUEST_ITEM' | 'EMAIL' | 'TEMPLATE'

/** Where one ask stands. The last two are the pair that earns its place: one
 *  is a defect the taxpayer must fix, the other is the check saying it cannot
 *  decide, and a chase written from the second should not have been sent. */
export type AskState =
  | 'RECEIVED'
  | 'MISSING'
  | 'INCOMPLETE'
  | 'NEEDS_REVIEW'
  /** Settled by what the taxpayer wrote rather than by a file. Only ever
   *  reached by an ask no document would have answered. */
  | 'ANSWERED_IN_REPLY'

/** What the reply does about one ask, as the reply's own words show it.
 *  Never a judgement about whether the answer is a good one. */
export type ReplyStance = 'ANSWERED' | 'SENDING' | 'WITHHELD' | 'ADDRESSED'

/** Something the taxpayer's reply raised that answers no ask.
 *  It settles nothing and moves nothing - it is shown, and that is all. */
export interface ReplyNote {
  note: string
  /** Their own words, verified against the reply before storage. */
  quote: string
}

export interface ReplyAnswer {
  stance: ReplyStance
  stanceLabel: string
  /** The taxpayer's own words, verified against the reply and confirmed. */
  quote: string
  /** The subject line of the reply it was read from. */
  letter: string
}

export interface AskedItem {
  source: AskSource
  sourceLabel: string
  documentKind: string | null
  documentLabel: string
  what: string
  /** For an emailed ask, the words it was read from - verbatim, and verified
   *  against the email before it reached here. */
  quote: string
  origin: string
  answeredBy: string[]
  arrived: boolean
  state: AskState
  stateLabel: string
  /** This ask's handle, so a difference can be shown on its own row. */
  key: string
  /** Whether the columns of what arrived were compared against anything.
   *
   *  False is the common case and is not a defect - shape can only be checked
   *  where a blank schedule went out. Shown explicitly, because an empty shape
   *  cell looks exactly like a file that came back perfect. */
  shapeChecked: boolean
  /**
   * What they were compared against: 'TEMPLATE', 'SCHEMA' or 'NONE'.
   *
   * Part of the verdict, not decoration. Only a file measured against the blank
   * schedule that went out can be called unchanged; one measured against the
   * canonical fields is making the weaker claim that the analysis can read it.
   */
  shapeBasis: 'TEMPLATE' | 'SCHEMA' | 'NONE' 
  replies: ReplyAnswer[]
  /** The schedules that went out as the layout to return this in. How the
   *  document should come back, not a second thing asked for - so it is shown
   *  on the document's own row. */
  layouts: string[]
}

/** One difference between what was asked for and what came back. */
export interface CompletenessGap {
  code: string
  headline: string
  detail: string
  documentKind: string | null
  evidence: string[]
  /** The ask this is about - `AskedItem.key`. Empty where it belongs to no
   *  ask, which is what ARRIVED_UNASKED means by definition. */
  askKey: string
}

/** What the comparison could read. Shown beside the result, never behind it. */
export interface CompletenessBasis {
  lettersRecorded: number
  /** Confirmed by an auditor and used in the comparison below. */
  lettersConfirmed: number
  /** Recorded but not yet confirmed - either still on the review screen, or
   *  one no model could read at all. Either way, nothing in it is compared
   *  until an auditor confirms it. */
  lettersAwaitingReview: number
  lettersReason: string
  quotesDiscarded: number
  templatesSent: number
  templatesRead: number
  templatesUnreadable: string[]
  requestItems: number
  /** Items on a request drafted and not yet sent. Not compared - nobody has
   *  been asked for them - and reported so a draft is not invisible. */
  requestItemsNotSent: number
  documentsReceived: number
  /** Replies from the taxpayer on the record. */
  repliesRecorded: number
  /** Confirmed by an auditor, and so read onto the asks. */
  repliesConfirmed: number
  /** Recorded but not confirmed. Nothing in them reaches an ask. */
  repliesAwaitingReview: number
  repliesReason: string
}

export interface CompletenessView {
  asked: AskedItem[]
  gaps: CompletenessGap[]
  received: string[]
  basis: CompletenessBasis
  /** Confirmed answers naming an ask that is no longer on the list. Shown
   *  rather than dropped: an auditor confirmed these words. */
  unplacedReplies: ReplyAnswer[]
  /** What the taxpayer said that answered nothing anybody asked for. */
  notes: ReplyNote[]
  /** Set when there was nothing to compare. No gaps and no reason means the
   *  comparison ran and found none; a reason means it did not run. */
  notRun: string
}

/* ------------------------------------------------------- email ask review */

/** One thing a model's reading of an email said was asked for. */
export interface AskReadingItem {
  what: string
  /** The words it was read from, verified against the email before storage. */
  quote: string
  documentKind: string | null
  documentLabel: string
}

/**
 * A model's reading of one letter, and where it stands with the auditor.
 *
 * `proposedItems` is the model's own answer and never changes. `confirmedItems`
 * is null until an auditor confirms this letter, and is the only thing the
 * completeness comparison ever reads.
 */
export interface AskReading {
  correspondenceId: string
  subject: string
  sentAt: string | null
  read: boolean
  reason: string
  proposedItems: AskReadingItem[]
  discarded: number
  unclassified: number
  confirmed: boolean
  confirmedItems: AskReadingItem[] | null
  confirmedBy: string
  confirmedAt: string | null
}

/* ---------------------------------------------------- the taxpayer's reply */

/** One thing a model read the taxpayer's reply as saying about one ask. */
export interface ReplyReadingItem {
  /** The ask this points at - `AskedItem.key`. */
  ask: string
  /** The words of that ask, for a screen that has only this object. */
  askLabel: string
  stance: ReplyStance
  stanceLabel: string
  /** The words from the reply, verified against it before storage. */
  quote: string
  /**
   * Whether the case has moved past this line since it was read - a promise to
   * send a document that has since arrived. Not a claim the model misread it:
   * the reply said what it said, and then the file turned up. Such a line opens
   * unticked and says why, rather than being accepted by default.
   */
  overtaken: boolean
  /** Why, in the words the screen shows. Empty where nothing overtook it. */
  overtakenReason: string
}

/**
 * A model's reading of one reply, and where it stands with the auditor.
 *
 * The same gate as the outbound reading: `confirmedItems` is null until an
 * auditor confirms, and is the only thing the comparison ever reads.
 */
export interface ReplyReading {
  correspondenceId: string
  subject: string
  sender: string
  receivedAt: string | null
  read: boolean
  reason: string
  proposedItems: ReplyReadingItem[]
  /** Things it raised that answer no ask. */
  proposedNotes: ReplyNote[]
  discarded: number
  /** Items naming an ask that was never put to this taxpayer. */
  unmatched: number
  confirmed: boolean
  confirmedItems: ReplyReadingItem[] | null
  confirmedNotes: ReplyNote[] | null
  confirmedBy: string
  confirmedAt: string | null
}

/* ------------------------------------------------------------- audit report */
export type ReportState = 'DRAFT' | 'IN_REVIEW' | 'APPROVED' | 'SUPERSEDED'
export type BlockSource = 'POPULATED' | 'NEEDS_AUDITOR_INPUT' | 'AUDITOR_EDITED' | 'DRAFTED'

export interface ReportBlock {
  key: string
  label: string
  value: string
  source: BlockSource
  /** Where the value would have come from, as against `source`, which is the
      block's state. The penalty panel reads it to say whether this version's
      document actually carries the penalty. */
  fieldSource: string
  guidance: string
}

export interface ReportSection {
  key: string
  title: string
  guidance: string
  blocks: ReportBlock[]
}

export interface ReportTemplate {
  key: string
  name: string
  sourceFilename: string
  isDefault: boolean
  sectionCount: number
}

/**
 * A non-response decision as it was recorded, read back.
 *
 * Frozen at the moment it was taken - the outstanding list and the day count
 * are copies, not lookups - because the question the report answers is what
 * was outstanding *when the decision was made*. Only the fields the penalty
 * screen shows are named here; the row carries more.
 */
export interface Determination {
  id: string
  requestId: string
  daysElapsed: number
  treatmentLabel: string
  penaltyPosition: PenaltyPosition
  penaltyPositionLabel: string
  penaltyLimbLabel: string
  decidedBy: string
  decidedAt: string
}

export interface AuditReport {
  id: string
  outcomeId: string
  outcomeVersion: number
  templateKey: string
  templateName: string
  status: ReportState
  version: number
  sections: ReportSection[]
  traceability: Record<string, unknown>
  fieldsNeedingInput: number
  /** The penalty as the auditor set it before this version was generated.
      Carried on the version rather than looked up, so a file holding two
      drafts says what each of them stated. */
  penaltyPosition: PenaltyPosition
  /** A string, not a number. The column is Numeric(18,2) and a JS float would
      round the largest figures anybody enters, on a document that is signed. */
  penaltyAmount: string | null
  penaltyReason: string
  approvedBy: string
  approvedAt: string | null
  createdAt: string
  updatedAt: string
}

// ------------------------------------------------------------- investigation
/** Where the reason to look came from. The first two need no model at all. */
export type SignalOrigin =
  | 'DETERMINISTIC_EXCEPTION'
  | 'CROSS_DOCUMENT_OBSERVATION'
  | 'RECONCILIATION_DIFFERENCE'
  | 'DOCUMENT_READING'
  | 'REGULATORY_CONDITION'
  | 'ANALYTICAL_ENQUIRY'
  | 'CASE_INVESTIGATION'
  | 'AUDITOR_RAISED'

/** How far a question has got. The last two are an auditor's alone. */
export type HypothesisState =
  | 'PROPOSED'
  | 'TESTING'
  | 'SUPPORTED'
  | 'REFUTED'
  | 'UNRESOLVED'
  | 'CONFIRMED'
  | 'DISMISSED'

export type SpecialistRole =
  | 'INVESTIGATOR'
  | 'CHALLENGER'
  | 'EVIDENCE_REVIEWER'
  | 'VAT_LAWYER'

/** One specialist's answer, shown apart from the others on purpose. */
export interface Assessment {
  id: string
  specialist: SpecialistRole
  content: Record<string, unknown>
  accepted: boolean
  disposition: string
  modelRole: string
  adapter: string
  model: string
  promptVersion: string
  createdAt: string
}

/** Something read in a document's own text, with the words it came from. */
export interface EvidenceObservation {
  id: string
  locator: string
  reading: string
  quote: string
  verified: boolean
  bearing: 'FOR' | 'AGAINST' | 'NEUTRAL'
  createdAt: string
}

/**
 * One entry in a question's history, including the moves that were refused.
 *
 * `applied: false` is the one worth showing. A model that keeps proposing
 * conclusions it has not earned should be visible rather than merely blocked.
 */
export interface HypothesisMove {
  at: string
  actor: string
  fromState: string
  toState: string
  applied: boolean
  reason: string
}

/**
 * What the investigator found, for a question it opened.
 *
 * The three things that make a pattern a model reasoned its way to arguable:
 * what it rests on (each piece citing the look that measured it), the ordinary
 * explanations that would also fit, and what would tell them apart.
 */
export interface Investigated {
  title: string
  nature: string
  natureLabel: string
  statement: string
  evidence: { look: string; shows: string }[]
  alternatives: string[]
  wouldSettleIt: string
  documents: string[]
  atStake: string | null
  atStakeFrom: string
  looks: { ref: string; tool: string; arguments: Record<string, unknown>; why: string }[]
}

/** Something the investigator proposes asking the taxpayer for. A priority and
 *  a reason, never a confidence. Nothing is sent until the auditor adds it. */
export interface ProposedAsk {
  ask: string
  kind: string
  document: string | null
  why: string
  priority: string
}

/** What the investigator reported the last time it read the case as a whole. */
/** A fact that frames the case, with what shows it. Context, never an explanation. */
export interface FramingFact {
  fact: string
  evidence: { look: string; shows: string }[]
  /** The question it leads to, by the title the investigator gave it. */
  raises: string
}

/** A relationship the investigator proposed, as filed for the auditor. */
export interface ProposedRelationship {
  title: string
  question: string
  why: string
  measures: string
  key: string
  state: string
  /** False where the case already measured the same two sides. */
  new: boolean
}

export interface InvestigatorReport {
  roundNumber: number | null
  status: string
  summary: string
  context: FramingFact[]
  relationships: ProposedRelationship[]
  requests: ProposedAsk[]
  hypotheses: number
  looks: number
  declined: string
  standIn: boolean
  withheld: number
  withheldBecause: string
  model: string
  finishedAt: string | null
}

export interface Hypothesis {
  id: string
  origin: SignalOrigin
  signalKey: string
  signalStatement: string
  signalRefs: string[]
  /** What the signal carried. Open, because a rule, a provision and a reading
      of the descriptions each record different things. */
  detail: Record<string, string>
  /** What the investigator found, where it opened this question. */
  investigated: Investigated | null
  flagId: string | null
  openedRound: number

  statement: string
  prediction: string
  state: HypothesisState
  stateReason: string

  evidenceGrade: EvidenceGrade | null
  gradeReason: string
  wouldSettleIt: string[]
  amountAtStake: string | null
  priority: 'CRITICAL' | 'HIGH' | 'MEDIUM' | 'LOW' | null
  priorityReason: string

  /** True where the question stands on arithmetic alone. */
  measured: boolean
  history: HypothesisMove[]
  assessments: Assessment[]
  observations: EvidenceObservation[]

  createdBy: string
  createdAt: string
  settledAt: string | null
  settledBy: string
}

export interface InvestigationView {
  hypotheses: Hypothesis[]
  counts: Record<string, number>
  signalsOpen: number
  /**
   * How many signals the materiality threshold held back, and what it was.
   *
   * Shown rather than simply removed. The assessment has always dropped what
   * is below materiality; the panel beside it never did, so one screen judged
   * a small difference not worth a finding while the other asked the auditor
   * about it. Both now use the same threshold - and a list shortened in
   * silence cannot be told from a file that had less to say, so the number
   * that was taken away is stated beside the number that is shown.
   */
  signalsImmaterial: number
  materialityThreshold: string
  unavailableReason: string | null
  note: string
  /**
   * Whether the reading that happens beyond the checks has run on this case.
   *
   * An empty list means one of two opposite things - nothing has looked yet, or
   * it looked and raised nothing - and the panel cannot tell the auditor which
   * without being told.
   */
  readBeyondTheChecks: boolean
  /** What the investigator reported when it last read the case as a whole. */
  investigator: InvestigatorReport | null
}


/** One part of a credit the auditor divided, and what it was placed as. */
export interface ReceiptPart {
  amount: string
  /** ENGAGES / NOT_ENGAGED / EXCLUDED / UNCLEAR - a reading's answers. */
  label: string
  excludedUnder: string
  excludedUnderLabel: string
  engagedUnder: string
  engagedUnderLabel: string
  /** The account a part claimed as an inter-account transfer came from. It is
   *  checked against the accounts established as the taxpayer's, as a
   *  reading's is: the claim is no stronger for being split. */
  accountReference: string
  reason: string
}

/** One credit carrying a wording, with the parts it was divided into, if any. */
export interface ReceiptLine {
  rowId: string
  rowNumber: number
  date: string
  amount: string
  parts: ReceiptPart[]
}

export interface ReceiptLinesView {
  key: string
  lines: ReceiptLine[]
}

/** One distinct bank wording, and what it was read as. */
export interface ReceiptWording {
  key: string
  wording: string
  /** How many credits carry this wording. */
  lines: number
  /** What those credits come to. Python's, never the model's. */
  amount: string
  /** ENGAGES / NOT_ENGAGED / EXCLUDED / UNCLEAR, or empty where unread. */
  label: string
  reason: string
  confirmed: boolean
  /** The account the wording names, copied from it. Empty where it names none. */
  namesAccount: string
  /** Whether that account is one somebody has established as the taxpayer's.
   *  False on a named account nobody has: the claim of an internal transfer
   *  then rests on the description alone, which the taxpayer wrote. */
  accountEstablished: boolean
  /** Which of rule 22's exclusions took it out, where one did. Empty on a
   *  wording that engages, one nobody could decide, and one filed under
   *  nothing - which is a real answer and not a missing one. */
  excludedUnder: string
  /** What that exclusion reads as. Empty where it is filed under nothing. */
  excludedUnderLabel: string
  /** Whether rule 22 states that exclusion in its own text. It names three;
   *  taking money out under anything else is a judgement the rule does not
   *  make, and an auditor should see which of the two they are agreeing. */
  exclusionStated: boolean
  /** Which business it was a supply of, where it is one: IN_THE_TRADE or
   *  OUTSIDE_THE_TRADE, or empty where nobody has said. Both stay in the
   *  comparison; the second is what a return declaring no exempt supply is
   *  asked about. */
  engagedUnder: string
  /** What that reads as. Empty where nobody has said. */
  engagedUnderLabel: string
  /** Lines carrying this wording that the auditor divided, and so placed part
   *  by part rather than by this reading. */
  dividedLines: number
  /**
   * The party the wording names, where it names one rather than an account.
   *
   * "تحويل داخلي من ABC" says a transfer was internal to the bank and names
   * who sent it. Internal to a bank is not the same as internal to one
   * taxpayer's accounts - a transfer inside one bank is still internal when it
   * lands in somebody else's account there - so the word decides nothing and
   * this is what has to be checked.
   */
  counterpartyNamed: string
  /** ESTABLISHED / NOT_ESTABLISHED / UNKNOWN. The third is a line that named
   *  nobody, which is not a weaker version of the second. */
  ownership: string
  /** Why, in a sentence written in Python from what was looked for. Names the
   *  holder the statement's own header gives, where it gives one. */
  ownershipBasis: string
  /** An established name this one is close to. A question for the auditor and
   *  never an answer: a similarity score that took a deposit out of the
   *  comparison would be the keyword defect with an extra decimal place. */
  ownershipResembles: string
  /** Whether the exclusion is backed by anything. False keeps the deposit out
   *  of the exclusion: it is not taken out of the comparison on the
   *  taxpayer's own word, and it is not counted as a receipt either. */
  exclusionSupported: boolean
  /** Where rule 22's comparison puts these credits, from the same function
   *  the comparison uses: COMPARABLE, EXCLUDED, or UNPLACED while what they
   *  are has not been established. What the row's label has to agree with. */
  placedAs: 'COMPARABLE' | 'EXCLUDED' | 'UNPLACED' | string
}


/**
 * What is waiting on the auditor, by queue.
 *
 * Carried on the summary rather than read off each panel, because each panel
 * drew its own count and drew it nowhere else - so the only way to learn that
 * sixty-seven descriptions were waiting was to scroll to the panel holding
 * them. The checks behind these report NOT_RUN for as long as the queue goes
 * unworked, which reads on the screen as a limitation of the file rather than
 * as a task nobody has been given.
 */
/**
 * One rule that reaches its answer by reading the file's own words.
 *
 * The auditor knows these by number - rule 15, rule 22 - and by the article
 * behind them. The platform knows them by a question key and a rule code, and
 * until this existed it showed neither: a panel headed "What was bought" with
 * three buttons and no statement of what rule it served, what the criterion
 * was, or what pressing a button would produce.
 */
export interface ReadingRule {
  /** The auditor's number for it, as the rule schedule writes it - or, on the
   *  two cards that are not rules, the code a route uses. */
  number: string
  /** Whether this is one of the schedule's rules and is cited by its number.
   *  False on the trial balance card and the card for imports stating no VAT. */
  numbered?: boolean
  title: string
  /**
   * What the schedule applies the rule to, in its own words.
   *
   * The column that tells two rules apart when their text does not. Rules 24
   * and 26 state the same test and the same action word for word and differ
   * only here - one is imports the border collected tax on, the other imports
   * cleared with the tax deferred to the return. Without it on screen the two
   * cards read as duplicates, and an auditor reasonably asks for one of them
   * to be deleted.
   */
  document: string
  /** The provision, transcribed from the rule schedule - never inferred. */
  instrument: string
  article: string
  /** The rule and what follows from it, in the schedule's own words. */
  ruleText: string
  action: string
  /** What the rule covers beyond what these readings settle. Empty where the
   *  reading is the whole rule - said out loud rather than left for an auditor
   *  to discover that a green card covered one of three tests. */
  caveat: string
  /** Which part of the file the card is about, in the words an auditor would
   *  use - the books, purchases, the bank, imports. What the Readings tab
   *  lists its work under. */
  area: string
  /** What the card asks, in a plain clause. The title is what a request and a
   *  letter call the check; this is what the screen lists it as. */
  heading: string
  /** What the auditor is asked to do here and what it is for, without the
   *  schedule's vocabulary. The schedule's own text is still carried above. */
  summary: string
  /** Every document its questions name, together. The ask at the foot of the
   *  card is about the rule rather than one of its populations, so what would
   *  settle it is what would settle any of them. */
  settledBy: DocumentKindOption[]
  questions: ReadingQuestion[]
}

/**
 * One thing a rule asks of its rows.
 *
 * A rule can ask more than one. Rules 24 and 26 state two consequences in a
 * single sentence - Article 50 blocks the input tax, Article 49 raises an
 * observation - and those are two questions of the same declarations with
 * different answers. One pile of buttons for both would have an auditor settle
 * two things with one press.
 */
export interface ReadingQuestion {
  /** The key a reading is stored under. Shared across rules on purpose: a
   *  wording agreed under rule 15 is agreed for rule 24 too. */
  key: string
  /** What this question asks, in a clause. */
  asking: string
  /** What it is put to, and the check that consumes the answers. */
  population: string
  feeds: string
  /**
   * Whether this question's reading is run by a service of its own rather than
   * by the generic reader.
   *
   * True for rule 22's deposits, which carry accounts and a regime the generic
   * runner knows nothing about. Said by the server so the screen does not keep
   * the same fact a second time: when it did, the populations block asked the
   * generic route to read rule 22, the route refused as it is built to, and the
   * refusal landed on the card as "Rule 22 asks no question under 'RULE-22'"
   * right under the card that had just stated the question.
   */
  readElsewhere: boolean
  /** Whether the rows are on this case, and why not where they are absent. */
  available: boolean
  unavailableReason: string
  /** Decisions outstanding, and decisions made. */
  awaiting: number
  settled: number
  answers: ReadingAnswer[]
  /**
   * The documents this check itself says would answer it.
   *
   * Declared by whoever wrote the check, not worked out here and not guessed
   * by a model: which document answers a question is a property of the
   * question, and the same for every taxpayer it is ever put to. The ask
   * control reads it so an auditor requesting evidence is shown the document
   * the check named, rather than a list of every kind the platform knows with
   * nothing chosen.
   *
   * Empty where the check declares none, and the picker is then what it
   * always was. A suggestion invented from the subject's words would be a
   * fabricated basis in a letter sent under a statutory process.
   */
  settledBy: DocumentKindOption[]
}

export interface ReadingAnswer {
  value: string
  label: string
  /** One clause: what this answer does to the check that consumes it. */
  effect: string
}

export interface ReadingsView {
  rules: ReadingRule[]
  /**
   * What each account in the trial balance is for, which five of the rules
   * stand behind: each reads the books by the role an auditor confirmed, so
   * until this is settled all five decline.
   *
   * Its own field, in the same shape, because it is worked exactly as a rule is
   * and is not one. The schedule holds twenty-seven rules; a card drawn among
   * them acquires a rule number in every place that cites one, and the platform
   * would be citing a rule nobody wrote. Its `instrument` and `article` are
   * empty, which is what says on the screen whose words these are.
   */
  classification: ReadingRule | null
  /**
   * The imports whose declarations state no VAT figure, asked rules 24 and
   * 26's questions on a card of their own because neither rule can take them.
   * Absent on a case holding none: the two rules already say on their own
   * faces where such a declaration goes.
   */
  unstatedImports?: ReadingRule | null
}

/** What approving one group of accounts did. */
export interface GroupApproved {
  group: string
  /** Accounts whose role this confirmed. */
  confirmed: number
  /** Readings this agreed. Fewer than the accounts wherever a naming repeats. */
  agreed: number
  /** Accounts with no role to confirm. They stay unclassified rather than
   *  inheriting the group's heading. */
  unplaced: number
  /** Rows the auditor took out of this decision themselves. */
  withheld: number
}

/**
 * What is waiting on the auditor, by queue.
 *
 * Carried on the summary rather than read off each panel, because each panel
 * drew its own count and drew it nowhere else - so the only way to learn that
 * sixty-seven descriptions were waiting was to scroll to the panel holding
 * them. The checks behind these report NOT_RUN for as long as the queue goes
 * unworked, which reads on the screen as a limitation of the file rather than
 * as a task nobody has been given.
 */
export interface PendingDecisions {
  purchaseDescriptions: number
  bankDeposits: number
  /**
   * Every reading queue on this case, the two above among them.
   *
   * What a screen adds up. Their sum used to be, which meant a case with four
   * purchase descriptions outstanding and a hundred and eighteen unclassified
   * accounts showed 4 - and the control that runs the investigation now states
   * this number before running, so an understated one is a reassurance the file
   * does not support.
   */
  readings: number
}

/** One check a round run now would report differently. */
export interface RoundChange {
  ruleCode: string
  ruleName: string
  /** What the round recorded. Carried beside what it would become, so the
   *  reader is not made to find the current figure elsewhere on the page and
   *  compare by eye - which is how a provisional number gets mistaken for a
   *  recorded one. */
  wasStatus: RuleStatus
  wasRecords: number
  wasVatImpact: string | null
  status: RuleStatus
  records: number
  vatImpact: string | null
}

/**
 * Readings settled since the round ran, and what taking them up would do.
 *
 * The other half of {@link PendingDecisions}. That one says how many decisions
 * are waiting on the auditor; this says how many the auditor has made that no
 * check has yet taken up - opposite states of one queue, and an auditor shown
 * the first without the second is told what is left and never that the rest
 * landed.
 *
 * Nothing here is a finding and nothing here is stored. The round remains the
 * only thing that produces either, which is why every field is named for what
 * it *would* be.
 */
export interface PendingRound {
  readingsSince: number
  /** Whether the comparison ran at all. Without it, "a round would change
   *  nothing" and "we did not look" are one empty list. */
  previewed: boolean
  changes: RoundChange[]
  /** Left out of `changes` for length. Silence about a cut reads as the whole
   *  list. */
  more: number
}

/** One distinct wording a rule's rows carry, and what it was read as. */
export interface ReadingWording {
  key: string
  wording: string
  /** How many of the rule's rows carry this wording. */
  lines: number
  /** What those rows come to, and the tax on them. Python's, never the
   *  model's - the reading says what a line is and the rows say what it cost. */
  amount: string
  vat: string
  /** ENGAGES / NOT_ENGAGED / EXCLUDED / UNCLEAR, or empty where unread. */
  label: string
  reason: string
  confirmed: boolean
}

/** What came of one attempt to read a population. */
export interface ReadingRun {
  /** READ, ANSWERED_NOTHING, NOTHING_TO_READ, NOTHING_OUTSTANDING or NO_MODEL. */
  outcome: string
  /** Why, in words an auditor can act on. Says which of the two faults NO_MODEL
   *  was: no model connected, or one that answered unreadably. */
  reason: string
  read: number
  outstanding: number
}

export interface ReadingWordingsView {
  wordings: ReadingWording[]
  /** Present only on the response to a read. Absent on a plain fetch, which
   *  asks for nothing and therefore has no attempt to report. */
  reading?: ReadingRun
  /** Whether a second pass would find anything to subdivide. Sent by the read
   *  so the caller knows to make that request rather than inferring it from
   *  the question key. */
  refines?: boolean
  /** Read and not yet agreed. The check counts none of these. */
  awaitingReview: number
  /** Not read at all. */
  unread: number
  /** Everything unsettled, under one number - unread and read-but-unagreed
   *  are two states of one thing: a decision the check needs and lacks. */
  notClassified: number
  lines: number
}

/** An account established as the taxpayer's, and on what basis. */
export interface TaxpayerBankAccount {
  reference: string
  /** STATEMENT (a statement on a case), AUDITOR (their word), TAXPAYER (a reply). */
  source: string
  label: string
}

/** The credit side of the bank, as the screen that settles it needs. */
/** What came of the last attempt to read this case's deposits. */
export interface ReceiptsLastRead {
  /** READ · NO_STATEMENT · NOTHING_OUTSTANDING · NO_MODEL · FAILED */
  outcome: string
  reason: string
  read: string
  at: string
}

export interface ReceiptsView {
  wordings: ReceiptWording[]
  /** Read and not yet agreed. These are what the comparisons wait on. */
  awaitingReview: number
  /** Not read at all. Neither included nor excluded - they widen the band. */
  unread: number
  accounts: TaxpayerBankAccount[]
  /** Accounts a reading named that nobody has established. One question. */
  unknownAccounts: string[]
  /**
   * Parties a reading named as the other side of an internal transfer that
   * nobody has established as the taxpayer. The counterparty half of
   * `unknownAccounts`, and one question rather than one per party.
   */
  unknownCounterparties: string[]
  /**
   * Those close enough to an established name to be worth asking about.
   *
   * A different question from the one above and asked of somebody else: the
   * unknown parties are for the taxpayer, and these are for the auditor, who
   * is the only one who can say that two spellings are one entity.
   */
  resemblingCounterparties: { named: string; resembles: string }[]
  /** Every name established as the taxpayer's, so a screen can say what the
   *  comparison was made against rather than only what failed it. */
  namesEstablished: string[]
  /**
   * Why the unread ones are unread. Null where nothing has ever tried, which
   * is its own answer: an unread wording used to look identical whether a
   * model had failed on it or nothing had asked yet.
   */
  lastRead: ReceiptsLastRead | null
}

/* ------------------------------------------- one page, six groups (option B) */

/**
 * A severity and the three measurements that produced it.
 *
 * `severity` is null where the item is not graded at all, which is NOT the same
 * as LOW and must never be drawn as one: a limit of the file and a check that
 * did not run are both ungraded, and both carry a reason instead. Rendering
 * `severity ?? 'LOW'` puts a property of somebody's export at the bottom of a
 * severity list, where it reads as "we looked and it was fine".
 */
export interface FindingGrade {
  severity: Severity | null
  band: 'MATERIAL' | 'MODERATE' | 'MINOR' | 'UNPRICED'
  certainty: 'ESTABLISHED' | 'INDICATED' | 'RAISED'
  /** The exposure as a percentage of net VAT, where the figure is tax. */
  share: string | null
  taxAtRisk: string | null
  coverage: string | null
  /** True where coverage held the grade below what the grid gave. */
  capped: boolean
  /**
   * What the check rested on that nobody settled. Set and graded, which is the
   * difference from `ungradedBecause`: the finding stands, and the certainty it
   * stands at is indicated rather than established.
   */
  restedOn: string[]
  /** True where that basis held the certainty below the rule family's own. */
  heldBack: boolean
  ungradedBecause: string
  /** One line per input, for the "why this is High" block. */
  because: string[]
}

/** The one action recommended, and the sentence that produced it. Advice only. */
export interface FindingAdvice {
  action: string
  because: string
  document: string
}

export interface FindingRows {
  kind: 'ROWS'
  columns: string[]
  rows: string[][]
  total: number
}

export interface FindingCorner {
  label: string
  figure: string | null
  source: string
}

export interface FindingEdge {
  left: string
  right: string
  difference: string | null
  explained: string
  within: boolean
  note: string
}

export interface FindingComparison {
  kind: 'COMPARISON'
  corners: FindingCorner[]
  edges: FindingEdge[]
  measures: string
  means: string
  explains: string[]
}

export interface FindingCoverage {
  kind: 'COVERAGE'
  reached: string | null
  lines: [string, string][]
  cost: [string, string][]
}

export interface FindingReading {
  kind: 'READING'
  asking: string
  population: string
  feeds: string
  /** What the schedule applies the rule to - see {@link ReadingRule.document}. */
  document: string
  article: string
  instrument: string
  awaiting: number
  settled: number
  answers: { value: string; label: string; effect: string }[]
  unavailableReason: string
}

export interface FindingEnquiry {
  kind: 'ENQUIRY'
  statement: string
  prediction: string
  legs: { stance: string; text: string }[]
  state: string
  stateReason: string
}

export interface FindingLimitation {
  kind: 'LIMITATION'
  statement: string
  consequence: string
  document: string
  covers: number
  suppresses: boolean
  qualifies: string[]
}

/** The middle block of the panel - the only part that changes with the group. */
export type FindingDetail =
  | FindingRows
  | FindingComparison
  | FindingCoverage
  | FindingReading
  | FindingEnquiry
  | FindingLimitation

export interface FindingItem {
  key: string
  source: string
  /** What it is, which is a different question from where it came from. */
  kind: 'SIGNAL' | 'FINDING' | 'OBSERVATION'
  state: 'TO_DECIDE' | 'ASKED' | 'DECIDED'
  title: string
  subtitle: string
  reference: string
  grade: FindingGrade
  advice: FindingAdvice | null
  /** What the item puts in question, whatever that figure measures. */
  atStake: string | null
  /**
   * What `atStake` is: 'tax', 'base' (the consideration the tax is charged on),
   * 'movement' (a balance in the books), or empty where whatever produced the
   * figure did not say. Only a tax figure is read as a share of net VAT.
   */
  measures: string
  settlesIt: string[]
  /**
   * What the check behind this read that nobody had settled.
   *
   * Not the same thing as a limit of the file, and the panel keeps them apart.
   * A limitation means the finding says nothing about the taxpayer; this means
   * the finding stands and what it stands on is a reading rather than an answer
   * somebody gave - so the thing to do is settle the reading or ask, never
   * confirm.
   */
  restedOn: string[]
  documents: string[]
  /**
   * The middle block of the panel, discriminated on its own `kind`.
   *
   * Called `shows` and not `detail` because `detail` is one of the API
   * client's opaque keys - its inner keys are deliberately left in snake case,
   * so a field with that name would arrive half-converted and render blanks
   * without anything throwing.
   */
  shows: FindingDetail | null
}

export interface FindingGroup {
  source: string
  label: string
  blurb: string
  items: FindingItem[]
  taxAtRisk: string
}

export interface FindingsPage {
  roundNumber: number | null
  /** The denominator every exposure share is read against, or null. */
  netVat: string | null
  groups: FindingGroup[]
  taxAtRisk: string
  counts: Record<string, number>
}


/* ---------------------------------- readings, grouped into populations ---- */

/**
 * One transaction under a group, with everything its trace needs.
 *
 * Every field the audit trail asks to be traceable about a row: what it is in
 * the file, what the reading said about it, and what the auditor did with it.
 * A screen showing the classification without the source row would be a
 * conclusion nobody could check against the document it came from.
 */
export interface GroupMember {
  rowId: string | null
  /** Which table it came from. A row id alone is ambiguous across tables. */
  sourceKind: string
  /** What the file calls it - an invoice number, or the statement's row. */
  reference: string
  occurredOn: string | null
  counterparty: string
  description: string
  amount: string
  tax: string
  /** The wording whose reading placed it here. Empty where the grouping is not
   *  by wording - the counterparty question groups by the party. */
  wordingKey: string
  /** Why the reading put it here, in the reader's words. */
  reason: string
  /** What the auditor decided about this transaction, where they worked the
   *  group row by row. Empty on a row nobody has answered - which is not the
   *  same as one answered 'could not determine': the first is work not
   *  started, the second is work finished that needs the taxpayer. */
  verdict: string
  /**
   * The auditor's answer about this row, which is not the reading's answer
   * about the words. Taking a row out removes it from the decision and from
   * the figures; it does not claim the description means something else.
   */
  excludedByAuditor: boolean
  exclusionReason: string
  movedFrom: string
  /** The chart of accounts only: the role the account sits under - the one an
   *  auditor confirmed, or else the one its reading names - and whether an
   *  auditor has confirmed it. Empty on every other question. */
  role: string
  roleConfirmed: boolean
  /** What the reading behind this row answered - ENGAGES, NOT_ENGAGED,
   *  EXCLUDED or UNCLEAR - and empty where nothing has read it. */
  label: string
  /** Whether an auditor has agreed that reading. Per row, so a group with a
   *  row taken out is settled once the rows still in it are. */
  settled: boolean
}

/** One role an account can be given, and the group that files it under. */
export interface RoleChoice {
  value: string
  label: string
  describes: string
  group: string
  groupLabel: string
}

/** One population under one question, and what the auditor may do with it. */
export interface ReadingGroup {
  /** The group this one divides, where it divides one. Empty on a group that
   *  stands on its own. A child carries its parent's citation rather than one
   *  of its own - 'gifts' is not a limb of Article 50, and the limb is what
   *  reaches the expenditure. */
  parent: string
  /** What the auditor has decided across this population, keyed by verdict.
   *  Only what somebody answered: a row nobody reached is absent rather than
   *  counted, so a residual reached by subtraction cannot read as an answer. */
  tally: Record<string, number>
  /** Transactions carrying a verdict, however the auditor reached it. */
  answered: number
  /**
   * Rows whose reading an auditor has agreed.
   *
   * Distinct from `answered`, which counts the rows they worked one at a time.
   * This says how much of the group is settled however it was settled, and it
   * is what lets a group that has been confirmed stop drawing as one that is
   * waiting for somebody to confirm it.
   */
  settled: number
  /** The one answer every reading under the group gave, where they all gave the
   *  same one: what agreeing with the group agrees to. Empty where they differ
   *  or nothing has read them - then there is nothing to agree with, only an
   *  answer of the auditor's own. */
  proposed: string
  key: string
  label: string
  /** ENGAGED, RESCUED, ORDINARY or UNSETTLED. What the auditor is looking at,
   *  as distinct from which provision it is. */
  kind: string
  /** Whether a decision may be taken about this group at all. From the API,
   *  not from this screen: there is nothing to confirm about rows the criteria
   *  never reached, and nothing to do about rows nobody has read. */
  decidable: boolean
  /**
   * Whether this group can be approved in one action: every account under it
   * confirmed at the role its own reading names.
   *
   * Not the same set as `decidable`, and deliberately a second flag. A decision
   * is taken about a population a rule has something to allege about; an
   * approval settles what a population *is* before any rule reads it. So the
   * accounts no comparison reads are approvable and not decidable - they are
   * classified, they have to be confirmed for the coverage figure to mean
   * anything, and there is nothing to allege about them - while a group nobody
   * could place is neither.
   */
  approvable: boolean
  /** What the provision says would take this group back out. A heading with a
   *  count beside it reads as a finding unless something on it says otherwise. */
  exception: string
  /** The provision this group is, where it is one. Never inferred. */
  citation: string
  total: number
  selected: number
  excluded: number
  /** How many distinct descriptions the population is made of - whether forty
   *  rows are forty arguments or one reading applied forty times. */
  wordings: number
  /** What the **selected** rows come to, never the population's total. */
  amount: string
  tax: string
  members: GroupMember[]
  /** What was decided, where anything was. Empty means undecided, which is not
   *  the same as disregarded. */
  decision: string
  decisionNote: string
  decidedBy: string
  decidedAt: string
  /** The request this raised, and its state in the central evidence plan. Read
   *  from the recommendation and never copied, so there is one approval state. */
  recommendationId: string
  requestStatus: string
  requestWithdrawn: boolean
  /** Rows that have arrived in, or gone from, the group since the decision was
   *  taken. Shown rather than absorbed: a finding confirmed over seventeen is
   *  not a finding over nineteen. */
  arrivedSince: number
  goneSince: number
}

export interface ReadingGroups {
  rule: string
  question: string
  asking: string
  /** What the rule permits. Rule 16 raises an observation and never disallows,
   *  so it offers no "confirm finding" - and the API refuses one anyway. */
  decisions: string[]
  groups: ReadingGroup[]
  available: boolean
  reason: string
  /** The chart of accounts only: every role an account can be given, in the
   *  order of the groups they file it under. What a row's picker offers. */
  roles?: RoleChoice[]
}

/** What answering one group did, description by description. */
export interface GroupAnswered {
  group: string
  /** Readings agreed as they stood. */
  agreed: number
  /** Descriptions given the auditor's own answer. */
  answered: number
  /** Descriptions nothing had read, where the answer was to agree with it. */
  unread: number
}

export interface GroupDecisionResult {
  group: ReadingGroup
  recommendationId: string
  decidedAt: string
}

export interface GroupsResult {
  groups: ReadingGroup[]
  cleared?: boolean
}

/* -------------------------------- what a taxpayer buys and what it sells --- */

/** One group of a register, and what it comes to. */
export interface ActivitySlice {
  label: string
  wordings: number
  lines: number
  amount: string
  tax: string
  /** Python's, from the rows. The model is never shown an amount and is never
   *  asked for a share. */
  share: number
  /** Whether this is a group the reading named, or one of the two residues. */
  placed: boolean
}

export interface ActivityProfile {
  side: string
  slices: ActivitySlice[]
  lines: number
  wordings: number
  amount: string
  available: boolean
  reason: string
}

export interface ActivityProfiles {
  sales: ActivityProfile
  purchases: ActivityProfile
  /** Written in Python. It is deliberately not a comparison. */
  note: string
}

export interface ActivityProfilesRead extends ActivityProfiles {
  outcome: Record<string, unknown>
}

/* ------------------------------ receipts the sales register cannot place --- */

export interface TracedReceipt {
  rowId: string
  rowNumber: number
  described: string
  named: string
  amount: string
  occurredOn: string
}

export interface TracedCounterparty {
  name: string
  key: string
  /** The key a decision about this party is filed under. */
  groupKey: string
  /** MATCHED, PARTIAL, UNMATCHED or NOT_READ. */
  state: string
  customer: string
  basis: string
  received: string
  count: number
  /** What the register says that customer was invoiced. Carried beside the
   *  receipts and never subtracted from them. */
  invoiced: string
  invoices: number
  receipts: TracedReceipt[]
}

export interface CounterpartyPopulation {
  credits: number
  considered: number
  excluded: number
  excludedUnder: Record<string, number>
  reason: string
}

export interface CounterpartiesView {
  ran: boolean
  reason: string
  customers: number
  population: CounterpartyPopulation
  traced: TracedCounterparty[]
}

export interface TaxpayerNameResult {
  name: string
  added: boolean
  alreadyHeld: boolean
  notAName: boolean
}

/* --------------------------- which provision founds a check, and how ------ */

/** One provision cited as founding a check. */
export interface BasisProvision {
  citationId: string
  article: string
  document: string
  documentCode: string
  extract: string
  effectiveFrom: string
  effectiveTo: string
}

/**
 * What founds one check, or the reason nothing does.
 *
 * `sentence` is never blank: it is the articles, or "No regulatory basis
 * established". A blank field reads as an oversight, and the whole point of
 * this shape is that a check with no basis says so.
 */
export interface CheckBasis {
  subject: string
  /** FOUNDS, UNRELATED, NOT_FOUND, NO_CORPUS or NO_MODEL. The last three are
   *  all "no basis" for different reasons, and an auditor does something
   *  different about each. */
  verdict: string
  established: boolean
  sentence: string
  articles: string[]
  /** What the cited provisions require, in their own terms. */
  requirement: string
  /** Why it founds the check, or why nothing does. */
  reason: string
  /** DECLARED, RETRIEVED, AUDITOR or NOT_ESTABLISHED. Where an article came
   *  from is what a reader needs in order to judge it. */
  source: string
  /** How well the corpus answered. Never how sure a model is that the taxpayer
   *  broke the rule - those are different things. */
  retrievalConfidence: string
  confidenceBasis: string
  provisions: BasisProvision[]
  /** Identifiers a model produced that were never retrieved. */
  rejectedCitations: string[]
  notes: string[]
  model: string
  promptVersion: string
  instrument: string
  overriddenBy: string
  overriddenAt: string
  /** What retrieval had said, where an auditor overruled it. */
  retrieved: { articles?: string[]; verdict?: string; reason?: string }
}

export interface CheckWithBasis {
  code: string
  surface: string
  title: string
  asks: string
  population: string
  basis: CheckBasis
}

export interface ChecksView {
  checks: CheckWithBasis[]
  /** Counted rather than left to be scrolled for. */
  established: number
  total: number
}


/** One queue of confirmations a case is waiting on, before a round is run. */
/**
 * One queue of confirmations, and what it is holding up.
 *
 * Every field here is camelCase because `request` camelises every wire key
 * before anything sees it. Declared in the wire's own snake_case, these three
 * read as `undefined` at runtime while the compiler reports nothing wrong - the
 * interface described a shape that never arrives, so there was nothing to
 * disagree with. What that cost: `mayRun` read as undefined made `!mayRun`
 * true on every case, so the dialog said "The round cannot run yet" over a
 * queue that stops nothing and hid both ways of running; `blocksTheRound` read
 * as undefined meant the one queue that does stop the round was never marked
 * as doing so; and `settledOn` read as undefined meant the line saying where to
 * go never rendered at all.
 */
export interface Outstanding {
  /** DOCUMENT_KIND, CASE_FACT or READING. */
  kind: string
  label: string
  waiting: number
  unlocks: string
  /** Where it is settled, in the words the tab bar uses for that screen. */
  settledOn: string
  /** The same place as a value, so a button can go there rather than the
   *  sentence giving directions. RECEIVED_DOCUMENTS, READINGS or CASE_DETAILS. */
  settleAt: string
  /** True only for a worksheet nobody has named. Everything else is a warning. */
  blocksTheRound: boolean
}

export interface PendingBeforeRunning {
  items: Outstanding[]
  waiting: number
  /** Whether a round can be run at all. False only while a sheet is unnamed. */
  mayRun: boolean
  settled: boolean
}

/**
 * A relationship between two of the case's documents: a comparison, proposed
 * by the investigation or written by the auditor, measured in Python.
 *
 * It counts once it is confirmed. Its figures are the probe engine's; the
 * model that proposed one wrote the question and never the answer.
 */
export interface Relationship {
  id: string
  key: string
  title: string
  question: string
  rationale: string
  /** MODEL_PROPOSED / AUDITOR / CATALOGUE. */
  origin: string
  /** PROPOSED (waiting for the auditor) or ACCEPTED (confirmed). */
  status: string
  specification: string
  thisSide: string
  against: string
  /** MEASURED / WITHIN / FLAGGED / NOT_RUN. */
  outcome: string
  summary: string
  left: string
  right: string
  difference: string
  /** Each population's own figure, where a side is more than one document. */
  leftParts: string
  rightParts: string
  covers: string
  againstCovers: string
  periodWarning: string
  skippedReason: string
  /** "round N" where the round recorded it, "now" where it was measured for this view. */
  measuredIn: string
  /**
   * The comparison on the reconciliation screen measuring these same two
   * figures, where one does. The gap is then that comparison's to ask about.
   */
  sameAs: RelationshipSameAs | null
  /** The question in Investigation this gap stands behind, where one does. */
  raised: RelationshipQuestion | null
  /** What an ask about it is drafted from: both sides, their figures, the gap. */
  askedAbout: string
  /** The accounts it names, as the file names them. */
  references: string[]
  /** The documents the proposal said would settle it. */
  settledBy: DocumentKindOption[]
  /** Confirmed, leaving something, and measured by no comparison above. */
  askable: boolean
  /** As askable, once the case has run a round, and asked about nowhere in Investigation. */
  raisable: boolean
}

export interface RelationshipSameAs {
  kind: string
  label: string
  /** Which side of the reconciliation screen it is under. */
  side: string
  unexplained: string
}

export interface RelationshipQuestion {
  id: string
  statement: string
  state: HypothesisState
  /** 'raised' - filed under this relationship; 'figure' - the investigator's question stating its gap. */
  how: 'raised' | 'figure'
}

export interface RelationshipVocabulary {
  documents: { dataset: string; label: string; fields: string[]; measures: string[] }[]
  operators: string[]
  readAs: string[]
  roles: { value: string; label: string }[]
}

export interface RelationshipsView {
  relationships: Relationship[]
  vocabulary: RelationshipVocabulary
  /** Whether a further round can run. A case runs two and no third. */
  roundsLeft: boolean
}

/** A count of lines stating one value of a column, for a supplier. */
export interface SupplierCount { value: string; lines: number }

/** One supplier on the purchase records, what its lines say, and what it was read as. */
export interface ImportSupplier {
  key: string; name: string; lines: number
  documents: { document: string; label: string; lines: number }[]
  taxNumbers: string[]
  countries: SupplierCount[]; countryUnstated: number
  currencies: SupplierCount[]; currencyUnstated: number
  charging: number; notCharging: number; vatUnstated: number
  rates: SupplierCount[]
  net: string; vat: string; first: string | null; last: string | null
  descriptions: SupplierCount[]; moreDescriptions: number
  /** ENGAGES (goods from abroad), NOT_ENGAGED or UNCLEAR, and whether agreed. */
  reading: { label: string; standing: string; reason: string; confirmed: boolean } | null
}

/**
 * Suppliers whose lines state the same things and whom the reader read the same
 * way. Every part of it is a fact the lines state or a reading already held: a
 * stated country is shown as stated, never judged home or abroad.
 */
export interface SupplierPile {
  key: string
  /** ALL: every line charged VAT. NONE: none did. SOME: the rest. */
  vat: 'ALL' | 'NONE' | 'SOME'
  /** Currencies stated other than the riyal, with the lines stating each. */
  foreignCurrencies: SupplierCount[]
  localCurrencyLines: number
  countries: SupplierCount[]
  /** Whether anything in the lines differs from a supplier at home charging the
   *  Kingdom's VAT: a fact about the lines, not a finding about the supplier. */
  lookCloser: boolean
  /** The reading every supplier in it carries, or empty where none was read. */
  label: string
  /** Whether an auditor has agreed every supplier in it. */
  confirmed: boolean
  /** Supplier keys, largest first. */
  suppliers: string[]
  lines: number
  charging: number
  net: string
  vatCharged: string
  largest: { name: string; net: string }
}

/** The suppliers screen: every supplier, and how much is settled. */
export interface ImportSuppliersView {
  suppliers: ImportSupplier[]
  total: number; confirmed: number; proposed: number; unread: number; unnamedLines: number
  /** Lines by what was agreed about their supplier - never by what was proposed. */
  lines: StandingCounts
  /** Customs declaration lines on the case; none means nothing is matched. */
  declarations: number
  answers: { value: string; label: string; effect: string }[]
  /** The suppliers, piled by what their lines state and how they were read. */
  piles: SupplierPile[]
  outcome?: { read: number; outstanding?: number; reason: string }
  changed?: number
}

// ------------------------------------------------------ the Findings register

/** Where a register item stands, in the order the page reads them. */
export type RegisterBucket = 'TO_DECIDE' | 'TO_INVESTIGATE' | 'CONFIRMED' | 'NOT_A_FINDING' | 'CLEARED'

/** Which part of the platform noticed. */
export type RegisterSource =
  | 'VALIDATION' | 'RECONCILIATION' | 'INVESTIGATION' | 'ARTICLE_50' | 'READINGS' | 'AUDITOR'

export type RegisterAction = 'CONFIRM' | 'NOT_A_FINDING' | 'REOPEN'

/** One output under a register item. */
export interface RegisterPart {
  kind: string
  key: string
  source: RegisterSource
  sourceLabel: string
  title: string
  summary: string
  reference: string
  severity: Severity | null
  amount: string | null
  /** Tax, where the figure is tax. */
  vat: string | null
  state: string
  bucket: RegisterBucket
  decided: boolean
  below: boolean
  /** Re-measured on this view rather than read from the last round. */
  live: boolean
  derived: boolean
  note: string
  ids: Record<string, string>
  actions: RegisterAction[]
  workbench: string
}

/** One cause, and everything that found it, lead first. */
export interface RegisterItem {
  key: string
  kind: string
  bucket: RegisterBucket
  bucketLabel: string
  why: string
  below: boolean
  sources: RegisterSource[]
  sourceLabels: string[]
  title: string
  summary: string
  reference: string
  severity: Severity | null
  amount: string | null
  vat: string | null
  live: boolean
  derived: boolean
  /** The return's own position (a refund claimed): shown, never added up. */
  position: boolean
  actions: RegisterAction[]
  workbench: string
  parts: RegisterPart[]
}

export interface RegisterEntry {
  output: string
  ref: string
  placed: string
  item: string
  reason: string
}

/** Everything the case raised, one item per cause, and where every output went. */
export interface RegisterView {
  roundNumber: number | null
  netVat: string | null
  threshold: string
  items: RegisterItem[]
  below: RegisterItem[]
  limits: RegisterPart[]
  determinations: Record<string, unknown>[]
  counts: Record<string, number>
  /** Kept as the wire spells it: `totals` is a data dictionary the client never renames. */
  totals: { to_decide?: string; to_investigate?: string; confirmed?: string }
  accounted: Record<string, number>
  ledger: RegisterEntry[]
  bucketLabels: Record<string, string>
  sourceLabels: Record<string, string>
}

