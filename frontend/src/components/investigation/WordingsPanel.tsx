/**
 * Settling one question, wording by wording, for whatever rows a rule reads.
 *
 * This was the purchases panel. It existed because the check meant to put
 * restricted expenditure in front of an auditor held seven English words, and
 * over a school's Arabic register it matched none of them and reported a clean
 * pass over seventy-eight rows - thirty-nine of which carried a quarter of the
 * refund being claimed, on gifts, an ice-cream cart and kindergarten trips.
 *
 * Four more rules ask questions of the same shape: rule 16 asks whether a
 * purchase is what a business selling these things would buy, and rules 24 and
 * 26 ask both of those about imported goods. Copying the panel four times
 * would put four screens in the way of the next fix, so the question and the
 * rows are arguments and the panel is one.
 *
 * **The answers come from the question.** The three buttons are not hardcoded
 * here: each rule states what its answers are called and what each one does,
 * and this renders whatever it is given. A panel with its own vocabulary would
 * be the word list again, one layer up - a fixed set of answers that the next
 * question does not fit.
 *
 * What it will not do is conclude. It says which lines are worth the
 * afternoon, ordered by what rides on them.
 */

import { useCallback, useEffect, useMemo, useState } from 'react'
import { investigationApi } from '../../investigation/api'
import { sar } from '../../investigation/display'
import type { ReadingQuestion, ReadingWording, ReadingWordingsView } from '../../investigation/types'
import { Chip, Notice } from './primitives'

const TONES: Record<string, string> = {
  ENGAGES: 'bg-amber-50 text-amber-800 ring-amber-200',
  NOT_ENGAGED: 'bg-slate-100 text-slate-600 ring-slate-200',
  EXCLUDED: 'bg-slate-100 text-slate-600 ring-slate-200',
  UNCLEAR: 'bg-violet-50 text-violet-700 ring-violet-200',
  '': 'bg-amber-50 text-amber-800 ring-amber-200',
}

/** Which group a row belongs to. The two "not engaged" labels are one answer. */
function groupOf(label: string): string {
  return label === 'NOT_ENGAGED' || label === 'EXCLUDED' ? 'ORDINARY' : label
}

/**
 * Whether a wording is written right to left.
 *
 * Read off the text rather than the case or the taxpayer, because one register
 * can carry both and the row has to flow the way its own words do.
 */
const RTL = /[؀-ۿݐ-ݿࢠ-ࣿﭐ-﷿ﹰ-﻿֐-׿]/

/** How many of a group to draw before the rest go behind a count. */
const SHOWN = 15

/**
 * The four states a wording can be in, in the order they need working.
 *
 * A flat list of sixty-seven rows sorted by tax is a list nobody can start: on
 * a register whose descriptions are all in one language and all about one
 * business, every row looks the same weight. What separates them is not the
 * wording, it is what has been said about it - and the work each state needs
 * is different. The two at the top are read one at a time; the last is agreed
 * in one press, because a model calling a cleaning contract an ordinary input
 * is not something an auditor needs to consider sixty times.
 *
 * Titled from the question's own answers, so rule 16's pile reads "Ask the
 * taxpayer about it" and rule 15's reads "Worth looking at" - which is the
 * difference between an observation and a disallowance, and the one thing an
 * auditor must not have to infer.
 */
function groupsFor(question: ReadingQuestion) {
  const named = (value: string, fallback: string) =>
    question.answers.find((answer) => answer.value === value)?.label ?? fallback
  return [
    {
      key: 'ENGAGES',
      title: named('ENGAGES', 'Worth looking at'),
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
      title: named('UNCLEAR', 'Could not tell'),
      note: 'Read, and the wording did not settle it. These need the document or your judgement.',
      open: true,
    },
    {
      key: 'ORDINARY',
      title: named('NOT_ENGAGED', 'Not engaged'),
      note: 'Read and found not to engage the criteria. Agree the set rather than one at a time.',
      open: false,
    },
  ]
}

