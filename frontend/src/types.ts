/** Domain model for the AI E-Audit Platform, mirroring the backend API. */

/**
 * Ordered lifecycle of an audit case. The backend is the source of truth
 * (GET /api/statuses); this list keeps the ordering available synchronously
 * for badges and filters.
 */
export const CASE_STATUSES = [
  'CASE_OPENED',
  'INITIAL_ASSESSMENT',
  'AUDITOR_REQUESTED_DOCUMENTS',
  'DOCUMENTS_RECEIVED_ANALYSIS',
  'TECHNICAL_ASSESSMENT',
  'AUDIT_REPORT_CREATION',
  'CASE_CLOSED',
] as const

export type CaseStatus = (typeof CASE_STATUSES)[number]

export type TaxpayerSize = 'SMALL' | 'MEDIUM' | 'LARGE'

/** Tax type is fixed to VAT for every case handled by this platform. */
export const TAX_TYPE = 'VAT' as const

/** Every case is a desk audit; field audits are out of scope. */
export const PLACE_OF_AUDIT_LABEL = 'Desk Audit' as const

export interface Taxpayer {
  id: string
  name: string
  contactPhone: string
  contactAddress: string
  /** GASTAT (ISIC Rev. 4) division codes, e.g. ['46', '47']. */
  activityCodes: string[]
  /** ZATCA Tax Identification Number - 10 digits. */
  tin: string
  /** ZATCA VAT registration number - 15 digits. */
  vatNumber: string
  email: string
  size: TaxpayerSize
  sizeLabel: string
}

export interface AuditTeam {
  manager: string
  supervisor: string
  officer: string
}

/**
 * Where the taxpayer stands on one information request.
 *
 * A different axis from {@link CaseStatus}, and deliberately so. The stage says
 * where the audit has got to and only ever moves forward; this says whether the
 * taxpayer has answered, moves both ways, and can be live at any stage - an
 * additional request raised mid-investigation runs its own clock.
 */
export const RESPONSE_STATES = [
  'NONE',
  'SENT_DATE_UNKNOWN',
  'AWAITING',
  'PARTIAL',
  // Which rung is on the clock, not in the state. The ladder is configured —
  // two gentle reminders, an escalation, then the finance officer and the chief
  // executive — and a state per rung would need a new value every time the
  // department changed its mind about how many there are.
  'RUNG_DUE',
  'RUNG_SENT',
  'DECISION_DUE',
  'NON_RESPONSE_RECORDED',
  'RECEIVED',
] as const

export type ResponseState = (typeof RESPONSE_STATES)[number]

/** What kind of letter a rung sends, which is what its badge is coloured by. */
export const RUNG_TONES = ['GENTLE', 'ESCALATION', 'EXECUTIVE'] as const
export type RungTone = (typeof RUNG_TONES)[number] | ''

/** Who a rung writes to. The two executive ones need an address the case does
 *  not hold, which the auditor supplies when the letter is drafted. */
export const RUNG_AUDIENCES = ['TAXPAYER', 'CFO', 'CEO'] as const
export type RungAudience = (typeof RUNG_AUDIENCES)[number] | ''

/** The states that put a job in front of the auditor, rather than a wait. */
export const ACTIONABLE_RESPONSE_STATES: readonly ResponseState[] = ['RUNG_DUE', 'DECISION_DUE']

export interface ResponseClock {
  requestId: string
  requestNumber: string
  state: ResponseState
  label: string
  /**
   * Calendar days since the request went out, or null where the clock could
   * not run. Never render null as zero: that reports a request sent months ago
   * as comfortably inside the standard. {@link reason} says why, and
   * {@link field} names what stopped it.
   */
  days: number | null
  reason: string
  field: string
  sentOn: string | null
  /** What the letter told the taxpayer, which the rungs below do not depend on. */
  dueOn: string | null
  /** Every rung and when it falls due, in order. */
  rungDates: { rung: number; label: string; dueOn: string }[]
  decisionDueOn: string | null
  nextActionOn: string | null
  /** The rung this clock is about: the one now due, or the last one sent. */
  rung: number | null
  rungLabel: string
  rungTone: RungTone
  rungAudience: RungAudience
  /** True where the rung now due writes to somebody the case holds no address
   *  for, so the composer asks for one rather than addressing nothing. */
  needsAnAddress: boolean
  outstanding: number
  total: number
  remindersSent: number[]
  actionable: boolean
  extendedTo: string | null
  extensionReason: string
  /** Set only while a deferral is running. The state is unaffected by it. */
  snoozedUntil: string | null
  snoozeReason: string
  /** The standard in words, so no screen hard-codes the day counts. */
  standard: string
}

export type Treatment =
  | 'ASSESS_ON_AVAILABLE'
  | 'NO_ADJUSTMENT'
  | 'REFER_ADDITIONAL_MEASURES'
  | 'OTHER'

export type PenaltyPosition = 'NOT_APPLICABLE' | 'TO_BE_DETERMINED' | 'REFERRED'

