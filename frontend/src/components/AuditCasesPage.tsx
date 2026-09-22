import { useMemo, useState } from 'react'
import { useReference } from '../context/reference'
import { normaliseDigits } from '../lib/ksa'
import {
  ACTIONABLE_RESPONSE_STATES,
  type Auditor,
  type AuditCase,
  type CaseStatus,
  type ResponseState,
} from '../types'
import { CaseTable } from './CaseTable'
import { DeleteCaseModal } from './DeleteCaseModal'
import { PlusIcon, SearchIcon } from './Icons'
import { SignedInAs } from './SignedInAs'
import { StateNotice } from './StateNotice'

interface AuditCasesPageProps {
  cases: AuditCase[]
  isLoading: boolean
  error: string | null
  onReload: () => void
  onCreateCase: () => void
  onOpenCase: (caseId: string) => void
  /** Whose caseload this is. The list holds their cases and nobody else's. */
  officer: Auditor
  onSelectOfficer: (officer: Auditor) => void
}

const ALL_STATUSES = 'all'

/**
 * The counts above the table, and what each one selects.
 *
 * An audit manager's first question is "what needs me today", and that is a
 * number rather than a scroll. Every chip is a predicate over the response
 * clock, because none of it is stored: the state is derived on every read.
 */
const CHIPS: { key: string; label: string; dot: string; match: (state: ResponseState) => boolean }[] = [
  {
    key: 'action',
    label: 'Needs action',
    dot: 'bg-slate-900',
    match: (state) => ACTIONABLE_RESPONSE_STATES.includes(state),
  },
  {
    key: 'reminder',
    label: 'Reminder due',
    dot: 'bg-amber-500',
    match: (state) => state === 'FIRST_REMINDER_DUE' || state === 'SECOND_REMINDER_DUE',
  },
  {
    key: 'decision',
    label: 'Decision due',
    dot: 'bg-rose-700',
    match: (state) => state === 'DECISION_DUE',
  },
  {
    key: 'partial',
    label: 'Partial response',
    dot: 'bg-sky-500',
    match: (state) => state === 'PARTIAL',
  },
  {
    // Not a job about the taxpayer - a gap in our own record, and one somebody
    // has to fill in before the clock can say anything at all.
    key: 'stopped',
    label: 'Clock not running',
    dot: 'bg-violet-500',
    match: (state) => state === 'SENT_DATE_UNKNOWN',
  },
]

export function AuditCasesPage({
  cases,
  isLoading,
  error,
  onReload,
  onCreateCase,
  onOpenCase,
  officer,
  onSelectOfficer,
}: AuditCasesPageProps) {
  const { statuses, roster } = useReference()
  const [query, setQuery] = useState('')
  const [status, setStatus] = useState<CaseStatus | typeof ALL_STATUSES>(ALL_STATUSES)
  const [chip, setChip] = useState<string | null>(null)
  /** The case whose deletion is being confirmed; nothing is removed until it is. */
  const [removing, setRemoving] = useState<AuditCase | null>(null)

  const counts = useMemo(() => {
    const tally: Record<string, number> = {}
    for (const entry of CHIPS) {
      tally[entry.key] = cases.filter((one) => one.response && entry.match(one.response.state)).length
    }
    return tally
  }, [cases])

  const filtered = useMemo(() => {
    const needle = query.trim().toLowerCase()
    const digits = normaliseDigits(query)
    const selected = CHIPS.find((entry) => entry.key === chip)
    return cases.filter((auditCase) => {
      if (status !== ALL_STATUSES && auditCase.status !== status) return false
      // A case with no clock never matches a response filter. There is nothing
      // to be on time for, so it is neither due nor waiting.
      if (selected && !(auditCase.response && selected.match(auditCase.response.state))) return false
      if (!needle) return true
      return (
        auditCase.taxpayer.name.toLowerCase().includes(needle) ||
        auditCase.caseNumber.toLowerCase().includes(needle) ||
        (digits.length > 0 &&
          (auditCase.taxpayer.tin.includes(digits) || auditCase.taxpayer.vatNumber.includes(digits)))
      )
    })
  }, [cases, query, status, chip])

  return (
    <div className="mx-auto w-full max-w-[1400px] px-6 py-8 lg:px-8">
      <header className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight text-slate-900">Audit Cases</h1>
          <p className="mt-1 text-sm text-slate-500">
            Assigned to {officer.name}
            {officer.caseloadLabel ? ` · ${officer.caseloadLabel.toLowerCase()}` : ''}, and their
            position in the audit workflow.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <button type="button" onClick={onCreateCase} className="btn-primary">
            <PlusIcon />
            Create case
          </button>
          <SignedInAs current={officer} officers={roster.officers} onSelect={onSelectOfficer} />
        </div>
      </header>

      <div className="mt-6 flex flex-wrap items-center gap-3">
        <div className="relative min-w-[260px] flex-1">
          <SearchIcon className="pointer-events-none absolute top-1/2 left-3 h-4 w-4 -translate-y-1/2 text-slate-400" />
          <input
            type="search"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="Search by company, case number, TIN or VAT number"
            aria-label="Search audit cases"
            className="field-input pl-9"
          />
        </div>

        <select
          value={status}
          onChange={(event) => setStatus(event.target.value as CaseStatus | typeof ALL_STATUSES)}
          aria-label="Filter by stage"
          className="field-input w-auto min-w-[210px]"
        >
          <option value={ALL_STATUSES}>All stages</option>
          {statuses.map((option) => (
            <option key={option.value} value={option.value}>
              {option.label}
            </option>
          ))}
        </select>

        <p className="text-sm whitespace-nowrap text-slate-500">
          {filtered.length === cases.length
            ? `${cases.length} ${cases.length === 1 ? 'case' : 'cases'}`
            : `${filtered.length} of ${cases.length} cases`}
        </p>
      </div>

      <div className="mt-3 flex flex-wrap gap-2">
        {CHIPS.map((entry) => {
          const total = counts[entry.key] ?? 0
          const on = chip === entry.key
          return (
            <button
              key={entry.key}
              type="button"
              // Pressed twice, it clears - so a chip that filters everything
              // away is never a dead end.
              onClick={() => setChip(on ? null : entry.key)}
              aria-pressed={on}
              className={`inline-flex items-center gap-2 rounded-full border px-3 py-1.5 text-xs font-semibold transition ${
                on
                  ? 'border-slate-900 bg-slate-900 text-white'
                  : 'border-slate-200 bg-white text-slate-600 hover:border-slate-300'
              } ${total === 0 && !on ? 'opacity-50' : ''}`}
            >
              <span className={`h-1.5 w-1.5 rounded-full ${on ? 'bg-white' : entry.dot}`} />
              {entry.label}
              <span className="font-mono tabular-nums">{total}</span>
            </button>
          )
        })}
      </div>

      <div className="mt-4">
        {error ? (
          <StateNotice
            tone="error"
            title="Could not load audit cases"
            message={error}
            action={{ label: 'Retry', onClick: onReload }}
          />
        ) : isLoading ? (
          <StateNotice tone="loading" title="Loading audit cases" message="Fetching cases from the API." />
        ) : (
          <CaseTable cases={filtered} onOpenCase={onOpenCase} onRemoveCase={setRemoving} />
        )}
      </div>

      {removing ? (
        <DeleteCaseModal
          auditCase={removing}
          onDeleted={() => {
            setRemoving(null)
            onReload()
          }}
          onClose={() => setRemoving(null)}
        />
      ) : null}
    </div>
  )
}
