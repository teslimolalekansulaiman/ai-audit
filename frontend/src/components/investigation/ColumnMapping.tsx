/**
 * Settling a column binding the mapper could not.
 *
 * This screen exists because the alternative is guessing. A header that reads
 * equally as two canonical fields - "Tax Number" and "VAT Number" side by side
 * - has no right answer inside the file, and binding the wrong one means every
 * VAT registration check afterwards runs against the wrong column and reports
 * confidently about nothing.
 *
 * Two things make asking acceptable rather than tedious. The auditor picks from
 * the columns the mapper already thinks are plausible, so nobody retypes a
 * header and turns a typo into a silently wrong binding. And the answer is
 * remembered against a hash of the header row, so the same export resolves
 * itself next quarter while a layout that has changed comes back - which is
 * precisely the moment a column has moved under you.
 */

import { useCallback, useEffect, useMemo, useState } from 'react'
import { investigationApi } from '../../investigation/api'
import { count, documentLabel, humanise } from '../../investigation/display'
import type { FieldBinding, MappingWorkView, SheetMapping } from '../../investigation/types'
import { Chip, Notice, Panel } from './primitives'

/** Where the column questions are on the page, for a card that points at them. */
export const COLUMN_QUESTIONS = 'column-questions'

export function ColumnMapping({ caseId, onSettled }: { caseId: string; onSettled?: () => void }) {
  const [view, setView] = useState<MappingWorkView | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [runs, setRuns] = useState(0)
  const reload = useCallback(() => setRuns((value) => value + 1), [])

  useEffect(() => {
    let cancelled = false
    investigationApi
      .mappings(caseId)
      .then((value) => {
        if (!cancelled) {
          setView(value)
          setError(null)
        }
      })
      .catch((cause: unknown) => {
        if (!cancelled) setError(cause instanceof Error ? cause.message : 'Could not read the mappings.')
      })
    return () => {
      cancelled = true
    }
  }, [caseId, runs])

  /*
   * The sheets whose kind has stored layouts that this header row missed.
   *
   * The two reasons this screen appears, which it could not previously tell
   * apart. Nothing stored is an ordinary first question - a new client, a new
   * quarter, a new accounting system. Something stored that missed means the
   * layout has moved, which is the case the header-row hash exists to catch and
   * the one where the answer wants checking rather than repeating.
   */
  const moved = useMemo(
    () => (view === null ? [] : view.sheets.filter((sheet) => sheet.knownLayouts > 0)),
    [view],
  )

  if (error) return <Notice tone="warn">{error}</Notice>
  if (view === null || (view.sheets.length === 0 && (view.read ?? []).length === 0)) return null
  const settle = () => {
    reload()
    onSettled?.()
  }

  return (
    // A document's card points here when its error is a column only the
    // auditor can name, so the question has an address.
    <div id={COLUMN_QUESTIONS} className="scroll-mt-4 space-y-4">
      {view.sheets.length > 0 ? (
        <Panel
          title="Confirm which column is which"
          subtitle={
            view.settled > 0
              ? `${count(view.sheets.length)} sheet(s) need an answer; ${count(view.settled)} mapped on their own.`
              : `${count(view.sheets.length)} sheet(s) need an answer before their data can be analysed.`
          }
        >
          <div className="space-y-4 px-5 py-4">
            <p className="text-xs leading-relaxed text-slate-600">
              Nothing is analysed on a guessed column. Each answer is remembered against this file&apos;s
              header row, so the same export will not be asked about again - and one whose columns have
              moved will be.
            </p>
            {/*
              Two readings, and nothing here decides between them: a layout belongs to
              an export rather than to a taxpayer, so a stored one may be a different
              firm's file entirely. Saying "a column has moved" would be inventing the
              more alarming of the two. The fact is stated and the auditor decides.
            */}
            {moved.length > 0 ? (
              <Notice tone="warn">
                {count(moved.length)} of these sheet(s) are a document type whose layout has been
                confirmed before, and their header rows match none of those. Either this is a
                different export, or a column has been renamed, inserted or reordered since - worth
                reading the headers against what you expect before answering.
              </Notice>
            ) : null}
            {view.sheets.map((sheet) => (
              <SheetCard key={sheet.sheetId} caseId={caseId} sheet={sheet} onSettled={settle} />
            ))}
          </div>
        </Panel>
      ) : null}
      {/* Columns a model placed where the headings could not, each already
          checked against the file - the sums, for an amount. Nothing waits on
          this: it is where the auditor keeps or changes what the model read,
          and keeping it remembers the layout like any other answer. */}
      {(view.read ?? []).length > 0 ? (
        <Panel
          title="Columns the model read"
          subtitle={`${count(view.read.length)} sheet(s) read with the model's help. Change any column it placed, or keep them.`}
        >
          <div className="space-y-4 px-5 py-4">
            {view.read.map((sheet) => (
              <SheetCard
                key={sheet.sheetId}
                caseId={caseId}
                sheet={sheet}
                initial={Object.fromEntries(
                  sheet.needsConfirmation.map((binding) => [binding.field, binding.columnIndex]),
                )}
                onSettled={settle}
              />
            ))}
          </div>
        </Panel>
      ) : null}
    </div>
  )
}

