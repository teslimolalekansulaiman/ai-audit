import { useCallback, useEffect, useState } from 'react'
import { caseApi } from '../../lib/api'
import { formatDateTime } from '../../lib/format'
import type { AssessmentKind, AuditCase, CaseAssessment } from '../../types'
import { SparkIcon } from '../Icons'
import { StateNotice } from '../StateNotice'

const KINDS: { key: AssessmentKind; label: string; description: string }[] = [
  {
    key: 'INVESTIGATION',
    label: 'VAT investigation',
    description: 'Assess compliance risk from the findings recorded on this case.',
  },
  {
    key: 'REPORT_DRAFT',
    label: 'Report draft',
    description: 'Draft the findings section from the assessments so far.',
  },
]

export function AssessmentsTab({ auditCase }: { auditCase: AuditCase }) {
  const [assessments, setAssessments] = useState<CaseAssessment[]>([])
  const [isLoading, setIsLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [attempt, setAttempt] = useState(0)
  const [runningKind, setRunningKind] = useState<AssessmentKind | null>(null)

  useEffect(() => {
    let cancelled = false
    caseApi
      .listAssessments(auditCase.id)
      .then((loaded) => {
        if (cancelled) return
        setAssessments(loaded)
        setError(null)
      })
      .catch((cause: unknown) => {
        if (cancelled) return
        setError(cause instanceof Error ? cause.message : 'Failed to load assessments.')
      })
      .finally(() => {
        if (!cancelled) setIsLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [auditCase.id, attempt])

  const reload = useCallback(() => {
    setIsLoading(true)
    setError(null)
    setAttempt((current) => current + 1)
  }, [])

  async function run(kind: AssessmentKind) {
    setRunningKind(kind)
    setError(null)
    try {
      const created = await caseApi.createAssessment(auditCase.id, kind)
      setAssessments((current) => [created, ...current])
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'The assessment could not be produced.')
    } finally {
      setRunningKind(null)
    }
  }

  return (
    <div className="space-y-5">
      <section className="rounded-xl border border-slate-200 bg-white px-5 py-4">
        <h2 className="text-sm font-semibold text-slate-900">Run an assessment</h2>
        <p className="mt-1 text-sm text-slate-500">
          Each assessment records which model produced it, so a finding stays attributable.
        </p>
        <div className="mt-4 grid gap-3 sm:grid-cols-2">
          {KINDS.map((kind) => (
            <div key={kind.key} className="rounded-lg border border-slate-200 px-4 py-3">
              <p className="text-sm font-medium text-slate-900">{kind.label}</p>
              <p className="mt-0.5 text-xs text-slate-500">{kind.description}</p>
              <button
                type="button"
                onClick={() => void run(kind.key)}
                disabled={runningKind !== null}
                className="btn-secondary mt-3 py-1.5 text-xs"
              >
                <SparkIcon className="h-3.5 w-3.5" />
                {runningKind === kind.key ? 'Running…' : 'Run'}
              </button>
            </div>
          ))}
        </div>
      </section>

      {error ? (
        <StateNotice
          tone="error"
          title="Assessment problem"
          message={error}
          action={{ label: 'Retry', onClick: reload }}
        />
      ) : null}

      {isLoading ? (
        <StateNotice tone="loading" title="Loading assessments" message="Fetching previous results." />
      ) : assessments.length === 0 ? (
        <div className="rounded-xl border border-slate-200 bg-white px-6 py-10 text-center">
          <p className="text-sm font-medium text-slate-700">No assessments yet</p>
          <p className="mt-1 text-sm text-slate-500">Run one above to produce the first result.</p>
        </div>
      ) : (
        <ul className="space-y-3">
          {assessments.map((assessment) => (
            <li key={assessment.id} className="overflow-hidden rounded-xl border border-slate-200 bg-white">
              <header className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 bg-slate-50/70 px-5 py-3">
                <p className="text-sm font-semibold text-slate-900">{assessment.kindLabel}</p>
                <p className="text-xs text-slate-500">{formatDateTime(assessment.createdAt)}</p>
              </header>

              <pre className="overflow-x-auto px-5 py-4 font-sans text-sm whitespace-pre-wrap text-slate-800">
                {assessment.content}
              </pre>

              {/* Provenance travels with the finding. */}
              <footer className="flex flex-wrap gap-x-4 gap-y-1 border-t border-slate-100 bg-slate-50/50 px-5 py-2.5 text-[11px] text-slate-500">
                <span>
                  Role <span className="font-medium text-slate-700">{assessment.modelRole}</span>
                </span>
                <span>
                  Platform <span className="font-medium text-slate-700">{assessment.target}</span>
                </span>
                <span>
                  Model <span className="font-medium text-slate-700">{assessment.model}</span>
                </span>
                <span>
                  Prompt <span className="font-medium text-slate-700">v{assessment.promptVersion}</span>
                </span>
              </footer>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
