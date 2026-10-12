import {
  OUTCOME_LABELS, OUTCOME_STYLES, SEVERITY_STYLES, count, humanise, sar, sinceRound,
} from '../../investigation/display'
import type { FlagRow, Reassessment, Recommendation } from '../../investigation/types'
import { ChevronIcon } from '../Icons'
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
/** What each recommended action is called where it is named in a sentence. */
const ACTION_LABELS: Record<string, string> = {
  CONFIRM_FINDING: 'confirm as a finding',
  NOT_A_FINDING: 'not a finding',
  ASK_FOR_DOCUMENT: 'ask for a document',
  ASK_FOR_INFORMATION: 'ask for information',
}

export function IssueCard({
  flag,
  reassessment,
  requests,
  isOpen,
  onOpen,
}: {
  flag: FlagRow
  /** What changed since the round before, where there was one. */
  reassessment?: Reassessment
  /** Evidence requested about this issue, so the ask sits with what raised it. */
  requests: Recommendation[]
  /** Whether this is the issue the panel is showing. */
  isOpen: boolean
  onOpen: () => void
}) {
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
                  {sinceRound(flag.roundNumber)} ·{' '}
                </span>
                {reassessment.whatChanged}
              </p>
            ) : null}
          </div>

          <dl className="shrink-0 text-right">
            <dt className="text-[11px] text-slate-500">Amount affected</dt>
            <dd><Figure value={sar(flag.amountAffected)} /></dd>
            <dt className="mt-1.5 text-[11px] text-slate-500">
              {impact || !flag.conditionalVat ? 'VAT impact' : 'VAT if confirmed'}
            </dt>
            <dd>
              {impact ? (
                <Figure value={sar(impact)} className="text-rose-700" />
              ) : flag.conditionalVat ? (
                /* Not tax owed, so not in the colour tax owed is written in.
                   The condition is printed under it because the figure means
                   nothing without it - and "not calculable" was worse than
                   either, being both unhelpful and untrue. */
                <Figure value={sar(flag.conditionalVat)} className="text-gold-ink" />
              ) : (
                <span className="text-[11px] text-slate-400 italic">nothing to compute it from</span>
              )}
            </dd>
            {!impact && flag.conditionalVat && flag.conditionalCondition ? (
              <dd className="mt-0.5 max-w-[16rem] text-[10px] leading-tight text-ink-muted">
                if {flag.conditionalCondition}
              </dd>
            ) : null}
            <dd className="mt-1 text-[11px] text-slate-400">{count(flag.recordsAffected)} record(s)</dd>
          </dl>
        </div>

        {/* Which kinds of check reached this. Several against one issue is the
            visible form of the collapse: the same gap used to arrive as three
            separate questions beside it, and a row that cannot say they were
            one thing reads as a quarter of the story. */}
        {flag.foundBy.length > 0 ? (
          <div className="mt-2.5 flex flex-wrap items-center gap-1.5">
            <span className="text-[11px] text-slate-500">Found by</span>
            {flag.foundBy.map((label) => (
              <span
                key={label}
                className="rounded border border-slate-300 bg-slate-50 px-1.5 py-0.5 text-[10px] font-medium text-slate-700"
              >
                {label}
              </span>
            ))}
            {flag.foundBy.length > 1 ? (
              <span className="text-[11px] text-slate-500">
                - {flag.foundBy.length} checks, one cause
              </span>
            ) : null}
          </div>
        ) : null}

        {/* Advice, and only advice. On the card rather than behind the panel so
            an auditor working down a list can see which ones the engine would
            treat differently without opening every one. */}
        {reassessment && reassessment.recommendedAction !== 'AWAIT_REPLY'
          && reassessment.recommendedBecause && !reassessment.settledByAuditor ? (
          <p className="mt-2.5 rounded-md border border-sky-200 bg-sky-50 px-2.5 py-1.5 text-xs text-sky-900">
            <span className="font-medium">
              Suggested: {ACTION_LABELS[reassessment.recommendedAction] ?? 'look at this'}.
            </span>{' '}
            {reassessment.recommendedBecause}
          </p>
        ) : null}

        {reassessment && reassessment.recommendedAction === 'AWAIT_REPLY'
          && reassessment.recommendedBecause && !reassessment.settledByAuditor ? (
          <p className="mt-2.5 rounded-md border border-amber-200 bg-amber-50 px-2.5 py-1.5 text-xs text-amber-900">
            {reassessment.recommendedBecause}
          </p>
        ) : null}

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
