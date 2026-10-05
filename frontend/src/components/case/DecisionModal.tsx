/**
 * The decision at the end of the standard, in two steps.
 *
 * The first is a prompt: the record, what is still outstanding, what the
 * absence cost the audit, and what the Regulations provide. It recommends
 * nothing. The second is the form behind "Proceed on available information",
 * which records a position and moves the case nowhere.
 *
 * Three things this screen will not do, and each of them is visible in the
 * markup below rather than only in the server:
 *
 *   - Nothing is pre-selected. Not the treatment, not the penalty position,
 *     not the limb. A default is the system deciding quietly.
 *   - No amount is asked for or shown. Whether a penalty arises is a
 *     characterisation, and what it comes to is settled elsewhere.
 *   - No provision appears that the corpus did not return. Where it returned
 *     nothing, the screen says which source answered nothing rather than
 *     leaving a silence that reads as "there is no such obligation".
 */

import { useEffect, useState } from 'react'
import { readDecision, recordDetermination } from '../../lib/api'
import type { DecisionProspect, PenaltyLimb, PenaltyPosition, Treatment } from '../../types'

interface DecisionModalProps {
  caseId: string
  requestId: string
  requestNumber: string
  onClose: () => void
  onRecorded: () => void
}

const TREATMENTS: { value: Treatment; label: string; why: string }[] = [
  {
    value: 'ASSESS_ON_AVAILABLE',
    label: 'Assess on the information available',
    why: 'The assessment has to state the basis on which it was calculated. You write that in section 3.',
  },
  {
    value: 'NO_ADJUSTMENT',
    label: 'Conclude with no adjustment',
    why: 'What was provided supports no change to the declared position.',
  },
  {
    value: 'REFER_ADDITIONAL_MEASURES',
    label: 'Refer for additional measures to obtain the documents',
    why: 'Hand it on rather than conclude on it here.',
  },
  { value: 'OTHER', label: 'Other - describe', why: '' },
]

const POSITIONS: { value: PenaltyPosition; label: string }[] = [
  { value: 'NOT_APPLICABLE', label: 'Not applicable' },
  { value: 'TO_BE_DETERMINED', label: 'To be determined' },
  { value: 'REFERRED', label: 'Refer for penalty - under:' },
]

const LIMBS: { value: PenaltyLimb; label: string }[] = [
  {
    value: 'RECORDS_NOT_RETAINED',
    label: 'Records not retained for the period prescribed in the Regulations',
  },
  {
    value: 'OFFICIALS_OBSTRUCTED',
    label: "The Authority's employees prevented or obstructed in their official duties",
  },
  {
    value: 'ANOTHER_PROVISION_BREACHED',
    label:
      'Another provision of the Law or the Regulations breached, including the duty to cooperate and to provide the information requested',
  },
]

export function DecisionModal({ caseId, requestId, requestNumber, onClose, onRecorded }: DecisionModalProps) {
  const [prospect, setProspect] = useState<DecisionProspect | null>(null)
  const [error, setError] = useState('')
  const [proceeding, setProceeding] = useState(false)

  useEffect(() => {
    let live = true
    readDecision(caseId, requestId)
      .then((found) => live && setProspect(found))
      .catch((reason) => live && setError(reason instanceof Error ? reason.message : 'Could not open the decision.'))
    return () => {
      live = false
    }
  }, [caseId, requestId])

  return (
    <div className="fixed inset-0 z-40 flex items-start justify-center overflow-y-auto bg-slate-900/50 p-4">
      <div className="my-8 w-full max-w-3xl overflow-hidden rounded-xl border border-slate-200 bg-white shadow-2xl">
        {proceeding && prospect ? (
          <ProceedForm
            caseId={caseId}
            requestId={requestId}
            prospect={prospect}
            onBack={() => setProceeding(false)}
            onRecorded={onRecorded}
          />
        ) : (
          <Prompt
            requestNumber={requestNumber}
            prospect={prospect}
            error={error}
            onClose={onClose}
            onProceed={() => setProceeding(true)}
          />
        )}
      </div>
    </div>
  )
}

/* ------------------------------------------------------------------ step one */

