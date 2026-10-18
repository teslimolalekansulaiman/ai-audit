/**
 * Option B: the four analysis screens as one rail and one panel.
 *
 * What this replaces, and why it was wrong.
 *
 * The first version of this page fetched a single endpoint that assembled a
 * *summary* of everything the round produced - a rule's counts, twelve rows of
 * a validation cause, a reconciliation's corners - and rendered that. It read
 * as the same page as the four sections and it was not: a reading showed
 * "55 awaiting you" and no way to settle one; a check showed its rows and no
 * way to confirm it; an enquiry showed its prediction and none of the tool
 * calls behind it; and the four buttons under "Recommended" were decoration
 * with no handler on any of them. An auditor could read the case here and
 * could not work it, which is worse than a second screen - it is a screen that
 * looks like the first one and quietly does less.
 *
 * So this page no longer summarises anything. The rail is built from the same
 * views the four sections fetch, and the panel renders **the section's own
 * component** for whatever the rail selected: `RuleCard` for a reading, the
 * validation screen's `DecisionDetail` / `CheckDetail` / `ObservationDetail`,
 * `Side` for a reconciliation, `IssueDetailPanel` and `QuestionDetail` for the
 * investigation. Everything an auditor can do on those screens - agree a
 * reading, decide a cause, confirm a check as a finding, ask the taxpayer -
 * they can do here, because it is the same code doing it.
 *
 * That is also what keeps the two from drifting. A second renderer for a
 * validation check would be a second set of figures to keep true; there is one,
 * and this page borrows it.
 *
 * Three things are the page's own:
 *
 *   the rail        one grammar for a box, whatever produced it
 *   the order       scope first, then the verdicts - rule 2, on screen
 *   the one button  finish the review, at the top, drafting the one letter
 *
 * Nothing here decides anything or computes any figure. Severity, exposure and
 * the recommended action are all derived on the server from what the round
 * recorded, and every one of them arrives on the view the section already uses.
 */

import { useCallback, useEffect, useMemo, useState } from 'react'
import { investigationApi } from '../../investigation/api'
import { count, humanise, roundLabel, roundPhrase, sar } from '../../investigation/display'
import type {
  DocumentKindOption, EvidenceView, ExceptionLogView, FlagRow, FlagsView, Hypothesis,
  InvestigationView, ReadingRule, ReadingsView, Recommendation, ReconciliationSide,
  ReconciliationView, SpecException, ValidationView,
} from '../../investigation/types'
import { StateNotice } from '../StateNotice'
import { AskTaxpayer } from './AskTaxpayer'
import { ColumnMapping } from './ColumnMapping'
import { IssueDetailPanel } from './IssueDetailPanel'
import { QuestionDetail } from './QuestionsPanel'
import { ReviewProgress } from './InvestigationSection'
import { RuleCard } from './ReadingsTab'
import { Side } from './ReconciliationTab'
import { CompletenessPanel } from './ValidationTab'
import { CheckDetail, DecisionDetail, ObservationDetail } from './ValidationFindings'
import { foldedCount, observationUnder, validationGroups } from './validationRail'
import type { ValidationFilter } from './validationRail'
import type { ValidationRow } from './validationRail'

/** Words, not icons. The rail carries no colour blocks at all. */
const SEVERITY_WORD: Record<string, string> = {
  CRITICAL: 'text-rose-800',
  HIGH: 'text-orange-700',
  MEDIUM: 'text-amber-800',
  LOW: 'text-slate-500',
  INFO: 'text-slate-500',
}

/**
 * One thing on the rail, and what the panel renders for it.
 *
 * Discriminated by what produced it rather than by what it looks like, because
 * the panel's job is to hand it back to the component that knows how to draw
 * it. A box carries no rendering of its own beyond the rail row.
 */
type Box =
  | { kind: 'reading'; id: string; rule: ReadingRule }
  | { kind: 'scope'; id: string }
  | { kind: 'validation'; id: string; row: ValidationRow }
  | { kind: 'comparison'; id: string; side: ReconciliationSide }
  | { kind: 'issue'; id: string; flag: FlagRow }
  | { kind: 'question'; id: string; hypothesis: Hypothesis }

