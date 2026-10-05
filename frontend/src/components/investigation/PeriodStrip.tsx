import type { RuleExceptionRow } from '../../investigation/types'

/**
 * Where the offending invoices sit against the period under audit.
 *
 * Both live warnings on this case are "invoices fall outside the return
 * period". A table of eleven rows makes an auditor read eleven dates and hold
 * a range in their head; one strip answers it at a glance - and answers the
 * question behind it, which is whether this is a handful of late invoices or
 * a whole file filed against the wrong quarter.
 *
 * Drawn only when the rows carry dates. Nothing is inferred: a row without an
 * invoice_date is left out of the strip and counted underneath it, because a
 * date the file did not give is not a date to place on a timeline.
 */

interface Placed {
  reference: string
  at: number
  before: boolean
  after: boolean
}

export function PeriodStrip({ rows }: { rows: RuleExceptionRow[] }) {
  const computed = rows.map((row) => (row.computed ?? {}) as Record<string, string>)
  const from = parse(computed.find((c) => c.period_from)?.period_from)
  const to = parse(computed.find((c) => c.period_to)?.period_to)
  if (from === null || to === null) return null

  const placed: Placed[] = []
  let undated = 0
  rows.forEach((row, index) => {
    const at = parse(computed[index]?.invoice_date)
    if (at === null) {
      undated += 1
      return
    }
    placed.push({ reference: row.reference, at, before: at < from, after: at > to })
  })
  if (placed.length === 0) return null

  // The axis spans the period and everything outside it, with a margin so a
  // date on the boundary is not drawn on the edge and read as outside.
  const times = [...placed.map((p) => p.at), from, to]
  const min = Math.min(...times)
  const max = Math.max(...times)
  const span = max - min || 1
  const pad = span * 0.06
  const scale = (value: number) => ((value - (min - pad)) / (span + pad * 2)) * 100

  const inside = placed.filter((p) => !p.before && !p.after).length

  return (
    <div className="mt-3">
      <p className="mb-2 text-[11px] text-slate-500">
        {placed.length - inside} of {placed.length} dated invoice(s) fall outside the period
        {undated > 0 ? ` · ${undated} carry no date` : ''}
      </p>

      <div className="relative h-11">
        {/* The period itself: the only shaded region, so "inside" is a place
            rather than a colour an auditor has to learn. */}
        <div
          className="absolute inset-y-3 rounded bg-brand-100"
          style={{ left: `${scale(from)}%`, width: `${scale(to) - scale(from)}%` }}
        />
        <div className="absolute inset-x-0 top-1/2 h-px bg-slate-200" />

        {placed.map((point, index) => (
          <span
            key={`${point.reference}-${index}`}
            title={`${point.reference} - ${new Date(point.at).toISOString().slice(0, 10)}`}
            className={`absolute top-1/2 h-2.5 w-2.5 -translate-x-1/2 -translate-y-1/2 rounded-full ring-2 ring-white ${
              point.before || point.after ? 'bg-rose-500' : 'bg-brand-600'
            }`}
            style={{ left: `${scale(point.at)}%` }}
          />
        ))}
      </div>

      <div className="flex justify-between font-mono text-[10px] text-slate-400">
        <span>{iso(from)}</span>
        <span>{iso(to)}</span>
      </div>
    </div>
  )
}

function parse(value: string | undefined): number | null {
  if (!value) return null
  const at = Date.parse(value)
  return Number.isNaN(at) ? null : at
}

function iso(at: number): string {
  return new Date(at).toISOString().slice(0, 10)
}
