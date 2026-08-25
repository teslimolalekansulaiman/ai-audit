import { CASE_STATUSES, type CaseStatus } from '../types'

/** One palette entry per workflow stage, ordered from intake to reporting. */
const STATUS_STYLES: Record<CaseStatus, string> = {
  CASE_OPENED: 'bg-slate-100 text-slate-700 ring-slate-200',
  INITIAL_ASSESSMENT: 'bg-sky-50 text-sky-700 ring-sky-200',
  AUDITOR_REQUESTED_DOCUMENTS: 'bg-amber-50 text-amber-800 ring-amber-200',
  DOCUMENTS_RECEIVED_ANALYSIS: 'bg-cyan-50 text-cyan-800 ring-cyan-200',
  TECHNICAL_ASSESSMENT: 'bg-violet-50 text-violet-700 ring-violet-200',
  AUDIT_REPORT_CREATION: 'bg-brand-50 text-brand-700 ring-brand-200',
}

interface StatusBadgeProps {
  status: CaseStatus
  label: string
}

export function StatusBadge({ status, label }: StatusBadgeProps) {
  const style = STATUS_STYLES[status] ?? STATUS_STYLES.CASE_OPENED
  const step = CASE_STATUSES.indexOf(status) + 1
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full px-2 py-1 text-[11px] font-medium whitespace-nowrap ring-1 ring-inset ${style}`}
      title={`Stage ${step} of ${CASE_STATUSES.length}`}
    >
      <span className="h-1.5 w-1.5 rounded-full bg-current opacity-70" />
      {label}
    </span>
  )
}

/** Small neutral chip for the taxpayer's enterprise size. */
export function SizeBadge({ label }: { label: string }) {
  return (
    <span className="inline-flex shrink-0 rounded px-1.5 py-0.5 text-[10px] font-semibold tracking-wide text-slate-600 uppercase ring-1 ring-slate-200 ring-inset">
      {label}
    </span>
  )
}