/** A run of boxes under one heading. Several of these make a section. */
interface Rung {
  key: string
  label: string
  /** The count, or whatever else the heading says about the run. */
  note: string
  boxes: Box[]
}

/** One of the four engines, and every box it produced. */
interface Section {
  key: string
  label: string
  blurb: string
  rungs: Rung[]
  /** Whether this section is filtered by what its checks concluded.
   *
   *  Only validation is. Reconciliation, the investigation and the readings
   *  each produce one kind of thing, and a toggle over them would be three
   *  controls where one is needed. */
  lens?: boolean
}

/**
 * The three things a check can say, as the rail's own filter.
 *
 * The same three the validation screen separates, in the same order and the
 * same words, because an auditor moving between the two screens is answering
 * one question and should not have to learn it twice.
 */
const LENS_VERB: Record<ValidationFilter, string> = {
  open: 'did not pass',
  passed: 'passed',
  notRun: 'did not run',
  all: 'listed',
}

const LENSES: { id: ValidationFilter; label: string; tone: string }[] = [
  { id: 'open', label: 'What did not pass', tone: 'bg-coral-soft text-coral-ink' },
  { id: 'passed', label: 'What passed', tone: 'bg-teal-soft text-teal-ink' },
  { id: 'notRun', label: 'What did not run', tone: 'bg-sand-soft text-ink-soft' },
]

/** How a box reads on the rail: one grammar, whatever produced it. */
interface Line {
  title: string
  reference: string
  under: string
  figure: string
  /** The word at the end. Null where the source grades nothing. */
  severity: string | null
  /** What kind of thing it is, in a word. */
  what: string
}

