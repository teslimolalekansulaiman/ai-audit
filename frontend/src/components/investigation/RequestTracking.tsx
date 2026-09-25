import { useRef, useState } from 'react'
import { investigationApi } from '../../investigation/api'
import { humanise } from '../../investigation/display'
import type {
  EvidenceView, RequestItem, RequestProgress, ResponseState, Submission, UnsolicitedDocument,
} from '../../investigation/types'
import { UploadIcon } from '../Icons'
import { StateNotice } from '../StateNotice'
import { Chip, Panel } from './primitives'
import { formatDateTime } from '../../lib/format'

/**
 * What was asked for against what came back.
 *
 * Lives in Documents rather than beside the plan that produced it, because
 * this is where the answers arrive: an auditor opening Documents in round 2 is
 * asking "what have they sent me", and that question is about the pack and the
 * responses together.
 *
 * Absent entirely in round 1. Nothing has been asked for, and a "0 of 0
 * received" line invents a stage the case is not in.
 */
export function RequestTracking({
  caseId, view, onRefresh, onDrafted,
}: {
  caseId: string
  view: EvidenceView
  onRefresh: () => void
  /** Takes the auditor to the letter drafted from this request. */
  onDrafted?: () => void
}) {
  const [busy, setBusy] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)

  async function act(action: () => Promise<unknown>, key: string) {
    setBusy(key); setError(null)
    try { await action(); onRefresh() }
    catch (cause) { setError(cause instanceof Error ? cause.message : 'The action failed.') }
    finally { setBusy(null) }
  }

  if (view.requests.length === 0 && (view.unsolicited ?? []).length === 0) return null

  return (
    <div className="space-y-4">
      {error ? <StateNotice tone="error" title="Evidence problem" message={error} /> : null}

      {view.requests.map((request) => (
        <Panel
          key={request.id}
          title={request.requestNumber}
          subtitle={
            <>
              <RequestStatusLine request={request} />
              <ProgressLine progress={request.progress} />
            </>
          }
          action={
            /*
              The fallback for a letter that went out without being recorded.

              Recording the letter is what sends the request now, so the normal
              path never needs this. It was offered only on a DRAFT request,
              which is the one state where it can never be wanted - a request
              is DRAFT while the auditor is still adding to it, and finishing
              the review moves it to APPROVED in the same act that drafts the
              letter. So the control existed on the one screen and the one
              state where nobody could reach it, and a request emailed outside
              the platform stayed unsent for good: the completeness comparison
              does not count an unsent request's items, and the response clock
              has nothing to run from.
            */
            request.status === 'DRAFT' || request.status === 'APPROVED' ? (
              <button type="button" className="btn-secondary py-1 text-xs"
                      onClick={() => act(() => investigationApi.updateRequest(caseId, request.id, 'SENT'), request.id)}>
                Mark as sent
              </button>
            ) : null
          }
        >
          <div className="px-5 py-3">
            <ul className="space-y-2">
              {request.items.map((item) => (
                <RequestItemRow
                  key={item.id}
                  caseId={caseId}
                  item={item}
                  busy={busy === item.id}
                  onRefresh={onRefresh}
                  onAct={act}
                />
              ))}
            </ul>

            <div className="mt-4 border-t border-slate-100 pt-3">
              <DraftLetterButton
                caseId={caseId}
                requestId={request.id}
                onDrafted={onDrafted ?? onRefresh}
              />
            </div>
          </div>
        </Panel>
      ))}

      <UnsolicitedPanel documents={view.unsolicited ?? []} />
    </div>
  )
}

/** One line, not a six-step diagram: where the request has got to. */
function RequestStatusLine({ request }: { request: EvidenceView['requests'][number] }) {
  return (
    <span className="flex flex-wrap items-center gap-2">
      <Chip
        label={humanise(request.status)}
        tone={request.overdue
          ? 'bg-rose-50 text-rose-700 ring-rose-200'
          : 'bg-slate-100 text-slate-600 ring-slate-200'}
      />
      <span>
        {request.items.length} item(s)
        {request.sentAt ? ` · sent ${formatDateTime(request.sentAt)}` : ''}
        {request.dueAt ? ` · due ${request.dueAt}` : ''}
        {request.overdue ? ' · overdue' : ''}
      </span>
    </span>
  )
}


