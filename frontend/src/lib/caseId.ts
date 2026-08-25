/**
 * Audit case IDs look like `VAT-2026-00001`: the fixed tax type, the year the
 * case was opened, and a zero-padded sequence within that year.
 */

const PREFIX = 'VAT'
const SEQUENCE_WIDTH = 5

export const CASE_ID_PATTERN = /^VAT-\d{4}-\d{5}$/

export function isValidCaseId(id: string): boolean {
  return CASE_ID_PATTERN.test(id.trim().toUpperCase())
}

/** Next free sequence number for the current year, given the IDs already in use. */
export function generateCaseId(existingIds: readonly string[], year = new Date().getFullYear()): string {
  const yearPrefix = `${PREFIX}-${year}-`
  const highest = existingIds.reduce((max, id) => {
    if (!id.startsWith(yearPrefix)) return max
    const sequence = Number.parseInt(id.slice(yearPrefix.length), 10)
    return Number.isNaN(sequence) ? max : Math.max(max, sequence)
  }, 0)
  return `${yearPrefix}${String(highest + 1).padStart(SEQUENCE_WIDTH, '0')}`
}
