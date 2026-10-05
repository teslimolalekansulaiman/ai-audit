import { count, humanise, sar } from '../../investigation/display'
import type { PendingRound, RoundChange } from '../../investigation/types'

/**
 * What the auditor has settled that no round has taken up, and the button.
 *
 * A confirmed reading does not reach a finding until a round runs. That is
 * right - the round is the record, and a figure nobody can point at a round
 * for is a figure nobody can cite. It also means an auditor who works through
 * sixty-seven descriptions, agrees every one, and looks at the screen sees
 * exactly what they saw an hour ago, with nothing saying why.
 *
 * The reconciliation screen already answers this for its own figures. This is
 * the same answer on the screens that report on a round rather than start one -
 * and it carries the button, because an instruction to go and find a control is
 * a control nobody finds. The first run of a case is started from the end of
 * Documents, once the readings it consumes are settled; this is the re-run
 * offered where a screen has just said its figures are behind the auditor.
 *
 * Every word here works to keep it from reading as a result: it says "would",
 * it names the round as the thing that has not happened, and it says how many
 * decisions are behind it. A provisional figure mistaken for a finding is
 * worse than no figure, because an auditor cannot cite it and nobody can
 * reproduce it.
 */
export function RoundPending({
  pending,
  onRunRound,
  isRunning = false,
}: {
  pending: PendingRound
  /** Absent where nothing can route to a round from here; the banner then
   *  still says a round is owed, and says where to run one. */
  onRunRound?: () => void
  isRunning?: boolean
}) {
  // Nothing settled since the round means nothing to say. Not an empty banner
  // saying so: a screen that announces it has no news on every load teaches
  // the reader to skip the place the news will appear.
  if (pending.readingsSince <= 0) return null

  const agreed =
    pending.readingsSince === 1 ? '1 reading' : `${count(pending.readingsSince)} readings`

  return (
    <section
      aria-label="Waiting on a round"
      className="overflow-hidden rounded-xl border border-violet-200 bg-violet-50/60"
    >
      <div className="flex flex-wrap items-start gap-3 px-4 py-3">
        <svg
          viewBox="0 0 24 24" width="17" height="17" fill="none" stroke="currentColor"
          strokeWidth="2" strokeLinecap="round" aria-hidden="true"
          className="mt-0.5 shrink-0 text-violet-700"
        >
          <path d="M12 8v5l3 2" />
          <circle cx="12" cy="12" r="9" />
        </svg>

        <div className="min-w-0 grow">
          <p className="text-xs leading-relaxed text-violet-900">
            <span className="font-semibold">Recorded, and not yet taken up.</span>{' '}
            You have agreed {agreed} since this round ran. They are saved against the taxpayer -
            a round has to run before any check reads them.
          </p>

          {pending.previewed ? (
            pending.changes.length > 0 ? (
              <>
                <p className="mt-1.5 text-[11px] font-medium text-violet-800">
                  A round run now would report{' '}
                  {pending.changes.length === 1 ? 'this check' : 'these checks'} differently:
                </p>
                <ul className="mt-1 space-y-0.5">
                  {pending.changes.map((change) => (
                    <li key={change.ruleCode} className="text-[11px] leading-relaxed text-violet-900">
                      <Change change={change} />
                    </li>
                  ))}
                </ul>
                {pending.more > 0 ? (
                  <p className="mt-0.5 text-[11px] text-violet-700/80">
                    …and {count(pending.more)} more.
                  </p>
                ) : null}
              </>
            ) : (
              // Said out loud rather than left as a blank space. An auditor who
              // settled sixty-seven wordings and is shown nothing cannot tell
              // "no check moves on these" from "we did not look" - and those
              // are opposite facts.
              <p className="mt-1.5 text-[11px] leading-relaxed text-violet-800">
                No check would conclude differently on them. Running a round still records that
                they were read.
              </p>
            )
          ) : (
            <p className="mt-1.5 text-[11px] leading-relaxed text-violet-700/80">
              What they would change has not been worked out here - run a round to find out.
            </p>
          )}

          <p className="mt-1.5 text-[11px] leading-relaxed text-violet-700/80">
            Nothing above has been recorded and nothing here is a finding. The figures on this
            page are still what the round found.
          </p>
        </div>

        {onRunRound ? (
          <button
            type="button"
            disabled={isRunning}
            onClick={onRunRound}
            className="shrink-0 rounded-lg border border-violet-300 bg-white px-3 py-1.5 text-xs font-semibold text-violet-800 transition hover:bg-violet-50 disabled:opacity-60"
          >
            {isRunning ? 'Running…' : 'Run a round'}
          </button>
        ) : null}
      </div>
    </section>
  )
}

/**
 * One check's move, in the grammar the reconciliation preview already uses.
 *
 * Status and figure are separate sentences because they answer different
 * questions: whether the check concludes at all, and what it concludes. A
 * check going from "did not run" to a figure is the whole point of settling a
 * reading, and collapsing the two would hide it.
 */
function Change({ change }: { change: RoundChange }) {
  const moved = change.status !== change.wasStatus
  const was = change.wasVatImpact ? sar(change.wasVatImpact) : null
  const now = change.vatImpact ? sar(change.vatImpact) : null

  return (
    <>
      <span className="font-medium">{change.ruleName}</span>
      <span className="text-violet-700/80"> · {change.ruleCode}</span>
      {' - '}
      {moved ? (
        <>
          {humanise(change.wasStatus).toLowerCase()} → {humanise(change.status).toLowerCase()}
        </>
      ) : (
        humanise(change.status).toLowerCase()
      )}
      {now ? (
        <>
          , <span className="font-semibold tabular-nums">{now}</span>
          {was ? <span className="text-violet-700/80"> from {was}</span> : null}
        </>
      ) : null}
      {change.records > 0 ? (
        <span className="text-violet-700/80">
          {' '}on {count(change.records)} row(s)
        </span>
      ) : null}
    </>
  )
}
