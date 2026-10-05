/**
 * The penalty decision, set on a report that already exists.
 *
 * Nothing in this platform computes a penalty. The Law sets a ceiling, the
 * amount follows a published classification of violations, and the decision
 * belongs to a process this platform is not part of. A figure this engine
 * derived would be a number nobody is entitled to, and a number in a draft is a
 * number that gets quoted.
 *
 * So this screen asks and keeps what it is told. It proposes nothing, suggests
 * nothing, pre-selects nothing, and checks the figure against nothing - there
 * is no schedule here to check it against, and inventing a ceiling to validate
 * against would be exactly the fabrication the amount is carefully not. What it
 * does refuse is a shape that would put something self-contradictory in front
 * of a taxpayer: a penalty referred and not named, a figure with no account of
 * where it came from, or an amount sitting beside "not applicable".
 *
 * It used to stand in front of drafting, and that was the wrong order: the
 * penalty is the last thing an auditor settles, so a screen that withheld the
 * report until they chose got a position picked to make it stop asking. Now the
 * report drafts with "to be determined" on its face and this opens from the
 * penalty panel when there is something to settle - which also means every
 * combination it refuses here is one the auditor is actively setting, not one
 * standing between them and a document.
 *
 * Saving redrafts, because `draft()` writes whatever it is given onto the new
 * row and never reads the superseded one.
 */

import { useState } from 'react'
import { sar } from '../../investigation/display'
import { formatDay } from '../../lib/format'
import type { AuditReport, Determination } from '../../investigation/types'
import type { PenaltyPosition } from '../../types'
import { useModalDismiss } from '../../hooks/useModalDismiss'

export interface PenaltyDecision {
  position: PenaltyPosition
  /** A string, never a number: the column is Numeric(18,2). */
  amount: string | null
  reason: string
}

/**
 * The same three answers the determination screen offers, worded as the server
 * words them. The sentence it puts on a withheld penalty field quotes its own
 * label, and a screen calling the position something else would show the auditor
 * a complaint about an option they cannot see.
 */
const POSITIONS: { value: PenaltyPosition; label: string; why: string }[] = [
  {
    value: 'NOT_APPLICABLE',
    label: 'Not applicable',
    why: 'Nothing in this audit raises a penalty.',
  },
  {
    value: 'TO_BE_DETERMINED',
    label: 'To be determined',
    why: 'A real answer, not a missing one: the point is open and the report says so.',
  },
  {
    value: 'REFERRED',
    label: 'Referred for penalty',
    why: 'Names the amount and the reason it was set at that amount.',
  },
]

/** Digits with at most two decimals. Not a judgement about the figure - a
 *  statement about what the column can carry. Postgres would round a third
 *  decimal silently, and the report would state an amount nobody typed. */
const WELL_FORMED = /^\d{1,16}(\.\d{1,2})?$/

/**
 * Whether `sar` can print this figure back without changing it.
 *
 * `sar` goes through `Number`, which is exact only to about sixteen
 * significant digits, and the column holds eighteen. Checked by round-tripping
 * rather than against a digit count: the bound is what the float actually does,
 * not what a constant here guesses it does, and printing a figure different
 * from the one typed is worse than printing none.
 */
function printsBack(value: string): boolean {
  const [whole, fraction = ''] = value.split('.')
  const normalised = `${whole.replace(/^0+(?=\d)/, '')}.${fraction.padEnd(2, '0')}`
  return Number(value).toFixed(2) === normalised
}

/**
 * Every shape that cannot be stated on a document, said in place.
 *
 * Mirrors `check_penalty` exactly and adds nothing about the figure itself.
 * Nothing here can cost the auditor a report - the server drafts either way and
 * withholds the penalty from the page, carrying these same sentences onto the
 * field. What this does is catch an incomplete answer at the moment somebody is
 * deliberately giving one, which is the only moment they can finish it; a
 * disabled button with no sentence beside it is a dead end.
 */