export function WordingsPanel({
  caseId, number, question, reload = 0, onSettled,
}: {
  caseId: string
  /** The rule asking. The same question is put to three different populations,
   *  so the rows cannot be found from the question key alone. */
  number: string
  question: ReadingQuestion
  /**
   * Bumped by the card whenever anything settles, so these wordings follow.
   *
   * This panel sits inside a collapsed `<details>`, whose children React mounts
   * and fetches with the page - before the groups above have asked for the
   * reading. Without this it never fetched again, so an auditor who opened it
   * afterwards found twenty accounts listed as "Not read" while the groups
   * directly above showed those same accounts classified and ready to confirm.
   * The same rows, twice, disagreeing.
   */
  reload?: number
  onSettled?: () => void
}) {
  const [view, setView] = useState<ReadingWordingsView | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [opened, setOpened] = useState<Record<string, boolean>>({})
  const [expanded, setExpanded] = useState<Record<string, boolean>>({})

  const load = useCallback(
    () =>
      investigationApi.reading(caseId, number, question.key)
        .then((got) => { setView(got); setError(null) })
        .catch((cause: unknown) =>
          setError(cause instanceof Error ? cause.message : 'Could not load these readings.'),
        ),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [caseId, number, question.key, reload],
  )

  useEffect(() => { void load() }, [load])

  // The reading is asked for by the groups above this panel, not here.
  //
  // It used to fire from this component's own mount, and this component lives
  // inside a collapsed `<details>` underneath the populations it produces -
  // so the one thing that starts the analysis was hidden beneath the thing
  // that displays its results, and its failures were caught and discarded:
  // `.catch(() => {})` with a comment saying the view carried the reason. The
  // view did carry it, inside the panel nobody had opened. What an auditor saw
  // was a single group reading "Not yet read", 78 transactions, no reason.

  const grouped = useMemo(() => {
    const found: Record<string, ReadingWording[]> = {}
    for (const row of view?.wordings ?? []) {
      if (row.confirmed) continue
      ;(found[groupOf(row.label)] ??= []).push(row)
    }
    return found
  }, [view])

  const agreed = useMemo(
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

  // No rows, no panel. The card above already says the population is not on
  // this case and why, and an empty panel here would be the same sentence
  // twice.
  if (view.wordings.length === 0) return null

  const labels = Object.fromEntries(
    question.answers.map((answer) => [answer.value, answer.label]),
  )

  return (
    <div className="space-y-3">
      {error ? <Notice tone="warn">{error}</Notice> : null}

      <div className="flex flex-wrap items-center gap-2 text-xs text-slate-500">
        <span>{view.wordings.length} distinct description(s)</span>
      </div>

      {/* The question being answered, and what answering it buys - said once,
          at the top, rather than left for the auditor to infer from three
          buttons repeated sixty-seven times. */}
      {view.notClassified > 0 ? (
        <p className="text-[11px] leading-relaxed text-slate-500">
          For each description: {question.asking.charAt(0).toLowerCase()}
          {question.asking.slice(1)}? Settle them, then run a round - until you do, the check
          reports them as unclassified rather than as clean.
        </p>
      ) : null}

      <div className="space-y-3">
        {groupsFor(question).map((group) => {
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
                    {rows.length} · {summed(rows)}
                  </span>
                </button>
                {agreeable.length > 0 ? (
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() =>
                      run(() =>
                        investigationApi.confirmReading(
                          caseId, number, question.key, agreeable.map((r) => r.key),
                        ),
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
                      <Wording
                        key={row.key}
                        row={row}
                        labels={labels}
                        answers={question.answers}
                        busy={busy}
                        onLabel={(label) =>
                          run(() =>
                            investigationApi.labelReading(
                              caseId, number, question.key, row.key, label,
                            ),
                          )
                        }
                        onAgree={() =>
                          run(() =>
                            investigationApi.confirmReading(
                              caseId, number, question.key, [row.key],
                            ),
                          )
                        }
                      />
                    ))}
                  </ul>
                  {rows.length > visible.length ? (
                    <button
                      type="button"
                      onClick={() => setExpanded((was) => ({ ...was, [group.key]: true }))}
                      className="w-full border-t border-slate-100 px-3 py-2 text-[11px] font-medium text-slate-500 hover:bg-slate-50"
                    >
                      Show the remaining {rows.length - visible.length} -{' '}
                      {summed(rows.slice(visible.length), true)}
                    </button>
                  ) : null}
                </>
              ) : null}
            </section>
          )
        })}

        {agreed.length > 0 ? (
          <p className="text-[11px] text-slate-400">
            {agreed.length} description(s) already agreed and counted by the check.
          </p>
        ) : null}
      </div>
    </div>
  )
}

