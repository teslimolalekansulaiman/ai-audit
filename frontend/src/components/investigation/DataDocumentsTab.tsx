import { useRef, useState } from 'react'
import { investigationApi } from '../../investigation/api'
import { humanise, sar } from '../../investigation/display'
import type {
  DocumentKindOption, InvestigationSummary, PackSheet, PackSlot, SheetDetection,
} from '../../investigation/types'
import { CloseIcon, SparkIcon, SpreadsheetIcon, TrashIcon, UploadIcon } from '../Icons'
import { StateNotice } from '../StateNotice'
import { Chip, EmptyState, Figure, Notice } from './primitives'
import { formatDateTime } from '../../lib/format'

const STATUS_TONE: Record<string, string> = {
  NOT_UPLOADED: 'bg-slate-100 text-slate-500 ring-slate-200',
  UPLOADED: 'bg-sky-50 text-sky-700 ring-sky-200',
  PROCESSING: 'bg-violet-50 text-violet-700 ring-violet-200',
  VALIDATED: 'bg-brand-50 text-brand-700 ring-brand-200',
  ERROR: 'bg-rose-50 text-rose-700 ring-rose-200',
}

interface Props {
  caseId: string
  summary: InvestigationSummary
  isRunning: boolean
  onRefresh: () => void
  onRunRound: (trigger: 'INITIAL' | 'ENHANCED') => void
}

