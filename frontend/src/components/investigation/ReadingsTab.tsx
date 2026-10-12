/**
 * The checks that reach their answer by reading the file's own words, laid out
 * as a desk of work rather than a copy of the schedule.
 *
 * Several checks on this platform cannot conclude from arithmetic. Whether a
 * purchase is hospitality, whether a deposit is a transfer between the
 * taxpayer's own accounts, whether what a business buys matches what it sells -
 * none of that is in a column, and a list of keywords that pretended otherwise
 * read a register of seventy-eight Arabic descriptions and matched none of
 * them. So a reader sorts the file's words into piles, the auditor settles each
 * pile, and only then does the check speak.
 *
 * The screen used to open on the schedule: a rule number, its article, its text
 * and three answer definitions before the first thing to settle. All accurate,
 * and an auditor could not see the work for it. So the desk opens on what is
 * left - how many piles, and a button to run the round - with the work listed
 * by the part of the file it is about, and one topic open at a time. The
 * schedule's own words are still on every topic, one click away and unchanged.
 *
 * Three things it keeps from the screen it replaces, because their absence is
 * what made the first one unusable:
 *
 * **Which rule, and which article.** Transcribed from the rule schedule, never
 * inferred, beside every topic that is one of its rules.
 *
 * **What each answer does.** Every answer on every pile says what it produces
 * in the check that consumes it.
 *
 * **What was not looked at.** A topic whose document is not on the case is not
 * dropped: it is listed under "Not on this case" with the reason, because a
 * check quietly absent is a coverage claim nobody can check.
 */

import { useCallback, useEffect, useMemo, useState } from 'react'
import type { ComponentType } from 'react'
import { investigationApi } from '../../investigation/api'
import { count } from '../../investigation/display'
import type { NextRun, ReadingQuestion, ReadingRule, ReadingsView, Readiness } from '../../investigation/types'
import { StateNotice } from '../StateNotice'
import { AccountRoles } from './AccountRoles'
import { ActivityProfilePanel } from './ActivityProfile'
import { AskTaxpayer } from './AskTaxpayer'
import { CounterpartyIdentity } from './CounterpartyIdentity'
import { ImportSuppliers } from './ImportSuppliers'
import type { SupplierCounts } from './ImportSuppliers'
import { ReadingGroups } from './ReadingGroups'
import type { PileCounts } from './ReadingGroups'
import { ReceiptsReview } from './ReceiptsReview'
import { WordingsPanel } from './WordingsPanel'

/**
 * Which panel settles which question one description at a time, where one has
 * a panel of its own.
 *
 * Rule 22's deposits do: they carry accounts nobody has established and a
 * comparison that reports a band rather than a figure, none of which the
 * generic reading panel knows about. Everything else is descriptions and three
 * answers, so it goes through {@link WordingsPanel}.
 */
const PANELS: Record<
  string,
  ComponentType<{ caseId: string; onSettled?: () => void; bare?: boolean }>
> = {
  'RULE-22': ReceiptsReview,
}

/**
 * What a question shows above its piles, where it shows something.
 *
 * Both are the half of a rule the readings were never going to produce. Rule
 * 16's reading says which lines an auditor would ask about; what they want
 * first is the shape of the register. Rule 22's second question groups by the
 * payer, and the identity work behind each belongs above the piles.
 */
const CONTEXT: Record<string, ComponentType<{ caseId: string }>> = {
  'RULE-16': ActivityProfilePanel,
  'RULE-22-CP': CounterpartyIdentity,
}

/** The handle of the suppliers topic, which is not one of the cards. */
const SUPPLIERS = 'suppliers'
/** Where the suppliers topic is listed: what it settles is the import matching. */
const IMPORTS = 'Imports'

/** Whatever the desk needs to run a round from its header. */
export interface RunControl {
  hasRounds: boolean
  /** What the next run will be - planning, or which of the two rounds - as the server decides it. */
  next: NextRun | null
  /** Whether there is anything to run against, and what to say if not. */
  readiness: Readiness
  isRunning: boolean
  /** Decisions still waiting, as the server counts them - the number on the tab. */
  waiting: number
  onRunRound: () => void
}

