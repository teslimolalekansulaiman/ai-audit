/**
 * Settling which purchases have to be looked at before their input tax is allowed.
 *
 * The check that exists to do this held seven English words. Run over a
 * school's purchase register written in Arabic it matched none of them and
 * reported a clean pass over seventy-eight rows — on a file where thirty-nine
 * of them carried a quarter of the refund being claimed, on gifts, an Eid
 * ice-cream cart, an end-of-year cake and kindergarten trip tickets.
 *
 * A list of words can offer a cheap yes and has no no, so the judgement moved
 * here: read once per distinct description, in whatever language the register
 * is written in, and settled by the person who will have to defend it. Until
 * then the check reports how much of the register nothing could classify,
 * which is honest and is not an answer.
 *
 * What it will not do is conclude. Whether a line is deductible is the
 * auditor's, on the invoice and the contract — employee medical insurance in
 * particular is very likely recoverable. This says which lines are worth the
 * afternoon, ordered by what rides on them.
 */

import { useCallback, useEffect, useMemo, useState } from 'react'
import { investigationApi } from '../../investigation/api'
import { sar } from '../../investigation/display'
import type { PurchasesView, PurchaseWording, ReceiptsLastRead } from '../../investigation/types'
import { Chip, Notice, Panel } from './primitives'

/** What each answer means here, in the auditor's terms rather than the enum's. */
const LABELS: Record<string, string> = {
  ENGAGES: 'Worth looking at',
  NOT_ENGAGED: 'Ordinary business input',
  EXCLUDED: 'Ordinary business input',
  UNCLEAR: 'Could not tell',
  '': 'Not read',
}

const TONES: Record<string, string> = {
  ENGAGES: 'bg-amber-50 text-amber-800 ring-amber-200',
  NOT_ENGAGED: 'bg-slate-100 text-slate-600 ring-slate-200',
  EXCLUDED: 'bg-slate-100 text-slate-600 ring-slate-200',
  UNCLEAR: 'bg-violet-50 text-violet-700 ring-violet-200',
  '': 'bg-amber-50 text-amber-800 ring-amber-200',
}

const CHOICES: { value: string; label: string }[] = [
  { value: 'ENGAGES', label: 'Worth looking at' },
  { value: 'NOT_ENGAGED', label: 'Ordinary business input' },
  { value: 'UNCLEAR', label: 'Could not tell' },
]

