import { useCallback, useEffect, useState } from 'react'
import { investigationApi } from '../../investigation/api'
import type {
  EvidenceView, FlagsView, InvestigationSummary, InvestigatorView, OutcomeView,
  ReconciliationView, RegulatoryView, TimelineEntry, ValidationView,
} from '../../investigation/types'
import { GATED_TABS, INVESTIGATION_TABS, type InvestigationTabKey } from '../../navigation'

/** Tabs that do not need a pinned round to have something to say. */
const RUNS_WITHOUT_A_ROUND: ReadonlySet<string> = new Set(['history', 'validation', 'reconciliation'])
import { StateNotice } from '../StateNotice'
import { DataDocumentsTab } from './DataDocumentsTab'
import { JourneyStrip } from './JourneyStrip'
import { OutcomeTab } from './OutcomeTab'
import { ReportTab } from './ReportTab'
import { EvidenceTab } from './EvidenceTab'
import { CaseChat, CaseChatButton } from './CaseChat'
import { FlagsTab } from './FlagsTab'
import { InvestigationTab } from './InvestigationTab'
import { HistoryTab } from './HistoryTab'
import { ReconciliationTab } from './ReconciliationTab'
import { RegulatoryTab } from './RegulatoryTab'
import { ValidationTab } from './ValidationTab'

interface Props {
  caseId: string
  tab: InvestigationTabKey
  onSelectTab: (tab: InvestigationTabKey) => void
}

export function InvestigationWorkspace({ caseId, tab, onSelectTab }: Props) {
  const [summary, setSummary] = useState<InvestigationSummary | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [reload, setReload] = useState(0)
  const [isRunning, setIsRunning] = useState(false)
  const [chatOpen, setChatOpen] = useState(false)
  /** null while unknown; the report tab stays gated until the outcome says so. */
  const [finalized, setFinalized] = useState<boolean | null>(null)
  const [outcome, setOutcome] = useState<OutcomeView | null>(null)
  /** null means "latest"; a number pins every tab to that round. */
  const [pinnedRound, setPinnedRound] = useState<number | null>(null)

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

  const refresh = useCallback(() => setReload((value) => value + 1), [])

  // The Audit Report tab opens only once an outcome has been finalized, so the
  // workspace tracks that alongside the summary rather than inside the tab.
  useEffect(() => {
    let cancelled = false
    investigationApi
      .outcome(caseId)
      .then((view) => {
        if (cancelled) return
        setOutcome(view)
        setFinalized(view.status === 'FINALIZED')
      })
      .catch(() => { if (!cancelled) setFinalized(false) })
    return () => { cancelled = true }
  }, [caseId, reload])

  const runRound = useCallback(
    async (trigger: 'INITIAL' | 'ENHANCED') => {
      setIsRunning(true)
      setError(null)
      try {
        await investigationApi.runRound(caseId, trigger)
        setPinnedRound(null)
        refresh()
      } catch (cause) {
        setError(cause instanceof Error ? cause.message : 'The investigation round failed.')
      } finally {
        setIsRunning(false)
      }
    },
    [caseId, refresh],
  )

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

  return (
    <div className="space-y-4">
      <JourneyStrip summary={summary} outcome={outcome} cycles={summary.rounds.length} />

      <div className="flex flex-wrap items-center justify-between gap-3">
        <nav className="-mb-px flex flex-wrap gap-1 border-b border-slate-200" aria-label="Investigation sections">
          {INVESTIGATION_TABS.map((entry) => {
            const gated = GATED_TABS.has(entry.key) && finalized === false
            return (
              <button
                key={entry.key}
                type="button"
                onClick={() => onSelectTab(entry.key)}
                aria-current={tab === entry.key ? 'page' : undefined}
                title={gated ? 'Available once the investigation is finalized' : undefined}
                className={`border-b-2 px-3 py-2 text-sm font-medium transition ${
                  tab === entry.key
                    ? 'border-brand-600 text-brand-700'
                    : gated
                      ? 'border-transparent text-slate-400 hover:border-slate-200 hover:text-slate-500'
                      : 'border-transparent text-slate-500 hover:border-slate-300 hover:text-slate-700'
                }`}
              >
                {entry.label}
                {gated ? <span aria-hidden="true" className="ml-1 text-[10px]">·</span> : null}
              </button>
            )
          })}
        </nav>

        <div className="flex items-center gap-3">
          <CaseChatButton open={chatOpen} onToggle={() => setChatOpen((current) => !current)} />
          {summary.rounds.length > 0 ? (
            <label className="flex items-center gap-2 text-xs text-slate-600">
              Viewing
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
          Viewing Round {pinnedRound} as it stood. This is a read-only snapshot of what the system knew at
          that point.
        </p>
      ) : null}

      {error ? <StateNotice tone="error" title="Something went wrong" message={error} /> : null}

      {tab === 'data' ? (
        <DataDocumentsTab caseId={caseId} summary={summary} isRunning={isRunning}
                          onRefresh={refresh} onRunRound={runRound} />
      ) : (
        <RoundTab key={`${tab}:${viewingRound ?? 'none'}:${reload}`}
                  caseId={caseId} tab={tab} round={viewingRound ?? null}
                  hasRounds={summary.rounds.length > 0} onRefresh={refresh}
                  reportUnlocked={finalized === true}
                  onGoToEvidence={() => onSelectTab('evidence')}
                  onGoToReport={() => onSelectTab('report')}
                  onGoToOutcome={() => onSelectTab('outcome')}
                  onOpenRound={(value) => setPinnedRound(value)} />
      )}

      <CaseChat
        caseId={caseId}
        round={viewingRound ?? null}
        open={chatOpen}
        onClose={() => setChatOpen(false)}
      />
    </div>
  )
}

