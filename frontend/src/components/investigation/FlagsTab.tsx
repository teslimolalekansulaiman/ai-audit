import { useEffect, useState } from 'react'
import { investigationApi } from '../../investigation/api'
import {
  EVIDENCE_STATUS_LABELS, FLAG_STATUS_STYLES, OUTCOME_LABELS, OUTCOME_STYLES,
  RULE_STATUS_STYLES, SEVERITY_STYLES, TRANSITION_STYLES, count, humanise, sar,
} from '../../investigation/display'
import type { FlagDetail, FlagRow, FlagsView, Reassessment } from '../../investigation/types'
import { CloseIcon } from '../Icons'
import { useModalDismiss } from '../../hooks/useModalDismiss'
import { StateNotice } from '../StateNotice'
import { Chip, EmptyState, Figure, ModelText } from './primitives'

export function FlagsTab({
  caseId,
  round,
  view,
  onGoToEvidence,
}: {
  caseId: string
  round: number | null
  view: FlagsView
  onGoToEvidence: () => void
}) {
  const [selected, setSelected] = useState<FlagRow | null>(null)
  const [openOnly, setOpenOnly] = useState(false)

  if (view.flags.length === 0) {
    return (
      <EmptyState
        title="No flags raised"
        message="Nothing in this round needed the auditor's attention. That is a result, not an error."
      />
    )
  }

  const visible = openOnly
    ? view.flags.filter((flag) => !['RESOLVED', 'NOT_APPLICABLE'].includes(flag.status))
    : view.flags
  const reassessed = new Map((view.reassessments ?? []).map((r) => [r.flagId, r]))

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap gap-1.5">
          {(['CRITICAL', 'HIGH', 'MEDIUM', 'LOW', 'INFO'] as const).map((severity) =>
            view.counts[severity] ? (
              <Chip key={severity} label={`${view.counts[severity]} ${humanise(severity)}`} tone={SEVERITY_STYLES[severity]} />
            ) : null,
          )}
        </div>
        <label className="flex items-center gap-2 text-xs text-slate-600">
          <input type="checkbox" checked={openOnly} onChange={(event) => setOpenOnly(event.target.checked)} />
          Open only
        </label>
      </div>

      <ul className="space-y-2">
        {visible.map((flag) => (
          <li key={flag.flagId}>
            <button
              type="button"
              onClick={() => setSelected(flag)}
              className={`w-full rounded-xl border bg-white px-4 py-3 text-left transition hover:border-slate-300 hover:shadow-sm ${
                selected?.flagId === flag.flagId ? 'border-brand-600 ring-1 ring-brand-600/20' : 'border-slate-200'
              }`}
            >
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <Chip label={humanise(flag.severity)} tone={SEVERITY_STYLES[flag.severity]} />
                    <span className="text-sm font-medium text-slate-900">{flag.title}</span>
                  </div>
                  <div className="mt-1.5 flex flex-wrap items-center gap-2">
                    {reassessed.get(flag.flagId) ? (
                      <OutcomeChip reassessment={reassessed.get(flag.flagId)!} />
                    ) : null}
                    <Chip label={humanise(flag.status)} tone={FLAG_STATUS_STYLES[flag.status]} />
                    <Chip label={humanise(flag.transition)} tone={TRANSITION_STYLES[flag.transition]} />
                    <span className="text-[11px] text-slate-500">
                      {EVIDENCE_STATUS_LABELS[flag.evidenceStatus]} · {count(flag.recordsAffected)} record(s) ·{' '}
                      {flag.supportingRules} rule(s) · raised R{flag.firstRaisedRound}
                    </span>
                  </div>
                  {flag.explainedAmount ? (
                    <p className="mt-1 text-[11px] text-brand-700">
                      Explained by evidence: SAR {sar(flag.explainedAmount)}
                    </p>
                  ) : null}
                  <WhatChanged reassessment={reassessed.get(flag.flagId)} />
                </div>
                <div className="shrink-0 text-right">
                  <p className="text-[11px] text-slate-500">Amount affected</p>
                  <Figure value={sar(flag.amountAffected)} />
                  <p className="mt-1 text-[11px] text-slate-500">Potential VAT impact</p>
                  {flag.vatImpact ? (
                    <Figure value={sar(flag.vatImpact)} className="text-rose-700" />
                  ) : (
                    <span className="text-[11px] text-slate-400 italic">not calculable</span>
                  )}
                </div>
              </div>
            </button>
          </li>
        ))}
      </ul>

      {selected ? (
        <FlagPanel
          key={selected.flagId}
          caseId={caseId}
          round={round}
          flag={selected}
          onClose={() => setSelected(null)}
          onGoToEvidence={onGoToEvidence}
        />
      ) : null}
    </div>
  )
}

