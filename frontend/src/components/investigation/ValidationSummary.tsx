import { useState } from 'react'
import { sar } from '../../investigation/display'

/**
 * What the checks came to, at the top of the page.
 *
 * Three designs, switchable, because which one reads best is a judgement made
 * by looking rather than by describing. The switch is a real control rather
 * than a build flag so the choice can be made against real figures.
 *
 * Colour is never the only carrier: every count has a word beside it and a
 * shape in front of it, so the summary survives a colourblind reader, a
 * greyscale print and a screenshot pasted into a report.
 */

export type SummaryVariant = 'verdict' | 'tiles' | 'ring'

const VARIANTS: { key: SummaryVariant; label: string }[] = [
  { key: 'verdict', label: 'Verdict bar' },
  { key: 'tiles', label: 'Tiles' },
  { key: 'ring', label: 'Ring' },
]

const STORAGE_KEY = 'validation-summary-variant'

/** The four counts every variant and both sub-parts share. */
interface Counts {
  passed: number
  warnings: number
  exceptions: number
  notRun: number
}

interface Props extends Counts {
  /** VAT the open findings are about. Absolute: a refund position of the same
      size is the same size of question. */
  atStake: number
  /** The same counts one round ago, empty on the first round. After a second
      round the question is whether the evidence settled anything, and a bare
      count cannot answer it. */
  previous?: Counts | null
  /** Opens the sections holding the items that need a person. */
  onReview: () => void
}

export function ValidationSummary(props: Props) {
  // Read once, as the initial value rather than in an effect: the stored
  // preference is what the first render should already show, not something to
  // correct it to. Wrapped because storage throws outright in some privacy modes.
  const [variant, setVariant] = useState<SummaryVariant>(() => {
    try {
      const stored = localStorage.getItem(STORAGE_KEY)
      if (stored && VARIANTS.some((entry) => entry.key === stored)) return stored as SummaryVariant
    } catch {
      /* keep the default */
    }
    return 'verdict'
  })

  const choose = (next: SummaryVariant) => {
    setVariant(next)
    try {
      localStorage.setItem(STORAGE_KEY, next)
    } catch {
      /* the choice still applies for this view */
    }
  }

  return (
    <section aria-label="Validation summary">
      <div className="mb-2 flex items-center justify-end gap-1">
        <span className="mr-1 text-[11px] text-slate-400">Summary style</span>
        {VARIANTS.map((entry) => (
          <button
            key={entry.key}
            type="button"
            onClick={() => choose(entry.key)}
            aria-pressed={variant === entry.key}
            className={`rounded-md px-2 py-0.5 text-[11px] font-medium transition ${
              variant === entry.key
                ? 'is-selected'
                : 'bg-slate-100 text-slate-500 hover:bg-slate-200'
            }`}
          >
            {entry.label}
          </button>
        ))}
      </div>

      {variant === 'verdict' ? <Verdict {...props} /> : null}
      {variant === 'tiles' ? <Tiles {...props} /> : null}
      {variant === 'ring' ? <Ring {...props} /> : null}
    </section>
  )
}

/** The sentence at the top. Neutral: a clean result is information, not praise. */
function headline(exceptions: number, warnings: number): string {
  if (exceptions > 0) return `${exceptions} check${exceptions === 1 ? '' : 's'} need your review`
  if (warnings > 0) return `${warnings} warning${warnings === 1 ? '' : 's'} to read`
  return 'No checks need review'
}

function ratio(passed: number, total: number): number {
  return total > 0 ? Math.round((passed / total) * 100) : 0
}

// ------------------------------------------------------------------ variants

function Verdict({ passed, warnings, exceptions, notRun, atStake, previous, onReview }: Props) {
  const total = passed + warnings + exceptions + notRun
  return (
    <div className="rounded-xl border border-slate-200 bg-white px-5 py-4">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0">
          <p className="text-xl font-semibold tracking-tight text-slate-900">
            {headline(exceptions, warnings)}
          </p>
          <p className="mt-1 text-sm text-slate-500">
            {passed} of {total} checks passed
            {warnings > 0 ? ` · ${warnings} warning${warnings === 1 ? '' : 's'}` : ''}
            {notRun > 0 ? ` · ${notRun} awaiting data` : ''}
          </p>
        </div>
        <div className="flex shrink-0 items-center gap-4">
          {/* The money the open findings are about. A count of five warnings
              says nothing about which to open first; the amount does. */}
          {atStake > 0 ? (
            <span className="text-right">
              <span className="block font-mono text-lg font-medium tabular-nums text-coral-ink">
                {sar(String(atStake))}
              </span>
              <span className="block text-[11px] text-slate-400">VAT at stake</span>
            </span>
          ) : null}
          {exceptions > 0 ? (
            <button type="button" onClick={onReview} className="btn-primary">
              Review the {exceptions}
            </button>
          ) : null}
        </div>
      </div>

      <ProportionBar
        passed={passed}
        warnings={warnings}
        exceptions={exceptions}
        notRun={notRun}
        className="mt-4"
      />
      <Legend passed={passed} warnings={warnings} exceptions={exceptions} notRun={notRun} />
      <Movement current={{ passed, warnings, exceptions, notRun }} previous={previous} />
    </div>
  )
}

