import { useEffect, useState } from 'react'
import { investigationApi } from '../../investigation/api'
import type { AskReading, AskReadingItem, DocumentKindOption } from '../../investigation/types'
import { Notice, Panel } from './primitives'

/**
 * The gate: nothing a model reads out of an email counts until this confirms it.
 *
 * A model reading an email is a proposal, not a fact about the case - it can
 * quote real words and still misread what they mean, and no amount of checking
 * a quotation against the source catches that. So every recorded request letter
 * sits here until an auditor has looked at what the model made of it and
 * confirmed, edited or dropped each line.
 *
 * It sits *below* the two answers rather than above them, which is the one
 * thing that changed when this moved out of the tab file. An auditor opening
 * the screen is asking whether the documents arrived; a form about how we read
 * our own emails is machinery, and machinery does not go first. What it does
 * insist on is saying what its absence costs - the basis line above carries
 * that - so a confirmation nobody has done is never invisible.
 */
export function AskedForReview({
  caseId,
  kindOptions,
  onConfirmed,
}: {
  caseId: string
  kindOptions: DocumentKindOption[]
  onConfirmed: () => void
}) {
  const [readings, setReadings] = useState<AskReading[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [reload, setReload] = useState(0)

  useEffect(() => {
    let cancelled = false
    investigationApi
      .askedForReview(caseId)
      .then((result) => { if (!cancelled) { setReadings(result); setError(null) } })
      .catch((cause: unknown) => {
        if (!cancelled) {
          setError(cause instanceof Error ? cause.message : 'Could not read the recorded emails.')
        }
      })
    return () => { cancelled = true }
  }, [caseId, reload])

  const refresh = () => setReload((count) => count + 1)
  const confirmedHere = () => { refresh(); onConfirmed() }

  if (error) return <Notice tone="warn">{error}</Notice>
  if (!readings || readings.length === 0) return null

  const pending = readings.filter((reading) => !reading.confirmed)
  const reviewed = readings.filter((reading) => reading.confirmed)

  if (pending.length === 0) {
    return (
      <details className="rounded-xl border border-slate-200 bg-white">
        <summary className="cursor-pointer px-5 py-3 text-xs font-medium text-slate-600">
          {reviewed.length} recorded email(s) reviewed and confirmed
        </summary>
        <ul className="space-y-2 border-t border-slate-100 px-5 py-3">
          {reviewed.map((reading) => (
            <li key={reading.correspondenceId} className="text-xs">
              <span className="font-medium text-slate-700" dir="auto">{reading.subject}</span>
              <span className="text-slate-400">
                {' '}— confirmed by {reading.confirmedBy || 'an auditor'},{' '}
                {reading.confirmedItems?.length ?? 0} item(s) kept.
              </span>
            </li>
          ))}
        </ul>
      </details>
    )
  }

  return (
    <Panel
      title={`${pending.length} recorded email(s) need your review`}
      subtitle="What a model read them as asking for. Nothing here counts in the answers above until you confirm it, edited or as read."
    >
      <div className="space-y-4 px-5 py-4">
        {pending.map((reading) => (
          <PendingLetter
            key={reading.correspondenceId}
            caseId={caseId}
            reading={reading}
            kindOptions={kindOptions}
            onConfirmed={confirmedHere}
            onReread={refresh}
          />
        ))}
      </div>
    </Panel>
  )
}

/** One item under edit on the review screen: the model's or the auditor's. */
interface DraftItem {
  what: string
  quote: string
  documentKind: string | null
  kept: boolean
}

function draftFrom(item: AskReadingItem): DraftItem {
  return { what: item.what, quote: item.quote, documentKind: item.documentKind, kept: true }
}

function PendingLetter({
  caseId,
  reading,
  kindOptions,
  onConfirmed,
  onReread,
}: {
  caseId: string
  reading: AskReading
  kindOptions: DocumentKindOption[]
  onConfirmed: () => void
  onReread: () => void
}) {
  const [items, setItems] = useState<DraftItem[]>(() => reading.proposedItems.map(draftFrom))
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const update = (index: number, patch: Partial<DraftItem>) => {
    setItems((current) => current.map((item, i) => (i === index ? { ...item, ...patch } : item)))
  }
  const addBlank = () => {
    setItems((current) => [...current, { what: '', quote: '', documentKind: null, kept: true }])
  }

  async function confirm() {
    setBusy(true); setError(null)
    try {
      await investigationApi.confirmAskedFor(caseId, reading.correspondenceId, {
        items: items
          .filter((item) => item.kept && item.what.trim())
          .map((item) => ({ what: item.what.trim(), quote: item.quote, document_kind: item.documentKind })),
        confirmed_by: 'Auditor',
      })
      onConfirmed()
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not save your review.')
    } finally {
      setBusy(false)
    }
  }

  async function reread() {
    setBusy(true); setError(null)
    try {
      const fresh = await investigationApi.rereadAskedFor(caseId, reading.correspondenceId)
      setItems(fresh.proposedItems.map(draftFrom))
      onReread()
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not read the email again.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="rounded-lg border border-amber-200 bg-amber-50/60 px-4 py-3">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <p className="text-sm font-medium text-slate-900" dir="auto">{reading.subject}</p>
        {!reading.read ? (
          <button type="button" className="btn-secondary py-0.5 text-[11px]" disabled={busy} onClick={() => void reread()}>
            Try reading it again
          </button>
        ) : null}
      </div>

      {!reading.read ? (
        <p className="mt-1 text-xs text-amber-900">{reading.reason || 'The email could not be read.'}</p>
      ) : (
        <p className="mt-1 text-xs text-slate-600">
          Read as asking for {reading.proposedItems.length} thing(s).
          {reading.discarded ? ` ${reading.discarded} more quoted words not actually in the email and were dropped.` : ''}
        </p>
      )}

      <ul className="mt-3 space-y-2">
        {items.map((item, index) => (
          <li key={index} className="flex items-start gap-2 rounded border border-slate-200 bg-white px-2.5 py-2">
            <input
              type="checkbox"
              checked={item.kept}
              onChange={(event) => update(index, { kept: event.target.checked })}
              className="mt-1.5"
              aria-label="Keep this item"
            />
            <div className="min-w-0 flex-1 space-y-1.5">
              <input
                value={item.what}
                onChange={(event) => update(index, { what: event.target.value })}
                placeholder="What is being asked for"
                className="field-input py-1 text-xs"
              />
              {item.quote ? (
                <blockquote dir="auto" className="border-l-2 border-slate-200 pl-2 text-[11px] text-slate-500 italic">
                  {item.quote}
                </blockquote>
              ) : null}
              <select
                value={item.documentKind ?? ''}
                onChange={(event) => update(index, { documentKind: event.target.value || null })}
                className="field-input w-auto py-1 text-[11px]"
              >
                <option value="">No document kind</option>
                {kindOptions.map((option) => (
                  <option key={option.value} value={option.value}>{option.label}</option>
                ))}
              </select>
            </div>
          </li>
        ))}
      </ul>

      <div className="mt-3 flex flex-wrap items-center gap-2">
        <button type="button" className="btn-secondary py-1 text-xs" onClick={addBlank}>
          Add what was missed
        </button>
        <button type="button" className="btn-primary py-1 text-xs" disabled={busy} onClick={() => void confirm()}>
          {busy ? 'Saving…' : 'Confirm this reading'}
        </button>
      </div>
      {error ? <p className="mt-1.5 text-xs text-rose-600">{error}</p> : null}
    </div>
  )
}
