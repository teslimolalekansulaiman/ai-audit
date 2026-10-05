import { count, humanise, sar } from '../../investigation/display'
import type { ExceptionLogView, FlagsView, ValidationView } from '../../investigation/types'
import { Figure, Notice } from './primitives'

/**
 * Where the analysis stands, before any of the detail.
 *
 * Assembled from pieces that used to be spread across three tabs: the coverage
 * line led Validation, the file limitations sat inside the exception log, and
 * the counters were on Investigation Outcome. Together they answer the first
 * question an auditor has on opening a case they did not run - what was looked
 * at, what could not be, and what is worth my attention.
 *
 * Deliberately four numbers rather than the six that were here before. Open
 * flags, resolved flags, outstanding evidence and round count are things the
 * system knows and nobody decides on; issues, exposure, coverage and what is
 * blocked are the ones that change what an auditor does next.
 */
export function AnalysisOverview({
  validation,
  exceptions,
  flags,
}: {
  validation: ValidationView | null
  exceptions: ExceptionLogView | null
  flags: FlagsView | null
}) {
  const completeness = validation?.completeness
  const ran = completeness?.checksRan ?? 0
  const total = completeness?.checksTotal ?? 0
  const blocked = completeness?.gaps?.length ?? 0

  const issues = flags?.flags ?? []
  const exposure = issues.reduce((sum, flag) => sum + Number(flag.vatImpact ?? 0), 0)
  /* Kept apart from the exposure above and never added to it. One is tax the
     checks put a figure on; the other is what some of these issues would come
     to if questions nobody has answered went one way, and a tile summing the
     two would be a headline figure that no auditor could defend. */
  const ifConfirmed = issues.reduce((sum, flag) => sum + Number(flag.conditionalVat ?? 0), 0)
  const worst = [...issues]
    .sort((a, b) => Number(b.vatImpact ?? 0) - Number(a.vatImpact ?? 0))
    .slice(0, 3)

  const observations = exceptions?.observations ?? []

  return (
    <div className="space-y-4">
      {/* What the file itself is, before anything judges what is in it. This
          reads like a technical aside and is the opposite: it is what stops a
          property of the export being read as taxpayer non-compliance. */}
      {observations.length > 0 ? (
        <section className="rounded-xl border border-amber-200 bg-amber-50/70 px-5 py-4">
          <h2 className="text-sm font-semibold text-amber-900">Read this first</h2>
          <p className="mt-0.5 text-xs text-amber-800">
            Established before any check ran. Each one changes how the findings below should be read -
            some explain a finding that is about the file rather than the taxpayer, and some record a
            question the documents answered between them.
          </p>
          <ul className="mt-2.5 space-y-2">
            {observations.map((observation, index) => (
              <li key={index} className="text-sm text-slate-800">
                <span className="font-medium">{humanise(observation.kind)}</span>
                <span className="ml-1.5 text-xs text-slate-500">{observation.document}</span>
                {observation.suppresses ? (
                  <span className="ml-2 rounded bg-amber-100 px-1.5 py-0.5 text-[10px] font-medium text-amber-900">
                    checks withheld
                  </span>
                ) : null}
                <span className="block text-xs leading-relaxed text-slate-600">{observation.statement}</span>
              </li>
            ))}
          </ul>
        </section>
      ) : null}

      <section className="grid gap-px overflow-hidden rounded-xl border border-slate-200 bg-slate-200 sm:grid-cols-4">
        <Tile label="Issues to work" value={count(issues.length)} />
        <Tile
          label="VAT under review"
          value={exposure > 0 ? sar(String(exposure)) : '-'}
          note={
            exposure > 0
              ? undefined
              : ifConfirmed > 0
                ? `${sar(String(ifConfirmed))} if the open questions go one way`
                : 'no check put a figure on one'
          }
          emphasis={exposure > 0}
        />
        <Tile label="Checks that ran" value={total ? `${ran} of ${total}` : '-'} />
        <Tile
          label="Blocked for want of data"
          value={count(blocked)}
          note={blocked ? 'a check that did not look is not a pass' : undefined}
        />
      </section>

      {worst.length > 0 ? (
        <section className="rounded-xl border border-slate-200 bg-white px-5 py-4">
          <h2 className="text-sm font-semibold text-slate-900">What matters most</h2>
          <ul className="mt-2 space-y-2">
            {worst.map((flag) => (
              <li key={flag.flagId} className="flex flex-wrap items-baseline justify-between gap-2">
                <span className="text-sm text-slate-800">{flag.title}</span>
                <span className="text-xs text-slate-500">
                  {flag.vatImpact ? (
                    <>VAT <Figure value={sar(flag.vatImpact)} className="text-xs text-rose-700" /></>
                  ) : flag.conditionalVat ? (
                    <>
                      <Figure value={sar(flag.conditionalVat)} className="text-xs text-gold-ink" />
                      {' if confirmed'}
                    </>
                  ) : (
                    'no figure'
                  )}
                  {' · '}{count(flag.recordsAffected)} record(s)
                </span>
              </li>
            ))}
          </ul>
          <p className="mt-2 text-xs text-slate-500">
            The Investigation section carries all {count(issues.length)}, each with the evidence behind it.
          </p>
        </section>
      ) : null}

      {completeness?.statement ? <Notice>{completeness.statement}</Notice> : null}
    </div>
  )
}

function Tile({
  label, value, note, emphasis,
}: { label: string; value: string; note?: string; emphasis?: boolean }) {
  return (
    <div className="bg-white px-4 py-3">
      <p className="text-[11px] tracking-wide text-slate-500 uppercase">{label}</p>
      <p className="mt-1">
        <Figure value={value} className={emphasis ? 'text-base font-semibold text-rose-700' : 'text-base'} />
      </p>
      {note ? <p className="mt-0.5 text-[11px] leading-snug text-slate-400">{note}</p> : null}
    </div>
  )
}