function SheetCard({
  caseId,
  sheet,
  initial,
  onSettled,
}: {
  caseId: string
  sheet: SheetMapping
  /** Answers already given - the model's, on a sheet it read - to keep or change. */
  initial?: Record<string, number | null>
  onSettled: () => void
}) {
  const [choices, setChoices] = useState<Record<string, number | null>>(initial ?? {})
  const [saving, setSaving] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)

  const answered = sheet.needsConfirmation.every((binding) => binding.field in choices)

  // Which columns are spoken for already. Every field is offered every column,
  // because the mapper is occasionally wrong - but on this sheet five of them
  // were bound at full confidence and were being offered as though free.
  const taken = useMemo(() => {
    const map = new Map<number, string>()
    for (const binding of sheet.bindings) {
      if (binding.columnIndex !== null) map.set(binding.columnIndex, binding.field)
    }
    return map
  }, [sheet.bindings])

  async function save() {
    setSaving(true)
    setProblem(null)
    try {
      await investigationApi.confirmMapping(caseId, sheet.sheetId, choices)
      onSettled()
    } catch (cause) {
      setProblem(cause instanceof Error ? cause.message : 'Could not save the mapping.')
    } finally {
      setSaving(false)
    }
  }

  return (
    <section className="rounded-lg border border-slate-200">
      <header className="flex flex-wrap items-center gap-2 border-b border-slate-200 bg-slate-50/70 px-4 py-2.5">
        <span className="text-sm font-medium text-slate-800">
          {sheet.filename} <span className="text-slate-400">/</span> {sheet.sheetName}
        </span>
        {sheet.documentKind ? (
          <Chip label={documentLabel(sheet.documentKind)} tone="bg-slate-100 text-slate-600 ring-slate-200" />
        ) : null}
        {sheet.headerRow !== null ? (
          <span className="text-xs text-slate-500">headers on row {sheet.headerRow + 1}</span>
        ) : null}
      </header>

      {sheet.failure ? (
        <p className="border-b border-rose-200 bg-rose-50 px-4 py-2.5 text-xs leading-relaxed text-rose-900">
          {sheet.failure}
        </p>
      ) : null}

      <div className="divide-y divide-slate-100">
        {sheet.needsConfirmation.map((binding) => (
          <FieldRow
            key={binding.field}
            binding={binding}
            taken={taken}
            headers={sheet.headers}
            chosen={choices[binding.field]}
            onChoose={(column) => setChoices((current) => ({ ...current, [binding.field]: column }))}
          />
        ))}
      </div>

      {problem ? <p className="px-4 py-2 text-xs text-rose-700">{problem}</p> : null}

      <div className="flex items-center justify-between gap-3 border-t border-slate-200 px-4 py-2.5">
        <p className="text-[11px] text-slate-500">
          {answered
            ? 'Saving will remember this layout for the next file with the same columns.'
            : 'Answer every field, including any this file does not carry.'}
        </p>
        <button
          type="button"
          onClick={() => void save()}
          disabled={saving || !answered}
          className="shrink-0 rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-medium text-white transition hover:bg-slate-700 disabled:opacity-40"
        >
          {saving ? 'Saving…' : 'Confirm mapping'}
        </button>
      </div>
    </section>
  )
}

/** The field another column already holds - not this one's own, which on a
 *  sheet the model read is the column being kept or changed. */
function ownedBy(taken: Map<number, string>, column: number, field: string): string | undefined {
  const holder = taken.get(column)
  return holder === field ? undefined : holder
}

/**
 * Below this, the mapper had a candidate but would not act on it - which is
 * exactly the case where "not in this file" is the likely answer, so it leads.
 * Above it there is a column worth proposing and the candidates lead instead.
 * The same number the mapper uses to decide whether to ask at all.
 */
const CONFIDENT = 0.85

