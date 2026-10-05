/**
 * The handoff out of Documents: everything is established, now analyse it.
 *
 * Documents is one activity - get the file in, and settle what is in it - and
 * this is its last control. The order matters more than the placement: every
 * check that reads the file's own words declines until somebody has settled
 * them, so a round run before this screen has been worked reports what it could
 * not classify rather than a result. An auditor then reads a screen of
 * "could not classify", which looks like a thin file and is work nobody had
 * been given yet.
 *
 * What it will not do is refuse over an unsettled reading. Running with some
 * outstanding is a real choice - a register of ten thousand descriptions is not
 * settled in one sitting, and a first look at what the deterministic checks say
 * is worth having. So it runs, and says what it is about to do with the part
 * nobody has settled. That is the same rule the engine follows everywhere else:
 * an incompleteness that is visible is a limitation, and one that is silent is
 * a false pass.
 *
 * The one thing it does refuse is a case with nothing on it. That is not a
 * caveat to state - there is no population for a round to look at - and it is
 * the readiness gate the control on Received documents already carried.
 */

import type { Readiness } from '../../investigation/types'

export function RunInvestigation({
  waiting,
  hasRounds,
  readiness,
  isRunning = false,
  onRunRound,
}: {
  /** Readings still awaiting the auditor, across every population. */
  waiting: number
  /** Whether a round has ever run, which decides the verb and the trigger. */
  hasRounds: boolean
  /** Whether there is anything to run against, and what to say if not. The
   *  same gate the control on Received documents carries: unsettled readings
   *  are a limitation to state, but a case with no documents on it has nothing
   *  for a round to look at, and that is a refusal rather than a caveat. */
  readiness: Readiness
  isRunning?: boolean
  onRunRound: () => void
}) {
  const outstanding = waiting > 0

  return (
    <section
      aria-label="Run the investigation"
      className="rounded-xl border border-slate-200 bg-white px-4 py-4"
    >
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div className="min-w-0">
          <h2 className="text-sm font-semibold text-slate-900">
            {hasRounds ? 'Run the investigation again' : 'Run the investigation'}
          </h2>
          {/* Three states, and which one shows is the whole of what this
              control has to say: nothing to run against, something left to
              settle first, or nothing left. Only the first is a refusal; the
              second is a consequence the auditor weighs and takes. */}
          <p className="mt-0.5 max-w-prose text-xs text-slate-600">
            {!readiness.can_run
              ? readiness.message
              : outstanding
                ? `${waiting} reading${waiting === 1 ? '' : 's'} ${
                    waiting === 1 ? 'is' : 'are'
                  } still waiting on you. Running now is fine - the checks that read them will report those lines as unclassified rather than pass over them.`
                : 'Everything read has been settled. The checks, the comparisons and the findings will be built from what you confirmed.'}
          </p>
        </div>
        <button
          type="button"
          disabled={isRunning || !readiness.can_run}
          onClick={onRunRound}
          className="btn-primary shrink-0"
        >
          {isRunning
            ? 'Running…'
            : hasRounds
              ? 'Run investigation again'
              : 'Run investigation'}
        </button>
      </div>
    </section>
  )
}
