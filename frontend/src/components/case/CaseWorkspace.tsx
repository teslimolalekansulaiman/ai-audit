import { CASE_TABS, type CaseTabKey } from '../../navigation'
import type { AuditCase } from '../../types'
import { StatusBadge } from '../StatusBadge'
import { AssessmentsTab } from './AssessmentsTab'
import { DetailsTab } from './DetailsTab'
import { DocumentsTab } from './DocumentsTab'
import { StatusTab } from './StatusTab'

interface CaseWorkspaceProps {
  auditCase: AuditCase
  tab: CaseTabKey
  onSelectTab: (tab: CaseTabKey) => void
  onCaseChanged: (updated: AuditCase) => void
}

export function CaseWorkspace({ auditCase, tab, onSelectTab, onCaseChanged }: CaseWorkspaceProps) {
  return (
    <div className="mx-auto w-full max-w-[1200px] px-6 py-8 lg:px-8">
      <header className="flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0">
          <p className="font-mono text-xs font-semibold text-brand-700">{auditCase.caseNumber}</p>
          <h1 className="mt-1 truncate text-2xl font-semibold tracking-tight text-slate-900">
            {auditCase.taxpayer.name}
          </h1>
          <p className="mt-1 text-sm text-slate-500">
            {auditCase.taxType} desk audit · tax period {auditCase.taxPeriodFrom} to {auditCase.taxPeriodTo}
          </p>
        </div>
        <StatusBadge status={auditCase.status} label={auditCase.statusLabel} />
      </header>

      {/* Mirrors the sidebar sub-tabs, so the case reads the same from either. */}
      <div className="mt-6 border-b border-slate-200">
        <nav className="-mb-px flex flex-wrap gap-1" aria-label="Case sections">
          {CASE_TABS.map((item) => (
            <button
              key={item.key}
              type="button"
              onClick={() => onSelectTab(item.key)}
              aria-current={tab === item.key ? 'page' : undefined}
              className={`border-b-2 px-3 py-2 text-sm font-medium transition ${
                tab === item.key
                  ? 'border-brand-600 text-brand-700'
                  : 'border-transparent text-slate-500 hover:border-slate-300 hover:text-slate-700'
              }`}
            >
              {item.label}
            </button>
          ))}
        </nav>
      </div>

      <div className="mt-6">
        {tab === 'documents' ? <DocumentsTab auditCase={auditCase} /> : null}
        {tab === 'details' ? <DetailsTab auditCase={auditCase} /> : null}
        {tab === 'status' ? <StatusTab auditCase={auditCase} onCaseChanged={onCaseChanged} /> : null}
        {tab === 'assessments' ? <AssessmentsTab auditCase={auditCase} /> : null}
      </div>
    </div>
  )
}
