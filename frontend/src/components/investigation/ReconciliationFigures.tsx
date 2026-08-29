import { sar } from '../../investigation/display'
import type { ReconciliationReadiness, ReconciliationSide } from '../../investigation/types'

/**
 * The three figures the reconciliation screen was missing.
 *
 * `SourcesGate`   what can be compared at all, before anything is compared
 * `NetDirection`  which way each side pushes the tax, from a shared zero
 * `QuestionChip`  which of the four questions a side is
 *
 * All three are drawn from what the API now returns, and all three degrade
 * rather than break when a source is absent: an audit pack arrives with the
 * documents the taxpayer sent, which is rarely all of them, and a screen that
 * only looks right when everything is held is a screen that rarely looks right.
 */

/** How many sources a full three-way needs. Two give a difference; three place it. */
const FULL = 3

export function SourcesGate({ readiness }: { readiness: ReconciliationReadiness }) {
  const held = readiness.held.length
  const total = held + readiness.missing.length
  if (total === 0) return null

  const complete = readiness.missing.length === 0

  return (
    <section
      className={`rounded-xl border px-5 py-4 ${
        complete ? 'border-brand-200 bg-brand-50/50' : 'border-amber-200 bg-amber-50/60'
      }`}
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h3 className="text-sm font-semibold text-slate-900">
            {complete
              ? 'Every source is attached'
              : `${held} of ${total} source${total === 1 ? '' : 's'} attached`}
          </h3>
          <p className="mt-1 max-w-3xl text-xs leading-relaxed text-slate-600">{readiness.reading}</p>
        </div>
        <span
          className={`shrink-0 rounded-full px-3 py-1 text-xs font-medium ring-1 ring-inset ${
            complete
              ? 'bg-brand-50 text-brand-700 ring-brand-200'
              : 'bg-amber-100 text-amber-800 ring-amber-300'
          }`}
        >
          {readiness.drawn} of {readiness.possible} comparisons
        </span>
      </div>

      <div className="mt-3 flex flex-wrap items-center gap-2">
        {readiness.held.map((label) => (
          <span
            key={label}
            className="inline-flex items-center gap-1.5 rounded-lg bg-white px-2.5 py-1 text-xs font-medium text-slate-700 ring-1 ring-slate-200 ring-inset"
          >
            <span aria-hidden="true" className="h-1.5 w-1.5 rounded-full bg-brand-500" />
            {label}
          </span>
        ))}
        {/* A missing source is drawn, not omitted. A comparison an auditor
            cannot see missing is a clean result they have no reason to doubt. */}
        {readiness.missing.map((label) => (
          <span
            key={label}
            className="inline-flex items-center gap-1.5 rounded-lg border border-dashed border-amber-400 px-2.5 py-1 text-xs font-medium text-amber-800"
          >
            <span aria-hidden="true" className="h-1.5 w-1.5 rounded-full bg-amber-400" />
            {label} — not attached
          </span>
        ))}
      </div>

      {/* Only worth drawing when a third source would change the answer. With
          everything held the shape says nothing the chips have not. */}
      {!complete && total === FULL ? (
        <p className="mt-2 text-[11px] text-amber-800">
          With it, a difference could be attributed to a source rather than only reported.
        </p>
      ) : null}
    </section>
  )
}

/**
 * Which way each side moves the tax, drawn from a shared zero.
 *
 * The size of a difference is already on the screen. Two differences of
 * opposite sign that nearly cancel is a filing assembled from different
 * documents; two pointing the same way is an assessment. Nothing else on the
 * page distinguishes those, and they are not the same audit.
 */