export function PurchasesReview({ caseId, onSettled }: { caseId: string; onSettled?: () => void }) {
  const [view, setView] = useState<PurchasesView | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  /** Whether a reading is in flight. Its own state, because "nothing has read
   *  these yet" and "something is reading them right now" are different
   *  sentences and the panel used to show neither - it showed nothing at all,
   *  for as long as the model took. */
  const [reading, setReading] = useState(false)

  const load = useCallback(
    () =>
      investigationApi.purchases(caseId)
        .then(setView)
        .catch((cause: unknown) =>
          setError(cause instanceof Error ? cause.message : 'Could not load the purchase readings.'),
        ),
    [caseId],
  )

  useEffect(() => { void load() }, [load])

  // Draw first, then ask for a reading. Opening the screen still triggers it -
  // a review panel with a button to fill it is a worse version of the same
  // trip - but the panel no longer waits on a model to appear at all.
  useEffect(() => {
    if (view === null || view.unread === 0 || reading) return
    setReading(true)
    investigationApi.readPurchases(caseId)
      .then(setView)
      .catch(() => { /* the view carries the reason; the panel is already drawn */ })
      .finally(() => setReading(false))
    // Deliberately keyed on the case, not on the view: a reading that answered
    // nothing must not trigger a second one on the view it just returned.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [caseId, view !== null])

  const pending = useMemo(
    () => (view?.wordings ?? []).filter((row) => row.label && !row.confirmed),
    [view],
  )

  async function run(work: () => Promise<unknown>) {
    setBusy(true)
    setError(null)
    try {
      await work()
      load()
      onSettled?.()
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'That did not save.')
    } finally {
      setBusy(false)
    }
  }

  if (!view) return error ? <Notice tone="warn">{error}</Notice> : null

  // No register, no panel. The check on the other screen already says it could
  // not run and why, and an empty panel here would be the same sentence twice.
  if (view.wordings.length === 0) return null

  return (
    <Panel
      title="What was bought"
      subtitle="Which purchases have to be looked at before their input tax is allowed"
      action={
        pending.length > 0 ? (
          <button
            type="button"
            disabled={busy}
            onClick={() => run(() => investigationApi.confirmPurchases(caseId, pending.map((r) => r.key)))}
            className="btn-primary"
          >
            Agree all {pending.length}
          </button>
        ) : null
      }
    >
      {error ? <Notice tone="warn">{error}</Notice> : null}

      {/* What the check can and cannot speak to, said before the rows. This is
          the count the old version never had: it reported a pass over a
          register it had read none of. */}
      <div className="flex flex-wrap items-center gap-2 text-xs text-slate-500">
        <span>{view.wordings.length} distinct description(s)</span>
        {/*
          Everything unsettled, under one number. It used to count only the
          ones a model had read and the auditor had not agreed, so a register
          nothing had read reported nobody waiting on anything - and the chip
          that did appear said "N the check cannot speak to", which reads as a
          limitation of the file. It is not. Unread and read-but-unagreed are
          two states of one thing: a decision this check needs and does not
          have, and the person it needs it from is the one reading this.
        */}
        {view.notClassified > 0 ? (
          <Chip label={`${view.notClassified} awaiting you`} tone={TONES.UNCLEAR} />
        ) : (
          <Chip label="All settled" tone={TONES.NOT_ENGAGED} />
        )}
        {reading ? <Chip label="reading them now" tone={TONES['']} /> : null}
      </div>

      {view.notClassified > 0 ? (
        <p className="text-[11px] leading-relaxed text-slate-500">
          Until these are settled, the check that looks for expenditure whose deductibility has to
          be established reports them as unclassified rather than as clean.
        </p>
      ) : null}

      {view.unread > 0 && !reading ? <WhyUnread last={view.lastRead} /> : null}

      <ul className="divide-y divide-slate-100">
        {view.wordings.map((row) => (
          <Description
            key={row.key}
            row={row}
            busy={busy}
            onLabel={(label) => run(() => investigationApi.labelPurchase(caseId, row.key, label))}
            onAgree={() => run(() => investigationApi.confirmPurchases(caseId, [row.key]))}
          />
        ))}
      </ul>
    </Panel>
  )
}

/**
 * The reason a description has no reading against it.
 *
 * Three of the four are not faults and the fourth is a fault in the
 * installation rather than in the file. What matters is that the check does not
 * quietly pass while this says nothing — it reports its own reach either way.
 */
function WhyUnread({ last }: { last: ReceiptsLastRead | null }) {
  if (last === null) {
    return (
      <p className="text-[11px] leading-relaxed text-slate-500">
        Nothing has read these yet. Opening this panel asks for a reading, so they should fill
        in shortly — if they do not, the reason will be here.
      </p>
    )
  }
  const wrong = last.outcome === 'NO_MODEL' || last.outcome === 'FAILED'
  if (!last.reason) return null
  return wrong ? (
    <Notice tone="warn">{last.reason}</Notice>
  ) : (
    <p className="text-[11px] leading-relaxed text-slate-500">{last.reason}</p>
  )
}

function Description({
  row, busy, onLabel, onAgree,
}: {
  row: PurchaseWording
  busy: boolean
  onLabel: (label: string) => void
  onAgree: () => void
}) {
  return (
    <li className="py-3">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 flex-1">
          {/* Quoted as the register writes it, in whatever language it writes it. */}
          <p className="text-sm break-words text-slate-800" dir="auto">{row.wording}</p>
          <p className="mt-0.5 text-[11px] text-slate-500">
            {row.lines} line(s) · {sar(row.amount)} · {sar(row.vat)} input tax
          </p>
          {row.reason ? (
            <p className="mt-1 text-[11px] leading-relaxed text-slate-500">{row.reason}</p>
          ) : null}
        </div>

        <div className="flex shrink-0 flex-col items-end gap-1.5">
          <Chip label={LABELS[row.label] ?? row.label} tone={TONES[row.label] ?? TONES['']} />
          {row.confirmed ? (
            <span className="text-[11px] text-slate-400">Agreed</span>
          ) : (
            <button type="button" disabled={busy} onClick={onAgree} className="btn-ghost">
              Agree
            </button>
          )}
        </div>
      </div>

      <div className="mt-2 flex flex-wrap gap-1.5">
        {CHOICES.map((choice) => (
          <button
            key={choice.value}
            type="button"
            disabled={busy || row.label === choice.value}
            onClick={() => onLabel(choice.value)}
            className={`rounded-md border px-2 py-1 text-[11px] font-medium transition disabled:opacity-40 ${
              row.label === choice.value
                ? 'border-slate-300 bg-slate-100 text-slate-500'
                : 'border-slate-200 bg-white text-slate-600 hover:bg-slate-50'
            }`}
          >
            {choice.label}
          </button>
        ))}
      </div>
    </li>
  )
}
