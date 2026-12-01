import { useEffect, useMemo, useState } from 'react'
import { investigationApi } from '../../investigation/api'
import { SEVERITY_STYLES, count, sar } from '../../investigation/display'
import type {
  FinalizeWarning, Finding, OutcomeView, RegisterAction, RegisterBucket, RegisterItem, RegisterPart,
  RegisterSource, RegisterView,
} from '../../investigation/types'
import { PlusIcon } from '../Icons'
import { StateNotice } from '../StateNotice'
import { AddFindingModal } from './AddFindingModal'
import { Chip, EmptyState, Figure, Notice, Panel } from './primitives'

/**
 * The Findings list: everything the case raised, in one place.
 *
 * It used to hold the issues a round raised and the findings an auditor typed
 * in, and nothing else - a platform check with no issue behind it, the
 * rulebook's exceptions, a difference under the threshold, the investigator's
 * observations and an Article 50 group the auditor confirmed all stayed on the
 * screen that produced them. Now every one of them is an item here, one per
 * cause, with what found it named, and the buttons on each write the same
 * record the screen that owns it would.
 *
 * Nothing on this page decides anything. An untested observation is to
 * investigate; only a person confirms, and only what is confirmed reaches the
 * report.
 */

const BUCKETS: { key: RegisterBucket; blurb: string; open: boolean }[] = [
  {
    key: 'TO_DECIDE',
    blurb: 'What is on file supports a decision now. Nothing here is a finding until you confirm it.',
    open: true,
  },
  {
    key: 'TO_INVESTIGATE',
    blurb: 'Something has to be tested, settled or asked first. You can still decide any of these.',
    open: true,
  },
  {
    key: 'CONFIRMED',
    blurb: 'Confirmed by a named person. These are what the report is built from.',
    open: true,
  },
  { key: 'NOT_A_FINDING', blurb: 'Decided by a person not to be a finding, with the reason.', open: false },
  { key: 'CLEARED', blurb: 'Answered by the evidence: a test contradicted it, or it was resolved.', open: false },
]

const SOURCES: RegisterSource[] = [
  'VALIDATION', 'RECONCILIATION', 'INVESTIGATION', 'ARTICLE_50', 'READINGS', 'AUDITOR',
]

const SOURCE_TONE: Record<RegisterSource, string> = {
  VALIDATION: 'bg-slate-100 text-slate-700 ring-slate-300',
  RECONCILIATION: 'bg-sky-50 text-sky-800 ring-sky-200',
  INVESTIGATION: 'bg-violet-50 text-violet-800 ring-violet-200',
  ARTICLE_50: 'bg-amber-50 text-amber-900 ring-amber-200',
  READINGS: 'bg-teal-50 text-teal-800 ring-teal-200',
  AUDITOR: 'bg-emerald-50 text-emerald-800 ring-emerald-200',
}

const KIND_LABELS: Record<string, string> = {
  ISSUE: 'Issue',
  CHECK: 'Check',
  RULEBOOK: 'Rulebook',
  DIFFERENCE: 'Difference',
  PROBE: 'Measurement',
  OBSERVATION: 'Observation',
  AGENT: 'Agent',
  READING: 'Reading',
  FINDING: 'Finding',
  LIMIT: 'Limit',
}

const WORKBENCH_LABELS: Record<string, string> = {
  validation: 'Open in Validation',
  reconciliation: 'Open in Reconciliation',
  investigation: 'Open in Investigation',
  readings: 'Open the readings',
}

const ACTION_LABELS: Record<RegisterAction, string> = {
  CONFIRM: 'Confirm as a finding',
  NOT_A_FINDING: 'Not a finding',
  REOPEN: 'Reopen',
}

