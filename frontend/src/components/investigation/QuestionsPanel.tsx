import { useEffect, useState } from 'react'
import { investigationApi } from '../../investigation/api'
import { PRIORITY_STYLES, documentLabel, humanise, roundPhrase, sar } from '../../investigation/display'
import { STATE_LABEL, STATE_TONE } from '../../investigation/questionStates'
import type {
  DocumentKindOption, Hypothesis, HypothesisState, Investigated, InvestigationView,
  InvestigatorReport, ProposedAsk,
} from '../../investigation/types'
import { AskTaxpayer } from './AskTaxpayer'
import { Chip, EmptyState, Notice, Panel } from './primitives'

/**
 * What no check looks for, and what has been done about each.
 *
 * Named "extra observations" rather than "questions" because the old heading
 * said nothing about how this list differs from the issues above it, and the
 * two overlapped badly: one purchase gap appeared here three times - as a rule
 * firing, as a bridge that would not close, as a triangle - beside the single
 * consolidated issue that was also about it. Signals now collapse by cause and
 * anything the rules already consolidated stays with its issue, so what reaches
 * this panel is the honest remainder: the regulations read against the file,
 * relationships nothing predefined tests, and whatever the auditor noticed.
 *
 * Deliberately not a list of findings. Most observations turn out to be nothing,
 * which is the normal outcome of asking rather than a failure of the check that
 * raised one - so the screen is built to make an open question readable rather
 * than to make a count of issues look impressive.
 *
 * Three things are surfaced that a conclusion-shaped panel would hide.
 *
 * **Where the reason to look came from.** Three of the six origins are
 * arithmetic and need no model at all, two are a model's reading of the
 * documents or the regulations, and one is the auditor. The badge says which,
 * because how hard to look at a question depends on what raised it.
 *
 * **What was refused.** The history shows the moves the gate blocked, not only
 * the ones it allowed. A model that keeps proposing conclusions it has not
 * earned should be visible, and a screen that only ever showed successful
 * transitions would make it invisible.
 *
 * **The words a reading came from.** Every Evidence Reviewer observation is
 * shown with its quotation and the row it was read in, so an auditor can go and
 * check rather than take it.
 */

const ORIGIN_LABEL: Record<string, string> = {
  DETERMINISTIC_EXCEPTION: 'Rule',
  CROSS_DOCUMENT_OBSERVATION: 'Cross-check',
  RECONCILIATION_DIFFERENCE: 'Reconciliation',
  DOCUMENT_READING: 'Read in the file',
  REGULATORY_CONDITION: 'Regulation',
  ANALYTICAL_ENQUIRY: 'Analytical',
  CASE_INVESTIGATION: 'AI-identified',
  AUDITOR_RAISED: 'You raised it',
}

/**
 * The colour says how hard the thing behind the badge is, in one glance.
 *
 * Grey is arithmetic: it reproduces with no model configured at all, which is
 * the property the whole engine is built to preserve. Violet is a model's
 * reading - of the file, of the regulations, of a relationship nothing
 * predefined tests - and every figure on it is still Python's. Amber is the
 * auditor, which needs no other justification.
 *
 * That is the distinction an auditor defends a finding on, so it is the one
 * the colour carries. A palette that separated the seven origins from each
 * other would look more precise and say less.
 */
const ORIGIN_TONE: Record<string, string> = {
  DETERMINISTIC_EXCEPTION: 'bg-slate-100 text-slate-700 ring-slate-300',
  CROSS_DOCUMENT_OBSERVATION: 'bg-slate-100 text-slate-700 ring-slate-300',
  RECONCILIATION_DIFFERENCE: 'bg-slate-100 text-slate-700 ring-slate-300',
  DOCUMENT_READING: 'bg-violet-50 text-violet-700 ring-violet-200',
  REGULATORY_CONDITION: 'bg-violet-50 text-violet-700 ring-violet-200',
  ANALYTICAL_ENQUIRY: 'bg-violet-50 text-violet-700 ring-violet-200',
  CASE_INVESTIGATION: 'bg-violet-50 text-violet-700 ring-violet-200',
  AUDITOR_RAISED: 'bg-amber-50 text-amber-800 ring-amber-200',
}

/**
 * Three states, not two.
 *
 * "Measured" and "not measured" was enough while the only thing that was not
 * measured was the auditor. A question a model read out of a description is
 * neither: the quotation behind it proves the words exist, but that they are
 * inconsistent with this business is a judgement, and an auditor deciding how
 * hard to look needs to know which of the three they have.
 */
const MODEL_READ: readonly string[] = ['DOCUMENT_READING', 'REGULATORY_CONDITION']