/**
 * Where the issue stands, and whether a person put it there.
 *
 * The two an auditor alone can reach are drawn solid rather than tinted. An
 * engine proposing a finding and a person confirming one are different claims,
 * and a screen that renders them the same way is the screen on which somebody
 * signs off a number nobody decided.
 */
function OutcomeChip({ reassessment }: { reassessment: Reassessment }) {
  return (
    <Chip
      label={OUTCOME_LABELS[reassessment.outcome]}
      tone={OUTCOME_STYLES[reassessment.outcome]}
      title={
        reassessment.settledByAuditor
          ? `Decided by ${reassessment.decidedBy || 'the auditor'}`
          : 'The engine\u2019s reading. Not a decision.'
      }
    />
  )
}

/**
 * What the round before this one said, against what this one says.
 *
 * Nothing here is shown in round 1: there is no previous round to differ from,
 * and a delta against nothing reads as a delta of zero.
 */
function WhatChanged({ reassessment }: { reassessment: Reassessment | undefined }) {
  if (!reassessment || reassessment.firstSeen || !reassessment.whatChanged) return null

  const missing = reassessment.stillMissing ?? []
  return (
    <div className="mt-1.5 rounded-md bg-slate-50 px-2.5 py-1.5">
      <p className="text-[11px] text-slate-500">
        Since round 1
        {reassessment.previousStatus ? ` (${humanise(reassessment.previousStatus).toLowerCase()})` : ''}
      </p>
      <p className="mt-0.5 text-[11px] text-slate-700">{reassessment.whatChanged}</p>
      {missing.length > 0 ? (
        <p className="mt-1 font-mono text-[10px] text-amber-800">
          Still not covered: {missing.slice(0, 6).join(', ')}
          {missing.length > 6 ? ` +${missing.length - 6} more` : ''}
        </p>
      ) : null}
    </div>
  )
}

