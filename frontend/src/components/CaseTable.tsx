import { useMemo, useState } from 'react'
import { useReference } from '../context/reference'
import { formatDate, formatDayCount } from '../lib/dates'
import { formatTin, formatVatNumber } from '../lib/ksa'
import type { AuditCase } from '../types'
import { SortIcon, TrashIcon } from './Icons'
import { SizeBadge, StatusBadge } from './StatusBadge'

type SortKey = 'caseNumber' | 'name' | 'status' | 'createdAt' | 'lastStatusUpdateAt' | 'age'
type SortDirection = 'asc' | 'desc'

interface Column {
  key: SortKey | null
  label: string
  /** Share of the table width; the layout is fixed so long values truncate. */
  width: string
  /** Right-aligns numeric columns. */
  numeric?: boolean
}

const COLUMNS: Column[] = [
  { key: 'caseNumber', label: 'Case number', width: '10%' },
  { key: 'name', label: 'Company name', width: '22%' },
  { key: null, label: 'TIN', width: '10%' },
  { key: null, label: 'VAT registration no.', width: '13%' },
  { key: 'status', label: 'Status', width: '15%' },
  { key: 'createdAt', label: 'Created', width: '9%' },
  { key: 'lastStatusUpdateAt', label: 'Last status update', width: '9%' },
  { key: 'age', label: 'Days since update', width: '8%', numeric: true },
  // Deliberately unlabelled. A heading over one icon reads as a column of
  // data, and what is under it is an action on the row beside it.
  { key: null, label: '', width: '4%' },
]

function sortValue(auditCase: AuditCase, key: SortKey): string | number {
  switch (key) {
    case 'caseNumber':
      return auditCase.caseNumber
    case 'name':
      return auditCase.taxpayer.name.toLowerCase()
    case 'status':
      return auditCase.statusLabel
    case 'createdAt':
      return auditCase.createdAt
    case 'lastStatusUpdateAt':
      return auditCase.lastStatusUpdateAt
    case 'age':
      return auditCase.daysSinceStatusUpdate
  }
}

/** Cases untouched for a while are worth flagging to the audit manager. */
function ageTone(days: number): string {
  if (days > 30) return 'bg-rose-50 text-rose-700 ring-rose-200'
  if (days > 14) return 'bg-amber-50 text-amber-800 ring-amber-200'
  return 'bg-slate-100 text-slate-600 ring-slate-200'
}

interface CaseTableProps {
  cases: AuditCase[]
  onOpenCase: (caseId: string) => void
  /** Opens the confirmation; the row is not removed until that comes back. */
  onRemoveCase: (auditCase: AuditCase) => void
}

