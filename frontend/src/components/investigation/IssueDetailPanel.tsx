import { useEffect, useState } from 'react'
import { useModalDismiss } from '../../hooks/useModalDismiss'
import { investigationApi } from '../../investigation/api'
import {
  APPLICABILITY_LABELS, OUTCOME_LABELS, OUTCOME_STYLES, RULE_STATUS_STYLES,
  SEVERITY_STYLES, count, humanise, sar,
} from '../../investigation/display'
import type {
  AskKind, AuditorDecisionKind, Citation, DocumentKindOption, FlagDetail, FlagRow, IssueAsk,
  Reassessment, RecommendedAction, Recommendation,
} from '../../investigation/types'
import { CloseIcon } from '../Icons'
import { StateNotice } from '../StateNotice'
import { AffectedLines } from './AffectedLines'
import { IssueLaw } from './IssueLaw'
import { PeriodStrip } from './PeriodStrip'
import { Chip, Figure } from './primitives'
import { SystemReading } from './SystemReading'

/**
 * One issue, opened beside the list rather than inside it.
 *
 * An issue carries a dozen sections - the figures, the transactions, the
 * assessment, the evidence, the regulation, the checks underneath. Expanded in
 * place they pushed every other issue off the screen, so an auditor comparing
 * two of them lost the list while reading one. A panel keeps the list where it
 * was and gives the detail the whole right-hand side.
 *
 * It also ends where the auditor's work ends: with the decision. Reading the
 * evidence and recording what it amounts to are one action, and sending someone
 * to another tab to say "yes, that is a finding" is how a screen full of
 * carefully assembled evidence produces nothing.
 */
