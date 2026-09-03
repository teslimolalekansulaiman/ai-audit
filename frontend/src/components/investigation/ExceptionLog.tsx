/**
 * The exception log the rules spec defines, and the two things beside it that
 * stop it being read as more than it is.
 *
 * A list of exceptions on its own invites one wrong conclusion: that what is
 * not listed is clean. It is not - it may be a rule that could not run because
 * a document is missing, or one that has not been written. So three things sit
 * on this screen together and always will:
 *
 *   what fired      - the exceptions, worst first
 *   what is waiting - rules blocked on a document, and which one
 *   what was checked - every rule that ran, including the ones that declined
 *
 * The blocking banner is the one piece with teeth: an open Critical refuses
 * sign-off while the investigation has concluded nothing, and one still
 * standing when it does conclude is recorded as carried open, undecided.
 */

import { useCallback, useEffect, useState } from 'react'
import { investigationApi } from '../../investigation/api'
import {
  EXCEPTION_STATUS_STYLES, RULE_STATUS_STYLES, SEVERITY_STYLES,
  count, documentLabel, humanise, sar,
} from '../../investigation/display'
import type {
  ConsolidatedIssue, DocumentCoverage, DocumentObservation, ExceptionLogView, ExceptionStatus,
  PendingRule, RuleOutcome, SpecException,
} from '../../investigation/types'
import { ChevronIcon } from '../Icons'
import { Chip, EmptyState, Figure, Notice, Panel } from './primitives'

/**
 * Which half of the log to render.
 *
 * `lead` is what an auditor came for: what blocks sign-off, what is true of the
 * file as a whole, and the dispositions they may record. `scope` is what the
 * round could and could not reach - defensible, and read second. `all` keeps
 * the original single-block behaviour for callers that want it.
 *
 * Split rather than duplicated: one fetch, one rebuild of the rules, two
 * placements. Rendering the component twice would run the rulebook twice.
 */
export type LogPart = 'all' | 'lead' | 'scope'

