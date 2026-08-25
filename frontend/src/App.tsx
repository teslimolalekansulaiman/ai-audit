import { useState } from 'react'
import { AuditCasesPage } from './components/AuditCasesPage'
import { NewCaseModal } from './components/NewCaseModal'
import { Sidebar, type NavKey } from './components/Sidebar'
import { StateNotice } from './components/StateNotice'
import { ReferenceProvider } from './context/ReferenceProvider'
import { useCases } from './hooks/useCases'

/** Full-page fallback shown before the reference data is available. */
function BootScreen({ children }: { children: React.ReactNode }) {
  return (
    <div className="flex min-h-screen items-center justify-center bg-slate-100 p-6">
      <div className="w-full max-w-md">{children}</div>
    </div>
  )
}

function Workspace() {
  const { cases, isLoading, error, reload, createCase } = useCases()
  const [activeNav, setActiveNav] = useState<NavKey>('audit-cases')
  const [isCreateOpen, setIsCreateOpen] = useState(false)

  return (
    <div className="flex min-h-screen">
      <Sidebar active={activeNav} onSelect={setActiveNav} caseCount={cases.length} />

      <main className="min-w-0 flex-1">
        {activeNav === 'audit-cases' ? (
          <AuditCasesPage
            cases={cases}
            isLoading={isLoading}
            error={error}
            onReload={reload}
            onCreateCase={() => setIsCreateOpen(true)}
          />
        ) : null}
      </main>

      {isCreateOpen ? (
        <NewCaseModal onCreate={createCase} onClose={() => setIsCreateOpen(false)} />
      ) : null}
    </div>
  )
}

export default function App() {
  return (
    <ReferenceProvider
      renderLoading={() => (
        <BootScreen>
          <StateNotice tone="loading" title="Starting AI E-Audit" message="Loading reference data." />
        </BootScreen>
      )}
      renderError={(message, retry) => (
        <BootScreen>
          <StateNotice
            tone="error"
            title="Could not start"
            message={message}
            action={{ label: 'Retry', onClick: retry }}
          />
        </BootScreen>
      )}
    >
      <Workspace />
    </ReferenceProvider>
  )
}