/** One entry on the worklist. */
interface Topic {
  id: string
  area: string
  title: string
  sub: string
  card: ReadingRule | null
}

/** "Rule 15 · Implementing Regulations, Article 50", or what an unnumbered card cites. */
function citeOf(rule: ReadingRule, numbered: boolean): string {
  const article = rule.article ? `${rule.instrument}, ${rule.article}` : ''
  if (numbered) return article ? `Rule ${rule.number} · ${article}` : `Rule ${rule.number}`
  return article || rule.document
}

/** The line under a topic's name on the worklist: short, and the schedule's. */
function subOf(rule: ReadingRule): string {
  if (rule.numbered ?? true) return rule.article ? `Rule ${rule.number} · ${rule.article}` : `Rule ${rule.number}`
  return rule.article || rule.document
}

/** A question's own handle within the case: its card and its key. */
const handle = (card: string, question: string) => `${card}|${question}`

function sum(parts: (PileCounts | undefined)[]): PileCounts | null {
  if (parts.some((part) => part === undefined)) return null
  return parts.reduce<PileCounts>(
    (total, part) => ({ open: total.open + (part?.open ?? 0), settled: total.settled + (part?.settled ?? 0) }),
    { open: 0, settled: 0 },
  )
}

/** Read and written defensively: a private window, or storage turned off, is not a broken screen. */
function remembered(caseId: string): string | null {
  try {
    return window.sessionStorage.getItem(`readings-topic:${caseId}`)
  } catch {
    return null
  }
}

function remember(caseId: string, topic: string) {
  try {
    window.sessionStorage.setItem(`readings-topic:${caseId}`, topic)
  } catch {
    // Nothing to do: the desk opens on the first topic with work instead.
  }
}

