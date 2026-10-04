import { useState } from 'react'
import {
  ApiError,
  type PublishedRule,
  type RulePlan,
  type RuleStep,
  type RuleTrial,
  type TrialCase,
  publishRule,
  tryRuleDraft,
} from '../lib/api'
import { OUTCOME_CHOICES, type RuleDraft } from './newRuleDraft'

/**
 * What the platform understood, what it would run, and what it did on a file.
 *
 * The panel that turns "approve a sentence" into "approve a result". Four
 * things make it worth more than a summary would be.
 *
 * **The spec reads back as the spec.** "How it executes" is `Probe.describe()`
 * rendered from the parsed object, so what the auditor approves is the thing
 * that will run. A hand-written restatement beside the spec can drift from it,
 * and if it does, what was approved was the restatement.
 *
 * **And it is run.** A spec can read back perfectly and still match nothing,
 * or match every row - and approved, the second raises a finding per line.
 * Neither is visible in the English, both are visible in one count, so the
 * trial is offered against a case the auditor already has rather than a test
 * file they would have to invent. A register somebody typed to exercise their
 * own rule contains exactly the rows they had in mind.
 *
 * **And what is approved is the workflow, not a description of one.** The
 * steps are rendered from the definition that would be stored - the capability
 * that executes each one, what it reads, what it waits for - so approval lands
 * on the executable thing. The auditor does not compose it and cannot edit a
 * step: an interpreter that proposed a workflow an auditor then rewrote would
 * be a workflow nobody had validated. They take it or send it back.
 *
 * **Approving it unrun is not allowed.** There is often no case: this screen is
 * a sibling of the case workspace, not a tab inside one. Reading it without one
 * is fine, and the fourth state exists for exactly that - but keeping a rule
 * nothing has run is the engine's own spine turned around, and the store
 * refuses it. So the button says why it is not offered yet.
 */

interface NewRulePreviewProps {
  draft: RuleDraft
  plan: RulePlan
  trial: RuleTrial
  cases: TrialCase[]
  /** What would run if this were approved. Empty where nothing compiled. */
  workflow: RuleStep[]
  /** Why keeping it is not offered, where the reading itself was sound. */
  cannotKeep: string
  labelOf: (value: string) => string
  onBack: () => void
  onClose: () => void
}

