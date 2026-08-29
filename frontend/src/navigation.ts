/** Workspace navigation: the case list, or one open case on one of its tabs. */

/**
 * The investigation, in three tabs.
 *
 * It was ten, one per engine: validation, reconciliation, flags, the AI
 * investigator, evidence, regulation, outcome. That is the shape of the system
 * rather than the shape of the work, and it made the auditor assemble one
 * issue out of four pages - the flag on one, the AI's reading of it on another,
 * the regulation on a third, and the same issue listed again on the outcome.
 *
 * Three tabs follow what an auditor actually does: see what evidence there is,
 * work the analysis, then conclude. The engines are untouched; only the route
 * to them changed.
 */
export const INVESTIGATION_TABS = [
  { key: 'documents', label: 'Documents' },
  { key: 'analysis', label: 'Analysis' },
  { key: 'findings', label: 'Findings & Report' },
] as const

/**
 * Analysis holds four sections at a second level.
 *
 * They are sections rather than tabs because they are one activity seen at
 * different depths: what the files support, what the numbers say, what
 * reconciles, and what all of it adds up to as issues. Investigation is last
 * because it consumes the other three.
 */
export const ANALYSIS_SECTIONS = [
  { key: 'overview', label: 'Overview' },
  { key: 'validation', label: 'Validation' },
  { key: 'reconciliation', label: 'Reconciliation' },
  { key: 'investigation', label: 'Investigation' },
] as const

/** Case context sits beside the investigation, not inside it. */
export const CASE_TABS = [
  { key: 'details', label: 'Case details' },
  { key: 'status', label: 'Status history' },
] as const

export type InvestigationTabKey = (typeof INVESTIGATION_TABS)[number]['key']
export type AnalysisSectionKey = (typeof ANALYSIS_SECTIONS)[number]['key']
export type CaseTabKey = (typeof CASE_TABS)[number]['key']
export type TabKey = InvestigationTabKey | CaseTabKey

export const DEFAULT_CASE_TAB: TabKey = 'documents'
export const DEFAULT_ANALYSIS_SECTION: AnalysisSectionKey = 'overview'

export function isInvestigationTab(tab: TabKey): tab is InvestigationTabKey {
  return INVESTIGATION_TABS.some((entry) => entry.key === tab)
}

export type View =
  | { kind: 'cases' }
  /** The rule catalogue. Reference material, and open to no case in particular. */
  | { kind: 'rules' }
  /** The regulatory corpus: what is loaded, and whether retrieval reaches it. */
  | { kind: 'regulations' }
  | { kind: 'case'; caseId: string; tab: TabKey }
