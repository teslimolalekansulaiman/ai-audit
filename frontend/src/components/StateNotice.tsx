/** Panel used for the loading, empty and error states of the case list. */

interface StateNoticeProps {
  tone: 'loading' | 'error' | 'empty'
  title: string
  message: string
  action?: { label: string; onClick: () => void }
}

const TONES = {
  loading: 'border-slate-200 bg-white text-slate-700',
  error: 'border-rose-200 bg-rose-50 text-rose-800',
  empty: 'border-slate-200 bg-white text-slate-700',
} as const

export function StateNotice({ tone, title, message, action }: StateNoticeProps) {
  return (
    <div className={`rounded-xl border px-6 py-14 text-center ${TONES[tone]}`} role={tone === 'error' ? 'alert' : undefined}>
      {tone === 'loading' ? (
        <span
          className="mx-auto mb-3 block h-6 w-6 animate-spin rounded-full border-2 border-slate-300 border-t-brand-600"
          aria-hidden="true"
        />
      ) : null}
      <p className="text-sm font-semibold">{title}</p>
      <p className="mt-1 text-sm whitespace-pre-line opacity-80">{message}</p>
      {action ? (
        <button type="button" onClick={action.onClick} className="btn-secondary mt-4">
          {action.label}
        </button>
      ) : null}
    </div>
  )
}
