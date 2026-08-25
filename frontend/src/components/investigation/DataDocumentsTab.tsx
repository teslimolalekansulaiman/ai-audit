import { useRef, useState } from 'react'
import { investigationApi } from '../../investigation/api'
import { humanise, sar } from '../../investigation/display'
import type { InvestigationSummary, PackSlot } from '../../investigation/types'
import { CloseIcon, SparkIcon, SpreadsheetIcon, UploadIcon } from '../Icons'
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
  const [busySlot, setBusySlot] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)

  async function upload(documentKind: string, files: FileList | null, requestItemId?: string) {
    if (!files || files.length === 0) return
    setBusySlot(documentKind)
    setError(null)
    try {
      const result = await investigationApi.uploadDocuments(
        caseId, documentKind, Array.from(files), requestItemId,
      )
      setRejections(result.rejected)
      onRefresh()
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Upload failed.')
    } finally {
      setBusySlot(null)
    }
  }

  const hasRounds = summary.rounds.length > 0
  const nextTrigger = hasRounds ? 'ENHANCED' : 'INITIAL'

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
        <h2 className="text-sm font-semibold text-slate-900">Initial Investigation Pack</h2>
        <p className="mt-1 text-sm text-slate-500">
          The three documents the investigation starts from. Totals are computed from the parsed rows.
        </p>
        <div className="mt-3 grid gap-3 lg:grid-cols-3">
          {summary.pack.map((slot) => (
            <PackCard
              key={slot.documentKind}
              slot={slot}
              busy={busySlot === slot.documentKind}
              onUpload={(files) => upload(slot.documentKind, files)}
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

function PackCard({
  slot,
  busy,
  onUpload,
}: {
  slot: PackSlot
  busy: boolean
  onUpload: (files: FileList | null) => void
}) {
  const inputRef = useRef<HTMLInputElement>(null)
  const [dragging, setDragging] = useState(false)
  const depth = useRef(0)
  const empty = slot.status === 'NOT_UPLOADED'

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
        <dl className="mt-3 flex-1 space-y-1.5 text-xs">
          <div className="truncate text-slate-700" title={slot.filename ?? ''}>{slot.filename}</div>
          {slot.periodFrom ? (
            <div className="text-slate-500">Period {slot.periodFrom} → {slot.periodTo}</div>
          ) : null}
          {slot.invoiceCount !== null ? (
            <div className="text-slate-500">{slot.invoiceCount.toLocaleString('en-GB')} invoices</div>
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
          {slot.uploadedAt ? (
            <div className="text-slate-400">Uploaded {formatDateTime(slot.uploadedAt)}</div>
          ) : null}
          {slot.skippedRows > 0 ? (
            <div className="text-slate-500">{slot.skippedRows} non-invoice row(s) skipped</div>
          ) : null}
          {slot.missingFields.length > 0 ? (
            <div className="text-amber-700">Unmapped: {slot.missingFields.join(', ')}</div>
          ) : null}
          {slot.parseError ? <div className="text-rose-600">{slot.parseError}</div> : null}
        </dl>
      )}

      <button
        type="button"
        onClick={() => inputRef.current?.click()}
        disabled={busy}
        className={`${empty ? 'btn-primary' : 'btn-secondary'} mt-3 w-full py-1.5 text-xs`}
      >
        <UploadIcon className="h-3.5 w-3.5" />
        {busy ? 'Processing…' : empty ? 'Insert file' : 'Replace'}
      </button>
      <input
        ref={inputRef}
        type="file"
        accept=".xlsx,.xlsm"
        className="sr-only"
        aria-label={`Insert ${slot.label}`}
        onChange={(event) => { onUpload(event.target.files); event.target.value = '' }}
      />
    </div>
  )
}