/** What was asked for against what has come back. Withdrawn counts apart. */
function ProgressLine({ progress }: { progress: RequestProgress }) {
  const parts = [
    `${progress.received} of ${progress.asked - progress.withdrawn} received`,
    progress.sufficient ? `${progress.sufficient} sufficient` : null,
    progress.insufficient ? `${progress.insufficient} insufficient` : null,
    progress.awaitingReview ? `${progress.awaitingReview} awaiting review` : null,
    progress.withdrawn ? `${progress.withdrawn} withdrawn` : null,
  ].filter(Boolean)

  return (
    <p className="mt-2 text-xs text-slate-600">
      {parts.join(' · ')}
      {progress.outstanding > 0 ? (
        <span className="text-amber-800"> · {progress.outstanding} still outstanding</span>
      ) : (
        <span className="text-brand-700"> · nothing outstanding</span>
      )}
    </p>
  )
}

/** What arrived, and how far it goes. Distinct from the item's own status:
 *  a partial response is a real answer that does not finish the job. */
const RESPONSE_TONE: Record<ResponseState, string> = {
  NOT_RECEIVED: 'bg-slate-100 text-slate-500 ring-slate-200',
  RECEIVED: 'bg-brand-50 text-brand-700 ring-brand-200',
  PARTIAL: 'bg-amber-50 text-amber-800 ring-amber-200',
  UNCLEAR: 'bg-rose-50 text-rose-700 ring-rose-200',
}

const ITEM_TONE: Record<string, string> = {
  RECEIVED: 'bg-brand-50 text-brand-700 ring-brand-200',
  INSUFFICIENT: 'bg-rose-50 text-rose-700 ring-rose-200',
  WITHDRAWN: 'bg-slate-100 text-slate-500 ring-slate-200',
  OUTSTANDING: 'bg-amber-50 text-amber-800 ring-amber-200',
}

function RequestItemRow({
  caseId,
  item,
  busy,
  onRefresh,
  onAct,
}: {
  caseId: string
  item: RequestItem
  busy: boolean
  onRefresh: () => void
  onAct: (action: () => Promise<unknown>, key: string) => void
}) {
  const inputRef = useRef<HTMLInputElement>(null)
  const withdrawn = item.status === 'WITHDRAWN'

  return (
    <li className={`rounded-lg border px-3 py-2 ${withdrawn ? 'border-slate-200 bg-slate-50' : 'border-slate-200'}`}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className={`text-sm ${withdrawn ? 'text-slate-500 line-through' : 'text-slate-800'}`}>
          {item.kindLabel}
        </span>
        <div className="flex items-center gap-1.5">
          {item.responseState && item.responseState !== 'NOT_RECEIVED' ? (
            <Chip
              label={humanise(item.responseState)}
              tone={RESPONSE_TONE[item.responseState] ?? ITEM_TONE.OUTSTANDING}
              title={item.matchReason}
            />
          ) : null}
          <Chip label={humanise(item.status)} tone={ITEM_TONE[item.status] ?? ITEM_TONE.OUTSTANDING} />
        </div>
      </div>
      <p className="mt-0.5 text-xs text-slate-500">{item.description}</p>
      {item.transactionRefs.length > 0 ? (
        <p className="mt-1 font-mono text-[10px] text-slate-400">
          {item.transactionRefs.slice(0, 6).join(', ')}
          {item.transactionRefs.length > 6 ? ` +${item.transactionRefs.length - 6} more` : ''}
        </p>
      ) : null}

      <ResponseLine item={item} />

      {item.submissions.length > 0 ? (
        <ul className="mt-2 space-y-1.5">
          {item.submissions.map((submission) => (
            <SubmissionRow
              key={submission.id}
              caseId={caseId}
              submission={submission}
              busy={busy}
              onAct={onAct}
            />
          ))}
        </ul>
      ) : null}

      {!withdrawn ? (
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <button
            type="button"
            className="btn-secondary py-1 text-xs"
            disabled={busy}
            onClick={() => inputRef.current?.click()}
          >
            <UploadIcon className="h-3.5 w-3.5" />
            {item.submissions.length ? 'Attach another' : 'Attach what answers this'}
          </button>
          <button
            type="button"
            className="text-xs text-slate-500 transition hover:text-slate-800"
            disabled={busy}
            onClick={() =>
              onAct(
                () => investigationApi.updateRequestItem(caseId, item.id, { status: 'WITHDRAWN' }),
                item.id,
              )
            }
          >
            No longer needed
          </button>
          <input
            ref={inputRef}
            type="file"
            accept=".xlsx,.xlsm,.xls"
            multiple
            className="hidden"
            onChange={(event) => {
              const files = event.target.files
              event.target.value = ''
              if (!files || files.length === 0) return
              onAct(
                async () => {
                  await investigationApi.uploadDocuments(
                    caseId, item.documentKind, Array.from(files), item.id,
                  )
                  onRefresh()
                },
                item.id,
              )
            }}
          />
        </div>
      ) : (
        <button
          type="button"
          className="mt-2 text-xs text-slate-500 transition hover:text-slate-800"
          disabled={busy}
          onClick={() =>
            onAct(
              () => investigationApi.updateRequestItem(caseId, item.id, { status: 'OUTSTANDING' }),
              item.id,
            )
          }
        >
          Put back in play
        </button>
      )}
    </li>
  )
}