export function NewRulePreview({
  draft, plan, trial, cases, workflow, cannotKeep, labelOf, onBack, onClose,
}: NewRulePreviewProps) {
  const [result, setResult] = useState<RuleTrial>(trial)
  const [running, setRunning] = useState('')
  const [failed, setFailed] = useState('')
  const [kept, setKept] = useState<PublishedRule | null>(null)
  const [keeping, setKeeping] = useState(false)
  const [refused, setRefused] = useState('')

  async function run(caseId: string) {
    setRunning(caseId)
    setFailed('')
    try {
      setResult(await tryRuleDraft(plan, caseId))
    } catch (error) {
      setFailed(error instanceof ApiError ? error.message : 'The trial could not be run.')
    } finally {
      setRunning('')
    }
  }

  async function keep() {
    setKeeping(true)
    setRefused('')
    try {
      setKept(await publishRule(draft, plan, result))
    } catch (error) {
      // A refusal is the store's, and it says which rule it is refusing and
      // why. Shown as it came rather than restated, because the sentence it
      // sends is the one that tells the auditor what to change.
      setRefused(error instanceof ApiError ? error.message : 'The rule could not be kept.')
    } finally {
      setKeeping(false)
    }
  }

  const outcome = OUTCOME_CHOICES.find((choice) => choice.value === draft.outcome)

  return (
    <>
      <div className="min-h-0 flex-1 space-y-4 overflow-y-auto px-6 py-5">
        {plan.answer === 'NOT_READ' ? <NotRead reason={plan.reason} /> : null}
        {plan.answer === 'NOT_EXPRESSIBLE' ? (
          <CannotBeRun missing={plan.missing} reason={plan.reason} />
        ) : null}

        {plan.answer === 'NOT_READ' ? null : (
        <dl className="divide-y divide-slate-200 overflow-hidden rounded-xl border border-slate-200 bg-white">
          <Row label="Rule name" value={draft.name} />
          <Row
            label="What the platform understood"
            value={plan.understood}
            empty="Nothing was read, so there is nothing it understood."
          />
          <Row
            label="What data it will use"
            value={[plan.documentLabel, ...(plan.reads.slice(1).map(labelOf))]
              .filter(Boolean)
              .join(' and ')}
            note={
              plan.probe?.columns.length
                ? `Columns: ${plan.probe.columns.join(', ')}`
                : plan.answer === 'SEMANTIC'
                  ? 'The descriptions on its lines. No amounts reach the reading.'
                  : undefined
            }
            empty="No document was settled on."
          />
          <Row
            label="How it executes"
            /* The compiled spec, rendered from the parsed spec. Not a sentence
               about it: a paraphrase and the thing that runs can disagree. */
            value={plan.probe?.says ?? plan.criteria}
            note={plan.probe ? 'The spec itself, read back from what was compiled.' : undefined}
            empty="Nothing was compiled."
          />
          <Row
            label="What makes it trigger"
            value={plan.probe ? plan.probe.threshold : plan.criteria ? 'Any line that engages the criteria.' : ''}
            empty={
              plan.probe
                ? 'No threshold — it reports the figure rather than flagging it.'
                : 'Nothing was compiled.'
            }
          />
          {plan.disqualifyingFacts.length ? (
            <Row
              label="Exceptions it takes back out"
              value={plan.disqualifyingFacts.map((fact) => `· ${fact}`).join('\n')}
            />
          ) : null}
          <Row
            label="What happens when it triggers"
            value={outcome?.label ?? ''}
            note={outcome?.blurb}
          />
          <Row
            label="What would settle it"
            value={plan.whatWouldSettleIt}
            empty="Not stated."
          />
          <Row
            label="Regulation or article"
            value={plan.regulation}
            empty="None stated — which is a real answer, and better than an invented one."
          />
        </dl>
        )}

        {workflow.length ? <Workflow steps={workflow} labelOf={labelOf} /> : null}
        {cannotKeep ? <CannotBeKept why={cannotKeep} /> : null}

        {plan.runnable ? (
          <TrialPanel
            result={result}
            cases={cases}
            running={running}
            failed={failed}
            onRun={run}
          />
        ) : null}

        {kept ? <Kept rule={kept} /> : null}
      </div>

      <footer className="flex shrink-0 flex-wrap items-center justify-between gap-3 border-t border-slate-200 bg-white px-6 py-4">
        <p className="max-w-md text-xs leading-relaxed text-slate-500">
          {refused
            || (kept
              ? `Kept as ${kept.code} v${kept.version}. Cases that hold ${
                  kept.documents.map(labelOf).join(' and ')
                } will run it from their next round.`
              : workflow.length === 0
                ? 'There is no workflow to approve. Why not is above.'
                : result.ran
                  ? 'Approving keeps the workflow above, exactly as it reads, and runs it on later cases.'
                  : 'Run it on a file first. A rule approved having never run is the one thing the store refuses.')}
        </p>
        <div className="flex gap-2">
          {kept ? (
            <button type="button" onClick={onClose} className="btn-primary">Done</button>
          ) : (
            <>
              <button type="button" onClick={onBack} className="btn-secondary">
                {/* The reject, where there is something to reject. Where there
                    is not, it is the only thing left to do and says so. */}
                {workflow.length ? 'Send it back' : 'Edit the wording'}
              </button>
              {workflow.length ? (
                <button
                  type="button"
                  onClick={keep}
                  disabled={keeping || !result.ran || workflow.length === 0}
                  className="btn-primary disabled:opacity-50"
                >
                  {keeping ? 'Keeping it\u2026' : 'Approve this workflow'}
                </button>
              ) : null}
            </>
          )}
        </div>
      </footer>
    </>
  )
}

const CAPABILITIES: Record<string, string> = {
  DETERMINISTIC_MEASURE: 'Measured by the engine',
}

/**
 * The workflow the interpreter composed, as it would be stored and run.
 *
 * Rendered from the definition rather than described, and not editable: the
 * auditor is approving a thing that has been validated end to end, and a step
 * they could rewrite here would be a step nothing had validated. One step
 * today, drawn as a numbered list because the second one is the point of
 * storing it this way.
 */
