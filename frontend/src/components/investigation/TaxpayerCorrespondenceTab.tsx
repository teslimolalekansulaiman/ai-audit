import { useCallback, useEffect, useRef, useState } from 'react'
import { investigationApi } from '../../investigation/api'
import type { Correspondence, CorrespondenceKind } from '../../investigation/types'
import { formatBytes, formatDateTime } from '../../lib/format'
import { CloseIcon, DownloadIcon, SpreadsheetIcon, TrashIcon, UploadIcon } from '../Icons'
import { StateNotice } from '../StateNotice'
import { PublicNoticeModal } from './PublicNoticeModal'
import { Chip, EmptyState, Notice, Panel } from './primitives'

const STATUS_TONE: Record<string, string> = {
  DRAFT: 'bg-slate-100 text-slate-600 ring-slate-200',
  IN_REVIEW: 'bg-sky-50 text-sky-700 ring-sky-200',
  APPROVED: 'bg-brand-50 text-brand-700 ring-brand-200',
  SENT: 'bg-brand-50 text-brand-700 ring-brand-200',
  SUPERSEDED: 'bg-slate-100 text-slate-400 ring-slate-200',
}

/**
 * What the auditor is writing. The names are theirs: the letter carrying the
 * result of the audit is an audit outcome to the person sending it, and the
 * buttons elsewhere that draft one of these say the same words.
 *
 * The two middle entries are the distinction the list exists for. Chasing a
 * register that never arrived and asking for a bank statement the analysis
 * turned out to need are different letters with different reasons behind them,
 * and they were filed as one thing while the kind was decided by counting what
 * had gone before rather than by what produced the letter.
 */
const KINDS: { value: CorrespondenceKind; label: string }[] = [
  { value: 'INFORMATION_REQUEST', label: 'Information request' },
  { value: 'FOLLOW_UP_REQUEST', label: 'Follow-up on information request' },
  { value: 'ADDITIONAL_REQUEST', label: 'Additional documents requested' },
  { value: 'ESCALATION', label: 'Escalation' },
  { value: 'EXECUTIVE_ESCALATION', label: 'Escalation to an officer of the company' },
  { value: 'PUBLIC_NOTICE', label: 'Notice for publication' },
  { value: 'FINDINGS_COMMUNICATION', label: 'Audit outcome' },
]

/** A letter the platform composed and nobody has sent yet. */
function isPendingDraft(letter: Correspondence): boolean {
  return letter.origin === 'COMPOSED' && letter.status === 'DRAFT'
}

/** What the placeholder shows: the shape of the email, never its content. */
const PLACEHOLDER = `Paste the email exactly as you sent it, for example:

Dear Sir/Madam,

Your VAT returns for the period … have been selected for audit. Please provide
the following within … working days:

  1. …
  2. …

Attached is the schedule to be completed and returned with the above.`

/**
 * The line the Arabic sits under. A line of its own, so in the email it reads
 * as the heading of the Arabic version, and so translating again finds it and
 * replaces what is under it instead of stacking a second copy.
 */
const ARABIC_HEADING = '--- النسخة العربية ---'

/** The email as the auditor wrote it, and the Arabic under it if there is any. */
function splitArabic(text: string): { original: string; arabic: string | null } {
  const at = text.indexOf(ARABIC_HEADING)
  if (at < 0) return { original: text, arabic: null }
  return { original: text.slice(0, at).trimEnd(), arabic: text.slice(at + ARABIC_HEADING.length).trim() }
}

