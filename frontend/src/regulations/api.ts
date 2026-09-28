/**
 * Client for the regulatory corpus.
 *
 * Kept apart from the case API because the two are used by different people
 * for different reasons: one is an auditor working a case, the other is
 * whoever loads the law and checks that it was loaded correctly.
 */

import { ApiError } from '../lib/api'
import type {
  ArticleDetail,
  ArticleSummary,
  CorpusChat,
  CorpusSummary,
  CorpusTurn,
  GroundedAnswer,
  IngestMetadata,
  IngestionReport,
  RagConfig,
  RegulationDocument,
  SearchResult,
} from './types'

const BASE_URL = import.meta.env.VITE_API_BASE_URL ?? '/api'

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const isFormData = init?.body instanceof FormData
  let response: Response
  try {
    response = await fetch(`${BASE_URL}${path}`, {
      headers: isFormData ? undefined : { 'Content-Type': 'application/json' },
      ...init,
    })
  } catch {
    throw new ApiError('Cannot reach the API. Is the backend running?', 0)
  }
  if (response.status === 204) return undefined as T
  const body = await response.json().catch(() => null)
  if (!response.ok) {
    const detail =
      typeof body?.detail === 'string' ? body.detail : `Request failed (${response.status}).`
    throw new ApiError(detail, response.status)
  }
  return body as T
}

/* ------------------------------------------------------------- conversions */

interface WireCheck {
  name: string
  verdict: IngestionReport['checks'][number]['verdict']
  detail: string
}

interface WireReport {
  document: string
  pages: number
  articles_detected: number
  chunks_created: number
  retrievable_chunks: number
  articles_missing: number[]
  duplicate_article_numbers: number[]
  extraction_warnings: string[]
  checks: WireCheck[]
  verdict: 'OK' | 'FAILED'
}

function toReport(wire: WireReport | null): IngestionReport | null {
  if (!wire || !wire.checks) return null
  return {
    document: wire.document,
    pages: wire.pages,
    articlesDetected: wire.articles_detected,
    chunksCreated: wire.chunks_created,
    retrievableChunks: wire.retrievable_chunks,
    articlesMissing: wire.articles_missing ?? [],
    duplicateArticleNumbers: wire.duplicate_article_numbers ?? [],
    extractionWarnings: wire.extraction_warnings ?? [],
    checks: wire.checks,
    verdict: wire.verdict,
  }
}

function toCorpus(wire: Record<string, unknown>): CorpusSummary {
  return {
    documents: Number(wire.documents ?? 0),
    versions: Number(wire.versions ?? 0),
    articles: Number(wire.articles ?? 0),
    chunks: Number(wire.chunks ?? 0),
    retrievableChunks: Number(wire.retrievable_chunks ?? 0),
    languages: (wire.languages as string[]) ?? [],
    embeddings: (wire.embeddings as Record<string, number>) ?? {},
  }
}

