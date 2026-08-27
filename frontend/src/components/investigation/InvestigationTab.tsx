import { useState } from 'react'
import { investigationApi } from '../../investigation/api'
import { humanise } from '../../investigation/display'
import type { AgentFinding, AgentRun, EvidenceGrade, InvestigatorView } from '../../investigation/types'
import { SparkIcon } from '../Icons'
import { StateNotice } from '../StateNotice'
import { Chip, EmptyState, Panel } from './primitives'
import { formatDateTime } from '../../lib/format'

/**
 * How well evidenced a finding is, said in words rather than as a number.
 *
 * The tones carry the ordering: an unexcluded alternative reads as a warning
 * rather than as a weak positive, because a result consistent with two
 * explanations has not distinguished between them.
 */
const GRADE_TONE: Record<EvidenceGrade, string> = {
  CORROBORATED: 'bg-brand-50 text-brand-700 ring-brand-200',
  SUPPORTED: 'bg-sky-50 text-sky-700 ring-sky-200',
  UNTESTED: 'bg-slate-100 text-slate-600 ring-slate-200',
  CONTESTED: 'bg-amber-50 text-amber-800 ring-amber-200',
}

const GRADE_LABEL: Record<EvidenceGrade, string> = {
  CORROBORATED: 'Corroborated',
  SUPPORTED: 'Supported',
  UNTESTED: 'Untested',
  CONTESTED: 'Contested',
}

interface Props {
  caseId: string
  round: number | null
  view: InvestigatorView
  onRefresh: () => void
}

export function InvestigationTab({ caseId, round, view, onRefresh }: Props) {
  const [running, setRunning] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [run, setRun] = useState<AgentRun | null>(view.run)
  const [busy, setBusy] = useState<string | null>(null)

  async function investigate() {
    setRunning(true)
    setError(null)
    try {
      setRun(await investigationApi.investigate(caseId, round))
      onRefresh()
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'The investigation could not be run.')
    } finally {
      setRunning(false)
    }
  }

  async function review(findingId: string, dismissed: boolean) {
    setBusy(findingId)
    try {
      const updated = await investigationApi.reviewAgentFinding(caseId, findingId, dismissed)
      setRun((current) =>
        current
          ? { ...current, findings: current.findings.map((f) => (f.id === updated.id ? updated : f)) }
          : current,
      )
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not update the finding.')
    } finally {
      setBusy(null)
    }
  }

  const findings = run?.findings ?? []
  const open = findings.filter((finding) => !finding.dismissed)
  const setAside = findings.filter((finding) => finding.dismissed)

  return (
    <div className="space-y-5">
      <section className="flex flex-wrap items-start justify-between gap-4 rounded-xl border border-slate-200 bg-white px-5 py-4">
        <div className="min-w-0 max-w-2xl">
          <h2 className="text-sm font-semibold text-slate-900">AI Investigation</h2>
          <p className="mt-1 text-sm text-slate-600">
            Examines the anomalies this round measured: what would explain them, what a test of that
            explanation actually showed, and what argues the other way. It produces findings for you
            to decide on — it does not decide the audit, and nothing here reaches the report until
            you confirm it as a finding.
          </p>
          <p className="mt-2 text-xs text-slate-500">
            {view.anomaliesOpen} value{view.anomaliesOpen === 1 ? '' : 's'} in this round fell
            outside an expected band.{' '}
            {run
              ? `Last examined ${formatDateTime(run.startedAt)}.`
              : 'Nothing has been investigated yet.'}
          </p>
        </div>
        <button
          type="button"
          className="btn-primary shrink-0"
          disabled={running || view.unavailableReason !== null}
          onClick={investigate}
        >
          <SparkIcon />
          {running ? 'Investigating…' : run ? 'Investigate again' : 'Investigate'}
        </button>
      </section>

      {view.unavailableReason ? (
        <StateNotice tone="empty" title="Nothing to investigate" message={view.unavailableReason} />
      ) : null}
      {error ? <StateNotice tone="error" title="Could not investigate" message={error} /> : null}

      {run ? <RunSummary run={run} /> : null}

      {open.length > 0 ? (
        <div className="space-y-4">
          {open.map((finding) => (
            <FindingCard
              key={finding.id}
              finding={finding}
              busy={busy === finding.id}
              onReview={(dismissed) => review(finding.id, dismissed)}
            />
          ))}
        </div>
      ) : run && run.status === 'COMPLETED' ? (
        <EmptyState
          title="Nothing worth raising"
          message="The investigation examined this round's anomalies and did not find an issue worth putting to you."
        />
      ) : null}

      {setAside.length > 0 ? (
        <Panel
          title="Set aside"
          subtitle="Kept on the file. What was looked at and rejected is part of the record."
        >
          <ul className="divide-y divide-slate-100">
            {setAside.map((finding) => (
              <li key={finding.id} className="flex items-start justify-between gap-3 px-5 py-3">
                <div className="min-w-0">
                  <p className="text-sm text-slate-500 line-through">{finding.title}</p>
                  <p className="mt-0.5 text-xs text-slate-400">
                    Set aside by {finding.dismissedBy || 'the auditor'}
                  </p>
                </div>
                <button
                  type="button"
                  className="btn-ghost shrink-0 text-xs"
                  disabled={busy === finding.id}
                  onClick={() => review(finding.id, false)}
                >
                  Bring back
                </button>
              </li>
            ))}
          </ul>
        </Panel>
      ) : null}
    </div>
  )
}

