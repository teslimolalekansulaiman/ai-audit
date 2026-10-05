/**
 * Where the taxpayer stands, inside the case.
 *
 * One strip per open request, worst first, each with the action its own rung is
 * asking for. A case carries the opening ask and every later one, so a single
 * line could not say that the original is at day 63 while the additional one
 * raised last month is at day 22 - and an auditor looking at the case needs
 * both.
 *
 * Every button here drafts, agrees or records. None of them sends anything: a
 * reminder lands in the composer and travels the approval path every other
 * letter travels.
 */

import { useCallback, useEffect, useState } from 'react'
import {
  deferResponseFlag,
  draftReminder,
  grantExtension,
  listResponseClocks,
  recordContact,
} from '../../lib/api'
import { useModalDismiss } from '../../hooks/useModalDismiss'
import type { ResponseClock } from '../../types'
import { ResponseBadge } from '../StatusBadge'
import { DecisionModal } from './DecisionModal'

interface ResponsePanelProps {
  caseId: string
  /** Bumped after anything that changes the clock, so the strip reloads. */
  refreshKey?: number
  onChanged?: () => void
}

type Dialog = 'extension' | 'contact' | 'defer' | null

/** The tone of one strip. Only the decision rung gets the loud one. */
function stripTone(clock: ResponseClock): string {
  if (clock.state === 'DECISION_DUE') return 'border-rose-200 bg-rose-50 text-rose-900'
  if (clock.actionable) return 'border-amber-200 bg-amber-50 text-amber-900'
  if (clock.state === 'SENT_DATE_UNKNOWN') return 'border-violet-200 bg-violet-50 text-violet-900'
  return 'border-slate-200 bg-white text-slate-700'
}

function outstandingPhrase(clock: ResponseClock): string {
  if (!clock.total) return 'no itemised asks recorded'
  return `${clock.outstanding} of ${clock.total} items outstanding`
}

