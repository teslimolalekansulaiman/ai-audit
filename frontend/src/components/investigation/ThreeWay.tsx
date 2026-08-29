import { sar } from '../../investigation/display'
import type { ReconciliationSide, Triangle } from '../../investigation/types'

/**
 * One side's three sources, drawn as the triangle they are.
 *
 * Two sources can say the figures differ. Three can say which of them is wrong,
 * because when two agree and one does not, the odd one out is where the error
 * is. The shape carries that at a glance in a way a list of comparisons does
 * not: a solid edge is a comparison that was drawn, a dashed one is a
 * comparison waiting on a document, and a triangle with two dashed sides is a
 * screen that can report a difference but not place it.
 *
 * A missing source is drawn, never omitted. An absent third point that simply
 * is not there reads as a two-source reconciliation being all there is - and an
 * auditor has no reason to doubt a comparison they cannot see is missing.
 */

/** Where each source sits. The two that pair against each other are the base. */
const POINTS = {
  left: { x: 46, y: 118 },
  right: { x: 214, y: 118 },
  apex: { x: 130, y: 30 },
}

interface Placed {
  key: string
  label: string
  absent: string
  at: { x: number; y: number }
}

export function ThreeWay({ triangle, side }: { triangle: Triangle; side: ReconciliationSide }) {
  const sources = triangle.sources
  if (sources.length < 2) return null

  // The register and the return are the pair that can almost always be drawn,
  // so they take the base and the third source takes the apex.
  const apexKey = sources.find((s) => s.key === 'E_INVOICE')?.key ?? sources[2]?.key
  const base = sources.filter((s) => s.key !== apexKey).slice(0, 2)
  const apex = sources.find((s) => s.key === apexKey)

  const placed: Placed[] = [
    ...base.map((s, index) => ({
      key: s.key,
      label: s.label,
      absent: s.absent,
      at: index === 0 ? POINTS.left : POINTS.right,
    })),
    ...(apex ? [{ key: apex.key, label: apex.label, absent: apex.absent, at: POINTS.apex }] : []),
  ]
  const at = (key: string) => placed.find((p) => p.key === key)?.at

  return (
    <div className="flex flex-wrap items-center gap-6">
      <svg
        viewBox="0 0 260 150"
        className="h-[150px] w-[260px] shrink-0"
        role="img"
        aria-label={triangle.reading}
      >
        {triangle.legs.map((leg) => {
          const from = at(leg.left)
          const to = at(leg.right)
          if (!from || !to) return null
          const blocked = Boolean(leg.blocked)
          const gap = leg.vatDifference === null ? null : Number(leg.vatDifference)
          const settled = gap !== null && Math.abs(gap) < 1
          const stroke = blocked
            ? 'var(--color-slate-300, #cbd5e1)'
            : settled
              ? 'var(--color-brand-500, #16a34a)'
              : 'var(--color-rose-500, #f43f5e)'
          return (
            <g key={`${leg.left}-${leg.right}`}>
              <line
                x1={from.x} y1={from.y} x2={to.x} y2={to.y}
                stroke={stroke}
                strokeWidth={blocked ? 2 : 2.5}
                strokeDasharray={blocked ? '5 4' : undefined}
              />
              {/* The difference sits on the edge it belongs to, so which pair
                  disagrees is read from the picture rather than a legend. */}
              {!blocked && gap !== null && !settled ? (
                <text
                  x={(from.x + to.x) / 2}
                  y={(from.y + to.y) / 2 - 6}
                  textAnchor="middle"
                  className="fill-rose-700 text-[10px] font-semibold"
                >
                  {sar(String(Math.abs(gap)))}
                </text>
              ) : null}
            </g>
          )
        })}

        {placed.map((point) => {
          const odd = triangle.oddOneOut === point.key
          return (
            <g key={point.key}>
              <circle
                cx={point.at.x}
                cy={point.at.y}
                r={odd ? 9 : 7}
                fill={point.absent ? 'var(--color-white, #fff)' : 'var(--color-brand-600, #16a34a)'}
                stroke={
                  point.absent
                    ? 'var(--color-amber-400, #fbbf24)'
                    : odd
                      ? 'var(--color-rose-600, #e11d48)'
                      : 'transparent'
                }
                strokeWidth="2"
                strokeDasharray={point.absent ? '3 3' : undefined}
              />
              <text
                x={point.at.x}
                y={point.at.y === POINTS.apex.y ? point.at.y - 14 : point.at.y + 20}
                textAnchor="middle"
                className={point.absent ? 'fill-amber-700 text-[10px]' : 'fill-slate-500 text-[10px]'}
              >
                {short(point.label)}
              </text>
            </g>
          )
        })}
      </svg>

      <div className="min-w-0 flex-1 space-y-2">
        <p className="text-xs leading-relaxed text-slate-600">{triangle.reading}</p>
        {triangle.legs.map((leg) => (
          <p key={`${leg.left}-${leg.right}`} className="text-[11px] text-slate-500">
            <span className={leg.blocked ? 'text-slate-400' : 'font-medium text-slate-700'}>
              {leg.label}
            </span>
            {leg.blocked ? (
              <span className="text-amber-700"> — not drawn: {leg.blocked}</span>
            ) : (
              <span> — {leg.meaning}</span>
            )}
          </p>
        ))}
        {side.verdict.direction !== 'AGREES' && triangle.oddOneOut === null ? (
          <p className="text-[11px] text-amber-800">
            With all three sources the odd one out could be named. On two, the difference is
            reported but not placed.
          </p>
        ) : null}
      </div>
    </div>
  )
}