/**
 * Why this list is empty, which is three different things.
 *
 * An empty panel used to say "Run a pass to read the file and the regulations",
 * which was an instruction rather than a statement - and once the round does
 * that reading itself, it named a button that no longer exists. What the
 * auditor needs to know is whether anything has looked yet, because a list that
 * nothing has filled and a list that was filled with nothing read the same.
 */
function nothingHere(view: InvestigationView): string {
  if (!view.readBeyondTheChecks) {
    return (
      'Running the analysis reads the file and the regulations for what no check ' +
      'covers. That has not happened on this case yet.'
    )
  }
  if (view.signalsOpen > 0) {
    return (
      `${view.signalsOpen} thing(s) the checks measured have no observation against them ` +
      'yet. Reading the file raised nothing of its own.'
    )
  }
  return 'The file and the regulations were read, and raised nothing the checks do not already cover.'
}


function provenance(origin: string, measured: boolean): string {
  if (measured) return 'Computed. This question stands up with no model configured.'
  if (MODEL_READ.includes(origin)) {
    return 'Read by a model from the documents or the regulations, and quoted back against them. A reading, not a measurement.'
  }
  if (origin === 'ANALYTICAL_ENQUIRY') {
    // Said apart from the readings because what is behind it is different. A
    // reading has a quotation under it; this has only the figures the platform
    // counted and a question somebody would ask on seeing them together. It
    // carries no amount of its own, and saying so is what stops it being read
    // beside the measured ones as though it had been tested.
    return 'Asked by a model looking at the figures this platform counted, with no rule or reconciliation behind it. A question, carrying no amount until something measures one.'
  }
  if (origin === 'CASE_INVESTIGATION') {
    // The investigator read the whole case and explored it with the
    // platform's own measurements. Every figure on it came back from one of
    // those; the pattern and what it might mean are the model's reasoning,
    // which is why it carries the explanations that would also fit.
    return 'Found by the investigator exploring the case with the platform\u2019s own measurements. Every figure came back from a measurement it asked for; the pattern, and what it might mean, are a model\u2019s reasoning - not a conclusion.'
  }
  return 'Raised by a person, and does not claim to be anything else.'
}

const BEARING_TONE: Record<string, string> = {
  FOR: 'bg-amber-50 text-amber-800 ring-amber-200',
  AGAINST: 'bg-emerald-50 text-emerald-700 ring-emerald-200',
  NEUTRAL: 'bg-slate-100 text-slate-600 ring-slate-200',
}

const SPECIALIST_LABEL: Record<string, string> = {
  INVESTIGATOR: 'Investigator',
  CHALLENGER: 'Challenger',
  EVIDENCE_REVIEWER: 'Evidence reviewer',
  VAT_LAWYER: 'VAT lawyer',
}

/** What the challenger actually argued, from the answer it gave.
 *
 *  The content was fetched and never rendered: the panel showed which
 *  specialists ran and what the coordinator did with each, so an auditor read
 *  "Challenger" and a model name and never the objection. That is the concern
 *  `AssessmentOut` states about merging the challenge into the claim, arriving
 *  by the other road - a reader could not tell an alternative genuinely tested
 *  from one written in order to be dismissed, because neither was on the page.
 *
 *  Three states, kept apart, because they are three different things to know:
 *  nothing was raised; something was raised and a measurement ruled it out;
 *  something was raised and nothing ruled it out. Only the last leaves the
 *  finding contested, and the middle one is worth seeing precisely because it
 *  is the work that was done rather than skipped.
 */
function Challenge({ content }: { content: Record<string, unknown> }) {
  const alternative = String(content.alternative_explanation ?? '').trim()
  const assumptions = Array.isArray(content.unstated_assumptions)
    ? content.unstated_assumptions.map(String).filter(Boolean)
    : []
  const withheld = String(content.exclusion_withheld ?? '').trim()
  const excluded = content.excluded_by_evidence === true
  const test = content.test_to_exclude as Record<string, unknown> | null | undefined
  const measured = test && test.ok === true

  if (!alternative) {
    return <p className="mt-0.5 text-xs text-slate-500">It raised no alternative explanation.</p>
  }
  return (
    <div className="mt-1 space-y-1">
      <p className="text-xs text-slate-600">
        <span className="text-slate-400">Alternative put forward: </span>
        {alternative}
      </p>
      {excluded && measured ? (
        <p className="text-xs text-brand-700">Ruled out by a measurement it asked for.</p>
      ) : (
        <p className="text-xs text-amber-700">
          {withheld || 'Nothing measured rules this out, so the finding is reported as contested.'}
        </p>
      )}
      {assumptions.length > 0 ? (
        <p className="text-xs text-slate-500">
          <span className="text-slate-400">Assumes: </span>
          {assumptions.join('; ')}
        </p>
      ) : null}
    </div>
  )
}

