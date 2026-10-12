import { useState } from 'react'
import { investigationApi } from '../../investigation/api'
import { PRIORITY_STYLES, count, humanise, sar } from '../../investigation/display'
import type { EvidenceView, Recommendation, RecommendationEdit } from '../../investigation/types'
import { ChevronIcon, SparkIcon } from '../Icons'
import { StateNotice } from '../StateNotice'
import { Chip, Figure } from './primitives'
import { formatDateTime } from '../../lib/format'

/**
 * The minimum evidence that would settle what is open.
 *
 * This ends the Investigation section rather than living on a screen of its
 * own, because it is the output of the issues rather than a separate activity:
 * the engine proposes, the auditor approves, edits, removes or adds, and the
 * letter is composed from what survives that and nothing else.
 *
 * Once a request is sent it stops being a plan and becomes something the
 * taxpayer owes, so it moves to Documents - where the answers arrive.
 */
export function EvidencePlan({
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

  const proposed = view.recommendations.filter((r) => r.status === 'PROPOSED')
  const approved = view.recommendations.filter((r) => r.status === 'APPROVED' || r.status === 'EDITED')
  const withheld = view.recommendations.filter((r) => r.status === 'REJECTED' && Boolean(r.evidenceHeld))
  const setAside = view.recommendations.filter((r) => r.status === 'REJECTED' && Boolean(r.scope.setAside))
  const merged = view.recommendations.reduce((total, r) => total + Math.max(r.issues.length - 1, 0), 0)
  const fromReturn = view.recommendations.some((r) => (r.scope.populations ?? []).length > 0)

  if (view.recommendations.length === 0) return null

  return (
    <section className="rounded-xl border border-brand-200 bg-brand-50/40 px-5 py-4">
      {error ? <StateNotice tone="error" title="Evidence problem" message={error} /> : null}

      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-sm font-semibold text-slate-900">Recommended evidence plan</h2>
          <p className="mt-0.5 text-xs text-slate-600">
            {fromReturn
              ? 'The smallest set of requests that would settle the issues above and let each line of the return be tested.'
              : 'The smallest set of requests that would settle the issues above.'}{' '}
            {approved.length} approved of {proposed.length + approved.length}.
          </p>
          {merged > 0 || withheld.length > 0 || setAside.length > 0 ? (
            <p className="mt-1 text-xs text-slate-500">
              {merged > 0
                ? `${merged} overlapping ask(s) were consolidated. `
                : ''}
              {withheld.length > 0
                ? `${withheld.length} were not requested because the case already holds them. `
                : ''}
              {setAside.length > 0
                ? `${setAside.length} the investigation judged not required on this case, with its reason - ask for any of them anyway if you disagree.`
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
          Create taxpayer request ({approved.length})
        </button>
      </div>

      {/* What the button produces, shown where it is pressed.

          Read off the data rather than held in state, and that is not a style
          choice: onRefresh bumps a key that remounts this whole tab, so a
          "created REQ-003" message kept in useState would be wiped in the same
          tick it was set. The list survives because it comes back with the
          refetch.

          The plan and the requests are also genuinely different things - one is
          what we would ask for, the other is what we asked - so this is not a
          duplicate of the cards below it. */}
      {view.requests.length > 0 ? (
        <div className="mt-3 rounded-lg border border-emerald-200 bg-emerald-50/60 px-4 py-3">
          <p className="text-xs font-medium text-emerald-900">
            {count(view.requests.length)} request(s) created from this plan
          </p>
          <ul className="mt-1.5 space-y-1">
            {view.requests.map((request) => (
              <li key={request.id} className="flex flex-wrap items-baseline gap-x-2 text-xs text-emerald-900">
                <span className="font-mono font-medium">{request.requestNumber}</span>
                <Chip
                  label={humanise(request.status)}
                  tone={
                    request.status === 'DRAFT'
                      ? 'bg-white text-slate-600 ring-slate-200'
                      : 'bg-sky-50 text-sky-700 ring-sky-200'
                  }
                />
                <span className="opacity-80">
                  {count(request.items.length)} item(s)
                  {request.sentAt ? ` · sent ${formatDateTime(request.sentAt)}` : ' · not sent yet'}
                </span>
              </li>
            ))}
          </ul>
          <p className="mt-2 text-xs text-emerald-900/80">
            A request stops being a plan once it exists, so it is worked from{' '}
            <strong className="font-semibold">Documents → Received documents</strong> - that is where
            it is sent and where the answers are tracked against it.
          </p>
        </div>
      ) : null}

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
  // Not asked for because the case already holds it - a decision by the plan,
  // not a judgement by the auditor, and the two must not read the same.
  const withheld = recommendation.status === 'REJECTED' && Boolean(recommendation.evidenceHeld)
  // Judged not required by the investigation, with its reason. The auditor's
  // to overrule, so it stays on the plan rather than disappearing from it.
  const setAside = recommendation.status === 'REJECTED' && recommendation.scope.setAside
    ? recommendation.scope.setAside
    : null
  const counterparties = recommendation.scope.counterparties ?? []
  const lines = recommendation.scope.populations ?? []
  // A request for a whole population - a register, a listing - has no
  // transactions behind it yet, so a count and a sample would both read zero.
  const wholePopulation = recommendation.populationCount === 0 && recommendation.samples.length === 0

  return (
    <li className={`rounded-xl border bg-white px-5 py-4 ${
      withheld || setAside ? 'border-dashed border-slate-300' :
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
            ) : setAside ? (
              <Chip label="Set aside by the investigation" tone="bg-slate-100 text-slate-600 ring-slate-300" />
            ) : decided ? (
              <Chip label={humanise(recommendation.status)} tone="bg-brand-50 text-brand-700 ring-brand-200" />
            ) : null}
            {recommendation.origin === 'INVESTIGATION' ? (
              <Chip
                label="Proposed by the investigation"
                tone="bg-violet-50 text-violet-700 ring-violet-200"
                title="Proposed after weighing the return, the taxpayer's activity and why the case was opened - not a document the return's lines name."
              />
            ) : null}
            {recommendation.issues.length > 1 ? (
              <Chip
                label={`Serves ${recommendation.issues.length} issues`}
                tone="bg-amber-50 text-amber-800 ring-amber-200"
                title="Separate candidates for the same document were consolidated into one ask."
              />
            ) : null}
          </div>
          {lines.length > 0 && recommendation.issues.length === 0 && !recommendation.flagTitle ? (
            <ReturnLinesTrace lines={lines} />
          ) : (
            <IssueTrace recommendation={recommendation} />
          )}
          {lines.length > 0 && (recommendation.issues.length > 0 || recommendation.flagTitle) ? (
            <p className="mt-1 text-xs text-slate-500">
              Also lets the return&apos;s{' '}
              <span className="text-slate-700">{lines.map((line) => `line ${line.line}`).join(', ')}</span>{' '}
              be tested.
            </p>
          ) : null}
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
        {wholePopulation ? (
          <dl className="shrink-0 space-y-1 text-right text-xs">
            <div>
              <dt className="text-slate-500">Scope</dt>
              <dd className="text-slate-800">
                {recommendation.scope.period?.from && recommendation.scope.period?.to
                  ? `${recommendation.scope.period.from} to ${recommendation.scope.period.to}`
                  : 'The whole audit period'}
              </dd>
            </div>
          </dl>
        ) : (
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
        )}
      </div>

      {withheld ? (
        <div className="mt-3 rounded-lg border border-slate-200 bg-slate-50 px-4 py-2.5">
          <p className="text-xs font-medium text-slate-700">{recommendation.evidenceHeld}</p>
          <p className="mt-1 text-xs text-slate-500">{recommendation.rationale}</p>
        </div>
      ) : setAside ? (
        <div className="mt-3 rounded-lg border border-slate-200 bg-slate-50 px-4 py-2.5">
          <p className="text-xs font-medium text-slate-700">Why the investigation set it aside: {setAside.why}</p>
          <p className="mt-1 text-xs text-slate-500">{recommendation.rationale}</p>
        </div>
      ) : lines.length > 0 && recommendation.rationale ? (
        <p className="mt-2 text-xs text-slate-500">{recommendation.rationale}</p>
      ) : null}
      {recommendation.scope.priorityChange ? (
        <p className="mt-1 text-xs text-slate-500">
          Priority moved from {recommendation.scope.priorityChange.from.toLowerCase()} by the investigation:{' '}
          {recommendation.scope.priorityChange.why}
        </p>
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
          {withheld || setAside ? 'Ask for it anyway' : 'Approve'}
        </button>
        {wholePopulation ? null : (
          <button type="button" className="btn-secondary py-1 text-xs" disabled={busy}
                  onClick={onRequestFull}>Request full population</button>
        )}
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
 * The return's lines one request lets be tested.
 *
 * The trace for a request no issue raised. "Raised by: " and nothing after it
 * reads as a request from nowhere; this one comes from the return, line by line.
 */
function ReturnLinesTrace({ lines }: { lines: NonNullable<Recommendation['scope']['populations']> }) {
  return (
    <div className="mt-1.5">
      <p className="text-xs text-slate-500">From the return - lets these lines be tested:</p>
      <ul className="mt-1 space-y-0.5">
        {lines.map((line) => (
          <li key={line.key} className="flex flex-wrap items-baseline gap-x-2 text-xs">
            <span className="font-mono text-[10px] text-slate-400">{line.line}</span>
            <span className="text-slate-700">{line.treatmentLabel}</span>
            <span className="font-mono text-slate-500 tabular-nums">
              SAR {sar(line.amount ?? line.vat)}
            </span>
            {line.priority ? (
              <span className="text-slate-400">{line.priority.toLowerCase()} · at stake SAR {sar(line.atStake)}</span>
            ) : null}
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