export function NetDirection({ sides }: { sides: ReconciliationSide[] }) {
  const moving = sides.filter(
    (side) => side.side !== 'OVERVIEW' && side.verdict.direction !== 'AGREES' && side.verdict.taxGap,
  )
  if (moving.length === 0) return null

  const widest = Math.max(...moving.map((side) => Math.abs(Number(side.verdict.taxGap ?? 0))))

  return (
    <section className="rounded-xl border border-slate-200 bg-white px-5 py-4">
      <h3 className="text-sm font-semibold text-slate-900">Which way each side points</h3>
      <p className="mt-0.5 text-xs text-slate-500">
        Measured from what the return declares. Right of the line the return stated less tax
        than the documents support; left, more.
      </p>

      <ul className="mt-3 space-y-2.5">
        {moving.map((side) => {
          const gap = Number(side.verdict.taxGap ?? 0)
          const understated = side.verdict.direction === 'UNDERSTATED'
          const width = Math.max((Math.abs(gap) / widest) * 50, 2)
          return (
            <li key={side.side} className="flex items-center gap-3 text-xs">
              <span className="w-28 shrink-0 truncate text-slate-600">{shortName(side)}</span>
              <span className="relative flex h-4 flex-1 items-center">
                <span aria-hidden="true" className="absolute left-1/2 h-full w-px bg-slate-300" />
                <span
                  className={`absolute h-2.5 ${understated ? 'rounded-r' : 'rounded-l'} ${
                    understated ? 'bg-rose-500' : 'bg-sky-500'
                  }`}
                  style={
                    understated
                      ? { left: '50%', width: `${width}%` }
                      : { right: '50%', width: `${width}%` }
                  }
                />
              </span>
              <span className="w-32 shrink-0 text-right font-mono tabular-nums text-slate-700">
                {sar(String(Math.abs(gap)))}
              </span>
            </li>
          )
        })}
      </ul>

      <p className="mt-2 text-[11px] text-slate-400">
        <span className="font-medium text-rose-700">Understated</span> means tax the return
        did not state; <span className="font-medium text-sky-700">overstated</span> means tax it
        stated and the documents do not support.
      </p>
    </section>
  )
}

/** "Taxable supplies and the output tax on them" is a heading, not a bar label. */
function shortName(side: ReconciliationSide): string {
  if (side.side === 'SALES') return 'Output tax'
  if (side.side === 'PURCHASES') return 'Input tax'
  return side.label
}

/** What the four questions mean, in the words the sentence beneath already uses. */
const QUESTIONS: Record<string, { label: string; tone: string }> = {
  RECONCILED: { label: 'Reconciles', tone: 'bg-brand-50 text-brand-700 ring-brand-200' },
  RATE: { label: 'Rate question', tone: 'bg-amber-50 text-amber-800 ring-amber-200' },
  CLASSIFICATION: {
    label: 'Classification question',
    tone: 'bg-amber-50 text-amber-800 ring-amber-200',
  },
  POPULATION: { label: 'Population question', tone: 'bg-rose-50 text-rose-700 ring-rose-200' },
}

export function QuestionChip({ question }: { question: string }) {
  const found = QUESTIONS[question]
  if (!found) return null
  return (
    <span
      className={`inline-flex shrink-0 items-center rounded-full px-3 py-1 text-xs font-medium ring-1 ring-inset ${found.tone}`}
    >
      {found.label}
    </span>
  )
}

/**
 * The rate each source implies, shown only when it is evidence.
 *
 * Two identical rates say the gap is whole transactions rather than mispriced
 * tax - which is the difference between asking for the missing invoices and
 * asking how the rate was determined. Two different rates say the opposite.
 * Equal rates on a side that reconciles say nothing, so it draws nothing.
 */
export function EffectiveRate({ side }: { side: ReconciliationSide }) {
  const { declaredRate, reconstructedRate, question } = side.verdict
  if (!declaredRate || !reconstructedRate || question === 'RECONCILED' || question === 'NET') {
    return null
  }
  const same = Number(declaredRate) === Number(reconstructedRate)

  return (
    <p className="text-xs text-slate-500">
      Effective rate{' '}
      <span className="font-mono tabular-nums text-slate-700">{declaredRate}%</span> as declared,{' '}
      <span className="font-mono tabular-nums text-slate-700">{reconstructedRate}%</span> as
      rebuilt
      {same
        ? ' — the same, so the difference is whole transactions rather than the rate applied.'
        : ' — they differ, which points at the rate rather than the population.'}
    </p>
  )
}