export function ReadingsTab({
  caseId,
  onRefresh,
  run,
}: {
  caseId: string
  onRefresh: () => void
  /** The round control in the desk's header. Absent where the desk is drawn
   *  somewhere a round is not run from. */
  run?: RunControl
}) {
  const [view, setView] = useState<ReadingsView | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [counts, setCounts] = useState<Record<string, PileCounts>>({})
  const [suppliers, setSuppliers] = useState<SupplierCounts | null>(null)
  const [chosen, setChosen] = useState<string | null>(() => remembered(caseId))

  const load = useCallback(
    () =>
      investigationApi.readings(caseId)
        // Cleared on success rather than before the call, so a reload that
        // works does not leave the previous failure's banner above it.
        .then((got) => { setView(got); setError(null) })
        .catch((cause: unknown) =>
          setError(cause instanceof Error ? cause.message : 'Could not load the readings.'),
        ),
    [caseId],
  )

  useEffect(() => { void load() }, [load])

  /* Agreeing a reading changes what this screen says about it, so the screen
     reloads. The workspace is told too, because the tab badge and the section
     chip are drawn from the summary - an auditor who settles twenty readings
     and watches the counts stay put concludes nothing was recorded. */
  const settled = useCallback(() => {
    void load()
    onRefresh()
  }, [load, onRefresh])

  const counted = useCallback((key: string, got: PileCounts) => {
    setCounts((was) =>
      was[key]?.open === got.open && was[key]?.settled === got.settled ? was : { ...was, [key]: got },
    )
  }, [])

  const cards = useMemo(
    () =>
      view === null
        ? []
        : [
            ...(view.classification ? [view.classification] : []),
            ...view.rules,
            ...(view.unstatedImports ? [view.unstatedImports] : []),
          ],
    [view],
  )

  const { topics, areas, absent } = useMemo(() => {
    const listed: Topic[] = []
    const away: { title: string; reason: string }[] = []
    for (const card of cards) {
      const numbered = card.numbered ?? true
      if (card.questions.some((question) => question.available)) {
        listed.push({ id: card.number, area: card.area, title: card.heading || card.title, sub: subOf(card), card })
      } else {
        const reasons = [...new Set(card.questions.map((question) => question.unavailableReason).filter(Boolean))]
        away.push({
          title: numbered ? `Rule ${card.number} · ${card.heading || card.title}` : card.heading || card.title,
          reason: reasons.join(' '),
        })
      }
    }
    /* The suppliers, first under imports: what is settled there is what every
       other import comparison looks for its purchases among. */
    if (suppliers?.present) {
      const at = listed.findIndex((topic) => topic.area === IMPORTS)
      const entry: Topic = {
        id: SUPPLIERS, area: IMPORTS, title: 'Suppliers who sell from abroad',
        sub: 'For the customs matching', card: null,
      }
      if (at < 0) listed.push(entry)
      else listed.splice(at, 0, entry)
    }
    const order = [...new Set([...cards.map((card) => card.area), ...(suppliers?.present ? [IMPORTS] : [])])]
    return {
      topics: listed,
      areas: order.filter((area) => listed.some((topic) => topic.area === area)),
      absent: away,
    }
  }, [cards, suppliers])

  const countsOf = useCallback(
    (topic: Topic): PileCounts | null => {
      if (topic.card === null) return suppliers ? { open: suppliers.open, settled: suppliers.settled } : null
      return sum(
        topic.card.questions
          .filter((question) => question.available)
          .map((question) => counts[handle(topic.card!.number, question.key)]),
      )
    },
    [counts, suppliers],
  )

  /* The topic open: the one the auditor chose, else the first with work left,
     else the first. Chosen again on every visit to the tab in this session. */
  const firstOpen = topics.find((topic) => (countsOf(topic)?.open ?? 1) > 0)
  const current = topics.find((topic) => topic.id === chosen) ?? firstOpen ?? topics[0] ?? null

  const choose = (id: string) => {
    setChosen(id)
    remember(caseId, id)
  }

  if (error) return <StateNotice tone="error" title="Could not load" message={error} />
  if (!view) return <StateNotice tone="loading" title="Loading" message="Fetching the readings." />

  const all = topics.map(countsOf)
  const known = all.every((part) => part !== null)
  const left = all.reduce((total, part) => total + (part?.open ?? 0), 0)
  const done = all.reduce((total, part) => total + (part?.settled ?? 0), 0)
  const total = left + done

  return (
    <div className="flex flex-col gap-5">
      <header className="flex flex-wrap items-end justify-between gap-x-8 gap-y-4">
        <div className="flex min-w-0 flex-1 basis-[420px] flex-col gap-1.5">
          <p className="text-[11px] font-semibold tracking-wider text-slate-500 uppercase">Readings</p>
          <h1 className="text-2xl leading-tight font-semibold text-balance text-slate-900">
            What the file says, settled by you
          </h1>
          <p className="max-w-[66ch] text-sm leading-relaxed text-slate-600">
            The reader sorted the file&apos;s own words into piles. Agree with a pile, correct it, or
            ask the taxpayer. Each check concludes on what you settle here, at the next round.
          </p>
        </div>
        <Progress left={left} done={done} total={total} known={known} run={run} workable={topics.length > 0} />
      </header>

      <div className="flex flex-wrap items-start gap-5">
        <nav
          aria-label="What to settle"
          className="flex min-w-0 flex-1 basis-64 flex-col gap-4 rounded-2xl border border-sand-rule bg-sand-soft px-3 py-4 lg:sticky lg:top-4 lg:max-h-[calc(100vh-2rem)] lg:max-w-xs lg:overflow-y-auto"
        >
          {areas.map((area) => (
            <div key={area} className="flex flex-col gap-1">
              <p className="mx-2 mb-1 text-[11px] font-semibold tracking-wider text-slate-500 uppercase">{area}</p>
              {topics.filter((topic) => topic.area === area).map((topic) => (
                <RailItem
                  key={topic.id}
                  topic={topic}
                  counts={countsOf(topic)}
                  optional={topic.card === null && Boolean(suppliers?.optional)}
                  current={current?.id === topic.id}
                  onSelect={() => choose(topic.id)}
                />
              ))}
            </div>
          ))}
          {topics.length === 0 ? (
            <p className="mx-2 text-xs leading-relaxed text-slate-600">
              Nothing here can be worked until the documents these checks read are attached.
            </p>
          ) : null}

          {/* What this case does not hold, and why. Folded, because it is not
              work - and still here, because a check nobody can see was not run
              reads as one that passed. */}
          {absent.length > 0 ? (
            <details className="border-t border-sand-rule px-2 pt-3">
              <summary className="cursor-pointer text-xs font-semibold text-slate-600">
                Not on this case <span className="font-medium text-slate-500">({absent.length})</span>
              </summary>
              <ul className="mt-2.5 flex flex-col gap-2.5">
                {absent.map((entry) => (
                  <li key={entry.title} className="flex flex-col gap-0.5">
                    <span className="text-xs font-semibold text-slate-700">{entry.title}</span>
                    <span className="text-[11px] leading-relaxed text-slate-500">{entry.reason}</span>
                  </li>
                ))}
              </ul>
            </details>
          ) : null}
        </nav>

        {/* A region rather than a second <main>: the application's own is the
            page's one main landmark. */}
        <div role="region" aria-label="Selected topic" className="flex min-w-0 flex-[999_1_560px] flex-col gap-4">
          {/* Every topic is drawn, and only the chosen one shown. The rest keep
              their piles loaded and their readings running - a reading starts
              where its piles are drawn, and one that waited for its topic to be
              opened would be a check waiting on a click nobody knew to make. */}
          {topics.map((topic) => (
            <div key={topic.id} hidden={current?.id !== topic.id}>
              {topic.card ? (
                <RuleCard
                  rule={topic.card}
                  caseId={caseId}
                  onSettled={settled}
                  onCounts={counted}
                />
              ) : (
                <SuppliersTopic caseId={caseId} onSettled={settled} onCounts={setSuppliers} />
              )}
            </div>
          ))}
          {/* Drawn until it reports, so its count arrives even before anything
              is listed under imports. */}
          {suppliers === null ? (
            <div hidden>
              <ImportSuppliers caseId={caseId} onCounts={setSuppliers} />
            </div>
          ) : null}
        </div>
      </div>
    </div>
  )
}

