import { useMemo, useState } from 'react'
import { count, sar } from '../../investigation/display'
import type { EvidenceView, FlagsView, Recommendation } from '../../investigation/types'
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
  onRefresh,
  onAskAi,
}: {
  caseId: string
  round: number | null
  flags: FlagsView
  evidence: EvidenceView | null
  onRefresh: () => void
  onAskAi: (question: string) => void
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

      <ul className="space-y-3">
        {flags.flags.map((flag) => (
          <IssueCard
            key={flag.flagId}
            flag={flag}
            reassessment={reassessed.get(flag.flagId)}
            requests={byIssue.get(flag.flagCode) ?? []}
            isOpen={flag.flagId === openId}
            onOpen={() => setOpenId(flag.flagId)}
            onAskAi={onAskAi}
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
          onClose={() => setOpenId(null)}
          onAskAi={(question) => { setOpenId(null); onAskAi(question) }}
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
