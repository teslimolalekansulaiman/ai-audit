import { humanise, sar } from '../../investigation/display'
import type { Reconciliation, ReconciliationView } from '../../investigation/types'
import { EmptyState, Figure, Notice, Panel } from './primitives'

export function ReconciliationTab({ view }: { view: ReconciliationView }) {
  if (view.reconciliations.length === 0) {
    return (
      <EmptyState
        title="Nothing to reconcile yet"
        message="A reconciliation appears once both sides of it are available — the VAT return and the matching register."
      />
    )
  }

  return (
    <div className="space-y-5">
      {view.reconciliations.map((entry) => (
        <Bridge key={entry.kind} entry={entry} />
      ))}
      <div className="space-y-2">
        {view.notices.map((notice) => (
          <Notice key={notice} tone="warn">{notice}</Notice>
        ))}
      </div>
    </div>
  )
}

function Bridge({ entry }: { entry: Reconciliation }) {
  const unexplained = Number(entry.unexplained ?? 0)
  const reconciled = Math.abs(unexplained) < 1

  const steps = [
    { label: 'Declared', value: entry.declared, source: entry.declaredSource },
    { label: 'Reconstructed', value: entry.reconstructed, source: entry.reconstructedSource },
    { label: 'Explained', value: entry.explained, source: 'Structural reconciling items' },
    { label: 'Unexplained', value: entry.unexplained, source: 'Remaining difference' },
  ]

  return (
    <Panel
      title={entry.label}
      subtitle={`${entry.declaredSource} vs ${entry.reconstructedSource}`}
      action={
        <span
          className={`inline-flex items-center rounded-full px-2.5 py-1 text-[11px] font-medium ring-1 ring-inset ${
            reconciled
              ? 'bg-brand-50 text-brand-700 ring-brand-200'
              : 'bg-rose-50 text-rose-700 ring-rose-200'
          }`}
        >
          {reconciled ? 'Reconciles' : `Unexplained SAR ${sar(entry.unexplained)}`}
        </span>
      }
    >
      <div className="grid gap-px bg-slate-100 sm:grid-cols-4">
        {steps.map((step, index) => (
          <div
            key={step.label}
            className={`bg-white px-5 py-4 ${index === 3 && !reconciled ? 'bg-rose-50/50' : ''}`}
          >
            <p className="text-[11px] tracking-wide text-slate-500 uppercase">{step.label}</p>
            <p className="mt-1">
              <Figure
                value={sar(step.value)}
                className={index === 3 && !reconciled ? 'text-base font-semibold text-rose-700' : 'text-base'}
              />
            </p>
            <p className="mt-1 text-[11px] leading-snug text-slate-400">{step.source}</p>
          </div>
        ))}
      </div>

      {entry.items.length > 0 ? (
        <div className="border-t border-slate-200 px-5 py-3">
          <p className="text-xs font-medium text-slate-700">Explained differences</p>
          <ul className="mt-2 space-y-1.5">
            {entry.items.map((item, index) => (
              <li key={index} className="flex flex-wrap items-center justify-between gap-2 text-xs">
                <span className="text-slate-600">
                  <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-medium text-slate-600">
                    {humanise(item.category)}
                  </span>{' '}
                  {item.label}
                </span>
                <span className="flex items-center gap-3">
                  <span className="text-[10px] text-slate-400">
                    {item.classifiedBy === 'SYSTEM_PROPOSED' ? 'system-proposed' : 'auditor-confirmed'}
                  </span>
                  <Figure value={sar(item.amount)} className="text-xs" />
                </span>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </Panel>
  )
}
