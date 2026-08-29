import { useEffect, useState } from 'react'
import { caseApi } from '../../lib/api'
import { useModalDismiss } from '../../hooks/useModalDismiss'
import type { DocumentPreview } from '../../types'
import { CloseIcon } from '../Icons'

/**
 * What each located column means, in the words an auditor would use.
 *
 * A return is read by the roles its form gives it; a register by the fields its
 * columns were mapped to. Both end up here, because the question the viewer
 * answers is the same either way - which column was taken for what.
 */
const ROLE_LABELS: Record<string, string> = {
  // A VAT return.
  label: 'Box name',
  number: 'Box number',
  amount: 'Amount',
  adjustment: 'Adjustment',
  vat: 'VAT',
  rate: 'Rate',
  // A sales or purchase register.
  invoice_number: 'Invoice number',
  invoice_date: 'Invoice date',
  customer_name: 'Customer',
  customer_vatin: 'Customer VAT no.',
  supplier_name: 'Supplier',
  supplier_vatin: 'Supplier VAT no.',
  description: 'Description',
  net_consideration: 'Net amount',
  output_vat: 'Output VAT',
  input_vat: 'Input VAT',
  gross_amount: 'Gross amount',
  vat_rate: 'VAT rate',
  supply_category: 'Supply category',
  payment_status: 'Payment status',
  original_invoice_number: 'Original invoice',
}

/** Fields carrying money, tinted like the return's figures. */
const MONEY_FIELDS = new Set(['net_consideration', 'output_vat', 'input_vat', 'gross_amount'])

const ROLE_TONES: Record<string, string> = {
  label: 'bg-slate-100 text-slate-700',
  number: 'bg-violet-100 text-violet-700',
  amount: 'bg-sky-100 text-sky-700',
  adjustment: 'bg-amber-100 text-amber-800',
  vat: 'bg-emerald-100 text-emerald-700',
  rate: 'bg-rose-100 text-rose-700',
  invoice_number: 'bg-violet-100 text-violet-700',
  invoice_date: 'bg-violet-100 text-violet-700',
  net_consideration: 'bg-sky-100 text-sky-700',
  gross_amount: 'bg-sky-100 text-sky-700',
  output_vat: 'bg-emerald-100 text-emerald-700',
  input_vat: 'bg-emerald-100 text-emerald-700',
}

/** Any mapped column reads as located, even one with no tone of its own. */
const MAPPED_TONE = 'bg-slate-100 text-slate-700'

function toneFor(role: string): string {
  return ROLE_TONES[role] ?? (MONEY_FIELDS.has(role) ? 'bg-sky-100 text-sky-700' : MAPPED_TONE)
}

/** Spreadsheet column letters, so a cell can be named the way Excel names it. */
function columnLetter(index: number): string {
  let n = index
  let out = ''
  do {
    out = String.fromCharCode(65 + (n % 26)) + out
    n = Math.floor(n / 26) - 1
  } while (n >= 0)
  return out
}

interface Props {
  caseId: string
  documentId: string
  onClose: () => void
}

/**
 * The uploaded workbook, as the parser read it.
 *
 * Two things are shown together on purpose: the grid, and which column was
 * taken for which role. A return read from the wrong column is the one failure
 * that produces confident, wrong figures rather than an error, and the roles
 * are the only place that is visible before it reaches a finding.
 */