export function FindingsTab({
  caseId,
  auditPeriod,
  view,
  onRefresh,
  onGoToReport,
  onOpen,
}: {
  caseId: string
  auditPeriod: { from: string; to: string }
  view: OutcomeView
  onRefresh: () => void
  /** Signing off is the moment the report exists, so it hands over to it. */
  onGoToReport: () => void
  /** Opens the Analysis or Documents section that shows an item in full. */
  onOpen?: (workbench: string) => void
}) {
  const [register, setRegister] = useState<RegisterView | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [confirming, setConfirming] = useState<FinalizeWarning[] | null>(null)
  const [note, setNote] = useState('')
  const [source, setSource] = useState<RegisterSource | 'ALL'>('ALL')
  /** Open on nothing to write a new finding, on a finding to edit it. */
  const [composing, setComposing] = useState<{ editing?: Finding } | null>(null)

  const finalized = view.status === 'FINALIZED'

  // The outcome is refetched after every decision; the list follows it.
  useEffect(() => {
    let cancelled = false
    investigationApi
      .register(caseId)
      .then((body) => {
        if (cancelled) return
        setRegister(body)
        setLoadError(null)
      })
      .catch((cause: unknown) => {
        if (!cancelled) setLoadError(cause instanceof Error ? cause.message : 'Could not load the findings.')
      })
    return () => {
      cancelled = true
    }
  }, [caseId, view])

  /**
   * Freezes the outcome the report is built from.
   *
   * Warnings come back unacknowledged the first time so the auditor sees what
   * is outstanding before they sign. They never block - an audit may conclude
   * with evidence still missing, and what was outstanding is recorded.
   */
  async function finalize(acknowledge: boolean) {
    setBusy('finalize'); setError(null)
    try {
      const result = await investigationApi.finalize(caseId, {
        finalized_by: 'Auditor',
        acknowledge_warnings: acknowledge,
        note,
      })
      if (result.requiresConfirmation) {
        setConfirming(
          (result.warnings ?? []).map((w) => ({ code: w.code, message: w.message, count: w.count })),
        )
        return
      }
      setConfirming(null)
      onRefresh()
      onGoToReport()
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not finalize the investigation.')
    } finally {
      setBusy(null)
    }
  }

  async function act(part: RegisterPart, action: RegisterAction, reason: string) {
    setBusy(part.key); setError(null)
    try {
      await investigationApi.registerDecision(caseId, part.key, action, reason)
      onRefresh()
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'The decision was not recorded.')
    } finally {
      setBusy(null)
    }
  }

  async function removeFinding(findingId: string) {
    setBusy(findingId); setError(null)
    try {
      await investigationApi.deleteFinding(caseId, findingId)
      onRefresh()
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'The finding was not removed.')
    } finally {
      setBusy(null)
    }
  }

  const findingsById = useMemo(
    () => new Map(view.findings.map((finding) => [finding.id, finding])),
    [view.findings],
  )

  const addButton = (
    <button type="button" className="btn-secondary py-1 text-xs" disabled={finalized}
            onClick={() => setComposing({})}>
      <PlusIcon /> Add finding
    </button>
  )

  const composer = composing ? (
    <AddFindingModal
      caseId={caseId}
      period={auditPeriod}
      editing={composing.editing}
      onSaved={onRefresh}
      onClose={() => setComposing(null)}
    />
  ) : null

  if (loadError && !register) {
    return <StateNotice tone="error" title="Could not load the findings" message={loadError} />
  }
  if (!register) {
    return <StateNotice tone="loading" title="Loading" message="Gathering everything the case raised." />
  }

  const all = [...register.items, ...register.below]
  if (all.length === 0 && register.limits.length === 0) {
    return (
      <>
        <EmptyState
          title="Nothing to conclude yet"
          message="Run the investigation. Everything any check, comparison or line of enquiry raises will appear here - and anything the audit found that nothing raised, you can add yourself."
          action={addButton}
        />
        {composer}
      </>
    )
  }

  const shown = (items: RegisterItem[]) =>
    source === 'ALL' ? items : items.filter((item) => item.sources.includes(source))
  const bySource = (key: RegisterSource) => all.filter((item) => item.sources.includes(key)).length

  /** The Critical exceptions still open: not a footnote, so they stay open on the panel. */
  const isCritical = (warning: FinalizeWarning) => warning.code === 'OPEN_CRITICAL_EXCEPTIONS'
  const carried = finalized ? undefined : view.warnings.find(isCritical)
  const softer = carried ? view.warnings.filter((warning) => !isCritical(warning)) : view.warnings

  const accounted = register.accounted
  const outputs = Object.values(accounted).reduce((sum, value) => sum + value, 0)
  const threshold = `SAR ${Number(register.threshold).toLocaleString('en-GB', { maximumFractionDigits: 0 })}`

  const rowProps = {
    busy,
    readOnly: finalized,
    findingsById,
    onAct: (part: RegisterPart, action: RegisterAction, reason: string) => void act(part, action, reason),
    onOpen,
    onEdit: (finding: Finding) => setComposing({ editing: finding }),
    onRemove: (findingId: string) => void removeFinding(findingId),
  }

  return (
    <div className="space-y-5">
      {error ? <StateNotice tone="error" title="Could not record" message={error} /> : null}

      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-xs text-slate-500">
          Everything the checks, the comparisons and the investigation raised, one item per cause.
          Anything else the audit found is yours to add.
        </p>
        {addButton}
      </div>

      <section className="grid gap-px overflow-hidden rounded-xl border border-slate-200 bg-slate-200 sm:grid-cols-4">
        <Summary label="To decide" value={count(register.counts.TO_DECIDE ?? 0)}
                 sub={`VAT ${sar(register.totals.to_decide ?? null)}`} />
        <Summary label="To investigate" value={count(register.counts.TO_INVESTIGATE ?? 0)}
                 sub={`VAT ${sar(register.totals.to_investigate ?? null)}`} />
        <Summary label="Confirmed findings" value={count(view.counters.findings)}
                 sub={view.counters.confirmedVatImpact
                   ? `VAT ${sar(view.counters.confirmedVatImpact)} · only these reach the report`
                   : 'Only these reach the report'}
                 strong />
        <Summary label="Accounted for" value={count(outputs)}
                 sub={`${count((accounted.item ?? 0) + (accounted.part ?? 0))} listed · ${count(accounted.below ?? 0)} below ${threshold} · ${count(accounted.limit ?? 0)} limits · ${count(accounted.setAside ?? 0)} set aside`} />
      </section>

      {register.determinations.length > 0 ? (
        <Notice tone="warn">
          A position has been recorded on a request the taxpayer did not answer. It goes into the report
          with the outcome; the items below are still yours to decide.
        </Notice>
      ) : null}

      <div className="flex flex-wrap items-center gap-2" role="group" aria-label="Filter by source">
        <SourceButton label={`All (${all.length})`} active={source === 'ALL'} onClick={() => setSource('ALL')} />
        {SOURCES.filter((key) => bySource(key) > 0).map((key) => (
          <SourceButton key={key}
                        label={`${register.sourceLabels[key] ?? key} (${bySource(key)})`}
                        active={source === key}
                        onClick={() => setSource(key)} />
        ))}
      </div>

      {BUCKETS.map((bucket) => {
        const items = shown(register.items.filter((item) => item.bucket === bucket.key))
        if (items.length === 0) return null
        const title = `${register.bucketLabels[bucket.key] ?? bucket.key} (${items.length})`
        return bucket.open ? (
          <Panel key={bucket.key} title={title} subtitle={bucket.blurb}>
            <ItemList items={items} {...rowProps} />
          </Panel>
        ) : (
          <details key={bucket.key} className="rounded-xl border border-slate-200 bg-white">
            <summary className="cursor-pointer px-5 py-3 text-sm font-semibold text-slate-800">
              {title} <span className="ml-2 text-xs font-normal text-slate-500">{bucket.blurb}</span>
            </summary>
            <ItemList items={items} {...rowProps} />
          </details>
        )
      })}

      {shown(register.below).length > 0 ? (
        <Panel
          title={`Below ${threshold} (${shown(register.below).length})`}
          subtitle={`Differences and measurements under the ${threshold} materiality threshold, each its own item. Still yours to decide.`}
        >
          <ItemList items={shown(register.below)} {...rowProps} />
        </Panel>
      ) : null}

      {register.limits.length > 0 ? (
        <details className="rounded-xl border border-slate-200 bg-white">
          <summary className="cursor-pointer px-5 py-3 text-sm font-semibold text-slate-800">
            Limits of the file ({register.limits.length})
            <span className="ml-2 text-xs font-normal text-slate-500">
              What could not be tested and why. Never graded, and never a finding about the taxpayer.
            </span>
          </summary>
          <ul className="divide-y divide-slate-100">
            {register.limits.map((limit) => (
              <li key={limit.key} className="px-5 py-2.5">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-xs font-medium text-slate-800">{limit.title}</span>
                  <Chip label={limit.state} tone="bg-slate-100 text-slate-600 ring-slate-300" />
                </div>
                {limit.summary ? <p className="mt-0.5 text-[11px] text-slate-500">{limit.summary}</p> : null}
              </li>
            ))}
          </ul>
        </details>
      ) : null}

      <Panel title={finalized ? 'Finalized' : 'Sign-off'} subtitle={view.statusLabel}>
        <div className="space-y-3 px-5 py-4">
          {view.blockers.length > 0 ? (
            <div className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-3">
              <p className="text-xs font-semibold text-rose-900">
                {view.blockers.length} thing(s) stand between this case and sign-off
              </p>
              <ul className="mt-1.5 space-y-1 text-xs text-rose-800">
                {view.blockers.map((blocker) => <li key={blocker.code}>· {blocker.message}</li>)}
              </ul>
            </div>
          ) : null}

          {carried ? (
            <div className="rounded-lg border border-amber-200 bg-amber-50 px-4 py-3">
              <p className="text-xs font-semibold text-amber-900">
                Signing off carries {count(carried.count)} open Critical exception(s)
              </p>
              <p className="mt-1 text-xs text-amber-800">{carried.message}</p>
            </div>
          ) : null}

          {(register.counts.TO_DECIDE ?? 0) + (register.counts.TO_INVESTIGATE ?? 0) > 0 && !finalized ? (
            <p className="text-xs text-slate-600">
              {count((register.counts.TO_DECIDE ?? 0) + (register.counts.TO_INVESTIGATE ?? 0))} item(s) above
              are still undecided. Signing off records them as outstanding; they do not reach the report.
            </p>
          ) : null}

          {softer.length > 0 ? (
            <details className="text-xs">
              <summary className="cursor-pointer text-slate-600">
                {softer.length} warning(s) - these never block, but are recorded
              </summary>
              <ul className="mt-1.5 space-y-1 text-slate-500">
                {softer.map((warning) => <li key={warning.code}>· {warning.message}</li>)}
              </ul>
            </details>
          ) : null}

          {confirming ? (
            <div className="rounded-lg border border-amber-300 bg-amber-50 px-4 py-3">
              <p className="text-sm font-semibold text-amber-900">Finalize with these outstanding?</p>
              <ul className="mt-1.5 space-y-1 text-xs text-amber-900/90">
                {confirming.map((warning) => <li key={warning.code}>· {warning.message}</li>)}
              </ul>
              <p className="mt-2 text-xs text-slate-600">
                They will be recorded against the finalized version as outstanding at finalization.
              </p>
              <div className="mt-3 flex flex-wrap gap-2">
                <button type="button" className="btn-primary py-1 text-xs" disabled={busy === 'finalize'}
                        onClick={() => void finalize(true)}>
                  {busy === 'finalize' ? 'Finalizing…' : 'Yes, finalize'}
                </button>
                <button type="button" className="btn-secondary py-1 text-xs"
                        onClick={() => setConfirming(null)}>
                  Keep working
                </button>
              </div>
            </div>
          ) : null}

          {finalized ? (
            <div className="flex flex-wrap items-center gap-3">
              <button type="button" className="btn-primary py-1 text-xs" onClick={onGoToReport}>
                Open the audit report
              </button>
              <span className="text-xs text-slate-500">
                Finalized by {view.finalizedBy}. The report on the next tab is built from this version.
              </span>
            </div>
          ) : (
            <div className="space-y-2">
              <label className="block">
                <span className="text-[11px] font-medium text-slate-600">
                  A note for the record (optional)
                </span>
                <input id="finalize-note" value={note} onChange={(event) => setNote(event.target.value)}
                       placeholder="Anything the next reader should know."
                       className="field-input mt-1 text-sm" />
              </label>
              <button type="button" className="btn-primary py-1 text-xs"
                      disabled={busy === 'finalize' || view.blockers.length > 0 || confirming !== null}
                      onClick={() => void finalize(false)}>
                {busy === 'finalize' ? 'Finalizing…' : 'Finalize the investigation'}
              </button>
              <p className="text-xs text-slate-500">
                The Report tab fills in once this is done - a report drawn from live analysis would
                carry items nobody has decided on.
              </p>
            </div>
          )}
        </div>
      </Panel>

      <Notice>
        Only findings a person confirmed reach the report. An item to decide or to investigate is a question
        nobody has answered yet, and never becomes an adjustment on its own.
      </Notice>

      {composer}
    </div>
  )
}

