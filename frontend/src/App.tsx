import { useCallback, useState } from 'react'
import { AuditCasesPage } from './components/AuditCasesPage'
import { NewCaseModal } from './components/NewCaseModal'
import { RegulationsPage } from './components/regulations/RegulationsPage'
import { ModelsPage } from './components/ModelsPage'
import { Sidebar } from './components/Sidebar'
import { StateNotice } from './components/StateNotice'
import { ValidationRulesPage } from './components/ValidationRulesPage'
import { CaseWorkspace } from './components/case/CaseWorkspace'
import { ReferenceProvider } from './context/ReferenceProvider'
import { useReference } from './context/reference'
import { useCases } from './hooks/useCases'
import { DEFAULT_CASE_TAB, type TabKey, type View } from './navigation'
import type { Auditor, AuditCase } from './types'

/** Full-page fallback shown before the reference data is available. */
function BootScreen({ children }: { children: React.ReactNode }) {
  return (
    <div className="flex min-h-screen items-center justify-center bg-slate-100 p-6">
      <div className="w-full max-w-md">{children}</div>
    </div>
  )
}

function Workspace() {
  const { roster } = useReference()
  /**
   * Who the workspace is for.
   *
   * Stands in for an authenticated identity, which does not exist yet. It is
   * held here rather than inside the case list because the whole workspace is
   * one person's - their cases, and shortly their decisions.
   */
  const [officer, setOfficer] = useState<Auditor>(roster.officers[0])
  const { cases, isLoading, error, reload, createCase, replaceCase } = useCases(officer.name)
  const [view, setView] = useState<View>({ kind: 'cases' })
  const [isCreateOpen, setIsCreateOpen] = useState(false)
  /** Cases the auditor has opened, in the order they were opened. */
  const [openCaseIds, setOpenCaseIds] = useState<string[]>([])

  const openCase = useCallback((caseId: string, tab: TabKey = DEFAULT_CASE_TAB) => {
    setOpenCaseIds((current) => (current.includes(caseId) ? current : [...current, caseId]))
    setView({ kind: 'case', caseId, tab })
  }, [])

  const closeCase = useCallback((caseId: string) => {
    setOpenCaseIds((current) => current.filter((id) => id !== caseId))
    // Closing the case being viewed returns to the list rather than a blank page.
    setView((current) => (current.kind === 'case' && current.caseId === caseId ? { kind: 'cases' } : current))
  }, [])

  const handleCreated = useCallback(
    async (payload: Parameters<typeof createCase>[0]) => {
      const created = await createCase(payload)
      setIsCreateOpen(false)
      openCase(created.id)
      return created
    },
    [createCase, openCase],
  )

  const activeCase: AuditCase | undefined =
    view.kind === 'case' ? cases.find((item) => item.id === view.caseId) : undefined

  return (
    <div className="flex min-h-screen">
      <Sidebar
        view={view}
        caseCount={cases.length}
        openCases={openCaseIds
          .map((id) => cases.find((item) => item.id === id))
          .filter((item): item is AuditCase => item !== undefined)}
        onShowCases={() => setView({ kind: 'cases' })}
        onShowRules={() => setView({ kind: 'rules' })}
        onShowRegulations={() => setView({ kind: 'regulations' })}
        onShowModels={() => setView({ kind: 'models' })}
        onSelectTab={openCase}
        onCloseCase={closeCase}
      />

      <main className="min-w-0 flex-1">
        {view.kind === 'regulations' ? (
          <RegulationsPage />
        ) : view.kind === 'models' ? (
          <ModelsPage />
        ) : view.kind === 'cases' ? (
          <AuditCasesPage
            cases={cases}
            isLoading={isLoading}
            error={error}
            onReload={reload}
            onCreateCase={() => setIsCreateOpen(true)}
            onOpenCase={openCase}
            officer={officer}
            onSelectOfficer={(next) => {
              // A case list belonging to somebody else must not keep the
              // previous officer's cases open in the sidebar.
              setOpenCaseIds([])
              setView({ kind: 'cases' })
              setOfficer(next)
            }}
          />
        ) : view.kind === 'rules' ? (
          <ValidationRulesPage officer={officer.name} />
        ) : activeCase ? (
          <CaseWorkspace
            /* Remounted per case, so the copilot panel and its half-typed
               question do not survive into the next taxpayer's file. */
            key={activeCase.id}
            auditCase={activeCase}
            tab={view.tab}
            onSelectTab={(tab) => openCase(activeCase.id, tab)}
            onCaseChanged={replaceCase}
          />
        ) : (
          <div className="mx-auto w-full max-w-md px-6 py-16">
            <StateNotice
              tone={isLoading ? 'loading' : 'error'}
              title={isLoading ? 'Opening case' : 'Case unavailable'}
              message={isLoading ? 'Loading case data.' : 'This case is no longer in the list.'}
              action={isLoading ? undefined : { label: 'Back to cases', onClick: () => setView({ kind: 'cases' }) }}
            />
          </div>
        )}
      </main>

      {isCreateOpen ? (
        <NewCaseModal onCreate={handleCreated} onClose={() => setIsCreateOpen(false)} />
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
