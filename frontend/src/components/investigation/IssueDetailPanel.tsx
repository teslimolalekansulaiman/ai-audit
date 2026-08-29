import { useCallback, useEffect, useState } from 'react'
import { useModalDismiss } from '../../hooks/useModalDismiss'
import { investigationApi } from '../../investigation/api'
import {
  APPLICABILITY_LABELS, OUTCOME_LABELS, OUTCOME_STYLES, RULE_STATUS_STYLES,
  SEVERITY_STYLES, count, groupDigits, humanise, sar,
} from '../../investigation/display'
import type {
  AuditorDecisionKind, FlagDetail, FlagRow, Reassessment, Recommendation,
} from '../../investigation/types'
import { CloseIcon, SparkIcon } from '../Icons'
import { StateNotice } from '../StateNotice'
import { Chip, Figure, ModelText } from './primitives'

/**
 * One issue, opened beside the list rather than inside it.
 *
 * An issue carries a dozen sections - the figures, the transactions, the
 * assessment, the evidence, the regulation, the checks underneath. Expanded in
 * place they pushed every other issue off the screen, so an auditor comparing
 * two of them lost the list while reading one. A panel keeps the list where it
 * was and gives the detail the whole right-hand side.
 *
 * It also ends where the auditor's work ends: with the decision. Reading the
 * evidence and recording what it amounts to are one action, and sending someone
 * to another tab to say "yes, that is a finding" is how a screen full of
 * carefully assembled evidence produces nothing.
 */