export function OptionBFindings({
  caseId,
  round,
  validation,
  exceptions,
  reconciliation,
  flags,
  questions,
  evidence,
  kindOptions = [],
  onRefresh,
  onGoToCorrespondence,
  onGoToFindings,
}: {
  caseId: string
  round: number | null
  /*
   * The six views the tab already loaded, passed down rather than fetched
   * again.
   *
   * Not only to save six requests. The exception log *re-runs the rulebook*
   * and writes its findings, so two callers asking for it at the same moment
   * race each other into a unique-constraint violation and one of them gets a
   * 500. Fetching it here made this page the second caller every time it was
   * opened, because the tab's own load runs whichever section is showing.
   */
  validation: ValidationView | null
  exceptions: ExceptionLogView | null
  reconciliation: ReconciliationView | null
  flags: FlagsView | null
  questions: InvestigationView | null
  evidence: EvidenceView | null
  /** For the document picker behind "ask for a document" on an issue. Held by
   *  the workspace already, so it is passed rather than fetched again. */
  kindOptions?: DocumentKindOption[]
  onRefresh: () => void
  /** Where the letter the review drafts is read, and where a decided issue is
   *  written up. Both are what an auditor does next once the review is done. */
  onGoToCorrespondence?: () => void
  onGoToFindings?: () => void
}) {
  // One piece of state carrying which case it was fetched for, rather than one
  // cleared synchronously when the case changes. Comparing the case id makes
  // "stale" a derived fact, so the previous case's readings can never be on
  // screen for a frame because somebody forgot a clear.
  const [loaded, setLoaded] = useState<{
    forCase: string
    readings: ReadingsView | null
    error: string | null
  }>({ forCase: '', readings: null, error: null })
  const [picked, setPicked] = useState<string | null>(null)
  /** Bumped by anything that settles a reading, to fetch them again. */
  const [generation, setGeneration] = useState(0)

  // The one view the tab does not already hold. Nothing here swallows a
  // rejection into an empty view: a null renders as "Loading", so a failed
  // fetch would sit there claiming to still be working - the screen's version
  // of a check reporting nothing because it never looked.
  useEffect(() => {
    let live = true
    investigationApi
      .readings(caseId)
      .then((readings) => live && setLoaded({ forCase: caseId, readings, error: null }))
      .catch((cause: unknown) => {
        if (!live) return
        const message = cause instanceof Error ? cause.message : 'Could not build the page.'
        setLoaded({ forCase: caseId, readings: null, error: message })
      })
    return () => {
      live = false
    }
  }, [caseId, generation])

  const fresh = loaded.forCase === caseId
  const error = fresh ? loaded.error : null
  const readings = fresh ? loaded.readings : null
  // Memoised on the seven, not rebuilt every render: it is what the rail is
  // derived from, and a new object each time makes that derivation run on
  // every keystroke in a composer three components down.
  const views = useMemo<Views | null>(
    () =>
      readings && validation && exceptions && reconciliation && flags && questions && evidence
        ? { readings, validation, exceptions, reconciliation, flags, questions, evidence }
        : null,
    [readings, validation, exceptions, reconciliation, flags, questions, evidence],
  )

  /* Anything recorded from the panel changes what the rail says about it - a
     settled reading, a decided cause, a confirmed check - so the readings are
     fetched again and the tab is told, which reloads the six it holds. The tab
     badges come from the same call: an auditor who settles twenty readings and
     watches the counts stay put concludes nothing was recorded. */
  const recorded = useCallback(() => {
    setGeneration((value) => value + 1)
    onRefresh()
  }, [onRefresh])

  const [lens, setLens] = useState<ValidationFilter>('open')
  const sections = useMemo(
    () => (views === null ? [] : assemble(views, lens)),
    [views, lens],
  )

  /* All three counts, whichever one is being shown.
   *
   * Read off the section totals rather than off the filtered rail, because the
   * rail only holds what the lens admits and these have to say what the lens
   * is hiding. A toggle whose labels counted only the visible rows would report
   * "did not run 0" on the tab that exists to stop exactly that reading. */
  const lensTotals = useMemo<Record<ValidationFilter, number>>(() => {
    const parts = views?.validation.sections ?? []
    const live = (views?.exceptions.issues ?? []).filter((issue) => issue.stillPresent)
    return {
      // Less the checks shown under a cause with the same lines - one finding.
      open: parts.reduce((n, s) => n + s.warnings + s.exceptions, 0) + live.length - foldedCount(parts, live),
      passed: parts.reduce((n, s) => n + s.passed, 0),
      notRun: parts.reduce((n, s) => n + s.notRun, 0),
      all: 0,
    }
  }, [views])
  const flat = useMemo(() => sections.flatMap((s) => s.rungs.flatMap((r) => r.boxes)), [sections])
  // Falling back to the first box is also what recovers from a stale
  // selection: a key from the previous round names nothing in this one.
  const current = flat.find((box) => box.id === picked) ?? flat[0] ?? null

  if (error) return <StateNotice tone="error" title="Could not load" message={error} />
  if (views === null) {
    return <StateNotice tone="loading" title="Building the page" message="Reading what this round produced." />
  }

  const decided = views.flags.flags.filter((flag) => flag.status !== 'OPEN').length

  return (
    <div className="space-y-3">
      {/* The one button that ends the review, at the top of the page the
          review is done on. It used to be halfway down the Investigation
          section, under however many issues that case happened to have. */}
      <ReviewProgress
        caseId={caseId}
        reload={decided + generation}
        onCompleted={recorded}
        onGoToCorrespondence={onGoToCorrespondence}
        onGoToFindings={onGoToFindings}
      />

      <Header views={views} boxes={flat.length} />

      {flat.length === 0 ? (
        <StateNotice
          tone="empty"
          title="Nothing has been analysed yet"
          message="Attach the taxpayer's documents and run a round. Every section below stays on the rail whether or not it has anything in it, so an empty one means the checks found nothing rather than that they were never offered."
        />
      ) : (
        <div className="flex flex-col gap-4 lg:flex-row">
          <nav className="w-full shrink-0 overflow-hidden rounded-xl border border-sand-rule bg-white lg:sticky lg:top-4 lg:max-h-[calc(100vh-6rem)] lg:w-[27rem] lg:overflow-y-auto">
            {sections.map((section) => (
              <div key={section.key}>
                <div className="border-y border-sand-rule bg-sand-soft px-4 py-2 first:border-t-0">
                  <div className="flex items-baseline justify-between gap-3">
                    <span className="text-[11px] font-semibold tracking-wider text-ink-soft uppercase">
                      {section.label}
                    </span>
                    <span className="font-mono text-[11px] text-ink-muted">
                      {count(section.rungs.reduce((n, rung) => n + rung.boxes.length, 0))}
                    </span>
                  </div>
                  <p className="mt-0.5 text-[11px] leading-snug text-ink-faint">{section.blurb}</p>

                  {/* Which verdict the rail is showing, and what the other two
                      hold. The counts are the point: a page may put "did not
                      run" off the default view, and may not let an auditor
                      forget there are 79 of them. */}
                  {section.lens ? (
                    <div className="mt-2 flex gap-1 rounded-lg bg-white p-0.5">
                      {LENSES.map((entry) => (
                        <button
                          key={entry.id}
                          type="button"
                          onClick={() => setLens(entry.id)}
                          aria-pressed={lens === entry.id}
                          className={`flex flex-1 items-center justify-center gap-1.5 rounded-md px-2 py-1.5 text-[11px] transition ${
                            lens === entry.id
                              ? 'border border-sand-rule bg-sand-soft font-semibold text-ink'
                              : 'border border-transparent font-medium text-ink-muted hover:text-ink'
                          }`}
                        >
                          <span className="truncate">{entry.label}</span>
                          <span
                            className={`rounded-full px-1.5 py-px font-mono text-[10px] font-medium ${entry.tone}`}
                          >
                            {lensTotals[entry.id]}
                          </span>
                        </button>
                      ))}
                    </div>
                  ) : null}
                </div>
                {section.lens && section.rungs.length === 0 ? (
                  <p className="px-4 py-3 text-[11px] text-ink-muted">
                    No check on this round falls under that view.
                  </p>
                ) : null}
                {section.rungs.map((rung) => (
                  <div key={rung.key}>
                    {/* A sub-heading only where the section has more than one
                        run under it. On a section with one it would repeat the
                        heading above it. */}
                    {section.rungs.length > 1 ? (
                      <div className="flex items-baseline justify-between gap-3 bg-white px-4 pt-2.5 pb-1">
                        <span className="text-[10.5px] font-semibold tracking-wide text-ink-muted">
                          {rung.label}
                        </span>
                        <span className="font-mono text-[10.5px] text-ink-faint">{rung.note}</span>
                      </div>
                    ) : null}
                    <ul>
                      {rung.boxes.map((box) => (
                        <RailRow
                          key={box.id}
                          box={box}
                          selected={box.id === current?.id}
                          onPick={() => setPicked(box.id)}
                        />
                      ))}
                    </ul>
                  </div>
                ))}
              </div>
            ))}
          </nav>

          <div className="min-w-0 flex-1">
            {current === null ? null : (
              <Panel
                caseId={caseId}
                round={round}
                box={current}
                views={views}
                kindOptions={kindOptions}
                onRecorded={recorded}
              />
            )}
          </div>
        </div>
      )}
    </div>
  )
}

