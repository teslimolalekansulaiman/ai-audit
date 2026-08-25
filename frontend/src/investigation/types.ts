/** Types for the VAT investigation workspace, mirroring the backend API. */

export type Severity = 'CRITICAL' | 'HIGH' | 'MEDIUM' | 'LOW' | 'INFO'
export type RuleStatus = 'PASSED' | 'WARNING' | 'EXCEPTION' | 'NOT_RUN'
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
  | 'POTENTIALLY_APPLICABLE' | 'SUPPORTED' | 'NOT_SUPPORTED' | 'INSUFFICIENT_EVIDENCE'
export type AuditorDecisionKind =
  | 'CONFIRM_FINDING' | 'ACCEPT_EXPLANATION' | 'REQUEST_MORE_EVIDENCE'
  | 'KEEP_UNDER_REVIEW' | 'CLOSE_WITHOUT_FINDING'

export interface PackSlot {
  documentKind: string; label: string; status: ValidationStatus
  documentId: string | null; filename: string | null; uploadedAt: string | null
  periodFrom: string | null; periodTo: string | null
  parseStatus: string | null; parseError: string | null
  invoiceCount: number | null; totalAmount: string | null; totalVat: string | null
  missingFields: string[]; skippedRows: number
  mappingConfidence: { field: string; source_header: string; confidence: number }[]
}

export interface EvidenceDocument {
  id: string; documentKind: string; kindLabel: string; filename: string
  uploadedAt: string; validationStatus: ValidationStatus; sufficiency: string | null
  requestNumber: string | null; relatedFlags: string[]; rowCount: number | null
}

export interface RoundSummary {
  id: string; roundNumber: number; trigger: string; status: string
  startedAt: string; finishedAt: string | null; summary: Record<string, string | number>
}

export interface Readiness {
  can_run: boolean; present: string[]; will_run: string[]; will_skip: string[]; message: string
}

export interface InvestigationSummary {
  pack: PackSlot[]; additionalEvidence: EvidenceDocument[]
  rounds: RoundSummary[]; latestRound: number | null; readiness: Readiness
}

export interface RuleResult {
  ruleCode: string; ruleName: string; category: string; status: RuleStatus; severity: Severity
  recordsEvaluated: number; recordsAffected: number
  amountAffected: string | null; vatImpact: string | null
  metrics: Record<string, string>; skippedReason: string | null; summary: string
}

export interface RuleExceptionRow {
  reference: string; computed: Record<string, string>; amount: string | null; vatImpact: string | null
}

export interface ValidationSection {
  key: string; label: string; available: boolean; recordsAnalysed: number
  passed: number; warnings: number; exceptions: number; notRun: number; results: RuleResult[]
}

export interface ValidationView {
  roundNumber: number; sections: ValidationSection[]; totals: Record<string, string | number>
}

export interface ReconciliationItem {
  category: string; label: string; amount: string; classifiedBy: string; source: string
}

export interface Reconciliation {
  kind: string; label: string; declared: string | null; reconstructed: string | null
  explained: string; unexplained: string | null
  declaredSource: string; reconstructedSource: string; items: ReconciliationItem[]
}

export interface ReconciliationView {
  roundNumber: number; reconciliations: Reconciliation[]; notices: string[]
}

export interface FlagRow {
  flagId: string; stateId: string; flagCode: string; title: string
  severity: Severity; status: FlagStatus; transition: Transition; evidenceStatus: EvidenceStatus
  recordsAffected: number; amountAffected: string | null; vatImpact: string | null
  explainedAmount: string | null; firstRaisedRound: number; roundNumber: number; supportingRules: number
}

export interface Narrative {
  kind: string; content: string; model: string; target: string; promptVersion: string
}

export interface Citation {
  sourceDocument: string; article: string; extract: string
  relevance: string; applicability: Applicability; corpusName: string
}

export interface FlagDetail {
  row: FlagRow; observation: string; whyFlagged: string; recommendedStep: string
  evidenceAvailable: string[]; evidenceMissing: string[]
  supporting: RuleResult[]; exceptions: RuleExceptionRow[]
  reconciliation: Reconciliation | null; narratives: Narrative[]; citations: Citation[]
  decision: Record<string, string> | null
}

export interface FlagsView {
  roundNumber: number; flags: FlagRow[]; counts: Record<string, number>
}

export interface SampleItem {
  reference: string; amount: string | null; vatAmount: string | null
  selectionReason: string; rank: number
}

export interface Recommendation {
  id: string; documentKind: string; kindLabel: string; flagCode: string; flagTitle: string
  proves: string; rationale: string
  populationCount: number; populationValue: string | null
  sampleCount: number; sampleValue: string | null
  samplingMethod: string; samplingCriteria: string[]
  priority: Priority; status: RecommendationStatus; origin: string
  auditorComment: string; samples: SampleItem[]
}

export interface RequestItem {
  id: string; documentKind: string; kindLabel: string; description: string
  status: string; transactionRefs: string[]; receivedDocuments: string[]
}

export interface TaxpayerRequest {
  id: string; requestNumber: string; status: RequestStatus; createdAt: string
  sentAt: string | null; items: RequestItem[]; relatedFlags: string[]
}

export interface EvidenceView {
  roundNumber: number; recommendations: Recommendation[]; requests: TaxpayerRequest[]
}

export interface RegulatoryEntry {
  flagCode: string; flagTitle: string; factsEstablished: string[]; potentialTreatment: string
  conditions: string[]; evidenceAvailable: string[]; evidenceMissing: string[]
  citations: Citation[]; applicability: Applicability
}

export interface RegulatoryView {
  roundNumber: number; corpusLoaded: boolean; corpusName: string | null; entries: RegulatoryEntry[]
}

export interface AssessmentIssue {
  flagId: string; flagCode: string; title: string; severity: Severity; status: FlagStatus
  observation: string; investigationPerformed: string[]; reconciliation: Reconciliation | null
  evidenceRequested: string[]; evidenceReceived: string[]
  remainingDifference: string | null; vatImpact: string | null
  regulatory: Citation[]; aiAssessment: string | null; decision: Record<string, string> | null
}

export interface AssessmentView {
  roundNumber: number; materiality: Record<string, string>; issues: AssessmentIssue[]
  findings: Record<string, string>[]; confirmedVatImpact: string | null
}

export interface TimelineEntry {
  id: string; roundNumber: number | null; eventType: string; title: string
  detail: Record<string, string | number>; actor: string; occurredAt: string
}
