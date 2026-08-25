import { CaseFilesIcon, ShieldIcon } from './Icons'

export type NavKey = 'audit-cases'

interface NavItem {
  key: NavKey
  label: string
  icon: typeof CaseFilesIcon
}

/** Single entry for now; adding a section is a matter of extending this list. */
const NAV_ITEMS: NavItem[] = [{ key: 'audit-cases', label: 'Audit Cases', icon: CaseFilesIcon }]

interface SidebarProps {
  active: NavKey
  onSelect: (key: NavKey) => void
  /** Count shown against the Audit Cases entry. */
  caseCount: number
}

export function Sidebar({ active, onSelect, caseCount }: SidebarProps) {
  return (
    <aside className="flex w-64 shrink-0 flex-col bg-sidebar text-slate-300">
      <div className="flex items-center gap-3 px-5 py-5">
        <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-brand-600 text-white">
          <ShieldIcon />
        </span>
        <span className="leading-tight">
          <span className="block text-sm font-semibold text-white">AI E-Audit</span>
          <span className="block text-xs text-slate-400">VAT Desk Audit Platform</span>
        </span>
      </div>

      <div className="mx-5 border-t border-white/10" />

      <nav className="flex-1 px-3 py-4" aria-label="Main">
        <p className="px-2 pb-2 text-[11px] font-semibold tracking-wider text-slate-500 uppercase">Workspace</p>
        <ul className="space-y-1">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon
            const isActive = item.key === active
            return (
              <li key={item.key}>
                <button
                  type="button"
                  onClick={() => onSelect(item.key)}
                  aria-current={isActive ? 'page' : undefined}
                  className={`flex w-full items-center gap-3 rounded-lg px-3 py-2.5 text-sm font-medium transition ${
                    isActive
                      ? 'bg-sidebar-active text-white shadow-sm'
                      : 'text-slate-300 hover:bg-sidebar-hover hover:text-white'
                  }`}
                >
                  <Icon className="h-5 w-5 shrink-0" />
                  <span className="flex-1 text-left">{item.label}</span>
                  <span
                    className={`rounded-full px-2 py-0.5 text-xs font-semibold ${
                      isActive ? 'bg-white/15 text-white' : 'bg-white/10 text-slate-300'
                    }`}
                  >
                    {caseCount}
                  </span>
                </button>
              </li>
            )
          })}
        </ul>
      </nav>

      <div className="border-t border-white/10 px-5 py-4">
        <p className="text-xs text-slate-400">Zakat, Tax and Customs Authority</p>
        <p className="text-[11px] text-slate-500">Kingdom of Saudi Arabia</p>
      </div>
    </aside>
  )
}
