import { useEffect, useState } from 'react'
import { investigationApi } from '../../investigation/api'
import type {
  AskedItem, AskReading, AskReadingItem, AskState, CompletenessGap, CompletenessView,
  DocumentKindOption,
} from '../../investigation/types'
import { StateNotice } from '../StateNotice'
import { Chip, EmptyState, Notice, Panel } from './primitives'

/**
 * The ask and the answers, set against each other.
 *
 * Both halves were already on the case and nobody had read them together: the
 * email the auditor sent with the schedules attached, and the pack that came
 * back. What sits between them is the question asked before any figure is
 * looked at - did we get what we asked for, and did it come back in the shape
 * we sent it in.
 *
 * Nothing here is a finding. A schedule two columns short is a fact about the
 * file, and whether that is an export limitation, a different accounting
 * system or something worse is the audit, not this screen. So the gaps carry
 * no severity and no score, and the tab reports and stops.
 *
 * What it does insist on is saying what it could not read. A case with nothing
 * recorded and a case where everything matched both have an empty gap list,
 * and only one of them means anything - so the basis sits above the result
 * rather than under it.
 */
export function CompletenessTab({
  caseId,
  kindOptions = [],
}: {
  caseId: string
  /** For the document-kind picker on a reviewed email item. Optional so the
   *  tab still renders without it; the picker then offers no kind but typing
   *  the item's own description is unaffected. */
  kindOptions?: DocumentKindOption[]
}) {
  const [view, setView] = useState<CompletenessView | null>(null)
  const [error, setError] = useState<string | null>(null)
  /** Bumped after a confirm, to pull the comparison forward without a reload. */
  const [reload, setReload] = useState(0)

  useEffect(() => {
    let cancelled = false
    investigationApi
      .completeness(caseId)
      .then((result) => { if (!cancelled) { setView(result); setError(null) } })
      .catch((cause: unknown) => {
        if (!cancelled) {
          setError(cause instanceof Error ? cause.message : 'Could not run the comparison.')
        }
      })
    return () => { cancelled = true }
  }, [caseId, reload])

  if (error) return <StateNotice tone="error" title="Could not compare" message={error} />
  if (!view) {
    return (
      <StateNotice
        tone="loading"
        title="Comparing"
        message="Reading what was asked for against what came back."
      />
    )
  }

  if (view.notRun) {
    return (
      <div className="space-y-5">
        <EmptyState title="Nothing to compare against" message={view.notRun} />
        <Basis view={view} />
      </div>
    )
  }

  const outstanding = view.asked.filter(
    (item) => item.state === 'MISSING' || item.state === 'INCOMPLETE',
  )

  return (
    <div className="space-y-5">
      <AskedForReview
        caseId={caseId}
        kindOptions={kindOptions}
        onConfirmed={() => setReload((count) => count + 1)}
      />

      <Basis view={view} />

      <Panel
        title={view.gaps.length ? `${view.gaps.length} difference(s)` : 'No differences found'}
        subtitle={
          view.gaps.length
            ? 'Between what was asked for and what came back. None of this is a finding — what each one means is yours to decide.'
            : 'Everything asked for on the record arrived, and the schedules came back in the shape they went out in.'
        }
      >
        {view.gaps.length ? (
          <ul className="divide-y divide-slate-100">
            {view.gaps.map((gap, index) => <GapRow key={`${gap.code}:${index}`} gap={gap} />)}
          </ul>
        ) : (
          <p className="px-5 py-6 text-sm text-slate-500">
            Read this against the basis above: a comparison that could not read half the record
            finds fewer differences than one that could.
          </p>
        )}
      </Panel>

      <Panel
        title="What was asked for"
        subtitle={
          outstanding.length
            ? `${outstanding.length} of ${view.asked.length} is missing or came back short.`
            : `All ${view.asked.length} arrived in the shape they were asked for.`
        }
      >
        {view.asked.length ? (
          <ul className="divide-y divide-slate-100">
            {view.asked.map((item, index) => <AskedRow key={`${item.source}:${index}`} item={item} />)}
          </ul>
        ) : (
          <p className="px-5 py-6 text-sm text-slate-500">
            Nothing on the record names a document. The email was recorded, and what it asks for
            has not been read out of it — see the basis above.
          </p>
        )}
      </Panel>

      <Panel
        title="What the taxpayer sent"
        subtitle="Everything attached to this case that did not go the other way."
      >
        {view.received.length ? (
          <ul className="flex flex-wrap gap-2 px-5 py-4">
            {view.received.map((filename) => (
              <li key={filename}>
                <Chip label={filename} tone="bg-slate-100 text-slate-700 ring-slate-200" />
              </li>
            ))}
          </ul>
        ) : (
          <p className="px-5 py-6 text-sm text-slate-500">Nothing has been attached yet.</p>
        )}
      </Panel>
    </div>
  )
}

