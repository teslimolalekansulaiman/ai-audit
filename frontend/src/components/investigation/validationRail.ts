/**
 * What the validation rail is made of, apart from what draws it.
 *
 * One grouping, two screens. The validation section renders it as three tabs
 * over one rail; the one-page findings screen renders the same rows under its
 * own heading with every verdict at once. A second grouping for the second
 * screen would be a second thing to keep true, and the first divergence would
 * be a count on one page disagreeing with the rows on the other.
 *
 * A module rather than three more exports beside the components, because a
 * file that exports both stops hot-reloading either.
 */

import { count } from '../../investigation/display'
import type {
  ConsolidatedIssue, DocumentObservation, RuleResult, ValidationSection,
} from '../../investigation/types'

type Tab = 'open' | 'passed' | 'notRun'

/**
 * Which verdicts a build of the rail admits.
 *
 * The three the tabs above separate, plus `all` — which no tab on this screen
 * selects, and which the one-page findings screen builds with. There a check's
 * verdict is a word on its row rather than the tab it is filed under, because
 * that page's separation is by engine, not by outcome.
 */
export type ValidationFilter = Tab | 'all'

/** A cause awaiting a decision, a fact about a file, or one check's verdict. */
export type ValidationRow =
  | { kind: 'decision'; id: string; issue: ConsolidatedIssue }
  | { kind: 'observation'; id: string; group: string; observation: DocumentObservation }
  | { kind: 'check'; id: string; group: string; result: RuleResult }

export interface ValidationGroup {
  key: string
  label: string
  /** How many of this group's checks ran at all, for "4 of 13". */
  ran: number
  rows: ValidationRow[]
}

function belongs(status: string, tab: ValidationFilter): boolean {
  if (tab === 'all') return true
  if (tab === 'notRun') return status === 'NOT_RUN'
  if (tab === 'passed') return status === 'PASSED' || status === 'PASS_WITH_TOLERANCE'
  return status === 'WARNING' || status === 'EXCEPTION'
}

/**
 * The rail, assembled once and rendered by whoever asked for it.
 *
 * Lifted out of the component so the one-page findings screen builds its
 * validation group from exactly this, rather than from a second grouping that
 * would drift from this one the first time either changed. The order is the
 * argument: the causes gate sign-off, an observation qualifies everything
 * beneath it, and the checks follow.
 */
export function validationGroups(
  sections: ValidationSection[],
  issues: ConsolidatedIssue[],
  observations: DocumentObservation[],
  tab: ValidationFilter,
): ValidationGroup[] {
  const built: ValidationGroup[] = []
  // The causes first, and only where a decision is actually outstanding.
  // They are the one thing on this screen that gates sign-off.
  if ((tab === 'open' || tab === 'all') && issues.length > 0) {
    built.push({
      key: 'decisions',
      label: 'Needs your decision',
      ran: issues.length,
      rows: issues.map((issue) => ({ kind: 'decision', id: `i:${issue.key}`, issue })),
    })
  }
  const placed = new Set<DocumentObservation>()
  for (const section of sections) {
    // Pinned above the checks rather than sorted in among them. An
    // observation qualifies what is beneath it, and one read after a list of
    // identifier failures is one read too late.
    //
    // On every tab, because it qualifies a pass as much as a failure - a
    // register nobody could test on a field reads green on that field, and
    // that is the reading this exists to prevent.
    const about: ValidationRow[] = observations
      .filter((observation) => observation.document === section.documentKind)
      .map((observation) => {
        placed.add(observation)
        return {
          kind: 'observation',
          id: `o:${section.key}:${observation.kind}`,
          group: section.label,
          observation,
        }
      })
    const rows: ValidationRow[] = [
      ...about,
      ...section.results
        .filter((result) => belongs(result.status, tab))
        .map((result) => ({
          kind: 'check' as const,
          id: `c:${section.key}:${result.ruleCode}`,
          group: section.label,
          result,
        })),
    ]
    if (rows.length === 0) continue
    built.push({
      key: section.key,
      label: section.label,
      // Checks only. An observation is not a check, and counting it would
      // make "4 of 14" a figure that means neither one thing nor the other.
      ran: section.results.length - section.notRun,
      rows,
    })
  }
  // Anything about a file with no section of its own - the VAT return carries
  // no rule category any more, so its observations would otherwise vanish.
  // Silence here is the false pass rule 2b exists to prevent, so they get a
  // group rather than a banner.
  const homeless = observations.filter((observation) => !placed.has(observation))
  if (homeless.length > 0) {
    built.push({
      key: 'about-the-files',
      label: 'About the files',
      ran: 0,
      rows: homeless.map((observation) => ({
        kind: 'observation',
        id: `o:loose:${observation.document}:${observation.kind}`,
        group: 'About the files',
        observation,
      })),
    })
  }
  return built
}

/**
 * What an observation costs, in the grammar the rail already speaks.
 *
 * A row under a check reads "55 row(s) read". An observation's equivalent is
 * how much of the population it takes out of reach, and which checks it
 * reaches - because a withheld check that does not report how much it could
 * not assess is indistinguishable from one that looked and found nothing.
 */
export function observationUnder(observation: DocumentObservation): string {
  if (observation.suppresses && observation.covers > 0) {
    const named = observation.qualifies.length > 0
      ? ` on ${observation.qualifies.join(', ')}`
      : ''
    return `${count(observation.covers)} row(s) withheld${named}`
  }
  return 'about this file, not the taxpayer'
}