export function ResponsePanel({ caseId, refreshKey = 0, onChanged }: ResponsePanelProps) {
  const [clocks, setClocks] = useState<ResponseClock[] | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [dialog, setDialog] = useState<Dialog>(null)
  const [target, setTarget] = useState<ResponseClock | null>(null)
  const [deciding, setDeciding] = useState<ResponseClock | null>(null)
  /**
   * The rung whose letter needs an address before it can be drafted.
   *
   * Its own state rather than a fourth entry in the `Dialog` union: every side
   * door is a date plus a note, and this is one line of free text with neither.
   */
  const [addressing, setAddressing] = useState<ResponseClock | null>(null)

  const load = useCallback(async () => {
    try {
      setClocks(await listResponseClocks(caseId))
      setError('')
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Could not load the response standard.')
    }
  }, [caseId])

  // Guarded against landing after the case has been navigated away from: the
  // reply would otherwise set state on a panel describing a different taxpayer.
  useEffect(() => {
    let live = true
    listResponseClocks(caseId)
      .then((found) => {
        if (live) setClocks(found)
      })
      .catch((reason) => {
        if (live) setError(reason instanceof Error ? reason.message : 'Could not load the response standard.')
      })
    return () => {
      live = false
    }
  }, [caseId, refreshKey])

  async function run(work: () => Promise<unknown>) {
    setBusy(true)
    setError('')
    try {
      await work()
      await load()
      onChanged?.()
      setDialog(null)
      setTarget(null)
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'That could not be done.')
    } finally {
      setBusy(false)
    }
  }

  if (!clocks) return null

  /*
   * No request is on the record, so no clock is running.
   *
   * This said nothing at all, on the reasoning that a green "on time" here
   * would be a pass on a question nobody asked - which is right about the
   * badge and wrong about the silence. An auditor whose case had a request
   * sitting in its own sent list, eighty-eight days old, read the absence as
   * the platform having no reminders at all. A case with no clock and a case
   * answered on time drew the same nothing, and that is the failure the badge
   * was being protected from, arriving by the other door.
   *
   * So: no badge, no day count, no reassurance. A line that says the clock is
   * not running and what starts it.
   */
  if (clocks.length === 0) {
    return (
      <section className="mt-4" aria-label="Response standard">
        <p className="rounded-xl border border-slate-200 bg-slate-50 px-4 py-2.5 text-xs text-slate-600">
          No request to the taxpayer is on the record, so no response clock is running and no
          reminder is due. The clock starts when a request letter is recorded as sent - from
          Correspondence, or from the letter the review composes.
        </p>
      </section>
    )
  }

  return (
    <section className="mt-4 space-y-2" aria-label="Response standard">
      {error ? (
        <p className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-sm text-rose-800">{error}</p>
      ) : null}

      {clocks.map((clock) => (
        <div
          key={clock.requestId}
          className={`flex flex-wrap items-center gap-x-3 gap-y-2 rounded-xl border px-4 py-2.5 text-sm ${stripTone(clock)}`}
        >
          <ResponseBadge clock={clock} withDays={false} />
          <span className="font-mono text-xs">{clock.requestNumber}</span>
          {clock.days === null ? (
            <span className="text-xs">{clock.reason}</span>
          ) : (
            <span className="text-xs">
              day {clock.days} · sent {clock.sentOn} · {outstandingPhrase(clock)}
              {clock.nextActionOn ? ` · next ${clock.nextActionOn}` : ''}
            </span>
          )}

          <span className="ml-auto flex flex-wrap items-center gap-2">
            {clock.state === 'DECISION_DUE' ? (
              <button type="button" className="btn-primary !bg-rose-700" onClick={() => setDeciding(clock)}>
                Open the decision
              </button>
            ) : null}
            {clock.state === 'RUNG_DUE' ? (
              <button
                type="button"
                className="btn-primary"
                disabled={busy}
                onClick={() => {
                  // A rung addressed past the correspondence cannot be drafted
                  // until somebody says where it goes, so it asks first rather
                  // than posting and reporting the refusal that comes back.
                  if (clock.needsAnAddress) setAddressing(clock)
                  else void run(() => draftReminder(caseId, clock.requestId, ''))
                }}
              >
                {/* First character only. `toLowerCase()` on the whole label
                    turned "Escalation to the CFO" into "escalation to the cfo",
                    and the acronym is the point of that label - it names the
                    person the letter goes to. */}
                Draft {clock.rungLabel.charAt(0).toLowerCase()}{clock.rungLabel.slice(1)}
              </button>
            ) : null}
            {clock.days !== null ? (
              <>
                <button
                  type="button"
                  className="btn-ghost"
                  onClick={() => {
                    setTarget(clock)
                    setDialog('extension')
                  }}
                >
                  Grant extension
                </button>
                <button
                  type="button"
                  className="btn-ghost"
                  onClick={() => {
                    setTarget(clock)
                    setDialog('contact')
                  }}
                >
                  Record contact
                </button>
                {clock.actionable ? (
                  <button
                    type="button"
                    className="btn-ghost"
                    onClick={() => {
                      setTarget(clock)
                      setDialog('defer')
                    }}
                  >
                    Not now
                  </button>
                ) : null}
              </>
            ) : null}
          </span>
        </div>
      ))}

      {dialog && target ? (
        <SideDoor
          kind={dialog}
          clock={target}
          busy={busy}
          onClose={() => {
            setDialog(null)
            setTarget(null)
          }}
          onSubmit={(body) =>
            void run(() => {
              if (dialog === 'extension') {
                return grantExtension(caseId, target.requestId, {
                  until: body.date,
                  reason: body.note,
                })
              }
              if (dialog === 'defer') {
                return deferResponseFlag(caseId, target.requestId, {
                  until: body.date,
                  reason: body.note,
                })
              }
              return recordContact(caseId, target.requestId, {
                occurredOn: body.date,
                note: body.note,
                newDate: body.newDate || null,
              })
            })
          }
        />
      ) : null}

      {addressing ? (
        <ExecutiveAddress
          clock={addressing}
          busy={busy}
          onClose={() => setAddressing(null)}
          onSubmit={(recipient) =>
            void run(async () => {
              await draftReminder(caseId, addressing.requestId, recipient)
              setAddressing(null)
            })
          }
        />
      ) : null}

      {deciding ? (
        <DecisionModal
          caseId={caseId}
          requestId={deciding.requestId}
          requestNumber={deciding.requestNumber}
          onClose={() => setDeciding(null)}
          onRecorded={() => {
            setDeciding(null)
            void load()
            onChanged?.()
          }}
        />
      ) : null}
    </section>
  )
}