export function QuestionsPanel({
  caseId,
  round,
  view,
  kindOptions = [],
  onRefresh,
  focusId = null,
}: {
  caseId: string
  round: number | null
  view: InvestigationView
  //: For the picker behind "ask for a document". Passed down rather than
  //  fetched: the workspace already holds this fixed list.
  kindOptions?: DocumentKindOption[]
  onRefresh: () => void
  /** A question to open and bring into view on arrival - the one a
   *  relationship card pointed at. */
  focusId?: string | null
}) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [openId, setOpenId] = useState<string | null>(focusId)

  // Opened whenever another screen points at a question, adjusted while
  // rendering rather than after it, so the row never paints closed first.
  const [pointedAt, setPointedAt] = useState<string | null>(focusId)
  if (focusId !== pointedAt) {
    setPointedAt(focusId)
    if (focusId) setOpenId(focusId)
  }

  // And brought into view once the list holds it: a question raised a moment
  // ago arrives with the reload that follows.
  const held = focusId !== null && view.hypotheses.some((item) => item.id === focusId)
  useEffect(() => {
    if (!focusId || !held) return
    document.getElementById(`question-${focusId}`)?.scrollIntoView({ block: 'center', behavior: 'smooth' })
  }, [focusId, held])
  const [raising, setRaising] = useState(false)
  const [statement, setStatement] = useState('')

  async function raise() {
    if (!statement.trim()) return
    setBusy(true)
    setError(null)
    try {
      await investigationApi.raiseHypothesis(caseId, statement.trim(), [], round)
      setStatement('')
      setRaising(false)
      onRefresh()
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'The question could not be opened.')
    } finally {
      setBusy(false)
    }
  }

  const open = view.hypotheses.filter(
    (item) => item.state !== 'CONFIRMED' && item.state !== 'DISMISSED',
  )
  const settled = view.hypotheses.filter(
    (item) => item.state === 'CONFIRMED' || item.state === 'DISMISSED',
  )

  return (
    <Panel
      title="Extra observations"
      subtitle={
        view.hypotheses.length === 0
          ? 'This list holds what no check looks for.'
          : `Nothing checks for these - they come from reading the file, from the regulations, ` +
            `or from you. An observation is a reason to look, not a finding. ` +
            `${open.length} open, ${settled.length} settled.` +
            (view.signalsOpen > 0
              ? ` ${view.signalsOpen} more have no observation open yet.`
              : '') +
            (view.signalsImmaterial > 0
              ? ` ${view.signalsImmaterial} fell below the SAR ` +
                `${sar(view.materialityThreshold)} materiality threshold and are not listed.`
              : '')
      }
      action={
        <button
          type="button"
          onClick={() => setRaising((was) => !was)}
          className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
        >
          Raise an observation
        </button>
      }
    >
      <div className="space-y-3 px-5 py-4">
        {error ? <Notice tone="warn">{error}</Notice> : null}

        {/* Where the reading says what it could not do - most often that no
            model answered, or that the sweep had no premise to read against.
            Carried on the round's own record rather than on a response, so it
            survives the refresh that used to lose it. */}
        {view.note ? <Notice tone="warn">{view.note}</Notice> : null}

        {view.investigator ? (
          <InvestigatorCard caseId={caseId} report={view.investigator} onAsked={onRefresh} />
        ) : null}

        {raising ? (
          <div className="rounded-lg border border-slate-200 bg-slate-50/60 p-3">
            <label className="block text-xs font-medium text-slate-700" htmlFor="raise-question">
              What did you notice? It needs no rule behind it.
            </label>
            <textarea
              id="raise-question"
              value={statement}
              onChange={(event) => setStatement(event.target.value)}
              rows={2}
              className="mt-1.5 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              placeholder="The Riyadh branch stopped invoicing in March."
            />
            <div className="mt-2 flex justify-end gap-2">
              <button
                type="button"
                onClick={() => { setRaising(false); setStatement('') }}
                className="rounded-lg px-3 py-1.5 text-xs text-slate-600 hover:bg-slate-100"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={raise}
                disabled={busy || !statement.trim()}
                className="rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-medium text-white disabled:opacity-50"
              >
                Open it
              </button>
            </div>
          </div>
        ) : null}

        {view.hypotheses.length > 0 ? <BadgeLegend /> : null}

        {view.hypotheses.length === 0 ? (
          <EmptyState
            title={
              view.readBeyondTheChecks ? 'Nothing outside the checks' : 'Nothing has been read yet'
            }
            message={view.unavailableReason ?? nothingHere(view)}
          />
        ) : (
          <ul className="space-y-2">
            {view.hypotheses.map((item) => (
              <QuestionRow
                key={item.id}
                caseId={caseId}
                hypothesis={item}
                kindOptions={kindOptions}
                isOpen={item.id === openId}
                onToggle={() => setOpenId(item.id === openId ? null : item.id)}
                onDecided={onRefresh}
                onRefresh={onRefresh}
              />
            ))}
          </ul>
        )}

        <Notice>
          An observation is a reason to look, not a finding. Most turn out to be nothing - that is
          the normal result of asking. Only an auditor can confirm or dismiss one.
        </Notice>
      </div>
    </Panel>
  )
}

