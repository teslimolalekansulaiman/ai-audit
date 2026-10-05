import { useCallback, useEffect, useState } from 'react'
import { useReference } from '../../context/reference'
import { api, caseApi } from '../../lib/api'
import { investigationApi } from '../../investigation/api'
import type { TimelineEntry } from '../../investigation/types'
import { CASE_STATUSES, type AuditCase, type CaseStatus, type StatusEvent } from '../../types'
import { CaseHistory } from '../investigation/HistoryTab'
import { StateNotice } from '../StateNotice'
import { StatusBadge } from '../StatusBadge'

interface StatusTabProps {
  auditCase: AuditCase
  onCaseChanged: (updated: AuditCase) => void
  /**
   * Pins the investigation to a round and goes there.
   *
   * The history carries round snapshots, and this is the only screen that
   * offers them now - the drawer that used to was the second history this tab
   * replaces. Optional, so the tab still renders where nothing can route.
   */
  onOpenRound?: (round: number) => void
}

export function StatusTab({ auditCase, onCaseChanged, onOpenRound }: StatusTabProps) {
  const { statuses } = useReference()
  const [history, setHistory] = useState<StatusEvent[]>([])
  /**
   * Everything that happened inside the case, beside the stages it moved
   * through. Two records, one history: see `CaseHistory`.
   *
   * A failure here is not allowed to take the stage transitions down with it.
   * They are the thing this tab has always shown, and an empty screen because
   * a second fetch failed would be worse than the two screens it replaces.
   */
  const [events, setEvents] = useState<TimelineEntry[] | null>(null)
  const [isLoading, setIsLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [attempt, setAttempt] = useState(0)

  const [nextStatus, setNextStatus] = useState<CaseStatus | ''>('')
  const [note, setNote] = useState('')
  const [isSaving, setIsSaving] = useState(false)

  useEffect(() => {
    let cancelled = false
    caseApi
      .statusHistory(auditCase.id)
      .then((loaded) => {
        if (cancelled) return
        setHistory(loaded)
        setError(null)
      })
      .catch((cause: unknown) => {
        if (cancelled) return
        setError(cause instanceof Error ? cause.message : 'Failed to load status history.')
      })
      .finally(() => {
        if (!cancelled) setIsLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [auditCase.id, attempt])

  useEffect(() => {
    let cancelled = false
    investigationApi
      .timeline(auditCase.id)
      .then((view) => { if (!cancelled) setEvents(view.entries) })
      // An empty list rather than a null, so the history renders the stages it
      // does have instead of waiting forever on a call that already failed.
      .catch(() => { if (!cancelled) setEvents([]) })
    return () => {
      cancelled = true
    }
  }, [auditCase.id, attempt])

  const reload = useCallback(() => {
    setIsLoading(true)
    setError(null)
    setAttempt((current) => current + 1)
  }, [])

  async function advance(event: React.FormEvent) {
    event.preventDefault()
    if (!nextStatus) return
    setIsSaving(true)
    setError(null)
    try {
      const updated = await api.updateStatus(auditCase.id, nextStatus, note)
      onCaseChanged(updated)
      setNextStatus('')
      setNote('')
      reload()
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not update the status.')
    } finally {
      setIsSaving(false)
    }
  }

  const currentStep = CASE_STATUSES.indexOf(auditCase.status) + 1

  return (
    <div className="space-y-5">
      <section className="rounded-xl border border-slate-200 bg-white px-5 py-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <p className="text-sm text-slate-500">Current status</p>
            <div className="mt-1.5">
              <StatusBadge status={auditCase.status} label={auditCase.statusLabel} />
            </div>
          </div>
          <p className="text-sm text-slate-500">
            Stage {currentStep} of {CASE_STATUSES.length}
          </p>
        </div>

        <form onSubmit={advance} className="mt-4 grid gap-3 border-t border-slate-100 pt-4 sm:grid-cols-[220px_1fr_auto]">
          <select
            value={nextStatus}
            onChange={(event) => setNextStatus(event.target.value as CaseStatus)}
            aria-label="Move case to status"
            className="field-input"
          >
            <option value="">Move to…</option>
            {statuses
              .filter((option) => option.value !== auditCase.status)
              .map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
          </select>
          <input
            type="text"
            value={note}
            onChange={(event) => setNote(event.target.value)}
            placeholder="Note (optional), e.g. Notice 1 issued"
            aria-label="Transition note"
            className="field-input"
          />
          <button type="submit" className="btn-primary" disabled={!nextStatus || isSaving}>
            {isSaving ? 'Updating…' : 'Update status'}
          </button>
        </form>
      </section>

      {error ? (
        <StateNotice tone="error" title="Status problem" message={error} action={{ label: 'Retry', onClick: reload }} />
      ) : isLoading ? (
        <StateNotice tone="loading" title="Loading history" message="Fetching the transition trail." />
      ) : (
        <section className="rounded-xl border border-slate-200 bg-white px-5 py-4">
          <h3 className="text-sm font-semibold text-slate-900">Case history</h3>
          <p className="mt-0.5 text-xs text-slate-500">
            Every stage this case moved through and everything that happened inside it - uploads,
            rounds, flags, regulatory sweeps, evidence requests and letters - oldest first.
          </p>
          <div className="mt-4">
            {events === null ? (
              <StateNotice tone="loading" title="Loading history" message="Fetching what happened on this case." />
            ) : (
              <CaseHistory events={events} statuses={history} onOpenRound={onOpenRound} />
            )}
          </div>
        </section>
      )}
    </div>
  )
}