function Workflow({ steps, labelOf }: { steps: RuleStep[]; labelOf: (value: string) => string }) {
  return (
    <div className="rounded-xl border border-slate-200 bg-white px-4 py-3">
      <h3 className="text-xs font-semibold tracking-wide text-slate-500 uppercase">
        What would run
      </h3>
      <p className="mt-1.5 text-[11px] leading-relaxed text-slate-500">
        {steps.length === 1
          ? 'One step. This is the workflow itself, not a description of it — approving keeps exactly this.'
          : `${steps.length} steps, in order. This is the workflow itself, not a description of it.`}
      </p>

      <ol className="mt-2.5 space-y-2">
        {steps.map((step, index) => (
          <li key={step.id} className="flex gap-2.5 rounded-lg border border-slate-200 bg-slate-50/60 px-3 py-2">
            <span className="mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-slate-200 text-[10px] font-semibold text-slate-600 tabular-nums">
              {index + 1}
            </span>
            <div className="min-w-0 space-y-1">
              <p className="text-[10px] tracking-wide text-slate-400 uppercase">
                {CAPABILITIES[step.capability] ?? step.capability} · {labelOf(step.dataset)}
              </p>
              <p className="text-xs leading-relaxed text-slate-700">{step.says}</p>
              {step.dependsOn.length ? (
                <p className="text-[11px] text-slate-500">
                  Runs after step{step.dependsOn.length > 1 ? 's' : ''}{' '}
                  {step.dependsOn.map((id) => steps.findIndex((s) => s.id === id) + 1).join(', ')}.
                </p>
              ) : null}
              {step.gate ? (
                <p className="rounded bg-amber-50 px-2 py-1 text-[11px] leading-relaxed text-amber-900">
                  Waits for a reading{step.gateAsks ? `: ${step.gateAsks}` : ''}. It reads a field only
                  that decision produces, so running it first would match nothing and report a clean
                  zero — which is the false pass, not a result.
                </p>
              ) : null}
            </div>
          </li>
        ))}
      </ol>
    </div>
  )
}

/** What was kept, and which of the two approvals it was. */
function Kept({ rule }: { rule: PublishedRule }) {
  return (
    <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3">
      <h3 className="text-sm font-semibold text-emerald-900">
        Kept as {rule.code} v{rule.version}
      </h3>
      <p className="mt-1 text-xs leading-relaxed text-emerald-800">
        {rule.version > 1
          ? `Version ${rule.version - 1} is retired, and goes on running on the cases that already hold it — a figure somebody signed off does not move because the rule was revised.`
          : 'Nothing has run it yet beyond the trial. Cases that hold what it reads will pick it up on their next round.'}
      </p>
      <p className="mt-1.5 text-xs leading-relaxed text-emerald-800">
        The record says{' '}
        <span className="font-medium">
          approved after running on {rule.triedOn || 'a case'} — {rule.rowsMatched.toLocaleString()} of{' '}
          {rule.rowsEvaluated.toLocaleString()} rows matched
        </span>
        .
      </p>
    </div>
  )
}

/** The fourth state, and the one that must never read as the third. */
function NotRead({ reason }: { reason: string }) {
  return (
    <div className="rounded-xl border border-slate-300 bg-slate-100 px-4 py-3">
      <h3 className="text-sm font-semibold text-slate-900">Nothing read your check</h3>
      <p className="mt-1 text-xs leading-relaxed text-slate-700">{reason}</p>
    </div>
  )
}

const MISSING: Record<string, string> = {
  NO_TEST: 'The test was not given',
  SPEC_REFUSED: 'The measurement was refused',
  DOCUMENT_NOT_READABLE: 'That document cannot be read this way',
  FACT_NOT_HELD: 'The fact it needs is not in the file',
}

function CannotBeRun({ missing, reason }: { missing: string; reason: string }) {
  return (
    <div className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3">
      <h3 className="text-sm font-semibold text-amber-900">
        {MISSING[missing] ?? 'This cannot be run as written'}
      </h3>
      <p className="mt-1 text-xs leading-relaxed text-amber-800">{reason}</p>
    </div>
  )
}

/**
 * A reading that was sound, and still cannot be kept.
 *
 * Distinct from CannotBeRun above, and the difference is the whole of why it
 * exists: that one is a check the platform could not express, this one is a
 * check it expressed, ran, and counted - and cannot store, because the
 * capability it needs is one the platform has and an authored rule cannot yet
 * drive. The figures below it are real and stay on the screen.
 */
function CannotBeKept({ why }: { why: string }) {
  return (
    <div className="rounded-xl border border-slate-300 bg-white px-4 py-3">
      <h3 className="text-sm font-semibold text-slate-900">This one cannot be kept yet</h3>
      <p className="mt-1 text-xs leading-relaxed text-slate-700">{why}</p>
    </div>
  )
}

