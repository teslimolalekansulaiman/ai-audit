import { sar } from '../../investigation/display'
import type { Split } from '../../investigation/types'
import { DASH, STROKE, toneOf } from './edgeTone'

/**
 * One population divided into parts, drawn as the fork it is.
 *
 * The triangle beside this answers "which of three sources is the odd one out".
 * This answers a different question, and the reconciliation tab had no picture
 * for it: one document divides into parts, and each part answers to a different
 * part of another document.
 *
 * The import regimes are the standing case. The return holds two boxes for
 * imports and the register holds one population; which box a declaration
 * belongs to is settled by whether the border collected tax on it. Read as two
 * separate comparisons, a shortfall on one box beside an excess on the other
 * looks like two unrelated differences. Read as a fork — which is what they are,
 * because the parts add to a fixed whole — they are one movement of value
 * between two boxes, and that is a different question to put to the taxpayer.
 *
 * The parts are never summed here. Each edge carries the residual the round
 * computed for it, and whether they offset is the reading beside the picture
 * rather than a figure this component produces.
 */

/** The whole on the left, its counterpart on the right, the parts bowing
 *  between them. Two parts bow either side of the centre line; a third and
 *  beyond fan out from it. */
const WHOLE = { x: 44, y: 76 }
const COUNTERPART = { x: 216, y: 76 }

function bow(index: number, count: number): number {
  if (count === 1) return WHOLE.y
  const spread = 40
  return WHOLE.y - spread + (index * (spread * 2)) / (count - 1)
}

export function SplitShape({ split }: { split: Split }) {
  const parts = split.parts
  if (parts.length === 0) return null

  return (
    <div className="flex flex-wrap items-start gap-6">
      <svg
        viewBox="0 0 260 152"
        className="h-[152px] w-[260px] shrink-0"
        role="img"
        aria-label={`${split.label}: ${split.reading}`}
      >
        {parts.map((part, index) => {
          const tone = toneOf(part.leg)
          const mid = bow(index, parts.length)
          return (
            <path
              key={part.name}
              d={`M ${WHOLE.x + 16} ${WHOLE.y} Q 130 ${mid} ${COUNTERPART.x - 16} ${COUNTERPART.y}`}
              fill="none"
              stroke={STROKE[tone]}
              strokeWidth={1.75}
              strokeDasharray={DASH[tone]}
              strokeLinecap="round"
            />
          )
        })}

        {/* The figure each part carries, on the edge that carries it. A part
            that could not be drawn says so instead of showing a blank. */}
        {parts.map((part, index) => {
          const mid = bow(index, parts.length)
          // The quadratic's midpoint, which is where the label belongs rather
          // than on the straight line between the two endpoints.
          const y = (WHOLE.y + COUNTERPART.y) / 4 + mid / 2
          return (
            <text
              key={part.name}
              x={130}
              y={y + (mid < WHOLE.y ? -5 : 13)}
              textAnchor="middle"
              className="fill-slate-600"
              style={{ fontSize: 8.5 }}
            >
              {part.leg.difference !== null
                ? sar(part.leg.difference)
                : part.leg.held
                  ? 'held'
                  : 'waiting'}
            </text>
          )
        })}

        <Node at={WHOLE} label={split.whole.label} source={split.whole} anchor="start" />
        <Node at={COUNTERPART} label={split.counterpart.label} source={split.counterpart} anchor="end" />
      </svg>

      <div className="min-w-[200px] flex-1 space-y-2">
        <p className="text-xs leading-relaxed text-slate-600">{split.reading}</p>

        <ul className="space-y-1">
          {parts.map((part) => (
            <li key={part.name} className="flex items-baseline justify-between gap-3 text-[11px]">
              <span className="flex items-baseline gap-1.5 text-slate-600">
                <span
                  className="inline-block h-1.5 w-1.5 shrink-0 rounded-full"
                  style={{ background: STROKE[toneOf(part.leg)] }}
                  aria-hidden="true"
                />
                {part.name}
              </span>
              <span className="shrink-0 font-medium tabular-nums text-slate-700">
                {part.leg.difference !== null
                  ? sar(part.leg.difference)
                  : part.leg.held || part.leg.blocked || '—'}
              </span>
            </li>
          ))}
        </ul>

        {/* Said once, beneath the parts, because it is the property that makes
            this a fork rather than two comparisons that happen to share a file. */}
        {split.sumsTo ? (
          <p className="border-t border-slate-100 pt-2 text-[11px] leading-relaxed text-slate-500">
            {split.sumsTo}
          </p>
        ) : null}
      </div>
    </div>
  )
}

/** One end of the fork. A source that is absent or unusable is drawn, never
 *  omitted — a comparison an auditor cannot see is missing reads as a clean
 *  result they have no reason to doubt. */
function Node({
  at, label, source, anchor,
}: {
  at: { x: number; y: number }
  label: string
  source: { absent: string; unusable: string }
  anchor: 'start' | 'end'
}) {
  const missing = Boolean(source.absent)
  const unusable = Boolean(source.unusable)
  return (
    <g>
      <circle
        cx={at.x}
        cy={at.y}
        r={7}
        fill={missing ? 'transparent' : unusable ? 'var(--color-violet-100, #d2e0ec)' : 'white'}
        stroke={
          missing
            ? STROKE.blocked
            : unusable
              ? STROKE.held
              : 'var(--color-slate-400, #8d97a8)'
        }
        strokeWidth={1.5}
        strokeDasharray={missing ? '3 3' : undefined}
      />
      <text
        x={anchor === 'start' ? at.x - 10 : at.x + 10}
        y={at.y + 3.5}
        textAnchor={anchor === 'start' ? 'end' : 'start'}
        className={missing ? 'fill-slate-400' : 'fill-slate-700'}
        style={{ fontSize: 8.5, fontWeight: 500 }}
      >
        {label}
      </text>
    </g>
  )
}
