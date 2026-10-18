/**
 * Every check this round ran, in one rail and one panel.
 *
 * What it replaces: a page of cards, each folded shut, each opening onto more
 * cards. An auditor reading a case had to click to find out whether there was
 * anything to read, and the section that actually gated sign-off was a
 * disclosure triangle labelled "Record a disposition" - a phrase that names the
 * thing you do to it rather than the thing it is.
 *
 * Three claims are separable, and the tabs are the separation:
 *
 *   did not pass   what the checks found, and the causes awaiting a decision
 *   passed         what each one examined, and what its pass does not say
 *   did not run    what could not be looked at, and which document opens it
 *
 * The third is the one a screen is always tempted to drop, and it is the one
 * the whole engine rests on: a green screen because the data is clean and a
 * green screen because the column was missing look identical, and only one of
 * them means the taxpayer is compliant. Off the default view is fine. Absent
 * is not.
 *
 * Within a tab the rail groups by what produced the finding - the causes
 * needing a decision first, then each register, then the reviews that read the
 * file as a body of trading rather than line by line. Selection replaces
 * expansion, so the number of things on screen never changes.
 */

import { useCallback, useEffect, useMemo, useState } from 'react'
import { investigationApi } from '../../investigation/api'
import { MOST_LINES, count, figureLabel, groupDigits, humanise, sar, units } from '../../investigation/display'
import type {
  ConsolidatedIssue, DocumentObservation, RuleExceptionRow, RuleResult, SpecException, ValidationSection,
} from '../../investigation/types'
import { AffectedLines } from './AffectedLines'
import { ObservationRow } from './DocumentObservations'
import { foldedCount, observationUnder, validationGroups } from './validationRail'
import type { ValidationGroup, ValidationRow } from './validationRail'
import { AskTaxpayer } from './AskTaxpayer'
import { IssueDecision } from './IssueDecision'

type Tab = 'open' | 'passed' | 'notRun'

type Row = ValidationRow
type Group = ValidationGroup

const TABS: { id: Tab; label: string }[] = [
  { id: 'open', label: 'What did not pass' },
  { id: 'passed', label: 'What passed' },
  { id: 'notRun', label: 'What did not run' },
]

/** The rail's colour rules. The bright green and orange carry no text, so they hold. */
const SEVERITY_RAIL: Record<string, string> = {
  CRITICAL: 'bg-coral-ink',
  HIGH: 'bg-coral',
  MEDIUM: 'bg-gold',
  LOW: 'bg-ink-muted',
  INFO: 'bg-ink-muted',
}

/** Dark text on a soft tint of its own hue: white on either brand colour does
 *  not reach 4.5:1 at chip size, and a chip that has to shout is the wrong
 *  instrument anyway. */
const SEVERITY_CHIP: Record<string, string> = {
  CRITICAL: 'bg-coral-soft text-coral-ink',
  HIGH: 'bg-orange-50 text-orange-800',
  MEDIUM: 'bg-gold-soft text-gold-ink',
  LOW: 'bg-slate-100 text-ink-soft',
  INFO: 'bg-slate-100 text-ink-soft',
}


