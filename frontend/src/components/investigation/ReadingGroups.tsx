/**
 * The populations a rule's readings make, and the decision taken over each.
 *
 * The screen under this one settles what a description means, one wording at a
 * time. That is the right unit for a reading - two identical descriptions must
 * not get two answers - and the wrong unit for everything that follows. An
 * auditor's question is not "what does line forty say" but "how much of this
 * register is hospitality, and what would take it back out", and a taxpayer is
 * written to about a population rather than about a wording.
 *
 * Four things this has to get right, and each of them is a way for a screen to
 * claim more than the evidence supports:
 *
 * **A classification is not a finding.** "Likely hospitality expenditure" is
 * what the reading says; "input tax not deductible" is what an auditor decides
 * after the taxpayer has answered. The heading is the first, the decision bar
 * is the second, and the exception the provision states sits between them.
 *
 * **Group approval must not cost transaction-level control.** Eighteen
 * catering lines sharing a description are one reading and eighteen
 * transactions, and the seventeenth is the one with a contract behind it. Every
 * row can be taken out with a reason, the figures follow the selection, and the
 * classification is untouched - excluding a row says this decision is not about
 * it, never that the words mean something else.
 *
 * **What the rule permits comes from the rule.** The buttons are drawn from
 * what the API says this question offers. Article 49 raises an observation and
 * never disallows, so rule 16 has no "confirm finding" - and the route refuses
 * one regardless of what a screen draws.
 *
 * **What was not read is a population too.** Rows nobody classified and rows
 * nobody could classify are groups with counts, not an omission. A page showing
 * only what it understood reports a clean register over the half it never
 * opened.
 */

import { useCallback, useEffect, useMemo, useState } from 'react'
import { ApiError } from '../../lib/api'
import { investigationApi } from '../../investigation/api'
import { sar } from '../../investigation/display'
import type {
  DocumentKindOption,
  GroupApproved,
  GroupMember,
  ReadingGroup,
  ReadingGroups as GroupsView,
  RoleChoice,
} from '../../investigation/types'
import { formatDay } from '../../lib/format'
import { AskTaxpayer } from './AskTaxpayer'
import { Chip, Notice } from './primitives'

/** What each kind of group is, for the chip beside its heading. */
const KINDS: Record<string, { label: string; tone: string }> = {
  ENGAGED: { label: 'Reached by the criteria', tone: 'bg-amber-50 text-amber-800 ring-amber-200' },
  RESCUED: { label: 'An exception applies', tone: 'bg-sky-50 text-sky-700 ring-sky-200' },
  ORDINARY: { label: 'Outside the criteria', tone: 'bg-slate-100 text-slate-600 ring-slate-200' },
  UNSETTLED: { label: 'Not settled', tone: 'bg-violet-50 text-violet-700 ring-violet-200' },
}

/**
 * The same four kinds, on a question that classifies rather than finds.
 *
 * "Reached by the criteria" over a group of revenue accounts is wrong in a way
 * that matters: nothing reached them, they were read and placed, and there is no
 * allegation anywhere on the card. The kinds still rank the work - what a
 * comparison is waiting on first, what nobody could place next, what nothing
 * reads last - and only the words change.
 *
 * Which question this is comes from the decisions it offers, not from any one
 * group: a classification alleges nothing, so it offers none, and it is the only
 * question that does. Reading it off a group's own flags would put one wording
 * on the groups an auditor can act on and another on the groups they cannot.
 */
/**
 * What a group reads once every reading under it has been agreed.
 *
 * One chip for every question rather than one per kind, because it says
 * something about the auditor's work rather than about the population: whatever
 * the group is, it is settled, and there is nothing left on it to press.
 */
const SETTLED = { label: 'Confirmed', tone: 'bg-emerald-50 text-emerald-700 ring-emerald-200' }

const CLASSIFYING: Record<string, { label: string; tone: string }> = {
  ENGAGED: { label: 'Ready to confirm', tone: 'bg-amber-50 text-amber-800 ring-amber-200' },
  ORDINARY: { label: 'Nothing compares against it', tone: 'bg-slate-100 text-slate-600 ring-slate-200' },
  UNSETTLED: { label: 'Not placed', tone: 'bg-violet-50 text-violet-700 ring-violet-200' },
}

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
const RTL = /[؀-ۿݐ-ݿࢠ-ࣿﭐ-﷿ﹰ-﻿֐-׿]/

/** How many rows to draw before the rest go behind a count. */
const SHOWN = 12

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

