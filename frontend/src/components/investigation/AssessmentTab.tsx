import { useState } from 'react'
import { investigationApi } from '../../investigation/api'
import { FLAG_STATUS_STYLES, SEVERITY_STYLES, humanise, sar } from '../../investigation/display'
import type { AssessmentIssue, AssessmentView, AuditorDecisionKind } from '../../investigation/types'
import { Chip, EmptyState, Figure, ModelText, Notice, Panel } from './primitives'

const DECISIONS: { key: AuditorDecisionKind; label: string; primary?: boolean }[] = [
  { key: 'CONFIRM_FINDING', label: 'Confirm finding', primary: true },
  { key: 'ACCEPT_EXPLANATION', label: 'Accept explanation' },
  { key: 'REQUEST_MORE_EVIDENCE', label: 'Request more evidence' },
  { key: 'KEEP_UNDER_REVIEW', label: 'Keep under review' },
  { key: 'CLOSE_WITHOUT_FINDING', label: 'Close without finding' },
]

export function AssessmentTab({
  caseId, view, onRefresh,
}: { caseId: string; view: AssessmentView; onRefresh: () => void }) {
  if (view.issues.length === 0) {
    return (
      <EmptyState
        title="No issues meet the materiality threshold"
        message={`Materiality is set at SAR ${sar(view.materiality.absolute)} or ${
          Number(view.materiality.percentage) * 100
        }% of turnover, whichever is lower.`}
      />
    )
  }

  return (
    <div className="space-y-5">
      <section className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-slate-200 bg-white px-5 py-4">
        <div>
          <p className="text-sm font-semibold text-slate-900">
            {view.findings.length} confirmed finding{view.findings.length === 1 ? '' : 's'}
          </p>
          <p className="mt-0.5 text-xs text-slate-500">
            Confirmed VAT impact SAR {sar(view.confirmedVatImpact)}
          </p>
        </div>
        <div className="text-right">
          <p className="text-xs text-slate-500">Materiality</p>
          <p className="text-sm text-slate-800">
            SAR {sar(view.materiality.absolute)} or {Number(view.materiality.percentage) * 100}% of turnover
          </p>
        </div>
      </section>

      {view.issues.map((issue) => (
        <IssueCard key={issue.flagId} caseId={caseId} issue={issue} onRefresh={onRefresh} />
      ))}

      <Notice>
        A finding exists only because an auditor confirmed one. Nothing the rule engine or the model
        produces creates a finding on its own.
      </Notice>
    </div>
  )
}

function IssueCard({
  caseId, issue, onRefresh,
}: { caseId: string; issue: AssessmentIssue; onRefresh: () => void }) {
  const [rationale, setRationale] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function decide(decision: AuditorDecisionKind) {
    if (!rationale.trim()) {
      setError('A rationale is required before recording a decision.')
      return
    }
    setBusy(true); setError(null)
    try {
      await investigationApi.recordDecision(caseId, issue.flagId, decision, rationale.trim())
      setRationale('')
      onRefresh()
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not record the decision.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <Panel
      title={issue.title}
      subtitle={issue.flagCode}
      action={
        <div className="flex flex-wrap gap-1.5">
          <Chip label={humanise(issue.severity)} tone={SEVERITY_STYLES[issue.severity]} />
          <Chip label={humanise(issue.status)} tone={FLAG_STATUS_STYLES[issue.status]} />
        </div>
      }
    >
      <dl className="divide-y divide-slate-100">
        <Row label="Initial observation">{issue.observation}</Row>
        <Row label="Investigation performed">
          <ul className="space-y-0.5">
            {issue.investigationPerformed.map((item, index) => <li key={index}>· {item}</li>)}
          </ul>
        </Row>
        {issue.reconciliation ? (
          <Row label="Reconciliation result">
            Declared <Figure value={sar(issue.reconciliation.declared)} className="text-xs" /> ·
            reconstructed <Figure value={sar(issue.reconciliation.reconstructed)} className="text-xs" /> ·
            unexplained <Figure value={sar(issue.reconciliation.unexplained)} className="text-xs text-rose-700" />
          </Row>
        ) : null}
        <Row label="Evidence requested">
          {issue.evidenceRequested.length === 0 ? <span className="text-slate-400">None</span>
            : issue.evidenceRequested.join('; ')}
        </Row>
        <Row label="Evidence received">
          {issue.evidenceReceived.length === 0 ? <span className="text-slate-400">None</span>
            : issue.evidenceReceived.join(', ')}
        </Row>
        <Row label="Remaining difference">
          <Figure value={sar(issue.remainingDifference)} className="text-xs" />
        </Row>
        <Row label="Potential VAT impact">
          {issue.vatImpact ? <Figure value={sar(issue.vatImpact)} className="text-xs text-rose-700" />
            : <span className="text-slate-400 italic">not calculable</span>}
        </Row>
        {issue.regulatory.length > 0 ? (
          <Row label="Regulatory assessment">
            {issue.regulatory.map((c) => `${c.article} (${humanise(c.applicability)})`).join('; ')}
          </Row>
        ) : null}
        {issue.aiAssessment ? (
          <Row label="AI assessment">
            <span className="min-w-0 flex-1"><ModelText content={issue.aiAssessment} /></span>
            <Chip label="hypothesis" tone="bg-violet-50 text-violet-700 ring-violet-200" />
          </Row>
        ) : null}
      </dl>

      <div className="border-t border-slate-200 bg-slate-50/60 px-5 py-4">
        {issue.decision ? (
          <div className="rounded-lg border border-brand-200 bg-brand-50 px-4 py-3">
            <p className="text-sm font-semibold text-brand-800">
              {humanise(issue.decision.decision)}
            </p>
            <p className="mt-1 text-xs text-brand-900/80">{issue.decision.rationale}</p>
            <p className="mt-1 text-[10px] text-brand-900/60">
              {issue.decision.decided_by ?? issue.decision.decidedBy} ·{' '}
              {(issue.decision.decided_at ?? issue.decision.decidedAt ?? '').slice(0, 16).replace('T', ' ')}
            </p>
          </div>
        ) : null}

        <label className="mt-3 block text-xs font-medium text-slate-700">
          Auditor decision {issue.decision ? '(records a new decision)' : ''}
        </label>
        <textarea
          value={rationale}
          onChange={(event) => setRationale(event.target.value)}
          rows={2}
          placeholder="Rationale — required. State what the evidence does or does not support."
          className="field-input mt-1.5 resize-y text-sm"
        />
        {error ? <p className="mt-1.5 text-xs font-medium text-rose-600">{error}</p> : null}
        <div className="mt-2 flex flex-wrap gap-2">
          {DECISIONS.map((decision) => (
            <button
              key={decision.key}
              type="button"
              disabled={busy}
              onClick={() => decide(decision.key)}
              className={`${decision.primary ? 'btn-primary' : 'btn-secondary'} py-1 text-xs`}
            >
              {decision.label}
            </button>
          ))}
        </div>
      </div>
    </Panel>
  )
}

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="grid grid-cols-[minmax(0,170px)_1fr] gap-4 px-5 py-2.5">
      <dt className="text-xs text-slate-500">{label}</dt>
      <dd className="flex min-w-0 flex-wrap items-center gap-2 text-sm text-slate-700">{children}</dd>
    </div>
  )
}