function Prompt({
  requestNumber,
  prospect,
  error,
  onClose,
  onProceed,
}: {
  requestNumber: string
  prospect: DecisionProspect | null
  error: string
  onClose: () => void
  onProceed: () => void
}) {
  return (
    <>
      <header className="border-b border-rose-200 bg-rose-50 px-6 py-5">
        <h2 className="text-lg font-semibold text-slate-900">End of the response standard - no response</h2>
        <p className="mt-0.5 text-sm text-rose-800">Request {requestNumber}</p>
        <p className="mt-2 text-sm font-semibold text-rose-900">
          What happens next is your decision. Nothing below has been applied.
        </p>
      </header>

      <div className="space-y-6 px-6 py-5">
        {error ? <p className="text-sm text-rose-800">{error}</p> : null}
        {!prospect ? (
          <p className="text-sm text-slate-500">Loading the record…</p>
        ) : (
          <>
            <Block title="The record">
              <dl className="grid grid-cols-1 gap-x-8 gap-y-1 text-sm sm:grid-cols-2">
                <Pair term="Days elapsed" value={`${prospect.daysElapsed} calendar days`} />
                <Pair term="Items asked for" value={String(prospect.itemsAsked)} />
                <Pair term="Received" value={String(prospect.itemsReceived)} />
                <Pair term="Reminders issued" value={String(prospect.reminders.length)} />
              </dl>
              {prospect.reminders.length === 0 ? (
                <p className="mt-2 text-xs text-slate-500">
                  No reminder is recorded as having been issued on this request.
                </p>
              ) : (
                <ul className="mt-2 text-xs text-slate-500">
                  {prospect.reminders.map(([number, sentOn]) => (
                    <li key={number}>
                      Reminder {number} issued {sentOn}
                    </li>
                  ))}
                </ul>
              )}
            </Block>

            <Block title="Still outstanding">
              {prospect.outstanding.length === 0 ? (
                <p className="text-sm text-slate-500">Nothing is recorded as outstanding on this request.</p>
              ) : (
                <ul className="grid grid-cols-1 gap-x-8 text-sm text-slate-700 sm:grid-cols-2">
                  {prospect.outstanding.map((item) => (
                    <li key={item} className="py-0.5">
                      · {item}
                    </li>
                  ))}
                </ul>
              )}
            </Block>

            <Block title="What this costs the audit">
              <div className="rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900">
                <p>{prospect.cost.statement}</p>
                {prospect.cost.waitingOn.length > 0 ? (
                  <ul className="mt-2 space-y-0.5 text-xs">
                    {prospect.cost.waitingOn.map((entry) => (
                      <li key={entry.document}>
                        {entry.checks} check(s) required the {entry.label.toLowerCase()}
                      </li>
                    ))}
                  </ul>
                ) : null}
                <p className="mt-2 text-xs italic">
                  Derived from what the rules declared they needed. These are facts about the file, not findings
                  against the taxpayer.
                </p>
              </div>
            </Block>

            <Block title="The regulatory position" note="retrieved, read-only">
              {prospect.provisions.length === 0 ? (
                <p className="rounded-lg border border-slate-200 bg-slate-50 px-4 py-3 text-sm text-slate-600">
                  {prospect.provisionsNote}
                </p>
              ) : (
                <div className="space-y-2">
                  {prospect.provisions.map((provision) => (
                    <div
                      key={provision.citationId || provision.reference}
                      className="rounded-r-lg border border-l-4 border-violet-200 border-l-violet-500 bg-violet-50 px-4 py-3 text-sm text-violet-900"
                    >
                      <p className="font-semibold">{provision.reference}</p>
                      <p className="mt-0.5">{provision.text}</p>
                    </div>
                  ))}
                </div>
              )}
            </Block>

            <Block title="Potential implications" note="none of this is applied by the system">
              <ul className="space-y-2 text-sm text-slate-700">
                <li>The audit may be concluded on the information available.</li>
                <li>
                  Further measures to obtain the documents are available where a taxable person does not cooperate.
                  Whether to refer is your decision.
                </li>
                <li>
                  <span className="font-semibold">No penalty is proposed and no amount is calculated here.</span>{' '}
                  Whether one arises, and under which provision, is your characterisation. The amount follows a
                  published classification of violations and penalties and is imposed by a decision this platform is
                  no part of. This platform also holds no record of prior penalty decisions against this taxpayer, so
                  it cannot tell you whether a repeat provision applies.
                </li>
                <li>
                  A notice about this taxpayer may be published. It is composed under Correspondence to
                  taxpayer, from the record of what was asked and what went out, and it needs a decision
                  recorded here first - a notice published ahead of the decision that justifies it is a notice
                  ahead of its own basis. What it alleges is yours to write; the platform publishes nothing.
                </li>
              </ul>
            </Block>
          </>
        )}
      </div>

      <footer className="flex flex-wrap items-center justify-end gap-2 border-t border-slate-200 bg-slate-50 px-6 py-4">
        <span className="mr-auto text-xs text-slate-500">Nothing is pre-selected.</span>
        <button type="button" className="btn-ghost" onClick={onClose}>
          Close
        </button>
        <button type="button" className="btn-primary !bg-rose-700" disabled={!prospect} onClick={onProceed}>
          Proceed on available information
        </button>
      </footer>
    </>
  )
}

