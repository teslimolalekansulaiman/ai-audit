import { useModalDismiss } from '../../hooks/useModalDismiss'
import type { PendingBeforeRunning } from '../../investigation/types'
import { CloseIcon } from '../Icons'

/**
 * What is still waiting, said before the round rather than discovered after it.
 *
 * The confirm queues never refused a round. They did something quieter: the
 * checks inside decline for want of what they ask, so an auditor who ran before
 * settling got a screen of NOT_RUN - accurate, and worth nothing. This moves
 * that fact to before the decision, with what settling each queue would unlock,
 * so the choice is made knowing the cost either way.
 *
 * **Three ways out, and they are genuinely different.**
 *
 * Settling first is the best answer and usually a few minutes' work.
 *
 * Running on what has been settled is what the platform has always done: the
 * checks that need an unsettled reading decline and name what stopped them,
 * which is honest and leaves the work where it was.
 *
 * Running on what the model read is the new one, and the sentence under it is
 * the whole of what an auditor needs to weigh: the round proceeds, and nothing
 * becomes confirmed. That is not caution for its own sake. A confirmation is
 * remembered for the taxpayer and reused on their later cases, so one recorded
 * that nobody gave would settle that taxpayer's chart for every case after this
 * and leave the next auditor no way to tell. Running on a reading and agreeing
 * with it are different acts, and only the second is theirs to make.
 */

interface StillPendingProps {
  pending: PendingBeforeRunning
  isRunning: boolean
  onRun: (onProposals: boolean) => void
  onClose: () => void
}

export function StillPending({ pending, isRunning, onRun, onClose }: StillPendingProps) {
  useModalDismiss(onClose)

  const blocked = !pending.may_run

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4 backdrop-blur-sm sm:p-6">
      <div className="absolute inset-0" onClick={onClose} aria-hidden="true" />
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="still-pending-title"
        className="relative flex max-h-full w-full max-w-2xl flex-col overflow-hidden rounded-2xl bg-slate-50 shadow-2xl"
      >
        <header className="flex shrink-0 items-start justify-between gap-4 border-b border-slate-200 bg-white px-6 py-4">
          <div>
            <h2 id="still-pending-title" className="text-lg font-semibold text-slate-900">
              {blocked ? 'The round cannot run yet' : 'Some things are still pending'}
            </h2>
            <p className="mt-0.5 text-xs text-slate-500">
              {blocked
                ? 'One of these has to be settled before anything can be read.'
                : 'None of it stops the round. It changes what the round can conclude.'}
            </p>
          </div>
          <button
            type="button"
            aria-label="Close"
            onClick={onClose}
            className="rounded-lg p-1.5 text-slate-400 transition hover:bg-slate-100 hover:text-slate-700"
          >
            <CloseIcon />
          </button>
        </header>

        <div className="min-h-0 flex-1 space-y-3 overflow-y-auto px-6 py-5">
          <ul className="divide-y divide-slate-200 overflow-hidden rounded-xl border border-slate-200 bg-white">
            {pending.items.map((item) => (
              <li key={`${item.kind}:${item.label}`} className="px-4 py-3">
                <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
                  <span className="text-xs font-medium text-slate-800">{item.label}</span>
                  <span
                    className={`shrink-0 rounded-md px-1.5 py-0.5 text-[10px] font-semibold ${
                      item.blocks_the_round
                        ? 'bg-rose-50 text-rose-700 ring-1 ring-rose-200'
                        : 'bg-amber-50 text-amber-800 ring-1 ring-amber-200'
                    }`}
                  >
                    {item.blocks_the_round ? 'Stops the round' : `${item.waiting} waiting`}
                  </span>
                </div>
                {item.unlocks ? (
                  <p className="mt-1 text-[11px] leading-relaxed text-slate-500">
                    Settling it runs: {item.unlocks}
                  </p>
                ) : null}
                {item.settled_on ? (
                  <p className="mt-0.5 text-[11px] text-slate-400">Settled on: {item.settled_on}</p>
                ) : null}
              </li>
            ))}
          </ul>

          {blocked ? null : (
            <div className="rounded-xl border border-slate-200 bg-white px-4 py-3">
              <h3 className="text-xs font-semibold tracking-wide text-slate-500 uppercase">
                If you run now
              </h3>
              <p className="mt-2 text-xs leading-relaxed text-slate-600">
                <span className="font-medium text-slate-800">On what you have settled.</span>{' '}
                The checks that need the rest decline and name what stopped them. Nothing is
                concluded from a reading you have not seen.
              </p>
              <p className="mt-1.5 text-xs leading-relaxed text-slate-600">
                <span className="font-medium text-slate-800">On what the model read.</span>{' '}
                The checks run on the proposals, so you get the figures and the comparisons now —
                and <span className="font-medium text-slate-800">nothing becomes confirmed</span>.
                A confirmation is remembered for this taxpayer and reused on their later cases, so
                one recorded that nobody gave could never be told from a real decision afterwards.
                The round records that it ran this way, and everything that rested on a reading
                nobody settled says so.
              </p>
            </div>
          )}
        </div>

        <footer className="flex shrink-0 flex-wrap items-center justify-end gap-2 border-t border-slate-200 bg-white px-6 py-4">
          <button type="button" onClick={onClose} className="btn-secondary">
            {blocked ? 'Close' : 'Settle them first'}
          </button>
          {blocked ? null : (
            <>
              <button
                type="button"
                disabled={isRunning}
                onClick={() => onRun(false)}
                className="btn-secondary disabled:opacity-60"
              >
                Run on what I settled
              </button>
              <button
                type="button"
                disabled={isRunning}
                onClick={() => onRun(true)}
                className="btn-primary disabled:opacity-60"
              >
                {isRunning ? 'Running…' : 'Run on what the model read'}
              </button>
            </>
          )}
        </footer>
      </div>
    </div>
  )
}
