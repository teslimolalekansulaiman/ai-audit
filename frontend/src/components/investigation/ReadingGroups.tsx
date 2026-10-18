/**
 * The piles a question's readings make, and the auditor's answer to each.
 *
 * The screen under this one settles what a description means, one wording at a
 * time. That is the right unit for a reading - two identical descriptions must
 * not get two answers - and the wrong unit for everything that follows. An
 * auditor's question is not "what does line forty say" but "how much of this
 * register is hospitality, and what would take it back out", and a taxpayer is
 * written to about a population rather than about a wording.
 *
 * So each population is drawn as a pile: what the reader proposed for it, the
 * words that put the lines there, and the answers an auditor can give - each
 * one saying what it does. Agreeing a pile is one press and agrees every
 * reading in it as it stands; any other answer is the auditor's own, recorded
 * on each description the reader put another way. A settled pile folds away to
 * one line and can be reopened and answered differently at any time.
 *
 * Four things this has to get right, and each of them is a way for a screen to
 * claim more than the evidence supports:
 *
 * **A classification is not a finding.** "Likely hospitality expenditure" is
 * what the reading says; "input tax not deductible" is what an auditor decides
 * after the taxpayer has answered. The pile is the first, the decision is the
 * second, and the exception the provision states sits between them.
 *
 * **Group approval must not cost transaction-level control.** Eighteen
 * catering lines sharing a description are one reading and eighteen
 * transactions, and the seventeenth is the one with a contract behind it. Every
 * row can be taken out with a reason, the figures follow the selection, and an
 * answer over the pile covers only the rows still in it.
 *
 * **What the rule permits comes from the rule.** The answers and the decisions
 * are drawn from what the API says this question offers. Article 49 raises an
 * observation and never disallows, so rule 16 has no "confirm finding" - and
 * the route refuses one regardless of what a screen draws.
 *
 * **What was not read is a population too.** Rows nobody classified and rows
 * nobody could classify are piles with counts, not an omission. A page showing
 * only what it understood reports a clean register over the half it never
 * opened.
 */

import { useCallback, useEffect, useMemo, useState } from 'react'
import { ApiError } from '../../lib/api'
import { investigationApi } from '../../investigation/api'
import { count, direction, sar } from '../../investigation/display'
import type {
  DocumentKindOption,
  GroupMember,
  ReadingAnswer,
  ReadingGroup,
  ReadingGroups as GroupsView,
  RoleChoice,
} from '../../investigation/types'
import { formatDay } from '../../lib/format'
import { AskTaxpayer } from './AskTaxpayer'
import { Chip, Notice } from './primitives'

/** What each decision is called, and what pressing it does. */
const DECISIONS: Record<string, { label: string; effect: string }> = {
  CONFIRM_FINDING: {
    label: 'Confirm finding',
    effect: 'Records the population as a finding over the transactions still selected.',
  },
  REQUEST_INFORMATION: {
    label: 'Request information',
    effect: 'Raises one request in the evidence plan, naming the transactions still selected.',
  },
  DISREGARD: {
    label: 'Disregard',
    effect: 'Records that this population needs nothing further, with your reason.',
  },
}

/**
 * The auditor's four answers about one transaction, and what each means.
 *
 * Only the first keeps the row in the finding the group would raise. The other
 * three are all "not a finding yet" for three different reasons, and the
 * difference matters at sign-off: cleared is finished, asked is waiting on the
 * taxpayer, and undetermined is an auditor who looked and still cannot settle
 * it. A screen that merged them would report a case as further along than it is.
 */
const VERDICTS: { key: string; label: string; help: string; tone: string }[] = [
  {
    key: 'CONFIRMED',
    label: 'Confirm',
    help: 'A finding, on this transaction. It stays in the population the finding is about.',
    tone: 'bg-slate-900 text-white hover:bg-slate-700',
  },
  {
    key: 'NOT_A_FINDING',
    label: 'Not a finding',
    help: 'Looked at and cleared. Out of the finding, and out of the figure beside the heading.',
    tone: 'border border-slate-300 bg-white text-slate-700 hover:bg-slate-50',
  },
  {
    key: 'ASK_TAXPAYER',
    label: 'Ask the taxpayer',
    help: 'Parked until they answer. Named in the request this group raises.',
    tone: 'border border-slate-300 bg-white text-slate-700 hover:bg-slate-50',
  },
  {
    key: 'UNDETERMINED',
    label: 'Could not determine',
    help: 'You looked and it is still not settled from what is in the file. Not the same as the '
      + 'reading not being able to tell, and counted apart from it.',
    tone: 'border border-slate-300 bg-white text-slate-700 hover:bg-slate-50',
  },
]

const VERDICT_LABELS: Record<string, string> = Object.fromEntries(
  VERDICTS.map((verdict) => [verdict.key, verdict.label]),
)

/** Whether a wording is written right to left. Read off the text itself. */

/** How many rows to draw before the rest go behind a count. */
const SHOWN = 12

/** How many of a pile's descriptions are quoted on its face. */
const QUOTED = 4

/**
 * The default for a question whose check declares no document.
 *
 * Module-level for the reason `NONE` is in `AskTaxpayer`: the draft effect
 * depends on it, and a fresh array on every render would redraft the request
 * on every keystroke anywhere on the page.
 */
const NOTHING_DECLARED: DocumentKindOption[] = []

/** For every question but the chart of accounts, whose rows have no role. */
const NO_ROLES: RoleChoice[] = []

/** For a question whose answers are its own service's, not the generic three. */
const NO_ANSWERS: ReadingAnswer[] = []

/**
 * The reading every row of a rescued pile carries. Not one of the three answers
 * an auditor gives - an exception is something the reading identifies and the
 * auditor agrees with - so agreeing it is its own button.
 */
const EXCEPTION_APPLIES: ReadingAnswer = {
  value: 'EXCLUDED',
  label: 'An exception applies',
  effect: 'Counted as examined and out of the finding, under the exception the reading names.',
}

/** How many piles a question holds, and how many need nothing more. */
export interface PileCounts {
  open: number
  settled: number
}

/**
 * How a pile is worked, which is decided by the question rather than the pile.
 *
 *   answer    the generic three: the reading is agreed, or answered otherwise
 *   classify  the chart of accounts: confirmed at each account's own role
 *   service   rule 22's: read and agreed by a panel of its own, so the pile
 *             carries the decision and the readings are agreed underneath
 */
type Mode = 'answer' | 'classify' | 'service'

/**
 * Whether a pile needs nothing more: every reading still in it agreed.
 *
 * Read off the rows rather than the group's own count, because that count
 * includes a row the auditor took out - and an answer over the pile covers
 * only the rows left in it, so the pile would otherwise never settle.
 */
function isSettled(group: ReadingGroup): boolean {
  const live = group.members.filter((member) => !member.excludedByAuditor)
  return live.length === 0 || live.every((member) => member.settled)
}

