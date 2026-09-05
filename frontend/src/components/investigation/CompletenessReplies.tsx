import { useEffect, useState } from 'react'
import { investigationApi } from '../../investigation/api'
import type { AskedItem, ReplyReading, ReplyReadingItem, ReplyStance } from '../../investigation/types'
import { Chip, Notice, Panel } from './primitives'

/**
 * What the taxpayer wrote back, and what it says about the things we asked for.
 *
 * Half of this screen's question was never being asked. A taxpayer answers a
 * request in prose as often as in files - explaining a movement, saying a
 * record is not held, promising a schedule next week - and none of it reached a
 * comparison of documents against documents. So an ask like "explain the fall
 * in output tax" sat permanently grey: no file arriving proved it and no file
 * missing disproved it.
 *
 * Two rules the screen has to make visible, because both are easy to assume
 * the other way.
 *
 * A reply is read by a model, and a model reading a reply is a proposal. It can
 * quote the taxpayer perfectly and still attach the words to the wrong ask, so
 * nothing here counts until an auditor confirms it - the same gate the outbound
 * readings stand behind.
 *
 * And a reply never fills a missing document. "The bank statements are
 * attached" is a statement the taxpayer made; whether the file is on the case
 * is a question about the file. The words appear on the row, and the row stays
 * outstanding.
 */