function Summary({ label, value, sub, strong = false }: { label: string; value: string; sub: string; strong?: boolean }) {
  return (
    <div className="bg-white px-5 py-4">
      <p className="text-[11px] tracking-wide text-slate-500 uppercase">{label}</p>
      <p className="mt-1">
        <Figure value={value} className={`text-lg font-semibold ${strong ? 'text-rose-700' : ''}`} />
      </p>
      <p className="mt-0.5 text-[11px] text-slate-400">{sub}</p>
    </div>
  )
}

function SourceButton({ label, active, onClick }: { label: string; active: boolean; onClick: () => void }) {
  return (
    <button type="button" onClick={onClick} aria-pressed={active}
            className={`rounded-full px-3 py-1 text-xs font-medium ring-1 ring-inset transition ${
              active ? 'bg-slate-900 text-white ring-slate-900' : 'bg-white text-slate-700 ring-slate-300 hover:bg-slate-50'
            }`}>
      {label}
    </button>
  )
}

interface RowProps {
  busy: string | null
  readOnly: boolean
  findingsById: Map<string, Finding>
  onAct: (part: RegisterPart, action: RegisterAction, reason: string) => void
  onOpen?: (workbench: string) => void
  onEdit: (finding: Finding) => void
  onRemove: (findingId: string) => void
}

