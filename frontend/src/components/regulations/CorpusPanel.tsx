import { useState } from 'react'
import type { ArticleDetail, ArticleSummary, IngestionReport, RegulationDocument } from '../../regulations/types'
import { regulationsApi } from '../../regulations/api'
import { EmptyState, Notice, Panel } from '../investigation/primitives'

const VERDICT_TONE: Record<string, string> = {
  PASSED: 'bg-brand-50 text-brand-700 ring-brand-200',
  WARNING: 'bg-amber-50 text-amber-800 ring-amber-200',
  FAILED: 'bg-rose-50 text-rose-700 ring-rose-200',
  NOT_RUN: 'bg-slate-100 text-slate-500 ring-slate-200',
}

/**
 * What is loaded, and what the extraction made of it.
 *
 * The ingestion report is shown beside the document rather than filed away:
 * "it loaded" and "it loaded correctly" are different claims, and only the
 * second one makes the corpus safe to cite from.
 */
export function CorpusPanel({
  documents,
  onChanged,
}: {
  documents: RegulationDocument[]
  onChanged: () => void
}) {
  if (documents.length === 0) {
    return (
      <EmptyState
        title="No regulation is loaded"
        message="Until an instrument is ingested, every finding is reported with no regulatory basis. That is the correct behaviour — the assistant will not cite regulation from memory."
      />
    )
  }
  return (
    <div className="space-y-4">
      {documents.map((document) => (
        <DocumentCard key={document.id} document={document} onChanged={onChanged} />
      ))}
    </div>
  )
}

function DocumentCard({ document, onChanged }: { document: RegulationDocument; onChanged: () => void }) {
  return (
    <Panel
      title={document.title}
      subtitle={
        <>
          <span className="font-mono">{document.code}</span> · {document.documentType.toLowerCase()} ·{' '}
          {document.authority || 'authority not recorded'} · precedence rank {document.authorityRank}
        </>
      }
    >
      <div className="divide-y divide-slate-100">
        {document.versions.map((version) => (
          <VersionRow key={version.id} version={version} onChanged={onChanged} />
        ))}
      </div>
    </Panel>
  )
}