export function DataDocumentsTab({ caseId, summary, isRunning, onRefresh, onRunRound }: Props) {
  const [rejections, setRejections] = useState<{ filename: string; reason: string }[]>([])
  const [detections, setDetections] = useState<SheetDetection[]>([])
  const [busy, setBusy] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)

  /** Attaches files. A null kind leaves it to the engine to work out. */
  async function upload(documentKind: string | null, files: FileList | null, key: string) {
    if (!files || files.length === 0) return
    setBusy(key)
    setError(null)
    try {
      const result = await investigationApi.uploadDocuments(caseId, documentKind, Array.from(files))
      setRejections(result.rejected)
      setDetections(documentKind ? [] : result.detected)
      onRefresh()
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Upload failed.')
    } finally {
      setBusy(null)
    }
  }

  async function assign(sheetId: string, payload: { documentKind?: string; included?: boolean }) {
    setBusy(sheetId)
    setError(null)
    try {
      await investigationApi.assignSheet(caseId, sheetId, payload)
      setDetections([])
      onRefresh()
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not reassign the sheet.')
    } finally {
      setBusy(null)
    }
  }

  async function detach(documentId: string) {
    setBusy(documentId)
    setError(null)
    try {
      await investigationApi.detachDocument(caseId, documentId)
      setDetections([])
      onRefresh()
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not detach the workbook.')
    } finally {
      setBusy(null)
    }
  }

  const hasRounds = summary.rounds.length > 0
  const nextTrigger = hasRounds ? 'ENHANCED' : 'INITIAL'
  // Kinds with nothing attached stay out of the way unless they are core.
  const slots = summary.pack.filter((slot) => slot.core || slot.sheets.length > 0)

  return (
    <div className="space-y-5">
      {/* Readiness: says plainly what will and will not run. */}
      <section className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-brand-200 bg-brand-50/60 px-5 py-4">
        <div className="min-w-0">
          <p className="text-sm font-semibold text-brand-800">{summary.readiness.message}</p>
          <p className="mt-1 text-xs text-brand-900/70">
            Will run: {summary.readiness.will_run.join(' · ') || 'nothing yet'}
          </p>
          {summary.readiness.will_skip.length > 0 ? (
            <p className="mt-0.5 text-xs text-slate-600">
              Will be skipped: {summary.readiness.will_skip.join(' · ')}
            </p>
          ) : null}
        </div>
        <button
          type="button"
          className="btn-primary shrink-0"
          disabled={!summary.readiness.can_run || isRunning}
          onClick={() => onRunRound(nextTrigger)}
        >
          <SparkIcon />
          {isRunning
            ? 'Running…'
            : hasRounds
              ? `Run Enhanced Investigation (Round ${summary.rounds.length + 1})`
              : 'Run Initial Investigation'}
        </button>
      </section>

      {error ? <StateNotice tone="error" title="Upload problem" message={error} /> : null}

      {rejections.length > 0 ? (
        <div className="rounded-lg border border-amber-200 bg-amber-50 px-4 py-3" role="alert">
          <div className="flex items-start justify-between gap-3">
            <div>
              <p className="text-sm font-semibold text-amber-900">
                {rejections.length} file{rejections.length === 1 ? '' : 's'} not attached
              </p>
              <ul className="mt-1.5 space-y-1">
                {rejections.map((rejection) => (
                  <li key={rejection.filename} className="text-sm text-amber-800">
                    <span className="font-medium">{rejection.filename}</span> — {rejection.reason}
                  </li>
                ))}
              </ul>
            </div>
            <button type="button" onClick={() => setRejections([])} aria-label="Dismiss"
                    className="rounded p-1 text-amber-700 transition hover:bg-amber-100">
              <CloseIcon className="h-4 w-4" />
            </button>
          </div>
        </div>
      ) : null}

      <section>
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h2 className="text-sm font-semibold text-slate-900">Investigation Pack</h2>
          <p className="text-xs text-slate-500">
            {countSheets(summary)} worksheet{countSheets(summary) === 1 ? '' : 's'} attached
          </p>
        </div>
        <p className="mt-1 text-sm text-slate-500">
          Attach whatever the taxpayer sent. Every sheet of every workbook is read and identified,
          and sheets of the same kind are analysed as one population — so a year can arrive as
          twelve files, or a whole pack as three tabs of one.
        </p>

        <DropZone
          busy={busy === 'pack'}
          onUpload={(files) => upload(null, files, 'pack')}
        />

        {detections.length > 0 ? (
          <DetectionReport detections={detections} onDismiss={() => setDetections([])} />
        ) : null}

        {summary.unassigned.length > 0 ? (
          <UnassignedSheets
            sheets={summary.unassigned}
            options={summary.kindOptions}
            busy={busy}
            onAssign={assign}
            onDetach={detach}
          />
        ) : null}

        <div className="mt-3 grid gap-3 lg:grid-cols-3">
          {slots.map((slot) => (
            <PackCard
              key={slot.documentKind}
              slot={slot}
              options={summary.kindOptions}
              busy={busy}
              onUpload={(files) => upload(slot.documentKind, files, slot.documentKind)}
              onAssign={assign}
              onDetach={detach}
            />
          ))}
        </div>
      </section>

      <section>
        <h2 className="text-sm font-semibold text-slate-900">Additional Evidence Received</h2>
        {summary.additionalEvidence.length === 0 ? (
          <div className="mt-3">
            <EmptyState
              title="Nothing received yet"
              message="Additional documents requested during the investigation will appear here once received."
            />
          </div>
        ) : (
          <ul className="mt-3 divide-y divide-slate-100 overflow-hidden rounded-xl border border-slate-200 bg-white">
            {summary.additionalEvidence.map((document) => (
              <li key={document.id} className="flex items-start gap-3 px-4 py-3">
                <span className="mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-slate-100 text-slate-600">
                  <SpreadsheetIcon className="h-5 w-5" />
                </span>
                <div className="min-w-0 flex-1">
                  <p className="truncate text-sm font-medium text-slate-900">{document.filename}</p>
                  <p className="mt-0.5 text-xs text-slate-500">
                    {document.kindLabel}
                    {document.rowCount ? ` · ${document.rowCount} rows` : ''} · received{' '}
                    {formatDateTime(document.uploadedAt)}
                    {document.requestNumber ? ` · ${document.requestNumber}` : ''}
                  </p>
                  {document.relatedFlags.length > 0 ? (
                    <p className="mt-1 text-xs text-slate-500">Relates to: {document.relatedFlags.join(', ')}</p>
                  ) : null}
                </div>
                <div className="flex shrink-0 flex-col items-end gap-1">
                  <Chip label={humanise(document.validationStatus)} tone={STATUS_TONE[document.validationStatus]} />
                  {document.sufficiency ? (
                    <Chip
                      label={humanise(document.sufficiency)}
                      tone={
                        document.sufficiency === 'SUFFICIENT'
                          ? 'bg-brand-50 text-brand-700 ring-brand-200'
                          : 'bg-slate-100 text-slate-500 ring-slate-200'
                      }
                    />
                  ) : null}
                </div>
              </li>
            ))}
          </ul>
        )}
        {summary.additionalEvidence.length > 0 ? (
          <div className="mt-3">
            <Notice>
              Receiving a document does not make the evidence sufficient. Sufficiency is a reviewer's
              judgement, recorded separately.
            </Notice>
          </div>
        ) : null}
      </section>
    </div>
  )
}