function ItemList({ items, ...props }: { items: RegisterItem[] } & RowProps) {
  return (
    <ul className="divide-y divide-slate-100">
      {items.map((item) => <ItemRow key={item.key} item={item} {...props} />)}
    </ul>
  )
}

function figureOf(amount: string | null, vat: string | null): { label: string; value: string } {
  if (vat !== null) return { label: 'VAT', value: sar(vat) }
  if (amount !== null) return { label: 'Amount', value: sar(amount) }
  return { label: 'Amount', value: '-' }
}

function ItemRow({ item, ...props }: { item: RegisterItem } & RowProps) {
  const [open, setOpen] = useState(false)
  const lead = item.parts[0]
  const related = item.parts.slice(1)
  const figure = figureOf(item.amount, item.vat)

  return (
    <li className="px-5 py-3">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            {item.severity ? <Chip label={item.severity} tone={SEVERITY_STYLES[item.severity]} /> : null}
            <span className="text-sm font-medium text-slate-900">{item.title}</span>
          </div>
          <div className="mt-1 flex flex-wrap items-center gap-1.5">
            {item.sources.map((key, index) => (
              <Chip key={key} label={item.sourceLabels[index] ?? key} tone={SOURCE_TONE[key]} />
            ))}
            <span className="text-[11px] text-slate-500">
              {KIND_LABELS[item.kind] ?? item.kind}{item.reference ? ` · ${item.reference}` : ''} · {lead.state}
            </span>
          </div>
          {item.summary ? <p className="mt-1 text-xs text-slate-600">{item.summary}</p> : null}
          <p className="mt-1 text-[11px] text-slate-500">{item.why}</p>
          {lead.note ? <p className="mt-1 text-[11px] text-amber-800">{lead.note}</p> : null}
        </div>
        <div className="shrink-0 text-right">
          <p className="text-[11px] text-slate-500">{figure.label}</p>
          <Figure value={figure.value} className="text-xs" />
          {item.live ? <p className="text-[10px] text-teal-700">measured as the file stands now</p> : null}
          {item.position ? <p className="text-[10px] text-slate-500">the refund claimed - not added up</p> : null}
          {item.derived ? <p className="text-[10px] text-slate-500">a net position - not added up</p> : null}
        </div>
      </div>

      <PartActions part={lead} {...props} />

      {related.length > 0 ? (
        <div className="mt-2">
          <button type="button" className="text-[11px] font-medium text-slate-600 underline-offset-2 hover:underline"
                  aria-expanded={open} onClick={() => setOpen(!open)}>
            {open ? 'Hide' : 'Show'} {related.length} more that found this
          </button>
          {open ? (
            <ul className="mt-2 space-y-2 border-l-2 border-slate-200 pl-3">
              {related.map((part) => {
                const partFigure = figureOf(part.amount, part.vat)
                return (
                  <li key={part.key}>
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <div className="min-w-0 flex-1">
                        <p className="text-xs text-slate-800">
                          <span className="font-medium">{KIND_LABELS[part.kind] ?? part.kind}</span>
                          {part.reference ? <span className="text-slate-500"> · {part.reference}</span> : null}
                          <span className="text-slate-500"> · {part.state}</span>
                        </p>
                        <p className="text-xs text-slate-600">{part.title}</p>
                        {part.note ? <p className="text-[11px] text-amber-800">{part.note}</p> : null}
                      </div>
                      <div className="shrink-0 text-right">
                        <p className="text-[10px] text-slate-500">{partFigure.label}</p>
                        <Figure value={partFigure.value} className="text-[11px]" />
                      </div>
                    </div>
                    <PartActions part={part} {...props} />
                  </li>
                )
              })}
            </ul>
          ) : null}
        </div>
      ) : null}
    </li>
  )
}