/**
 * What the run did, including when it did nothing.
 *
 * A failed run that showed an empty list would read exactly like a clean case,
 * which is the worst possible outcome: it is not a clean case, it is a case
 * nobody looked at. So the failure is the headline when there is one.
 */
function RunSummary({ run }: { run: AgentRun }) {
  if (run.status === 'FAILED') {
    return (
      <StateNotice
        tone="error"
        title={run.standIn ? 'No model is configured' : 'The investigation could not complete'}
        message={
          run.error ??
          'The investigation stopped before it produced anything. Nothing was recorded as a finding.'
        }
      />
    )
  }

  const guard = run.guardReport as { clean?: boolean; breaches?: { detail?: string }[] }
  return (
    <Panel
      title="What this run examined"
      subtitle={`Round ${run.roundNumber} · ${run.anomaliesConsidered} anomalies across ${run.clusters} grouping${run.clusters === 1 ? '' : 's'}`}
    >
      <dl className="grid gap-x-8 gap-y-2 px-5 py-4 text-xs sm:grid-cols-2">
        <Row label="Tests run">
          {run.toolCalls.filter((call) => call.tool === 'run_probe' && call.ok).length} of{' '}
          {run.toolCalls.filter((call) => call.tool === 'run_probe').length} proposed
        </Row>
        <Row label="Findings put to you">{run.hypotheses}</Row>
        <Row label="Prompt versions">
          {Object.entries(run.promptVersions)
            .map(([stage, version]) => `${stage} ${version}`)
            .join(' · ') || '—'}
        </Row>
        <Row label="Checks on the output">
          {guard.clean === false ? (
            <span className="text-amber-700">
              {guard.breaches?.length ?? 0} rejected —{' '}
              {guard.breaches?.[0]?.detail ?? 'output did not match the case data'}
            </span>
          ) : (
            'Every figure and reference resolved to this case'
          )}
        </Row>
      </dl>
    </Panel>
  )
}

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex justify-between gap-3 border-b border-slate-100 pb-1.5 last:border-0">
      <dt className="text-slate-500">{label}</dt>
      <dd className="text-right text-slate-700">{children}</dd>
    </div>
  )
}

/**
 * One finding, laid out so an auditor can disagree with it.
 *
 * Support and contradiction sit side by side rather than as a claim followed by
 * caveats, because the second reading is what makes an alternative easy to skip.
 */