export function ReadingGroups({
  caseId, number, question, ruleLabel = '', ruleArticle = '', settledBy = NOTHING_DECLARED,
  readElsewhere = false, reload = 0, onSettled,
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
          setKinds({ busy: false, reason: split.read ? '' : (split.reason ?? '') })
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

  if (error) return <p className="text-xs text-rose-700">{error}</p>
  if (!view) return <p className="text-xs text-slate-500">Loading the populations…</p>
  if (!view.available) {
    /* Why there is nothing, rather than an empty page. A case with no bank
       statement and a case whose every credit was explained look identical
       otherwise, and only one of them is work finished. */
    return <p className="text-xs text-slate-500">{view.reason}</p>
  }

  return (
    <div className="space-y-2.5">
      {/* What the reading is doing, above the populations it produces.
          Never silent: an auditor looking at one group called "Not yet read"
          has to be able to tell a model that is still working from one that
          answered unreadably from one that was never connected, and the three
          are fixed in three different places. */}
      {run?.busy ? (
        <p className="rounded-lg border border-sky-200 bg-sky-50 px-3 py-2 text-xs text-sky-800">
          Reading the descriptions now. Each distinct wording goes to a model once, so a register
          with a few hundred of them takes a few minutes. The groups below fill in when it
          finishes.
        </p>
      ) : null}
      {/* A run that answered for none of them is not a shortfall, it is a
          failure, and the two must not look alike. An amber note under an empty
          set of groups reads as "some are still coming"; this one has to read as
          "this check did not run", because the alternative is an auditor taking
          an unread register for a clean one. */}
      {run && !run.busy && run.reason ? (
        <p
          className={
            run.outcome === 'ANSWERED_NOTHING' || run.outcome === 'NO_MODEL'
              ? 'rounded-lg border border-rose-300 bg-rose-50 px-3 py-2 text-xs text-rose-900'
              : 'rounded-lg border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-900'
          }
        >
          {run.outcome === 'ANSWERED_NOTHING' ? <strong>This check has not run. </strong> : null}
          {run.reason}
          {/* Not a dead end. Every wording can be answered by hand in the
              descriptions below, and the answer is recorded as the auditor's
              own reading - so a check is never held on the model alone. */}
          {run.outcome === 'ANSWERED_NOTHING' || run.outcome === 'NO_MODEL'
            ? ' You can answer each description yourself in the list below; your answer is recorded as yours.'
            : null}
        </p>
      ) : null}
      {/* The second pass, reported as what it is: a refinement of one group
          while the rest are already answered. It used to run inside the reading
          above, which meant none of these groups drew until it finished. */}
      {kinds?.busy ? (
        <p className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-600">
          The groups below are ready. Sorting the private / non-business lines into kinds - that
          one group will split when it lands, and nothing else changes.
        </p>
      ) : null}
      {kinds && !kinds.busy && kinds.reason ? (
        <p className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-600">
          {kinds.reason} The lines stay under the limb itself, which is where they were before.
        </p>
      ) : null}

      {view.groups.map((group) => (
        <GroupCard
          key={group.key}
          group={group}
          child={group.parent !== ''}
          classifying={view.decisions.length === 0}
          decisions={view.decisions}
          caseId={caseId}
          number={number}
          question={question}
          ruleLabel={ruleLabel}
          ruleArticle={ruleArticle}
          settledBy={settledBy}
          roles={view.roles ?? NO_ROLES}
          onChanged={changed}
        />
      ))}
    </div>
  )
}

function GroupCard({
  group, decisions, caseId, number, question, ruleLabel, ruleArticle, settledBy, onChanged,
  child = false, classifying = false, roles = NO_ROLES,
}: {
  group: ReadingGroup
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

  /** What the rule is about, for the subject of an ask raised over this group. */
  ruleLabel: string
  /** The article the schedule records against the rule. */
  ruleArticle: string
  onChanged: () => void
  /** Whether this question classifies rather than finds. See {@link CLASSIFYING}. */
  classifying?: boolean
  /** One of the kinds a limb divides into, rather than a population of its
   *  own. Indented under the heading it divides, and drawn a shade quieter,
   *  because the limb is the argument and the kind is the shape of it. */
  child?: boolean
}) {
  const [open, setOpen] = useState(false)
  const [all, setAll] = useState(false)
  /* A group every one of whose readings the auditor has agreed is finished, and
     has to stop saying it is waiting for them.

     The chip is otherwise the group's *kind* - what sort of population it is -
     which does not change when somebody settles it. So an auditor who confirmed
     twenty accounts watched the card redraw exactly as before, chip reading
     "Ready to confirm" over work they had just done, and reasonably concluded
     the button had not worked. */
  const finished = group.total > 0 && group.settled >= group.total
  const kind = finished
    ? SETTLED
    : (classifying ? CLASSIFYING[group.kind] : undefined) ?? KINDS[group.kind] ?? KINDS.UNSETTLED
  const rows = all ? group.members : group.members.slice(0, SHOWN)

  return (
    <section
      className={`overflow-hidden rounded-lg border bg-white ${
        child ? 'ml-5 border-slate-200/70' : 'border-slate-200'
      }`}
    >
      <header className="px-4 py-3">
        <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1.5">
          <div className="flex min-w-0 flex-wrap items-center gap-2">
            <span className="text-sm font-medium text-slate-900">{group.label}</span>
            <Chip label={kind.label} tone={kind.tone} />
            {/* The provision, where the group is one. Never inferred: a
                heading with an article beside it that nobody transcribed is
                the fabricated citation the platform refuses everywhere. */}
            {group.citation ? (
              <Chip label={group.citation} tone="bg-brand-50 text-brand-700 ring-brand-200" />
            ) : null}
          </div>
          <div className="flex items-baseline gap-3 text-xs whitespace-nowrap text-slate-500">
            <span>
              {group.excluded > 0
                ? `${group.selected} of ${group.total} transaction(s)`
                : `${group.total} transaction(s)`}
            </span>
            {/* How many arguments this is, as distinct from how many rows.
                Forty transactions carrying one wording were settled by a
                single reading, and reviewing the group is reviewing it. */}
            {group.wordings > 0 ? <span>{group.wordings} description(s)</span> : null}
            <span className="font-mono tabular-nums text-slate-700">{sar(group.amount)}</span>
          </div>
        </div>

        {/* What would empty this group, in the provision's own terms. A count
            under a heading reads as a finding unless something says otherwise,
            and this is the sentence that says otherwise. */}
        {group.exception ? (
          <p className="mt-1.5 border-l-2 border-sky-200 pl-2.5 text-[11px] leading-relaxed text-sky-900">
            Unless: {group.exception}
          </p>
        ) : null}

        <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px]">
          <button
            type="button"
            onClick={() => setOpen((was) => !was)}
            className="font-medium text-brand-700 hover:text-brand-900"
          >
            {open ? 'Hide the transactions' : `Show the ${group.total} transaction(s)`}
          </button>
          {group.excluded > 0 ? (
            <span className="text-slate-500">
              {group.excluded} taken out of this decision by you
            </span>
          ) : null}
        </div>

        {/* What the auditor has decided across this population, as they do it.
            A group of twelve where eight are confirmed, two cleared, one asked
            about and one still unsettled is four different states of work, and
            the header is where somebody looking for what is left reads it. */}
        {group.answered > 0 ? (
          <p className="mt-1.5 flex flex-wrap gap-x-3 gap-y-0.5 text-[11px] text-slate-600">
            {VERDICTS.filter((verdict) => group.tally[verdict.key]).map((verdict) => (
              <span key={verdict.key}>
                <span className="font-medium text-slate-800">{group.tally[verdict.key]}</span>{' '}
                {verdict.label.toLowerCase()}
              </span>
            ))}
            {group.answered < group.total ? (
              <span className="text-slate-400">{group.total - group.answered} not yet answered</span>
            ) : null}
          </p>
        ) : null}

        <Decided group={group} />
      </header>

      {open ? (
        <div className="border-t border-slate-100">
          <table className="w-full text-left text-xs">
            <thead className="bg-slate-50/70 text-[11px] text-slate-500">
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
            <tbody className="divide-y divide-slate-100">
              {rows.map((member, index) => (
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
              className="w-full border-t border-slate-100 px-3 py-1.5 text-[11px] font-medium text-brand-700 hover:bg-slate-50"
            >
              {all
                ? 'Show fewer'
                : `Show the remaining ${group.members.length - SHOWN} transaction(s)`}
            </button>
          ) : null}
        </div>
      ) : null}

      {/* One bar or the other, never both, and on most groups neither.
          Approval settles what a population is; a decision says what to do about
          one. The classification offers only the first - it alleges nothing about
          the taxpayer, so there is no finding to confirm - and the rules offer
          only the second. A group nobody could place gets neither: there is
          nothing to confirm about rows the criteria never reached, and nothing to
          do about rows nobody has read except read them. */}
      {group.approvable ? (
        <ApproveBar
          group={group}
          caseId={caseId}
          number={number}
          question={question}
          onChanged={onChanged}
        />
      ) : group.decidable ? (
        <DecisionBar
          group={group}
          decisions={decisions}
          caseId={caseId}
          number={number}
          question={question}
          onChanged={onChanged}
        />
      ) : null}

      {/* On every population, including the ordinary one.

          It used to be withheld there, on the reasoning that nothing is in
          question about rows a provision does not reach. What that missed is
          that the ordinary group is still a population an auditor asks about -
          and on the classification card it is the *only* kind there is, so
          every group on it had no ask control of its own. The one left was the
          rule's, at the foot of the card, which knows the rule's name and
          nothing else: an auditor looking at three named accounts got a
          request that said "trial balance readings and classification" and
          named none of them.

          The cost it was avoiding is small and already paid: ORDINARY is one
          group per question, not one per row, and the bar is `compact` - two
          buttons until one is pressed. */}
      <AskBar
        group={group}
        ruleLabel={ruleLabel}
        ruleArticle={ruleArticle}
        settledBy={settledBy}
        caseId={caseId}
        onAsked={onChanged}
      />
    </section>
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
        <td
          className="max-w-[20rem] px-2 py-1.5 align-top"
          dir={RTL.test(member.description) ? 'rtl' : 'ltr'}
        >
          <span className="line-clamp-2">{member.description || '-'}</span>
          {/* Why the reading put it here, in the reader's words. The evidence
              behind the classification, beside the classification. */}
          {member.reason ? (
            <span className="mt-0.5 block text-[10px] leading-relaxed text-slate-400">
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
 * Every account under one group confirmed at once, at the role its reading names.
 *
 * The classification's only action. It is not a decision in the sense the bar
 * below means - nothing is found and nothing is disallowed - so it asks a
 * different question and reports a different thing: an auditor who approves
 * twenty accounts and is told fourteen has to be able to tell whether six
 * repeated a naming already settled or six could not be placed.
 *
 * The role is each account's, never the group's. That is enforced on the server,
 * and this bar could not send one if it wanted to, which is the point.
 */
function ApproveBar({
  group, caseId, number, question, onChanged,
}: {
  group: ReadingGroup
  caseId: string
  number: string
  question: string
  onChanged: () => void
}) {
  const [busy, setBusy] = useState(false)
  const [asking, setAsking] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [done, setDone] = useState<GroupApproved | null>(null)
  const covered = group.excluded > 0 ? group.selected : group.total
  /* Nothing left to confirm. The button used to stay, reading "Confirm these 6
     account(s)" over six accounts already confirmed, so pressing it again
     reported "6 confirmed from 0 distinct naming(s)" - which is what re-doing
     settled work looks like from the inside, and reads as a failure. */
  const finished = group.total > 0 && group.settled >= group.total

  const approve = async () => {
    setBusy(true)
    setError(null)
    try {
      setDone(await investigationApi.approveGroup(caseId, number, question, group.key))
      setAsking(false)
      onChanged()
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : 'Could not confirm those accounts.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="border-t border-slate-100 bg-slate-50/50 px-4 py-3">
      {asking ? (
        <div className="rounded-md border border-slate-300 bg-white px-3 py-2">
          <p className="text-xs text-slate-800">
            Confirm all {covered} account(s) in this group, each at the purpose its own reading
            names?
          </p>
          <p className="mt-0.5 text-[11px] text-slate-500">
            Every comparison that reads these accounts will sum them from here on, and a round has
            to run for that to reach the findings. Any one of them can be changed afterwards.
          </p>
          <div className="mt-2 flex gap-2">
            <button
              type="button"
              disabled={busy}
              onClick={() => void approve()}
              className="rounded-md bg-slate-900 px-3 py-1.5 text-xs font-medium text-white hover:bg-slate-700 disabled:opacity-50"
            >
              {busy ? 'Confirming…' : `Yes, all ${covered}`}
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={() => setAsking(false)}
              className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
            >
              Cancel
            </button>
          </div>
        </div>
      ) : finished ? (
        <p className="text-xs font-medium text-emerald-800">
          All {group.total} account(s) in this group are confirmed. Every comparison that reads them
          sums them from here on; run a round to carry that into the findings.
        </p>
      ) : (
        <button
          type="button"
          disabled={busy}
          onClick={() => { setError(null); setDone(null); setAsking(true) }}
          className="rounded-md bg-slate-900 px-3 py-1.5 text-xs font-medium text-white hover:bg-slate-700 disabled:opacity-50"
        >
          Confirm these {covered} account(s)
        </button>
      )}

      {/* What it did, in the four counts rather than one. Six of twenty missing
          is three different things to do next depending on which of them it
          was. */}
      {done ? (
        <p className="mt-1.5 text-[11px] text-slate-600">
          {done.confirmed} account(s) confirmed
          {done.agreed !== done.confirmed ? ` from ${done.agreed} distinct naming(s)` : ''}.
          {done.unplaced > 0
            ? ` ${done.unplaced} had no purpose to confirm and stay unclassified.`
            : ''}
          {done.withheld > 0 ? ` ${done.withheld} you had taken out were left alone.` : ''}
        </p>
      ) : null}

      {finished ? null : (
        <p className="mt-1.5 text-[11px] text-slate-500">
          {group.excluded > 0
            ? `This covers the ${group.selected} account(s) still selected.`
            : `This covers all ${group.total} account(s).`}
        </p>
      )}
      {error ? <Notice tone="warn">{error}</Notice> : null}
    </div>
  )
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
    <div className="border-t border-slate-100 bg-white px-4 py-3">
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
    <div className="border-t border-slate-100 bg-slate-50/50 px-4 py-3">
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