export function TaxpayerReplies({
  caseId,
  asked,
  onChanged,
}: {
  caseId: string
  /** The asks as the ledger shows them, so a reading can be shown against the
   *  row it points at rather than against a key nobody reads. */
  asked: AskedItem[]
  onChanged: () => void
}) {
  const [readings, setReadings] = useState<ReplyReading[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [reload, setReload] = useState(0)
  const [composing, setComposing] = useState(false)

  useEffect(() => {
    let cancelled = false
    investigationApi
      .replyReview(caseId)
      .then((result) => { if (!cancelled) { setReadings(result); setError(null) } })
      .catch((cause: unknown) => {
        if (!cancelled) {
          setError(cause instanceof Error ? cause.message : 'Could not read the recorded replies.')
        }
      })
    return () => { cancelled = true }
  }, [caseId, reload])

  const refresh = () => setReload((count) => count + 1)
  const changedHere = () => { refresh(); onChanged() }

  const pending = (readings ?? []).filter((reading) => !reading.confirmed)
  const reviewed = (readings ?? []).filter((reading) => reading.confirmed)

  return (
    <Panel
      title="What the taxpayer wrote back"
      subtitle={
        readings === null
          ? 'Reading the recorded replies.'
          : readings.length === 0
            ? 'Nothing recorded yet. Paste a reply in and it is read against the asks above.'
            : `${reviewed.length} of ${readings.length} reply(ies) confirmed and counted above.`
      }
      action={
        !composing ? (
          <button type="button" className="btn-secondary py-1 text-xs" onClick={() => setComposing(true)}>
            Record a reply
          </button>
        ) : null
      }
    >
      <div className="space-y-4 px-5 py-4">
        {error ? <Notice tone="warn">{error}</Notice> : null}

        {composing ? (
          <RecordReply
            caseId={caseId}
            onRecorded={() => { setComposing(false); changedHere() }}
            onCancel={() => setComposing(false)}
          />
        ) : null}

        {pending.map((reading) => (
          <PendingReply
            key={reading.correspondenceId}
            caseId={caseId}
            reading={reading}
            asked={asked}
            onConfirmed={changedHere}
            onReread={refresh}
            onDeleted={changedHere}
          />
        ))}

        {reviewed.length ? (
          <details className="rounded-lg border border-slate-200">
            <summary className="cursor-pointer px-3 py-2 text-xs font-medium text-slate-600">
              {reviewed.length} reply(ies) reviewed and confirmed
            </summary>
            <ul className="space-y-2 border-t border-slate-100 px-3 py-2.5">
              {reviewed.map((reading) => (
                <li key={reading.correspondenceId} className="text-xs">
                  <span className="font-medium text-slate-700" dir="auto">
                    {reading.subject || 'Reply from the taxpayer'}
                  </span>
                  <span className="text-slate-400">
                    {reading.sender ? ` from ${reading.sender}` : ''} — confirmed by{' '}
                    {reading.confirmedBy || 'an auditor'}, {reading.confirmedItems?.length ?? 0} answer(s) kept.
                  </span>
                </li>
              ))}
            </ul>
          </details>
        ) : null}

        {readings !== null && readings.length === 0 && !composing ? (
          <p className="text-xs leading-relaxed text-slate-500">
            An ask that no document answers — an explanation, a confirmation — can only ever be
            settled by what the taxpayer writes. Until a reply is on the record, those asks stay
            open and this screen says so rather than passing them.
          </p>
        ) : null}
      </div>
    </Panel>
  )
}

/** The paste box. Kept verbatim, in whatever language it was written in. */
function RecordReply({
  caseId,
  onRecorded,
  onCancel,
}: {
  caseId: string
  onRecorded: () => void
  onCancel: () => void
}) {
  const [subject, setSubject] = useState('')
  const [sender, setSender] = useState('')
  const [body, setBody] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function save() {
    setBusy(true); setError(null)
    try {
      await investigationApi.recordReply(caseId, { subject, body, sender })
      onRecorded()
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not record the reply.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="rounded-lg border border-slate-200 bg-slate-50/60 px-4 py-3">
      <p className="text-sm font-medium text-slate-900">Paste the taxpayer's reply</p>
      <p className="mt-0.5 text-xs text-slate-500">
        Kept exactly as written, in whatever language it came in. Any files that came with it go in
        through Documents, where they are read — this is for the words.
      </p>

      <div className="mt-3 grid gap-2 sm:grid-cols-2">
        <input
          value={subject}
          onChange={(event) => setSubject(event.target.value)}
          placeholder="Subject line"
          dir="auto"
          className="field-input py-1.5 text-xs"
        />
        <input
          value={sender}
          onChange={(event) => setSender(event.target.value)}
          placeholder="Who it came from"
          dir="auto"
          className="field-input py-1.5 text-xs"
        />
      </div>
      <textarea
        value={body}
        onChange={(event) => setBody(event.target.value)}
        placeholder="Paste the body of the reply here"
        dir="auto"
        rows={8}
        className="field-input mt-2 text-xs"
      />

      <div className="mt-3 flex flex-wrap items-center gap-2">
        <button
          type="button"
          className="btn-primary py-1 text-xs"
          disabled={busy || !body.trim()}
          onClick={() => void save()}
        >
          {busy ? 'Recording and reading…' : 'Record and read it'}
        </button>
        <button type="button" className="btn-secondary py-1 text-xs" disabled={busy} onClick={onCancel}>
          Cancel
        </button>
      </div>
      {error ? <p className="mt-1.5 text-xs text-rose-600">{error}</p> : null}
    </div>
  )
}

/**
 * The four stances, and the one thing the colours must not do.
 *
 * None of them is a verdict. "Says it is not being provided" is what the
 * taxpayer wrote, not a finding that they are obstructing, so it is amber
 * rather than red — an auditor reading it has to decide whether it is a lost
 * record or a refusal, and the screen must not decide first.
 */
const STANCE_TONE: Record<ReplyStance, string> = {
  ANSWERED: 'bg-brand-50 text-brand-700 ring-brand-200',
  SENDING: 'bg-sky-50 text-sky-700 ring-sky-200',
  WITHHELD: 'bg-amber-50 text-amber-800 ring-amber-200',
  ADDRESSED: 'bg-slate-100 text-slate-600 ring-slate-200',
}

const STANCES: { value: ReplyStance; label: string }[] = [
  { value: 'ANSWERED', label: 'Answered in the reply' },
  { value: 'SENDING', label: 'Says it is being sent' },
  { value: 'WITHHELD', label: 'Says it is not being provided' },
  { value: 'ADDRESSED', label: 'Mentioned in the reply' },
]

interface DraftAnswer {
  ask: string
  stance: ReplyStance
  quote: string
  kept: boolean
}

function draftFrom(item: ReplyReadingItem): DraftAnswer {
  return { ask: item.ask, stance: item.stance, quote: item.quote, kept: true }
}

function PendingReply({
  caseId,
  reading,
  asked,
  onConfirmed,
  onReread,
  onDeleted,
}: {
  caseId: string
  reading: ReplyReading
  asked: AskedItem[]
  onConfirmed: () => void
  onReread: () => void
  onDeleted: () => void
}) {
  const [items, setItems] = useState<DraftAnswer[]>(() => reading.proposedItems.map(draftFrom))
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const label = (key: string) => asked.find((item) => item.key === key)?.what ?? key

  const update = (index: number, patch: Partial<DraftAnswer>) => {
    setItems((current) => current.map((item, i) => (i === index ? { ...item, ...patch } : item)))
  }

  async function confirm() {
    setBusy(true); setError(null)
    try {
      await investigationApi.confirmReply(caseId, reading.correspondenceId, {
        items: items
          .filter((item) => item.kept && item.ask)
          .map((item) => ({ ask: item.ask, stance: item.stance, quote: item.quote })),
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
      const fresh = await investigationApi.rereadReply(caseId, reading.correspondenceId)
      setItems(fresh.proposedItems.map(draftFrom))
      onReread()
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not read the reply again.')
    } finally {
      setBusy(false)
    }
  }

  async function remove() {
    setBusy(true); setError(null)
    try {
      await investigationApi.deleteReply(caseId, reading.correspondenceId)
      onDeleted()
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not remove the reply.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="rounded-lg border border-amber-200 bg-amber-50/60 px-4 py-3">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <p className="text-sm font-medium text-slate-900" dir="auto">
            {reading.subject || 'Reply from the taxpayer'}
          </p>
          {reading.sender ? (
            <p className="text-[11px] text-slate-500" dir="auto">from {reading.sender}</p>
          ) : null}
        </div>
        <div className="flex gap-2">
          <button type="button" className="btn-secondary py-0.5 text-[11px]" disabled={busy} onClick={() => void reread()}>
            Read it again
          </button>
          <button type="button" className="btn-secondary py-0.5 text-[11px]" disabled={busy} onClick={() => void remove()}>
            Remove
          </button>
        </div>
      </div>

      {!reading.read ? (
        <p className="mt-1 text-xs text-amber-900">{reading.reason || 'The reply could not be read.'}</p>
      ) : (
        <p className="mt-1 text-xs text-slate-600">
          Read as speaking to {reading.proposedItems.length} of the things you asked for.
          {reading.discarded ? ` ${reading.discarded} more quoted words not in the reply and were dropped.` : ''}
          {reading.unmatched ? ` ${reading.unmatched} named something nobody asked for.` : ''}
        </p>
      )}

      {items.length ? (
        <ul className="mt-3 space-y-2">
          {items.map((item, index) => (
            <li key={index} className="flex items-start gap-2 rounded border border-slate-200 bg-white px-2.5 py-2">
              <input
                type="checkbox"
                checked={item.kept}
                onChange={(event) => update(index, { kept: event.target.checked })}
                className="mt-1.5"
                aria-label="Keep this answer"
              />
              <div className="min-w-0 flex-1 space-y-1.5">
                <p className="text-xs font-medium text-slate-800" dir="auto">{label(item.ask)}</p>
                <blockquote dir="auto" className="border-l-2 border-slate-200 pl-2 text-[11px] text-slate-500 italic">
                  {item.quote}
                </blockquote>
                <select
                  value={item.stance}
                  onChange={(event) => update(index, { stance: event.target.value as ReplyStance })}
                  className="field-input w-auto py-1 text-[11px]"
                >
                  {STANCES.map((option) => (
                    <option key={option.value} value={option.value}>{option.label}</option>
                  ))}
                </select>
              </div>
            </li>
          ))}
        </ul>
      ) : (
        <p className="mt-3 text-xs text-slate-500">
          Nothing in this reply was read as speaking to anything on the ledger. Confirm it as it
          stands to record that, or read it again once more of what you asked for is confirmed.
        </p>
      )}

      <div className="mt-3 flex flex-wrap items-center gap-2">
        <button type="button" className="btn-primary py-1 text-xs" disabled={busy} onClick={() => void confirm()}>
          {busy ? 'Saving…' : 'Confirm this reading'}
        </button>
        <span className="text-[11px] text-slate-500">
          Nothing here reaches the answers above until you do.
        </span>
      </div>
      {error ? <p className="mt-1.5 text-xs text-rose-600">{error}</p> : null}
    </div>
  )
}

/** One confirmed answer, as it appears on the ask's own row. */
export function ReplyLine({ stance, stanceLabel, quote, letter }: {
  stance: ReplyStance
  stanceLabel: string
  quote: string
  letter: string
}) {
  return (
    <div className="mt-2">
      <div className="flex flex-wrap items-center gap-2">
        <Chip label={stanceLabel} tone={STANCE_TONE[stance]} />
        {letter ? <span className="text-[11px] text-slate-400" dir="auto">{letter}</span> : null}
      </div>
      <blockquote dir="auto" className="mt-1 border-l-2 border-slate-200 pl-3 text-xs text-slate-500 italic">
        {quote}
      </blockquote>
    </div>
  )
}
