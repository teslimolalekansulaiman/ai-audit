import { useEffect, useMemo, useRef, useState } from 'react'
import { investigationApi } from '../../investigation/api'
import {
  CATEGORY_LABELS, FINDING_STATUS_LABELS, RULE_CATEGORIES,
} from '../../investigation/display'
import type { Finding, FindingDraft, FindingStatus } from '../../investigation/types'
import { regulationsApi } from '../../regulations/api'
import type { ArticleSummary, RegulationDocument } from '../../regulations/types'
import { useModalDismiss } from '../../hooks/useModalDismiss'
import { caseApi } from '../../lib/api'
import type { CaseDocument } from '../../types'
import { CloseIcon } from '../Icons'
import { StateNotice } from '../StateNotice'

const STATUSES: FindingStatus[] = ['POTENTIAL_ISSUE', 'CONFIRMED', 'REQUIRES_FURTHER_INVESTIGATION']

/** The form's label style, matching the rest of the workspace. */
const LABEL = 'text-[11px] font-medium text-slate-600'

/** What each status commits the auditor to, said before they pick one. */
const STATUS_BLURB: Record<FindingStatus, string> = {
  POTENTIAL_ISSUE: 'A lead worth recording. It stays on the file and out of the report.',
  CONFIRMED: 'Concluded. This one reaches the report and the proposed assessment.',
  REQUIRES_FURTHER_INVESTIGATION: 'Open, and named as open. It stays out of the report until you conclude it.',
}

function emptyDraft(period: { from: string; to: string }): FindingDraft {
  return {
    title: '',
    statement: '',
    status: 'POTENTIAL_ISSUE',
    category: null,
    rationale: '',
    amount: null,
    vatImpact: null,
    // Seeded from the case, because the common answer is "the period under
    // audit" and retyping it invites a typo into an assessment.
    periodFrom: period.from || null,
    periodTo: period.to || null,
    relatedReference: '',
    relatedDocumentId: null,
    regulatoryReference: '',
    regulationVersionId: null,
    regulationArticle: '',
    supportingEvidence: [],
    attachmentDocumentIds: [],
    auditorComment: '',
  }
}

function draftFrom(finding: Finding): FindingDraft {
  return {
    title: finding.title,
    statement: finding.statement,
    status: finding.status,
    category: finding.category,
    rationale: finding.rationale,
    amount: finding.amount,
    vatImpact: finding.vatImpact,
    periodFrom: finding.periodFrom,
    periodTo: finding.periodTo,
    relatedReference: finding.relatedReference,
    relatedDocumentId: finding.relatedDocumentId,
    regulatoryReference: finding.regulatoryReference,
    regulationVersionId: finding.regulationVersionId,
    regulationArticle: finding.regulationArticle,
    supportingEvidence: finding.supportingEvidence,
    attachmentDocumentIds: finding.attachments.map((attachment) => attachment.documentId),
    auditorComment: finding.auditorComment,
  }
}

/**
 * The auditor writing a finding the checks never raised.
 *
 * The engine looks for what it has rules for. An audit finds things it has no
 * rule for — a pattern in the correspondence, something a director said, a
 * document that should exist and does not — and before this the platform had
 * nowhere to put those. They were either lost or forced onto whichever rule
 * half fitted, and the second is worse: it puts a measured population behind a
 * conclusion that was reached by judgement.
 *
 * So the form is deliberately shallow. A title and a description are the only
 * things required, because a figure the audit has not established must not be
 * demanded of it — an empty VAT impact says "not quantified" and a zero says
 * "quantified at nothing", and those are different statements to make about a
 * taxpayer. Status carries the same care: it opens on a potential issue rather
 * than a conclusion, so recording a lead never assesses one.
 */
