import { useCallback, useEffect, useState } from 'react'
import { ApiError } from '../../lib/api'
import { regulationsApi } from '../../regulations/api'
import type { RagConfig, RegulationDocument } from '../../regulations/types'
import { Notice } from '../investigation/primitives'
import { StateNotice } from '../StateNotice'
import { CorpusChat } from './CorpusChat'
import { CorpusPanel } from './CorpusPanel'
import { IngestPanel } from './IngestPanel'
import { RetrievalConsole } from './RetrievalConsole'

// "Ask" leads, because it is the tab most people open. The three behind it are
// for whoever maintains the corpus; this one is for anybody who needs to know
// what the law says, which on any given day is more people.
const TABS = [
  { key: 'ask', label: 'Ask the regulations' },
  { key: 'corpus', label: 'Loaded regulations' },
  { key: 'ingest', label: 'Load a regulation' },
  { key: 'retrieval', label: 'Retrieval console' },
] as const

type TabKey = (typeof TABS)[number]['key']

/**
 * The regulatory knowledge layer: what it holds, and what it can be asked.
 *
 * Three of the four tabs are for whoever maintains the corpus, and they are one
 * job: load an instrument, check that its structure survived, and confirm that
 * a question reaches the right provision. Doing the first without the other two
 * is how a corpus ends up answering confidently and wrongly.
 *
 * The fourth is for everybody else, and it leads. An auditor asking what a
 * provision requires does not want the fusion arithmetic - they want an answer
 * that cites the passage it came from, and a follow-up that works. The console
 * stays because when the wrong provision comes back, reading a generated answer
 * will never say which stage put it there.
 */
export function RegulationsPage() {
  const [documents, setDocuments] = useState<RegulationDocument[] | null>(null)
  const [config, setConfig] = useState<RagConfig | null>(null)
  const [tab, setTab] = useState<TabKey>('ask')
  const [error, setError] = useState<string | null>(null)
  const [embedding, setEmbedding] = useState(false)
  const [attempt, setAttempt] = useState(0)

  // Fetching happens in the effect but state is set only from its async
  // callbacks; a superseded attempt is discarded so reloads cannot race.
  useEffect(() => {
    let cancelled = false
    Promise.all([regulationsApi.list(), regulationsApi.config()])
      .then(([listed, settings]) => {
        if (cancelled) return
        setDocuments(listed.documents)
        setConfig(settings)
        setError(null)
      })
      .catch((cause: unknown) => {
        if (cancelled) return
        setError(cause instanceof ApiError ? cause.message : 'Could not load the corpus.')
      })
    return () => {
      cancelled = true
    }
  }, [attempt])

  const reload = useCallback(() => setAttempt((current) => current + 1), [])

  if (error && documents === null) {
    return (
      <div className="mx-auto w-full max-w-md px-6 py-16">
        <StateNotice tone="error" title="Corpus unavailable" message={error} action={{ label: 'Retry', onClick: reload }} />
      </div>
    )
  }

  return (
    <div className="mx-auto w-full max-w-6xl px-6 py-8">
      <header className="mb-6">
        <h1 className="text-xl font-semibold text-slate-900">Regulatory corpus</h1>
        <p className="mt-1 text-sm text-slate-500">
          The instruments findings are cited from. Nothing outside this corpus can be cited - a provision the
          retrieval layer did not return cannot reach a finding.
        </p>
      </header>

      {config ? (
        <div className="mb-5 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <Stat label="Documents" value={String(config.corpus.documents)} />
          <Stat label="Articles" value={String(config.corpus.articles)} />
          <Stat label="Retrievable passages" value={String(config.corpus.retrievableChunks)} />
          <Stat
            label="Embedded under the current model"
            value={String(config.embeddedUnderCurrentModel)}
            hint={config.embeddingModel}
          />
        </div>
      ) : null}

      {config && !config.ready ? (
        <div className="mb-5 space-y-2">
          <Notice tone="warn">{config.blockedBy}</Notice>
          <button
            type="button"
            disabled={embedding}
            onClick={() => {
              setEmbedding(true)
              regulationsApi
                .embed()
                .then(reload)
                .catch((cause: unknown) =>
                  setError(cause instanceof ApiError ? cause.message : 'Embedding failed.'),
                )
                .finally(() => setEmbedding(false))
            }}
            className="rounded-lg bg-brand-400 px-4 py-2 text-sm font-medium text-slate-950 disabled:opacity-50"
          >
            {embedding ? 'Embedding…' : 'Embed the corpus under the configured model'}
          </button>
        </div>
      ) : null}

      <nav className="mb-4 flex gap-1 border-b border-slate-200" aria-label="Regulatory corpus">
        {TABS.map((entry) => (
          <button
            key={entry.key}
            type="button"
            onClick={() => setTab(entry.key)}
            aria-current={tab === entry.key ? 'page' : undefined}
            className={`-mb-px border-b-2 px-4 py-2 text-sm font-medium transition ${
              tab === entry.key
                ? 'border-brand-400 text-slate-900'
                : 'border-transparent text-slate-500 hover:text-slate-700'
            }`}
          >
            {entry.label}
          </button>
        ))}
      </nav>

      {error ? (
        <div className="mb-4">
          <Notice tone="warn">{error}</Notice>
        </div>
      ) : null}

      {tab === 'ask' ? <CorpusChat documentsLoaded={config?.corpus.documents ?? 0} /> : null}
      {tab === 'corpus' ? <CorpusPanel documents={documents ?? []} onChanged={reload} /> : null}
      {tab === 'ingest' ? <IngestPanel onIngested={reload} /> : null}
      {tab === 'retrieval' ? <RetrievalConsole /> : null}
    </div>
  )
}

function Stat({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <div className="rounded-xl border border-slate-200 bg-white px-4 py-3">
      <p className="text-[11px] tracking-wide text-slate-500 uppercase">{label}</p>
      <p className="mt-0.5 font-mono text-lg text-slate-900 tabular-nums">{value}</p>
      {hint ? <p className="truncate text-[11px] text-slate-400">{hint}</p> : null}
    </div>
  )
}