export function ReadingGroups({
  caseId, number, question, ruleLabel = '', ruleArticle = '', settledBy = NOTHING_DECLARED,
  readElsewhere = false, reload = 0, onSettled, answers = NO_ANSWERS, onCounts,
}: {
  caseId: string
  /** What the rule is about. Carried so an ask raised over one of these
   *  populations names what it is about rather than a group key - and never
   *  the rule's number, which is the audit's own numbering. */
  ruleLabel?: string
  /** The article the schedule records against the rule. */
  ruleArticle?: string
  /** What this question declares would answer it, carried to the ask control
   *  so a request for evidence names the document the check named rather than
   *  opening a list of every kind the platform knows. */
  settledBy?: DocumentKindOption[]
  /** The rule asking. The same question is put to three populations, so the
   *  rows cannot be found from the question key alone. */
  number: string
  question: string
  /**
   * Whether this question's reading is run by a service of its own.
   *
   * True for rule 22's deposits. The populations below are still this
   * component's to draw - a group is a group whichever service produced it -
   * but the reading is not this component's to start, and asking anyway is what
   * put "Rule 22 asks no question under 'RULE-22'" on the card directly under
   * the card that had just stated the question.
   */
  readElsewhere?: boolean
  /**
   * Bumped by the tab whenever anything settles, so the populations follow the
   * readings.
   *
   * Needed because the panel that reads rule 22's deposits is a sibling of this
   * one, not a child: five wordings could be read and agreed in it while these
   * groups went on showing the snapshot taken before any of it happened.
   */
  reload?: number
  onSettled?: () => void
  /** What an auditor can say about one of this question's descriptions, and
   *  what each answer does. A pile offers the same answers, for all of it. */
  answers?: ReadingAnswer[]
  /** Told how many piles are open and settled whenever the piles change, so the
   *  desk can say how much is left without drawing them itself. */
  onCounts?: (counts: PileCounts) => void
}) {
  const [view, setView] = useState<GroupsView | null>(null)
  const [error, setError] = useState<string | null>(null)
  /** What the last attempt to read this population came to, if one was made.
   *  Its own state because "nobody has asked yet", "asking now" and "asked and
   *  no model answered" are three different sentences, and the screen used to
   *  have one for all three: "Not yet read". */
  const [run, setRun] = useState<{ busy: boolean; reason: string; outcome?: string } | null>(null)
  /** The second pass, which subdivides limb (g) and nothing else.
   *
   *  Its own state because it is not the reading. The seven limb groups are
   *  finished when `run` finishes and are what an auditor is waiting for; this
   *  refines one of them afterwards. Sharing one flag is what made the whole
   *  screen wait on a question about gifts. */
  const [kinds, setKinds] = useState<{ busy: boolean; reason: string } | null>(null)
  /** Settled piles the auditor has opened again to change their answer. */
  const [reopened, setReopened] = useState<Set<string>>(() => new Set())

  const load = useCallback(
    () =>
      investigationApi.readingGroups(caseId, number, question)
        .then((got) => { setView(got); setError(null); return got })
        .catch((cause: unknown) => {
          setError(cause instanceof Error ? cause.message : 'Could not load the groups.')
          return null
        }),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [caseId, number, question, reload],
  )

  useEffect(() => { void load() }, [load])

  /* Ask for the reading from here, where its result is shown.
   *
   * It used to fire from the wordings panel, which sits collapsed underneath
   * these groups - so the analysis was started by a component nobody had
   * opened, and when it failed the failure was caught and dropped. A register
   * of 78 transactions and 67 descriptions then drew exactly one group, "Not
   * yet read", with nothing on the screen to say whether a model had answered
   * badly, answered not at all, or never been called.
   *
   * Keyed on the case and the question rather than on the view: a reading that
   * answered nothing must not trigger a second one on the view it just
   * returned. */
  useEffect(() => {
    if (view === null || run !== null || readElsewhere) return
    const unread = view.groups.find((group) => group.key === 'UNREAD')
    if (!unread || unread.total === 0) return
    setRun({ busy: true, reason: '' })
    investigationApi.askForReading(caseId, number, question)
      .then(async (got) => {
        setRun({
          busy: false,
          reason: got.reading?.read ? '' : (got.reading?.reason ?? ''),
          outcome: got.reading?.outcome,
        })
        // The limbs, on the screen, now. Everything below this line refines
        // one of them and must not hold the rest of them back.
        await load()
        if (!got.refines) return
        setKinds({ busy: true, reason: '' })
        try {
          const split = await investigationApi.askForKinds(caseId, number, question)
          // Said only where something went wrong. "There was nothing of that
          // kind to divide" is the ordinary answer on most registers, and a
          // note saying so in the provision's numbering is noise on every one.
          const quiet = split.read > 0
            || split.outcome === 'NOTHING_TO_READ' || split.outcome === 'NOTHING_OUTSTANDING'
          setKinds({ busy: false, reason: quiet ? '' : (split.reason ?? '') })
          await load()
        } catch (cause: unknown) {
          // Never fatal. Limb (g) undivided is the answer this screen gave
          // before the kinds existed, and it is a coherent one.
          setKinds({
            busy: false,
            reason:
              cause instanceof Error
                ? `The non-business lines could not be divided into kinds. ${cause.message}`
                : 'The non-business lines could not be divided into kinds.',
          })
        }
      })
      .catch((cause: unknown) => {
        setRun({
          busy: false,
          reason:
            cause instanceof Error
              ? cause.message
              : 'The reading could not be started, and nothing said why.',
        })
        // Reload anyway. The populations on screen have to be the current ones
        // whatever happened to the reading: stopping on the error is what left
        // a card reading "Not yet read, 78 transactions" for the rest of a
        // session in which every wording had in fact been read.
        void load()
      })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [caseId, number, question, readElsewhere, view !== null])

  const changed = useCallback(() => {
    void load()
    onSettled?.()
  }, [load, onSettled])

  const piles = useMemo(
    () => (view && view.available ? view.groups.filter((group) => group.total > 0) : []),
    [view],
  )

  /* Told upward on every change, so the count beside the topic and the one at
     the top of the desk move as the piles do - from the same piles, never from
     a tally of their own. */
  useEffect(() => {
    if (view === null) return
    const open = piles.filter((group) => !isSettled(group)).length
    onCounts?.({ open, settled: piles.length - open })
  }, [view, piles, onCounts])

  if (error) return <p className="text-xs text-rose-700">{error}</p>
  if (!view) return <p className="text-xs text-slate-500">Loading the piles…</p>
  if (!view.available) {
    /* Why there is nothing, rather than an empty page. A case with no bank
       statement and a case whose every credit was explained look identical
       otherwise, and only one of them is work finished. */
    return <p className="text-xs text-slate-500">{view.reason}</p>
  }

  const mode: Mode = readElsewhere ? 'service' : view.decisions.length === 0 ? 'classify' : 'answer'
  const open = piles.filter((group) => !isSettled(group))
  const settled = piles.filter(isSettled)
  const reopen = (key: string, again: boolean) =>
    setReopened((was) => {
      const next = new Set(was)
      if (again) next.add(key)
      else next.delete(key)
      return next
    })

  const card = (group: ReadingGroup, onCollapse?: () => void) => (
    <PileCard
      key={group.key}
      group={group}
      mode={mode}
      answers={answers}
      child={group.parent !== ''}
      decisions={view.decisions}
      caseId={caseId}
      number={number}
      question={question}
      ruleLabel={ruleLabel}
      ruleArticle={ruleArticle}
      settledBy={settledBy}
      roles={view.roles ?? NO_ROLES}
      onChanged={changed}
      onCollapse={onCollapse}
    />
  )

  return (
    <div className="space-y-3">
      {/* What the reading is doing, above the piles it produces. Never silent:
          an auditor looking at one pile called "Not yet read" has to be able to
          tell a model that is still working from one that answered unreadably
          from one that was never connected, and the three are fixed in three
          different places. */}
      {run?.busy ? (
        <p className="rounded-xl border border-sky-200 bg-sky-50 px-4 py-2.5 text-xs leading-relaxed text-sky-800">
          The reader is going through the descriptions now. Each distinct wording is read once, so a
          register with a few hundred of them takes a few minutes. The piles fill in when it
          finishes.
        </p>
      ) : null}
      {/* A run that answered for none of them is not a shortfall, it is a
          failure, and the two must not look alike. An amber note under an empty
          set of piles reads as "some are still coming"; this one has to read as
          "this check did not run", because the alternative is an auditor taking
          an unread register for a clean one. */}
      {run && !run.busy && run.reason ? (
        <p
          className={
            run.outcome === 'ANSWERED_NOTHING' || run.outcome === 'NO_MODEL'
              ? 'rounded-xl border border-rose-300 bg-rose-50 px-4 py-2.5 text-xs text-rose-900'
              : 'rounded-xl border border-amber-300 bg-amber-50 px-4 py-2.5 text-xs text-amber-900'
          }
        >
          {run.outcome === 'ANSWERED_NOTHING' ? <strong>This check has not run. </strong> : null}
          {run.reason}
          {/* Not a dead end. Every pile can be answered by hand, and the answer
              is recorded as the auditor's own reading - so a check is never
              held on the model alone. */}
          {run.outcome === 'ANSWERED_NOTHING' || run.outcome === 'NO_MODEL'
            ? ' You can answer each pile yourself; your answer is recorded as yours.'
            : null}
        </p>
      ) : null}
      {/* The second pass, reported as what it is: a refinement of one pile
          while the rest are already answered. */}
      {kinds?.busy ? (
        <p className="rounded-xl border border-slate-200 bg-slate-50 px-4 py-2.5 text-xs text-slate-600">
          The piles below are ready. The private / non-business lines are being sorted into kinds -
          that one pile will split when it lands, and nothing else changes.
        </p>
      ) : null}
      {kinds && !kinds.busy && kinds.reason ? (
        <p className="rounded-xl border border-slate-200 bg-slate-50 px-4 py-2.5 text-xs text-slate-600">
          {kinds.reason} The lines stay under the limb itself, which is where they were before.
        </p>
      ) : null}

      {open.map((group) => card(group))}

      {open.length === 0 && piles.length > 0 ? (
        <div className="flex items-center gap-3 rounded-2xl border border-brand-200 bg-brand-50 px-4 py-3.5">
          <Tick className="h-5 w-5 shrink-0 text-brand-700" />
          <p className="text-sm text-brand-900">
            <span className="font-semibold">Nothing left to settle here.</span> A round has to run
            for what you settled to reach the findings.
          </p>
        </div>
      ) : null}

      {/* Settled piles fold to one line each. Still here, and still open to a
          different answer: noticing that a pile was agreed too quickly is the
          kind of thing that happens after it was agreed. */}
      {settled.length > 0 ? (
        <section aria-label="Settled here" className="space-y-2 pt-1">
          <p className="text-[11px] font-semibold tracking-wider text-slate-500 uppercase">
            Settled here
          </p>
          {settled.map((group) =>
            reopened.has(group.key) ? (
              card(group, () => reopen(group.key, false))
            ) : (
              <SettledRow
                key={group.key}
                group={group}
                mode={mode}
                answers={answers}
                onChange={() => reopen(group.key, true)}
              />
            ),
          )}
        </section>
      ) : null}
    </div>
  )
}

/** A tick, drawn rather than typed so it sits on the baseline the same way everywhere. */
export function Tick({ className = '' }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={2.2}
         strokeLinecap="round" strokeLinejoin="round" aria-hidden className={className}>
      <path d="M20 6 9 17l-5-5" />
    </svg>
  )
}