export function ExceptionLog({
  caseId,
  phase,
  emptyTitle,
  emptyMessage,
  part = 'all',
}: {
  caseId: string
  phase?: 1 | 2
  emptyTitle: string
  emptyMessage: string
  part?: LogPart
}) {
  const [view, setView] = useState<ExceptionLogView | null>(null)
  const [error, setError] = useState<string | null>(null)
  // Bumped to ask for a fresh run; the effect below is the only thing that fetches.
  const [runs, setRuns] = useState(0)
  const [answered, setAnswered] = useState(-1)
  const reload = useCallback(() => setRuns((value) => value + 1), [])
  // Derived rather than a third piece of state, so "running" can never be left
  // true by a request that was cancelled before it settled.
  const busy = answered !== runs

  useEffect(() => {
    let cancelled = false
    investigationApi
      .exceptionLog(caseId, phase)
      .then((value) => {
        if (cancelled) return
        setView(value)
        setError(null)
      })
      .catch((cause: unknown) => {
        if (!cancelled) setError(cause instanceof Error ? cause.message : 'Could not run the rules.')
      })
      .finally(() => {
        if (!cancelled) setAnswered(runs)
      })
    return () => {
      cancelled = true
    }
  }, [caseId, phase, runs])

  if (error) {
    return <Notice tone="warn">{error}</Notice>
  }
  if (view === null) {
    return <EmptyState title="Running the rulebook…" message="Checking this case against the audit rules." />
  }

  const live = view.exceptions.filter((found) => found.stillPresent)
  const withdrawn = view.exceptions.filter((found) => !found.stillPresent)
  const liveIssues = (view.issues ?? []).filter((issue) => issue.stillPresent)
  // Drill-down: the members are the exception rows themselves, so an issue can
  // open into the transactions under it without a second fetch.
  const byId = new Map(view.exceptions.map((found) => [found.id, found]))
  const showLead = part === 'all' || part === 'lead'
  const showScope = part === 'all' || part === 'scope'

  const nothingHeld = view.documentsHeld.length === 0
  const hidden = (view.counts.withdrawn ?? 0) - withdrawn.length

  return (
    <div className="space-y-4">
      {showScope ? <Coverage view={view} busy={busy} onRefresh={reload} /> : null}

      {showLead && view.blocking.length > 0 ? <BlockingBanner blocking={view.blocking} /> : null}

      {/*
        What kind of file this is, before anything judges what is in it. An
        anonymised extract explains a whole screen of identifier findings, and
        an auditor told that once reads past them.
      */}
      {showLead ? <ObservationPanel observations={view.observations ?? []} /> : null}

      {/*
        What the files gave us, before what the rules made of it. A verdict is
        only ever a statement about the columns that were there to read.
      */}
      {showScope ? <CoveragePanel coverage={view.coverage ?? []} /> : null}

      {!showLead ? null : nothingHeld ? (
        <EmptyState title={emptyTitle} message={emptyMessage} />
      ) : liveIssues.length === 0 ? (
        <Notice>
          No exceptions from the {count(view.outcomes.length)} rule(s) that ran. This is not a clean bill
          of health on its own — see what could not run below.
        </Notice>
      ) : (
        /* Collapsed, because the Investigation section already carries these
           causes with their transactions, evidence and regulation. What only
           lives here is the disposition - accepting an exception with a reason,
           or marking it resolved - which is what the sign-off gate counts. An
           auditor reading the checks is not shown the same issues a third time;
           one who has come to dispose of one opens it. */
        <details className="overflow-hidden rounded-xl border border-slate-200 bg-white">
          <summary className="cursor-pointer px-5 py-3.5 text-sm text-slate-700 transition hover:bg-slate-50">
            <span className="font-medium text-slate-900">Record a disposition</span>
            <span className="ml-2 text-xs text-slate-500">
              {live.length > liveIssues.length
                ? `${count(liveIssues.length)} cause(s) behind ${count(live.length)} affected transactions`
                : `${count(liveIssues.length)} open against this case`}
              {' · accept with a reason, or mark resolved'}
            </span>
          </summary>
          <ul className="divide-y divide-slate-100 border-t border-slate-100">
            {liveIssues.map((issue) => (
              <IssueRow
                key={issue.key}
                caseId={caseId}
                issue={issue}
                members={byId}
                onDecided={reload}
              />
            ))}
          </ul>
        </details>
      )}

      {showScope ? <PendingPanel pending={view.pending} /> : null}
      {showScope ? <OutcomesPanel outcomes={view.outcomes} /> : null}

      {showScope && hidden > 0 ? (
        <Notice>
          {count(hidden)} earlier exception(s) are no longer raised by the current data and had not been
          worked on, so they are not listed. Nothing you have touched is ever hidden.
        </Notice>
      ) : null}

      {showScope && withdrawn.length > 0 ? (
        <Panel
          title="No longer raised"
          subtitle="Raised earlier, not by the current data, and worked on since. Kept, because a finding that disappeared when a file was replaced is worth asking about."
        >
          <ul className="divide-y divide-slate-100">
            {withdrawn.map((found) => (
              <ExceptionRow key={found.id} caseId={caseId} found={found} onDecided={reload} />
            ))}
          </ul>
        </Panel>
      ) : null}
    </div>
  )
}

/** What the rulebook had to work with, before anything it concluded. */
function Coverage({ view, busy, onRefresh }: { view: ExceptionLogView; busy: boolean; onRefresh: () => void }) {
  const ran = view.outcomes.filter((o) => o.status !== 'NOT_RUN').length
  const declined = view.outcomes.length - ran
  // Against the whole rulebook, not against the subset that happened to be
  // eligible. "7 rules ran" reads as thorough until you know it is 7 of 63.
  const total = view.outcomes.length + view.pending.length

  return (
    <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white px-5 py-3">
      <div className="min-w-0 space-y-1">
        <p className="text-sm text-slate-700">
          {count(ran)} of {count(total)} rule(s) reached a verdict
          {declined > 0 ? `, ${count(declined)} could not` : ''}
          {view.pending.length > 0 ? `, ${count(view.pending.length)} waiting on a document` : ''}.
        </p>
        <p className="flex flex-wrap items-center gap-1.5 text-xs text-slate-500">
          {view.documentsHeld.length === 0 ? (
            'No documents attached.'
          ) : (
            <>
              <span>Reading:</span>
              {view.documentsHeld.map((kind) => (
                <Chip key={kind} label={documentLabel(kind)} tone="bg-slate-100 text-slate-600 ring-slate-200" />
              ))}
            </>
          )}
        </p>
      </div>
      <button
        type="button"
        onClick={onRefresh}
        disabled={busy}
        className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-medium text-slate-700 transition hover:bg-slate-50 disabled:opacity-50"
      >
        {busy ? 'Running…' : 'Re-run rules'}
      </button>
    </div>
  )
}

