/**
 * Settling a column binding the mapper could not.
 *
 * This screen exists because the alternative is guessing. A header that reads
 * equally as two canonical fields — "Tax Number" and "VAT Number" side by side
 * — has no right answer inside the file, and binding the wrong one means every
 * VAT registration check afterwards runs against the wrong column and reports
 * confidently about nothing.
 *
 * Two things make asking acceptable rather than tedious. The auditor picks from
 * the columns the mapper already thinks are plausible, so nobody retypes a
 * header and turns a typo into a silently wrong binding. And the answer is
 * remembered against a hash of the header row, so the same export resolves
 * itself next quarter while a layout that has changed comes back — which is
 * precisely the moment a column has moved under you.
 */

import { useCallback, useEffect, useState } from 'react'
import { investigationApi } from '../../investigation/api'
import { count, documentLabel, humanise } from '../../investigation/display'
import type { FieldBinding, MappingWorkView, SheetMapping } from '../../investigation/types'
import { Chip, Notice, Panel } from './primitives'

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

  if (error) return <Notice tone="warn">{error}</Notice>
  if (view === null || view.sheets.length === 0) return null

  return (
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
          header row, so the same export will not be asked about again — and one whose columns have
          moved will be.
        </p>
        {view.sheets.map((sheet) => (
          <SheetCard
            key={sheet.sheetId}
            caseId={caseId}
            sheet={sheet}
            onSettled={() => {
              reload()
              onSettled?.()
            }}
          />
        ))}
      </div>
    </Panel>
  )
}

function SheetCard({
  caseId,
  sheet,
  onSettled,
}: {
  caseId: string
  sheet: SheetMapping
  onSettled: () => void
}) {
  const [choices, setChoices] = useState<Record<string, number | null>>({})
  const [saving, setSaving] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)

  const answered = sheet.needsConfirmation.every((binding) => binding.field in choices)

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

function FieldRow({
  binding,
  headers,
  chosen,
  onChoose,
}: {
  binding: FieldBinding
  headers: string[]
  chosen: number | null | undefined
  onChoose: (column: number | null) => void
}) {
  // The candidates first, because the mapper already knows which columns are
  // plausible; the rest of the sheet after, because occasionally it is wrong.
  const suggested = binding.candidates.map((candidate) => candidate.columnIndex)
  const others = headers.map((_, index) => index).filter((index) => !suggested.includes(index))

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
      {/* An English sentence with the file's own headings quoted inside it.
          Stated left-to-right so the sentence keeps its shape whichever way
          the headings run. */}
      {binding.note ? (
        <p dir="ltr" className="mt-0.5 text-xs text-slate-500">
          {binding.note}
        </p>
      ) : null}

      <div className="mt-2 flex flex-wrap gap-1.5">
        {binding.candidates.map((candidate) => (
          <ColumnButton
            key={candidate.columnIndex}
            label={candidate.header || `Column ${candidate.columnIndex + 1}`}
            hint={`${Math.round(candidate.confidence * 100)}% match`}
            selected={chosen === candidate.columnIndex}
            onClick={() => onChoose(candidate.columnIndex)}
          />
        ))}
        {others.map((index) => (
          <ColumnButton
            key={index}
            label={headers[index] || `Column ${index + 1}`}
            selected={chosen === index}
            onClick={() => onChoose(index)}
          />
        ))}
        <ColumnButton
          label="Not in this file"
          selected={chosen === null}
          onClick={() => onChoose(null)}
        />
      </div>
    </div>
  )
}

function ColumnButton({
  label,
  hint,
  selected,
  onClick,
}: {
  label: string
  hint?: string
  selected: boolean
  onClick: () => void
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      title={hint}
      className={`rounded-lg px-2.5 py-1 text-xs ring-1 ring-inset transition ${
        selected
          ? 'bg-slate-900 text-white ring-slate-900'
          : 'bg-white text-slate-600 ring-slate-200 hover:bg-slate-50'
      }`}
    >
      {/* A column heading comes from the taxpayer's file and may run right to
          left, while the score beside it is Latin digits. Without an isolate
          the browser reorders the two against each other and an Arabic column
          at 88% renders as "88م% match". <bdi> keeps each side's direction to
          itself. */}
      <bdi>{label}</bdi>
      {hint && !selected ? (
        <span className="ml-1 text-[10px] text-slate-400">
          <bdi>{hint}</bdi>
        </span>
      ) : null}
    </button>
  )
}
