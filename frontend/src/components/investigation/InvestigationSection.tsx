import { useEffect, useMemo, useRef, useState } from 'react'
import { investigationApi } from '../../investigation/api'
import {
  OUTCOME_LABELS, OUTCOME_STYLES, PRIORITY_STYLES, count, humanise, sar,
} from '../../investigation/display'
import type {
  AskKind, AuditorDecisionKind, DocumentKindOption, EvidenceView, FlagRow, FlagsView, Hypothesis,
  InvestigationView, InvestigatorReport, Reassessment, Recommendation, ReviewCompleted, ReviewStatus,
} from '../../investigation/types'
import { StateNotice } from '../StateNotice'
import { PlanSummary, RecommendationItem } from './EvidencePlan'
import { IssueDetailPanel } from './IssueDetailPanel'
import { Chip, EmptyState, Notice } from './primitives'
import {
  BadgeLegend, InvestigatorCard, ObservationsEmpty, QuestionChips, QuestionDetail, QuestionHeader,
  RaiseObservation,
} from './QuestionsPanel'
import { ReviewCompleteModal } from './ReviewCompleteModal'

/**
 * The issues, the observations and what to ask for - one list, one item open.
 *
 * This used to be three stacked panels: the observations, then a card per
 * issue with a drawer that opened over the page, then the evidence plan. Each
 * was right on its own, and the three together made a page an auditor scrolled
 * rather than worked: an issue's decision sat in a drawer that closed itself
 * the moment the decision was recorded, and the plan the decisions fed was
 * below everything they had just decided.
 *
 * So it is an inbox. The left is a list with three tabs - the issues, what no
 * check looks for, and what to ask the taxpayer for - filtered by where each
 * one stands. The right is the one selected, drawn by **the component that
 * already draws it**: the issue panel with its five sections, its articles and
 * its decision; the observation's header, detail and decision; the plan's own
 * card. Nothing on the right is summarised, re-worded or re-computed here,
 * because that is the only way to be sure nothing was lost in the move. The
 * inbox owns the list, the order and the step to the next one, and that is all.
 *
 * A decision remounts the tab, so where the auditor was is kept outside it, per
 * case, and the item after the one just decided is opened once the list has
 * been drawn again. The step forward is the point: an inbox that went back to
 * the top after every decision would be a list again.
 */

type Tab = 'issues' | 'observations' | 'asks'
type IssueGroup = 'decide' | 'asked' | 'decided'
type IssueFilter = IssueGroup | 'all'
type ObservationFilter = 'open' | 'settled' | 'all'
type Order = 'severity' | 'vat' | 'records'

/** The investigator's reading of the whole case, pinned above the observations. */
const CASE_VIEW = 'case-as-a-whole'

/** What was last recorded, said once the refresh has drawn the screen again. */
interface Flash {
  text: string
  tab: Tab
  id: string
}

interface Place {
  tab: Tab
  issueFilter: IssueFilter
  order: Order
  issue: string | null
  observationFilter: ObservationFilter
  observation: string | null
  ask: string | null
  /** The list as it stood when something was recorded, so the item after it
   *  can be found once the refresh has drawn the list without it. */
  queue: string[]
  flash: Flash | null
}

/**
 * Where the auditor was, per case.
 *
 * Every decision refreshes the workspace, and the refresh remounts this tab -
 * that is how the six views it shows are read again together rather than one
 * of them going stale. Kept in component state, the selection would go with it
 * and every decision would put the auditor back at the top of the list. Kept
 * here it outlives the remount and nothing else: a reload starts afresh, which
 * is what a reload is for.
 */
const places = new Map<string, Place>()

const SEVERITY_RANK: Record<string, number> = { CRITICAL: 0, HIGH: 1, MEDIUM: 2, LOW: 3, INFO: 4 }

/** A dot, not a block: the word beside it carries the severity, the dot finds it. */
const SEVERITY_DOT: Record<string, string> = {
  CRITICAL: 'bg-rose-600',
  HIGH: 'bg-rose-400',
  MEDIUM: 'bg-amber-500',
  LOW: 'bg-slate-400',
  INFO: 'bg-sky-500',
}

const ISSUE_FILTERS: { key: IssueFilter; label: string }[] = [
  { key: 'decide', label: 'To decide' },
  { key: 'asked', label: 'Asked the taxpayer' },
  { key: 'decided', label: 'Decided' },
  { key: 'all', label: 'All' },
]

const FILTER_WORDS: Record<IssueFilter, string> = {
  decide: 'to decide',
  asked: 'asked the taxpayer',
  decided: 'decided',
  all: 'all issues',
}

const OBSERVATION_FILTERS: { key: ObservationFilter; label: string }[] = [
  { key: 'open', label: 'Open' },
  { key: 'settled', label: 'Settled' },
  { key: 'all', label: 'All' },
]

/**
 * The plan in the order an auditor works it: what is waiting on them, what
 * they approved, what the plan held back because the case already has it,
 * and what they turned down.
 */
const PLAN_GROUPS: { key: string; label: string; holds: (recommendation: Recommendation) => boolean }[] = [
  { key: 'proposed', label: 'Proposed, waiting on you', holds: (r) => r.status === 'PROPOSED' },
  { key: 'approved', label: 'Approved for the request', holds: (r) => r.status === 'APPROVED' || r.status === 'EDITED' },
  {
    key: 'held',
    label: 'Not requested: the case already holds it',
    holds: (r) => r.status === 'REJECTED' && Boolean(r.evidenceHeld),
  },
  { key: 'rejected', label: 'Rejected', holds: (r) => r.status === 'REJECTED' && !r.evidenceHeld },
]

/**
 * Where an issue stands, by the auditor's last decision on it.
 *
 * Exactly the reading the review takes when it counts what is left, so the
 * list and the bar above it cannot count the same issue two ways: no decision,
 * or one keeping it under review, is still to decide; an ask is waiting on the
 * taxpayer; anything else closes it. The decision is read as recorded rather
 * than off the outcome, because an ask and "keep under review" both leave the
 * outcome where the engine put it.
 */
const DECIDED: ReadonlySet<AuditorDecisionKind> = new Set<AuditorDecisionKind>([
  'CONFIRM_FINDING', 'ACCEPT_EXPLANATION', 'RESOLVE', 'NOT_APPLICABLE', 'CLOSE_WITHOUT_FINDING',
])

function groupOf(reassessment: Reassessment | undefined): IssueGroup {
  const decision = reassessment?.decision ?? null
  if (decision === 'REQUEST_MORE_EVIDENCE') return 'asked'
  if (decision !== null && DECIDED.has(decision)) return 'decided'
  return 'decide'
}

/** What a decision that leaves the outcome alone is called on the row. */
const DECISION_WORDS: Partial<Record<AuditorDecisionKind, string>> = {
  CLOSE_WITHOUT_FINDING: 'Closed, no finding',
  KEEP_UNDER_REVIEW: 'Kept under review',
}