/**
 * What came back against this item, and why it does or does not settle it.
 *
 * The reason is shown rather than the state alone. "Partial" tells an auditor
 * nothing they can act on; the sixteen references nothing received reaches is
 * the next letter.
 */
function ResponseLine({ item }: { item: RequestItem }) {
  const missing = item.missingComponents ?? []
  if (!item.matchReason) return null

  return (
    <div className="mt-1.5 rounded-md bg-slate-50 px-2.5 py-1.5">
      <p className="text-[11px] text-slate-600">{item.matchReason}</p>
      {missing.length > 0 ? (
        <p className="mt-1 font-mono text-[10px] text-amber-800">
          Not covered: {missing.slice(0, 8).join(', ')}
          {missing.length > 8 ? ` +${missing.length - 8} more` : ''}
        </p>
      ) : null}
    </div>
  )
}

/**
 * What the taxpayer sent that answers nothing that was asked.
 *
 * Shown rather than filed away. A document nobody requested is the one an
 * auditor is least likely to go looking for, and the one most likely to have
 * been sent because the taxpayer thought it mattered.
 */
function UnsolicitedPanel({ documents }: { documents: UnsolicitedDocument[] }) {
  if (documents.length === 0) return null

  return (
    <Panel
      title="Arrived against nothing that was asked for"
      subtitle="Kept rather than discarded. It may settle an issue, or answer a question nobody asked — that is the auditor's call, and it cannot be made about a file nobody sees."
    >
      <ul className="divide-y divide-slate-100">
        {documents.map((document) => (
          <li key={document.documentId} className="flex flex-wrap items-center justify-between gap-2 px-5 py-2.5">
            <div className="min-w-0">
              <p className="truncate text-sm text-slate-800">{document.filename}</p>
              <p className="mt-0.5 text-xs text-slate-500">
                {document.readAs.length > 0
                  ? `Read as ${document.readAs.join(', ').toLowerCase()}`
                  : 'Nothing in it could be identified'}
                {document.receivedAt ? ` · ${formatDateTime(document.receivedAt)}` : ''}
              </p>
            </div>
            <Chip
              label={document.parsed ? 'Readable' : 'Not read'}
              tone={document.parsed
                ? 'bg-brand-50 text-brand-700 ring-brand-200'
                : 'bg-slate-100 text-slate-500 ring-slate-200'}
            />
          </li>
        ))}
      </ul>
    </Panel>
  )
}

