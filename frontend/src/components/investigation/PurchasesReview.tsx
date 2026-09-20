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

/**
 * The four states a description can be in, in the order they need working.
 *
 * A flat list of sixty-seven rows sorted by tax is a list nobody can start: on
 * a register whose descriptions are all in one language and all about a
 * school, every row looks the same weight. What separates them is not the
 * wording, it is what has been said about it — and the work each state needs
 * is different. The two at the top are read one at a time; the last is agreed
 * in one press, because a model calling a cleaning contract an ordinary input
 * is not something an auditor needs to consider sixty times.
 */
const GROUPS: { key: string; title: string; note: string; open: boolean }[] = [
  {
    key: 'ENGAGES',
    title: 'Worth looking at',
    note: 'Read against the criteria and found to engage them. The reason is under each one.',
    open: true,
  },
  {
    key: '',
    title: 'Not read',
    note: 'Nothing has classified these, so there is no proposal to agree with - only your answer.',
    open: true,
  },
  {
    key: 'UNCLEAR',
    title: 'Could not tell',
    note: 'Read, and the wording did not settle it. These need the invoice or your judgement.',
    open: true,
  },
  {
    key: 'ORDINARY',
    title: 'Ordinary business input',
    note: 'Read and found not to engage the criteria. Agree the set rather than one at a time.',
    open: false,
  },
]

/** Which group a row belongs to. The two "ordinary" labels are one answer. */
function groupOf(label: string): string {
  return label === 'NOT_ENGAGED' || label === 'EXCLUDED' ? 'ORDINARY' : label
}

/**
 * Whether a wording is written right to left.
 *
 * Read off the text rather than the case or the taxpayer, because one register
 * can carry both and the row has to flow the way its own words do. The row
 * used to set `dir="auto"` on the description alone, so the Arabic ran one way
 * and the figures under it ran the other, and the eye crossed every row twice.
 */
const RTL = /[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF\u0590-\u05FF]/

/** How many of a group to draw before the rest go behind a count. */
const SHOWN = 15

export function PurchasesReview({
  caseId,
  onSettled,
  /** Set by a host that already draws a frame and names the question - the
   *  rule card on Readings does both, and better, because it also quotes the
   *  rule and cites its article. Off by default, so the panel stands alone. */
  bare = false,
}: {
  caseId: string
  onSettled?: () => void
  bare?: boolean
}) {
  const [view, setView] = useState<PurchasesView | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  /** Whether a reading is in flight. Its own state, because "nothing has read
   *  these yet" and "something is reading them right now" are different
   *  sentences and the panel used to show neither - it showed nothing at all,
   *  for as long as the model took. */
  const [reading, setReading] = useState(false)
  const [opened, setOpened] = useState<Record<string, boolean>>({})
  const [expanded, setExpanded] = useState<Record<string, boolean>>({})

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

  const grouped = useMemo(() => {
    const found: Record<string, PurchaseWording[]> = {}
    for (const row of view?.wordings ?? []) {
      if (row.confirmed) continue
      const key = groupOf(row.label)
      ;(found[key] ??= []).push(row)
    }
    return found
  }, [view])

  const settled = useMemo(
    () => (view?.wordings ?? []).filter((row) => row.confirmed),
    [view],
  )

  async function run(work: () => Promise<unknown>) {
    setBusy(true)
    setError(null)
    try {
      await work()
      await load()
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
      bare={bare}
      title="What was bought"
      subtitle="Which purchases have to be looked at before their input tax is allowed"
    >
      {error ? <Notice tone="warn">{error}</Notice> : null}

      <div className="flex flex-wrap items-center gap-2 text-xs text-slate-500">
        <span>{view.wordings.length} distinct description(s)</span>
        {/*
          Everything unsettled, under one number. It used to count only the
          ones a model had read and the auditor had not agreed, so a register
          nothing had read reported nobody waiting on anything - and the chip
          that did appear said "N the check cannot speak to", which reads as a
          limitation of the file. It is not.
        */}
        {bare ? null : view.notClassified > 0 ? (
          <Chip label={`${view.notClassified} awaiting you`} tone={TONES.UNCLEAR} />
        ) : (
          <Chip label="All settled" tone={TONES.NOT_ENGAGED} />
        )}
        {reading ? <Chip label="reading them now" tone={TONES['']} /> : null}
      </div>

      {/* The question being answered, and what answering it buys - said once,
          at the top, rather than left for the auditor to infer from three
          buttons repeated sixty-seven times. */}
      {view.notClassified > 0 ? (
        <p className="text-[11px] leading-relaxed text-slate-500">
          For each description: is this expenditure whose deductibility has to be established
          before its input tax is allowed? Settle them, then run a round — until you do, the check
          reports them as unclassified rather than as clean.
        </p>
      ) : null}

      {view.unread > 0 && !reading ? <WhyUnread last={view.lastRead} /> : null}

      <div className="space-y-3">
        {GROUPS.map((group) => {
          const rows = grouped[group.key] ?? []
          if (rows.length === 0) return null
          const isOpen = opened[group.key] ?? group.open
          const showAll = expanded[group.key] ?? false
          const visible = showAll ? rows : rows.slice(0, SHOWN)
          const agreeable = rows.filter((row) => row.label)
          return (
            <section key={group.key} className="rounded-lg border border-slate-200">
              <header className="flex flex-wrap items-center justify-between gap-2 px-3 py-2">
                <button
                  type="button"
                  onClick={() => setOpened((was) => ({ ...was, [group.key]: !isOpen }))}
                  className="flex min-w-0 items-center gap-2 text-left"
                  aria-expanded={isOpen}
                >
                  <span className="text-slate-400">{isOpen ? '▾' : '▸'}</span>
                  <span className="text-xs font-semibold text-slate-800">{group.title}</span>
                  <span className="text-[11px] text-slate-500">
                    {rows.length} · SAR {sar(total(rows))} input tax
                  </span>
                </button>
                {agreeable.length > 0 ? (
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() =>
                      run(() =>
                        investigationApi.confirmPurchases(caseId, agreeable.map((r) => r.key)),
                      )
                    }
                    className="btn-primary shrink-0"
                  >
                    Agree all {agreeable.length}
                  </button>
                ) : null}
              </header>

              {isOpen ? (
                <>
                  <p className="px-3 pb-2 text-[11px] leading-relaxed text-slate-500">
                    {group.note}
                  </p>
                  <ul className="divide-y divide-slate-100 border-t border-slate-100">
                    {visible.map((row) => (
                      <Description
                        key={row.key}
                        row={row}
                        busy={busy}
                        onLabel={(label) =>
                          run(() => investigationApi.labelPurchase(caseId, row.key, label))
                        }
                        onAgree={() => run(() => investigationApi.confirmPurchases(caseId, [row.key]))}
                      />
                    ))}
                  </ul>
                  {rows.length > visible.length ? (
                    <button
                      type="button"
                      onClick={() => setExpanded((was) => ({ ...was, [group.key]: true }))}
                      className="w-full border-t border-slate-100 px-3 py-2 text-[11px] font-medium text-slate-500 hover:bg-slate-50"
                    >
                      Show the remaining {rows.length - visible.length} — SAR{' '}
                      {sar(total(rows.slice(visible.length)))} of input tax
                    </button>
                  ) : null}
                </>
              ) : null}
            </section>
          )
        })}

        {settled.length > 0 ? (
          <p className="text-[11px] text-slate-400">
            {settled.length} description(s) already agreed and counted by the check.
          </p>
        ) : null}
      </div>
    </Panel>
  )
}

