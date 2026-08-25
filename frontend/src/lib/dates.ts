/**
 * Date helpers.
 *
 * Values arrive from the API either as calendar dates (`2025-01-01`, for tax
 * periods) or as full timestamps (`2026-05-29T15:45:38Z`, for case events), so
 * every helper accepts both.
 */

const MS_PER_DAY = 24 * 60 * 60 * 1000

export function toIsoDate(date: Date): string {
  return date.toISOString().slice(0, 10)
}

export function todayIso(): string {
  return toIsoDate(new Date())
}

/** ISO date `days` before today - used to seed demo data relative to now. */
export function isoDaysAgo(days: number): string {
  return toIsoDate(new Date(Date.now() - days * MS_PER_DAY))
}

/** Whole days elapsed between an ISO date and today. Future dates give 0. */
/** Parses a calendar date or a full timestamp; NaN when neither. */
function parseIso(value: string): number {
  if (!value) return Number.NaN
  // A bare YYYY-MM-DD is read as UTC midnight so it cannot shift a day locally.
  return Date.parse(/^\d{4}-\d{2}-\d{2}$/.test(value) ? `${value}T00:00:00Z` : value)
}

export function daysSince(iso: string): number {
  const then = parseIso(iso)
  if (Number.isNaN(then)) return 0
  const now = Date.parse(`${todayIso()}T00:00:00Z`)
  return Math.max(0, Math.round((now - then) / MS_PER_DAY))
}

/** `12 Mar 2026`, or the raw value when unparseable. */
export function formatDate(iso: string): string {
  const parsed = parseIso(iso)
  if (Number.isNaN(parsed)) return iso
  return new Date(parsed).toLocaleDateString('en-GB', {
    day: '2-digit',
    month: 'short',
    year: 'numeric',
    timeZone: 'UTC',
  })
}

export function formatDayCount(days: number): string {
  if (days === 0) return 'Today'
  if (days === 1) return '1 day'
  return `${days} days`
}

/** True when `from` is on or before `to`; used to validate the tax period. */
export function isRangeValid(from: string, to: string): boolean {
  if (!from || !to) return false
  return Date.parse(from) <= Date.parse(to)
}