/* eslint-disable @typescript-eslint/no-explicit-any */
function toSearch(wire: any): SearchResult {
  const arms: Record<string, SearchResult['candidatesByArm'][string]> = {}
  for (const [name, list] of Object.entries(wire.candidates_by_arm ?? {})) {
    arms[name] = (list as any[]).map((item) => ({
      citationId: item.citation_id,
      article: item.article,
      articleNumber: item.article_number,
      paragraph: item.paragraph,
      rank: item.rank,
      score: item.score,
      reason: item.reason,
      pages: item.pages,
      excerpt: item.excerpt,
    }))
  }
  return {
    query: wire.query,
    understanding: {
      language: wire.understanding.language,
      normalisedTerms: wire.understanding.normalised_terms,
      articleNumbers: wire.understanding.article_numbers ?? [],
      paragraphNumbers: wire.understanding.paragraph_numbers ?? [],
      documentHints: wire.understanding.document_hints ?? [],
      notes: wire.understanding.notes ?? [],
    },
    versionResolution: {
      periodStart: wire.version_resolution.period_start,
      periodEnd: wire.version_resolution.period_end,
      confident: wire.version_resolution.confident,
      uncertainties: wire.version_resolution.uncertainties ?? [],
      versions: (wire.version_resolution.versions ?? []).map((item: any) => ({
        documentCode: item.document_code,
        documentTitle: item.document_title,
        version: item.version,
        language: item.language,
        status: item.status,
        effectiveFrom: item.effective_from,
        effectiveTo: item.effective_to,
        basis: item.basis,
        uncertain: item.uncertain,
      })),
    },
    filters: wire.filters ?? {},
    retrievedProvisions: (wire.retrieved_provisions ?? []).map((item: any) => ({
      citationId: item.citation_id,
      canonicalProvisionId: item.canonical_provision_id,
      document: item.document,
      documentCode: item.document_code,
      documentType: item.document_type,
      authority: item.authority,
      authorityRank: item.authority_rank,
      version: item.version,
      language: item.language,
      effectiveFrom: item.effective_from,
      effectiveTo: item.effective_to,
      status: item.status,
      chapter: item.chapter,
      article: item.article,
      articleNumber: item.article_number,
      articleTitle: item.article_title,
      paragraph: item.paragraph,
      pages: item.pages,
      text: item.text,
      reference: item.reference,
      retrievalScore: item.retrieval_score,
      rerankingScore: item.reranking_score,
      matchedBy: item.matched_by ?? [],
      perArm: item.per_arm ?? {},
      inAnnex: item.in_annex,
    })),
    candidatesByArm: arms,
    fusion: (wire.fusion ?? []).map((item: any) => ({
      citationId: item.citation_id,
      score: item.score,
      contributions: item.contributions,
    })),
    notes: wire.notes ?? [],
    diagnostics: wire.diagnostics ?? {},
    contextPackage: {
      citationIds: wire.context_package?.citation_ids ?? [],
      characters: wire.context_package?.characters ?? 0,
      notes: wire.context_package?.notes ?? [],
      blocks: (wire.context_package?.blocks ?? []).map((item: any) => ({
        citationId: item.citation_id,
        reference: item.reference,
        expanded: item.expanded,
        characters: item.characters,
      })),
    },
    contextPreview: wire.context_preview ?? '',
    retrievalConfidence: wire.retrieval_confidence ?? 'NONE',
    retrievalConfidenceBasis: wire.retrieval_confidence_basis ?? '',
  }
}

export interface SearchQuery {
  query: string
  taxPeriodStart?: string
  taxPeriodEnd?: string
  preferredLanguage?: string
  documentCodes?: string[]
  topK?: number
  includeAnnex?: boolean
  rerank?: boolean
}

function toWireQuery(input: SearchQuery) {
  return {
    query: input.query,
    tax_period_start: input.taxPeriodStart || null,
    tax_period_end: input.taxPeriodEnd || null,
    preferred_language: input.preferredLanguage ?? '',
    document_codes: input.documentCodes ?? [],
    top_k: input.topK ?? null,
    include_annex: input.includeAnnex ?? null,
    rerank: input.rerank ?? null,
  }
}

/* ---------------------------------------------------------------- endpoints */

