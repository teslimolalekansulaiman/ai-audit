import type { ReconciliationLeg } from '../../investigation/types'

/**
 * What an edge between two sources is drawn in, and why there are four states.
 *
 * Shared by every picture on the reconciliation tab so that a dashed line means
 * one thing everywhere. An edge is drawn and settled, drawn and showing a gap,
 * waiting on a document the case does not hold, or *held* — both documents are
 * here and the comparison still cannot be made. The last two look different on
 * purpose: an upload answers a blocked edge and answers a held one never, and a
 * screen that drew them the same way would have the auditor write to the
 * taxpayer for a file they already sent.
 */

export const STROKE = {
  settled: 'var(--color-brand-500, #12805c)',
  gap: 'var(--color-rose-500, #f43f5e)',
  blocked: 'var(--color-slate-300, #cbd5e1)',
  /** Held borrows the violet that already means "ambiguous" on the transaction
   *  pairings, rather than inventing a sixth colour for the same idea. */
  held: 'var(--color-violet-500, #8b5cf6)',
}

export const DASH: Record<string, string | undefined> = {
  settled: undefined, gap: undefined, blocked: '5 4', held: '2 4',
}

export type EdgeTone = keyof typeof STROKE

export function toneOf(leg: ReconciliationLeg): EdgeTone {
  if (leg.held) return 'held'
  if (leg.blocked) return 'blocked'
  const gap = leg.difference === null ? null : Number(leg.difference)
  return gap !== null && Math.abs(gap) < 1 ? 'settled' : 'gap'
}
