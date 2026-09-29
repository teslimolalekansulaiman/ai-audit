/**
 * Typed client for the backend API.
 *
 * The wire format is snake_case (FastAPI/Pydantic); everything is mapped to
 * camelCase at this boundary so React components stay idiomatic.
 */

import type {
  AssessmentKind,
  Auditor,
  AuditCase,
  AuditTeam,
  CaseAssessment,
  CaseDocument,
  CaseDraft,
  CaseRemoval,
  DocumentPreview,
  CaseStatus,
  DocumentUploadResult,
  DecisionProspect,
  PenaltyLimb,
  PenaltyPosition,
  ResponseClock,
  ResponseState,
  RungAudience,
  RungTone,
  Treatment,
  LlmTrace,
  StatusEvent,
  GastatActivity,
  GastatSection,
  NewCasePayload,
  SizeOption,
  StatusOption,
  Taxpayer,
  TeamRoster,
  CheckFamily,
  CheckSource,
  Execution,
  RuleFamily,
  SwitchedOff,
  ValidationRuleGroup,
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

interface WireResponseClock {
  request_id: string
  request_number: string
  state: ResponseState
  label: string
  days: number | null
  reason: string
  field: string
  sent_on: string | null
  due_on: string | null
  rung_dates: { rung: number; label: string; due_on: string }[]
  decision_due_on: string | null
  next_action_on: string | null
  rung: number | null
  rung_label: string
  rung_tone: RungTone
  rung_audience: RungAudience
  needs_an_address: boolean
  outstanding: number
  total: number
  reminders_sent: number[]
  actionable: boolean
  extended_to: string | null
  extension_reason: string
  snoozed_until: string | null
  snooze_reason: string
  standard: string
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
  response: WireResponseClock | null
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
  const isFormData = init?.body instanceof FormData
  let response: Response
  try {
    response = await fetch(`${BASE_URL}${path}`, {
      // Let the browser set the multipart boundary itself.
      headers: isFormData ? undefined : { 'Content-Type': 'application/json' },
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

export function toResponseClock(wire: WireResponseClock): ResponseClock {
  return {
    requestId: wire.request_id,
    requestNumber: wire.request_number,
    state: wire.state,
    label: wire.label,
    days: wire.days,
    reason: wire.reason,
    field: wire.field,
    sentOn: wire.sent_on,
    dueOn: wire.due_on,
    rungDates: (wire.rung_dates ?? []).map((item: any) => ({
      rung: item.rung,
      label: item.label,
      dueOn: item.due_on,
    })),
    decisionDueOn: wire.decision_due_on,
    nextActionOn: wire.next_action_on,
    rung: wire.rung ?? null,
    rungLabel: wire.rung_label ?? '',
    rungTone: wire.rung_tone ?? '',
    rungAudience: wire.rung_audience ?? '',
    needsAnAddress: Boolean(wire.needs_an_address),
    outstanding: wire.outstanding,
    total: wire.total,
    remindersSent: wire.reminders_sent,
    actionable: wire.actionable,
    extendedTo: wire.extended_to,
    extensionReason: wire.extension_reason,
    snoozedUntil: wire.snoozed_until,
    snoozeReason: wire.snooze_reason,
    standard: wire.standard,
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
    response: wire.response ? toResponseClock(wire.response) : null,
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
    created_on: payload.createdOn,
    tax_period_from: payload.taxPeriodFrom,
    tax_period_to: payload.taxPeriodTo,
    team: payload.team,
  }
}

/* ---------------------------------------------------------------- endpoints */

export const api = {
  /** Every case, or only those assigned to one audit officer. */
  async listCases(officer?: string): Promise<AuditCase[]> {
    const query = officer ? `?officer=${encodeURIComponent(officer)}` : ''
    const wire = await request<WireCase[]>(`/cases${query}`)
    return wire.map(toCase)
  },

  async createCase(payload: NewCasePayload): Promise<AuditCase> {
    const wire = await request<WireCase>('/cases', {
      method: 'POST',
      body: JSON.stringify(fromNewCase(payload)),
    })
    return toCase(wire)
  },

  /** What deleting this case would take with it. Reads only; removes nothing. */
  async caseRemoval(caseId: string): Promise<CaseRemoval> {
    const wire = await request<{
      case_number: string
      taxpayer: string
      documents: number
      rounds: number
      issues: number
      findings: number
      letters_sent: number
      untouched: boolean
    }>(`/cases/${caseId}/removal`)
    return {
      caseNumber: wire.case_number,
      taxpayer: wire.taxpayer,
      documents: wire.documents,
      rounds: wire.rounds,
      issues: wire.issues,
      findings: wire.findings,
      lettersSent: wire.letters_sent,
      untouched: wire.untouched,
    }
  },

  /** Removes the case and its whole file. Nothing here comes back. */
  deleteCase(caseId: string): Promise<void> {
    return request<void>(`/cases/${caseId}`, { method: 'DELETE' })
  },

  async updateStatus(caseId: string, status: CaseStatus, note = ''): Promise<AuditCase> {
    const wire = await request<WireCase>(`/cases/${caseId}/status`, {
      method: 'PATCH',
      body: JSON.stringify({ status, note }),
    })
    return toCase(wire)
  },

  /** Asks the configured model for a case to prefill the form with. */
  async draftCase(): Promise<CaseDraft> {
    const wire = await request<{
      drafted: boolean
      reason: string | null
      name: string
      address: string
      activity_codes: string[]
      size: string
      tin: string
      vat_number: string
      phone: string
      email: string
      creation_reason: string
      audited_before: boolean
      previous_findings: string
    }>('/cases/draft', { method: 'POST' })
    return {
      drafted: wire.drafted,
      reason: wire.reason,
      name: wire.name,
      address: wire.address,
      activityCodes: wire.activity_codes,
      size: (wire.size || '') as CaseDraft['size'],
      tin: wire.tin,
      vatNumber: wire.vat_number,
      phone: wire.phone,
      email: wire.email,
      creationReason: wire.creation_reason,
      auditedBefore: wire.audited_before,
      previousFindings: wire.previous_findings,
    }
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

  async getTeamRoster(): Promise<TeamRoster> {
    const wire = await request<{
      managers: WireAuditor[]; supervisors: WireAuditor[]; officers: WireAuditor[]
    }>('/team/roster')
    return {
      managers: wire.managers.map(toAuditor),
      supervisors: wire.supervisors.map(toAuditor),
      officers: wire.officers.map(toAuditor),
    }
  },

  /** Suggests a team; given a size, the officer offered may take that taxpayer. */
  autoAssignTeam(size?: string): Promise<AuditTeam> {
    return request<AuditTeam>(`/team/auto-assign${size ? `?size=${size}` : ''}`)
  },

  /** Every check the engine can run, by family and then by document. */
  async getRuleCatalogue(): Promise<RuleFamily[]> {
    const wire = await request<{ families: WireRuleFamily[] }>('/validation-rules')
    return wire.families.map((family) => ({
      family: family.family,
      label: family.label,
      note: family.note,
      total: family.total,
      groups: family.groups.map(toRuleGroup),
    }))
  },
}

function toRuleGroup(group: WireRuleGroup): ValidationRuleGroup {
  return {
    documentKind: group.document_kind,
    label: group.label,
    rules: group.rules.map((rule) => ({
      code: rule.code,
      name: rule.name,
      family: rule.family,
      whatIsChecked: rule.what_is_checked,
      expectedCondition: rule.expected_condition,
      tolerance: rule.tolerance,
      severity: rule.severity,
      category: rule.category,
      source: rule.source,
      execution: rule.execution,
      alsoRequires: rule.also_requires,
      requiresAll: rule.requires_all,
      settledBy: rule.settled_by,
      regulatoryTags: rule.regulatory_tags,
      availability: rule.availability,
      detail: rule.detail,
      active: rule.active,
      switchable: rule.switchable,
      switchedOff: rule.switched_off,
    })),
  }
}

interface WireAuditor {
  name: string
  title: string
  caseload: '' | 'SMALL_MEDIUM' | 'LARGE'
  caseload_label: string
}

function toAuditor(wire: WireAuditor): Auditor {
  return {
    name: wire.name,
    title: wire.title,
    caseload: wire.caseload,
    caseloadLabel: wire.caseload_label,
  }
}

interface WireRule {
  code: string
  name: string
  family: CheckFamily
  what_is_checked: string
  expected_condition: string
  tolerance: string
  severity: string
  category: string
  source: CheckSource
  execution: Execution
  also_requires: string[]
  requires_all: boolean
  settled_by: string[]
  regulatory_tags: string[]
  availability: string
  detail: [string, string][]
  active: boolean
  switchable: boolean
  switched_off: SwitchedOff | null
}

interface WireRuleGroup {
  document_kind: string
  label: string
  rules: WireRule[]
}

interface WireRuleFamily {
  family: CheckFamily
  label: string
  note: string
  total: number
  groups: WireRuleGroup[]
}


/* ------------------------------------------------------- case workspace wire */

interface WireDocument {
  id: string
  filename: string
  content_type: string
  size_bytes: number
  sheet_names: string[]
  total_rows: number
  uploaded_at: string
}

interface WireAssessment {
  id: string
  kind: AssessmentKind
  kind_label: string
  content: string
  created_at: string
  model_role: string
  target: string
  adapter: string
  model: string
  prompt_version: string
  trace_id: string | null
}

interface WireStatusEvent {
  from_status: CaseStatus | null
  to_status: CaseStatus
  changed_at: string
  note: string
}

interface WireTrace {
  id: string
  role: string
  target: string
  adapter: string
  model: string
  model_version: string | null
  occurred_at: string
  latency_ms: number
  agent: string | null
  prompt_version: string | null
  retrieval_sources: string[]
  input_tokens: number | null
  output_tokens: number | null
  total_tokens: number | null
  fallback_used: boolean
  error: string | null
}

function toDocument(wire: WireDocument): CaseDocument {
  return {
    id: wire.id,
    filename: wire.filename,
    contentType: wire.content_type,
    sizeBytes: wire.size_bytes,
    sheetNames: wire.sheet_names,
    totalRows: wire.total_rows,
    uploadedAt: wire.uploaded_at,
  }
}

function toAssessment(wire: WireAssessment): CaseAssessment {
  return {
    id: wire.id,
    kind: wire.kind,
    kindLabel: wire.kind_label,
    content: wire.content,
    createdAt: wire.created_at,
    modelRole: wire.model_role,
    target: wire.target,
    adapter: wire.adapter,
    model: wire.model,
    promptVersion: wire.prompt_version,
    traceId: wire.trace_id,
  }
}

export const caseApi = {
  async get(caseId: string): Promise<AuditCase> {
    return api.listCases().then((cases) => {
      const found = cases.find((item) => item.id === caseId)
      if (!found) throw new ApiError('Audit case not found.', 404)
      return found
    })
  },

  async listDocuments(caseId: string): Promise<CaseDocument[]> {
    const wire = await request<WireDocument[]>(`/cases/${caseId}/documents`)
    return wire.map(toDocument)
  },

  async uploadDocuments(caseId: string, files: File[]): Promise<DocumentUploadResult> {
    const form = new FormData()
    for (const file of files) form.append('files', file)
    const wire = await request<{ accepted: WireDocument[]; rejected: { filename: string; reason: string }[] }>(
      `/cases/${caseId}/documents`,
      { method: 'POST', body: form },
    )
    return { accepted: wire.accepted.map(toDocument), rejected: wire.rejected }
  },

  deleteDocument(caseId: string, documentId: string): Promise<void> {
    return request<void>(`/cases/${caseId}/documents/${documentId}`, { method: 'DELETE' })
  },

  /** The uploaded workbook as a grid, with how the parser read its columns. */
  async previewDocument(caseId: string, documentId: string, sheet?: string): Promise<DocumentPreview> {
    const query = sheet ? `?sheet=${encodeURIComponent(sheet)}` : ''
    const wire = await request<{
      id: string
      filename: string
      content_type: string
      size_bytes: number
      document_kind: string
      sheet_names: string[]
      sheet: { sheet_name: string; rows: string[][]; truncated: boolean; total_rows: number }
      column_roles: Record<string, number>
      column_labels: Record<string, string>
      recognised_boxes: number
      unmatched_rows: string[]
      parsed_rows: number
      unread_columns: string[]
    }>(`/cases/${caseId}/documents/${documentId}/preview${query}`)
    return {
      id: wire.id,
      filename: wire.filename,
      contentType: wire.content_type,
      sizeBytes: wire.size_bytes,
      documentKind: wire.document_kind,
      sheetNames: wire.sheet_names,
      sheet: {
        sheetName: wire.sheet.sheet_name,
        rows: wire.sheet.rows,
        truncated: wire.sheet.truncated,
        totalRows: wire.sheet.total_rows,
      },
      columnRoles: wire.column_roles,
      columnLabels: wire.column_labels,
      recognisedBoxes: wire.recognised_boxes,
      unmatchedRows: wire.unmatched_rows,
      parsedRows: wire.parsed_rows,
      unreadColumns: wire.unread_columns,
    }
  },

  downloadUrl(caseId: string, documentId: string): string {
    return `${BASE_URL}/cases/${caseId}/documents/${documentId}/download`
  },

  async listAssessments(caseId: string): Promise<CaseAssessment[]> {
    const wire = await request<WireAssessment[]>(`/cases/${caseId}/assessments`)
    return wire.map(toAssessment)
  },

  async createAssessment(caseId: string, kind: AssessmentKind, documentText = ''): Promise<CaseAssessment> {
    const wire = await request<WireAssessment>(`/cases/${caseId}/assessments`, {
      method: 'POST',
      body: JSON.stringify({ kind, document_text: documentText }),
    })
    return toAssessment(wire)
  },

  async statusHistory(caseId: string): Promise<StatusEvent[]> {
    const wire = await request<WireStatusEvent[]>(`/cases/${caseId}/status-history`)
    return wire.map((event) => ({
      fromStatus: event.from_status,
      toStatus: event.to_status,
      changedAt: event.changed_at,
      note: event.note,
    }))
  },

  async traces(caseId: string): Promise<LlmTrace[]> {
    const wire = await request<WireTrace[]>(`/cases/${caseId}/traces`)
    return wire.map((trace) => ({
      id: trace.id,
      role: trace.role,
      target: trace.target,
      adapter: trace.adapter,
      model: trace.model,
      modelVersion: trace.model_version,
      occurredAt: trace.occurred_at,
      latencyMs: trace.latency_ms,
      agent: trace.agent,
      promptVersion: trace.prompt_version,
      retrievalSources: trace.retrieval_sources,
      inputTokens: trace.input_tokens,
      outputTokens: trace.output_tokens,
      totalTokens: trace.total_tokens,
      fallbackUsed: trace.fallback_used,
      error: trace.error,
    }))
  },
}


/* ------------------------------------------------- the response standard */

/**
 * Every request's clock on one case, oldest first.
 *
 * Every request, not the worst one. The caseload row shows the worst because it
 * has a single cell; the case has room to say that the opening ask is at day 63
 * and the additional one raised last month is at day 22, and an auditor looking
 * at the case needs both.
 */
export async function listResponseClocks(caseId: string): Promise<ResponseClock[]> {
  const wire = await request<WireResponseClock[]>(`/cases/${caseId}/investigation/response`)
  return wire.map(toResponseClock)
}

/** Drafts the reminder next due. Nothing is sent: it lands in the composer. */
/**
 * Drafts the rung that is next due on one request.
 *
 * Which rung that is stays the server's to decide - a caller choosing could
 * ask for a second reminder before a first. What the caller must supply is the
 * address for a rung that goes past the correspondence: the server refuses an
 * executive rung without one, because a finance officer's email is not a fact
 * this platform holds about a company. `clock.needsAnAddress` says when.
 *
 * Required rather than optional on purpose. Defaulting it to '' put an empty
 * body on every call and made every CFO and CEO rung a 409 that nothing in the
 * UI could explain.
 */
export async function draftReminder(
  caseId: string,
  requestId: string,
  recipient: string,
): Promise<void> {
  await request(`/cases/${caseId}/investigation/requests/${requestId}/reminder`, {
    method: 'POST',
    body: JSON.stringify({ recipient: recipient.trim() }),
  })
}

export async function grantExtension(
  caseId: string,
  requestId: string,
  body: { until: string; reason: string },
): Promise<ResponseClock[]> {
  const wire = await request<WireResponseClock[]>(
    `/cases/${caseId}/investigation/requests/${requestId}/extension`,
    { method: 'POST', body: JSON.stringify(body) },
  )
  return wire.map(toResponseClock)
}

/** Defers the interruption. It resolves nothing and changes no state. */
export async function deferResponseFlag(
  caseId: string,
  requestId: string,
  body: { until: string; reason: string },
): Promise<ResponseClock[]> {
  const wire = await request<WireResponseClock[]>(
    `/cases/${caseId}/investigation/requests/${requestId}/defer`,
    { method: 'POST', body: JSON.stringify(body) },
  )
  return wire.map(toResponseClock)
}

export async function recordContact(
  caseId: string,
  requestId: string,
  body: { occurredOn: string; note: string; newDate: string | null },
): Promise<ResponseClock[]> {
  const wire = await request<WireResponseClock[]>(
    `/cases/${caseId}/investigation/requests/${requestId}/contact`,
    {
      method: 'POST',
      body: JSON.stringify({
        occurred_on: body.occurredOn,
        note: body.note,
        new_date: body.newDate,
      }),
    },
  )
  return wire.map(toResponseClock)
}

interface WireDecision {
  request_id: string
  request_number: string
  days_elapsed: number
  items_asked: number
  items_received: number
  outstanding: string[]
  reminders: [number, string][]
  cost: {
    checks_total: number
    checks_not_run: number
    waiting_on: { document: string; label: string; checks: number }[]
    unmeasured: boolean
    statement: string
  }
  provisions: { topic: string; reference: string; title: string; text: string; citation_id: string }[]
  provisions_note: string
  already_decided: boolean
}

/** What the decision screen shows. It recommends nothing. */
export async function readDecision(caseId: string, requestId: string): Promise<DecisionProspect> {
  const wire = await request<WireDecision>(
    `/cases/${caseId}/investigation/requests/${requestId}/decision`,
  )
  return {
    requestId: wire.request_id,
    requestNumber: wire.request_number,
    daysElapsed: wire.days_elapsed,
    itemsAsked: wire.items_asked,
    itemsReceived: wire.items_received,
    outstanding: wire.outstanding,
    reminders: wire.reminders,
    cost: {
      checksTotal: wire.cost.checks_total,
      checksNotRun: wire.cost.checks_not_run,
      waitingOn: wire.cost.waiting_on,
      unmeasured: wire.cost.unmeasured,
      statement: wire.cost.statement,
    },
    provisions: wire.provisions.map((one) => ({
      topic: one.topic,
      reference: one.reference,
      title: one.title,
      text: one.text,
      citationId: one.citation_id,
    })),
    provisionsNote: wire.provisions_note,
    alreadyDecided: wire.already_decided,
  }
}

/**
 * Records the position taken. It does not close the case.
 *
 * No amount is sent because none is asked for: whether a penalty arises is a
 * characterisation, and what it comes to is settled elsewhere entirely.
 */
export async function recordDetermination(
  caseId: string,
  requestId: string,
  body: {
    basis: string
    effect: string
    treatment: Treatment
    treatmentNote: string
    penaltyPosition: PenaltyPosition
    penaltyLimb: PenaltyLimb | null
    penaltyNote: string
    citationIds: string[]
  },
): Promise<void> {
  await request(`/cases/${caseId}/investigation/requests/${requestId}/determination`, {
    method: 'POST',
    body: JSON.stringify({
      basis: body.basis,
      effect: body.effect,
      treatment: body.treatment,
      treatment_note: body.treatmentNote,
      penalty_position: body.penaltyPosition,
      penalty_limb: body.penaltyLimb,
      penalty_note: body.penaltyNote,
      citation_ids: body.citationIds,
    }),
  })
}
