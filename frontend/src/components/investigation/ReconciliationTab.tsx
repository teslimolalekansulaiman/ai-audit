import { humanise, sar } from '../../investigation/display'
import type {
  Reconciliation, ReconciliationSide, ReconciliationView,
} from '../../investigation/types'
import { ExceptionLog } from './ExceptionLog'
import { Figure, Notice } from './primitives'

/**
 * Reconciliation: what the return declares, against what the documents support.
 *
 * Ordered the way an auditor reads rather than the way the data was computed.
 * The net position comes first because it is the only figure here that is tax
 * rather than a subtotal - output overstated and input overstated by the same
 * amount is two large differences and no money, while output understated with
 * input overstated is two differences pointing the same way and is an
 * assessment. Nothing else on the screen distinguishes those two cases.
 *
 * Then each side, with the consideration and the tax on it on one panel. They
 * used to be four sibling panels, which was wrong: sales value and output VAT
 * are one reconciliation seen at two levels, and the pair says something
 * neither says alone. A base that differs while the tax agrees is a
 * classification question. A tax that differs while the base agrees is a rate
 * question. Both differing is a population question. That sentence is derived
 * in Python from which of the two differs and is printed above the figures.
 *
 * The rule exceptions sit below all of it. They are how the engine found the
 * difference; the bridges are the difference.
 */
export function ReconciliationTab({ caseId, view }: { caseId: string; view: ReconciliationView }) {
  const sides = view.sides ?? []

  return (
    <div className="space-y-6">
      {sides.length === 0 ? null : (
        <div className="space-y-4">
          {sides.map((side) => (
            <Side key={side.side} side={side} />
          ))}
          {view.notices.length > 0 ? (
            <div className="space-y-2">
              {view.notices.map((notice) => (
                <Notice key={notice} tone="warn">{notice}</Notice>
              ))}
            </div>
          ) : null}
          <p className="text-xs text-slate-500">
            From round {view.roundNumber}. Unlike the checks below, a bridge is pinned to the round
            that built it.
          </p>
        </div>
      )}

      <div className={sides.length === 0 ? '' : 'border-t border-slate-200 pt-5'}>
        {sides.length === 0 ? null : (
          <div className="mb-4">
            <h2 className="text-sm font-semibold text-slate-900">The checks behind these figures</h2>
            <p className="mt-0.5 text-xs text-slate-500">
              Every cross-document rule, including the ones still waiting on a document — a short
              list of exceptions means the documents agree only if everything was able to run.
            </p>
          </div>
        )}
        <ExceptionLog
          caseId={caseId}
          phase={2}
          emptyTitle="Nothing to reconcile yet"
          emptyMessage="A reconciliation needs both sides. Attach the VAT return and a register to start, then the bank statement and trial balance for the rest."
        />
      </div>
    </div>
  )
}

/** One half of the return: the consideration, and the tax charged on it. */
function Side({ side }: { side: ReconciliationSide }) {
  const gap = side.unexplainedVat === null ? null : Number(side.unexplainedVat)
  const settled = gap !== null && Math.abs(gap) < 1
  const isOverview = side.side === 'OVERVIEW'

  return (
    <section
      className={`overflow-hidden rounded-xl border ${
        isOverview ? 'border-slate-300 bg-white shadow-sm' : 'border-slate-200 bg-white'
      }`}
    >
      <header
        className={`flex flex-wrap items-start justify-between gap-3 px-5 py-4 ${
          isOverview ? 'bg-slate-50' : ''
        }`}
      >
        <div className="min-w-0">
          <h3 className={`font-semibold text-slate-900 ${isOverview ? 'text-base' : 'text-sm'}`}>
            {side.label}
          </h3>
          <p className="mt-1 max-w-3xl text-xs leading-relaxed text-slate-600">{side.reading}</p>
        </div>
        {gap === null ? null : (
          <span
            className={`inline-flex shrink-0 items-center rounded-full px-3 py-1 text-xs font-medium ring-1 ring-inset ${
              settled
                ? 'bg-brand-50 text-brand-700 ring-brand-200'
                : 'bg-rose-50 text-rose-700 ring-rose-200'
            }`}
          >
            {settled ? 'Reconciles' : `SAR ${sar(side.unexplainedVat)} unexplained`}
          </span>
        )}
      </header>

      <div className="divide-y divide-slate-100 border-t border-slate-200">
        {side.entries.map((entry) => (
          <Level key={entry.kind} entry={entry} />
        ))}
      </div>
    </section>
  )
}