/** The one chip a row carries, and whose word it is. */
function stateOf(reassessment: Reassessment | undefined): { label: string; tone: string; title?: string } {
  const group = groupOf(reassessment)
  if (!reassessment) return { label: 'To decide', tone: 'bg-slate-100 text-slate-600 ring-slate-300' }
  const by = reassessment.decidedBy || 'the auditor'
  if (group === 'asked') {
    return { label: 'Asked the taxpayer', tone: 'bg-sky-50 text-sky-700 ring-sky-200', title: `Asked by ${by}` }
  }
  const named = reassessment.decision ? DECISION_WORDS[reassessment.decision] : undefined
  if (group === 'decided') {
    return named
      ? { label: named, tone: 'bg-slate-600 text-white ring-slate-700', title: `Decided by ${by}` }
      : { label: OUTCOME_LABELS[reassessment.outcome], tone: OUTCOME_STYLES[reassessment.outcome], title: `Decided by ${by}` }
  }
  if (named) {
    return { label: named, tone: 'bg-violet-50 text-violet-700 ring-violet-200', title: `By ${by}. Still to decide.` }
  }
  if (reassessment.recommendedAction === 'AWAIT_REPLY') {
    return {
      label: 'Reply awaited',
      tone: 'bg-amber-50 text-amber-800 ring-amber-200',
      title: reassessment.recommendedBecause,
    }
  }
  return {
    label: OUTCOME_LABELS[reassessment.outcome],
    tone: OUTCOME_STYLES[reassessment.outcome],
    title: 'The system’s reading. Not a decision.',
  }
}

function magnitude(value: string | null): number {
  return Math.abs(Number(value ?? 0)) || 0
}

/** Severity first and VAT at stake within it, unless the auditor asks otherwise. */
function ordered(flags: FlagRow[], order: Order): FlagRow[] {
  return [...flags].sort((a, b) => {
    const severity = (SEVERITY_RANK[a.severity] ?? 9) - (SEVERITY_RANK[b.severity] ?? 9)
    const vat = magnitude(b.vatImpact) - magnitude(a.vatImpact)
    const amount = magnitude(b.amountAffected) - magnitude(a.amountAffected)
    if (order === 'vat') return vat || severity || amount
    if (order === 'records') return (b.recordsAffected - a.recordsAffected) || severity || vat
    return severity || vat || amount
  })
}

/**
 * The item to show: the one asked for, or the one that followed it.
 *
 * After a decision the issue decided usually leaves the list it was in, and the
 * list it left is in `queue`. The item after it there is the next one to work;
 * failing that the one before it; failing that the top.
 */
function pickFrom<T>(list: T[], wanted: string | null, queue: string[], key: (item: T) => string): T | null {
  if (list.length === 0) return null
  if (wanted) {
    const here = list.find((item) => key(item) === wanted)
    if (here) return here
    const at = queue.indexOf(wanted)
    if (at >= 0) {
      const present = new Set(list.map(key))
      const after = queue.slice(at + 1).find((id) => present.has(id))
        ?? queue.slice(0, at).reverse().find((id) => present.has(id))
      const found = after ? list.find((item) => key(item) === after) : undefined
      if (found) return found
    }
  }
  return list[0]
}

function short(text: string, limit = 90): string {
  const clean = text.trim()
  return clean.length > limit ? `${clean.slice(0, limit - 1).trimEnd()}…` : clean
}

/**
 * What was recorded, after what it was recorded on: "Purchase invoices:
 * approved." The subject leads because it is what the line is scanned for, and
 * what was recorded can run to a sentence of its own.
 */
function said(subject: string, what: string): string {
  return `${subject}: ${what.charAt(0).toLowerCase()}${what.slice(1)}.`
}

function filterChip(on: boolean): string {
  return `inline-flex items-center gap-1 rounded-full border px-2.5 py-1 text-[11px] font-medium transition ${
    on ? 'border-ink bg-ink text-white' : 'border-sand-rule bg-white text-ink-soft hover:text-ink'
  }`
}

function rowClass(selected: boolean): string {
  return `flex w-full items-start gap-3 border-b border-sand-rule/60 px-4 py-3 text-left transition ${
    selected ? 'bg-teal-soft' : 'bg-white hover:bg-sand-paper'
  }`
}