/** How much is left, and the round that takes up what was settled. */
function Progress({
  left, done, total, known, run, workable,
}: {
  left: number
  done: number
  total: number
  /** Whether every topic has said how many piles it holds. */
  known: boolean
  run?: RunControl
  workable: boolean
}) {
  const share = total > 0 ? Math.round((done / total) * 100) : 0
  const note = run && !run.readiness.can_run
    ? run.readiness.message
    : !workable
      ? 'None of these can be worked until the documents they read are attached.'
      : !known
        ? 'Counting the piles as the readings load.'
        : left === 0
          ? 'Everything is settled. The next round reads every pile as you left it.'
          : `A round can run now: whatever is still open is reported as unsettled, never guessed.${
              run && run.waiting > 0 ? ` ${count(run.waiting)} reading(s) in them are still waiting on you.` : ''
            }`
  return (
    <section
      aria-label="Progress"
      className="flex min-w-0 flex-[0_1_430px] flex-col gap-2 rounded-2xl border border-sand-rule bg-white px-4 py-3.5"
    >
      <div className="flex items-baseline justify-between gap-3">
        <p className="text-sm font-semibold text-slate-900">
          {known ? (
            left === 0 ? 'Everything settled' : (
              <>
                <span className="font-mono tabular-nums">{count(left)}</span> {left === 1 ? 'pile' : 'piles'} to settle
              </>
            )
          ) : 'Counting…'}
        </p>
        <p className="text-xs text-slate-500">{known ? `${count(done)} of ${count(total)} settled` : ''}</p>
      </div>
      <div className="h-2 overflow-hidden rounded-full bg-sand-soft" aria-hidden>
        <div className="h-full rounded-full bg-brand-600 transition-[width] duration-300 motion-reduce:transition-none" style={{ width: `${known ? share : 0}%` }} />
      </div>
      <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-2">
        <p className="min-w-0 flex-1 basis-52 text-xs leading-relaxed text-slate-500">{note}</p>
        {run ? (
          <button
            type="button"
            disabled={run.isRunning || !run.readiness.can_run || Boolean(run.next?.refused)}
            onClick={run.onRunRound}
            title={run.next?.refused || run.next?.reason || undefined}
            className="min-h-10 rounded-xl border border-slate-900 bg-slate-900 px-3.5 py-2 text-[13px] font-semibold text-white hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {run.isRunning ? 'Running…' : runLabel(run.next)}
          </button>
        ) : null}
      </div>
    </section>
  )
}