/* ------------------------------------------------------------------ step two */

function ProceedForm({
  caseId,
  requestId,
  prospect,
  onBack,
  onRecorded,
}: {
  caseId: string
  requestId: string
  prospect: DecisionProspect
  onBack: () => void
  onRecorded: () => void
}) {
  const [basis, setBasis] = useState('')
  const [effect, setEffect] = useState(prospect.cost.statement)
  const [treatment, setTreatment] = useState<Treatment | ''>('')
  const [treatmentNote, setTreatmentNote] = useState('')
  const [position, setPosition] = useState<PenaltyPosition | ''>('')
  const [limb, setLimb] = useState<PenaltyLimb | ''>('')
  const [penaltyNote, setPenaltyNote] = useState('')
  const [citations, setCitations] = useState<string[]>([])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  const ready = Boolean(basis.trim() && treatment && position && (position !== 'REFERRED' || limb))

  async function save() {
    if (!ready) return
    setBusy(true)
    setError('')
    try {
      await recordDetermination(caseId, requestId, {
        basis,
        effect,
        treatment: treatment as Treatment,
        treatmentNote,
        penaltyPosition: position as PenaltyPosition,
        penaltyLimb: limb || null,
        penaltyNote,
        citationIds: citations,
      })
      onRecorded()
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'That could not be recorded.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <header className="border-b border-slate-200 px-6 py-5">
        <h2 className="text-lg font-semibold text-slate-900">Conclude on available information</h2>
        <p className="mt-0.5 text-sm text-slate-500">
          {prospect.requestNumber} · day {prospect.daysElapsed}
        </p>
      </header>

      <div className="space-y-6 px-6 py-5">
        <Block title="1 · What was requested and not provided" note="read-only">
          <div className="rounded-lg border border-slate-200 bg-slate-50 px-4 py-3">
            <ul className="grid grid-cols-1 gap-x-8 text-sm text-slate-700 sm:grid-cols-2">
              {prospect.outstanding.map((item) => (
                <li key={item} className="py-0.5">
                  · {item}
                </li>
              ))}
            </ul>
            <p className="mt-2 text-xs text-slate-500">
              Facts about the case, frozen as they stand. Not editable here.
            </p>
          </div>
        </Block>

        <Block title="2 · Effect on the audit" note="seeded from the coverage figures">
          <textarea
            id="determination-effect"
            rows={4}
            value={effect}
            onChange={(event) => setEffect(event.target.value)}
            className="field-input"
          />
          <p className="mt-1 text-xs text-slate-500">The numbers are measured; the narrative is yours to edit.</p>
        </Block>

        <Block title="3 · Basis for proceeding" required>
          <textarea
            id="determination-basis"
            rows={3}
            value={basis}
            onChange={(event) => setBasis(event.target.value)}
            placeholder="Why it is reasonable to conclude the audit now…"
            className="field-input"
          />
          <p className="mt-1 text-xs text-slate-500">
            An assessment has to state the basis on which it was calculated. This is that basis.
          </p>
        </Block>

        <Block title="4 · Treatment adopted" required note="nothing pre-selected">
          {TREATMENTS.map((option) => (
            <label key={option.value} className="flex gap-2 py-1.5 text-sm">
              <input
                type="radio"
                name="treatment"
                checked={treatment === option.value}
                onChange={() => setTreatment(option.value)}
                className="mt-1"
              />
              <span>
                <span className="font-medium text-slate-900">{option.label}</span>
                {option.why ? <span className="mt-0.5 block text-xs text-slate-500">{option.why}</span> : null}
              </span>
            </label>
          ))}
          {treatment === 'OTHER' ? (
            <textarea
              id="determination-treatment-note"
              rows={2}
              value={treatmentNote}
              onChange={(event) => setTreatmentNote(event.target.value)}
              placeholder="Describe the treatment adopted…"
              className="field-input mt-2"
            />
          ) : null}
        </Block>

        {prospect.provisions.length > 0 ? (
          <Block title="5 · Regulatory references to carry into the report">
            {prospect.provisions.map((provision) => (
              <label key={provision.citationId || provision.reference} className="flex gap-2 py-1.5 text-sm">
                <input
                  type="checkbox"
                  checked={citations.includes(provision.citationId)}
                  onChange={(event) =>
                    setCitations((current) =>
                      event.target.checked
                        ? [...current, provision.citationId]
                        : current.filter((one) => one !== provision.citationId),
                    )
                  }
                  className="mt-1"
                />
                <span>
                  <span className="font-medium text-slate-900">{provision.reference}</span>
                  <span className="mt-0.5 block text-xs text-slate-500">{provision.text}</span>
                </span>
              </label>
            ))}
            <p className="mt-1 text-xs text-slate-500">
              Nothing is carried unless you tick it, and nothing is listed that was not retrieved.
            </p>
          </Block>
        ) : null}

        <Block title="6 · Penalty consideration" required note="nothing pre-selected">
          {POSITIONS.map((option) => (
            <label key={option.value} className="flex gap-2 py-1.5 text-sm">
              <input
                type="radio"
                name="penalty-position"
                checked={position === option.value}
                onChange={() => setPosition(option.value)}
                className="mt-1"
              />
              <span className="font-medium text-slate-900">{option.label}</span>
            </label>
          ))}
          {position === 'REFERRED' ? (
            <div className="mt-1 ml-6 border-l border-slate-200 pl-4">
              {LIMBS.map((option) => (
                <label key={option.value} className="flex gap-2 py-1.5 text-sm">
                  <input
                    type="radio"
                    name="penalty-limb"
                    checked={limb === option.value}
                    onChange={() => setLimb(option.value)}
                    className="mt-1"
                  />
                  <span className="text-slate-700">{option.label}</span>
                </label>
              ))}
              <textarea
                id="determination-penalty-note"
                rows={2}
                value={penaltyNote}
                onChange={(event) => setPenaltyNote(event.target.value)}
                placeholder="Why this limb, on these facts…"
                className="field-input mt-2"
              />
            </div>
          ) : null}

          <div className="mt-3 border-t border-slate-200 pt-3 text-xs text-slate-500">
            <p className="font-semibold tracking-wide text-slate-400 uppercase">What the system will not do</p>
            <p className="mt-1">
              No amount is calculated here. It follows a published classification of violations and penalties and is
              imposed by a decision this platform is no part of.
            </p>
            <p className="mt-1">
              This platform holds no record of prior penalty decisions against this taxpayer, so it cannot tell you
              whether a repeat provision applies.
            </p>
            <p className="mt-1">
              Imposing a fine does not affect collection of the tax due, so the treatment above and this position are
              separate questions.
            </p>
          </div>
        </Block>
      </div>

      <footer className="flex flex-wrap items-center justify-end gap-2 border-t border-slate-200 bg-slate-50 px-6 py-4">
        <span className="mr-auto text-xs text-slate-500">
          Recording a position does not close the case and creates no finding.
        </span>
        {error ? <span className="text-xs text-rose-700">{error}</span> : null}
        <button type="button" className="btn-ghost" onClick={onBack}>
          Back
        </button>
        <button type="button" className="btn-primary" disabled={!ready || busy} onClick={() => void save()}>
          Record determination
        </button>
      </footer>
    </>
  )
}

/* ---------------------------------------------------------------- furniture */

function Block({
  title,
  note,
  required,
  children,
}: {
  title: string
  note?: string
  required?: boolean
  children: React.ReactNode
}) {
  return (
    <section>
      <h3 className="mb-2 text-xs font-semibold tracking-wider text-slate-500 uppercase">
        {title}
        {required ? <span className="ml-2 text-rose-700">required</span> : null}
        {note ? <span className="ml-2 tracking-normal text-brand-700 normal-case">{note}</span> : null}
      </h3>
      {children}
    </section>
  )
}

function Pair({ term, value }: { term: string; value: string }) {
  return (
    <div className="flex justify-between gap-4 border-b border-dotted border-slate-200 py-1">
      <dt className="text-slate-500">{term}</dt>
      <dd className="font-semibold tabular-nums text-slate-900">{value}</dd>
    </div>
  )
}
