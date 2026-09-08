import { humanise } from '../../investigation/display'
import type { TimelineEntry } from '../../investigation/types'
import { EmptyState } from './primitives'
import { formatDateTime } from '../../lib/format'

/**
 * The events that mark where the case turned, rather than what happened inside
 * a turn. Clearing the analysis belongs with the rounds: it is why the
 * numbering starts again, and reading it as one more line among the flags is
 * how a restarted case looks like a continuous one.
 */
const ROUND_EVENTS = new Set(['ROUND_COMPLETED', 'ROUND_STARTED', 'ANALYSIS_CLEARED'])

export function HistoryTab({
  entries, onOpenRound,
}: { entries: TimelineEntry[]; onOpenRound: (round: number) => void }) {
  if (entries.length === 0) {
    return <EmptyState title="The investigation has not started" message="Events appear here as the investigation progresses." />
  }

  return (
    <ol className="space-y-0">
      {entries.map((entry, index) => {
        const isRound = ROUND_EVENTS.has(entry.eventType)
        return (
          <li key={entry.id} className="relative flex gap-4 pb-5 last:pb-0">
            {index < entries.length - 1 ? (
              <span className="absolute top-4 left-[7px] h-full w-px bg-slate-200" aria-hidden="true" />
            ) : null}
            <span
              className={`relative mt-1.5 h-3.5 w-3.5 shrink-0 rounded-full ring-4 ${
                isRound ? 'bg-brand-600 ring-brand-100' : 'bg-slate-300 ring-slate-100'
              }`}
            />
            <div className="min-w-0 flex-1">
              <div className="flex flex-wrap items-baseline gap-2">
                <p className={`text-sm ${isRound ? 'font-semibold text-slate-900' : 'text-slate-700'}`}>
                  {entry.title}
                </p>
                {entry.roundNumber ? (
                  <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-medium text-slate-500">
                    Round {entry.roundNumber}
                  </span>
                ) : null}
              </div>
              <p className="text-[11px] text-slate-400">
                {formatDateTime(entry.occurredAt)} · {entry.actor} · {humanise(entry.eventType)}
              </p>
              {Object.keys(entry.detail).length > 0 ? (
                <p className="mt-1 text-xs text-slate-500">
                  {Object.entries(entry.detail)
                    .filter(([, value]) => value !== '' && value !== null)
                    .slice(0, 6)
                    .map(([key, value]) => `${humanise(key)}: ${value}`)
                    .join(' · ')}
                </p>
              ) : null}
              {isRound && entry.roundNumber ? (
                <button type="button" onClick={() => onOpenRound(entry.roundNumber as number)}
                        className="btn-ghost mt-1.5">
                  Open round snapshot
                </button>
              ) : null}
            </div>
          </li>
        )
      })}
    </ol>
  )
}