/**
 * The trial, and the cases it could be run against.
 *
 * The cases offered are only the ones holding the documents the check reads -
 * a picker listing the whole caseload is a picker that mostly offers trials
 * the engine is about to decline.
 */
function TrialPanel({
  result, cases, running, failed, onRun,
}: {
  result: RuleTrial
  cases: TrialCase[]
  running: string
  failed: string
  onRun: (caseId: string) => void
}) {
  return (
    <div className="rounded-xl border border-slate-200 bg-white px-4 py-3">
      <h3 className="text-xs font-semibold tracking-wide text-slate-500 uppercase">
        Try it on a real file
      </h3>
      <p className="mt-1.5 text-[11px] leading-relaxed text-slate-500">
        A check can read back perfectly and still match nothing, or match every row — and the
        second one raises a finding per line. One count shows which. These are your cases that
        hold what it reads; nothing is written to any of them.
      </p>

      {cases.length === 0 ? (
        <p className="mt-2.5 rounded-lg bg-slate-50 px-3 py-2 text-[11px] text-slate-500">
          None of your cases holds the document this check reads, so there is nothing to try it
          on yet. It can still be approved — it will be recorded as never having been run.
        </p>
      ) : (
        <div className="mt-2.5 flex flex-wrap gap-1.5">
          {cases.map((item) => (
            <button
              key={item.caseId}
              type="button"
              disabled={running !== ''}
              onClick={() => onRun(item.caseId)}
              className={`rounded-lg border px-3 py-1.5 text-left text-xs transition disabled:opacity-50 ${
                result.caseId === item.caseId
                  ? 'border-brand-600 bg-brand-50/60'
                  : 'border-slate-200 bg-white hover:bg-slate-50'
              }`}
            >
              <span className="block font-medium text-slate-800">{item.taxpayer}</span>
              <span className="block text-[10px] text-slate-500">
                {item.caseNumber} · {item.rows.toLocaleString()} rows
                {running === item.caseId ? ' · running…' : ''}
              </span>
            </button>
          ))}
        </div>
      )}

      {failed ? (
        <p className="mt-2.5 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-[11px] text-rose-800">
          {failed}
        </p>
      ) : null}

      <Outcome result={result} />
    </div>
  )
}

function Outcome({ result }: { result: RuleTrial }) {
  if (result.outcome === 'NOT_TRIED') {
    return (
      <p className="mt-3 border-t border-slate-100 pt-2.5 text-[11px] leading-relaxed text-slate-500">
        {result.note}
      </p>
    )
  }

  const figures =
    result.outcome === 'MEASURED'
      ? [
          ['Rows matched', `${result.rowsMatched.toLocaleString()} of ${result.rowsEvaluated.toLocaleString()}`],
          ['Measured', result.measured],
          ['Amount matched', result.amountMatched],
        ]
      : [
          ['Rows', result.rowsEvaluated.toLocaleString()],
          ['Carrying a description', result.described.toLocaleString()],
          ['Distinct wordings', result.wordings.toLocaleString()],
        ]

  return (
    <div className="mt-3 border-t border-slate-100 pt-2.5">
      {result.outcome === 'NOTHING_TO_READ' ? null : (
        <dl className="flex flex-wrap gap-x-6 gap-y-1.5">
          {figures
            .filter(([, value]) => value)
            .map(([label, value]) => (
              <div key={label}>
                <dt className="text-[10px] tracking-wide text-slate-400 uppercase">{label}</dt>
                <dd className="text-sm font-semibold text-slate-800 tabular-nums">{value}</dd>
              </div>
            ))}
        </dl>
      )}
      {result.summary ? (
        <p className="mt-2 text-[11px] text-slate-600">{result.summary}</p>
      ) : null}
      <p className="mt-1.5 text-[11px] leading-relaxed text-slate-500">{result.note}</p>
    </div>
  )
}

function Row({
  label, value, note, empty,
}: { label: string; value: string; note?: string; empty?: string }) {
  return (
    <div className="px-4 py-2.5">
      <dt className="text-[10px] tracking-wide text-slate-400 uppercase">{label}</dt>
      <dd className="mt-0.5 text-xs leading-relaxed whitespace-pre-wrap text-slate-700">
        {value || <span className="text-slate-400">{empty ?? 'Not stated'}</span>}
      </dd>
      {note ? <dd className="mt-0.5 text-[11px] text-slate-500">{note}</dd> : null}
    </div>
  )
}