/**
 * What a set of wordings comes to in tax, summed as the file writes it.
 *
 * Signs included rather than taken off. This view reads the stored rows, and
 * the settlement that decides how a register writes its amounts happens where
 * the rules run - so a register kept all-negative shows negative here. A total
 * that quietly took magnitudes would disagree with every row above it, and
 * deciding the sign on this screen is deciding it in a second place.
 */
function total(rows: ReadingWording[]): number {
  return rows.reduce((sum, row) => sum + (Number(row.vat) || 0), 0)
}

/**
 * Whether these wordings' rows state no tax at all.
 *
 * The server sends the tax empty rather than nil where the population says its
 * rows carry none - an import declaration stating no VAT figure - because the
 * zero they would sum to is a figure the file never gave.
 */
function taxUnstated(rows: ReadingWording[]): boolean {
  return rows.length > 0 && rows.every((row) => row.vat === '')
}

/** What a set of wordings comes to: the tax where the rows state it, and the
 *  value, said to be without its tax, where they do not. */
function summed(rows: ReadingWording[], of = false): string {
  if (taxUnstated(rows)) {
    const value = rows.reduce((sum, row) => sum + (Number(row.amount) || 0), 0)
    return `SAR ${sar(value)}, tax not stated`
  }
  return `SAR ${sar(total(rows))}${of ? ' of' : ''} tax`
}

function Wording({
  row, labels, answers, busy, onLabel, onAgree,
}: {
  row: ReadingWording
  labels: Record<string, string>
  answers: ReadingQuestion['answers']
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
          {/* Quoted as the file writes it, in whatever language it writes it. */}
          <p className="text-sm break-words text-slate-800">{row.wording}</p>
          {/* The money, promoted. It is what orders this list and what the
              argument will be about, and it used to sit in the same grey
              eleven-point line as the row count. */}
          {/* Spaced on both sides: on a row whose words run right to left the
              figure and this line are still laid out left to right, so the
              gap a start margin gives lands on the wrong side of the line. */}
          {row.vat === '' ? (
            /* The file states no tax on these lines, so the value leads and
               the tax is said to be missing rather than printed as a nil. */
            <p className="mt-0.5 text-sm font-semibold tabular-nums text-slate-700">
              SAR {sar(row.amount)}
              <span className="mx-2 text-[11px] font-normal text-slate-500">
                on {row.lines} line(s) · tax not stated in the file
              </span>
            </p>
          ) : (
            <p className="mt-0.5 text-sm font-semibold tabular-nums text-slate-700">
              SAR {sar(row.vat)} tax
              <span className="mx-2 text-[11px] font-normal text-slate-500">
                on {row.lines} line(s) · SAR {sar(row.amount)}
              </span>
            </p>
          )}
          {row.reason ? (
            <p className="mt-1 text-[11px] leading-relaxed text-slate-500">{row.reason}</p>
          ) : null}
        </div>

        <div className="flex shrink-0 flex-col items-end gap-1.5">
          <Chip
            label={labels[row.label] ?? (row.label || 'Not read')}
            tone={TONES[row.label] ?? TONES['']}
          />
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
        {answers.map((answer) => (
          <button
            key={answer.value}
            type="button"
            disabled={busy || row.label === answer.value}
            onClick={() => onLabel(answer.value)}
            title={answer.effect}
            className={`rounded-md border px-2 py-1 text-[11px] font-medium transition disabled:opacity-40 ${
              row.label === answer.value
                ? 'border-slate-300 bg-slate-100 text-slate-500'
                : 'border-slate-200 bg-white text-slate-600 hover:bg-slate-50'
            }`}
          >
            {answer.label}
          </button>
        ))}
      </div>
    </li>
  )
}
