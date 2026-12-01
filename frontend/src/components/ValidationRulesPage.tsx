import { useCallback, useEffect, useState } from 'react'
import { api, type PublishedRule, readPublishedRules } from '../lib/api'
import { investigationApi } from '../investigation/api'
import type { CheckBasis } from '../investigation/types'
import { RegulatoryBasis } from './investigation/RegulatoryBasis'
import type {
  CheckFamily,
  Execution,
  RuleFamily,
  ValidationRule,
  ValidationRuleGroup,
} from '../types'
import { ChevronIcon } from './Icons'
import { NewRuleModal } from './NewRuleModal'
import { HIDDEN_ON_RULES } from './investigation/hidden'
import { EMPTY_DRAFT, type RuleDraft } from './newRuleDraft'
import { StateNotice } from './StateNotice'

/**
 * What the platform checks, before any case is open.
 *
 * A reference page, not a workflow. It answers one question - "what does this
 * thing actually examine on a purchase register" - and it answers it from the
 * registries the engine runs from, so it cannot drift into describing a check
 * that was removed or missing one that was added.
 *
 * Four tabs, because there are four kinds of question and an auditor reads the
 * answers differently: is this row right in itself, is anything missing, do two
 * sources agree, and what is being asked that nobody wrote down in advance. The
 * comparisons used to sit on the validation list, where a difference read as a
 * failure with nothing beside it to say what ordinarily explains one.
 *
 * Documents with no check are listed and marked. That is the whole point of a
 * transparency page: a reader can only calibrate what a green screen means if
 * they can see where nothing is looking.
 */
interface ValidationRulesPageProps {
  /**
   * Whose caseload a trial may be run against. The page itself is global -
   * this is a sibling of the case workspace, not a tab in it - so nothing
   * here depends on a case being open; a check is read whether one is or not,
   * and the officer only narrows which files it can be *tried* on.
   */
  officer?: string
}