/** Everything the four sections read, fetched once for the page. */
interface Views {
  readings: ReadingsView
  validation: ValidationView
  exceptions: ExceptionLogView
  reconciliation: ReconciliationView
  flags: FlagsView
  questions: InvestigationView
  evidence: EvidenceView
}

/**
 * The rail, from the same views the four sections render.
 *
 * Order is the argument. Scope comes first inside Validation because a verdict
 * is only ever a statement about the columns that were there to read, and a
 * screen that puts "how far this round reached" last has already invited the
 * reading it exists to prevent.
 */
/**
 * The reading cards this page lists: the schedule's rules, and the card for
 * imports stating no VAT where the case holds some - it asks two of the rules'
 * questions and is as much to decide as either.
 */
function readingCards(readings: ReadingsView): ReadingRule[] {
  return [...readings.rules, ...(readings.unstatedImports ? [readings.unstatedImports] : [])]
}

function assemble(views: Views, lens: ValidationFilter): Section[] {
  const sections: Section[] = []

  const rules = readingCards(views.readings)
  if (rules.length > 0) {
    sections.push({
      key: 'readings',
      label: 'Readings',
      blurb: 'Rules that reach their answer by reading the file’s own words. Each waits on you.',
      rungs: [{
        key: 'rules',
        label: 'Rules',
        note: count(rules.length),
        boxes: rules.map((rule) => ({ kind: 'reading', id: `r:${rule.number}`, rule })),
      }],
    })
  }

  const live = (views.exceptions.issues ?? []).filter((issue) => issue.stillPresent)
  // One verdict at a time, the way the validation screen already reads.
  //
  // Every verdict at once was the original argument: this page's separation is
  // by engine rather than by outcome, and a screen that files "did not run"
  // behind a tab is a screen where a clean register and an untested column look
  // the same. That is rule 2, and it is right - but the rail it produced was
  // 102 rows of which 79 said DID NOT RUN, and the nine that needed a decision
  // were somewhere inside it. A page nobody can start does not prevent a false
  // pass either.
  //
  // So the lens filters the rows and the counts stay on it, all three, always.
  // Off the default view is fine. Absent is not.
  const groups = validationGroups(
    views.validation.sections,
    live,
    views.exceptions.observations ?? [],
    lens,
  )
  // Scope leads, because a verdict is only ever a statement about the columns
  // that were there to read - and it is a box rather than a banner so it can
  // carry the full panel the validation screen folds away. Absent where there
  // is nothing to say: an empty scope box would be its own false pass.
  const rungs: Rung[] = []
  const scope = views.validation.completeness
  if (scope.datasets.length > 0 || scope.checksTotal > 0) {
    rungs.push({
      key: 'scope',
      label: 'How far this round reached',
      note: `${count(scope.checksRan)} of ${count(scope.checksTotal)} ran`,
      boxes: [{ kind: 'scope', id: 'v:scope' }],
    })
  }
  for (const group of groups) {
    rungs.push({
      key: `v:${group.key}`,
      label: group.label,
      // What the rows under this heading are, in the lens's own words.
      //
      // It used to say "4 of 13 ran", which was right when the rail carried
      // every verdict at once and is wrong now: `ran` counts the whole
      // section while the rows are only what the lens admits, so the two
      // numbers stopped being about the same population. Under a lens there
      // is one verdict to report and the count of it is the whole note; the
      // three totals live on the toggle above.
      note: group.key === 'cross-document'
        ? `${count(group.rows.length)} open`
        : `${count(group.rows.length)} ${LENS_VERB[lens]}`,
      boxes: group.rows.map((row) => ({ kind: 'validation', id: `v:${row.id}`, row })),
    })
  }
  // Shown whenever the round produced checks at all, even where the lens
  // admits none of them. A section that vanished under one verdict would take
  // its own toggle with it, and an auditor who switched to "what passed" on a
  // case with no passes would be left with no way back.
  if (rungs.length > 0 || views.validation.sections.length > 0) {
    sections.push({
      key: 'validation',
      label: 'Validation',
      blurb: 'Every check this round ran. One verdict at a time - the counts below hold the rest.',
      rungs,
      lens: true,
    })
  }

  // The net position is off this page for the same reason it is off the
  // reconciliation tab: it nets a sales difference against a purchase one and
  // presents the result as a comparison, which it is not.
  const halves = (views.reconciliation.sides ?? []).filter((side) => side.side !== 'OVERVIEW')
  if (halves.length > 0) {
    sections.push({
      key: 'reconciliation',
      label: 'Reconciliation',
      blurb: 'What the return declares, against what the documents support. One box per comparison.',
      rungs: [{
        key: 'sides',
        label: 'Comparisons',
        note: count(halves.length),
        boxes: halves.map((side) => ({ kind: 'comparison', id: `x:${side.side}`, side })),
      }],
    })
  }

  const investigation: Rung[] = []
  if (views.flags.flags.length > 0) {
    investigation.push({
      key: 'issues',
      label: 'Issues to decide',
      note: count(views.flags.flags.length),
      boxes: views.flags.flags.map((flag) => ({ kind: 'issue', id: `f:${flag.flagId}`, flag })),
    })
  }
  if (views.questions.hypotheses.length > 0) {
    investigation.push({
      key: 'questions',
      label: 'Extra observations',
      note: count(views.questions.hypotheses.length),
      boxes: views.questions.hypotheses.map((hypothesis) => ({
        kind: 'question', id: `q:${hypothesis.id}`, hypothesis,
      })),
    })
  }
  if (investigation.length > 0) {
    sections.push({
      key: 'investigation',
      label: 'Investigation',
      blurb: 'One row per cause, however many checks fired on it - and what no check looks for.',
      rungs: investigation,
    })
  }

  return sections
}