function complain(decision: PenaltyDecision | null): { amount: string; reason: string } {
  const complaint = { amount: '', reason: '' }
  if (decision === null) return complaint
  const amount = decision.amount?.trim() ?? ''

  if (decision.position === 'REFERRED') {
    if (!amount) {
      complaint.amount = 'A referred penalty needs the amount. The report would otherwise say one was referred and name none.'
    } else if (!WELL_FORMED.test(amount)) {
      complaint.amount = 'Digits, and at most two decimal places. No currency symbol and no thousands separators.'
    } else if (Number(amount) <= 0) {
      complaint.amount = 'A referred penalty needs an amount above zero.'
    }
    if (!decision.reason.trim()) {
      complaint.reason =
        'A penalty needs the reason it was set at that amount. It is your characterisation, and a figure in a report with nothing behind it reads as the platform’s.'
    }
    return complaint
  }

  if (amount) {
    const label = POSITIONS.find((item) => item.value === decision.position)?.label ?? ''
    complaint.amount = `An amount was given with the position ‘${label}’. Either refer the penalty or clear the amount - a figure beside that sentence contradicts it.`
  }
  return complaint
}

export function PenaltyModal({
  report,
  determinations,
  busy,
  error,
  onClose,
  onGenerate,
}: {
  /**
   * The version being replaced, or null for the first one. On a redraft the
   * boxes open carrying what the current version states, because a redraft
   * that started blank would lose the figure in one click. Showing what is
   * already on the record is showing the file, not deciding quietly.
   */
  report: AuditReport | null
  /** Positions already recorded on this case. Shown; never selected from. */
  determinations: Determination[]
  busy: boolean
  /** Whatever the server said, where it refused. */
  error: string | null
  onClose: () => void
  onGenerate: (decision: PenaltyDecision) => void
}) {
  const [position, setPosition] = useState<PenaltyPosition | null>(report?.penaltyPosition ?? null)
  const [amount, setAmount] = useState(report?.penaltyAmount ?? '')
  const [reason, setReason] = useState(report?.penaltyReason ?? '')
  useModalDismiss(onClose)

  const decision: PenaltyDecision | null =
    position === null ? null : { position, amount: amount.trim() || null, reason }
  const complaint = complain(decision)
  const blocked = position === null || Boolean(complaint.amount) || Boolean(complaint.reason)

  // Shown only after a position is chosen, so it reads as a consequence of the
  // choice rather than a nudge before it. It never blocks: the two are
  // different questions at different scopes and can both be true.
  const disagreeing = determinations.filter(
    (row) => position !== null && row.penaltyPosition !== position,
  )

  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-slate-900/50 p-4 backdrop-blur-sm">
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="penalty-title"
        className="my-8 w-full max-w-2xl overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-2xl"
      >
        <header className="border-b border-slate-200 px-6 py-5">
          <h2 id="penalty-title" className="text-lg font-semibold text-slate-900">
            The penalty on this report
          </h2>
          <p className="mt-0.5 text-sm text-slate-600">
            {report
              ? `Version ${report.version + 1} will state this. It opens carrying what version ${
                  report.version} says, and states that unless you change it.`
              : 'Set before the report is generated, and carried on the version it produces.'}
          </p>
        </header>

        <div className="space-y-6 px-6 py-5">
          <p className="rounded-lg border border-slate-200 bg-slate-50 px-4 py-3 text-sm text-slate-600">
            This platform computes no penalty, proposes none, and holds no schedule to check one
            against. What goes on the report is what you type here, labelled as yours.
          </p>

          <Recorded rows={determinations} />

          <fieldset>
            <legend className="text-xs font-semibold tracking-wide text-slate-600 uppercase">
              {/* Not required to draft. One of the three is always in force -
                  "to be determined" until somebody says otherwise - so this
                  sets it rather than demanding it. */}
              Position
            </legend>
            <div className="mt-2 space-y-2">
              {POSITIONS.map((option) => (
                <label key={option.value} className="flex gap-2 py-1.5 text-sm">
                  <input
                    type="radio"
                    // Not `penalty-position`: the determination screen's group
                    // has that name, and two groups sharing one would couple
                    // them if a screen ever showed both.
                    name="report-penalty-position"
                    className="mt-1"
                    checked={position === option.value}
                    onChange={() => setPosition(option.value)}
                  />
                  <span>
                    <span className="font-medium text-slate-900">{option.label}</span>
                    <span className="mt-0.5 block text-xs text-slate-500">{option.why}</span>
                  </span>
                </label>
              ))}
            </div>
          </fieldset>

          {/* Kept visible under every position rather than hidden when it does
              not apply. Clearing a figure the auditor typed, on their behalf
              and without saying so, is the platform editing their input. */}
          <label className="block">
            <span className="text-xs font-semibold tracking-wide text-slate-600 uppercase">
              Amount (SAR)
              {position === 'REFERRED' ? <span className="text-rose-700"> required</span> : null}
            </span>
            <input
              id="penalty-amount"
              inputMode="decimal"
              value={amount}
              onChange={(event) => setAmount(event.target.value)}
              placeholder={position === 'REFERRED' ? '50000.00' : 'Only where the penalty is referred'}
              className="field-input mt-1"
            />
            {complaint.amount ? (
              <span className="mt-1 flex items-start gap-2 text-xs text-rose-800">
                <span className="min-w-0">{complaint.amount}</span>
                {amount.trim() ? (
                  <button
                    type="button"
                    className="shrink-0 underline"
                    onClick={() => setAmount('')}
                  >
                    Clear it
                  </button>
                ) : null}
              </span>
            ) : (
              <ReadBack value={amount} />
            )}
          </label>

          <label className="block">
            <span className="text-xs font-semibold tracking-wide text-slate-600 uppercase">
              Why it was set at that amount
              {position === 'REFERRED' ? <span className="text-rose-700"> required</span> : null}
            </span>
            <textarea
              id="penalty-reason"
              rows={3}
              value={reason}
              onChange={(event) => setReason(event.target.value)}
              placeholder="Records not produced despite five letters; assessment raised on available information…"
              className="field-input mt-1"
            />
            {complaint.reason ? (
              <span className="mt-1 block text-xs text-rose-800">{complaint.reason}</span>
            ) : (
              <span className="mt-1 block text-xs text-slate-500">
                Reproduced on the report in your words. Nothing here reads it beyond whether there
                is one.
              </span>
            )}
          </label>

          {disagreeing.length ? (
            <p className="rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-xs text-amber-900">
              {disagreeing.length === 1 ? 'A decision' : `${disagreeing.length} decisions`} recorded
              on this case {disagreeing.length === 1 ? 'takes' : 'take'} a different position, and
              the report prints {disagreeing.length === 1 ? 'it' : 'them'} in its own section. Both
              can be true - the decisions are about single unanswered requests and this is about the
              audit - but the document will carry both sentences.
            </p>
          ) : null}
        </div>

        <footer className="space-y-3 border-t border-slate-200 bg-slate-50 px-6 py-4">
          {error ? <p className="text-sm text-rose-800">{error}</p> : null}
          <div className="flex flex-wrap items-center justify-end gap-2">
            <span className="mr-auto text-xs text-slate-500">
              Nothing is pre-selected, and no figure is proposed or checked.
            </span>
            <button type="button" className="btn-ghost" onClick={onClose}>
              Cancel
            </button>
            <button
              type="button"
              className="btn-primary"
              disabled={busy || blocked}
              onClick={() => decision && onGenerate(decision)}
            >
              {busy ? 'Working…' : report ? 'Redraft the report' : 'Generate the report'}
            </button>
          </div>
        </footer>
      </div>
    </div>
  )
}