/** The run button's words: planning, or which of the two rounds it starts. */
function runLabel(next: NextRun | null): string {
  if (!next) return 'Run round'
  if (next.refused) return 'Both rounds run'
  return next.planning ? 'Run planning' : `Run ${next.label.toLowerCase()}`
}

function RailItem({
  topic, counts, optional, current, onSelect,
}: {
  topic: Topic
  counts: PileCounts | null
  /** Nothing waits on it on this case. */
  optional: boolean
  current: boolean
  onSelect: () => void
}) {
  const badge = counts === null
    ? { label: '…', tone: 'bg-white/70 text-slate-500' }
    : counts.open > 0
      ? optional
        ? { label: `${count(counts.open)} to look at`, tone: 'bg-slate-100 text-slate-600' }
        : { label: `${count(counts.open)} to settle`, tone: 'bg-coral-soft text-coral-ink' }
      : { label: 'Settled', tone: 'bg-brand-50 text-brand-700' }
  return (
    <button
      type="button"
      onClick={onSelect}
      aria-current={current ? 'page' : undefined}
      className={`flex min-h-12 w-full flex-col gap-1 rounded-xl border px-2.5 py-2 text-left transition ${
        current
          ? 'border-sand-rule bg-white shadow-sm'
          : 'border-transparent hover:bg-white/60'
      }`}
    >
      <span className="text-[13px] leading-snug font-semibold text-slate-900">{topic.title}</span>
      <span className="flex w-full flex-wrap items-center justify-between gap-x-2 gap-y-1">
        <span className="min-w-0 text-[11px] text-slate-500">{topic.sub}</span>
        <span className={`shrink-0 rounded-full px-2 py-0.5 text-[11px] font-semibold whitespace-nowrap ${badge.tone}`}>
          {badge.label}
        </span>
      </span>
    </button>
  )
}

/** The suppliers, under the same header every other topic carries. */
function SuppliersTopic({
  caseId, onSettled, onCounts,
}: {
  caseId: string
  onSettled: () => void
  onCounts: (counts: SupplierCounts) => void
}) {
  return (
    <section className="flex flex-col gap-4">
      <TopicHead
        area={IMPORTS}
        cite="Used to match customs declarations"
        heading="Suppliers who sell from abroad"
        summary={
          'Each customs declaration is looked for among the purchases from suppliers you agree sell '
          + 'from abroad. The suppliers are piled by what their own lines state, and by what the '
          + 'reader proposed for them, so a whole pile is settled at once.'
        }
      />
      <ImportSuppliers caseId={caseId} onSettled={onSettled} onCounts={onCounts} />
    </section>
  )
}

/** A topic's name, what it cites, and a sentence on what is being asked. */
function TopicHead({
  area, cite, heading, summary, children,
}: {
  area: string
  cite: string
  heading: string
  summary: string
  children?: React.ReactNode
}) {
  return (
    <div className="flex flex-col gap-2">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-[11px] font-semibold tracking-wider text-slate-500 uppercase">{area}</span>
        {/* The provision, as the schedule records it. Absent rather than
            guessed where nobody has recorded one. */}
        {cite ? (
          <span className="rounded-full border border-brand-200 bg-brand-50 px-2.5 py-0.5 text-[11px] font-semibold text-brand-700">
            {cite}
          </span>
        ) : null}
      </div>
      <h2 className="text-[22px] leading-tight font-semibold text-balance text-slate-900">{heading}</h2>
      <p className="max-w-[72ch] text-sm leading-relaxed text-slate-700">{summary}</p>
      {children}
    </div>
  )
}

/**
 * One topic: the question a rule asks of this case, and the piles it made.
 *
 * Drawn on the desk and, by the same code, wherever another screen shows a
 * reading - so the two cannot drift.
 */