function VersionRow({
  version,
  onChanged,
}: {
  version: RegulationDocument['versions'][number]
  onChanged: () => void
}) {
  const [open, setOpen] = useState(false)
  const [articles, setArticles] = useState<ArticleSummary[] | null>(null)
  const [article, setArticle] = useState<ArticleDetail | null>(null)

  function toggle() {
    setOpen(!open)
    if (!open && articles === null) {
      void regulationsApi.articles(version.id).then((loaded) => setArticles(loaded.articles))
    }
  }

  return (
    <div className="px-5 py-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="text-sm font-medium text-slate-900">
            Version {version.version} · {version.language.toUpperCase()}
            {version.authoritativeLanguage ? (
              <span className="ml-2 rounded bg-brand-50 px-1.5 py-0.5 text-[10px] text-brand-700">
                authoritative text
              </span>
            ) : null}
          </p>
          <p className="mt-0.5 text-xs text-slate-500">
            {version.status.toLowerCase()} · in force {version.effectiveFrom ?? 'date unrecorded'} to{' '}
            {version.effectiveTo ?? 'the present'} · {version.pages} pages · {version.sourceFilename}
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={toggle}
            className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-medium text-slate-700"
          >
            {open ? 'Hide articles' : 'Inspect articles'}
          </button>
          <button
            type="button"
            onClick={() => {
              void regulationsApi.remove(version.id).then(onChanged)
            }}
            className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-medium text-slate-500"
          >
            Remove
          </button>
        </div>
      </div>

      {version.effectiveFrom === null ? (
        <div className="mt-3">
          <Notice tone="warn">
            No effective date is recorded for this version, so a question about a past audit period cannot be
            answered with certainty about which text applied. Retrieval will report that uncertainty rather than
            assume this is the applicable one.
          </Notice>
        </div>
      ) : null}

      {version.report ? <ReportBlock report={version.report} /> : null}

      {open && articles ? (
        <div className="mt-4 grid gap-4 lg:grid-cols-[minmax(0,320px)_1fr]">
          <div className="max-h-96 overflow-y-auto rounded-lg border border-slate-200">
            <ul className="divide-y divide-slate-100">
              {articles.map((item) => (
                <li key={`${item.number}-${item.label}-${item.pages[0]}`}>
                  <button
                    type="button"
                    onClick={() => {
                      if (item.number === null) return setArticle(null)
                      void regulationsApi.article(version.id, item.number).then(setArticle)
                    }}
                    className="block w-full px-3 py-2 text-left text-xs hover:bg-slate-50"
                    dir="auto"
                  >
                    <span className="font-medium text-slate-800">Article {item.number ?? item.label}</span>
                    {item.title ? <span className="ml-2 text-slate-500">{item.title}</span> : null}
                    <span className="ml-2 text-slate-400">p. {item.pages[0]}</span>
                    {item.inAnnex ? <span className="ml-2 text-amber-700">annex</span> : null}
                  </button>
                </li>
              ))}
            </ul>
          </div>
          <div className="max-h-96 overflow-y-auto rounded-lg border border-slate-200 px-4 py-3">
            {article === null ? (
              <p className="text-xs text-slate-400">Select an article to read it as it was extracted.</p>
            ) : (
              <div className="space-y-2" dir="auto">
                {article.provisions.map((provision, index) => (
                  <p
                    key={index}
                    className="text-xs leading-relaxed text-slate-700"
                    style={{ paddingInlineStart: `${Math.max(0, provision.depth - 4) * 12}px` }}
                  >
                    {provision.numberLabel ? (
                      <span className="mr-1 font-medium text-slate-900">{provision.numberLabel}.</span>
                    ) : null}
                    {provision.title ? <span className="font-medium">{provision.title} </span> : null}
                    {provision.text}
                  </p>
                ))}
                <p className="border-t border-slate-100 pt-2 text-[11px] text-slate-400">
                  Indexed as {article.chunks.filter((chunk) => chunk.indexed).length} retrieval unit(s):{' '}
                  {article.chunks
                    .filter((chunk) => chunk.indexed)
                    .map((chunk) => chunk.citationId)
                    .join(', ')}
                </p>
              </div>
            )}
          </div>
        </div>
      ) : null}
    </div>
  )
}

function ReportBlock({ report }: { report: IngestionReport }) {
  const [open, setOpen] = useState(report.verdict === 'FAILED')
  const failures = report.checks.filter((check) => check.verdict === 'FAILED').length
  const warnings = report.checks.filter((check) => check.verdict === 'WARNING').length

  return (
    <div className="mt-3 rounded-lg border border-slate-200 bg-slate-50/60">
      <button
        type="button"
        onClick={() => setOpen(!open)}
        className="flex w-full items-center justify-between px-3 py-2 text-left"
      >
        <span className="text-xs text-slate-600">
          {report.articlesDetected} articles · {report.chunksCreated} chunks ({report.retrievableChunks} retrievable)
          {failures > 0 ? ` · ${failures} check(s) failed` : ''}
          {warnings > 0 ? ` · ${warnings} warning(s)` : ''}
        </span>
        <span className="text-xs text-slate-400">{open ? 'Hide report' : 'Ingestion report'}</span>
      </button>
      {open ? (
        <ul className="space-y-1.5 border-t border-slate-200 px-3 py-2">
          {report.checks.map((check) => (
            <li key={check.name} className="flex gap-2 text-xs">
              <span
                className={`h-fit shrink-0 rounded px-1.5 py-0.5 text-[10px] font-medium ring-1 ring-inset ${
                  VERDICT_TONE[check.verdict]
                }`}
              >
                {check.verdict === 'NOT_RUN' ? 'not run' : check.verdict.toLowerCase()}
              </span>
              <span className="min-w-0">
                <span className="font-medium text-slate-700">{check.name}.</span>{' '}
                <span className="text-slate-600">{check.detail}</span>
              </span>
            </li>
          ))}
          {report.extractionWarnings.map((warning, index) => (
            <li key={`w-${index}`} className="text-xs text-slate-500">
              · {warning}
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  )
}
