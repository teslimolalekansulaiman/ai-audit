import { useCallback, useEffect, useState } from 'react'
import { useReference } from '../../context/reference'
import { api, caseApi } from '../../lib/api'
import { formatDateTime } from '../../lib/format'
import { CASE_STATUSES, type AuditCase, type CaseStatus, type StatusEvent } from '../../types'
import { StateNotice } from '../StateNotice'
import { StatusBadge } from '../StatusBadge'

interface StatusTabProps {
  auditCase: AuditCase
  onCaseChanged: (updated: AuditCase) => void
}

export function StatusTab({ auditCase, onCaseChanged }: StatusTabProps) {
  const { statuses, statusLabel } = useReference()
  const [history, setHistory] = useState<StatusEvent[]>([])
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
          <h3 className="text-sm font-semibold text-slate-900">Transition history</h3>
          <ol className="mt-4 space-y-0">
            {history.map((event, index) => (
              <li key={`${event.changedAt}-${index}`} className="relative flex gap-4 pb-5 last:pb-0">
                {index < history.length - 1 ? (
                  <span className="absolute top-3 left-[5px] h-full w-px bg-slate-200" aria-hidden="true" />
                ) : null}
                <span className="relative mt-1.5 h-2.5 w-2.5 shrink-0 rounded-full bg-brand-600 ring-4 ring-brand-50" />
                <div className="min-w-0">
                  <p className="text-sm font-medium text-slate-900">
                    {event.fromStatus ? `${statusLabel(event.fromStatus)} → ` : ''}
                    {statusLabel(event.toStatus)}
                  </p>
                  <p className="text-xs text-slate-500">{formatDateTime(event.changedAt)}</p>
                  {event.note ? <p className="mt-1 text-sm text-slate-600">{event.note}</p> : null}
                </div>
              </li>
            ))}
          </ol>
        </section>
      )}
    </div>
  )
}
