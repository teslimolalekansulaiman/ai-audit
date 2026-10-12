import type { InvestigationSummary, OutcomeView } from '../../investigation/types'

/**
 * Where the case stands in the audit journey, derived from what has actually
 * happened rather than stored as a field that can drift. The investigation
 * cycles through evidence and re-investigation as many times as it needs; the
 * strip shows the furthest stage reached, not a count of laps.
 */
const STAGES = [
  { key: 'opened', label: 'Case opened' },
  { key: 'assessment', label: 'Initial assessment' },
  { key: 'requested', label: 'Documents requested' },
  { key: 'received', label: 'Documents received' },
  { key: 'investigation', label: 'Technical investigation' },
  { key: 'flags', label: 'Audit flags' },
  { key: 'outcome', label: 'Investigation outcome' },
  { key: 'finalized', label: 'Finalized' },
  { key: 'report', label: 'Audit report' },
] as const

type StageKey = (typeof STAGES)[number]['key']

function reached(summary: InvestigationSummary, outcome: OutcomeView | null): StageKey {
  if (outcome?.status === 'FINALIZED') return 'report'
  if (outcome && outcome.counters.findings > 0) return 'outcome'
  // Planning is the initial assessment: it tests nothing the taxpayer was asked
  // about, so a case that has only planned has not reached its flags.
  if (summary.rounds.some((round) => !round.planning)) return 'flags'
  const uploaded = summary.pack.some((slot) => slot.status !== 'NOT_UPLOADED')
  if (summary.additionalEvidence.length > 0) return 'received'
  if (summary.rounds.length > 0) return 'assessment'
  if (uploaded) return 'investigation'
  return 'assessment'
}

export function JourneyStrip({
  summary, outcome, cycles,
}: { summary: InvestigationSummary; outcome: OutcomeView | null; cycles: number }) {
  const current = reached(summary, outcome)
  const index = STAGES.findIndex((stage) => stage.key === current)

  return (
    <nav aria-label="Audit journey" className="overflow-x-auto">
      <ol className="flex min-w-max items-center gap-1 text-[11px]">
        {STAGES.map((stage, position) => {
          const done = position < index
          const active = position === index
          return (
            <li key={stage.key} className="flex items-center gap-1">
              <span
                aria-current={active ? 'step' : undefined}
                className={`rounded px-2 py-1 whitespace-nowrap ${
                  active
                    ? 'is-selected font-semibold'
                    : done
                      ? 'bg-brand-50 text-brand-700'
                      : 'bg-slate-100 text-slate-400'
                }`}
              >
                {stage.label}
              </span>
              {position < STAGES.length - 1 ? (
                <span aria-hidden="true" className={done ? 'text-brand-400' : 'text-slate-300'}>
                  →
                </span>
              ) : null}
            </li>
          )
        })}
      </ol>
      {cycles > 1 ? (
        <p className="mt-1 text-[11px] text-slate-500">
          Both investigation rounds have run. What the second could not settle is recorded as
          further evidence required, not run again.
        </p>
      ) : null}
    </nav>
  )
}