function withArabic(original: string, arabic: string): string {
  return `${original.trimEnd()}\n\n${ARABIC_HEADING}\n\n${arabic}`
}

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
export function TaxpayerCorrespondenceTab({
  caseId,
  reloadToken = 0,
}: {
  caseId: string
  /**
   * Bumped by the workspace when something elsewhere on the case may have
   * produced a letter. It refetches rather than remounting: a draft can be
   * raised while the auditor is mid-sentence in this box, and throwing the
   * component away would take the sentence with it.
   */
  reloadToken?: number
}) {
  const [items, setItems] = useState<Correspondence[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [reload, setReload] = useState(0)
  const [openDraftId, setOpenDraftId] = useState<string | null>(null)
  const [composingNotice, setComposingNotice] = useState(false)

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
  }, [caseId, reload, reloadToken])

  const refresh = useCallback(() => setReload((value) => value + 1), [])

  // Sent is a fact about the letter, not about who worded it. A draft the
  // auditor edited and sent belongs beside one they typed from scratch,
  // because the taxpayer received both and the distinction that matters here
  // is whether it went.
  const sent = (items ?? []).filter((item) => item.status === 'SENT')
  const drafts = (items ?? []).filter(isPendingDraft)
  const open = drafts.find((draft) => draft.id === openDraftId) ?? drafts[0] ?? null

  return (
    <div className="space-y-5">
      <Composer
        caseId={caseId}
        draft={open}
        others={drafts.filter((draft) => draft.id !== open?.id)}
        onOpenDraft={setOpenDraftId}
        onChanged={refresh}
      />

      {error ? <StateNotice tone="error" title="Could not load" message={error} /> : null}

      {/* Always rendered, in every state.
          It is the only signal on this screen that a notice exists at all, and
          a control that appears when it becomes available is one the auditor
          learns about only once they no longer need to be told. The modal says
          whether it may actually be composed; this says where it lives. */}
      <section className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-slate-50 px-5 py-3">
        <div className="min-w-0">
          <h2 className="text-sm font-semibold text-slate-900">Notice for publication</h2>
          <p className="mt-0.5 text-xs text-slate-500">
            A statement about this taxpayer rather than a letter to them, for the end of the
            escalation. Composed here from the record; published by you, not by the platform.
          </p>
        </div>
        <button type="button" className="btn-secondary shrink-0" onClick={() => setComposingNotice(true)}>
          Compose a notice
        </button>
      </section>

      <section>
        <h2 className="text-sm font-semibold text-slate-900">Sent to the taxpayer</h2>
        <p className="mt-0.5 text-xs text-slate-500">
          What has actually gone out, newest first. Recorded by you - nothing here was sent by the
          platform.
        </p>
        {items === null ? (
          <div className="mt-3">
            <StateNotice tone="loading" title="Loading" message="Fetching the correspondence." />
          </div>
        ) : sent.length === 0 ? (
          <div className="mt-3">
            <EmptyState
              title="Nothing recorded yet"
              message="Write or paste the email above, with the workbooks you asked them to fill in."
            />
          </div>
        ) : (
          <ul className="mt-3 space-y-3">
            {sent.map((letter) => (
              <RecordedLetter key={letter.id} caseId={caseId} letter={letter} onChanged={refresh} />
            ))}
          </ul>
        )}
      </section>

      {composingNotice ? (
        <PublicNoticeModal
          caseId={caseId}
          onClose={() => setComposingNotice(false)}
          onDrafted={(correspondenceId) => {
            setComposingNotice(false)
            // Opened by id rather than cleared: the composer falls back to the
            // first pending draft, which on a case already carrying a reminder
            // draft is not the notice the auditor just composed.
            setOpenDraftId(correspondenceId)
            refresh()
          }}
        />
      ) : null}
    </div>
  )
}

function humaniseStatus(status: string): string {
  return status.charAt(0) + status.slice(1).toLowerCase().replace(/_/g, ' ')
}

/**
 * The one box every email to the taxpayer is written in.
 *
 * The auditor types into it, or a button elsewhere on the case fills it: the
 * completeness check chasing what is outstanding, the evidence panel asking
 * for more, the report sending the outcome. All three land here, because a
 * platform with three places to write a letter is one where the record of what
 * the taxpayer was told is assembled from three lists.
 *
 * A draft loaded here is saved as it is edited, so leaving the tab and coming
 * back returns the auditor to their own words rather than to the generated
 * ones. Nothing is sent from here at any point - pressing the button records
 * that the auditor sent it.
 */
