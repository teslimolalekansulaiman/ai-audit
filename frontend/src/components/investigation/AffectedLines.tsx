/**
 * The lines a check took issue with, and what it measured on each.
 *
 * A check's panel said "1 line(s) have no readable invoice date" and stopped,
 * and a rate check said three lines converted at a rate other than the
 * official one and gave the tax it moved. Neither said which line, whose
 * invoice, or - for the rate - what rate was used against what it should have
 * been. Those are the first things an auditor asks, and the platform had them
 * in front of it all along.
 *
 * So each line is a block of its own: first the line as the file states it -
 * the row to go to, what names it, what it came to - and under it what the
 * check measured on it, in the order the check wrote it. A block rather than a
 * table row because the measurements are the point and there can be ten of
 * them: in a table they sat past the right-hand edge, behind a scrollbar,
 * which is exactly where nobody looks.
 *
 * A cell the file filled that did not read is shown as written, quoted,
 * because an empty date and a date of "31/02/2025" are different findings and
 * a blank cannot tell them apart.
 */

import { MOST_LINES, count, direction, figureLabel, groupDigits, sar, units } from '../../investigation/display'
import type { ExceptionLine, LineField, RuleExceptionRow } from '../../investigation/types'

/** A field as read, or as the file wrote it where it did not read. */
function said(field: LineField): { text: string; written: boolean } | null {
  if (field.value !== null && field.value !== '') {
    return { text: field.money ? sar(field.value) : field.value, written: false }
  }
  if (field.written) return { text: `“${field.written}”`, written: true }
  return null
}

const WRITTEN_TITLE = 'What the file wrote in this cell. It did not read as a value of this kind.'

/**
 * What identifies a line, to tell a figure that only repeats it. Words and
 * references only: an amount a check measured is half of a comparison - the
 * VAT stated beside the VAT at the official rate - and is kept beside its
 * other half even where the line states it too.
 *
 * Not the row number. A count that happens to equal it - six days apart on
 * row 6 - is a measurement, and it was hidden as if it named the line. The
 * keys a check copies a row number under are dropped by name instead.
 */
function identityValues(line: ExceptionLine): Set<string> {
  const values: string[] = []
  for (const field of line.fields) if (!field.money && field.value) values.push(field.value.trim())
  return new Set(values)
}

/** The keys a check copies a line's row number under: the line already shows it. */
const ROW_KEYS = new Set(['row', 'row_number'])

/**
 * The keys a check lists its lines under, one entry per line - their rows,
 * names, dates and descriptions. Where the lines are drawn above, each is
 * already there in full, and the list is the same thing said a second time.
 */
const LISTS_THE_LINES = new Set(['rows', 'lines', 'dates', 'as_described'])

/**
 * What the check measured on a line, in the order it wrote it. A figure is
 * left out only where it repeats what already names the line - the row number
 * a check copied, the supplier's name - so nothing it measured is lost and
 * nothing that identifies the line is said twice.
 */
function figures(row: RuleExceptionRow, lines: ExceptionLine[]): [string, string][] {
  const named = lines.length > 0 ? new Set(lines.flatMap((line) => [...identityValues(line)])) : null
  const computed = row.computed ?? {}
  return Object.entries(computed)
    .filter(([key, value]) => {
      if (value === undefined || value === null || String(value) === '') return false
      // A code a check keeps beside its label - for a letter to quote - is
      // read as the label: "A50_LIMB_UNPLACED" is the engine's word for it.
      if (computed[`${key}_label`]) return false
      if (named === null) return true
      // What a group check lists about its lines is on the lines themselves.
      if (LISTS_THE_LINES.has(key) && lines.length > 1) return false
      return !ROW_KEYS.has(key) && !named.has(String(value).trim())
    })
    .map(([key, value]): [string, string] => [key.endsWith('_label') && key.slice(0, -6) in computed ? key.slice(0, -6) : key, String(value)])
}

/**
 * Every line an exception is about - its own and the others - in the order the
 * file holds them, so the earlier invoice of a pair reads first.
 */
