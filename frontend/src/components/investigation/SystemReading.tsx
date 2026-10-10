/**
 * The system's reading of an issue: what might explain it, and what would
 * settle each explanation.
 *
 * It arrived as one block of text - every explanation and every document
 * that would settle it run together, the documents in Python's brackets - and
 * an auditor had to take it apart before they could work from it. It is laid
 * out the way it is worked: the question worth asking first, then one
 * explanation to a row, each opening onto the documents that would confirm or
 * eliminate it. The first is open; the rest open on demand.
 *
 * Still advice, and still the system's: nothing here is a decision, and the
 * words are the model's own, read back into the parts it wrote them in.
 */

import type { Narrative, NarrativeReading } from '../../investigation/types'
import { ModelText } from './primitives'

export function SystemReading({ narratives }: { narratives: Narrative[] }) {
  const readings = narratives
    .map((narrative) => narrative.reading)
    .filter((reading): reading is NarrativeReading => !!reading && reading.explanations.length > 0)
  // Whatever did not read as a hypothesis is shown as it was written rather
  // than dropped.
  const unread = narratives.filter(
    (narrative) => !narrative.reading || narrative.reading.explanations.length === 0,
  )
  const askFirst = readings.map((reading) => reading.askFirst).find(Boolean)
  const explanations = readings.flatMap((reading) => reading.explanations)

  return (
    <div className="space-y-2.5">
      {askFirst ? (
        <div className="rounded-lg border border-violet-200 bg-violet-50 px-3 py-2">
          <p className="text-[10px] font-semibold tracking-wide text-violet-700 uppercase">
            Worth asking first
          </p>
          <p className="mt-0.5 text-xs leading-relaxed text-violet-950" dir="auto">
            {askFirst}
          </p>
        </div>
      ) : null}

      {explanations.length > 0 ? (
        <div>
          <p className="mb-1.5 text-[11px] text-slate-500">
            {explanations.length === 1
              ? 'One possible explanation, and what would settle it.'
              : `${explanations.length} possible explanations. Open one to see what would settle it.`}
          </p>
          <ol className="space-y-1.5">
            {explanations.map((entry, index) => (
              <li key={index}>
                <details
                  className="group rounded-lg border border-slate-200 bg-white open:border-violet-200"
                  open={index === 0}
                >
                  <summary className="flex cursor-pointer list-none items-start gap-2.5 px-3 py-2 [&::-webkit-details-marker]:hidden">
                    <span className="mt-px flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-violet-100 font-mono text-[10px] font-semibold text-violet-700">
                      {index + 1}
                    </span>
                    <span className="min-w-0 flex-1 text-xs leading-relaxed text-slate-800" dir="auto">
                      {entry.explanation}
                    </span>
                    {entry.settledBy.length > 0 ? (
                      <span className="mt-px shrink-0 rounded-full bg-slate-100 px-1.5 py-px text-[10px] whitespace-nowrap text-slate-600">
                        {entry.settledBy.length === 1 ? '1 thing settles it' : `${entry.settledBy.length} things settle it`}
                      </span>
                    ) : null}
                    <span
                      aria-hidden="true"
                      className="mt-0.5 shrink-0 text-[10px] text-slate-400 transition group-open:rotate-90"
                    >
                      ▸
                    </span>
                  </summary>
                  <div className="border-t border-slate-100 py-2 pr-3 pl-10">
                    {entry.settledBy.length > 0 ? (
                      <>
                        <p className="text-[10px] font-semibold tracking-wide text-slate-500 uppercase">
                          What would settle it
                        </p>
                        <ul className="mt-1 space-y-1">
                          {entry.settledBy.map((item, at) => (
                            <li key={at} className="flex gap-2 text-xs leading-relaxed text-slate-700">
                              <span
                                aria-hidden="true"
                                className="mt-[5px] h-2 w-2 shrink-0 rounded-[3px] border border-slate-400"
                              />
                              <span dir="auto">{item}</span>
                            </li>
                          ))}
                        </ul>
                      </>
                    ) : (
                      <p className="text-[11px] text-slate-500">
                        The reading named nothing that would settle this one.
                      </p>
                    )}
                  </div>
                </details>
              </li>
            ))}
          </ol>
        </div>
      ) : null}

      {unread.map((narrative, index) => (
        <ModelText key={`text-${index}`} content={narrative.content} />
      ))}
    </div>
  )
}
