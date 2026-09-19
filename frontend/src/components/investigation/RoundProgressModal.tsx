import { useEffect, useState } from 'react'
import { investigationApi } from '../../investigation/api'
import type { RoundProgress } from '../../investigation/types'
import { SparkIcon } from '../Icons'

/** How often the screen asks what the round is doing. */
const POLL_MS = 1000

interface Props {
  caseId: string
  /** What the round is; shown while the first phase is still starting. */
  trigger: 'INITIAL' | 'ENHANCED'
  /** Set when the round failed, so the modal reports it instead of waiting. */
  error: string | null
  onClose: () => void
}

/**
 * What the round is doing, while it does it.
 *
 * A round takes minutes - the rules are quick, then every finding is reasoned
 * about by a model one at a time, and then everything the checks do not measure
 * is read: the regulations against this file, the register descriptions, the
 * bank wordings, the questions the totals raise. A spinner for the whole of
 * that cannot answer the question an auditor actually has, which is whether it
 * is working or stuck. So the phases are reported as they happen, and the ones
 * that repeat carry a count of how far through they are.
 *
 * The steps come from the server rather than a timer here. A staged animation
 * would be easier and would say the same thing whether or not anything was
 * happening, which is the failure this is meant to prevent.
 */
export function RoundProgressModal({ caseId, trigger, error, onClose }: Props) {
  const [progress, setProgress] = useState<RoundProgress | null>(null)

  useEffect(() => {
    if (error) return
    let cancelled = false
    const poll = async () => {
      try {
        const next = await investigationApi.roundProgress(caseId)
        if (!cancelled) setProgress(next)
      } catch {
        // A failed poll is not a failed round: the round is a separate request
        // and says so itself. Staying quiet beats reporting a problem the
        // auditor cannot act on.
      }
    }
    void poll()
    const timer = setInterval(poll, POLL_MS)
    return () => {
      cancelled = true
      clearInterval(timer)
    }
  }, [caseId, error])

  const steps = progress?.steps ?? []
  const current = steps.length > 0 ? steps[steps.length - 1] : null

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4 backdrop-blur-sm">
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="round-progress-title"
        aria-live="polite"
        className="w-full max-w-lg rounded-2xl bg-white p-6 shadow-2xl"
      >
        <div className="flex items-start gap-3">
          <span
            className={`mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-xl ${
              error ? 'bg-rose-50 text-rose-600' : 'bg-brand-50 text-brand-700'
            }`}
          >
            <SparkIcon className="h-5 w-5" />
          </span>
          <div className="min-w-0">
            <h2 id="round-progress-title" className="text-lg font-semibold text-slate-900">
              {error
                ? 'The investigation stopped'
                : trigger === 'INITIAL'
                  ? 'Running the initial investigation'
                  : 'Running the follow-up investigation'}
            </h2>
            <p className="mt-0.5 text-sm text-slate-500">
              {error
                ? 'Nothing was recorded against the case.'
                : 'The checks are quick. Explaining each finding, reading the regulations against the file and reading the registers each take model calls, so those are the slow parts.'}
            </p>
          </div>
        </div>

        {error ? (
          <p className="mt-4 rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm font-medium text-rose-700">
            {error}
          </p>
        ) : (
          <ol className="mt-5 space-y-3">
            {steps.length === 0 ? (
              <li className="flex items-center gap-3 text-sm text-slate-500">
                <Spinner />
                Starting.
              </li>
            ) : null}

            {steps.map((step, index) => {
              const isCurrent = index === steps.length - 1 && progress?.running !== false
              return (
                <li key={step.key} className="flex items-start gap-3 text-sm">
                  {isCurrent ? (
                    <Spinner />
                  ) : (
                    <span
                      aria-hidden="true"
                      className="mt-0.5 flex h-4 w-4 shrink-0 items-center justify-center rounded-full bg-emerald-100 text-[10px] font-bold text-emerald-700"
                    >
                      ✓
                    </span>
                  )}
                  <span className={`min-w-0 ${isCurrent ? 'text-slate-900' : 'text-slate-500'}`}>
                    {step.label}
                    {/* Only where the phase repeats: a count on a single
                        operation would imply progress nobody measured. */}
                    {step.total > 0 ? (
                      <span className="ml-1 font-medium text-slate-500">
                        — {step.done} of {step.total}
                      </span>
                    ) : null}
                  </span>
                </li>
              )
            })}
          </ol>
        )}

        {steps.length > 0 && current?.total ? (
          <div className="mt-5 h-1.5 w-full overflow-hidden rounded-full bg-slate-100">
            <div
              className="h-full rounded-full bg-brand-600 transition-all duration-500"
              style={{ width: `${Math.round((current.done / current.total) * 100)}%` }}
            />
          </div>
        ) : null}

        <div className="mt-6 flex justify-end">
          <button
            type="button"
            onClick={onClose}
            className={error ? 'btn-primary' : 'btn-secondary'}
            // Closing hides the modal; it does not stop the round, and saying
            // "Cancel" would promise something this button does not do.
            title={error ? undefined : 'The round carries on in the background'}
          >
            {error ? 'Close' : 'Hide this'}
          </button>
        </div>
      </div>
    </div>
  )
}

function Spinner() {
  return (
    <span
      aria-hidden="true"
      className="mt-0.5 h-4 w-4 shrink-0 animate-spin rounded-full border-2 border-brand-200 border-t-brand-600"
    />
  )
}
