import { useCallback, useEffect, useState } from 'react'
import { investigationApi } from '../../investigation/api'
import type {
  AssessmentView, EvidenceView, FlagsView, InvestigationSummary,
  ReconciliationView, RegulatoryView, TimelineEntry, ValidationView,
} from '../../investigation/types'
import { INVESTIGATION_TABS, type InvestigationTabKey } from '../../navigation'
import { StateNotice } from '../StateNotice'
import { AssessmentTab } from './AssessmentTab'
import { DataDocumentsTab } from './DataDocumentsTab'
import { EvidenceTab } from './EvidenceTab'
import { FlagsTab } from './FlagsTab'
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
      <div className="flex flex-wrap items-center justify-between gap-3">
        <nav className="-mb-px flex flex-wrap gap-1 border-b border-slate-200" aria-label="Investigation sections">
          {INVESTIGATION_TABS.map((entry) => (
            <button
              key={entry.key}
              type="button"
              onClick={() => onSelectTab(entry.key)}
              aria-current={tab === entry.key ? 'page' : undefined}
              className={`border-b-2 px-3 py-2 text-sm font-medium transition ${
                tab === entry.key
                  ? 'border-brand-600 text-brand-700'
                  : 'border-transparent text-slate-500 hover:border-slate-300 hover:text-slate-700'
              }`}
            >
              {entry.label}
            </button>
          ))}
        </nav>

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
                  onGoToEvidence={() => onSelectTab('evidence')}
                  onOpenRound={(value) => setPinnedRound(value)} />
      )}
    </div>
  )
}

/** Loads whichever view the active tab needs, for the round in view. */
function RoundTab({
  caseId, tab, round, hasRounds, onRefresh, onGoToEvidence, onOpenRound,
}: {
  caseId: string
  tab: Exclude<InvestigationTabKey, 'data'>
  round: number | null
  hasRounds: boolean
  onRefresh: () => void
  onGoToEvidence: () => void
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
      evidence: () => investigationApi.evidence(caseId, round),
      regulatory: () => investigationApi.regulatory(caseId, round),
      assessment: () => investigationApi.assessment(caseId, round),
      history: () => investigationApi.timeline(caseId),
    }[tab]

    load()
      .then((value) => { if (!cancelled) setData(value) })
      .catch((cause: unknown) => {
        if (!cancelled) setError(cause instanceof Error ? cause.message : 'Could not load this view.')
      })
    return () => { cancelled = true }
  }, [caseId, tab, round])

  if (!hasRounds && tab !== 'history') {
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
      return <ReconciliationTab view={data as ReconciliationView} />
    case 'flags':
      return <FlagsTab caseId={caseId} round={round} view={data as FlagsView} onGoToEvidence={onGoToEvidence} />
    case 'evidence':
      return <EvidenceTab caseId={caseId} view={data as EvidenceView} onRefresh={onRefresh} />
    case 'regulatory':
      return <RegulatoryTab view={data as RegulatoryView} />
    case 'assessment':
      return <AssessmentTab caseId={caseId} view={data as AssessmentView} onRefresh={onRefresh} />
    case 'history':
      return <HistoryTab entries={(data as { entries: TimelineEntry[] }).entries} onOpenRound={onOpenRound} />
  }
}
