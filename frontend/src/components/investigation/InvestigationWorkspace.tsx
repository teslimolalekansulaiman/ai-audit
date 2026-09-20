import { useCallback, useEffect, useState } from 'react'
import { investigationApi } from '../../investigation/api'
import type {
  EvidenceView, InvestigationSummary, OutcomeView, TimelineEntry,
} from '../../investigation/types'
import {
  DEFAULT_ANALYSIS_SECTION, DEFAULT_DOCUMENT_SECTION, DEFAULT_FINDINGS_SECTION,
  DOCUMENT_SECTIONS, FINDINGS_SECTIONS, INVESTIGATION_TABS,
  type AnalysisSectionKey, type DocumentSectionKey, type FindingsSectionKey,
  type InvestigationTabKey,
} from '../../navigation'
import { StateNotice } from '../StateNotice'
import { AnalysisTab } from './AnalysisTab'
import { CompletenessTab } from './CompletenessTab'
import { RecordTaxpayerReply } from './CompletenessReplies'
import { RoundProgressModal } from './RoundProgressModal'
import { DataDocumentsTab } from './DataDocumentsTab'
import { FindingsTab } from './FindingsTab'
import { HistoryTab } from './HistoryTab'
import { JourneyStrip } from './JourneyStrip'
import { ReportTab } from './ReportTab'
import { RequestTracking } from './RequestTracking'
import { TaxpayerCorrespondenceTab } from './TaxpayerCorrespondenceTab'

interface Props {
  caseId: string
  /**
   * The period under audit. Passed down so a finding the auditor writes opens
   * on the case's own dates rather than blank - retyping them is how a typo
   * reaches an assessment.
   */
  auditPeriod: { from: string; to: string }
  tab: InvestigationTabKey
  onSelectTab: (tab: InvestigationTabKey) => void
}

/**
 * One case, in three tabs.
 *
 * Documents is what there is to work with, Analysis is the work, and Findings
 * is the conclusion. Everything the system used to expose as its own tab -
 * validation, reconciliation, flags, the investigator, evidence, regulation,
 * the outcome - sits inside one of those three now, because the auditor is
 * working a case rather than touring an architecture.
 *
 * Documents holds two sections, the way Analysis holds four: what was asked of
 * the taxpayer, and what came back. The ask used to live nowhere - a case could
 * say what the platform proposed to write and what arrived, and nothing about
 * the email that actually went out or the blank schedule enclosed with it.
 *
 * The round belongs to the workspace rather than to a tab: an auditor looking
 * at round 2 is looking at round 2 everywhere, and having each screen carry
 * its own selector made that a thing to remember.
 */
