import { useMemo, useState } from 'react'
import { useReference } from '../context/reference'
import { normaliseDigits } from '../lib/ksa'
import type { Auditor, AuditCase, CaseStatus } from '../types'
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
  /** The case whose deletion is being confirmed; nothing is removed until it is. */
  const [removing, setRemoving] = useState<AuditCase | null>(null)

  const filtered = useMemo(() => {
    const needle = query.trim().toLowerCase()
    const digits = normaliseDigits(query)
    return cases.filter((auditCase) => {
      if (status !== ALL_STATUSES && auditCase.status !== status) return false
      if (!needle) return true
      return (
        auditCase.taxpayer.name.toLowerCase().includes(needle) ||
        auditCase.caseNumber.toLowerCase().includes(needle) ||
        (digits.length > 0 &&
          (auditCase.taxpayer.tin.includes(digits) || auditCase.taxpayer.vatNumber.includes(digits)))
      )
    })
  }, [cases, query, status])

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
          aria-label="Filter by status"
          className="field-input w-auto min-w-[210px]"
        >
          <option value={ALL_STATUSES}>All statuses</option>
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