export function IssueDetailPanel({
  caseId,
  round,
  flag,
  reassessment,
  requests,
  onClose,
  onAskAi,
  onDecided,
}: {
  caseId: string
  round: number | null
  flag: FlagRow
  reassessment?: Reassessment
  requests: Recommendation[]
  onClose: () => void
  onAskAi: (question: string) => void
  onDecided: () => void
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
        if (!cancelled) setError(cause instanceof Error ? cause.message : 'Could not load this issue.')
      })
    return () => { cancelled = true }
  }, [caseId, flag.flagId, round])

  const ask = useCallback(
    () => onAskAi(`Explain the issue "${flag.title}" on this case: what was detected, and what would settle it?`),
    [onAskAi, flag.title],
  )

  const outcome = reassessment?.outcome

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-slate-900/40 backdrop-blur-sm">
      <div className="absolute inset-0" onClick={onClose} aria-hidden="true" />
      <aside
        role="dialog"
        aria-modal="true"
        aria-label={flag.title}
        className="relative flex h-full w-full max-w-2xl flex-col overflow-y-auto bg-slate-50 shadow-2xl"
      >
        <header className="sticky top-0 z-10 border-b border-slate-200 bg-white px-6 py-4">
          <div className="flex items-start justify-between gap-4">
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-2">
                <Chip label={humanise(flag.severity)} tone={SEVERITY_STYLES[flag.severity]} />
                {outcome ? (
                  <Chip
                    label={OUTCOME_LABELS[outcome]}
                    tone={OUTCOME_STYLES[outcome]}
                    title={
                      reassessment?.settledByAuditor
                        ? `Decided by ${reassessment.decidedBy || 'the auditor'}`
                        : 'The system’s reading. Not a decision.'
                    }
                  />
                ) : null}
              </div>
              <h2 className="mt-1.5 text-base font-semibold text-slate-900">{flag.title}</h2>
              <p className="mt-1 text-sm text-slate-600">{flag.observation}</p>
            </div>
            <button
              type="button"
              onClick={onClose}
              aria-label="Close"
              className="shrink-0 rounded-lg p-1 text-slate-400 transition hover:bg-slate-100 hover:text-slate-700"
            >
              <CloseIcon />
            </button>
          </div>

          <dl className="mt-3 flex flex-wrap gap-x-6 gap-y-1">
            <div>
              <dt className="text-[10px] tracking-wide text-slate-500 uppercase">Amount affected</dt>
              <dd><Figure value={sar(flag.amountAffected)} /></dd>
            </div>
            <div>
              <dt className="text-[10px] tracking-wide text-slate-500 uppercase">VAT impact</dt>
              <dd>
                {flag.vatImpact
                  ? <Figure value={sar(flag.vatImpact)} className="text-rose-700" />
                  : <span className="text-[11px] text-slate-400 italic">not calculable</span>}
              </dd>
            </div>
            <div>
              <dt className="text-[10px] tracking-wide text-slate-500 uppercase">Records</dt>
              <dd><Figure value={count(flag.recordsAffected)} /></dd>
            </div>
          </dl>

          <button
            type="button"
            onClick={ask}
            className="mt-2.5 flex items-center gap-1.5 text-xs text-slate-500 transition hover:text-brand-700"
          >
            <SparkIcon className="h-3.5 w-3.5" />
            Ask AI about this issue
          </button>
        </header>

        <div className="flex-1 space-y-4 px-6 py-5">
          {error ? <StateNotice tone="error" title="Could not load" message={error} /> : null}
          {!detail && !error ? (
            <StateNotice tone="loading" title="Loading" message="Fetching the detail for this issue." />
          ) : null}

          {detail ? (
            <>
              {reassessment && !reassessment.firstSeen && reassessment.whatChanged ? (
                <Section title={`Since round ${flag.roundNumber - 1}`}>{reassessment.whatChanged}</Section>
              ) : null}

              <Section title="Why it matters">{detail.whyFlagged}</Section>
              <Section title="Recommended next step">{detail.recommendedStep}</Section>

              {detail.reconciliation ? (
                <Section title="The reconciliation behind it">
                  <dl className="grid grid-cols-3 gap-3">
                    <Stat label="Declared" value={sar(detail.reconciliation.declared)} />
                    <Stat label="Reconstructed" value={sar(detail.reconciliation.reconstructed)} />
                    <Stat label="Unexplained" value={sar(detail.reconciliation.unexplained)} emphasis />
                  </dl>
                </Section>
              ) : null}

              {detail.exceptions.length > 0 ? (
                <Section title={`Affected transactions (${detail.exceptions.length} shown)`}>
                  <div className="overflow-x-auto rounded-lg border border-slate-200 bg-white">
                    <table className="w-full min-w-[480px] text-left text-xs">
                      <thead className="bg-slate-50 text-[10px] tracking-wide text-slate-500 uppercase">
                        <tr>
                          <th className="px-3 py-1.5 font-medium">Reference</th>
                          <th className="px-3 py-1.5 text-right font-medium">Amount</th>
                          <th className="px-3 py-1.5 font-medium">What was measured</th>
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
                                .map(([key, value]) => `${humanise(key)}: ${groupDigits(String(value))}`)
                                .join(' · ')}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </Section>
              ) : null}

              {/* The model's reading, marked as a hypothesis and carrying no
                  model name or prompt version - neither means anything to an
                  auditor, and both are kept in the record regardless. */}
              {detail.narratives.length > 0 ? (
                <Section
                  title="Assessment"
                  badge={<Chip label="A hypothesis, not a conclusion" tone="bg-violet-50 text-violet-700 ring-violet-200" />}
                >
                  {detail.narratives.map((narrative, index) => (
                    <ModelText key={index} content={narrative.content} />
                  ))}
                </Section>
              ) : null}

              <div className="grid gap-4 sm:grid-cols-2">
                <Section title="Evidence held">
                  <ul className="space-y-1">
                    {detail.evidenceAvailable.length === 0
                      ? <li className="text-slate-400">Nothing recorded.</li>
                      : detail.evidenceAvailable.map((item, index) => <li key={index}>· {item}</li>)}
                  </ul>
                </Section>
                <Section title="Evidence missing">
                  <ul className="space-y-1">
                    {detail.evidenceMissing.length === 0
                      ? <li className="text-slate-400">Nothing outstanding.</li>
                      : detail.evidenceMissing.map((item, index) => <li key={index}>· {item}</li>)}
                  </ul>
                </Section>
              </div>

              {reassessment && reassessment.stillMissing.length > 0 ? (
                <Section title="Requested and not covered">
                  <p className="font-mono text-[11px] text-amber-800">
                    {reassessment.stillMissing.slice(0, 12).join(', ')}
                    {reassessment.stillMissing.length > 12
                      ? ` +${reassessment.stillMissing.length - 12} more` : ''}
                  </p>
                </Section>
              ) : null}

              {detail.citations.length > 0 ? (
                <Section
                  title="Relevant regulation"
                  badge={<Chip label="Retrieved, not recalled" tone="bg-sky-50 text-sky-700 ring-sky-200" />}
                >
                  {detail.citations.map((citation, index) => (
                    <div key={index} className="mb-3 last:mb-0">
                      <p className="flex flex-wrap items-center gap-2">
                        <span className="text-xs font-medium text-slate-800">{citation.article}</span>
                        <Chip
                          label={APPLICABILITY_LABELS[citation.applicability] ?? humanise(citation.applicability)}
                          tone="bg-slate-100 text-slate-600 ring-slate-200"
                        />
                      </p>
                      <p className="mt-1 leading-relaxed text-slate-600">{citation.extract}</p>
                      {/* The corpus's own identifier leads the provenance line: it
                          is what an auditor quotes to send somebody to the passage,
                          and it survives re-ingestion when the rest does not. */}
                      <p className="mt-1 text-[10px] text-slate-400">
                        {citation.citationId ? (
                          <span className="mr-2 rounded bg-slate-100 px-1 py-0.5 font-mono text-slate-500">
                            {citation.citationId}
                          </span>
                        ) : null}
                        {[citation.sourceDocument, citation.corpusVersion,
                          citation.language ? citation.language.toUpperCase() : '',
                          citation.paragraph ? `¶ ${citation.paragraph}` : '']
                          .filter(Boolean).join(' · ')}
                      </p>
                    </div>
                  ))}
                </Section>
              ) : null}

              {requests.length > 0 ? (
                <Section title="Evidence requested to settle this">
                  <ul className="space-y-1">
                    {requests.map((request) => (
                      <li key={request.id}>· {request.kindLabel} — {request.proves}</li>
                    ))}
                  </ul>
                </Section>
              ) : null}

              {/* Rule identifiers last, and only here. They are how a finding
                  traces back to the rule specification, which is traceability
                  rather than something an auditor reads to decide. */}
              <Section title={`Checks behind this issue (${detail.supporting.length})`}>
                <ul className="space-y-1.5">
                  {detail.supporting.map((rule) => (
                    <li key={rule.ruleCode} className="flex flex-wrap items-center gap-2">
                      <span className="font-mono text-[10px] text-slate-400">{rule.ruleCode}</span>
                      <Chip label={humanise(rule.status)} tone={RULE_STATUS_STYLES[rule.status]} />
                      <span className="text-slate-600">{rule.summary}</span>
                    </li>
                  ))}
                </ul>
              </Section>
            </>
          ) : null}
        </div>

        <Decision
          caseId={caseId}
          flag={flag}
          reassessment={reassessment}
          onDecided={onDecided}
        />
      </aside>
    </div>
  )
}