export function DocumentPreviewModal({ caseId, documentId, onClose }: Props) {
  const [preview, setPreview] = useState<DocumentPreview | null>(null)
  const [sheet, setSheet] = useState<string | undefined>(undefined)
  const [error, setError] = useState<string | null>(null)
  const [isLoading, setIsLoading] = useState(true)

  useModalDismiss(onClose)

  useEffect(() => {
    let cancelled = false
    // Inside an async call rather than in the effect body: reading the sheet is
    // the external system this effect exists to reach, and the state it sets
    // belongs to the response, not to the render that started it.
    const load = async () => {
      setIsLoading(true)
      setError(null)
      try {
        const result = await caseApi.previewDocument(caseId, documentId, sheet)
        if (!cancelled) setPreview(result)
      } catch (cause) {
        if (!cancelled) setError(cause instanceof Error ? cause.message : 'Could not open the file.')
      } finally {
        if (!cancelled) setIsLoading(false)
      }
    }
    void load()
    return () => {
      cancelled = true
    }
  }, [caseId, documentId, sheet])

  // Which role each column carries, keyed by column index for the grid below.
  const roleOf: Record<number, string> = {}
  for (const [role, column] of Object.entries(preview?.columnRoles ?? {})) {
    roleOf[column] = role
  }

  const width = preview ? Math.max(0, ...preview.sheet.rows.map((row) => row.length)) : 0

  /**
   * What to call a column.
   *
   * The sheet's own heading wins: that is the word the auditor reads in Excel,
   * and a viewer that renames their columns is harder to check against the
   * file, not easier. Our name for the field is the fallback, for the columns
   * a form leaves unheaded.
   */
  const nameOf = (column: number, role: string): string =>
    preview?.columnLabels[String(column)] || ROLE_LABELS[role] || role

  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-slate-900/50 p-4 backdrop-blur-sm sm:p-6">
      <div className="absolute inset-0" onClick={onClose} aria-hidden="true" />

      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="preview-title"
        className="relative my-4 flex max-h-[90vh] w-full max-w-6xl flex-col rounded-2xl bg-white shadow-2xl"
      >
        <header className="flex items-start justify-between gap-4 border-b border-slate-200 px-6 py-4">
          <div className="min-w-0">
            <h2 id="preview-title" className="truncate text-lg font-semibold text-slate-900">
              {preview?.filename ?? 'Opening file'}
            </h2>
            <p className="text-sm text-slate-500">
              {preview
                ? `${preview.sheet.sheetName} · ${preview.sheet.totalRows.toLocaleString('en-GB')} rows`
                : 'Reading the workbook.'}
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close"
            className="rounded-lg p-2 text-slate-500 transition hover:bg-slate-100 hover:text-slate-700"
          >
            <CloseIcon />
          </button>
        </header>

        {preview && preview.sheetNames.length > 1 ? (
          <div className="flex flex-wrap gap-1.5 border-b border-slate-100 px-6 py-2.5">
            {preview.sheetNames.map((name) => (
              <button
                key={name}
                type="button"
                onClick={() => setSheet(name)}
                className={`rounded-lg px-2.5 py-1 text-xs font-medium transition ${
                  name === preview.sheet.sheetName
                    ? 'bg-slate-800 text-white'
                    : 'bg-slate-100 text-slate-600 hover:bg-slate-200'
                }`}
              >
                {name}
              </button>
            ))}
          </div>
        ) : null}

        {preview && Object.keys(preview.columnRoles).length > 0 ? (
          <div className="border-b border-slate-100 bg-slate-50 px-6 py-3">
            <p className="text-xs font-medium text-slate-500">
              How this sheet was read
              {preview.documentKind === 'VAT_RETURN'
                ? ` — ${preview.recognisedBoxes} of 16 boxes recognised`
                : preview.parsedRows > 0
                  ? ` — ${preview.parsedRows.toLocaleString('en-GB')} line(s) read`
                  : ''}
            </p>
            <div className="mt-1.5 flex flex-wrap gap-1.5">
              {Object.entries(preview.columnRoles)
                .sort((left, right) => left[1] - right[1])
                .map(([role, column]) => (
                  <span
                    key={role}
                    className={`rounded px-2 py-0.5 text-[11px] font-medium ${
                      toneFor(role)
                    }`}
                  >
                    {nameOf(column, role)} = column {columnLetter(column)}
                  </span>
                ))}
            </div>
            {preview.unmatchedRows.length > 0 ? (
              <p className="mt-2 text-[11px] text-amber-700">
                Not recognised: {preview.unmatchedRows.slice(0, 4).join(' · ')}
                {preview.unmatchedRows.length > 4 ? ` and ${preview.unmatchedRows.length - 4} more` : ''}
              </p>
            ) : null}
            {/* A column nothing was read from is carried past the engine in
                silence otherwise, and it may be the one holding the figure. */}
            {preview.unreadColumns.length > 0 ? (
              <p className="mt-2 text-[11px] text-amber-700">
                Nothing was read from: {preview.unreadColumns.join(' · ')}
              </p>
            ) : null}
          </div>
        ) : null}

        <div className="min-h-0 flex-1 overflow-auto px-6 py-4">
          {isLoading ? <p className="text-sm text-slate-500">Reading the workbook.</p> : null}
          {error ? <p className="text-sm font-medium text-rose-600">{error}</p> : null}

          {preview && !isLoading ? (
            <table className="w-full border-collapse text-xs">
              <thead className="sticky top-0 bg-white">
                <tr>
                  <th className="border border-slate-200 bg-slate-50 px-2 py-1 text-slate-400">#</th>
                  {Array.from({ length: width }, (_, column) => (
                    <th
                      key={column}
                      className={`border border-slate-200 px-2 py-1 font-medium ${
                        roleOf[column] ? toneFor(roleOf[column]) : 'bg-slate-50 text-slate-400'
                      }`}
                    >
                      {columnLetter(column)}
                      {roleOf[column] ? (
                        <span className="ml-1 font-normal">· {nameOf(column, roleOf[column])}</span>
                      ) : null}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {preview.sheet.rows.map((row, index) => (
                  <tr key={index} className="even:bg-slate-50/60">
                    <td className="border border-slate-200 px-2 py-1 text-right text-slate-400">{index + 1}</td>
                    {Array.from({ length: width }, (_, column) => (
                      <td
                        key={column}
                        dir="auto"
                        className={`border border-slate-200 px-2 py-1 whitespace-nowrap ${
                          roleOf[column] ? 'text-slate-900' : 'text-slate-600'
                        }`}
                      >
                        {row[column] ?? ''}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          ) : null}

          {preview?.sheet.truncated ? (
            <p className="mt-3 text-xs text-slate-500">
              Showing the first {preview.sheet.rows.length.toLocaleString('en-GB')} of{' '}
              {preview.sheet.totalRows.toLocaleString('en-GB')} rows.
            </p>
          ) : null}
        </div>
      </div>
    </div>
  )
}