/**
 * What the comparison could read, above the result rather than beneath it.
 *
 * A clean screen means one of two completely different things, and the only
 * way to tell them apart is this.
 */
function Basis({ view }: { view: CompletenessView }) {
  const { basis } = view
  return (
    <div className="space-y-2">
      <div className="grid gap-3 sm:grid-cols-4">
        <Count
          label="Emails recorded"
          value={basis.lettersRecorded}
          note={`${basis.lettersConfirmed} confirmed`}
        />
        <Count
          label="Schedules sent"
          value={basis.templatesSent}
          note={`${basis.templatesRead} opened`}
        />
        <Count label="Request items" value={basis.requestItems} note="on the evidence request" />
        <Count
          label="Documents received"
          value={basis.documentsReceived}
          note="from the taxpayer"
        />
      </div>

      {basis.lettersAwaitingReview > 0 ? (
        <Notice tone="warn">
          <span className="font-medium">
            {basis.lettersAwaitingReview} of {basis.lettersRecorded} recorded email(s) await your
            review.
          </span>{' '}
          {basis.lettersReason || 'Confirm what was read from them above to include them in the comparison.'}
        </Notice>
      ) : null}

      {basis.quotesDiscarded > 0 ? (
        <Notice>
          {basis.quotesDiscarded} item(s) the model returned quoted words that are not in the email
          they were read from, and were discarded rather than counted as things you asked for.
        </Notice>
      ) : null}

      {basis.templatesUnreadable.length ? (
        <Notice tone="warn">
          <span className="font-medium">
            {basis.templatesUnreadable.length} schedule(s) could not be opened,
          </span>{' '}
          so nothing that came back was compared against them: {basis.templatesUnreadable.join('; ')}.
        </Notice>
      ) : null}
    </div>
  )
}

function Count({ label, value, note }: { label: string; value: number; note: string }) {
  return (
    <div className="rounded-xl border border-slate-200 bg-white px-4 py-3">
      <p className="text-[11px] tracking-wide text-slate-500 uppercase">{label}</p>
      <p className="mt-1 font-mono text-lg font-semibold tabular-nums text-slate-900">{value}</p>
      <p className="mt-0.5 text-[11px] text-slate-400">{note}</p>
    </div>
  )
}

/** How each kind of difference reads on the screen. Never a severity. */
const GAP_TONE: Record<string, string> = {
  NOT_RECEIVED: 'bg-rose-50 text-rose-700 ring-rose-200',
  TEMPLATE_NOT_RETURNED: 'bg-rose-50 text-rose-700 ring-rose-200',
  SHEET_NOT_RETURNED: 'bg-rose-50 text-rose-700 ring-rose-200',
  COLUMNS_REMOVED: 'bg-amber-50 text-amber-800 ring-amber-200',
  COLUMNS_ADDED: 'bg-sky-50 text-sky-700 ring-sky-200',
  COLUMNS_REORDERED: 'bg-sky-50 text-sky-700 ring-sky-200',
  SHEET_RENAMED: 'bg-sky-50 text-sky-700 ring-sky-200',
  ARRIVED_UNASKED: 'bg-slate-100 text-slate-600 ring-slate-200',
}

const GAP_LABELS: Record<string, string> = {
  NOT_RECEIVED: 'Not received',
  TEMPLATE_NOT_RETURNED: 'Not returned',
  SHEET_NOT_RETURNED: 'Sheet not returned',
  COLUMNS_REMOVED: 'Columns removed',
  COLUMNS_ADDED: 'Columns added',
  COLUMNS_REORDERED: 'Columns reordered',
  SHEET_RENAMED: 'Sheet renamed',
  ARRIVED_UNASKED: 'Arrived unasked',
}

