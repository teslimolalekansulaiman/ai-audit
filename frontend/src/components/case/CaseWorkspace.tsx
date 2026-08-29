import { CASE_TABS, DEFAULT_CASE_TAB, isInvestigationTab, type TabKey } from '../../navigation'
import type { AuditCase } from '../../types'
import { StatusBadge } from '../StatusBadge'
import { InvestigationWorkspace } from '../investigation/InvestigationWorkspace'
import { DetailsTab } from './DetailsTab'
import { StatusTab } from './StatusTab'

interface CaseWorkspaceProps {
  auditCase: AuditCase
  tab: TabKey
  onSelectTab: (tab: TabKey) => void
  onCaseChanged: (updated: AuditCase) => void
}

/**
 * Top level of the case: the investigation, or the case's own context. The
 * investigation owns its eight sub-tabs, so this only switches between the two.
 */
const SECTIONS = [
  { key: 'investigation', label: 'Investigation' },
  ...CASE_TABS.map((entry) => ({ key: entry.key, label: entry.label })),
] as const

export function CaseWorkspace({ auditCase, tab, onSelectTab, onCaseChanged }: CaseWorkspaceProps) {
  const investigating = isInvestigationTab(tab)
  const activeSection = investigating ? 'investigation' : tab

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

      {/* Mirrors the sidebar's two groups, so the case reads the same from either. */}
      <nav className="mt-6 inline-flex rounded-lg bg-slate-100 p-1" aria-label="Case sections">
        {SECTIONS.map((section) => (
          <button
            key={section.key}
            type="button"
            onClick={() => {
              if (section.key !== 'investigation') return onSelectTab(section.key)
              // Already inside the investigation: this pill is the active one,
              // and clicking it used to send the auditor back to Documents from
              // whichever tab they were working on.
              if (!investigating) onSelectTab(DEFAULT_CASE_TAB)
            }}
            aria-current={activeSection === section.key ? 'page' : undefined}
            className={`rounded-md px-3 py-1.5 text-sm font-medium transition ${
              activeSection === section.key
                ? 'bg-white text-slate-900 shadow-sm'
                : 'text-slate-500 hover:text-slate-700'
            }`}
          >
            {section.label}
          </button>
        ))}
      </nav>

      <div className="mt-6">
        {investigating ? (
          <InvestigationWorkspace caseId={auditCase.id} tab={tab} onSelectTab={onSelectTab} />
        ) : tab === 'details' ? (
          <DetailsTab auditCase={auditCase} />
        ) : (
          <StatusTab auditCase={auditCase} onCaseChanged={onCaseChanged} />
        )}
      </div>
    </div>
  )
}