/** What the pile was answered as, for the one line a settled pile folds to. */
function settledAs(group: ReadingGroup, mode: Mode, answers: ReadingAnswer[]): ReadingAnswer {
  if (group.members.every((member) => member.excludedByAuditor)) {
    return { value: '', label: 'All taken out', effect: 'Every line was taken out of this decision, with your reason.' }
  }
  if (mode === 'classify') {
    return { value: '', label: 'Confirmed', effect: 'Each account at its own role.' }
  }
  if (group.proposed === EXCEPTION_APPLIES.value) return EXCEPTION_APPLIES
  return (
    answers.find((answer) => answer.value === group.proposed)
    ?? { value: '', label: 'Agreed', effect: 'Every reading in it has been agreed.' }
  )
}

function SettledRow({
  group, mode, answers, onChange,
}: {
  group: ReadingGroup
  mode: Mode
  answers: ReadingAnswer[]
  onChange: () => void
}) {
  const answer = settledAs(group, mode, answers)
  return (
    <div
      className={`flex flex-wrap items-center gap-x-3 gap-y-1 rounded-xl border border-sand-rule bg-white px-4 py-2.5 ${
        group.parent ? 'ml-6' : ''
      }`}
    >
      <Tick className="h-4 w-4 shrink-0 text-brand-600" />
      <span className="text-[13px] font-semibold text-slate-900">{group.label}</span>
      {/* The answer, unless it is the pile's own name - "Ordinary business
          input: ordinary business input" says one thing twice. */}
      <span className="text-xs font-semibold text-brand-700">
        {answer.label.toLowerCase() === group.label.toLowerCase() ? 'Agreed' : answer.label}
      </span>
      <span className="min-w-0 flex-1 basis-48 text-xs text-slate-500">
        {count(group.selected)} {group.selected === 1 ? 'line' : 'lines'}
        {answer.effect ? ` · ${answer.effect}` : ''}
      </span>
      <button
        type="button"
        onClick={onChange}
        className="rounded-lg border border-sand-rule bg-white px-2.5 py-1 text-xs font-semibold text-slate-600 hover:bg-sand-paper"
      >
        Change
      </button>
    </div>
  )
}

/** One description on a pile's face, and how much of the pile it is. */
interface Quote { text: string; reference: string; lines: number; amount: number }

/** The descriptions that make up most of a pile, largest first. */
function quotesOf(group: ReadingGroup, accounts: boolean): { shown: Quote[]; more: number } {
  const live = group.members.filter((member) => !member.excludedByAuditor)
  const byWording = new Map<string, Quote>()
  for (const member of live) {
    const key = accounts ? `${member.reference}|${member.description}` : (member.wordingKey || member.description)
    const amount = Math.abs(Number(member.amount) || 0)
    const held = byWording.get(key)
    if (held) {
      held.lines += 1
      held.amount += amount
    } else {
      byWording.set(key, { text: member.description, reference: member.reference, lines: 1, amount })
    }
  }
  const all = [...byWording.values()]
    .filter((quote) => quote.text)
    .sort((a, b) => b.lines - a.lines || b.amount - a.amount)
  return { shown: all.slice(0, QUOTED), more: Math.max(0, all.length - QUOTED) }
}

/**
 * What the reader said about the pile, in its own words.
 *
 * One reason where every description in the pile was given the same one; where
 * they differ, the reason given for the largest, with the description it was
 * given about. Never a summary written here: a sentence the reader did not say,
 * put in its mouth, is the invented basis the platform refuses everywhere.
 */
function readerOn(group: ReadingGroup): { text: string; about: string } | null {
  // No reader saw these: the engine's note that there is nothing to read is
  // not the reader's to have said.
  if (group.key === 'UNDESCRIBED') return null
  const live = group.members.filter((member) => !member.excludedByAuditor && member.reason)
  if (live.length === 0) return null
  const reasons = new Set(live.map((member) => member.reason))
  if (reasons.size === 1) return { text: live[0].reason, about: '' }
  const largest = [...live].sort(
    (a, b) => Math.abs(Number(b.amount) || 0) - Math.abs(Number(a.amount) || 0),
  )[0]
  return { text: largest.reason, about: largest.description }
}