export function ValidationFindings({
  caseId,
  round,
  sections,
  issues,
  observations,
  members,
  onDecided,
}: {
  caseId: string
  /** The round these sections are from, so a check's lines are read from the
      same one. Absent means the latest. */
  round?: number | null
  sections: ValidationSection[]
  issues: ConsolidatedIssue[]
  /**
   * What each attached file *is*, established before any check judged it.
   *
   * These used to be a banner above the Reconciliation tab, which is neither
   * where they were produced nor where they matter: a register whose supplier
   * identifiers were replaced qualifies identifier checks, and those are on
   * this screen. They sit at the top of their own document's group, because an
   * observation changes how every row beneath it reads.
   */
  observations: DocumentObservation[]
  members: Map<string, SpecException>
  onDecided: () => void
}) {
  const [tab, setTab] = useState<Tab>('open')
  const [picked, setPicked] = useState<string | null>(null)

  const groups = useMemo<Group[]>(
    () => validationGroups(sections, issues, observations, tab),
    [sections, issues, observations, tab],
  )

  const flat = useMemo(() => groups.flatMap((group) => group.rows), [groups])
  // Falling back to the first row is also what changes tab: a selection made
  // on one tab names a row the next one does not hold, so it lands on that
  // tab's first row without an effect reaching in to clear it.
  const current = flat.find((row) => row.id === picked) ?? flat[0] ?? null

  const totals: Record<Tab, number> = {
    // Less the checks shown under a cause with the same lines: the count is
    // of the findings on the rail, and those are one finding each.
    open:
      sections.reduce((n, s) => n + s.warnings + s.exceptions, 0) +
      issues.length -
      foldedCount(sections, issues),
    passed: sections.reduce((n, s) => n + s.passed, 0),
    notRun: sections.reduce((n, s) => n + s.notRun, 0),
  }

  return (
    <section className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-sm font-semibold text-ink">Validation findings</h2>
        <div className="flex gap-1 rounded-lg bg-sand-soft p-1">
          {TABS.map((entry) => (
            <button
              key={entry.id}
              type="button"
              onClick={() => setTab(entry.id)}
              aria-pressed={tab === entry.id}
              className={`flex items-center gap-2 rounded-md px-3.5 py-2 text-sm transition ${
                tab === entry.id
                  ? 'border border-sand-rule bg-white font-semibold text-ink'
                  : 'border border-transparent font-medium text-ink-muted hover:text-ink'
              }`}
            >
              {entry.label}
              <span
                className={`rounded-full px-1.5 py-px font-mono text-[11px] font-medium ${
                  entry.id === 'open'
                    ? 'bg-coral-soft text-coral-ink'
                    : entry.id === 'passed'
                      ? 'bg-teal-soft text-teal-ink'
                      : 'bg-sand-soft text-ink-soft'
                }`}
              >
                {totals[entry.id]}
              </span>
            </button>
          ))}
        </div>
      </div>

      {current === null ? (
        <p className="rounded-xl border border-sand-rule bg-white px-5 py-8 text-center text-sm text-ink-muted">
          {tab === 'open'
            ? 'Nothing failed a check this round. Read what passed and what could not run before taking that for a clean case.'
            : tab === 'passed'
              ? 'No check has passed yet this round.'
              : 'Every check this round could run, ran.'}
        </p>
      ) : (
        <div className="flex flex-col gap-4 lg:flex-row">
          <nav className="w-full shrink-0 overflow-hidden rounded-xl border border-sand-rule bg-white lg:w-[24rem]">
            {groups.map((group) => (
              <div key={group.key}>
                <div className="flex items-baseline justify-between gap-3 border-y border-sand-rule bg-sand-soft px-4 py-2 first:border-t-0">
                  <span className="text-[11px] font-semibold tracking-wider text-ink-soft uppercase">
                    {group.label}
                  </span>
                  <span className="font-mono text-[11px] text-ink-muted">
                    {/* The comparisons are causes rather than checks, so the
                        count beside them is how many there are and not how
                        many of a population ran. */}
                    {group.key === 'cross-document'
                      ? `${count(group.rows.length)} open`
                      : `${group.rows.length} of ${group.ran}`}
                  </span>
                </div>
                <ul>
                  {group.rows.map((row) => (
                    <RailRow
                      key={row.id}
                      row={row}
                      selected={row.id === current.id}
                      onPick={() => setPicked(row.id)}
                    />
                  ))}
                </ul>
              </div>
            ))}
          </nav>

          <div className="min-w-0 flex-1 rounded-xl border border-sand-rule bg-white p-6">
            {current.kind === 'decision' ? (
              <DecisionDetail
                caseId={caseId}
                issue={current.issue}
                members={members}
                alsoRaisedBy={current.alsoRaisedBy}
                onDecided={onDecided}
              />
            ) : current.kind === 'observation' ? (
              <ObservationDetail
                caseId={caseId}
                group={current.group}
                observation={current.observation}
                onAsked={onDecided}
              />
            ) : (
              <CheckDetail
                caseId={caseId}
                round={round}
                group={current.group}
                result={current.result}
                onActed={onDecided}
              />
            )}
          </div>
        </div>
      )}
    </section>
  )
}

