import { PRIORITY_STYLES, sar } from '../../investigation/display'
import type { NeedState, ReturnAssessment, ReturnPopulation } from '../../investigation/types'
import { Chip, Notice } from './primitives'

/** Where the case stands on one document a line needs, in the auditor's words. */
const NEED_STATES: Record<NeedState, { label: string; tone: string }> = {
  HELD: { label: 'On the case', tone: 'bg-brand-50 text-brand-700 ring-brand-200' },
  OUTSTANDING: { label: 'Asked for, not yet received', tone: 'bg-sky-50 text-sky-700 ring-sky-200' },
  TO_REQUEST: { label: 'In the plan below', tone: 'bg-amber-50 text-amber-800 ring-amber-200' },
  BELOW_THRESHOLD: { label: 'Below threshold', tone: 'bg-slate-100 text-slate-500 ring-slate-200' },
  SET_ASIDE: { label: 'Not required here', tone: 'bg-white text-slate-500 ring-slate-300' },
}

/**
 * What the return declares, line by line, and the evidence each line needs.
 *
 * A return is a list of populations - standard-rated sales, the reduced rate,
 * supplies to government bodies, exports, imports, the reverse charge, the
 * adjustments - and each is tested against a different document. Kept apart
 * here for that reason, even where they share a box.
 *
 * The figure at stake and the priority are the engine's, from the return's own
 * lines and materiality. Whether a document is actually needed on this case is
 * weighed by the investigator, and what is asked for is the auditor's decision
 * in the plan below - this panel says why each line is or is not in it.
 */
export function ReturnPopulations({ assessment }: { assessment: ReturnAssessment }) {
  const { populations, nil, notRead } = assessment
  if (populations.length === 0 && nil.length === 0 && notRead.length === 0) return null

  const asked = populations.filter((population) =>
    population.needs.some((need) => need.state === 'TO_REQUEST'),
  ).length

  return (
    <section className="rounded-xl border border-slate-200 bg-white" aria-labelledby="return-populations">
      <div className="border-b border-slate-100 px-5 py-4">
        <h2 id="return-populations" className="text-sm font-semibold text-slate-900">
          What the return declares
        </h2>
        <p className="mt-0.5 max-w-3xl text-xs leading-relaxed text-slate-600">
          Each line is tested against its own evidence. {populations.length} line(s) carry a figure;{' '}
          {asked > 0
            ? `${asked} cannot be tested with what the case holds, and their documents are in the plan below.`
            : 'the case holds, or has asked for, what each of them needs.'}
        </p>
        <p className="mt-1 text-[11px] text-slate-500">
          Priority is the tax that turns on a line against materiality of SAR {sar(assessment.materiality)}
          {' '}({assessment.materialityBasis}). Below a quarter of that, a line is listed and not asked about.
        </p>
        {assessment.weighing?.note ? (
          <p className="mt-1 text-[11px] text-slate-500">{assessment.weighing.note}</p>
        ) : null}
      </div>

      {populations.length > 0 ? (
        <ul className="divide-y divide-slate-100">
          {populations.map((population) => (
            <PopulationRow key={population.key} population={population} />
          ))}
        </ul>
      ) : null}

      <div className="space-y-2 border-t border-slate-100 px-5 py-3">
        {nil.length > 0 ? (
          <p className="text-xs text-slate-500">
            <span className="font-medium text-slate-600">Nil on this return, so nothing is asked for: </span>
            {nil.join('; ')}.
          </p>
        ) : null}
        {notRead.length > 0 ? (
          <Notice tone="warn">
            The return states rows no line of the form matched, so they are in no population above.
            Check them on the return itself: {notRead.join('; ')}.
          </Notice>
        ) : null}
        {!assessment.linesKept ? (
          <Notice>
            This return was read before its lines were kept apart, and its file could not be read
            again, so each box is assessed as one population.
          </Notice>
        ) : null}
      </div>
    </section>
  )
}

function PopulationRow({ population }: { population: ReturnPopulation }) {
  const figures = [
    population.amount !== null ? `Value SAR ${sar(population.amount)}` : null,
    population.vat !== null ? `VAT SAR ${sar(population.vat)}` : null,
    population.adjustment !== null && Number(population.adjustment) !== 0
      ? `Adjustment SAR ${sar(population.adjustment)}`
      : null,
  ].filter(Boolean)

  return (
    <li className="grid gap-3 px-5 py-3.5 md:grid-cols-[minmax(0,1fr)_minmax(0,1.3fr)]">
      <div className="min-w-0">
        <div className="flex flex-wrap items-baseline gap-2">
          <span className="font-mono text-xs font-semibold text-slate-500 tabular-nums">{population.line}</span>
          <span className="text-sm font-medium text-slate-900">{population.treatmentLabel}</span>
          {population.priority ? (
            <Chip label={population.priority.toLowerCase()} tone={PRIORITY_STYLES[population.priority]} />
          ) : (
            <Chip label="below threshold" tone="bg-slate-100 text-slate-500 ring-slate-200" />
          )}
        </div>
        {population.label && population.label !== population.treatmentLabel ? (
          <p className="mt-0.5 text-xs text-slate-500" dir="auto">{population.label}</p>
        ) : null}
        <p className="mt-1 font-mono text-xs text-slate-700 tabular-nums">{figures.join(' · ')}</p>
        <p className="mt-1 text-xs text-slate-600">
          At stake <span className="font-mono tabular-nums">SAR {sar(population.atStake)}</span>
          <span className="text-slate-500"> - {population.atStakeBasis}</span>
        </p>
        <p className="mt-0.5 text-[11px] text-slate-500">{population.priorityReason}</p>
      </div>

      <ul className="space-y-1.5">
        {population.needs.map((need) => {
          const state = NEED_STATES[need.state]
          return (
            <li key={need.document} className="rounded-lg bg-slate-50 px-3 py-2">
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-xs font-medium text-slate-800">{need.label}</span>
                <Chip label={state.label} tone={state.tone} />
                {need.added ? (
                  <Chip label="Added by the investigation" tone="bg-violet-50 text-violet-700 ring-violet-200" />
                ) : null}
                {need.priority ? (
                  <Chip label={`${need.priority.toLowerCase()} for the investigation`}
                        tone={PRIORITY_STYLES[need.priority]} />
                ) : null}
              </div>
              <p className="mt-0.5 text-[11px] text-slate-600">{need.procedure}</p>
              {need.state === 'SET_ASIDE' || (need.weighed && need.why) ? (
                <p className="mt-0.5 text-[11px] text-slate-500">
                  <span className="font-medium">The investigation: </span>
                  {need.why || need.note}
                </p>
              ) : need.note && need.state !== 'BELOW_THRESHOLD' ? (
                <p className="mt-0.5 text-[11px] text-slate-500">{need.note}</p>
              ) : null}
            </li>
          )
        })}
      </ul>
    </li>
  )
}
