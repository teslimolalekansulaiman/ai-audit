import { useEffect, useState } from 'react'
import { api } from '../lib/api'
import type { AuditCase, CaseRemoval } from '../types'
import { TrashIcon } from './Icons'

interface Props {
  auditCase: AuditCase
  /** Called once the case is gone, so the caseload can reload. */
  onDeleted: () => void
  onClose: () => void
}

/** The case's own numbers, in the order an auditor would think of them. */
function lines(removal: CaseRemoval): string[] {
  const counted: [number, string, string][] = [
    [removal.documents, 'document', 'documents'],
    [removal.rounds, 'investigation round', 'investigation rounds'],
    [removal.issues, 'issue raised', 'issues raised'],
    [removal.findings, 'finding written up', 'findings written up'],
  ]
  return counted
    .filter(([total]) => total > 0)
    .map(([total, one, many]) => `${total} ${total === 1 ? one : many}`)
}

/**
 * Deleting an audit case, having first said what that destroys.
 *
 * A case is not a row on a list. It is the file: the workbooks the taxpayer
 * sent, the rounds that read them, the issues those rounds raised, the findings
 * an auditor wrote, and the record of what has been asked of the taxpayer so
 * far. All of it goes, none of it comes back, and a dialog reading "are you
 * sure?" would be asking about something the auditor cannot see.
 *
 * So the numbers are fetched before the question is put, and they are this
 * case's numbers rather than a general warning. A case opened this morning and
 * left alone says so in one sentence and is a cheap thing to confirm; a case
 * with three workbooks, a round and eleven issues on it says that instead, and
 * an auditor about to lose that work finds out here rather than afterwards.
 *
 * Letters that went out are set apart from the rest, because they are the one
 * part of the file that is not only ours - a taxpayer was written to, and after
 * this there is no record here of what they were asked. It is said plainly and
 * it does not block: whether the address was a real taxpayer or a test inbox is
 * something only the auditor knows, and a rule guessing at it would stand in
 * the way of the tidying this exists for.
 */
export function DeleteCaseModal({ auditCase, onDeleted, onClose }: Props) {
  const [removal, setRemoval] = useState<CaseRemoval | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [deleting, setDeleting] = useState(false)

  useEffect(() => {
    let live = true
    api
      .caseRemoval(auditCase.id)
      .then((result) => live && setRemoval(result))
      .catch((cause: Error) => live && setError(cause.message))
    return () => {
      live = false
    }
  }, [auditCase.id])

  async function remove() {
    setDeleting(true)
    setError(null)
    try {
      await api.deleteCase(auditCase.id)
      onDeleted()
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not delete the case.')
      setDeleting(false)
    }
  }

  const attached = removal ? lines(removal) : []

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-ink/50 p-4 backdrop-blur-sm">
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="delete-case-title"
        className="w-full max-w-lg rounded-2xl bg-white p-6 shadow-2xl"
      >
        <div className="flex items-start gap-3">
          <span className="mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-rose-50 text-rose-700">
            <TrashIcon className="h-5 w-5" />
          </span>
          <div className="min-w-0">
            <h2 id="delete-case-title" className="text-lg font-semibold text-ink">
              Delete {auditCase.caseNumber}?
            </h2>
            <p className="mt-0.5 text-sm text-ink-muted">
              {auditCase.taxpayer.name} · {auditCase.statusLabel}
            </p>
          </div>
        </div>

        <div className="mt-5 rounded-xl border border-slate-200 bg-slate-50 px-4 py-3 text-sm">
          {removal === null && error === null ? (
            <p className="text-ink-muted">Checking what is on this case…</p>
          ) : removal === null ? (
            <p className="text-ink-muted">
              What is on this case could not be read, so deleting it would be done blind.
            </p>
          ) : removal.untouched ? (
            <p className="text-ink-soft">
              Nothing has been done on this case since it was opened. There are no documents, no
              rounds and nothing has been asked of the taxpayer.
            </p>
          ) : (
            <>
              <p className="font-medium text-ink">This deletes the whole case file:</p>
              <ul className="mt-2 space-y-1 text-ink-soft">
                {attached.map((line) => (
                  <li key={line} className="flex gap-2">
                    <span aria-hidden="true" className="text-ink-faint">
                      ·
                    </span>
                    {line}
                  </li>
                ))}
              </ul>
              {removal.lettersSent > 0 ? (
                <p className="mt-3 border-t border-slate-200 pt-3 text-rose-700">
                  {removal.lettersSent === 1
                    ? 'One letter has been sent to this taxpayer.'
                    : `${removal.lettersSent} letters have been sent to this taxpayer.`}{' '}
                  After this there is no record here of what they were asked.
                </p>
              ) : null}
            </>
          )}
        </div>

        {error ? (
          <p role="alert" className="mt-4 rounded-lg bg-rose-50 px-3 py-2 text-sm text-rose-800">
            {error}
          </p>
        ) : null}

        <p className="mt-4 text-xs text-ink-muted">This cannot be undone.</p>

        <div className="mt-5 flex justify-end gap-3">
          <button type="button" onClick={onClose} className="btn-secondary" disabled={deleting}>
            Keep the case
          </button>
          <button
            type="button"
            onClick={remove}
            disabled={deleting}
            className="inline-flex items-center justify-center gap-2 rounded-lg bg-rose-600 px-4 py-2
              text-sm font-semibold text-white shadow-sm transition hover:bg-rose-700
              active:bg-rose-800 disabled:cursor-not-allowed disabled:opacity-50"
          >
            <TrashIcon className="h-4 w-4" />
            {deleting ? 'Deleting…' : 'Delete case'}
          </button>
        </div>
      </div>
    </div>
  )
}
