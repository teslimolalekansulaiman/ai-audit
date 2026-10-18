import { useState } from 'react'
import { ApiError } from '../../lib/api'
import { regulationsApi, type SearchQuery } from '../../regulations/api'
import type { GroundedAnswer, SearchResult } from '../../regulations/types'
import { EmptyState, Notice, Panel } from '../investigation/primitives'

const CONFIDENCE_TONE: Record<string, string> = {
  HIGH: 'bg-brand-50 text-brand-700 ring-brand-200',
  MEDIUM: 'bg-sky-50 text-sky-700 ring-sky-200',
  LOW: 'bg-amber-50 text-amber-800 ring-amber-200',
  NONE: 'bg-slate-100 text-slate-500 ring-slate-200',
}

const ARM_LABEL: Record<string, string> = {
  exact: 'Article named',
  lexical: 'Wording',
  title: 'Article title',
  dense: 'Meaning',
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <label className="block">
      <span className="mb-1 block text-[11px] font-medium tracking-wide text-slate-500 uppercase">{label}</span>
      {children}
    </label>
  )
}

const inputClass =
  'w-full rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-800 focus:border-brand-500 focus:ring-1 focus:ring-brand-500 focus:outline-none'

/**
 * Retrieval, with its working shown.
 *
 * The point of this screen is that it does not call the reasoning model unless
 * asked to. When the wrong provision comes back, the question is which stage
 * put it there - and reading a generated answer will never say.
 */
export function RetrievalConsole() {
  const [form, setForm] = useState<SearchQuery>({ query: '', topK: 6 })
  const [result, setResult] = useState<SearchResult | null>(null)
  const [answer, setAnswer] = useState<GroundedAnswer | null>(null)
  const [busy, setBusy] = useState<'search' | 'query' | null>(null)
  const [error, setError] = useState<string | null>(null)

  async function run(mode: 'search' | 'query') {
    if (!form.query.trim()) return
    setBusy(mode)
    setError(null)
    setAnswer(null)
    try {
      if (mode === 'search') {
        setResult(await regulationsApi.search(form))
      } else {
        const reply = await regulationsApi.query(form)
        setAnswer(reply)
        if (reply.retrieval) setResult(reply.retrieval)
      }
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : 'The request failed.')
    } finally {
      setBusy(null)
    }
  }

  return (
    <div className="space-y-4">
      <Panel
        title="Retrieval"
        subtitle="Run the pipeline and see every stage. Searching calls no reasoning model."
      >
        <div className="space-y-4 px-5 py-4">
          <Field label="Question">
            <textarea
              rows={2}
              dir="auto"
              className={inputClass}
              value={form.query}
              placeholder="What documentation supports an input VAT deduction?"
              onChange={(event) => setForm({ ...form, query: event.target.value })}
            />
          </Field>

          <div className="grid gap-3 sm:grid-cols-4">
            <Field label="Period from">
              <input
                type="date"
                className={inputClass}
                value={form.taxPeriodStart ?? ''}
                onChange={(event) => setForm({ ...form, taxPeriodStart: event.target.value })}
              />
            </Field>
            <Field label="Period to">
              <input
                type="date"
                className={inputClass}
                value={form.taxPeriodEnd ?? ''}
                onChange={(event) => setForm({ ...form, taxPeriodEnd: event.target.value })}
              />
            </Field>
            <Field label="Language">
              <select
                className={inputClass}
                value={form.preferredLanguage ?? ''}
                onChange={(event) => setForm({ ...form, preferredLanguage: event.target.value })}
              >
                <option value="">Any loaded</option>
                <option value="ar">Arabic</option>
                <option value="en">English</option>
              </select>
            </Field>
            <Field label="Results">
              <input
                type="number"
                min={1}
                max={20}
                className={inputClass}
                value={form.topK ?? 6}
                onChange={(event) => setForm({ ...form, topK: Number(event.target.value) })}
              />
            </Field>
          </div>

          <div className="flex flex-wrap items-center gap-3">
            <button
              type="button"
              disabled={busy !== null || !form.query.trim()}
              onClick={() => run('search')}
              className="rounded-lg bg-brand-400 px-4 py-2 text-sm font-medium text-slate-950 disabled:opacity-50"
            >
              {busy === 'search' ? 'Retrieving…' : 'Retrieve only'}
            </button>
            <button
              type="button"
              disabled={busy !== null || !form.query.trim()}
              onClick={() => run('query')}
              className="rounded-lg border border-slate-300 px-4 py-2 text-sm font-medium text-slate-700 disabled:opacity-50"
            >
              {busy === 'query' ? 'Answering…' : 'Retrieve and answer'}
            </button>
            <label className="flex items-center gap-2 text-xs text-slate-600">
              <input
                type="checkbox"
                checked={form.includeAnnex ?? false}
                onChange={(event) => setForm({ ...form, includeAnnex: event.target.checked })}
              />
              Include annex text (superseded wording)
            </label>
          </div>

          {error ? <Notice tone="warn">{error}</Notice> : null}
        </div>
      </Panel>

      {answer ? <AnswerPanel answer={answer} /> : null}
      {result ? <ResultPanels result={result} /> : null}
      {!result && !answer ? (
        <EmptyState
          title="Nothing retrieved yet"
          message="Enter a question above. Retrieval runs on its own so the stages can be inspected without a model in the way."
        />
      ) : null}
    </div>
  )
}

