import { useCallback, useEffect, useState } from 'react'
import { investigationApi } from '../../investigation/api'
import { formatDateTime } from '../../lib/format'
import type { Correspondence, CorrespondenceKind } from '../../investigation/types'
import { StateNotice } from '../StateNotice'
import { Chip, Notice, Panel } from './primitives'

const STATUS_TONE: Record<string, string> = {
  DRAFT: 'bg-slate-100 text-slate-600 ring-slate-200',
  IN_REVIEW: 'bg-sky-50 text-sky-700 ring-sky-200',
  APPROVED: 'bg-brand-50 text-brand-700 ring-brand-200',
  SUPERSEDED: 'bg-slate-100 text-slate-400 ring-slate-200',
}

const REQUEST_KINDS: CorrespondenceKind[] = ['INFORMATION_REQUEST', 'FOLLOW_UP_REQUEST']

/**
 * Drafts, edits and approves a taxpayer letter. The platform never sends one -
 * approving records that the auditor is satisfied with the wording.
 */
/**
 * How this draft's wording was arrived at.
 *
 * Worth showing rather than hiding: the figures and the ask are the same either
 * way - they are reproduced from settled blocks - but whether a person is
 * reading generated prose or the standard wording changes how closely they
 * should read it.
 */
function FramingNote({ provenance }: { provenance: Record<string, unknown> }) {
  const framing = provenance?.framing
  if (framing === 'generated') {
    return (
      <span
        title="The figures, items and deadline are reproduced exactly; only the surrounding wording was written."
        className="rounded-full bg-violet-50 px-2 py-0.5 text-[11px] font-medium text-violet-700 ring-1 ring-inset ring-violet-200"
      >
        Wording drafted
      </span>
    )
  }
  const reason = provenance?.fallback_reason
  if (typeof reason === 'string' && reason) {
    return (
      <span title={reason} className="text-[11px] text-slate-400">
        Standard wording
      </span>
    )
  }
  return null
}