export function ValidationRulesPage({ officer }: ValidationRulesPageProps) {
  const [families, setFamilies] = useState<RuleFamily[] | null>(null)
  const [active, setActive] = useState<CheckFamily>('VALIDATION')
  const [error, setError] = useState<string | null>(null)
  const [writing, setWriting] = useState(false)
  // Held at the page rather than in the dialog, so closing it to go and look at
  // an existing check does not throw away what the auditor had written.
  const [draft, setDraft] = useState<RuleDraft>(EMPTY_DRAFT)
  // Which sections the reader has opened or closed. An override map rather
  // than the open set itself, so the sensible default - the first group with
  // checks in it, per tab - is derived while rendering instead of written back
  // into state by an effect that would render twice to say the same thing.
  const [open, setOpen] = useState<Map<string, boolean>>(new Map())
  /* Which provision founds each check, by code. Read-only and free: the route
     establishes nothing, so opening this page is not two hundred and fifty
     model calls charged to whoever looked first. What is not established reads
     as not established, which is true. */
  const [bases, setBases] = useState<Map<string, CheckBasis>>(new Map())
  const [establishing, setEstablishing] = useState(false)
  const established = [...bases.values()].filter((basis) => basis.established).length
  /* The rules authored here, so approving one has a visible consequence. A
     plain read of the store - no model, no case - which is why it may run on
     page load where establishing a basis may not. */
  const [authored, setAuthored] = useState<PublishedRule[]>([])

  const loadAuthored = useCallback(
    () =>
      readPublishedRules()
        .then(setAuthored)
        .catch(() => {
          /* The catalogue above is the page. A store that could not be read
             shows no authored rules, which is what none looks like - and is
             wrong in the safe direction: it understates what the platform
             holds rather than claiming a rule that is not there. */
        }),
    [],
  )

  useEffect(() => { void loadAuthored() }, [loadAuthored])

  const loadBases = useCallback(
    () =>
      investigationApi.checks()
        .then((got) => setBases(new Map(got.checks.map((row) => [row.code, row.basis]))))
        .catch(() => {
          /* A basis that cannot be read is not a reason to hide the rules. The
             rows draw without it and say nothing about an article, which is
             what an unestablished basis looks like anyway. */
        }),
    [],
  )

  useEffect(() => { void loadBases() }, [loadBases])

  useEffect(() => {
    let cancelled = false
    api.getRuleCatalogue()
      .then((value) => {
        if (cancelled) return
        setFamilies(value)
      })
      .catch((cause: unknown) => {
        if (!cancelled) {
          setError(cause instanceof Error ? cause.message : 'Could not load the rule catalogue.')
        }
      })
    return () => { cancelled = true }
  }, [])

  function toggle(key: string, wasOpen: boolean) {
    setOpen((current) => new Map(current).set(key, !wasOpen))
  }

  const shown = families?.find((family) => family.family === active) ?? null
  const total = families?.reduce((sum, family) => sum + family.total, 0) ?? 0

  // Opened by default, so a tab shows a table rather than a row of closed
  // headings. Keyed by family so switching tabs does not carry one tab's open
  // sections onto another's.
  // Every document any family groups by, named once. The empty group - the one
  // for checks that read no single document - is not a document and is left out.
  const documentChoices = (families?.[0]?.groups ?? [])
    .filter((group) => group.documentKind)
    .map((group) => ({ value: group.documentKind, label: group.label }))

  const labelOfDocument = (value: string) =>
    documentChoices.find((choice) => choice.value === value)?.label ?? value

  const firstWithChecks = shown?.groups.find((group) => group.rules.length > 0)?.documentKind
  const isOpen = (group: ValidationRuleGroup) =>
    open.get(`${active}:${group.documentKind}`) ?? group.documentKind === firstWithChecks

  return (
    <div className="mx-auto w-full max-w-[1200px] px-6 py-8 lg:px-8">
      <header className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight text-slate-900">All rules</h1>
          <p className="mt-1 text-sm text-slate-500">
            Every check the platform can run, by the kind of question it asks and then by the
            document it reads.
          </p>
        </div>
        {!HIDDEN_ON_RULES.createRule ? (
          <button type="button" onClick={() => setWriting(true)} className="btn-primary shrink-0">
            Create a new rule
          </button>
        ) : null}
      </header>

      <p className="mt-5 rounded-xl border border-slate-200 bg-white px-5 py-4 text-sm leading-relaxed text-slate-700">
        None of these are audit findings. They identify data, calculation, completeness and
        consistency problems, and the AI Investigation uses their results together with the
        available evidence and the applicable regulations to investigate potential issues and
        support the auditor.
      </p>

      {error ? (
        <div className="mt-5">
          <StateNotice tone="error" title="Could not load the rules" message={error} />
        </div>
      ) : null}

      {!families && !error ? (
        <div className="mt-5">
          <StateNotice tone="loading" title="Loading" message="Fetching the rule catalogue." />
        </div>
      ) : null}

      {families && shown ? (
        <>
          <div
            role="tablist"
            aria-label="Kinds of check"
            className="mt-6 flex flex-wrap gap-1 border-b border-slate-200"
          >
            {families.map((family) => (
              <button
                key={family.family}
                id={`tab-${family.family}`}
                type="button"
                role="tab"
                aria-selected={family.family === active}
                aria-controls={`panel-${family.family}`}
                onClick={() => setActive(family.family)}
                className={`-mb-px border-b-2 px-4 py-2 text-sm font-medium transition ${
                  family.family === active
                    ? 'border-coral-deep font-semibold text-coral-ink'
                    : 'border-transparent text-slate-500 hover:text-slate-700'
                }`}
              >
                {family.label}
                <span className="ml-1.5 text-xs font-normal text-slate-400">{family.total}</span>
              </button>
            ))}
          </div>

          <div id={`panel-${active}`} role="tabpanel" aria-labelledby={`tab-${active}`}>
            <p className="mt-4 text-xs leading-relaxed text-slate-500">{shown.note}</p>

            <p className="mt-2 mb-3 text-xs leading-relaxed text-slate-400">
              {shown.total} listing(s) here, of {total} across the four tabs. A check reading two
              documents is listed under both and names the other, so neither listing implies it
              runs alone.
            </p>

            <BadgeLegend />

            {/* The model call, behind something somebody presses. Establishing
                a basis searches the regulations once per check and keeps the
                answer against the corpus version, so this is expensive once and
                free afterwards - and it must never be what a page load does. */}
            <div className="mt-3 flex flex-wrap items-center gap-2">
              <button
                type="button"
                disabled={establishing}
                onClick={() => {
                  setEstablishing(true)
                  void investigationApi.establishBases()
                    .then((got) => setBases(new Map(got.checks.map((r) => [r.code, r.basis]))))
                    .catch(() => { /* the rows keep whatever they had */ })
                    .finally(() => setEstablishing(false))
                }}
                className="rounded-md bg-slate-900 px-3 py-1.5 text-xs font-medium text-white transition hover:bg-slate-700 disabled:opacity-40"
              >
                {establishing ? 'Searching the regulations\u2026' : 'Establish the regulatory basis'}
              </button>
              <span className="text-[11px] text-slate-500">
                {established} of {bases.size} check(s) rest on a provision. Searching asks the
                loaded regulations about the rest and reads what comes back against each check;
                the answer is kept, so this costs nothing the second time.
              </span>
            </div>

            <div className="mt-3 space-y-3">
              {shown.groups.map((group) => (
                <DocumentGroup
                  key={group.documentKind}
                  group={group}
                  bases={bases}
                  isOpen={isOpen(group)}
                  onToggle={() => toggle(`${active}:${group.documentKind}`, isOpen(group))}
                />
              ))}
            </div>
          </div>

          {authored.length ? (
            <RulesWrittenHere rules={authored} labelOf={labelOfDocument} />
          ) : null}

          <p className="mt-5 text-xs leading-relaxed text-slate-500">
            Anything else an auditor attaches - contracts, export documentation, payment evidence
            and the rest - is held against the case and read by a person. No deterministic check
            examines it, which is not the same as it having passed one.
          </p>
        </>
      ) : null}

      {writing ? (
        <NewRuleModal
          /* The documents on offer come from the catalogue this page already
             rendered, so the form cannot offer one the platform does not read. */
          documents={documentChoices}
          officer={officer}
          draft={draft}
          onChange={setDraft}
          onClose={() => {
            setWriting(false)
            // An approval inside the dialog is a row in the store, and the
            // list below has to show it without a reload of the page.
            void loadAuthored()
          }}
        />
      ) : null}
    </div>
  )
}

