import type { AuditCase } from '../types'
import {
  CASE_TABS, DEFAULT_CASE_TAB, INVESTIGATION_TABS, type TabKey, type View,
} from '../navigation'
import {
  CaseFilesIcon, ChevronIcon, CloseIcon, LawBookIcon, RulebookIcon, ShieldIcon,
} from './Icons'

interface SidebarProps {
  view: View
  caseCount: number
  /** Cases the auditor has opened, in the order they were opened. */
  openCases: AuditCase[]
  onShowCases: () => void
  onShowRules: () => void
  onShowRegulations: () => void
  onShowModels: () => void
  onSelectTab: (caseId: string, tab: TabKey) => void
  onCloseCase: (caseId: string) => void
}

/** The open case's tabs, grouped the way the audit itself is organised. */
const TAB_GROUPS = [
  { label: 'Investigation', tabs: INVESTIGATION_TABS },
  { label: 'Case', tabs: CASE_TABS },
] as const

export function Sidebar({
  view,
  caseCount,
  openCases,
  onShowCases,
  onShowRules,
  onShowRegulations,
  onShowModels,
  onSelectTab,
  onCloseCase,
}: SidebarProps) {
  // Narrowed once, so the tab list below can read `tab` safely.
  const activeCase = view.kind === 'case' ? view : null

  return (
    <aside className="flex w-72 shrink-0 flex-col overflow-y-auto border-r border-slate-900 bg-sidebar text-slate-300">
      <div className="flex items-center gap-3 px-5 pt-5 pb-4">
        <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-slate-800 text-brand-400">
          <ShieldIcon />
        </span>
        <span className="leading-tight">
          <span className="block text-sm font-semibold text-white">AI E-Audit</span>
          <span className="block text-xs text-slate-400">VAT Desk Audit Platform</span>
        </span>
      </div>

      <div className="mx-5 border-t border-slate-800" />

      <nav className="flex-1 px-3 py-4" aria-label="Main">
        <p className="px-2 pb-2 text-[11px] font-semibold tracking-wider text-slate-400 uppercase">Workspace</p>
        <button
          type="button"
          onClick={onShowCases}
          aria-current={view.kind === 'cases' ? 'page' : undefined}
          className={`flex w-full items-center gap-3 rounded-lg px-3 py-2.5 text-sm font-medium transition ${
            view.kind === 'cases'
              ? 'bg-sidebar-active font-semibold text-white shadow-[inset_3px_0_0_var(--color-brand-400)]'
              : 'text-slate-300 hover:bg-sidebar-hover hover:text-white'
          }`}
        >
          <CaseFilesIcon className="h-5 w-5 shrink-0" />
          <span className="flex-1 text-left">Audit Cases</span>
          <span
            className={`rounded-full px-2 py-0.5 text-xs font-semibold ${
              view.kind === 'cases' ? 'bg-white/10 text-brand-400' : 'bg-white/10 text-slate-300'
            }`}
          >
            {caseCount}
          </span>
        </button>

        {/* Reference, not a case. Kept beside the case list because it answers
            a question asked before opening one - what does this platform check
            at all - and belongs to no case in particular. */}
        <button
          type="button"
          onClick={onShowRules}
          aria-current={view.kind === 'rules' ? 'page' : undefined}
          className={`mt-1 flex w-full items-center gap-3 rounded-lg px-3 py-2.5 text-sm font-medium transition ${
            view.kind === 'rules'
              ? 'bg-sidebar-active font-semibold text-white shadow-[inset_3px_0_0_var(--color-brand-400)]'
              : 'text-slate-300 hover:bg-sidebar-hover hover:text-white'
          }`}
        >
          <RulebookIcon className="h-5 w-5 shrink-0" />
          <span className="flex-1 text-left">All Rules</span>
        </button>

        {/* The corpus the rules are checked against. Reference in the same
            sense, and likewise open to no case in particular. */}
        <button
          type="button"
          onClick={onShowRegulations}
          aria-current={view.kind === 'regulations' ? 'page' : undefined}
          className={`mt-1 flex w-full items-center gap-3 rounded-lg px-3 py-2.5 text-sm font-medium transition ${
            view.kind === 'regulations'
              ? 'bg-sidebar-active font-semibold text-white shadow-[inset_3px_0_0_var(--color-brand-400)]'
              : 'text-slate-300 hover:bg-sidebar-hover hover:text-white'
          }`}
        >
          <LawBookIcon className="h-5 w-5 shrink-0" />
          <span className="flex-1 text-left">Regulations</span>
        </button>

        {/* Where the models run. Beside the other two because it is the same
            kind of thing - a property of the platform rather than of a case -
            and last because it is the one an auditor never has to open. */}
        <button
          type="button"
          onClick={onShowModels}
          aria-current={view.kind === 'models' ? 'page' : undefined}
          className={`mt-1 flex w-full items-center gap-3 rounded-lg px-3 py-2.5 text-sm font-medium transition ${
            view.kind === 'models'
              ? 'bg-sidebar-active font-semibold text-white shadow-[inset_3px_0_0_var(--color-brand-400)]'
              : 'text-slate-300 hover:bg-sidebar-hover hover:text-white'
          }`}
        >
          <LawBookIcon className="h-5 w-5 shrink-0" />
          <span className="flex-1 text-left">Models</span>
        </button>

        {openCases.length > 0 ? (
          <div className="mt-6">
            <p className="px-2 pb-2 text-[11px] font-semibold tracking-wider text-slate-400 uppercase">
              Open cases
            </p>
            <ul className="space-y-1">
              {openCases.map((auditCase) => {
                const isActive = activeCase?.caseId === auditCase.id
                return (
                  <li key={auditCase.id}>
                    <div
                      className={`group flex items-center gap-1 rounded-lg pr-1 transition ${
                        isActive ? 'bg-white/10 shadow-[inset_3px_0_0_var(--color-brand-400)]' : ''
                      }`}
                    >
                      <button
                        type="button"
                        onClick={() =>
                          onSelectTab(auditCase.id, isActive && activeCase ? activeCase.tab : DEFAULT_CASE_TAB)
                        }
                        className="flex min-w-0 flex-1 items-center gap-2 rounded-lg px-3 py-2 text-left transition hover:bg-sidebar-hover"
                      >
                        <ChevronIcon
                          className={`h-3.5 w-3.5 shrink-0 text-slate-400 transition ${isActive ? '' : '-rotate-90'}`}
                        />
                        <span className="min-w-0">
                          <span className="block font-mono text-xs font-semibold text-brand-400">
                            {auditCase.caseNumber}
                          </span>
                          <span className="block truncate text-[11px] text-slate-300">
                            {auditCase.taxpayer.name}
                          </span>
                        </span>
                      </button>
                      <button
                        type="button"
                        onClick={() => onCloseCase(auditCase.id)}
                        aria-label={`Close ${auditCase.caseNumber}`}
                        className="rounded p-1 text-slate-400 opacity-0 transition group-hover:opacity-100 hover:bg-slate-800 hover:text-white focus-visible:opacity-100"
                      >
                        <CloseIcon className="h-3.5 w-3.5" />
                      </button>
                    </div>

                    {isActive && activeCase ? (
                      <div className="mt-1 mb-2 ml-6 border-l border-slate-800 pl-2">
                        {TAB_GROUPS.map((group) => (
                          <div key={group.label} className="pb-1">
                            <p className="px-3 pt-1 pb-1 text-[10px] font-semibold tracking-wider text-slate-400 uppercase">
                              {group.label}
                            </p>
                            <ul className="space-y-0.5">
                              {group.tabs.map((tab) => (
                                <li key={tab.key}>
                                  <button
                                    type="button"
                                    onClick={() => onSelectTab(auditCase.id, tab.key)}
                                    aria-current={activeCase.tab === tab.key ? 'page' : undefined}
                                    className={`w-full rounded-md px-3 py-1.5 text-left text-[13px] transition ${
                                      activeCase.tab === tab.key
                                        ? 'bg-sidebar-active font-semibold text-brand-400'
                                        : 'text-slate-300 hover:bg-sidebar-hover hover:text-white'
                                    }`}
                                  >
                                    {tab.label}
                                  </button>
                                </li>
                              ))}
                            </ul>
                          </div>
                        ))}
                      </div>
                    ) : null}
                  </li>
                )
              })}
            </ul>
          </div>
        ) : null}
      </nav>

      <div className="border-t border-slate-800 px-5 py-4">
        <p className="text-[11px] text-slate-400">Kingdom of Saudi Arabia</p>
      </div>
    </aside>
  )
}
