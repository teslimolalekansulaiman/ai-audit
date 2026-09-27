import { useEffect, useState } from 'react'
import { investigationApi } from '../../investigation/api'
import type {
  AskedItem, ReplyNote, ReplyReading, ReplyReadingItem, ReplyStance,
} from '../../investigation/types'
import { Chip, Notice, Panel } from './primitives'

/**
 * What the taxpayer wrote back, and what it says about what we asked for.
 *
 * Half of the completeness question was never being asked. A taxpayer answers a
 * request in prose as often as in files - explaining a movement, saying a record
 * is not held, mentioning that the accounting system changed mid-period - and
 * none of it reached a comparison of documents against documents.
 *
 * The work is split across two screens on purpose, and the split is the flow an
 * auditor actually follows. Recording the reply belongs beside the files it
 * arrived with, on Received documents: attach what came, paste what came with
 * it. Reviewing what a model made of it belongs on Completeness, next to the
 * answers it changes.
 *
 * Three rules the screens have to make visible.
 *
 * A model reading a reply is a proposal. It can quote the taxpayer perfectly and
 * still attach the words to the wrong ask, so nothing counts until an auditor
 * confirms it.
 *
 * A reply never fills a missing document. "The bank statements are attached" is
 * a statement the taxpayer made; whether the file is on the case is a question
 * about the file. The words appear on the row, and the row stays outstanding.
 *
 * And a note settles nothing at all. Something raised in passing that answers no
 * request - a branch sold, records destroyed, a bookkeeper who has left - is
 * worth more to an auditor than most of the ledger, and it is still only a
 * reason to look.
 */

/* ------------------------------------------------- recording one, on Received */

/**
 * The paste box. Two fields, because a third would be one nobody fills in.
 *
 * Who it came from was here and is gone: the case knows the taxpayer, the
 * auditor knows who they emailed, and a box asking them to type it again is the
 * kind of field that makes a screen feel like paperwork.
 */