function BlockingBanner({ blocking }: { blocking: SpecException[] }) {
  const total = blocking.reduce((sum, found) => sum + Number(found.amountSar ?? 0), 0)
  return (
    <div className="rounded-xl border border-rose-200 bg-rose-50 px-5 py-4">
      <p className="text-sm font-semibold text-rose-900">
        {count(blocking.length)} Critical exception(s) are open and undecided.
      </p>
      <p className="mt-1 text-xs text-rose-800">
        {total > 0 ? `SAR ${sar(total)} at stake. ` : ''}
        Each must be resolved, or accepted with a reason recorded against the auditor accepting it.
        One still open at sign-off is recorded on the finalized version as carried open.
      </p>
    </div>
  )
}

function ExceptionRow({
  caseId,
  found,
  onDecided,
}: {
  caseId: string
  found: SpecException
  onDecided: () => void
}) {
  const [open, setOpen] = useState(false)
  return (
    <li className={found.stillPresent ? '' : 'opacity-60'}>
      <button
        type="button"
        onClick={() => setOpen((value) => !value)}
        className="flex w-full items-start gap-3 px-5 py-3 text-left transition hover:bg-slate-50"
      >
        <ChevronIcon className={`mt-0.5 h-4 w-4 shrink-0 text-slate-400 transition ${open ? '' : '-rotate-90'}`} />
        <span className="min-w-0 flex-1">
          <span className="flex flex-wrap items-center gap-2">
            <Chip label={found.severity} tone={SEVERITY_STYLES[found.severity]} />
            <span className="font-mono text-xs text-slate-500">{found.ruleId}</span>
            <Chip
              label={humanise(found.status)}
              tone={EXCEPTION_STATUS_STYLES[found.status] ?? 'bg-slate-100 text-slate-600 ring-slate-200'}
            />
            {found.unconfirmedReason ? (
              <Chip label="Not re-confirmed" tone="bg-amber-50 text-amber-800 ring-amber-200" />
            ) : null}
            {found.owner ? <span className="text-xs text-slate-500">· {found.owner}</span> : null}
          </span>
          <span className="mt-1 block text-sm text-slate-800">{found.description}</span>
          <span className="mt-0.5 block font-mono text-xs text-slate-500">{found.evidenceRef}</span>
          {found.unconfirmedReason ? (
            <span className="mt-1.5 block rounded border border-amber-200 bg-amber-50 px-2 py-1 text-[11px] leading-snug text-amber-900">
              Not re-confirmed by the latest data: {found.unconfirmedReason}
            </span>
          ) : null}
        </span>
        <Figure value={found.amountSar ? sar(found.amountSar) : '—'} className="mt-0.5 shrink-0" />
      </button>

      {open ? (
        <div className="space-y-3 border-t border-slate-100 bg-slate-50/60 px-5 py-4">
          {found.remediation ? (
            <p className="text-xs text-slate-700">
              <span className="font-medium text-slate-900">Remediation: </span>
              {found.remediation}
            </p>
          ) : null}

          {Object.keys(found.detail).length > 0 ? (
            <dl className="grid gap-x-6 gap-y-1 text-xs sm:grid-cols-2">
              {Object.entries(found.detail).map(([key, value]) => (
                <div key={key} className="flex gap-2">
                  <dt className="w-40 shrink-0 text-slate-500">{humanise(key)}</dt>
                  <dd className="min-w-0 flex-1 font-mono text-slate-700">{value}</dd>
                </div>
              ))}
            </dl>
          ) : null}

          {found.note ? (
            <p className="rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs text-slate-700">
              <span className="font-medium">Note: </span>
              {found.note}
              {found.resolvedBy ? <span className="text-slate-500"> — {found.resolvedBy}</span> : null}
            </p>
          ) : null}

          <Decision caseId={caseId} found={found} onDecided={onDecided} />
        </div>
      ) : null}
    </li>
  )
}

