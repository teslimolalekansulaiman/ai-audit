import { useCallback } from 'react'
import {
  OUTCOME_LABELS, OUTCOME_STYLES, SEVERITY_STYLES, count, humanise, sar,
} from '../../investigation/display'
import type { FlagRow, Reassessment, Recommendation } from '../../investigation/types'
import { ChevronIcon, SparkIcon } from '../Icons'
import { Chip, Figure } from './primitives'

/**
 * One issue, as a row in the list of them.
 *
 * This answers the four questions that decide whether to open it at all: what
 * was found, how much is at stake, where it stands, and what moved since the
 * last round. Everything else - the transactions, the assessment, the
 * regulation, the checks underneath, and the decision itself - is in the panel
 * that opens beside the list.
 *
 * The detail deliberately does not expand in place. Twelve issues each capable
 * of unfolding into a dozen sections is a list that stops being a list the
 * moment anyone uses it, and an auditor comparing two issues lost the second
 * one off the bottom of the screen while reading the first.
 */
export function IssueCard({
  flag,
  reassessment,
  requests,
  isOpen,
  onOpen,
  onAskAi,
}: {
  flag: FlagRow
  /** What changed since the round before, where there was one. */
  reassessment?: Reassessment
  /** Evidence requested about this issue, so the ask sits with what raised it. */
  requests: Recommendation[]
  /** Whether this is the issue the panel is showing. */
  isOpen: boolean
  onOpen: () => void
  onAskAi: (question: string) => void
}) {
  const ask = useCallback(
    () => onAskAi(`Explain the issue "${flag.title}" on this case: what was detected, and what would settle it?`),
    [onAskAi, flag.title],
  )

  const outcome = reassessment?.outcome
  const impact = flag.vatImpact

  return (
    <li
      className={`rounded-xl border bg-white transition ${
        isOpen ? 'border-brand-600 ring-1 ring-brand-600/20' : 'border-slate-200'
      }`}
    >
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
                <span className="font-medium text-slate-500">
                  Since round {flag.roundNumber - 1} ·{' '}
                </span>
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
            onClick={onOpen}
            aria-haspopup="dialog"
            className="flex items-center gap-1.5 text-xs font-medium text-brand-700 hover:underline"
          >
            <ChevronIcon className="h-3.5 w-3.5 -rotate-90" />
            View details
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
    </li>
  )
}
