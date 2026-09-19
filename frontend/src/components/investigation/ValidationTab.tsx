import { useCallback, useState } from 'react'
import { investigationApi } from '../../investigation/api'
import { count, groupDigits, humanise } from '../../investigation/display'
import type {
  Completeness, DocumentObservation, ProbeResult, ValidationView,
} from '../../investigation/types'
import { ValidationSummary } from './ValidationSummary'
import { ValidationFigures } from './ValidationFigures'
import { ColumnMapping } from './ColumnMapping'
import { ExceptionLog } from './ExceptionLog'
import { LooseObservations } from './DocumentObservations'
import { Chip } from './primitives'

export function ValidationTab({
  caseId,
  view,
}: {
  caseId: string
  /** Kept on the props so callers need no change; nothing on this page reads
   *  it now that the per-rule drill-down lives in the findings panel. */
  round?: number | null
  view: ValidationView
}) {
  /**
   * What each document *is*, established before any rule judged its contents.
   *
   * Handed up by the exception log below rather than fetched again, and shown
   * beside the verdicts it explains. It used to lead the page as a banner over
   * everything, which put a fact about one register above the verdicts on all
   * three.
   */
  const [observations, setObservations] = useState<DocumentObservation[]>([])
  const takeObservations = useCallback((found: DocumentObservation[]) => setObservations(found), [])

  // What this page shows, summed from the sections it shows. `view.totals` is
  // the round's own summary across every category, including ones another
  // screen owns - reading it here is what made the headline disagree with the
  // sections beneath it.
  const shown = view.shown as Record<string, number>

  // The exposure the page is about. Absolute, because a refund position of
  // -218,966.95 is the same size of question as a liability of the same amount.
  const atStake = view.sections
    .flatMap((section) => section.results)
    .reduce((sum, result) => sum + Math.abs(Number(result.vatImpact ?? 0)), 0)

  // Empty on the first round, which is when there is nothing to compare to.
  const previous = view.previous as Record<string, number> | undefined
  const previousCounts = previous && Object.keys(previous).length > 0
    ? {
        passed: previous.rules_passed ?? 0,
        warnings: previous.rules_warning ?? 0,
        exceptions: previous.rules_exception ?? 0,
        notRun: previous.rules_not_run ?? 0,
      }
    : null

  // Every document's observations now reach the findings they qualify, so the
  // only ones with nowhere to sit are those about a file no check reported on.
  const reported = new Set(view.sections.map((section) => section.documentKind))
  const homeless = observations.filter((o) => !reported.has(o.document))

  // The summary's button scrolls to the findings rather than opening anything:
  // there is nothing left on this page that is shut.
  const showFindings = () => {
    document.getElementById('validation-findings')?.scrollIntoView({ behavior: 'smooth' })
  }

  return (
    <div className="space-y-6">
      {/* 1 - The verdict. Counts come from `shown`, summed from the sections
             below, so the headline and the page can never disagree. */}
      {view.sections.length > 0 ? (
        <ValidationSummary
          passed={shown.rules_passed ?? 0}
          warnings={shown.rules_warning ?? 0}
          exceptions={shown.rules_exception ?? 0}
          notRun={shown.rules_not_run ?? 0}
          atStake={atStake}
          previous={previousCounts}
          onReview={showFindings}
        />
      ) : null}

      {/* Counted by the round, owned by another screen. Named rather than
          absorbed: an auditor who adds the sections up should not find findings
          unaccounted for. */}
      {view.elsewhere.map((entry) => (
        <p key={entry.label} className="-mt-3 text-xs text-ink-muted">
          {count(entry.passed + entry.warnings + entry.exceptions + entry.notRun)} further check(s) ran
          under {entry.label}
          {entry.exceptions > 0 ? `, ${count(entry.exceptions)} needing a decision` : ''}, and are shown
          on the {entry.label} tab.
        </p>
      ))}

      {/* The two figures that change what the page is about: where the money
          is, and how much of each file was actually reached. */}
      {view.sections.length > 0 ? <ValidationFigures sections={view.sections} /> : null}

      <LooseObservations observations={homeless} />

      {/* 2 - Every check, in one rail and one panel: what did not pass, what
             passed, and what could not run. The causes awaiting a decision are
             the first group of the first tab rather than a disclosure of their
             own - they are what gates sign-off, and the name they had said what
             you do to them rather than what they are. */}
      <div id="validation-findings">
        <ExceptionLog
          caseId={caseId}
          phase={1}
          part="lead"
          sections={view.sections}
          onObservations={takeObservations}
          emptyTitle="No documents to validate"
          emptyMessage="Attach a VAT return, a register, a bank statement or a trial balance from Data & Documents. Each one starts the checks that apply to it."
        />
      </div>

      {view.sections.length === 0 ? null : (
        <div className="space-y-6">
          {/* 3 - The case's own questions. */}
          <ProbePanel caseId={caseId} probes={view.probes} />

          {/* 4 - Scope. What each file supplied, the column mapping and the
                 full rule list. Kept in full and folded away: it is what the
                 work is defended with, not what it opens with. The checks that
                 did not run are a tab of their own now, not buried here. */}
          <details className="overflow-hidden rounded-xl border border-sand-rule bg-sand-paper">
            <summary className="cursor-pointer px-5 py-3.5 text-sm transition hover:bg-sand-soft">
              <span className="font-medium text-ink">How far this round reached</span>
              <span className="ml-2 text-xs text-ink-muted">
                What each file supplied, the column mapping, and every rule the round considered
              </span>
            </summary>
            <div className="space-y-5 border-t border-sand-rule px-5 py-5">
              <CompletenessPanel completeness={view.completeness} roundNumber={view.roundNumber} />
              <ColumnMapping caseId={caseId} />
              <ExceptionLog
                caseId={caseId}
                phase={1}
                part="scope"
                emptyTitle="No documents to validate"
                emptyMessage="Attach a VAT return, a register, a bank statement or a trial balance from Data & Documents."
              />
            </div>
          </details>
        </div>
      )}
    </div>
  )
}