/**
 * One received document, and the judgement on it.
 *
 * Receiving a document has never made the evidence sufficient. This is where a
 * named person says whether it answers the question, and nothing infers it.
 */
function SubmissionRow({
  caseId,
  submission,
  busy,
  onAct,
}: {
  caseId: string
  submission: Submission
  busy: boolean
  onAct: (action: () => Promise<unknown>, key: string) => void
}) {
  const [note, setNote] = useState('')
  const [open, setOpen] = useState(false)
  const judged = submission.sufficiency !== 'PENDING_REVIEW'

  function review(sufficiency: 'SUFFICIENT' | 'INSUFFICIENT') {
    onAct(
      () =>
        investigationApi.reviewSubmission(caseId, submission.id, {
          sufficiency,
          reviewNote: note,
        }),
      submission.id,
    )
    setOpen(false)
  }

  return (
    <li className="rounded-md bg-slate-50 px-2.5 py-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="min-w-0 truncate text-xs font-medium text-slate-700">{submission.filename}</span>
        <Chip
          label={judged ? humanise(submission.sufficiency) : 'Awaiting review'}
          tone={
            submission.sufficiency === 'SUFFICIENT'
              ? 'bg-brand-50 text-brand-700 ring-brand-200'
              : submission.sufficiency === 'INSUFFICIENT'
                ? 'bg-rose-50 text-rose-700 ring-rose-200'
                : 'bg-slate-100 text-slate-500 ring-slate-200'
          }
        />
      </div>
      {judged ? (
        <p className="mt-0.5 text-[11px] text-slate-500">
          {submission.reviewedBy ? `Reviewed by ${submission.reviewedBy}` : 'Reviewed'}
          {submission.reviewNote ? ` — ${submission.reviewNote}` : ''}
        </p>
      ) : null}

      {open ? (
        <div className="mt-2 space-y-2">
          <textarea
            value={note}
            onChange={(event) => setNote(event.target.value)}
            rows={2}
            placeholder="What does this document establish, or fail to?"
            className="w-full rounded-md border border-slate-300 px-2 py-1.5 text-xs"
          />
          <div className="flex flex-wrap gap-2">
            <button type="button" className="btn-primary py-1 text-xs" disabled={busy}
                    onClick={() => review('SUFFICIENT')}>
              It answers the question
            </button>
            <button type="button" className="btn-secondary py-1 text-xs" disabled={busy}
                    onClick={() => review('INSUFFICIENT')}>
              It does not
            </button>
            <button type="button" className="text-xs text-slate-500 hover:text-slate-800"
                    onClick={() => setOpen(false)}>
              Cancel
            </button>
          </div>
        </div>
      ) : (
        <button type="button" className="mt-1 text-[11px] text-brand-700 transition hover:text-brand-800"
                onClick={() => setOpen(true)}>
          {judged ? 'Change the judgement' : 'Record a judgement'}
        </button>
      )}
    </li>
  )
}

/**
 * Composes the letter for one request, and takes the auditor to it.
 *
 * The letter used to be edited in a panel of its own here, which meant the
 * case had two places a taxpayer letter could be written and no single list of
 * what had been sent. It is composed from the approved items either way; the
 * difference is that it now lands in the box that records what went out.
 */
function DraftLetterButton({
  caseId,
  requestId,
  onDrafted,
}: {
  caseId: string
  requestId: string
  onDrafted: () => void
}) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function draft() {
    setBusy(true); setError(null)
    try {
      await investigationApi.draftRequestLetter(caseId, { request_id: requestId })
      onDrafted()
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not draft the letter.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="flex flex-wrap items-center gap-3">
      <button type="button" className="btn-secondary py-1 text-xs" disabled={busy}
              onClick={() => void draft()}>
        {busy ? 'Drafting…' : 'Draft the email to the taxpayer'}
      </button>
      <p className="text-xs text-slate-500">
        Written from the approved items above, and opened in the email box at the top of this tab.
      </p>
      {error ? <p className="text-[11px] text-rose-600">{error}</p> : null}
    </div>
  )
}
