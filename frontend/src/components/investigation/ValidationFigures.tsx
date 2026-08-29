import { sar } from '../../investigation/display'
import type { ValidationView } from '../../investigation/types'

/**
 * The two figures that change what the page is about.
 *
 * Counts answer "how many rules fired". An auditor deciding where to spend the
 * next hour is asking something else: how much is at stake, and how much of the
 * file was actually looked at. Both are already in the data; neither was shown.
 *
 * Drawn as bars rather than a chart library: these are proportions of a single
 * total, which a bar states exactly and a chart would only decorate.
 */

type Section = ValidationView['sections'][number]
type Result = Section['results'][number]

/** A finding worth ranking: it fired, and it carries an amount. */
interface Ranked {
  code: string
  name: string
  section: string
  vat: number
  status: string
}

function ranked(sections: Section[]): Ranked[] {
  const rows: Ranked[] = []
  for (const section of sections) {
    for (const result of section.results) {
      const vat = Math.abs(Number(result.vatImpact ?? 0))
      // Absolute: a refund position of 218,966.95 is the same size of question
      // as a liability of it. The sign is in the rule's own wording.
      if (vat > 0 && result.status !== 'PASSED') {
        rows.push({
          code: result.ruleCode,
          name: result.ruleName,
          section: section.label,
          vat,
          status: result.status,
        })
      }
    }
  }
  return rows.sort((a, b) => b.vat - a.vat)
}

const TONE: Record<string, string> = {
  EXCEPTION: 'bg-rose-500',
  WARNING: 'bg-amber-400',
  NOT_RUN: 'bg-slate-300',
}

export function ValidationFigures({ sections }: { sections: Section[] }) {
  const exposure = ranked(sections)
  const covered = sections.filter((section) => section.available && section.recordsAnalysed > 0)

  if (exposure.length === 0 && covered.length === 0) return null

  return (
    <div className="grid gap-4 lg:grid-cols-2">
      {exposure.length > 0 ? <Exposure rows={exposure} /> : null}
      {covered.length > 0 ? <Coverage sections={covered} /> : null}
    </div>
  )
}

/** Open findings ranked by the money behind them. */
function Exposure({ rows }: { rows: Ranked[] }) {
  const largest = rows[0].vat
  const shown = rows.slice(0, 5)

  return (
    <section className="rounded-xl border border-slate-200 bg-white px-5 py-4">
      <h3 className="text-sm font-semibold text-slate-900">Where the money is</h3>
      <p className="mt-0.5 text-xs text-slate-500">
        Open findings by the VAT they put in question. Five warnings are not equal.
      </p>
      <ul className="mt-3 space-y-2.5">
        {shown.map((row) => (
          <li key={row.code}>
            <div className="flex items-baseline justify-between gap-3">
              <span className="min-w-0 truncate text-xs text-slate-700" title={row.name}>
                {row.name}
              </span>
              <span className="shrink-0 font-mono text-xs tabular-nums text-slate-900">
                {sar(String(row.vat))}
              </span>
            </div>
            <div className="mt-1 h-1.5 w-full overflow-hidden rounded-full bg-slate-100">
              <div
                className={`h-full rounded-full ${TONE[row.status] ?? 'bg-slate-400'}`}
                style={{ width: `${Math.max((row.vat / largest) * 100, 2)}%` }}
              />
            </div>
          </li>
        ))}
      </ul>
      {rows.length > shown.length ? (
        <p className="mt-2 text-[11px] text-slate-400">
          {rows.length - shown.length} more carrying an amount.
        </p>
      ) : null}
    </section>
  )
}

/**
 * How much of each population the checks actually reached.
 *
 * A rule that passed over three rows of eleven is not the pass it looks like,
 * and the number that says so - records_evaluated - has never been on screen.
 */
function Coverage({ sections }: { sections: Section[] }) {
  return (
    <section className="rounded-xl border border-slate-200 bg-white px-5 py-4">
      <h3 className="text-sm font-semibold text-slate-900">How much was looked at</h3>
      <p className="mt-0.5 text-xs text-slate-500">
        The share of each population the checks reached. A pass over part of a file is a
        narrower statement than it appears.
      </p>
      <ul className="mt-3 space-y-2.5">
        {sections.map((section) => {
          const reach = reachOf(section)
          return (
            <li key={section.key} className="flex items-center gap-3">
              <span className="w-32 shrink-0 truncate text-xs text-slate-700">{section.label}</span>
              <span className="h-1.5 flex-1 overflow-hidden rounded-full bg-slate-100">
                <span
                  className={`block h-full rounded-full ${reach.full ? 'bg-brand-500' : 'bg-amber-400'}`}
                  style={{ width: `${reach.percent}%` }}
                />
              </span>
              <span className="shrink-0 font-mono text-[11px] tabular-nums text-slate-500">
                {reach.evaluated}/{section.recordsAnalysed}
              </span>
            </li>
          )
        })}
      </ul>
    </section>
  )
}

/** The widest reach any single check on this population managed. */
function reachOf(section: Section): { evaluated: number; percent: number; full: boolean } {
  const evaluated = section.results.reduce(
    (widest: number, result: Result) => Math.max(widest, result.recordsEvaluated ?? 0),
    0,
  )
  const held = section.recordsAnalysed || 1
  return {
    evaluated,
    percent: Math.min(Math.round((evaluated / held) * 100), 100),
    full: evaluated >= section.recordsAnalysed,
  }
}