function AnswerPanel({ answer }: { answer: GroundedAnswer }) {
  return (
    <Panel
      title="Grounded answer"
      subtitle={`${answer.model || 'no model'} · prompt ${answer.promptVersion}`}
      action={
        <span
          className={`inline-flex items-center rounded-full px-2 py-0.5 text-[11px] font-medium ring-1 ring-inset ${
            CONFIDENCE_TONE[answer.retrievalConfidence] ?? CONFIDENCE_TONE.NONE
          }`}
        >
          Retrieval {answer.retrievalConfidence.toLowerCase()}
        </span>
      }
    >
      <div className="space-y-3 px-5 py-4">
        <p className="text-sm leading-relaxed whitespace-pre-wrap text-slate-800" dir="auto">
          {answer.answer}
        </p>
        {answer.citations.length > 0 ? (
          <div>
            <h4 className="text-[11px] font-semibold tracking-wide text-slate-500 uppercase">Cited</h4>
            <ul className="mt-1 flex flex-wrap gap-1.5">
              {answer.citations.map((citation) => (
                <li key={citation} className="rounded bg-slate-100 px-2 py-0.5 font-mono text-[11px] text-slate-700">
                  {citation}
                </li>
              ))}
            </ul>
          </div>
        ) : null}
        {answer.rejectedCitations.length > 0 ? (
          <Notice tone="warn">
            The model produced {answer.rejectedCitations.length} citation identifier(s) that were not among the
            passages it was given. They were removed:{' '}
            <span className="font-mono">{answer.rejectedCitations.join(', ')}</span>
          </Notice>
        ) : null}
        {answer.statedVersusInferred.length > 0 ? (
          <div>
            <h4 className="text-[11px] font-semibold tracking-wide text-slate-500 uppercase">
              Stated in the text, versus read into it
            </h4>
            <ul className="mt-1 space-y-1 text-xs text-slate-600">
              {answer.statedVersusInferred.map((item, index) => (
                <li key={index}>
                  <span
                    className={`mr-2 rounded px-1.5 py-0.5 text-[10px] ${
                      item.basis === 'stated' ? 'bg-brand-50 text-brand-700' : 'bg-amber-50 text-amber-800'
                    }`}
                  >
                    {item.basis}
                  </span>
                  {item.point}
                </li>
              ))}
            </ul>
          </div>
        ) : null}
        {answer.notes.map((note, index) => (
          <Notice key={index}>{note}</Notice>
        ))}
      </div>
    </Panel>
  )
}