/** What the page is about, before any of it. */
function Header({ views, boxes }: { views: Views; boxes: number }) {
  const exposure = views.flags.flags.reduce(
    (total, flag) => total + Math.abs(Number(flag.vatImpact ?? 0)), 0,
  )
  const waiting = readingCards(views.readings).reduce(
    (sum, rule) => sum + rule.questions.reduce((n, question) => n + question.awaiting, 0), 0,
  )

  return (
    <div className="flex flex-wrap items-end justify-between gap-3">
      <div>
        <h2 className="text-sm font-semibold text-ink">Findings</h2>
        <p className="mt-0.5 text-xs text-ink-muted">
          {count(boxes)} item(s) across the four sections · {count(views.flags.flags.length)}{' '}
          issue(s) to decide · {count(waiting)} reading(s) awaiting you
          {views.validation.roundNumber !== null ? ` · ${roundPhrase(views.validation.roundNumber)}` : ''}
        </p>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-[11px] font-semibold tracking-wider text-ink-faint uppercase">
          VAT under review
        </span>
        <span className="font-mono text-base font-semibold text-ink tabular-nums">
          {exposure > 0 ? `SAR ${sar(String(exposure))}` : 'not calculable'}
        </span>
      </div>
    </div>
  )
}

/** One row. No icon, no colour block - the severity is a word at the end. */
function RailRow({ box, selected, onPick }: { box: Box; selected: boolean; onPick: () => void }) {
  const line = reads(box)
  return (
    <li>
      <button
        type="button"
        onClick={onPick}
        aria-current={selected ? 'true' : undefined}
        className={`w-full border-b border-sand-rule/60 px-4 py-2.5 text-left transition ${
          selected ? 'bg-teal-soft' : 'bg-white hover:bg-sand-paper'
        }`}
      >
        <span className="block text-[13px] font-medium text-ink">{line.title}</span>
        <span className="mt-1 flex items-baseline gap-2">
          {line.figure ? (
            <span className="font-mono text-[11.5px] font-semibold text-ink-soft tabular-nums">
              SAR {line.figure}
            </span>
          ) : null}
          <span className="truncate font-mono text-[10.5px] text-ink-faint">
            {line.reference}
            {line.under ? ` · ${line.under}` : ''}
          </span>
          <span className="flex-1" />
          <span className="shrink-0 text-[10px] font-semibold tracking-wider text-ink-faint uppercase">
            {line.what}
          </span>
          {line.severity ? (
            <span
              className={`shrink-0 text-[10px] font-bold tracking-wider uppercase ${
                SEVERITY_WORD[line.severity] ?? 'text-ink-faint'
              }`}
            >
              {line.severity}
            </span>
          ) : null}
        </span>
      </button>
    </li>
  )
}

