/** Client for the investigation workspace API. */

import { ApiError } from '../lib/api'
import type { PenaltyPosition } from '../types'
import type {
  ActivityProfiles,
  PendingBeforeRunning,
  CheckWithBasis,
  ChecksView,
  ActivityProfilesRead,
  CounterpartiesView,
  FindingsPage,
  RegisterAction,
  RegisterView,
  GroupAnswered,
  GroupApproved,
  GroupDecisionResult,
  GroupsResult,
  ReadingGroups,
  TaxpayerNameResult,
  AccountRoleWorkView,
  ImportSuppliersView,
  ReadingsView,
  ReadingRun,
  ReadingWordingsView,
  ReceiptLine,
  ReceiptLinesView,
  ReceiptsView,
  RelationshipsView,
  AgentFinding, AgentRun, AskDraft, AskKind, AssessmentView, AuditReport, AuditorDecisionKind,
  ConfirmationResult, Determination, IssueAsk, ReviewCompleted, ReviewStatus,
  AskReading, ChatView, CompletenessView, Correspondence, ReplyReading,
  CorrespondenceView,
  EmailTranslation,
  EvidenceView, ExceptionLogView, ExceptionStatus, Finding, FindingDraft, FlagDetail, FlagsView,
  Hypothesis, HypothesisState, InvestigationSummary, InvestigationView, OutcomeView,
  InvestigatorView, MappingWorkView, ReconciliationView, RegulatoryView, ReportTemplate,
  PublicNoticeProspect,
  RoundProgress, RoundSummary, SheetMapping, TaxpayerRequest,
  Breakdown,
  ConsolidatedIssue,
  RuleExceptionRow, SpecException,
  RequestItem, Submission, TimelineEntry, UploadResult, ValidationView,
  DocumentChange, SheetDetection,
} from './types'

const BASE_URL = import.meta.env.VITE_API_BASE_URL ?? '/api'

/**
 * Keys whose values are data dictionaries, not field names. Their keys must
 * survive untouched - renaming `rules_not_run` inside a metrics blob would
 * silently corrupt what the auditor reads.
 */