function FlagPanel({
  caseId, round, flag, onClose, onGoToEvidence,
}: {
  caseId: string; round: number | null; flag: FlagRow; onClose: () => void; onGoToEvidence: () => void
}) {
  const [detail, setDetail] = useState<FlagDetail | null>(null)
  const [error, setError] = useState<string | null>(null)
  useModalDismiss(onClose)

  useEffect(() => {
    let cancelled = false
    investigationApi
      .flagDetail(caseId, flag.flagId, round)
      .then((value) => { if (!cancelled) setDetail(value) })
      .catch((cause: unknown) => {
        if (!cancelled) setError(cause instanceof Error ? cause.message : 'Could not load the flag.')
      })
    return () => { cancelled = true }
  }, [caseId, flag.flagId, round])

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-slate-900/40 backdrop-blur-sm">
      <div className="absolute inset-0" onClick={onClose} aria-hidden="true" />
      <aside
        role="dialog"
        aria-modal="true"
        aria-label={flag.title}
        className="relative flex h-full w-full max-w-2xl flex-col overflow-y-auto bg-slate-50 shadow-2xl"
      >
        <header className="sticky top-0 z-10 flex items-start justify-between gap-4 border-b border-slate-200 bg-white px-6 py-4">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <Chip label={humanise(flag.severity)} tone={SEVERITY_STYLES[flag.severity]} />
              <Chip label={humanise(flag.status)} tone={FLAG_STATUS_STYLES[flag.status]} />
            </div>
            <h2 className="mt-1.5 text-lg font-semibold text-slate-900">{flag.title}</h2>
            <p className="font-mono text-[11px] text-slate-500">{flag.flagCode}</p>
          </div>
          <button type="button" onClick={onClose} aria-label="Close"
                  className="rounded-lg p-2 text-slate-500 transition hover:bg-slate-100">
            <CloseIcon />
          </button>
        </header>

        <div className="space-y-4 px-6 py-5">
          {error ? <StateNotice tone="error" title="Could not load" message={error} /> : null}
          {!detail && !error ? (
            <StateNotice tone="loading" title="Loading flag" message="Fetching the detail for this flag." />
          ) : null}

          {detail ? (
            <>
              <Block title="Observation">{detail.observation}</Block>
              <Block title="Why it was flagged">{detail.whyFlagged}</Block>

              {detail.reconciliation ? (
                <Block title="Reconciliation">
                  <dl className="grid grid-cols-3 gap-3 text-sm">
                    <Stat label="Declared" value={sar(detail.reconciliation.declared)} />
                    <Stat label="Reconstructed" value={sar(detail.reconciliation.reconstructed)} />
                    <Stat label="Unexplained" value={sar(detail.reconciliation.unexplained)} emphasis />
                  </dl>
                </Block>
              ) : null}

              <Block title="Potential VAT impact">
                {flag.vatImpact ? (
                  <p className="text-sm text-slate-800">
                    SAR <Figure value={sar(flag.vatImpact)} /> across {count(flag.recordsAffected)} record(s).
                  </p>
                ) : (
                  <p className="text-sm text-slate-500 italic">
                    Not calculable from the evidence available. An impact would only arise if the treatment
                    turns out to be wrong, which nothing has yet shown.
                  </p>
                )}
              </Block>

              <Block title={`Supporting checks (${detail.supporting.length})`}>
                <ul className="space-y-1.5">
                  {detail.supporting.map((rule) => (
                    <li key={rule.ruleCode} className="flex flex-wrap items-center gap-2 text-xs">
                      <span className="font-mono text-[11px] text-slate-500">{rule.ruleCode}</span>
                      <Chip label={humanise(rule.status)} tone={RULE_STATUS_STYLES[rule.status]} />
                      <span className="text-slate-600">{rule.summary}</span>
                    </li>
                  ))}
                </ul>
              </Block>

              {detail.exceptions.length > 0 ? (
                <Block title={`Affected transactions (showing ${detail.exceptions.length})`}>
                  <div className="overflow-x-auto rounded-lg border border-slate-200">
                    <table className="w-full min-w-[520px] text-left text-xs">
                      <thead className="bg-slate-50 text-[11px] tracking-wide text-slate-500 uppercase">
                        <tr>
                          <th className="px-3 py-2 font-medium">Reference</th>
                          <th className="px-3 py-2 text-right font-medium">Amount</th>
                          <th className="px-3 py-2 font-medium">Detail</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {detail.exceptions.slice(0, 20).map((row, index) => (
                          <tr key={`${row.reference}-${index}`}>
                            <td className="px-3 py-1.5 font-mono text-[11px] text-slate-700">{row.reference}</td>
                            <td className="px-3 py-1.5 text-right font-mono tabular-nums text-slate-700">
                              {sar(row.amount)}
                            </td>
                            <td className="px-3 py-1.5 text-slate-500">
                              {Object.entries(row.computed).slice(0, 3)
                                .map(([key, value]) => `${humanise(key)}: ${value}`).join(' · ')}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </Block>
              ) : null}

              {detail.narratives.length > 0 ? (
                <Block
                  title="Possible explanations"
                  badge={<Chip label="AI hypothesis — not a conclusion" tone="bg-violet-50 text-violet-700 ring-violet-200" />}
                >
                  {detail.narratives.map((narrative, index) => (
                    <div key={index}>
                      <ModelText content={narrative.content} />
                      <p className="mt-2 text-[10px] text-slate-400">
                        {narrative.target} · {narrative.model} · prompt v{narrative.promptVersion}
                      </p>
                    </div>
                  ))}
                </Block>
              ) : null}

              <div className="grid gap-4 sm:grid-cols-2">
                <Block title="Evidence available">
                  <ul className="space-y-1 text-xs text-slate-600">
                    {detail.evidenceAvailable.map((item, index) => <li key={index}>· {item}</li>)}
                  </ul>
                </Block>
                <Block title="Evidence missing">
                  <ul className="space-y-1 text-xs text-slate-600">
                    {detail.evidenceMissing.length === 0
                      ? <li className="text-slate-400">Nothing outstanding.</li>
                      : detail.evidenceMissing.map((item, index) => <li key={index}>· {item}</li>)}
                  </ul>
                </Block>
              </div>

              <Block title="Recommended next step">{detail.recommendedStep}</Block>

              {detail.citations.length > 0 ? (
                <Block
                  title="Potential regulation"
                  badge={<Chip label="Retrieved from corpus" tone="bg-sky-50 text-sky-700 ring-sky-200" />}
                >
                  {detail.citations.map((citation, index) => (
                    <div key={index} className="mb-3 last:mb-0">
                      <p className="text-xs font-medium text-slate-800">{citation.article}</p>
                      <p className="mt-0.5 text-xs text-slate-600">{citation.extract}</p>
                      <p className="mt-1 text-[10px] text-slate-400">
                        {citation.sourceDocument} · {humanise(citation.applicability)} · {citation.corpusName}
                      </p>
                    </div>
                  ))}
                </Block>
              ) : null}

              <button type="button" onClick={onGoToEvidence} className="btn-primary w-full">
                Review evidence recommendations for this flag
              </button>
            </>
          ) : null}
        </div>
      </aside>
    </div>
  )
}

function Block({ title, badge, children }: { title: string; badge?: React.ReactNode; children: React.ReactNode }) {
  return (
    <section className="rounded-xl border border-slate-200 bg-white px-5 py-4">
      <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-xs font-semibold tracking-wide text-slate-500 uppercase">{title}</h3>
        {badge}
      </div>
      <div className="text-sm text-slate-700">{children}</div>
    </section>
  )
}

function Stat({ label, value, emphasis }: { label: string; value: string; emphasis?: boolean }) {
  return (
    <div>
      <dt className="text-[11px] text-slate-500">{label}</dt>
      <dd className={`font-mono text-sm tabular-nums ${emphasis ? 'font-semibold text-rose-700' : 'text-slate-800'}`}>
        {value}
      </dd>
    </div>
  )
}
