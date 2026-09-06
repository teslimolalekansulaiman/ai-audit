import { useCallback, useEffect, useState } from 'react'
import { investigationApi } from '../../investigation/api'
import { humanise, sar } from '../../investigation/display'
import type {
  Breakdown, DocumentObservation, LineComparison, MatchState, Reconciliation,
  ReconciliationSide, ReconciliationView,
} from '../../investigation/types'
import { ChevronIcon } from '../Icons'
import { StateNotice } from '../StateNotice'
import { ExceptionLog } from './ExceptionLog'
import { LooseObservations } from './DocumentObservations'
import { Chip, Figure, Notice } from './primitives'
import { EffectiveRate, QuestionChip } from './ReconciliationFigures'
import { Attribution, QuestionGrid, ThreeWay } from './ThreeWay'

type FigureName = 'declared' | 'reconstructed' | 'unexplained'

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
export function ReconciliationTab({ caseId, round, view }: {
  caseId: string
  round: number | null
  view: ReconciliationView
}) {
  const sides = view.sides ?? []

  const overview = sides.find((side) => side.side === 'OVERVIEW') ?? null
  const halves = sides.filter((side) => side.side !== 'OVERVIEW')

  /**
   * What the documents behind these bridges are.
   *
   * A scrubbed purchase register is why the input-VAT reconciliation is short
   * of the rows it would otherwise have tested, and REC-INP-002 is one of the
   * checks the observation qualifies. Showing the difference and withholding
   * the reason for it would be the false pass the engine exists to refuse - so
   * it leads the screen here rather than sitting inside the collapsed rule log
   * at the bottom, which is the only place the log renders on a case that has
   * bridges at all.
   */
  const [observations, setObservations] = useState<DocumentObservation[]>([])
  const takeObservations = useCallback((found: DocumentObservation[]) => setObservations(found), [])

  return (
    <div className="space-y-6">
      <LooseObservations observations={observations} />

      {sides.length === 0 ? null : (
        <div className="space-y-4">
          {/* 1 - The answer. */}
          {overview ? (
            <NetPosition side={overview} reading={view.netReading} caseId={caseId} round={round} />
          ) : null}

          {/* 2 and 3 - Each half of the return, same shape, so the eye
                 compares them without re-learning the screen. */}
          {halves.map((side) => (
            <Side key={side.side} caseId={caseId} round={round} side={side} />
          ))}

          {/* 4 - The caveats and the rules behind the figures, kept in full
                 and folded away. */}
          <details className="overflow-hidden rounded-xl border border-slate-200 bg-slate-50/70">
            <summary className="cursor-pointer px-5 py-3.5 text-sm transition hover:bg-slate-100/70">
              <span className="font-medium text-slate-900">
                The caveats, and the rules behind these figures
              </span>
              <span className="ml-2 text-xs text-slate-500">
                {view.notices.length} standing notice(s) &middot; every cross-document check and its
                disposition
              </span>
            </summary>
            <div className="space-y-4 border-t border-slate-200 px-5 py-5">
              {view.notices.map((notice) => (
                <Notice key={notice} tone="warn">{notice}</Notice>
              ))}
              <p className="text-xs text-slate-500">
                From round {view.roundNumber}. Unlike the checks below, a bridge is pinned to the
                round that built it. What an exception <em>means</em> for the audit is in
                Investigation, where the same issues carry their evidence and reasoning.
              </p>
              <ExceptionLog
                caseId={caseId}
                phase={2}
                onObservations={takeObservations}
                emptyTitle="Nothing to reconcile yet"
                emptyMessage="A reconciliation needs both sides. Attach the VAT return and a register to start, then the bank statement and trial balance for the rest."
              />
            </div>
          </details>
        </div>
      )}

      {sides.length === 0 ? (
        <ExceptionLog
          caseId={caseId}
          phase={2}
          onObservations={takeObservations}
          emptyTitle="Nothing to reconcile yet"
          emptyMessage="A reconciliation needs both sides. Attach the VAT return and a register to start, then the bank statement and trial balance for the rest."
        />
      ) : null}
    </div>
  )
}

