import { useCallback, useEffect, useState } from 'react'
import { investigationApi } from '../../investigation/api'
import {
  APPLICABILITY_LABELS, OUTCOME_LABELS, OUTCOME_STYLES, RULE_STATUS_STYLES,
  SEVERITY_STYLES, count, groupDigits, humanise, sar,
} from '../../investigation/display'
import type { FlagDetail, FlagRow, Reassessment, Recommendation } from '../../investigation/types'
import { ChevronIcon, SparkIcon } from '../Icons'
import { StateNotice } from '../StateNotice'
import { Chip, Figure, ModelText } from './primitives'

/**
 * One issue, told once and told whole.
 *
 * It used to take four screens. The flag sat on Audit Flags, the model's
 * reading of it on AI Investigation, the regulation on Tax & Regulatory
 * Analysis, and the same issue again on Investigation Outcome - so an auditor
 * assembled the story by navigating, and no single page ever held it.
 *
 * Collapsed, this answers the four questions that decide whether to open it at
 * all: what was found, how much is at stake, where it stands, and what to do
 * next. Everything else - the transactions, the model's hypothesis, the
 * regulation, the rules underneath, what changed since the last round - is one
 * click away and none of it is gone.
 *
 * The detail is fetched when the card opens rather than with the list. Twelve
 * issues on a case is twelve requests nobody asked for, and the auditor opens
 * two of them.
 */
export function IssueCard({
  caseId,
  round,
  flag,
  reassessment,
  requests,
  onAskAi,
}: {
  caseId: string
  round: number | null
  flag: FlagRow
  /** What changed since the round before, where there was one. */
  reassessment?: Reassessment
  /** Evidence requested about this issue, so the ask sits with what raised it. */
  requests: Recommendation[]
  onAskAi: (question: string) => void
}) {
  const [open, setOpen] = useState(false)
  const [detail, setDetail] = useState<FlagDetail | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    if (!open || detail) return
    let cancelled = false
    investigationApi
      .flagDetail(caseId, flag.flagId, round)
      .then((value) => { if (!cancelled) setDetail(value) })
      .catch((cause: unknown) => {
        if (!cancelled) setError(cause instanceof Error ? cause.message : 'Could not load this issue.')
      })
    return () => { cancelled = true }
  }, [open, detail, caseId, flag.flagId, round])

  const ask = useCallback(
    () => onAskAi(`Explain the issue "${flag.title}" on this case: what was detected, and what would settle it?`),
    [onAskAi, flag.title],
  )

  const outcome = reassessment?.outcome
  const impact = flag.vatImpact

  return (
    <li className="rounded-xl border border-slate-200 bg-white">
      {/* ---------------------------------------------------------- surface */}
      <div className="px-5 py-4">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-2">
              <Chip label={humanise(flag.severity)} tone={SEVERITY_STYLES[flag.severity]} />
              <h3 className="text-sm font-semibold text-slate-900">{flag.title}</h3>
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

            <p className="mt-1.5 text-sm text-slate-700">{flag.observation}</p>

            {/* What moved since the round before. Absent in round 1, where
                there is nothing to have moved from. */}
            {reassessment && !reassessment.firstSeen && reassessment.whatChanged ? (
              <p className="mt-1.5 rounded-md bg-slate-50 px-2.5 py-1.5 text-xs text-slate-600">
                <span className="font-medium text-slate-500">Since round 1 · </span>
                {reassessment.whatChanged}
              </p>
            ) : null}
          </div>

          <dl className="shrink-0 text-right">
            <dt className="text-[11px] text-slate-500">Amount affected</dt>
            <dd><Figure value={sar(flag.amountAffected)} /></dd>
            <dt className="mt-1.5 text-[11px] text-slate-500">VAT impact</dt>
            <dd>
              {impact ? (
                <Figure value={sar(impact)} className="text-rose-700" />
              ) : (
                <span className="text-[11px] text-slate-400 italic">not calculable</span>
              )}
            </dd>
            <dd className="mt-1 text-[11px] text-slate-400">{count(flag.recordsAffected)} record(s)</dd>
          </dl>
        </div>

        <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-2">
          <button
            type="button"
            onClick={() => setOpen((value) => !value)}
            className="flex items-center gap-1.5 text-xs font-medium text-brand-700 hover:underline"
          >
            <ChevronIcon className={`h-3.5 w-3.5 transition ${open ? '' : '-rotate-90'}`} />
            {open ? 'Hide the detail' : 'View details'}
          </button>
          <button
            type="button"
            onClick={ask}
            className="flex items-center gap-1.5 text-xs text-slate-500 transition hover:text-brand-700"
          >
            <SparkIcon className="h-3.5 w-3.5" />
            Ask AI about this issue
          </button>
          {requests.length > 0 ? (
            <span className="text-xs text-slate-500">
              {requests.length} evidence request(s) raised from this
            </span>
          ) : null}
        </div>
      </div>

      {/* ----------------------------------------------------------- detail */}
      {open ? (
        <div className="space-y-4 border-t border-slate-200 bg-slate-50/60 px-5 py-4">
          {error ? <StateNotice tone="error" title="Could not load" message={error} /> : null}
          {!detail && !error ? (
            <StateNotice tone="loading" title="Loading" message="Fetching the detail for this issue." />
          ) : null}

          {detail ? (
            <>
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
                      <p className="mt-1 text-[10px] text-slate-400">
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
      ) : null}
    </li>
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
