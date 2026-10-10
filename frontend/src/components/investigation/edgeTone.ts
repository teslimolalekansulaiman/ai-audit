import type { ReconciliationLeg } from '../../investigation/types'

/**
 * What an edge between two sources is drawn in, and why there are five states.
 *
 * Shared by every picture on the reconciliation tab so that a dashed line means
 * one thing everywhere. An edge is drawn and settled, drawn and showing a gap,
 * drawn and differing only the way its comparison says is ordinary, waiting on
 * a document the case does not hold, or *held* - both documents are here and
 * the comparison still cannot be made. The last two look different on
 * purpose: an upload answers a blocked edge and answers a held one never, and a
 * screen that drew them the same way would have the auditor write to the
 * taxpayer for a file they already sent.
 */

export const STROKE = {
  settled: 'var(--color-brand-500, #26898c)',
  gap: 'var(--color-rose-500, #c9491f)',
  /** A difference that fell the way its comparison says is not a question - a
   *  purchase register above the import declarations holds what was bought at
   *  home. Drawn as the figure it is, in the neutral the screen already uses
   *  for figures, and never in the colour of something to account for. */
  ordinary: 'var(--color-slate-400, #8d97a8)',
  blocked: 'var(--color-slate-300, #d6bfa4)',
  /** Held borrows the violet that already means "ambiguous" on the transaction
   *  pairings, rather than inventing a sixth colour for the same idea. It is
 *  a deep steel blue now rather than violet, but it is still one colour for
 *  one idea, and still not teal, gold or coral. */
  held: 'var(--color-violet-500, #3d7ea6)',
}

export const DASH: Record<string, string | undefined> = {
  settled: undefined, gap: undefined, ordinary: undefined, blocked: '5 4', held: '2 4',
}

export type EdgeTone = keyof typeof STROKE

export function toneOf(leg: ReconciliationLeg): EdgeTone {
  if (leg.held) return 'held'
  if (leg.blocked) return 'blocked'
  const gap = leg.difference === null ? null : Number(leg.difference)
  // The engine's word where it gave one; the old reading of the figure where a
  // stored view predates it.
  const agrees = leg.agrees ?? (gap !== null && Math.abs(gap) < 1)
  if (agrees) return 'settled'
  return leg.question === false ? 'ordinary' : 'gap'
}
