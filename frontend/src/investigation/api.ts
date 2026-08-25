/** Client for the investigation workspace API. */

import { ApiError } from '../lib/api'
import type {
  AssessmentView, AuditorDecisionKind, EvidenceView, FlagDetail, FlagsView,
  InvestigationSummary, ReconciliationView, RuleExceptionRow, RegulatoryView,
  RoundSummary, TimelineEntry, ValidationView,
} from './types'

const BASE_URL = import.meta.env.VITE_API_BASE_URL ?? '/api'

/**
 * Keys whose values are data dictionaries, not field names. Their keys must
 * survive untouched - renaming `rules_not_run` inside a metrics blob would
 * silently corrupt what the auditor reads.
 */
const OPAQUE_KEYS = new Set([
  'metrics', 'computed', 'detail', 'summary', 'totals', 'readiness',
  'materiality', 'raw', 'mapping_confidence',
])

function toCamel(key: string): string {
  return key.replace(/_([a-z0-9])/g, (_, character: string) => character.toUpperCase())
}

/** Recursively converts wire keys to camelCase, leaving data dictionaries alone. */
function camelize(value: unknown): unknown {
  if (Array.isArray(value)) return value.map(camelize)
  if (value === null || typeof value !== 'object') return value
  const result: Record<string, unknown> = {}
  for (const [key, item] of Object.entries(value as Record<string, unknown>)) {
    result[toCamel(key)] = OPAQUE_KEYS.has(key) ? item : camelize(item)
  }
  return result
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const isFormData = init?.body instanceof FormData
  let response: Response
  try {
    response = await fetch(`${BASE_URL}${path}`, {
      headers: isFormData ? undefined : { 'Content-Type': 'application/json' },
      ...init,
    })
  } catch {
    throw new ApiError('Cannot reach the API. Is the backend running?', 0)
  }
  const body = await response.json().catch(() => null)
  if (!response.ok) {
    const detail = typeof body?.detail === 'string' ? body.detail : `Request failed (${response.status}).`
    throw new ApiError(detail, response.status)
  }
  return camelize(body) as T
}

function roundQuery(round?: number | null): string {
  return round == null ? '' : `?round=${round}`
}

export const investigationApi = {
  summary(caseId: string): Promise<InvestigationSummary> {
    return request(`/cases/${caseId}/investigation/summary`)
  },

  async uploadDocuments(
    caseId: string,
    documentKind: string,
    files: File[],
    requestItemId?: string,
  ): Promise<{ accepted: Record<string, string>[]; rejected: { filename: string; reason: string }[] }> {
    const form = new FormData()
    form.append('document_kind', documentKind)
    if (requestItemId) form.append('request_item_id', requestItemId)
    for (const file of files) form.append('files', file)
    return request(`/cases/${caseId}/investigation/documents`, { method: 'POST', body: form })
  },

  runRound(caseId: string, trigger: 'INITIAL' | 'ENHANCED'): Promise<RoundSummary> {
    return request(`/cases/${caseId}/investigation/rounds`, {
      method: 'POST',
      body: JSON.stringify({ trigger }),
    })
  },

  validation(caseId: string, round?: number | null): Promise<ValidationView> {
    return request(`/cases/${caseId}/investigation/validation${roundQuery(round)}`)
  },

  ruleExceptions(caseId: string, ruleCode: string, round?: number | null): Promise<RuleExceptionRow[]> {
    return request(`/cases/${caseId}/investigation/validation/${ruleCode}/exceptions${roundQuery(round)}`)
  },

  reconciliation(caseId: string, round?: number | null): Promise<ReconciliationView> {
    return request(`/cases/${caseId}/investigation/reconciliation${roundQuery(round)}`)
  },

  flags(caseId: string, round?: number | null): Promise<FlagsView> {
    return request(`/cases/${caseId}/investigation/flags${roundQuery(round)}`)
  },

  flagDetail(caseId: string, flagId: string, round?: number | null): Promise<FlagDetail> {
    return request(`/cases/${caseId}/investigation/flags/${flagId}${roundQuery(round)}`)
  },

  evidence(caseId: string, round?: number | null): Promise<EvidenceView> {
    return request(`/cases/${caseId}/investigation/evidence${roundQuery(round)}`)
  },

  regulatory(caseId: string, round?: number | null): Promise<RegulatoryView> {
    return request(`/cases/${caseId}/investigation/regulatory${roundQuery(round)}`)
  },

  assessment(caseId: string, round?: number | null): Promise<AssessmentView> {
    return request(`/cases/${caseId}/investigation/assessment${roundQuery(round)}`)
  },

  timeline(caseId: string): Promise<{ entries: TimelineEntry[] }> {
    return request(`/cases/${caseId}/investigation/timeline`)
  },

  updateRecommendation(
    caseId: string,
    recommendationId: string,
    payload: { status?: string; priority?: string; sample_count?: number; auditor_comment?: string },
  ): Promise<unknown> {
    return request(`/cases/${caseId}/investigation/recommendations/${recommendationId}`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    })
  },

  createRequest(caseId: string, recommendationIds: string[], notes = ''): Promise<unknown> {
    return request(`/cases/${caseId}/investigation/requests`, {
      method: 'POST',
      body: JSON.stringify({ recommendation_ids: recommendationIds, notes }),
    })
  },

  updateRequest(caseId: string, requestId: string, status: string): Promise<unknown> {
    return request(`/cases/${caseId}/investigation/requests/${requestId}`, {
      method: 'PATCH',
      body: JSON.stringify({ status }),
    })
  },

  recordDecision(
    caseId: string,
    flagId: string,
    decision: AuditorDecisionKind,
    rationale: string,
  ): Promise<{ decision: string; creatingFinding?: boolean; createsFinding: boolean }> {
    return request(`/cases/${caseId}/investigation/flags/${flagId}/decision`, {
      method: 'POST',
      body: JSON.stringify({ decision, rationale }),
    })
  },
}