/* ------------------------------------------------------ the three side doors */

const DOORS = {
  extension: {
    title: 'Grant an extension',
    blurb: 'Every rung of the standard moves by the days granted. What has already happened is kept.',
    dateLabel: 'New date to respond by',
    noteLabel: 'Reason',
    notePlaceholder: 'Agreed by telephone with the finance manager on…',
    action: 'Grant extension',
  },
  contact: {
    title: 'Record contact made',
    blurb:
      'A call or a visit, put on the file where the letters are. A date is applied only where one was actually agreed.',
    dateLabel: 'When',
    noteLabel: 'How, with whom, and what was agreed',
    notePlaceholder: 'Telephone call with …, finance manager. Registers being extracted…',
    action: 'Record contact',
  },
  defer: {
    title: 'Not now',
    blurb:
      'The flag stops interrupting until the date given. It resolves nothing: the case keeps its state and its place in the counts.',
    dateLabel: 'Remind me again on',
    noteLabel: 'Reason',
    notePlaceholder: 'Why this can wait…',
    action: 'Defer',
  },
} as const

interface SideDoorProps {
  kind: Exclude<Dialog, null>
  clock: ResponseClock
  busy: boolean
  onClose: () => void
  onSubmit: (body: { date: string; note: string; newDate: string }) => void
}

function SideDoor({ kind, clock, busy, onClose, onSubmit }: SideDoorProps) {
  const copy = DOORS[kind]
  const [date, setDate] = useState('')
  const [note, setNote] = useState('')
  const [newDate, setNewDate] = useState('')

  return (
    <div className="fixed inset-0 z-40 flex items-center justify-center bg-slate-900/40 p-4">
      <div className="w-full max-w-lg overflow-hidden rounded-xl border border-slate-200 bg-white shadow-xl">
        <header className="border-b border-slate-200 px-5 py-4">
          <h2 className="text-base font-semibold text-slate-900">{copy.title}</h2>
          <p className="mt-0.5 text-xs text-slate-500">
            {clock.requestNumber}
            {clock.days === null ? '' : ` · currently day ${clock.days}`}
          </p>
        </header>
        <div className="space-y-4 px-5 py-4">
          <p className="text-sm text-slate-600">{copy.blurb}</p>
          <label className="block">
            <span className="text-xs font-semibold tracking-wide text-slate-600 uppercase">{copy.dateLabel}</span>
            <input
              id={`side-door-date-${kind}`}
              type="date"
              value={date}
              onChange={(event) => setDate(event.target.value)}
              className="field-input mt-1"
            />
          </label>
          <label className="block">
            <span className="text-xs font-semibold tracking-wide text-slate-600 uppercase">
              {copy.noteLabel} <span className="text-rose-700">required</span>
            </span>
            <textarea
              id={`side-door-note-${kind}`}
              rows={3}
              value={note}
              onChange={(event) => setNote(event.target.value)}
              placeholder={copy.notePlaceholder}
              className="field-input mt-1"
            />
          </label>
          {kind === 'contact' ? (
            <label className="block">
              <span className="text-xs font-semibold tracking-wide text-slate-600 uppercase">
                New date, if one was agreed
              </span>
              <input
                id="side-door-new-date"
                type="date"
                value={newDate}
                onChange={(event) => setNewDate(event.target.value)}
                className="field-input mt-1"
              />
              <span className="mt-1 block text-xs text-slate-500">
                Left blank, the clock is untouched: a call that settled no date has bought no time.
              </span>
            </label>
          ) : null}
        </div>
        <footer className="flex justify-end gap-2 border-t border-slate-200 bg-slate-50 px-5 py-3">
          <button type="button" className="btn-ghost" onClick={onClose}>
            Cancel
          </button>
          <button
            type="button"
            className="btn-primary"
            disabled={busy || !date || !note.trim()}
            onClick={() => onSubmit({ date, note, newDate })}
          >
            {copy.action}
          </button>
        </footer>
      </div>
    </div>
  )
}

