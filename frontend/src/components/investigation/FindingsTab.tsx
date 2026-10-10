import { useState } from 'react'
import { investigationApi } from '../../investigation/api'
import {
  CATEGORY_LABELS, FINDING_STATUS_STYLES, OUTCOME_LABELS, OUTCOME_STYLES, count, sar,
} from '../../investigation/display'
import type {
  FinalizeWarning, Finding, IssueOutcome, OutcomeView, Reassessment,
} from '../../investigation/types'
import { PlusIcon } from '../Icons'
import { StateNotice } from '../StateNotice'
import { AddFindingModal } from './AddFindingModal'
import { Chip, EmptyState, Figure, Notice, Panel } from './primitives'

/**
 * The conclusion, not another analysis engine.
 *
 * What was here before repeated the investigation three more times: a table of
 * material issues, a "still open" list, a "resolved" list, a regulatory
 * summary and a reconciliation summary - each a further restatement of what
 * Analysis had already said, and none of them a decision.
 *
 * What is here now is the decision itself. Five states, the two that matter at
 * the top, and Confirm or Reject on each proposed finding.
 */
export function FindingsTab({
  caseId,
  auditPeriod,
  view,
  onRefresh,
  onGoToReport,
}: {
  caseId: string
  auditPeriod: { from: string; to: string }
  view: OutcomeView
  onRefresh: () => void
  /** Signing off is the moment the report exists, so it hands over to it. */
  onGoToReport: () => void
}) {
  const [busy, setBusy] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [confirming, setConfirming] = useState<FinalizeWarning[] | null>(null)
  const [note, setNote] = useState('')
  /** Open on nothing to write a new finding, on a finding to edit it. */
  const [composing, setComposing] = useState<{ editing?: Finding } | null>(null)

  const finalized = view.status === 'FINALIZED'

  /**
   * Freezes the outcome the report is built from.
   *
   * Warnings come back unacknowledged the first time so the auditor sees what
   * is outstanding before they sign. They never block - an audit may conclude
   * with evidence still missing, and what was outstanding is recorded.
   */
  async function finalize(acknowledge: boolean) {
    setBusy('finalize'); setError(null)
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
      // Signing off is the moment the report becomes possible, so this is where
      // the work goes next. Leaving the auditor on a screen whose only
      // remaining action is a link they have to notice is how a finished audit
      // sits unreported.
      onGoToReport()
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not finalize the investigation.')
    } finally {
      setBusy(null)
    }
  }

  async function decide(flagId: string, decision: 'CONFIRM_FINDING' | 'ACCEPT_EXPLANATION') {
    setBusy(flagId); setError(null)
    try {
      await investigationApi.recordDecision(
        caseId,
        flagId,
        decision,
        decision === 'CONFIRM_FINDING'
          ? 'Confirmed by the auditor from the findings screen.'
          : 'The explanation was accepted; not a finding.',
      )
      onRefresh()
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'The decision was not recorded.')
    } finally {
      setBusy(null)
    }
  }

  async function removeFinding(findingId: string) {
    setBusy(findingId); setError(null)
    try {
      await investigationApi.deleteFinding(caseId, findingId)
      onRefresh()
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'The finding was not removed.')
    } finally {
      setBusy(null)
    }
  }

  const outcomes = view.outcomes ?? []
  const added = view.findings.filter((finding) => finding.origin === 'AUDITOR_ADDED')
  // What each finding confirmed from an issue cites, by that issue.
  const rests = new Map(
    view.findings
      .filter((finding) => finding.flagId && finding.regulatoryReference)
      .map((finding) => [finding.flagId as string, finding.regulatoryReference]),
  )

  /**
   * The Critical exceptions still open. They block until the investigation
   * confirms a finding; after that they are the auditor's judgement to make,
   * like everything else on this panel - but they are not a footnote. A
   * six-figure exposure collapsed under a summary line is one nobody reads, so
   * it stays open on the panel while the softer warnings stay behind theirs.
   */
  const isCritical = (warning: FinalizeWarning) => warning.code === 'OPEN_CRITICAL_EXCEPTIONS'
  const carried = finalized ? undefined : view.warnings.find(isCritical)
  const softer = carried ? view.warnings.filter((warning) => !isCritical(warning)) : view.warnings

  /** The button is on the screen whether or not a round has ever been run. */
  const addButton = (
    <button type="button" className="btn-secondary py-1 text-xs" disabled={finalized}
            onClick={() => setComposing({})}>
      <PlusIcon /> Add finding
    </button>
  )

  const composer = composing ? (
    <AddFindingModal
      caseId={caseId}
      period={auditPeriod}
      editing={composing.editing}
      onSaved={onRefresh}
      onClose={() => setComposing(null)}
    />
  ) : null

  if (outcomes.length === 0 && view.findings.length === 0) {
    return (
      <>
        <EmptyState
          title="Nothing to conclude yet"
          message="Run the investigation and work the issues in Analysis. What needs a decision will appear here - and anything the audit found that no check raised, you can add yourself."
          action={addButton}
        />
        {composer}
      </>
    )
  }

  const proposed = outcomes.filter((row) => row.outcome === 'PROPOSED_FINDING')
  const confirmed = outcomes.filter((row) => row.outcome === 'CONFIRMED_FINDING')
  const outstanding = outcomes.filter((row) => row.outcome === 'OUTSTANDING_ISSUE')
  const cleared = outcomes.filter(
    (row) => row.outcome === 'CLEARED_ISSUE' || row.outcome === 'NO_FINDING',
  )

  return (
    <div className="space-y-5">
      {error ? <StateNotice tone="error" title="Could not record" message={error} /> : null}

      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-xs text-slate-500">
          The engine raises what it has rules for. Anything else the audit found is yours to record.
        </p>
        {addButton}
      </div>

      <section className="grid gap-px overflow-hidden rounded-xl border border-slate-200 bg-slate-200 sm:grid-cols-2">
        <div className="bg-white px-5 py-4">
          <p className="text-[11px] tracking-wide text-slate-500 uppercase">Confirmed findings</p>
          {/* Counted from the findings themselves rather than from the flag
              table beside them. Counting the confirmed flags read "0 findings,
              SAR 1,800 confirmed" the moment an auditor wrote one of their
              own, because the flag table has no row for a finding no check
              raised - and the figure below already included it. */}
          <p className="mt-1">
            <Figure value={count(view.counters.findings)} className="text-lg font-semibold" />
          </p>
          <p className="mt-0.5 text-[11px] text-slate-400">Only these reach the report.</p>
        </div>
        <div className="bg-white px-5 py-4">
          <p className="text-[11px] tracking-wide text-slate-500 uppercase">Confirmed VAT impact</p>
          <p className="mt-1">
            <Figure
              value={view.counters.confirmedVatImpact ? sar(view.counters.confirmedVatImpact) : '-'}
              className="text-lg font-semibold text-rose-700"
            />
          </p>
          <p className="mt-0.5 text-[11px] text-slate-400">
            {view.counters.confirmedVatImpact ? 'From confirmed findings only.' : 'Nothing confirmed yet.'}
          </p>
        </div>
      </section>

      <Bucket
        outcome="PROPOSED_FINDING"
        rows={proposed}
        blurb="The evidence looks sufficient for an adverse conclusion. Nothing here is a finding until you confirm it."
        busy={busy}
        onDecide={decide}
      />
      <Bucket
        outcome="CONFIRMED_FINDING"
        rows={confirmed}
        blurb="Confirmed by a named person. These are what the report is built from."
        rests={rests}
      />
      <Bucket
        outcome="OUTSTANDING_ISSUE"
        rows={outstanding}
        blurb="Evidence incomplete or insufficient. Further evidence required is a real outcome, and it does not open a third round."
      />
      <Bucket
        outcome="CLEARED_ISSUE"
        rows={cleared}
        blurb="Resolved or refuted, or put to a person who decided otherwise. Not findings."
      />

      <AuditorAdded
        findings={added}
        busy={busy}
        readOnly={finalized}
        onEdit={(finding) => setComposing({ editing: finding })}
        onRemove={(findingId) => void removeFinding(findingId)}
      />

      {/* Sign-off, then the report. Kept in this order because the report is
          drawn from the finalized outcome and never from live analysis. */}
      <Panel
        title={view.status === 'FINALIZED' ? 'Finalized' : 'Sign-off'}
        subtitle={view.statusLabel}
      >
        <div className="space-y-3 px-5 py-4">
          {view.blockers.length > 0 ? (
            <div className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-3">
              <p className="text-xs font-semibold text-rose-900">
                {view.blockers.length} thing(s) stand between this case and sign-off
              </p>
              <ul className="mt-1.5 space-y-1 text-xs text-rose-800">
                {view.blockers.map((blocker) => <li key={blocker.code}>· {blocker.message}</li>)}
              </ul>
            </div>
          ) : null}

          {carried ? (
            <div className="rounded-lg border border-amber-200 bg-amber-50 px-4 py-3">
              <p className="text-xs font-semibold text-amber-900">
                Signing off carries {count(carried.count)} open Critical exception(s)
              </p>
              <p className="mt-1 text-xs text-amber-800">{carried.message}</p>
            </div>
          ) : null}

          {softer.length > 0 ? (
            <details className="text-xs">
              <summary className="cursor-pointer text-slate-600">
                {softer.length} warning(s) - these never block, but are recorded
              </summary>
              <ul className="mt-1.5 space-y-1 text-slate-500">
                {softer.map((warning) => <li key={warning.code}>· {warning.message}</li>)}
              </ul>
            </details>
          ) : null}

          {confirming ? (
            <div className="rounded-lg border border-amber-300 bg-amber-50 px-4 py-3">
              <p className="text-sm font-semibold text-amber-900">Finalize with these outstanding?</p>
              <ul className="mt-1.5 space-y-1 text-xs text-amber-900/90">
                {confirming.map((warning) => <li key={warning.code}>· {warning.message}</li>)}
              </ul>
              <p className="mt-2 text-xs text-slate-600">
                They will be recorded against the finalized version as outstanding at finalization.
              </p>
              <div className="mt-3 flex flex-wrap gap-2">
                <button type="button" className="btn-primary py-1 text-xs" disabled={busy === 'finalize'}
                        onClick={() => void finalize(true)}>
                  {busy === 'finalize' ? 'Finalizing…' : 'Yes, finalize'}
                </button>
                <button type="button" className="btn-secondary py-1 text-xs"
                        onClick={() => setConfirming(null)}>
                  Keep working
                </button>
              </div>
            </div>
          ) : null}

          {finalized ? (
            <div className="flex flex-wrap items-center gap-3">
              <button type="button" className="btn-primary py-1 text-xs" onClick={onGoToReport}>
                Open the audit report
              </button>
              <span className="text-xs text-slate-500">
                Finalized by {view.finalizedBy}. The report on the next tab is built from this version.
              </span>
            </div>
          ) : (
            <div className="space-y-2">
              <label className="block">
                <span className="text-[11px] font-medium text-slate-600">
                  A note for the record (optional)
                </span>
                <input value={note} onChange={(event) => setNote(event.target.value)}
                       placeholder="Anything the next reader should know."
                       className="field-input mt-1 text-sm" />
              </label>
              <button type="button" className="btn-primary py-1 text-xs"
                      disabled={busy === 'finalize' || view.blockers.length > 0 || confirming !== null}
                      onClick={() => void finalize(false)}>
                {busy === 'finalize' ? 'Finalizing…' : 'Finalize the investigation'}
              </button>
              <p className="text-xs text-slate-500">
                The Report tab fills in once this is done - a report drawn from live analysis would
                carry issues nobody has decided on.
              </p>
            </div>
          )}
        </div>
      </Panel>

      <Notice>
        Only findings a person confirmed reach the report. An outstanding issue is a question nobody has
        answered, and never becomes an adjustment on its own.
      </Notice>

      {composer}
    </div>
  )
}