export const regulationsApi = {
  async list(): Promise<{ corpus: CorpusSummary; documents: RegulationDocument[] }> {
    const wire = await request<any>('/regulations')
    return {
      corpus: toCorpus(wire.corpus),
      documents: (wire.documents ?? []).map((doc: any) => ({
        id: doc.id,
        code: doc.code,
        title: doc.title,
        shortTitle: doc.short_title,
        documentType: doc.document_type,
        authority: doc.authority,
        jurisdiction: doc.jurisdiction,
        authorityRank: doc.authority_rank,
        sourceUrl: doc.source_url,
        versions: (doc.versions ?? []).map((version: any) => ({
          id: version.id,
          version: version.version,
          language: version.language,
          authoritativeLanguage: version.authoritative_language,
          status: version.status,
          publicationDate: version.publication_date,
          effectiveFrom: version.effective_from,
          effectiveTo: version.effective_to,
          supersededById: version.superseded_by_id,
          sourceFilename: version.source_filename,
          pages: version.pages,
          ingestedAt: version.ingested_at,
          report: toReport(version.report),
        })),
      })),
    }
  },

  async preview(file: File, metadata: Pick<IngestMetadata, 'code' | 'title' | 'language' | 'version'>) {
    const form = new FormData()
    form.append('file', file)
    form.append('code', metadata.code || 'PREVIEW')
    form.append('title', metadata.title || 'Untitled')
    form.append('language', metadata.language)
    form.append('version', metadata.version || '1')
    const wire = await request<any>('/regulations/preview', { method: 'POST', body: form })
    return {
      report: toReport(wire.report)!,
      language: wire.language as string,
      checksum: wire.checksum as string,
      articles: (wire.articles ?? []) as { number: number; label: string; title: string; pages: [number, number]; characters: number }[],
    }
  },

  async ingest(file: File, metadata: IngestMetadata, acceptFailedValidation = false) {
    const form = new FormData()
    form.append('file', file)
    form.append('code', metadata.code)
    form.append('title', metadata.title)
    form.append('document_type', metadata.documentType)
    form.append('short_title', metadata.shortTitle)
    form.append('authority', metadata.authority)
    form.append('jurisdiction', metadata.jurisdiction)
    form.append('source_url', metadata.sourceUrl)
    form.append('language', metadata.language)
    form.append('version', metadata.version)
    form.append('status', metadata.status)
    form.append('authoritative_language', String(metadata.authoritativeLanguage))
    if (metadata.publicationDate) form.append('publication_date', metadata.publicationDate)
    if (metadata.effectiveFrom) form.append('effective_from', metadata.effectiveFrom)
    if (metadata.effectiveTo) form.append('effective_to', metadata.effectiveTo)
    if (metadata.supersedesVersion) form.append('supersedes_version', metadata.supersedesVersion)
    form.append('notes', metadata.notes)
    form.append('accept_failed_validation', String(acceptFailedValidation))
    const wire = await request<any>('/regulations/ingest', { method: 'POST', body: form })
    return { versionId: wire.version_id as string, report: toReport(wire.report)!, summary: wire.summary as string }
  },

  async articles(versionId: string): Promise<{ articles: ArticleSummary[] }> {
    const wire = await request<any>(`/regulations/${versionId}/articles`)
    return {
      articles: (wire.articles ?? []).map((item: any) => ({
        number: item.number,
        label: item.label,
        title: item.title,
        canonicalProvisionId: item.canonical_provision_id,
        pages: item.pages,
        inAnnex: item.in_annex,
      })),
    }
  },

  async article(versionId: string, number: number): Promise<ArticleDetail> {
    const wire = await request<any>(`/regulations/${versionId}/articles/${number}`)
    return {
      articleNumber: wire.article_number,
      provisions: (wire.provisions ?? []).map((item: any) => ({
        level: item.level,
        numberLabel: item.number_label,
        title: item.title,
        depth: item.depth,
        text: item.text,
        pages: item.pages,
        inAnnex: item.in_annex,
      })),
      chunks: (wire.chunks ?? []).map((item: any) => ({
        citationId: item.citation_id,
        chunkType: item.chunk_type,
        paragraph: item.paragraph,
        indexed: item.indexed,
        pages: item.pages,
        characters: item.characters,
        text: item.text,
      })),
    }
  },

  remove(versionId: string): Promise<void> {
    return request<void>(`/regulations/${versionId}`, { method: 'DELETE' })
  },

  async search(input: SearchQuery): Promise<SearchResult> {
    const wire = await request<any>('/rag/search', {
      method: 'POST',
      body: JSON.stringify(toWireQuery(input)),
    })
    return toSearch(wire)
  },

  async query(input: SearchQuery): Promise<GroundedAnswer & { retrieval: SearchResult | null }> {
    const wire = await request<any>('/rag/query', {
      method: 'POST',
      body: JSON.stringify(toWireQuery(input)),
    })
    return {
      question: wire.question,
      answer: wire.answer,
      answered: wire.answered,
      citations: wire.citations ?? [],
      rejectedCitations: wire.rejected_citations ?? [],
      statedVersusInferred: wire.stated_versus_inferred ?? [],
      retrievalConfidence: wire.retrieval_confidence,
      retrievalBasis: wire.retrieval_basis,
      notes: wire.notes ?? [],
      model: wire.model ?? '',
      promptVersion: wire.prompt_version ?? '',
      retrieval: wire.retrieval
        ? toSearch({
            ...wire.retrieval,
            context_package: wire.context,
            context_preview: wire.context_preview,
            retrieval_confidence: wire.retrieval_confidence,
            retrieval_confidence_basis: wire.retrieval_basis,
          })
        : null,
    }
  },

  async config(): Promise<RagConfig> {
    const wire = await request<any>('/rag/config')
    return {
      retrieval: wire.retrieval,
      embeddingModel: wire.embedding_model,
      embeddingTarget: wire.embedding_target,
      embeddingAdapter: wire.embedding_adapter,
      corpus: toCorpus(wire.corpus),
      embeddedUnderCurrentModel: wire.embedded_under_current_model,
      ready: wire.ready,
      blockedBy: wire.blocked_by,
    }
  },

  embed(): Promise<Record<string, unknown>> {
    return request('/rag/embed', { method: 'POST' })
  },

  evaluate(): Promise<any> {
    return request('/rag/evaluate', { method: 'POST', body: JSON.stringify({ store: true, top_k: 5 }) })
  },

  async chat(): Promise<CorpusChat> {
    return toChat(await request<any>('/rag/chat'))
  },

  async askTheCorpus(question: string): Promise<CorpusChat> {
    const wire = await request<any>('/rag/chat', {
      method: 'POST',
      body: JSON.stringify({ question }),
    })
    // The POST answers with the whole thread rather than the one new turn, so
    // the panel cannot drift from what was stored - the question as typed, the
    // question as searched, and both sides in the order they happened.
    return toChat({ ...wire, documents_loaded: -1, suggestions: [] })
  },

  clearChat(): Promise<void> {
    return request<void>('/rag/chat', { method: 'DELETE' })
  },
}

