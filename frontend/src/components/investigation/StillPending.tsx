import { useModalDismiss } from '../../hooks/useModalDismiss'
import type { Outstanding, PendingBeforeRunning } from '../../investigation/types'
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
 * Settling first is the best answer and usually a few minutes' work. It is also
 * the one an auditor could not act on from here: the dialog named the screen
 * and left them to find it, and the queue most worth settling is the one they
 * are least likely to have seen - which is the reason this dialog exists at
 * all. Each row takes them there now.
 *
 * Running on what has been settled is what the platform has always done: the
 * checks that need an unsettled reading decline and name what stopped them,
 * which is honest and leaves the work where it was. It is also the answer to
 * "I know about this and I want to run anyway".
 *
 * Running on what the model read is the new one, and the sentence under it is
 * the whole of what an auditor needs to weigh: the round proceeds, and nothing
 * becomes confirmed. That is not caution for its own sake. A confirmation is
 * remembered for the taxpayer and reused on their later cases, so one recorded
 * that nobody gave would settle that taxpayer's chart for every case after this
 * and leave the next auditor no way to tell. Running on a reading and agreeing
 * with it are different acts, and only the second is theirs to make.
 *
 * **One thing has no way out, and it is not this dialog being strict.** A
 * worksheet nobody has named is parsed into nothing, so there is no population
 * for a check to run over and nothing for it to decline about either. A round
 * that went ahead would report a clean analysis of part of the pack, and the
 * part it left out would be invisible in every number it produced. So where one
 * of those is outstanding there is no disregarding it - only the way to the
 * screen that names it, which is a minute's work and the shortest path to
 * running.
 */

interface StillPendingProps {
  pending: PendingBeforeRunning
  isRunning: boolean
  onRun: (onProposals: boolean) => void
  /** Takes the auditor to the screen a queue is settled on, and closes this. */
  onSettle: (where: string) => void
  onClose: () => void
}

export function StillPending({ pending, isRunning, onRun, onSettle, onClose }: StillPendingProps) {
  useModalDismiss(onClose)

  const blocked = !pending.mayRun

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
                ? 'A worksheet nobody has named is parsed into nothing, so no check reaches it.'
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
              <Queue key={`${item.kind}:${item.label}`} item={item} onSettle={onSettle} />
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
          <button type="button" onClick={onClose} className="btn-ghost">
            Close
          </button>
          {blocked ? null : (
            <>
              {/* The disregard. Named for what the auditor is doing rather than
                  for what the engine does with it: they have read the list and
                  decided to go ahead without it. The round is the same one it
                  has always been - the checks that need an unsettled reading
                  decline and say so - and that is the honest cost, stated
                  under the button rather than discovered on the results. */}
              <button
                type="button"
                disabled={isRunning}
                onClick={() => onRun(false)}
                className="btn-secondary disabled:opacity-60"
              >
                Run anyway, without these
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

/**
 * One queue, and the way to the screen that settles it.
 *
 * The button is the point of the row. "Settled on: Documents, under Readings"
 * is a direction, and a screen that gives directions is a screen that cannot do
 * the thing itself - so the sentence stays as the label on a control that goes
 * there, rather than as a line the auditor reads and then goes looking.
 */
function Queue({ item, onSettle }: { item: Outstanding; onSettle: (where: string) => void }) {
  return (
    <li className="px-4 py-3">
      <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
        <span className="text-xs font-medium text-slate-800">{item.label}</span>
        <span
          className={`shrink-0 rounded-md px-1.5 py-0.5 text-[10px] font-semibold ${
            item.blocksTheRound
              ? 'bg-rose-50 text-rose-700 ring-1 ring-rose-200'
              : 'bg-amber-50 text-amber-800 ring-1 ring-amber-200'
          }`}
        >
          {item.blocksTheRound ? 'Stops the round' : `${item.waiting} waiting`}
        </span>
      </div>
      {item.unlocks ? (
        <p className="mt-1 text-[11px] leading-relaxed text-slate-500">
          Settling it runs: {item.unlocks}
        </p>
      ) : null}
      {item.settleAt ? (
        <button
          type="button"
          onClick={() => onSettle(item.settleAt)}
          className="mt-1.5 text-[11px] font-medium text-brand-700 underline-offset-2 transition hover:text-brand-900 hover:underline"
        >
          Take me to {item.settledOn} →
        </button>
      ) : item.settledOn ? (
        <p className="mt-0.5 text-[11px] text-slate-400">Settled on: {item.settledOn}</p>
      ) : null}
    </li>
  )
}
