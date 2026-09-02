import { useEffect, useRef, useState } from 'react'
import { investigationApi } from '../../investigation/api'
import type { Correspondence, CorrespondenceKind } from '../../investigation/types'
import { formatBytes, formatDay } from '../../lib/format'
import { CloseIcon, DownloadIcon, SpreadsheetIcon, TrashIcon, UploadIcon } from '../Icons'
import { StateNotice } from '../StateNotice'
import { Chip, EmptyState, Notice, Panel } from './primitives'

const STATUS_TONE: Record<string, string> = {
  DRAFT: 'bg-slate-100 text-slate-600 ring-slate-200',
  IN_REVIEW: 'bg-sky-50 text-sky-700 ring-sky-200',
  APPROVED: 'bg-brand-50 text-brand-700 ring-brand-200',
  SENT: 'bg-brand-50 text-brand-700 ring-brand-200',
  SUPERSEDED: 'bg-slate-100 text-slate-400 ring-slate-200',
}

const KINDS: { value: CorrespondenceKind; label: string }[] = [
  { value: 'INFORMATION_REQUEST', label: 'Information request' },
  { value: 'FOLLOW_UP_REQUEST', label: 'Follow-up request' },
  { value: 'FINDINGS_COMMUNICATION', label: 'Findings communication' },
]

/** What the placeholder shows: the shape of the email, never its content. */
const PLACEHOLDER = `Paste the email exactly as you sent it, for example:

Dear Sir/Madam,

Your VAT returns for the period … have been selected for audit. Please provide
the following within … working days:

  1. …
  2. …

Attached is the schedule to be completed and returned with the above.`

/**
 * What the taxpayer was told, and what went out with it.
 *
 * The platform sends nothing and this does not pretend otherwise. The email
 * went from the auditor's own mailbox; what is recorded here is their account
 * of it, filed on the case beside the answers - so a register that arrives can
 * be read against what was actually asked for, on the template it was asked on.
 *
 * The attachments are the reason this is not just a notes field. A blank
 * schedule sent out and the filled one sent back are different documents, and
 * the platform keeps them apart absolutely: an outbound file is stored, never
 * parsed, and never counted as anything the taxpayer supplied.
 */