function countSheets(summary: InvestigationSummary): number {
  return summary.pack.reduce((total, slot) => total + slot.sheets.length, 0) + summary.unassigned.length
}

/** The way in: any workbook, any number, nothing chosen up front. */
function DropZone({ busy, onUpload }: { busy: boolean; onUpload: (files: FileList | null) => void }) {
  const inputRef = useRef<HTMLInputElement>(null)
  const [dragging, setDragging] = useState(false)
  const depth = useRef(0)

  return (
    <div
      data-testid="pack-dropzone"
      onDragEnter={(event) => { event.preventDefault(); depth.current += 1; setDragging(true) }}
      onDragOver={(event) => event.preventDefault()}
      onDragLeave={(event) => {
        event.preventDefault()
        depth.current -= 1
        if (depth.current <= 0) { depth.current = 0; setDragging(false) }
      }}
      onDrop={(event) => {
        event.preventDefault(); depth.current = 0; setDragging(false); onUpload(event.dataTransfer.files)
      }}
      className={`mt-3 flex flex-col items-center justify-center gap-2 rounded-xl border-2 border-dashed px-6 py-7 text-center transition ${
        dragging ? 'border-brand-600 bg-brand-50' : 'border-slate-300 bg-slate-50/60'
      }`}
    >
      <UploadIcon className="h-6 w-6 text-slate-400" />
      <p className="text-sm font-medium text-slate-700">
        {busy ? 'Reading the workbooks…' : dragging ? 'Drop them here' : 'Drop Excel workbooks here'}
      </p>
      <p className="max-w-md text-xs text-slate-500">
        Any number of files, any type. Each sheet is identified on its own, and anything the engine
        cannot place is put to you rather than guessed.
      </p>
      <button type="button" className="btn-secondary mt-1" disabled={busy}
              onClick={() => inputRef.current?.click()}>
        Browse files
      </button>
      <input
        ref={inputRef}
        type="file"
        accept=".xlsx,.xlsm,.xls"
        multiple
        className="hidden"
        onChange={(event) => { onUpload(event.target.files); event.target.value = '' }}
      />
    </div>
  )
}

/** What the engine made of what was just attached, and why. */
function DetectionReport({
  detections,
  onDismiss,
}: {
  detections: SheetDetection[]
  onDismiss: () => void
}) {
  return (
    <div className="mt-3 rounded-lg border border-slate-200 bg-white px-4 py-3">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0 flex-1">
          <p className="text-sm font-semibold text-slate-900">
            {detections.length} sheet{detections.length === 1 ? '' : 's'} read
          </p>
          <ul className="mt-2 space-y-1.5">
            {detections.map((entry) => (
              <li key={`${entry.filename}:${entry.sheetName}`} className="text-xs">
                <span className="font-medium text-slate-700">{entry.filename}</span>
                <span className="text-slate-400"> / {entry.sheetName}</span>
                {' → '}
                {entry.kindLabel ? (
                  <span className="font-medium text-brand-700">{entry.kindLabel}</span>
                ) : (
                  <span className="font-medium text-amber-700">needs your decision</span>
                )}
                <span className="text-slate-500"> — {entry.reason}</span>
              </li>
            ))}
          </ul>
        </div>
        <button type="button" onClick={onDismiss} aria-label="Dismiss"
                className="rounded p-1 text-slate-400 transition hover:bg-slate-100 hover:text-slate-600">
          <CloseIcon className="h-4 w-4" />
        </button>
      </div>
    </div>
  )
}