function FindingCard({
  finding,
  busy,
  onReview,
}: {
  finding: AgentFinding
  busy: boolean
  onReview: (dismissed: boolean) => void
}) {
  const [showWorking, setShowWorking] = useState(false)
  return (
    <article className="overflow-hidden rounded-xl border border-slate-200 bg-white">
      <header className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-200 px-5 py-3.5">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="text-sm font-semibold text-slate-900">{finding.title}</h3>
            <Chip
              label={GRADE_LABEL[finding.evidenceGrade]}
              tone={GRADE_TONE[finding.evidenceGrade]}
              title={finding.gradeReason}
            />
            {finding.challenged ? null : (
              <Chip
                label="Unchallenged"
                tone="bg-slate-100 text-slate-600 ring-slate-200"
                title="No adversarial pass ran against this."
              />
            )}
          </div>
          <p className="mt-1.5 max-w-3xl text-sm text-slate-700">{finding.statement}</p>
          <p className="mt-1 text-xs text-slate-500">{finding.gradeReason}</p>
        </div>
        <button
          type="button"
          className="btn-ghost shrink-0 text-xs"
          disabled={busy}
          onClick={() => onReview(true)}
        >
          Set aside
        </button>
      </header>

      <div className="grid gap-px bg-slate-100 sm:grid-cols-2">
        <Column title="What supports it" refs={finding.supporting} tone="text-slate-700" />
        <Column
          title="What argues against it"
          refs={finding.contradicting}
          tone="text-amber-800"
          fallback={
            finding.alternativeExplanation
              ? `An ordinary explanation that is not excluded: ${finding.alternativeExplanation}`
              : 'Nothing measured argues against it.'
          }
        />
      </div>

      {finding.missingEvidence.length > 0 ? (
        <div className="border-t border-slate-200 bg-amber-50/60 px-5 py-3">
          <p className="text-xs font-medium text-amber-900">What would settle it</p>
          <div className="mt-1.5 flex flex-wrap gap-1.5">
            {finding.missingEvidence.map((kind) => (
              <Chip
                key={kind}
                label={humanise(kind)}
                tone="bg-white text-amber-800 ring-amber-200"
              />
            ))}
          </div>
        </div>
      ) : null}

      <footer className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-200 bg-slate-50/70 px-5 py-3">
        <p className="min-w-0 text-xs text-slate-600">
          <span className="font-medium text-slate-700">Recommended: </span>
          {finding.recommendedAction || 'No action proposed.'}
          {finding.regulatoryBasis ? (
            <span className="ml-1 text-slate-500">({finding.regulatoryBasis})</span>
          ) : null}
        </p>
        <button
          type="button"
          className="shrink-0 text-xs font-medium text-brand-700 underline-offset-2 hover:underline"
          onClick={() => setShowWorking((current) => !current)}
        >
          {showWorking ? 'Hide the working' : 'Show the working'}
        </button>
      </footer>

      {showWorking ? (
        <div className="space-y-3 border-t border-slate-200 px-5 py-4 text-xs">
          <Working label="Started from">{finding.anomalyRefs.join(', ') || '—'}</Working>
          <Working label="Hypothesis">{finding.hypothesis || '—'}</Working>
          {finding.predictions.map((prediction, index) => (
            <Working key={index} label={prediction.ran ? 'Test run' : 'Test not run'}>
              <span className="block">{prediction.prediction || 'No prediction stated.'}</span>
              {prediction.result ? (
                <code className="mt-1 block break-all rounded bg-slate-50 px-2 py-1 text-[11px] text-slate-600">
                  {JSON.stringify(prediction.result)}
                </code>
              ) : null}
            </Working>
          ))}
          {finding.alternativeExplanation ? (
            <Working label="Alternative put by the challenger">
              {finding.alternativeExplanation}
            </Working>
          ) : null}
        </div>
      ) : null}
    </article>
  )
}

function Column({
  title,
  refs,
  tone,
  fallback,
}: {
  title: string
  refs: string[]
  tone: string
  fallback?: string
}) {
  return (
    <div className="bg-white px-5 py-3.5">
      <p className="text-xs font-medium text-slate-500">{title}</p>
      {refs.length > 0 ? (
        <ul className="mt-1.5 space-y-1">
          {refs.map((reference) => (
            <li key={reference} className={`font-mono text-[11px] ${tone}`}>
              {reference}
            </li>
          ))}
        </ul>
      ) : (
        <p className="mt-1.5 text-xs text-slate-500">{fallback ?? 'Nothing cited.'}</p>
      )}
    </div>
  )
}

function Working({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div>
      <p className="font-medium text-slate-500">{label}</p>
      <div className="mt-0.5 text-slate-700">{children}</div>
    </div>
  )
}
