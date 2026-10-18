import { CASE_STATUSES, type CaseStatus, type ResponseClock, type ResponseState } from '../types'

/** One palette entry per workflow stage, ordered from intake to reporting. */
const STATUS_STYLES: Record<CaseStatus, string> = {
  CASE_OPENED: 'bg-slate-100 text-slate-700 ring-slate-200',
  INITIAL_ASSESSMENT: 'bg-sky-50 text-sky-700 ring-sky-200',
  AUDITOR_REQUESTED_DOCUMENTS: 'bg-amber-50 text-amber-800 ring-amber-200',
  DOCUMENTS_RECEIVED_ANALYSIS: 'bg-cyan-50 text-cyan-800 ring-cyan-200',
  TECHNICAL_ASSESSMENT: 'bg-violet-50 text-violet-700 ring-violet-200',
  AUDIT_REPORT_CREATION: 'bg-brand-50 text-brand-700 ring-brand-200',
  CASE_CLOSED: 'bg-slate-100 text-slate-500 ring-slate-200',
}

interface StatusBadgeProps {
  status: CaseStatus
  label: string
  /** Lets the label break onto a second line. Off outside the caseload table. */
  wrap?: boolean
}

/**
 * A badge that cannot wrap and does not fit does not shrink or clip - it
 * overflows, and in a table it overflows into the next column. "Auditor
 * Requested Documents" is wider than the Stage column at the widths this
 * caseload is actually read at, so it was being drawn across the Response
 * badge beside it: two columns that read as out of step when they were only
 * overlapping. Detail panels have the room and keep the single line.
 */
