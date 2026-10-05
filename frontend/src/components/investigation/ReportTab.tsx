import { useEffect, useState } from 'react'
import { investigationApi } from '../../investigation/api'
import { sar } from '../../investigation/display'
import { formatDateTime } from '../../lib/format'
import type {
  AuditReport, Determination, ReportBlock, ReportTemplate,
} from '../../investigation/types'
import { DownloadIcon } from '../Icons'
import { StateNotice } from '../StateNotice'
import { PenaltyModal, type PenaltyDecision } from './PenaltyModal'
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
  DRAFTED: 'Drafted - review',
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
  const [determinations, setDeterminations] = useState<Determination[]>([])
  /**
   * The penalty question, open over whichever template it was opened for.
   *
   * It used to stand between the auditor and their report: the button opened
   * this, the position was required, and nothing was generated until one was
   * picked. That is the wrong order. An auditor wanting a draft has usually not
   * settled the penalty yet - it is the last thing decided, not the first - and
   * a screen that withholds the report until they choose is a screen that gets a
   * position picked to make it stop asking, which is worse than no answer.
   *
   * So drafting drafts. The position defaults to "to be determined", which is a
   * real answer rather than a missing one and which the report states on its
   * face, and this opens from the penalty panel when the auditor is ready to
   * settle it.
   */
  const [asking, setAsking] = useState<{ templateKey?: string } | null>(null)

  useEffect(() => {
    if (!finalized) return
    let cancelled = false
    Promise.all([
      investigationApi.report(caseId),
      investigationApi.reportTemplates(caseId),
      // Shown on the penalty screen, never selected from. The report prints
      // these positions in its own section whatever is chosen, so an auditor
      // whose choice contradicts one should see that where they choose.
      investigationApi.determinations(caseId).catch(() => [] as Determination[]),
    ])
      .then(([current, available, decided]) => {
        if (cancelled) return
        setTemplates(available)
        setDeterminations(decided)
        setError(null)
        setReport(current)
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

  if (!loaded) {
    return <StateNotice tone="loading" title="Loading" message="Fetching the report." />
  }

  /**
   * The only path to a new version: drafting, redrafting, changing the template,
   * and setting the penalty all come through here with a penalty to record.
   *
   * It is always given one because `draft()` on the server writes whatever it is
   * given and never reads the superseded row - so a redraft that sent nothing
   * would convert a stated referral into "to be determined" in one click and
   * leave the only copy of the figure on a row nothing shows.
   */
  async function generate(decision: PenaltyDecision, templateKey?: string) {
    setBusy(true)
    setError(null)
    try {
      setReport(await investigationApi.draftReport(caseId, decision, templateKey))
      setAsking(null)
    } catch (cause) {
      // The modal is left open with what was typed still in the boxes, because
      // closing would make them retype it. Nothing about the penalty is refused
      // any more - a shape that cannot go on the page is recorded and withheld
      // from it - so what reaches here is the outcome no longer being finalized,
      // or the request not arriving.
      setError(cause instanceof Error ? cause.message : 'Could not draft the report.')
    } finally {
      setBusy(false)
    }
  }

  /**
   * The penalty the current version already states, for a redraft to carry.
   *
   * `draft()` on the server writes what it is given and never reads the
   * superseded row, so a redraft that sent nothing would convert a stated
   * referral into "to be determined" in one click and leave the only copy of the
   * figure on a row nothing shows.
   */
  function currentPenalty(): PenaltyDecision {
    return {
      position: report?.penaltyPosition ?? 'TO_BE_DETERMINED',
      amount: report?.penaltyAmount ?? null,
      reason: report?.penaltyReason ?? '',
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
              : 'Populated from the finalized outcome. The penalty is set on the report once you have one - it is the last thing settled, not the first.'}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {report ? <Chip label={report.status} tone={SOURCE_TONE.POPULATED} /> : null}
          {templates.length > 1 ? (
            <select
              // Changing it produces a version, carrying the penalty the current
              // one already states. It looks like a preference and is an action,
              // which is why the version number moves when it is used.
              defaultValue={report?.templateKey ?? templates[0]?.key}
              onChange={(event) => void generate(currentPenalty(), event.target.value)}
              className="field-input w-auto py-1 text-xs"
              aria-label="Report template"
            >
              {templates.map((template) => (
                <option key={template.key} value={template.key}>{template.name}</option>
              ))}
            </select>
          ) : null}
          {/* Drafts. It does not ask anything first: the penalty is the last
              thing an auditor settles and the report says so until they do. A
              redraft carries the penalty the current version already states, so
              pressing it never quietly converts a stated referral back into "to
              be determined". */}
          <button type="button" disabled={busy}
                  onClick={() => { setError(null); void generate(currentPenalty(), report?.templateKey) }}
                  className={report ? 'btn-secondary' : 'btn-primary'}>
            {report ? 'Redraft from outcome' : 'Draft audit report'}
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

          <PenaltyPanel report={report} onChange={() => { setError(null); setAsking({ templateKey: report.templateKey }) }} />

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

      {asking ? (
        <PenaltyModal
          report={report}
          determinations={determinations}
          busy={busy}
          error={error}
          onClose={() => { setAsking(null); setError(null) }}
          onGenerate={(decision) => void generate(decision, asking.templateKey)}
        />
      ) : null}
    </div>
  )
}

const PENALTY_LABELS: Record<string, string> = {
  NOT_APPLICABLE: 'Not applicable',
  TO_BE_DETERMINED: 'To be determined',
  REFERRED: 'Referred for penalty',
}

/**
 * The penalty this version states, and where it came from.
 *
 * Its own panel rather than a line in the header, because the reason is prose
 * and because the document below carries a second penalty statement: the
 * "Penalty consideration" field also lists the positions recorded on each
 * unanswered request. Both are real and they answer different questions, so
 * this says which one this is.
 *
 * Changing it means redrafting. There is no path that edits these three fields
 * on an existing version - they are written when a version is created - so the
 * button says so rather than letting an auditor discover it by losing their
 * block edits.
 */
/**
 * Whether this report states the penalty, read back rather than assumed.
 *
 * The export writes out section blocks, so a penalty that reaches no block
 * reaches no document. On the supplied template it lands in "Penalties
 * imposed" under Audit Outcome, a section that always renders - but the
 * template is the client's to replace and the field is not always written, so
 * this reads the block back. There are three answers and the auditor needs all
 * three: it went on the page; the template has nowhere to put it; or it was
 * withheld, which is the one they would otherwise find out from the download.
 */
function carriage(report: AuditReport): string {
  const block = report.sections
    .flatMap((section) => section.blocks)
    .find((candidate) => candidate.fieldSource === 'report.penalty')
  if (!block) {
    return 'This report\u2019s template has no field for a penalty, so the exported document will not state it. What you set is on the case record and on the event log.'
  }
  if (block.value) {
    return `Written into "${block.label}" below, and into the Word export with it.`
  }
  // Empty for one of two reasons, and they are not the same news. A position
  // that imposed nothing states nothing - which is how an ordinary audit reads
  // and needs no explaining. A penalty that does not hold together was kept off
  // the page deliberately, and the block's guidance carries the server's
  // sentence saying which half does not hold.
  if (report.penaltyPosition !== 'REFERRED' && !report.penaltyAmount) {
    return `Nothing was imposed, so "${block.label}" below states nothing and the Word export is silent about it.`
  }
  return `Withheld from "${block.label}" below, so the Word export does not state it. ${block.guidance}`
}

function PenaltyPanel({ report, onChange }: { report: AuditReport; onChange: () => void }) {
  return (
    <Panel
      title="The penalty on this version"
      subtitle="Set on the report once you have one - it is the last thing an audit settles, not the first. The platform computes none and proposes none."
    >
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0 space-y-1">
          <p className="text-sm font-semibold text-slate-900">
            {PENALTY_LABELS[report.penaltyPosition] ?? report.penaltyPosition}
            {report.penaltyAmount ? <> · SAR {sar(report.penaltyAmount)}</> : null}
          </p>
          {report.penaltyReason ? (
            <p className="text-xs whitespace-pre-wrap text-slate-600">{report.penaltyReason}</p>
          ) : (
            <p className="text-xs text-slate-500">
              No reason recorded, which is what a position carrying no amount needs.
            </p>
          )}
          <p className="text-[11px] text-slate-400">{carriage(report)}</p>
        </div>
        <button type="button" className="btn-ghost shrink-0" onClick={onChange}>
          Change the penalty - redrafts
        </button>
      </div>
    </Panel>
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