/**
 * Which conduct the auditor characterised the non-response as.
 *
 * Descriptions, not citations. The provision behind each is retrieved and shown
 * beside it; where the corpus answers nothing the limb keeps its description
 * and carries no article number, because a number written into the front end
 * would be a citation nobody looked up.
 */
export type PenaltyLimb = 'RECORDS_NOT_RETAINED' | 'OFFICIALS_OBSTRUCTED' | 'ANOTHER_PROVISION_BREACHED'

export interface RetrievedProvision {
  topic: string
  reference: string
  title: string
  text: string
  citationId: string
}

/** What the absence cost the audit, in checks rather than adjectives. */
export interface AbsenceCost {
  checksTotal: number
  checksNotRun: number
  waitingOn: { document: string; label: string; checks: number }[]
  /** True where nothing has been measured, which a zero would otherwise hide. */
  unmeasured: boolean
  statement: string
}

export interface DecisionProspect {
  requestId: string
  requestNumber: string
  daysElapsed: number
  itemsAsked: number
  itemsReceived: number
  outstanding: string[]
  reminders: [number, string][]
  cost: AbsenceCost
  provisions: RetrievedProvision[]
  /** Why no provision is shown, where none is. Silence would read as "there is no such obligation". */
  provisionsNote: string
  alreadyDecided: boolean
}

export interface AuditCase {
  id: string
  /** Audit case ID, shown as the case number, e.g. 'VAT-2026-00001'. */
  caseNumber: string
  taxpayer: Taxpayer
  status: CaseStatus
  statusLabel: string
  /** ISO timestamps. */
  createdAt: string
  lastStatusUpdateAt: string
  /**
   * Whole days since the last status change, computed by the server.
   *
   * A different clock from {@link response}, and both are shown. This counts
   * how long since anybody touched the case; that counts how long the taxpayer
   * has had. One number cannot say which.
   */
  daysSinceStatusUpdate: number
  /**
   * Where the taxpayer stands on the request furthest down the escalation, or
   * null where nothing has been asked for yet.
   *
   * Null is a state and renders as a dash. A case where no letter ever went out
   * is not on time; there is nothing for it to be on time for.
   */
  response: ResponseClock | null
  auditedBefore: boolean
  previousFindings: string
  creationReason: string
  taxPeriodFrom: string
  taxPeriodTo: string
  taxType: string
  placeOfAudit: string
  team: AuditTeam
}

/**
 * What deleting one case would take with it, counted before anything goes.
 *
 * Read on demand rather than carried on every {@link AuditCase}: it counts five
 * tables per case, and the caseload lists them all.
 */
export interface CaseRemoval {
  caseNumber: string
  taxpayer: string
  documents: number
  rounds: number
  issues: number
  findings: number
  /** Letters that actually went out. Drafts are not counted. */
  lettersSent: number
  /** Opened, and nothing done on it since. */
  untouched: boolean
}

/* ----------------------------------------------------------- reference data */

export interface GastatSection {
  code: string
  label: string
}

export interface GastatActivity {
  code: string
  label: string
  section: string
  sectionLabel: string
}

export interface StatusOption {
  value: CaseStatus
  label: string
  /** 1-based position in the audit workflow. */
  step: number
}

export interface SizeOption {
  value: TaxpayerSize
  label: string
}

/**
 * One member of audit staff.
 *
 * `caseload` is the segment an officer works — small and medium taxpayers, or
 * large ones. Managers and supervisors oversee both and carry neither, which is
 * why it is optional rather than a third value.
 */
export interface Auditor {
  name: string
  title: string
  caseload: 'SMALL_MEDIUM' | 'LARGE' | ''
  caseloadLabel: string
}

export interface TeamRoster {
  managers: Auditor[]
  supervisors: Auditor[]
  officers: Auditor[]
}

/* ------------------------------------------------------------- create case */

/**
 * A case suggested by the model, for the auditor to review and edit.
 *
 * `drafted` is false when no model produced one, and `reason` then says why in
 * words meant to be shown unchanged. The fields stay empty rather than carrying
 * an invented taxpayer, so nothing fabricated reaches the form silently.
 */
/** One sheet of an uploaded workbook, as the parser read it. */
export interface SheetPreview {
  sheetName: string
  rows: string[][]
  truncated: boolean
  totalRows: number
}

/**
 * An uploaded document opened for reading.
 *
 * `columnRoles` is the part that matters on a VAT return: it says which column
 * was taken for the label, the box number, the amount, the adjustment and the
 * VAT. A return read from the wrong column produces confident, wrong figures,
 * and seeing the roles is how an auditor catches that.
 */
export interface DocumentPreview {
  id: string
  filename: string
  contentType: string
  sizeBytes: number
  documentKind: string
  sheetNames: string[]
  sheet: SheetPreview
  columnRoles: Record<string, number>
  /** What the sheet itself calls each located column, keyed by column index. */
  columnLabels: Record<string, string>
  recognisedBoxes: number
  unmatchedRows: string[]
  /** Registers only: lines read, and the columns nothing was read from. */
  parsedRows: number
  unreadColumns: string[]
}