/** Sheets nothing will analyse until the auditor says what they are. */
function UnassignedSheets({
  sheets,
  options,
  busy,
  onAssign,
  onDetach,
}: {
  sheets: PackSheet[]
  options: DocumentKindOption[]
  busy: string | null
  onAssign: (sheetId: string, payload: { documentKind?: string; included?: boolean }) => void
  onDetach: (documentId: string) => void
}) {
  return (
    <div className="mt-3 rounded-xl border border-amber-200 bg-amber-50/70 px-4 py-3">
      <p className="text-sm font-semibold text-amber-900">
        {sheets.length} sheet{sheets.length === 1 ? '' : 's'} waiting on you
      </p>
      <p className="mt-0.5 text-xs text-amber-800">
        Nothing is analysed until a sheet has a kind. What a sheet is decides which rules run against
        it and whether its VAT is output or input, so it is not guessed.
      </p>
      <ul className="mt-2.5 space-y-2">
        {sheets.map((sheet) => (
          <li key={sheet.id} className="rounded-lg border border-amber-200 bg-white px-3 py-2.5">
            <div className="flex flex-wrap items-start justify-between gap-2">
              <div className="min-w-0">
                <p className="truncate text-sm font-medium text-slate-900">
                  {sheet.filename}
                  <span className="font-normal text-slate-400"> / {sheet.sheetName}</span>
                </p>
                <p className="mt-0.5 text-xs text-slate-500">
                  {sheet.dataRows.toLocaleString('en-GB')} row{sheet.dataRows === 1 ? '' : 's'}
                  {sheet.detectionReason ? ` · ${sheet.detectionReason}` : ''}
                </p>
              </div>
              <div className="flex shrink-0 items-center gap-2">
                <KindPicker
                  value={sheet.documentKind}
                  options={options}
                  suggested={sheet.alternatives.map((alt) => alt.documentKind)}
                  disabled={busy === sheet.id}
                  onChange={(documentKind) => onAssign(sheet.id, { documentKind })}
                />
                <button
                  type="button"
                  aria-label={`Detach ${sheet.filename}`}
                  disabled={busy === sheet.documentId}
                  onClick={() => onDetach(sheet.documentId)}
                  className="rounded p-1.5 text-slate-400 transition hover:bg-rose-50 hover:text-rose-600"
                >
                  <TrashIcon className="h-4 w-4" />
                </button>
              </div>
            </div>
          </li>
        ))}
      </ul>
    </div>
  )
}

/** The kinds a sheet can be. Candidates the engine weighed come first. */
function KindPicker({
  value,
  options,
  suggested = [],
  compact = false,
  disabled,
  onChange,
}: {
  value: string | null
  options: DocumentKindOption[]
  suggested?: string[]
  compact?: boolean
  disabled?: boolean
  onChange: (documentKind: string) => void
}) {
  const preferred = options.filter((option) => suggested.includes(option.value))
  const rest = options.filter((option) => !suggested.includes(option.value))

  return (
    <select
      value={value ?? ''}
      disabled={disabled}
      aria-label="What this sheet is"
      onChange={(event) => { if (event.target.value) onChange(event.target.value) }}
      className={`shrink-0 rounded-md border border-slate-300 bg-white text-slate-700 shadow-sm disabled:opacity-50 ${
        compact ? 'max-w-[7.5rem] px-1 py-0.5 text-[11px]' : 'px-2 py-1.5 text-xs'
      }`}
    >
      <option value="">Choose a kind…</option>
      {preferred.length > 0 ? (
        <optgroup label="Suggested">
          {preferred.map((option) => (
            <option key={option.value} value={option.value}>{option.label}</option>
          ))}
        </optgroup>
      ) : null}
      {preferred.length > 0 ? (
        <optgroup label="All types">
          {rest.map((option) => (
            <option key={option.value} value={option.value}>{option.label}</option>
          ))}
        </optgroup>
      ) : (
        rest.map((option) => (
          <option key={option.value} value={option.value}>{option.label}</option>
        ))
      )}
    </select>
  )
}