export function InvestigationWorkspace({ caseId, auditPeriod, tab, onSelectTab }: Props) {
  const [summary, setSummary] = useState<InvestigationSummary | null>(null)
  const [outcome, setOutcome] = useState<OutcomeView | null>(null)
  const [evidence, setEvidence] = useState<EvidenceView | null>(null)
  const [timeline, setTimeline] = useState<TimelineEntry[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [reload, setReload] = useState(0)
  const [isRunning, setIsRunning] = useState(false)
  /** The round the progress modal is reporting on, and how it ended. */
  const [runningTrigger, setRunningTrigger] = useState<'INITIAL' | 'ENHANCED' | null>(null)
  const [runError, setRunError] = useState<string | null>(null)
  const [historyOpen, setHistoryOpen] = useState(false)
  const [section, setSection] = useState<AnalysisSectionKey>(DEFAULT_ANALYSIS_SECTION)
  /** Documents holds two: what we asked for, and what came back. */
  const [documentSection, setDocumentSection] =
    useState<DocumentSectionKey>(DEFAULT_DOCUMENT_SECTION)
  const [findingsSection, setFindingsSection] =
    useState<FindingsSectionKey>(DEFAULT_FINDINGS_SECTION)
  /** null means "latest"; a number pins every tab to that round. */
  const [pinnedRound, setPinnedRound] = useState<number | null>(null)

  /**
   * Where an auditor goes to say what the trial balance accounts are for.
   *
   * The reconciliation screen is where they find out it matters - seven
   * comparisons held on one unclassified chart - and the panel that settles it
   * is two tabs away. A sentence saying "classify the accounts" that leaves
   * them to find the panel is a sentence that gets ignored.
   */
  const goToAccountRoles = useCallback(() => {
    onSelectTab('documents')
    setDocumentSection('received')
  }, [onSelectTab])

  /**
   * The way to the finding composer, from the screen the issues are worked on.
   *
   * There is one composer and it lives on the Findings tab. An auditor who has
   * just read a screen of issues and wants to record something none of them
   * cover should not have to go and find it, and a second composer beside the
   * issues would be a second way to write the same record.
   */
  const goToRaiseFinding = useCallback(() => {
    onSelectTab('findings')
  }, [onSelectTab])

  /**
   * Where a finished review goes when it has nothing to ask the taxpayer.
   *
   * Sets the section as well as the tab, unlike the callback above: the default
   * applies at mount, so an auditor who was last on the report would otherwise
   * be sent to the report rather than to the issues they just decided.
   */
  const goToFindings = useCallback(() => {
    onSelectTab('findings')
    setFindingsSection('findings')
  }, [onSelectTab])

  const refresh = useCallback(() => setReload((value) => value + 1), [])

  /**
   * The way to the one box every letter is written in.
   *
   * Every screen that can produce a letter - the completeness check, the
   * evidence panel, the report - drafts it and then sends the auditor here.
   * They do not get told where to find it, because "edit and send it under
   * Correspondence to taxpayer" is an instruction, and an instruction is what
   * a screen says when it cannot do the thing itself.
   */
  const goToCorrespondence = useCallback(() => {
    onSelectTab('documents')
    setDocumentSection('correspondence')
    setReload((value) => value + 1)
  }, [onSelectTab])

  useEffect(() => {
    let cancelled = false
    investigationApi
      .summary(caseId)
      .then((value) => { if (!cancelled) { setSummary(value); setError(null) } })
      .catch((cause: unknown) => {
        if (!cancelled) setError(cause instanceof Error ? cause.message : 'Could not load the investigation.')
      })
    return () => { cancelled = true }
  }, [caseId, reload])

  useEffect(() => {
    let cancelled = false
    investigationApi.outcome(caseId).then((view) => { if (!cancelled) setOutcome(view) }).catch(() => {})
    return () => { cancelled = true }
  }, [caseId, reload])

  // Evidence follows the pinned round rather than always being the latest.
  // Fetching the newest set regardless meant an auditor reading round 1 saw
  // round 2's requests beside round 1's figures, with nothing saying so.
  useEffect(() => {
    let cancelled = false
    investigationApi.evidence(caseId, pinnedRound)
      .then((view) => { if (!cancelled) setEvidence(view) })
      .catch(() => { if (!cancelled) setEvidence(null) })
    return () => { cancelled = true }
  }, [caseId, pinnedRound, reload])

  const runRound = useCallback(
    async (trigger: 'INITIAL' | 'ENHANCED') => {
      setIsRunning(true)
      setError(null)
      setRunError(null)
      setRunningTrigger(trigger)
      try {
        await investigationApi.runRound(caseId, trigger)
        setPinnedRound(null)
        setRunningTrigger(null)
        refresh()
      } catch (cause) {
        const message = cause instanceof Error ? cause.message : 'The investigation round failed.'
        // Reported in the modal the auditor is already watching, rather than
        // behind it: they are looking at the progress, not the page.
        setRunError(message)
        setError(message)
      } finally {
        setIsRunning(false)
      }
    },
    [caseId, refresh],
  )

  const clearAnalysis = useCallback(async () => {
    setIsRunning(true)
    setError(null)
    try {
      await investigationApi.clearAnalysis(caseId)
      setPinnedRound(null)
      refresh()
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'The analysis could not be cleared.')
    } finally {
      setIsRunning(false)
    }
  }, [caseId, refresh])

  const openHistory = useCallback(() => {
    setHistoryOpen(true)
    if (timeline === null) {
      investigationApi.timeline(caseId)
        .then((view) => setTimeline(view.entries))
        .catch(() => setTimeline([]))
    }
  }, [caseId, timeline])

  if (error && !summary) {
    return <StateNotice tone="error" title="Investigation unavailable" message={error}
                        action={{ label: 'Retry', onClick: refresh }} />
  }
  if (!summary) {
    return <StateNotice tone="loading" title="Loading investigation" message="Fetching the case's data." />
  }

  const latest = summary.latestRound
  const viewingRound = pinnedRound ?? latest
  const isPinned = pinnedRound !== null && pinnedRound !== latest
  const hasRounds = summary.rounds.length > 0
  // Requests only exist once one has been raised, which is what makes round 2
  // round 2. In round 1 the whole tracking surface is absent rather than empty.
  const hasRequests = (evidence?.requests.length ?? 0) > 0

  /** Every decision waiting on the auditor under Documents, as one number. */
  const decisionsWaiting =
    (summary.pendingDecisions?.purchaseDescriptions ?? 0) +
    (summary.pendingDecisions?.bankDeposits ?? 0)

  return (
    <div className="space-y-4">
      <JourneyStrip summary={summary} outcome={outcome} cycles={summary.rounds.length} />

      <div className="flex flex-wrap items-center justify-between gap-3">
        <nav className="-mb-px flex flex-wrap gap-1 border-b border-slate-200" aria-label="Investigation">
          {INVESTIGATION_TABS.map((entry) => {
            // The decisions behind Documents, counted on the tab that holds
            // them. An auditor working the Investigation tab has no other way
            // to learn that a queue exists two levels down, and the checks
            // that queue blocks report NOT_RUN in the meantime - which reads
            // as the file being thin rather than as work nobody was given.
            const waiting = entry.key === 'documents' ? decisionsWaiting : 0
            return (
              <button
                key={entry.key}
                type="button"
                onClick={() => onSelectTab(entry.key)}
                aria-current={tab === entry.key ? 'page' : undefined}
                aria-label={waiting > 0 ? `${entry.label}, ${waiting} awaiting you` : undefined}
                className={`inline-flex items-center gap-1.5 border-b-2 px-4 py-2 text-sm font-medium transition ${
                  tab === entry.key
                    ? 'border-brand-600 text-brand-700'
                    : 'border-transparent text-slate-500 hover:border-slate-300 hover:text-slate-700'
                }`}
              >
                {entry.label}
                {waiting > 0 ? (
                  <span className="rounded-full bg-amber-100 px-1.5 py-px text-[10px] font-semibold tabular-nums text-amber-800">
                    {waiting}
                  </span>
                ) : null}
              </button>
            )
          })}
        </nav>

        <div className="flex items-center gap-3">
          <button
            type="button"
            onClick={openHistory}
            className="text-xs text-slate-500 transition hover:text-slate-800"
          >
            History
          </button>
          {hasRounds ? (
            <label className="flex items-center gap-2 text-xs text-slate-600">
              Round
              <select
                value={pinnedRound ?? ''}
                onChange={(event) => setPinnedRound(event.target.value ? Number(event.target.value) : null)}
                className="field-input w-auto py-1 text-xs"
                aria-label="Investigation round"
              >
                <option value="">Latest (Round {latest})</option>
                {summary.rounds.map((round) => (
                  <option key={round.id} value={round.roundNumber}>Round {round.roundNumber}</option>
                ))}
              </select>
            </label>
          ) : null}
        </div>
      </div>

      {isPinned ? (
        <p className="rounded-lg border border-amber-200 bg-amber-50 px-4 py-2 text-xs text-amber-900">
          Viewing Round {pinnedRound} as it stood — a read-only snapshot of what was known then.
        </p>
      ) : null}

      {error ? <StateNotice tone="error" title="Something went wrong" message={error} /> : null}

      {/* Shown for the whole round, not per tab: it reports work that carries
          on wherever the auditor navigates to. */}
      {runningTrigger || runError ? (
        <RoundProgressModal
          caseId={caseId}
          trigger={runningTrigger ?? 'INITIAL'}
          error={runError}
          onClose={() => {
            setRunningTrigger(null)
            setRunError(null)
          }}
        />
      ) : null}

      {/* Once anything has been asked of the taxpayer, what came back leads the
          tab. In round 1 there is no request and the attached pack is the whole
          story; from round 2 the auditor's first question is what arrived, and
          putting that under the pack made them scroll past what they already
          know to reach what changed. */}
      {tab === 'documents' ? (
        <div className="space-y-5">
          <SectionChips
            label="Document sections"
            sections={DOCUMENT_SECTIONS}
            active={documentSection}
            onSelect={setDocumentSection}
            waiting={{ received: decisionsWaiting }}
          />

          {documentSection === 'correspondence' ? (
            <div className="space-y-5">
              <TaxpayerCorrespondenceTab caseId={caseId} reloadToken={reload} />
              {/* The evidence request and the letter composed from it live
                  here, beside the other letters going out, rather than on
                  Received documents - which is about what came back. */}
              {hasRequests && evidence ? (
                <section>
                  <h2 className="text-sm font-semibold text-slate-900">
                    Evidence requests · round {evidence.roundNumber}
                  </h2>
                  <p className="mt-0.5 mb-3 text-xs text-slate-500">
                    What was asked of the taxpayer, and the letter composed from it.
                  </p>
                  <RequestTracking caseId={caseId} view={evidence} onRefresh={refresh}
                                   onDrafted={goToCorrespondence} />
                </section>
              ) : null}
            </div>
          ) : documentSection === 'completeness' ? (
            <CompletenessTab
              caseId={caseId}
              kindOptions={summary.kindOptions}
              onDrafted={goToCorrespondence}
              key={`completeness:${reload}`}
            />
          ) : (
            /* What arrived, in the order it arrives in: the files, then the
               email that came with them. Nothing else on this tab - the
               request and its letter are on Correspondence, where letters
               going out belong. */
            <div className="space-y-5">
              <DataDocumentsTab caseId={caseId} summary={summary} isRunning={isRunning}
                                onRefresh={refresh} onRunRound={runRound}
                                onClearAnalysis={clearAnalysis} />
              <RecordTaxpayerReply caseId={caseId} onRecorded={refresh} />
            </div>
          )}
        </div>
      ) : null}

      {tab === 'analysis' ? (
        <AnalysisTab
          key={`analysis:${viewingRound ?? 'none'}:${reload}`}
          caseId={caseId}
          round={viewingRound ?? null}
          section={section}
          onSelectSection={setSection}
          hasRounds={hasRounds}
          kindOptions={summary.kindOptions}
          onRaiseFinding={goToRaiseFinding}
          onGoToCorrespondence={goToCorrespondence}
          onGoToFindings={goToFindings}
          onRefresh={refresh}
          onClassifyAccounts={goToAccountRoles}
        />
      ) : null}

      {tab === 'findings' ? (
        <div className="space-y-5">
          <SectionChips
            label="Findings sections"
            sections={FINDINGS_SECTIONS}
            active={findingsSection}
            onSelect={setFindingsSection}
          />

          {findingsSection === 'report' ? (
            <ReportTab
              caseId={caseId}
              finalized={outcome ? outcome.status === 'FINALIZED' : null}
              onGoToOutcome={() => setFindingsSection('findings')}
              onDrafted={goToCorrespondence}
            />
          ) : outcome ? (
            <FindingsTab
              caseId={caseId}
              auditPeriod={auditPeriod}
              view={outcome}
              onRefresh={refresh}
              onGoToReport={() => setFindingsSection('report')}
            />
          ) : (
            <StateNotice tone="loading" title="Loading" message="Fetching the outcome." />
          )}
        </div>
      ) : null}

      {/* History is reachable from every tab and is a destination on none of
          them: it answers "when did that happen", which is a question asked
          while looking at something else. */}
      {historyOpen ? (
        <div className="fixed inset-0 z-40 flex justify-end bg-slate-900/20"
             onClick={() => setHistoryOpen(false)}>
          <div className="h-full w-full max-w-xl overflow-y-auto bg-white p-6 shadow-xl"
               onClick={(event) => event.stopPropagation()}>
            <div className="mb-4 flex items-center justify-between">
              <h2 className="text-sm font-semibold text-slate-900">Investigation history</h2>
              <button type="button" onClick={() => setHistoryOpen(false)}
                      className="text-xs text-slate-500 hover:text-slate-800">Close</button>
            </div>
            {timeline === null ? (
              <StateNotice tone="loading" title="Loading" message="Fetching the timeline." />
            ) : (
              <HistoryTab entries={timeline} onOpenRound={(value) => {
                setPinnedRound(value)
                setHistoryOpen(false)
              }} />
            )}
          </div>
        </div>
      ) : null}
    </div>
  )
}