/** How each source's box reads on the one rail. */
function reads(box: Box): Line {
  switch (box.kind) {
    case 'reading': {
      const awaiting = box.rule.questions.reduce((n, question) => n + question.awaiting, 0)
      const blocked = box.rule.questions.every((question) => !question.available)
      return {
        // Not every card is a rule. One that is not has a code for a number,
        // and "Rule IMP-UNSTATED" would cite a rule nobody wrote.
        title:
          box.rule.numbered === false ? box.rule.title : `Rule ${box.rule.number} - ${box.rule.title}`,
        reference: box.rule.article || box.rule.instrument || 'no provision recorded',
        under: blocked
          ? 'waiting on a document'
          : awaiting > 0
            ? `${count(awaiting)} awaiting you`
            : 'agreed',
        figure: '',
        severity: null,
        what: 'Reading',
      }
    }
    case 'scope':
      return {
        title: 'How far this round reached',
        reference: 'scope',
        under: 'what each file supplied, and the column mapping',
        figure: '',
        severity: null,
        what: 'Scope',
      }
    case 'validation':
      return validationLine(box.row)
    case 'comparison': {
      const gap = box.side.unexplainedVat === null ? null : Number(box.side.unexplainedVat)
      return {
        title: box.side.label,
        reference: `${count(box.side.entries.length)} comparison(s)`,
        // A magnitude beside the word, the way the side's own chip states it:
        // which way it points is in the reading on the panel, and
        // "SAR -27,000.00 difference" reads as a negative difference rather
        // than as a direction.
        under: gap === null
          ? 'nothing to compare'
          : Math.abs(gap) < 1
            ? 'reconciles'
            : 'difference',
        figure: gap === null || Math.abs(gap) < 1 ? '' : sar(String(Math.abs(gap))),
        severity: null,
        what: 'Comparison',
      }
    }
    case 'issue':
      return {
        title: box.flag.title,
        reference: box.flag.flagCode,
        under: `${count(box.flag.recordsAffected)} record(s) · ${humanise(box.flag.status)}`,
        figure: box.flag.vatImpact ? sar(box.flag.vatImpact) : '',
        severity: box.flag.severity,
        what: 'Issue',
      }
    case 'question':
      return {
        title: box.hypothesis.statement || box.hypothesis.signalStatement,
        reference: humanise(box.hypothesis.origin),
        under: humanise(box.hypothesis.state),
        figure: box.hypothesis.amountAtStake ? sar(box.hypothesis.amountAtStake) : '',
        // A priority is not a severity, and the rail says so by leaving the
        // column empty rather than borrowing the word. An observation is a
        // reason to look; nothing has been established about it.
        severity: null,
        what: 'Observation',
      }
  }
}

