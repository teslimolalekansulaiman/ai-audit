import { useEffect, useRef, useState } from 'react'
import { useModalDismiss } from '../hooks/useModalDismiss'
import { Field } from './form/Field'
import { CloseIcon } from './Icons'
import { FAMILY_CHOICES, OUTCOME_CHOICES, type RuleDraft } from './newRuleDraft'

/**
 * The auditor describing a check the platform does not have.
 *
 * Written entirely in the language of the work. Nothing here asks for a column
 * name, a dataset, a threshold operator or anything else out of the engine's
 * vocabulary: an auditor who knew how to fill those in would not need this
 * form, and one who does not would fill them in wrongly and never find out.
 *
 * What the form is for is the *question*. Which population, what has to be
 * true of it, what settles it when it is not, and what should happen then.
 * Turning that into something the engine executes is a later step and a
 * different kind of work, and it is deliberately not happening here yet - see
 * the note the form shows on submit.
 *
 * Two things it refuses to do, both for the same reason. It does not offer a
 * document the platform cannot read, because a rule written against one could
 * never run and the auditor would find that out much later. And it never
 * proposes a regulation: an issue is allowed to have no regulatory basis, and
 * it is not allowed to have one the platform invented.
 */

interface NewRuleModalProps {
  /** The documents the platform reads, from the catalogue this page rendered. */
  documents: { value: string; label: string }[]
  draft: RuleDraft
  onChange: (draft: RuleDraft) => void
  onClose: () => void
}