export function InvestigationSection({
  caseId,
  round,
  flags,
  evidence,
  questions,
  kindOptions = [],
  onRaiseFinding,
  onGoToCorrespondence,
  onGoToFindings,
  onRefresh,
}: {
  caseId: string
  round: number | null
  flags: FlagsView
  evidence: EvidenceView | null
  /** What no check looks for. Null while it loads, and the tab says so. */
  questions: InvestigationView | null
  //: For the document picker behind "ask for a document". Passed down rather
  //  than fetched here: the workspace already holds them and a second request
  //  for a fixed list is a request nobody needs to make.
  kindOptions?: DocumentKindOption[]
  //: Opens the finding composer, which lives on the Findings tab. Optional so
  //  the section still renders where nothing can route there.
  onRaiseFinding?: () => void
  //: Where the letter the review drafts is read and sent, and where a decided
  //  issue is written up. Both are the auditor's next act once the review is
  //  finished, and the modal that says which is which has to be able to go
  //  there rather than name the screen and leave them to find it.
  onGoToCorrespondence?: () => void
  onGoToFindings?: () => void
  onRefresh: () => void
}) {
  /** Requests indexed by the issue that raised them, so the ask sits with it. */
  const byIssue = useMemo(() => {
    const found = new Map<string, Recommendation[]>()
    for (const recommendation of evidence?.recommendations ?? []) {
      for (const issue of recommendation.issues ?? []) {
        const list = found.get(issue.flagCode) ?? []
        list.push(recommendation)
        found.set(issue.flagCode, list)
      }
      if ((recommendation.issues ?? []).length === 0 && recommendation.flagCode) {
        const list = found.get(recommendation.flagCode) ?? []
        list.push(recommendation)
        found.set(recommendation.flagCode, list)
      }
    }
    return found
  }, [evidence])

  const reassessed = useMemo(
    () => new Map((flags.reassessments ?? []).map((entry) => [entry.flagId, entry])),
    [flags.reassessments],
  )

  const hypotheses = useMemo(() => questions?.hypotheses ?? [], [questions])
  const recommendations = useMemo(() => evidence?.recommendations ?? [], [evidence])
  //: A stand-in answered when no model did, and has nothing of the case's to say.
  const report: InvestigatorReport | null =
    questions?.investigator && !questions.investigator.standIn ? questions.investigator : null

  const groupCounts = useMemo(() => {
    const found: Record<IssueGroup, number> = { decide: 0, asked: 0, decided: 0 }
    for (const flag of flags.flags) found[groupOf(reassessed.get(flag.flagId))] += 1
    return found
  }, [flags.flags, reassessed])

  const [place, setPlace] = useState<Place>(() => places.get(caseId) ?? {
    tab: flags.flags.length > 0 || hypotheses.length === 0 ? 'issues' : 'observations',
    issueFilter: groupCounts.decide > 0 ? 'decide' : 'all',
    order: 'severity',
    issue: null,
    observationFilter: 'open',
    observation: null,
    ask: null,
    queue: [],
    flash: null,
  })
  useEffect(() => { places.set(caseId, place) }, [caseId, place])

  //: Which case-level ask composer is open, if either.
  const [asking, setAsking] = useState<AskKind | null>(null)
  const [raising, setRaising] = useState(false)

  /** Moving anywhere puts the last confirmation away: it was about where they were. */
  const go = (patch: Partial<Place>) => setPlace((was) => ({ ...was, flash: null, ...patch }))

  //: The detail column, which scrolls on its own beside the list on a wide
  //  screen and sits under it on a narrow one.
  const detailRef = useRef<HTMLDivElement>(null)
  //: Set by a row the auditor chose, so the column is brought into view for
  //  that and not for the remount after a decision.
  const chosen = useRef(false)
  const choose = (patch: Partial<Place>) => { chosen.current = true; go(patch) }

  const issueList = useMemo(
    () => ordered(
      flags.flags.filter(
        (flag) => place.issueFilter === 'all' || groupOf(reassessed.get(flag.flagId)) === place.issueFilter,
      ),
      place.order,
    ),
    [flags.flags, reassessed, place.issueFilter, place.order],
  )
  const issue = pickFrom(issueList, place.issue, place.queue, (flag) => flag.flagId)

  const openCount = hypotheses.filter((h) => h.state !== 'CONFIRMED' && h.state !== 'DISMISSED').length
  const settledCount = hypotheses.length - openCount
  const observationList = useMemo(
    () => hypotheses.filter((hypothesis) => {
      const settled = hypothesis.state === 'CONFIRMED' || hypothesis.state === 'DISMISSED'
      return place.observationFilter === 'all' || (place.observationFilter === 'settled') === settled
    }),
    [hypotheses, place.observationFilter],
  )
  const observationIds = [...(report ? [CASE_VIEW] : []), ...observationList.map((h) => h.id)]
  const observationId = pickFrom(observationIds, place.observation, place.queue, (id) => id)
  const observation = observationList.find((h) => h.id === observationId) ?? null

  const askList = useMemo(
    () => PLAN_GROUPS.flatMap((group) => recommendations.filter(group.holds)),
    [recommendations],
  )
  const ask = pickFrom(askList, place.ask, place.queue, (recommendation) => recommendation.id)
  const proposedCount = recommendations.filter((r) => r.status === 'PROPOSED').length
  const approvedCount = recommendations.filter((r) => r.status === 'APPROVED' || r.status === 'EDITED').length

  //: A new item starts at its top. On a wide screen that is the column's own
  //  scroll; on a narrow one the column is below the list, so a row the auditor
  //  chose brings it into view rather than changing something off screen.
  const showing = `${place.tab}:${issue?.flagId ?? ''}:${observationId ?? ''}:${ask?.id ?? ''}`
  useEffect(() => {
    const column = detailRef.current
    if (!column) return
    column.scrollTop = 0
    if (chosen.current && typeof window !== 'undefined' && !window.matchMedia('(min-width: 1024px)').matches) {
      column.scrollIntoView({ block: 'start', behavior: 'smooth' })
    }
    chosen.current = false
  }, [showing])

  /**
   * Something was recorded: say so after the refresh, and open what comes next.
   *
   * Written to the store before the refresh is asked for, because the refresh
   * unmounts this component - an effect would never get to run.
   */
  function record(tab: Tab, id: string, queue: string[], text: string) {
    const next: Place = {
      ...place,
      tab,
      queue,
      flash: { text, tab, id },
      ...(tab === 'issues' ? { issue: id } : tab === 'observations' ? { observation: id } : { ask: id }),
    }
    places.set(caseId, next)
    setPlace(next)
    onRefresh()
  }

  function reopen(flash: Flash) {
    if (flash.tab === 'issues') go({ tab: 'issues', issueFilter: 'all', issue: flash.id })
    else if (flash.tab === 'observations') go({ tab: 'observations', observationFilter: 'all', observation: flash.id })
    else go({ tab: 'asks', ask: flash.id })
  }

  //: Bumped on every decision so the progress banner recounts. The banner is
  //  the only thing on this screen that changes when an issue two rows down is
  //  decided, and a stale "17 of 21" is worse than none.
  const reload = flags.flags.filter((flag) => flag.status !== 'OPEN').length

  const carried = (flags.reassessments ?? []).filter((entry) => !entry.firstSeen)
  const exposure = flags.flags.reduce(
    (total, flag) => total + Number(flag.vatImpact ?? 0), 0,
  )

  const observationsSubtitle = !questions
    ? 'Still loading.'
    : hypotheses.length === 0
      ? 'This list holds what no check looks for.'
      : `Nothing checks for these - they come from reading the file, from the regulations, ` +
        `or from you. An observation is a reason to look, not a finding. ` +
        `${openCount} open, ${settledCount} settled.` +
        (questions.signalsOpen > 0
          ? ` ${questions.signalsOpen} more have no observation open yet.`
          : '') +
        (questions.signalsImmaterial > 0
          ? ` ${questions.signalsImmaterial} fell below the SAR ` +
            `${sar(questions.materialityThreshold)} materiality threshold and are not listed.`
          : '')

  const tabs: { key: Tab; label: string; total: number }[] = [
    { key: 'issues', label: 'Issues', total: flags.flags.length },
    { key: 'observations', label: 'Observations', total: hypotheses.length },
    { key: 'asks', label: 'To ask for', total: recommendations.length },
  ]

  function step<T>(list: T[], current: T | null, by: number, key: (item: T) => string): string | null {
    if (list.length === 0) return null
    const at = current === null ? -1 : list.indexOf(current)
    return key(list[(Math.max(at, 0) + by + list.length) % list.length])
  }

  return (
    <div className="space-y-4">
      {/* Where the reading says what it could not do - most often that no
          model answered, or that the sweep had no premise to read against.
          Above the tabs rather than inside one, because it bears on what the
          round raised and not only on the list it used to head. */}
      {questions?.note ? <Notice tone="warn">{questions.note}</Notice> : null}

      <header className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-sm font-semibold text-slate-900">
            {flags.flags.length === 0
              ? 'No issues on this round'
              : `${count(flags.flags.length)} issue(s) to decide`}
          </h2>
          <p className="mt-0.5 text-xs text-slate-600">
            A check failed on each. One row per cause, however many checks fired on it.
          </p>
          <p className="mt-0.5 text-xs text-slate-500">
            {exposure > 0
              ? `SAR ${sar(String(exposure))} of VAT under review across them.`
              : 'No VAT impact is calculable from what is held.'}
            {carried.length > 0
              ? ` ${carried.length} carried forward from round ${flags.roundNumber - 1}.`
              : ''}
          </p>
        </div>

        {/* What the checks and the reading between them did not cover. Placed
            on the header rather than inside any list, because something the
            auditor noticed themselves belongs to none of them - and making them
            attach it to the nearest issue that half fits is how a case ends up
            with an evidence request filed against a rule that was never the
            point. */}
        <div className="flex flex-col items-end gap-1">
          <div className="flex flex-wrap justify-end gap-2">
            {onRaiseFinding ? (
              <button
                type="button"
                onClick={onRaiseFinding}
                className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
              >
                Raise a finding
              </button>
            ) : null}
            <button
              type="button"
              onClick={() => setAsking(asking === 'INFORMATION' ? null : 'INFORMATION')}
              className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
            >
              Request information
            </button>
            <button
              type="button"
              onClick={() => setAsking(asking === 'DOCUMENT' ? null : 'DOCUMENT')}
              className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
            >
              Request a document
            </button>
          </div>
          <span className="text-[11px] text-slate-500">
            For anything the checks and the reading both missed.
          </span>
        </div>
      </header>

      {asking ? (
        <CaseAsk
          caseId={caseId}
          askKind={asking}
          kindOptions={kindOptions}
          onCancel={() => setAsking(null)}
          onAsked={() => { setAsking(null); onRefresh() }}
        />
      ) : null}

      <ReviewProgress
        caseId={caseId}
        reload={reload}
        onCompleted={onRefresh}
        onGoToCorrespondence={onGoToCorrespondence}
        onGoToFindings={onGoToFindings}
      />

      <div className="flex flex-col gap-4 lg:flex-row lg:items-start">
        <nav
          aria-label="What to work through"
          className="w-full shrink-0 rounded-xl border border-sand-rule bg-white lg:sticky lg:top-4 lg:max-h-[calc(100vh-2rem)] lg:w-[25rem] lg:overflow-y-auto"
        >
          <div
            role="tablist"
            aria-label="Issues, observations, or what to ask for"
            className="flex gap-1 rounded-t-xl border-b border-sand-rule bg-white p-2 lg:sticky lg:top-0 lg:z-10"
          >
            {tabs.map((tab) => {
              const on = place.tab === tab.key
              return (
                <button
                  key={tab.key}
                  type="button"
                  role="tab"
                  aria-selected={on}
                  onClick={() => go({ tab: tab.key })}
                  className={`flex flex-1 items-center justify-center gap-1.5 rounded-lg px-2 py-1.5 text-xs transition ${
                    on
                      ? 'border border-sand-rule bg-sand-soft font-semibold text-ink'
                      : 'border border-transparent font-medium text-ink-muted hover:text-ink'
                  }`}
                >
                  {tab.label}
                  <span className="font-mono text-[11px] opacity-70">{tab.total}</span>
                </button>
              )
            })}
          </div>

          {place.tab === 'issues' ? (
            <>
              <div className="border-b border-sand-rule bg-sand-soft px-4 py-3">
                <div role="group" aria-label="Which issues to list" className="flex flex-wrap gap-1.5">
                  {ISSUE_FILTERS.map((entry) => {
                    const on = place.issueFilter === entry.key
                    const total = entry.key === 'all' ? flags.flags.length : groupCounts[entry.key]
                    return (
                      <button
                        key={entry.key}
                        type="button"
                        aria-pressed={on}
                        onClick={() => go({ issueFilter: entry.key })}
                        className={filterChip(on)}
                      >
                        {entry.label}
                        <span className="font-mono opacity-80">{total}</span>
                      </button>
                    )
                  })}
                </div>
                <label className="mt-2.5 flex items-center gap-2 text-[11px] font-medium text-ink-muted">
                  Order
                  <select
                    value={place.order}
                    onChange={(event) => go({ order: event.target.value as Order })}
                    className="field-input min-w-0 flex-1 py-1 text-xs"
                  >
                    <option value="severity">Severity, then VAT at stake</option>
                    <option value="vat">VAT at stake</option>
                    <option value="records">Records affected</option>
                  </select>
                </label>
              </div>
              {issueList.length === 0 ? (
                <p className="px-4 py-6 text-center text-xs text-ink-muted">
                  {flags.flags.length === 0
                    ? 'The checks raised nothing on this round.'
                    : place.issueFilter === 'decide'
                      ? 'Nothing left to decide.'
                      : 'No issue is in this list.'}
                </p>
              ) : (
                <ul>
                  {issueList.map((flag) => (
                    <IssueRow
                      key={flag.flagId}
                      flag={flag}
                      reassessment={reassessed.get(flag.flagId)}
                      selected={flag.flagId === issue?.flagId}
                      onPick={() => choose({ issue: flag.flagId })}
                    />
                  ))}
                </ul>
              )}
              <p className="px-4 py-3 text-[11px] leading-snug text-ink-faint">
                Every issue consolidates the checks that share a cause. Open one to see the transactions,
                the rules underneath it, where the figures came from and what the law says - and to record
                whether it is a finding.
              </p>
            </>
          ) : null}

          {place.tab === 'observations' ? (
            <>
              <div className="border-b border-sand-rule bg-sand-soft px-4 py-3">
                <div className="flex items-start justify-between gap-3">
                  <div className="min-w-0">
                    <p className="text-xs font-semibold text-ink">Extra observations</p>
                    <p className="mt-0.5 text-[11px] leading-snug text-ink-muted">{observationsSubtitle}</p>
                  </div>
                  <button
                    type="button"
                    onClick={() => setRaising((was) => !was)}
                    className="shrink-0 rounded-lg border border-slate-300 bg-white px-2.5 py-1 text-[11px] font-medium text-slate-700 hover:bg-slate-50"
                  >
                    Raise an observation
                  </button>
                </div>
                {hypotheses.length > 0 ? (
                  <div role="group" aria-label="Which observations to list" className="mt-2.5 flex flex-wrap gap-1.5">
                    {OBSERVATION_FILTERS.map((entry) => {
                      const on = place.observationFilter === entry.key
                      const total = entry.key === 'open' ? openCount : entry.key === 'settled' ? settledCount : hypotheses.length
                      return (
                        <button
                          key={entry.key}
                          type="button"
                          aria-pressed={on}
                          onClick={() => go({ observationFilter: entry.key })}
                          className={filterChip(on)}
                        >
                          {entry.label}
                          <span className="font-mono opacity-80">{total}</span>
                        </button>
                      )
                    })}
                  </div>
                ) : null}
              </div>
              {raising ? (
                <div className="border-b border-sand-rule p-3">
                  <RaiseObservation
                    caseId={caseId}
                    round={round}
                    onRaised={() => { setRaising(false); onRefresh() }}
                    onCancel={() => setRaising(false)}
                  />
                </div>
              ) : null}
              {report ? (
                <CaseRow
                  report={report}
                  selected={observationId === CASE_VIEW}
                  onPick={() => choose({ observation: CASE_VIEW })}
                />
              ) : null}
              {observationList.length > 0 ? (
                <ul>
                  {observationList.map((hypothesis) => (
                    <ObservationRow
                      key={hypothesis.id}
                      hypothesis={hypothesis}
                      selected={hypothesis.id === observationId}
                      onPick={() => choose({ observation: hypothesis.id })}
                    />
                  ))}
                </ul>
              ) : hypotheses.length > 0 ? (
                <p className="px-4 py-6 text-center text-xs text-ink-muted">No observation is in this list.</p>
              ) : null}
            </>
          ) : null}

          {place.tab === 'asks' ? (
            <>
              <div className="border-b border-sand-rule bg-sand-soft px-4 py-3">
                <p className="text-xs font-semibold text-ink">What to ask the taxpayer for</p>
                <p className="mt-0.5 text-[11px] leading-snug text-ink-muted">
                  {recommendations.length > 0
                    ? `The evidence plan: ${approvedCount} approved of ${proposedCount + approvedCount}. ` +
                      'What you ask on an issue or an observation waits with the review, and the bar above counts it.'
                    : 'Nothing has been proposed on this round.'}
                </p>
              </div>
              {PLAN_GROUPS.map((group) => {
                const items = recommendations.filter(group.holds)
                if (items.length === 0) return null
                return (
                  <div key={group.key}>
                    <p className="flex items-baseline justify-between gap-2 px-4 pt-3 pb-1 text-[10.5px] font-semibold tracking-wide text-ink-muted uppercase">
                      <span>{group.label}</span>
                      <span className="font-mono">{items.length}</span>
                    </p>
                    <ul>
                      {items.map((recommendation) => (
                        <AskRow
                          key={recommendation.id}
                          recommendation={recommendation}
                          selected={recommendation.id === ask?.id}
                          onPick={() => choose({ ask: recommendation.id })}
                        />
                      ))}
                    </ul>
                  </div>
                )
              })}
            </>
          ) : null}
        </nav>

        {/* Its own scroll on a wide screen, like the list beside it: the issue
            panel runs to five sections, and the decision at its foot stays in
            view the whole way down, as it did in the drawer. */}
        <div
          ref={detailRef}
          className="min-w-0 flex-1 space-y-3 lg:sticky lg:top-4 lg:max-h-[calc(100vh-2rem)] lg:overflow-y-auto lg:pr-1"
        >
          {place.flash ? (
            <div
              role="status"
              className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-teal-200 bg-teal-soft px-4 py-2.5"
            >
              <p className="min-w-0 flex-1 text-xs text-teal-ink">{place.flash.text}</p>
              <div className="flex shrink-0 gap-3">
                <button
                  type="button"
                  onClick={() => place.flash && reopen(place.flash)}
                  className="text-xs font-medium text-teal-ink underline-offset-2 hover:underline"
                >
                  Open it again
                </button>
                <button
                  type="button"
                  onClick={() => go({})}
                  className="text-xs text-teal-ink/70 hover:text-teal-ink"
                >
                  Dismiss
                </button>
              </div>
            </div>
          ) : null}

          {place.tab === 'issues' ? (
            issue ? (
              <div className="space-y-3">
                <Stepper
                  noun="Issue"
                  at={issueList.indexOf(issue)}
                  total={issueList.length}
                  where={FILTER_WORDS[place.issueFilter]}
                  onStep={(by) => go({ issue: step(issueList, issue, by, (flag) => flag.flagId) })}
                />
                {/* Clipped rather than overflow-hidden: overflow would make the
                    frame a scroll container of its own, and the decision could
                    no longer stick to the foot of the column. */}
                <div className="rounded-xl border border-sand-rule bg-white [clip-path:inset(0_round_0.75rem)]">
                  <IssueDetailPanel
                    key={issue.flagId}
                    caseId={caseId}
                    round={round}
                    flag={issue}
                    reassessment={reassessed.get(issue.flagId)}
                    requests={byIssue.get(issue.flagCode) ?? []}
                    kindOptions={kindOptions}
                    // Nothing to close: the list is on the left, and the panel
                    // is always showing one of it.
                    onClose={() => {}}
                    onDecided={(what) => record(
                      'issues',
                      issue.flagId,
                      issueList.map((flag) => flag.flagId),
                      said(issue.title, what ?? 'Recorded'),
                    )}
                    inline
                    stickyDecision
                  />
                </div>
              </div>
            ) : flags.flags.length === 0 ? (
              <EmptyState
                title="Nothing was raised"
                message="The checks that could run found nothing worth an auditor's attention. That is a result, not an error - the Validation section says how much of the rulebook the attached files supported."
              />
            ) : (
              <EmptyState
                title={place.issueFilter === 'decide' ? 'Nothing left to decide' : 'Nothing in this list'}
                message={place.issueFilter === 'decide'
                  ? 'Every issue on this round has a decision or an ask against it. Finish the review from the bar above, or open any issue to change what was recorded.'
                  : 'No issue on this round stands where this list looks.'}
                action={
                  <button type="button" className="btn-secondary py-1.5 text-xs" onClick={() => go({ issueFilter: 'all' })}>
                    Show every issue
                  </button>
                }
              />
            )
          ) : null}

          {place.tab === 'observations' ? (
            <div className="space-y-3">
              {observationId === CASE_VIEW && report ? (
                <>
                  <Stepper
                    noun="Item"
                    at={observationIds.indexOf(CASE_VIEW)}
                    total={observationIds.length}
                    where="the case as a whole"
                    onStep={(by) => go({ observation: step(observationIds, CASE_VIEW, by, (id) => id) })}
                  />
                  <InvestigatorCard
                    caseId={caseId}
                    report={report}
                    onAsked={() => record('observations', CASE_VIEW, observationIds, 'Added to the request. Nothing is sent until you finish the review.')}
                  />
                </>
              ) : observation ? (
                <>
                  <Stepper
                    noun="Observation"
                    at={observationList.indexOf(observation)}
                    total={observationList.length}
                    where={place.observationFilter === 'all' ? 'all observations' : place.observationFilter}
                    onStep={(by) => go({ observation: step(observationList, observation, by, (h) => h.id) })}
                  />
                  <div className="rounded-xl border border-sand-rule bg-white">
                    <QuestionHeader hypothesis={observation} />
                    <QuestionDetail
                      key={observation.id}
                      caseId={caseId}
                      hypothesis={observation}
                      kindOptions={kindOptions}
                      onDecided={() => record(
                        'observations',
                        observation.id,
                        observationIds,
                        `Recorded on the observation: ${short(observation.statement || observation.signalStatement)}`,
                      )}
                      onRefresh={() => record(
                        'observations',
                        observation.id,
                        observationIds,
                        `Added to the request: ${short(observation.statement || observation.signalStatement)}`,
                      )}
                    />
                  </div>
                </>
              ) : !questions ? (
                <StateNotice tone="loading" title="Loading" message="Fetching the observations." />
              ) : hypotheses.length === 0 ? (
                <ObservationsEmpty view={questions} />
              ) : (
                <EmptyState
                  title="Nothing in this list"
                  message={place.observationFilter === 'open'
                    ? 'Every observation has been confirmed or dismissed.'
                    : 'No observation has been settled yet.'}
                  action={
                    <button type="button" className="btn-secondary py-1.5 text-xs" onClick={() => go({ observationFilter: 'all' })}>
                      Show every observation
                    </button>
                  }
                />
              )}
              {/* Under whatever is open, as they were under the whole list
                  before: the legend wherever there are badges to read, and
                  the notice wherever there is anything to say it about. */}
              {hypotheses.length > 0 ? <BadgeLegend /> : null}
              {questions ? (
                <Notice>
                  An observation is a reason to look, not a finding. Most turn out to be nothing - that is
                  the normal result of asking. Only an auditor can confirm or dismiss one.
                </Notice>
              ) : null}
            </div>
          ) : null}

          {place.tab === 'asks' ? (
            <div className="space-y-3">
              {evidence ? <PlanSummary caseId={caseId} view={evidence} onRefresh={onRefresh} /> : null}
              {ask ? (
                <>
                  <Stepper
                    noun="Document"
                    at={askList.indexOf(ask)}
                    total={askList.length}
                    where={PLAN_GROUPS.find((group) => group.holds(ask))?.label.toLowerCase() ?? ''}
                    onStep={(by) => go({ ask: step(askList, ask, by, (r) => r.id) })}
                  />
                  <RecommendationItem
                    key={ask.id}
                    caseId={caseId}
                    recommendation={ask}
                    onRefresh={(what) => record(
                      'asks',
                      ask.id,
                      askList.map((r) => r.id),
                      said(ask.kindLabel, what),
                    )}
                  />
                </>
              ) : !evidence ? (
                <StateNotice tone="loading" title="Loading" message="Fetching the evidence plan." />
              ) : (
                <EmptyState
                  title="Nothing proposed to ask for"
                  message="Nothing on this round has been proposed. What you ask on an issue or an observation waits with the review, and the bar above counts it."
                />
              )}
            </div>
          ) : null}
        </div>
      </div>
    </div>
  )
}