export function AddFindingModal({
  caseId,
  period,
  editing,
  onSaved,
  onClose,
}: {
  caseId: string
  /** The case's own audit period, used as the default for a new finding. */
  period: { from: string; to: string }
  /** The finding being edited, or nothing when writing a new one. */
  editing?: Finding
  onSaved: () => void
  onClose: () => void
}) {
  const [draft, setDraft] = useState<FindingDraft>(
    editing ? draftFrom(editing) : emptyDraft(period),
  )
  const [documents, setDocuments] = useState<CaseDocument[]>([])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const firstField = useRef<HTMLInputElement>(null)

  useModalDismiss(onClose)
  useEffect(() => { firstField.current?.focus() }, [])

  useEffect(() => {
    let cancelled = false
    caseApi
      .listDocuments(caseId)
      .then((rows) => { if (!cancelled) setDocuments(rows) })
      // A document list that will not load is a smaller problem than a form
      // that will not open: the auditor can still type the reference.
      .catch(() => { if (!cancelled) setDocuments([]) })
    return () => { cancelled = true }
  }, [caseId])

  function set<K extends keyof FindingDraft>(key: K, value: FindingDraft[K]) {
    setDraft((current) => ({ ...current, [key]: value }))
  }

  const ready = draft.title.trim().length > 0 && draft.statement.trim().length > 0

  async function save() {
    if (!ready) return
    setBusy(true); setError(null)
    try {
      if (editing) {
        await investigationApi.updateFinding(caseId, editing.id, {
          title: draft.title,
          statement: draft.statement,
          status: draft.status,
          category: draft.category,
          rationale: draft.rationale,
          amount: draft.amount,
          vat_impact: draft.vatImpact,
          period_from: draft.periodFrom,
          period_to: draft.periodTo,
          related_reference: draft.relatedReference,
          related_document_id: draft.relatedDocumentId,
          regulatory_reference: draft.regulatoryReference,
          regulation_version_id: draft.regulationVersionId,
          regulation_article: draft.regulationArticle,
          supporting_evidence: draft.supportingEvidence,
          attachment_document_ids: draft.attachmentDocumentIds,
          auditor_comment: draft.auditorComment,
          // Every optional field is sent, including the empty ones. The API
          // reads a field sent as null as "erase it" and an absent one as
          // "leave it", and this form knows the whole state of the finding —
          // so a box the auditor emptied is emptied on the record too.
        })
      } else {
        await investigationApi.addFinding(caseId, draft)
      }
      onSaved()
      onClose()
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'The finding was not saved.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4 backdrop-blur-sm sm:p-6">
      <div className="absolute inset-0" onClick={onClose} aria-hidden="true" />

      {/* The form is long, so the body scrolls inside the frame rather than
          the frame scrolling off the screen: the header saying what this is
          and the footer holding Save both stay where the auditor left them. */}
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="add-finding-title"
        className="relative flex max-h-full w-full max-w-3xl flex-col overflow-hidden rounded-2xl bg-slate-50 shadow-2xl"
      >
        <header className="flex shrink-0 items-start justify-between gap-4 border-b border-slate-200 bg-white px-6 py-4">
          <div>
            <h2 id="add-finding-title" className="text-lg font-semibold text-slate-900">
              {editing ? 'Edit finding' : 'Add a finding'}
            </h2>
            <p className="mt-0.5 text-xs text-slate-500">
              Something the audit found that no check raised. It is recorded as yours and reads as
              yours — never as a measured result.
            </p>
          </div>
          <button type="button" aria-label="Close" onClick={onClose}
                  className="rounded-lg p-1.5 text-slate-400 transition hover:bg-slate-100 hover:text-slate-700">
            <CloseIcon />
          </button>
        </header>

        <div className="min-h-0 flex-1 space-y-5 overflow-y-auto px-6 py-5">
          <Section title="What was found">
            <label className="block">
              <span className={LABEL}>Title</span>
              <input ref={firstField} value={draft.title} disabled={busy}
                     onChange={(event) => set('title', event.target.value)}
                     placeholder="Input tax recovered on staff entertainment"
                     className="field-input mt-1" />
            </label>
            <label className="block">
              <span className={LABEL}>Description</span>
              <textarea value={draft.statement} rows={4} disabled={busy}
                        onChange={(event) => set('statement', event.target.value)}
                        placeholder="What you found, in the words the report should use."
                        className="field-input mt-1" />
            </label>
            <label className="block">
              <span className={LABEL}>Why you reached it (internal, optional)</span>
              <textarea value={draft.rationale} rows={2} disabled={busy}
                        onChange={(event) => set('rationale', event.target.value)}
                        placeholder="Kept on the file and never sent to the taxpayer."
                        className="field-input mt-1" />
            </label>
          </Section>

          <Section title="How it is classified">
            <div className="grid gap-3 sm:grid-cols-2">
              <label className="block">
                <span className={LABEL}>Category</span>
                <select value={draft.category ?? ''} disabled={busy}
                        onChange={(event) => set('category', event.target.value || null)}
                        className="field-input mt-1">
                  <option value="">Not categorised</option>
                  {RULE_CATEGORIES.map((value) => (
                    <option key={value} value={value}>{CATEGORY_LABELS[value] ?? value}</option>
                  ))}
                </select>
              </label>
              <label className="block">
                <span className={LABEL}>Status</span>
                <select value={draft.status} disabled={busy}
                        onChange={(event) => set('status', event.target.value as FindingStatus)}
                        className="field-input mt-1">
                  {STATUSES.map((value) => (
                    <option key={value} value={value}>{FINDING_STATUS_LABELS[value]}</option>
                  ))}
                </select>
              </label>
            </div>
            <p className="text-xs text-slate-500">{STATUS_BLURB[draft.status]}</p>
          </Section>

          <Section title="What it is worth, and when">
            <div className="grid gap-3 sm:grid-cols-2">
              <MoneyField label="Amount concerned" value={draft.amount}
                          disabled={busy} onChange={(value) => set('amount', value)} />
              <MoneyField label="VAT affected" value={draft.vatImpact}
                          disabled={busy} onChange={(value) => set('vatImpact', value)} />
            </div>
            <p className="text-xs text-slate-500">
              Leave either blank if the audit has not established it. Blank reads as “not
              quantified”; a zero would read as “quantified at nothing”, and only one of those is
              true.
            </p>
            <div className="grid gap-3 sm:grid-cols-2">
              <label className="block">
                <span className={LABEL}>Period affected — from</span>
                <input type="date" value={draft.periodFrom ?? ''} disabled={busy}
                       onChange={(event) => set('periodFrom', event.target.value || null)}
                       className="field-input mt-1" />
              </label>
              <label className="block">
                <span className={LABEL}>Period affected — to</span>
                <input type="date" value={draft.periodTo ?? ''} disabled={busy}
                       onChange={(event) => set('periodTo', event.target.value || null)}
                       className="field-input mt-1" />
              </label>
            </div>
          </Section>

          <Section title="Related document or transaction (optional)">
            <label className="block">
              <span className={LABEL}>Reference</span>
              <input value={draft.relatedReference} disabled={busy}
                     onChange={(event) => set('relatedReference', event.target.value)}
                     placeholder="Invoice INV-88213, or GL line 4412"
                     className="field-input mt-1" />
            </label>
            {documents.length > 0 ? (
              <label className="block">
                <span className={LABEL}>A document on this case</span>
                <select value={draft.relatedDocumentId ?? ''} disabled={busy}
                        onChange={(event) => set('relatedDocumentId', event.target.value || null)}
                        className="field-input mt-1">
                  <option value="">None</option>
                  {documents.map((document) => (
                    <option key={document.id} value={document.id}>{document.filename}</option>
                  ))}
                </select>
              </label>
            ) : null}
          </Section>

          <RegulationPicker
            reference={draft.regulatoryReference}
            versionId={draft.regulationVersionId}
            article={draft.regulationArticle}
            disabled={busy}
            onChange={(next) => setDraft((current) => ({ ...current, ...next }))}
          />

          <Section title="Supporting evidence">
            <EvidenceLines lines={draft.supportingEvidence} disabled={busy}
                           onChange={(lines) => set('supportingEvidence', lines)} />
            {documents.length > 0 ? (
              <DocumentPicker
                documents={documents}
                selected={draft.attachmentDocumentIds}
                disabled={busy}
                onChange={(ids) => set('attachmentDocumentIds', ids)}
              />
            ) : null}
          </Section>

          <label className="block">
            <span className={LABEL}>A note for the record (optional)</span>
            <input value={draft.auditorComment} disabled={busy}
                   onChange={(event) => set('auditorComment', event.target.value)}
                   placeholder="Anything the next reader should know."
                   className="field-input mt-1" />
          </label>

          {error ? <StateNotice tone="error" title="Not saved" message={error} /> : null}
        </div>

        <footer className="flex shrink-0 flex-wrap items-center justify-end gap-3 border-t border-slate-200 bg-white px-6 py-4">
          <span className="mr-auto text-xs text-slate-500">
            A title and a description are all that is required.
          </span>
          <button type="button" className="btn-secondary" disabled={busy} onClick={onClose}>
            Cancel
          </button>
          <button type="button" className="btn-primary" disabled={!ready || busy}
                  onClick={() => void save()}>
            {busy ? 'Saving…' : editing ? 'Save changes' : 'Add the finding'}
          </button>
        </footer>
      </div>
    </div>
  )
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="space-y-3 rounded-xl border border-slate-200 bg-white px-5 py-4">
      <h3 className="text-[11px] font-semibold tracking-wide text-slate-500 uppercase">{title}</h3>
      {children}
    </section>
  )
}