/** The chip beside a pile's name: what the reader proposed, in a word or two. */
function proposalOf(
  group: ReadingGroup, mode: Mode, answers: ReadingAnswer[],
): { label: string; tone: string } {
  if (isSettled(group)) {
    return { label: 'Settled', tone: 'bg-emerald-50 text-emerald-700 ring-emerald-200' }
  }
  if (group.key === 'UNREAD') {
    return { label: 'Waiting for the reader', tone: 'bg-slate-100 text-slate-600 ring-slate-200' }
  }
  // Lines with nothing to read are not waiting for anything: the reader will
  // never reach them, and only an answer or the taxpayer can place them.
  if (group.key === 'UNDESCRIBED') {
    return { label: 'Nothing to read', tone: 'bg-slate-100 text-slate-600 ring-slate-200' }
  }
  if (mode === 'classify') {
    return group.approvable
      ? { label: 'Proposed', tone: 'bg-sky-50 text-sky-800 ring-sky-200' }
      : { label: 'The reader could not place these', tone: 'bg-amber-50 text-amber-800 ring-amber-200' }
  }
  if (group.proposed === 'UNCLEAR') {
    return { label: 'The reader could not tell', tone: 'bg-amber-50 text-amber-800 ring-amber-200' }
  }
  if (group.proposed === EXCEPTION_APPLIES.value) {
    return { label: 'Proposed: an exception applies', tone: 'bg-sky-50 text-sky-800 ring-sky-200' }
  }
  const named = answers.find((answer) => answer.value === group.proposed)
  if (named) return { label: `Proposed: ${named.label.toLowerCase()}`, tone: 'bg-sky-50 text-sky-800 ring-sky-200' }
  return { label: 'Read in more than one way', tone: 'bg-slate-100 text-slate-600 ring-slate-200' }
}

/** One answer, as a button that says what it does. */
function AnswerButton({
  label, effect, lead, proposed = false, busy = false, disabled = false, onClick,
}: {
  label: string
  effect: string
  /** Drawn as the one to press: the reader's proposal, or the only way on. */
  lead: boolean
  /** Marked as what the reader proposed. */
  proposed?: boolean
  busy?: boolean
  disabled?: boolean
  onClick: () => void
}) {
  return (
    <button
      type="button"
      disabled={disabled || busy}
      onClick={onClick}
      className={`flex min-h-[52px] min-w-0 flex-1 basis-[150px] flex-col items-start gap-0.5 rounded-xl px-3 py-2.5 text-left transition disabled:cursor-not-allowed disabled:opacity-60 ${
        lead
          ? 'border border-slate-900 bg-slate-900 text-white hover:bg-slate-800'
          : 'border border-slate-300 bg-white text-slate-900 hover:border-slate-400 hover:bg-slate-50'
      }`}
    >
      <span className="flex flex-wrap items-center gap-1.5 text-[13px] font-semibold">
        {busy ? 'Recording…' : label}
        {proposed ? (
          <span
            className={`rounded-full px-1.5 py-px text-[10px] font-semibold tracking-wide uppercase ${
              lead ? 'border border-white/40 bg-white/15' : 'border border-sky-200 bg-sky-50 text-sky-800'
            }`}
          >
            Proposed
          </span>
        ) : null}
      </span>
      <span className={`text-[11px] leading-snug ${lead ? 'text-white/80' : 'text-slate-500'}`}>
        {effect}
      </span>
    </button>
  )
}

