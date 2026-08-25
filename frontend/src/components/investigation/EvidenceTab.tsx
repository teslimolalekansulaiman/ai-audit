import { useState } from 'react'
import { investigationApi } from '../../investigation/api'
import { PRIORITY_STYLES, count, humanise, sar } from '../../investigation/display'
import type { EvidenceView, Recommendation } from '../../investigation/types'
import { ChevronIcon, SparkIcon } from '../Icons'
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
                }`}
                action={
                  <div className="flex items-center gap-2">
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
                  <ul className="mt-3 space-y-2">
                    {request.items.map((item) => (
                      <li key={item.id} className="rounded-lg border border-slate-200 px-3 py-2">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <span className="text-sm text-slate-800">{item.kindLabel}</span>
                          <Chip label={humanise(item.status)}
                                tone={item.status === 'RECEIVED'
                                  ? 'bg-brand-50 text-brand-700 ring-brand-200'
                                  : 'bg-amber-50 text-amber-800 ring-amber-200'} />
                        </div>
                        <p className="mt-0.5 text-xs text-slate-500">{item.description}</p>
                        {item.transactionRefs.length > 0 ? (
                          <p className="mt-1 font-mono text-[10px] text-slate-400">
                            {item.transactionRefs.slice(0, 6).join(', ')}
                            {item.transactionRefs.length > 6 ? ` +${item.transactionRefs.length - 6} more` : ''}
                          </p>
                        ) : null}
                        {item.receivedDocuments.length > 0 ? (
                          <p className="mt-1 text-[11px] text-brand-700">
                            Received: {item.receivedDocuments.join(', ')}
                          </p>
                        ) : null}
                      </li>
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
  const [scope, setScope] = useState('')
  const [sampleCount, setSampleCount] = useState(String(recommendation.sampleCount))
  const decided = recommendation.status !== 'PROPOSED'

  return (
    <li className={`rounded-xl border bg-white px-5 py-4 ${
      recommendation.status === 'REJECTED' ? 'border-slate-200 opacity-60' :
      decided ? 'border-brand-300' : 'border-slate-200'
    }`}>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-sm font-semibold text-slate-900">{recommendation.kindLabel}</span>
            <Chip label={humanise(recommendation.priority)} tone={PRIORITY_STYLES[recommendation.priority]} />
            {decided ? (
              <Chip label={humanise(recommendation.status)} tone="bg-brand-50 text-brand-700 ring-brand-200" />
            ) : null}
          </div>
          <p className="mt-1 text-xs text-slate-500">
            Raised by: <span className="text-slate-700">{recommendation.flagTitle}</span>
          </p>
          <p className="mt-1.5 text-sm text-slate-700">
            <span className="text-slate-500">Should prove:</span> {recommendation.proves}
          </p>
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
                onClick={() => onSetStatus('APPROVED')}>Approve</button>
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
    </li>
  )
}