export function TaxpayerCorrespondenceTab({ caseId }: { caseId: string }) {
  const [items, setItems] = useState<Correspondence[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [reload, setReload] = useState(0)

  useEffect(() => {
    let cancelled = false
    investigationApi
      .correspondence(caseId)
      .then((view) => { if (!cancelled) { setItems(view.items); setError(null) } })
      .catch((cause: unknown) => {
        if (!cancelled) {
          setError(cause instanceof Error ? cause.message : 'Could not load the correspondence.')
        }
      })
    return () => { cancelled = true }
  }, [caseId, reload])

  const refresh = () => setReload((value) => value + 1)
  const recorded = (items ?? []).filter((item) => item.origin === 'RECORDED')
  const drafted = (items ?? []).filter((item) => item.origin === 'COMPOSED')

  return (
    <div className="space-y-5">
      <Composer caseId={caseId} onRecorded={refresh} />

      {error ? <StateNotice tone="error" title="Could not load" message={error} /> : null}

      <section>
        <h2 className="text-sm font-semibold text-slate-900">Sent to the taxpayer</h2>
        <p className="mt-0.5 text-xs text-slate-500">
          What has actually gone out, newest first. Recorded by you — nothing here was sent by the
          platform.
        </p>
        {items === null ? (
          <div className="mt-3">
            <StateNotice tone="loading" title="Loading" message="Fetching the correspondence." />
          </div>
        ) : recorded.length === 0 ? (
          <div className="mt-3">
            <EmptyState
              title="Nothing recorded yet"
              message="Paste the email you sent the taxpayer above, with the workbooks you asked them to fill in."
            />
          </div>
        ) : (
          <ul className="mt-3 space-y-3">
            {recorded.map((letter) => (
              <RecordedLetter key={letter.id} caseId={caseId} letter={letter} onChanged={refresh} />
            ))}
          </ul>
        )}
      </section>

      {/* Drafts the platform composed. Listed rather than edited here: they are
          worked where they are produced, and an auditor looking at what was
          sent needs to know a draft exists that has not been. */}
      {drafted.length > 0 ? (
        <section>
          <h2 className="text-sm font-semibold text-slate-900">Drafted on the case</h2>
          <p className="mt-0.5 text-xs text-slate-500">
            Composed from approved request items. A draft is not correspondence until you send it and
            record it above.
          </p>
          <ul className="mt-3 divide-y divide-slate-100 overflow-hidden rounded-xl border border-slate-200 bg-white">
            {drafted.map((letter) => (
              <li key={letter.id} className="flex flex-wrap items-baseline justify-between gap-2 px-4 py-3">
                <span className="min-w-0">
                  <span className="text-sm font-medium text-slate-900">{letter.subject}</span>
                  <span className="ml-2 text-xs text-slate-500">
                    {letter.kindLabel}
                    {letter.requestNumber ? ` · ${letter.requestNumber}` : ''} · v{letter.version}
                  </span>
                </span>
                <Chip label={humaniseStatus(letter.status)} tone={STATUS_TONE[letter.status] ?? STATUS_TONE.DRAFT} />
              </li>
            ))}
          </ul>
        </section>
      ) : null}
    </div>
  )
}

function humaniseStatus(status: string): string {
  return status.charAt(0) + status.slice(1).toLowerCase().replace(/_/g, ' ')
}

/** The box the auditor pastes into, and the files that went with it. */
function Composer({ caseId, onRecorded }: { caseId: string; onRecorded: () => void }) {
  const [kind, setKind] = useState<CorrespondenceKind>('INFORMATION_REQUEST')
  const [subject, setSubject] = useState('')
  const [body, setBody] = useState('')
  const [recipient, setRecipient] = useState('')
  const [sentAt, setSentAt] = useState('')
  const [files, setFiles] = useState<File[]>([])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [rejected, setRejected] = useState<{ filename: string; reason: string }[]>([])

  const ready = subject.trim().length > 0 && body.trim().length > 0

  async function record() {
    setBusy(true)
    setError(null)
    setRejected([])
    try {
      const result = await investigationApi.recordSentCorrespondence(
        caseId,
        {
          subject,
          body,
          recipient,
          // A date with no time is midnight, which is what the auditor means by
          // "I sent it on the 3rd". An empty box means now.
          sentAt: sentAt ? new Date(sentAt).toISOString() : null,
          kind,
        },
        files,
      )
      setRejected(result.rejected ?? [])
      if ((result.rejected ?? []).length === 0) {
        // The recipient is deliberately kept: the follow-up goes to the same
        // address, and retyping it is the sort of friction that gets a record
        // filed carelessly or not at all.
        setSubject('')
        setBody('')
        setFiles([])
        setSentAt('')
      }
      onRecorded()
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'The email could not be recorded.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <Panel
      title="Record an email you have sent"
      subtitle="The request that went to the taxpayer, kept word for word, with the workbooks you asked them to fill in."
    >
      <div className="space-y-3 px-5 py-4">
        <div className="grid gap-3 sm:grid-cols-3">
          <label className="block text-xs font-medium text-slate-600">
            Sent to
            <input
              type="text"
              value={recipient}
              onChange={(event) => setRecipient(event.target.value)}
              placeholder="finance@taxpayer.example"
              className="field-input mt-1 w-full text-sm"
            />
          </label>
          <label className="block text-xs font-medium text-slate-600">
            Sent on
            <input
              type="date"
              value={sentAt}
              onChange={(event) => setSentAt(event.target.value)}
              className="field-input mt-1 w-full text-sm"
            />
          </label>
          <label className="block text-xs font-medium text-slate-600">
            What it is
            <select
              value={kind}
              onChange={(event) => setKind(event.target.value as CorrespondenceKind)}
              className="field-input mt-1 w-full text-sm"
            >
              {KINDS.map((option) => (
                <option key={option.value} value={option.value}>{option.label}</option>
              ))}
            </select>
          </label>
        </div>

        <label className="block text-xs font-medium text-slate-600">
          Subject
          <input
            type="text"
            value={subject}
            onChange={(event) => setSubject(event.target.value)}
            placeholder="VAT audit — documents required"
            className="field-input mt-1 w-full text-sm"
          />
        </label>

        <label className="block text-xs font-medium text-slate-600">
          The email
          <textarea
            rows={12}
            value={body}
            onChange={(event) => setBody(event.target.value)}
            placeholder={PLACEHOLDER}
            dir="auto"
            className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 font-mono text-[13px]
                       leading-relaxed text-slate-900 placeholder:text-slate-400
                       focus:border-brand-500 focus:outline-none"
          />
        </label>

        <AttachmentPicker files={files} onChange={setFiles} disabled={busy} />

        {rejected.length > 0 ? (
          <div className="rounded-lg border border-amber-200 bg-amber-50 px-4 py-3" role="alert">
            <p className="text-sm font-semibold text-amber-900">
              {rejected.length} file{rejected.length === 1 ? '' : 's'} not attached
            </p>
            <ul className="mt-1.5 space-y-1">
              {rejected.map((entry) => (
                <li key={entry.filename} className="text-sm text-amber-800">
                  <span className="font-medium">{entry.filename}</span> — {entry.reason}
                </li>
              ))}
            </ul>
          </div>
        ) : null}

        {error ? <StateNotice tone="error" title="Not recorded" message={error} /> : null}

        <div className="flex flex-wrap items-center gap-3">
          <button type="button" className="btn-primary" disabled={!ready || busy} onClick={() => void record()}>
            {busy ? 'Recording…' : 'Record what was sent'}
          </button>
          <p className="text-xs text-slate-500">
            Nothing is sent from here. This is the record of an email you have already sent.
          </p>
        </div>
      </div>
    </Panel>
  )
}

/** The files going out with the email, before it is recorded. */
function AttachmentPicker({
  files,
  onChange,
  disabled,
}: {
  files: File[]
  onChange: (files: File[]) => void
  disabled: boolean
}) {
  const inputRef = useRef<HTMLInputElement>(null)
  const [dragging, setDragging] = useState(false)
  const depth = useRef(0)

  function add(incoming: FileList | null) {
    if (!incoming || incoming.length === 0) return
    const existing = new Set(files.map((file) => `${file.name}:${file.size}`))
    const added = Array.from(incoming).filter((file) => !existing.has(`${file.name}:${file.size}`))
    onChange([...files, ...added])
  }

  return (
    <div>
      <p className="text-xs font-medium text-slate-600">Attached to the email</p>
      <div
        data-testid="correspondence-dropzone"
        onDragEnter={(event) => { event.preventDefault(); depth.current += 1; setDragging(true) }}
        onDragOver={(event) => event.preventDefault()}
        onDragLeave={(event) => {
          event.preventDefault()
          depth.current -= 1
          if (depth.current <= 0) { depth.current = 0; setDragging(false) }
        }}
        onDrop={(event) => {
          event.preventDefault(); depth.current = 0; setDragging(false); add(event.dataTransfer.files)
        }}
        className={`mt-1 flex flex-col items-center justify-center gap-1.5 rounded-xl border-2 border-dashed
                    px-6 py-5 text-center transition ${
                      dragging ? 'border-brand-600 bg-brand-50' : 'border-slate-300 bg-slate-50/60'
                    }`}
      >
        <UploadIcon className="h-5 w-5 text-slate-400" />
        <p className="text-sm text-slate-600">
          {dragging ? 'Drop them here' : 'Drop the workbooks you sent, or browse'}
        </p>
        <p className="max-w-md text-xs text-slate-500">
          The blank schedule the taxpayer is to fill in. Stored as sent and never read as data — what
          comes back is analysed, what went out is not.
        </p>
        <button type="button" className="btn-secondary mt-1" disabled={disabled}
                onClick={() => inputRef.current?.click()}>
          Browse files
        </button>
        <input
          ref={inputRef}
          type="file"
          accept=".xlsx,.xlsm,.xls"
          multiple
          className="hidden"
          onChange={(event) => { add(event.target.files); event.target.value = '' }}
        />
      </div>

      {files.length > 0 ? (
        <ul className="mt-2 space-y-1.5">
          {files.map((file) => (
            <li key={`${file.name}:${file.size}`}
                className="flex items-center gap-2 rounded-lg border border-slate-200 bg-white px-3 py-2">
              <SpreadsheetIcon className="h-4 w-4 shrink-0 text-slate-400" />
              <span className="min-w-0 flex-1 truncate text-sm text-slate-700">{file.name}</span>
              <span className="shrink-0 text-xs text-slate-400">{formatBytes(file.size)}</span>
              <button
                type="button"
                aria-label={`Remove ${file.name}`}
                onClick={() => onChange(files.filter((entry) => entry !== file))}
                className="shrink-0 rounded p-1 text-slate-400 transition hover:bg-slate-100 hover:text-slate-700"
              >
                <CloseIcon className="h-4 w-4" />
              </button>
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  )
}

/** One email as it was sent, and what it enclosed. */
function RecordedLetter({
  caseId,
  letter,
  onChanged,
}: {
  caseId: string
  letter: Correspondence
  onChanged: () => void
}) {
  const inputRef = useRef<HTMLInputElement>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [confirmingDelete, setConfirmingDelete] = useState(false)

  async function run(action: () => Promise<unknown>, failure: string) {
    setBusy(true)
    setError(null)
    try {
      await action()
      onChanged()
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : failure)
    } finally {
      setBusy(false)
    }
  }

  return (
    <li className="overflow-hidden rounded-xl border border-slate-200 bg-white">
      <header className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-100 bg-slate-50/70 px-5 py-3">
        <div className="min-w-0">
          <p className="text-sm font-semibold text-slate-900" dir="auto">{letter.subject}</p>
          <p className="mt-0.5 text-xs text-slate-500">
            {letter.kindLabel}
            {letter.recipient ? ` · to ${letter.recipient}` : ''}
            {letter.sentAt ? ` · sent ${formatDay(letter.sentAt)}` : ''}
          </p>
        </div>
        <div className="flex shrink-0 items-center gap-2">
          <Chip label={humaniseStatus(letter.status)} tone={STATUS_TONE[letter.status] ?? STATUS_TONE.SENT} />
          {confirmingDelete ? (
            <span className="flex items-center gap-2 rounded-lg border border-rose-200 bg-rose-50 px-2 py-1">
              <span className="text-xs text-rose-800">Remove this record?</span>
              <button
                type="button"
                className="rounded-md bg-rose-600 px-2 py-0.5 text-xs font-semibold text-white transition hover:bg-rose-700"
                disabled={busy}
                onClick={() => {
                  setConfirmingDelete(false)
                  void run(
                    () => investigationApi.deleteCorrespondence(caseId, letter.id),
                    'The record could not be removed.',
                  )
                }}
              >
                Remove
              </button>
              <button type="button" className="text-xs text-slate-500 hover:text-slate-700"
                      onClick={() => setConfirmingDelete(false)}>
                Keep
              </button>
            </span>
          ) : (
            <button
              type="button"
              aria-label="Remove this record"
              onClick={() => setConfirmingDelete(true)}
              className="rounded p-1.5 text-slate-400 transition hover:bg-rose-50 hover:text-rose-600"
            >
              <TrashIcon className="h-4 w-4" />
            </button>
          )}
        </div>
      </header>

      <div className="px-5 py-4">
        <pre dir="auto"
             className="whitespace-pre-wrap break-words font-mono text-[13px] leading-relaxed text-slate-700">
          {letter.body}
        </pre>

        <div className="mt-4 border-t border-slate-100 pt-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <p className="text-xs font-medium text-slate-600">
              {letter.attachments.length === 0
                ? 'Nothing was attached'
                : `${letter.attachments.length} file(s) sent with it`}
            </p>
            <button type="button" className="btn-ghost text-xs" disabled={busy}
                    onClick={() => inputRef.current?.click()}>
              Add a file
            </button>
            <input
              ref={inputRef}
              type="file"
              accept=".xlsx,.xlsm,.xls"
              multiple
              className="hidden"
              onChange={(event) => {
                const chosen = Array.from(event.target.files ?? [])
                event.target.value = ''
                if (chosen.length === 0) return
                void run(
                  () => investigationApi.addCorrespondenceAttachments(caseId, letter.id, chosen),
                  'The file could not be attached.',
                )
              }}
            />
          </div>

          {letter.attachments.length > 0 ? (
            <ul className="mt-2 space-y-1.5">
              {letter.attachments.map((attachment) => (
                <li key={attachment.documentId}
                    className="flex items-center gap-2 rounded-lg border border-slate-200 px-3 py-2">
                  <SpreadsheetIcon className="h-4 w-4 shrink-0 text-slate-400" />
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-sm text-slate-700">{attachment.filename}</span>
                    <span className="block text-[11px] text-slate-400">
                      {formatBytes(attachment.sizeBytes)}
                      {attachment.sheetNames.length > 0 ? ` · ${attachment.sheetNames.join(', ')}` : ''}
                    </span>
                  </span>
                  {/* A plain link: the file is served with a download
                      disposition, and routing it through fetch would put the
                      bytes through the SPA for nothing. */}
                  <a
                    href={`/api/cases/${caseId}/documents/${attachment.documentId}/download`}
                    className="shrink-0 rounded p-1 text-slate-400 transition hover:bg-slate-100 hover:text-slate-700"
                    aria-label={`Download ${attachment.filename}`}
                  >
                    <DownloadIcon className="h-4 w-4" />
                  </a>
                  <button
                    type="button"
                    aria-label={`Remove ${attachment.filename}`}
                    disabled={busy}
                    onClick={() =>
                      void run(
                        () =>
                          investigationApi.removeCorrespondenceAttachment(
                            caseId, letter.id, attachment.documentId,
                          ),
                        'The attachment could not be removed.',
                      )
                    }
                    className="shrink-0 rounded p-1 text-slate-400 transition hover:bg-rose-50 hover:text-rose-600"
                  >
                    <TrashIcon className="h-3.5 w-3.5" />
                  </button>
                </li>
              ))}
            </ul>
          ) : null}

          {letter.attachments.length > 0 ? (
            <div className="mt-3">
              <Notice>
                These went to the taxpayer. They are held as sent and are not analysed — what comes
                back is attached under Received documents.
              </Notice>
            </div>
          ) : null}
        </div>

        {error ? <div className="mt-3"><StateNotice tone="error" title="Not saved" message={error} /></div> : null}
      </div>
    </li>
  )
}