function PileCard({
  group, mode, answers, decisions, caseId, number, question, ruleLabel, ruleArticle, settledBy,
  onChanged, child = false, roles = NO_ROLES, onCollapse,
}: {
  group: ReadingGroup
  mode: Mode
  answers: ReadingAnswer[]
  decisions: string[]
  caseId: string
  number: string
  question: string
  /** Every role an account can be given - the chart of accounts only. Empty
   *  everywhere else, and its presence is what makes a row an account. */
  roles?: RoleChoice[]
  /** What this question declares would answer it, carried to the ask control
   *  so a request for evidence names the document the check named rather than
   *  opening a list of every kind the platform knows. */
  settledBy: DocumentKindOption[]
  /** What the rule is about, for the subject of an ask raised over this pile. */
  ruleLabel: string
  /** The article the schedule records against the rule. */
  ruleArticle: string
  onChanged: () => void
  /** One of the kinds a limb divides into, rather than a population of its
   *  own. Indented under the pile it divides, because the limb is the argument
   *  and the kind is the shape of it. */
  child?: boolean
  /** Where a settled pile was opened again to change it: folds it back. */
  onCollapse?: () => void
}) {
  const [rows, setRows] = useState(false)
  const [all, setAll] = useState(false)
  const [asking, setAsking] = useState(false)
  const [more, setMore] = useState(false)
  /** An answer of the auditor's own, pressed and not yet recorded. */
  const [pending, setPending] = useState<ReadingAnswer | null>(null)
  const [reason, setReason] = useState('')
  const [busy, setBusy] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [said, setSaid] = useState<string | null>(null)

  const accounts = mode === 'classify'
  const noun = accounts ? 'account' : 'line'
  const plural = (n: number) => `${count(n)} ${noun}${n === 1 ? '' : 's'}`
  const covered = group.selected
  const chip = proposalOf(group, mode, answers)
  const quotes = useMemo(() => quotesOf(group, accounts), [group, accounts])
  const reader = readerOn(group)
  const taxed = Number(group.tax) > 0
  const shown = all ? group.members : group.members.slice(0, SHOWN)
  /* A pile, drawn as one: the offset sheets say "more than one of these" before
     the count does. Only where it is more than one. */
  const stacked = !child && group.selected > 1

  /* The reader's proposal, or the rows an answer is about. A rescued pile's
     reading is not one of the three answers, so agreeing it is a button of
     its own; a pile read in more than one way has nothing to agree with. */
  const offered: ReadingAnswer[] = group.proposed === EXCEPTION_APPLIES.value
    ? [EXCEPTION_APPLIES, ...answers]
    : answers

  const answer = async (value: string, note = '') => {
    setBusy(value)
    setError(null)
    setSaid(null)
    try {
      const done = await investigationApi.answerGroup(
        caseId, number, question, group.key,
        value === group.proposed ? 'AGREE' : value, note,
      )
      const parts = []
      if (done.agreed) parts.push(`${count(done.agreed)} reading${done.agreed === 1 ? '' : 's'} agreed`)
      if (done.answered) parts.push(`${count(done.answered)} answered as yours`)
      if (done.unread) parts.push(`${count(done.unread)} not read yet, so nothing to agree`)
      setSaid(parts.length ? `${parts.join(', ')}.` : 'Nothing needed recording.')
      setPending(null)
      setReason('')
      onChanged()
      onCollapse?.()
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : 'Could not record that answer.')
    } finally {
      setBusy(null)
    }
  }

  const approve = async () => {
    setBusy('APPROVE')
    setError(null)
    setSaid(null)
    try {
      const done = await investigationApi.approveGroup(caseId, number, question, group.key)
      setSaid(
        `${count(done.confirmed)} account${done.confirmed === 1 ? '' : 's'} confirmed`
        + (done.unplaced > 0 ? `; ${count(done.unplaced)} had no role to confirm and stay unclassified` : '')
        + (done.withheld > 0 ? `; ${count(done.withheld)} you had taken out were left alone` : '')
        + '.',
      )
      onChanged()
      onCollapse?.()
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : 'Could not confirm those accounts.')
    } finally {
      setBusy(null)
    }
  }

  const askButton = (
    <AnswerButton
      label="Ask the taxpayer"
      effect={`Goes in the next letter, naming these ${noun}s`}
      lead={false}
      onClick={() => setAsking((was) => !was)}
    />
  )

  return (
    <article
      className={`flex flex-col gap-3 rounded-2xl border border-sand-rule bg-white px-5 py-4 ${
        child ? 'ml-6' : ''
      } ${
        stacked
          ? 'mr-2.5 mb-2.5 shadow-[5px_5px_0_-1px_var(--color-sand-paper),5px_5px_0_0_var(--color-sand-rule),10px_10px_0_-1px_var(--color-sand-paper),10px_10px_0_0_var(--color-sand-rule)]'
          : ''
      }`}
    >
      <div className="flex flex-wrap items-start justify-between gap-x-5 gap-y-2">
        <div className="flex min-w-0 flex-1 basis-80 flex-col gap-1.5">
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="text-base leading-snug font-semibold text-slate-900">{group.label}</h3>
            <Chip label={chip.label} tone={chip.tone} />
            {/* The provision, where the pile is one. Never inferred: a heading
                with an article beside it that nobody transcribed is the
                fabricated citation the platform refuses everywhere. */}
            {group.citation ? (
              <Chip label={group.citation} tone="bg-brand-50 text-brand-700 ring-brand-200" />
            ) : null}
          </div>
          <p className="text-xs text-slate-500">
            {group.excluded > 0 ? `${count(group.selected)} of ${plural(group.total)}` : plural(group.total)}
            {/* How many arguments this is, as distinct from how many rows.
                Forty transactions carrying one wording were settled by a
                single reading, and reviewing the pile is reviewing it. */}
            {!accounts && group.wordings > 0
              ? ` · ${count(group.wordings)} description${group.wordings === 1 ? '' : 's'}`
              : ''}
            {taxed ? ` · SAR ${sar(group.amount)} net` : ''}
          </p>
        </div>
        <div className="shrink-0 text-right">
          <p className="text-[11px] font-semibold tracking-wider text-slate-500 uppercase">
            {taxed ? 'VAT' : accounts ? 'Moved this period' : 'Amount'}
          </p>
          <p className="mt-0.5 font-mono text-xl font-semibold text-slate-900 tabular-nums">
            SAR {sar(taxed ? group.tax : group.amount)}
          </p>
        </div>
      </div>

      {/* What would empty this pile, in the provision's own terms. A count
          under a heading reads as a finding unless something says otherwise,
          and this is the sentence that says otherwise. */}
      {group.exception ? (
        <p className="border-l-2 border-sky-200 pl-2.5 text-xs leading-relaxed text-sky-900">
          Unless: {group.exception}
        </p>
      ) : null}

      {/* The file's own words, as the file wrote them. What put these lines in
          one pile, and the thing an auditor recognises first. */}
      {quotes.shown.length > 0 ? (
        <div className="flex flex-wrap gap-2">
          {quotes.shown.map((quote) => (
            <span
              key={`${quote.reference}|${quote.text}`}
              className="inline-flex max-w-full flex-col gap-px rounded-xl border border-sand-rule bg-sand-paper px-3 py-1.5"
            >
              <span dir={direction(quote.text)} className="text-sm leading-relaxed text-slate-900">
                {quote.text}
              </span>
              <span className="text-[11px] text-slate-500">
                {/* An account's name already carries its code. */}
                {accounts ? `SAR ${sar(quote.amount)}` : `${plural(quote.lines)} · SAR ${sar(quote.amount)}`}
              </span>
            </span>
          ))}
          {quotes.more > 0 ? (
            <span className="self-center text-xs text-slate-500">
              and {count(quotes.more)} more {accounts ? 'account' : 'description'}
              {quotes.more === 1 ? '' : 's'}
            </span>
          ) : null}
        </div>
      ) : null}

      {reader ? (
        <p className="max-w-[78ch] text-[13px] leading-relaxed text-slate-700">
          <span className="font-semibold text-slate-900">The reader{reader.about ? ', on ' : ': '}</span>
          {reader.about ? (
            <>
              <span dir={direction(reader.about)} className="font-medium text-slate-900">
                {reader.about}
              </span>
              <span className="font-semibold text-slate-900">: </span>
            </>
          ) : null}
          {reader.text}
        </p>
      ) : group.key === 'UNREAD' ? (
        <p className="text-[13px] leading-relaxed text-slate-600">
          Nothing has read these yet. The reader starts on its own when this tab opens; you can also
          answer the pile yourself, and your answer is recorded as yours.
        </p>
      ) : group.key === 'UNDESCRIBED' ? (
        <p className="text-[13px] leading-relaxed text-slate-600">
          These lines state no description, so there is nothing for the reader to read. Answer the
          pile from what else the lines show, or ask the taxpayer what was bought.
        </p>
      ) : null}

      {/* The answers, each saying what it does. The one the reader proposed is
          the one drawn to be pressed, and pressing it agrees the pile as it
          stands; any other is the auditor's own answer on every description
          the reader put another way, and asks first. */}
      {mode === 'answer' && covered > 0 ? (
        <div className="flex flex-wrap gap-2">
          {offered.map((option) => (
            <AnswerButton
              key={option.value}
              label={option.label}
              effect={option.effect}
              lead={option.value === group.proposed}
              proposed={option.value === group.proposed}
              busy={busy === option.value}
              disabled={busy !== null}
              onClick={() =>
                option.value === group.proposed ? void answer(option.value) : setPending(option)
              }
            />
          ))}
          {askButton}
        </div>
      ) : null}

      {mode === 'classify' && covered > 0 ? (
        <div className="flex flex-wrap gap-2">
          {group.approvable ? (
            <AnswerButton
              label={covered === 1 ? 'Confirm' : `Confirm all ${count(covered)}`}
              effect="Each account at the role shown; the comparisons that read them can run"
              lead
              proposed
              busy={busy === 'APPROVE'}
              disabled={busy !== null}
              onClick={() => void approve()}
            />
          ) : (
            <AnswerButton
              label={covered === 1 ? 'Choose a role' : 'Choose a role for each'}
              effect="Opens the accounts; each moves to the group its role files it under"
              lead
              onClick={() => setRows(true)}
            />
          )}
          {askButton}
        </div>
      ) : null}

      {/* Rule 22's piles are read and agreed by a panel of their own, below;
          what is taken here is the decision over the population. */}
      {mode === 'service' && covered > 0 ? (
        <div className="space-y-2">
          <div className="flex flex-wrap gap-2">{askButton}</div>
          {group.decidable ? (
            <DecisionBar
              group={group}
              decisions={decisions}
              caseId={caseId}
              number={number}
              question={question}
              onChanged={onChanged}
            />
          ) : null}
          <p className="text-[11px] text-slate-500">
            Each description is agreed under &ldquo;Every description, one at a time&rdquo; below.
          </p>
        </div>
      ) : null}

      {pending ? (
        <div className="rounded-xl border border-slate-300 bg-sand-paper px-4 py-3">
          <p className="text-[13px] text-slate-900">
            Record <span className="font-semibold">&ldquo;{pending.label}&rdquo;</span> for the{' '}
            {group.wordings > 1 ? `${count(group.wordings)} descriptions` : 'description'} in this pile?
          </p>
          <p className="mt-0.5 text-xs text-slate-600">
            {pending.effect} It is recorded as your answer in place of the reader&rsquo;s, and the
            lines move to the pile that answer files them under.
          </p>
          <div className="mt-2 flex flex-wrap items-center gap-2">
            <input
              value={reason}
              onChange={(event) => setReason(event.target.value)}
              placeholder="Why, for the record (optional)"
              className="min-w-0 flex-1 basis-56 rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs"
            />
            <button
              type="button"
              disabled={busy !== null}
              onClick={() => void answer(pending.value, reason.trim())}
              className="rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-semibold text-white hover:bg-slate-700 disabled:opacity-50"
            >
              {busy ? 'Recording…' : 'Record it'}
            </button>
            <button
              type="button"
              disabled={busy !== null}
              onClick={() => { setPending(null); setReason('') }}
              className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50"
            >
              Cancel
            </button>
          </div>
        </div>
      ) : null}

      {asking ? (
        <AskBar
          group={group}
          ruleLabel={ruleLabel}
          ruleArticle={ruleArticle}
          settledBy={settledBy}
          caseId={caseId}
          onAsked={onChanged}
        />
      ) : null}

      {said ? <p className="text-xs text-brand-800">{said}</p> : null}
      {error ? <Notice tone="warn">{error}</Notice> : null}

      <Decided group={group} />

      {/* What the auditor decided row by row, where they worked it that way. A
          pile of twelve where eight are confirmed, two cleared, one asked
          about and one still open is four different states of work. */}
      {group.answered > 0 ? (
        <p className="flex flex-wrap gap-x-3 gap-y-0.5 text-[11px] text-slate-600">
          {VERDICTS.filter((verdict) => group.tally[verdict.key]).map((verdict) => (
            <span key={verdict.key}>
              <span className="font-medium text-slate-800">{group.tally[verdict.key]}</span>{' '}
              {verdict.label.toLowerCase()}
            </span>
          ))}
          {group.answered < group.total ? (
            <span className="text-slate-400">{group.total - group.answered} not yet answered row by row</span>
          ) : null}
        </p>
      ) : null}

      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 border-t border-sand-soft pt-2.5">
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
          <button
            type="button"
            onClick={() => setRows((was) => !was)}
            aria-expanded={rows}
            className="text-xs font-semibold text-brand-700 hover:text-brand-900"
          >
            {rows ? `Hide the ${noun}s` : group.total === 1 ? `See the ${noun}` : `See the ${count(group.total)} ${noun}s`}
          </button>
          {/* The decision over the population, which is a second act: what the
              reading says is the pile, what to do about it is this. Folded,
              because most piles are settled by their answer alone. */}
          {mode === 'answer' && group.decidable && decisions.length > 0 ? (
            <button
              type="button"
              onClick={() => setMore((was) => !was)}
              aria-expanded={more}
              className="text-xs font-semibold text-slate-600 hover:text-slate-900"
            >
              {more ? 'Hide the decisions' : 'Record a decision over this pile'}
            </button>
          ) : null}
          {onCollapse ? (
            <button type="button" onClick={onCollapse} className="text-xs font-semibold text-slate-600 hover:text-slate-900">
              Fold it away
            </button>
          ) : null}
        </div>
        <span className="text-[11px] text-slate-400">
          {group.excluded > 0
            ? `${count(group.excluded)} taken out by you; an answer covers the ${plural(group.selected)} still in it`
            : accounts
              ? 'Changing a role moves the account to that role’s group'
              : 'Take a line out first if the answer is not about it'}
        </span>
      </div>

      {more ? (
        <DecisionBar
          group={group}
          decisions={decisions}
          caseId={caseId}
          number={number}
          question={question}
          onChanged={onChanged}
        />
      ) : null}

      {rows ? (
        <div className="overflow-x-auto rounded-xl border border-sand-rule">
          <table className="w-full text-left text-xs">
            <thead className="bg-sand-paper text-[11px] text-slate-500">
              <tr>
                <th className="w-8 px-3 py-1.5 font-medium"><span className="sr-only">In</span></th>
                <th className="px-2 py-1.5 font-medium">Reference</th>
                <th className="px-2 py-1.5 font-medium">Date</th>
                <th className="px-2 py-1.5 font-medium">Counterparty</th>
                <th className="px-2 py-1.5 font-medium">Description</th>
                <th className="px-2 py-1.5 text-right font-medium">Amount</th>
                <th className="w-20 px-2 py-1.5"><span className="sr-only">Take out</span></th>
              </tr>
            </thead>
            <tbody className="divide-y divide-sand-soft">
              {shown.map((member: GroupMember, index: number) => (
                <Row
                  key={member.rowId ?? `${group.key}-${index}`}
                  member={member}
                  groupKey={group.key}
                  roles={roles}
                  caseId={caseId}
                  number={number}
                  question={question}
                  onChanged={onChanged}
                />
              ))}
            </tbody>
          </table>
          {group.members.length > SHOWN ? (
            <button
              type="button"
              onClick={() => setAll((was) => !was)}
              className="w-full border-t border-sand-soft px-3 py-1.5 text-[11px] font-medium text-brand-700 hover:bg-sand-paper"
            >
              {all ? 'Show fewer' : `Show the remaining ${count(group.members.length - SHOWN)}`}
            </button>
          ) : null}
        </div>
      ) : null}
    </article>
  )
}