const STATUSES: ExceptionStatus[] = ['OPEN', 'IN_PROGRESS', 'RESOLVED', 'ACCEPTED']

function Decision({
  caseId,
  found,
  onDecided,
}: {
  caseId: string
  found: SpecException
  onDecided: () => void
}) {
  const [status, setStatus] = useState<ExceptionStatus>(found.status)
  const [owner, setOwner] = useState(found.owner)
  const [note, setNote] = useState(found.note)
  const [saving, setSaving] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)

  // Accepting means signing off a return the rulebook says is wrong. A reason
  // is required so the decision is attributable later.
  const needsReason = status === 'ACCEPTED' && note.trim() === ''

  async function save() {
    setSaving(true)
    setProblem(null)
    try {
      await investigationApi.decideException(caseId, found.id, { status, owner, note })
      onDecided()
    } catch (error) {
      setProblem(error instanceof Error ? error.message : 'Could not record the decision.')
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="space-y-2 rounded-lg border border-slate-200 bg-white p-3">
      <div className="flex flex-wrap items-center gap-2">
        {STATUSES.map((option) => (
          <button
            key={option}
            type="button"
            onClick={() => setStatus(option)}
            className={`rounded-full px-2.5 py-1 text-[11px] font-medium ring-1 ring-inset transition ${
              status === option
                ? EXCEPTION_STATUS_STYLES[option]
                : 'bg-white text-slate-500 ring-slate-200 hover:bg-slate-50'
            }`}
          >
            {humanise(option)}
          </button>
        ))}
        <input
          value={owner}
          onChange={(event) => setOwner(event.target.value)}
          placeholder="Owner"
          className="min-w-0 flex-1 rounded-lg border border-slate-300 px-2.5 py-1 text-xs"
        />
      </div>

      <textarea
        value={note}
        onChange={(event) => setNote(event.target.value)}
        rows={2}
        placeholder={status === 'ACCEPTED' ? 'Reason for accepting (required)' : 'Note (optional)'}
        className={`w-full rounded-lg border px-2.5 py-1.5 text-xs ${
          needsReason ? 'border-rose-300 bg-rose-50/40' : 'border-slate-300'
        }`}
      />

      {problem ? <p className="text-xs text-rose-700">{problem}</p> : null}

      <div className="flex items-center justify-between gap-3">
        <p className="text-[11px] text-slate-500">
          {needsReason
            ? 'Accepting a finding without correcting it needs a reason on the record.'
            : 'Resolved means the error was corrected. Accepted means it was not, and you decided to live with it.'}
        </p>
        <button
          type="button"
          onClick={() => void save()}
          disabled={saving || needsReason}
          className="shrink-0 rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-medium text-white transition hover:bg-slate-700 disabled:opacity-40"
        >
          {saving ? 'Saving…' : 'Record'}
        </button>
      </div>
    </div>
  )
}

/** What one more upload would buy the auditor. */
function PendingPanel({ pending }: { pending: PendingRule[] }) {
  const [open, setOpen] = useState(false)
  if (pending.length === 0) return null

  // Grouped by the document that would unblock them, because "upload the bank
  // statement to start 8 more checks" is actionable and a list of rule ids is not.
  const byDocument = new Map<string, PendingRule[]>()
  for (const rule of pending) {
    for (const kind of rule.waitingFor) {
      const existing = byDocument.get(kind) ?? []
      existing.push(rule)
      byDocument.set(kind, existing)
    }
  }
  const ordered = [...byDocument.entries()].sort((a, b) => b[1].length - a[1].length)

  return (
    <Panel
      title="Waiting on a document"
      subtitle={`${count(pending.length)} rule(s) cannot run yet`}
      action={
        <button
          type="button"
          onClick={() => setOpen((value) => !value)}
          className="text-xs font-medium text-slate-600 hover:text-slate-900"
        >
          {open ? 'Hide rules' : 'Show rules'}
        </button>
      }
    >
      <ul className="divide-y divide-slate-100">
        {ordered.map(([kind, rules]) => (
          <li key={kind} className="px-5 py-3">
            <div className="flex items-center justify-between gap-3">
              <span className="text-sm font-medium text-slate-800">{documentLabel(kind)}</span>
              <span className="text-xs text-slate-500">
                would start {count(rules.length)} check(s)
              </span>
            </div>
            {open ? (
              <ul className="mt-2 space-y-1">
                {rules.map((rule) => (
                  <li key={rule.ruleId} className="flex items-start gap-2 text-xs">
                    <span className="font-mono text-slate-500">{rule.ruleId}</span>
                    <span className="min-w-0 flex-1 text-slate-600">{rule.formula}</span>
                    {!rule.needsAll ? (
                      <Chip label="any one document" tone="bg-sky-50 text-sky-700 ring-sky-200" />
                    ) : null}
                  </li>
                ))}
              </ul>
            ) : null}
          </li>
        ))}
      </ul>
    </Panel>
  )
}