export function RecordTaxpayerReply({
  caseId,
  onRecorded,
}: {
  caseId: string
  onRecorded: () => void
}) {
  const [subject, setSubject] = useState('')
  const [body, setBody] = useState('')
  const [busy, setBusy] = useState(false)
  const [done, setDone] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function save() {
    setBusy(true); setError(null)
    try {
      await investigationApi.recordReply(caseId, { subject, body })
      setSubject(''); setBody(''); setDone(true)
      onRecorded()
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not record the reply.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <Panel
      title="What the taxpayer sent back with them"
      subtitle="Paste their reply exactly as it arrived, in whatever language it came in. It is read against what you asked for — you confirm that reading under Completeness."
    >
      <div className="space-y-2.5 px-5 py-4">
        <input
          value={subject}
          onChange={(event) => { setSubject(event.target.value); setDone(false) }}
          placeholder="Subject line"
          dir="auto"
          className="field-input py-1.5 text-xs"
        />
        <textarea
          value={body}
          onChange={(event) => { setBody(event.target.value); setDone(false) }}
          placeholder="Paste the body of their reply here — an explanation, a refusal, a promise to send something later, or anything else they mention."
          dir="auto"
          rows={7}
          className="field-input text-xs"
        />
        <div className="flex flex-wrap items-center gap-3">
          <button
            type="button"
            className="btn-primary py-1 text-xs"
            disabled={busy || !body.trim()}
            onClick={() => void save()}
          >
            {busy ? 'Recording and reading…' : 'Record and read it'}
          </button>
          <span className="text-[11px] text-slate-500">
            {done
              ? 'Recorded — review the reading under Completeness.'
              : 'Files that came with it go in above.'}
          </span>
        </div>
        {error ? <p className="text-xs text-rose-600">{error}</p> : null}
      </div>
    </Panel>
  )
}

/* ------------------------------------------- reviewing them, on Completeness */

/**
 * The four stances, and the one thing the colours must not do.
 *
 * None of them is a verdict. "Says it is not being provided" is what the
 * taxpayer wrote, not a finding that they are obstructing, so it is amber rather
 * than red - an auditor reading it has to decide whether it is a lost record or
 * a refusal, and the screen must not decide first.
 */
const STANCE_TONE: Record<ReplyStance, string> = {
  ANSWERED: 'bg-brand-50 text-brand-700 ring-brand-200',
  SENDING: 'bg-sky-50 text-sky-700 ring-sky-200',
  WITHHELD: 'bg-amber-50 text-amber-800 ring-amber-200',
  ADDRESSED: 'bg-slate-100 text-slate-600 ring-slate-200',
}

/** One line under review: kept or dropped, and nothing else to decide.
 *
 *  There was a stance picker on every row. It is gone. The stance changes one
 *  thing - whether an ask no document answers can be settled - and an auditor
 *  who disagrees with the model's reading drops the line, which is one decision
 *  per row instead of two. A screen that asks for a judgement per field is a
 *  screen that gets clicked through. */
interface Kept<T> {
  value: T
  kept: boolean
}

export function ReplyReview({
  caseId,
  asked,
  onChanged,
}: {
  caseId: string
  /** The asks as the ledger shows them, so a reading is shown against the row
   *  it points at rather than against a key nobody reads. */
  asked: AskedItem[]
  onChanged: () => void
}) {
  const [readings, setReadings] = useState<ReplyReading[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [reload, setReload] = useState(0)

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

  if (error) return <Notice tone="warn">{error}</Notice>
  if (!readings || readings.length === 0) return null

  const pending = readings.filter((reading) => !reading.confirmed)
  if (pending.length === 0) return null

  return (
    <Panel
      title={`${pending.length} reply(ies) from the taxpayer need your review`}
      subtitle="What a model read them as saying. Nothing here counts in the answers above until you confirm it."
    >
      <div className="space-y-4 px-5 py-4">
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
      </div>
    </Panel>
  )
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
  // Ticked unless the case has already moved past the line. A promise to send
  // a file that is now on the case is not an answer waiting to be accepted, and
  // pre-accepting it asks the auditor to notice and reject rather than to read.
  const [items, setItems] = useState<Kept<ReplyReadingItem>[]>(
    () => reading.proposedItems.map((value) => ({ value, kept: !value.overtaken })),
  )
  const [notes, setNotes] = useState<Kept<ReplyNote>[]>(
    () => reading.proposedNotes.map((value) => ({ value, kept: true })),
  )
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const label = (key: string) => asked.find((item) => item.key === key)?.what ?? key
  const toggle = <T,>(set: (fn: (c: Kept<T>[]) => Kept<T>[]) => void, index: number) => {
    set((current) => current.map((row, i) => (i === index ? { ...row, kept: !row.kept } : row)))
  }

  async function act(run: () => Promise<unknown>, then: () => void) {
    setBusy(true); setError(null)
    try { await run(); then() }
    catch (cause) { setError(cause instanceof Error ? cause.message : 'That did not work.') }
    finally { setBusy(false) }
  }

  const confirm = () => act(
    () => investigationApi.confirmReply(caseId, reading.correspondenceId, {
      items: items.filter((row) => row.kept).map((row) => ({
        ask: row.value.ask, stance: row.value.stance, quote: row.value.quote,
      })),
      notes: notes.filter((row) => row.kept).map((row) => ({
        note: row.value.note, quote: row.value.quote,
      })),
      confirmed_by: 'Auditor',
    }),
    onConfirmed,
  )

  const reread = () => act(
    async () => {
      const fresh = await investigationApi.rereadReply(caseId, reading.correspondenceId)
      setItems(fresh.proposedItems.map((value) => ({ value, kept: !value.overtaken })))
      setNotes(fresh.proposedNotes.map((value) => ({ value, kept: true })))
    },
    onReread,
  )

  const nothing = items.length === 0 && notes.length === 0

  return (
    <div className="rounded-lg border border-amber-200 bg-amber-50/60 px-4 py-3">
      <p className="text-sm font-medium text-slate-900" dir="auto">
        {reading.subject || 'Reply from the taxpayer'}
      </p>

      {!reading.read ? (
        <p className="mt-1 text-xs text-amber-900">{reading.reason || 'The reply could not be read.'}</p>
      ) : (
        <p className="mt-0.5 text-xs text-slate-600">
          Read as speaking to {items.length} of the things you asked for
          {notes.length ? `, and raising ${notes.length} other thing(s)` : ''}.
          {reading.discarded
            ? ` ${reading.discarded} quoted words not in the reply and were dropped.`
            : ''}
        </p>
      )}

      {items.length ? (
        <ul className="mt-3 space-y-1.5">
          {items.map((row, index) => (
            <li key={index} className="flex items-start gap-2.5 rounded border border-slate-200 bg-white px-3 py-2">
              <input
                type="checkbox"
                checked={row.kept}
                onChange={() => toggle(setItems, index)}
                className="mt-1"
                aria-label="Keep this"
              />
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-xs font-medium text-slate-800" dir="auto">
                    {label(row.value.ask)}
                  </span>
                  <Chip label={row.value.stanceLabel} tone={STANCE_TONE[row.value.stance]} />
                </div>
                <blockquote dir="auto" className="mt-1 border-l-2 border-slate-200 pl-2.5 text-[11px] text-slate-500 italic">
                  {row.value.quote}
                </blockquote>
                {row.value.overtaken ? (
                  <p className="mt-1 text-[11px] text-amber-700">{row.value.overtakenReason}</p>
                ) : null}
              </div>
            </li>
          ))}
        </ul>
      ) : null}

      {notes.length ? (
        <>
          <p className="mt-3 text-[11px] font-medium text-slate-600">
            They also mentioned — this answers nothing you asked for
          </p>
          <ul className="mt-1.5 space-y-1.5">
            {notes.map((row, index) => (
              <li key={index} className="flex items-start gap-2.5 rounded border border-slate-200 bg-white px-3 py-2">
                <input
                  type="checkbox"
                  checked={row.kept}
                  onChange={() => toggle(setNotes, index)}
                  className="mt-1"
                  aria-label="Keep this"
                />
                <div className="min-w-0 flex-1">
                  <span className="text-xs font-medium text-slate-800" dir="auto">{row.value.note}</span>
                  <blockquote dir="auto" className="mt-1 border-l-2 border-slate-200 pl-2.5 text-[11px] text-slate-500 italic">
                    {row.value.quote}
                  </blockquote>
                </div>
              </li>
            ))}
          </ul>
        </>
      ) : null}

      {nothing && reading.read ? (
        <p className="mt-3 text-xs text-slate-500">
          Nothing in this reply was read as speaking to anything on the ledger. Confirm it as it
          stands to record that, or read it again once more of what you asked for is confirmed.
        </p>
      ) : null}

      <div className="mt-3 flex flex-wrap items-center gap-3">
        <button type="button" className="btn-primary py-1 text-xs" disabled={busy} onClick={confirm}>
          {busy ? 'Saving…' : 'Confirm'}
        </button>
        <button type="button" className="btn-ghost" disabled={busy} onClick={reread}>
          Read it again
        </button>
        <button
          type="button"
          className="text-[11px] text-slate-500 underline underline-offset-2 hover:text-rose-600"
          disabled={busy}
          onClick={() => void act(
            () => investigationApi.deleteReply(caseId, reading.correspondenceId), onDeleted,
          )}
        >
          Remove
        </button>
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
