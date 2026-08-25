/**
 * Typed client for the backend API.
 *
 * The wire format is snake_case (FastAPI/Pydantic); everything is mapped to
 * camelCase at this boundary so React components stay idiomatic.
 */

import type {
  AuditCase,
  AuditTeam,
  CaseStatus,
  GastatActivity,
  GastatSection,
  NewCasePayload,
  SizeOption,
  StatusOption,
  Taxpayer,
  TeamRoster,
} from '../types'

const BASE_URL = import.meta.env.VITE_API_BASE_URL ?? '/api'

/* --------------------------------------------------------------- wire types */

interface WireTaxpayer {
  id: string
  name: string
  contact_phone: string
  contact_address: string
  activity_codes: string[]
  tin: string
  vat_number: string
  email: string
  size: Taxpayer['size']
  size_label: string
}

interface WireCase {
  id: string
  case_number: string
  taxpayer: WireTaxpayer
  status: CaseStatus
  status_label: string
  created_at: string
  last_status_update_at: string
  days_since_status_update: number
  audited_before: boolean
  previous_findings: string
  creation_reason: string
  tax_period_from: string
  tax_period_to: string
  tax_type: string
  place_of_audit: string
  team: AuditTeam
}

/* ------------------------------------------------------------------- errors */

/** A single Pydantic validation failure, already mapped to a form field name. */
export interface FieldIssue {
  field: string | null
  message: string
}

export class ApiError extends Error {
  readonly status: number
  /** Field-level issues from a 422; empty for other failures. */
  readonly issues: FieldIssue[]

  constructor(message: string, status: number, issues: FieldIssue[] = []) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.issues = issues
  }
}

/** Maps an API field path onto the name the create-case form uses. */
const FIELD_ALIASES: Record<string, string> = {
  'taxpayer.name': 'name',
  'taxpayer.contact_phone': 'phone',
  'taxpayer.contact_address': 'address',
  'taxpayer.activity_codes': 'activityCodes',
  'taxpayer.tin': 'tin',
  'taxpayer.vat_number': 'vatNumber',
  'taxpayer.email': 'email',
  'taxpayer.size': 'size',
  case_number: 'caseId',
  creation_reason: 'creationReason',
  previous_findings: 'previousFindings',
  tax_period_from: 'taxPeriodFrom',
  tax_period_to: 'taxPeriodTo',
  audited_before: 'auditedBefore',
  'team.manager': 'manager',
  'team.supervisor': 'supervisor',
  'team.officer': 'officer',
}

interface WireValidationIssue {
  loc: (string | number)[]
  msg: string
}

function parseIssues(detail: WireValidationIssue[]): FieldIssue[] {
  return detail.map((issue) => {
    // Drop the leading "body" segment, then match longest path first.
    const path = issue.loc.filter((part) => part !== 'body').join('.')
    const field = FIELD_ALIASES[path] ?? FIELD_ALIASES[path.split('.').slice(-2).join('.')] ?? null
    // Pydantic prefixes its own messages; keep them readable.
    const message = issue.msg.replace(/^(Value error|Assertion failed),?\s*/i, '')
    return { field, message }
  })
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response
  try {
    response = await fetch(`${BASE_URL}${path}`, {
      headers: { 'Content-Type': 'application/json' },
      ...init,
    })
  } catch {
    throw new ApiError('Cannot reach the API. Is the backend running?', 0)
  }

  if (response.status === 204) return undefined as T

  const body = await response.json().catch(() => null)

  if (!response.ok) {
    if (response.status === 422 && Array.isArray(body?.detail)) {
      const issues = parseIssues(body.detail)
      throw new ApiError(issues[0]?.message ?? 'The submitted data is invalid.', 422, issues)
    }
    const detail = typeof body?.detail === 'string' ? body.detail : `Request failed (${response.status}).`
    throw new ApiError(detail, response.status)
  }

  return body as T
}