/**
 * The rules this office wrote, and what each of them runs.
 *
 * Listed apart from the catalogue above rather than mixed into it, because
 * they are a different kind of thing and the difference matters to whoever is
 * reading. The twenty-seven above come from the schedule and are the same on
 * every installation; these were authored here, carry a version, and run only
 * where a case holds what they read. Folding them into the tabs would make an
 * authored check indistinguishable from one the schedule states.
 *
 * It exists so that approving a rule has a visible consequence. Without it an
 * auditor approves a workflow, the dialog closes, and the only evidence it
 * took is the next round on some other case.
 */
function RulesWrittenHere({
  rules, labelOf,
}: { rules: PublishedRule[]; labelOf: (value: string) => string }) {
  return (
    <section className="mt-6">
      <h2 className="text-sm font-semibold text-slate-900">Rules written here</h2>
      <p className="mt-1 text-xs leading-relaxed text-slate-500">
        Authored on this installation rather than taken from the schedule, so each carries a
        version and the trial that justified it. Revising one writes the next version beside it:
        a case that already ran v1 goes on asking v1&rsquo;s question, which is what stops an edit
        moving a figure somebody signed off.
      </p>

      <div className="mt-3 space-y-2">
        {rules.map((rule) => (
          <article
            key={`${rule.code}-v${rule.version}`}
            className="rounded-xl border border-slate-200 bg-white px-4 py-3"
          >
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <h3 className="text-sm font-medium text-slate-800">{rule.title}</h3>
              <span className="text-[10px] tracking-wide text-slate-400 uppercase tabular-nums">
                {rule.code} · v{rule.version}
                {rule.documents.length ? ` · ${rule.documents.map(labelOf).join(' and ')}` : ''}
              </span>
            </div>
            <p className="mt-1 text-xs leading-relaxed text-slate-600">{rule.question}</p>

            <ol className="mt-2 space-y-1">
              {rule.steps.map((step, index) => (
                <li key={step.id} className="text-[11px] leading-relaxed text-slate-500">
                  <span className="font-medium text-slate-600">{index + 1}.</span> {step.says}
                  {step.gate ? (
                    <span className="text-amber-800">
                      {' '}
                      Waits for a reading{step.gateAsks ? `: ${step.gateAsks}` : ''}.
                    </span>
                  ) : null}
                </li>
              ))}
            </ol>

            <p className="mt-1.5 text-[11px] text-slate-400">
              {rule.triedOn
                ? `Tried on ${rule.triedOn} - ${rule.rowsMatched.toLocaleString()} of ${
                    rule.rowsEvaluated.toLocaleString()
                  } rows matched.`
                : 'No trial recorded against this version.'}
              {rule.publishedBy ? ` Approved by ${rule.publishedBy}.` : ''}
            </p>
          </article>
        ))}
      </div>
    </section>
  )
}

