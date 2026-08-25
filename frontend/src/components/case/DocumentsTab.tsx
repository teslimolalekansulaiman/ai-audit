import { useRef, useState } from 'react'
import { useCaseDocuments } from '../../hooks/useCaseDocuments'
import { caseApi } from '../../lib/api'
import { formatBytes, formatDateTime } from '../../lib/format'
import type { AuditCase } from '../../types'
import { CloseIcon, DownloadIcon, SpreadsheetIcon, TrashIcon, UploadIcon } from '../Icons'
import { StateNotice } from '../StateNotice'

/** Extensions the backend accepts; also what the file picker offers. */
const ACCEPT = '.xlsx,.xlsm'

export function DocumentsTab({ auditCase }: { auditCase: AuditCase }) {
  const { documents, isLoading, error, isUploading, rejections, upload, remove, dismissRejections, reload } =
    useCaseDocuments(auditCase.id)

  const [isDragging, setIsDragging] = useState(false)
  const inputRef = useRef<HTMLInputElement>(null)
  // Drag events fire for child elements too, so depth tracks real enter/leave.
  const dragDepth = useRef(0)

  function handleFiles(list: FileList | null) {
    if (!list || list.length === 0) return
    void upload(Array.from(list))
  }

  function onDragEnter(event: React.DragEvent) {
    event.preventDefault()
    dragDepth.current += 1
    setIsDragging(true)
  }

  function onDragLeave(event: React.DragEvent) {
    event.preventDefault()
    dragDepth.current -= 1
    if (dragDepth.current <= 0) {
      dragDepth.current = 0
      setIsDragging(false)
    }
  }

  function onDrop(event: React.DragEvent) {
    event.preventDefault()
    dragDepth.current = 0
    setIsDragging(false)
    handleFiles(event.dataTransfer.files)
  }

  return (
    <div className="space-y-5">
      <section>
        <h2 className="text-sm font-semibold text-slate-900">Attach taxpayer workbooks</h2>
        <p className="mt-1 text-sm text-slate-500">
          Drag Excel files into the area below, or use Insert files. Several workbooks can be attached at
          once.
        </p>
      </section>

      {/* Drop zone. The whole area is a button so keyboard users get the picker too. */}
      <div
        onDragEnter={onDragEnter}
        onDragOver={(event) => event.preventDefault()}
        onDragLeave={onDragLeave}
        onDrop={onDrop}
        data-testid="document-dropzone"
        className={`rounded-xl border-2 border-dashed px-6 py-10 text-center transition ${
          isDragging ? 'border-brand-600 bg-brand-50' : 'border-slate-300 bg-white'
        }`}
      >
        <span
          className={`mx-auto flex h-12 w-12 items-center justify-center rounded-full transition ${
            isDragging ? 'bg-brand-600 text-white' : 'bg-slate-100 text-slate-500'
          }`}
        >
          <UploadIcon className="h-5 w-5" />
        </span>
        <p className="mt-3 text-sm font-medium text-slate-800">
          {isDragging ? 'Drop the workbooks to attach them' : 'Drag and drop Excel files here'}
        </p>
        <p className="mt-1 text-xs text-slate-500">.xlsx or .xlsm, up to 10 MB each</p>

        <button
          type="button"
          onClick={() => inputRef.current?.click()}
          disabled={isUploading}
          className="btn-primary mt-4"
        >
          <UploadIcon className="h-4 w-4" />
          {isUploading ? 'Attaching...' : 'Insert files'}
        </button>

        <input
          ref={inputRef}
          type="file"
          multiple
          accept={ACCEPT}
          className="sr-only"
          aria-label="Insert Excel files"
          onChange={(event) => {
            handleFiles(event.target.files)
            // Reset so re-selecting the same file fires change again.
            event.target.value = ''
          }}
        />
      </div>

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
            <button
              type="button"
              onClick={dismissRejections}
              aria-label="Dismiss"
              className="rounded p-1 text-amber-700 transition hover:bg-amber-100"
            >
              <CloseIcon className="h-4 w-4" />
            </button>
          </div>
        </div>
      ) : null}

      {error ? (
        <StateNotice
          tone="error"
          title="Attachment problem"
          message={error}
          action={{ label: 'Retry', onClick: reload }}
        />
      ) : isLoading ? (
        <StateNotice tone="loading" title="Loading attachments" message="Fetching this case's evidence." />
      ) : documents.length === 0 ? (
        <div className="rounded-xl border border-slate-200 bg-white px-6 py-10 text-center">
          <p className="text-sm font-medium text-slate-700">No workbooks attached yet</p>
          <p className="mt-1 text-sm text-slate-500">
            Attached files become the evidence base for this audit case.
          </p>
        </div>
      ) : (
        <section>
          <h3 className="mb-2 text-sm font-semibold text-slate-900">
            Attached workbooks
            <span className="ml-2 text-xs font-normal text-slate-500">
              {documents.length} file{documents.length === 1 ? '' : 's'}
            </span>
          </h3>
          <ul
            data-testid="attached-documents"
            className="divide-y divide-slate-100 overflow-hidden rounded-xl border border-slate-200 bg-white"
          >
            {documents.map((document) => (
              <li key={document.id} className="flex items-start gap-3 px-4 py-3">
                <span className="mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-brand-50 text-brand-700">
                  <SpreadsheetIcon className="h-5 w-5" />
                </span>

                <div className="min-w-0 flex-1">
                  <p className="truncate text-sm font-medium text-slate-900" title={document.filename}>
                    {document.filename}
                  </p>
                  <p className="mt-0.5 text-xs text-slate-500">
                    {formatBytes(document.sizeBytes)} · {document.totalRows} row
                    {document.totalRows === 1 ? '' : 's'} · attached {formatDateTime(document.uploadedAt)}
                  </p>
                  <ul className="mt-1.5 flex flex-wrap gap-1">
                    {document.sheetNames.map((sheet) => (
                      <li
                        key={sheet}
                        className="rounded bg-slate-100 px-1.5 py-0.5 text-[11px] font-medium text-slate-600"
                      >
                        {sheet}
                      </li>
                    ))}
                  </ul>
                </div>

                <div className="flex shrink-0 gap-1">
                  <a
                    href={caseApi.downloadUrl(auditCase.id, document.id)}
                    download={document.filename}
                    aria-label={`Download ${document.filename}`}
                    className="rounded-md p-2 text-slate-500 transition hover:bg-slate-100 hover:text-slate-700"
                  >
                    <DownloadIcon />
                  </a>
                  <button
                    type="button"
                    onClick={() => void remove(document.id)}
                    aria-label={`Remove ${document.filename}`}
                    className="rounded-md p-2 text-slate-500 transition hover:bg-rose-50 hover:text-rose-600"
                  >
                    <TrashIcon />
                  </button>
                </div>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  )
}