export function IssueDetailPanel({
  caseId,
  round,
  flag,
  reassessment,
  requests,
  kindOptions = [],
  onClose,
  onDecided,
  inline = false,
  stickyDecision,
}: {
  caseId: string
  round: number | null
  flag: FlagRow
  reassessment?: Reassessment
  requests: Recommendation[]
  kindOptions?: DocumentKindOption[]
  onClose: () => void
  /** Told what was recorded, in a sentence, for a screen that wants to say so
   *  after its own refresh has redrawn the issue. */
  onDecided: (what?: string) => void
  /**
   * Rendered as the right-hand side of a page rather than over one.
   *
   * The findings page selects an issue on a rail and shows it beside the rail;
   * there is nothing to dismiss and nothing behind it to dim, and freezing the
   * document's scroll would freeze the rail. Everything below the frame - the
   * figures, the evidence, the tool calls, the decision - is the same either
   * way, which is the point of it being a flag rather than a second component.
   */
  inline?: boolean
  /**
   * Keep the decision on screen while the evidence above it scrolls past.
   *
   * The drawer always does: it scrolls on its own, so the bar sticks to its
   * foot. A page decides for itself. The findings page leaves it in the flow;
   * the Investigation inbox, where an issue runs to five sections, keeps it
   * stuck to the foot of what the panel scrolls in - the detail column on a
   * wide screen, the window on a narrow one.
   */
  stickyDecision?: boolean
}) {
  const [detail, setDetail] = useState<FlagDetail | null>(null)
  const [error, setError] = useState<string | null>(null)
  useModalDismiss(onClose, !inline)

  useEffect(() => {
    let cancelled = false
    investigationApi
      .flagDetail(caseId, flag.flagId, round)
      .then((value) => { if (!cancelled) setDetail(value) })
      .catch((cause: unknown) => {
        if (!cancelled) setError(cause instanceof Error ? cause.message : 'Could not load this issue.')
      })
    return () => { cancelled = true }
  }, [caseId, flag.flagId, round])

  const outcome = reassessment?.outcome
  const articles = detail?.basis?.established ? detail.basis.articles.filter(Boolean).join(' · ') : ''

  const body = (
      <aside
        role={inline ? undefined : 'dialog'}
        aria-modal={inline ? undefined : true}
        aria-label={flag.title}
        className={
          inline
            ? 'relative flex w-full flex-col bg-slate-50'
            : 'relative flex h-full w-full max-w-2xl flex-col overflow-y-auto bg-slate-50 shadow-2xl'
        }
      >
        <header
          className={`border-b border-slate-200 bg-white px-6 py-4 ${
            inline ? '' : 'sticky top-0 z-10'
          }`}
        >
          <div className="flex items-start justify-between gap-4">
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-2">
                <Chip label={humanise(flag.severity)} tone={SEVERITY_STYLES[flag.severity]} />
                {outcome ? (
                  <Chip
                    label={OUTCOME_LABELS[outcome]}
                    tone={OUTCOME_STYLES[outcome]}
                    title={
                      reassessment?.settledByAuditor
                        ? `Decided by ${reassessment.decidedBy || 'the auditor'}`
                        : 'The system’s reading. Not a decision.'
                    }
                  />
                ) : null}
              </div>
              <h2 className="mt-1.5 text-base font-semibold text-slate-900">
                {flag.title}
                {/* The article the issue rests on, where one was established.
                    Not what the search merely returned: that is shown below,
                    labelled, and a title is not the place for a maybe. */}
                {articles ? (
                  <span
                    className="ml-2 inline-block rounded-md bg-teal-50 px-1.5 py-0.5 align-middle text-[11px] font-medium text-teal-800 ring-1 ring-teal-200"
                    title="The provision this issue rests on"
                  >
                    {articles}
                  </span>
                ) : null}
              </h2>
              <p className="mt-1 text-sm text-slate-600">{flag.observation}</p>
            </div>
            {inline ? null : (
              <button
                type="button"
                onClick={onClose}
                aria-label="Close"
                className="shrink-0 rounded-lg p-1 text-slate-400 transition hover:bg-slate-100 hover:text-slate-700"
              >
                <CloseIcon />
              </button>
            )}
          </div>

          {/* The figures in a strip of their own rather than loose in a row of
              definition terms. It is the first question an auditor asks of an
              issue - how big is this - and answering it above the fold is what
              lets everything below be read at leisure rather than scanned. */}
          <dl className="mt-3 grid grid-cols-2 gap-px overflow-hidden rounded-lg border border-slate-200 bg-slate-200 sm:grid-cols-4">
            <div className="bg-white px-3 py-2">
              <dt className="text-[10px] tracking-wide text-slate-500 uppercase">Records</dt>
              <dd className="mt-0.5 text-base font-semibold tabular-nums text-slate-900">
                {count(flag.recordsAffected)}
              </dd>
            </div>
            <div className="bg-white px-3 py-2">
              <dt className="text-[10px] tracking-wide text-slate-500 uppercase">Amount affected</dt>
              <dd className="mt-0.5 text-base font-semibold tabular-nums text-slate-900">
                {sar(flag.amountAffected)}
              </dd>
            </div>
            <div className="bg-white px-3 py-2">
              <dt className="text-[10px] tracking-wide text-slate-500 uppercase">
                {flag.vatImpact || !flag.conditionalVat ? 'VAT impact' : 'VAT if confirmed'}
              </dt>
              {flag.vatImpact ? (
                <dd className="mt-0.5 text-base font-semibold tabular-nums text-rose-700">
                  {sar(flag.vatImpact)}
                </dd>
              ) : flag.conditionalVat ? (
                <>
                  <dd className="mt-0.5 text-base font-semibold tabular-nums text-gold-ink">
                    {sar(flag.conditionalVat)}
                  </dd>
                  {/* The figure is arithmetic; whether it is tax is the
                      auditor's, and the sentence saying so travels with it. */}
                  <dd className="mt-0.5 text-[11px] leading-tight text-ink-muted">
                    if {flag.conditionalCondition}
                  </dd>
                </>
              ) : (
                <dd className="mt-0.5 text-xs font-normal text-slate-500 italic">
                  nothing to compute it from
                </dd>
              )}
            </div>
            <div className="bg-white px-3 py-2">
              <dt className="text-[10px] tracking-wide text-slate-500 uppercase">Found by</dt>
              <dd className="mt-1 flex flex-wrap gap-1">
                {foundBy(detail).map((label) => (
                  <span
                    key={label}
                    className="rounded border border-slate-300 bg-slate-50 px-1.5 py-0.5 text-[10px] font-medium text-slate-700"
                  >
                    {label}
                  </span>
                ))}
              </dd>
            </div>
          </dl>
        </header>

        <div className="flex-1 space-y-4 px-6 py-5">
          {error ? <StateNotice tone="error" title="Could not load" message={error} /> : null}
          {!detail && !error ? (
            <StateNotice tone="loading" title="Loading" message="Fetching the detail for this issue." />
          ) : null}

          {detail ? (
            <>
              {reassessment && !reassessment.firstSeen && reassessment.whatChanged ? (
                <Notice>{`Since round ${flag.roundNumber - 1}: ${reassessment.whatChanged}`}</Notice>
              ) : null}

              {/* 1. What was found, and everything that found it. The checks
                  are here rather than in a section of their own at the foot:
                  three of them reaching one gap is the reason this is one issue
                  and not three, and an auditor reading the statement should see
                  that beside it rather than four sections later. */}
              <Step number={1} title="What was found">
                <p className="leading-relaxed text-slate-700">{detail.whyFlagged}</p>

                {detail.reconciliation ? (
                  <dl className="mt-3 grid grid-cols-3 gap-3">
                    <Stat label="Declared" value={sar(detail.reconciliation.declared)} />
                    <Stat label="Reconstructed" value={sar(detail.reconciliation.reconstructed)} />
                    <Stat label="Unexplained" value={sar(detail.reconciliation.unexplained)} emphasis />
                  </dl>
                ) : null}

                {detail.supporting.length > 0 ? (
                  <div className="mt-3 overflow-hidden rounded-lg border border-slate-200 bg-white">
                    <p className="border-b border-slate-200 bg-slate-50 px-3 py-1.5 text-[11px] text-slate-600">
                      {detail.supporting.length === 1
                        ? 'One check reached this.'
                        : `${count(detail.supporting.length)} checks reached this. They are one cause, so they are one issue.`}
                    </p>
                    <ul className="divide-y divide-slate-100">
                      {detail.supporting.map((rule) => (
                        <li key={rule.ruleCode} className="flex flex-wrap items-baseline gap-2 px-3 py-2">
                          <span className="font-mono text-[10px] text-slate-400">{rule.ruleCode}</span>
                          <Chip label={humanise(rule.status)} tone={RULE_STATUS_STYLES[rule.status]} />
                          <span className="min-w-0 flex-1 text-xs leading-relaxed text-slate-600">
                            {rule.summary}
                          </span>
                        </li>
                      ))}
                    </ul>
                  </div>
                ) : null}
              </Step>

              {/* 2. The rows themselves. What an auditor actually opened the
                  card for, and what used to sit below three blocks of prose. */}
              {detail.exceptions.length > 0 ? (
                <Step number={2} title="The transactions">
                  {/* Every dated row at once: the question the picture
                      answers is whether this is a handful of late invoices or
                      a whole file filed against the wrong quarter, and a table
                      read row by row cannot tell the two apart. It draws
                      itself only where the rows carry a period to place them
                      against, so nothing here has to know which checks are
                      about dates. */}
                  <PeriodStrip rows={detail.exceptions} />

                  {/* Each line as the file states it, then what the check
                      measured on it - the same table the check's own panel
                      shows, so a line reads the same wherever it is opened. */}
                  <div className="mt-3">
                    <AffectedLines
                      rows={detail.exceptions}
                      total={Math.max(detail.exceptions.length, detail.row.recordsAffected ?? 0)}
                    />
                  </div>
                </Step>
              ) : null}

              {/* 3. Retrieved from the loaded corpus, never composed - and
                  always here. Where a provision founds the issue it is shown
                  as that; where the search returned passages and none was
                  established they are shown as that, with the reason; and
                  where nothing was searched or found the section says which,
                  rather than leaving a blank that reads the same either way. */}
              <Step number={3} title="What the law says" aside="Retrieved from the regulations, not recalled">
                {detail.basis ? (
                  <IssueLaw basis={detail.basis} />
                ) : detail.citations.length > 0 ? (
                  <LegacyCitations citations={detail.citations} />
                ) : (
                  <IssueLaw basis={null} />
                )}
              </Step>

              {/* 4. Held, missing, asked for, and not covered - one section,
                  because they are four readings of one question and an auditor
                  deciding needs them side by side rather than pages apart. */}
              <Step number={4} title="Evidence">
                <div className="grid gap-4 sm:grid-cols-2">
                  <div>
                    <p className="text-[11px] font-medium text-slate-600">Held</p>
                    <ul className="mt-1 space-y-1">
                      {detail.evidenceAvailable.length === 0
                        ? <li className="text-slate-500">Nothing recorded.</li>
                        : detail.evidenceAvailable.map((item, index) => <li key={index}>· {item}</li>)}
                    </ul>
                  </div>
                  <div>
                    <p className="text-[11px] font-medium text-slate-600">Missing</p>
                    <ul className="mt-1 space-y-1">
                      {detail.evidenceMissing.length === 0
                        ? <li className="text-slate-500">Nothing outstanding.</li>
                        : detail.evidenceMissing.map((item, index) => <li key={index}>· {item}</li>)}
                    </ul>
                  </div>
                </div>

                {requests.length > 0 ? (
                  <div className="mt-3">
                    <p className="text-[11px] font-medium text-slate-600">Asked for to settle this</p>
                    <ul className="mt-1 space-y-1">
                      {requests.map((request) => (
                        <li key={request.id}>· {request.kindLabel} - {request.proves}</li>
                      ))}
                    </ul>
                  </div>
                ) : null}

                {reassessment && reassessment.stillMissing.length > 0 ? (
                  <div className="mt-3 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2">
                    <p className="text-[11px] font-medium text-amber-900">
                      Requested and not covered by anything received
                    </p>
                    <p className="mt-1 font-mono text-[11px] text-amber-800">
                      {reassessment.stillMissing.slice(0, 12).join(', ')}
                      {reassessment.stillMissing.length > 12
                        ? ` +${reassessment.stillMissing.length - 12} more` : ''}
                    </p>
                  </div>
                ) : null}
              </Step>

              {/* 5. Last, and behind a rail. It is advice: an auditor who reads
                  it first reads a hypothesis as a finding, and everything above
                  it is what the decision actually rests on. */}
              {detail.narratives.length > 0 ? (
                <div className="border-l-2 border-violet-400 pl-3">
                  <div className="flex flex-wrap items-center gap-2">
                    <h4 className="text-[11px] font-semibold tracking-wide text-violet-700 uppercase">
                      5 · The system’s reading
                    </h4>
                    <Chip label="Not a decision" tone="bg-violet-50 text-violet-700 ring-violet-200" />
                  </div>
                  <div className="mt-2">
                    <SystemReading narratives={detail.narratives} />
                  </div>
                </div>
              ) : null}
            </>
          ) : null}
        </div>

        <Decision
          caseId={caseId}
          flag={flag}
          reassessment={reassessment}
          kindOptions={kindOptions}
          onDecided={onDecided}
          sticky={stickyDecision ?? !inline}
        />
      </aside>
  )

  if (inline) return body

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-slate-900/40 backdrop-blur-sm">
      <div className="absolute inset-0" onClick={onClose} aria-hidden="true" />
      {body}
    </div>
  )
}