/**
 * What a set of wordings comes to in input tax, summed as the register writes it.
 *
 * Signs included rather than taken off. This view reads the stored rows, and
 * the settlement that decides how a register writes its amounts happens where
 * the rules run - so a register kept all-negative shows negative here. A total
 * that quietly took magnitudes would disagree with every row above it, and
 * deciding the sign on this screen is deciding it in a second place.
 */
function total(rows: PurchaseWording[]): number {
  return rows.reduce((sum, row) => sum + (Number(row.vat) || 0), 0)
}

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
  // The row flows the way its own words do. Anything else puts the wording at
  // one edge and the figure that ranks it at the other.
  const rtl = RTL.test(row.wording)
  return (
    <li className="px-3 py-3" dir={rtl ? 'rtl' : 'ltr'}>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 flex-1 text-start">
          {/* Quoted as the register writes it, in whatever language it writes it. */}
          <p className="text-sm break-words text-slate-800">{row.wording}</p>
          {/* The money, promoted. It is what orders this list and what the
              argument will be about, and it used to sit in the same grey
              eleven-point line as the row count. */}
          <p className="mt-0.5 text-sm font-semibold tabular-nums text-slate-700">
            SAR {sar(row.vat)} input tax
            <span className="ms-2 text-[11px] font-normal text-slate-500">
              on {row.lines} line(s) · SAR {sar(row.amount)}
            </span>
          </p>
          {row.reason ? (
            <p className="mt-1 text-[11px] leading-relaxed text-slate-500">{row.reason}</p>
          ) : null}
        </div>

        <div className="flex shrink-0 flex-col items-end gap-1.5">
          <Chip label={LABELS[row.label] ?? row.label} tone={TONES[row.label] ?? TONES['']} />
          {/* Only where there is a proposal to agree with. It used to offer
              "Agree" beside "Not read", which is a button for agreeing with
              nothing. */}
          {row.label && !row.confirmed ? (
            <button type="button" disabled={busy} onClick={onAgree} className="btn-ghost">
              Agree
            </button>
          ) : null}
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
