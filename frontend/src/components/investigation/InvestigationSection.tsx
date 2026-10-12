import { useEffect, useMemo, useState } from 'react'
import { investigationApi } from '../../investigation/api'
import { count, roundPhrase, sar } from '../../investigation/display'
import type {
  AskKind, DocumentKindOption, EvidenceView, FlagsView, Recommendation, ReturnAssessment,
  ReviewCompleted, ReviewStatus,
} from '../../investigation/types'
import { EmptyState, Notice } from './primitives'
import { EvidencePlan } from './EvidencePlan'
import { ReturnPopulations } from './ReturnPopulations'
import { IssueCard } from './IssueCard'
import { IssueDetailPanel } from './IssueDetailPanel'
import { ReviewCompleteModal } from './ReviewCompleteModal'

/**
 * The issues, and what evidence would settle them.
 *
 * This replaces four screens: Audit Flags, AI Investigation, Tax & Regulatory
 * Analysis and the recommendation half of Evidence Requests. They were four
 * because the system has four engines, and the auditor paid for that by
 * assembling each issue out of four pages.
 *
 * The section is deliberately issue-oriented rather than rule-oriented. Five
 * rules bearing on one cause are one card here, with the five underneath it -
 * which is what the consolidation layer has always produced and what the old
 * Audit Flags screen then flattened back into a list.
 */
export function InvestigationSection({
  caseId,
  round,
  flags,
  evidence,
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

  /** The issue the panel is showing, by id rather than by row, so a refresh
      after a decision reopens it against the new data rather than the stale
      row the click captured. */
  const [openId, setOpenId] = useState<string | null>(null)
  //: Which case-level ask composer is open, if either.
  const [asking, setAsking] = useState<AskKind | null>(null)
  const opened = flags.flags.find((flag) => flag.flagId === openId) ?? null

  /** What the return declares and the documents it calls for: the output of
      planning, and of every round for whatever the case still cannot test. */
  const assessment = evidence && Array.isArray((evidence.assessment as ReturnAssessment).populations)
    ? (evidence.assessment as ReturnAssessment)
    : null
  const plan = (
    <>
      {assessment ? <ReturnPopulations assessment={assessment} /> : null}
      {evidence ? <EvidencePlan caseId={caseId} view={evidence} onRefresh={onRefresh} /> : null}
    </>
  )

  if (flags.flags.length === 0) {
    // The plan still shows. On a case holding only the return, nothing being
    // raised is the ordinary result, and the evidence the return calls for is
    // the whole of what the run produced.
    return (
      <div className="space-y-4">
        {evidence?.planning ? <PlanningBanner /> : null}
        <EmptyState
          title="Nothing was raised"
          message={
            evidence?.planning
              ? "The checks the documents on the case support found nothing worth an auditor's attention. The Validation section says which ran and which wait on the registers."
              : "The checks that could run found nothing worth an auditor's attention. That is a result, not an error - the Validation section says how much of the rulebook the attached files supported."
          }
        />
        {plan}
      </div>
    )
  }

  //: Bumped on every decision so the progress banner recounts. The banner is
  //  the only thing on this screen that changes when an issue two cards down is
  //  decided, and a stale "17 of 21" is worse than none.
  const reload = flags.flags.filter((flag) => flag.status !== 'OPEN').length

  const carried = (flags.reassessments ?? []).filter((entry) => !entry.firstSeen)
  const exposure = flags.flags.reduce(
    (total, flag) => total + Number(flag.vatImpact ?? 0), 0,
  )

  return (
    <div className="space-y-4">
      {evidence?.planning ? <PlanningBanner /> : null}
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-sm font-semibold text-slate-900">
            {count(flags.flags.length)} issue(s) to decide
          </h2>
          <p className="mt-0.5 text-xs text-slate-600">
            A check failed on each. One row per cause, however many checks fired on it.
          </p>
          <p className="mt-0.5 text-xs text-slate-500">
            {exposure > 0
              ? `SAR ${sar(String(exposure))} of VAT under review across them.`
              : 'No VAT impact is calculable from what is held.'}
            {carried.length > 0
              ? ` ${carried.length} carried forward from ${roundPhrase((flags.roundNumber ?? 1) - 1)}.`
              : ''}
          </p>
        </div>

        {/* What the checks and the reading between them did not cover. Placed
            on the header rather than inside either list, because something the
            auditor noticed themselves belongs to neither - and making them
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

      <ul className="space-y-3">
        {flags.flags.map((flag) => (
          <IssueCard
            key={flag.flagId}
            flag={flag}
            reassessment={reassessed.get(flag.flagId)}
            requests={byIssue.get(flag.flagCode) ?? []}
            isOpen={flag.flagId === openId}
            onOpen={() => setOpenId(flag.flagId)}
          />
        ))}
      </ul>

      {opened ? (
        <IssueDetailPanel
          key={opened.flagId}
          caseId={caseId}
          round={round}
          flag={opened}
          reassessment={reassessed.get(opened.flagId)}
          requests={byIssue.get(opened.flagCode) ?? []}
          kindOptions={kindOptions}
          onClose={() => setOpenId(null)}
          onDecided={onRefresh}
        />
      ) : null}

      {/* The section ends by producing the ask. In planning and round 1 that
          is the whole point of having done the analysis; in round 2 it is what
          is still outstanding after the taxpayer answered. */}
      {plan}

      <Notice>
        Every issue above consolidates the checks that share a cause. Open one to see the transactions,
        the rules underneath it, where the figures came from - and to record whether it is a finding.
      </Notice>
    </div>
  )
}


/**
 * Planning, said once at the top: what it is, and what it is not.
 *
 * Without it a planning run reads as a thin Round 1, and an auditor counts it
 * against the two.
 */
function PlanningBanner() {
  return (
    <section className="rounded-xl border border-sky-200 bg-sky-50/60 px-5 py-3.5" aria-label="Planning">
      <p className="text-sm font-semibold text-slate-900">Planning - not one of the two rounds</p>
      <p className="mt-0.5 max-w-3xl text-xs leading-relaxed text-slate-600">
        Nothing on the case can be tested line by line yet, so this run assessed the return: every check
        the documents on the case support has run, and the evidence each line of the return needs is
        proposed below. Once the taxpayer&apos;s documents are on the case, the next run is Round 1.
      </p>
    </section>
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