/** Which of the list, where it is in it, and the way to the next. */
function Stepper({
  noun, at, total, where, onStep,
}: {
  noun: string
  at: number
  total: number
  where: string
  onStep: (by: number) => void
}) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-2">
      <p className="text-xs text-ink-muted">
        <span className="font-semibold text-ink">{noun} {Math.max(at, 0) + 1} of {total}</span>
        {where ? ` · ${where}` : ''}
      </p>
      <div className="flex gap-1.5">
        <button type="button" className="btn-secondary py-1 text-xs" disabled={total < 2} onClick={() => onStep(-1)}>
          Previous
        </button>
        <button type="button" className="btn-secondary py-1 text-xs" disabled={total < 2} onClick={() => onStep(1)}>
          Next
        </button>
      </div>
    </div>
  )
}

/**
 * One issue in the list: enough to choose it, and no more.
 *
 * Everything the card used to carry is in the panel it opens - the statement,
 * the change since the last round, the figures, what found it, the suggestion
 * and the asks raised from it - and the row keeps what tells two issues apart
 * at a glance: what it is, how serious, where it stands and what is at stake.
 */
function IssueRow({
  flag, reassessment, selected, onPick,
}: {
  flag: FlagRow
  reassessment?: Reassessment
  selected: boolean
  onPick: () => void
}) {
  const state = stateOf(reassessment)
  return (
    <li>
      <button type="button" onClick={onPick} aria-current={selected ? 'true' : undefined} className={rowClass(selected)}>
        <span
          aria-hidden="true"
          className={`mt-1.5 h-2 w-2 shrink-0 rounded-full ${SEVERITY_DOT[flag.severity] ?? 'bg-slate-400'}`}
        />
        <span className="min-w-0 flex-1">
          <span className="block text-[13px] leading-snug font-medium text-ink">{flag.title}</span>
          <span className="mt-1.5 flex flex-wrap items-center gap-x-2 gap-y-1">
            <Chip label={state.label} tone={state.tone} title={state.title} />
            <span className="text-[11px] text-ink-muted">
              {humanise(flag.severity)} · {count(flag.recordsAffected)} record(s)
            </span>
          </span>
        </span>
        <IssueFigure flag={flag} />
      </button>
    </li>
  )
}

