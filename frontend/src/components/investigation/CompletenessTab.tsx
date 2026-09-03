import { useEffect, useState } from 'react'
import { investigationApi } from '../../investigation/api'
import type { AskedItem, AskState, CompletenessGap, CompletenessView } from '../../investigation/types'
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
export function CompletenessTab({ caseId }: { caseId: string }) {
  const [view, setView] = useState<CompletenessView | null>(null)
  const [error, setError] = useState<string | null>(null)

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
  }, [caseId])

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
  const unread = basis.lettersRecorded - basis.lettersRead
  return (
    <div className="space-y-2">
      <div className="grid gap-3 sm:grid-cols-4">
        <Count label="Emails recorded" value={basis.lettersRecorded} note={`${basis.lettersRead} read`} />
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

      {unread > 0 && basis.lettersReason ? (
        <Notice tone="warn">
          <span className="font-medium">
            {unread} of {basis.lettersRecorded} recorded email(s) were not read.
          </span>{' '}
          {basis.lettersReason}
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