function GapRow({ gap }: { gap: CompletenessGap }) {
  return (
    <li className="px-5 py-3.5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <p className="text-sm font-medium text-slate-900" dir="auto">{gap.headline}</p>
        <Chip
          label={GAP_LABELS[gap.code] ?? gap.code}
          tone={GAP_TONE[gap.code] ?? 'bg-slate-100 text-slate-600 ring-slate-200'}
        />
      </div>
      <p className="mt-1 text-xs text-slate-500" dir="auto">{gap.detail}</p>
      {gap.evidence.length ? (
        <ul className="mt-2 flex flex-wrap gap-1.5">
          {gap.evidence.map((entry, index) => (
            <li
              key={`${entry}:${index}`}
              dir="auto"
              className="rounded bg-slate-50 px-1.5 py-0.5 font-mono text-[11px] text-slate-600"
            >
              {entry}
            </li>
          ))}
        </ul>
      ) : null}
    </li>
  )
}

/**
 * The four words, and the one thing the colours must not do.
 *
 * "Needs auditor review" is the check saying it cannot decide, not a fault
 * found. Painting it the same red as Missing would have an auditor chase a
 * taxpayer over the checker's own uncertainty.
 */
const ASK_STATE_TONE: Record<AskState, string> = {
  RECEIVED: 'bg-brand-50 text-brand-700 ring-brand-200',
  MISSING: 'bg-rose-50 text-rose-700 ring-rose-200',
  INCOMPLETE: 'bg-amber-50 text-amber-800 ring-amber-200',
  NEEDS_REVIEW: 'bg-slate-100 text-slate-600 ring-slate-200',
}

function AskedRow({ item }: { item: AskedItem }) {
  return (
    <li className="px-5 py-3.5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <p className="text-sm text-slate-900" dir="auto">{item.what}</p>
        <Chip label={item.stateLabel} tone={ASK_STATE_TONE[item.state]} />
      </div>

      <p className="mt-1 text-xs text-slate-500">
        {item.sourceLabel}
        {item.origin ? ` · ${item.origin}` : ''}
        {item.documentLabel ? ` · ${item.documentLabel}` : ''}
      </p>

      {/* The words the model read it from, in the language they were written
          in. Shown because an ask nobody can trace to the email is an ask an
          auditor cannot argue with. */}
      {item.quote ? (
        <blockquote
          dir="auto"
          className="mt-2 border-l-2 border-slate-200 pl-3 text-xs text-slate-500 italic"
        >
          {item.quote}
        </blockquote>
      ) : null}

      {item.answeredBy.length ? (
        <p className="mt-1.5 text-xs text-slate-500">
          Answered by {item.answeredBy.join(', ')}.
        </p>
      ) : null}
    </li>
  )
}

/* -------------------------------------------------------------- ask review */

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

/**
 * The gate: nothing a model reads out of an email counts until this confirms it.
 *
 * A model reading an email is a proposal, not a fact about the case - it can
 * quote real words and still misread what they mean, and no amount of
 * checking a quotation against the source catches that. So every recorded
 * request letter sits here until an auditor has looked at what the model
 * made of it and confirmed, edited or dropped each line. Renders nothing once
 * there is nothing left to review, and nothing at all on a case with no
 * letters recorded.
 */
function AskedForReview({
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
      <details className="text-xs">
        <summary className="cursor-pointer text-slate-600">
          {reviewed.length} recorded email(s) reviewed and confirmed
        </summary>
        <ul className="mt-2 space-y-2">
          {reviewed.map((reading) => (
            <ReviewedLetter key={reading.correspondenceId} reading={reading} />
          ))}
        </ul>
      </details>
    )
  }

  return (
    <Panel
      title={`${pending.length} recorded email(s) need your review`}
      subtitle="What a model read them as asking for. Nothing here counts in the comparison below until you confirm it, edited or as read."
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

function ReviewedLetter({ reading }: { reading: AskReading }) {
  return (
    <li className="rounded-lg border border-slate-200 bg-white px-3 py-2">
      <p className="text-xs font-medium text-slate-700" dir="auto">{reading.subject}</p>
      <p className="mt-0.5 text-[11px] text-slate-400">
        Confirmed by {reading.confirmedBy || 'an auditor'} — {reading.confirmedItems?.length ?? 0} item(s) kept.
      </p>
    </li>
  )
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