function validationLine(row: ValidationRow): Line {
  if (row.kind === 'decision') {
    return {
      title: row.issue.headline,
      reference: row.issue.ruleId,
      under: `${count(row.issue.count)} transaction(s)`,
      figure: row.issue.exposure ? sar(row.issue.exposure) : '',
      severity: row.issue.severity,
      what: 'Cause',
    }
  }
  if (row.kind === 'observation') {
    return {
      title: row.observation.statement,
      reference: humanise(row.observation.kind),
      under: observationUnder(row.observation),
      figure: '',
      // A property of the file carries no severity, because it is not about
      // the taxpayer. Rule 2b, on the rail.
      severity: null,
      what: 'About the file',
    }
  }
  const notRun = row.result.status === 'NOT_RUN'
  const passed = row.result.status === 'PASSED' || row.result.status === 'PASS_WITH_TOLERANCE'
  return {
    title: row.result.ruleName,
    reference: row.result.ruleCode,
    under: notRun
      ? 'did not run'
      : `${row.group} · ${count(row.result.recordsEvaluated)} row(s) read`,
    figure: row.result.vatImpact ? sar(row.result.vatImpact) : '',
    // A pass and a check that could not look both say "not graded", and the
    // word beside them says which. Severity is only ever about a failure.
    severity: notRun || passed ? null : row.result.severity,
    what: notRun ? 'Did not run' : passed ? 'Passed' : 'Did not pass',
  }
}

/**
 * The selected box, drawn by the section that owns it.
 *
 * Every branch here hands off. Nothing in this file renders a figure, a
 * verdict or a decision control of its own: the components below are the ones
 * the four sections render, and that is the whole point of the page.
 */