/**
 * The decision, at the foot of the evidence it rests on.
 *
 * Sticky, because the evidence above it is long and the auditor should not have
 * to remember where the buttons were. Only these two record anything: the
 * system's own reading is advisory everywhere it appears, and a finding exists
 * because a person said so.
 */
function Decision({
  caseId, flag, reassessment, kindOptions, onDecided, sticky,
}: {
  caseId: string
  flag: FlagRow
  reassessment?: Reassessment
  kindOptions: DocumentKindOption[]
  onDecided: (what?: string) => void
  /** Stuck to the foot of whatever the panel scrolls in - the drawer, the
   *  inbox's detail column, or the window - for as long as it is in view. */
  sticky: boolean
}) {
  const [busy, setBusy] = useState<AuditorDecisionKind | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [rationale, setRationale] = useState('')
  //: Which ask composer is open, if either. Only one at a time: an auditor
  //  filling in two and submitting one would lose the other silently.
  const [asking, setAsking] = useState<AskKind | null>(null)
  //: What the last ask became, so the panel can say where it went and how many
  //  are now waiting. Without it the button looks like it did nothing.
  const [asked, setAsked] = useState<IssueAsk | null>(null)

  const advice = reassessment?.recommendedAction ?? null

  const settled = reassessment?.settledByAuditor ?? false

  async function decide(decision: AuditorDecisionKind) {
    setBusy(decision); setError(null)
    try {
      await investigationApi.recordDecision(
        caseId,
        flag.flagId,
        decision,
        // The auditor's own words where they gave any. The fallback states what
        // happened and claims no reasoning nobody offered.
        rationale.trim()
          || (decision === 'CONFIRM_FINDING'
            ? 'Confirmed by the auditor from the issue detail, with no further reason recorded.'
            : 'The explanation was accepted by the auditor, with no further reason recorded.'),
      )
      onDecided(decision === 'CONFIRM_FINDING' ? 'Confirmed as a finding' : 'Recorded as not a finding')
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'The decision was not recorded.')
    } finally {
      setBusy(null)
    }
  }

  // Stuck one pixel past the edge it sticks to: a scroll area that lands on a
  // half pixel otherwise shows a hairline of the lines scrolling beneath it.
  return (
    <div
      className={`border-t border-slate-200 bg-white px-6 py-4 ${
        sticky ? 'sticky -bottom-px z-10 shadow-[0_-6px_16px_-12px_rgba(14,36,71,0.35)]' : ''
      }`}
    >
      {error ? (
        <p className="mb-2 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800">
          {error}
        </p>
      ) : null}

      {settled ? (
        <p className="mb-2 text-xs text-slate-600">
          Decided by {reassessment?.decidedBy || 'the auditor'}
          {reassessment?.outcome ? ` - ${OUTCOME_LABELS[reassessment.outcome].toLowerCase()}` : ''}.
          Deciding again replaces it.
        </p>
      ) : (
        <p className="mb-2 text-xs text-slate-600">
          Nothing above is a finding until you say so. Whichever you choose is recorded against your
          name and carries into the report.
        </p>
      )}

      {/* What the engine would do, and why. Advice: every action below stays
          live whatever this says, and an auditor who ignores it is not making
          an error. It is here because four buttons with nothing to choose
          between them is a worse screen than two. */}
      {advice && advice !== 'AWAIT_REPLY' ? (
        <p className="mb-2 rounded-lg border border-sky-200 bg-sky-50 px-3 py-2 text-xs text-sky-900">
          <span className="font-medium">Suggested: {ACTION_LABELS[advice]}.</span>{' '}
          {reassessment?.recommendedBecause}
        </p>
      ) : null}
      {advice === 'AWAIT_REPLY' ? (
        <p className="mb-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">
          {reassessment?.recommendedBecause}
        </p>
      ) : null}

      {asked ? (
        <p className="mb-2 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-900">
          Added to {asked.requestNumber}. {count(asked.pendingItems)} item(s) waiting to go out -
          nothing is sent until you finish the review.
        </p>
      ) : null}

      <label className="block">
        <span className="sr-only">Why</span>
        <input
          value={rationale}
          onChange={(event) => setRationale(event.target.value)}
          placeholder="Why (optional, recorded with the decision)"
          className="field-input text-sm"
        />
      </label>

      <div className="mt-2.5 flex flex-wrap gap-2">
        <button
          type="button"
          className={advice === 'CONFIRM_FINDING' ? 'btn-primary py-1.5 text-xs' : 'btn-secondary py-1.5 text-xs'}
          disabled={busy !== null}
          onClick={() => void decide('CONFIRM_FINDING')}
        >
          {busy === 'CONFIRM_FINDING' ? 'Recording…' : 'Confirm as a finding'}
        </button>
        <button
          type="button"
          className={advice === 'NOT_A_FINDING' ? 'btn-primary py-1.5 text-xs' : 'btn-secondary py-1.5 text-xs'}
          disabled={busy !== null}
          onClick={() => void decide('ACCEPT_EXPLANATION')}
        >
          {busy === 'ACCEPT_EXPLANATION' ? 'Recording…' : 'Not a finding'}
        </button>
        <button
          type="button"
          className={advice === 'ASK_FOR_INFORMATION' ? 'btn-primary py-1.5 text-xs' : 'btn-secondary py-1.5 text-xs'}
          disabled={busy !== null}
          onClick={() => setAsking(asking === 'INFORMATION' ? null : 'INFORMATION')}
        >
          Ask for information
        </button>
        <button
          type="button"
          className={advice === 'ASK_FOR_DOCUMENT' ? 'btn-primary py-1.5 text-xs' : 'btn-secondary py-1.5 text-xs'}
          disabled={busy !== null}
          onClick={() => setAsking(asking === 'DOCUMENT' ? null : 'DOCUMENT')}
        >
          Ask for a document
        </button>
      </div>

      {asking ? (
        <AskComposer
          caseId={caseId}
          flagId={flag.flagId}
          askKind={asking}
          kindOptions={kindOptions}
          suggestedDocumentKind={reassessment?.recommendedDocumentKind ?? null}
          rationale={rationale}
          onCancel={() => setAsking(null)}
          onAsked={(result) => {
            setAsked(result)
            setAsking(null)
            onDecided(
              `Added to ${result.requestNumber}. ${count(result.pendingItems)} item(s) waiting to go out - ` +
              'nothing is sent until you finish the review',
            )
          }}
          onError={setError}
        />
      ) : null}
    </div>
  )
}