function QuestionRow({
  caseId,
  hypothesis,
  kindOptions,
  isOpen,
  onToggle,
  onDecided,
  onRefresh,
}: {
  caseId: string
  hypothesis: Hypothesis
  kindOptions: DocumentKindOption[]
  isOpen: boolean
  onToggle: () => void
  onDecided: () => void
  onRefresh: () => void
}) {
  return (
    <li id={`question-${hypothesis.id}`} className="scroll-mt-24 rounded-lg border border-slate-200 bg-white">
      <button
        type="button"
        onClick={onToggle}
        className="flex w-full flex-wrap items-start justify-between gap-3 px-4 py-3 text-left hover:bg-slate-50"
      >
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-1.5">
            <Chip label={STATE_LABEL[hypothesis.state]} tone={STATE_TONE[hypothesis.state]} />
            <Chip
              label={ORIGIN_LABEL[hypothesis.origin] ?? humanise(hypothesis.origin)}
              tone={ORIGIN_TONE[hypothesis.origin] ?? 'bg-slate-100 text-slate-700 ring-slate-300'}
              title={provenance(hypothesis.origin, hypothesis.measured)}
            />
            {hypothesis.investigated?.natureLabel ? (
              <Chip
                label={hypothesis.investigated.natureLabel}
                tone="bg-white text-violet-800 ring-violet-300"
              />
            ) : null}
            {hypothesis.priority ? (
              <Chip
                label={humanise(hypothesis.priority)}
                tone={PRIORITY_STYLES[hypothesis.priority]}
                title={hypothesis.priorityReason}
              />
            ) : null}
            {hypothesis.evidenceGrade ? (
              <Chip
                label={humanise(hypothesis.evidenceGrade)}
                tone="bg-slate-50 text-slate-600 ring-slate-200"
                title={hypothesis.gradeReason}
              />
            ) : null}
          </div>
          <p className="mt-1.5 text-sm text-slate-900">
            {hypothesis.statement || hypothesis.signalStatement}
          </p>
          {hypothesis.statement ? (
            <p className="mt-0.5 text-xs text-slate-500">
              Raised from: {hypothesis.signalStatement}
            </p>
          ) : null}
        </div>
        {hypothesis.amountAtStake ? (
          <span className="font-mono text-sm tabular-nums text-slate-700">
            SAR {sar(hypothesis.amountAtStake)}
          </span>
        ) : null}
      </button>

      {isOpen ? (
        <QuestionDetail
          caseId={caseId}
          hypothesis={hypothesis}
          kindOptions={kindOptions}
          onDecided={onDecided}
          onRefresh={onRefresh}
        />
      ) : null}
    </li>
  )
}

/**
 * What an observation says, and the decision that closes it.
 *
 * Lifted out of the row it used to be the open half of, because the findings
 * page shows one observation beside a rail rather than under a header that
 * toggles it. Same component either way: a second copy of the four decision
 * buttons and the ask composer is a second copy that drifts.
 */