/**
 * The second level inside a tab, as chips.
 *
 * Chips rather than another underlined row: the tab bar above is already
 * underlined, and a third control shaped like it reads as the same one moved
 * rather than as a level below it. Shared by Documents and by Findings so the
 * two second levels are visibly the same kind of thing.
 */
function SectionChips<K extends string>({
  label, sections, active, onSelect, waiting,
}: {
  label: string
  sections: readonly { key: K; label: string }[]
  active: K
  onSelect: (key: K) => void
  /**
   * How many decisions sit behind a section, by key.
   *
   * The whole reason this exists: the panels holding those decisions each drew
   * their own count and drew it nowhere else, so a queue of sixty-seven
   * descriptions was discoverable only by scrolling to the panel holding it.
   * A number here is not decoration — it is the only thing that says a screen
   * is waiting on somebody.
   */
  waiting?: Partial<Record<K, number>>
}) {
  return (
    <nav className="flex flex-wrap items-center gap-1.5" aria-label={label}>
      {sections.map((entry) => {
        const count = waiting?.[entry.key] ?? 0
        const current = active === entry.key
        return (
          <button
            key={entry.key}
            type="button"
            onClick={() => onSelect(entry.key)}
            aria-current={current ? 'page' : undefined}
            aria-label={count > 0 ? `${entry.label}, ${count} awaiting you` : undefined}
            className={`inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-xs font-medium transition ${
              current
                ? 'is-selected'
                : 'bg-white text-slate-600 ring-1 ring-slate-200 hover:text-slate-900 hover:ring-slate-300'
            }`}
          >
            {entry.label}
            {count > 0 ? (
              <span
                className={`rounded-full px-1.5 py-px text-[10px] font-semibold tabular-nums ${
                  current ? 'bg-white/25 text-white' : 'bg-amber-100 text-amber-800'
                }`}
              >
                {count}
              </span>
            ) : null}
          </button>
        )
      })}
    </nav>
  )
}