export function NewRuleModal({ documents, draft, onChange, onClose }: NewRuleModalProps) {
  const [errors, setErrors] = useState<Partial<Record<keyof RuleDraft, string>>>({})
  const [submitted, setSubmitted] = useState(false)
  const firstFieldRef = useRef<HTMLInputElement>(null)

  useModalDismiss(onClose)
  useEffect(() => {
    firstFieldRef.current?.focus()
  }, [])

  function set<K extends keyof RuleDraft>(key: K, value: RuleDraft[K]) {
    onChange({ ...draft, [key]: value })
    setErrors((current) => ({ ...current, [key]: undefined }))
  }

  function toggleDocument(value: string) {
    const held = draft.documents.includes(value)
    set('documents', held
      ? draft.documents.filter((item) => item !== value)
      : [...draft.documents, value])
  }

  function submit(event: React.FormEvent) {
    event.preventDefault()
    const found: Partial<Record<keyof RuleDraft, string>> = {}
    if (!draft.name.trim()) found.name = 'Give it a name you would use when citing it.'
    if (!draft.family) found.family = 'Pick the kind of question this asks.'
    if (!draft.whatShouldBeChecked.trim()) {
      found.whatShouldBeChecked = 'Describe what has to be true, and what makes it wrong.'
    }
    if (draft.documents.length === 0) found.documents = 'Name at least one document it reads.'
    if (!draft.outcome) found.outcome = 'Say what should happen when it triggers.'
    setErrors(found)
    setSubmitted(Object.keys(found).length === 0)
  }

  const labelOf = (value: string) => documents.find((item) => item.value === value)?.label ?? value

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4 backdrop-blur-sm sm:p-6">
      <div className="absolute inset-0" onClick={onClose} aria-hidden="true" />

      {/* The form is long, so the body scrolls inside the frame rather than the
          frame scrolling off the screen: the header saying what this is and the
          footer holding the actions both stay where the auditor left them. */}
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="new-rule-title"
        className="relative flex max-h-full w-full max-w-3xl flex-col overflow-hidden rounded-2xl bg-slate-50 shadow-2xl"
      >
        <header className="flex shrink-0 items-start justify-between gap-4 border-b border-slate-200 bg-white px-6 py-4">
          <div>
            <h2 id="new-rule-title" className="text-lg font-semibold text-slate-900">
              Create a new rule
            </h2>
            <p className="mt-0.5 text-xs text-slate-500">
              Describe the check in your own words. Nothing here asks you to know how the platform
              is built.
            </p>
          </div>
          <button
            type="button"
            aria-label="Close"
            onClick={onClose}
            className="rounded-lg p-1.5 text-slate-400 transition hover:bg-slate-100 hover:text-slate-700"
          >
            <CloseIcon />
          </button>
        </header>

        {submitted ? (
          <NotYetConnected draft={draft} labelOf={labelOf} onBack={() => setSubmitted(false)} onClose={onClose} />
        ) : (
          <>
            <form id="new-rule-form" onSubmit={submit} className="min-h-0 flex-1 space-y-5 overflow-y-auto px-6 py-5">
              <Field
                label="Rule name"
                htmlFor="rule-name"
                required
                error={errors.name}
                hint="What you would call this when citing it in a working paper."
              >
                <input
                  ref={firstFieldRef}
                  id="rule-name"
                  type="text"
                  value={draft.name}
                  onChange={(event) => set('name', event.target.value)}
                  className={`field-input ${errors.name ? 'field-input-error' : ''}`}
                />
              </Field>

              <Field
                label="What kind of question is it"
                required
                error={errors.family}
                hint="This decides which tab it is filed under, and how its result reads."
              >
                <div className="grid gap-2 sm:grid-cols-2">
                  {FAMILY_CHOICES.map((choice) => (
                    <Choice
                      key={choice.value}
                      name="rule-family"
                      label={choice.label}
                      blurb={choice.blurb}
                      checked={draft.family === choice.value}
                      onSelect={() => set('family', choice.value)}
                    />
                  ))}
                </div>
              </Field>

              <Field
                label="What should be checked"
                htmlFor="rule-what"
                required
                error={errors.whatShouldBeChecked}
                hint={
                  'Write it the way you would explain it to a colleague: which lines it applies to, '
                  + 'what has to be true of them, and what makes one wrong.'
                }
              >
                <textarea
                  id="rule-what"
                  rows={4}
                  value={draft.whatShouldBeChecked}
                  onChange={(event) => set('whatShouldBeChecked', event.target.value)}
                  className={`field-input ${errors.whatShouldBeChecked ? 'field-input-error' : ''}`}
                />
              </Field>

              <Field
                label="Which documents or data it reads"
                required
                error={errors.documents}
                hint={
                  'Only the documents the platform parses into rows are offered. A rule written '
                  + 'against anything else could never run, and you would find that out much later.'
                }
              >
                <div className="flex flex-wrap gap-1.5">
                  {documents.map((document) => {
                    const held = draft.documents.includes(document.value)
                    return (
                      <button
                        key={document.value}
                        type="button"
                        aria-pressed={held}
                        onClick={() => toggleDocument(document.value)}
                        className={`rounded-lg border px-3 py-1.5 text-xs font-medium transition ${
                          held
                            ? 'border-brand-600 bg-brand-600 text-white'
                            : 'border-slate-300 bg-white text-slate-600 hover:bg-slate-50'
                        }`}
                      >
                        {document.label}
                      </button>
                    )
                  })}
                </div>
              </Field>

              <Field
                label="Regulation or article"
                htmlFor="rule-regulation"
                hint={
                  'Optional, and leaving it blank is a real answer. A check is allowed to have no '
                  + 'regulatory basis; it is not allowed to have one that was made up, so the '
                  + 'platform will never fill this in for you.'
                }
              >
                <input
                  id="rule-regulation"
                  type="text"
                  value={draft.regulation}
                  onChange={(event) => set('regulation', event.target.value)}
                  className="field-input"
                />
              </Field>

              <Field
                label="Calculation or expected logic"
                htmlFor="rule-logic"
                hint={
                  'Optional. Where the check turns on a figure, a rate, a date or a threshold, say '
                  + 'so here in ordinary words — the arithmetic is the platform’s to do.'
                }
              >
                <textarea
                  id="rule-logic"
                  rows={3}
                  value={draft.expectedLogic}
                  onChange={(event) => set('expectedLogic', event.target.value)}
                  className="field-input"
                />
              </Field>

              <Field
                label="What should happen when it triggers"
                required
                error={errors.outcome}
                hint="The same four things an auditor can do with anything else the round finds."
              >
                <div className="space-y-2">
                  {OUTCOME_CHOICES.map((choice) => (
                    <Choice
                      key={choice.value}
                      name="rule-outcome"
                      label={choice.label}
                      blurb={choice.blurb}
                      checked={draft.outcome === choice.value}
                      onSelect={() => set('outcome', choice.value)}
                    />
                  ))}
                </div>
              </Field>
            </form>

            <footer className="flex shrink-0 items-center justify-between gap-3 border-t border-slate-200 bg-white px-6 py-4">
              <p className="text-xs text-slate-500">
                Nothing is activated when you submit. What you write here is read back to you first.
              </p>
              <div className="flex gap-2">
                <button type="button" onClick={onClose} className="btn-secondary">Cancel</button>
                <button type="submit" form="new-rule-form" className="btn-primary">Submit</button>
              </div>
            </footer>
          </>
        )}
      </div>
    </div>
  )
}