/**
 * One level of a side — the consideration, or the tax on it.
 *
 * Four figures across, in the order the reconciliation is argued: what was
 * declared, what the documents reconstruct, how much of the gap has a known
 * cause, and what is left. The last is the only one that is a question.
 */
function Level({ entry }: { entry: Reconciliation }) {
  const unexplained = Number(entry.unexplained ?? 0)
  const reconciled = Math.abs(unexplained) < 1

  const steps = [
    { label: 'Declared', value: entry.declared, source: entry.declaredSource },
    { label: 'Reconstructed', value: entry.reconstructed, source: entry.reconstructedSource },
    { label: 'Explained', value: entry.explained, source: explainedSource(entry) },
    { label: 'Unexplained', value: entry.unexplained, source: 'What is left to account for' },
  ]

  return (
    <div>
      <div className="flex items-center gap-2 px-5 pt-3">
        <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-medium tracking-wide text-slate-600 uppercase">
          {entry.measures === 'tax' ? 'Tax' : 'Consideration'}
        </span>
        <span className="text-xs font-medium text-slate-700">{entry.label}</span>
      </div>

      <div className="mt-2 grid gap-px bg-slate-100 sm:grid-cols-4">
        {steps.map((step, index) => (
          <div
            key={step.label}
            className={`px-5 py-3 ${index === 3 && !reconciled ? 'bg-rose-50/60' : 'bg-white'}`}
          >
            <p className="text-[11px] tracking-wide text-slate-500 uppercase">{step.label}</p>
            <p className="mt-1">
              <Figure
                value={sar(step.value)}
                className={
                  index === 3 && !reconciled
                    ? 'text-base font-semibold text-rose-700'
                    : 'text-base'
                }
              />
            </p>
            <p className="mt-1 text-[11px] leading-snug text-slate-400">{step.source}</p>
          </div>
        ))}
      </div>

      {entry.items.length > 0 ? (
        <div className="bg-slate-50/60 px-5 py-3">
          <p className="text-xs font-medium text-slate-700">
            What accounts for part of this difference
          </p>
          <ul className="mt-2 space-y-1.5">
            {entry.items.map((item, index) => (
              <li key={index} className="flex flex-wrap items-center justify-between gap-2 text-xs">
                <span className="text-slate-600">
                  <span className="rounded bg-white px-1.5 py-0.5 text-[10px] font-medium text-slate-600 ring-1 ring-slate-200 ring-inset">
                    {humanise(item.category)}
                  </span>{' '}
                  {item.label}
                </span>
                <span className="flex items-center gap-3">
                  <span className="text-[10px] text-slate-400">
                    {item.classifiedBy === 'SYSTEM_PROPOSED'
                      ? 'proposed by the engine'
                      : 'confirmed by the auditor'}
                  </span>
                  <Figure value={sar(item.amount)} className="text-xs" />
                </span>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </div>
  )
}

/**
 * What "explained" means here, said rather than assumed.
 *
 * It is not a judgement that the difference is acceptable. It is the part with
 * a cause the engine can point at — import VAT declared on the return but never
 * on an invoice line, most often — and it is subtracted before anything is
 * called unexplained precisely so that a compliant importer is not reported as
 * a discrepancy.
 */
function explainedSource(entry: Reconciliation): string {
  return entry.items.length === 0
    ? 'Nothing structural accounts for any of this gap'
    : `${entry.items.length} reconciling item(s) with a cause behind them`
}