function linesOf(row: RuleExceptionRow): ExceptionLine[] {
  return [row.line, ...(row.withLines ?? [])]
    .filter((line): line is ExceptionLine => line !== null)
    .sort((a, b) => a.source.localeCompare(b.source) || a.rowNumber - b.rowNumber)
}

function Field({ field, quiet = false }: { field: LineField; quiet?: boolean }) {
  const shown = said(field)
  if (shown === null) return null
  return (
    <span className="whitespace-nowrap">
      <span className="text-ink-faint">{field.label} </span>
      <span
        title={shown.written ? WRITTEN_TITLE : undefined}
        className={shown.written ? 'text-gold-ink' : quiet ? 'text-ink-soft' : 'text-ink'}
        dir={direction(shown.text)}
      >
        {shown.text}
      </span>
    </span>
  )
}

/** What names a line and what it came to: the part of it every exception shows. */
function LineHead({
  line, reference, showSource,
}: {
  line: ExceptionLine | null
  reference: string
  showSource: boolean
}) {
  const lead = line?.fields.filter((field) => field.lead && said(field)) ?? []
  const amounts = line?.fields.filter((field) => field.money && said(field)) ?? []
  const detail = line?.fields.filter((field) => !field.lead && !field.money && said(field)) ?? []

  return (
    <>
      <div className="flex flex-wrap items-baseline justify-between gap-x-6 gap-y-1">
        <p className="flex min-w-0 flex-wrap items-baseline gap-x-3 gap-y-0.5 text-xs">
          {line ? (
            <span className="font-mono text-[11px] whitespace-nowrap text-ink-muted">
              Row {line.rowNumber}
              {showSource && line.source ? ` · ${line.source}` : ''}
            </span>
          ) : (
            <span className="font-medium text-ink">{reference}</span>
          )}
          {lead.map((field) => (
            <Field key={field.key} field={field} />
          ))}
        </p>
        {amounts.length > 0 ? (
          <p className="flex flex-wrap gap-x-3 font-mono text-[11px] tabular-nums">
            {amounts.map((field) => (
              <Field key={field.key} field={field} quiet />
            ))}
          </p>
        ) : null}
      </div>

      {detail.length > 0 ? (
        <p className="mt-0.5 flex flex-wrap gap-x-3 gap-y-0.5 text-[11px]">
          {detail.map((field) => (
            <Field key={field.key} field={field} quiet />
          ))}
        </p>
      ) : null}
    </>
  )
}

function Line({ row, showSource }: { row: RuleExceptionRow; showSource: boolean }) {
  const lines = linesOf(row)
  const measured = figures(row, lines)

  return (
    <li className="px-3 py-2.5">
      {lines.length > 1 ? (
        // A pair, or every row carrying one reference: the finding is about
        // them together, so they are shown together and measured once. Shown
        // one at a time, six pairs read as six unrelated invoices.
        <ol className="space-y-2 border-l-2 border-sand-rule pl-2.5">
          {lines.map((line, index) => (
            <li key={`${line.source}-${line.rowNumber}-${index}`}>
              <LineHead line={line} reference={row.reference} showSource={showSource} />
            </li>
          ))}
        </ol>
      ) : (
        <LineHead line={row.line} reference={row.reference} showSource={showSource} />
      )}

      {measured.length > 0 ? (
        <dl className="mt-2 grid grid-cols-2 gap-x-4 gap-y-1.5 rounded-md bg-sand-paper px-2.5 py-2 sm:grid-cols-3 xl:grid-cols-4">
          {measured.map(([key, value]) => (
            <div key={key} className={value.length > 36 ? 'col-span-full' : 'min-w-0'}>
              <dt className="text-[10px] tracking-wide text-ink-muted uppercase">{figureLabel(key)}</dt>
              <dd className="font-mono text-xs break-words text-ink tabular-nums" dir={direction(value)}>
                {groupDigits(value)}
              </dd>
            </div>
          ))}
        </dl>
      ) : null}
    </li>
  )
}