/** What each cross-document section tests, in words an auditor has met before. */

/**
 * What the round had to work with, and what it could not look at.
 *
 * The counts on their own read as a score. Beside what was missing they read as
 * scope, which is the thing an audit has to be able to defend.
 *
 * The one-line statement this used to lead with now leads Overview instead. It
 * is the same sentence, and an auditor reading it twice on two screens starts
 * wondering which of the two is the current one.
 */
function CompletenessPanel({
  completeness, roundNumber,
}: { completeness: Completeness; roundNumber: number }) {
  const [showGaps, setShowGaps] = useState(false)
  const {
    datasets, gaps, checksRan, checksTotal,
    itemsAsked, itemsReceived, itemsSufficient, itemsAwaitingReview,
    itemsOutstanding, itemsWithdrawn, overdueRequests, requestsSent,
  } = completeness

  if (datasets.length === 0 && checksTotal === 0) return null

  return (
    <section className="rounded-xl border border-slate-200 bg-white">
      <div className="border-b border-slate-100 px-5 py-4">
        <h2 className="text-sm font-semibold text-slate-900">What round {roundNumber} examined</h2>
        <p className="mt-0.5 text-xs text-slate-500">
          Pinned to the round. Replacing a file does not change it — that takes a new round.
        </p>
      </div>

      <div className="grid gap-px bg-slate-100 sm:grid-cols-3">
        <div className="bg-white px-5 py-3.5">
          <p className="text-[11px] font-semibold tracking-wider text-slate-500 uppercase">Data analysed</p>
          {datasets.length === 0 ? (
            <p className="mt-1.5 text-sm text-slate-500">Nothing is attached.</p>
          ) : (
            <ul className="mt-1.5 space-y-1">
              {datasets.map((dataset) => (
                <li key={dataset.documentKind} className="text-xs">
                  <span className="text-slate-700">{dataset.label}</span>
                  <span className="text-slate-400">
                    {' · '}{dataset.rows.toLocaleString('en-GB')} rows
                    {dataset.sources.length > 1 ? ` · ${dataset.sources.length} files` : ''}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </div>

        <div className="bg-white px-5 py-3.5">
          <p className="text-[11px] font-semibold tracking-wider text-slate-500 uppercase">
            Requested from the taxpayer
          </p>
          {requestsSent === 0 || itemsAsked === 0 ? (
            /* No request, so no denominator. The workbooks the auditor attached
               are inputs to the investigation, not answers to anything, and
               counting them here would invent a ratio that does not exist. */
            <p className="mt-1.5 text-sm text-slate-500">
              No documents requested from the taxpayer yet.
            </p>
          ) : (
            <>
              <p className="mt-1.5 text-sm text-slate-900">
                {itemsReceived} of {itemsAsked - itemsWithdrawn} received
              </p>
              <p className="mt-0.5 text-xs text-slate-500">
                {[
                  itemsSufficient ? `${itemsSufficient} sufficient` : null,
                  itemsAwaitingReview ? `${itemsAwaitingReview} awaiting review` : null,
                  itemsWithdrawn ? `${itemsWithdrawn} withdrawn` : null,
                ].filter(Boolean).join(' · ') || 'None judged yet'}
              </p>
              {itemsOutstanding > 0 ? (
                <p className="mt-1 text-xs font-medium text-amber-800">
                  {itemsOutstanding} still outstanding
                  {overdueRequests > 0 ? ` · ${overdueRequests} request(s) overdue` : ''}
                </p>
              ) : (
                <p className="mt-1 text-xs text-brand-700">Nothing outstanding</p>
              )}
            </>
          )}
        </div>

        <div className="bg-white px-5 py-3.5">
          <p className="text-[11px] font-semibold tracking-wider text-slate-500 uppercase">Coverage</p>
          {/* Denominated in the round's own checks, which is a different
              population from the phase-1 rule count above: two numbers using
              the word "check" on one screen, and the reader cannot reconcile
              them unless each says what it counts. */}
          <p className="mt-1.5 text-sm text-slate-900">
            {checksRan} of {checksTotal} checks in this round ran
          </p>
          {gaps.length === 0 ? (
            <p className="mt-0.5 text-xs text-brand-700">Every check in the catalogue could run.</p>
          ) : (
            <>
              <p className="mt-0.5 text-xs text-amber-800">
                {gaps.length} could not, for want of data
              </p>
              <button
                type="button"
                onClick={() => setShowGaps((current) => !current)}
                className="mt-1 text-xs text-brand-700 transition hover:text-brand-800"
              >
                {showGaps ? 'Hide' : 'Which ones?'}
              </button>
            </>
          )}
        </div>
      </div>

      {showGaps && gaps.length > 0 ? (
        <ul className="divide-y divide-slate-100 border-t border-slate-100">
          {gaps.map((gap) => (
            <li key={gap.ruleCode} className="flex flex-wrap items-baseline gap-x-2 px-5 py-2 text-xs">
              <span className="font-mono text-[11px] text-slate-500">{gap.ruleCode}</span>
              <span className="text-slate-700">{gap.ruleName}</span>
              <span className="text-slate-500">— {gap.reason}</span>
            </li>
          ))}
        </ul>
      ) : null}
    </section>
  )
}


const PROBE_TONE: Record<string, string> = {
  FLAGGED: 'bg-amber-50 text-amber-800 ring-amber-200',
  WITHIN: 'bg-brand-50 text-brand-700 ring-brand-200',
  MEASURED: 'bg-sky-50 text-sky-700 ring-sky-200',
  NOT_RUN: 'bg-slate-100 text-slate-500 ring-slate-200',
}

const PROBE_LABEL: Record<string, string> = {
  FLAGGED: 'Worth explaining',
  WITHIN: 'Within threshold',
  MEASURED: 'Measured',
  NOT_RUN: 'Not run',
}

const ORIGIN_LABEL: Record<string, string> = {
  CATALOGUE: 'Shipped question',
  AUDITOR: 'Your question',
  MODEL_PROPOSED: 'Proposed',
}

/**
 * Questions asked of this case's data, apart from the rule catalogue.
 *
 * Kept apart from the rules on purpose. A rule is something the platform stands
 * behind everywhere; a probe is a question about this case, and reading one as
 * the other would misstate what has been checked. The origin of every question
 * is on its face for the same reason.
 *
 * Collapsed by default. What a probe found that is worth explaining reaches the
 * auditor as an issue; the questions themselves are the working behind that,
 * and an auditor who wants to know what else was asked opens them.
 */
function ProbePanel({ caseId, probes }: { caseId: string; probes: ProbeResult[] }) {
  const [open, setOpen] = useState<string | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const [dismissed, setDismissed] = useState<Set<string>>(new Set())

  if (probes.length === 0) return null

  // What is worth explaining comes first: an auditor scanning this should not
  // have to read six clean answers to find the one that is not.
  const order = { FLAGGED: 0, MEASURED: 1, WITHIN: 2, NOT_RUN: 3 } as Record<string, number>
  const live = probes
    .filter((probe) => !dismissed.has(probe.id))
    .slice()
    .sort((a, b) => (order[a.status] ?? 9) - (order[b.status] ?? 9))
  const flagged = live.filter((probe) => probe.status === 'FLAGGED').length

  async function dismiss(probe: ProbeResult) {
    setBusy(probe.id)
    try {
      await investigationApi.updateProbe(caseId, probe.id, 'DISMISSED')
      setDismissed((current) => new Set(current).add(probe.id))
    } finally {
      setBusy(null)
    }
  }

  return (
    <details className="overflow-hidden rounded-xl border border-slate-200 bg-white">
      <summary className="cursor-pointer px-5 py-3.5 text-sm text-slate-700 transition hover:bg-slate-50">
        <span className="font-medium text-slate-900">Questions asked of this case</span>
        <span className="ml-2 text-xs text-slate-500">
          {flagged > 0
            ? `${flagged} of ${live.length} worth explaining`
            : `${live.length} asked, none past its threshold`}
        </span>
      </summary>

      <p className="border-t border-slate-100 px-5 py-3 text-xs text-slate-500">
        Beyond the catalogue: each is a question with a stated measure and threshold, computed over
        the same data the checks ran on. A measure past its threshold is something to explain, never
        a finding.
      </p>

      <ul className="divide-y divide-slate-100 border-t border-slate-100">
        {live.map((probe) => {
          const isOpen = open === probe.id
          return (
            <li key={probe.id} className="px-5 py-3">
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="text-sm font-medium text-slate-900">{probe.title}</span>
                    <Chip label={ORIGIN_LABEL[probe.origin] ?? probe.origin}
                          tone={probe.origin === 'CATALOGUE'
                            ? 'bg-slate-100 text-slate-600 ring-slate-200'
                            : 'bg-violet-50 text-violet-700 ring-violet-200'} />
                  </div>
                  <p className="mt-0.5 text-xs text-slate-500">{probe.question}</p>
                  <p className="mt-1 text-sm text-slate-700">{probe.summary}</p>
                </div>
                <div className="flex shrink-0 items-center gap-2">
                  <Chip label={PROBE_LABEL[probe.status] ?? probe.status}
                        tone={PROBE_TONE[probe.status] ?? PROBE_TONE.MEASURED} />
                </div>
              </div>

              <div className="mt-1.5 flex flex-wrap items-center gap-3">
                <button type="button" onClick={() => setOpen(isOpen ? null : probe.id)}
                        className="text-xs text-brand-700 transition hover:text-brand-800">
                  {isOpen ? 'Hide the working' : 'Show the working'}
                </button>
                <button type="button" disabled={busy === probe.id} onClick={() => dismiss(probe)}
                        className="text-xs text-slate-400 transition hover:text-slate-700">
                  Not relevant here
                </button>
              </div>

              {isOpen ? (
                <div className="mt-2 space-y-2 rounded-lg bg-slate-50 px-3 py-2.5">
                  <p className="text-xs text-slate-600">
                    <span className="font-medium text-slate-700">What was measured: </span>
                    {probe.specification}
                  </p>
                  {probe.rationale ? (
                    <p className="text-xs text-slate-600">
                      <span className="font-medium text-slate-700">Why it is asked: </span>
                      {probe.rationale}
                    </p>
                  ) : null}
                  {probe.skippedReason ? (
                    <p className="text-xs text-amber-800">{probe.skippedReason}</p>
                  ) : null}
                  {probe.needs.length > 0 && probe.status === 'FLAGGED' ? (
                    <p className="text-xs text-slate-600">
                      <span className="font-medium text-slate-700">Would settle it: </span>
                      {probe.needs.map((kind) => humanise(kind)).join(', ')}
                    </p>
                  ) : null}
                  {probe.detail.length > 0 ? (
                    <div className="overflow-x-auto">
                      <table className="w-full text-xs">
                        <thead>
                          <tr className="border-b border-slate-200">
                            <th className="py-1 pr-3 text-left text-[10px] font-semibold tracking-wider text-slate-500 uppercase">
                              {probe.status === 'NOT_RUN' ? '' : humanise(
                                probe.metrics.largest_group !== undefined ? 'group' : 'reference',
                              )}
                            </th>
                            {Object.keys(probe.detail[0].values).map((field) => (
                              <th key={field}
                                  className="py-1 pr-3 text-left text-[10px] font-semibold tracking-wider text-slate-500 uppercase">
                                {humanise(field)}
                              </th>
                            ))}
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-200">
                          {probe.detail.slice(0, 10).map((row) => (
                            <tr key={row.reference}>
                              <td className="py-1 pr-3 font-mono text-[11px] text-slate-600">
                                {row.reference}
                              </td>
                              {Object.entries(row.values).map(([field, value]) => (
                                <td key={field} className="py-1 pr-3 text-slate-600 tabular-nums">
                                  {groupDigits(String(value))}
                                </td>
                              ))}
                            </tr>
                          ))}
                        </tbody>
                      </table>
                      {probe.detail.length > 10 ? (
                        <p className="mt-1 text-[11px] text-slate-400">
                          Showing 10 of {probe.detail.length}
                        </p>
                      ) : null}
                    </div>
                  ) : null}
                </div>
              ) : null}
            </li>
          )
        })}
      </ul>
    </details>
  )
}
