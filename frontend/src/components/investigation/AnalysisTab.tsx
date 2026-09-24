import { useEffect, useState } from 'react'
import { investigationApi } from '../../investigation/api'
import { ANALYSIS_SECTIONS, type AnalysisSectionKey } from '../../navigation'
import type {
  DocumentKindOption, EvidenceView, ExceptionLogView, FlagsView, InvestigationView,
  PendingRound, ReconciliationView, ValidationView,
} from '../../investigation/types'
import { StateNotice } from '../StateNotice'
import { AnalysisOverview } from './AnalysisOverview'
import { ReadingsTab } from './ReadingsTab'
import { RoundPending } from './RoundPending'
import { SectionChips } from './primitives'
import { InvestigationSection } from './InvestigationSection'
import { OptionBFindings } from './OptionBFindings'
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
  decisionsWaiting = 0,
  pendingRound,
  isRunning = false,
  onRunRound,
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
  //: Decisions the Readings section is waiting on, counted by the summary so
  //  the chip, the tab badge and the panels cannot disagree.
  decisionsWaiting?: number
  /** Decisions already made that no round has taken up, from the same summary
   *  and for the same reason. The sections that collect those decisions are
   *  the sections that have to say a round is owed on them. */
  pendingRound?: PendingRound
  isRunning?: boolean
  /** Runs one, from the screen where the work was done. The button lived under
   *  Received documents beside the file uploads, which is two tabs from
   *  anywhere a reading is settled. */
  onRunRound?: () => void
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
          both of them have a button labelled "Investigation".

          The count on Readings is the one thing that says a section is waiting
          on somebody. Without it the only way to discover sixty-seven
          outstanding decisions is to open the section holding them, which is
          the thing you would have to already know about. */}
      <SectionChips
        label="Analysis sections"
        sections={ANALYSIS_SECTIONS}
        active={section}
        onSelect={onSelectSection}
        waiting={{ readings: decisionsWaiting }}
      />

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

      {/* Between the checks and the comparisons: several of both wait on these
          before they can conclude, and an auditor who has not settled them
          reads NOT_RUN as a thin file rather than as an unanswered question. */}
      {section === 'readings' ? (
        <div className="space-y-4">
          {/* Above the rules rather than below them. It is the answer to "I
              pressed the buttons, now what?", and an answer under sixty-seven
              rows is an answer nobody reaches. */}
          {pendingRound ? (
            <RoundPending pending={pendingRound} onRunRound={onRunRound} isRunning={isRunning} />
          ) : null}
          <ReadingsTab caseId={caseId} onRefresh={onRefresh} />
        </div>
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

      {/* Added beside the five above, not in place of any of them. It reads
          from the same services and decides nothing they have not decided, so
          both can be worked on a real case before anybody commits to one. */}
      {/* Given the views this tab already loaded rather than loading its own.
          Six fewer requests, and - because asking for the exception log re-runs
          the rulebook and writes what it finds - no second caller racing the
          first into a unique-constraint violation. */}
      {section === 'optionb' ? (
        <OptionBFindings
          caseId={caseId}
          round={round}
          validation={validation}
          exceptions={exceptions}
          reconciliation={reconciliation}
          flags={flags}
          questions={questions}
          evidence={evidence}
          kindOptions={kindOptions}
          onRefresh={() => { setDecided((n) => n + 1); onRefresh() }}
          onGoToCorrespondence={onGoToCorrespondence}
          onGoToFindings={onGoToFindings}
        />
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
            {/* First, because it says the issues below it are drawn from a
                round that has not read the auditor's latest decisions. */}
            {pendingRound ? (
              <RoundPending pending={pendingRound} onRunRound={onRunRound} isRunning={isRunning} />
            ) : null}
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