/**
 * Every rule that ran, and every rule that declined to.
 *
 * The declining ones are the point. A rule that could not look reports why in
 * a sentence, and showing that instead of a tick is what stops an auditor
 * reading a missing document as a clean result.
 */
function OutcomesPanel({ outcomes }: { outcomes: RuleOutcome[] }) {
  const [open, setOpen] = useState(false)
  if (outcomes.length === 0) return null

  const declined = outcomes.filter((outcome) => outcome.status === 'NOT_RUN')
  const shown = open ? outcomes : declined

  return (
    <Panel
      title="What was checked"
      subtitle={
        declined.length > 0
          ? `${count(declined.length)} rule(s) ran but could not reach a conclusion`
          : `${count(outcomes.length)} rule(s) examined this case`
      }
      action={
        <button
          type="button"
          onClick={() => setOpen((value) => !value)}
          className="text-xs font-medium text-slate-600 hover:text-slate-900"
        >
          {open ? 'Only the inconclusive' : `All ${count(outcomes.length)}`}
        </button>
      }
    >
      {shown.length === 0 ? (
        <p className="px-5 py-4 text-xs text-slate-500">Every rule that ran reached a conclusion.</p>
      ) : (
        <ul className="divide-y divide-slate-100">
          {shown.map((outcome) => (
            <li key={outcome.ruleId} className="flex items-start gap-3 px-5 py-2.5">
              <Chip label={humanise(outcome.status)} tone={RULE_STATUS_STYLES[outcome.status]} />
              <span className="min-w-0 flex-1">
                <span className="flex flex-wrap items-baseline gap-2">
                  <span className="font-mono text-xs text-slate-500">{outcome.ruleId}</span>
                  <span className="text-xs text-slate-400">{outcome.domain}</span>
                </span>
                <span className="mt-0.5 block text-xs text-slate-700">
                  {outcome.skippedReason ?? outcome.formula}
                </span>
                {outcome.skippedReason === null && outcome.evaluated > 0 ? (
                  <span className="mt-0.5 block text-[11px] text-slate-400">
                    {count(outcome.evaluated)} examined · tolerance {outcome.tolerance}
                  </span>
                ) : null}
                {Object.entries(outcome.metrics).map(([key, value]) => (
                  <span key={key} className="mt-0.5 block text-[11px] text-amber-700">
                    {value}
                  </span>
                ))}
              </span>
            </li>
          ))}
        </ul>
      )}
    </Panel>
  )
}

/**
 * What kind of file this is, before anything judges what is in it.
 *
 * Sits above the issues because it changes how they read. An anonymised
 * extract makes every identifier check fire on every row, and those findings
 * are about the substitution rather than about the taxpayer — told that once,
 * an auditor reads past a screen of them; not told it, they work through
 * seventy-eight rows before working it out.
 */
/**
 * What each document supplied, field by field.
 *
 * The population every verdict below is a statement about. A register carrying
 * eight of its fourteen declared fields will pass a great many checks, and each
 * of those passes covers a narrower file than it appears to — so the gaps are
 * listed before the verdicts, with the checks each gap cost named against it.
 */