export function StatusBadge({ status, label, wrap = false }: StatusBadgeProps) {
  const style = STATUS_STYLES[status] ?? STATUS_STYLES.CASE_OPENED
  const step = CASE_STATUSES.indexOf(status) + 1
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full px-2 py-1 text-[11px] font-medium ring-1 ring-inset ${
        wrap ? 'text-left' : 'whitespace-nowrap'
      } ${style}`}
      title={`Stage ${step} of ${CASE_STATUSES.length}`}
    >
      <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-current opacity-70" />
      {label}
    </span>
  )
}

/** Small neutral chip for the taxpayer's enterprise size. */
export function SizeBadge({ label }: { label: string }) {
  return (
    <span className="inline-flex shrink-0 rounded px-1.5 py-0.5 text-[10px] font-semibold tracking-wide text-slate-600 uppercase ring-1 ring-slate-200 ring-inset">
      {label}
    </span>
  )
}

/**
 * Where the taxpayer stands, as one badge.
 *
 * Fill weight carries the urgency, not hue alone: a solid badge is a job the
 * auditor has to do, a soft one is a wait. That distinction is the column's
 * whole value to somebody scanning fifty rows, and it survives being printed
 * in grey.
 */
const RESPONSE_STYLES: Record<ResponseState, string> = {
  NONE: 'bg-slate-100 text-slate-500 ring-slate-200',
  SENT_DATE_UNKNOWN: 'bg-violet-50 text-violet-700 ring-violet-200',
  AWAITING: 'bg-slate-100 text-slate-600 ring-slate-200',
  PARTIAL: 'bg-sky-50 text-sky-800 ring-sky-200',
  // Overridden by tone below. A rung state has no colour of its own because
  // "reminder due" and "letter to the chief executive due" are the same state.
  RUNG_DUE: 'bg-orange-500 text-slate-950 ring-orange-500',
  RUNG_SENT: 'bg-amber-50 text-amber-800 ring-amber-200',
  DECISION_DUE: 'bg-rose-700 text-white ring-rose-700',
  NON_RESPONSE_RECORDED: 'bg-white text-slate-600 ring-slate-300',
  RECEIVED: 'bg-emerald-50 text-emerald-700 ring-emerald-200',
}

/**
 * A rung's colour, by the kind of letter it sends rather than by its number.
 *
 * The ladder is configuration: two gentle reminders today, and whatever the
 * department works to tomorrow. A palette keyed on the rung number would go
 * wrong the moment they add one - the fourth rung would keep the third's
 * colour and an escalation to the chief executive would arrive in amber.
 * Keyed on the tone it stays right however long the ladder gets.
 */
const TONE_STYLES: Record<string, { due: string; sent: string }> = {
  GENTLE: {
    due: 'bg-orange-500 text-slate-950 ring-orange-500',
    sent: 'bg-amber-50 text-amber-800 ring-amber-200',
  },
  ESCALATION: {
    due: 'bg-rose-500 text-white ring-rose-500',
    sent: 'bg-rose-50 text-rose-700 ring-rose-200',
  },
  EXECUTIVE: {
    due: 'bg-rose-700 text-white ring-rose-700',
    sent: 'bg-rose-100 text-rose-800 ring-rose-300',
  },
}

function responseStyle(clock: ResponseClock): string {
  const tone = TONE_STYLES[clock.rungTone]
  if (tone && clock.state === 'RUNG_DUE') return tone.due
  if (tone && clock.state === 'RUNG_SENT') return tone.sent
  return RESPONSE_STYLES[clock.state]
}

interface ResponseBadgeProps {
  clock: ResponseClock | null
  /** Shows the day count beside the badge. Off inside a crowded panel. */
  withDays?: boolean
}

/**
 * A case with no request shows a dash rather than a badge.
 *
 * Deliberately not "On time". A green badge on a case where no letter ever went
 * out is a pass on a question nobody asked, and it is the one thing this column
 * must never say.
 */
export function ResponseBadge({ clock, withDays = true }: ResponseBadgeProps) {
  // Nothing has gone to the taxpayer, and it does not matter to this column
  // whether that is because no request exists or because one was drafted and
  // never sent. Both were showing here - a dash for the first, a "Not
  // requested" badge for the second - and a column carrying live clocks with
  // two different renderings of the same non-event reads as though the rows
  // were out of step with the stage beside them.
  //
  // The distinction is still on the tooltip, where it costs nothing and is
  // worth something: a drafted request sitting unsent is a job. Inside the
  // case, the strip still names it, because there the reader is looking at
  // that one request rather than scanning fifty rows.
  if (!clock || clock.state === 'NONE') {
    return (
      <span
        className="font-mono text-sm text-slate-400"
        title={clock?.reason || 'Nothing has been requested yet.'}
      >
        -
      </span>
    )
  }
  const style = responseStyle(clock) ?? RESPONSE_STYLES.AWAITING
  const fraction =
    clock.state === 'PARTIAL' && clock.total ? ` · ${clock.total - clock.outstanding} of ${clock.total}` : ''
  // The reason is on the badge itself where the clock could not run, so the
  // auditor is never left to guess why a row shows no number.
  const title = clock.days === null ? clock.reason : `${clock.standard}.`
  return (
    <span className="inline-flex items-center gap-1.5 whitespace-nowrap">
      <span
        className={`inline-flex items-center rounded-full px-2 py-1 text-[11px] font-semibold ring-1 ring-inset ${style}`}
        title={title}
      >
        {clock.label}
        {fraction}
      </span>
      {withDays && clock.days !== null ? (
        <span className="font-mono text-xs tabular-nums text-slate-500">{clock.days}</span>
      ) : null}
      {clock.snoozedUntil ? (
        <span
          className="text-[10px] font-semibold tracking-wide text-slate-400 uppercase"
          title={`Deferred until ${clock.snoozedUntil}. The state is unchanged.`}
        >
          deferred
        </span>
      ) : null}
      {clock.extendedTo ? (
        <span
          className="text-[10px] font-semibold tracking-wide text-slate-400 uppercase"
          title={`Extended to ${clock.extendedTo}. ${clock.extensionReason}`}
        >
          extended
        </span>
      ) : null}
    </span>
  )
}