/* -------------------------------------------------------------- conversions */

function toTaxpayer(wire: WireTaxpayer): Taxpayer {
  return {
    id: wire.id,
    name: wire.name,
    contactPhone: wire.contact_phone,
    contactAddress: wire.contact_address,
    activityCodes: wire.activity_codes,
    tin: wire.tin,
    vatNumber: wire.vat_number,
    email: wire.email,
    size: wire.size,
    sizeLabel: wire.size_label,
  }
}

function toCase(wire: WireCase): AuditCase {
  return {
    id: wire.id,
    caseNumber: wire.case_number,
    taxpayer: toTaxpayer(wire.taxpayer),
    status: wire.status,
    statusLabel: wire.status_label,
    createdAt: wire.created_at,
    lastStatusUpdateAt: wire.last_status_update_at,
    daysSinceStatusUpdate: wire.days_since_status_update,
    auditedBefore: wire.audited_before,
    previousFindings: wire.previous_findings,
    creationReason: wire.creation_reason,
    taxPeriodFrom: wire.tax_period_from,
    taxPeriodTo: wire.tax_period_to,
    taxType: wire.tax_type,
    placeOfAudit: wire.place_of_audit,
    team: wire.team,
  }
}

function fromNewCase(payload: NewCasePayload) {
  return {
    case_number: payload.caseNumber,
    taxpayer: {
      name: payload.taxpayer.name,
      contact_phone: payload.taxpayer.contactPhone,
      contact_address: payload.taxpayer.contactAddress,
      activity_codes: payload.taxpayer.activityCodes,
      tin: payload.taxpayer.tin,
      vat_number: payload.taxpayer.vatNumber,
      email: payload.taxpayer.email,
      size: payload.taxpayer.size,
    },
    audited_before: payload.auditedBefore,
    previous_findings: payload.previousFindings,
    creation_reason: payload.creationReason,
    tax_period_from: payload.taxPeriodFrom,
    tax_period_to: payload.taxPeriodTo,
    team: payload.team,
  }
}

/* ---------------------------------------------------------------- endpoints */

export const api = {
  async listCases(): Promise<AuditCase[]> {
    const wire = await request<WireCase[]>('/cases')
    return wire.map(toCase)
  },

  async createCase(payload: NewCasePayload): Promise<AuditCase> {
    const wire = await request<WireCase>('/cases', {
      method: 'POST',
      body: JSON.stringify(fromNewCase(payload)),
    })
    return toCase(wire)
  },

  async updateStatus(caseId: string, status: CaseStatus, note = ''): Promise<AuditCase> {
    const wire = await request<WireCase>(`/cases/${caseId}/status`, {
      method: 'PATCH',
      body: JSON.stringify({ status, note }),
    })
    return toCase(wire)
  },

  async nextCaseNumber(): Promise<string> {
    const wire = await request<{ case_number: string }>('/cases/next-number')
    return wire.case_number
  },

  async getActivities(): Promise<{ sections: GastatSection[]; activities: GastatActivity[] }> {
    const wire = await request<{
      sections: GastatSection[]
      activities: { code: string; label: string; section: string; section_label: string }[]
    }>('/activities')
    return {
      sections: wire.sections,
      activities: wire.activities.map((activity) => ({
        code: activity.code,
        label: activity.label,
        section: activity.section,
        sectionLabel: activity.section_label,
      })),
    }
  },

  getStatuses(): Promise<StatusOption[]> {
    return request<StatusOption[]>('/statuses')
  },

  getTaxpayerSizes(): Promise<SizeOption[]> {
    return request<SizeOption[]>('/taxpayer-sizes')
  },

  getTeamRoster(): Promise<TeamRoster> {
    return request<TeamRoster>('/team/roster')
  },

  autoAssignTeam(): Promise<AuditTeam> {
    return request<AuditTeam>('/team/auto-assign')
  },
}