/**
 * What the two badges on every row mean.
 *
 * Without it the badges are decoration. The distinction between a figure that
 * was computed and a judgement that was made is the first thing an auditor
 * defending a finding needs, and it should not have to be inferred from a
 * colour.
 */
function BadgeLegend() {
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5 rounded-lg border border-slate-200 bg-slate-50 px-4 py-2.5 text-[11px] text-slate-500">
      <span className="font-medium text-slate-600">How it runs:</span>
      {(['ARITHMETIC', 'MATCHING', 'REASONING'] as Execution[]).map((execution) => (
        <span key={execution} className="inline-flex items-center gap-1.5">
          <ExecutionChip execution={execution} />
          {EXECUTION_MEANS[execution]}
        </span>
      ))}
    </div>
  )
}

function DocumentGroup({
  group, bases, isOpen, onToggle,
}: {
  group: ValidationRuleGroup
  bases: Map<string, CheckBasis>
  isOpen: boolean
  onToggle: () => void
}) {
  const empty = group.rules.length === 0

  // A group with nothing to open is not a control. Rendering it as a disabled
  // button put the one sentence that matters - that nothing checks this
  // document - inside something a keyboard user tabs straight past, and claimed
  // through aria-expanded that it expands.
  if (empty) {
    return (
      <section className="rounded-xl border border-slate-200 bg-white px-5 py-3.5 pl-12">
        <h2 className="text-sm font-semibold text-slate-900">{group.label}</h2>
        <p className="text-xs text-slate-500">
          The platform reads this document, and nothing in this family examines it.
        </p>
      </section>
    )
  }

  const waiting = group.rules.filter((rule) => rule.availability && rule.availability !== 'Runs today')
  const off = group.rules.filter((rule) => !rule.active)

  return (
    <section className="overflow-hidden rounded-xl border border-slate-200 bg-white">
      <button
        type="button"
        onClick={onToggle}
        aria-expanded={isOpen}
        className="flex w-full items-center gap-3 px-5 py-3.5 text-left transition hover:bg-slate-50"
      >
        <ChevronIcon
          className={`h-4 w-4 shrink-0 text-slate-400 transition ${isOpen ? '' : '-rotate-90'}`}
        />
        <span className="min-w-0 flex-1">
          <span className="block text-sm font-semibold text-slate-900">{group.label}</span>
          <span className="block text-xs text-slate-500">
            {group.rules.length} check(s)
            {waiting.length > 0 ? ` · ${waiting.length} waiting on evidence or a decision` : ''}
            {off.length > 0 ? ` · ${off.length} switched off` : ''}
          </span>
        </span>
      </button>

      {isOpen ? <RuleTable rules={group.rules} bases={bases} /> : null}
    </section>
  )
}

