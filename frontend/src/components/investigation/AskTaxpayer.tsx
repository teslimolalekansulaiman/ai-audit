/**
 * Asking the taxpayer about the thing on screen, from wherever it is on screen.
 *
 * One control because it is one act. An auditor working through a case meets
 * the same question on every surface - a validation issue, a check that read
 * the register and reported something odd, a reading awaiting agreement, a
 * reconciliation that would not close - and the answer to all of them is
 * sometimes "ask them". It used to be answerable on one surface out of four,
 * and only for the questions the investigation had raised for itself.
 *
 * Nothing here sends anything. Every ask joins the case's one pending request
 * and waits there; they leave together as a single letter when the auditor
 * finishes the review. That is what makes this safe to put on forty cards: a
 * taxpayer gets one email asking for eleven things, not eleven emails.
 *
 * The composer was written twice before this, in `QuestionsPanel` and
 * `IssueDetailPanel`, and the two had already drifted. Lifting it is what lets
 * the other four surfaces have it without writing it a third and fourth time.
 */

import { useEffect, useState } from 'react'
import { investigationApi } from '../../investigation/api'
import type { AskKind, DocumentKindOption } from '../../investigation/types'

export function AskTaxpayer({
  caseId,
  subject,
  kindOptions,
  onAsked,
  compact = false,
}: {
  caseId: string
  /** What prompted it, recorded on the ask so the request says what it is about. */
  subject: string
  /** Supplied where the screen already has them; fetched once where it does not. */
  kindOptions?: DocumentKindOption[]
  /** Called after an ask lands, for a screen that wants to refresh a count. */
  onAsked?: () => void
  /** Buttons only until one is pressed, for a card with little room. */
  compact?: boolean
}) {
  const [asking, setAsking] = useState<AskKind | null>(null)
  const [kinds, setKinds] = useState<DocumentKindOption[]>(kindOptions ?? [])
  const [question, setQuestion] = useState('')
  const [documentKind, setDocumentKind] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [asked, setAsked] = useState<string | null>(null)

  // Only where the screen did not already have them, and only once it is
  // actually needed: a document picker on a card nobody opened is a request
  // per card on a page of forty.
  useEffect(() => {
    if (kindOptions?.length || kinds.length || asking !== 'DOCUMENT') return
    let live = true
    investigationApi
      .summary(caseId)
      .then((found) => { if (live) setKinds(found.kindOptions) })
      .catch(() => { /* the picker stays empty and says so; the ask is refused rather than mis-filed */ })
    return () => { live = false }
  }, [asking, caseId, kindOptions, kinds.length])

  function open(kind: AskKind) {
    setAsked(null)
    setError(null)
    setAsking(asking === kind ? null : kind)
  }

  async function send() {
    setError(null)
    if (!question.trim()) { setError('Say what is being asked for.'); return }
    if (asking === 'DOCUMENT' && !documentKind) { setError('Name the document.'); return }
    setBusy(true)
    try {
      const result = await investigationApi.askOnTheCase(caseId, {
        askKind: asking as AskKind,
        question: question.trim(),
        documentKind: asking === 'DOCUMENT' ? documentKind : null,
        // What was on screen when they pressed it. Without this the request
        // carries a question and no account of what raised it, and the auditor
        // reading the letter a week later cannot tell.
        rationale: `Asked about: ${subject}`,
      })
      setAsked(
        `Added to ${result.requestNumber}. ${result.pendingItems} item(s) held — nothing is sent `
        + 'until you finish the review.',
      )
      setAsking(null)
      setQuestion('')
      setDocumentKind('')
      onAsked?.()
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'The ask was not recorded.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className={compact ? '' : 'space-y-2'}>
      <div className="flex flex-wrap gap-2">
        <button
          type="button"
          onClick={() => open('INFORMATION')}
          className={asking === 'INFORMATION' ? 'btn-primary py-1.5 text-xs' : 'btn-secondary py-1.5 text-xs'}
        >
          Ask the taxpayer — information
        </button>
        <button
          type="button"
          onClick={() => open('DOCUMENT')}
          className={asking === 'DOCUMENT' ? 'btn-primary py-1.5 text-xs' : 'btn-secondary py-1.5 text-xs'}
        >
          Ask the taxpayer — document
        </button>
      </div>

      {asked ? (
        <p className="mt-2 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-800">
          {asked}
        </p>
      ) : null}

      {error ? (
        <p className="mt-2 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800">
          {error}
        </p>
      ) : null}

      {asking ? (
        <div className="mt-2 rounded-lg border border-slate-200 bg-white p-3">
          {asking === 'DOCUMENT' ? (
            <label className="block">
              <span className="text-[11px] font-medium text-slate-600">Which document</span>
              <select
                value={documentKind}
                onChange={(event) => setDocumentKind(event.target.value)}
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              >
                <option value="">
                  {kinds.length ? 'Choose a document…' : 'Loading the document list…'}
                </option>
                {kinds.map((option) => (
                  <option key={option.value} value={option.value}>{option.label}</option>
                ))}
              </select>
            </label>
          ) : null}

          <label className="mt-2 block">
            <span className="text-[11px] font-medium text-slate-600">
              {asking === 'DOCUMENT' ? 'What is wanted, and for what period' : 'The question'}
            </span>
            <textarea
              value={question}
              onChange={(event) => setQuestion(event.target.value)}
              rows={2}
              placeholder={asking === 'DOCUMENT'
                ? 'The purchase invoices for the twenty-two lines.'
                : 'What were these purchases for?'}
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
            />
          </label>

          <div className="mt-2 flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setAsking(null)}
              disabled={busy}
              className="rounded-lg px-3 py-1.5 text-xs text-slate-600 hover:bg-slate-100 disabled:opacity-50"
            >
              Cancel
            </button>
            <button
              type="button"
              onClick={() => void send()}
              disabled={busy}
              className="rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-medium text-white disabled:opacity-50"
            >
              {busy ? 'Adding…' : 'Add to the request'}
            </button>
          </div>
        </div>
      ) : null}
    </div>
  )
}