function RailRow({ row, selected, onPick }: { row: Row; selected: boolean; onPick: () => void }) {
  const rail =
    row.kind === 'decision'
      ? (SEVERITY_RAIL[row.issue.severity] ?? 'bg-ink-muted')
      : row.kind === 'observation'
        ? // A settled question is not a limitation, so it does not carry the
          // colour of one. The register ran negative, the return said which
          // reading was meant, and nothing is withheld.
          (row.observation.kind === 'SIGN_SETTLED' ? 'bg-teal' : 'bg-gold')
        : row.result.status === 'NOT_RUN'
          ? 'bg-sand'
          : row.result.status === 'PASSED' || row.result.status === 'PASS_WITH_TOLERANCE'
            ? 'bg-teal'
            : (SEVERITY_RAIL[row.result.severity] ?? 'bg-gold')
  const title =
    row.kind === 'decision'
      ? row.issue.headline
      : row.kind === 'observation'
        ? row.observation.statement
        : row.result.ruleName
  const code =
    row.kind === 'decision'
      ? row.issue.ruleId
      : row.kind === 'observation'
        ? humanise(row.observation.kind)
        : row.result.ruleCode
  const figure =
    row.kind === 'decision'
      ? row.issue.exposure
        ? sar(row.issue.exposure)
        : ''
      : row.kind === 'observation'
        ? ''
        : row.result.vatImpact
          ? sar(row.result.vatImpact)
          : ''
  const under =
    row.kind === 'decision'
      ? `${count(row.issue.count)} transaction(s)`
      : row.kind === 'observation'
        ? // What it costs, in the grammar the rail already uses. A withheld
          // check that does not say how much of the population it could not
          // assess is indistinguishable from one that looked and found nothing.
          observationUnder(row.observation)
        : row.result.status === 'NOT_RUN'
          ? 'did not run'
          : `${count(row.result.recordsEvaluated)} row(s) read`

  return (
    <li>
      <button
        type="button"
        onClick={onPick}
        aria-current={selected ? 'true' : undefined}
        className={`flex w-full items-center gap-3 border-b border-sand-rule/60 py-2.5 pr-3.5 text-left transition ${
          selected ? 'bg-teal-soft' : 'bg-white hover:bg-sand-paper'
        }`}
      >
        <span className={`h-8 w-[3px] shrink-0 rounded-r ${rail}`} />
        <span className="min-w-0 flex-1">
          <span className="block truncate text-[13px] font-medium text-ink">{title}</span>
          <span className="mt-px block font-mono text-[10.5px] text-ink-faint">
            {code} · {under}
          </span>
        </span>
        {figure ? (
          <span className="shrink-0 font-mono text-xs tabular-nums text-ink-soft">{figure}</span>
        ) : null}
      </button>
    </li>
  )
}