/**
 * A figure, or the absence of one.
 *
 * Empty is a real answer here and is stored as one. Coercing a blank box to
 * zero would put a measurement on the file that nobody made.
 */
function MoneyField({
  label, value, disabled, onChange,
}: {
  label: string
  value: string | null
  disabled: boolean
  onChange: (value: string | null) => void
}) {
  return (
    <label className="block">
      <span className={LABEL}>{label} (SAR, optional)</span>
      <input
        inputMode="decimal"
        value={value ?? ''}
        disabled={disabled}
        onChange={(event) => {
          const raw = event.target.value.trim()
          onChange(raw === '' ? null : raw)
        }}
        placeholder="Leave blank if not established"
        className="field-input mt-1"
      />
    </label>
  )
}

/**
 * The regulation behind the finding, where there is one.
 *
 * "No" is a first-class answer and the default. A finding is allowed to have no
 * regulatory basis; what it is not allowed to have is one nobody can resolve,
 * so the picker offers only what has actually been ingested, and where nothing
 * has been, it says so and takes the auditor's own wording instead of inviting
 * them to choose from an empty list.
 */
function RegulationPicker({
  reference, versionId, article, disabled, onChange,
}: {
  reference: string
  versionId: string | null
  article: string
  disabled: boolean
  onChange: (next: {
    regulatoryReference: string; regulationVersionId: string | null; regulationArticle: string
  }) => void
}) {
  const [related, setRelated] = useState(reference.length > 0 || versionId !== null)
  const [documents, setDocuments] = useState<RegulationDocument[] | null>(null)
  /**
   * The articles, tagged with the version they came from.
   *
   * Kept as one value rather than a list beside a loading flag, so the two can
   * never disagree: a select still holding the previous instrument's articles
   * for a frame is how the wrong article gets picked.
   */
  const [loaded, setLoaded] = useState<{ versionId: string; articles: ArticleSummary[] } | null>(null)

  useEffect(() => {
    if (!related || documents !== null) return
    let cancelled = false
    regulationsApi
      .list()
      .then((result) => { if (!cancelled) setDocuments(result.documents) })
      .catch(() => { if (!cancelled) setDocuments([]) })
    return () => { cancelled = true }
  }, [related, documents])

  useEffect(() => {
    if (!versionId) return
    let cancelled = false
    regulationsApi
      .articles(versionId)
      .then((result) => { if (!cancelled) setLoaded({ versionId, articles: result.articles }) })
      .catch(() => { if (!cancelled) setLoaded({ versionId, articles: [] }) })
    return () => { cancelled = true }
  }, [versionId])

  const shown = loaded?.versionId === versionId ? loaded.articles : []
  const loadingArticles = versionId !== null && loaded?.versionId !== versionId

  /** Every ingested version, flattened, so one select does the whole choice. */
  const versions = useMemo(
    () =>
      (documents ?? []).flatMap((document) =>
        document.versions.map((version) => ({
          id: version.id,
          label: `${document.code} — ${document.shortTitle || document.title} (v${version.version})`,
        })),
      ),
    [documents],
  )

  return (
    <Section title="Related to a regulation?">
      <div className="flex flex-wrap gap-4">
        {[
          { value: false, label: 'No' },
          { value: true, label: 'Yes' },
        ].map((option) => (
          <label key={String(option.value)} className="flex items-center gap-2 text-sm text-slate-700">
            <input
              type="radio"
              name="finding-regulation"
              checked={related === option.value}
              disabled={disabled}
              onChange={() => {
                setRelated(option.value)
                if (!option.value) {
                  onChange({ regulatoryReference: '', regulationVersionId: null, regulationArticle: '' })
                }
              }}
            />
            {option.label}
          </label>
        ))}
      </div>

      {!related ? (
        <p className="text-xs text-slate-500">
          A finding is allowed to have no regulatory basis. It is not allowed to have one we invented.
        </p>
      ) : documents === null ? (
        <p className="text-xs text-slate-500">Loading the corpus…</p>
      ) : versions.length === 0 ? (
        <div className="space-y-2">
          <p className="text-xs text-amber-800">
            No regulation has been ingested yet, so there is nothing to cite from. Type the reference
            you are relying on — it is recorded as your wording rather than as a resolved citation.
          </p>
          <input value={reference} disabled={disabled}
                 onChange={(event) => onChange({
                   regulatoryReference: event.target.value,
                   regulationVersionId: null,
                   regulationArticle: '',
                 })}
                 placeholder="Article 50 of the VAT Implementing Regulations"
                 className="field-input" />
        </div>
      ) : (
        <div className="space-y-3">
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="block">
              <span className={LABEL}>Regulation</span>
              <select value={versionId ?? ''} disabled={disabled}
                      onChange={(event) => onChange({
                        regulatoryReference: '',
                        regulationVersionId: event.target.value || null,
                        regulationArticle: '',
                      })}
                      className="field-input mt-1">
                <option value="">Choose one</option>
                {versions.map((version) => (
                  <option key={version.id} value={version.id}>{version.label}</option>
                ))}
              </select>
            </label>
            <label className="block">
              <span className={LABEL}>Article</span>
              <select value={article} disabled={disabled || !versionId || loadingArticles}
                      onChange={(event) => {
                        const chosen = shown.find((item) => String(item.number) === event.target.value)
                        onChange({
                          regulatoryReference: chosen
                            ? `${chosen.label}${chosen.title ? ` — ${chosen.title}` : ''}`
                            : '',
                          regulationVersionId: versionId,
                          regulationArticle: event.target.value,
                        })
                      }}
                      className="field-input mt-1">
                <option value="">
                  {loadingArticles ? 'Loading…' : versionId ? 'Choose one' : 'Pick a regulation first'}
                </option>
                {shown.map((item) => (
                  <option key={item.number} value={String(item.number)}>
                    {item.label}{item.title ? ` — ${item.title}` : ''}
                  </option>
                ))}
              </select>
            </label>
          </div>
          {reference ? (
            <p className="text-xs text-slate-600">Cited as: {reference}</p>
          ) : null}
        </div>
      )}
    </Section>
  )
}