function CoveragePanel({ coverage }: { coverage: DocumentCoverage[] }) {
  const [open, setOpen] = useState<string | null>(null)
  if (coverage.length === 0) return null

  return (
    <section className="rounded-xl border border-slate-200 bg-white">
      <header className="border-b border-slate-200 px-5 py-3">
        <h3 className="text-sm font-semibold text-slate-900">What the files gave us to check</h3>
        <p className="mt-0.5 text-xs text-slate-500">
          A check can only speak for the columns it had. Fields the file did not supply are listed
          first, with the checks their absence cost.
        </p>
      </header>
      <ul className="divide-y divide-slate-100">
        {coverage.map((document) => {
          const isOpen = open === document.document
          const gaps = document.fields.filter((f) => !isCarried(f.state))
          return (
            <li key={document.document}>
              <button
                type="button"
                onClick={() => setOpen(isOpen ? null : document.document)}
                aria-expanded={isOpen}
                className="flex w-full items-start gap-3 px-5 py-3 text-left transition hover:bg-slate-50"
              >
                <ChevronIcon className={`mt-0.5 h-4 w-4 shrink-0 text-slate-400 transition ${isOpen ? 'rotate-90' : ''}`} />
                <span className="min-w-0 flex-1">
                  <span className="flex flex-wrap items-baseline gap-2">
                    <span className="text-sm font-medium text-slate-900">
                      {documentLabel(document.document)}
                    </span>
                    <span className="text-xs text-slate-500">{count(document.rows)} row(s)</span>
                  </span>
                  <span className="mt-0.5 block text-xs text-slate-600">{document.headline}</span>
                </span>
                {gaps.length > 0 ? (
                  <Chip
                    label={`${count(gaps.length)} not supplied`}
                    tone="bg-amber-50 text-amber-800 ring-amber-200"
                  />
                ) : (
                  <Chip label="Complete" tone="bg-emerald-50 text-emerald-700 ring-emerald-200" />
                )}
              </button>

              {isOpen ? (
                <div className="border-t border-slate-100 bg-slate-50/60 px-5 py-3">
                  {/* The other direction: columns the file carried that no
                      canonical field was bound to. As likely a gap in our
                      vocabulary as a column nobody needs, so they are named
                      rather than judged. */}
                  {document.extraColumns?.length > 0 ? (
                    <p className="mb-2.5 text-xs text-amber-800">
                      {document.extraColumns.length} column(s) in this file are read by no check:{' '}
                      <span dir="auto">{document.extraColumns.join(', ')}</span>.
                    </p>
                  ) : null}
                  <ul className="space-y-2">
                    {document.fields.map((entry) => (
                      <li key={entry.name} className="flex items-start gap-2.5">
                        <Chip label={humanise(entry.state)} tone={STATE_TONES[entry.state] ?? STATE_TONES.ABSENT} />
                        <span className="min-w-0 flex-1">
                          <span className="block text-xs text-slate-700">{entry.statement}</span>
                          {entry.costs.length > 0 ? (
                            <span className="mt-0.5 block text-[11px] text-amber-800">
                              Without it these checks could not run: {entry.costs.join(', ')}.
                            </span>
                          ) : null}
                        </span>
                        {entry.required ? (
                          <span className="text-[10px] font-medium uppercase tracking-wide text-slate-400">
                            Required
                          </span>
                        ) : null}
                      </li>
                    ))}
                  </ul>
                </div>
              ) : null}
            </li>
          )
        })}
      </ul>
    </section>
  )
}

/** Whether a field state means the rules had something to read.

    SUPPLIED counts: the file did carry the column, and only this report cannot
    say how full it is. Counting it as a gap would put the taxpayer's file at
    fault for a detail of our own plumbing. */
function isCarried(state: string): boolean {
  return state !== 'EMPTY' && state !== 'ABSENT' && state !== 'NOT_IN_REGISTER'
}

const STATE_TONES: Record<string, string> = {
  COMPLETE: 'bg-emerald-50 text-emerald-700 ring-emerald-200',
  PARTIAL: 'bg-amber-50 text-amber-800 ring-amber-200',
  EMPTY: 'bg-amber-50 text-amber-800 ring-amber-200',
  ABSENT: 'bg-slate-100 text-slate-600 ring-slate-200',
  SUPPLIED: 'bg-sky-50 text-sky-700 ring-sky-200',
  NOT_IN_REGISTER: 'bg-slate-100 text-slate-500 ring-slate-200',
}

