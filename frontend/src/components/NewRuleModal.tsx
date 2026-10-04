import { useEffect, useRef, useState } from 'react'
import { useModalDismiss } from '../hooks/useModalDismiss'
import { ApiError, type RulePreview, readRuleDraft } from '../lib/api'
import { Field } from './form/Field'
import { CloseIcon } from './Icons'
import { NewRulePreview } from './NewRulePreview'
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
 * Submitting reads it into a plan and shows that plan back - the compiled spec
 * in its own words, the workflow that would execute it, and what that workflow
 * did on a file the auditor already holds - so what gets approved is a result
 * rather than a sentence. The auditor approves that workflow or sends it back;
 * they do not assemble it, because a step they had edited here would be a step
 * nothing had validated.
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
  /**
   * Whose caseload to offer a trial from. Narrowed the way the case list is
   * narrowed: this adds a way to try a check, not a way to read a file the
   * auditor is not on.
   */
  officer?: string
  draft: RuleDraft
  onChange: (draft: RuleDraft) => void
  onClose: () => void
}

export function NewRuleModal({ documents, officer, draft, onChange, onClose }: NewRuleModalProps) {
  const [errors, setErrors] = useState<Partial<Record<keyof RuleDraft, string>>>({})
  const [preview, setPreview] = useState<RulePreview | null>(null)
  const [reading, setReading] = useState(false)
  const [failed, setFailed] = useState('')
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

  async function submit(event: React.FormEvent) {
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
    if (Object.keys(found).length > 0) return

    setReading(true)
    setFailed('')
    try {
      setPreview(await readRuleDraft(draft, officer))
    } catch (error) {
      // A reading that could not be fetched is a fact about the platform, and
      // the form stays where it is rather than showing a panel about the check.
      setFailed(error instanceof ApiError ? error.message : 'The check could not be read.')
    } finally {
      setReading(false)
    }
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

        {preview ? (
          <NewRulePreview
            draft={draft}
            plan={preview.plan}
            trial={preview.trial}
            cases={preview.cases}
            workflow={preview.workflow}
            cannotKeep={preview.cannotKeep}
            labelOf={labelOf}
            onBack={() => setPreview(null)}
            onClose={onClose}
          />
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

            <footer className="flex shrink-0 flex-wrap items-center justify-between gap-3 border-t border-slate-200 bg-white px-6 py-4">
              <p className="text-xs text-slate-500">
                {failed || 'Nothing is activated. The check is read back to you, and run, before anything is kept.'}
              </p>
              <div className="flex gap-2">
                <button type="button" onClick={onClose} className="btn-secondary">Cancel</button>
                <button
                  type="submit"
                  form="new-rule-form"
                  disabled={reading}
                  className="btn-primary disabled:opacity-60"
                >
                  {reading ? 'Reading it\u2026' : 'Read it back'}
                </button>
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