function toChat(wire: any): CorpusChat {
  return {
    messages: (wire.messages ?? []).map(toTurn),
    documentsLoaded: wire.documents_loaded ?? 0,
    suggestions: wire.suggestions ?? [],
  }
}

function toTurn(wire: any): CorpusTurn {
  return {
    id: wire.id,
    seq: wire.seq,
    role: wire.role === 'auditor' ? 'auditor' : 'platform',
    body: wire.body ?? '',
    askedAs: wire.asked_as ?? '',
    carried: wire.carried ?? '',
    answered: Boolean(wire.answered),
    citations: wire.citations ?? [],
    cited: (wire.cited ?? []).map((item: any) => ({
      citationId: item.citation_id ?? '',
      reference: item.reference ?? '',
      article: item.article ?? '',
      document: item.document ?? '',
    })),
    rejectedCitations: wire.rejected_citations ?? [],
    statedVersusInferred: wire.stated_versus_inferred ?? [],
    retrievalConfidence: wire.retrieval_confidence ?? 'NONE',
    retrievalBasis: wire.retrieval_basis ?? '',
    versions: (wire.versions ?? []).map((item: any) => ({
      document: item.document ?? '',
      title: item.title ?? '',
      version: item.version ?? '',
      language: item.language ?? '',
      basis: item.basis ?? '',
      uncertain: Boolean(item.uncertain),
    })),
    notes: wire.notes ?? [],
    model: wire.model ?? '',
    actor: wire.actor ?? '',
    createdAt: wire.created_at ?? null,
  }
}