function Tiles({ passed, warnings, exceptions, notRun, atStake, onReview }: Props) {
  const cells = [
    { label: 'Passed', value: passed, tone: 'text-brand-700', dot: 'bg-teal', mark: '✓' },
    { label: 'Warnings', value: warnings, tone: 'text-gold-ink', dot: 'bg-coral', mark: '▲' },
    { label: 'Require review', value: exceptions, tone: 'text-coral-ink', dot: 'bg-coral-ink', mark: '●' },
  ]
  if (notRun > 0) {
    cells.push({
      label: 'Awaiting data',
      value: notRun,
      tone: 'text-slate-500',
      dot: 'bg-sand',
      mark: '–',
    })
  }

  return (
    <div className="space-y-3">
      <div className="grid gap-3 sm:grid-cols-3 lg:grid-cols-4">
        {cells.map((cell) => (
          <div key={cell.label} className="rounded-xl border border-slate-200 bg-white px-4 py-3.5">
            <p className="flex items-center gap-1.5 text-xs font-medium text-slate-500">
              <span aria-hidden="true" className={`h-2 w-2 rounded-full ${cell.dot}`} />
              {cell.label}
            </p>
            <p className={`mt-1 text-3xl font-semibold tracking-tight tabular-nums ${cell.tone}`}>
              {cell.value}
            </p>
          </div>
        ))}
      </div>
      {exceptions > 0 || atStake > 0 ? (
        <div className="flex items-center justify-end gap-4">
          {atStake > 0 ? (
            <span className="text-right">
              <span className="block font-mono text-lg font-medium tabular-nums text-coral-ink">
                {sar(String(atStake))}
              </span>
              <span className="block text-[11px] text-slate-400">VAT at stake</span>
            </span>
          ) : null}
          {exceptions > 0 ? (
            <button type="button" onClick={onReview} className="btn-primary">
              Review the {exceptions}
            </button>
          ) : null}
        </div>
      ) : null}
    </div>
  )
}

function Ring({ passed, warnings, exceptions, notRun, atStake, onReview }: Props) {
  const total = passed + warnings + exceptions + notRun || 1
  // Drawn as stroke arcs on one circle: a stacked ring is the same proportion
  // the bar shows, and reusing the figure keeps the two readings identical.
  const radius = 42
  const circumference = 2 * Math.PI * radius
  const arcs = [
    { value: passed, color: 'var(--color-brand-500, #26898c)' },
    { value: warnings, color: 'var(--color-amber-500, #c08a3e)' },
    { value: exceptions, color: 'var(--color-rose-500, #c9491f)' },
    { value: notRun, color: 'var(--color-slate-300, #d6bfa4)' },
  ]
  let offset = 0

  return (
    <div className="flex flex-wrap items-center gap-6 rounded-xl border border-slate-200 bg-white px-5 py-4">
      <svg viewBox="0 0 100 100" className="h-28 w-28 shrink-0 -rotate-90" role="img"
           aria-label={`${passed} of ${total} checks passed`}>
        <circle cx="50" cy="50" r={radius} fill="none" stroke="var(--color-slate-100, #f2e9dc)" strokeWidth="10" />
        {arcs.map((arc, index) => {
          if (arc.value <= 0) return null
          const length = (arc.value / total) * circumference
          // A 2px gap between neighbours, so two adjacent arcs never read as one.
          const dash = `${Math.max(length - 2, 0)} ${circumference - Math.max(length - 2, 0)}`
          const element = (
            <circle
              key={index}
              cx="50"
              cy="50"
              r={radius}
              fill="none"
              stroke={arc.color}
              strokeWidth="10"
              strokeDasharray={dash}
              strokeDashoffset={-offset}
              strokeLinecap="butt"
            />
          )
          offset += length
          return element
        })}
        <text
          x="50"
          y="50"
          transform="rotate(90 50 50)"
          textAnchor="middle"
          dominantBaseline="central"
          className="fill-slate-900 text-[22px] font-semibold"
        >
          {ratio(passed, total)}%
        </text>
      </svg>

      <div className="min-w-0 flex-1">
        <p className="text-lg font-semibold tracking-tight text-slate-900">
          {headline(exceptions, warnings)}
        </p>
        <p className="mt-1 text-sm text-slate-500">
          {passed} of {total} checks passed.
          {notRun > 0 ? ` ${notRun} could not run without more data.` : ''}
        </p>
        <Legend passed={passed} warnings={warnings} exceptions={exceptions} notRun={notRun} />
        {atStake > 0 ? (
          <p className="mt-2 text-sm text-slate-600">
            <span className="font-mono font-medium tabular-nums text-coral-ink">{sar(String(atStake))}</span>
            {' '}of VAT is at stake in what is open.
          </p>
        ) : null}
        {exceptions > 0 ? (
          <button type="button" onClick={onReview} className="btn-primary mt-3">
            Review the {exceptions}
          </button>
        ) : null}
      </div>
    </div>
  )
}

