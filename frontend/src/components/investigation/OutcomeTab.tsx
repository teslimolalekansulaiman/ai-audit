import { useState } from 'react'
import { investigationApi } from '../../investigation/api'
import {
  OUTCOME_LABELS, OUTCOME_STYLES, SEVERITY_STYLES, count, humanise, sar,
} from '../../investigation/display'
import type {
  AssessmentIssue, FinalizeWarning, Finding, IssueOutcome, OutcomeView, Reassessment,
} from '../../investigation/types'
import { StateNotice } from '../StateNotice'
import { Chip, EmptyState, Figure, Notice, Panel } from './primitives'
import { IssuePanel } from './IssuePanel'

const STATUS_TONE: Record<string, string> = {
  IN_PROGRESS: 'bg-amber-50 text-amber-800 ring-amber-200',
  READY_FOR_FINALIZATION: 'bg-sky-50 text-sky-800 ring-sky-200',
  FINALIZED: 'bg-brand-50 text-brand-800 ring-brand-200',
  SUPERSEDED: 'bg-slate-100 text-slate-600 ring-slate-200',
}

export function OutcomeTab({
  caseId, view, onRefresh, onGoToReport,
}: {
  caseId: string
  view: OutcomeView
  onRefresh: () => void
  onGoToReport: () => void
}) {
  const [confirming, setConfirming] = useState<FinalizeWarning[] | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [note, setNote] = useState('')
  const [reopening, setReopening] = useState(false)
  const [reason, setReason] = useState('')

  const finalized = view.status === 'FINALIZED'
  const confirmedFlagIds = new Set(view.findings.map((finding) => finding.flagId))

  async function finalize(acknowledge: boolean) {
    setBusy(true)
    setError(null)
    try {
      const result = await investigationApi.finalize(caseId, {
        finalized_by: 'Auditor',
        acknowledge_warnings: acknowledge,
        note,
      })
      if (result.requiresConfirmation) {
        setConfirming(
          (result.warnings ?? []).map((w) => ({ code: w.code, message: w.message, count: w.count })),
        )
        return
      }
      setConfirming(null)
      onRefresh()
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not finalize the investigation.')
    } finally {
      setBusy(false)
    }
  }

  async function reopen() {
    if (!reason.trim()) {
      setError('A reason is required before reopening.')
      return
    }
    setBusy(true)
    setError(null)
    try {
      await investigationApi.reopen(caseId, { reason: reason.trim(), reopened_by: 'Auditor' })
      setReopening(false)
      setReason('')
      onRefresh()
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not reopen the investigation.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="space-y-5">
      {/* The status the whole tab turns on. */}
      <section className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-slate-200 bg-white px-5 py-4">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <Chip label={view.statusLabel} tone={STATUS_TONE[view.status]} />
            <span className="text-xs text-slate-500">
              Version {view.version} · round {view.roundNumber}
            </span>
          </div>
          <p className="mt-1.5 text-sm text-slate-600">
            {finalized
              ? `Finalized by ${view.finalizedBy}. The audit report is built from this version.`
              : 'The consolidated position across every material issue. Finalizing freezes it for reporting.'}
          </p>
        </div>
        {finalized ? (
          <div className="flex flex-wrap gap-2">
            <button type="button" onClick={onGoToReport} className="btn-primary">
              Go to audit report
            </button>
            <button type="button" onClick={() => setReopening(true)} className="btn-secondary">
              Reopen investigation
            </button>
          </div>
        ) : null}
      </section>

      {error ? <StateNotice tone="error" title="Something went wrong" message={error} /> : null}

      {/* Summary cards. */}
      <dl className="grid gap-3 sm:grid-cols-3 lg:grid-cols-6">
        <Card label="Open flags" value={count(view.counters.openFlags)} />
        <Card label="Resolved flags" value={count(view.counters.resolvedFlags)} />
        <Card label="Findings" value={count(view.counters.findings)} emphasis />
        <Card label="Outstanding evidence" value={count(view.counters.outstandingEvidence)} />
        <Card
          label="Potential VAT impact"
          value={view.counters.potentialVatImpact ? sar(view.counters.potentialVatImpact) : 'not calculable'}
        />
        <Card label="Investigation rounds" value={count(view.counters.investigationRounds)} />
      </dl>

      <div className="grid gap-4 lg:grid-cols-2">
        <Panel title="Investigation performed" subtitle="What was reviewed.">
          <ul className="space-y-1 text-xs text-slate-600">
            {view.investigationPerformed.map((line, index) => <li key={index}>· {line}</li>)}
          </ul>
        </Panel>
        <Panel title="Evidence reviewed" subtitle="The material supporting evidence on file.">
          {view.evidenceReviewed.length ? (
            <ul className="space-y-1 text-xs text-slate-600">
              {view.evidenceReviewed.map((name, index) => <li key={index}>· {name}</li>)}
            </ul>
          ) : (
            <p className="text-xs text-slate-500">No supporting evidence has been attached.</p>
          )}
        </Panel>
      </div>

      <Panel title="Reconciliation summary" subtitle="The final position on each reconciliation.">
        <div className="overflow-x-auto">
          <table className="w-full text-xs">
            <thead className="text-left text-[11px] tracking-wide text-slate-500 uppercase">
              <tr>
                <th className="py-1.5 pr-3">Reconciliation</th>
                <th className="py-1.5 pr-3 text-right">Declared</th>
                <th className="py-1.5 pr-3 text-right">Per records</th>
                <th className="py-1.5 pr-3 text-right">Explained</th>
                <th className="py-1.5 pr-3 text-right">Unexplained</th>
                <th className="py-1.5">Status</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {view.reconciliationSummary.map((row) => (
                <tr key={row.kind}>
                  <td className="py-1.5 pr-3 text-slate-700">{row.label}</td>
                  <td className="py-1.5 pr-3 text-right font-mono">{sar(row.declared)}</td>
                  <td className="py-1.5 pr-3 text-right font-mono">{sar(row.reconstructed)}</td>
                  <td className="py-1.5 pr-3 text-right font-mono">{sar(row.explained)}</td>
                  <td className={`py-1.5 pr-3 text-right font-mono ${row.reconciles ? '' : 'text-rose-600'}`}>
                    {sar(row.unexplained)}
                  </td>
                  <td className="py-1.5">
                    <Chip
                      label={row.reconciles ? 'Reconciles' : 'Unexplained'}
                      tone={row.reconciles
                        ? 'bg-brand-50 text-brand-700 ring-brand-200'
                        : 'bg-rose-50 text-rose-700 ring-rose-200'}
                    />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Panel>

      {view.findings.length ? (
        <Panel
          title={`Confirmed findings (${view.findings.length})`}
          subtitle="Only these reach the audit report and the taxpayer communication."
        >
          <div className="space-y-3">
            {view.findings.map((finding) => (
              <FindingEditor
                key={finding.id}
                caseId={caseId}
                finding={finding}
                locked={finalized}
                onSaved={onRefresh}
              />
            ))}
          </div>
        </Panel>
      ) : null}

      {/* The at-a-glance table of everything material, and where it stands. */}
      <Panel
        title={`Material issues (${view.issues.length})`}
        subtitle="Every issue above materiality and its final or current status."
      >
        <IssueTable issues={view.issues} confirmed={confirmedFlagIds} />
      </Panel>

      <OutcomeBuckets outcomes={view.outcomes ?? []} />

      {/* The work sits below: only what still needs the auditor's decision. */}
      {view.unresolvedIssues.length ? (
        <IssueGroup
          title={`Still open (${view.unresolvedIssues.length})`}
          subtitle="No decision recorded, or one that defers the issue. Each of these is a warning at finalization."
          issues={view.unresolvedIssues}
          caseId={caseId}
          onRefresh={onRefresh}
          locked={finalized}
        />
      ) : null}
      {view.resolvedIssues.length ? (
        <Panel
          title={`Resolved during the investigation (${view.resolvedIssues.length})`}
          subtitle="Raised, then explained or resolved by evidence. These are not findings and do not reach the report."
        >
          <ul className="space-y-1.5 text-xs">
            {view.resolvedIssues.map((issue) => (
              <li key={issue.flagId} className="flex flex-wrap items-baseline gap-2">
                <span className="font-mono text-[11px] text-slate-500">{issue.flagCode}</span>
                <span className="text-slate-700">{issue.title}</span>
                <span className="text-slate-500">
                  {issue.decision
                    ? humanise(String((issue.decision as Record<string, unknown>).decision))
                    : humanise(issue.status)}
                </span>
              </li>
            ))}
          </ul>
        </Panel>
      ) : null}

      {view.regulatorySummary.length ? (
        <Panel title="Regulatory assessment" subtitle="References associated with the issues above.">
          <ul className="space-y-1 text-xs text-slate-600">
            {view.regulatorySummary.map((ref, index) => <li key={index}>· {ref}</li>)}
          </ul>
        </Panel>
      ) : null}

      {view.history.length ? (
        <Panel title="Finalized versions" subtitle="Kept whole. Reopening never edits an earlier one.">
          <ul className="space-y-1.5 text-xs">
            {view.history.map((entry) => (
              <li key={entry.version} className="flex flex-wrap items-baseline gap-2">
                <span className="font-mono font-semibold text-slate-700">v{entry.version}</span>
                <Chip label={humanise(entry.status)} tone={STATUS_TONE[entry.status] ?? STATUS_TONE.SUPERSEDED} />
                <span className="text-slate-600">
                  {entry.findings} finding(s), {entry.unresolvedCount} item(s) outstanding
                  {entry.finalizedBy ? ` · ${entry.finalizedBy}` : ''}
                </span>
                {entry.reopenedReason ? (
                  <span className="text-slate-500">· reopened: {entry.reopenedReason}</span>
                ) : null}
              </li>
            ))}
          </ul>
        </Panel>
      ) : null}

      {/* The primary action sits at the bottom, where the review ends. */}
      {!finalized ? (
        <section className="rounded-xl border border-brand-200 bg-brand-50/60 px-5 py-5">
          <h3 className="text-sm font-semibold text-brand-900">Finalize investigation</h3>
          <p className="mt-1 max-w-2xl text-xs text-brand-900/80">
            Confirms that the required investigation has been performed, the flags reviewed, the
            evidence considered, and the material issues decided. The audit report is built from
            the version this creates.
          </p>

          {/*
            Blockers and warnings look similar and are not the same thing. A
            warning asks; a blocker refuses, and no acknowledgement here gets
            past it — the decision belongs on the exception itself.
          */}
          {view.blockers.length > 0 ? (
            <div className="mt-3 rounded-lg border border-rose-300 bg-white px-4 py-3">
              <p className="text-sm font-semibold text-rose-900">Sign-off is blocked</p>
              <ul className="mt-2 space-y-1.5 text-xs text-rose-900/90">
                {view.blockers.map((blocker) => (
                  <li key={blocker.code}>
                    {blocker.message}
                    {blocker.ruleIds.length > 0 ? (
                      <span className="mt-1 block font-mono text-[11px] text-rose-800/70">
                        {blocker.ruleIds.join(', ')}
                      </span>
                    ) : null}
                  </li>
                ))}
              </ul>
            </div>
          ) : null}

          {view.warnings.length && !confirming && view.blockers.length === 0 ? (
            <Notice tone="warn">
              <span className="text-xs">
                {view.warnings.map((w) => w.message).join(' ')} You can still finalize — you will be
                asked to confirm.
              </span>
            </Notice>
          ) : null}

          {confirming ? (
            <div className="mt-3 rounded-lg border border-amber-300 bg-white px-4 py-3">
              <p className="text-sm font-semibold text-amber-900">
                Are you sure you want to finalize the investigation?
              </p>
              <ul className="mt-2 space-y-1 text-xs text-amber-900/90">
                {confirming.map((w) => <li key={w.code}>· {w.message}</li>)}
              </ul>
              <p className="mt-2 text-xs text-slate-600">
                These will be recorded against the finalized version as outstanding at finalization.
              </p>
              <div className="mt-3 flex flex-wrap gap-2">
                <button type="button" disabled={busy} onClick={() => void finalize(true)}
                        className="btn-primary py-1 text-xs">
                  {busy ? 'Finalizing…' : 'Yes, finalize the investigation'}
                </button>
                <button type="button" onClick={() => setConfirming(null)} className="btn-secondary py-1 text-xs">
                  Keep working
                </button>
              </div>
            </div>
          ) : (
            <>
              <textarea
                value={note}
                onChange={(event) => setNote(event.target.value)}
                rows={2}
                placeholder="Optional note recorded against this version."
                className="field-input mt-3 resize-y text-sm"
              />
              <button type="button" disabled={busy || !view.canFinalize}
                      onClick={() => void finalize(false)} className="btn-primary mt-2">
                {busy ? 'Checking…' : 'Finalize investigation'}
              </button>
            </>
          )}
        </section>
      ) : null}

      {reopening ? (
        <section className="rounded-xl border border-amber-300 bg-amber-50 px-5 py-4">
          <h3 className="text-sm font-semibold text-amber-900">Reopen the investigation</h3>
          <p className="mt-1 text-xs text-amber-900/80">
            Version {view.version} is retained as it stands. Further work produces a new version.
          </p>
          <textarea
            value={reason}
            onChange={(event) => setReason(event.target.value)}
            rows={2}
            placeholder="Why the investigation is being reopened — required."
            className="field-input mt-2 resize-y text-sm"
          />
          <div className="mt-2 flex gap-2">
            <button type="button" disabled={busy} onClick={() => void reopen()} className="btn-primary py-1 text-xs">
              Reopen
            </button>
            <button type="button" onClick={() => { setReopening(false); setError(null) }}
                    className="btn-secondary py-1 text-xs">
              Cancel
            </button>
          </div>
        </section>
      ) : null}
    </div>
  )
}

function Card({ label, value, emphasis }: { label: string; value: string; emphasis?: boolean }) {
  return (
    <div className={`rounded-xl border px-4 py-3 ${
      emphasis ? 'border-brand-200 bg-brand-50/60' : 'border-slate-200 bg-white'
    }`}>
      <dt className="text-[11px] font-medium tracking-wide text-slate-500 uppercase">{label}</dt>
      <dd className="mt-1"><Figure value={value} className={emphasis ? 'text-brand-800' : ''} /></dd>
    </div>
  )
}

/** Status at a glance: what is material, and where the investigation left it. */
/** The order an auditor works them: their decision first, settled last. */
const BUCKETS: { outcome: IssueOutcome; blurb: string }[] = [
  {
    outcome: 'PROPOSED_FINDING',
    blurb: 'The evidence looks sufficient for an adverse conclusion. Nothing here is a finding until you confirm it.',
  },
  {
    outcome: 'CONFIRMED_FINDING',
    blurb: 'Confirmed by a named person. These are the findings eligible for the report.',
  },
  {
    outcome: 'OUTSTANDING_ISSUE',
    blurb: 'Evidence incomplete, invalid or insufficient. Further evidence required is a real outcome, and it does not open a third round.',
  },
  { outcome: 'CLEARED_ISSUE', blurb: 'The original hypothesis was resolved or refuted. Not findings.' },
  { outcome: 'NO_FINDING', blurb: 'Put to a person, who read it and decided otherwise.' },
]

/**
 * Every issue under the five states of §8, which say who put each one where.
 *
 * Resolved-and-unresolved cannot make the distinction this exists for: both a
 * hypothesis the evidence refuted and a proposal a person rejected read as
 * "resolved", and only one of them involved anybody deciding anything.
 */
function OutcomeBuckets({ outcomes }: { outcomes: Reassessment[] }) {
  if (outcomes.length === 0) return null

  return (
    <div className="space-y-3">
      {BUCKETS.map(({ outcome, blurb }) => {
        const rows = outcomes.filter((row) => row.outcome === outcome)
        if (rows.length === 0) return null
        return (
          <Panel key={outcome} title={`${OUTCOME_LABELS[outcome]} (${rows.length})`} subtitle={blurb}>
            <ul className="divide-y divide-slate-100">
              {rows.map((row) => (
                <li key={row.flagId} className="px-5 py-2.5">
                  <div className="flex flex-wrap items-baseline gap-2">
                    <span className="font-mono text-[11px] text-slate-400">{row.flagCode}</span>
                    <span className="text-sm text-slate-800">{row.title}</span>
                    <Chip label={OUTCOME_LABELS[row.outcome]} tone={OUTCOME_STYLES[row.outcome]} />
                    {row.settledByAuditor && row.decidedBy ? (
                      <span className="text-[11px] text-slate-500">by {row.decidedBy}</span>
                    ) : null}
                  </div>
                  {row.whatChanged ? (
                    <p className="mt-1 text-xs text-slate-600">{row.whatChanged}</p>
                  ) : null}
                </li>
              ))}
            </ul>
          </Panel>
        )
      })}
    </div>
  )
}

function IssueTable({
  issues, confirmed,
}: { issues: AssessmentIssue[]; confirmed: Set<string> }) {
  if (!issues.length) {
    return <p className="text-xs text-slate-500">No issue reaches the materiality threshold.</p>
  }
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-xs">
        <thead className="text-left text-[11px] tracking-wide text-slate-500 uppercase">
          <tr>
            <th className="py-1.5 pr-3">Issue</th>
            <th className="py-1.5 pr-3">Severity</th>
            <th className="py-1.5 pr-3">Status</th>
            <th className="py-1.5 pr-3 text-right">Amount</th>
            <th className="py-1.5 pr-3 text-right">VAT impact</th>
            <th className="py-1.5">Auditor decision</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-100">
          {issues.map((issue) => {
            const decision = issue.decision as Record<string, unknown> | null
            return (
              <tr key={issue.flagId}>
                <td className="py-1.5 pr-3">
                  <span className="block text-slate-800">{issue.title}</span>
                  <span className="font-mono text-[10px] text-slate-400">{issue.flagCode}</span>
                </td>
                <td className="py-1.5 pr-3">
                  <Chip label={humanise(issue.severity)} tone={SEVERITY_STYLES[issue.severity]} />
                </td>
                <td className="py-1.5 pr-3 text-slate-600">{humanise(issue.status)}</td>
                <td className="py-1.5 pr-3 text-right font-mono">{sar(issue.remainingDifference)}</td>
                <td className="py-1.5 pr-3 text-right font-mono">
                  {issue.vatImpact ? sar(issue.vatImpact) : <span className="text-slate-400">not calculable</span>}
                </td>
                <td className="py-1.5">
                  {confirmed.has(issue.flagId) ? (
                    <Chip label="Confirmed finding" tone="bg-rose-50 text-rose-700 ring-rose-200" />
                  ) : decision ? (
                    <Chip label={humanise(String(decision.decision))}
                          tone="bg-brand-50 text-brand-700 ring-brand-200" />
                  ) : (
                    <span className="text-amber-700">Not yet decided</span>
                  )}
                </td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}

function IssueGroup({
  title, subtitle, issues, caseId, onRefresh, locked, quiet,
}: {
  title: string
  subtitle: string
  issues: AssessmentIssue[]
  caseId: string
  onRefresh: () => void
  locked: boolean
  quiet?: boolean
}) {
  if (!issues.length) {
    return (
      <Panel title={title} subtitle={subtitle}>
        <p className="text-xs text-slate-500">Nothing in this category.</p>
      </Panel>
    )
  }
  return (
    <Panel title={title} subtitle={subtitle}>
      <div className={`space-y-3 ${quiet ? 'opacity-90' : ''}`}>
        {issues.map((issue) => (
          <IssuePanel key={issue.flagId} caseId={caseId} issue={issue} onRefresh={onRefresh} locked={locked} />
        ))}
      </div>
    </Panel>
  )
}

/** Every reportable attribute of a finding, in the auditor's hands. */
function FindingEditor({
  caseId, finding, locked, onSaved,
}: { caseId: string; finding: Finding; locked: boolean; onSaved: () => void }) {
  const [open, setOpen] = useState(false)
  const [draft, setDraft] = useState(finding)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function save() {
    setBusy(true)
    setError(null)
    try {
      await investigationApi.updateFinding(caseId, finding.id, {
        title: draft.title,
        statement: draft.statement,
        rationale: draft.rationale,
        amount: draft.amount || null,
        vat_impact: draft.vatImpact || null,
        clear_amount: !draft.amount,
        clear_vat_impact: !draft.vatImpact,
        regulatory_reference: draft.regulatoryReference,
        auditor_comment: draft.auditorComment,
      })
      setOpen(false)
      onSaved()
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not save the finding.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="rounded-lg border border-slate-200 bg-white">
      <div className="flex flex-wrap items-start justify-between gap-3 px-4 py-3">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-mono text-[11px] text-slate-500">{finding.flagCode}</span>
            {finding.auditorEdited ? (
              <Chip label="Auditor edited" tone="bg-sky-50 text-sky-700 ring-sky-200" />
            ) : (
              <Chip label="As seeded from the flag" tone="bg-slate-100 text-slate-600 ring-slate-200" />
            )}
          </div>
          <p className="mt-1 text-sm font-medium text-slate-900">{finding.title}</p>
          <p className="mt-0.5 text-xs text-slate-600">{finding.statement}</p>
          {finding.regulatoryReference ? (
            <p className="mt-1 text-[11px] text-slate-500">{finding.regulatoryReference}</p>
          ) : null}
        </div>
        <div className="text-right">
          <p className="text-[11px] tracking-wide text-slate-500 uppercase">VAT impact</p>
          <Figure value={finding.vatImpact ? sar(finding.vatImpact) : 'not calculable'} />
          {!locked ? (
            <button type="button" onClick={() => { setDraft(finding); setOpen(!open) }}
                    className="btn-secondary mt-2 py-1 text-xs">
              {open ? 'Cancel' : 'Edit finding'}
            </button>
          ) : null}
        </div>
      </div>

      {open ? (
        <div className="space-y-2 border-t border-slate-200 bg-slate-50/60 px-4 py-3">
          <Field label="Title" value={draft.title} onChange={(v) => setDraft({ ...draft, title: v })} />
          <Field label="Observation (taxpayer-facing)" value={draft.statement} rows={2}
                 onChange={(v) => setDraft({ ...draft, statement: v })} />
          <Field label="Rationale (internal)" value={draft.rationale} rows={2}
                 onChange={(v) => setDraft({ ...draft, rationale: v })} />
          <div className="grid gap-2 sm:grid-cols-2">
            <Field label="Amount concerned" value={draft.amount ?? ''}
                   onChange={(v) => setDraft({ ...draft, amount: v })} />
            <Field label="VAT impact" value={draft.vatImpact ?? ''}
                   onChange={(v) => setDraft({ ...draft, vatImpact: v })} />
          </div>
          <Field label="Regulatory reference" value={draft.regulatoryReference}
                 onChange={(v) => setDraft({ ...draft, regulatoryReference: v })} />
          <Field label="Auditor comment (internal)" value={draft.auditorComment} rows={2}
                 onChange={(v) => setDraft({ ...draft, auditorComment: v })} />
          {finding.supportingEvidence.length ? (
            <p className="text-[11px] text-slate-500">
              Supporting evidence: {finding.supportingEvidence.join(', ')}
            </p>
          ) : null}
          {error ? <p className="text-xs font-medium text-rose-600">{error}</p> : null}
          <button type="button" disabled={busy} onClick={() => void save()} className="btn-primary py-1 text-xs">
            {busy ? 'Saving…' : 'Save finding'}
          </button>
        </div>
      ) : null}
    </div>
  )
}

function Field({
  label, value, onChange, rows,
}: { label: string; value: string; onChange: (value: string) => void; rows?: number }) {
  return (
    <label className="block">
      <span className="text-[11px] font-medium text-slate-600">{label}</span>
      {rows ? (
        <textarea value={value} rows={rows} onChange={(e) => onChange(e.target.value)}
                  className="field-input mt-1 resize-y text-sm" />
      ) : (
        <input value={value} onChange={(e) => onChange(e.target.value)} className="field-input mt-1 text-sm" />
      )}
    </label>
  )
}

export function OutcomeEmpty() {
  return (
    <EmptyState
      title="No investigation to consolidate yet"
      message="Run an investigation round from Data & Documents, then return here."
    />
  )
}
