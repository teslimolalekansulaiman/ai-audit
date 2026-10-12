/**
 * What each state of an Investigation question is called, and its colour.
 *
 * Shared because a question is named on more than one screen: the list it is
 * worked in, and the relationship card whose gap it asks about. Two copies of
 * the words would be two names for one state.
 */

import type { HypothesisState } from './types'

export const STATE_TONE: Record<HypothesisState, string> = {
  PROPOSED: 'bg-slate-100 text-slate-600 ring-slate-200',
  TESTING: 'bg-sky-50 text-sky-700 ring-sky-200',
  SUPPORTED: 'bg-amber-50 text-amber-800 ring-amber-200',
  REFUTED: 'bg-emerald-50 text-emerald-700 ring-emerald-200',
  UNRESOLVED: 'bg-violet-50 text-violet-700 ring-violet-200',
  CONFIRMED: 'bg-rose-50 text-rose-700 ring-rose-200',
  DISMISSED: 'bg-slate-100 text-slate-500 ring-slate-200',
}

export const STATE_LABEL: Record<HypothesisState, string> = {
  PROPOSED: 'Not yet worked',
  TESTING: 'Being tested',
  SUPPORTED: 'Test held',
  REFUTED: 'Test contradicted it',
  UNRESOLVED: 'Nothing could test it',
  CONFIRMED: 'Confirmed by the auditor',
  DISMISSED: 'Dismissed by the auditor',
}