/** One radio, drawn as a card, with the sentence that says what picking it means. */
function Choice({
  name, label, blurb, checked, onSelect,
}: { name: string; label: string; blurb: string; checked: boolean; onSelect: () => void }) {
  return (
    <label
      className={`flex cursor-pointer gap-2.5 rounded-lg border px-3 py-2.5 transition ${
        checked ? 'border-brand-600 bg-brand-50/60' : 'border-slate-200 bg-white hover:bg-slate-50'
      }`}
    >
      <input
        type="radio"
        name={name}
        checked={checked}
        onChange={onSelect}
        className="mt-0.5 h-3.5 w-3.5 shrink-0 accent-brand-600"
      />
      <span className="min-w-0">
        <span className="block text-xs font-semibold text-slate-800">{label}</span>
        <span className="mt-0.5 block text-[11px] leading-relaxed text-slate-500">{blurb}</span>
      </span>
    </label>
  )
}

/**
 * What the form says instead of pretending.
 *
 * A dialog that takes a rule, closes, and shows a tick would tell the auditor
 * their check is running. It is not running, and they would find that out the
 * next time a case passed clean on the thing they wrote this to catch. So the
 * submit reads the rule back, says in terms that nothing was created, and
 * names the two steps that are missing.
 */
function NotYetConnected({
  draft, labelOf, onBack, onClose,
}: {
  draft: RuleDraft
  labelOf: (value: string) => string
  onBack: () => void
  onClose: () => void
}) {
  const family = FAMILY_CHOICES.find((choice) => choice.value === draft.family)
  const outcome = OUTCOME_CHOICES.find((choice) => choice.value === draft.outcome)

  return (
    <>
      <div className="min-h-0 flex-1 space-y-4 overflow-y-auto px-6 py-5">
        <div className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3">
          <h3 className="text-sm font-semibold text-amber-900">No rule has been created</h3>
          <p className="mt-1 text-xs leading-relaxed text-amber-800">
            The step that turns what you wrote into something the engine can execute is not
            connected yet, and neither is the store that would keep it. Your wording is below and
            it is held for as long as this page is open — nothing has reached a case, and no check
            will run because of it.
          </p>
        </div>

        <dl className="divide-y divide-slate-200 overflow-hidden rounded-xl border border-slate-200 bg-white">
          <Row label="Rule name" value={draft.name} />
          <Row label="Kind of question" value={family?.label ?? ''} note={family?.blurb} />
          <Row label="What should be checked" value={draft.whatShouldBeChecked} />
          <Row label="Documents it reads" value={draft.documents.map(labelOf).join(', ')} />
          <Row
            label="Regulation or article"
            value={draft.regulation}
            empty="None stated — which is a real answer, and better than an invented one."
          />
          <Row
            label="Calculation or expected logic"
            value={draft.expectedLogic}
            empty="None stated."
          />
          <Row label="When it triggers" value={outcome?.label ?? ''} note={outcome?.blurb} />
        </dl>

        <div className="rounded-xl border border-slate-200 bg-white px-4 py-3">
          <h3 className="text-xs font-semibold tracking-wide text-slate-500 uppercase">
            What is still missing
          </h3>
          <ol className="mt-2 space-y-1.5 text-xs leading-relaxed text-slate-600">
            <li>
              <span className="font-medium text-slate-800">1 · Reading it.</span>{' '}
              Working out whether the check turns on a quantity the engine can compute, on what the
              descriptions say, or on something the platform cannot express yet — and saying which,
              rather than approximating.
            </li>
            <li>
              <span className="font-medium text-slate-800">2 · Showing you what it would do.</span>{' '}
              The check read back in full, run against the case you have open, so you approve a
              result and not a sentence. Nothing activates until you do.
            </li>
          </ol>
        </div>
      </div>

      <footer className="flex shrink-0 items-center justify-end gap-2 border-t border-slate-200 bg-white px-6 py-4">
        <button type="button" onClick={onBack} className="btn-secondary">Back to the form</button>
        <button type="button" onClick={onClose} className="btn-primary">Done</button>
      </footer>
    </>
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