/* ------------------------------------------- the address an executive rung needs */

/**
 * Where the letter to an officer of the company goes.
 *
 * The last two rungs are addressed past the correspondence, to a finance
 * officer and then to a chief executive. This platform holds a company and an
 * audit; it does not hold either of those people, and the server refuses to
 * draft such a letter without being told. So the auditor is asked here, before
 * anything is posted, rather than being shown the refusal afterwards.
 *
 * One check, and it is the server's: that something was typed. No pattern, no
 * '@', no domain. The platform sends nothing - the auditor sends it from their
 * own mailbox - so a malformed address bounces in their own mail client within
 * seconds, while a regex that rejects a real one blocks a day-26 escalation
 * with no way to argue with it.
 */
function ExecutiveAddress({
  clock,
  busy,
  onClose,
  onSubmit,
}: {
  clock: ResponseClock
  busy: boolean
  onClose: () => void
  onSubmit: (recipient: string) => void
}) {
  const [recipient, setRecipient] = useState('')
  useModalDismiss(onClose)

  return (
    <div className="fixed inset-0 z-40 flex items-center justify-center bg-slate-900/40 p-4">
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="executive-address-title"
        className="w-full max-w-lg overflow-hidden rounded-xl border border-slate-200 bg-white shadow-xl"
      >
        <header className="border-b border-slate-200 px-5 py-4">
          <h2 id="executive-address-title" className="text-base font-semibold text-slate-900">
            {clock.rungLabel}
          </h2>
          <p className="mt-0.5 text-xs text-slate-500">
            {clock.requestNumber}
            {clock.days === null ? '' : ` · currently day ${clock.days}`}
          </p>
        </header>
        <div className="space-y-4 px-5 py-4">
          <p className="text-sm text-slate-600">
            This letter is addressed to an officer of the company rather than to the
            correspondence. The platform holds the taxpayer and the audit; it holds no address
            for that person, so the letter cannot be drafted until you give one.
          </p>
          <label className="block">
            <span className="text-xs font-semibold tracking-wide text-slate-600 uppercase">
              Where it goes <span className="text-rose-700">required</span>
            </span>
            <input
              id="executive-address"
              type="text"
              value={recipient}
              onChange={(event) => setRecipient(event.target.value)}
              placeholder="Email address, or the name and office it is addressed to"
              className="field-input mt-1"
            />
            <span className="mt-1 block text-xs text-slate-500">
              Kept on the letter, so the record says who it went to. Nothing is sent from here -
              the draft lands in the composer and you send it from your own mailbox.
            </span>
          </label>
        </div>
        <footer className="flex flex-wrap items-center justify-end gap-2 border-t border-slate-200 bg-slate-50 px-5 py-3">
          <span className="mr-auto text-xs text-slate-500">This drafts. Nothing is sent.</span>
          <button type="button" className="btn-ghost" onClick={onClose}>
            Cancel
          </button>
          <button
            type="button"
            className="btn-primary"
            disabled={busy || !recipient.trim()}
            onClick={() => onSubmit(recipient)}
          >
            Draft the letter
          </button>
        </footer>
      </div>
    </div>
  )
}
