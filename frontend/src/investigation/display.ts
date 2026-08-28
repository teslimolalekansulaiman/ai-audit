/** Shared display helpers for the investigation workspace. */

import type {
  EvidenceStatus, FlagStatus, IssueOutcome, Priority, RuleStatus, Severity, Transition,
} from './types'

export const SEVERITY_STYLES: Record<Severity, string> = {
  CRITICAL: 'bg-rose-50 text-rose-700 ring-rose-200',
  HIGH: 'bg-amber-50 text-amber-800 ring-amber-200',
  MEDIUM: 'bg-violet-50 text-violet-700 ring-violet-200',
  LOW: 'bg-slate-100 text-slate-600 ring-slate-200',
  INFO: 'bg-sky-50 text-sky-700 ring-sky-200',
}

export const RULE_STATUS_STYLES: Record<RuleStatus, string> = {
  PASSED: 'bg-brand-50 text-brand-700 ring-brand-200',
  // Green, but not the same green: it passed, and only because the tolerance
  // absorbed a real difference. A register a halala out on every line and one
  // that agrees exactly are different files.
  PASS_WITH_TOLERANCE: 'bg-teal-50 text-teal-700 ring-teal-200',
  WARNING: 'bg-amber-50 text-amber-800 ring-amber-200',
  EXCEPTION: 'bg-rose-50 text-rose-700 ring-rose-200',
  NOT_RUN: 'bg-slate-100 text-slate-500 ring-slate-200',
}

export const EXCEPTION_STATUS_STYLES: Record<string, string> = {
  OPEN: 'bg-rose-50 text-rose-700 ring-rose-200',
  IN_PROGRESS: 'bg-amber-50 text-amber-800 ring-amber-200',
  RESOLVED: 'bg-brand-50 text-brand-700 ring-brand-200',
  ACCEPTED: 'bg-slate-100 text-slate-600 ring-slate-200',
}

/** The five documents the rules spec names, in the words an auditor uses. */
export const DOCUMENT_LABELS: Record<string, string> = {
  VAT_RETURN: 'VAT return',
  SALES_REGISTER: 'Sales register',
  PURCHASE_REGISTER: 'Purchase register',
  BANK_STATEMENT: 'Bank statement',
  TRIAL_BALANCE: 'Trial balance',
}

export function documentLabel(kind: string): string {
  return DOCUMENT_LABELS[kind] ?? humanise(kind)
}

export const FLAG_STATUS_STYLES: Record<FlagStatus, string> = {
  OPEN: 'bg-sky-50 text-sky-700 ring-sky-200',
  EVIDENCE_REQUIRED: 'bg-amber-50 text-amber-800 ring-amber-200',
  UNDER_REVIEW: 'bg-violet-50 text-violet-700 ring-violet-200',
  POTENTIAL_FINDING: 'bg-rose-50 text-rose-700 ring-rose-200',
  RESOLVED: 'bg-brand-50 text-brand-700 ring-brand-200',
  NOT_APPLICABLE: 'bg-slate-100 text-slate-500 ring-slate-200',
}

export const TRANSITION_STYLES: Record<Transition, string> = {
  NEW: 'bg-sky-50 text-sky-700 ring-sky-200',
  UNCHANGED: 'bg-slate-100 text-slate-500 ring-slate-200',
  RESOLVED: 'bg-brand-50 text-brand-700 ring-brand-200',
  PARTIALLY_RESOLVED: 'bg-brand-50 text-brand-700 ring-brand-200',
  EVIDENCE_INSUFFICIENT: 'bg-amber-50 text-amber-800 ring-amber-200',
  POTENTIAL_FINDING: 'bg-rose-50 text-rose-700 ring-rose-200',
  NOT_APPLICABLE: 'bg-slate-100 text-slate-500 ring-slate-200',
}

/**
 * Where an issue stands. The two an auditor alone can reach are given a solid
 * ring rather than a tint, because "the engine thinks this is a finding" and
 * "a person decided it is" must not read as the same statement at a glance.
 */
export const OUTCOME_STYLES: Record<IssueOutcome, string> = {
  PROPOSED_FINDING: 'bg-amber-50 text-amber-800 ring-amber-200',
  CLEARED_ISSUE: 'bg-brand-50 text-brand-700 ring-brand-200',
  OUTSTANDING_ISSUE: 'bg-slate-100 text-slate-600 ring-slate-300',
  CONFIRMED_FINDING: 'bg-rose-600 text-white ring-rose-700',
  NO_FINDING: 'bg-slate-600 text-white ring-slate-700',
}

/** Said in the auditor's words rather than the enum's. */
export const OUTCOME_LABELS: Record<IssueOutcome, string> = {
  PROPOSED_FINDING: 'Proposed finding',
  CLEARED_ISSUE: 'Cleared',
  OUTSTANDING_ISSUE: 'Outstanding',
  CONFIRMED_FINDING: 'Confirmed finding',
  NO_FINDING: 'No finding',
}

export const PRIORITY_STYLES: Record<Priority, string> = {
  CRITICAL: 'bg-rose-50 text-rose-700 ring-rose-200',
  HIGH: 'bg-amber-50 text-amber-800 ring-amber-200',
  MEDIUM: 'bg-violet-50 text-violet-700 ring-violet-200',
  LOW: 'bg-slate-100 text-slate-600 ring-slate-200',
}

export const EVIDENCE_STATUS_LABELS: Record<EvidenceStatus, string> = {
  AVAILABLE: 'Evidence available',
  ADDITIONAL_REQUIRED: 'Additional evidence required',
  REQUESTED: 'Requested',
  RECEIVED: 'Received',
  INSUFFICIENT: 'Insufficient',
}

/** Turns SCREAMING_SNAKE into readable text. */
export function humanise(value: string): string {
  const lower = value.replace(/_/g, ' ').toLowerCase()
  return lower.charAt(0).toUpperCase() + lower.slice(1)
}

/** SAR with thousands separators and two decimals; em dash when absent. */
export function sar(value: string | number | null | undefined): string {
  if (value === null || value === undefined || value === '') return '—'
  const numeric = typeof value === 'number' ? value : Number(value)
  if (!Number.isFinite(numeric)) return String(value)
  return numeric.toLocaleString('en-GB', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
}

/** Percentages and counts read better without forced decimals. */
export function count(value: number): string {
  return value.toLocaleString('en-GB')
}
