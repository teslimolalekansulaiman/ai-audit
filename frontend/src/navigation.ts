/** Workspace navigation: the case list, or one open case on one of its tabs. */

import type { CaseFilesIcon } from './components/Icons'

export interface CaseTab {
  key: CaseTabKey
  label: string
}

/** Documents is first: attaching the taxpayer's workbooks starts the desk audit. */
export const CASE_TABS = [
  { key: 'documents', label: 'Documents' },
  { key: 'details', label: 'Case details' },
  { key: 'status', label: 'Status history' },
  { key: 'assessments', label: 'AI assessments' },
] as const

export type CaseTabKey = (typeof CASE_TABS)[number]['key']

export const DEFAULT_CASE_TAB: CaseTabKey = 'documents'

export type View = { kind: 'cases' } | { kind: 'case'; caseId: string; tab: CaseTabKey }

export type IconComponent = typeof CaseFilesIcon