/** Evidence the auditor names in words: a row, a sample, a conversation. */
function EvidenceLines({
  lines, disabled, onChange,
}: {
  lines: string[]
  disabled: boolean
  onChange: (lines: string[]) => void
}) {
  const [entry, setEntry] = useState('')

  function add() {
    const value = entry.trim()
    if (!value || lines.includes(value)) { setEntry(''); return }
    onChange([...lines, value])
    setEntry('')
  }

  return (
    <div>
      <span className={LABEL}>What supports it</span>
      <div className="mt-1 flex gap-2">
        <input value={entry} disabled={disabled}
               onChange={(event) => setEntry(event.target.value)}
               onKeyDown={(event) => {
                 if (event.key === 'Enter') { event.preventDefault(); add() }
               }}
               placeholder="Purchase register rows 410–412"
               className="field-input flex-1" />
        <button type="button" className="btn-secondary" disabled={disabled || !entry.trim()}
                onClick={add}>
          Add
        </button>
      </div>
      {lines.length > 0 ? (
        <ul className="mt-2 space-y-1.5">
          {lines.map((line) => (
            <li key={line}
                className="flex items-center gap-2 rounded-lg border border-slate-200 bg-white px-3 py-1.5">
              <span className="min-w-0 flex-1 truncate text-sm text-slate-700">{line}</span>
              <button type="button" aria-label={`Remove ${line}`} disabled={disabled}
                      onClick={() => onChange(lines.filter((entry) => entry !== line))}
                      className="rounded p-1 text-slate-400 transition hover:bg-slate-100 hover:text-slate-700">
                <CloseIcon className="h-4 w-4" />
              </button>
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  )
}

/** Documents already on the case. Linked, never copied. */
function DocumentPicker({
  documents, selected, disabled, onChange,
}: {
  documents: CaseDocument[]
  selected: string[]
  disabled: boolean
  onChange: (ids: string[]) => void
}) {
  return (
    <div>
      <span className={LABEL}>Documents already on this case</span>
      <ul className="mt-1 max-h-40 space-y-1 overflow-y-auto rounded-lg border border-slate-200 bg-white p-2">
        {documents.map((document) => (
          <li key={document.id}>
            <label className="flex items-center gap-2 rounded px-2 py-1 text-sm text-slate-700 hover:bg-slate-50">
              <input
                type="checkbox"
                disabled={disabled}
                checked={selected.includes(document.id)}
                onChange={(event) =>
                  onChange(
                    event.target.checked
                      ? [...selected, document.id]
                      : selected.filter((id) => id !== document.id),
                  )
                }
              />
              <span className="min-w-0 flex-1 truncate">{document.filename}</span>
            </label>
          </li>
        ))}
      </ul>
    </div>
  )
}