// ------------------------------------------------------------------- pieces

function ProportionBar({
  passed,
  warnings,
  exceptions,
  notRun,
  className = '',
}: Counts & { className?: string }) {
  const total = passed + warnings + exceptions + notRun || 1
  const segments = [
    { value: passed, className: 'bg-teal' },
    { value: warnings, className: 'bg-coral' },
    { value: exceptions, className: 'bg-coral-ink' },
    { value: notRun, className: 'bg-sand' },
  ].filter((segment) => segment.value > 0)

  return (
    // gap-0.5 is the 2px spacer that keeps two fills from reading as one.
    <div className={`flex h-2.5 w-full gap-0.5 overflow-hidden rounded-full bg-sand-soft ${className}`}>
      {segments.map((segment, index) => (
        <span
          key={index}
          className={`${segment.className} first:rounded-l-full last:rounded-r-full`}
          style={{ width: `${(segment.value / total) * 100}%` }}
        />
      ))}
    </div>
  )
}

/**
 * What the last round changed.
 *
 * Shown only from the second round on, because there is nothing to compare
 * against before that. Fewer open findings is the good direction and is drawn
 * as such; more is not an error, it is what a second round is for.
 */
function Movement({ current, previous }: { current: Counts; previous?: Counts | null }) {
  if (!previous) return null

  const moves = [
    { label: 'need a decision', now: current.exceptions, was: previous.exceptions },
    { label: 'warnings', now: current.warnings, was: previous.warnings },
    { label: 'could not run', now: current.notRun, was: previous.notRun },
  ].filter((move) => move.now !== move.was)

  if (moves.length === 0) {
    return (
      <p className="mt-3 text-xs text-slate-500">Nothing changed against the previous round.</p>
    )
  }

  return (
    <ul className="mt-3 flex flex-wrap gap-x-4 gap-y-1">
      {moves.map((move) => {
        const delta = move.now - move.was
        // Down is progress for every count here: a finding settled, a warning
        // cleared, a check that can now run.
        const better = delta < 0
        return (
          <li key={move.label} className="text-xs text-slate-500">
            <span className="font-medium tabular-nums text-slate-700">{move.now}</span> {move.label}
            <span className={`ml-1 font-medium tabular-nums ${better ? 'text-teal-ink' : 'text-gold-ink'}`}>
              {delta > 0 ? `+${delta}` : delta}
            </span>
          </li>
        )
      })}
    </ul>
  )
}

/** Names every colour, so identity never rests on hue alone. */
function Legend({ passed, warnings, exceptions, notRun }: Counts) {
  const entries = [
    { label: 'passed', value: passed, dot: 'bg-teal' },
    { label: 'warnings', value: warnings, dot: 'bg-coral' },
    { label: 'require review', value: exceptions, dot: 'bg-coral-ink' },
    { label: 'awaiting data', value: notRun, dot: 'bg-sand' },
  ].filter((entry) => entry.value > 0)

  return (
    <ul className="mt-3 flex flex-wrap gap-x-4 gap-y-1">
      {entries.map((entry) => (
        <li key={entry.label} className="flex items-center gap-1.5 text-xs text-slate-500">
          <span aria-hidden="true" className={`h-2 w-2 rounded-full ${entry.dot}`} />
          <span className="font-medium tabular-nums text-slate-700">{entry.value}</span>
          {entry.label}
        </li>
      ))}
    </ul>
  )
}
