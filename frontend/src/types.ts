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
  /** Whole days since the last status change, computed by the server. */
  daysSinceStatusUpdate: number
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
