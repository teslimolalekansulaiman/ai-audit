import { useState } from 'react'
import { ApiError } from '../../lib/api'
import { regulationsApi } from '../../regulations/api'
import type { IngestMetadata, IngestionReport } from '../../regulations/types'
import { Notice, Panel } from '../investigation/primitives'

const DOCUMENT_TYPES = [
  { value: 'LAW', label: 'Law - primary legislation' },
  { value: 'REGULATION', label: 'Regulation - made under a law' },
  { value: 'AGREEMENT', label: 'Agreement / treaty' },
  { value: 'RULING', label: 'Ruling' },
  { value: 'CIRCULAR', label: 'Circular' },
  { value: 'GUIDELINE', label: 'Guideline - explanatory, not binding' },
  { value: 'GUIDANCE', label: 'Guidance - explanatory, not binding' },
  { value: 'OTHER', label: 'Other' },
]

const EMPTY: IngestMetadata = {
  code: '',
  title: '',
  shortTitle: '',
  documentType: 'REGULATION',
  authority: '',
  jurisdiction: '',
  sourceUrl: '',
  language: '',
  version: '1',
  status: 'ACTIVE',
  authoritativeLanguage: false,
  publicationDate: '',
  effectiveFrom: '',
  effectiveTo: '',
  supersedesVersion: '',
  notes: '',
}

const inputClass =
  'w-full rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-800 focus:border-brand-500 focus:ring-1 focus:ring-brand-500 focus:outline-none'

const STATUSES = [
  { value: 'ACTIVE', label: 'Active - in force' },
  { value: 'DRAFT', label: 'Draft - not yet in force' },
  { value: 'SUPERSEDED', label: 'Superseded - replaced by a later version' },
  { value: 'REPEALED', label: 'Repealed - no longer law' },
]

function Field({ label, hint, children }: { label: string; hint?: string; children: React.ReactNode }) {
  return (
    <label className="block">
      <span className="mb-1 block text-[11px] font-medium tracking-wide text-slate-500 uppercase">{label}</span>
      {children}
      {hint ? <span className="mt-1 block text-[11px] text-slate-400">{hint}</span> : null}
    </label>
  )
}

/**
 * Loading an instrument.
 *
 * Preview first, deliberately: what matters about an ingestion is whether the
 * legal structure came out intact, and that is worth seeing before the text is
 * in the index rather than after somebody has cited it.
 */