function PartActions({ part, busy, readOnly, findingsById, onAct, onOpen, onEdit, onRemove }: { part: RegisterPart } & RowProps) {
  const [asking, setAsking] = useState<RegisterAction | null>(null)
  const [reason, setReason] = useState('')
  const finding = part.ids.findingId ? findingsById.get(part.ids.findingId) : undefined
  const authored = finding !== undefined && finding.origin === 'AUDITOR_ADDED'
  const workbench = part.workbench && part.workbench !== 'findings' ? WORKBENCH_LABELS[part.workbench] : undefined

  if (readOnly) {
    return workbench && onOpen ? (
      <div className="mt-2">
        <button type="button" className="text-[11px] text-slate-600 hover:underline" onClick={() => onOpen(part.workbench)}>
          {workbench}
        </button>
      </div>
    ) : null
  }

  if (asking) {
    const needsReason = asking === 'NOT_A_FINDING'
    return (
      <div className="mt-2 rounded-lg border border-slate-200 bg-slate-50 p-3">
        <label className="block" htmlFor={`reason-${part.key}`}>
          <span className="text-[11px] font-medium text-slate-600">
            {needsReason ? 'Why is it not a finding? (required)' : 'Why are you confirming it? (optional)'}
          </span>
        </label>
        <textarea id={`reason-${part.key}`} value={reason} onChange={(event) => setReason(event.target.value)}
                  rows={2} className="field-input mt-1 text-xs" />
        <div className="mt-2 flex flex-wrap gap-2">
          <button type="button" className="btn-primary py-1 text-xs"
                  disabled={busy === part.key || (needsReason && !reason.trim())}
                  onClick={() => { onAct(part, asking, reason); setAsking(null); setReason('') }}>
            {ACTION_LABELS[asking]}
          </button>
          <button type="button" className="btn-secondary py-1 text-xs" onClick={() => { setAsking(null); setReason('') }}>
            Cancel
          </button>
        </div>
      </div>
    )
  }

  if (part.actions.length === 0 && !authored && !(workbench && onOpen)) return null

  return (
    <div className="mt-2 flex flex-wrap items-center gap-2">
      {part.actions.map((action) => (
        <button key={action} type="button"
                className={action === 'CONFIRM' ? 'btn-primary py-1 text-xs' : 'btn-secondary py-1 text-xs'}
                disabled={busy === part.key}
                onClick={() => (action === 'REOPEN' ? onAct(part, action, '') : setAsking(action))}>
          {ACTION_LABELS[action]}
        </button>
      ))}
      {authored && finding ? (
        <>
          <button type="button" className="btn-secondary py-1 text-xs" disabled={busy === finding.id}
                  onClick={() => onEdit(finding)}>
            Edit
          </button>
          <button type="button" className="btn-secondary py-1 text-xs" disabled={busy === finding.id}
                  onClick={() => onRemove(finding.id)}>
            Remove
          </button>
        </>
      ) : null}
      {workbench && onOpen ? (
        <button type="button" className="text-[11px] text-slate-600 hover:underline" onClick={() => onOpen(part.workbench)}>
          {workbench}
        </button>
      ) : null}
    </div>
  )
}
