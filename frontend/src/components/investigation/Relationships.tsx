/**
 * Relationships between the case's documents, proposed and confirmed.
 *
 * A reconciliation above is one the catalogue declared, with a reviewed meaning
 * and a legal basis. What a particular taxpayer's books should agree with is
 * often nothing a catalogue could have written in advance - what a project
 * capitalised against the purchases, reverse-charge services and imports that
 * built it; the financing a statement shows arriving against the loan the
 * books carry. Those are proposed here, by the investigation or by you, and
 * each counts once you confirm it.
 *
 * Every figure is the probe engine's. An investigation that proposed a
 * relationship wrote the question and never the answer, and nothing here
 * raises an issue on its own: a confirmed relationship is a measured question,
 * and the issue is yours to raise from it. So a confirmed one that leaves
 * something offers the two things an auditor does with a gap - ask the
 * taxpayer, and raise it as a question in Investigation, which is where a
 * finding comes from - and says where Investigation already asks about it.
 *
 * Neither where the same two figures are a comparison above. That gap is the
 * comparison's to ask about, and asked from both it would be two items in one
 * letter about one difference.
 */

import { useCallback, useEffect, useState } from 'react'
import { investigationApi } from '../../investigation/api'
import { humanise, sar } from '../../investigation/display'
import { STATE_LABEL } from '../../investigation/questionStates'
import type { Relationship, RelationshipVocabulary, RelationshipsView } from '../../investigation/types'
import { AskTaxpayer } from './AskTaxpayer'
import { Chip, Notice } from './primitives'

const ORIGINS: Record<string, string> = {
  MODEL_PROPOSED: 'Proposed by the investigation',
  AUDITOR: 'Written by you',
  CATALOGUE: 'From the catalogue',
}