export function IngestPanel({ onIngested }: { onIngested: () => void }) {
  const [file, setFile] = useState<File | null>(null)
  const [metadata, setMetadata] = useState<IngestMetadata>(EMPTY)
  const [preview, setPreview] = useState<{ report: IngestionReport; language: string; articles: { number: number; title: string }[] } | null>(null)
  const [result, setResult] = useState<{ summary: string; report: IngestionReport } | null>(null)
  const [busy, setBusy] = useState<'preview' | 'ingest' | null>(null)
  const [error, setError] = useState<string | null>(null)

  const set = (patch: Partial<IngestMetadata>) => setMetadata({ ...metadata, ...patch })

  async function runPreview() {
    if (!file) return
    setBusy('preview')
    setError(null)
    setResult(null)
    try {
      const outcome = await regulationsApi.preview(file, metadata)
      setPreview({ report: outcome.report, language: outcome.language, articles: outcome.articles })
      if (!metadata.language) set({ language: outcome.language })
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : 'The preview failed.')
    } finally {
      setBusy(null)
    }
  }

  async function runIngest(force: boolean) {
    if (!file) return
    setBusy('ingest')
    setError(null)
    try {
      const outcome = await regulationsApi.ingest(file, metadata, force)
      setResult({ summary: outcome.summary, report: outcome.report })
      setPreview(null)
      onIngested()
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : 'The ingestion failed.')
    } finally {
      setBusy(null)
    }
  }

  const ready = file !== null && metadata.code.trim() !== '' && metadata.title.trim() !== ''
  const failed = preview?.report.verdict === 'FAILED'

  return (
    <div className="space-y-4">
      <Panel title="Load a regulation" subtitle="PDF or DOCX. Scanned pages are reported rather than skipped.">
        <div className="space-y-4 px-5 py-4">
          <input
            type="file"
            accept=".pdf,.docx"
            onChange={(event) => {
              setFile(event.target.files?.[0] ?? null)
              setPreview(null)
              setResult(null)
            }}
            className="block w-full text-sm text-slate-600 file:mr-3 file:rounded-lg file:border-0 file:bg-brand-400 file:px-4 file:py-2 file:text-sm file:font-medium file:text-slate-950"
          />

          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            <Field label="Code" hint="Short and permanent. Every citation starts with it.">
              <input
                className={inputClass}
                value={metadata.code}
                placeholder="VAT_IR"
                onChange={(event) => set({ code: event.target.value.toUpperCase() })}
              />
            </Field>
            <Field label="Title">
              <input
                className={inputClass}
                dir="auto"
                value={metadata.title}
                onChange={(event) => set({ title: event.target.value })}
              />
            </Field>
            <Field label="Short title" hint="What a citation prints.">
              <input
                className={inputClass}
                dir="auto"
                value={metadata.shortTitle}
                onChange={(event) => set({ shortTitle: event.target.value })}
              />
            </Field>
            <Field label="Type" hint="Guidance does not outrank the regulation it explains.">
              <select
                className={inputClass}
                value={metadata.documentType}
                onChange={(event) => set({ documentType: event.target.value })}
              >
                {DOCUMENT_TYPES.map((option) => (
                  <option key={option.value} value={option.value}>
                    {option.label}
                  </option>
                ))}
              </select>
            </Field>
            <Field label="Authority">
              <input
                className={inputClass}
                value={metadata.authority}
                onChange={(event) => set({ authority: event.target.value })}
              />
            </Field>
            <Field label="Jurisdiction">
              <input
                className={inputClass}
                value={metadata.jurisdiction}
                placeholder="SA"
                onChange={(event) => set({ jurisdiction: event.target.value })}
              />
            </Field>
            <Field label="Source URL" hint="Where this text was obtained. What a reviewer checks it against.">
              <input
                className={inputClass}
                value={metadata.sourceUrl}
                placeholder="https://zatca.gov.sa/..."
                onChange={(event) => set({ sourceUrl: event.target.value })}
              />
            </Field>
            <Field label="Language" hint="Left blank, it is detected from the text.">
              <select
                className={inputClass}
                value={metadata.language}
                onChange={(event) => set({ language: event.target.value })}
              >
                <option value="">Detect</option>
                <option value="ar">Arabic</option>
                <option value="en">English</option>
              </select>
            </Field>
            <Field label="Version">
              <input
                className={inputClass}
                value={metadata.version}
                onChange={(event) => set({ version: event.target.value })}
              />
            </Field>
            <Field label="Status" hint="Only ACTIVE versions are preferred when matching a period.">
              <select
                className={inputClass}
                value={metadata.status}
                onChange={(event) => set({ status: event.target.value })}
              >
                {STATUSES.map((option) => (
                  <option key={option.value} value={option.value}>
                    {option.label}
                  </option>
                ))}
              </select>
            </Field>
            <Field label="Supersedes version" hint="The version this one replaces, if any.">
              <input
                className={inputClass}
                value={metadata.supersedesVersion}
                onChange={(event) => set({ supersedesVersion: event.target.value })}
              />
            </Field>
            <Field label="Effective from" hint="Leave blank if unknown - it is reported, never guessed.">
              <input
                type="date"
                className={inputClass}
                value={metadata.effectiveFrom}
                onChange={(event) => set({ effectiveFrom: event.target.value })}
              />
            </Field>
            <Field label="Effective to" hint="Blank means still in force.">
              <input
                type="date"
                className={inputClass}
                value={metadata.effectiveTo}
                onChange={(event) => set({ effectiveTo: event.target.value })}
              />
            </Field>
            <Field label="Published">
              <input
                type="date"
                className={inputClass}
                value={metadata.publicationDate}
                onChange={(event) => set({ publicationDate: event.target.value })}
              />
            </Field>
          </div>

          <label className="flex items-start gap-2 rounded-lg border border-slate-200 bg-slate-50/60 px-3 py-2.5 text-xs text-slate-600">
            <input
              type="checkbox"
              className="mt-0.5"
              checked={metadata.authoritativeLanguage}
              onChange={(event) => set({ authoritativeLanguage: event.target.checked })}
            />
            <span>
              <span className="font-medium text-slate-800">This language governs.</span> Tick it for
              the text that prevails where two languages of the same instrument disagree - in Saudi
              Arabia, the Arabic. Both are stored and both are citable; this says which one settles a
              reading, and nothing infers it, because which language governs is a property of the
              instrument rather than of the file.
            </span>
          </label>

          <Field label="Notes" hint="Where the dates and the version label came from.">
            <textarea
              rows={2}
              className={inputClass}
              dir="auto"
              value={metadata.notes}
              onChange={(event) => set({ notes: event.target.value })}
            />
          </Field>

          <label className="flex items-center gap-2 text-xs text-slate-600">
            <input
              type="checkbox"
              checked={metadata.authoritativeLanguage}
              onChange={(event) => set({ authoritativeLanguage: event.target.checked })}
            />
            This language’s text is the authoritative one
          </label>

          <div className="flex flex-wrap gap-3">
            <button
              type="button"
              disabled={!file || busy !== null}
              onClick={runPreview}
              className="rounded-lg border border-slate-300 px-4 py-2 text-sm font-medium text-slate-700 disabled:opacity-50"
            >
              {busy === 'preview' ? 'Reading…' : 'Preview extraction'}
            </button>
            <button
              type="button"
              disabled={!ready || busy !== null}
              onClick={() => runIngest(false)}
              className="rounded-lg bg-brand-400 px-4 py-2 text-sm font-medium text-slate-950 disabled:opacity-50"
            >
              {busy === 'ingest' ? 'Ingesting…' : 'Ingest and embed'}
            </button>
            {failed ? (
              <button
                type="button"
                disabled={busy !== null}
                onClick={() => runIngest(true)}
                className="rounded-lg border border-rose-300 px-4 py-2 text-sm font-medium text-rose-700 disabled:opacity-50"
              >
                Ingest anyway
              </button>
            ) : null}
          </div>

          {error ? <Notice tone="warn">{error}</Notice> : null}
        </div>
      </Panel>

      {preview ? (
        <Panel
          title="What the extraction found"
          subtitle="Nothing has been stored yet."
          action={
            <span
              className={`rounded-full px-2 py-0.5 text-[11px] font-medium ring-1 ring-inset ${
                failed ? 'bg-rose-50 text-rose-700 ring-rose-200' : 'bg-brand-50 text-brand-700 ring-brand-200'
              }`}
            >
              {failed ? 'Would be refused' : 'Ready to ingest'}
            </span>
          }
        >
          <div className="space-y-3 px-5 py-4">
            <p className="text-sm text-slate-700">
              {preview.report.pages} pages · {preview.report.articlesDetected} articles ·{' '}
              {preview.report.chunksCreated} chunks · detected language {preview.language}
            </p>
            <ul className="space-y-1.5">
              {preview.report.checks.map((check) => (
                <li key={check.name} className="text-xs text-slate-600">
                  <span
                    className={`mr-2 rounded px-1.5 py-0.5 text-[10px] ${
                      check.verdict === 'FAILED'
                        ? 'bg-rose-50 text-rose-700'
                        : check.verdict === 'WARNING'
                          ? 'bg-amber-50 text-amber-800'
                          : check.verdict === 'NOT_RUN'
                            ? 'bg-slate-100 text-slate-500'
                            : 'bg-brand-50 text-brand-700'
                    }`}
                  >
                    {check.verdict === 'NOT_RUN' ? 'not run' : check.verdict.toLowerCase()}
                  </span>
                  <span className="font-medium text-slate-700">{check.name}.</span> {check.detail}
                </li>
              ))}
            </ul>
            <details>
              <summary className="cursor-pointer text-xs text-slate-500">
                Articles detected ({preview.articles.length})
              </summary>
              <ul className="mt-2 max-h-64 space-y-0.5 overflow-y-auto text-xs text-slate-600" dir="auto">
                {preview.articles.map((item) => (
                  <li key={item.number}>
                    <span className="font-medium">Article {item.number}</span> {item.title}
                  </li>
                ))}
              </ul>
            </details>
          </div>
        </Panel>
      ) : null}

      {result ? (
        <Panel title="Ingested" subtitle={result.summary}>
          <div className="px-5 py-4">
            <Notice>
              The document is in the index and embedded under the configured embedding model. Check the retrieval
              console before relying on it.
            </Notice>
          </div>
        </Panel>
      ) : null}
    </div>
  )
}
