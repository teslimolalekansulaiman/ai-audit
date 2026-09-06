import { useEffect, useState } from 'react'
import { investigationApi } from '../../investigation/api'
import { formatDateTime } from '../../lib/format'
import type { AuditReport, ReportBlock, ReportTemplate } from '../../investigation/types'
import { DownloadIcon } from '../Icons'
import { StateNotice } from '../StateNotice'
import { Chip, EmptyState, Notice, Panel } from './primitives'

const SOURCE_TONE: Record<string, string> = {
  POPULATED: 'bg-brand-50 text-brand-700 ring-brand-200',
  AUDITOR_EDITED: 'bg-sky-50 text-sky-700 ring-sky-200',
  NEEDS_AUDITOR_INPUT: 'bg-amber-50 text-amber-800 ring-amber-200',
  DRAFTED: 'bg-violet-50 text-violet-700 ring-violet-200',
}
const SOURCE_LABEL: Record<string, string> = {
  POPULATED: 'From the case',
  AUDITOR_EDITED: 'Auditor',
  NEEDS_AUDITOR_INPUT: 'Needs auditor input',
  // Distinct from Populated on purpose: one came from the case record, the
  // other was written from the confirmed findings and needs reading.
  DRAFTED: 'Drafted — review',
}

/**
 * The report becomes available only once the investigation is finalized, and is
 * always populated into a template rather than composed freely.
 */