const OPAQUE_KEYS = new Set([
  // `shown` sits beside `totals` and is read the same way: a bag of counts
  // keyed by the wire name. Camelising it would rename the keys the caller
  // looks up, and the lookups would quietly return undefined.
  'metrics', 'computed', 'detail', 'summary', 'totals', 'shown', 'previous', 'readiness',
  'materiality', 'raw', 'mapping_confidence', 'provenance', 'traceability',
  'values',
  // What the investigator asked a look for, in the look's own parameter names.
  // Shown as asked; renamed, it would not be the request that ran.
  'arguments',
  // Document kinds, as the wire names them, to the reason the file did not read.
  'unreadable',
  // Seconds keyed by phase name, as the round recorded them. Every key today
  // is a single word and would survive camelising untouched, which is exactly
  // how this kind of bug waits: the first phase named with two words would be
  // renamed here and read as undefined everywhere else.
  'phase_seconds',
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

  /**
   * Every check that reaches its answer by reading the file's own words, each
   * with the schedule rule and the article that ask for it.
   *
   * Model-free: it says what is outstanding, and the panels do the reading.
   */
  readings(caseId: string): Promise<ReadingsView> {
    return request(`/cases/${caseId}/investigation/readings`)
  },

  /**
   * Attaches workbooks. Omit the kind and each sheet is classified instead,
   * which is how the auditor drops whatever the taxpayer sent.
   */
  /**
   * Attaches files, and insists the answer is one a caller can read.
   *
   * An upload is the one call whose result the screen renders directly - which
   * files were rejected, which sheets were detected - so a response missing
   * those lists is not an upload that found nothing. It is an upload whose
   * outcome is unknown, and the difference matters: returning empty arrays
   * would put "0 rejected, 0 detected" on the screen and read as a clean
   * result, while reading them unchecked took the whole workspace down with a
   * TypeError the moment anything answered in another shape.
   */
  async uploadDocuments(
    caseId: string,
    documentKind: string | null,
    files: File[],
    requestItemId?: string,
  ): Promise<UploadResult> {
    const form = new FormData()
    if (documentKind) form.append('document_kind', documentKind)
    if (requestItemId) form.append('request_item_id', requestItemId)
    for (const file of files) form.append('files', file)
    const result = await request<UploadResult>(`/cases/${caseId}/investigation/documents`, {
      method: 'POST',
      body: form,
    })
    if (!Array.isArray(result?.rejected) || !Array.isArray(result?.detected)) {
      throw new Error(
        'The upload was accepted but the reply did not say what happened to the files. ' +
          'Nothing has been recorded against the case - reload and check Data & Documents ' +
          'before attaching them again.',
      )
    }
    return { ...result, accepted: result.accepted ?? [], datasets: result.datasets ?? [] }
  },

  /**
   * Says what a worksheet is, or sets it aside. Naming the kind confirms it.
   *
   * Rejects with 409 when the sheet's own columns argue for a different kind
   * and no reason for overruling that was given.
   */
  assignSheet(
    caseId: string,
    sheetId: string,
    payload: { documentKind?: string; included?: boolean; overrideReason?: string },
  ): Promise<{ sheetId: string }> {
    return request(`/cases/${caseId}/investigation/documents/sheets/${sheetId}`, {
      method: 'PATCH',
      body: JSON.stringify({
        document_kind: payload.documentKind ?? null,
        included: payload.included ?? null,
        override_reason: payload.overrideReason ?? '',
      }),
    })
  },

  /** The conversation so far, and what is worth asking of this case. */
  chat(caseId: string): Promise<ChatView> {
    return request(`/cases/${caseId}/investigation/chat`)
  },

  /** Asks a question about this case. Read-only: nothing here changes it. */
  askAboutCase(caseId: string, question: string, round?: number | null): Promise<ChatView> {
    return request(`/cases/${caseId}/investigation/chat`, {
      method: 'POST',
      body: JSON.stringify({ question, round_number: round ?? null }),
    })
  },

  /** The latest investigation of a round, and what it produced. */
  investigation(caseId: string, round?: number | null): Promise<InvestigatorView> {
    const query = round == null ? '' : `?round=${round}`
    return request(`/cases/${caseId}/investigation/agent${query}`)
  },

  /** Investigates the anomalies a round measured. Explicit, never automatic. */
  investigate(caseId: string, roundNumber?: number | null): Promise<AgentRun> {
    return request(`/cases/${caseId}/investigation/agent`, {
      method: 'POST',
      body: JSON.stringify({ round_number: roundNumber ?? null }),
    })
  },

  /** Every question the investigation is working, worst first. */
  hypotheses(caseId: string, round?: number | null): Promise<InvestigationView> {
    const query = round == null ? '' : `?round=${round}`
    return request(`/cases/${caseId}/investigation/hypotheses${query}`)
  },


  /** The auditor opening a question themselves, against no rule at all. */
  raiseHypothesis(
    caseId: string,
    statement: string,
    wouldSettleIt: string[] = [],
    round?: number | null,
  ): Promise<Hypothesis> {
    const query = round == null ? '' : `?round=${round}`
    return request(`/cases/${caseId}/investigation/hypotheses${query}`, {
      method: 'POST',
      body: JSON.stringify({ statement, would_settle_it: wouldSettleIt }),
    })
  },

  /** The auditor settling a question. The only route to CONFIRMED. */
  decideHypothesis(
    caseId: string,
    hypothesisId: string,
    state: HypothesisState,
    reason: string,
  ): Promise<Hypothesis> {
    return request(`/cases/${caseId}/investigation/hypotheses/${hypothesisId}/decision`, {
      method: 'POST',
      body: JSON.stringify({ state, reason }),
    })
  },

  /** Sets an agent finding aside, or brings it back. Never deletes it. */
  reviewAgentFinding(caseId: string, findingId: string, dismissed: boolean): Promise<AgentFinding> {
    return request(`/cases/${caseId}/investigation/agent/findings/${findingId}`, {
      method: 'PATCH',
      body: JSON.stringify({ dismissed }),
    })
  },

  /** Accepts the detected kind for every sheet still awaiting one. */
  confirmSheets(caseId: string, sheetIds?: string[]): Promise<ConfirmationResult> {
    return request(`/cases/${caseId}/investigation/documents/sheets/confirm`, {
      method: 'POST',
      body: JSON.stringify({ sheet_ids: sheetIds ?? null }),
    })
  },

  /** Takes a file out of current data: kept for the rounds that read it, deleted otherwise. */
  detachDocument(
    caseId: string,
    documentId: string,
  ): Promise<DocumentChange & { detached: string }> {
    return request(`/cases/${caseId}/investigation/documents/${documentId}`, { method: 'DELETE' })
  },

  /**
   * Puts an updated version of a file in the place of the one on the case. The
   * next round reads the new file; every round that read the old one keeps it.
   */
  replaceDocument(
    caseId: string,
    documentId: string,
    file: File,
  ): Promise<DocumentChange & { replaced: string; detected: SheetDetection[] }> {
    const form = new FormData()
    form.append('file', file)
    return request(`/cases/${caseId}/investigation/documents/${documentId}/replace`, {
      method: 'POST',
      body: form,
    })
  },

  /** Records whether a received document actually answers what was asked. */
  reviewSubmission(
    caseId: string,
    submissionId: string,
    payload: { sufficiency: 'SUFFICIENT' | 'INSUFFICIENT'; reviewedBy?: string; reviewNote?: string },
  ): Promise<Submission> {
    return request(`/cases/${caseId}/investigation/submissions/${submissionId}`, {
      method: 'PATCH',
      body: JSON.stringify({
        sufficiency: payload.sufficiency,
        reviewed_by: payload.reviewedBy ?? 'Auditor',
        review_note: payload.reviewNote ?? '',
      }),
    })
  },

  /** Withdraws a request item, or puts a withdrawn one back in play. */
  updateRequestItem(
    caseId: string,
    itemId: string,
    payload: { status: 'OUTSTANDING' | 'WITHDRAWN'; note?: string },
  ): Promise<RequestItem> {
    return request(`/cases/${caseId}/investigation/requests/items/${itemId}`, {
      method: 'PATCH',
      body: JSON.stringify({ status: payload.status, note: payload.note ?? '' }),
    })
  },

  /** The relationships between this case's documents, proposed or confirmed, measured. */
  relationships(caseId: string): Promise<RelationshipsView> {
    return request(`/cases/${caseId}/investigation/relationships`)
  },

  /** A confirmed relationship's gap, opened as a question in Investigation. */
  raiseFromRelationship(caseId: string, probeId: string): Promise<{ id: string; state: string }> {
    return request(`/cases/${caseId}/investigation/relationships/${probeId}/question`, {
      method: 'POST',
    })
  },

  /** The auditor's own relationship, confirmed as it is written. */
  writeRelationship(
    caseId: string,
    body: { title: string; question?: string; spec: Record<string, unknown> },
  ): Promise<{ id: string; key: string; status: string }> {
    return request(`/cases/${caseId}/investigation/relationships`, {
      method: 'POST',
      body: JSON.stringify(body),
    })
  },

  /** Accepts a question asked of this case, or sets one aside. */
  updateProbe(
    caseId: string,
    probeId: string,
    status: 'ACCEPTED' | 'DISMISSED',
  ): Promise<{ status: string }> {
    return request(`/cases/${caseId}/investigation/probes/${probeId}`, {
      method: 'PATCH',
      body: JSON.stringify({ status }),
    })
  },

  /**
   * Discards every conclusion drawn about this case, keeping the documents.
   * Returns what was removed, so the screen can say rather than assume.
   */
  clearAnalysis(caseId: string): Promise<{ rounds: number; flags: number; findings_cleared: boolean }> {
    return request(`/cases/${caseId}/investigation/rounds`, { method: 'DELETE' })
  },

  /** What the round running for this case is doing. Polled while one is. */
  roundProgress(caseId: string): Promise<RoundProgress> {
    return request(`/cases/${caseId}/investigation/rounds/progress`)
  },

  /** What the case is still waiting on, read before a round rather than after. */
  pending(caseId: string): Promise<PendingBeforeRunning> {
    return request(`/cases/${caseId}/investigation/pending`)
  },

  /**
   * Runs a round.
   *
   * `onProposals` is the auditor's decision, taken at the warning: run on what
   * a model read where nothing has been settled. It does not confirm anything
   * - a confirmation is remembered for the taxpayer and reused on their later
   * cases, so one nobody gave could never be told from a real one afterwards.
   * The round proceeds on them and records that it did.
   */
  runRound(
    caseId: string,
    trigger: 'INITIAL' | 'ENHANCED',
    onProposals = false,
  ): Promise<RoundSummary> {
    return request(`/cases/${caseId}/investigation/rounds`, {
      method: 'POST',
      body: JSON.stringify({ trigger, on_proposals: onProposals }),
    })
  },

  validation(caseId: string, round?: number | null): Promise<ValidationView> {
    return request(`/cases/${caseId}/investigation/validation${roundQuery(round)}`)
  },

  /**
   * Everything the round produced, in six groups and one shape.
   *
   * A second presentation of what the five analysis sections already show,
   * drawn from the same services on the server. It decides nothing the
   * sections have not already decided.
   */
  findingsPage(caseId: string, round?: number | null): Promise<FindingsPage> {
    return request(`/cases/${caseId}/investigation/findings-page${roundQuery(round)}`)
  },

  /**
   * The Findings list: every output any part of the platform produced, one
   * item per cause, with the ledger that says where each output went.
   */
  register(caseId: string, round?: number | null): Promise<RegisterView> {
    return request(`/cases/${caseId}/investigation/register${roundQuery(round)}`)
  },

  /** One decision on one part of a register item, through the record it already has. */
  registerDecision(
    caseId: string,
    partKey: string,
    action: RegisterAction,
    reason: string,
  ): Promise<{ recorded: string }> {
    return request(`/cases/${caseId}/investigation/register/decision`, {
      method: 'POST',
      body: JSON.stringify({ part_key: partKey, action, reason }),
    })
  },

  /**
   * The lines one check took issue with, in the order it raised them, each
   * with the line itself where it is about one.
   */
  ruleExceptions(
    caseId: string,
    ruleCode: string,
    round?: number | null,
    limit?: number,
  ): Promise<RuleExceptionRow[]> {
    const query = new URLSearchParams()
    if (round != null) query.set('round', String(round))
    if (limit != null) query.set('limit', String(limit))
    const suffix = query.toString() ? `?${query}` : ''
    return request(
      `/cases/${caseId}/investigation/validation/${encodeURIComponent(ruleCode)}/exceptions${suffix}`,
    )
  },

  /** Sheets with a column binding an auditor still has to settle. */
  mappings(caseId: string): Promise<MappingWorkView> {
    return request(`/cases/${caseId}/investigation/documents/mappings`)
  },

  /**
   * Records the auditor's choice of column, and remembers the layout.
   *
   * A column index binds the field; `null` means the file does not carry that
   * column, which is a real answer rather than a way of skipping the question.
   */
  confirmMapping(
    caseId: string,
    sheetId: string,
    choices: Record<string, number | null>,
    confirmedBy = '',
  ): Promise<SheetMapping> {
    return request(`/cases/${caseId}/investigation/documents/mappings/${sheetId}`, {
      method: 'POST',
      body: JSON.stringify({ choices, confirmed_by: confirmedBy }),
    })
  },

  /**
   * Every account of the taxpayer's chart, with a role proposed for any with none.
   *
   * Opening this is what triggers the reading. Accounts already settled - on
   * this case or on an earlier one for the same taxpayer - cost nothing here,
   * which is what makes remembering worth doing.
   */
  accountRoles(caseId: string): Promise<AccountRoleWorkView> {
    return request(`/cases/${caseId}/investigation/documents/account-roles`)
  },

  /** Every supplier on the purchase records, what its lines say, and what it was read as. */
  importSuppliers(caseId: string): Promise<ImportSuppliersView> {
    return request(`/cases/${caseId}/investigation/imports/suppliers`)
  },

  /** Puts every supplier nothing has answered for to the model, now. */
  readImportSuppliers(caseId: string): Promise<ImportSuppliersView> {
    return request(`/cases/${caseId}/investigation/imports/suppliers/read`, { method: 'POST' })
  },

  /** Agrees the proposals for these suppliers, as they stand. */
  confirmImportSuppliers(caseId: string, keys: string[]): Promise<ImportSuppliersView> {
    return request(`/cases/${caseId}/investigation/imports/suppliers/confirm`, {
      method: 'POST',
      body: JSON.stringify({ keys }),
    })
  },

  /** The auditor's own answer for one supplier: ENGAGES, NOT_ENGAGED or UNCLEAR. */
  answerImportSupplier(
    caseId: string,
    key: string,
    label: string,
    reason = '',
  ): Promise<ImportSuppliersView> {
    return request(`/cases/${caseId}/investigation/imports/suppliers/answer`, {
      method: 'POST',
      body: JSON.stringify({ key, label, reason }),
    })
  },

  /**
   * One answer for a pile of suppliers, recorded for each as the auditor's own.
   * A supplier whose reading already says it is agreed rather than rewritten.
   */
  answerImportSuppliers(
    caseId: string,
    keys: string[],
    label: string,
    reason = '',
  ): Promise<ImportSuppliersView> {
    return request(`/cases/${caseId}/investigation/imports/suppliers/answers`, {
      method: 'POST',
      body: JSON.stringify({ keys, label, reason }),
    })
  },

  /**
   * Records what the auditor settled, and remembers it for this taxpayer.
   *
   * Keyed by account code. Remembered against the account's name too, so the
   * next case inherits the decision while an account renamed under the same
   * code comes back to be looked at.
   */
  confirmAccountRoles(
    caseId: string,
    choices: Record<string, string>,
    confirmedBy = '',
  ): Promise<AccountRoleWorkView> {
    return request(`/cases/${caseId}/investigation/documents/account-roles`, {
      method: 'POST',
      body: JSON.stringify({ choices, confirmed_by: confirmedBy }),
    })
  },

  /**
   * Every distinct wording on the bank's credit side, and what it was read as.
   *
   * The comparisons that use it wait on an auditor agreeing the readings, so
   * this is the screen that unblocks them rather than a report of something
   * already decided.
   */
  receipts(caseId: string): Promise<ReceiptsView> {
    return request(`/cases/${caseId}/investigation/receipts`)
  },
  /** The same split as the purchases: draw first, read after. */
  readReceipts(caseId: string): Promise<ReceiptsView> {
    return request(`/cases/${caseId}/investigation/receipts/read`, { method: 'POST' })
  },

  /** The credits one wording carries, each with any division the auditor made. */
  receiptLines(caseId: string, key: string): Promise<ReceiptLinesView> {
    return request(`/cases/${caseId}/investigation/receipts/${encodeURIComponent(key)}/lines`)
  },

  /**
   * Divides one credit into parts the comparison places one by one. Refused,
   * with the reason, where the parts do not add to the credit to the halala.
   */
  divideReceiptLine(
    caseId: string,
    rowId: string,
    parts: {
      amount: string
      label: string
      excluded_under?: string
      engaged_under?: string
      account_reference?: string
      reason?: string
    }[],
  ): Promise<ReceiptLine> {
    return request(`/cases/${caseId}/investigation/receipts/lines/${rowId}/parts`, {
      method: 'PUT',
      body: JSON.stringify({ parts }),
    })
  },

  /** Puts a credit back under the reading of its wording. */
  undivideReceiptLine(caseId: string, rowId: string): Promise<{ cleared: boolean }> {
    return request(`/cases/${caseId}/investigation/receipts/lines/${rowId}/parts`, {
      method: 'DELETE',
    })
  },

  /** Agrees a set of readings. Nothing counts in a comparison until this. */
  confirmReceipts(caseId: string, keys: string[]): Promise<{ confirmed: number }> {
    return request(`/cases/${caseId}/investigation/receipts/confirm`, {
      method: 'POST',
      body: JSON.stringify({ keys }),
    })
  },

  /**
   * The auditor disagreeing with a reading, which is why it is shown.
   *
   * `excludedUnder` is left out to keep whatever exclusion is already on the
   * reading, and sent as '' to file it under none of them - which is a real
   * answer, and the one that keeps the list from quietly absorbing whatever
   * it has no heading for. `engagedUnder` is the same on the other side of the
   * answer: which business a supply was made in, or '' for "cannot tell".
   */
  labelReceipt(
    caseId: string,
    key: string,
    label: string,
    reason = '',
    excludedUnder?: string,
    engagedUnder?: string,
  ): Promise<{
    key: string
    label: string
    excludedUnder: string
    engagedUnder: string
    confirmed: boolean
  }> {
    return request(`/cases/${caseId}/investigation/receipts/${encodeURIComponent(key)}/label`, {
      method: 'POST',
      body: JSON.stringify({
        label,
        reason,
        ...(excludedUnder === undefined ? {} : { excluded_under: excludedUnder }),
        ...(engagedUnder === undefined ? {} : { engaged_under: engagedUnder }),
      }),
    })
  },

  /**
   * Every distinct description on the purchase register, and what it was read as.
   *
   * The screen behind the check that looks for expenditure whose deductibility
   * has to be established. Until these are settled that check reports how much
   * of the register nothing could classify - honest, and not useful.
   */
  /**
   * Every distinct wording one rule's rows carry, and what each was read as.
   *
   * Keyed on the rule as well as the question, because the same question is
   * put to three different populations: rule 15 asks about restricted input
   * tax on the purchase register, and rules 24 and 26 ask it again of the two
   * import regimes. The answers are shared - one reading per wording - while
   * the rows are not.
   */
  reading(caseId: string, number: string, key: string): Promise<ReadingWordingsView> {
    return request(`/cases/${caseId}/investigation/readings/${number}/${key}`)
  },

  /** Asks for whatever is unread. Separate from the view so the panel draws
   *  before a model has answered anything. */
  askForReading(caseId: string, number: string, key: string): Promise<ReadingWordingsView> {
    return request(`/cases/${caseId}/investigation/readings/${number}/${key}/read`, {
      method: 'POST',
    })
  },

  /**
   * Limb (g), divided into the kinds its rows fall into.
   *
   * A second request rather than the tail of the first, because the seven limb
   * groups are finished the moment the reading above answers and are what the
   * auditor is waiting for. Running this inline meant nobody saw an Article 50
   * answer until a question about gifts had also been answered.
   */
  askForKinds(caseId: string, number: string, key: string): Promise<ReadingRun> {
    return request(`/cases/${caseId}/investigation/readings/${number}/${key}/kinds`, {
      method: 'POST',
    })
  },

  /** Agrees a set of readings. Nothing counts in the check until this. */
  confirmReading(
    caseId: string, number: string, key: string, keys: string[],
  ): Promise<{ confirmed: number }> {
    return request(`/cases/${caseId}/investigation/readings/${number}/${key}/confirm`, {
      method: 'POST',
      body: JSON.stringify({ keys }),
    })
  },

  /** The auditor disagreeing with a reading, which is why it is shown. The
   *  wording's key travels in the body: a fingerprint carries whatever
   *  whitespace and punctuation the file wrote. */
  labelReading(
    caseId: string, number: string, key: string, wording: string, label: string, reason = '',
  ): Promise<{ key: string; label: string; confirmed: boolean }> {
    return request(`/cases/${caseId}/investigation/readings/${number}/${key}/label`, {
      method: 'POST',
      body: JSON.stringify({ key: wording, label, reason }),
    })
  },
  /**
   * Every check the platform runs, with the provision that founds it.
   *
   * Not under a case: which article founds a check is the same answer
   * whichever taxpayer is being audited. Reads only - it establishes nothing,
   * so opening the screen costs no model call.
   */
  checks(surface?: string): Promise<ChecksView> {
    const query = surface ? `?surface=${encodeURIComponent(surface)}` : ''
    return request(`/checks${query}`)
  },

  check(code: string): Promise<CheckWithBasis> {
    return request(`/checks/${encodeURIComponent(code)}`)
  },

  /**
   * Searches the regulations for whatever has no basis yet, and records it.
   *
   * A model call per check that has none, so it is something somebody presses
   * rather than something a page load does. Expensive once, free afterwards -
   * the answer is kept against the corpus version.
   */
  establishBases(surface?: string): Promise<ChecksView> {
    const query = surface ? `?surface=${encodeURIComponent(surface)}` : ''
    return request(`/checks/basis${query}`, { method: 'POST' })
  },

  /** The auditor establishing the provision themselves. It outranks what was
   *  retrieved and does not erase it. */
  overrideBasis(code: string, articles: string[], reason: string): Promise<CheckWithBasis> {
    return request(`/checks/${encodeURIComponent(code)}/basis/override`, {
      method: 'POST',
      body: JSON.stringify({ articles, reason }),
    })
  },

  /**
   * This question's rows, divided into the populations an auditor argues about.
   *
   * Derived on every read and never stored. A group is what the readings say
   * it is; storing membership would create a second answer that drifts from
   * the first, and the first is the one in the letter.
   */
  readingGroups(caseId: string, number: string, key: string): Promise<ReadingGroups> {
    return request(`/cases/${caseId}/investigation/readings/${number}/${key}/groups`)
  },

  /**
   * What the auditor decided about one population, over the rows still in it.
   *
   * The rule's own limits are enforced by the API, not by the buttons this
   * screen draws: Article 49 raises an observation and never disallows, and a
   * request to confirm a finding under it comes back refused.
   */
  decideGroup(
    caseId: string, number: string, key: string, groupKey: string,
    decision: string, note = '',
  ): Promise<GroupDecisionResult> {
    return request(
      `/cases/${caseId}/investigation/readings/${number}/${key}`
      + `/groups/${encodeURIComponent(groupKey)}/decision`,
      { method: 'POST', body: JSON.stringify({ decision, note }) },
    )
  },

  /**
   * One answer for every description under a group.
   *
   * AGREE agrees each reading as it stands; ENGAGES, NOT_ENGAGED or UNCLEAR is
   * the auditor's own answer, written on each description the reading put
   * another way. The same two acts the per-description panel performs, once.
   */
  answerGroup(
    caseId: string, number: string, key: string, groupKey: string,
    answer: string, reason = '',
  ): Promise<GroupAnswered> {
    return request(
      `/cases/${caseId}/investigation/readings/${number}/${key}`
      + `/groups/${encodeURIComponent(groupKey)}/answer`,
      { method: 'POST', body: JSON.stringify({ answer, reason }) },
    )
  },

  /**
   * Every account under one group confirmed at the role its own reading names.
   *
   * The classification's only action, and it is not a decision in the sense
   * `decideGroup` means: nothing is found and nothing is disallowed. Twenty
   * accounts are settled in one call instead of twenty, which is the reason they
   * are grouped at all. The role is each account's, never the group's - a group
   * is several roles, and the VAT control accounts are six.
   */
  approveGroup(
    caseId: string, number: string, key: string, groupKey: string,
  ): Promise<GroupApproved> {
    return request(
      `/cases/${caseId}/investigation/readings/${number}/${key}`
      + `/groups/${encodeURIComponent(groupKey)}/approve`,
      { method: 'POST' },
    )
  },

  /**
   * The auditor taking one transaction out of a decision.
   *
   * The half a reading cannot carry: eighteen catering lines may share a
   * description word for word, and the seventeenth is the one with a contract
   * behind it. The reason is required, here as in the database.
   */
  overrideRow(
    caseId: string, number: string, key: string, rowId: string, reason: string,
  ): Promise<GroupsResult> {
    return request(
      `/cases/${caseId}/investigation/readings/${number}/${key}/rows/${rowId}/override`,
      { method: 'POST', body: JSON.stringify({ action: 'EXCLUDE', reason }) },
    )
  },

  /** The auditor's answer about one transaction, reviewing a group row by row.
   *
   *  A different act from taking the row out: excluding says this decision is
   *  not about that row, and deciding says what the row is. Three of the four
   *  verdicts also take it out of the finding, which the server derives - the
   *  screen never has to send both. */
  decideRow(
    caseId: string, number: string, key: string, rowId: string,
    verdict: string, reason = '',
  ): Promise<GroupsResult> {
    return request(
      `/cases/${caseId}/investigation/readings/${number}/${key}/rows/${rowId}/override`,
      { method: 'POST', body: JSON.stringify({ action: 'DECIDE', verdict, reason }) },
    )
  },

  /** Puts a row back where the reading placed it. */
  clearRowOverride(
    caseId: string, number: string, key: string, rowId: string,
  ): Promise<GroupsResult> {
    return request(
      `/cases/${caseId}/investigation/readings/${number}/${key}/rows/${rowId}/override`,
      { method: 'DELETE' },
    )
  },

  /**
   * Both registers grouped by what their descriptions say, side by side.
   *
   * Deliberately not a comparison. A consultancy buys laptops and sells
   * advice; a purchase description that does not appear in the sales profile
   * was never a finding and is not one here.
   */
  activityProfile(caseId: string): Promise<ActivityProfiles> {
    return request(`/cases/${caseId}/investigation/activity-profile`)
  },

  /** Groups whatever descriptions nobody has grouped. Cheap to call twice. */
  readActivityProfile(caseId: string, side: string): Promise<ActivityProfilesRead> {
    return request(`/cases/${caseId}/investigation/activity-profile/${side}/read`, {
      method: 'POST',
    })
  },

  /** Rule 22's second question: who paid, and whether the register knows them. */
  counterparties(caseId: string): Promise<CounterpartiesView> {
    return request(`/cases/${caseId}/investigation/counterparties`)
  },

  /** The auditor establishing a trading name as the taxpayer's own. */
  addTaxpayerName(caseId: string, name: string): Promise<TaxpayerNameResult> {
    return request(`/cases/${caseId}/investigation/taxpayer-names`, {
      method: 'POST',
      body: JSON.stringify({ name }),
    })
  },

  /**
   * Establishing an account as the taxpayer's on the auditor's own word.
   *
   * Recorded as their judgement rather than as the file's, because it is - and
   * a transfer excluded on this basis reads differently from one excluded
   * because the case holds that account's statement.
   */
  addBankAccount(
    caseId: string,
    reference: string,
    label = '',
  ): Promise<{ reference: string; added: boolean }> {
    return request(`/cases/${caseId}/investigation/bank-accounts`, {
      method: 'POST',
      body: JSON.stringify({ reference, label }),
    })
  },

  /**
   * The rulebook's view of a case: what fired, what passed, what cannot run.
   *
   * Scoped by phase so re-running validation on a new upload cannot withdraw a
   * reconciliation finding that simply was not re-tested.
   */
  exceptionLog(caseId: string, phase?: 1 | 2, rerun = true): Promise<ExceptionLogView> {
    const query = new URLSearchParams()
    if (phase) query.set('phase', String(phase))
    if (!rerun) query.set('rerun', 'false')
    const suffix = query.toString() ? `?${query}` : ''
    return request(`/cases/${caseId}/investigation/exceptions${suffix}`)
  },

  /**
   * Records one decision against a whole issue, and every transaction under it.
   *
   * Accepting seventy-eight rows one at a time is data entry, not review, and
   * the reason recorded would be the same seventy-eight times.
   */
  decideIssue(
    caseId: string,
    key: string,
    decision: { status: ExceptionStatus; owner?: string; note?: string },
  ): Promise<ConsolidatedIssue> {
    return request(`/cases/${caseId}/investigation/issues/${encodeURIComponent(key)}`, {
      method: 'PATCH',
      body: JSON.stringify(decision),
    })
  },

  /**
   * What one figure on the reconciliation screen is made of.
   *
   * A difference an auditor cannot open is a difference they cannot work.
   */
  breakdown(
    caseId: string,
    kind: string,
    figure: 'declared' | 'reconstructed' | 'explained' | 'unexplained',
    round: number | null,
  ): Promise<Breakdown> {
    return request(
      `/cases/${caseId}/investigation/reconciliation/${kind}/${figure}${roundQuery(round)}`,
    )
  },

  /** Records what the auditor decided about one exception. */
  decideException(
    caseId: string,
    exceptionId: string,
    decision: { status: ExceptionStatus; owner?: string; note?: string },
  ): Promise<SpecException> {
    return request(`/cases/${caseId}/investigation/exceptions/${exceptionId}`, {
      method: 'PATCH',
      body: JSON.stringify(decision),
    })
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

  /** Returns the request it created, so the caller can name it back. */
  createRequest(
    caseId: string,
    recommendationIds: string[],
    notes = '',
  ): Promise<TaxpayerRequest> {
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

  /**
   * Asks the taxpayer something about one issue. Nothing is sent: the ask joins
   * the case's pending request and waits there with the others until the
   * auditor says the review is finished.
   */
  askAboutFlag(
    caseId: string,
    flagId: string,
    ask: {
      askKind: AskKind
      question: string
      documentKind?: string | null
      rationale?: string
      /** The records concerned, as the file names them, so the item carries them. */
      references?: string[]
    },
  ): Promise<IssueAsk> {
    return request(`/cases/${caseId}/investigation/flags/${flagId}/ask`, {
      method: 'POST',
      body: JSON.stringify({
        ask_kind: ask.askKind,
        question: ask.question,
        document_kind: ask.documentKind ?? null,
        rationale: ask.rationale ?? '',
        references: ask.references ?? [],
      }),
    })
  },

  /**
   * An ask that belongs to no issue. For what the checks and the reading both
   * missed: it joins the same pending request and leaves in the same letter.
   */
  draftTheAsk(
    caseId: string,
    about: {
      askKind: AskKind
      subject: string
      remediation?: string
      count?: number
      /** The records concerned, as the file names them. A sample is enough. */
      references?: string[]
      documentKind?: string | null
      /**
       * The documents the check itself names as what would answer this, so the
       * draft asks for them by name instead of for "any supporting
       * documentation" while the rule behind it said "the general ledger".
       */
      settledBy?: string[]
      /**
       * True where the finding rested on a reading nobody has settled. It
       * changes what the draft asks for - from explaining a position to saying
       * what the transactions were for, which is the thing the file did not
       * establish.
       */
      unsettled?: boolean
      /**
       * The article this is asked under, where the screen holds one recorded
       * for exactly what is being asked about. Cited in the request; a rule
       * never is.
       */
      article?: string
      /**
       * The check this is about, so the server can cite the article recorded
       * for it where the screen holds none. Never written into the request.
       */
      checkCode?: string
    },
  ): Promise<AskDraft> {
    return request(`/cases/${caseId}/investigation/ask/draft`, {
      method: 'POST',
      body: JSON.stringify({
        ask_kind: about.askKind,
        subject: about.subject,
        remediation: about.remediation ?? '',
        count: about.count ?? 0,
        references: about.references ?? [],
        document_kind: about.documentKind ?? null,
        // Sent at last. The draft was built to name the documents the check
        // declares would answer it, and never received them - so every
        // request asked for "any supporting documentation" while the screen
        // beside it named the invoice.
        settled_by: about.settledBy ?? [],
        unsettled: about.unsettled ?? false,
        article: about.article ?? '',
        check_code: about.checkCode ?? '',
      }),
    })
  },

  askOnTheCase(
    caseId: string,
    ask: {
      askKind: AskKind
      question: string
      documentKind?: string | null
      rationale?: string
      references?: string[]
    },
  ): Promise<IssueAsk> {
    return request(`/cases/${caseId}/investigation/ask`, {
      method: 'POST',
      body: JSON.stringify({
        ask_kind: ask.askKind,
        question: ask.question,
        document_kind: ask.documentKind ?? null,
        rationale: ask.rationale ?? '',
        references: ask.references ?? [],
      }),
    })
  },

  /** How far the auditor has got through the issues, and what is waiting. */
  reviewStatus(caseId: string): Promise<ReviewStatus> {
    return request(`/cases/${caseId}/investigation/review-status`)
  },

  /**
   * Finishes the review and drafts one letter from every ask accumulated.
   *
   * Refuses while any issue has no decision, and the error names what is left.
   * `evenThoughUndecided` is the auditor having read that list and chosen to
   * draft anyway - the count of what was outstanding is recorded either way,
   * so the choice is visible afterwards rather than erased by it.
   */
  completeReview(
    caseId: string,
    payload: { dueAt?: string | null; auditorNote?: string; evenThoughUndecided?: boolean } = {},
  ): Promise<ReviewCompleted> {
    return request(`/cases/${caseId}/investigation/review-complete`, {
      method: 'POST',
      body: JSON.stringify({
        due_at: payload.dueAt ?? null,
        auditor_note: payload.auditorNote ?? '',
        even_though_undecided: payload.evenThoughUndecided ?? false,
      }),
    })
  },

  /* --------------------------------------- recommendations the auditor edits */
  addRecommendation(caseId: string, payload: Record<string, unknown>): Promise<unknown> {
    return request(`/cases/${caseId}/investigation/recommendations`, {
      method: 'POST',
      body: JSON.stringify(payload),
    })
  },

  removeRecommendation(caseId: string, recommendationId: string): Promise<void> {
    return request(`/cases/${caseId}/investigation/recommendations/${recommendationId}`, {
      method: 'DELETE',
    })
  },

  /* ------------------------------------------------------------ completeness */
  completeness(caseId: string): Promise<CompletenessView> {
    return request(`/cases/${caseId}/investigation/completeness`)
  },

  /** Every request letter, with a model's reading proposed if it has none yet.
   *  Opening this is what triggers the read - see the gate this stands for. */
  askedForReview(caseId: string): Promise<AskReading[]> {
    return request(`/cases/${caseId}/investigation/completeness/asked-for`)
  },
  rereadAskedFor(caseId: string, correspondenceId: string): Promise<AskReading> {
    return request(
      `/cases/${caseId}/investigation/completeness/asked-for/${correspondenceId}/reread`,
      { method: 'POST', body: JSON.stringify({}) },
    )
  },
  confirmAskedFor(
    caseId: string,
    correspondenceId: string,
    body: { items: { what: string; quote?: string; document_kind?: string | null }[]; confirmed_by: string },
  ): Promise<AskReading> {
    return request(
      `/cases/${caseId}/investigation/completeness/asked-for/${correspondenceId}/confirm`,
      { method: 'POST', body: JSON.stringify(body) },
    )
  },

  /* ------------------------------------------------- the taxpayer's reply */

  /** Files what the taxpayer wrote back, and reads it against the open asks
   *  in the same trip. The reading is a proposal until it is confirmed. */
  recordReply(
    caseId: string,
    body: { subject?: string; body: string; sender?: string; received_at?: string | null },
  ): Promise<ReplyReading> {
    return request(`/cases/${caseId}/investigation/completeness/replies`, {
      method: 'POST',
      body: JSON.stringify(body),
    })
  },

  /** Every recorded reply with its reading. Opening this is what triggers a
   *  read for one that has none - the same gate the outbound readings stand
   *  behind, in the other direction. */
  replyReview(caseId: string): Promise<ReplyReading[]> {
    return request(`/cases/${caseId}/investigation/completeness/replies`)
  },
  rereadReply(caseId: string, correspondenceId: string): Promise<ReplyReading> {
    return request(
      `/cases/${caseId}/investigation/completeness/replies/${correspondenceId}/reread`,
      { method: 'POST', body: JSON.stringify({}) },
    )
  },
  confirmReply(
    caseId: string,
    correspondenceId: string,
    body: {
      items: { ask: string; stance: string; quote: string }[]
      notes: { note: string; quote: string }[]
      confirmed_by: string
    },
  ): Promise<ReplyReading> {
    return request(
      `/cases/${caseId}/investigation/completeness/replies/${correspondenceId}/confirm`,
      { method: 'POST', body: JSON.stringify(body) },
    )
  },
  deleteReply(caseId: string, correspondenceId: string): Promise<void> {
    return request(`/cases/${caseId}/investigation/completeness/replies/${correspondenceId}`, {
      method: 'DELETE',
    })
  },

  /** Drafts a chase letter for exactly what the comparison found outstanding.
   *  Refused with a reason where nothing is - a chase for nothing is the one
   *  letter this must never produce. */
  draftFollowUp(
    caseId: string,
    payload: { due_at?: string | null; auditor_note?: string } = {},
  ): Promise<Correspondence> {
    return request(`/cases/${caseId}/investigation/completeness/follow-up`, {
      method: 'POST',
      body: JSON.stringify(payload),
    })
  },

  /* ------------------------------------------------ taxpayer correspondence */
  correspondence(caseId: string): Promise<CorrespondenceView> {
    return request(`/cases/${caseId}/investigation/correspondence`)
  },

  draftRequestLetter(
    caseId: string,
    payload: { request_id: string; due_at?: string | null; auditor_note?: string },
  ): Promise<Correspondence> {
    return request(`/cases/${caseId}/investigation/correspondence/request`, {
      method: 'POST',
      body: JSON.stringify(payload),
    })
  },

  draftFindingsLetter(
    caseId: string,
    payload: { due_at?: string | null; auditor_note?: string; finding_ids?: string[] },
  ): Promise<Correspondence> {
    return request(`/cases/${caseId}/investigation/correspondence/findings`, {
      method: 'POST',
      body: JSON.stringify(payload),
    })
  },

  /**
   * Records an email the auditor has already sent, with whatever went out with
   * it. Multipart rather than JSON because the attachments are the point: the
   * blank schedule the taxpayer is being asked to fill in belongs with the
   * email that asked for it.
   */
  async recordSentCorrespondence(
    caseId: string,
    payload: {
      subject: string
      body: string
      recipient?: string
      sentAt?: string | null
      kind?: string
      /** The composed draft this was written from. That draft becomes the
       *  record, rather than being left behind beside a copy of itself. */
      draftId?: string | null
    },
    files: File[],
  ): Promise<{ correspondence: Correspondence; rejected: { filename: string; reason: string }[] }> {
    const form = new FormData()
    form.append('subject', payload.subject)
    form.append('body', payload.body)
    if (payload.recipient) form.append('recipient', payload.recipient)
    if (payload.sentAt) form.append('sent_at', payload.sentAt)
    if (payload.kind) form.append('kind', payload.kind)
    if (payload.draftId) form.append('draft_id', payload.draftId)
    for (const file of files) form.append('files', file)
    return request(`/cases/${caseId}/investigation/correspondence/sent`, {
      method: 'POST',
      body: form,
    })
  },

  /**
   * The email being written, in Arabic, for the box to show under it. Nothing
   * is stored or sent; a translation whose figures do not match the email's
   * comes back refused, with the figures named.
   */
  translateToArabic(caseId: string, text: string): Promise<EmailTranslation> {
    return request(`/cases/${caseId}/investigation/correspondence/translation`, {
      method: 'POST',
      body: JSON.stringify({ text }),
    })
  },

  addCorrespondenceAttachments(
    caseId: string,
    correspondenceId: string,
    files: File[],
  ): Promise<{ correspondence: Correspondence; rejected: { filename: string; reason: string }[] }> {
    const form = new FormData()
    for (const file of files) form.append('files', file)
    return request(`/cases/${caseId}/investigation/correspondence/${correspondenceId}/attachments`, {
      method: 'POST',
      body: form,
    })
  },

  removeCorrespondenceAttachment(
    caseId: string,
    correspondenceId: string,
    documentId: string,
  ): Promise<Correspondence> {
    return request(
      `/cases/${caseId}/investigation/correspondence/${correspondenceId}/attachments/${documentId}`,
      { method: 'DELETE' },
    )
  },

  deleteCorrespondence(caseId: string, correspondenceId: string): Promise<void> {
    return request(`/cases/${caseId}/investigation/correspondence/${correspondenceId}`, {
      method: 'DELETE',
    })
  },

  updateCorrespondence(
    caseId: string,
    correspondenceId: string,
    payload: Record<string, unknown>,
  ): Promise<Correspondence> {
    return request(`/cases/${caseId}/investigation/correspondence/${correspondenceId}`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    })
  },

  /* ---------------------------------------------------- investigation outcome */
  outcome(caseId: string): Promise<OutcomeView> {
    return request(`/cases/${caseId}/investigation/outcome`)
  },

  finalize(
    caseId: string,
    payload: { finalized_by?: string; acknowledge_warnings?: boolean; note?: string },
  ): Promise<{
    finalized: boolean
    /** Returned camelCase like every other response - the client camelizes. */
    requiresConfirmation?: boolean
    warnings?: { code: string; message: string; count: number }[]
    version?: number
  }> {
    return request(`/cases/${caseId}/investigation/outcome/finalize`, {
      method: 'POST',
      body: JSON.stringify(payload),
    })
  },

  reopen(caseId: string, payload: { reason: string; reopened_by?: string }): Promise<unknown> {
    return request(`/cases/${caseId}/investigation/outcome/reopen`, {
      method: 'POST',
      body: JSON.stringify(payload),
    })
  },

  findings(caseId: string): Promise<Finding[]> {
    return request(`/cases/${caseId}/investigation/findings`)
  },

  /** Records a finding the auditor found themselves, against no flag. */
  addFinding(caseId: string, draft: FindingDraft): Promise<Finding> {
    return request(`/cases/${caseId}/investigation/findings`, {
      method: 'POST',
      body: JSON.stringify({
        title: draft.title,
        statement: draft.statement,
        status: draft.status,
        category: draft.category,
        rationale: draft.rationale,
        amount: draft.amount,
        vat_impact: draft.vatImpact,
        period_from: draft.periodFrom,
        period_to: draft.periodTo,
        related_reference: draft.relatedReference,
        related_document_id: draft.relatedDocumentId,
        regulatory_reference: draft.regulatoryReference,
        regulation_version_id: draft.regulationVersionId,
        regulation_article: draft.regulationArticle,
        supporting_evidence: draft.supportingEvidence,
        attachment_document_ids: draft.attachmentDocumentIds,
        auditor_comment: draft.auditorComment,
        check_code: draft.checkCode ?? '',
      }),
    })
  },

  updateFinding(
    caseId: string,
    findingId: string,
    payload: Record<string, unknown>,
  ): Promise<Finding> {
    return request(`/cases/${caseId}/investigation/findings/${findingId}`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    })
  },

  async deleteFinding(caseId: string, findingId: string): Promise<void> {
    await request(`/cases/${caseId}/investigation/findings/${findingId}`, { method: 'DELETE' })
  },

  /* -------------------------------------------- the notice for publication */
  /** What a notice about this taxpayer could rest on, and whether one may be composed. */
  publicNoticeProspect(caseId: string): Promise<PublicNoticeProspect> {
    return request(`/cases/${caseId}/investigation/correspondence/public-notice`)
  },

  /**
   * Composes the notice and files it as a draft on the correspondence.
   *
   * The allegation is the auditor's and is required. The platform assembles the
   * record - what was asked, what went out, what is outstanding, that a
   * decision was recorded - and writes no part of the sentence saying what the
   * taxpayer is said to have failed to do.
   */
  draftPublicNotice(caseId: string, allegation: string): Promise<Correspondence> {
    return request(`/cases/${caseId}/investigation/correspondence/public-notice`, {
      method: 'POST',
      body: JSON.stringify({ allegation }),
    })
  },

  /* --------------------------------------------------------- audit report */
  reportTemplates(caseId: string): Promise<ReportTemplate[]> {
    return request(`/cases/${caseId}/investigation/report/templates`)
  },

  report(caseId: string): Promise<AuditReport | null> {
    return request(`/cases/${caseId}/investigation/report`)
  },

  /**
   * Generates a report version, carrying the penalty the auditor set.
   *
   * The penalty is required at the call rather than defaulted here. The server
   * defaults an absent position to "to be determined" and accepts it, so a
   * caller that omitted it would file a position nobody chose - and the event
   * log could not afterwards tell that apart from one somebody did choose.
   *
   * The amount is a string all the way down. The column is Numeric(18,2) and
   * pydantic parses a Decimal from a string exactly; a JS number would round
   * the largest figures anybody enters, on a document that gets signed.
   */
  draftReport(
    caseId: string,
    penalty: { position: PenaltyPosition; amount: string | null; reason: string },
    templateKey?: string,
  ): Promise<AuditReport> {
    return request(`/cases/${caseId}/investigation/report`, {
      method: 'POST',
      body: JSON.stringify({
        template_key: templateKey ?? null,
        penalty_position: penalty.position,
        penalty_amount: penalty.amount,
        penalty_reason: penalty.reason,
      }),
    })
  },

  /**
   * Every non-response decision recorded on the case.
   *
   * Read by the penalty screen, which shows them rather than acting on them:
   * the report already prints these positions in its own section, so an
   * auditor setting a position that contradicts one should find that out on
   * the screen where they set it rather than from a reviewer.
   */
  determinations(caseId: string): Promise<Determination[]> {
    return request(`/cases/${caseId}/investigation/determinations`)
  },

  /**
   * Fetches the report as a Word document and hands it to the browser.
   *
   * Requested rather than linked, so a failure surfaces as a message instead
   * of navigating the auditor away to an error page.
   */
  async downloadReport(caseId: string): Promise<void> {
    const response = await fetch(`${BASE_URL}/cases/${caseId}/investigation/report/export`)
    if (!response.ok) {
      const body = await response.json().catch(() => null)
      const detail = typeof body?.detail === 'string' ? body.detail : 'Could not export the report.'
      throw new ApiError(detail, response.status)
    }
    const disposition = response.headers.get('Content-Disposition') ?? ''
    const match = /filename="([^"]+)"/.exec(disposition)
    const url = URL.createObjectURL(await response.blob())
    const link = document.createElement('a')
    link.href = url
    link.download = match?.[1] ?? 'audit-report.docx'
    document.body.append(link)
    link.click()
    link.remove()
    URL.revokeObjectURL(url)
  },

  updateReport(caseId: string, payload: Record<string, unknown>): Promise<AuditReport> {
    return request(`/cases/${caseId}/investigation/report`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    })
  },
}