/** The figure a row is sorted by, in the colour the panel writes it in. */
function IssueFigure({ flag }: { flag: FlagRow }) {
  if (flag.vatImpact) {
    return (
      <span className="shrink-0 text-right">
        <span className="block font-mono text-xs font-semibold tabular-nums text-rose-700">{sar(flag.vatImpact)}</span>
        <span className="block text-[10px] text-ink-faint">VAT</span>
      </span>
    )
  }
  if (flag.conditionalVat) {
    // Not tax owed, so not in the colour tax owed is written in, and the
    // condition goes with it.
    return (
      <span className="shrink-0 text-right" title={`If ${flag.conditionalCondition}`}>
        <span className="block font-mono text-xs tabular-nums text-gold-ink">{sar(flag.conditionalVat)}</span>
        <span className="block text-[10px] text-ink-faint">VAT if confirmed</span>
      </span>
    )
  }
  if (flag.amountAffected) {
    return (
      <span className="shrink-0 text-right">
        <span className="block font-mono text-xs tabular-nums text-ink-soft">{sar(flag.amountAffected)}</span>
        <span className="block text-[10px] text-ink-faint">affected</span>
      </span>
    )
  }
  return null
}

function ObservationRow({
  hypothesis, selected, onPick,
}: {
  hypothesis: Hypothesis
  selected: boolean
  onPick: () => void
}) {
  return (
    <li>
      <button type="button" onClick={onPick} aria-current={selected ? 'true' : undefined} className={rowClass(selected)}>
        <span className="min-w-0 flex-1">
          <QuestionChips hypothesis={hypothesis} compact />
          <span className="mt-1.5 line-clamp-3 text-[13px] leading-snug text-ink">
            {hypothesis.statement || hypothesis.signalStatement}
          </span>
        </span>
        {hypothesis.amountAtStake ? (
          <span className="shrink-0 font-mono text-xs tabular-nums text-ink-soft">{sar(hypothesis.amountAtStake)}</span>
        ) : null}
      </button>
    </li>
  )
}

