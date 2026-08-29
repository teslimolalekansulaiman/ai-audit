import type { ReactNode } from 'react'
import { humanise } from '../../investigation/display'

export function Chip({ label, tone, title }: { label: string; tone: string; title?: string }) {
  return (
    <span
      title={title}
      className={`inline-flex items-center rounded-full px-2 py-0.5 text-[11px] font-medium whitespace-nowrap ring-1 ring-inset ${tone}`}
    >
      {label}
    </span>
  )
}

export function Panel({
  title,
  subtitle,
  action,
  children,
}: {
  title: string
  subtitle?: ReactNode
  action?: ReactNode
  children: ReactNode
}) {
  return (
    <section className="overflow-hidden rounded-xl border border-slate-200 bg-white">
      <header className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-200 bg-slate-50/70 px-5 py-3">
        <div className="min-w-0">
          <h3 className="text-sm font-semibold text-slate-900">{title}</h3>
          {/* A div, not a p: the prop is a ReactNode and callers pass whole
              status lines into it. A p silently produces invalid markup the
              moment one of them contains a block. */}
          {subtitle ? <div className="mt-0.5 text-xs text-slate-500">{subtitle}</div> : null}
        </div>
        {action}
      </header>
      {children}
    </section>
  )
}

/** A figure that reads as a figure: tabular, right-aligned, em dash when absent. */
export function Figure({ value, className = '' }: { value: string; className?: string }) {
  return (
    <span className={`font-mono text-sm tabular-nums ${value === '—' ? 'text-slate-400' : ''} ${className}`}>
      {value}
    </span>
  )
}

export function EmptyState({ title, message, action }: { title: string; message: string; action?: ReactNode }) {
  return (
    <div className="rounded-xl border border-slate-200 bg-white px-6 py-12 text-center">
      <p className="text-sm font-medium text-slate-700">{title}</p>
      <p className="mx-auto mt-1 max-w-md text-sm text-slate-500">{message}</p>
      {action ? <div className="mt-4">{action}</div> : null}
    </div>
  )
}

/** Standing caveats that must sit beside the numbers, not in a footnote. */
export function Notice({ children, tone = 'info' }: { children: ReactNode; tone?: 'info' | 'warn' }) {
  const styles =
    tone === 'warn'
      ? 'border-amber-200 bg-amber-50 text-amber-900'
      : 'border-slate-200 bg-slate-50 text-slate-600'
  return <p className={`rounded-lg border px-4 py-2.5 text-xs leading-relaxed ${styles}`}>{children}</p>
}

export function KeyValue({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="grid grid-cols-[minmax(0,150px)_1fr] gap-4 px-5 py-2.5">
      <dt className="text-xs text-slate-500">{label}</dt>
      <dd className="min-w-0 text-sm text-slate-800">{children}</dd>
    </div>
  )
}

export function TransitionChip({ transition, tone }: { transition: string; tone: string }) {
  return <Chip label={humanise(transition)} tone={tone} />
}

/**
 * Agents ask for JSON, so a narrative usually arrives as an object rather than
 * prose. Rendered as labelled lines instead of a raw blob, and left as-is when
 * the model answered in plain text.
 */
export function ModelText({ content }: { content: string }) {
  let parsed: unknown
  try {
    parsed = JSON.parse(content)
  } catch {
    parsed = null
  }

  if (parsed === null || typeof parsed !== 'object' || Array.isArray(parsed)) {
    return <p className="text-xs whitespace-pre-wrap text-slate-700">{content}</p>
  }

  return (
    <dl className="space-y-1.5 text-xs">
      {Object.entries(parsed as Record<string, unknown>).map(([key, value]) => (
        <div key={key} className="flex gap-2">
          <dt className="w-32 shrink-0 text-slate-500">{humanise(key)}</dt>
          <dd className="min-w-0 flex-1 break-words text-slate-700">
            {typeof value === 'object' && value !== null ? JSON.stringify(value) : String(value)}
          </dd>
        </div>
      ))}
    </dl>
  )
}