/**
 * The decision, at the foot of the evidence it rests on.
 *
 * Sticky, because the evidence above it is long and the auditor should not have
 * to remember where the buttons were. Only these two record anything: the
 * system's own reading is advisory everywhere it appears, and a finding exists
 * because a person said so.
 */
function Decision({
  caseId, flag, reassessment, onDecided,
}: {
  caseId: string
  flag: FlagRow
  reassessment?: Reassessment
  onDecided: () => void
}) {
  const [busy, setBusy] = useState<AuditorDecisionKind | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [rationale, setRationale] = useState('')

  const settled = reassessment?.settledByAuditor ?? false

  async function decide(decision: AuditorDecisionKind) {
    setBusy(decision); setError(null)
    try {
      await investigationApi.recordDecision(
        caseId,
        flag.flagId,
        decision,
        // The auditor's own words where they gave any. The fallback states what
        // happened and claims no reasoning nobody offered.
        rationale.trim()
          || (decision === 'CONFIRM_FINDING'
            ? 'Confirmed by the auditor from the issue detail, with no further reason recorded.'
            : 'The explanation was accepted by the auditor, with no further reason recorded.'),
      )
      onDecided()
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'The decision was not recorded.')
    } finally {
      setBusy(null)
    }
  }

  return (
    <div className="sticky bottom-0 border-t border-slate-200 bg-white px-6 py-4">
      {error ? (
        <p className="mb-2 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800">
          {error}
        </p>
      ) : null}

      {settled ? (
        <p className="mb-2 text-xs text-slate-600">
          Decided by {reassessment?.decidedBy || 'the auditor'}
          {reassessment?.outcome ? ` — ${OUTCOME_LABELS[reassessment.outcome].toLowerCase()}` : ''}.
          Deciding again replaces it.
        </p>
      ) : (
        <p className="mb-2 text-xs text-slate-600">
          Nothing above is a finding until you say so. Whichever you choose is recorded against your
          name and carries into the report.
        </p>
      )}

      <label className="block">
        <span className="sr-only">Why</span>
        <input
          value={rationale}
          onChange={(event) => setRationale(event.target.value)}
          placeholder="Why (optional, recorded with the decision)"
          className="field-input text-sm"
        />
      </label>

      <div className="mt-2.5 flex flex-wrap gap-2">
        <button
          type="button"
          className="btn-primary py-1.5 text-xs"
          disabled={busy !== null}
          onClick={() => void decide('CONFIRM_FINDING')}
        >
          {busy === 'CONFIRM_FINDING' ? 'Recording…' : 'Confirm as a finding'}
        </button>
        <button
          type="button"
          className="btn-secondary py-1.5 text-xs"
          disabled={busy !== null}
          onClick={() => void decide('ACCEPT_EXPLANATION')}
        >
          {busy === 'ACCEPT_EXPLANATION' ? 'Recording…' : 'Not a finding'}
        </button>
      </div>
    </div>
  )
}

function Section({
  title, badge, children,
}: { title: string; badge?: React.ReactNode; children: React.ReactNode }) {
  return (
    <section>
      <div className="flex flex-wrap items-center gap-2">
        <h4 className="text-[11px] font-semibold tracking-wide text-slate-500 uppercase">{title}</h4>
        {badge}
      </div>
      <div className="mt-1 text-xs leading-relaxed text-slate-700">{children}</div>
    </section>
  )
}

function Stat({ label, value, emphasis }: { label: string; value: string; emphasis?: boolean }) {
  return (
    <div>
      <dt className="text-[10px] tracking-wide text-slate-500 uppercase">{label}</dt>
      <dd><Figure value={value} className={emphasis ? 'text-rose-700' : ''} /></dd>
    </div>
  )
}
