import { useCallback, useEffect, useMemo, useState } from 'react'
import { investigationApi } from '../../investigation/api'
import { roundLabel, roundPhrase } from '../../investigation/display'
import type {
  EvidenceView,
  InvestigationSummary,
  OutcomeView,
  PendingBeforeRunning,
} from '../../investigation/types'
import {
  DEFAULT_ANALYSIS_SECTION, DEFAULT_DOCUMENT_SECTION, DEFAULT_FINDINGS_SECTION,
  DOCUMENT_SECTIONS, FINDINGS_SECTIONS, INVESTIGATION_TABS,
  type AnalysisSectionKey, type DocumentSectionKey, type FindingsSectionKey,
  type InvestigationTabKey,
} from '../../navigation'
import { StateNotice } from '../StateNotice'
import { AnalysisTab } from './AnalysisTab'
import { SectionChips } from './primitives'
import { CompletenessTab } from './CompletenessTab'
import { RecordTaxpayerReply } from './CompletenessReplies'
import { RoundProgressModal } from './RoundProgressModal'
import { DataDocumentsTab } from './DataDocumentsTab'
import { FindingsTab } from './FindingsTab'
import { JourneyStrip } from './JourneyStrip'
import { ReadingsTab } from './ReadingsTab'
import { ReportTab } from './ReportTab'
import { RequestTracking } from './RequestTracking'
import { RoundPending } from './RoundPending'
import { ReviewProgress } from './InvestigationSection'
import { StillPending } from './StillPending'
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
  /**
   * Which round every screen here is reading, `null` for the latest.
   *
   * Owned by the case rather than by this component, because the case history
   * offers "open round snapshot" and that lives on the Status history tab -
   * one level up and outside the investigation. State held here could not be
   * set from there without an effect reaching across two components, and the
   * pin would be lost the moment the auditor left the tab anyway.
   */
  pinnedRound: number | null
  onPinRound: (round: number | null) => void
  /**
   * The way to the case's own details, which sit outside the investigation.
   * A queue settled there - the taxpayer's business activity - is otherwise a
   * direction the dialog could only give in words.
   */
  onOpenCaseDetails?: () => void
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
export function InvestigationWorkspace({
  caseId, auditPeriod, tab, onSelectTab, pinnedRound, onPinRound, onOpenCaseDetails,
}: Props) {
  const [summary, setSummary] = useState<InvestigationSummary | null>(null)
  const [outcome, setOutcome] = useState<OutcomeView | null>(null)
  const [evidence, setEvidence] = useState<EvidenceView | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [reload, setReload] = useState(0)
  const [isRunning, setIsRunning] = useState(false)
  /** The round the progress modal is reporting on, and how it ended. */
  const [pending, setPending] = useState<PendingBeforeRunning | null>(null)
  const [pendingTrigger, setPendingTrigger] = useState<'INITIAL' | 'ENHANCED'>('INITIAL')
  const [runningTrigger, setRunningTrigger] = useState<'INITIAL' | 'ENHANCED' | null>(null)
  const [runError, setRunError] = useState<string | null>(null)
  const [section, setSection] = useState<AnalysisSectionKey>(DEFAULT_ANALYSIS_SECTION)
  /** Documents holds two: what we asked for, and what came back. */
  const [documentSection, setDocumentSection] =
    useState<DocumentSectionKey>(DEFAULT_DOCUMENT_SECTION)
  const [findingsSection, setFindingsSection] =
    useState<FindingsSectionKey>(DEFAULT_FINDINGS_SECTION)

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
   * The way from a queue the round is waiting on to the screen that settles it.
   *
   * The dialog used to name the place and stop there - "Settled on: Documents,
   * under Readings" - which is a direction, and the queue most worth settling
   * is the one the auditor is least likely to have found. The place arrives as
   * a value rather than as that sentence, so this is a lookup and not a parse
   * of prose; anything it does not recognise leaves the dialog open rather
   * than sending them somewhere arbitrary.
   */
  const goToSettle = useCallback((where: string) => {
    if (where === 'RECEIVED_DOCUMENTS') {
      onSelectTab('documents')
      setDocumentSection('received')
    } else if (where === 'READINGS') {
      onSelectTab('documents')
      setDocumentSection('readings')
    } else if (where === 'CASE_DETAILS' && onOpenCaseDetails) {
      onOpenCaseDetails()
    } else {
      return
    }
    setPending(null)
  }, [onSelectTab, onOpenCaseDetails])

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
   * From an item on the Findings list to the screen that shows it in full.
   *
   * The list names what found each item; the Analysis and Documents sections
   * are still where its rows, its comparison and its reasoning are worked.
   */
  const openWorkbench = useCallback((workbench: string) => {
    if (workbench === 'readings') {
      onSelectTab('documents')
      setDocumentSection('readings')
      return
    }
    if (workbench === 'validation' || workbench === 'reconciliation' || workbench === 'investigation') {
      onSelectTab('analysis')
      setSection(workbench)
    }
  }, [onSelectTab])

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

  /**
   * What the control that turns every held ask into the case's one letter needs.
   *
   * On four screens rather than one, because the asking is on all of them: an
   * auditor settling readings, working the completeness check or reading the
   * validation results can ask the taxpayer from any of those cards, and the
   * only place that turned the asks into a letter was Analysis, under
   * Investigation. "Nothing is sent until you finish the review" is an
   * instruction to go somewhere else, and an auditor who holds eleven asks and
   * never finds the place has done the work and sent nothing.
   *
   * Props rather than a component: ReviewProgress holds the review's state, and
   * one declared in here would be a new component on every render - remounting
   * it, and losing the open dialog along with whatever the auditor was reading
   * in it. One object, so the four placements cannot drift into four slightly
   * different controls.
   */
  const finishing = useMemo(
    () => ({
      caseId,
      reload,
      onCompleted: refresh,
      onGoToCorrespondence: goToCorrespondence,
      onGoToFindings: goToFindings,
      onGoToSettle: goToSettle,
    }),
    [caseId, reload, refresh, goToCorrespondence, goToFindings, goToSettle],
  )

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
    async (trigger: 'INITIAL' | 'ENHANCED', onProposals = false) => {
      setIsRunning(true)
      setError(null)
      setRunError(null)
      setPending(null)
      setRunningTrigger(trigger)
      try {
        await investigationApi.runRound(caseId, trigger, onProposals)
        onPinRound(null)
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
    [caseId, refresh, onPinRound],
  )

  /**
   * What is outstanding, read before the round rather than discovered after it.
   *
   * None of it refuses - except a worksheet nobody has named, which the route
   * refuses anyway. The point is that an auditor who ran before settling used
   * to get a screen of NOT_RUN and only then learn why; this puts the same fact
   * in front of the decision, with what settling each queue would unlock.
   */
  const askFirst = useCallback(
    async (trigger: 'INITIAL' | 'ENHANCED') => {
      try {
        const found = await investigationApi.pending(caseId)
        if (found.settled) {
          void runRound(trigger)
          return
        }
        setPendingTrigger(trigger)
        setPending(found)
      } catch {
        // A pre-flight that could not be read is not a reason to stop: it was
        // never the thing standing between the auditor and a round.
        void runRound(trigger)
      }
    },
    [caseId, runRound],
  )

  const clearAnalysis = useCallback(async () => {
    setIsRunning(true)
    setError(null)
    try {
      await investigationApi.clearAnalysis(caseId)
      onPinRound(null)
      refresh()
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'The analysis could not be cleared.')
    } finally {
      setIsRunning(false)
    }
  }, [caseId, refresh, onPinRound])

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
  // The first of the two rounds is the initial one whether or not planning
  // came before it; the server records planning as planning whatever is sent.
  const nextTrigger: 'INITIAL' | 'ENHANCED' = (summary.nextRun?.roundNumber ?? 1) <= 1 ? 'INITIAL' : 'ENHANCED'
  // Requests only exist once one has been raised, which is what makes round 2
  // round 2. In round 1 the whole tracking surface is absent rather than empty.
  const hasRequests = (evidence?.requests.length ?? 0) > 0

  /**
   * Every decision waiting on the auditor under Documents, as one number.
   *
   * Counted by the server across every reading queue, not added up here from
   * two of them: the chart of accounts, rule 16's coherence and both import
   * regimes are queues too, and a badge that left them out reported 4 over a
   * hundred and twenty-two outstanding decisions.
   */
  const decisionsWaiting = summary.pendingDecisions?.readings ?? 0

  return (
    <div className="space-y-4">
      <JourneyStrip summary={summary} outcome={outcome}
                    cycles={summary.rounds.filter((round) => !round.planning).length} />

      <div className="flex flex-wrap items-center justify-between gap-3">
        <nav className="-mb-px flex flex-wrap gap-1 border-b border-slate-200" aria-label="Investigation">
          {INVESTIGATION_TABS.map((entry) => {
            // The decisions, counted on the tab that holds them. An auditor
            // working anywhere else has no other way to learn that a queue
            // exists two levels down, and the checks it blocks report NOT_RUN
            // in the meantime - which reads as the file being thin rather
            // than as work nobody was given.
            //
            // Documents, because the readings are settled there now: they are
            // the last thing established about a file and the first thing the
            // analysis reads. A badge on Analysis would send an auditor past
            // the work to the screen that is waiting on it.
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

        {/* No "History" link here any more. It opened a drawer holding every
            event on the case, which is the same question the Status history
            tab answers - and the two disagreed about what a history is: the
            drawer had the uploads, the rounds and the flags and none of the
            stage transitions, the tab had the transitions and none of the
            rest. They are one list on that tab now. */}
        <div className="flex items-center gap-3">
          {hasRounds ? (
            <label className="flex items-center gap-2 text-xs text-slate-600">
              Round
              <select
                value={pinnedRound ?? ''}
                onChange={(event) => onPinRound(event.target.value ? Number(event.target.value) : null)}
                className="field-input w-auto py-1 text-xs"
                aria-label="Investigation round"
              >
                <option value="">Latest ({roundLabel(latest)})</option>
                {summary.rounds.map((round) => (
                  <option key={round.id} value={round.roundNumber}>{roundLabel(round.roundNumber)}</option>
                ))}
              </select>
            </label>
          ) : null}
        </div>
      </div>

      {isPinned ? (
        <p className="rounded-lg border border-amber-200 bg-amber-50 px-4 py-2 text-xs text-amber-900">
          Viewing {roundLabel(pinnedRound)} as it stood - a read-only snapshot of what was known then.
        </p>
      ) : null}

      {error ? <StateNotice tone="error" title="Something went wrong" message={error} /> : null}

      {/* Shown for the whole round, not per tab: it reports work that carries
          on wherever the auditor navigates to. */}
      {runningTrigger || runError ? (
        <RoundProgressModal
          caseId={caseId}
          trigger={runningTrigger ?? 'INITIAL'}
          planning={summary.nextRun?.planning ?? false}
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
          {/* The count sits on Readings for the same reason it sits on this
              tab: without it, the only way to discover sixty-seven outstanding
              decisions is to open the section holding them, which is the thing
              you would have to already know about. */}
          <SectionChips
            label="Document sections"
            sections={DOCUMENT_SECTIONS}
            active={documentSection}
            onSelect={setDocumentSection}
            waiting={{ readings: decisionsWaiting }}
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
                    Evidence requests{evidence.roundNumber !== null ? ` · ${roundPhrase(evidence.roundNumber)}` : ''}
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
            <div className="space-y-4">
              <CompletenessTab
                caseId={caseId}
                kindOptions={summary.kindOptions}
                onDrafted={goToCorrespondence}
                key={`completeness:${reload}`}
              />
              <ReviewProgress {...finishing} />
            </div>
          ) : documentSection === 'readings' ? (
            /* The last thing done to a file, and the handoff out of this tab.
               What the model read is on the screen, the auditor settles it, and
               the button at the bottom runs the investigation against what they
               settled - which is the order that stops a first round reporting
               "could not classify" over work nobody had been given yet. */
            <div className="space-y-4">
              {summary.pendingRound ? (
                <RoundPending pending={summary.pendingRound} isRunning={isRunning}
                              onRunRound={() => void askFirst(nextTrigger)} />
              ) : null}
              {/* The round runs from the desk's own header, beside the count of
                  what is left: the two belong together, and the button at the
                  foot of a long page was the last thing an auditor reached. */}
              <ReadingsTab
                caseId={caseId}
                onRefresh={refresh}
                run={{
                  hasRounds,
                  next: summary.nextRun,
                  readiness: summary.readiness,
                  isRunning,
                  waiting: decisionsWaiting,
                  onRunRound: () => void askFirst(nextTrigger),
                }}
              />
              <ReviewProgress {...finishing} />
            </div>
          ) : (
            /* What arrived, in the order it arrives in: the files, then the
               email that came with them. Nothing else on this tab - the
               request and its letter are on Correspondence, where letters
               going out belong. */
            <div className="space-y-5">
              <DataDocumentsTab caseId={caseId} summary={summary} isRunning={isRunning}
                                onRefresh={refresh} onClearAnalysis={clearAnalysis} />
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
          pendingRound={summary.pendingRound}
          isRunning={isRunning}
          //: The same call Received documents makes, from the screens where the
          //  decisions a round takes up are actually made. ENHANCED once a
          //  round exists, which on this banner it always does - it only shows
          //  where a round has already run and left work behind.
          onRunRound={() => void askFirst(nextTrigger)}
          hasRounds={hasRounds}
          nextRun={summary.nextRun}
          kindOptions={summary.kindOptions}
          onRaiseFinding={goToRaiseFinding}
          onGoToCorrespondence={goToCorrespondence}
          onGoToFindings={goToFindings}
          onRefresh={refresh}
          onClassifyAccounts={goToAccountRoles}
          finishing={finishing}
        />
      ) : null}

      {pending ? (
        <StillPending
          pending={pending}
          isRunning={isRunning}
          onRun={(onProposals) => void runRound(pendingTrigger, onProposals)}
          onSettle={goToSettle}
          onClose={() => setPending(null)}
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
              onOpen={openWorkbench}
            />
          ) : (
            <StateNotice tone="loading" title="Loading" message="Fetching the outcome." />
          )}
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
