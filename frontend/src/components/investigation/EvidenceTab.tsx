import { useRef, useState } from 'react'
import { investigationApi } from '../../investigation/api'
import { PRIORITY_STYLES, count, humanise, sar } from '../../investigation/display'
import type {
  EvidenceView, Recommendation, RecommendationEdit, RequestItem, RequestProgress,
  ResponseState, Submission, UnsolicitedDocument,
} from '../../investigation/types'
import { ChevronIcon, SparkIcon, UploadIcon } from '../Icons'
import { StateNotice } from '../StateNotice'
import { Chip, EmptyState, Figure, Notice, Panel } from './primitives'
import { CorrespondenceEditor } from './CorrespondenceEditor'
import { formatDateTime } from '../../lib/format'

const REQUEST_FLOW = ['DRAFT', 'APPROVED', 'SENT', 'PARTIALLY_RECEIVED', 'RECEIVED', 'CLOSED'] as const

export function EvidenceTab({
  caseId, view, onRefresh,
}: { caseId: string; view: EvidenceView; onRefresh: () => void }) {
  const [busy, setBusy] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)

  async function act(action: () => Promise<unknown>, key: string) {
    setBusy(key); setError(null)
    try { await action(); onRefresh() }
    catch (cause) { setError(cause instanceof Error ? cause.message : 'The action failed.') }
    finally { setBusy(null) }
  }

  const approved = view.recommendations.filter((r) => r.status === 'APPROVED' || r.status === 'EDITED')
  // What the plan did to the raw candidates, said where the auditor decides.
  // A short list is the point; a short list nobody can account for is not.
  const withheld = view.recommendations.filter((r) => r.status === 'REJECTED' && Boolean(r.evidenceHeld))
  const merged = view.recommendations.reduce((total, r) => total + Math.max(r.issues.length - 1, 0), 0)

  if (view.recommendations.length === 0 && view.requests.length === 0) {
    return (
      <EmptyState
        title="No evidence recommendations yet"
        message="Run the investigation to generate targeted recommendations. Nothing here is a static checklist — every item answers an audit question raised by a flag."
      />
    )
  }

  return (
    <div className="space-y-5">
      {error ? <StateNotice tone="error" title="Evidence problem" message={error} /> : null}

      <section>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-sm font-semibold text-slate-900">Recommended by Investigation</h2>
            <p className="mt-0.5 text-xs text-slate-500">
              The system recommends; the auditor decides. {approved.length} approved.
            </p>
            {merged > 0 || withheld.length > 0 ? (
              <p className="mt-1 text-xs text-slate-500">
                {merged > 0
                  ? `${merged} overlapping ask(s) were consolidated — two issues wanting the same document are one thing to ask for. `
                  : ''}
                {withheld.length > 0
                  ? `${withheld.length} were not requested because the case already holds them.`
                  : ''}
              </p>
            ) : null}
          </div>
          <button
            type="button"
            className="btn-primary"
            disabled={approved.length === 0 || busy !== null}
            onClick={() => act(() => investigationApi.createRequest(caseId, approved.map((r) => r.id)), 'create')}
          >
            <SparkIcon />
            Create Taxpayer Request ({approved.length})
          </button>
        </div>

        <ul className="mt-3 space-y-3">
          {view.recommendations.map((recommendation) => (
            <RecommendationCard
              key={recommendation.id}
              recommendation={recommendation}
              busy={busy === recommendation.id}
              onSetStatus={(status) =>
                act(() => investigationApi.updateRecommendation(caseId, recommendation.id, { status }),
                    recommendation.id)
              }
              onRequestFull={() =>
                act(() => investigationApi.updateRecommendation(caseId, recommendation.id, {
                  sample_count: recommendation.populationCount, auditor_comment: 'Full population requested.',
                }), recommendation.id)
              }
              onEdit={(payload) =>
                act(() => investigationApi.updateRecommendation(caseId, recommendation.id, payload),
                    recommendation.id)
              }
              onRemove={() =>
                act(() => investigationApi.removeRecommendation(caseId, recommendation.id),
                    recommendation.id)
              }
            />
          ))}
        </ul>
      </section>

      {view.requests.length > 0 ? (
        <section>
          <h2 className="text-sm font-semibold text-slate-900">Taxpayer Requests</h2>
          <div className="mt-3 space-y-3">
            {view.requests.map((request) => (
              <Panel
                key={request.id}
                title={request.requestNumber}
                subtitle={`${request.items.length} item(s) · created ${formatDateTime(request.createdAt)}${
                  request.sentAt ? ` · sent ${formatDateTime(request.sentAt)}` : ''
                }${request.dueAt ? ` · due ${request.dueAt}` : ''}`}
                action={
                  <div className="flex items-center gap-2">
                    {request.overdue ? (
                      <Chip label="Overdue" tone="bg-rose-50 text-rose-700 ring-rose-200" />
                    ) : null}
                    {request.status === 'DRAFT' ? (
                      <button type="button" className="btn-secondary py-1 text-xs"
                              onClick={() => act(() => investigationApi.updateRequest(caseId, request.id, 'SENT'), request.id)}>
                        Mark as sent
                      </button>
                    ) : null}
                  </div>
                }
              >
                <div className="px-5 py-3">
                  <ol className="flex flex-wrap items-center gap-1 text-[10px]">
                    {REQUEST_FLOW.map((step) => (
                      <li key={step}
                          className={`rounded px-1.5 py-0.5 ${
                            step === request.status
                              ? 'bg-brand-600 font-semibold text-white'
                              : 'bg-slate-100 text-slate-500'
                          }`}>
                        {humanise(step)}
                      </li>
                    ))}
                  </ol>
                  <ProgressLine progress={request.progress} />
                  <ul className="mt-3 space-y-2">
                    {request.items.map((item) => (
                      <RequestItemRow
                        key={item.id}
                        caseId={caseId}
                        item={item}
                        busy={busy === item.id}
                        onRefresh={onRefresh}
                        onAct={act}
                      />
                    ))}
                  </ul>

                  {/* The letter for this request, kept beside the ask it came from. */}
                  <div className="mt-4">
                    <CorrespondenceEditor
                      caseId={caseId}
                      mode="request"
                      requestId={request.id}
                      requestNumber={request.requestNumber}
                      title="Taxpayer correspondence"
                      subtitle="Drafted from the approved items above. Editable, and never sent by the platform."
                      onChanged={onRefresh}
                    />
                  </div>
                </div>
              </Panel>
            ))}
          </div>
        </section>
      ) : null}

      <UnsolicitedPanel documents={view.unsolicited ?? []} />

      <Notice>
        Requests are managed here rather than emailed. What matters at this stage is a record of what was
        asked for and what came back.
      </Notice>
    </div>
  )
}

