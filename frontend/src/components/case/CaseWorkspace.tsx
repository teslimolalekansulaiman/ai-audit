import { useState } from 'react'
import { CASE_TABS, DEFAULT_CASE_TAB, isInvestigationTab, type TabKey } from '../../navigation'
import type { AuditCase } from '../../types'
import { StatusBadge } from '../StatusBadge'
import { CaseChat, CaseChatButton } from '../investigation/CaseChat'
import { InvestigationWorkspace } from '../investigation/InvestigationWorkspace'
import { DetailsTab } from './DetailsTab'
import { StatusTab } from './StatusTab'
import { ResponsePanel } from './ResponsePanel'

interface CaseWorkspaceProps {
  auditCase: AuditCase
  tab: TabKey
  onSelectTab: (tab: TabKey) => void
  onCaseChanged: (updated: AuditCase) => void
}

/**
 * Top level of the case: the case's own context, then the investigation.
 * The investigation owns its sub-tabs, so this only switches between them.
 *
 * Case details lead because they are what an auditor reads first - who the
 * taxpayer is and what period is under audit - and the investigation is the
 * work done against that. Status history trails both, being a record of what
 * already happened rather than somewhere work is done.
 */
const SECTIONS = [
  { key: 'details', label: 'Case details' },
  { key: 'investigation', label: 'Investigation' },
  ...CASE_TABS.filter((entry) => entry.key !== 'details').map((entry) => ({
    key: entry.key,
    label: entry.label,
  })),
] as const

export function CaseWorkspace({ auditCase, tab, onSelectTab, onCaseChanged }: CaseWorkspaceProps) {
  const investigating = isInvestigationTab(tab)
  const activeSection = investigating ? 'investigation' : tab

  /**
   * The copilot panel, open across every section of the case.
   *
   * Here rather than inside the investigation because the questions worth
   * asking come up wherever the auditor happens to be - reading the case
   * details, looking at a reconciliation, writing to the taxpayer - and a panel
   * that only exists on one tab is one they have to navigate to, by which point
   * they have left the thing that prompted the question.
   *
   * The composer's text lives here and not in the panel. `CaseChat` is written
   * to be seeded: "ask about this issue" writes a question into the composer
   * and opens the panel, rather than asking on the auditor's behalf, and the
   * seed has to come from outside the panel for that to work.
   *
   * State is reset by the `key` on this component rather than by an effect
   * watching the case id - see `App.tsx`. A half-typed question about one
   * taxpayer must not be sitting in the box when the next case opens.
   */
  const [chatOpen, setChatOpen] = useState(false)
  const [question, setQuestion] = useState('')

  /**
   * Which round the investigation is reading, `null` for the latest.
   *
   * Here rather than inside the investigation because the case history offers
   * "open round snapshot" and the history is on Status history - outside the
   * investigation entirely. A pin set from there has to survive the move to
   * the investigation tab, which it cannot if the investigation owns it.
   */
  const [pinnedRound, setPinnedRound] = useState<number | null>(null)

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
        <div className="flex shrink-0 items-center gap-3">
          <CaseChatButton open={chatOpen} onToggle={() => setChatOpen((open) => !open)} />
          <StatusBadge status={auditCase.status} label={auditCase.statusLabel} />
        </div>
      </header>

      {/* Where the taxpayer stands, above everything else on the case.
          Where nothing has been requested it says so rather than disappearing:
          no badge and no day count, because there is nothing to be on time for,
          but not silence either - an absent panel and a case answered on time
          look identical, and an auditor read the absence as the platform having
          no reminders at all. */}
      <ResponsePanel caseId={auditCase.id} />

      {/* The sidebar still groups the investigation first; this row leads with
          the case itself, which is the order an auditor reads them in. */}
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
                ? 'is-selected shadow-sm'
                : 'text-slate-500 hover:text-slate-700'
            }`}
          >
            {section.label}
          </button>
        ))}
      </nav>

      <div className="mt-6">
        {investigating ? (
          <InvestigationWorkspace
            caseId={auditCase.id}
            auditPeriod={{ from: auditCase.taxPeriodFrom, to: auditCase.taxPeriodTo }}
            tab={tab}
            onSelectTab={onSelectTab}
            pinnedRound={pinnedRound}
            onPinRound={setPinnedRound}
            onOpenCaseDetails={() => onSelectTab('details')}
          />
        ) : tab === 'details' ? (
          <DetailsTab auditCase={auditCase} onCaseChanged={onCaseChanged} />
        ) : (
          <StatusTab
            auditCase={auditCase}
            onCaseChanged={onCaseChanged}
            // The history's round snapshots: pin the round, then go to the
            // analysis, which is what a snapshot is for reading.
            onOpenRound={(round) => { setPinnedRound(round); onSelectTab('analysis') }}
          />
        )}
      </div>

      {/* Round is left unset on purpose: the service reads that as the latest
          round, which is what "where does this case stand" means. Pinning it to
          a round the auditor happens to be viewing would answer questions about
          a past one without saying so. */}
      <CaseChat
        caseId={auditCase.id}
        round={null}
        open={chatOpen}
        question={question}
        onQuestionChange={setQuestion}
        onClose={() => setChatOpen(false)}
      />
    </div>
  )
}