/**
 * The net position, and the sentence that says which way it points.
 *
 * Given its own shape rather than being the first of three identical panels:
 * it is the only figure on the screen that is tax rather than a subtotal, and
 * the only one an assessment is written from.
 */
function NetPosition({ side, reading, caseId, round }: {
  side: ReconciliationSide
  reading: string
  caseId: string
  round: number | null
}) {
  const gap = side.verdict.taxGap === null ? null : Number(side.verdict.taxGap)
  const settled = gap !== null && Math.abs(gap) < 1

  return (
    <section
      className={`overflow-hidden rounded-xl border bg-white ${
        settled ? 'border-slate-300' : 'border-rose-300'
      }`}
    >
      <header className="flex flex-wrap items-start justify-between gap-4 px-5 py-4">
        <div className="min-w-0">
          <p className="text-[11px] font-semibold tracking-wider text-slate-400 uppercase">
            {side.label}
          </p>
          <p className="mt-1 max-w-3xl text-base leading-snug font-semibold text-slate-900">
            {reading || side.reading}
          </p>
        </div>
        {gap === null ? null : (
          <span className="shrink-0 text-right">
            <Figure
              value={sar(String(Math.abs(gap)))}
              className={`text-xl ${settled ? 'text-slate-700' : 'text-rose-700'}`}
            />
            <span className="block text-[11px] text-slate-400">net tax difference</span>
          </span>
        )}
      </header>

      <div className="divide-y divide-slate-100 border-t border-slate-200">
        {side.entries.map((entry) => (
          <Level key={entry.kind} caseId={caseId} round={round} entry={entry} />
        ))}
      </div>
    </section>
  )
}

/** One half of the return: the consideration, and the tax charged on it. */
function Side({ caseId, round, side }: {
  caseId: string
  round: number | null
  side: ReconciliationSide
}) {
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
        <div className="flex shrink-0 flex-wrap items-center gap-2">
          <QuestionChip question={side.verdict.question} />
          {gap === null ? null : (
            <span
              className={`inline-flex items-center rounded-full px-3 py-1 text-xs font-medium ring-1 ring-inset ${
                settled
                  ? 'bg-brand-50 text-brand-700 ring-brand-200'
                  : 'bg-rose-50 text-rose-700 ring-rose-200'
              }`}
            >
              {settled ? 'Reconciles' : `SAR ${sar(side.unexplainedVat)} difference`}
            </span>
          )}
        </div>
      </header>

      {/* Two identical rates say the gap is whole transactions rather than
          mispriced tax, which is a different question to ask the taxpayer. */}
      <div className="px-5 pb-3">
        <EffectiveRate side={side} />
      </div>

      {/* The three sources drawn as the triangle they are, on both sides. A
          missing source is a dashed point and a dashed edge, never an absence:
          a comparison an auditor cannot see missing is a clean result they
          have no reason to doubt. */}
      {side.triangle ? (
        <div className="border-t border-slate-100 px-5 py-4">
          <div className="flex flex-wrap items-start justify-between gap-6">
            <ThreeWay triangle={side.triangle} side={side} />
            <QuestionGrid question={side.verdict.question} />
          </div>
        </div>
      ) : null}

      {/* The register against the invoices, line by line. Drawn only where
          both are attached, which is the same condition that lets the third
          edge of the triangle exist at all. */}
      {side.triangle?.lines ? (
        <div className="px-5 pb-4">
          <LineComparisonPanel comparison={side.triangle.lines} />
        </div>
      ) : null}

      {/* What accounts for the difference, tested against the rows rather than
          asserted: one invoice and four hundred variances are the same number
          and different audits. */}
      {side.attribution ? (
        <div className="px-5 pb-4">
          <Attribution side={side} />
        </div>
      ) : null}

      <div className="divide-y divide-slate-100 border-t border-slate-200">
        {side.entries.map((entry) => (
          <Level key={entry.kind} caseId={caseId} round={round} entry={entry} />
        ))}
      </div>
    </section>
  )
}

