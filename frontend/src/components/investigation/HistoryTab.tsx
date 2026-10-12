import { useMemo } from 'react'
import { useReference } from '../../context/reference'
import { humanise, roundLabel } from '../../investigation/display'
import type { TimelineEntry } from '../../investigation/types'
import type { StatusEvent } from '../../types'
import { EmptyState } from './primitives'
import { formatDateTime } from '../../lib/format'

/**
 * Everything that has happened to the case, in one list.
 *
 * There used to be two histories and neither was the history. The Status
 * history tab held the stage transitions - four lines for a case that had
 * uploaded three files, run a round, raised eleven flags and drafted a letter.
 * A drawer behind a "History" link on the investigation held all of that and
 * none of the transitions. So the question "what happened on this case, and
 * when" had no screen that answered it, and the two that half-answered it
 * disagreed about what a history is.
 *
 * They are one list now, because they are one case. The two sources stay
 * separate in the API for good reason - a stage transition is a decision about
 * the case, an investigation event is something that happened inside it - and
 * every row says which it is, so the merge loses nothing.
 *
 * The events that mark where the case turned read louder than the rest: a
 * stage transition, a round starting or finishing, the analysis being cleared.
 * Clearing belongs with the rounds - it is why the numbering starts again, and
 * reading it as one more line among the flags is how a restarted case looks
 * like a continuous one.
 */
const ROUND_EVENTS = new Set(['ROUND_COMPLETED', 'ROUND_STARTED', 'ANALYSIS_CLEARED'])

/** One thing that happened, whichever of the two records it came from. */
interface Moment {
  key: string
  at: string
  title: string
  /** What kind of record this is, said on the row rather than inferred. */
  label: string
  actor: string
  roundNumber: number | null
  note: string
  detail: Record<string, unknown>
  /** A turning point: a stage transition, or a round beginning or ending. */
  turn: boolean
  /** Only a round event can open a snapshot of that round. */
  opensRound: number | null
}

export function CaseHistory({
  events,
  statuses,
  onOpenRound,
}: {
  events: TimelineEntry[]
  /** The stage transitions, from the case's own record. */
  statuses: StatusEvent[]
  /** Pins the investigation to that round and goes there. Absent where the
   *  screen has nowhere to send them. */
  onOpenRound?: (round: number) => void
}) {
  const { statusLabel } = useReference()

  const moments = useMemo<Moment[]>(() => {
    const built: { order: number; moment: Moment }[] = []

    statuses.forEach((event, index) => {
      built.push({
        // Stage transitions sort ahead of an event at the same instant: the
        // stage is the larger fact, and the event usually caused it.
        order: index,
        moment: {
          key: `s:${event.changedAt}:${index}`,
          at: event.changedAt,
          title: event.fromStatus
            ? `${statusLabel(event.fromStatus)} → ${statusLabel(event.toStatus)}`
            : statusLabel(event.toStatus),
          label: 'Stage',
          actor: '',
          roundNumber: null,
          note: event.note,
          detail: {},
          turn: true,
          opensRound: null,
        },
      })
    })

    events.forEach((entry, index) => {
      const round = ROUND_EVENTS.has(entry.eventType) ? entry.roundNumber : null
      built.push({
        order: statuses.length + index,
        moment: {
          key: `e:${entry.id}`,
          at: entry.occurredAt,
          title: entry.title,
          label: humanise(entry.eventType),
          actor: entry.actor,
          roundNumber: entry.roundNumber,
          note: '',
          detail: entry.detail,
          turn: ROUND_EVENTS.has(entry.eventType),
          // Cleared analysis has no snapshot to open - that is the point of it.
          opensRound: entry.eventType === 'ANALYSIS_CLEARED' ? null : round,
        },
      })
    })

    // Oldest first, which is how both records were already read, and how a
    // case is told. Ties keep each source's own order rather than whatever
    // the sort happens to do with them.
    return built
      .sort((a, b) => (a.moment.at < b.moment.at ? -1 : a.moment.at > b.moment.at ? 1 : a.order - b.order))
      .map((entry) => entry.moment)
  }, [events, statuses, statusLabel])

  if (moments.length === 0) {
    return (
      <EmptyState
        title="Nothing has happened yet"
        message="Every stage change, upload, round, flag and letter on this case is recorded here as it happens."
      />
    )
  }

  return (
    <ol className="space-y-0">
      {moments.map((moment, index) => (
        <li key={moment.key} className="relative flex gap-4 pb-5 last:pb-0">
          {index < moments.length - 1 ? (
            <span className="absolute top-4 left-[7px] h-full w-px bg-slate-200" aria-hidden="true" />
          ) : null}
          <span
            className={`relative mt-1.5 h-3.5 w-3.5 shrink-0 rounded-full ring-4 ${
              moment.turn ? 'bg-brand-600 ring-brand-100' : 'bg-slate-300 ring-slate-100'
            }`}
          />
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-baseline gap-2">
              <p className={`text-sm ${moment.turn ? 'font-semibold text-slate-900' : 'text-slate-700'}`}>
                {moment.title}
              </p>
              {moment.roundNumber !== null ? (
                <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-medium text-slate-500">
                  {roundLabel(moment.roundNumber)}
                </span>
              ) : null}
            </div>
            <p className="text-[11px] text-slate-400">
              {[formatDateTime(moment.at), moment.actor, moment.label].filter(Boolean).join(' · ')}
            </p>
            {moment.note ? <p className="mt-1 text-sm text-slate-600">{moment.note}</p> : null}
            {said(moment.detail) ? (
              <p className="mt-1 text-xs text-slate-500">{said(moment.detail)}</p>
            ) : null}
            {moment.opensRound !== null && onOpenRound ? (
              <button
                type="button"
                onClick={() => onOpenRound(moment.opensRound as number)}
                className="btn-ghost mt-1.5"
              >
                Open round snapshot
              </button>
            ) : null}
          </div>
        </li>
      ))}
    </ol>
  )
}

/**
 * What an event recorded about itself, as one line.
 *
 * Written for any JSON the events carry rather than for the shapes we have
 * seen. An event's detail is an open map - what a document upload records is
 * not what a drafted letter records - and the screen used to interpolate every
 * value straight into a string, so a workbook's list of sheets and a letter's
 * guard verdict both read `[object Object]`. Nesting is flattened one level at
 * a time and anything that says nothing is dropped, so a key never appears
 * with an empty value beside it.
 */
function reads(value: unknown): string {
  if (value === null || value === undefined) return ''
  if (typeof value === 'boolean') return value ? 'yes' : 'no'
  if (typeof value === 'number') return String(value)
  if (typeof value === 'string') return value
  if (Array.isArray(value)) return value.map(reads).filter(Boolean).join(', ')
  if (typeof value === 'object') {
    return Object.entries(value as Record<string, unknown>)
      .map(([key, inner]) => {
        const text = reads(inner)
        return text ? `${humanise(key).toLowerCase()} ${text}` : ''
      })
      .filter(Boolean)
      .join(', ')
  }
  return ''
}

/** The detail map as one line, or empty where none of it says anything. */
function said(detail: Record<string, unknown>): string {
  return Object.entries(detail)
    .map(([key, value]) => {
      const text = reads(value)
      return text ? `${humanise(key)}: ${text}` : ''
    })
    .filter(Boolean)
    .slice(0, 6)
    .join(' · ')
}
