import { useCallback, useState } from 'react'
import { investigationApi } from '../../investigation/api'
import { RULE_STATUS_STYLES, count, groupDigits, humanise, sar } from '../../investigation/display'
import type {
  Completeness, DocumentObservation, ProbeResult, RuleExceptionRow, RuleResult, ValidationView,
} from '../../investigation/types'
import { ChevronIcon } from '../Icons'
import { ValidationSummary } from './ValidationSummary'
import { ValidationFigures } from './ValidationFigures'
import { PeriodStrip } from './PeriodStrip'
import { ColumnMapping } from './ColumnMapping'
import { ExceptionLog } from './ExceptionLog'
import { LooseObservations, ObservationChip, ObservationRow } from './DocumentObservations'
import { Chip, Figure } from './primitives'

export function ValidationTab({
  caseId,
  round,
  view,
}: {
  caseId: string
  round: number | null
  view: ValidationView
}) {
  const [open, setOpen] = useState<Set<string>>(new Set())
  /**
   * What each document *is*, established before any rule judged its contents.
   *
   * Handed up by the exception log below rather than fetched again, and shown
   * on the card of the document it is about. It used to lead the page as a
   * banner over everything, which put a fact about one register above the
   * verdicts on all three - and an auditor reading the Purchase Register card
   * had to remember a sentence from the top of the screen to make sense of it.
   */
  const [observations, setObservations] = useState<DocumentObservation[]>([])
  const takeObservations = useCallback((found: DocumentObservation[]) => setObservations(found), [])

  function toggle(key: string) {
    setOpen((current) => {
      const next = new Set(current)
      if (next.has(key)) next.delete(key)
      else next.add(key)
      return next
    })
  }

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

  const documentSections = view.sections.filter((section) => DOCUMENT_KEYS.has(section.key))
  const populationSections = view.sections.filter((section) => !DOCUMENT_KEYS.has(section.key))

  // A section with no rule results is not rendered at all, so a document can
  // be attached, be observed, and have no card to say so on. Hanging an
  // observation off a card and stopping there would drop it in exactly that
  // case - and a limitation of the file that the screen keeps to itself is the
  // silent suppression the engine is built to refuse.
  const carded = new Set(documentSections.map((section) => section.documentKind))
  const homeless = observations.filter((o) => !carded.has(o.document))

  // The rules spec first. It runs against whatever is attached right now,
  // rather than against the last round, so it is the current answer to "is
  // this data fit to file a return from".
  const openSectionsNeedingReview = () => {
    // The point of the button: the sections holding something for a person are
    // opened, so "review the 4" lands on the 4 rather than on the page they
    // are somewhere inside.
    setOpen(new Set(view.sections.filter((section) => section.exceptions > 0).map((s) => s.key)))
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
          onReview={openSectionsNeedingReview}
        />
      ) : null}

      {/* Counted by the round, owned by another screen. Named rather than
          absorbed: an auditor who adds the sections up should not find findings
          unaccounted for. */}
      {view.elsewhere.map((entry) => (
        <p key={entry.label} className="-mt-3 text-xs text-slate-500">
          {count(entry.passed + entry.warnings + entry.exceptions + entry.notRun)} further check(s) ran
          under {entry.label}
          {entry.exceptions > 0 ? `, ${count(entry.exceptions)} needing a decision` : ''}, and are shown
          on the {entry.label} tab.
        </p>
      ))}

      {/* The two figures that change what the page is about: where the money
          is, and how much of each file was actually reached. */}
      {view.sections.length > 0 ? <ValidationFigures sections={view.sections} /> : null}

      {/* 2 and 3 - What blocks sign-off, and the dispositions an auditor may
             record. What each file *is* used to lead here too; it now sits on
             the card of the document it describes, which is where somebody
             reading that document's verdicts will be looking. */}
      <LooseObservations observations={homeless} />

      <ExceptionLog
        caseId={caseId}
        phase={1}
        part="lead"
        onObservations={takeObservations}
        emptyTitle="No documents to validate"
        emptyMessage="Attach a VAT return, a register, a bank statement or a trial balance from Data & Documents. Each one starts the checks that apply to it."
      />

      {view.sections.length === 0 ? null : (
        <div className="space-y-6">
          {/* 4 - Per document. */}
          {documentSections.length > 0 ? (
            <div className="space-y-3">
              <h2 className="text-sm font-semibold text-slate-900">By document</h2>
              {documentSections.map((section) => (
                <SectionCard
                  key={section.key}
                  caseId={caseId}
                  round={round}
                  section={section}
                  observations={observations.filter((o) => o.document === section.documentKind)}
                  isOpen={open.has(section.key)}
                  onToggle={() => toggle(section.key)}
                />
              ))}
            </div>
          ) : null}

          {/* 5 - Across documents. Each carries a sentence saying what it is:
                 "Analytical Review" and "Pattern Review" name nothing an
                 auditor has met before. */}
          {populationSections.length > 0 ? (
            <div className="space-y-3">
              <h2 className="text-sm font-semibold text-slate-900">Across the whole population</h2>
              <p className="-mt-1 text-xs text-slate-500">
                Tests of the file as a body of trading, rather than of any one line in it.
              </p>
              {populationSections.map((section) => (
                <SectionCard
                  key={section.key}
                  caseId={caseId}
                  round={round}
                  section={section}
                  note={SECTION_NOTES[section.key]}
                  isOpen={open.has(section.key)}
                  onToggle={() => toggle(section.key)}
                />
              ))}
            </div>
          ) : null}

          {/* 6 - The case's own questions. */}
          <ProbePanel caseId={caseId} probes={view.probes} />

          {/* 7 - Scope. Everything the round could not reach, what each file
                 supplied, the column mapping and the full rule list. Kept in
                 full and folded away: it is what the work is defended with, not
                 what it opens with. */}
          <details className="overflow-hidden rounded-xl border border-slate-200 bg-slate-50/70">
            <summary className="cursor-pointer px-5 py-3.5 text-sm transition hover:bg-slate-100/70">
              <span className="font-medium text-slate-900">What this round could not check</span>
              <span className="ml-2 text-xs text-slate-500">
                {count(shown.rules_not_run ?? 0)} check(s) that did not run, what each file supplied,
                the column mapping, and every rule the round considered
              </span>
            </summary>
            <div className="space-y-5 border-t border-slate-200 px-5 py-5">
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
const SECTION_NOTES: Record<string, string> = {
  analytical: 'Do the totals behave the way this taxpayer trades?',
  pattern: 'Do the numbers look like real trading, or like numbers someone made?',
  evidence: 'Checks that need documents beyond the core three.',
}

/** The three sections that are a document; the rest test the population. */
const DOCUMENT_KEYS = new Set(['vat_return', 'sales', 'purchase'])

//: Worst first. NOT_RUN sits above PASSED: a check that did not look is not a pass.
const STATUS_ORDER = ['EXCEPTION', 'WARNING', 'NOT_RUN', 'PASSED']

function SectionCard({
  caseId, round, section, note, observations = [], isOpen, onToggle,
}: {
  caseId: string
  round: number | null
  section: ValidationView['sections'][number]
  note?: string
  /** What this document is, where the profiler established anything about it. */
  observations?: DocumentObservation[]
  isOpen: boolean
  onToggle: () => void
}) {
  // Worst first inside the card: an auditor opening a document wants what is
  // wrong with it, not a list that begins with what passed.
  const ranked = [...section.results].sort(
    (a, b) => STATUS_ORDER.indexOf(a.status) - STATUS_ORDER.indexOf(b.status),
  )
  const stake = section.results.reduce((sum, r) => sum + Math.abs(Number(r.vatImpact ?? 0)), 0)

  return (
    <section className="overflow-hidden rounded-xl border border-slate-200 bg-white">
      <button
        type="button"
        onClick={onToggle}
        className="flex w-full items-center gap-3 px-5 py-3.5 text-left transition hover:bg-slate-50"
      >
        <ChevronIcon
          className={`h-4 w-4 shrink-0 text-slate-400 transition ${isOpen ? '' : '-rotate-90'}`} />
        <span className="min-w-0 flex-1">
          <span className="flex flex-wrap items-baseline gap-x-2">
            <span className="text-sm font-semibold text-slate-900">{section.label}</span>
            {section.available ? (
              <span className="text-xs text-slate-400">{count(section.recordsAnalysed)} analysed</span>
            ) : null}
          </span>
          {note ? <span className="mt-0.5 block text-xs text-slate-500">{note}</span> : null}
          <span className="mt-1 flex flex-wrap items-center gap-1.5">
            {section.exceptions > 0 ? (
              <Chip label={`${section.exceptions} need a decision`}
                    tone="bg-rose-50 text-rose-700 ring-rose-200" />
            ) : null}
            {section.warnings > 0 ? (
              <Chip label={`${section.warnings} warning${section.warnings === 1 ? '' : 's'}`}
                    tone="bg-amber-50 text-amber-800 ring-amber-200" />
            ) : null}
            {section.passed > 0 ? (
              <Chip label={`${section.passed} passed`}
                    tone="bg-emerald-50 text-emerald-700 ring-emerald-200" />
            ) : null}
            {section.notRun > 0 ? (
              <Chip label={`${section.notRun} could not run`}
                    tone="bg-slate-100 text-slate-600 ring-slate-200" />
            ) : null}
            {/* What the file is, on the closed card. The card opens on a
                click and most never get one, so an observation shown only
                inside it would be a limitation the screen kept to itself -
                and a limitation nobody sees is the false pass the whole
                engine exists to avoid. */}
            {observations.map((observation, index) => (
              <ObservationChip key={index} observation={observation} />
            ))}
          </span>
        </span>
        {/* The money the section is about, where there is any. Five warnings
            say nothing about which one to open first; the amount does. */}
        {stake > 0 ? (
          <span className="hidden shrink-0 text-right sm:block">
            <Figure value={sar(String(stake))} className="text-xs text-slate-700" />
            <span className="block text-[10px] text-slate-400">VAT at stake</span>
          </span>
        ) : null}
        <SeverityBar section={section} />
      </button>

      {isOpen ? (
        <div className="border-t border-slate-200">
          {observations.map((observation, index) => (
            <ObservationRow key={index} observation={observation} />
          ))}
          <div className="divide-y divide-slate-100">
            {ranked.map((result) => (
              <RuleRow key={result.ruleCode} caseId={caseId} round={round} result={result} />
            ))}
          </div>
        </div>
      ) : null}
    </section>
  )
}

function SeverityBar({ section }: { section: ValidationView['sections'][number] }) {
  const total = section.passed + section.warnings + section.exceptions + section.notRun || 1
  const segments = [
    { value: section.passed, className: 'bg-brand-500' },
    { value: section.warnings, className: 'bg-amber-400' },
    { value: section.exceptions, className: 'bg-rose-500' },
    { value: section.notRun, className: 'bg-slate-300' },
  ]
  return (
    <span className="hidden h-1.5 w-32 shrink-0 overflow-hidden rounded-full bg-slate-100 sm:flex">
      {segments.map((segment, index) =>
        segment.value > 0 ? (
          <span key={index} className={segment.className} style={{ width: `${(segment.value / total) * 100}%` }} />
        ) : null,
      )}
    </span>
  )
}

function RuleRow({ caseId, round, result }: { caseId: string; round: number | null; result: RuleResult }) {
  const [rows, setRows] = useState<RuleExceptionRow[] | null>(null)
  const [loading, setLoading] = useState(false)

  async function loadExceptions() {
    if (rows !== null) { setRows(null); return }
    setLoading(true)
    try {
      setRows(await investigationApi.ruleExceptions(caseId, result.ruleCode, round))
    } finally {
      setLoading(false)
    }
  }

  const tolerance = result.metrics?.tolerance

  return (
    <div className="px-5 py-3">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-mono text-[11px] font-semibold text-slate-500">{result.ruleCode}</span>
            <span className="text-sm text-slate-900">{result.ruleName}</span>
            <Chip label={humanise(result.status)} tone={RULE_STATUS_STYLES[result.status]} />
          </div>
          <p className="mt-1 text-xs text-slate-600">{result.summary || result.skippedReason}</p>
          {tolerance ? (
            <p className="mt-0.5 text-[11px] text-slate-400">Checked with tolerance ±SAR {tolerance}</p>
          ) : null}
          {/* What the file itself is, where that changes how this reads. It is
              not a caveat the rule wrote about its own work: it was established
              before any rule ran, and it belongs here rather than elsewhere on
              the screen because the alternative is what happened — an auditor
              meeting a Critical for a million riyals and an observation about
              an unexamined sign, with nothing joining them. */}
          {result.qualifiedBy.map((said) => (
            <p key={said} className="mt-1 border-l-2 border-amber-300 pl-2 text-[11px] leading-relaxed text-amber-800">
              {said}
            </p>
          ))}
        </div>
        <div className="flex shrink-0 items-center gap-4 text-right">
          {result.amountAffected ? (
            <span className="text-xs text-slate-500">
              Affected <Figure value={sar(result.amountAffected)} className="ml-1 text-xs text-slate-800" />
            </span>
          ) : null}
          {result.recordsAffected > 0 ? (
            <button type="button" onClick={loadExceptions} className="btn-ghost">
              {loading ? 'Loading…' : rows ? 'Hide' : `View ${count(result.recordsAffected)} exception(s)`}
            </button>
          ) : null}
        </div>
      </div>

      {/* Where the offending rows sit against the period, when the rule is
          about dates. Above the table: the shape of the problem before its
          eleven rows. Draws nothing unless the rows carry dates. */}
      {rows && rows.length > 0 ? <PeriodStrip rows={rows} /> : null}

      {rows && rows.length > 0 ? (
        <div className="mt-3 overflow-x-auto rounded-lg border border-slate-200">
          <table className="w-full min-w-[640px] text-left text-xs">
            <thead>
              <tr className="bg-slate-50 text-[11px] tracking-wide text-slate-500 uppercase">
                <th className="px-3 py-2 font-medium">Reference</th>
                {Object.keys(rows[0].computed).map((key) => (
                  <th key={key} className="px-3 py-2 font-medium">{humanise(key)}</th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {rows.slice(0, 25).map((row, index) => (
                <tr key={`${row.reference}-${index}`}>
                  <td className="px-3 py-1.5 font-mono text-[11px] text-slate-700">{row.reference}</td>
                  {Object.keys(rows[0].computed).map((key) => (
                    <td key={key} className="px-3 py-1.5 text-slate-600 tabular-nums">
                      {row.computed[key] === undefined || row.computed[key] === null
                        ? '—'
                        : groupDigits(String(row.computed[key]))}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
          {rows.length > 25 ? (
            <p className="border-t border-slate-100 px-3 py-2 text-[11px] text-slate-500">
              Showing 25 of {count(rows.length)} exceptions.
            </p>
          ) : null}
        </div>
      ) : null}
    </div>
  )
}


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
