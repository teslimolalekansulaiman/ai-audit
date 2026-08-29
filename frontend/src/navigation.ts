/** Workspace navigation: the case list, or one open case on one of its tabs. */

/**
 * Investigation tabs, in the order the audit actually proceeds. Documents is
 * first because attaching the pack is what starts the investigation.
 */
export const INVESTIGATION_TABS = [
  { key: 'data', label: 'Data & Documents' },
  { key: 'validation', label: 'Validation & Calculations' },
  { key: 'reconciliation', label: 'Reconciliation' },
  { key: 'flags', label: 'Audit Flags' },
  // After the flags, because it reasons about what they measured, and
  // before the evidence requests it exists to inform.
  { key: 'investigation', label: 'AI Investigation' },
  { key: 'evidence', label: 'Evidence Requests' },
  { key: 'regulatory', label: 'Tax & Regulatory Analysis' },
  { key: 'outcome', label: 'Investigation Outcome' },
  { key: 'report', label: 'Audit Report' },
  { key: 'history', label: 'Investigation History' },
] as const

/** Only reachable once the auditor has finalized the investigation. */
export const GATED_TABS: ReadonlySet<string> = new Set(['report'])

/** Case context sits beside the investigation, not inside it. */
export const CASE_TABS = [
  { key: 'details', label: 'Case details' },
  { key: 'status', label: 'Status history' },
] as const

export type InvestigationTabKey = (typeof INVESTIGATION_TABS)[number]['key']
export type CaseTabKey = (typeof CASE_TABS)[number]['key']
export type TabKey = InvestigationTabKey | CaseTabKey

export const DEFAULT_CASE_TAB: TabKey = 'data'

export function isInvestigationTab(tab: TabKey): tab is InvestigationTabKey {
  return INVESTIGATION_TABS.some((entry) => entry.key === tab)
}

export type View =
  | { kind: 'cases' }
  /** The regulatory corpus: what is loaded, and whether retrieval reaches it. */
  | { kind: 'regulations' }
  | { kind: 'case'; caseId: string; tab: TabKey }