function ObservationPanel({ observations }: { observations: DocumentObservation[] }) {
  if (observations.length === 0) return null
  return (
    <section className="rounded-xl border border-amber-200 bg-amber-50/60">
      <header className="border-b border-amber-200 px-5 py-3">
        <h3 className="text-sm font-semibold text-amber-900">What these documents are</h3>
        <p className="mt-0.5 text-xs text-amber-900/70">
          Established before any rule ran. Read this first — it explains findings below that are
          about the file rather than about the taxpayer.
        </p>
      </header>
      <ul className="divide-y divide-amber-200/70">
        {observations.map((observation, index) => (
          <li key={index} className="px-5 py-3">
            <div className="flex flex-wrap items-baseline gap-2">
              <Chip
                label={humanise(observation.kind)}
                tone="bg-amber-100 text-amber-900 ring-amber-300"
              />
              <span className="text-xs text-amber-900/60">{documentLabel(observation.document)}</span>
              {observation.suppresses && observation.covers > 0 ? (
                <Chip
                  label={`${count(observation.covers)} row(s) not tested`}
                  tone="bg-white text-amber-900 ring-amber-300"
                />
              ) : null}
            </div>
            <p className="mt-1 text-sm text-amber-950">{observation.statement}</p>
            <p className="mt-1 text-xs leading-relaxed text-amber-900/80">{observation.consequence}</p>
            {observation.suppresses && observation.covers > 0 ? (
              <p className="mt-1.5 text-xs leading-relaxed text-amber-900/80">
                Checks on that field are withheld for those rows rather than reported against the
                taxpayer. Any row of this register that kept a real value is still tested, and{' '}
                {observation.qualifies.length > 0
                  ? `${observation.qualifies.join(', ')} say how much of the population they could reach.`
                  : 'the affected checks say how much of the population they could reach.'}
              </p>
            ) : null}
          </li>
        ))}
      </ul>
    </section>
  )
}

/**
 * One cause, and every transaction under it.
 *
 * Opens into the affected rows, because a consolidated count an auditor cannot
 * drill into is a statistic. The decision is recorded once against the cause
 * and written to every exception it covers.
 */
function IssueRow({
  caseId,
  issue,
  members,
  onDecided,
}: {
  caseId: string
  issue: ConsolidatedIssue
  members: Map<string, SpecException>
  onDecided: () => void
}) {
  const [open, setOpen] = useState(false)
  const sev = issue.severity.toLowerCase()
  const rows = issue.memberIds.map((id) => members.get(id)).filter((r): r is SpecException => !!r)

  return (
    <li className={issue.stillPresent ? '' : 'opacity-60'}>
      <button
        type="button"
        onClick={() => setOpen((value) => !value)}
        className="flex w-full items-start gap-3 px-5 py-3 text-left transition hover:bg-slate-50"
      >
        <ChevronIcon className={`mt-0.5 h-4 w-4 shrink-0 text-slate-400 transition ${open ? '' : '-rotate-90'}`} />
        <span className="min-w-0 flex-1">
          <span className="flex flex-wrap items-center gap-2">
            <Chip label={issue.severity} tone={SEVERITY_STYLES[issue.severity]} />
            <span className="font-mono text-xs text-slate-500">{issue.ruleId}</span>
            <Chip
              label={humanise(issue.status)}
              tone={EXCEPTION_STATUS_STYLES[issue.status] ?? 'bg-slate-100 text-slate-600 ring-slate-200'}
            />
            {issue.count > 1 ? (
              <span className="text-xs font-medium text-slate-600">
                {count(issue.count)} transactions
              </span>
            ) : null}
            {issue.owners.map((owner) => (
              <span key={owner} className="text-xs text-slate-500">· {owner}</span>
            ))}
          </span>
          <span className="mt-1 block text-sm text-slate-800">{issue.headline}</span>
          {issue.count > 1 ? (
            <span className="mt-0.5 block text-xs text-slate-500">e.g. {issue.example}</span>
          ) : null}
          {issue.qualifiedBy.map((why, index) => (
            <span
              key={index}
              className="mt-1.5 block rounded border border-amber-200 bg-amber-50 px-2 py-1 text-[11px] leading-snug text-amber-900"
            >
              {why}
            </span>
          ))}
        </span>
        <Figure
          value={issue.exposure ? sar(issue.exposure) : '—'}
          className={`mt-0.5 shrink-0 ${sev === 'critical' ? 'text-rose-700' : ''}`}
        />
      </button>

      {open ? (
        <div className="space-y-3 border-t border-slate-100 bg-slate-50/60 px-5 py-4">
          {issue.remediation ? (
            <p className="text-xs text-slate-700">
              <span className="font-medium text-slate-900">Remediation: </span>
              {issue.remediation}
            </p>
          ) : null}
          {issue.priced > 0 && issue.priced < issue.count ? (
            <p className="text-xs text-slate-600">
              {count(issue.priced)} of {count(issue.count)} affected transactions state an amount;
              the exposure covers only those.
            </p>
          ) : null}

          {rows.length > 0 ? (
            <div className="overflow-hidden rounded-lg border border-slate-200 bg-white">
              <p className="border-b border-slate-200 bg-slate-50 px-3 py-1.5 text-[11px] font-medium tracking-wide text-slate-500 uppercase">
                Affected transactions
              </p>
              <ul className="max-h-80 divide-y divide-slate-100 overflow-y-auto">
                {rows.map((row) => (
                  <li key={row.id} className="flex items-start gap-3 px-3 py-2">
                    <span className="font-mono text-[11px] text-slate-500">{row.evidenceRef}</span>
                    <span className="min-w-0 flex-1 text-xs text-slate-700">{row.description}</span>
                    <Figure
                      value={row.amountSar ? sar(row.amountSar) : '—'}
                      className="shrink-0 text-[11px]"
                    />
                  </li>
                ))}
              </ul>
            </div>
          ) : null}

          <IssueDecision caseId={caseId} issue={issue} onDecided={onDecided} />
        </div>
      ) : null}
    </li>
  )
}

