/** The regulatory corpus, as the administration screen sees it. */

export interface IngestionCheck {
  name: string
  verdict: 'PASSED' | 'WARNING' | 'FAILED' | 'NOT_RUN'
  detail: string
}

export interface IngestionReport {
  document: string
  pages: number
  articlesDetected: number
  chunksCreated: number
  retrievableChunks: number
  articlesMissing: number[]
  duplicateArticleNumbers: number[]
  extractionWarnings: string[]
  checks: IngestionCheck[]
  verdict: 'OK' | 'FAILED'
}

export interface RegulationVersion {
  id: string
  version: string
  language: string
  authoritativeLanguage: boolean
  status: string
  publicationDate: string | null
  effectiveFrom: string | null
  effectiveTo: string | null
  supersededById: string | null
  sourceFilename: string
  pages: number
  ingestedAt: string
  report: IngestionReport | null
}

export interface RegulationDocument {
  id: string
  code: string
  title: string
  shortTitle: string
  documentType: string
  authority: string
  jurisdiction: string
  authorityRank: number
  sourceUrl: string
  versions: RegulationVersion[]
}

export interface CorpusSummary {
  documents: number
  versions: number
  articles: number
  chunks: number
  retrievableChunks: number
  languages: string[]
  embeddings: Record<string, number>
}

export interface ArticleSummary {
  number: number | null
  label: string
  title: string
  canonicalProvisionId: string
  pages: [number, number]
  inAnnex: boolean
}

export interface ProvisionDetail {
  level: string
  numberLabel: string
  title: string
  depth: number
  text: string
  pages: [number, number]
  inAnnex: boolean
}

export interface ArticleDetail {
  articleNumber: number
  provisions: ProvisionDetail[]
  chunks: {
    citationId: string
    chunkType: string
    paragraph: string
    indexed: boolean
    pages: [number, number]
    characters: number
    text: string
  }[]
}

/** One candidate as a retrieval arm produced it, before fusion. */
export interface ArmCandidate {
  citationId: string
  article: string
  articleNumber: number | null
  paragraph: string
  rank: number
  score: number
  reason: string
  pages: [number, number]
  excerpt: string
}

export interface RetrievedProvision {
  citationId: string
  canonicalProvisionId: string
  document: string
  documentCode: string
  documentType: string
  authority: string
  authorityRank: number
  version: string
  language: string
  effectiveFrom: string | null
  effectiveTo: string | null
  status: string
  chapter: string
  article: string
  articleNumber: number | null
  articleTitle: string
  paragraph: string
  pages: [number, number]
  text: string
  reference: string
  retrievalScore: number
  rerankingScore: number | null
  matchedBy: string[]
  perArm: Record<string, unknown>
  inAnnex: boolean
}

export interface VersionChoice {
  documentCode: string
  documentTitle: string
  version: string
  language: string
  status: string
  effectiveFrom: string | null
  effectiveTo: string | null
  basis: string
  uncertain: boolean
}

export interface SearchResult {
  query: string
  understanding: {
    language: string
    normalisedTerms: string
    articleNumbers: number[]
    paragraphNumbers: string[]
    documentHints: string[]
    notes: string[]
  }
  versionResolution: {
    periodStart: string | null
    periodEnd: string | null
    confident: boolean
    uncertainties: string[]
    versions: VersionChoice[]
  }
  filters: Record<string, unknown>
  retrievedProvisions: RetrievedProvision[]
  candidatesByArm: Record<string, ArmCandidate[]>
  fusion: { citationId: string; score: number; contributions: Record<string, unknown> }[]
  notes: string[]
  diagnostics: Record<string, unknown>
  contextPackage: {
    citationIds: string[]
    characters: number
    notes: string[]
    blocks: { citationId: string; reference: string; expanded: boolean; characters: number }[]
  }
  contextPreview: string
  retrievalConfidence: string
  retrievalConfidenceBasis: string
}

export interface GroundedAnswer {
  question: string
  answer: string
  answered: boolean
  citations: string[]
  rejectedCitations: string[]
  statedVersusInferred: { point: string; basis: string }[]
  retrievalConfidence: string
  retrievalBasis: string
  notes: string[]
  model: string
  promptVersion: string
}

export interface RagConfig {
  retrieval: Record<string, unknown>
  embeddingModel: string
  embeddingTarget: string
  embeddingAdapter: string
  corpus: CorpusSummary
  embeddedUnderCurrentModel: number
  ready: boolean
  blockedBy: string | null
}

export interface IngestMetadata {
  code: string
  title: string
  shortTitle: string
  documentType: string
  authority: string
  jurisdiction: string
  sourceUrl: string
  language: string
  version: string
  status: string
  authoritativeLanguage: boolean
  publicationDate: string
  effectiveFrom: string
  effectiveTo: string
  supersedesVersion: string
  notes: string
}

/**
 * One turn of the conversation with the corpus.
 *
 * Wide because a regulatory answer is only as good as what it rests on, and
 * everything it rests on is on the row: which question the corpus was actually
 * searched with, which version of each instrument was read, how well retrieval
 * scored, and any identifier the model reached for and did not get.
 */
export interface CorpusTurn {
  id: string
  seq: number
  role: 'auditor' | 'platform'
  body: string
  /** The standalone question the corpus was searched with, where the follow-up
   *  had to be rewritten to stand on its own. Empty where it already did. */
  askedAs: string
  carried: string
  answered: boolean
  /** The identifiers the answer cited — what resolves back to the exact
   *  passage, in that language and that version. */
  citations: string[]
  /** The same provisions as an auditor refers to them: "VAT Implementing
   *  Regulations — Article 3(1)". Carried beside the identifiers rather than
   *  derived from them, because the corpus moves and a reference resolved later
   *  could describe a passage this answer never saw. */
  cited: {
    citationId: string
    reference: string
    article: string
    document: string
  }[]
  rejectedCitations: string[]
  statedVersusInferred: { point: string; basis: string }[]
  retrievalConfidence: string
  retrievalBasis: string
  versions: {
    document: string
    title: string
    version: string
    language: string
    basis: string
    uncertain: boolean
  }[]
  notes: string[]
  model: string
  actor: string
  createdAt: string | null
}

export interface CorpusChat {
  messages: CorpusTurn[]
  documentsLoaded: number
  suggestions: string[]
}