/** What has been decided about a group, and what has moved since. */
function Decided({ group }: { group: ReadingGroup }) {
  if (!group.decision) return null
  const named = DECISIONS[group.decision]?.label ?? group.decision
  return (
    <div className="mt-2 rounded-md bg-slate-50 px-3 py-2 text-[11px] leading-relaxed text-slate-600">
      <span className="font-medium text-slate-800">{named}</span>
      {group.decidedBy ? ` by ${group.decidedBy}` : null}
      {group.decidedAt ? ` on ${formatDay(group.decidedAt)}` : null}
      {group.decisionNote ? <span className="text-slate-500"> - {group.decisionNote}</span> : null}
      {/* The request's own state, read from the evidence plan rather than kept
          here. Two copies would be two approval states, and they would
          disagree the first time either screen touched one. */}
      {group.requestStatus ? (
        <span className="ml-1 text-slate-500">
          The request is {group.requestStatus.toLowerCase().replace(/_/g, ' ')} in the evidence plan.
        </span>
      ) : null}
      {group.requestWithdrawn ? (
        <span className="ml-1 text-amber-800">
          The request it raised has been deleted from the evidence plan, and this decision still
          stands.
        </span>
      ) : null}
      {/* Rows that have moved since. Shown rather than absorbed: a finding
          confirmed over seventeen is not a finding over nineteen. */}
      {group.arrivedSince > 0 || group.goneSince > 0 ? (
        <span className="ml-1 text-amber-800">
          {group.arrivedSince > 0 ? `${group.arrivedSince} transaction(s) have arrived in this group ` : ''}
          {group.arrivedSince > 0 && group.goneSince > 0 ? 'and ' : ''}
          {group.goneSince > 0 ? `${group.goneSince} have left it ` : ''}
          since the decision was taken. It covers the ones it was taken over.
        </span>
      ) : null}
    </div>
  )
}