/**
 * The findings the auditor wrote, kept visibly apart from the engine's.
 *
 * Apart, rather than mixed in, and the label is the reason. A confirmed finding
 * has a rule, a population and a measured figure standing behind it; one of
 * these has the auditor's judgement. Both are legitimate and only one is a
 * measurement, and a screen that rendered them identically would let a reader
 * take the second for the first.
 */
function AuditorAdded({
  findings, busy, readOnly, onEdit, onRemove,
}: {
  findings: Finding[]
  busy: string | null
  readOnly: boolean
  onEdit: (finding: Finding) => void
  onRemove: (findingId: string) => void
}) {
  if (findings.length === 0) return null

  return (
    <Panel
      title={`Auditor added (${findings.length})`}
      subtitle="Found during the audit, not by a check. Only the ones marked Confirmed reach the report."
    >
      <ul className="divide-y divide-slate-100">
        {findings.map((finding) => (
          <li key={finding.id} className="px-5 py-3">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-sm font-medium text-slate-900">{finding.title}</span>
                  <Chip label="Auditor added" tone="bg-sky-50 text-sky-800 ring-sky-200" />
                  <Chip
                    label={finding.statusLabel}
                    tone={FINDING_STATUS_STYLES[finding.status] ?? 'bg-slate-100 text-slate-600 ring-slate-300'}
                  />
                  {finding.category ? (
                    <span className="text-[11px] text-slate-500">
                      {CATEGORY_LABELS[finding.category] ?? finding.category}
                    </span>
                  ) : null}
                </div>
                <p className="mt-1 text-xs text-slate-600">{finding.statement}</p>
                <p className="mt-1 text-[11px] text-slate-400">
                  {finding.createdBy ? `Recorded by ${finding.createdBy}` : 'Recorded by the auditor'}
                  {finding.periodFrom && finding.periodTo
                    ? ` · ${finding.periodFrom} to ${finding.periodTo}`
                    : ''}
                  {finding.relatedReference ? ` · ${finding.relatedReference}` : ''}
                </p>
                {finding.regulatoryReference ? (
                  <p className="mt-1 text-[11px] text-slate-500">
                    <span className="font-medium text-slate-600">Rests on:</span> {finding.regulatoryReference}
                  </p>
                ) : null}
                {finding.supportingEvidence.length > 0 || finding.attachments.length > 0 ? (
                  <p className="mt-1 text-[11px] text-slate-500">
                    Evidence:{' '}
                    {[
                      ...finding.supportingEvidence,
                      ...finding.attachments.map((attachment) => attachment.filename),
                    ].join(', ')}
                  </p>
                ) : null}
              </div>
              <div className="shrink-0 text-right">
                <p className="text-[11px] text-slate-500">VAT affected</p>
                <Figure value={sar(finding.vatImpact)} className="text-xs" />
              </div>
            </div>

            {readOnly ? null : (
              <div className="mt-2.5 flex flex-wrap gap-2">
                <button type="button" className="btn-secondary py-1 text-xs"
                        disabled={busy === finding.id}
                        onClick={() => onEdit(finding)}>
                  Edit
                </button>
                <button type="button" className="btn-secondary py-1 text-xs"
                        disabled={busy === finding.id}
                        onClick={() => onRemove(finding.id)}>
                  Remove
                </button>
              </div>
            )}
          </li>
        ))}
      </ul>
    </Panel>
  )
}

