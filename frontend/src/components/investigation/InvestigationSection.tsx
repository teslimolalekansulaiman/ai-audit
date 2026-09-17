import { useEffect, useMemo, useState } from 'react'
import { investigationApi } from '../../investigation/api'
import { count, sar } from '../../investigation/display'
import type {
  DocumentKindOption, EvidenceView, FlagsView, Recommendation, ReviewCompleted, ReviewStatus,
} from '../../investigation/types'
import { EmptyState, Notice } from './primitives'
import { EvidencePlan } from './EvidencePlan'
import { IssueCard } from './IssueCard'
import { IssueDetailPanel } from './IssueDetailPanel'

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
  const opened = flags.flags.find((flag) => flag.flagId === openId) ?? null

  if (flags.flags.length === 0) {
    return (
      <EmptyState
        title="Nothing was raised"
        message="The checks that could run found nothing worth an auditor's attention. That is a result, not an error — the Validation section says how much of the rulebook the attached files supported."
      />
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
      <header className="flex flex-wrap items-baseline justify-between gap-3">
        <div>
          <h2 className="text-sm font-semibold text-slate-900">
            {count(flags.flags.length)} issue(s) to work
          </h2>
          <p className="mt-0.5 text-xs text-slate-500">
            {exposure > 0
              ? `SAR ${sar(String(exposure))} of VAT under review across them.`
              : 'No VAT impact is calculable from what is held.'}
            {carried.length > 0
              ? ` ${carried.length} carried forward from round ${flags.roundNumber - 1}.`
              : ''}
          </p>
        </div>
      </header>

      <ReviewProgress caseId={caseId} reload={reload} onCompleted={onRefresh} />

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

      {/* The section ends by producing the ask. In round 1 that is the whole
          point of having done the analysis; in round 2 it is what is still
          outstanding after the taxpayer answered. */}
      {evidence ? (
        <EvidencePlan caseId={caseId} view={evidence} onRefresh={onRefresh} />
      ) : null}

      <Notice>
        Every issue above consolidates the checks that share a cause. Open one to see the transactions,
        the rules underneath it, where the figures came from — and to record whether it is a finding.
      </Notice>
    </div>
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
function ReviewProgress({
  caseId, reload, onCompleted,
}: { caseId: string; reload: number; onCompleted: () => void }) {
  const [status, setStatus] = useState<ReviewStatus | null>(null)
  const [done, setDone] = useState<ReviewCompleted | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let live = true
    void investigationApi.reviewStatus(caseId)
      .then((found) => { if (live) setStatus(found) })
      .catch(() => { /* the section works without it; the banner simply hides */ })
    return () => { live = false }
  }, [caseId, reload])

  if (!status || status.total === 0) return null

  const pending = status.pendingDocuments + status.pendingQuestions

  async function finish() {
    setBusy(true); setError(null)
    try {
      setDone(await investigationApi.completeReview(caseId))
      onCompleted()
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'The review was not completed.')
    } finally {
      setBusy(false)
    }
  }

  if (done) {
    return (
      <Notice tone="info">
        <span className="font-medium">Review complete.</span>{' '}
        {done.itemsDrafted > 0
          ? `${done.requestNumber} drafted with ${count(done.itemsDrafted)} item(s). It is waiting in Correspondence to taxpayer for you to send.`
          : 'Every issue is decided and nothing needs to be asked of the taxpayer.'}
      </Notice>
    )
  }

  return (
    <div className="rounded-xl border border-slate-200 bg-slate-50 px-4 py-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="text-xs text-slate-700">
          <span className="font-medium">
            {count(status.decided)} of {count(status.total)} decided
          </span>
          {status.decided > 0 ? (
            <span className="text-slate-500">
              {' — '}{count(status.confirmed)} confirmed, {count(status.notFindings)} not findings,
              {' '}{count(status.awaitingTaxpayer)} waiting on the taxpayer
            </span>
          ) : null}
          {pending > 0 ? (
            <p className="mt-0.5 text-slate-500">
              {count(pending)} ask(s) held — {count(status.pendingDocuments)} document(s) and
              {' '}{count(status.pendingQuestions)} question(s). Nothing is sent until you finish.
            </p>
          ) : null}
        </div>
        <button
          type="button"
          className="btn-primary py-1.5 text-xs"
          disabled={busy || !status.canComplete}
          onClick={() => void finish()}
        >
          {busy ? 'Finishing…' : 'Review is done'}
        </button>
      </div>

      {/* Named, not counted. An auditor told "four are undecided" has to go
          back through every card to find which four. */}
      {status.undecided.length > 0 ? (
        <p className="mt-2 text-[11px] text-slate-500">
          Still to decide: {status.undecided.map((item) => item.flagCode).join(', ')}
        </p>
      ) : null}

      {error ? (
        <p className="mt-2 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800">
          {error}
        </p>
      ) : null}
    </div>
  )
}