function RecommendationCard({
  recommendation, busy, onSetStatus, onRequestFull, onEdit, onRemove,
}: {
  recommendation: Recommendation
  busy: boolean
  onSetStatus: (status: string) => void
  onRequestFull: () => void
  onEdit: (payload: Record<string, unknown>) => void
  onRemove: () => void
}) {
  const [showSample, setShowSample] = useState(false)
  const [editing, setEditing] = useState(false)
  const [proves, setProves] = useState(recommendation.proves)
  const [scope, setScope] = useState(recommendation.scopeNote ?? '')
  const [sampleCount, setSampleCount] = useState(String(recommendation.sampleCount))
  const decided = recommendation.status !== 'PROPOSED'
  // Not asked for because the case already holds it — a decision by the plan,
  // not a judgement by the auditor, and the two must not read the same.
  const withheld = recommendation.status === 'REJECTED' && Boolean(recommendation.evidenceHeld)
  const counterparties = recommendation.scope.counterparties ?? []

  return (
    <li className={`rounded-xl border bg-white px-5 py-4 ${
      withheld ? 'border-dashed border-slate-300' :
      recommendation.status === 'REJECTED' ? 'border-slate-200 opacity-60' :
      decided ? 'border-brand-300' : 'border-slate-200'
    }`}>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-sm font-semibold text-slate-900">{recommendation.kindLabel}</span>
            <Chip label={humanise(recommendation.priority)} tone={PRIORITY_STYLES[recommendation.priority]} />
            {withheld ? (
              <Chip label="Not requested" tone="bg-slate-100 text-slate-600 ring-slate-300" />
            ) : decided ? (
              <Chip label={humanise(recommendation.status)} tone="bg-brand-50 text-brand-700 ring-brand-200" />
            ) : null}
            {recommendation.issues.length > 1 ? (
              <Chip
                label={`Serves ${recommendation.issues.length} issues`}
                tone="bg-amber-50 text-amber-800 ring-amber-200"
                title="Separate candidates for the same document were consolidated into one ask."
              />
            ) : null}
          </div>
          <IssueTrace recommendation={recommendation} />
          <p className="mt-1.5 text-sm text-slate-700">
            <span className="text-slate-500">Should prove:</span> {recommendation.proves}
          </p>
          {/* On a consolidated request this sentence is a list of the same issue
              titles the trace above already carries, with their coverage. The
              letter has no trace and still needs the sentence; this screen does
              not need it twice. */}
          {recommendation.expectedResolution && recommendation.issues.length <= 1 ? (
            <p className="mt-1 text-sm text-slate-700">
              <span className="text-slate-500">If sufficient:</span> {recommendation.expectedResolution}
            </p>
          ) : null}
          {recommendation.scopeNote ? (
            <p className="mt-1 text-sm text-slate-700">
              <span className="text-slate-500">Scope set by the auditor:</span> {recommendation.scopeNote}
            </p>
          ) : null}
          {counterparties.length > 0 ? (
            <p className="mt-1 text-xs text-slate-500">
              Counterparties: <span className="text-slate-700">{counterparties.slice(0, 5).join(', ')}</span>
              {counterparties.length > 5 ? ` +${counterparties.length - 5} more` : ''}
            </p>
          ) : null}
        </div>
        <dl className="shrink-0 space-y-1 text-right text-xs">
          <div>
            <dt className="text-slate-500">Population</dt>
            <dd className="text-slate-800">
              {count(recommendation.populationCount)} · <Figure value={sar(recommendation.populationValue)} className="text-xs" />
            </dd>
          </div>
          <div>
            <dt className="text-slate-500">Suggested scope</dt>
            <dd className="text-slate-800">
              {count(recommendation.sampleCount)} · <Figure value={sar(recommendation.sampleValue)} className="text-xs" />
            </dd>
          </div>
        </dl>
      </div>

      {withheld ? (
        <div className="mt-3 rounded-lg border border-slate-200 bg-slate-50 px-4 py-2.5">
          <p className="text-xs font-medium text-slate-700">{recommendation.evidenceHeld}</p>
          <p className="mt-1 text-xs text-slate-500">{recommendation.rationale}</p>
        </div>
      ) : null}

      {recommendation.samples.length > 0 ? (
        <div className="mt-3">
          <button type="button" onClick={() => setShowSample((value) => !value)}
                  className="flex items-center gap-1.5 text-xs text-brand-700 hover:underline">
            <ChevronIcon className={`h-3.5 w-3.5 transition ${showSample ? '' : '-rotate-90'}`} />
            Why these {recommendation.sampleCount}? ({recommendation.samplingMethod.toLowerCase().replace('_', ' ')})
          </button>
          {showSample ? (
            <div className="mt-2 overflow-x-auto rounded-lg border border-slate-200">
              <table className="w-full min-w-[420px] text-left text-xs">
                <thead className="bg-slate-50 text-[10px] tracking-wide text-slate-500 uppercase">
                  <tr>
                    <th className="px-3 py-1.5 font-medium">#</th>
                    <th className="px-3 py-1.5 font-medium">Reference</th>
                    <th className="px-3 py-1.5 text-right font-medium">Amount</th>
                    <th className="px-3 py-1.5 font-medium">Selected because</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {recommendation.samples.map((sample) => (
                    <tr key={sample.reference + sample.rank}>
                      <td className="px-3 py-1 text-slate-400">{sample.rank}</td>
                      <td className="px-3 py-1 font-mono text-[11px] text-slate-700">{sample.reference}</td>
                      <td className="px-3 py-1 text-right font-mono tabular-nums text-slate-700">{sar(sample.amount)}</td>
                      <td className="px-3 py-1 text-slate-500">{sample.selectionReason}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : null}
        </div>
      ) : null}

      <div className="mt-3 flex flex-wrap gap-2">
        <button type="button" className="btn-primary py-1 text-xs" disabled={busy}
                onClick={() => onSetStatus('APPROVED')}>
          {withheld ? 'Ask for it anyway' : 'Approve'}
        </button>
        <button type="button" className="btn-secondary py-1 text-xs" disabled={busy}
                onClick={onRequestFull}>Request full population</button>
        <button type="button" className="btn-secondary py-1 text-xs" disabled={busy}
                onClick={() => setEditing(!editing)}>{editing ? 'Cancel edit' : 'Edit'}</button>
        <button type="button" className="btn-secondary py-1 text-xs" disabled={busy}
                onClick={() => onSetStatus('REJECTED')}>Reject</button>
        {recommendation.origin === 'AUDITOR' ? (
          <button type="button" className="btn-secondary py-1 text-xs" disabled={busy}
                  onClick={onRemove}>Remove</button>
        ) : null}
      </div>

      {/* Anything the system proposed, the auditor may rewrite before asking. */}
      {editing ? (
        <div className="mt-3 space-y-2 rounded-lg bg-slate-50 px-4 py-3">
          <label className="block">
            <span className="text-[11px] font-medium text-slate-600">What is being asked for</span>
            <textarea value={proves} rows={2} onChange={(event) => setProves(event.target.value)}
                      className="field-input mt-1 resize-y text-sm" />
          </label>
          <div className="grid gap-2 sm:grid-cols-2">
            <label className="block">
              <span className="text-[11px] font-medium text-slate-600">
                Sample size (population {recommendation.populationCount})
              </span>
              <input type="number" min={0} max={recommendation.populationCount} value={sampleCount}
                     onChange={(event) => setSampleCount(event.target.value)}
                     className="field-input mt-1 text-sm" />
            </label>
            <label className="block">
              <span className="text-[11px] font-medium text-slate-600">Scope note (optional)</span>
              <input value={scope} onChange={(event) => setScope(event.target.value)}
                     placeholder="Narrow or widen what is being asked for."
                     className="field-input mt-1 text-sm" />
            </label>
          </div>
          <button
            type="button"
            className="btn-primary py-1 text-xs"
            disabled={busy}
            onClick={() => {
              onEdit({
                proves,
                scope_note: scope,
                sample_count: Number(sampleCount) || 0,
              })
              setEditing(false)
            }}
          >
            Save changes
          </button>
        </div>
      ) : null}

      <EditTrail edits={recommendation.edits} />
    </li>
  )
}

/**
 * Every issue this one request would settle.
 *
 * Consolidation is what keeps the letter short, and losing the trace back to
 * the issues is exactly what a naive merge costs: an auditor deciding whether
 * an ask is worth making needs to know it answers four questions, not one.
 */
function IssueTrace({ recommendation }: { recommendation: Recommendation }) {
  const { issues } = recommendation

  if (issues.length <= 1) {
    return (
      <p className="mt-1 text-xs text-slate-500">
        Raised by: <span className="text-slate-700">{issues[0]?.flagTitle || recommendation.flagTitle}</span>
      </p>
    )
  }

  return (
    <div className="mt-1.5">
      <p className="text-xs text-slate-500">Answering this would settle:</p>
      <ul className="mt-1 space-y-0.5">
        {issues.map((issue, index) => (
          <li key={`${issue.flagCode}-${index}`} className="flex items-baseline gap-2 text-xs">
            <span className="font-mono text-[10px] text-slate-400">{issue.flagCode}</span>
            <span className="text-slate-700">{issue.flagTitle}</span>
            <span className="text-slate-400">{count(issue.covers)} transaction(s)</span>
          </li>
        ))}
      </ul>
    </div>
  )
}

/**
 * What the auditor changed, and what it replaced.
 *
 * The sent letter records what was asked for. It cannot answer who narrowed the
 * ask and from what, which is the question six months later.
 */
function EditTrail({ edits }: { edits: RecommendationEdit[] }) {
  if (edits.length === 0) return null

  return (
    <div className="mt-3 border-t border-slate-100 pt-2">
      <p className="text-[11px] font-medium text-slate-500">Changed after it was proposed</p>
      <ul className="mt-1 space-y-1">
        {edits.map((edit, index) => (
          <li key={`${edit.at}-${index}`} className="text-[11px] text-slate-500">
            <span className="text-slate-700">{edit.by}</span> · {formatDateTime(edit.at)}
            <ul className="mt-0.5 ml-3 space-y-0.5">
              {edit.changes.map((change) => (
                <li key={change.field}>
                  {humanise(change.field)}:{' '}
                  <span className="text-slate-400 line-through">{change.before || 'blank'}</span>{' '}
                  <span className="text-slate-700">{change.after || 'blank'}</span>
                </li>
              ))}
            </ul>
          </li>
        ))}
      </ul>
    </div>
  )
}


/** What was asked for against what has come back. Withdrawn counts apart. */
function ProgressLine({ progress }: { progress: RequestProgress }) {
  const parts = [
    `${progress.received} of ${progress.asked - progress.withdrawn} received`,
    progress.sufficient ? `${progress.sufficient} sufficient` : null,
    progress.insufficient ? `${progress.insufficient} insufficient` : null,
    progress.awaitingReview ? `${progress.awaitingReview} awaiting review` : null,
    progress.withdrawn ? `${progress.withdrawn} withdrawn` : null,
  ].filter(Boolean)

  return (
    <p className="mt-2 text-xs text-slate-600">
      {parts.join(' · ')}
      {progress.outstanding > 0 ? (
        <span className="text-amber-800"> · {progress.outstanding} still outstanding</span>
      ) : (
        <span className="text-brand-700"> · nothing outstanding</span>
      )}
    </p>
  )
}

/** What arrived, and how far it goes. Distinct from the item's own status:
 *  a partial response is a real answer that does not finish the job. */
const RESPONSE_TONE: Record<ResponseState, string> = {
  NOT_RECEIVED: 'bg-slate-100 text-slate-500 ring-slate-200',
  RECEIVED: 'bg-brand-50 text-brand-700 ring-brand-200',
  PARTIAL: 'bg-amber-50 text-amber-800 ring-amber-200',
  UNCLEAR: 'bg-rose-50 text-rose-700 ring-rose-200',
}

const ITEM_TONE: Record<string, string> = {
  RECEIVED: 'bg-brand-50 text-brand-700 ring-brand-200',
  INSUFFICIENT: 'bg-rose-50 text-rose-700 ring-rose-200',
  WITHDRAWN: 'bg-slate-100 text-slate-500 ring-slate-200',
  OUTSTANDING: 'bg-amber-50 text-amber-800 ring-amber-200',
}

function RequestItemRow({
  caseId,
  item,
  busy,
  onRefresh,
  onAct,
}: {
  caseId: string
  item: RequestItem
  busy: boolean
  onRefresh: () => void
  onAct: (action: () => Promise<unknown>, key: string) => void
}) {
  const inputRef = useRef<HTMLInputElement>(null)
  const withdrawn = item.status === 'WITHDRAWN'

  return (
    <li className={`rounded-lg border px-3 py-2 ${withdrawn ? 'border-slate-200 bg-slate-50' : 'border-slate-200'}`}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className={`text-sm ${withdrawn ? 'text-slate-500 line-through' : 'text-slate-800'}`}>
          {item.kindLabel}
        </span>
        <div className="flex items-center gap-1.5">
          {item.responseState && item.responseState !== 'NOT_RECEIVED' ? (
            <Chip
              label={humanise(item.responseState)}
              tone={RESPONSE_TONE[item.responseState] ?? ITEM_TONE.OUTSTANDING}
              title={item.matchReason}
            />
          ) : null}
          <Chip label={humanise(item.status)} tone={ITEM_TONE[item.status] ?? ITEM_TONE.OUTSTANDING} />
        </div>
      </div>
      <p className="mt-0.5 text-xs text-slate-500">{item.description}</p>
      {item.transactionRefs.length > 0 ? (
        <p className="mt-1 font-mono text-[10px] text-slate-400">
          {item.transactionRefs.slice(0, 6).join(', ')}
          {item.transactionRefs.length > 6 ? ` +${item.transactionRefs.length - 6} more` : ''}
        </p>
      ) : null}

      <ResponseLine item={item} />

      {item.submissions.length > 0 ? (
        <ul className="mt-2 space-y-1.5">
          {item.submissions.map((submission) => (
            <SubmissionRow
              key={submission.id}
              caseId={caseId}
              submission={submission}
              busy={busy}
              onAct={onAct}
            />
          ))}
        </ul>
      ) : null}

      {!withdrawn ? (
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <button
            type="button"
            className="btn-secondary py-1 text-xs"
            disabled={busy}
            onClick={() => inputRef.current?.click()}
          >
            <UploadIcon className="h-3.5 w-3.5" />
            {item.submissions.length ? 'Attach another' : 'Attach what answers this'}
          </button>
          <button
            type="button"
            className="text-xs text-slate-500 transition hover:text-slate-800"
            disabled={busy}
            onClick={() =>
              onAct(
                () => investigationApi.updateRequestItem(caseId, item.id, { status: 'WITHDRAWN' }),
                item.id,
              )
            }
          >
            No longer needed
          </button>
          <input
            ref={inputRef}
            type="file"
            accept=".xlsx,.xlsm,.xls"
            multiple
            className="hidden"
            onChange={(event) => {
              const files = event.target.files
              event.target.value = ''
              if (!files || files.length === 0) return
              onAct(
                async () => {
                  await investigationApi.uploadDocuments(
                    caseId, item.documentKind, Array.from(files), item.id,
                  )
                  onRefresh()
                },
                item.id,
              )
            }}
          />
        </div>
      ) : (
        <button
          type="button"
          className="mt-2 text-xs text-slate-500 transition hover:text-slate-800"
          disabled={busy}
          onClick={() =>
            onAct(
              () => investigationApi.updateRequestItem(caseId, item.id, { status: 'OUTSTANDING' }),
              item.id,
            )
          }
        >
          Put back in play
        </button>
      )}
    </li>
  )
}

/**
 * What came back against this item, and why it does or does not settle it.
 *
 * The reason is shown rather than the state alone. "Partial" tells an auditor
 * nothing they can act on; the sixteen references nothing received reaches is
 * the next letter.
 */
function ResponseLine({ item }: { item: RequestItem }) {
  const missing = item.missingComponents ?? []
  if (!item.matchReason) return null

  return (
    <div className="mt-1.5 rounded-md bg-slate-50 px-2.5 py-1.5">
      <p className="text-[11px] text-slate-600">{item.matchReason}</p>
      {missing.length > 0 ? (
        <p className="mt-1 font-mono text-[10px] text-amber-800">
          Not covered: {missing.slice(0, 8).join(', ')}
          {missing.length > 8 ? ` +${missing.length - 8} more` : ''}
        </p>
      ) : null}
    </div>
  )
}

/**
 * What the taxpayer sent that answers nothing that was asked.
 *
 * Shown rather than filed away. A document nobody requested is the one an
 * auditor is least likely to go looking for, and the one most likely to have
 * been sent because the taxpayer thought it mattered.
 */
function UnsolicitedPanel({ documents }: { documents: UnsolicitedDocument[] }) {
  if (documents.length === 0) return null

  return (
    <Panel
      title="Arrived against nothing that was asked for"
      subtitle="Kept rather than discarded. It may settle an issue, or answer a question nobody asked — that is the auditor's call, and it cannot be made about a file nobody sees."
    >
      <ul className="divide-y divide-slate-100">
        {documents.map((document) => (
          <li key={document.documentId} className="flex flex-wrap items-center justify-between gap-2 px-5 py-2.5">
            <div className="min-w-0">
              <p className="truncate text-sm text-slate-800">{document.filename}</p>
              <p className="mt-0.5 text-xs text-slate-500">
                {document.readAs.length > 0
                  ? `Read as ${document.readAs.join(', ').toLowerCase()}`
                  : 'Nothing in it could be identified'}
                {document.receivedAt ? ` · ${formatDateTime(document.receivedAt)}` : ''}
              </p>
            </div>
            <Chip
              label={document.parsed ? 'Readable' : 'Not read'}
              tone={document.parsed
                ? 'bg-brand-50 text-brand-700 ring-brand-200'
                : 'bg-slate-100 text-slate-500 ring-slate-200'}
            />
          </li>
        ))}
      </ul>
    </Panel>
  )
}

/**
 * One received document, and the judgement on it.
 *
 * Receiving a document has never made the evidence sufficient. This is where a
 * named person says whether it answers the question, and nothing infers it.
 */
function SubmissionRow({
  caseId,
  submission,
  busy,
  onAct,
}: {
  caseId: string
  submission: Submission
  busy: boolean
  onAct: (action: () => Promise<unknown>, key: string) => void
}) {
  const [note, setNote] = useState('')
  const [open, setOpen] = useState(false)
  const judged = submission.sufficiency !== 'PENDING_REVIEW'

  function review(sufficiency: 'SUFFICIENT' | 'INSUFFICIENT') {
    onAct(
      () =>
        investigationApi.reviewSubmission(caseId, submission.id, {
          sufficiency,
          reviewNote: note,
        }),
      submission.id,
    )
    setOpen(false)
  }

  return (
    <li className="rounded-md bg-slate-50 px-2.5 py-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="min-w-0 truncate text-xs font-medium text-slate-700">{submission.filename}</span>
        <Chip
          label={judged ? humanise(submission.sufficiency) : 'Awaiting review'}
          tone={
            submission.sufficiency === 'SUFFICIENT'
              ? 'bg-brand-50 text-brand-700 ring-brand-200'
              : submission.sufficiency === 'INSUFFICIENT'
                ? 'bg-rose-50 text-rose-700 ring-rose-200'
                : 'bg-slate-100 text-slate-500 ring-slate-200'
          }
        />
      </div>
      {judged ? (
        <p className="mt-0.5 text-[11px] text-slate-500">
          {submission.reviewedBy ? `Reviewed by ${submission.reviewedBy}` : 'Reviewed'}
          {submission.reviewNote ? ` — ${submission.reviewNote}` : ''}
        </p>
      ) : null}

      {open ? (
        <div className="mt-2 space-y-2">
          <textarea
            value={note}
            onChange={(event) => setNote(event.target.value)}
            rows={2}
            placeholder="What does this document establish, or fail to?"
            className="w-full rounded-md border border-slate-300 px-2 py-1.5 text-xs"
          />
          <div className="flex flex-wrap gap-2">
            <button type="button" className="btn-primary py-1 text-xs" disabled={busy}
                    onClick={() => review('SUFFICIENT')}>
              It answers the question
            </button>
            <button type="button" className="btn-secondary py-1 text-xs" disabled={busy}
                    onClick={() => review('INSUFFICIENT')}>
              It does not
            </button>
            <button type="button" className="text-xs text-slate-500 hover:text-slate-800"
                    onClick={() => setOpen(false)}>
              Cancel
            </button>
          </div>
        </div>
      ) : (
        <button type="button" className="mt-1 text-[11px] text-brand-700 transition hover:text-brand-800"
                onClick={() => setOpen(true)}>
          {judged ? 'Change the judgement' : 'Record a judgement'}
        </button>
      )}
    </li>
  )
}