/** "The taxpayer's register" is a sentence; a node needs a word. */
function short(label: string): string {
  if (/register/i.test(label)) return 'Register'
  if (/return/i.test(label)) return 'Return'
  if (/invoice/i.test(label)) return 'e-Invoices'
  return label
}

/**
 * What accounts for the difference, and the transactions behind it.
 *
 * A gap of one invoice and a gap of four hundred small variances are the same
 * number and different audits: one is answered by asking for a document, the
 * other by questioning how the register is kept. The sentence says which; the
 * rows are there when they are few enough to name.
 */
export function Attribution({ side }: { side: ReconciliationSide }) {
  const found = side.attribution
  if (!found) return null

  return (
    <div
      className={`rounded-lg border px-4 py-3 ${
        found.closesGap ? 'border-brand-200 bg-brand-50/60' : 'border-slate-200 bg-slate-50'
      }`}
    >
      <p className="text-xs font-semibold text-slate-900">
        {found.closesGap ? 'What accounts for it' : 'Nothing accounts for it'}
      </p>
      <p className="mt-0.5 text-xs leading-relaxed text-slate-700">{found.reading}</p>

      {found.contributors.length > 0 ? (
        <ul className="mt-2 space-y-1">
          {found.contributors.map((row) => (
            <li key={row.reference} className="flex items-baseline justify-between gap-3 text-[11px]">
              <span className="min-w-0 truncate text-slate-600">
                <span className="font-medium text-slate-800">{row.reference}</span>
                {row.invoiceDate ? ` · ${row.invoiceDate}` : ''}
                {row.counterparty ? ` · ${row.counterparty}` : ''}
              </span>
              {row.vat ? (
                <span className="shrink-0 font-mono tabular-nums text-slate-700">
                  {sar(row.vat)}
                </span>
              ) : null}
            </li>
          ))}
          {found.count > found.contributors.length ? (
            <li className="text-[11px] text-slate-400">
              and {found.count - found.contributors.length} more
            </li>
          ) : null}
        </ul>
      ) : null}
    </div>
  )
}

/**
 * Which of the four questions this side is, as a position rather than a word.
 *
 * The same 2x2 the engine already reasons about. Seeing where a side sits says
 * what to ask next: a rate question is asked of the rate applied, a population
 * question is asked for the missing documents, and they are not the same
 * conversation with the taxpayer.
 */
export function QuestionGrid({ question }: { question: string }) {
  if (question === 'NET' || !question) return null
  const cells = [
    { key: 'RECONCILED', label: 'reconciled', row: 0, col: 0 },
    { key: 'RATE', label: 'rate', row: 0, col: 1 },
    { key: 'CLASSIFICATION', label: 'classification', row: 1, col: 0 },
    { key: 'POPULATION', label: 'population', row: 1, col: 1 },
  ]

  return (
    <div className="shrink-0">
      <div className="grid grid-cols-[auto_1fr_1fr] gap-[3px] text-[10px]">
        <span />
        <span className="text-center text-slate-400">tax agrees</span>
        <span className="text-center text-slate-400">tax differs</span>
        {[0, 1].map((row) => (
          <>
            <span key={`label-${row}`} className="self-center pr-1 text-right text-slate-400">
              base {row === 0 ? 'agrees' : 'differs'}
            </span>
            {cells
              .filter((cell) => cell.row === row)
              .map((cell) => {
                const active = cell.key === question
                return (
                  <span
                    key={cell.key}
                    className={`rounded px-2 py-1 text-center ${
                      active
                        ? cell.key === 'POPULATION'
                          ? 'bg-rose-100 font-bold text-rose-700'
                          : cell.key === 'RECONCILED'
                            ? 'bg-brand-100 font-bold text-brand-700'
                            : 'bg-amber-100 font-bold text-amber-800'
                        : 'bg-slate-50 text-slate-400'
                    }`}
                  >
                    {cell.label}
                  </span>
                )
              })}
          </>
        ))}
      </div>
    </div>
  )
}