/** The investigator's reading of the case, first among the observations it frames. */
function CaseRow({
  report, selected, onPick,
}: {
  report: InvestigatorReport
  selected: boolean
  onPick: () => void
}) {
  return (
    <div className="border-b border-sand-rule">
      <button
        type="button"
        onClick={onPick}
        aria-current={selected ? 'true' : undefined}
        className={`w-full px-4 py-3 text-left transition ${selected ? 'bg-teal-soft' : 'bg-violet-50/40 hover:bg-sand-paper'}`}
      >
        <span className="block text-[10.5px] font-semibold tracking-wide text-violet-800 uppercase">
          The case as a whole · round {report.roundNumber}
        </span>
        <span className="mt-1 line-clamp-2 text-[12.5px] leading-snug text-ink-soft">
          {report.declined
            ? `The investigator did not report: ${report.declined}`
            : report.summary || `${count(report.looks)} measurement(s) asked for, ${count(report.hypotheses)} question(s) opened.`}
        </span>
      </button>
    </div>
  )
}

function AskRow({
  recommendation, selected, onPick,
}: {
  recommendation: Recommendation
  selected: boolean
  onPick: () => void
}) {
  const issues = recommendation.issues
  return (
    <li>
      <button type="button" onClick={onPick} aria-current={selected ? 'true' : undefined} className={rowClass(selected)}>
        <span className="min-w-0 flex-1">
          <span className="block text-[13px] font-medium text-ink">{recommendation.kindLabel}</span>
          <span className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1">
            <Chip label={humanise(recommendation.priority)} tone={PRIORITY_STYLES[recommendation.priority]} />
            <span className="line-clamp-2 text-[11px] text-ink-muted">
              {issues.length > 1
                ? `Serves ${issues.length} issues`
                : issues[0]?.flagTitle || recommendation.flagTitle}
            </span>
          </span>
        </span>
        <span className="shrink-0 text-right font-mono text-[11px] text-ink-muted">
          {count(recommendation.sampleCount)} of {count(recommendation.populationCount)}
        </span>
      </button>
    </li>
  )
}