function RuleTable({
  rules,
  bases,
}: {
  rules: ValidationRule[]
  bases: Map<string, CheckBasis>
}) {
  return (
    <div className="overflow-x-auto border-t border-slate-200">
      <table className="w-full min-w-[980px] text-left text-xs">
        <thead className="bg-slate-50 text-[10px] tracking-wide text-slate-500 uppercase">
          <tr>
            <th className="px-5 py-2 font-medium">Check</th>
            <th className="px-3 py-2 font-medium">What is checked</th>
            <th className="px-3 py-2 font-medium">Expected condition</th>
            <th className="px-3 py-2 font-medium">Evidence that settles it</th>
            <th className="px-3 py-2 font-medium">Severity / type</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-100">
          {rules.map((rule) => (
            <RuleRow key={rule.code} rule={rule} basis={bases.get(rule.code)} />
          ))}
        </tbody>
      </table>
    </div>
  )
}

function RuleRow({ rule, basis }: { rule: ValidationRule; basis?: CheckBasis }) {
  return (
    <tr className={`align-top ${rule.active ? '' : 'bg-amber-50/40'}`}>
      <td className="px-5 py-2.5">
        <span className="block font-mono text-[11px] font-semibold text-slate-700">
          {rule.code}
        </span>
        {rule.name ? <span className="mt-0.5 block text-slate-700">{rule.name}</span> : null}
        <span className="mt-1 flex flex-wrap items-center gap-1">
          <ExecutionChip execution={rule.execution} />
          <SourceChip source={rule.source} />
        </span>
        {/* Which provision founds it, or that none is established. Never
            blank: a rule card showing no article said nothing about whether it
            had one, and an auditor reading it could not tell an unfounded check
            from one nobody had asked about. */}
        <span className="mt-1.5 block">
          {basis ? (
            <RegulatoryBasis basis={basis} compact />
          ) : (
            <span className="text-xs text-slate-400 italic">Regulatory basis not loaded</span>
          )}
        </span>
        {rule.alsoRequires.length > 0 ? (
          /* "Needs" and "applies to" are different claims. A reconciliation
             waits for both sides; a check that merely covers several documents
             runs over whichever are there, and calling the others required
             would describe a check that is running as one that is blocked. */
          <span className="mt-1 block text-[11px] text-slate-400">
            {rule.requiresAll ? 'also needs ' : 'also applies to '}
            {rule.alsoRequires.join(', ')}
          </span>
        ) : null}
      </td>

      <td className="px-3 py-2.5 text-slate-600">
        {rule.whatIsChecked}
        {rule.detail.length > 0 ? (
          <dl className="mt-1.5 space-y-1">
            {rule.detail.map(([label, text]) => (
              <div key={label}>
                <dt className="text-[10px] tracking-wide text-slate-400 uppercase">{label}</dt>
                <dd className="text-[11px] leading-relaxed text-slate-500">{text}</dd>
              </div>
            ))}
          </dl>
        ) : null}
        {rule.switchedOff ? (
          <span className="mt-1.5 block rounded border border-amber-200 bg-amber-50 px-2 py-1 text-[11px] text-amber-800">
            {rule.switchedOff.says}
          </span>
        ) : null}
      </td>

      <td className="px-3 py-2.5">
        {rule.expectedCondition ? (
          <>
            <span className="font-mono text-[11px] break-words text-slate-700">
              {rule.expectedCondition}
            </span>
            {rule.tolerance ? (
              <span className="mt-0.5 block text-[11px] text-slate-500">
                tolerance {rule.tolerance}
              </span>
            ) : null}
          </>
        ) : (
          /* Not every check reduces to a threshold. A share of zero-VAT sales
             worth a question has none, and writing one in to fill the column
             would state a rule nobody wrote. */
          <span className="text-slate-400">
            No single threshold - the check reports what it measured
          </span>
        )}
      </td>

      <td className="px-3 py-2.5">
        {rule.settledBy.length > 0 ? (
          <span className="text-[11px] text-slate-600">{rule.settledBy.join(', ')}</span>
        ) : (
          /* Taken from what the check declares, never guessed from the subject
             matter. A document named here because it sounded relevant is a
             request the taxpayer is asked for on our authority, not theirs. */
          <span className="text-slate-400">Not stated</span>
        )}
        {rule.regulatoryTags.length > 0 ? (
          <span className="mt-1 block text-[10px] text-slate-400">
            retrieves on {rule.regulatoryTags.join(', ')}
          </span>
        ) : null}
      </td>

      <td className="px-3 py-2.5">
        {rule.severity ? (
          <SeverityChip severity={rule.severity} />
        ) : (
          /* A bridge and a probe both decline to grade their own result. What a
             residual means is decided when there is one, against what explains
             it - and a severity printed here would decide it in advance. */
          <span className="text-[11px] text-slate-400">Judged on the result</span>
        )}
        {/* The rulebook's rules are categorised by the same word that describes
            what they check, and printing it in both columns made every
            reconciliation row say "Reconciliation" twice. */}
        {rule.category === rule.whatIsChecked ? null : (
          <span className="mt-0.5 block text-[11px] text-slate-500">{rule.category}</span>
        )}
        {rule.availability ? (
          <span className="mt-0.5 block text-[11px] text-slate-500">{rule.availability}</span>
        ) : null}
      </td>
    </tr>
  )
}