/** No citations, for a bucket whose rows are not findings. Module-level so it
 *  is one object rather than a new one on every render. */
const NO_CITATIONS = new Map<string, string>()

function Bucket({
  outcome, rows, blurb, busy, onDecide, rests = NO_CITATIONS,
}: {
  outcome: IssueOutcome
  rows: Reassessment[]
  blurb: string
  busy?: string | null
  onDecide?: (flagId: string, decision: 'CONFIRM_FINDING' | 'ACCEPT_EXPLANATION') => void
  /**
   * What each confirmed finding rests on, by the issue it was confirmed from:
   * the article, where one is recorded. A finding is named by the law it
   * rests on - never by the rule or check that raised it.
   */
  rests?: Map<string, string>
}) {
  if (rows.length === 0) return null

  return (
    <Panel title={`${OUTCOME_LABELS[outcome]} (${rows.length})`} subtitle={blurb}>
      <ul className="divide-y divide-slate-100">
        {rows.map((row) => (
          <li key={row.flagId} className="px-5 py-3">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-sm font-medium text-slate-900">{row.title}</span>
                  <Chip label={OUTCOME_LABELS[row.outcome]} tone={OUTCOME_STYLES[row.outcome]} />
                  {row.settledByAuditor && row.decidedBy ? (
                    <span className="text-[11px] text-slate-500">by {row.decidedBy}</span>
                  ) : null}
                </div>
                {row.whatChanged ? (
                  <p className="mt-1 text-xs text-slate-600">{row.whatChanged}</p>
                ) : null}
                {rests.get(row.flagId) ? (
                  <p className="mt-1 text-[11px] text-slate-500">
                    <span className="font-medium text-slate-600">Rests on:</span> {rests.get(row.flagId)}
                  </p>
                ) : null}
                {row.stillMissing.length > 0 ? (
                  <p className="mt-1 text-xs text-amber-800">
                    {row.stillMissing.length} requested transaction(s) still not covered.
                  </p>
                ) : null}
              </div>
              <div className="shrink-0 text-right">
                <p className="text-[11px] text-slate-500">Amount</p>
                <Figure value={sar(row.amountAfter)} className="text-xs" />
              </div>
            </div>

            {onDecide ? (
              <div className="mt-2.5 flex flex-wrap gap-2">
                <button type="button" className="btn-primary py-1 text-xs"
                        disabled={busy === row.flagId}
                        onClick={() => onDecide(row.flagId, 'CONFIRM_FINDING')}>
                  Confirm as a finding
                </button>
                <button type="button" className="btn-secondary py-1 text-xs"
                        disabled={busy === row.flagId}
                        onClick={() => onDecide(row.flagId, 'ACCEPT_EXPLANATION')}>
                  Reject - not a finding
                </button>
              </div>
            ) : null}
          </li>
        ))}
      </ul>
    </Panel>
  )
}
