import { useEffect, useState } from 'react'
import type { ComponentProps } from 'react'
import { investigationApi } from '../../investigation/api'
import { ANALYSIS_SECTIONS, type AnalysisSectionKey } from '../../navigation'
import type {
  DocumentKindOption, EvidenceView, ExceptionLogView, FlagsView, InvestigationView,
  NextRun, PendingRound, ReconciliationView, ValidationView,
} from '../../investigation/types'
import { StateNotice } from '../StateNotice'
import { AnalysisOverview } from './AnalysisOverview'
import { RoundPending } from './RoundPending'
import { SectionChips } from './primitives'
import { InvestigationSection, ReviewProgress } from './InvestigationSection'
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
  pendingRound,
  isRunning = false,
  onRunRound,
  hasRounds,
  nextRun = null,
  kindOptions = [],
  onRaiseFinding,
  onGoToCorrespondence,
  onGoToFindings,
  onRefresh,
  onClassifyAccounts,
  finishing,
}: {
  caseId: string
  round: number | null
  section: AnalysisSectionKey
  onSelectSection: (section: AnalysisSectionKey) => void
  /** Decisions already made that no round has taken up, from the same summary
   *  and for the same reason. The sections that collect those decisions are
   *  the sections that have to say a round is owed on them. */
  pendingRound?: PendingRound
  isRunning?: boolean
  /** Runs one, from the screen that is reporting on the last one. The
   *  investigation is started from the end of Documents, once the readings it
   *  consumes are settled; this is the re-run offered where a screen has just
   *  said its figures are behind the auditor's decisions. */
  onRunRound?: () => void
  hasRounds: boolean
  /** What a run started now would be, so the empty state names planning when it is that. */
  nextRun?: NextRun | null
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
  /**
   * What the control that turns held asks into the case's one letter needs.
   *
   * Passed rather than built here, so the four screens that carry it carry the
   * same one. Validation is where an auditor reads what each document failed
   * on and asks the taxpayer about it; sending those asks used to mean finding
   * a different section.
   */
  finishing?: ComponentProps<typeof ReviewProgress>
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
  /** The question another section pointed at, opened when Investigation shows. */
  const [focusQuestion, setFocusQuestion] = useState<string | null>(null)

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
    /*
     * Six calls, and the one that failed is named.
     *
     * `Promise.all` rejects with whichever error arrived first and says
     * nothing about where it came from, so six endpoints collapsed into
     * "Could not load the analysis - Request failed (500)". That is a screen
     * telling an auditor something is broken and telling whoever has to fix it
     * nothing at all: the same message covers a reconciliation that threw, an
     * evidence plan that threw, and the case not existing.
     *
     * `allSettled` gets every answer, so the ones that worked still load and
     * the ones that did not are named individually. A tab half-full of real
     * figures beside "reconciliation: ..." is worth more than an empty panel,
     * and it is the difference between a bug report and a guess.
     */
    void (async () => {
      // Settled as a tuple, so each call keeps its own type on the way back.
      const results = await Promise.allSettled([
        investigationApi.validation(caseId, round),
        investigationApi.reconciliation(caseId, round),
        investigationApi.flags(caseId, round),
        investigationApi.evidence(caseId, round),
        investigationApi.exceptionLog(caseId, 1),
        investigationApi.hypotheses(caseId, round),
      ])
      if (cancelled) return

      const [v, r, f, e, x, q] = results
      if (v.status === 'fulfilled') setValidation(v.value)
      if (r.status === 'fulfilled') setReconciliation(r.value)
      if (f.status === 'fulfilled') setFlags(f.value)
      if (e.status === 'fulfilled') setEvidence(e.value)
      if (x.status === 'fulfilled') setExceptions(x.value)
      if (q.status === 'fulfilled') setQuestions(q.value)

      const named = ['validation', 'reconciliation', 'flags', 'evidence', 'exception log', 'questions']
      const broken = results.flatMap((result, index) =>
        result.status === 'rejected'
          ? [`${named[index]} - ${result.reason instanceof Error ? result.reason.message : 'failed'}`]
          : [],
      )
      setError(broken.length ? broken.join('\n') : null)
    })()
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
        onSelect={(next) => {
          // A question pointed at from another section is opened once, on
          // arrival; coming back to Investigation later is just coming back.
          setFocusQuestion(null)
          onSelectSection(next)
        }}
      />

      {error ? <StateNotice tone="error" title="Could not load" message={error} /> : null}

      {error ? null : (
        <>
      {section === 'overview' ? (
        <AnalysisOverview validation={validation} exceptions={exceptions} flags={flags} />
      ) : null}

      {section === 'validation' ? (
        validation
          ? (
            <div className="space-y-4">
              <ValidationTab caseId={caseId} round={round} view={validation} />
              {finishing ? <ReviewProgress {...finishing} /> : null}
            </div>
          )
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
              onOpenQuestion={(id) => {
                setFocusQuestion(id)
                onSelectSection('investigation')
              }}
              onQuestionRaised={() => setDecided((n) => n + 1)}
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
            message={
              nextRun?.planning
                ? "Nothing on the case can be tested line by line yet. Run planning from the end of Documents: it runs every check the return supports and proposes the evidence each of its lines needs. Planning is not one of the two rounds."
                : "Settle the readings on Documents and run the investigation from the end of them. Validation and Reconciliation work from the attached files and have something to say already."
            }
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
                focusId={focusQuestion}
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