export function Relationships({
  caseId, onOpenQuestion, onQuestionRaised,
}: {
  caseId: string
  /** Opens the Investigation question a relationship's gap stands behind. */
  onOpenQuestion?: (questionId: string) => void
  /** Called once a gap is raised as a question, so Investigation reloads. */
  onQuestionRaised?: () => void
}) {
  const [view, setView] = useState<RelationshipsView | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const [writing, setWriting] = useState(false)

  const load = useCallback(
    () =>
      investigationApi.relationships(caseId)
        .then(setView)
        .catch((cause: unknown) =>
          setError(cause instanceof Error ? cause.message : 'Could not load the relationships.'),
        ),
    [caseId],
  )

  useEffect(() => { void load() }, [load])

  async function decide(relationship: Relationship, status: 'ACCEPTED' | 'DISMISSED') {
    setBusy(relationship.id)
    setError(null)
    try {
      await investigationApi.updateProbe(caseId, relationship.id, status)
      await load()
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'That did not save.')
    } finally {
      setBusy(null)
    }
  }

  async function raise(relationship: Relationship) {
    setBusy(relationship.id)
    setError(null)
    try {
      await investigationApi.raiseFromRelationship(caseId, relationship.id)
      await load()
      onQuestionRaised?.()
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'The question was not raised.')
    } finally {
      setBusy(null)
    }
  }

  if (view === null) return error ? <Notice tone="warn">{error}</Notice> : null

  return (
    <section className="rounded-xl border border-slate-200 bg-white">
      <header className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-100 px-5 py-4">
        <div className="min-w-0">
          <h3 className="text-sm font-semibold text-slate-900">Relationships between the documents</h3>
          <p className="mt-0.5 text-xs text-slate-500">
            Comparisons this case needs that the catalogue does not hold. Each counts once you
            confirm it, and every figure is computed, never proposed.
          </p>
        </div>
        <button type="button" onClick={() => setWriting((open) => !open)} className="btn-ghost">
          {writing ? 'Close' : 'Write a relationship'}
        </button>
      </header>

      {error ? <div className="px-5 pt-3"><Notice tone="warn">{error}</Notice></div> : null}

      {writing ? (
        <WriteRelationship
          caseId={caseId}
          vocabulary={view.vocabulary}
          onWritten={async () => {
            setWriting(false)
            await load()
          }}
        />
      ) : null}

      {view.relationships.length === 0 ? (
        <p className="px-5 py-4 text-xs text-slate-500">
          None yet. The investigation proposes one where two documents should agree and no
          comparison above puts them side by side; you can write one too.
        </p>
      ) : (
        <ul className="divide-y divide-slate-100">
          {view.relationships.map((relationship) => (
            <li key={relationship.id} className="space-y-2 px-5 py-4">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div className="min-w-0">
                  <p className="text-sm font-medium text-slate-900">{relationship.title}</p>
                  {relationship.question ? (
                    <p className="mt-0.5 text-xs text-slate-500">{relationship.question}</p>
                  ) : null}
                </div>
                <div className="flex shrink-0 flex-wrap items-center gap-1.5">
                  <Chip
                    label={ORIGINS[relationship.origin] ?? humanise(relationship.origin)}
                    tone="bg-slate-100 text-slate-600 ring-slate-200"
                  />
                  <Chip
                    label={relationship.status === 'ACCEPTED' ? 'Confirmed' : 'Waiting for you'}
                    tone={
                      relationship.status === 'ACCEPTED'
                        ? 'bg-brand-50 text-brand-700 ring-brand-200'
                        : 'bg-amber-50 text-amber-800 ring-amber-200'
                    }
                  />
                </div>
              </div>

              <dl className="grid gap-x-4 gap-y-1 text-xs sm:grid-cols-[auto_1fr_auto]">
                <dt className="text-slate-500">This side</dt>
                <dd className="text-slate-700">{relationship.thisSide}</dd>
                <dd className="text-right tabular-nums text-slate-900">
                  {relationship.left ? sar(relationship.left) : ''}
                </dd>
                <dt className="text-slate-500">Against</dt>
                <dd className="text-slate-700">{relationship.against}</dd>
                <dd className="text-right tabular-nums text-slate-900">
                  {relationship.right ? sar(relationship.right) : ''}
                </dd>
                {relationship.difference ? (
                  <>
                    <dt className="font-medium text-slate-700">Left between them</dt>
                    <dd />
                    <dd className="text-right font-medium tabular-nums text-slate-900">
                      {sar(relationship.difference)}
                    </dd>
                  </>
                ) : null}
              </dl>

              {relationship.leftParts || relationship.rightParts ? (
                <p className="text-[11px] leading-relaxed text-slate-500">
                  {[relationship.leftParts, relationship.rightParts].filter(Boolean).join(' · ')}
                </p>
              ) : null}
              {relationship.skippedReason ? (
                <Notice tone="warn">{relationship.skippedReason}</Notice>
              ) : null}
              {relationship.periodWarning ? (
                <Notice tone="warn">{relationship.periodWarning}</Notice>
              ) : null}
              {relationship.rationale ? (
                <p className="text-[11px] leading-relaxed text-slate-500">
                  Why it was proposed: {relationship.rationale}
                </p>
              ) : null}

              {/* One gap, one place to ask about it. */}
              {relationship.sameAs ? (
                <Notice>
                  These two figures are already compared as “{relationship.sameAs.label}”
                  {relationship.sameAs.side ? ` under ${relationship.sameAs.side}` : ''}
                  {relationship.sameAs.unexplained
                    ? `, which leaves ${sar(relationship.sameAs.unexplained)}`
                    : ''}
                  . Ask about the gap from that comparison, so the taxpayer is asked once.
                </Notice>
              ) : null}

              {relationship.raised ? (
                <Notice>
                  {relationship.raised.how === 'raised'
                    ? 'Raised in Investigation: '
                    : 'The investigation already asks about a gap of this figure: '}
                  “{relationship.raised.statement}” - {STATE_LABEL[relationship.raised.state]}.
                  {onOpenQuestion ? (
                    <>
                      {' '}
                      <button
                        type="button"
                        onClick={() => onOpenQuestion(relationship.raised!.id)}
                        className="font-medium text-brand-700 underline-offset-2 hover:underline"
                      >
                        Open it in Investigation
                      </button>
                    </>
                  ) : null}
                </Notice>
              ) : null}

              <div className="flex flex-wrap items-center gap-2">
                <span className="text-[11px] text-slate-400">
                  {relationship.measuredIn !== 'now'
                    ? `Recorded in ${relationship.measuredIn}.`
                    : !view.roundsLeft
                      ? 'Measured now, on the documents as they stand. This case has run both its rounds, so no round will record it.'
                      : relationship.status === 'ACCEPTED'
                        ? 'Measured now; the next round records it.'
                        : 'Measured now; the next round records it once confirmed.'}
                </span>
                {relationship.status === 'PROPOSED' ? (
                  <button
                    type="button"
                    disabled={busy === relationship.id}
                    onClick={() => decide(relationship, 'ACCEPTED')}
                    className="btn-primary"
                  >
                    Confirm
                  </button>
                ) : null}
                {/* The route a gap takes towards a finding: a question first,
                    worked and settled in Investigation like any other. */}
                {relationship.raisable ? (
                  <button
                    type="button"
                    disabled={busy === relationship.id}
                    onClick={() => raise(relationship)}
                    className="btn-secondary py-1.5 text-xs"
                  >
                    Raise it in Investigation
                  </button>
                ) : null}
                <button
                  type="button"
                  disabled={busy === relationship.id}
                  onClick={() => decide(relationship, 'DISMISSED')}
                  className="btn-ghost"
                >
                  Set aside
                </button>
              </div>

              {/* A confirmed gap is one the taxpayer may be able to explain. The
                  ask opens drafted from both sides, their figures and what is
                  left between them, and joins the case's one pending request. */}
              {relationship.askable && relationship.askedAbout ? (
                <div className="border-t border-slate-100 pt-3">
                  <AskTaxpayer
                    caseId={caseId}
                    subject={relationship.askedAbout}
                    references={relationship.references}
                    settledBy={relationship.settledBy}
                    compact
                  />
                </div>
              ) : null}
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}

/** One population on one side: a document, the column summed, one optional filter. */
interface Population {
  dataset: string
  measure: string
  field: string
  op: string
  value: string
}

const EMPTY: Population = { dataset: '', measure: '', field: '', op: 'eq', value: '' }

function toSide(population: Population) {
  return {
    dataset: population.dataset,
    measure: population.measure,
    where: population.field
      ? [{ field: population.field, op: population.op, value: population.value || null }]
      : [],
  }
}

function WriteRelationship({
  caseId, vocabulary, onWritten,
}: {
  caseId: string
  vocabulary: RelationshipVocabulary
  onWritten: () => void
}) {
  const [title, setTitle] = useState('')
  const [question, setQuestion] = useState('')
  const [mine, setMine] = useState<Population[]>([{ ...EMPTY }])
  const [theirs, setTheirs] = useState<Population[]>([{ ...EMPTY }])
  const [error, setError] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)

  const ready =
    title.trim() !== '' &&
    [...mine, ...theirs].every((population) => population.dataset && population.measure)

  async function save() {
    setSaving(true)
    setError(null)
    try {
      const [first, ...rest] = mine.map(toSide)
      const [against, ...more] = theirs.map(toSide)
      await investigationApi.writeRelationship(caseId, {
        title: title.trim(),
        question: question.trim(),
        spec: {
          ...first,
          shape: 'COMPARE',
          ...(rest.length ? { plus: rest } : {}),
          against: { ...against, ...(more.length ? { plus: more } : {}) },
        },
      })
      onWritten()
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'That did not save.')
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="space-y-3 border-b border-slate-100 bg-slate-50/60 px-5 py-4">
      <div className="grid gap-2 sm:grid-cols-2">
        <label className="text-[11px] text-slate-500" htmlFor="relationship-title">
          What it is
          <input
            id="relationship-title"
            value={title}
            onChange={(event) => setTitle(event.target.value)}
            placeholder="Capitalised project costs against documented purchases"
            className="mt-1 w-full rounded-md border border-slate-200 px-2 py-1 text-xs text-slate-800"
          />
        </label>
        <label className="text-[11px] text-slate-500" htmlFor="relationship-question">
          The question it answers
          <input
            id="relationship-question"
            value={question}
            onChange={(event) => setQuestion(event.target.value)}
            className="mt-1 w-full rounded-md border border-slate-200 px-2 py-1 text-xs text-slate-800"
          />
        </label>
      </div>
      <SideEditor label="This side" name="mine" populations={mine} onChange={setMine} vocabulary={vocabulary} />
      <SideEditor label="Against" name="theirs" populations={theirs} onChange={setTheirs} vocabulary={vocabulary} />
      {error ? <Notice tone="warn">{error}</Notice> : null}
      <button type="button" disabled={!ready || saving} onClick={save} className="btn-primary">
        Save and confirm
      </button>
    </div>
  )
}

function SideEditor({
  label, name, populations, onChange, vocabulary,
}: {
  label: string
  name: string
  populations: Population[]
  onChange: (next: Population[]) => void
  vocabulary: RelationshipVocabulary
}) {
  function change(index: number, patch: Partial<Population>) {
    onChange(populations.map((population, at) => (at === index ? { ...population, ...patch } : population)))
  }

  return (
    <fieldset className="space-y-1.5">
      <legend className="text-[11px] font-medium text-slate-600">{label}</legend>
      {populations.map((population, index) => {
        const document = vocabulary.documents.find((entry) => entry.dataset === population.dataset)
        const id = `${name}-${index}`
        return (
          <div key={index} className="flex flex-wrap items-center gap-1.5">
            <select
              id={`${id}-document`}
              aria-label={`${label}: document ${index + 1}`}
              value={population.dataset}
              onChange={(event) => change(index, { dataset: event.target.value, measure: '', field: '', value: '' })}
              className="rounded-md border border-slate-200 px-2 py-1 text-[11px]"
            >
              <option value="">Document…</option>
              {vocabulary.documents.map((entry) => (
                <option key={entry.dataset} value={entry.dataset}>{entry.label}</option>
              ))}
            </select>
            <select
              id={`${id}-measure`}
              aria-label={`${label}: column summed ${index + 1}`}
              value={population.measure}
              onChange={(event) => change(index, { measure: event.target.value })}
              disabled={!document}
              className="rounded-md border border-slate-200 px-2 py-1 text-[11px]"
            >
              <option value="">Summing…</option>
              {(document?.measures ?? []).map((field) => (
                <option key={field} value={field}>{humanise(field)}</option>
              ))}
            </select>
            <select
              id={`${id}-field`}
              aria-label={`${label}: filter column ${index + 1}`}
              value={population.field}
              onChange={(event) => change(index, { field: event.target.value, value: '' })}
              disabled={!document}
              className="rounded-md border border-slate-200 px-2 py-1 text-[11px]"
            >
              <option value="">Every row</option>
              {(document?.fields ?? []).map((field) => (
                <option key={field} value={field}>where {humanise(field)}</option>
              ))}
            </select>
            {population.field ? (
              <>
                <select
                  id={`${id}-op`}
                  aria-label={`${label}: filter operator ${index + 1}`}
                  value={population.op}
                  onChange={(event) => change(index, { op: event.target.value })}
                  className="rounded-md border border-slate-200 px-2 py-1 text-[11px]"
                >
                  {vocabulary.operators.map((op) => (
                    <option key={op} value={op}>{humanise(op)}</option>
                  ))}
                </select>
                {population.field === 'account_role' || population.field === 'read_as' ? (
                  <select
                    id={`${id}-value`}
                    aria-label={`${label}: filter value ${index + 1}`}
                    value={population.value}
                    onChange={(event) => change(index, { value: event.target.value })}
                    className="rounded-md border border-slate-200 px-2 py-1 text-[11px]"
                  >
                    <option value="">Choose…</option>
                    {population.field === 'account_role'
                      ? vocabulary.roles.map((role) => (
                          <option key={role.value} value={role.value}>{role.label}</option>
                        ))
                      : vocabulary.readAs.map((answer) => (
                          <option key={answer} value={answer}>{humanise(answer)}</option>
                        ))}
                  </select>
                ) : (
                  <input
                    id={`${id}-value`}
                    aria-label={`${label}: filter value ${index + 1}`}
                    value={population.value}
                    onChange={(event) => change(index, { value: event.target.value })}
                    className="w-32 rounded-md border border-slate-200 px-2 py-1 text-[11px]"
                  />
                )}
              </>
            ) : null}
            {populations.length > 1 ? (
              <button
                type="button"
                onClick={() => onChange(populations.filter((_, at) => at !== index))}
                className="text-[11px] text-slate-400 hover:text-slate-600"
              >
                Remove
              </button>
            ) : null}
          </div>
        )
      })}
      <button
        type="button"
        onClick={() => onChange([...populations, { ...EMPTY }])}
        className="text-[11px] font-medium text-slate-500 underline-offset-2 hover:text-slate-700 hover:underline"
      >
        Add a document to this side
      </button>
    </fieldset>
  )
}