export function RuleCard({
  rule, caseId, onSettled, numbered = rule.numbered ?? true, onCounts,
}: {
  rule: ReadingRule
  caseId: string
  onSettled: () => void
  /**
   * Whether this is one of the schedule's rules, and so carries its number.
   *
   * False on the trial balance classification and on the card for imports
   * stating no VAT. The schedule holds twenty-seven rules; a card headed "Rule
   * TB" would be the platform citing a rule nobody wrote.
   */
  numbered?: boolean
  /** Told each question's pile counts as they change. */
  onCounts?: (key: string, counts: PileCounts) => void
}) {
  const asked = rule.questions.filter((question) => question.available)
  const away = rule.questions.filter((question) => !question.available)
  const [shown, setShown] = useState(asked[0]?.key ?? '')
  const [own, setOwn] = useState<Record<string, PileCounts>>({})
  /* Bumped whenever anything under this card settles, so the piles follow the
     readings. Here rather than at the call sites because the card holds both
     halves: rule 22's wordings are agreed in a panel that is a sibling of the
     piles, not a child of them. */
  const [reload, setReload] = useState(0)
  const recorded = useCallback(() => {
    setReload((times) => times + 1)
    onSettled()
  }, [onSettled])

  /* Stable, so a pile reporting its count does not redraw the card that asked
     for it, and a count that did not change changes nothing. */
  const report = useCallback(
    (key: string, counts: PileCounts) => {
      setOwn((was) =>
        was[key]?.open === counts.open && was[key]?.settled === counts.settled ? was : { ...was, [key]: counts },
      )
      onCounts?.(handle(rule.number, key), counts)
    },
    [rule.number, onCounts],
  )

  /* What a request raised from this card is about, and the article it is asked
     under. Never the rule's number: a request headed that way pointed the
     taxpayer at a document they have never seen in place of the article of the
     law, which they can look up. */
  const label = rule.title
  const article = rule.article ? `${rule.instrument}, ${rule.article}` : ''
  const current = asked.find((question) => question.key === shown) ?? asked[0]

  return (
    <section className="flex flex-col gap-4">
      <TopicHead area={rule.area} cite={citeOf(rule, numbered)} heading={rule.heading || rule.title} summary={rule.summary}>
        {/* What the reading does not cover. A topic that looks settled while a
            third of its rule was never tested is the false pass one level up. */}
        {rule.caveat ? (
          <p className="max-w-[76ch] border-l-2 border-amber-300 pl-2.5 text-xs leading-relaxed text-amber-900">
            {rule.caveat}
          </p>
        ) : null}
        <details className="max-w-[76ch] rounded-xl border border-sand-rule bg-white px-3 py-2">
          <summary className="cursor-pointer text-xs font-semibold text-slate-600">
            {numbered ? 'The rule, as the schedule words it' : 'What this is for'}
          </summary>
          {/* What the schedule applies the rule to: on rules 24 and 26 the only
              thing separating them. */}
          {rule.document && numbered ? (
            <p className="mt-2 text-[11px] font-medium tracking-wide text-slate-500 uppercase">{rule.document}</p>
          ) : null}
          <p className="mt-2 text-[13px] leading-relaxed text-slate-700">{rule.ruleText}</p>
          <p className="mt-1.5 text-[13px] leading-relaxed text-slate-700">
            <span className="font-semibold text-slate-900">{numbered ? 'Where it applies: ' : 'What you do: '}</span>
            {rule.action}
          </p>
          <ul className="mt-2 space-y-0.5 text-[11px] leading-relaxed text-slate-500">
            {rule.questions.map((question) => (
              <li key={question.key}>
                <span className="font-medium text-slate-600">{question.asking}.</span> Read from:{' '}
                {question.population}. Feeds: {question.feeds}.
              </li>
            ))}
          </ul>
        </details>
      </TopicHead>

      {/* More than one question: one at a time, each with what is left on it.
          Rules 24 and 26 ask three things of the same declarations, and one
          long page of all three read as one question asked three times. */}
      {asked.length > 1 ? (
        <div role="group" aria-label="Questions on this topic" className="flex flex-wrap gap-1 self-start rounded-xl border border-sand-rule bg-sand-soft p-1">
          {asked.map((question) => {
            const on = question.key === current?.key
            const open = own[question.key]?.open
            return (
              <button
                key={question.key}
                type="button"
                aria-pressed={on}
                onClick={() => setShown(question.key)}
                className={`min-h-9 rounded-lg border px-3 py-1.5 text-left text-[13px] font-semibold text-slate-900 ${
                  on ? 'border-sand-rule bg-white shadow-sm' : 'border-transparent hover:bg-white/60'
                }`}
              >
                {question.asking}
                {open !== undefined ? (
                  <span className={`ml-2 font-mono text-xs tabular-nums ${open > 0 ? 'text-coral-ink' : 'text-brand-700'}`}>
                    {open > 0 ? count(open) : '✓'}
                  </span>
                ) : null}
              </button>
            )
          })}
        </div>
      ) : null}

      {/* A question this case cannot be asked, said in one line rather than
          drawn as an empty block: the reason is the whole of what there is. */}
      {away.length > 0 ? (
        <ul className="space-y-1">
          {away.map((question) => (
            <li key={question.key} className="text-xs leading-relaxed text-slate-500">
              <span className="font-medium text-slate-600">Not asked on this case: {question.asking}.</span>{' '}
              {question.unavailableReason}
            </li>
          ))}
        </ul>
      ) : null}

      {asked.map((question) => (
        <div key={question.key} hidden={question.key !== current?.key}>
          <QuestionPanel
            rule={rule}
            question={question}
            caseId={caseId}
            reload={reload}
            onSettled={recorded}
            onCounts={report}
            ruleLabel={label}
            ruleArticle={article}
          />
        </div>
      ))}

      {/* The classification's other way in: every account, its role named
          directly. For the account the piles disagree with. */}
      {rule.number === 'TB' && asked.length > 0 ? (
        <details className="rounded-xl border border-sand-rule bg-white">
          <summary className="cursor-pointer px-4 py-2.5 text-xs font-semibold text-slate-700">
            Name a role yourself, account by account
          </summary>
          <div className="border-t border-sand-rule">
            <AccountRoles caseId={caseId} onSettled={recorded} />
          </div>
        </details>
      ) : null}

      {/* A question the auditor cannot settle from the file is one the
          taxpayer can. The ask joins the case's one pending request and leaves
          in the one letter. */}
      {asked.length > 0 ? (
        <div className="rounded-xl border border-sand-rule bg-white px-4 py-3">
          <p className="mb-1.5 text-xs font-semibold text-slate-700">Ask the taxpayer about this topic</p>
          <AskTaxpayer
            caseId={caseId}
            subject={label}
            article={article}
            settledBy={rule.settledBy}
            onAsked={onSettled}
            compact
          />
        </div>
      ) : null}
    </section>
  )
}