function PackCard({
  slot,
  options,
  busy,
  onUpload,
  onAssign,
  onDetach,
}: {
  slot: PackSlot
  options: DocumentKindOption[]
  busy: string | null
  onUpload: (files: FileList | null) => void
  onAssign: (sheetId: string, payload: { documentKind?: string; included?: boolean }) => void
  onDetach: (documentId: string) => void
}) {
  const inputRef = useRef<HTMLInputElement>(null)
  const [dragging, setDragging] = useState(false)
  const depth = useRef(0)
  const empty = slot.sheets.length === 0

  return (
    <div
      data-testid={`pack-slot-${slot.documentKind}`}
      onDragEnter={(event) => { event.preventDefault(); depth.current += 1; setDragging(true) }}
      onDragOver={(event) => event.preventDefault()}
      onDragLeave={(event) => {
        event.preventDefault()
        depth.current -= 1
        if (depth.current <= 0) { depth.current = 0; setDragging(false) }
      }}
      onDrop={(event) => {
        event.preventDefault(); depth.current = 0; setDragging(false); onUpload(event.dataTransfer.files)
      }}
      className={`flex flex-col rounded-xl border bg-white p-4 transition ${
        dragging ? 'border-brand-600 bg-brand-50' : empty ? 'border-dashed border-slate-300' : 'border-slate-200'
      }`}
    >
      <div className="flex items-start justify-between gap-2">
        <h3 className="text-sm font-semibold text-slate-900">{slot.label}</h3>
        <Chip label={humanise(slot.status)} tone={STATUS_TONE[slot.status] ?? STATUS_TONE.UPLOADED} />
      </div>

      {empty ? (
        <div className="mt-4 flex flex-1 flex-col items-center justify-center gap-2 py-4 text-center">
          <UploadIcon className="h-5 w-5 text-slate-400" />
          <p className="text-xs text-slate-500">
            {dragging ? `Drop the ${slot.label} here` : `Drag the ${slot.label} here`}
          </p>
        </div>
      ) : (
        <>
          {/* Combined figures first: this is what the rules see. */}
          <dl className="mt-3 space-y-1.5 text-xs">
            {slot.periodFrom ? (
              <div className="text-slate-500">Period {slot.periodFrom} → {slot.periodTo}</div>
            ) : null}
            {slot.invoiceCount !== null ? (
              <div className="text-slate-500">
                {slot.invoiceCount.toLocaleString('en-GB')}{' '}
                {slot.documentKind.endsWith('REGISTER') ? 'invoices' : 'rows'}
              </div>
            ) : null}
            {slot.totalAmount ? (
              <div className="flex justify-between gap-2">
                <span className="text-slate-500">Value</span>
                <Figure value={sar(slot.totalAmount)} className="text-xs" />
              </div>
            ) : null}
            {slot.totalVat ? (
              <div className="flex justify-between gap-2">
                <span className="text-slate-500">VAT</span>
                <Figure value={sar(slot.totalVat)} className="text-xs" />
              </div>
            ) : null}
            {slot.skippedRows > 0 ? (
              <div className="text-slate-500">{slot.skippedRows} non-invoice row(s) skipped</div>
            ) : null}
            {slot.missingFields.length > 0 ? (
              <div className="text-amber-700">Unmapped: {slot.missingFields.join(', ')}</div>
            ) : null}
            {slot.parseError ? <div className="text-rose-600">{slot.parseError}</div> : null}
            {!slot.analysed ? (
              <div className="text-slate-500">Held on the case. No rules read this type yet.</div>
            ) : null}
          </dl>

          <ul className="mt-3 space-y-2 border-t border-slate-100 pt-2.5">
            {slot.sheets.map((sheet) => (
              <li key={sheet.id}>
                <p className="truncate text-xs font-medium text-slate-700" title={sheet.filename}>
                  {sheet.filename}
                </p>
                <div className="mt-0.5 flex items-center gap-2">
                  <p className="min-w-0 flex-1 truncate text-[11px] text-slate-400">
                    {sheet.sheetName}
                    {sheet.parsedRows ? ` · ${sheet.parsedRows.toLocaleString('en-GB')} rows` : ''}
                    {sheet.assignedBy === 'AUDITOR_CONFIRMED' ? ' · set by you' : ''}
                  </p>
                  <KindPicker
                    value={sheet.documentKind}
                    options={options}
                    compact
                    disabled={busy === sheet.id}
                    onChange={(documentKind) => onAssign(sheet.id, { documentKind })}
                  />
                  <button
                    type="button"
                    aria-label={`Detach ${sheet.filename}`}
                    disabled={busy === sheet.documentId}
                    onClick={() => onDetach(sheet.documentId)}
                    className="shrink-0 rounded p-1 text-slate-400 transition hover:bg-rose-50 hover:text-rose-600"
                  >
                    <TrashIcon className="h-3.5 w-3.5" />
                  </button>
                </div>
              </li>
            ))}
          </ul>
        </>
      )}

      <button
        type="button"
        onClick={() => inputRef.current?.click()}
        disabled={busy === slot.documentKind}
        className="btn-secondary mt-4 w-full justify-center text-xs"
      >
        {busy === slot.documentKind
          ? 'Reading…'
          : empty
            ? `Attach ${slot.label}`
            : `Add another ${slot.label}`}
      </button>
      <input
        ref={inputRef}
        type="file"
        accept=".xlsx,.xlsm,.xls"
        multiple
        className="hidden"
        onChange={(event) => { onUpload(event.target.files); event.target.value = '' }}
      />
    </div>
  )
}