/** A cause, and the judgement that closes it. */
export function DecisionDetail({
  caseId,
  issue,
  members,
  alsoRaisedBy = [],
  onDecided,
}: {
  caseId: string
  issue: ConsolidatedIssue
  members: Map<string, SpecException>
  /** Checks that took issue with exactly these lines, shown here rather than
      listed again as findings of their own. */
  alsoRaisedBy?: RuleResult[]
  onDecided: () => void
}) {
  const rows = issue.memberIds.map((id) => members.get(id)).filter((r): r is SpecException => !!r)

  return (
    <div className="space-y-5">
      <Header
        chip={issue.severity}
        chipTone={SEVERITY_CHIP[issue.severity] ?? 'bg-slate-100 text-ink-soft'}
        code={issue.ruleId}
        group={humanise(issue.status)}
        title={issue.headline}
      />

      {/*
        Labelled in words an auditor uses, not in the platform's own.

        "Exposure / Transactions / Stating an amount 3 of 3" was three labels
        and two of them meant nothing to the reader. "Exposure" is a term of
        art nobody agreed on; the figure is the VAT the issue puts in question.
        "Stating an amount 3 of 3" is a ratio whose numerator and denominator
        both need explaining, and when the two are equal it says nothing at all
        - so it is shown only when they differ, and then as the fact it is:
        some of these rows carry no figure, so the total is lower than the
        issue really is.
      */}
      <Figures
        entries={[
          ['VAT in question', issue.exposure ? sar(issue.exposure) : 'none calculable'],
          ['Transactions affected', String(issue.count)],
          ...(issue.priced < issue.count
            ? [['Of those, carrying a figure', `${issue.priced} of ${issue.count}`] as [string, string]]
            : []),
        ]}
      />

      {alsoRaisedBy.length > 0 ? (
        <div className="rounded-lg border border-sand-rule bg-sand-paper px-4 py-3">
          <p className="text-[11px] font-semibold tracking-wider text-ink-muted uppercase">
            Also found by
          </p>
          <ul className="mt-1.5 space-y-2">
            {alsoRaisedBy.map((check) => (
              <li key={check.ruleCode} className="text-[13px] leading-relaxed text-ink-soft">
                <span className="font-medium text-ink">{check.ruleName}</span>{' '}
                <span className="font-mono text-[11px] text-ink-faint">{check.ruleCode}</span>
                <span className="block">{check.summary}</span>
              </li>
            ))}
          </ul>
          <p className="mt-2 text-[11px] text-ink-faint">
            The same {count(issue.count)} transaction(s), so one finding rather than{' '}
            {alsoRaisedBy.length === 1 ? 'two' : `${alsoRaisedBy.length + 1}`}.
          </p>
        </div>
      ) : null}

      {issue.example ? (
        <Block label="What it looks like on one transaction">{issue.example}</Block>
      ) : null}
      <Caveats reasons={issue.qualifiedBy} />
      <RestedOn reasons={issue.restedOn} />
      {issue.remediation ? (
        <Block label="What would resolve it">{issue.remediation}</Block>
      ) : null}

      {issue.requiredDocuments.length > 0 ? (
        <p className="text-xs text-ink-muted">
          Documents that would answer it: {issue.requiredDocuments.map(humanise).join(', ')}.
        </p>
      ) : null}

      {rows.length > 0 ? (
        <div className="overflow-hidden rounded-lg border border-sand-rule">
          <div className="border-b border-sand-rule bg-sand-paper px-3 py-1.5">
            <p className="text-[11px] font-medium tracking-wide text-ink-muted uppercase">
              Every transaction this was found on
            </p>
            <p className="mt-0.5 text-[11px] normal-case text-ink-faint">
              The reference, what the check found on that row, and the amount it puts in question.
            </p>
          </div>
          <ul className="max-h-64 divide-y divide-sand-rule/60 overflow-y-auto">
            {rows.map((row) => (
              <li key={row.id} className="flex items-start gap-3 px-3 py-2">
                <span className="font-mono text-[11px] text-ink-faint">{row.evidenceRef}</span>
                <span className="min-w-0 flex-1 text-xs text-ink-soft">{row.description}</span>
                <span className="shrink-0 font-mono text-[11px] tabular-nums text-ink-soft">
                  {row.amountSar ? sar(row.amountSar) : '-'}
                </span>
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      <div className="border-t border-sand-rule pt-4">
        <p className="mb-2 text-[11px] font-semibold tracking-wider text-ink-muted uppercase">
          Your decision
        </p>
        <IssueDecision caseId={caseId} issue={issue} onDecided={onDecided} />
        {/* Beside the statuses rather than among them, because they answer
            different questions. A status says how far along this issue is; an
            ask is a thing to do about it, and an issue can be In progress
            precisely because something was asked. */}
        <div className="mt-3">
          <AskTaxpayer
            caseId={caseId}
            /* The fault, not the headline: the headline ends in "(4
               transactions, SAR 1,234.00)" and the draft states the count in
               its own sentence a clause later. */
            subject={issue.fault || issue.headline}
            /* So the request cites the article recorded for the check, where
               one is - never the check's code, which is the platform's name
               for its own work. */
            checkCode={issue.ruleId}
            remediation={issue.remediation}
            count={issue.count}
            /* The invoice numbers, account references and the rest, which the
               panel has been holding and the request never said. */
            references={issue.references}
            unsettled={issue.restedOn.length > 0}
            onAsked={onDecided}
          />
        </div>
      </div>
    </div>
  )
}

/** One check's verdict, read against what it actually looked at. */
export function CheckDetail({
  caseId,
  round,
  group,
  result,
  onActed,
}: {
  caseId: string
  /** The round the result is from. Absent means the latest. */
  round?: number | null
  group: string
  result: RuleResult
  onActed: () => void
}) {
  // Read off the verdict rather than off the tab the row was filed under. The
  // two always agreed here, and could not on a page whose separation is by
  // engine rather than by outcome - where one rail carries all three at once.
  const passed = result.status === 'PASSED' || result.status === 'PASS_WITH_TOLERANCE'
  const notRun = result.status === 'NOT_RUN'
  const metrics = Object.entries(result.metrics ?? {})

  return (
    <div className="space-y-5">
      <Header
        chip={notRun ? 'Did not run' : passed ? 'Passed' : humanise(result.severity)}
        chipTone={
          notRun
            ? 'bg-sand-soft text-ink-soft'
            : passed
              ? 'bg-teal-soft text-teal-ink'
              : (SEVERITY_CHIP[result.severity] ?? 'bg-gold-soft text-gold-ink')
        }
        code={result.ruleCode}
        group={group}
        title={result.ruleName}
      />

      {notRun ? null : (
        <Figures
          entries={[
            ['Rows examined', String(result.recordsEvaluated)],
            // Counted in what the check counted: a statement of six rows with
            // seven missing columns read as seven rows out of six.
            [`${tookIssue(result.unit)} it took issue with`, passed ? '0' : String(result.recordsAffected)],
            // A figure that holds only if the question is answered one way is
            // said as that. "None calculable" beside a summary stating SAR
            // 9,641,250.00 at stake said the check had not counted what it had.
            !result.vatImpact && result.conditionalVat
              ? ['VAT at stake if confirmed', sar(result.conditionalVat)]
              : ['VAT in question', result.vatImpact ? sar(result.vatImpact) : 'none calculable'],
          ]}
          lead={passed}
        />
      )}

      {result.whatIsChecked ? <Block label="What it checks">{result.whatIsChecked}</Block> : null}

      {notRun ? (
        <div className="rounded-lg border-l-[3px] border-gold bg-gold-soft px-4 py-3">
          <p className="text-[11px] font-semibold tracking-wider text-gold-ink uppercase">
            Why it could not run
          </p>
          <p className="mt-1 text-[13px] leading-relaxed text-gold-ink">
            {result.skippedReason || 'No reason was recorded.'}
          </p>
        </div>
      ) : (
        <Block label={passed ? 'What it found' : 'What it says'}>{result.summary}</Block>
      )}

      {passed ? (
        <p className="text-xs leading-relaxed text-ink-muted">
          A pass is a statement about the {count(result.recordsEvaluated)} row(s) above and nothing
          else. Where that is fewer than the population, the rest were not tested - and a check that
          could not look has found nothing rather than found nothing wrong.
        </p>
      ) : null}

      <Caveats reasons={result.qualifiedBy} />
      <RestedOn reasons={result.restedOn} />

      {/* Keyed by the check, so moving to another one starts from its own
          lines rather than flashing the last check's. */}
      {!notRun && result.recordsAffected > 0 ? (
        <CheckLines
          key={`${result.ruleCode}-${round ?? 'latest'}`}
          caseId={caseId}
          round={round}
          ruleCode={result.ruleCode}
          total={result.recordsAffected}
          unit={result.unit}
        />
      ) : null}

      {metrics.length > 0 ? (
        <div className="overflow-hidden rounded-lg border border-sand-rule">
          <p className="border-b border-sand-rule bg-sand-paper px-3 py-1.5 text-[11px] font-medium tracking-wide text-ink-muted uppercase">
            The figures behind it
          </p>
          <dl className="divide-y divide-sand-rule/60">
            {metrics.map(([key, value]) => (
              <div key={key} className="flex items-start gap-4 px-3 py-1.5">
                <dt className="w-56 shrink-0 text-xs text-ink-muted">{figureLabel(key)}</dt>
                <dd className="min-w-0 flex-1 font-mono text-xs break-words text-ink-soft">
                  {String(value ?? '') === '' ? 'none' : groupDigits(String(value))}
                </dd>
              </div>
            ))}
          </dl>
        </div>
      ) : null}

      <CheckDecision caseId={caseId} result={result} onActed={onActed} />
    </div>
  )
}

/** How many lines a check's panel reads before it is asked for the rest. */
const FIRST_LINES = 200

/**
 * The lines one check took issue with, read when its panel opens.
 *
 * Read rather than carried on the validation view: a round of a hundred and
 * forty checks over a register of thousands of lines is a page nobody would
 * wait for, and the lines of one check are what an auditor opens one check to
 * see.
 */
/** The tile's word for what a check counted: rows, or what it counted instead. */
function tookIssue(unit: string | null | undefined): string {
  if (!unit || unit === 'row') return 'Rows'
  const plural = units(unit)
  return plural.charAt(0).toUpperCase() + plural.slice(1)
}

function CheckLines({
  caseId,
  round,
  ruleCode,
  total,
  unit,
}: {
  caseId: string
  round?: number | null
  ruleCode: string
  total: number
  /** What the check counted - a pair, a column - so the list is headed in it. */
  unit?: string
}) {
  const [rows, setRows] = useState<RuleExceptionRow[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [limit, setLimit] = useState(FIRST_LINES)
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    let cancelled = false
    investigationApi
      .ruleExceptions(caseId, ruleCode, round, limit)
      .then((found) => {
        if (cancelled) return
        setRows(found)
        setError(null)
      })
      .catch((cause: unknown) => {
        if (!cancelled) setError(cause instanceof Error ? cause.message : 'Could not read the lines.')
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [caseId, ruleCode, round, limit])

  const showAll = useCallback(() => {
    setLoading(true)
    setLimit(Math.min(total, MOST_LINES))
  }, [total])

  return (
    <AffectedLines
      rows={rows}
      total={total}
      unit={unit}
      loading={loading}
      error={error}
      onShowAll={limit < Math.min(total, MOST_LINES) ? showAll : undefined}
      // Fewer came back than were asked for, so these are all there are.
      complete={rows !== null && rows.length < limit}
    />
  )
}

/**
 * What an auditor can do about a check, which until now was nothing.
 *
 * The panel read a check out and stopped. Every figure an auditor needs to act
 * was on it - PR-DSC-001 saying the description column states nothing on all
 * twenty-two lines, carrying the whole value of the register - and the screen
 * offered no way to act, so the auditor had to leave, find the right tab and
 * re-describe what they had just read.
 *
 * Three routes. Asking lands in the same letter as every other ask on the
 * case. Confirming writes the finding from what the check already states -
 * its name, what it found, the figures it measured and the limitations that
 * qualify it - so the finding says what the check said rather than a sentence
 * composed on the way, which is the version nobody can trace back to the rows.
 *
 * The period is the one field left empty. The check does not know what period
 * a finding covers, and filling it with the audit period would be a guess this
 * screen has no basis for - so it goes to the Findings tab for the auditor,
 * along with everything else they may want to change.
 */
function CheckDecision({
  caseId,
  result,
  onActed,
}: {
  caseId: string
  result: RuleResult
  onActed: () => void
}) {
  const [busy, setBusy] = useState(false)
  const [raised, setRaised] = useState<string | null>(null)
  const [problem, setProblem] = useState<string | null>(null)
  // A check that could not look has found nothing to confirm. Confirming one
  // copied its own explanation of why it could not run into the finding, and
  // the findings letter then put that to the taxpayer as an observation about
  // them: "Requires Sales Invoice, which has not been provided." Asking for
  // what the check needs is the action that fits, and it is already here.
  const notRun = result.status === 'NOT_RUN'

  async function confirm() {
    setBusy(true)
    setProblem(null)
    try {
      await investigationApi.addFinding(caseId, {
        // Every field here is copied from the check. Nothing is composed: a
        // finding written from a check should say what the check said, and a
        // sentence invented on the way is one nobody can trace back to the
        // rows it came from.
        title: result.ruleName,
        statement: result.summary,
        status: 'CONFIRMED',
        category: result.category || null,
        rationale: result.whatIsChecked,
        amount: result.amountAffected,
        vatImpact: result.vatImpact,
        // The check does not know the finding's period. Left for the auditor
        // rather than filled with the audit period, which would be a guess
        // this screen has no basis for.
        periodFrom: null,
        periodTo: null,
        // The check is where the finding came from, not a document or a
        // transaction it is about: carried apart, so the finding names the
        // article it rests on - which the server cites from the check's
        // recorded basis - and never the platform's own code for the check.
        relatedReference: '',
        checkCode: result.ruleCode,
        relatedDocumentId: null,
        regulatoryReference: '',
        regulationVersionId: null,
        regulationArticle: '',
        // What the file's own limitations say about it, carried across. A
        // Critical qualified by an anonymised register is one fact and its
        // artefact, and the finding has to arrive carrying both.
        supportingEvidence: result.qualifiedBy,
        attachmentDocumentIds: [],
        auditorComment: '',
      })
      setRaised('Recorded as a confirmed finding. It is on the Findings tab, where it can be edited.')
      onActed()
    } catch (cause) {
      setProblem(cause instanceof Error ? cause.message : 'The finding was not recorded.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="border-t border-sand-rule pt-4">
      <p className="mb-2 text-[11px] font-semibold tracking-wider text-ink-muted uppercase">
        Your decision
      </p>
      <AskTaxpayer
        caseId={caseId}
        /* Never the code. It used to lead the fallback, so a check with no
           summary reached the taxpayer as "PR-BLK-001 - ..."; the code goes to
           the server instead, which cites the article recorded for it. */
        subject={result.summary || result.ruleName}
        checkCode={result.ruleCode}
        count={result.recordsAffected}
        /* What the rule itself says would settle it. The picker used to open
           on "Choose a document…" over a rule that had already named one. */
        settledBy={result.settledBy}
        unsettled={result.restedOn.length > 0}
        onAsked={onActed}
      />
      {notRun ? (
        <p className="mt-2 text-xs leading-relaxed text-ink-muted">
          There is nothing here to confirm as a finding. This check never examined a row, so what it
          says is about the file rather than about the taxpayer - ask for what it needs, and it will
          run on the next round.
        </p>
      ) : (
        <div className="mt-2">
          <button
            type="button"
            className="btn-secondary py-1.5 text-xs"
            disabled={busy || raised !== null}
            onClick={() => void confirm()}
          >
            {busy ? 'Recording…' : 'Confirm as a finding'}
          </button>
        </div>
      )}
      {raised ? (
        <p className="mt-2 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-800">
          {raised}
        </p>
      ) : null}
      {problem ? (
        <p className="mt-2 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800">
          {problem}
        </p>
      ) : null}
    </div>
  )
}

function Header({
  chip, chipTone, code, group, title,
}: {
  chip: string; chipTone: string; code: string; group: string; title: string
}) {
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-2.5">
        <span
          className={`rounded px-2 py-1 text-[10.5px] font-semibold tracking-wider uppercase ${chipTone}`}
        >
          {humanise(chip)}
        </span>
        <span className="font-mono text-[11.5px] text-ink-faint">{code}</span>
        <span className="text-[11.5px] text-ink-muted">{group}</span>
      </div>
      <h3 className="text-xl leading-snug font-semibold text-ink">{title}</h3>
    </div>
  )
}

function Figures({ entries, lead = false }: { entries: [string, string][]; lead?: boolean }) {
  return (
    <div className="flex overflow-hidden rounded-lg border border-sand-rule">
      {entries.map(([label, value], index) => (
        <div
          key={label}
          className={`flex-1 px-4 py-3 ${index > 0 ? 'border-l border-sand-rule' : ''}`}
        >
          <p className="text-[10.5px] tracking-wider text-ink-muted uppercase">{label}</p>
          <p
            className={`mt-0.5 font-mono text-lg font-medium tabular-nums ${
              lead && index === 0 ? 'text-teal-ink' : 'text-ink'
            }`}
          >
            {value}
          </p>
        </div>
      ))}
    </div>
  )
}

function Block({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="space-y-1.5">
      <p className="text-[10.5px] font-semibold tracking-wider text-ink-muted uppercase">{label}</p>
      <p className="text-[13.5px] leading-relaxed text-ink-soft">{children}</p>
    </div>
  )
}

/** What a limitation of the file says about this verdict, where one does. */
/**
 * What the check rested on that nobody settled, and what to do about it.
 *
 * Deliberately not `Caveats`, and the two must never be drawn alike. A caveat
 * says the finding is narrower than it looks because of a property of the file;
 * this says the finding is as wide as it looks and the basis under it is a
 * reading rather than an answer somebody gave. One is a reason to discount the
 * finding, the other is a reason to go and settle something - so this one names
 * the two ways out rather than leaving the auditor to infer them.
 */
function RestedOn({ reasons }: { reasons: string[] }) {
  if (reasons.length === 0) return null
  return (
    <div className="space-y-1.5">
      <p className="text-[10.5px] font-semibold tracking-wider text-ink-faint uppercase">
        What this rested on
      </p>
      <div className="rounded-r-lg border-l-[3px] border-sand-rule bg-sand-paper px-4 py-3">
        {reasons.map((why, index) => (
          <p key={index} className="text-[13px] leading-relaxed text-ink-soft">
            {why}
          </p>
        ))}
        <p className="mt-2 text-[12px] leading-relaxed text-ink-muted">
          The figures are the figures. What the lines were taken to mean is not settled, so this is
          one to agree on the Readings tab or to put to the taxpayer - not one to confirm yet.
        </p>
      </div>
    </div>
  )
}

function Caveats({ reasons }: { reasons: string[] }) {
  if (reasons.length === 0) return null
  return (
    <div className="space-y-1.5">
      <p className="text-[10.5px] font-semibold tracking-wider text-gold-ink uppercase">
        Read this narrower than it looks
      </p>
      {reasons.map((why, index) => (
        <div key={index} className="rounded-r-lg border-l-[3px] border-gold bg-gold-soft px-4 py-3">
          <p className="text-[13px] leading-relaxed text-gold-ink">{why}</p>
        </div>
      ))}
    </div>
  )
}

/** The full statement, in the panel the rail opens into. */
export function ObservationDetail({
  caseId, group, observation, onAsked,
}: {
  caseId: string
  group: string
  observation: DocumentObservation
  onAsked?: () => void
}) {
  return (
    <div className="space-y-3">
      <p className="text-[11px] font-semibold tracking-wider text-ink-faint uppercase">{group}</p>
      <ObservationRow observation={observation} />
      {/* Said once here rather than on every row of the rail: this is a
          property of the file, and a file cannot be non-compliant. */}
      <p className="text-xs leading-relaxed text-ink-muted">
        This is a fact about the document, established before any check judged its contents.
        It is not a finding against the taxpayer and nothing here is assessed.
      </p>
      {/* There is nothing to decide here and there is something to ask. A
          register whose identifiers were replaced before it was sent is the
          one thing on this screen the taxpayer can straightforwardly fix, and
          the checks it withholds stay withheld until they do. */}
      <div className="border-t border-sand-rule pt-4">
        <AskTaxpayer caseId={caseId} subject={observation.statement} onAsked={onAsked} />
      </div>
    </div>
  )
}