const EXECUTION_LABELS: Record<Execution, string> = {
  ARITHMETIC: 'Computed',
  MATCHING: 'Matched',
  REASONING: 'Reasoned',
}

const EXECUTION_MEANS: Record<Execution, string> = {
  ARITHMETIC: 'Python, over parsed rows',
  MATCHING: 'two populations put against each other',
  REASONING: 'a judgement; the figures under it are still Python’s',
}

const EXECUTION_TONES: Record<Execution, string> = {
  ARITHMETIC: 'bg-slate-100 text-slate-600 ring-slate-200',
  MATCHING: 'bg-sky-50 text-sky-700 ring-sky-200',
  REASONING: 'bg-violet-50 text-violet-700 ring-violet-200',
}

function ExecutionChip({ execution }: { execution: Execution }) {
  return (
    <span
      className={`inline-flex rounded px-1.5 py-0.5 text-[10px] font-medium ring-1 ${EXECUTION_TONES[execution]}`}
    >
      {EXECUTION_LABELS[execution]}
    </span>
  )
}

const SOURCE_LABELS: Record<ValidationRule['source'], string> = {
  rulebook: 'Rulebook',
  platform: 'Platform',
  reconciliation: 'Bridge',
  investigation: 'Investigation',
  module: 'File check',
}

function SourceChip({ source }: { source: ValidationRule['source'] }) {
  return (
    <span className="inline-flex rounded px-1.5 py-0.5 text-[10px] font-medium text-slate-500 ring-1 ring-slate-200">
      {SOURCE_LABELS[source]}
    </span>
  )
}

const SEVERITY_TONES: Record<string, string> = {
  Critical: 'bg-rose-50 text-rose-700 ring-rose-200',
  High: 'bg-amber-50 text-amber-800 ring-amber-200',
  Medium: 'bg-sky-50 text-sky-700 ring-sky-200',
  Low: 'bg-slate-100 text-slate-600 ring-slate-200',
  Informational: 'bg-slate-100 text-slate-500 ring-slate-200',
}

function SeverityChip({ severity }: { severity: string }) {
  const tone = SEVERITY_TONES[severity] ?? SEVERITY_TONES.Low
  return (
    <span className={`inline-flex rounded px-1.5 py-0.5 text-[10px] font-medium ring-1 ${tone}`}>
      {severity}
    </span>
  )
}
