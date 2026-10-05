/**
 * The vocabulary of a rule an auditor writes, kept apart from the dialog that
 * collects it.
 *
 * Its own module because it is data rather than a component, and because the
 * step that will read a draft - working out whether the engine can express it -
 * has no business importing a modal to find out what the fields are.
 */

import type { CheckFamily } from '../types'

/** What should happen when the check triggers. */
export type RuleOutcome = 'RAISE' | 'ASK_DOCUMENT' | 'ASK_INFORMATION' | 'OBSERVE'

export interface RuleDraft {
  name: string
  family: CheckFamily | ''
  whatShouldBeChecked: string
  /** Dataset keys, from the catalogue - never a document the platform cannot read. */
  documents: string[]
  regulation: string
  expectedLogic: string
  outcome: RuleOutcome | ''
}

export const EMPTY_DRAFT: RuleDraft = {
  name: '',
  family: '',
  whatShouldBeChecked: '',
  documents: [],
  regulation: '',
  expectedLogic: '',
  outcome: '',
}

/** The four tabs, described by the question each one asks. */
export const FAMILY_CHOICES: { value: CheckFamily; label: string; blurb: string }[] = [
  {
    value: 'VALIDATION',
    label: 'Validation',
    blurb: 'Whether a row is right in itself - arithmetic, a format, a date, a duplicate.',
  },
  {
    value: 'COMPLETENESS',
    label: 'Completeness',
    blurb: 'Whether anything is missing - a column, a gap in a series, a schedule never returned.',
  },
  {
    value: 'RECONCILIATION',
    label: 'Reconciliation',
    blurb: 'Whether two independent sources agree, and what is left between them.',
  },
  {
    value: 'INVESTIGATION',
    label: 'Investigation',
    blurb: 'A question worth putting to the file that no single row answers.',
  },
]

/** The four things the investigation can already do with what a round finds. */
export const OUTCOME_CHOICES: { value: RuleOutcome; label: string; blurb: string }[] = [
  {
    value: 'RAISE',
    label: 'Raise it for investigation',
    blurb: 'It opens as an issue for an auditor to work, alongside everything else the round found.',
  },
  {
    value: 'ASK_DOCUMENT',
    label: 'Request a document',
    blurb: 'It joins the next request to the taxpayer, naming the document that would settle it.',
  },
  {
    value: 'ASK_INFORMATION',
    label: 'Request information or a clarification',
    blurb: 'A question rather than a file. It joins the next letter in the same way.',
  },
  {
    value: 'OBSERVE',
    label: 'Record it as an observation',
    blurb: 'Noted on the case and nothing is asked. For something worth knowing that is not wrong.',
  },
]