/**
 * How far the review has got, and the button that finishes it.
 *
 * The counts are the point rather than decoration. Asks made on individual
 * issues are held until this button is pressed, so what an auditor needs to see
 * while working down the list is how many are accumulating and how many issues
 * are still untouched - and the button refuses while any of them are, because a
 * letter drafted from a partial review carries whatever asks happen to exist
 * and reads to the taxpayer exactly like one written after a full pass.
 */
export function ReviewProgress({
  caseId, reload, onCompleted, onGoToCorrespondence, onGoToFindings, onGoToSettle,
}: {
  caseId: string
  reload: number
  onCompleted: () => void
  onGoToCorrespondence?: () => void
  onGoToFindings?: () => void
  /** The way to the screen one outstanding queue is settled on, by its place. */
  onGoToSettle?: (where: string) => void
}) {
  const [status, setStatus] = useState<ReviewStatus | null>(null)
  const [done, setDone] = useState<ReviewCompleted | null>(null)
  /** Closing the modal hides it; it does not un-finish the review. */
  const [dismissed, setDismissed] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  /** Open while the auditor is being asked about what they have not decided. */
  const [asking, setAsking] = useState(false)

  useEffect(() => {
    let live = true
    void investigationApi.reviewStatus(caseId)
      .then((found) => { if (live) setStatus(found) })
      .catch(() => { /* the section works without it; the banner simply hides */ })
    return () => { live = false }
  }, [caseId, reload])

  const pending = status ? status.pendingDocuments + status.pendingQuestions : 0

  /**
   * Everything still waiting on the auditor, wherever it is waiting.
   *
   * The bar stands on four screens now, and the letter it drafts is the case's
   * one letter - so what it warns about cannot be only what is on the screen
   * the auditor happens to be standing on. An auditor finishing from Readings
   * with four comparisons undecided, or from Validation with sixty accounts
   * unclassified, is making a decision they are entitled to make and should not
   * make without being told what it costs.
   *
   * Undecided issues first, because they are the ones that produce a letter
   * reading like a finished review. None of it blocks: these are settled by
   * the auditor rather than owed by them, and a letter that waited for every
   * queue would never be sent on a case with a long chart.
   */
  const held: { key: string; label: string; detail: string; where: string }[] = status
    ? [
        ...status.undecided.map((item) => ({
          key: item.flagId,
          label: item.flagCode,
          detail: item.title,
          where: '',
        })),
        ...(status.outstanding ?? []).map((item) => ({
          key: `${item.kind}:${item.label}`,
          label: `${item.waiting} waiting`,
          detail: item.label,
          where: item.settleAt,
        })),
      ]
    : []

  /**
   * Shown while there is a review to finish, or asks waiting to leave on one.
   *
   * It used to be the first alone, and `total` is the round's flags - so on a
   * case whose round raised nothing, or where the auditor's asks all came off
   * the Readings cards, this bar did not render and the only control that turns
   * held asks into a letter did not exist. The asks were recorded, the screen
   * that recorded them said "nothing is sent until you finish the review", and
   * there was nowhere to finish it. The route behind this never needed a flag:
   * it drafts from the pending request, which is where every ask on every
   * surface goes.
   */
  if (!status || (status.total === 0 && pending === 0)) return null

  async function finish(evenThoughUndecided = false) {
    setBusy(true); setError(null)
    try {
      setDone(await investigationApi.completeReview(caseId, { evenThoughUndecided }))
      setAsking(false)
      onCompleted()
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'The review was not completed.')
    } finally {
      setBusy(false)
    }
  }

  /**
   * Pressed with something still undecided: say what, and ask.
   *
   * The button used to be disabled until the review would pass, which is the
   * worst of both - an auditor mid-review saw a greyed-out control, no
   * statement of what was holding it, and nothing they could press to find
   * out. The refusal was right and the way it was delivered was not. Now it
   * names them and the auditor decides, which is where a judgement about
   * whether they have read enough of the file belongs.
   */
  function press() {
    if (held.length > 0) { setAsking(true); return }
    void finish()
  }

  return (
    <div className="rounded-xl border border-slate-200 bg-slate-50 px-4 py-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="text-xs text-slate-700">
          {/* "0 of 0 decided" over a case whose asks all came off the Readings
              cards reads as a review that did nothing. There is no review on
              such a case - there are asks, waiting for the letter that carries
              them - so the line says that instead. */}
          <span className="font-medium">
            {status.total === 0
              ? `${count(pending)} ask(s) waiting to go out`
              : `${count(status.decided)} of ${count(status.total)} decided`}
          </span>
          {status.decided > 0 ? (
            <span className="text-slate-500">
              {' - '}{count(status.confirmed)} confirmed, {count(status.notFindings)} not findings,
              {' '}{count(status.awaitingTaxpayer)} waiting on the taxpayer
            </span>
          ) : null}
          {pending > 0 ? (
            <p className="mt-0.5 text-slate-500">
              {count(pending)} ask(s) held - {count(status.pendingDocuments)} document(s) and
              {' '}{count(status.pendingQuestions)} question(s). Nothing is sent until you finish.
            </p>
          ) : null}
        </div>
        {/* Disabled once it has been pressed, for as long as this screen is
            open. Finishing moves the held asks onto a letter, so a second press
            would gather nothing and record a review that asked for nothing -
            which is a real outcome and not one to produce by accident. */}
        <button
          type="button"
          className="btn-primary py-1.5 text-xs"
          disabled={busy || done !== null}
          onClick={press}
        >
          {done ? 'Review complete' : busy ? 'Finishing…' : 'Review is done'}
        </button>
      </div>

      {/* Named, not counted. An auditor told "four are undecided" has to go
          back through every card to find which four. The issues by their code,
          and anything waiting on another screen said as what it is - a queue
          has no code to quote. */}
      {status.undecided.length > 0 ? (
        <p className="mt-2 text-[11px] text-slate-500">
          Still to decide: {status.undecided.map((item) => item.flagCode).join(', ')}
        </p>
      ) : null}
      {(status.outstanding ?? []).length > 0 ? (
        <p className="mt-1 text-[11px] text-slate-500">
          Also waiting elsewhere: {(status.outstanding ?? []).length} queue(s),{' '}
          {(status.outstanding ?? []).reduce((sum, item) => sum + item.waiting, 0)} decision(s).
        </p>
      ) : null}

      {error ? (
        <p className="mt-2 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800">
          {error}
        </p>
      ) : null}

      {/* Everything still waiting, put to the auditor before the letter is
          drafted, and named rather than counted - "four are undecided" sends
          somebody back through every card looking for which four.

          Wherever it is waiting, not only on this screen. The bar stands on
          four of them and the letter it drafts is the case's one letter, so an
          auditor finishing from Readings has to be told about the comparisons
          they have not decided exactly as one finishing from Investigation is
          told about the chart they have not classified. */}
      {asking && held.length > 0 ? (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4 backdrop-blur-sm">
          <div
            role="dialog"
            aria-modal="true"
            aria-labelledby="undecided-title"
            className="w-full max-w-lg rounded-2xl bg-white p-6 shadow-2xl"
          >
            <h2 id="undecided-title" className="text-lg font-semibold text-slate-900">
              {count(held.length)} thing(s) still waiting on you
            </h2>
            <p className="mt-1 text-sm text-slate-600">
              The letter drafts from the asks you have held, whatever is left unsettled. None of
              these would be in it, and settling one may change what you would ask.
            </p>
            <ul className="mt-3 max-h-56 space-y-1.5 overflow-y-auto rounded-lg border border-slate-200 bg-slate-50 p-3">
              {held.map((item) => (
                <li key={item.key} className="flex items-start gap-2 text-xs">
                  <span className="shrink-0 font-mono text-[11px] text-slate-400">{item.label}</span>
                  <span className="min-w-0 flex-1 text-slate-700">{item.detail}</span>
                  {/* The way there, on the row that names it. The same control
                      the round's pre-flight offers, for the same reason: a
                      screen that names a place it cannot take you to is a
                      screen giving directions. */}
                  {item.where && onGoToSettle ? (
                    <button
                      type="button"
                      onClick={() => { setAsking(false); onGoToSettle(item.where) }}
                      className="shrink-0 text-[11px] font-medium text-brand-700 hover:text-brand-900"
                    >
                      Settle it →
                    </button>
                  ) : null}
                </li>
              ))}
            </ul>
            <div className="mt-5 flex justify-end gap-2">
              <button
                type="button"
                className="btn-secondary py-1.5 text-xs"
                disabled={busy}
                onClick={() => setAsking(false)}
              >
                No, go back
              </button>
              <button
                type="button"
                className="btn-primary py-1.5 text-xs"
                disabled={busy}
                onClick={() => void finish(true)}
              >
                {busy ? 'Drafting…' : 'Yes, draft the email'}
              </button>
            </div>
          </div>
        </div>
      ) : null}

      {/* Rendered rather than returned in place of the card: the counts behind
          it are what the auditor was working from, and closing the modal should
          leave them looking at the same screen they finished on. */}
      {done && !dismissed ? (
        <ReviewCompleteModal
          result={done}
          onGoToCorrespondence={() => { setDismissed(true); onGoToCorrespondence?.() }}
          onGoToFindings={() => { setDismissed(true); onGoToFindings?.() }}
          onClose={() => setDismissed(true)}
        />
      ) : null}
    </div>
  )
}