export function QuestionDetail({
  caseId,
  hypothesis,
  kindOptions,
  onDecided,
  onRefresh,
}: {
  caseId: string
  hypothesis: Hypothesis
  kindOptions: DocumentKindOption[]
  onDecided: () => void
  onRefresh: () => void
}) {
  const [reason, setReason] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function decide(state: HypothesisState) {
    if (!reason.trim()) {
      setError('Say why. A decision nobody can account for later is not one anybody can defend.')
      return
    }
    setBusy(true)
    setError(null)
    try {
      await investigationApi.decideHypothesis(caseId, hypothesis.id, state, reason.trim())
      setReason('')
      onDecided()
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'That could not be recorded.')
    } finally {
      setBusy(false)
    }
  }

  const settled = hypothesis.state === 'CONFIRMED' || hypothesis.state === 'DISMISSED'
  const refused = hypothesis.history.filter((move) => !move.applied)

  return (
    <div className="space-y-3 border-t border-slate-200 px-4 py-3">
      {/* Why the thing noticed might matter, in the words of whatever
          noticed it. Recorded by the analytical enquiry and the description
          sweep since both existed, and shown nowhere until now - so the
          question arrived on screen as a bare sentence and an auditor had to
          reconstruct what made anybody ask it. */}
      {hypothesis.investigated ? (
        <InvestigatedDetail found={hypothesis.investigated} />
      ) : detail(hypothesis, 'why') ? (
        <Field label="Why it may matter">{detail(hypothesis, 'why')}</Field>
      ) : null}
      <Field label="Where it stands">{hypothesis.stateReason}</Field>
      {/* A question the investigator raised before anything measured it.
          One question, not two: the measured statement leads, and the
          reasoning it was raised on stays with it. */}
      {detail(hypothesis, 'first_raised_by') ? (
        <Field label="First raised by">
          {detail(hypothesis, 'first_raised_by')}. Measured since, so it now stands on the
          figure above rather than on the investigator&rsquo;s reasoning alone.
        </Field>
      ) : null}
      {hypothesis.prediction ? (
        <Field label="What was predicted, before the test ran">{hypothesis.prediction}</Field>
      ) : null}
      {hypothesis.gradeReason ? (
        <Field label="How well evidenced">{hypothesis.gradeReason}</Field>
      ) : null}
      {hypothesis.wouldSettleIt.length > 0 ? (
        <Field label="What would settle it">
          {hypothesis.wouldSettleIt.map((kind) => documentLabel(kind)).join(', ')}
        </Field>
      ) : null}
      {hypothesis.signalRefs.length > 0 ? (
        <Field label="Measured from">
          <span className="font-mono text-[11px]">{hypothesis.signalRefs.join(', ')}</span>
        </Field>
      ) : null}

      {/* A provision applied without the exceptions it states produces
          findings that are wrong, so they are shown on the question rather
          than left on the regulatory screen the auditor may not open. */}
      {detail(hypothesis, 'exceptions_the_provision_states') ? (
        <Field label="Exceptions this provision itself states">
          {detail(hypothesis, 'exceptions_the_provision_states')}
        </Field>
      ) : null}

      {detail(hypothesis, 'article') ? (
        <Field label="Provision">
          {detail(hypothesis, 'article')}
          {detail(hypothesis, 'criteria') ? ` - ${detail(hypothesis, 'criteria')}` : ''}
        </Field>
      ) : null}

      {/* The taxpayer's own references for the lines the provision reaches.
          A question that names them can be put to the taxpayer as it
          stands; one that only counts them sends the auditor back to the
          register to work out which rows were meant. */}
      {detail(hypothesis, 'lines') ? (
        <Field label="Lines engaged">
          <span className="font-mono text-[11px] leading-relaxed">
            {detail(hypothesis, 'lines')}
          </span>
        </Field>
      ) : null}

      {/* Which columns the amount and the tax figure were summed from. A
          provision can engage the books, the bank or a customs declaration
          as readily as an invoice line, and those state their money in
          different columns - so the figure beside the question means
          something different depending on where it came from. It also says
          where the population carries no VAT column at all, which is the
          case a bare 0.00 would otherwise read as tax measured at nothing. */}
      {detail(hypothesis, 'figures_summed_from') ? (
        <Field label="Figures summed from">
          {detail(hypothesis, 'figures_summed_from')}
        </Field>
      ) : null}

      {detail(hypothesis, 'would_settle_it') && !hypothesis.investigated ? (
        <Field label="What would settle it">{detail(hypothesis, 'would_settle_it')}</Field>
      ) : null}

      {/* Named documents rather than a settled list of kinds, and kept apart
          from "what would settle it" for that reason. A question that
          nothing has tested yet has no DocumentKind list behind it, so this
          is often the only thing on the panel that says where to look. */}
      {detail(hypothesis, 'would_look_at') ? (
        <Field label="What would bear on it">{detail(hypothesis, 'would_look_at')}</Field>
      ) : null}

      {hypothesis.observations.length > 0 ? (
        <div>
          <p className="text-xs font-medium text-slate-700">
            Read in the records' own descriptions
          </p>
          <ul className="mt-1.5 space-y-1.5">
            {hypothesis.observations.map((observation) => (
              <li
                key={observation.id}
                className="rounded-md border border-slate-200 bg-slate-50/60 p-2"
              >
                <div className="flex items-start justify-between gap-2">
                  <p className="text-xs text-slate-800">{observation.reading}</p>
                  <Chip
                    label={humanise(observation.bearing)}
                    tone={BEARING_TONE[observation.bearing] ?? BEARING_TONE.NEUTRAL}
                  />
                </div>
                {/* The quotation and the row it was read in, so an auditor
                    can go and check rather than take the reading on trust. */}
                <p className="mt-1 font-mono text-[11px] text-slate-500">
                  “{observation.quote}” - {observation.locator}
                </p>
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      {hypothesis.assessments.length > 0 ? (
        <div>
          <p className="text-xs font-medium text-slate-700">What each specialist said</p>
          <ul className="mt-1.5 space-y-1">
            {hypothesis.assessments.map((assessment) => (
              <li key={assessment.id} className="text-xs text-slate-600">
                <span className="font-medium text-slate-800">
                  {SPECIALIST_LABEL[assessment.specialist] ?? humanise(assessment.specialist)}
                </span>
                {assessment.disposition ? ` - ${assessment.disposition}` : ''}
                <span className="ml-1 text-slate-400">
                  ({assessment.model || assessment.modelRole})
                </span>
                {assessment.specialist === 'CHALLENGER' ? (
                  <Challenge content={assessment.content} />
                ) : null}
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      {refused.length > 0 ? (
        <div>
          <p className="text-xs font-medium text-slate-700">Moves that were refused</p>
          <ul className="mt-1 space-y-1">
            {refused.map((move, index) => (
              <li key={`${move.at}-${index}`} className="text-xs text-slate-500">
                <span className="font-medium">{humanise(move.toState)}</span> - {move.reason}
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      {settled ? (
        <p className="text-xs text-slate-500">
          {humanise(hypothesis.state)} by {hypothesis.settledBy || 'an auditor'}.
        </p>
      ) : (
        <div className="rounded-lg border border-slate-200 bg-slate-50/60 p-3">
          <label
            className="block text-xs font-medium text-slate-700"
            htmlFor={`reason-${hypothesis.id}`}
          >
            Your decision, and why
          </label>
          <textarea
            id={`reason-${hypothesis.id}`}
            value={reason}
            onChange={(event) => setReason(event.target.value)}
            rows={2}
            className="mt-1.5 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
            placeholder="Confirmed against the contract file."
          />
          {error ? <p className="mt-1 text-xs text-rose-600">{error}</p> : null}
          {/* The same four actions an issue carries. Where an observation
              came from says nothing about what can be done with it, and a
              panel that only offered "confirm" or "dismiss" sent an auditor
              who wanted to ask the taxpayer something to another screen to
              do it - which is how the ask lost its link to the thing that
              prompted it. */}
          <div className="mt-2 flex flex-wrap justify-end gap-2">
            <button
              type="button"
              onClick={() => decide('CONFIRMED')}
              disabled={busy}
              className="rounded-lg bg-rose-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-rose-500 disabled:opacity-50"
            >
              Confirm as a finding
            </button>
            <button
              type="button"
              onClick={() => decide('DISMISSED')}
              disabled={busy}
              className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-white disabled:opacity-50"
            >
              Not a finding
            </button>
          </div>

          {/* The shared control, which this panel was the last surface not to
              use. It kept a second composer of its own, and the two had
              drifted in the way the lift exists to prevent: the shared one
              opens with the request already written from what raised the
              question, and this one opened an empty box on the panel that was
              showing the material to fill it.

              `statement` is empty on a question nothing has explained yet,
              which is most of them at PROPOSED, so the subject falls back to
              the sentence the signal itself carried. A draft composed from an
              empty subject is the empty box again under a different name.

              No remediation is passed, and that is not an omission. A question
              the investigation raised for itself has no rulebook wording
              behind it, so the draft is an opener and the control says as
              much. Handing it the document list instead would put "please
              provide trial balance, purchase register" in a letter to a
              taxpayer, which reads as a request nobody wrote. */}
          <div className="mt-2 flex justify-end">
            <AskTaxpayer
              caseId={caseId}
              subject={hypothesis.statement || hypothesis.signalStatement}
              kindOptions={kindOptions}
              onAsked={onRefresh}
            />
          </div>
        </div>
      )}
    </div>
  )
}

/**
 * One named figure from the signal that raised a question.
 *
 * The detail is an open map rather than a fixed shape - what a rule records is
 * not what a provision records - so the panel asks for the keys it can render
 * and shows nothing where a question has none.
 */
function detail(hypothesis: Hypothesis, key: string): string {
  const found = hypothesis.detail?.[key]
  return typeof found === 'string' ? found : ''
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div>
      <p className="text-xs font-medium text-slate-700">{label}</p>
      <p className="mt-0.5 text-xs text-slate-600">{children}</p>
    </div>
  )
}


/**
 * What the badge colours mean, said once at the foot of the list.
 *
 * Three groups, not seven. What an auditor needs from a badge is how hard the
 * thing behind it is - arithmetic that reproduces with no model, a model's
 * reading, or their own judgement - and a legend naming all seven origins
 * would be more precise and less useful.
 */
function BadgeLegend() {
  return (
    <div className="rounded-lg border border-slate-200 bg-white px-4 py-3">
      <p className="text-[11px] font-semibold tracking-wide text-slate-600 uppercase">
        What the badges mean
      </p>
      <div className="mt-2 flex flex-wrap gap-x-7 gap-y-3">
        <div>
          <div className="flex flex-wrap gap-1">
            {['Rule', 'Reconciliation', 'Cross-check'].map((label) => (
              <Chip key={label} label={label} tone="bg-slate-100 text-slate-700 ring-slate-300" />
            ))}
          </div>
          <p className="mt-1 text-[11px] text-slate-600">
            Arithmetic. Reproduces with no model configured.
          </p>
        </div>
        <div>
          <div className="flex flex-wrap gap-1">
            {['Regulation', 'Read in the file', 'Analytical', 'AI-identified'].map((label) => (
              <Chip key={label} label={label} tone="bg-violet-50 text-violet-700 ring-violet-200" />
            ))}
          </div>
          <p className="mt-1 text-[11px] text-slate-600">
            A model&rsquo;s reading. Every figure on it is still Python&rsquo;s.
          </p>
        </div>
        <div>
          <Chip label="You raised it" tone="bg-amber-50 text-amber-800 ring-amber-200" />
          <p className="mt-1 text-[11px] text-slate-600">Needs no other justification.</p>
        </div>
      </div>
    </div>
  )
}


/**
 * What the investigator found, in the three parts that make it arguable.
 *
 * Each piece of evidence names the look that measured it, so an auditor can
 * see which figure came from which question; the explanations that would also
 * fit are listed beside the one being raised, because a pattern that an
 * innocent explanation fits as well is a question and not a finding.
 */
function InvestigatedDetail({ found }: { found: Investigated }) {
  const asked = new Map(found.looks.map((look) => [look.ref, look]))
  return (
    <div className="space-y-3 rounded-lg border border-violet-200 bg-violet-50/40 p-3">
      <Field label="What may be going on">{found.statement}</Field>
      {found.evidence.length > 0 ? (
        <div>
          <p className="text-xs font-medium text-slate-700">What it rests on</p>
          <ul className="mt-1 space-y-1">
            {found.evidence.map((item, index) => {
              const look = asked.get(item.look)
              return (
                <li key={`${item.look}-${index}`} className="text-xs text-slate-700">
                  <span
                    className="mr-1.5 rounded bg-white px-1.5 py-0.5 font-mono text-[10px] text-violet-800 ring-1 ring-violet-200"
                    title={look ? `${look.tool}: ${look.why}` : 'From the brief the investigator was given'}
                  >
                    {item.look === 'BRIEF' ? 'brief' : item.look}
                  </span>
                  {item.shows}
                </li>
              )
            })}
          </ul>
        </div>
      ) : null}
      {found.alternatives.length > 0 ? (
        <div>
          <p className="text-xs font-medium text-slate-700">Ordinary explanations that would also fit</p>
          <ul className="mt-1 list-disc space-y-0.5 pl-4">
            {found.alternatives.map((alternative) => (
              <li key={alternative} className="text-xs text-slate-600">{alternative}</li>
            ))}
          </ul>
        </div>
      ) : null}
      {found.wouldSettleIt ? <Field label="What would tell them apart">{found.wouldSettleIt}</Field> : null}
    </div>
  )
}

const ASK_PRIORITY: Record<string, string> = {
  HIGH: 'bg-rose-50 text-rose-700 ring-rose-200',
  MEDIUM: 'bg-amber-50 text-amber-800 ring-amber-200',
  LOW: 'bg-slate-100 text-slate-600 ring-slate-200',
}

/**
 * The investigator's reading of the case as a whole, and what it would ask for.
 *
 * Shown above the questions it opened because it is the context they were
 * raised in: the summary says what the case looks like as far as the evidence
 * goes, the facts beside it frame the case without being questions of their
 * own, and the requests are a targeted information request the auditor can
 * take item by item. Nothing is sent from here - each request joins the
 * pending letter only when the auditor adds it.
 */
function InvestigatorCard({
  caseId,
  report,
  onAsked,
}: {
  caseId: string
  report: InvestigatorReport
  onAsked: () => void
}) {
  const [added, setAdded] = useState<Record<number, boolean>>({})
  const [failed, setFailed] = useState<string | null>(null)

  async function add(ask: ProposedAsk, index: number) {
    setFailed(null)
    try {
      await investigationApi.askOnTheCase(caseId, {
        askKind: ask.kind === 'DOCUMENT' && ask.document ? 'DOCUMENT' : 'INFORMATION',
        question: ask.ask,
        documentKind: ask.kind === 'DOCUMENT' ? ask.document : null,
        rationale: ask.why,
      })
      setAdded((was) => ({ ...was, [index]: true }))
      onAsked()
    } catch (caught) {
      setFailed(caught instanceof Error ? caught.message : 'That request could not be added.')
    }
  }

  if (report.standIn) return null
  if (report.declined) {
    return (
      <Notice tone="warn">
        The investigator did not report on {roundPhrase(report.roundNumber) || 'this case'}: {report.declined}
      </Notice>
    )
  }
  return (
    <section className="rounded-lg border border-violet-200 bg-white" aria-label="What the investigator found">
      <div className="border-b border-violet-100 px-4 py-3">
        <p className="text-[11px] font-semibold tracking-wide text-violet-800 uppercase">
          The case as a whole - {roundPhrase(report.roundNumber)}
        </p>
        {report.summary ? <p className="mt-1 text-sm text-slate-900">{report.summary}</p> : null}
        <p className="mt-1 text-[11px] text-slate-500">
          {report.looks} measurement(s) asked for, {report.hypotheses} question(s) opened
          {report.withheld > 0 ? `, ${report.withheld} withheld` : ''}. Every figure came back from
          a measurement; the reasoning is the investigator&rsquo;s.
        </p>
      </div>
      {report.context.length > 0 ? (
        <div className="px-4 py-3">
          <p className="text-xs font-medium text-slate-700">Context</p>
          <p className="mt-0.5 text-[11px] text-slate-500">
            What frames the case. None of it explains a difference: where it changes what to ask,
            it names the question it raised.
          </p>
          <ul className="mt-1.5 space-y-1.5">
            {report.context.map((fact) => (
              <li key={fact.fact} className="text-xs text-slate-700">
                <p>{fact.fact}</p>
                {fact.evidence.length > 0 ? (
                  <p className="mt-0.5 text-[11px] text-slate-500">
                    Shown by{' '}
                    {fact.evidence
                      .map(
                        (item) =>
                          `${item.look === 'BRIEF' ? 'the brief' : `measurement ${item.look}`}: ` +
                          item.shows.replace(/[.\s]+$/, ''),
                      )
                      .join('; ')}
                    .
                  </p>
                ) : null}
                {fact.raises ? (
                  <p className="mt-0.5 text-[11px] text-violet-700">Raises: {fact.raises}</p>
                ) : null}
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      {(report.relationships ?? []).length > 0 ? (
        <div className="border-t border-violet-100 px-4 py-3">
          <p className="text-xs font-medium text-slate-700">
            Relationships proposed between the documents ({report.relationships.length})
          </p>
          <p className="mt-0.5 text-[11px] text-slate-500">
            Each is measured by the platform and waits for you under Relationships between the
            documents; it counts once you confirm it.
          </p>
          <ul className="mt-1.5 space-y-1.5">
            {report.relationships.map((relationship) => (
              <li key={relationship.key || relationship.title} className="text-xs text-slate-700">
                <p className="font-medium text-slate-900">{relationship.title}</p>
                {relationship.why ? (
                  <p className="mt-0.5 text-[11px] text-slate-500">Why: {relationship.why}</p>
                ) : null}
                {!relationship.new ? (
                  <p className="mt-0.5 text-[11px] text-slate-500">
                    Already on the case,{' '}
                    {relationship.state === 'ACCEPTED'
                      ? 'confirmed'
                      : relationship.state === 'DISMISSED'
                        ? 'set aside'
                        : 'waiting for you'}
                    .
                  </p>
                ) : null}
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      {report.withheldBecause ? (
        <p className="px-4 pb-2 text-[11px] text-amber-800">{report.withheldBecause}</p>
      ) : null}
      {report.requests.length > 0 ? (
        <div className="border-t border-violet-100 px-4 py-3">
          <p className="text-xs font-medium text-slate-700">
            Proposed information request ({report.requests.length})
          </p>
          {failed ? <p className="mt-1 text-xs text-rose-700">{failed}</p> : null}
          <ol className="mt-2 space-y-2">
            {report.requests.map((ask, index) => (
              <li key={`${index}-${ask.ask}`} className="flex flex-wrap items-start justify-between gap-2">
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <Chip label={humanise(ask.priority)} tone={ASK_PRIORITY[ask.priority] ?? ASK_PRIORITY.MEDIUM} />
                    <Chip
                      label={ask.kind === 'DOCUMENT' && ask.document ? documentLabel(ask.document) : 'An explanation'}
                      tone="bg-slate-50 text-slate-600 ring-slate-200"
                    />
                  </div>
                  <p className="mt-1 text-xs text-slate-900">{ask.ask}</p>
                  {ask.why ? <p className="mt-0.5 text-[11px] text-slate-500">Why: {ask.why}</p> : null}
                </div>
                <button
                  type="button"
                  disabled={added[index]}
                  onClick={() => add(ask, index)}
                  className="rounded-lg border border-slate-300 px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
                >
                  {added[index] ? 'Added to the request' : 'Add to the request'}
                </button>
              </li>
            ))}
          </ol>
        </div>
      ) : null}
    </section>
  )
}