function FieldRow({
  binding,
  taken,
  headers,
  chosen,
  onChoose,
}: {
  binding: FieldBinding
  /** Column index → the field already bound to it. Offering one of these would
   *  take a column away from a field that is already correctly mapped. */
  taken: Map<number, string>
  headers: string[]
  chosen: number | null | undefined
  onChoose: (column: number | null) => void
}) {
  // The candidates first, because the mapper already knows which columns are
  // plausible; the rest of the sheet after, because occasionally it is wrong.
  const suggested = binding.candidates.map((candidate) => candidate.columnIndex)
  const others = headers.map((_, index) => index).filter((index) => !suggested.includes(index))
  const best = binding.candidates.reduce((top, c) => Math.max(top, c.confidence), 0)
  const absentIsLikely = best < CONFIDENT

  const absent = (
    <ColumnButton
      label="Not in this file"
      selected={chosen === null}
      onClick={() => onChoose(null)}
    />
  )

  return (
    <div className="px-4 py-3">
      <div className="flex flex-wrap items-baseline gap-2">
        <span className="text-sm font-medium text-slate-800">{humanise(binding.field)}</span>
        <Chip
          label={humanise(binding.resolution)}
          tone={
            binding.resolution === 'AMBIGUOUS'
              ? 'bg-amber-50 text-amber-800 ring-amber-200'
              : 'bg-slate-100 text-slate-600 ring-slate-200'
          }
        />
      </div>
      {/* What the field is for, before what the mapper made of it. A field name
          and a row of the file's own headings is a puzzle; the same thing with
          a sentence under it is a question somebody can answer. */}
      {binding.purpose ? (
        <p className="mt-1 text-xs leading-relaxed text-slate-600">{binding.purpose}</p>
      ) : null}
      {/* An English sentence with the file's own headings quoted inside it.
          Stated left-to-right so the sentence keeps its shape whichever way
          the headings run. */}
      {binding.note ? (
        <p dir="ltr" className="mt-0.5 text-xs text-slate-500">
          {binding.note}
        </p>
      ) : null}

      <div className="mt-2 flex flex-wrap gap-1.5">
        {absentIsLikely ? absent : null}
        {binding.candidates.map((candidate) => (
          <ColumnButton
            key={candidate.columnIndex}
            label={candidate.header || `Column ${candidate.columnIndex + 1}`}
            hint={`${Math.round(candidate.confidence * 100)}% match`}
            boundTo={ownedBy(taken, candidate.columnIndex, binding.field)}
            selected={chosen === candidate.columnIndex}
            onClick={() => onChoose(candidate.columnIndex)}
          />
        ))}
        {others.map((index) => (
          <ColumnButton
            key={index}
            label={headers[index] || `Column ${index + 1}`}
            boundTo={ownedBy(taken, index, binding.field)}
            selected={chosen === index}
            onClick={() => onChoose(index)}
          />
        ))}
        {absentIsLikely ? null : absent}
      </div>
    </div>
  )
}

function ColumnButton({
  label,
  hint,
  boundTo,
  selected,
  onClick,
}: {
  label: string
  hint?: string
  /** The field already bound to this column, where one is. */
  boundTo?: string
  selected: boolean
  onClick: () => void
}) {
  // A column already bound is shown rather than hidden - the mapper is
  // occasionally wrong and the auditor has to be able to overrule it - but it
  // says what it is spoken for, because choosing it takes the column away from
  // a field that is currently correct and nothing else on the screen says so.
  return (
    <button
      type="button"
      onClick={onClick}
      title={boundTo ? `Currently mapped to ${humanise(boundTo)}` : hint}
      className={`rounded-lg px-2.5 py-1 text-xs ring-1 ring-inset transition ${
        selected
          ? 'is-selected ring-brand-700'
          : boundTo
            ? 'bg-slate-50 text-slate-400 ring-slate-200 hover:bg-slate-100'
            : 'bg-white text-slate-600 ring-slate-200 hover:bg-slate-50'
      }`}
    >
      {/* A column heading comes from the taxpayer's file and may run right to
          left, while the score beside it is Latin digits. Without an isolate
          the browser reorders the two against each other and an Arabic column
          at 88% renders as "88م% match". <bdi> keeps each side's direction to
          itself. */}
      <bdi>{label}</bdi>
      {boundTo && !selected ? (
        <span className="ml-1 text-[10px] text-slate-400">is {humanise(boundTo).toLowerCase()}</span>
      ) : hint && !selected ? (
        <span className="ml-1 text-[10px] text-slate-400">
          <bdi>{hint}</bdi>
        </span>
      ) : null}
    </button>
  )
}