/** One judgement about the cause, written to every transaction under it. */
function IssueDecision({
  caseId,
  issue,
  onDecided,
}: {
  caseId: string
  issue: ConsolidatedIssue
  onDecided: () => void
}) {
  const [status, setStatus] = useState<ExceptionStatus>(issue.status)
  const [owner, setOwner] = useState(issue.owners[0] ?? '')
  const [note, setNote] = useState('')
  const [saving, setSaving] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)

  const needsReason = status === 'ACCEPTED' && note.trim() === ''

  async function save() {
    setSaving(true)
    setProblem(null)
    try {
      await investigationApi.decideIssue(caseId, issue.key, { status, owner, note })
      onDecided()
    } catch (cause) {
      setProblem(cause instanceof Error ? cause.message : 'Could not record the decision.')
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="space-y-2 rounded-lg border border-slate-200 bg-white p-3">
      <div className="flex flex-wrap items-center gap-2">
        {STATUSES.map((option) => (
          <button
            key={option}
            type="button"
            onClick={() => setStatus(option)}
            className={`rounded-full px-2.5 py-1 text-[11px] font-medium ring-1 ring-inset transition ${
              status === option
                ? EXCEPTION_STATUS_STYLES[option]
                : 'bg-white text-slate-500 ring-slate-200 hover:bg-slate-50'
            }`}
          >
            {humanise(option)}
          </button>
        ))}
        <input
          value={owner}
          onChange={(event) => setOwner(event.target.value)}
          placeholder="Owner"
          className="min-w-0 flex-1 rounded-lg border border-slate-300 px-2.5 py-1 text-xs"
        />
      </div>

      <textarea
        value={note}
        onChange={(event) => setNote(event.target.value)}
        rows={2}
        placeholder={status === 'ACCEPTED' ? 'Reason for accepting (required)' : 'Note (optional)'}
        className={`w-full rounded-lg border px-2.5 py-1.5 text-xs ${
          needsReason ? 'border-rose-300 bg-rose-50/40' : 'border-slate-300'
        }`}
      />

      {problem ? <p className="text-xs text-rose-700">{problem}</p> : null}

      <div className="flex items-center justify-between gap-3">
        <p className="text-[11px] text-slate-500">
          {issue.count > 1
            ? `Applies to all ${count(issue.count)} transactions under this cause.`
            : 'Applies to this transaction.'}
        </p>
        <button
          type="button"
          onClick={() => void save()}
          disabled={saving || needsReason}
          className="shrink-0 rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-medium text-white transition hover:bg-slate-700 disabled:opacity-40"
        >
          {saving ? 'Saving…' : 'Record'}
        </button>
      </div>
    </div>
  )
}