export function CaseTable({ cases, onOpenCase, onRemoveCase }: CaseTableProps) {
  const { activityByCode, activityLabel } = useReference()
  const [sortKey, setSortKey] = useState<SortKey>('age')
  const [direction, setDirection] = useState<SortDirection>('desc')

  const sorted = useMemo(() => {
    const factor = direction === 'asc' ? 1 : -1
    return [...cases].sort((a, b) => {
      const left = sortValue(a, sortKey)
      const right = sortValue(b, sortKey)
      if (left < right) return -1 * factor
      if (left > right) return 1 * factor
      return a.caseNumber.localeCompare(b.caseNumber)
    })
  }, [cases, sortKey, direction])

  function toggleSort(key: SortKey) {
    if (key === sortKey) {
      setDirection((current) => (current === 'asc' ? 'desc' : 'asc'))
    } else {
      setSortKey(key)
      setDirection(key === 'name' || key === 'caseNumber' ? 'asc' : 'desc')
    }
  }

  if (cases.length === 0) {
    return (
      <div className="rounded-xl border border-slate-200 bg-white px-6 py-16 text-center">
        <p className="text-sm font-medium text-slate-700">No audit cases match your filters.</p>
        <p className="mt-1 text-sm text-slate-500">Adjust the search term or status filter to see more results.</p>
      </div>
    )
  }

  return (
    <div className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
      <div className="overflow-x-auto">
        <table className="w-full min-w-[1180px] table-fixed border-collapse text-left text-sm">
          <colgroup>
            {COLUMNS.map((column) => (
              <col key={column.label} style={{ width: column.width }} />
            ))}
          </colgroup>
          <thead>
            <tr className="border-b border-slate-200 bg-slate-50">
              {COLUMNS.map((column) => {
                const isSorted = column.key !== null && column.key === sortKey
                return (
                  <th
                    key={column.label}
                    scope="col"
                    aria-sort={isSorted ? (direction === 'asc' ? 'ascending' : 'descending') : undefined}
                    className={`px-3 py-3 text-xs font-semibold tracking-wide text-slate-600 uppercase ${
                      column.numeric ? 'text-right' : ''
                    }`}
                  >
                    {column.key === null ? (
                      column.label || <span className="sr-only">Remove case</span>
                    ) : (
                      <button
                        type="button"
                        onClick={() => toggleSort(column.key as SortKey)}
                        className={`inline-flex items-center gap-1.5 rounded transition hover:text-slate-900 ${
                          isSorted ? 'text-slate-900' : ''
                        } ${column.numeric ? 'flex-row-reverse' : ''}`}
                      >
                        {column.label}
                        <SortIcon direction={isSorted ? direction : null} />
                      </button>
                    )}
                  </th>
                )
              })}
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {sorted.map((auditCase) => {
              const age = auditCase.daysSinceStatusUpdate
              const primaryActivity = activityByCode(auditCase.taxpayer.activityCodes[0])
              const extraActivities = auditCase.taxpayer.activityCodes.length - 1
              return (
                <tr
                  key={auditCase.id}
                  onClick={() => onOpenCase(auditCase.id)}
                  className="cursor-pointer transition hover:bg-slate-50/80"
                >
                  <td className="px-3 py-3">
                    {/* The row is clickable; this keeps it reachable by keyboard. */}
                    <button
                      type="button"
                      onClick={(event) => {
                        event.stopPropagation()
                        onOpenCase(auditCase.id)
                      }}
                      className="rounded font-mono text-[11px] font-semibold whitespace-nowrap text-brand-700 hover:underline"
                    >
                      {auditCase.caseNumber}
                    </button>
                  </td>
                  <td className="px-3 py-3">
                    <span className="block truncate font-medium text-slate-900" title={auditCase.taxpayer.name}>
                      {auditCase.taxpayer.name}
                    </span>
                    <span className="mt-0.5 flex items-center gap-1.5">
                      <span
                        className="truncate text-xs text-slate-500"
                        title={auditCase.taxpayer.activityCodes.map(activityLabel).join('\n')}
                      >
                        {primaryActivity ? `${primaryActivity.code} - ${primaryActivity.label}` : 'Activity not set'}
                        {extraActivities > 0 ? ` +${extraActivities} more` : ''}
                      </span>
                      <SizeBadge label={auditCase.taxpayer.sizeLabel} />
                    </span>
                  </td>
                  <td className="px-3 py-3 font-mono text-[11px] whitespace-nowrap text-slate-700">
                    {formatTin(auditCase.taxpayer.tin)}
                  </td>
                  <td className="px-3 py-3 font-mono text-[11px] whitespace-nowrap text-slate-700">
                    {formatVatNumber(auditCase.taxpayer.vatNumber)}
                  </td>
                  <td className="px-3 py-3">
                    <StatusBadge status={auditCase.status} label={auditCase.statusLabel} />
                  </td>
                  <td className="px-3 py-3 whitespace-nowrap text-slate-600">{formatDate(auditCase.createdAt)}</td>
                  <td className="px-3 py-3 whitespace-nowrap text-slate-600">
                    {formatDate(auditCase.lastStatusUpdateAt)}
                  </td>
                  <td className="px-3 py-3 text-right">
                    <span
                      className={`inline-flex rounded-full px-2.5 py-1 text-xs font-semibold whitespace-nowrap ring-1 ring-inset ${ageTone(age)}`}
                    >
                      {formatDayCount(age)}
                    </span>
                  </td>
                  <td className="px-3 py-3 text-right">
                    {/* The row opens the case, so this one has to stop there. */}
                    <button
                      type="button"
                      onClick={(event) => {
                        event.stopPropagation()
                        onRemoveCase(auditCase)
                      }}
                      title={`Delete ${auditCase.caseNumber}`}
                      aria-label={`Delete ${auditCase.caseNumber}`}
                      className="rounded-md p-1.5 text-slate-400 transition hover:bg-rose-50 hover:text-rose-700"
                    >
                      <TrashIcon className="h-4 w-4" />
                    </button>
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
    </div>
  )
}