/** The grouped reading of what was typed, to catch the extra zero. */
function ReadBack({ value }: { value: string }) {
  const trimmed = value.trim()
  if (!trimmed || !WELL_FORMED.test(trimmed) || !printsBack(trimmed)) return null
  return <span className="mt-1 block text-xs text-slate-500">Reads as SAR {sar(trimmed)}.</span>
}

/**
 * What the case already says about a penalty, before anything is chosen.
 *
 * Shown rather than acted on. The report prints these positions in its own
 * section whatever is chosen here, so an auditor whose choice contradicts one
 * should find that out on this screen rather than from a reviewer. Selecting
 * from them would be wrong twice over: a default is the system deciding
 * quietly, and they answer a narrower question - one unanswered request, not
 * the audit.
 */
function Recorded({ rows }: { rows: Determination[] }) {
  return (
    <div className="rounded-lg border border-slate-200 px-4 py-3">
      <p className="text-xs font-semibold tracking-wide text-slate-600 uppercase">
        Positions already recorded on this case
      </p>
      {rows.length === 0 ? (
        <p className="mt-1 text-xs text-slate-500">
          None. No decision on an unanswered request has been recorded, which is a fact about the
          case rather than a reason to choose any particular answer below.
        </p>
      ) : (
        <ul className="mt-2 space-y-1 text-xs text-slate-600">
          {rows.map((row) => (
            <li key={row.id}>
              <span className="font-medium text-slate-900">{row.penaltyPositionLabel}</span>
              {row.penaltyLimbLabel ? ` - ${row.penaltyLimbLabel}` : ''} · recorded{' '}
              {formatDay(row.decidedAt)}
              {row.decidedBy ? ` by ${row.decidedBy}` : ''}
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