function ResultPanels({ result }: { result: SearchResult }) {
  return (
    <>
      <Panel
        title="How the question was read"
        subtitle="Deterministic. No model is involved in this stage."
      >
        <dl className="divide-y divide-slate-100">
          <Row label="Language detected">{result.understanding.language}</Row>
          <Row label="Normalised terms">
            <span className="font-mono text-xs" dir="auto">
              {result.understanding.normalisedTerms || '-'}
            </span>
          </Row>
          <Row label="Articles named">
            {result.understanding.articleNumbers.length > 0
              ? result.understanding.articleNumbers.join(', ')
              : 'none - this is a conceptual question'}
          </Row>
          <Row label="Retrieval confidence">
            <span className="font-medium">{result.retrievalConfidence}</span>
            <span className="ml-2 text-xs text-slate-500">{result.retrievalConfidenceBasis}</span>
          </Row>
        </dl>
      </Panel>

      <Panel
        title="Which text of the law was searched"
        subtitle={
          result.versionResolution.periodStart || result.versionResolution.periodEnd
            ? `Audit period ${result.versionResolution.periodStart ?? '-'} to ${result.versionResolution.periodEnd ?? '-'}`
            : 'No period was given, so the versions currently in force were used.'
        }
        action={
          result.versionResolution.confident ? null : (
            <span className="rounded-full bg-amber-50 px-2 py-0.5 text-[11px] font-medium text-amber-800 ring-1 ring-amber-200 ring-inset">
              Not settled
            </span>
          )
        }
      >
        <div className="px-5 py-4">
          {result.versionResolution.versions.length === 0 ? (
            <p className="text-sm text-slate-500">No version was in scope.</p>
          ) : (
            <ul className="space-y-2">
              {result.versionResolution.versions.map((choice) => (
                <li key={choice.version + choice.documentCode} className="rounded-lg border border-slate-200 px-3 py-2">
                  <p className="text-xs font-medium text-slate-800">
                    {choice.documentCode} · version {choice.version} · {choice.language.toUpperCase()} ·{' '}
                    {choice.status.toLowerCase()}
                  </p>
                  <p className="mt-0.5 text-[11px] text-slate-500">
                    In force {choice.effectiveFrom ?? 'date unrecorded'} to {choice.effectiveTo ?? 'the present'}
                  </p>
                  <p className="mt-1 text-xs text-slate-600">{choice.basis}</p>
                </li>
              ))}
            </ul>
          )}
          {result.versionResolution.uncertainties.map((note, index) => (
            <div key={index} className="mt-2">
              <Notice tone="warn">{note}</Notice>
            </div>
          ))}
        </div>
      </Panel>

      <Panel
        title={`Retrieved provisions (${result.retrievedProvisions.length})`}
        subtitle="Retrieval establishes relevance. It says nothing about whether the taxpayer met the condition."
      >
        {result.retrievedProvisions.length === 0 ? (
          <p className="px-5 py-4 text-sm text-slate-500">
            Nothing cleared the threshold. That is an answer: no sufficiently relevant provision was identified.
          </p>
        ) : (
          <ol className="divide-y divide-slate-100">
            {result.retrievedProvisions.map((item, index) => (
              <li key={item.citationId} className="px-5 py-4">
                <div className="flex flex-wrap items-baseline justify-between gap-2">
                  <p className="text-sm font-medium text-slate-900" dir="auto">
                    {index + 1}. {item.reference}
                    {item.articleTitle ? <span className="ml-2 text-slate-500">{item.articleTitle}</span> : null}
                  </p>
                  <span className="font-mono text-xs text-slate-500">{item.retrievalScore.toFixed(4)}</span>
                </div>
                <p className="mt-1 flex flex-wrap items-center gap-1.5 text-[11px] text-slate-500">
                  <span className="rounded bg-slate-100 px-1.5 py-0.5 font-mono">{item.citationId}</span>
                  <span>
                    pages {item.pages[0]}–{item.pages[1]}
                  </span>
                  <span>· {item.documentType.toLowerCase()}</span>
                  <span>
                    · in force {item.effectiveFrom ?? 'unrecorded'} to {item.effectiveTo ?? 'the present'}
                  </span>
                  {item.matchedBy.map((arm) => (
                    <span key={arm} className="rounded bg-sky-50 px-1.5 py-0.5 text-sky-700">
                      {ARM_LABEL[arm] ?? arm}
                    </span>
                  ))}
                  {item.inAnnex ? (
                    <span className="rounded bg-amber-50 px-1.5 py-0.5 text-amber-800">annex - not current text</span>
                  ) : null}
                </p>
                <p className="mt-2 text-xs leading-relaxed whitespace-pre-wrap text-slate-700" dir="auto">
                  {item.text.slice(0, 700)}
                  {item.text.length > 700 ? '…' : ''}
                </p>
              </li>
            ))}
          </ol>
        )}
      </Panel>

      <Panel
        title="What each arm found, before they were combined"
        subtitle="Independent orderings. Fusion works on rank, because the scores have no common unit."
      >
        <div className="grid gap-4 px-5 py-4 lg:grid-cols-2">
          {Object.entries(result.candidatesByArm).map(([arm, candidates]) => (
            <div key={arm}>
              <h4 className="text-[11px] font-semibold tracking-wide text-slate-500 uppercase">
                {ARM_LABEL[arm] ?? arm} · {candidates.length}
              </h4>
              {candidates.length === 0 ? (
                <p className="mt-1 text-xs text-slate-400">Returned nothing.</p>
              ) : (
                <ol className="mt-1 space-y-1">
                  {candidates.slice(0, 8).map((candidate) => (
                    <li key={candidate.citationId} className="flex items-baseline gap-2 text-xs">
                      <span className="w-5 shrink-0 text-right text-slate-400">{candidate.rank}</span>
                      <span className="min-w-0 flex-1 truncate text-slate-700" dir="auto">
                        {candidate.article || '-'} {candidate.paragraph ? `(${candidate.paragraph})` : ''}
                      </span>
                      <span className="shrink-0 font-mono text-slate-500">{candidate.score.toFixed(3)}</span>
                    </li>
                  ))}
                </ol>
              )}
              {candidates[0]?.reason ? (
                <p className="mt-1 text-[11px] text-slate-400">{candidates[0].reason}</p>
              ) : null}
            </div>
          ))}
        </div>
      </Panel>

      <Panel
        title="What was sent to the model"
        subtitle={`${result.contextPackage.blocks.length} block(s), ${result.contextPackage.characters} characters`}
      >
        <div className="space-y-3 px-5 py-4">
          {result.contextPackage.blocks.map((block) => (
            <p key={block.citationId} className="text-xs text-slate-600">
              <span className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[11px]">{block.citationId}</span>{' '}
              <span dir="auto">{block.reference}</span>
              <span className="ml-2 text-slate-400">
                {block.characters} chars{block.expanded ? ' · expanded to the whole article' : ''}
              </span>
            </p>
          ))}
          {result.contextPreview ? (
            <details>
              <summary className="cursor-pointer text-xs text-slate-500">Show the exact text</summary>
              <pre
                className="mt-2 max-h-96 overflow-auto rounded-lg bg-slate-50 p-3 text-[11px] leading-relaxed whitespace-pre-wrap text-slate-700"
                dir="auto"
              >
                {result.contextPreview}
              </pre>
            </details>
          ) : null}
          {result.contextPackage.notes.map((note, index) => (
            <Notice key={index}>{note}</Notice>
          ))}
        </div>
      </Panel>

      {result.notes.length > 0 ? (
        <Panel title="Notes from the pipeline" subtitle="What ran, what did not, and why.">
          <div className="space-y-2 px-5 py-4">
            {result.notes.map((note, index) => (
              <Notice key={index} tone="warn">
                {note}
              </Notice>
            ))}
          </div>
        </Panel>
      ) : null}
    </>
  )
}

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="grid grid-cols-[minmax(0,180px)_1fr] gap-4 px-5 py-2.5">
      <dt className="text-xs text-slate-500">{label}</dt>
      <dd className="min-w-0 text-sm text-slate-800">{children}</dd>
    </div>
  )
}