function Composer({
  caseId,
  draft,
  others,
  onOpenDraft,
  onChanged,
}: {
  caseId: string
  draft: Correspondence | null
  others: Correspondence[]
  onOpenDraft: (id: string) => void
  onChanged: () => void
}) {
  const [kind, setKind] = useState<CorrespondenceKind>('INFORMATION_REQUEST')
  // What is being recorded: a letter that was sent, or a notice that was
  // published. The draft's own kind wins where there is one, because the
  // button that produced it decided.
  const published = (draft?.kind ?? kind) === 'PUBLIC_NOTICE'
  const [subject, setSubject] = useState('')
  const [body, setBody] = useState('')
  const [recipient, setRecipient] = useState('')
  const [sentAt, setSentAt] = useState('')
  const [files, setFiles] = useState<File[]>([])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [saveError, setSaveError] = useState<string | null>(null)
  const [rejected, setRejected] = useState<{ filename: string; reason: string }[]>([])
  const [discarding, setDiscarding] = useState(false)
  const [translating, setTranslating] = useState(false)
  const [translateNote, setTranslateNote] = useState<string | null>(null)
  // What the Arabic in the box was made from, and what it said, so an edit
  // above it afterwards can be pointed out. Null for Arabic the box arrived
  // with, which this form did not check.
  const [translated, setTranslated] = useState<{ from: string; arabic: string } | null>(null)
  // The box as it is now, for a translation that comes back after the auditor
  // has moved to another draft.
  const bodyNow = useRef(body)
  useEffect(() => {
    bodyNow.current = body
  }, [body])

  // Which draft the boxes below currently hold. Adjusted while rendering
  // rather than in an effect: an effect keyed on the letter would overwrite
  // the auditor's typing every time the list refreshed underneath them, and
  // one keyed on the id would show them the previous draft for a frame first.
  const [loadedId, setLoadedId] = useState<string | null>(null)
  if (draft && loadedId !== draft.id) {
    setLoadedId(draft.id)
    setTranslated(null)
    setTranslateNote(null)
    setKind(draft.kind)
    setSubject(draft.subject)
    setBody(draft.body)
    if (draft.recipient) setRecipient(draft.recipient)
  } else if (!draft && loadedId !== null) {
    // The draft that was open has been sent or discarded, so the box empties
    // itself. Clearing it at the moment of sending instead would refill it a
    // render later, when the sent letter is still the newest thing the list
    // knows about.
    setLoadedId(null)
    setTranslated(null)
    setSubject('')
    setBody('')
  }

  const ready = subject.trim().length > 0 && body.trim().length > 0
  const written = splitArabic(body)
  // Edited above the Arabic since it was made: the two no longer say the same.
  const stale = translated !== null && written.arabic !== null && written.original !== translated.from
  // Exactly as the translation left it, so the check on its figures still holds.
  const fresh = translated !== null && !stale && written.arabic === translated.arabic

  // Edits belong to the draft the moment they stop being typed. Without this,
  // "it will be there when I come back" is true of the platform's wording and
  // false of the auditor's, which is the wrong half to keep.
  useEffect(() => {
    if (!draft || loadedId !== draft.id) return
    if (subject === draft.subject && body === draft.body && recipient === draft.recipient) return
    const timer = setTimeout(() => {
      investigationApi
        .updateCorrespondence(caseId, draft.id, { subject, body, recipient })
        .then(() => setSaveError(null))
        .catch(() => setSaveError('Your edits are not being saved. Copy them somewhere safe.'))
    }, 700)
    return () => clearTimeout(timer)
  }, [caseId, draft, loadedId, subject, body, recipient])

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
          draftId: draft?.id ?? null,
        },
        files,
      )
      setRejected(result.rejected ?? [])
      if ((result.rejected ?? []).length === 0) {
        setFiles([])
        setSentAt('')
        // The recipient is deliberately kept: the follow-up goes to the same
        // address, and retyping it is the sort of friction that gets a record
        // filed carelessly or not at all. A letter written from a draft leaves
        // the boxes to the draft going away, above.
        if (!draft) {
          setSubject('')
          setBody('')
          setTranslated(null)
        }
      }
      onChanged()
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'The email could not be recorded.')
    } finally {
      setBusy(false)
    }
  }

  /**
   * Puts the email into Arabic under what was written, in the same box.
   *
   * Only the text above the Arabic heading is sent, so translating again
   * replaces the Arabic rather than translating it. A refusal - no model, or a
   * figure that did not come back as written - leaves the box as it was and
   * says why.
   */
  async function translate() {
    const { original } = splitArabic(body)
    if (!original.trim()) return
    setTranslating(true)
    setTranslateNote(null)
    try {
      const result = await investigationApi.translateToArabic(caseId, original)
      if (!result.translated) {
        setTranslateNote(result.reason)
      } else if (splitArabic(bodyNow.current).original !== original) {
        setTranslateNote('The email changed while it was being translated. Translate it again.')
      } else {
        setBody(withArabic(original, result.arabic))
        setTranslated({ from: original, arabic: result.arabic })
      }
    } catch (cause) {
      setTranslateNote(cause instanceof Error ? cause.message : 'The email could not be translated.')
    } finally {
      setTranslating(false)
    }
  }

  async function discard() {
    if (!draft) return
    setBusy(true)
    setError(null)
    try {
      await investigationApi.deleteCorrespondence(caseId, draft.id)
      setDiscarding(false)
      onChanged()
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'The draft could not be discarded.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <Panel
      title={draft ? 'The email to the taxpayer' : 'Record an email you have sent'}
      subtitle={
        draft
          ? 'Drafted from the case. Edit it as you like, send it from your own mailbox, then record it here.'
          : 'The request that went to the taxpayer, kept word for word, with the workbooks you asked them to fill in.'
      }
    >
      <div className="space-y-3 px-5 py-4">
        {draft ? <DraftLine draft={draft} others={others} onOpenDraft={onOpenDraft} /> : null}
        <div className="grid gap-3 sm:grid-cols-3">
          {/* A notice is not addressed to anybody: it is published. The column
              holds where the thing went either way, and calling it "sent to"
              over the name of a public platform reads as a letter to Absher. */}
          <label className="block text-xs font-medium text-slate-600">
            {published ? 'Where it was published' : 'Sent to'}
            <input
              type="text"
              value={recipient}
              onChange={(event) => setRecipient(event.target.value)}
              placeholder={published ? 'Absher' : 'finance@taxpayer.example'}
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
            {/* Fixed on a drafted letter, because the button that produced it
                is what decides: chasing what is outstanding is a follow-up,
                and the outcome letter is the outcome. Leaving it changeable
                would have offered a choice the send then ignored. */}
            <select
              value={kind}
              disabled={draft !== null}
              onChange={(event) => setKind(event.target.value as CorrespondenceKind)}
              className="field-input mt-1 w-full text-sm disabled:bg-slate-50 disabled:text-slate-500"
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
            placeholder="VAT audit - documents required"
            className="field-input mt-1 w-full text-sm"
          />
        </label>

        <div>
          <div className="flex flex-wrap items-end justify-between gap-2">
            <label htmlFor="correspondence-body" className="text-xs font-medium text-slate-600">
              The email
            </label>
            <button
              type="button"
              className="btn-ghost text-xs"
              disabled={!written.original.trim() || translating || busy}
              onClick={() => void translate()}
              title="Adds the email in Arabic under what you have written. Nothing is sent."
            >
              {translating
                ? 'Translating…'
                : written.arabic !== null
                  ? 'Translate to Arabic again'
                  : 'Translate to Arabic'}
            </button>
          </div>
          {/* Each paragraph takes its own direction, so the Arabic under the
              English reads right to left without turning the English round. */}
          <textarea
            id="correspondence-body"
            rows={written.arabic !== null ? 22 : 12}
            value={body}
            onChange={(event) => setBody(event.target.value)}
            readOnly={translating}
            aria-busy={translating}
            placeholder={PLACEHOLDER}
            dir="auto"
            className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 font-mono text-[13px]
                       leading-relaxed text-slate-900 placeholder:text-slate-400 [unicode-bidi:plaintext]
                       focus:border-brand-500 focus:outline-none read-only:bg-slate-50"
          />
          {translateNote ? (
            <div className="mt-2">
              <Notice tone="warn">{translateNote}</Notice>
            </div>
          ) : stale ? (
            <p className="mt-1 text-[11px] text-amber-800">
              The email above the Arabic has changed since it was translated. Translate it again so
              the two say the same thing.
            </p>
          ) : fresh ? (
            <p className="mt-1 text-[11px] text-slate-500">
              The Arabic was translated by the model from the text above it, and every figure in it was
              checked against that text. Read it before it goes out.
            </p>
          ) : null}
        </div>

        <AttachmentPicker files={files} onChange={setFiles} disabled={busy} />

        {rejected.length > 0 ? (
          <div className="rounded-lg border border-amber-200 bg-amber-50 px-4 py-3" role="alert">
            <p className="text-sm font-semibold text-amber-900">
              {rejected.length} file{rejected.length === 1 ? '' : 's'} not attached
            </p>
            <ul className="mt-1.5 space-y-1">
              {rejected.map((entry) => (
                <li key={entry.filename} className="text-sm text-amber-800">
                  <span className="font-medium">{entry.filename}</span> - {entry.reason}
                </li>
              ))}
            </ul>
          </div>
        ) : null}

        {error ? <StateNotice tone="error" title="Not recorded" message={error} /> : null}
        {saveError ? <StateNotice tone="error" title="Not saved" message={saveError} /> : null}

        <div className="flex flex-wrap items-center gap-3">
          <button type="button" className="btn-primary" disabled={!ready || busy} onClick={() => void record()}>
            {busy ? 'Recording…' : 'Record what was sent'}
          </button>
          {draft ? (
            discarding ? (
              <span className="flex items-center gap-2 rounded-lg border border-rose-200 bg-rose-50 px-2 py-1">
                <span className="text-xs text-rose-800">Discard this draft?</span>
                <button
                  type="button"
                  className="rounded-md bg-rose-600 px-2 py-0.5 text-xs font-semibold text-white transition hover:bg-rose-700"
                  disabled={busy}
                  onClick={() => void discard()}
                >
                  Discard
                </button>
                <button type="button" className="text-xs text-slate-500 hover:text-slate-700"
                        onClick={() => setDiscarding(false)}>
                  Keep
                </button>
              </span>
            ) : (
              <button type="button" className="btn-ghost text-xs" disabled={busy}
                      onClick={() => setDiscarding(true)}>
                Discard draft
              </button>
            )
          ) : null}
          <p className="text-xs text-slate-500">
            Nothing is sent from here. This records an email you have already sent.
          </p>
        </div>
      </div>
    </Panel>
  )
}