export function AffectedLines({
  rows,
  total,
  unit,
  loading = false,
  error = null,
  onShowAll,
  complete = false,
}: {
  rows: RuleExceptionRow[] | null
  /** How many lines the check took issue with, of which `rows` may be the first. */
  total: number
  /** What the check counted - a pair, a column, a gap - where it was not a
      line. The list is headed in it, so six pairs are not called six lines. */
  unit?: string
  loading?: boolean
  error?: string | null
  /** Offered where more lines were raised than are shown. */
  onShowAll?: () => void
  /** Whether `rows` is every line the check kept a record of. A check may
      count more lines than it records - the pattern checks keep their first
      two hundred - and a screen promising the rest would be promising lines
      that were never stored. */
  complete?: boolean
}) {
  const shown = rows ?? []
  const everyLine = shown.flatMap(linesOf)
  const sources = [...new Set(everyLine.map((line) => line.source).filter(Boolean))]
  const document = everyLine[0]?.document
  const anyLine = everyLine.length > 0
  const grouped = shown.some((row) => linesOf(row).length > 1)
  const written = everyLine.some((line) => line.fields.some((field) => !field.value && field.written))
  const counted = !unit || unit === 'row' ? null : unit.toLowerCase()
  const where = document ? ` - ${document}${sources.length === 1 ? `, ${sources[0]}` : ''}` : ''

  return (
    <div className="overflow-hidden rounded-lg border border-sand-rule">
      <div className="flex flex-wrap items-baseline justify-between gap-2 border-b border-sand-rule bg-sand-paper px-3 py-1.5">
        <p className="text-[11px] font-medium tracking-wide text-ink-muted uppercase">
          The {units(unit)} it took issue with
        </p>
        {shown.length > 0 ? (
          <p className="font-mono text-[11px] text-ink-faint">
            {shown.length < total ? `${count(shown.length)} of ${count(total)} shown` : `${count(shown.length)} shown`}
          </p>
        ) : null}
      </div>

      {error !== null ? (
        <p className="px-3 py-3 text-xs text-coral-ink">{error}</p>
      ) : loading && shown.length === 0 ? (
        <p className="px-3 py-3 text-xs text-ink-muted">Reading the lines…</p>
      ) : shown.length === 0 ? (
        <p className="px-3 py-3 text-xs leading-relaxed text-ink-muted">
          This check kept no line-level record of what it found. What it measured is in the figures
          below.
        </p>
      ) : (
        <>
          <p className="border-b border-sand-rule/60 px-3 py-1.5 text-[11px] leading-relaxed text-ink-faint">
            {!anyLine
              ? 'What the check measured on each, as it recorded it.'
              : grouped
                ? `Each ${counted ?? 'finding'} as the file states its lines${where} - shown together, ` +
                  'and under them what the check measured on them.'
                : `Each line as the file states it${where} - and under it what the check measured on that line.`}
          </p>
          <ul className="max-h-[32rem] divide-y divide-sand-rule/60 overflow-y-auto">
            {shown.map((row, index) => (
              <Line key={`${row.reference}-${index}`} row={row} showSource={sources.length > 1} />
            ))}
          </ul>
          {written ? (
            <p className="border-t border-sand-rule/60 px-3 py-1.5 text-[11px] text-ink-faint">
              <span className="text-gold-ink">“Quoted”</span> - what the file wrote in a cell that did not
              read as a date, a number or an amount.
            </p>
          ) : null}
          {complete && shown.length < total ? (
            <p className="border-t border-sand-rule/60 px-3 py-1.5 text-[11px] text-ink-faint">
              The check kept a record of {count(shown.length)} of the {count(total)} line(s) it
              counted. The rest are in its figures, not listed here.
            </p>
          ) : null}
          {shown.length < total && onShowAll && !complete ? (
            <div className="border-t border-sand-rule/60 px-3 py-1.5">
              <button
                type="button"
                onClick={onShowAll}
                disabled={loading}
                className="text-[11px] font-medium text-teal-ink hover:underline disabled:cursor-wait disabled:opacity-60"
              >
                {loading
                  ? 'Reading…'
                  : total > MOST_LINES
                    ? `Show the first ${count(MOST_LINES)} of ${count(total)}`
                    : `Show all ${count(total)}`}
              </button>
            </div>
          ) : null}
        </>
      )}
    </div>
  )
}
