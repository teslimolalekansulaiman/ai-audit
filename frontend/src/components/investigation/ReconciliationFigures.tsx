import type { ReconciliationSide } from '../../investigation/types'

/**
 * Two figures the reconciliation screen reads better for having.
 *
 * `QuestionChip`   which of the four questions a side is
 * `EffectiveRate`  the rate the figures imply, against the rate they should
 *
 * Two others used to live here and were removed as misleading rather than
 * merely redundant. `SourcesGate` counted sources against a fixed three and
 * announced "2 of 3 attached", which asserts a set every case is supposed to
 * have - the same claim the readiness line on Documents was making about core
 * documents, and untrue for the same reason. `NetDirection` drew each side's
 * gap as a bar either side of a shared zero, which turned a difference nobody
 * had attributed to a source into a picture of a taxpayer understating tax.
 *
 * The differences themselves are unchanged and still on the screen, with their
 * direction stated in words on each side.
 */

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
        ? ' - the same, so the difference is whole transactions rather than the rate applied.'
        : ' - they differ, which points at the rate rather than the population.'}
    </p>
  )
}