/** Loads whichever view the active tab needs, for the round in view. */
function RoundTab({
  caseId, tab, round, hasRounds, onRefresh, reportUnlocked,
  onGoToEvidence, onGoToReport, onGoToOutcome, onOpenRound,
}: {
  caseId: string
  tab: Exclude<InvestigationTabKey, 'data'>
  round: number | null
  hasRounds: boolean
  onRefresh: () => void
  reportUnlocked: boolean
  onGoToEvidence: () => void
  onGoToReport: () => void
  onGoToOutcome: () => void
  onOpenRound: (round: number) => void
}) {
  const [data, setData] = useState<unknown>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let cancelled = false
    const load = {
      validation: () => investigationApi.validation(caseId, round),
      reconciliation: () => investigationApi.reconciliation(caseId, round),
      flags: () => investigationApi.flags(caseId, round),
      investigation: () => investigationApi.investigation(caseId, round),
      evidence: () => investigationApi.evidence(caseId, round),
      regulatory: () => investigationApi.regulatory(caseId, round),
      outcome: () => investigationApi.outcome(caseId),
      report: () => investigationApi.report(caseId),
      history: () => investigationApi.timeline(caseId),
    }[tab]

    load()
      .then((value) => { if (!cancelled) setData(value) })
      .catch((cause: unknown) => {
        if (!cancelled) setError(cause instanceof Error ? cause.message : 'Could not load this view.')
      })
    return () => { cancelled = true }
  }, [caseId, tab, round])

  if (tab === 'report') {
    return <ReportTab caseId={caseId} finalized={reportUnlocked} onGoToOutcome={onGoToOutcome} />
  }
  // Validation and Reconciliation run the rulebook live against whatever
  // documents are attached, so they have something to show before any round has
  // been run - and what they show is the current answer rather than a pinned
  // one. Gating them behind a round hid the exception log entirely on a case
  // where files had been uploaded and nothing else done yet.
  if (!hasRounds && !RUNS_WITHOUT_A_ROUND.has(tab)) {
    return (
      <StateNotice
        tone="empty"
        title="No analysis yet"
        message="Run the initial investigation from Data & Documents to populate this tab."
      />
    )
  }
  if (error) return <StateNotice tone="error" title="Could not load" message={error} />
  if (!data) return <StateNotice tone="loading" title="Loading" message="Fetching this view." />

  switch (tab) {
    case 'validation':
      return <ValidationTab caseId={caseId} round={round} view={data as ValidationView} />
    case 'reconciliation':
      return <ReconciliationTab caseId={caseId} round={round} view={data as ReconciliationView} />
    case 'flags':
      return <FlagsTab caseId={caseId} round={round} view={data as FlagsView} onGoToEvidence={onGoToEvidence} />
    case 'investigation':
      return (
        <InvestigationTab
          caseId={caseId}
          round={round}
          view={data as InvestigatorView}
          onRefresh={onRefresh}
        />
      )
    case 'evidence':
      return <EvidenceTab caseId={caseId} view={data as EvidenceView} onRefresh={onRefresh} />
    case 'regulatory':
      return <RegulatoryTab view={data as RegulatoryView} />
    case 'outcome':
      return (
        <OutcomeTab caseId={caseId} view={data as OutcomeView} onRefresh={onRefresh}
                    onGoToReport={onGoToReport} />
      )
    case 'history':
      return <HistoryTab entries={(data as { entries: TimelineEntry[] }).entries} onOpenRound={onOpenRound} />
  }
}