/**
 * An ask that belongs to no issue.
 *
 * The same composer the issue panel uses, hung off the screen header instead.
 * What it produces joins the same pending request and leaves in the same
 * letter - an auditor who noticed something outside every check should not
 * have to write the taxpayer their own separate email.
 */
function CaseAsk({
  caseId, askKind, kindOptions, onCancel, onAsked,
}: {
  caseId: string
  askKind: AskKind
  kindOptions: DocumentKindOption[]
  onCancel: () => void
  onAsked: () => void
}) {
  const [question, setQuestion] = useState('')
  const [documentKind, setDocumentKind] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function send() {
    setError(null)
    if (!question.trim()) { setError('Say what is being asked for.'); return }
    if (askKind === 'DOCUMENT' && !documentKind) { setError('Name the document.'); return }
    setBusy(true)
    try {
      await investigationApi.askOnTheCase(caseId, {
        askKind,
        question: question.trim(),
        documentKind: askKind === 'DOCUMENT' ? documentKind : null,
      })
      onAsked()
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'The ask was not recorded.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="rounded-xl border border-slate-200 bg-slate-50 p-4">
      <p className="text-xs font-medium text-slate-700">
        {askKind === 'DOCUMENT'
          ? 'Ask the taxpayer for a document no check asked for'
          : 'Ask the taxpayer a question no check asked'}
      </p>

      {askKind === 'DOCUMENT' ? (
        <label className="mt-2 block">
          <span className="text-[11px] font-medium text-slate-600">Which document</span>
          <select
            value={documentKind}
            onChange={(event) => setDocumentKind(event.target.value)}
            className="field-input mt-1 text-sm"
          >
            <option value="">Choose a document…</option>
            {kindOptions.map((option) => (
              <option key={option.value} value={option.value}>{option.label}</option>
            ))}
          </select>
        </label>
      ) : null}

      <label className="mt-2 block">
        <span className="text-[11px] font-medium text-slate-600">
          {askKind === 'DOCUMENT' ? 'What is wanted, and for what period' : 'The question'}
        </span>
        <textarea
          value={question}
          onChange={(event) => setQuestion(event.target.value)}
          rows={2}
          placeholder={askKind === 'DOCUMENT'
            ? 'The bank statements for July to September 2025.'
            : 'What were the six credit notes issued in March for?'}
          className="field-input mt-1 text-sm"
        />
      </label>

      {error ? (
        <p className="mt-2 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800">
          {error}
        </p>
      ) : null}

      <div className="mt-2.5 flex gap-2">
        <button type="button" className="btn-primary py-1.5 text-xs" disabled={busy} onClick={() => void send()}>
          {busy ? 'Adding…' : 'Add to the request'}
        </button>
        <button type="button" className="btn-secondary py-1.5 text-xs" disabled={busy} onClick={onCancel}>
          Cancel
        </button>
      </div>
      <p className="mt-2 text-[11px] text-slate-500">
        Nothing is sent now. This waits with the other asks until you finish the review.
      </p>
    </div>
  )
}