/** One transaction, with everything its trace needs and the way back out. */
function Row({
  member, groupKey, roles, caseId, number, question, onChanged,
}: {
  member: GroupMember
  /** The group the row is drawn under, so a role choice can say whether it
   *  moves the account out of it. */
  groupKey: string
  roles: RoleChoice[]
  caseId: string
  number: string
  question: string
  onChanged: () => void
}) {
  const [asking, setAsking] = useState(false)
  const [reason, setReason] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  /** The role picked in the account's panel, before it is applied. */
  const [choice, setChoice] = useState('')
  const out = member.excludedByAuditor
  /* An account of the chart, rather than a transaction a rule alleges
   * something about. It is asked what it is, not whether it is a finding, so
   * the four verdicts below are not offered on it: "Not a finding" about an
   * account said nothing, and "Confirm" recorded an answer that confirmed no
   * role. */
  const account = roles.length > 0
  const named = (value: string) => roles.find((role) => role.value === value)
  const current = named(member.role)
  const chosen = named(choice)

  /* Reviewing the group one row at a time.
   *
   * The same row can be worked either way and the two must not fight: a group
   * approved in bulk lands on every transaction still selected, and a row
   * answered here keeps its own answer because three of the four verdicts take
   * it out of what a bulk confirm covers. So an auditor can approve ten and
   * decide the other two, which is how a population of twelve is actually
   * worked. */
  const decide = async (verdict: string) => {
    if (!member.rowId) return
    setBusy(true)
    setError(null)
    try {
      await investigationApi.decideRow(caseId, number, question, member.rowId, verdict)
      onChanged()
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : 'Could not record that.')
    } finally {
      setBusy(false)
    }
  }

  /* Names the account's role, which is also what moves it.
   *
   * Through the one route that names roles anywhere on the platform, so a role
   * set here and one set in the account-by-account list are the same act: the
   * role is confirmed where every rule reads it, the account's reading goes
   * under that role, and the decision is remembered for this taxpayer. The
   * group follows the role, so a different one lands it in another group. */
  const classify = async (role: string) => {
    if (!role || !member.reference) return
    setBusy(true)
    setError(null)
    try {
      await investigationApi.confirmAccountRoles(caseId, { [member.reference]: role })
      setAsking(false)
      setChoice('')
      onChanged()
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : 'Could not record that.')
    } finally {
      setBusy(false)
    }
  }

  const take = async () => {
    if (!member.rowId) return
    setBusy(true)
    setError(null)
    try {
      if (out) await investigationApi.clearRowOverride(caseId, number, question, member.rowId)
      else await investigationApi.overrideRow(caseId, number, question, member.rowId, reason.trim())
      setAsking(false)
      setReason('')
      onChanged()
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : 'Could not record that.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <tr className={out ? 'bg-slate-50/70 text-slate-400' : ''}>
        <td className="px-3 py-1.5 align-top">
          <span
            aria-hidden
            className={`inline-block h-2 w-2 rounded-full ${out ? 'bg-slate-300' : 'bg-brand-500'}`}
          />
        </td>
        <td className="px-2 py-1.5 align-top font-mono text-[11px]">{member.reference || '-'}</td>
        <td className="px-2 py-1.5 align-top whitespace-nowrap">
          {member.occurredOn ? formatDay(member.occurredOn) : '-'}
        </td>
        <td className="max-w-[12rem] truncate px-2 py-1.5 align-top" title={member.counterparty}>
          {member.counterparty || '-'}
        </td>
        <td className="max-w-[20rem] px-2 py-1.5 align-top">
          {/* Each part its own way: an Arabic description above an English
              note about it. Set on the cell, the note took the description's
              direction and came out scrambled. */}
          <span className="line-clamp-2" dir={direction(member.description)}>{member.description || '-'}</span>
          {/* Why the reading put it here, in the reader's words. The evidence
              behind the classification, beside the classification. */}
          {member.reason ? (
            <span className="mt-0.5 block text-[10px] leading-relaxed text-slate-400" dir={direction(member.reason)}>
              {member.reason}
            </span>
          ) : null}
          {/* What the account is classified as, and on whose word. The group
              heading names a family of roles; this names the account's own. */}
          {account ? (
            <span dir="ltr" className="mt-0.5 block text-left text-[10px] leading-relaxed text-slate-500">
              {current ? (
                <>
                  Classified as <span className="font-medium text-slate-700">{current.label}</span>
                  {member.roleConfirmed ? ' · confirmed' : ' · proposed, not yet confirmed'}
                </>
              ) : (
                'Not classified yet'
              )}
            </span>
          ) : null}
          {out && member.exclusionReason && !member.verdict ? (
            <span className="mt-0.5 block text-[10px] leading-relaxed text-slate-500 italic">
              Taken out: {member.exclusionReason}
            </span>
          ) : null}
        </td>
        <td className="px-2 py-1.5 text-right align-top font-mono tabular-nums">
          {sar(member.amount)}
        </td>
        <td className="px-2 py-1.5 text-right align-top">
          {member.verdict ? (
            <div className="flex flex-col items-end gap-0.5">
              <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-medium whitespace-nowrap text-slate-700">
                {VERDICT_LABELS[member.verdict] ?? member.verdict}
              </span>
              <button
                type="button"
                disabled={!member.rowId || busy}
                onClick={() => void take()}
                className="text-[10px] whitespace-nowrap text-slate-500 hover:text-slate-800 disabled:text-slate-300"
              >
                Reopen
              </button>
            </div>
          ) : (
            <button
              type="button"
              disabled={!member.rowId || busy}
              onClick={() => (out ? void take() : setAsking((was) => !was))}
              className="text-[11px] font-medium whitespace-nowrap text-brand-700 hover:text-brand-900 disabled:text-slate-300"
            >
              {out ? 'Put back' : 'Review'}
            </button>
          )}
        </td>
      </tr>
      {asking && !out ? (
        <tr className="bg-slate-50/70">
          <td />
          <td colSpan={6} className="px-2 py-2.5">
            {/* The four answers, and what each one does. Pressed straight from
                here: a decision about a row is its own account, and demanding
                a typed reason for each of twelve would cost the review this
                exists to make possible. */}
            {account ? (
              <div className="space-y-2">
                {/* Confirming is offered only where there is a role to confirm
                    and nobody has: an account confirmed already is changed,
                    not confirmed again. */}
                {current && !member.roleConfirmed ? (
                  <button
                    type="button"
                    disabled={busy || !member.reference}
                    onClick={() => void classify(member.role)}
                    className="rounded-md bg-slate-900 px-2.5 py-1 text-[11px] font-medium whitespace-nowrap text-white hover:bg-slate-700 disabled:opacity-50"
                  >
                    Confirm as {current.label}
                  </button>
                ) : null}
                <div className="flex flex-wrap items-center gap-2">
                  <label
                    htmlFor={`role-${member.rowId ?? member.reference}`}
                    className="text-[11px] text-slate-600"
                  >
                    {current ? 'Or classify it as' : 'Classify it as'}
                  </label>
                  <select
                    id={`role-${member.rowId ?? member.reference}`}
                    value={choice}
                    disabled={busy || !member.reference}
                    onChange={(event) => setChoice(event.target.value)}
                    className="min-w-0 flex-1 rounded-md border border-slate-300 bg-white px-2 py-1 text-xs text-slate-800"
                  >
                    <option value="">Choose a classification…</option>
                    {byGroup(roles).map(([label, options]) => (
                      <optgroup key={label} label={label}>
                        {options.map((option) => (
                          <option key={option.value} value={option.value}>
                            {option.label}
                          </option>
                        ))}
                      </optgroup>
                    ))}
                  </select>
                  <button
                    type="button"
                    disabled={
                      busy || !chosen || !member.reference
                      || (choice === member.role && member.roleConfirmed)
                    }
                    onClick={() => void classify(choice)}
                    className="rounded-md border border-slate-300 bg-white px-2.5 py-1 text-[11px] font-medium text-slate-700 disabled:opacity-50"
                  >
                    {!chosen
                      ? 'Apply'
                      : choice === member.role
                        ? 'Confirm'
                        : chosen.group !== groupKey ? 'Move it' : 'Change'}
                  </button>
                </div>
                {/* Where the account will land, said before it lands there. */}
                {chosen && choice !== member.role ? (
                  <p className="text-[11px] leading-relaxed text-slate-500">
                    {chosen.describes ? `${chosen.describes} ` : ''}
                    {chosen.group !== groupKey
                      ? `It moves to "${chosen.groupLabel}", confirmed as ${chosen.label}.`
                      : `It stays in this group, confirmed as ${chosen.label}.`}
                  </p>
                ) : null}
                {!member.reference ? (
                  <p className="text-[11px] text-amber-700">
                    The file gives this account no code, and a classification is kept against the
                    code. Take it out of the decision instead, and say why.
                  </p>
                ) : null}
              </div>
            ) : (
              <div className="flex flex-wrap gap-1.5">
                {VERDICTS.map((verdict) => (
                  <button
                    key={verdict.key}
                    type="button"
                    title={verdict.help}
                    disabled={busy}
                    onClick={() => void decide(verdict.key)}
                    className={`rounded-md px-2.5 py-1 text-[11px] font-medium whitespace-nowrap disabled:opacity-50 ${verdict.tone}`}
                  >
                    {verdict.label}
                  </button>
                ))}
              </div>
            )}

            {/* The other act, kept apart from the four. Taking a row out says
                this decision is not about it and needs the reason the database
                requires; deciding says what the transaction is. */}
            <div className="mt-2 flex flex-wrap items-center gap-2 border-t border-slate-200 pt-2">
              <input
                value={reason}
                onChange={(event) => setReason(event.target.value)}
                placeholder="Or take it out of this decision entirely - why?"
                className="min-w-0 flex-1 rounded-md border border-slate-300 px-2 py-1 text-xs"
              />
              <button
                type="button"
                /* Required, here as in the database. "Excluded" with no
                   account of it is not an audit trail, and the row comes back
                   in a report with nothing to say for itself. */
                disabled={busy || !reason.trim()}
                onClick={() => void take()}
                className="rounded-md border border-slate-300 bg-white px-2.5 py-1 text-[11px] font-medium text-slate-700 disabled:opacity-50"
              >
                Take it out
              </button>
              <button
                type="button"
                onClick={() => { setAsking(false); setReason('') }}
                className="text-[11px] text-slate-500 hover:text-slate-700"
              >
                Cancel
              </button>
            </div>
            {error ? <p className="mt-1 text-[11px] text-rose-700">{error}</p> : null}
          </td>
        </tr>
      ) : null}
    </>
  )
}