export function CorrespondenceEditor({
  caseId, mode, title, subtitle, requestId, requestNumber, onChanged,
}: {
  caseId: string
  /** Request letters attach to a taxpayer request; findings letters to the outcome. */
  mode: 'request' | 'findings'
  title: string
  subtitle: string
  requestId?: string
  requestNumber?: string
  onChanged?: () => void
}) {
  const [letters, setLetters] = useState<Correspondence[]>([])
  const [loaded, setLoaded] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [reload, setReload] = useState(0)
  const [dueAt, setDueAt] = useState('')
  const [note, setNote] = useState('')

  const refresh = useCallback(() => setReload((value) => value + 1), [])

  useEffect(() => {
    let cancelled = false
    investigationApi
      .correspondence(caseId)
      .then((view) => {
        if (cancelled) return
        const wanted = mode === 'findings'
          ? view.items.filter((item) => item.kind === 'FINDINGS_COMMUNICATION')
          : view.items.filter(
              (item) => REQUEST_KINDS.includes(item.kind)
                && (!requestId || item.requestId === requestId),
            )
        setLetters(wanted)
        setError(null)
      })
      .catch((cause: unknown) => {
        if (!cancelled) setError(cause instanceof Error ? cause.message : 'Could not load correspondence.')
      })
      .finally(() => { if (!cancelled) setLoaded(true) })
    return () => { cancelled = true }
  }, [caseId, mode, requestId, reload])

  const active = letters.find((letter) => letter.status !== 'SUPERSEDED') ?? letters[0]

  async function draft() {
    setBusy(true)
    setError(null)
    try {
      if (mode === 'findings') {
        await investigationApi.draftFindingsLetter(caseId, {
          due_at: dueAt || null, auditor_note: note,
        })
      } else if (requestId) {
        await investigationApi.draftRequestLetter(caseId, {
          request_id: requestId, due_at: dueAt || null, auditor_note: note,
        })
      }
      setNote('')
      refresh()
      onChanged?.()
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not draft the communication.')
    } finally {
      setBusy(false)
    }
  }

  if (!loaded) return <StateNotice tone="loading" title="Loading" message="Fetching correspondence." />

  return (
    <Panel title={title} subtitle={subtitle}>
      {error ? <p className="mb-2 text-xs font-medium text-rose-600">{error}</p> : null}

      {!active ? (
        <div className="space-y-2">
          <div className="grid gap-2 sm:grid-cols-2">
            <label className="block">
              <span className="text-[11px] font-medium text-slate-600">Response due (optional)</span>
              <input type="date" value={dueAt} onChange={(e) => setDueAt(e.target.value)}
                     className="field-input mt-1 text-sm" />
            </label>
          </div>
          <label className="block">
            <span className="text-[11px] font-medium text-slate-600">
              Note to include (optional)
            </span>
            <textarea value={note} rows={2} onChange={(e) => setNote(e.target.value)}
                      className="field-input mt-1 resize-y text-sm"
                      placeholder="Anything to add to the letter in your own words." />
          </label>
          <button type="button" disabled={busy || (mode === 'request' && !requestId)}
                  onClick={() => void draft()} className="btn-primary py-1.5 text-xs">
            {busy ? 'Drafting…' : mode === 'findings'
              ? 'Draft taxpayer findings communication'
              : `Draft taxpayer request${requestNumber ? ` for ${requestNumber}` : ''}`}
          </button>
          <Notice>
            <span className="text-xs">
              The draft is composed from what the auditor approved. Internal reasoning — flags,
              severity, sampling rationale, model output — is never written into it.
            </span>
          </Notice>
        </div>
      ) : (
        <LetterEditor
          key={`${active.id}:${active.updatedAt}`}
          caseId={caseId}
          letter={active}
          onSaved={() => { refresh(); onChanged?.() }}
          onRedraft={() => void draft()}
          busy={busy}
        />
      )}

      {letters.length > 1 ? (
        <div className="mt-4 border-t border-slate-200 pt-3">
          <p className="text-[11px] font-medium tracking-wide text-slate-500 uppercase">
            Earlier versions
          </p>
          <ul className="mt-1.5 space-y-1 text-xs">
            {letters.filter((letter) => letter.id !== active.id).map((letter) => (
              <li key={letter.id} className="flex flex-wrap items-baseline gap-2 text-slate-600">
                <span className="font-mono">v{letter.version}</span>
                <Chip label={letter.status} tone={STATUS_TONE[letter.status]} />
                <span>{letter.subject}</span>
                <span className="text-slate-400">{formatDateTime(letter.createdAt)}</span>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </Panel>
  )
}

function LetterEditor({
  caseId, letter, onSaved, onRedraft, busy,
}: {
  caseId: string
  letter: Correspondence
  onSaved: () => void
  onRedraft: () => void
  busy: boolean
}) {
  // Remounted by the parent whenever the stored letter changes, so these start
  // from the saved values rather than being reset in an effect.
  const [subject, setSubject] = useState(letter.subject)
  const [body, setBody] = useState(letter.body)
  const [dueAt, setDueAt] = useState(letter.dueAt ?? '')
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [showGenerated, setShowGenerated] = useState(false)

  const dirty = subject !== letter.subject || body !== letter.body || dueAt !== (letter.dueAt ?? '')
  const approved = letter.status === 'APPROVED'

  async function save(status?: 'APPROVED') {
    setSaving(true)
    setError(null)
    try {
      await investigationApi.updateCorrespondence(caseId, letter.id, {
        subject, body, due_at: dueAt || null,
        ...(status ? { status, approved_by: 'Auditor' } : {}),
      })
      onSaved()
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not save the communication.')
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-2">
        <Chip label={letter.kindLabel} tone="bg-slate-100 text-slate-600 ring-slate-200" />
        <Chip label={letter.status} tone={STATUS_TONE[letter.status]} />
        <span className="text-xs text-slate-500">Version {letter.version}</span>
        {letter.auditorEdited ? (
          <Chip label="Auditor edited" tone="bg-sky-50 text-sky-700 ring-sky-200" />
        ) : null}
        {letter.requestNumber ? (
          <span className="font-mono text-[11px] text-slate-500">{letter.requestNumber}</span>
        ) : null}
        <FramingNote provenance={letter.provenance} />
      </div>

      <label className="block">
        <span className="text-[11px] font-medium text-slate-600">Subject</span>
        <input value={subject} disabled={approved} onChange={(e) => setSubject(e.target.value)}
               className="field-input mt-1 text-sm" />
      </label>

      <label className="block">
        <span className="text-[11px] font-medium text-slate-600">Communication</span>
        <textarea
          value={body}
          disabled={approved}
          rows={Math.min(30, Math.max(12, body.split('\n').length + 1))}
          onChange={(e) => setBody(e.target.value)}
          className="field-input mt-1 resize-y font-sans text-sm leading-relaxed"
        />
      </label>

      <label className="block max-w-xs">
        <span className="text-[11px] font-medium text-slate-600">Response due</span>
        <input type="date" value={dueAt} disabled={approved} onChange={(e) => setDueAt(e.target.value)}
               className="field-input mt-1 text-sm" />
      </label>

      {error ? <p className="text-xs font-medium text-rose-600">{error}</p> : null}

      <div className="flex flex-wrap gap-2">
        {!approved ? (
          <>
            <button type="button" disabled={saving || !dirty} onClick={() => void save()}
                    className="btn-secondary py-1 text-xs">
              {saving ? 'Saving…' : 'Save draft'}
            </button>
            <button type="button" disabled={saving} onClick={() => void save('APPROVED')}
                    className="btn-primary py-1 text-xs">
              Approve communication
            </button>
            <button type="button" disabled={busy} onClick={onRedraft} className="btn-secondary py-1 text-xs">
              Regenerate draft
            </button>
          </>
        ) : (
          <p className="text-xs text-slate-600">
            Approved by {letter.approvedBy}
            {letter.approvedAt ? ` on ${formatDateTime(letter.approvedAt)}` : ''}. The platform does
            not send correspondence — issue it through your usual channel.
          </p>
        )}
        {letter.auditorEdited ? (
          <button type="button" onClick={() => setShowGenerated(!showGenerated)}
                  className="btn-secondary py-1 text-xs">
            {showGenerated ? 'Hide the generated draft' : 'Compare with the generated draft'}
          </button>
        ) : null}
      </div>

      {showGenerated ? (
        <pre className="mt-2 max-h-72 overflow-auto rounded-lg bg-slate-50 p-3 font-sans text-xs whitespace-pre-wrap text-slate-600">
          {letter.generatedBody}
        </pre>
      ) : null}
    </div>
  )
}