function Panel({
  caseId, round, box, views, kindOptions, onRecorded,
}: {
  caseId: string
  round: number | null
  box: Box
  views: Views
  kindOptions: DocumentKindOption[]
  onRecorded: () => void
}) {
  switch (box.kind) {
    case 'reading':
      return <RuleCard rule={box.rule} caseId={caseId} onSettled={onRecorded} />

    case 'scope':
      // No card around these: both draw their own, and a card inside a card
      // says "two separate objects" twice about one.
      return (
        <div className="space-y-4">
          <CompletenessPanel
            completeness={views.validation.completeness}
            roundNumber={views.validation.roundNumber}
          />
          <ColumnMapping caseId={caseId} onSettled={onRecorded} />
          {/* The checks that could not run are the one place on this page
              where the next act is always the same: ask for the document that
              would let them. It joins the same letter as every other ask. */}
          <div className="rounded-xl border border-sand-rule bg-white px-5 py-4">
            <p className="mb-2 text-[11px] font-semibold tracking-wider text-ink-muted uppercase">
              What would open the checks that could not run
            </p>
            <AskTaxpayer
              caseId={caseId}
              subject={`${roundLabel(views.validation.roundNumber) || 'The case'} - checks that could not run for want of data`}
              onAsked={onRecorded}
            />
          </div>
        </div>
      )

    case 'validation':
      return (
        <div className="rounded-xl border border-sand-rule bg-white p-6">
          <ValidationBox
            caseId={caseId}
            round={views.validation.roundNumber}
            row={box.row}
            exceptions={views.exceptions}
            onRecorded={onRecorded}
          />
        </div>
      )

    case 'comparison':
      return <Side caseId={caseId} round={round} side={box.side} />

    case 'issue':
      return (
        <div className="overflow-hidden rounded-xl border border-sand-rule">
          <IssueDetailPanel
            key={box.flag.flagId}
            caseId={caseId}
            round={round}
            flag={box.flag}
            reassessment={(views.flags.reassessments ?? [])
              .find((entry) => entry.flagId === box.flag.flagId)}
            requests={requestsFor(views.evidence, box.flag)}
            kindOptions={kindOptions}
            // Nothing to close: the rail is the list, and the panel is always
            // showing one of it. Kept on the props because the same component
            // is a drawer on the Investigation section.
            onClose={() => {}}
            onDecided={onRecorded}
            inline
          />
        </div>
      )

    case 'question':
      return (
        <div className="overflow-hidden rounded-xl border border-sand-rule bg-white">
          {/* QuestionDetail is the open half of a row whose closed half
              carried the statement and the chips, so the statement is put
              back above it rather than lost with the row. */}
          <div className="px-4 py-3">
            <p className="text-sm text-slate-900">
              {box.hypothesis.statement || box.hypothesis.signalStatement}
            </p>
            {box.hypothesis.statement ? (
              <p className="mt-0.5 text-xs text-slate-500">
                Raised from: {box.hypothesis.signalStatement}
              </p>
            ) : null}
          </div>
          <QuestionDetail
            key={box.hypothesis.id}
            caseId={caseId}
            hypothesis={box.hypothesis}
            kindOptions={kindOptions}
            onDecided={onRecorded}
            onRefresh={onRecorded}
          />
        </div>
      )
  }
}

/** The validation screen's own three panels, chosen the way it chooses them. */
function ValidationBox({
  caseId, round, row, exceptions, onRecorded,
}: {
  caseId: string
  /** The round the row is from, so a check's lines are read from the same one. */
  round: number | null
  row: ValidationRow
  exceptions: ExceptionLogView
  onRecorded: () => void
}) {
  if (row.kind === 'decision') {
    // The rows under a cause are the exception rows themselves, indexed the
    // way the validation screen indexes them, so opening one costs no fetch.
    const members = new Map<string, SpecException>(
      exceptions.exceptions.map((found) => [found.id, found]),
    )
    return (
      <DecisionDetail
        caseId={caseId}
        issue={row.issue}
        members={members}
        alsoRaisedBy={row.alsoRaisedBy}
        onDecided={onRecorded}
      />
    )
  }
  if (row.kind === 'observation') {
    return (
      <ObservationDetail
        caseId={caseId}
        group={row.group}
        observation={row.observation}
        onAsked={onRecorded}
      />
    )
  }
  return (
    <CheckDetail
      caseId={caseId}
      round={round}
      group={row.group}
      result={row.result}
      onActed={onRecorded}
    />
  )
}

/** The evidence requests raised for one issue, indexed the way the section does. */
function requestsFor(evidence: EvidenceView, flag: FlagRow): Recommendation[] {
  return (evidence.recommendations ?? []).filter((recommendation) => {
    const issues = recommendation.issues ?? []
    if (issues.length > 0) return issues.some((issue) => issue.flagCode === flag.flagCode)
    return recommendation.flagCode === flag.flagCode
  })
}
