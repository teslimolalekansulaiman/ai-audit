import { useEffect, useState } from 'react'
import { investigationApi } from '../../investigation/api'
import { ANALYSIS_SECTIONS, type AnalysisSectionKey } from '../../navigation'
import type {
  DocumentKindOption, EvidenceView, ExceptionLogView, FlagsView, InvestigationView,
  ReconciliationView, ValidationView,
} from '../../investigation/types'
import { StateNotice } from '../StateNotice'
import { AnalysisOverview } from './AnalysisOverview'
import { InvestigationSection } from './InvestigationSection'
import { QuestionsPanel } from './QuestionsPanel'
import { ReconciliationTab } from './ReconciliationTab'
import { ValidationTab } from './ValidationTab'

/**
 * All of the system's analysis, at one level of navigation.
 *
 * Four sections rather than four tabs: they are one activity read at
 * increasing depth - what the files supported, whether the numbers hold,
 * whether the sources agree, and what all of it amounts to as issues. The
 * order is the order an auditor reads them in, and Investigation is last
 * because it consumes the other three.
 */
export function AnalysisTab({
  caseId,
  round,
  section,
  onSelectSection,
  hasRounds,
  kindOptions = [],
  onRaiseFinding,
  onGoToCorrespondence,
  onGoToFindings,
  onRefresh,
  onClassifyAccounts,
}: {
  caseId: string
  round: number | null
  section: AnalysisSectionKey
  onSelectSection: (section: AnalysisSectionKey) => void
  hasRounds: boolean
  //: For the document picker behind "ask for a document" on an issue. The
  //  workspace already holds this fixed list, so it is passed down rather than
  //  fetched again here.
  kindOptions?: DocumentKindOption[]
  //: Where "raise a finding" sends the auditor. The composer already exists on
  //  the Findings tab; this is the route to it, not a second one.
  onRaiseFinding?: () => void
  /** Where a finished review goes next: to the letter it drafted, or to the
   *  findings when it asked for nothing. Passed through to the issues. */
  onGoToCorrespondence?: () => void
  onGoToFindings?: () => void
  onRefresh: () => void
  /** Where to send an auditor whose comparisons are held on an unclassified
   *  chart of accounts. Optional so the tab renders without it. */
  onClassifyAccounts?: () => void
}) {
  const [validation, setValidation] = useState<ValidationView | null>(null)
  const [reconciliation, setReconciliation] = useState<ReconciliationView | null>(null)
  const [flags, setFlags] = useState<FlagsView | null>(null)
  const [evidence, setEvidence] = useState<EvidenceView | null>(null)
  const [exceptions, setExceptions] = useState<ExceptionLogView | null>(null)
  const [questions, setQuestions] = useState<InvestigationView | null>(null)
  const [error, setError] = useState<string | null>(null)
  /** Bumped when a decision lands, so the questions reload without the rest. */
  const [decided, setDecided] = useState(0)

  // Overview reads across three of the four, so the whole set is loaded once
  // for the tab rather than per section. Switching sections then costs
  // nothing, which is the point of them being sections.
  //
  // Nothing here swallows a rejection into a null view. A section holding null
  // renders as "Loading", so a failed fetch would sit there claiming to still
  // be working - the screen equivalent of a check reporting nothing because it
  // never looked.
  useEffect(() => {
    let cancelled = false
    Promise.all([
      investigationApi.validation(caseId, round),
      investigationApi.reconciliation(caseId, round),
      investigationApi.flags(caseId, round),
      investigationApi.evidence(caseId, round),
      investigationApi.exceptionLog(caseId, 1),
      investigationApi.hypotheses(caseId, round),
    ])
      .then(([v, r, f, e, x, q]) => {
        if (cancelled) return
        setValidation(v)
        setReconciliation(r)
        setFlags(f)
        setEvidence(e)
        setExceptions(x)
        setQuestions(q)
        setError(null)
      })
      .catch((cause: unknown) => {
        if (!cancelled) setError(cause instanceof Error ? cause.message : 'Could not load the analysis.')
      })
    return () => { cancelled = true }
  }, [caseId, round, decided])

  return (
    <div className="space-y-4">
      {/* Chips rather than a segmented control. The case nav above is already a
          filled segmented control and the tab bar between them is underlined;
          a third level copying the first reads as the same control moved, and
          both of them have a button labelled "Investigation". */}
      <nav className="flex flex-wrap items-center gap-1.5" aria-label="Analysis sections">
        {ANALYSIS_SECTIONS.map((entry) => (
          <button
            key={entry.key}
            type="button"
            onClick={() => onSelectSection(entry.key)}
            aria-current={section === entry.key ? 'page' : undefined}
            className={`rounded-full px-3 py-1 text-xs font-medium transition ${
              section === entry.key
                ? 'bg-slate-900 text-white'
                : 'bg-white text-slate-600 ring-1 ring-slate-200 hover:text-slate-900 hover:ring-slate-300'
            }`}
          >
            {entry.label}
          </button>
        ))}
      </nav>

      {error ? <StateNotice tone="error" title="Could not load" message={error} /> : null}

      {error ? null : (
        <>
      {section === 'overview' ? (
        <AnalysisOverview validation={validation} exceptions={exceptions} flags={flags} />
      ) : null}

      {section === 'validation' ? (
        validation
          ? <ValidationTab caseId={caseId} round={round} view={validation} />
          : <StateNotice tone="loading" title="Loading" message="Fetching the checks." />
      ) : null}

      {section === 'reconciliation' ? (
        reconciliation
          ? (
            <ReconciliationTab
              caseId={caseId}
              round={round}
              view={reconciliation}
              onClassifyAccounts={onClassifyAccounts}
            />
          )
          : <StateNotice tone="loading" title="Loading" message="Fetching the reconciliations." />
      ) : null}

      {section === 'investigation' ? (
        !hasRounds ? (
          <StateNotice
            tone="empty"
            title="No investigation has been run"
            message="Run the initial investigation from Documents. Validation and Reconciliation work from the attached files and have something to say already."
          />
        ) : flags ? (
          <div className="space-y-4">
            {questions ? (
              <QuestionsPanel
                caseId={caseId}
                round={round}
                view={questions}
                kindOptions={kindOptions}
                onRefresh={() => { setDecided((n) => n + 1); onRefresh() }}
              />
            ) : null}
            <InvestigationSection
              caseId={caseId}
              round={round}
              flags={flags}
              evidence={evidence}
              kindOptions={kindOptions}
              onRaiseFinding={onRaiseFinding}
              onGoToCorrespondence={onGoToCorrespondence}
              onGoToFindings={onGoToFindings}
              onRefresh={onRefresh}
              />
          </div>
        ) : (
          <StateNotice tone="loading" title="Loading" message="Fetching the issues." />
        )
      ) : null}
        </>
      )}
    </div>
  )
}
