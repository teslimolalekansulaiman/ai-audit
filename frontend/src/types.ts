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

export interface TeamRoster {
  managers: string[]
  supervisors: string[]
  officers: string[]
}

/* ------------------------------------------------------------- create case */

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
