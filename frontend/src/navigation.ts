/** Workspace navigation: the case list, or one open case on one of its tabs. */

/**
 * The investigation, in three tabs.
 *
 * It was ten, one per engine: validation, reconciliation, flags, the AI
 * investigator, evidence, regulation, outcome. That is the shape of the system
 * rather than the shape of the work, and it made the auditor assemble one
 * issue out of four pages - the flag on one, the AI's reading of it on another,
 * the regulation on a third, and the same issue listed again on the outcome.
 *
 * Three tabs follow what an auditor actually does: see what evidence there is,
 * work the analysis, then conclude. The engines are untouched; only the route
 * to them changed.
 */
export const INVESTIGATION_TABS = [
  { key: 'documents', label: 'Documents' },
  { key: 'analysis', label: 'Analysis' },
  { key: 'findings', label: 'Findings & Report' },
] as const

/**
 * Documents holds four sections, in the order the work happens.
 *
 * An audit starts by asking: an email goes to the taxpayer saying what is
 * required and enclosing the schedule they are to fill in. What comes back is
 * the pack. Those are two different things - one is what we said, the other is
 * what we were given - and keeping the record of the ask beside the answers is
 * what lets an auditor read a file against what was actually requested.
 *
 * The third is that reading, done: the ask and the answers set against each
 * other. Three things asked and one returned, or a schedule that came back
 * with two columns gone, are both visible only by holding the two sections
 * either side of it together, and every auditor was doing that from memory.
 *
 * The fourth is what the file's own words mean, and it is last because it is
 * the last thing done to a file before anything is concluded from it. It sat
 * under Analysis, which put it after the work that consumes it: the checks and
 * the comparisons decline until these are settled, so an auditor ran an
 * investigation, read a screen of "could not classify", went two levels down
 * to settle the readings, and ran again. The second run was the real one and
 * the first was a guaranteed under-report.
 *
 * So the whole tab is now one activity - get the file in, and establish what is
 * in it - and the investigation runs from the end of it, against settled
 * inputs. Which is the order an audit actually runs in.
 */
export const DOCUMENT_SECTIONS = [
  { key: 'correspondence', label: 'Correspondence to taxpayer' },
  { key: 'received', label: 'Received documents' },
  { key: 'completeness', label: 'Completeness' },
  { key: 'readings', label: 'Readings' },
] as const

/**
 * Findings & Report holds two sections, in the order the work happens.
 *
 * Deciding the issues and writing the report are two activities, not one
 * screen. The report is drawn from the finalized outcome and cannot exist
 * before the auditor has signed one off, so it lived at the bottom of Findings
 * behind a toggle - which put the deliverable of the whole audit somewhere an
 * auditor had to scroll past their own sign-off panel to reach, and made it
 * look like part of deciding rather than the thing deciding is for.
 */
export const FINDINGS_SECTIONS = [
  { key: 'findings', label: 'Findings' },
  { key: 'report', label: 'Report' },
] as const

/**
 * Analysis holds three visible sections at a second level, and one hidden.
 *
 * They are sections rather than tabs because they are one activity seen at
 * different depths: what the files support, what reconciles, and what all of it
 * adds up to as issues. Investigation is last because it consumes the others.
 *
 * All three read; none of them asks. What the file's own words mean is settled
 * on Documents, before a round runs, because every section here declines until
 * it has been - see DOCUMENT_SECTIONS.
 */
export const ANALYSIS_SECTIONS = [
  // Hidden, not removed. The section still builds and still renders if
  // something routes to it - what it stops doing is offering itself as a
  // place to go. Deleting it would take the code with it, and the decision
  // that it is not wanted on screen is a lighter one than that.
  { key: 'overview', label: 'Overview', hidden: true },
  { key: 'validation', label: 'Validation' },
  { key: 'reconciliation', label: 'Reconciliation' },
  { key: 'investigation', label: 'Investigation' },
  // A second presentation of the five above, added beside them rather than
  // replacing any of them. The five sections are the engines; this is the one
  // page an auditor works, with every engine's output in one rail and one
  // panel. Both stay until somebody has used the new one on a real case and
  // said which they want - a rewrite that deletes the screen people know, on
  // the strength of a design nobody has worked a case in, is a rewrite that
  // gets reverted.
  //
  // Hidden since, the same way as Overview: it still builds and still renders
  // if something routes to it, and `hidden: false` puts it back on the chip row.
  { key: 'optionb', label: 'Option B - Findings', hidden: true },
] as const

/** Case context sits beside the investigation, not inside it. */
export const CASE_TABS = [
  { key: 'details', label: 'Case details' },
  { key: 'status', label: 'Status history' },
] as const

export type InvestigationTabKey = (typeof INVESTIGATION_TABS)[number]['key']
export type DocumentSectionKey = (typeof DOCUMENT_SECTIONS)[number]['key']
export type FindingsSectionKey = (typeof FINDINGS_SECTIONS)[number]['key']
export type AnalysisSectionKey = (typeof ANALYSIS_SECTIONS)[number]['key']
export type CaseTabKey = (typeof CASE_TABS)[number]['key']
export type TabKey = InvestigationTabKey | CaseTabKey

export const DEFAULT_CASE_TAB: TabKey = 'documents'
/**
 * Documents opens on what came back.
 *
 * The correspondence is written once and read occasionally; the pack is worked
 * every time the tab is opened, and the button that runs the investigation is
 * on it. Landing on the section that is used most is worth more than landing
 * on the one that happens to come first in the workflow.
 */
export const DEFAULT_DOCUMENT_SECTION: DocumentSectionKey = 'received'
//: Validation, because Overview is hidden and a tab cannot open on a section
//  that offers no way back to itself.
export const DEFAULT_ANALYSIS_SECTION: AnalysisSectionKey = 'validation'
/**
 * Findings opens on the decisions, because the report has nothing to be built
 * from until they are made.
 */
export const DEFAULT_FINDINGS_SECTION: FindingsSectionKey = 'findings'

export function isInvestigationTab(tab: TabKey): tab is InvestigationTabKey {
  return INVESTIGATION_TABS.some((entry) => entry.key === tab)
}

export type View =
  | { kind: 'cases' }
  /** The rule catalogue. Reference material, and open to no case in particular. */
  | { kind: 'rules' }
  /** The regulatory corpus: what is loaded, and whether retrieval reaches it. */
  | { kind: 'regulations' }
  /** Which models the platform answers on. A deployment setting, not an audit one. */
  | { kind: 'models' }
  | { kind: 'case'; caseId: string; tab: TabKey }