/** What each recommended action is called where it is named in a sentence. */
const ACTION_LABELS: Record<Exclude<RecommendedAction, 'AWAIT_REPLY'>, string> = {
  CONFIRM_FINDING: 'confirm as a finding',
  NOT_A_FINDING: 'not a finding',
  ASK_FOR_DOCUMENT: 'ask for a document',
  ASK_FOR_INFORMATION: 'ask for information',
}

/**
 * The small form behind either ask.
 *
 * Deliberately small: what the taxpayer needs is the question, and where a
 * document is wanted, which one. Everything else about the issue is already on
 * the record and travels with the item, so re-typing it here would produce a
 * letter that restates the case file back at the person who cannot see it.
 */
function AskComposer({
  caseId, flagId, askKind, kindOptions, suggestedDocumentKind, rationale, onCancel, onAsked, onError,
}: {
  caseId: string
  flagId: string
  askKind: AskKind
  kindOptions: DocumentKindOption[]
  suggestedDocumentKind: string | null
  rationale: string
  onCancel: () => void
  onAsked: (ask: IssueAsk) => void
  onError: (message: string | null) => void
}) {
  const [question, setQuestion] = useState('')
  const [documentKind, setDocumentKind] = useState(suggestedDocumentKind ?? '')
  const [busy, setBusy] = useState(false)

  async function send() {
    onError(null)
    if (!question.trim()) { onError('Say what is being asked for.'); return }
    if (askKind === 'DOCUMENT' && !documentKind) { onError('Name the document.'); return }
    setBusy(true)
    try {
      onAsked(await investigationApi.askAboutFlag(caseId, flagId, {
        askKind,
        question: question.trim(),
        documentKind: askKind === 'DOCUMENT' ? documentKind : null,
        rationale,
      }))
    } catch (cause) {
      onError(cause instanceof Error ? cause.message : 'The ask was not recorded.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="mt-2.5 rounded-lg border border-slate-200 bg-slate-50 p-3">
      {askKind === 'DOCUMENT' ? (
        <label className="block">
          <span className="text-[11px] font-medium text-slate-600">Which document</span>
          <select
            value={documentKind}
            onChange={(event) => setDocumentKind(event.target.value)}
            className="field-input mt-1 text-sm"
          >
            <option value="">Choose a document…</option>
            {kindOptions.map((option) => (
              <option key={option.value} value={option.value}>{option.label}</option>
            ))}
          </select>
        </label>
      ) : null}

      <label className="mt-2 block">
        <span className="text-[11px] font-medium text-slate-600">
          {askKind === 'DOCUMENT' ? 'What is wanted, and for what period' : 'The question'}
        </span>
        <textarea
          value={question}
          onChange={(event) => setQuestion(event.target.value)}
          rows={2}
          placeholder={askKind === 'DOCUMENT'
            ? 'The bank statements for July to September 2025.'
            : 'What were the six credit notes issued in March for?'}
          className="field-input mt-1 text-sm"
        />
      </label>

      <div className="mt-2 flex gap-2">
        <button type="button" className="btn-primary py-1.5 text-xs" disabled={busy} onClick={() => void send()}>
          {busy ? 'Adding…' : 'Add to the request'}
        </button>
        <button type="button" className="btn-secondary py-1.5 text-xs" disabled={busy} onClick={onCancel}>
          Cancel
        </button>
      </div>
      <p className="mt-2 text-[11px] text-slate-500">
        Nothing is sent now. This waits with the other asks until you finish the review.
      </p>
    </div>
  )
}

/**
 * One numbered step of the panel.
 *
 * Numbered because the panel had eleven sections at one visual weight and no
 * reading order, so an auditor looking for the transactions scanned eleven
 * headings to find them. The numbers commit to an order - what was found, the
 * rows, the law, the evidence, and only then what the system makes of it - and
 * a section with nothing in it is absent rather than empty.
 */
function Step({
  number, title, aside, children,
}: {
  number: number
  title: string
  aside?: string
  children: React.ReactNode
}) {
  return (
    <section>
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h4 className="text-[11px] font-semibold tracking-wide text-slate-700 uppercase">
          {number} · {title}
        </h4>
        {aside ? <span className="text-[11px] text-slate-500">{aside}</span> : null}
      </div>
      <div className="mt-1.5 text-xs leading-relaxed text-slate-700">{children}</div>
    </section>
  )
}

/**
 * Citations recorded on the issue, for a response that carries no basis.
 *
 * Every response from this version of the service carries one; this is what
 * an issue showed before it did, kept so a mismatched deployment still shows
 * what was recorded rather than nothing.
 */
function LegacyCitations({ citations }: { citations: Citation[] }) {
  return (
    <>
      {citations.map((citation, index) => (
        <div key={index} className="mb-3 border-l-2 border-slate-300 pl-3 last:mb-0">
          <p className="flex flex-wrap items-center gap-2">
            <span className="text-xs font-medium text-slate-800">{citation.article}</span>
            <Chip
              label={APPLICABILITY_LABELS[citation.applicability] ?? humanise(citation.applicability)}
              tone="bg-slate-100 text-slate-600 ring-slate-200"
            />
          </p>
          <p className="mt-1 leading-relaxed text-slate-600">{citation.extract}</p>
          <p className="mt-1 text-[10px] text-slate-500">
            {citation.citationId ? (
              <span className="mr-2 rounded bg-slate-100 px-1 py-0.5 font-mono">{citation.citationId}</span>
            ) : null}
            {[citation.sourceDocument, citation.corpusVersion,
              citation.language ? citation.language.toUpperCase() : '',
              citation.paragraph ? `¶ ${citation.paragraph}` : '']
              .filter(Boolean).join(' · ')}
          </p>
        </div>
      ))}
    </>
  )
}

/** A line of context above the steps, for what changed since the last round. */
function Notice({ children }: { children: React.ReactNode }) {
  return (
    <p className="rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs text-slate-600">
      {children}
    </p>
  )
}

/**
 * Which kinds of check reached this issue, from what the panel was given.
 *
 * Derived rather than stored: a supporting rule means a check fired, a
 * reconciliation on the detail means a bridge would not close. Three badges
 * against one issue is the visible form of the collapse - the same gap used to
 * arrive as three separate questions beside it.
 */
function foundBy(detail: FlagDetail | null): string[] {
  if (!detail) return []
  const found: string[] = []
  if (detail.supporting.length > 0) found.push('Rule')
  if (detail.reconciliation) found.push('Reconciliation')
  if (detail.citations.length > 0) found.push('Regulation')
  return found.length > 0 ? found : ['Rule']
}

function Stat({ label, value, emphasis }: { label: string; value: string; emphasis?: boolean }) {
  return (
    <div>
      <dt className="text-[10px] tracking-wide text-slate-500 uppercase">{label}</dt>
      <dd><Figure value={value} className={emphasis ? 'text-rose-700' : ''} /></dd>
    </div>
  )
}
