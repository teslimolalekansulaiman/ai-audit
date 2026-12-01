import { useMemo, useState } from 'react'
import { useReference } from '../context/reference'
import { formatDate, formatDayCount } from '../lib/dates'
import { formatTin, formatVatNumber } from '../lib/ksa'
import type { AuditCase, ResponseState } from '../types'
import { SortIcon, TrashIcon } from './Icons'
import { ResponseBadge, SizeBadge, StatusBadge } from './StatusBadge'

type SortKey = 'caseNumber' | 'name' | 'status' | 'response' | 'createdAt' | 'lastStatusUpdateAt' | 'age'
type SortDirection = 'asc' | 'desc'

interface Column {
  key: SortKey | null
  label: string
  /** Share of the table width; the layout is fixed so long values truncate. */
  width: string
  /** Right-aligns numeric columns. */
  numeric?: boolean
}

// Two columns where there was one, because the old Status column was doing two
// jobs and could only do one of them honestly. Stage says where the audit has
// got to and only moves forward; Response says whether the taxpayer has
// answered, moves both ways, and can be live at any stage.
const COLUMNS: Column[] = [
  { key: 'caseNumber', label: 'Case no.', width: '7.5%' },
  { key: 'name', label: 'Company', width: '19.5%' },
  { key: null, label: 'TIN', width: '7.5%' },
  { key: null, label: 'VAT reg. no.', width: '11%' },
  { key: 'status', label: 'Stage', width: '14%' },
  { key: 'response', label: 'Response', width: '16%' },
  { key: 'createdAt', label: 'Created', width: '7.5%' },
  { key: 'lastStatusUpdateAt', label: 'Last update', width: '12%' },
  // Deliberately unlabelled. A heading over one icon reads as a column of
  // data, and what is under it is an action on the row beside it.
  { key: null, label: '', width: '5%' },
]

/**
 * Sort position for a response state, quietest first.
 *
 * Mirrors the order the server ranks by, so sorting the column and reading the
 * headline the server picked cannot disagree about which case is worse. A case
 * with no clock sorts below everything: there is nothing to be on time for.
 */
const RESPONSE_RANK: Record<ResponseState, number> = {
  NONE: 0,
  RECEIVED: 1,
  NON_RESPONSE_RECORDED: 2,
  SENT_DATE_UNKNOWN: 3,
  AWAITING: 4,
  PARTIAL: 5,
  RUNG_SENT: 6,
  RUNG_DUE: 7,
  DECISION_DUE: 8,
}

function sortValue(auditCase: AuditCase, key: SortKey): string | number {
  switch (key) {
    case 'caseNumber':
      return auditCase.caseNumber
    case 'name':
      return auditCase.taxpayer.name.toLowerCase()
    case 'status':
      return auditCase.statusLabel
    case 'response':
      // Rung first, then how long they have waited - so two cases on the same
      // rung are split by the one that has been waiting longer, which is the
      // one an auditor should see first.
      return auditCase.response
        ? // The rung breaks the tie inside a state, the way the backend's own
          // ordering does: two cases are both RUNG_DUE and are not the same job
          // when one waits on a gentle reminder and the other on a letter to
          // the chief executive.
          RESPONSE_RANK[auditCase.response.state] * 1000000 +
          (auditCase.response.rung ?? 0) * 100000 +
          (auditCase.response.days ?? 0)
        : -1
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
  // The response clock rather than days-since-update: that one counts the
  // auditor's inactivity, and this one counts the taxpayer's.
  const [sortKey, setSortKey] = useState<SortKey>('response')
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
        <table className="w-full min-w-[1090px] table-fixed border-collapse text-left text-sm">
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
                    <StatusBadge status={auditCase.status} label={auditCase.statusLabel} wrap />
                  </td>
                  <td className="px-3 py-3">
                    <ResponseBadge clock={auditCase.response} />
                  </td>
                  <td className="px-3 py-3 whitespace-nowrap text-slate-600">{formatDate(auditCase.createdAt)}</td>
                  <td className="px-3 py-3 whitespace-nowrap text-slate-600">
                    {formatDate(auditCase.lastStatusUpdateAt)}
                    {/* Days-since-update folded in rather than given a ninth
                        column, keeping its existing tone. A different clock
                        from the Response one: this counts our silence. */}
                    <span
                      className={`ml-1.5 inline-flex rounded px-1.5 py-0.5 font-mono text-[10px] font-semibold tabular-nums ring-1 ring-inset ${ageTone(age)}`}
                      title={`${formatDayCount(age)} since the status last changed.`}
                    >
                      {age}d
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