export function ReportTab({
  caseId, finalized, onGoToOutcome, onDrafted,
}: {
  caseId: string
  /**
   * Whether the outcome is signed off, or null while that is still being
   * fetched. Null is not false: telling an auditor their investigation is not
   * finalized because the answer has not arrived yet is a statement about the
   * case made from the absence of one, and on a slow case it is simply wrong.
   */
  finalized: boolean | null
  onGoToOutcome: () => void
  /** Takes the auditor to the outcome letter this tab just drafted. */
  onDrafted?: () => void
}) {
  const [report, setReport] = useState<AuditReport | null>(null)
  const [templates, setTemplates] = useState<ReportTemplate[]>([])
  const [loaded, setLoaded] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [reload] = useState(0)
  /**
   * The first draft writes itself.
   *
   * A finalized outcome is everything a first version needs, so making the
   * auditor press a button to produce it adds a step that can only go one way.
   * Only the first: every version after it is a redraft the auditor asked for,
   * because a redraft discards edits they have made in these boxes.
   */
  const [drafting, setDrafting] = useState(false)

  useEffect(() => {
    if (!finalized) return
    let cancelled = false
    Promise.all([investigationApi.report(caseId), investigationApi.reportTemplates(caseId)])
      .then(async ([current, available]) => {
        if (cancelled) return
        setTemplates(available)
        setError(null)
        if (current) {
          setReport(current)
          return
        }
        // Nothing drafted yet, and the outcome is signed off - which is
        // everything a first version needs. Drafting it here rather than
        // behind a button removes a step that could only ever go one way.
        setDrafting(true)
        try {
          const first = await investigationApi.draftReport(caseId)
          if (!cancelled) setReport(first)
        } catch (cause) {
          // Not fatal: the manual button is still there, so say what happened
          // and let the auditor try it rather than showing an empty screen.
          if (!cancelled) {
            setError(cause instanceof Error ? cause.message : 'Could not draft the report.')
          }
        } finally {
          if (!cancelled) setDrafting(false)
        }
      })
      .catch((cause: unknown) => {
        if (!cancelled) setError(cause instanceof Error ? cause.message : 'Could not load the report.')
      })
      .finally(() => { if (!cancelled) setLoaded(true) })
    return () => { cancelled = true }
  }, [caseId, finalized, reload])

  if (finalized === null) {
    return (
      <StateNotice tone="loading" title="Loading" message="Checking whether the outcome is finalized." />
    )
  }

  if (!finalized) {
    return (
      <EmptyState
        title="The audit report opens once the investigation is finalized"
        message="A report drafted from live analysis would carry flags the auditor has not decided on, and issues later resolved. Work the findings and finalize the investigation first."
        action={
          <button type="button" onClick={onGoToOutcome} className="btn-primary">
            Go to Findings
          </button>
        }
      />
    )
  }

  if (!loaded || drafting) {
    return (
      <StateNotice
        tone="loading"
        title={drafting ? 'Drafting' : 'Loading'}
        message={drafting ? 'Building the report from the finalized outcome.' : 'Fetching the report.'}
      />
    )
  }

  async function draft(templateKey?: string) {
    setBusy(true)
    setError(null)
    try {
      setReport(await investigationApi.draftReport(caseId, templateKey))
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not draft the report.')
    } finally {
      setBusy(false)
    }
  }

  async function saveBlock(sectionKey: string, blockKey: string, value: string) {
    setReport(await investigationApi.updateReport(caseId, {
      section_key: sectionKey, block_key: blockKey, value,
    }))
  }

  async function download() {
    setBusy(true)
    setError(null)
    try {
      await investigationApi.downloadReport(caseId)
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not export the report.')
    } finally {
      setBusy(false)
    }
  }

  async function approve() {
    setBusy(true)
    try {
      setReport(await investigationApi.updateReport(caseId, {
        status: 'APPROVED', approved_by: 'Auditor',
      }))
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not approve the report.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="space-y-5">
      {error ? <StateNotice tone="error" title="Something went wrong" message={error} /> : null}

      <section className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-slate-200 bg-white px-5 py-4">
        <div className="min-w-0">
          <p className="text-sm font-semibold text-slate-900">
            {report ? report.templateName : 'No report drafted yet'}
          </p>
          <p className="mt-0.5 text-xs text-slate-500">
            {report
              ? `Version ${report.version} · built from investigation outcome v${report.outcomeVersion} · ${
                  report.fieldsNeedingInput} field(s) need auditor input`
              : 'The draft is populated from the finalized investigation outcome.'}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {report ? <Chip label={report.status} tone={SOURCE_TONE.POPULATED} /> : null}
          {templates.length > 1 ? (
            <select
              defaultValue={report?.templateKey ?? templates[0]?.key}
              onChange={(event) => void draft(event.target.value)}
              className="field-input w-auto py-1 text-xs"
              aria-label="Report template"
            >
              {templates.map((template) => (
                <option key={template.key} value={template.key}>{template.name}</option>
              ))}
            </select>
          ) : null}
          <button type="button" disabled={busy} onClick={() => void draft(report?.templateKey)}
                  className={report ? 'btn-secondary' : 'btn-primary'}>
            {busy ? 'Working…' : report ? 'Redraft from outcome' : 'Draft audit report'}
          </button>
          {report ? (
            <button type="button" disabled={busy} onClick={() => void download()}
                    className="btn-secondary">
              <DownloadIcon className="h-4 w-4" />
              Download as Word
            </button>
          ) : null}
          {report && report.status !== 'APPROVED' ? (
            <button type="button" disabled={busy} onClick={() => void approve()} className="btn-primary">
              Approve report
            </button>
          ) : null}
        </div>
      </section>

      {report ? (
        <>
          {report.fieldsNeedingInput > 0 ? (
            <Notice tone="warn">
              <span className="text-xs">
                {report.fieldsNeedingInput} field(s) are marked as needing auditor input. The case
                does not hold this information, so nothing has been written into them.
              </span>
            </Notice>
          ) : null}

          {report.sections.map((section) => (
            <Panel key={section.key} title={section.title} subtitle={section.guidance}>
              <div className="space-y-3">
                {section.blocks.map((block) => (
                  <BlockEditor
                    key={`${block.key}:${block.value}`}
                    block={block}
                    onSave={(value) => saveBlock(section.key, block.key, value)}
                  />
                ))}
              </div>
            </Panel>
          ))}

          <Panel
            title="Traceability"
            subtitle="Internal only. Each report finding, back to the analysis behind it."
          >
            {Object.keys(report.traceability).length ? (
              <ul className="space-y-2 text-xs">
                {Object.entries(report.traceability).map(([id, chain]) => {
                  const link = chain as Record<string, unknown>
                  return (
                    <li key={id} className="rounded-lg bg-slate-50 px-3 py-2">
                      <p className="font-mono text-[11px] font-semibold text-slate-700">
                        {String(link.flag_code ?? '')} · round {String(link.round_number ?? '')}
                      </p>
                      <p className="mt-1 text-slate-600">
                        {(link.rules as string[] | undefined)?.join(' · ') || 'No rules recorded.'}
                      </p>
                      {(link.evidence_received as string[] | undefined)?.length ? (
                        <p className="mt-0.5 text-slate-500">
                          Evidence: {(link.evidence_received as string[]).join(', ')}
                        </p>
                      ) : null}
                    </li>
                  )
                })}
              </ul>
            ) : (
              <p className="text-xs text-slate-500">No confirmed findings to trace.</p>
            )}
          </Panel>

          <p className="text-[11px] text-slate-400">
            Last updated {formatDateTime(report.updatedAt)}
            {report.approvedAt ? ` · approved by ${report.approvedBy}` : ''}
          </p>
        </>
      ) : null}

      {/* The taxpayer-facing output, kept separate from the report itself: this
          report is internal, and what the taxpayer is told is a letter. */}
      <OutcomeLetterButton caseId={caseId} onDrafted={onDrafted} />
    </div>
  )
}

/**
 * Drafts the letter that tells the taxpayer the outcome, and goes to it.
 *
 * Drawn from the confirmed findings and nothing else - the reasoning, the flag
 * codes and the internal report stay on this side. It lands in the same box as
 * every other letter, under Audit outcome, so what the taxpayer was told sits
 * in one list whether it asked for a register or closed the audit.
 */
function OutcomeLetterButton({
  caseId,
  onDrafted,
}: {
  caseId: string
  onDrafted?: () => void
}) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function draft() {
    setBusy(true); setError(null)
    try {
      await investigationApi.draftFindingsLetter(caseId, {})
      onDrafted?.()
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not draft the letter.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <Panel
      title="The letter to the taxpayer"
      subtitle="Drawn from the confirmed findings. The internal report above is not sent."
    >
      <div className="flex flex-wrap items-center gap-3 px-5 py-4">
        <button type="button" className="btn-secondary" disabled={busy} onClick={() => void draft()}>
          {busy ? 'Drafting…' : 'Draft the email to the taxpayer'}
        </button>
        <p className="text-xs text-slate-500">
          Opens under Documents → Correspondence to taxpayer, as an Audit outcome, for you to edit
          and send.
        </p>
        {error ? <p className="text-[11px] text-rose-600">{error}</p> : null}
      </div>
    </Panel>
  )
}

function BlockEditor({ block, onSave }: { block: ReportBlock; onSave: (value: string) => Promise<void> }) {
  // Remounted by the parent when the stored value changes, so the draft state
  // starts from the right place instead of being reset in an effect.
  const [value, setValue] = useState(block.value)
  const [dirty, setDirty] = useState(false)
  const [busy, setBusy] = useState(false)

  const long = block.value.length > 90 || block.value.includes('\n') || block.source !== 'POPULATED'

  return (
    <div>
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <span className="text-xs font-medium text-slate-700">{block.label}</span>
        <Chip label={SOURCE_LABEL[block.source]} tone={SOURCE_TONE[block.source]} />
      </div>
      {block.guidance ? (
        <p className="mt-0.5 text-[11px] text-amber-700">{block.guidance}</p>
      ) : null}
      {long ? (
        <textarea
          value={value}
          rows={Math.min(12, Math.max(3, value.split('\n').length + 1))}
          onChange={(event) => { setValue(event.target.value); setDirty(true) }}
          className="field-input mt-1 resize-y font-sans text-sm"
        />
      ) : (
        <input
          value={value}
          onChange={(event) => { setValue(event.target.value); setDirty(true) }}
          className="field-input mt-1 text-sm"
        />
      )}
      {dirty ? (
        <button
          type="button"
          disabled={busy}
          onClick={() => { setBusy(true); void onSave(value).finally(() => { setBusy(false); setDirty(false) }) }}
          className="btn-primary mt-1.5 py-1 text-xs"
        >
          {busy ? 'Saving…' : 'Save'}
        </button>
      ) : null}
    </div>
  )
}