/** The roles in the order they arrived, gathered under the group each files an account in. */
function byGroup(roles: RoleChoice[]): [string, RoleChoice[]][] {
  const groups = new Map<string, RoleChoice[]>()
  for (const role of roles) {
    const under = groups.get(role.groupLabel)
    if (under) under.push(role)
    else groups.set(role.groupLabel, [role])
  }
  return [...groups.entries()]
}

/**
 * Asking the taxpayer about one population, from where the auditor is looking.
 *
 * The gap this closes: an auditor who confirmed twelve purchases as gifts had
 * nowhere on the screen to ask about them. The card carries an ask control at
 * its foot, but that is below every group and the whole wordings panel, and its
 * subject is the rule rather than the population - so asking from there asks
 * about "Rule 15" and not about the twelve lines just settled.
 *
 * **Deliberately not the same thing as "Request information".** That decision
 * raises an entry in the evidence *plan*, scoped to the selected rows; the one
 * letter is drafted from the case's pending request and nothing else, so a plan
 * entry is something an auditor still intends to ask rather than something the
 * taxpayer will be asked. Both are worth having and they are different stages,
 * which is why each says which it is rather than one being folded into the
 * other.
 *
 * What is asked follows what is settled. A group whose readings are all agreed
 * is asked about as a population - here are twelve transactions, account for
 * them. A group whose readings are not is asked the question underneath it: the
 * records do not establish what these were for, so say what they were. That is
 * the same distinction the drafting already makes for a finding that rested on
 * an unsettled reading, reached from the other end.
 */
function AskBar({
  group, ruleLabel, ruleArticle, settledBy, caseId, onAsked,
}: {
  group: ReadingGroup
  /** What the rule is about, so the request names it rather than a group key. */
  ruleLabel: string
  /** The article the schedule records against the rule. */
  ruleArticle: string
  /** What the question declares would answer it. */
  settledBy: DocumentKindOption[]
  caseId: string
  onAsked: () => void
}) {
  /*
   * The rows the request will name, which are the selected ones and not the
   * population.
   *
   * A row the auditor took out of the group is out of the decision and out of
   * the figures, and naming it in the letter would put a transaction they had
   * deliberately removed in front of the taxpayer. `count` is already the
   * selected count, so anything else here would also contradict the sentence
   * standing beside it.
   *
   * Memoised on what it is derived from. The draft effect depends on this
   * array, and a fresh one on every render would redraft - a model call per
   * keystroke, overwriting whatever the auditor had started typing.
   */
  const references = useMemo(
    () => group.members.filter((row) => !row.excludedByAuditor).map((row) => row.reference),
    [group.members],
  )

  return (
    <div className="rounded-xl border border-sand-rule bg-sand-paper/60 px-4 py-3">
      <p className="mb-1.5 text-[11px] text-slate-500">
        Joins the case&rsquo;s one pending request and leaves in the next letter, with every other
        ask on this case.
      </p>
      <AskTaxpayer
        caseId={caseId}
        subject={ruleLabel ? `${ruleLabel} - ${group.label}` : group.label}
        /* The population's own citation where it has one - the limb of the
           article it falls under is narrower than the article the rule cites -
           and the rule's where it does not. Never the rule itself. */
        article={group.citation || ruleArticle}
        count={group.selected}
        references={references}
        settledBy={settledBy}
        /* The readings under it are not all agreed, so what is unestablished is
           what the lines were for - which is what the draft then asks. */
        unsettled={group.settled < group.total}
        onAsked={onAsked}
        compact
      />
    </div>
  )
}

/**
 * What the auditor may do about this population, and what each thing does.
 *
 * The set comes from the rule. A screen that drew three buttons where the
 * provision raises an observation would be a rule enforced by a button, and
 * the API refuses the decision anyway.
 */
function DecisionBar({
  group, decisions, caseId, number, question, onChanged,
}: {
  group: ReadingGroup
  decisions: string[]
  caseId: string
  number: string
  question: string
  onChanged: () => void
}) {
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  /** The decision pressed and not yet confirmed.
   *
   *  A group decision is the bulk one: it lands on every transaction still
   *  selected, which on a large population is a hundred rows settled by one
   *  click. It asks first, and the question names the count - a confirmation
   *  that does not say how many it covers is a confirmation of nothing. */
  const [pending, setPending] = useState<string | null>(null)

  const covered = group.excluded > 0 ? group.selected : group.total

  const decide = async (decision: string) => {
    setBusy(decision)
    setError(null)
    try {
      await investigationApi.decideGroup(caseId, number, question, group.key, decision, note.trim())
      setNote('')
      setPending(null)
      onChanged()
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : 'Could not record that decision.')
    } finally {
      setBusy(null)
    }
  }

  return (
    <div className="rounded-xl border border-sand-rule bg-sand-paper/60 px-4 py-3">
      <div className="flex flex-wrap items-center gap-2">
        <input
          value={note}
          onChange={(event) => setNote(event.target.value)}
          placeholder="What you want on the record, and in the letter"
          className="min-w-0 flex-1 rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-xs"
        />
        {decisions.map((decision) => {
          const named = DECISIONS[decision]
          return (
            <button
              key={decision}
              type="button"
              title={named?.effect}
              disabled={busy !== null}
              onClick={() => { setError(null); setPending(decision) }}
              className={`rounded-md px-3 py-1.5 text-xs font-medium whitespace-nowrap disabled:opacity-50 ${
                decision === 'DISREGARD'
                  ? 'border border-slate-300 bg-white text-slate-700 hover:bg-slate-50'
                  : 'bg-slate-900 text-white hover:bg-slate-700'
              }`}
            >
              {busy === decision ? 'Recording…' : (named?.label ?? decision)}
            </button>
          )
        })}
      </div>

      {/* Asked before it is applied, with the number it applies to. The
          auditor keeps every row afterwards: a group decision is where the
          population lands, not a lock on the transactions under it. */}
      {pending ? (
        <div className="mt-2 rounded-md border border-slate-300 bg-white px-3 py-2">
          <p className="text-xs text-slate-800">
            {DECISIONS[pending]?.label ?? pending} for all {covered} transaction(s),{' '}
            {sar(group.amount)}?
          </p>
          <p className="mt-0.5 text-[11px] text-slate-500">
            {DECISIONS[pending]?.effect} Any one of them can still be reopened afterwards.
          </p>
          <div className="mt-2 flex gap-2">
            <button
              type="button"
              disabled={busy !== null}
              onClick={() => void decide(pending)}
              className="rounded-md bg-slate-900 px-3 py-1.5 text-xs font-medium text-white hover:bg-slate-700 disabled:opacity-50"
            >
              {busy ? 'Recording…' : `Yes, for all ${covered}`}
            </button>
            <button
              type="button"
              disabled={busy !== null}
              onClick={() => setPending(null)}
              className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
            >
              Cancel
            </button>
          </div>
        </div>
      ) : null}
      {/* What the decision would cover, stated before it is taken. A group of
          eighteen where one is out is a decision about seventeen, and the
          letter names those seventeen. */}
      <p className="mt-1.5 text-[11px] text-slate-500">
        {group.excluded > 0
          ? `This covers the ${group.selected} transaction(s) still selected, ${sar(group.amount)}.`
          : `This covers all ${group.total} transaction(s), ${sar(group.amount)}.`}
      </p>
      {error ? <Notice tone="warn">{error}</Notice> : null}
    </div>
  )
}