/** One question's piles, what stands above them, and its descriptions one at a time. */
function QuestionPanel({
  rule, question, caseId, reload, onSettled, onCounts, ruleLabel, ruleArticle,
}: {
  rule: ReadingRule
  question: ReadingQuestion
  caseId: string
  reload: number
  onSettled: () => void
  onCounts?: (key: string, counts: PileCounts) => void
  ruleLabel: string
  ruleArticle: string
}) {
  const Panel = PANELS[question.key]
  const Context = CONTEXT[question.key]
  const counted = useCallback(
    (counts: PileCounts) => onCounts?.(question.key, counts),
    [onCounts, question.key],
  )
  return (
    <div className="flex flex-col gap-3">
      {Context ? <Context caseId={caseId} /> : null}
      <ReadingGroups
        caseId={caseId}
        number={rule.number}
        question={question.key}
        ruleLabel={ruleLabel}
        ruleArticle={ruleArticle}
        settledBy={question.settledBy}
        readElsewhere={question.readElsewhere}
        answers={question.answers}
        reload={reload}
        onSettled={onSettled}
        onCounts={counted}
      />
      {/* The readings the piles were assembled from, one description at a
          time, folded away. An auditor arrives to settle a pile and goes to
          the descriptions when they disagree with one. */}
      <details className="rounded-xl border border-sand-rule bg-white">
        <summary className="cursor-pointer px-4 py-2.5 text-xs font-semibold text-slate-700">
          Every description, one at a time
        </summary>
        <div className="border-t border-sand-rule px-4 py-3">
          {Panel ? (
            <Panel caseId={caseId} onSettled={onSettled} bare />
          ) : (
            <WordingsPanel
              caseId={caseId}
              number={rule.number}
              question={question}
              reload={reload}
              onSettled={onSettled}
            />
          )}
        </div>
      </details>
    </div>
  )
}
