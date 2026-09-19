/**
 * One judgement about a cause, written to every transaction under it.
 *
 * Its own file because two screens need it: the exception log, and the
 * validation findings rail where an auditor now works through the causes.
 * Accepting is the only status that demands a reason, and it demands one
 * because "accepted" with no sentence beside it is indistinguishable at
 * sign-off from a finding nobody read.
 */

import { useState } from 'react'
import { investigationApi } from '../../investigation/api'
import { EXCEPTION_STATUS_STYLES, count, humanise } from '../../investigation/display'
import type { ConsolidatedIssue, ExceptionStatus } from '../../investigation/types'

const STATUSES: ExceptionStatus[] = ['OPEN', 'IN_PROGRESS', 'RESOLVED', 'ACCEPTED']

export function IssueDecision({
  caseId,
  issue,
  onDecided,
}: {
  caseId: string
  issue: ConsolidatedIssue
  onDecided: () => void
}) {
  const [status, setStatus] = useState<ExceptionStatus>(issue.status)
  const [owner, setOwner] = useState(issue.owners[0] ?? '')
  const [note, setNote] = useState('')
  const [saving, setSaving] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)

  const needsReason = status === 'ACCEPTED' && note.trim() === ''

  async function save() {
    setSaving(true)
    setProblem(null)
    try {
      await investigationApi.decideIssue(caseId, issue.key, { status, owner, note })
      onDecided()
    } catch (cause) {
      setProblem(cause instanceof Error ? cause.message : 'Could not record the decision.')
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="space-y-2 rounded-lg border border-slate-200 bg-white p-3">
      <div className="flex flex-wrap items-center gap-2">
        {STATUSES.map((option) => (
          <button
            key={option}
            type="button"
            onClick={() => setStatus(option)}
            className={`rounded-full px-2.5 py-1 text-[11px] font-medium ring-1 ring-inset transition ${
              status === option
                ? EXCEPTION_STATUS_STYLES[option]
                : 'bg-white text-slate-500 ring-slate-200 hover:bg-slate-50'
            }`}
          >
            {humanise(option)}
          </button>
        ))}
        <input
          value={owner}
          onChange={(event) => setOwner(event.target.value)}
          placeholder="Owner"
          className="min-w-0 flex-1 rounded-lg border border-slate-300 px-2.5 py-1 text-xs"
        />
      </div>

      <textarea
        value={note}
        onChange={(event) => setNote(event.target.value)}
        rows={2}
        placeholder={status === 'ACCEPTED' ? 'Reason for accepting (required)' : 'Note (optional)'}
        className={`w-full rounded-lg border px-2.5 py-1.5 text-xs ${
          needsReason ? 'border-rose-300 bg-rose-50/40' : 'border-slate-300'
        }`}
      />

      {problem ? <p className="text-xs text-rose-700">{problem}</p> : null}

      <div className="flex items-center justify-between gap-3">
        <p className="text-[11px] text-slate-500">
          {issue.count > 1
            ? `Applies to all ${count(issue.count)} transactions under this cause.`
            : 'Applies to this transaction.'}
        </p>
        <button
          type="button"
          onClick={() => void save()}
          disabled={saving || needsReason}
          className="shrink-0 rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-medium text-white transition hover:bg-slate-700 disabled:opacity-40"
        >
          {saving ? 'Saving…' : 'Record'}
        </button>
      </div>
    </div>
  )
}