/** How a pairing reads at a glance. Ambiguity is the one that stops the eye. */
const PAIRING_TONE: Record<MatchState, string> = {
  AMBIGUOUS: 'bg-violet-50 text-violet-700 ring-violet-200',
  MATCHED: 'bg-amber-50 text-amber-800 ring-amber-200',
  ONLY_LEFT: 'bg-rose-50 text-rose-700 ring-rose-200',
  ONLY_RIGHT: 'bg-sky-50 text-sky-700 ring-sky-200',
}

const PAIRING_LABEL: Record<MatchState, string> = {
  AMBIGUOUS: 'Ambiguous',
  MATCHED: 'Differs',
  ONLY_LEFT: 'Booked only',
  ONLY_RIGHT: 'Cleared only',
}

/**
 * The register against the invoices, one transaction at a time.
 *
 * The legs above answer how much. This answers which, and the two fail
 * differently: two populations can agree to the riyal while describing
 * different documents, and only this says so.
 *
 * Only the pairings worth attention are listed — everything except the matched
 * lines that agreed. A screen listing two thousand agreements hides the six
 * that did not, and the six are the audit.
 */
function LineComparisonPanel({ comparison }: { comparison: LineComparison | null }) {
  const [open, setOpen] = useState(false)
  if (!comparison) return null

  const counts: [string, number][] = [
    ['matched', comparison.matched],
    ['differing', comparison.differing],
    ['booked but not cleared', comparison.onlyLeft],
    ['cleared but not booked', comparison.onlyRight],
    ['ambiguous', comparison.ambiguous],
  ]

  return (
    <div className="mt-3 rounded-lg border border-slate-200 bg-white px-4 py-3">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h5 className="text-[11px] font-semibold tracking-wide text-slate-600 uppercase">
          Transaction by transaction
        </h5>
        <span className="text-[11px] text-slate-500">
          {counts.filter(([, n]) => n > 0).map(([label, n]) => `${n} ${label}`).join(' · ')}
        </span>
      </div>
      <p className="mt-1 max-w-3xl text-xs leading-relaxed text-slate-600">{comparison.reading}</p>

      {comparison.pairs.length > 0 ? (
        <>
          <button
            type="button"
            onClick={() => setOpen((value) => !value)}
            className="mt-2 flex items-center gap-1.5 text-xs text-brand-700 hover:underline"
          >
            <ChevronIcon className={`h-3.5 w-3.5 transition ${open ? '' : '-rotate-90'}`} />
            {open ? 'Hide' : 'Show'} the {comparison.pairs.length} that need looking at
          </button>
          {open ? (
            <div className="mt-2 overflow-x-auto rounded-lg border border-slate-200">
              <table className="w-full min-w-[560px] text-left text-xs">
                <thead className="bg-slate-50 text-[10px] tracking-wide text-slate-500 uppercase">
                  <tr>
                    <th className="px-3 py-1.5 font-medium">Reference</th>
                    <th className="px-3 py-1.5 font-medium">State</th>
                    <th className="px-3 py-1.5 font-medium">What differs</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {comparison.pairs.map((pair, index) => (
                    <tr key={`${pair.reference}-${index}`}>
                      <td className="px-3 py-1.5 align-top font-mono text-[11px] text-slate-700">
                        {pair.reference}
                        {pair.keyFields.length > 1 ? (
                          <span className="ml-1 text-[10px] text-slate-400" title="The reference alone did not identify one line; the amount separated them.">
                            +amount
                          </span>
                        ) : null}
                      </td>
                      <td className="px-3 py-1.5 align-top">
                        <Chip label={PAIRING_LABEL[pair.state]} tone={PAIRING_TONE[pair.state]} />
                      </td>
                      <td className="px-3 py-1.5 align-top text-slate-600">
                        {pair.reason ? (
                          <span className="text-violet-800">{pair.reason}</span>
                        ) : pair.differences.length > 0 ? (
                          <ul className="space-y-0.5">
                            {pair.differences.map((difference) => (
                              <li key={difference.field}>
                                {difference.label}:{' '}
                                <span className="font-mono text-[11px]">{difference.left}</span>
                                {' vs '}
                                <span className="font-mono text-[11px]">{difference.right}</span>
                              </li>
                            ))}
                          </ul>
                        ) : (
                          <span className="text-slate-400">—</span>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : null}
        </>
      ) : null}
    </div>
  )
}

/**
 * One level of a side — the consideration, or the tax on it.
 *
 * Four figures across, in the order the reconciliation is argued: what was
 * declared, what the documents reconstruct, how much of the gap has a known
 * cause, and what is left. The last is the only one that is a question.
 */
function Level({ caseId, round, entry }: {
  caseId: string
  round: number | null
  entry: Reconciliation
}) {
  const [open, setOpen] = useState<FigureName | null>(null)
  const unexplained = Number(entry.unexplained ?? 0)
  const reconciled = Math.abs(unexplained) < 1

  const steps: { name: FigureName; label: string; value: string | null; source: string }[] = [
    { name: 'declared', label: 'Declared', value: entry.declared, source: entry.declaredSource },
    {
      name: 'reconstructed',
      label: 'Reconstructed',
      value: entry.reconstructed,
      source: entry.reconstructedSource,
    },
    {
      name: 'unexplained',
      label: 'Unexplained',
      value: entry.unexplained,
      source: 'What is left to account for',
    },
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
        {steps.map((step, index) => {
          const isOpen = open === step.name
          return (
            <button
              key={step.label}
              type="button"
              onClick={() => setOpen(isOpen ? null : step.name)}
              aria-expanded={isOpen}
              className={`px-5 py-3 text-left transition ${
                index === 3 && !reconciled ? 'bg-rose-50/60 hover:bg-rose-50' : 'bg-white hover:bg-slate-50'
              } ${isOpen ? 'ring-brand-400 ring-2 ring-inset' : ''}`}
            >
              <p className="flex items-center gap-1 text-[11px] tracking-wide text-slate-500 uppercase">
                {step.label}
                <ChevronIcon
                  className={`h-3 w-3 text-slate-400 transition ${isOpen ? 'rotate-90' : ''}`}
                />
              </p>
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
            </button>
          )
        })}
      </div>

      {open ? (
        // Keyed so a different figure mounts a fresh panel rather than clearing
        // the previous one's state on the way in - which would flash the old
        // number under the new heading.
        <BreakdownPanel
          key={`${entry.kind}:${open}:${round ?? 'latest'}`}
          caseId={caseId}
          round={round}
          kind={entry.kind}
          figure={open}
        />
      ) : null}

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
 * What one figure is made of, fetched when an auditor opens it.
 *
 * Deliberately three different shapes, because the three figures are behind in
 * three different ways and flattening that would be the lie worth avoiding. A
 * declared figure has no transactions behind it at all — the taxpayer asserted
 * a number, and the boxes are all there is to show. A reconstructed one is a
 * population, listed largest first because that is where a difference is
 * usually found. An unexplained one is a residual: nothing is behind it, and saying so
 * plainly is more use than a list of transactions that might be the cause.
 */
function BreakdownPanel({ caseId, round, kind, figure }: {
  caseId: string
  round: number | null
  kind: string
  figure: FigureName
}) {
  const [data, setData] = useState<Breakdown | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let cancelled = false
    investigationApi
      .breakdown(caseId, kind, figure, round)
      .then((value) => { if (!cancelled) setData(value) })
      .catch((cause: unknown) => {
        if (!cancelled) setError(cause instanceof Error ? cause.message : 'Could not open this figure.')
      })
    return () => { cancelled = true }
  }, [caseId, kind, figure, round])

  if (error) return <div className="px-5 py-3"><StateNotice tone="error" title="Could not open" message={error} /></div>
  if (!data) {
    return <p className="bg-slate-50/60 px-5 py-3 text-xs text-slate-500">Opening…</p>
  }

  return (
    <div className="border-t border-slate-200 bg-slate-50/60 px-5 py-4">
      <p className="max-w-4xl text-xs leading-relaxed text-slate-600">{data.basis}</p>

      {data.boxes.length > 0 ? (
        <ul className="mt-3 space-y-1.5">
          {data.boxes.map((box) => (
            <li key={box.boxCode} className="flex flex-wrap items-center justify-between gap-2 text-xs">
              <span className="text-slate-700">
                <span className="rounded bg-white px-1.5 py-0.5 text-[10px] font-medium text-slate-600 ring-1 ring-slate-200 ring-inset">
                  Box {box.boxCode}
                </span>{' '}
                {box.label}
              </span>
              <span className="flex items-center gap-4">
                <span className="text-[11px] text-slate-500">
                  net <Figure value={sar(box.amount)} className="text-[11px]" />
                </span>
                <Figure value={sar(box.vat)} className="text-xs" />
              </span>
            </li>
          ))}
        </ul>
      ) : null}

      {data.items.length > 0 ? (
        <ul className="mt-3 space-y-1.5">
          {data.items.map((item, index) => (
            <li key={index} className="flex flex-wrap items-center justify-between gap-2 text-xs">
              <span className="text-slate-700">
                <span className="rounded bg-white px-1.5 py-0.5 text-[10px] font-medium text-slate-600 ring-1 ring-slate-200 ring-inset">
                  {humanise(item.category)}
                </span>{' '}
                {item.label}
              </span>
              <span className="flex items-center gap-3">
                <span className="text-[10px] text-slate-400">{item.source}</span>
                <Figure value={sar(item.amount)} className="text-xs" />
              </span>
            </li>
          ))}
        </ul>
      ) : null}

      {data.lines.length > 0 ? (
        <div className="mt-3 overflow-x-auto">
          <table className="w-full min-w-[46rem] text-left text-xs">
            <thead className="text-[10px] tracking-wide text-slate-500 uppercase">
              <tr className="border-b border-slate-200">
                <th className="py-1.5 pr-3 font-medium">Reference</th>
                <th className="py-1.5 pr-3 font-medium">Date</th>
                <th className="py-1.5 pr-3 font-medium">Counterparty</th>
                <th className="py-1.5 pr-3 font-medium">Description</th>
                <th className="py-1.5 pr-3 text-right font-medium">Counterpart</th>
                <th className="py-1.5 text-right font-medium">Contributes</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-200/70">
              {data.lines.map((line) => (
                <tr key={line.rowId}>
                  <td className="py-1.5 pr-3 font-medium text-slate-700">{line.reference}</td>
                  <td className="py-1.5 pr-3 text-slate-500">{line.invoiceDate || '—'}</td>
                  <td className="max-w-[12rem] truncate py-1.5 pr-3 text-slate-600">
                    {line.counterparty || '—'}
                  </td>
                  <td className="max-w-[18rem] truncate py-1.5 pr-3 text-slate-500">
                    {line.description || '—'}
                  </td>
                  <td className="py-1.5 pr-3 text-right text-slate-400">
                    <Figure value={sar(line.counterpart)} className="text-xs" />
                  </td>
                  <td className="py-1.5 text-right">
                    <Figure value={sar(line.amount)} className="text-xs" />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {data.lineCount > data.lines.length ? (
            <p className="mt-2 text-[11px] text-slate-500">
              {data.lines.length} of {data.lineCount} line(s) shown. All {data.lineCount} are in the
              total of <Figure value={sar(data.lineTotal)} className="text-[11px]" />.
            </p>
          ) : null}
        </div>
      ) : null}
    </div>
  )
}