/**
 * Where the open draft came from, and the way back to any other.
 *
 * More than one at a time is rare - chasing documents and sending the outcome
 * are months apart - so the second line only appears when there really is
 * another, rather than standing as permanent furniture around the common case.
 */
function DraftLine({
  draft,
  others,
  onOpenDraft,
}: {
  draft: Correspondence
  others: Correspondence[]
  onOpenDraft: (id: string) => void
}) {
  const from = typeof draft.provenance?.composed_from === 'string'
    ? DRAFT_SOURCES[draft.provenance.composed_from as string]
    : undefined

  return (
    <div className="rounded-lg border border-brand-200 bg-brand-50/60 px-3 py-2">
      <p className="text-xs text-brand-900">
        <span className="font-semibold">{draft.kindLabel}</span>
        {from ? ` · drafted from ${from}` : ''}
        {draft.requestNumber ? ` · ${draft.requestNumber}` : ''}
        {draft.auditorEdited ? ' · edited by you' : ''}
      </p>
      {others.length > 0 ? (
        <p className="mt-1 flex flex-wrap items-center gap-1.5 text-[11px] text-brand-800">
          Also waiting:
          {others.map((other) => (
            <button
              key={other.id}
              type="button"
              onClick={() => onOpenDraft(other.id)}
              className="rounded-full bg-white px-2 py-0.5 font-medium text-brand-700 ring-1 ring-inset ring-brand-200 transition hover:bg-brand-100"
            >
              {other.kindLabel}
            </button>
          ))}
        </p>
      ) : null}
    </div>
  )
}

/** How each composer's provenance key reads to an auditor. */
const DRAFT_SOURCES: Record<string, string> = {
  approved_request_items: 'the approved request items',
  completeness_comparison: 'what is outstanding',
  confirmed_findings: 'the confirmed findings',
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
          The blank schedule the taxpayer is to fill in. Stored as sent and never read as data - what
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
            {letter.recipient
              ? letter.kind === 'PUBLIC_NOTICE'
                ? ` · published on ${letter.recipient}`
                : ` · to ${letter.recipient}`
              : ''}
            {letter.sentAt
              ? ` · ${letter.kind === 'PUBLIC_NOTICE' ? 'published' : 'sent'} ${formatDateTime(letter.sentAt)}`
              : ''}
          </p>
        </div>
        <div className="flex shrink-0 items-center gap-2">
          <Chip label={humaniseStatus(letter.status)} tone={STATUS_TONE[letter.status] ?? STATUS_TONE.SENT} />
          {letter.origin === 'COMPOSED' ? null : confirmingDelete ? (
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
                These went to the taxpayer. They are held as sent and are not analysed - what comes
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
