/** Shared display helpers for the investigation workspace. */

import type {
  EvidenceStatus, FlagStatus, IssueOutcome, Priority, Reconciliation, RuleStatus, Severity, Transition,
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

/** The documents the rules read, in the words an auditor uses. */
export const DOCUMENT_LABELS: Record<string, string> = {
  VAT_RETURN: 'VAT return',
  SALES_REGISTER: 'Sales register',
  PURCHASE_REGISTER: 'Purchase register',
  BANK_STATEMENT: 'Bank statement',
  TRIAL_BALANCE: 'Trial balance',
  CUSTOMS_IMPORT: 'Import declarations',
  CUSTOMS_EXPORT: 'Export declarations',
  TAXPAYER_IMPORTS: 'Imports (from taxpayer)',
  TAXPAYER_EXPORTS: 'Exports (from taxpayer)',
  EXEMPT_PURCHASES: 'Exempt purchases',
  REVERSE_CHARGE_PURCHASES: 'Reverse-charge purchases',
}

export function documentLabel(kind: string): string {
  return DOCUMENT_LABELS[kind] ?? humanise(kind)
}

/**
 * The planning stage's round number. Planning runs before the case holds
 * anything a check can test line by line and is not one of the two rounds, so
 * it sits below the first: Round 1 and Round 2 keep their numbers.
 *
 * Every screen names a round through these rather than printing the number. A
 * round of 0 is a real round here, and a check written `round ? ... : ...`
 * reads it as "no round at all".
 */
export const PLANNING_ROUND = 0

/** "Planning" or "Round n"; empty for no round. */
export function roundLabel(round: number | null | undefined): string {
  if (round === null || round === undefined) return ''
  return round === PLANNING_ROUND ? 'Planning' : `Round ${round}`
}

/** "planning" or "round n", for the middle of a sentence. */
export function roundPhrase(round: number | null | undefined): string {
  return roundLabel(round).toLowerCase()
}

/** "Since planning" or "Since round n", for an issue carried from the run before. */
export function sinceRound(round: number): string {
  return `Since ${roundPhrase(round - 1)}`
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

/**
 * How settled a finding is, in the auditor's words.
 *
 * Only a confirmed one reaches the report. The other two are the auditor's
 * open notes, and the screen says so rather than showing three findings where
 * one has been concluded.
 */
export const FINDING_STATUS_LABELS: Record<string, string> = {
  POTENTIAL_ISSUE: 'Potential issue',
  CONFIRMED: 'Confirmed',
  REQUIRES_FURTHER_INVESTIGATION: 'Requires further investigation',
}

export const FINDING_STATUS_STYLES: Record<string, string> = {
  POTENTIAL_ISSUE: 'bg-amber-50 text-amber-800 ring-amber-200',
  CONFIRMED: 'bg-rose-600 text-white ring-rose-700',
  REQUIRES_FURTHER_INVESTIGATION: 'bg-slate-100 text-slate-600 ring-slate-300',
}

/**
 * The categories a finding can be filed under.
 *
 * The same vocabulary the rules use, so a finding the auditor wrote sorts and
 * reports beside the ones the engine raised rather than under a heading of its
 * own. Kept here rather than fetched: it is the API's enum, and a picker that
 * failed to load would leave the auditor unable to file anything.
 */
export const RULE_CATEGORIES = [
  // No VAT_RETURN. The return is the authority's record of what was filed, not
  // a document this platform audits, so there is nothing for an auditor to file
  // a finding against under that heading. The label below stays, because rounds
  // already run carry results categorised that way and their history is theirs.
  'SALES',
  'PURCHASE',
  'EXEMPT_PURCHASES',
  'REVERSE_CHARGE_PURCHASES',
  'RECONCILIATION',
  'ANALYTICAL',
  'EVIDENCE',
  'PATTERN',
  'IMPORTS',
  'EXPORTS',
  'BANK',
  'LEDGER',
  'COMPLIANCE',
] as const

export const CATEGORY_LABELS: Record<string, string> = {
  VAT_RETURN: 'VAT return',
  SALES: 'Sales',
  PURCHASE: 'Purchases',
  EXEMPT_PURCHASES: 'Exempt purchases',
  REVERSE_CHARGE_PURCHASES: 'Reverse-charge purchases',
  RECONCILIATION: 'Reconciliation',
  ANALYTICAL: 'Analytical review',
  EVIDENCE: 'Evidence',
  PATTERN: 'Transaction patterns',
  COMPLIANCE: 'Compliance',
  IMPORTS: 'Imports',
  EXPORTS: 'Exports',
  BANK: 'Bank statement',
  LEDGER: 'Trial balance',
}

/** Said in the auditor's words rather than the enum's. */
export const APPLICABILITY_LABELS: Record<string, string> = {
  NOT_ASSESSED: 'Not assessed',
  POTENTIALLY_APPLICABLE: 'May apply',
  SUPPORTED: 'Supported by the evidence',
  NOT_SUPPORTED: 'Contradicted by the evidence',
  INSUFFICIENT_EVIDENCE: 'Not enough evidence to say',
  NOT_APPLICABLE: 'Does not apply',
}

/**
 * Engine states in plain language.
 *
 * Both of these look like jargon and neither can be dropped. "Passed within
 * tolerance" is a real audit distinction - a register a halala out on every
 * line and one that is exact are different files. "Ambiguous" is the platform
 * refusing to guess which of two identically-referenced lines an invoice
 * belongs to, where guessing would invent a discrepancy. So they are renamed
 * rather than hidden.
 */
export const PLAIN_STATUS: Record<string, string> = {
  PASS_WITH_TOLERANCE: 'Within tolerance',
  NOT_RUN: 'Could not be checked',
  AMBIGUOUS: 'Cannot be matched to one line',
  ONLY_LEFT: 'Booked, not cleared',
  ONLY_RIGHT: 'Cleared, not booked',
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
  if (value === null || value === undefined || value === '') return '-'
  const numeric = typeof value === 'number' ? value : Number(value)
  if (!Number.isFinite(numeric)) return String(value)
  return numeric.toLocaleString('en-GB', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
}

/** Percentages and counts read better without forced decimals. */
export function count(value: number): string {
  return value.toLocaleString('en-GB')
}

/** Letters of the right-to-left scripts: Hebrew, Arabic and its supplements and presentation forms. */
const RTL_LETTER = /[֐-׿؀-ۿݐ-ݿࢠ-ࣿﭐ-﷿ﹰ-﻿]/g
/** Letters of the Latin script, accented ones included. */
const LTR_LETTER = /[A-Za-zÀ-ɏ]/g

/**
 * Which way a text reads: right to left only where most of its letters do.
 *
 * Not the first letter, which is what `dir="auto"` goes by, and not any
 * letter, which is what each screen's own test went by. A sentence the engine
 * or a reader wrote in English about an Arabic description - "سيارة-لاندكروزر
 * is a passenger vehicle of a kind readily put to private use" - starts with
 * Arabic and is English, and set right to left it came out scrambled. A
 * description written in Arabic with an account code in it is still Arabic.
 */
export function direction(text: string | null | undefined): 'rtl' | 'ltr' {
  if (!text) return 'ltr'
  const rtl = text.match(RTL_LETTER)?.length ?? 0
  const ltr = text.match(LTR_LETTER)?.length ?? 0
  return rtl > ltr ? 'rtl' : 'ltr'
}

/**
 * What a check counted, in the plural: "pairs", "columns", "gaps".
 *
 * A row is called a line here, because that is what the screens call one. Every
 * unit a check names is a plain noun with a regular plural, so this stays a
 * suffix rather than a vocabulary that has to be kept in step with the engine.
 */
export function units(unit: string | null | undefined): string {
  const named = (unit || 'row').trim().toLowerCase()
  return named === 'row' ? 'lines' : `${named}s`
}

/**
 * What a comparison's two figures are called over their columns. "Declared"
 * and "Reconstructed" where they are that; the documents' own names where the
 * catalogue says they are not - a trial balance is neither, and a books
 * comparison headed it "Declared" called the books a declaration.
 */
export function sidesOf(entry: Pick<Reconciliation, 'guidance' | 'sides'>): [string, string] {
  // The round's own record first: which document stands on which side can
  // depend on how the comparison was drawn, which only the round knows. The
  // catalogue's names stand in on a round stored before they were kept.
  const recorded = entry.sides ?? []
  if (recorded.length === 2) return [recorded[0], recorded[1]]
  const named = entry.guidance?.sides ?? []
  return named.length === 2 ? [named[0], named[1]] : ['Declared', 'Reconstructed']
}

/**
 * Thousands separators on a value already written as a number, and nothing else.
 *
 * Not `sar`. The measured values a check reports back are an open set - amounts,
 * tolerances, rates, counts, dates, references - and forcing two decimals onto
 * them turns a count of 20 into 20.00 and a rate of 0.15 into money. Grouping
 * the digits of something that is already a number changes how it reads and
 * never what it says, so anything that is not a plain number is returned
 * untouched.
 *
 * Done on the string rather than through Number, so a value with more precision
 * than a float carries does not lose any of it on the way to the screen.
 */
export function groupDigits(value: string): string {
  const trimmed = value.trim()
  if (!/^-?\d+(\.\d+)?$/.test(trimmed)) return value

  const negative = trimmed.startsWith('-')
  const [whole, fraction] = (negative ? trimmed.slice(1) : trimmed).split('.')
  const grouped = whole.replace(/\B(?=(\d{3})+(?!\d))/g, ',')
  return `${negative ? '-' : ''}${grouped}${fraction === undefined ? '' : `.${fraction}`}`
}

/** The most lines one check's table reads in one go. Past it the table says so. */
export const MOST_LINES = 5000

/** Abbreviations kept in capitals when a figure's name is turned into words. */
const ACRONYMS = new Set(['vat', 'sar', 'id', 'gl', 'fx', 'ksa', 'tin', 'vatin', 'iban', 'pos', 'rcm', 'hs', 'cr', 'dr'])

/**
 * A figure's wire name in words: "vat_at_the_official_rate" → "VAT at the
 * official rate". Not `humanise`, which lowercases everything after the first
 * letter and turns the tax this platform is about into "Vat".
 */
export function figureLabel(key: string): string {
  const words = key.replace(/_/g, ' ').trim().split(/\s+/)
  return words
    .map((word, index) => {
      const lower = word.toLowerCase()
      if (ACRONYMS.has(lower)) return lower.toUpperCase()
      return index === 0 ? lower.charAt(0).toUpperCase() + lower.slice(1) : lower
    })
    .join(' ')
}