export interface CaseDraft {
  drafted: boolean
  reason: string | null
  name: string
  address: string
  activityCodes: string[]
  size: TaxpayerSize | ''
  tin: string
  vatNumber: string
  phone: string
  email: string
  creationReason: string
  auditedBefore: boolean
  previousFindings: string
}

export interface NewCasePayload {
  caseNumber: string | null
  taxpayer: {
    name: string
    contactPhone: string
    contactAddress: string
    activityCodes: string[]
    tin: string
    vatNumber: string
    email: string
    size: TaxpayerSize
  }
  auditedBefore: boolean
  previousFindings: string
  creationReason: string
  /** The day the case was opened, which is not always the day it was typed in.
   *  Every clock on the case counts from here. Never in the future. */
  createdOn: string
  taxPeriodFrom: string
  taxPeriodTo: string
  team: AuditTeam
}

/* ------------------------------------------------------------ case workspace */

export type AssessmentKind = 'DOCUMENT_ANALYSIS' | 'INVESTIGATION' | 'REPORT_DRAFT'

/** An Excel workbook attached to a case as evidence. */
export interface CaseDocument {
  id: string
  filename: string
  contentType: string
  sizeBytes: number
  /** Worksheet names, extracted when the file was attached. */
  sheetNames: string[]
  totalRows: number
  uploadedAt: string
}

export interface DocumentRejection {
  filename: string
  reason: string
}

/** Per-file outcome: one bad workbook does not discard the rest of a batch. */
export interface DocumentUploadResult {
  accepted: CaseDocument[]
  rejected: DocumentRejection[]
}

export interface CaseAssessment {
  id: string
  kind: AssessmentKind
  kindLabel: string
  content: string
  createdAt: string
  /** Provenance recorded when the assessment was produced. */
  modelRole: string
  target: string
  adapter: string
  model: string
  promptVersion: string
  traceId: string | null
}

export interface StatusEvent {
  fromStatus: CaseStatus | null
  toStatus: CaseStatus
  changedAt: string
  note: string
}

export interface LlmTrace {
  id: string
  role: string
  target: string
  adapter: string
  model: string
  modelVersion: string | null
  occurredAt: string
  latencyMs: number
  agent: string | null
  promptVersion: string | null
  retrievalSources: string[]
  inputTokens: number | null
  outputTokens: number | null
  totalTokens: number | null
  fallbackUsed: boolean
  error: string | null
}


/* ------------------------------------------------- the validation rule catalogue */

/**
 * One deterministic check, as the platform declares it.
 *
 * `name` and `expectedCondition` are each empty for one of the two rule sets,
 * and deliberately so: the rulebook identifies its rules by code and states a
 * formula, while the platform's own checks carry a name and state what they
 * examine in prose. Filling either gap would mean writing a rule nobody wrote.
 */
/** Which of the four kinds of question a check asks. */
export type CheckFamily = 'VALIDATION' | 'COMPLETENESS' | 'RECONCILIATION' | 'INVESTIGATION'

/** How the answer is arrived at, which is the first thing to know about it. */
export type Execution = 'ARITHMETIC' | 'MATCHING' | 'REASONING'

/** Which registry declares the check. */
export type CheckSource = 'rulebook' | 'platform' | 'reconciliation' | 'investigation' | 'module'

/** Why a check is not running, who decided, and when. */
export interface SwitchedOff {
  reason: string
  by: string
  at: string
  /** The three above as one sentence, composed server-side. */
  says: string
}

export interface ValidationRule {
  code: string
  name: string
  family: CheckFamily
  whatIsChecked: string
  expectedCondition: string
  tolerance: string
  /** Empty where the check declines to grade its own result in advance. */
  severity: string
  category: string
  source: CheckSource
  execution: Execution
  /** The check's other documents. */
  alsoRequires: string[]
  /**
   * Whether those others are needed before the rule runs at all.
   *
   * A reconciliation has no half and waits for both sides. A rule that merely
   * applies to several documents runs over whichever are present, and calling
   * the rest "needed" would describe a running check as blocked.
   */
  requiresAll: boolean
  /** Documents whose arrival would settle an exception, where any would. */
  settledBy: string[]
  /** Retrieval tags. Never citations — see the platform's third working rule. */
  regulatoryTags: string[]
  /** Reconciliation only: whether the bridge runs today, in part, or waits. */
  availability: string
  /** Prose the check declares that has no column of its own. */
  detail: [string, string][]
  active: boolean
  switchable: boolean
  switchedOff: SwitchedOff | null
}

/** One of the four kinds of question, and the documents it is asked of. */
export interface RuleFamily {
  family: CheckFamily
  label: string
  /** What to know before reading the rows beneath. The page's own voice. */
  note: string
  total: number
  groups: ValidationRuleGroup[]
}

/** Every check that reads one document type. May legitimately be empty. */
export interface ValidationRuleGroup {
  documentKind: string
  label: string
  rules: ValidationRule[]
}
