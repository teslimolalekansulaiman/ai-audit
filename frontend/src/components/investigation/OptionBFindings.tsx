/**
 * Option B: everything the round produced, in one rail and one panel.
 *
 * The five analysis sections are the engines — Validation checks each line,
 * Reconciliation puts documents against each other, Completeness says how much
 * was reached, Readings settles what the file's own words mean, Investigation
 * opens questions of its own. All five are the same act: something was
 * noticed, here is what it rests on, what do you want to do about it. Working
 * them as five screens made an auditor assemble one case out of five pages.
 *
 * So this is one page with all six groups in the rail — the five, plus limits
 * of the file, which carry no severity at all. The panel holds one item and
 * **leads with the recommendation**: an auditor reading a row wants to know
 * what to do and why before they read the evidence for it, and a decision
 * panel at the bottom of a long page is one they scroll past.
 *
 * Only the middle block of the panel changes with the group. Rows for a
 * validation cause, the figures either side for a reconciliation, a coverage
 * bar for completeness, the question and its answers for a reading, the case
 * either way for an enquiry. Everything around it is the same every time,
 * which is what makes the page learnable rather than six pages in a coat.
 *
 * Nothing here decides anything. The severity, the recommended action and the
 * grouping are all computed on the server from what the round recorded, and
 * this renders them. It is added beside the five sections rather than
 * replacing them, so both can be worked on a real case before anybody commits.
 */

import { useEffect, useMemo, useState } from 'react'
import type { ReactNode } from 'react'
import { investigationApi } from '../../investigation/api'
import { count, humanise, sar } from '../../investigation/display'
import type {
  FindingComparison, FindingCoverage, FindingEnquiry, FindingGrade, FindingItem,
  FindingLimitation, FindingReading, FindingRows, FindingsPage,
} from '../../investigation/types'
import { StateNotice } from '../StateNotice'

/** Words, not icons. The rail carries no colour blocks at all. */
const SEVERITY_WORD: Record<string, string> = {
  CRITICAL: 'text-rose-800',
  HIGH: 'text-rose-700',
  MEDIUM: 'text-amber-800',
  LOW: 'text-slate-500',
  INFO: 'text-slate-500',
}

/** What the four recommended actions are called on a button. */
const ACTION_LABEL: Record<string, string> = {
  CONFIRM_FINDING: 'Confirm as a finding',
  NOT_A_FINDING: 'Not a finding',
  ASK_FOR_DOCUMENT: 'Ask for a document',
  ASK_FOR_INFORMATION: 'Ask for information',
  AWAIT_REPLY: 'Already asked — waiting',
}

/** The auditor's four, in the order the panel offers them. */
const ACTIONS = ['ASK_FOR_INFORMATION', 'ASK_FOR_DOCUMENT', 'CONFIRM_FINDING', 'NOT_A_FINDING']

const STATE_LABEL: Record<string, string> = {
  TO_DECIDE: 'to decide',
  ASKED: 'asked, waiting',
  DECIDED: 'decided',
}

export function OptionBFindings({ caseId, round }: { caseId: string; round: number | null }) {
  // One piece of state carrying what it was fetched for, rather than three
  // cleared synchronously when the case or round changes. Clearing inside the
  // effect starts a second render before the first has painted, and leaves the
  // previous case's page on screen for a frame if the clear is ever forgotten.
  // Comparing the key instead makes "stale" a derived fact.
  const key = `${caseId}:${round ?? ''}`
  const [loaded, setLoaded] = useState<{
    key: string
    page: FindingsPage | null
    error: string | null
  }>({ key: '', page: null, error: null })
  const [picked, setPicked] = useState<string | null>(null)

  useEffect(() => {
    let live = true
    investigationApi
      .findingsPage(caseId, round)
      .then((value) => live && setLoaded({ key, page: value, error: null }))
      .catch((cause: unknown) => {
        if (!live) return
        const message = cause instanceof Error ? cause.message : 'Could not build the page.'
        setLoaded({ key, page: null, error: message })
      })
    return () => {
      live = false
    }
  }, [caseId, round, key])

  const fresh = loaded.key === key
  const page = fresh ? loaded.page : null
  const error = fresh ? loaded.error : null

  const flat = useMemo(() => (page?.groups ?? []).flatMap((group) => group.items), [page])
  // Falling back to the first item is also what recovers from a stale
  // selection: a key from the previous round names nothing in this one.
  const current = flat.find((item) => item.key === picked) ?? flat[0] ?? null

  if (error) return <StateNotice tone="error" title="Could not load" message={error} />
  if (page === null) {
    return <StateNotice tone="loading" title="Building the page" message="Reading what this round produced." />
  }

  return (
    <div className="space-y-3">
      <Header page={page} />

      {flat.length === 0 ? (
        <StateNotice
          tone="empty"
          title="Nothing has been analysed yet"
          message="Attach the taxpayer's documents and run a round. Every group below stays on the rail whether or not it has anything in it, so an empty one means the checks found nothing rather than that they were never offered."
        />
      ) : (
        <div className="flex flex-col gap-4 lg:flex-row">
          <nav className="w-full shrink-0 overflow-hidden rounded-xl border border-sand-rule bg-white lg:w-[27rem]">
            {page.groups.map((group) => (
              <div key={group.source}>
                <div className="border-y border-sand-rule bg-sand-soft px-4 py-2 first:border-t-0">
                  <div className="flex items-baseline justify-between gap-3">
                    <span className="text-[11px] font-semibold tracking-wider text-ink-soft uppercase">
                      {group.label}
                    </span>
                    <span className="font-mono text-[11px] text-ink-muted">
                      {group.items.length === 0
                        ? 'nothing'
                        : Number(group.taxAtRisk) > 0
                          ? `${count(group.items.length)} · SAR ${sar(group.taxAtRisk)}`
                          : count(group.items.length)}
                    </span>
                  </div>
                  <p className="mt-0.5 text-[11px] leading-snug text-ink-faint">{group.blurb}</p>
                </div>
                <ul>
                  {group.items.map((item) => (
                    <RailRow
                      key={item.key}
                      item={item}
                      selected={item.key === current?.key}
                      onPick={() => setPicked(item.key)}
                    />
                  ))}
                </ul>
              </div>
            ))}
          </nav>

          <div className="min-w-0 flex-1 rounded-xl border border-sand-rule bg-white p-6">
            {current === null ? null : <Panel item={current} />}
          </div>
        </div>
      )}
    </div>
  )
}

/** What the page is about, and the three buttons that open work of their own. */
function Header({ page }: { page: FindingsPage }) {
  const unstated = page.counts.figuresUnstated ?? 0
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 className="text-sm font-semibold text-ink">Findings</h2>
          <p className="mt-0.5 text-xs text-ink-muted">
            {count(page.counts.toDecide ?? 0)} to decide · {count(page.counts.asked ?? 0)} asked ·{' '}
            {count(page.counts.decided ?? 0)} decided
            {page.roundNumber ? ` · round ${page.roundNumber}` : ''}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-[11px] font-semibold tracking-wider text-ink-faint uppercase">
            Tax in question
          </span>
          <span className="font-mono text-base font-semibold text-ink tabular-nums">
            SAR {sar(page.taxAtRisk)}
          </span>
        </div>
      </div>

      {/*
        Said on the page rather than left for somebody to work out. The exposure
        axis of the grade can only run on a figure whose units are stated, and
        most rules do not state them — so most of this page is graded on
        certainty alone. A page that hid that would be claiming a precision the
        engine has not got.
      */}
      {unstated > 0 ? (
        <p className="rounded-lg bg-sand-soft px-3 py-2 text-xs text-ink-soft">
          {count(unstated)} item(s) carry a figure the rule that raised it did not say the units of.
          They are shown and they are not read as a share of the period's tax, so their severity
          rests on what was established rather than on how much.
        </p>
      ) : null}
    </div>
  )
}

/** One row. No icon, no colour block — the severity is a word at the end. */
function RailRow({
  item, selected, onPick,
}: { item: FindingItem; selected: boolean; onPick: () => void }) {
  return (
    <li>
      <button
        type="button"
        onClick={onPick}
        aria-current={selected ? 'true' : undefined}
        className={`w-full border-b border-sand-rule/60 px-4 py-2.5 text-left transition ${
          selected ? 'bg-teal-soft' : 'bg-white hover:bg-sand-paper'
        }`}
      >
        <span className="block text-[13px] font-medium text-ink">{item.title}</span>
        <span className="mt-1 flex items-baseline gap-2">
          {item.atStake ? (
            <span className="font-mono text-[11.5px] font-semibold text-ink-soft tabular-nums">
              SAR {sar(item.atStake)}
            </span>
          ) : null}
          <span className="font-mono text-[10.5px] text-ink-faint">{item.reference}</span>
          <span className="flex-1" />
          <span className="text-[10px] font-semibold tracking-wider text-ink-faint uppercase">
            {item.kind === 'OBSERVATION' ? 'Observation' : item.kind === 'FINDING' ? 'Finding' : 'Signal'}
          </span>
          <span
            className={`text-[10px] font-bold tracking-wider uppercase ${
              item.grade.severity ? SEVERITY_WORD[item.grade.severity] : 'text-ink-faint'
            }`}
          >
            {item.grade.severity ?? 'not graded'}
          </span>
        </span>
      </button>
    </li>
  )
}

/** The panel: what it is, what to do, the evidence, and why it is graded so. */
function Panel({ item }: { item: FindingItem }) {
  return (
    <div className="space-y-5">
      <div className="flex items-start justify-between gap-5">
        <div className="min-w-0">
          <p className="text-[10.5px] font-bold tracking-wider text-teal-ink uppercase">
            {humanise(item.source)} · {item.kind === 'OBSERVATION' ? 'observation' : item.kind.toLowerCase()} ·{' '}
            {STATE_LABEL[item.state] ?? humanise(item.state)}
          </p>
          <h3 className="mt-1 text-lg font-semibold text-ink">{item.title}</h3>
          {item.subtitle ? <p className="mt-1 text-sm text-ink-muted">{item.subtitle}</p> : null}
        </div>
        <div className="shrink-0 text-right">
          <div className="font-mono text-[11px] text-ink-faint">{item.reference}</div>
          <div
            className={`mt-1 text-[11px] font-bold tracking-wider uppercase ${
              item.grade.severity ? SEVERITY_WORD[item.grade.severity] : 'text-ink-faint'
            }`}
          >
            {item.grade.severity ?? 'not graded'}
          </div>
        </div>
      </div>

      {/* The decision leads. An auditor wants to know what to do and why
          before they read the evidence for it, not after a table. */}
      {item.advice ? <Recommended item={item} /> : null}

      <Figures item={item} />

      {item.shows ? <Shows shows={item.shows} /> : null}

      <div className="grid gap-4 lg:grid-cols-2">
        {item.settlesIt.length > 0 ? (
          <Block label="What would settle it">
            <ul className="list-disc space-y-1 pl-4">
              {item.settlesIt.map((line) => (
                <li key={line}>{line}</li>
              ))}
            </ul>
            {item.documents.length > 0 ? (
              <p className="mt-2 text-xs text-ink-muted">
                Documents that would answer it: {item.documents.join(', ')}.
              </p>
            ) : null}
          </Block>
        ) : null}
        <Why grade={item.grade} />
      </div>
    </div>
  )
}

/** The recommended action, its reason, and the four buttons. */
function Recommended({ item }: { item: FindingItem }) {
  const advice = item.advice
  if (advice === null) return null
  const waiting = advice.action === 'AWAIT_REPLY'

  return (
    <div className="rounded-xl border border-teal-200 bg-teal-soft px-5 py-4">
      <div className="flex flex-wrap items-baseline gap-2">
        <span className="text-[10.5px] font-bold tracking-wider text-teal-ink uppercase">
          {waiting ? 'Nothing to do yet' : 'Recommended'}
        </span>
        <span className="text-sm font-semibold text-ink">{ACTION_LABEL[advice.action] ?? advice.action}</span>
      </div>
      <p className="mt-1.5 text-[13px] leading-relaxed text-ink-soft">{advice.because}</p>

      <div className="mt-3 flex flex-wrap gap-2">
        {ACTIONS.map((action) => (
          <button
            key={action}
            type="button"
            className={`rounded-lg px-3.5 py-2 text-[13px] font-semibold transition ${
              action === advice.action
                ? 'bg-teal-ink text-white hover:bg-ink'
                : 'border border-slate-300 bg-white text-ink-soft hover:bg-slate-50'
            }`}
          >
            {ACTION_LABEL[action]}
          </button>
        ))}
      </div>
    </div>
  )
}

/** The figure, and what it measures — never a bare number. */
function Figures({ item }: { item: FindingItem }) {
  const { grade } = item
  if (item.atStake === null && grade.coverage === null) return null

  const measures =
    item.measures === 'tax'
      ? 'tax in question'
      : item.measures === 'base'
        ? 'consideration, not the tax on it'
        : item.measures === 'movement'
          ? 'a movement in the books'
          : 'units not stated by the rule'

  return (
    <div className="flex flex-wrap gap-3">
      {item.atStake !== null ? (
        <Tile label={measures} value={`SAR ${sar(item.atStake)}`} />
      ) : null}
      {grade.share !== null ? <Tile label="share of net VAT" value={`${grade.share}%`} /> : null}
      {grade.coverage !== null ? (
        <Tile label="of the population read" value={`${grade.coverage}%`} />
      ) : null}
    </div>
  )
}

function Tile({ label, value }: { label: string; value: string }) {
  return (
    <div className="min-w-[10rem] flex-1 rounded-lg border border-sand-rule bg-sand-paper px-4 py-2.5">
      <div className="text-[10.5px] font-semibold tracking-wider text-ink-faint uppercase">{label}</div>
      <div className="mt-0.5 font-mono text-lg font-semibold text-ink tabular-nums">{value}</div>
    </div>
  )
}

/** Why it is graded the way it is, in the grade's own words. */
function Why({ grade }: { grade: FindingGrade }) {
  return (
    <Block label={grade.severity ? `Why this is ${humanise(grade.severity)}` : 'Why this is not graded'}>
      {grade.ungradedBecause ? <p className="mb-2 text-ink">{grade.ungradedBecause}</p> : null}
      <ul className="space-y-1">
        {grade.because.map((line) => (
          <li key={line}>{line}</li>
        ))}
      </ul>
    </Block>
  )
}

function Block({ label, children }: { label: string; children: ReactNode }) {
  return (
    <section className="rounded-xl border border-sand-rule bg-sand-paper px-5 py-4">
      <h4 className="text-[10.5px] font-bold tracking-wider text-ink-faint uppercase">{label}</h4>
      <div className="mt-2 text-[13px] leading-relaxed text-ink-soft">{children}</div>
    </section>
  )
}

/** The one part that changes with the group. */
function Shows({ shows }: { shows: NonNullable<FindingItem['shows']> }) {
  switch (shows.kind) {
    case 'ROWS':
      return <RowsBlock shows={shows} />
    case 'COMPARISON':
      return <ComparisonBlock shows={shows} />
    case 'COVERAGE':
      return <CoverageBlock shows={shows} />
    case 'READING':
      return <ReadingBlock shows={shows} />
    case 'ENQUIRY':
      return <EnquiryBlock shows={shows} />
    case 'LIMITATION':
      return <LimitationBlock shows={shows} />
  }
}

/** Validation: the transactions it is about, named rather than counted. */
function RowsBlock({ shows }: { shows: FindingRows }) {
  if (shows.rows.length === 0) return null
  return (
    <section className="overflow-hidden rounded-xl border border-sand-rule">
      <div className="flex items-baseline justify-between gap-3 border-b border-sand-rule bg-sand-soft px-4 py-2">
        <span className="text-[10.5px] font-bold tracking-wider text-ink-faint uppercase">
          The transactions it is about
        </span>
        <span className="font-mono text-[11px] text-ink-muted">
          {shows.rows.length < shows.total
            ? `${count(shows.rows.length)} of ${count(shows.total)}`
            : count(shows.total)}
        </span>
      </div>
      <div className="overflow-x-auto">
        <table className="w-full text-[12.5px]">
          <thead className="bg-white">
            <tr>
              {shows.columns.map((column) => (
                <th
                  key={column}
                  scope="col"
                  className="px-4 py-2 text-left text-[10px] font-semibold tracking-wider text-ink-faint uppercase"
                >
                  {column}
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-sand-rule/60">
            {shows.rows.map((row, index) => (
              <tr key={`${row[1] ?? ''}-${index}`} className="bg-white">
                {row.map((cell, cellIndex) => (
                  <td
                    key={cellIndex}
                    className={`px-4 py-2 text-ink-soft ${
                      cellIndex === row.length - 1 ? 'text-right font-mono tabular-nums' : ''
                    }`}
                  >
                    {cell}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  )
}

/** Reconciliation: the figures either side, and what separates them. */
function ComparisonBlock({ shows }: { shows: FindingComparison }) {
  return (
    <section className="space-y-3">
      <div className="flex flex-wrap items-stretch gap-3">
        {shows.corners.map((corner) => (
          <div
            key={corner.label}
            className="min-w-[12rem] flex-1 rounded-xl border border-sand-rule bg-white px-4 py-3"
          >
            <div className="text-[10.5px] font-semibold tracking-wider text-ink-faint uppercase">
              {corner.label}
            </div>
            <div className="mt-1 font-mono text-lg font-semibold text-ink tabular-nums">
              {corner.figure === null ? '—' : `SAR ${sar(corner.figure)}`}
            </div>
            {corner.source ? <div className="text-[11px] text-ink-faint">{corner.source}</div> : null}
          </div>
        ))}
      </div>

      {shows.edges.map((edge) => (
        <div
          key={`${edge.left}-${edge.right}`}
          className={`rounded-xl border px-4 py-3 ${
            edge.within ? 'border-teal-200 bg-teal-soft' : 'border-rose-200 bg-rose-50'
          }`}
        >
          <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
            <span
              className={`text-[10.5px] font-bold tracking-wider uppercase ${
                edge.within ? 'text-teal-ink' : 'text-rose-700'
              }`}
            >
              {edge.within ? 'Agrees' : 'Difference'}
            </span>
            <span
              className={`font-mono text-base font-semibold tabular-nums ${
                edge.within ? 'text-teal-ink' : 'text-rose-800'
              }`}
            >
              {edge.difference === null ? 'nothing to compare' : `SAR ${sar(edge.difference)}`}
            </span>
            {Number(edge.explained) !== 0 ? (
              <span className="text-[12.5px] text-ink-soft">
                of which SAR {sar(edge.explained)} is already accounted for
              </span>
            ) : null}
          </div>
          {edge.note ? <p className="mt-1 text-[12.5px] text-ink-soft">{edge.note}</p> : null}
        </div>
      ))}

      {shows.means ? (
        <Block label={shows.measures ? `What it means · measures ${shows.measures}` : 'What it means'}>
          <p>{shows.means}</p>
          {shows.explains.length > 0 ? (
            <ul className="mt-2 list-disc space-y-1 pl-4">
              {shows.explains.map((line) => (
                <li key={line}>{line}</li>
              ))}
            </ul>
          ) : null}
        </Block>
      ) : null}
    </section>
  )
}

/** Completeness: what the checks reached, and what the gap cost. */
function CoverageBlock({ shows }: { shows: FindingCoverage }) {
  const reached = shows.reached === null ? null : Number(shows.reached)
  return (
    <section className="space-y-3">
      {reached !== null ? (
        <div className="flex h-8 overflow-hidden rounded-lg border border-sand-rule">
          <div
            className="flex items-center justify-center bg-teal text-[11.5px] font-semibold text-white"
            style={{ width: `${Math.max(reached, 0)}%` }}
          >
            {reached >= 18 ? `reached — ${reached}%` : ''}
          </div>
          <div className="flex flex-1 items-center justify-center bg-rose-100 text-[11.5px] font-semibold text-rose-800">
            {100 - reached >= 18 ? `not reached — ${(100 - reached).toFixed(1)}%` : ''}
          </div>
        </div>
      ) : null}

      {shows.lines.length > 0 ? (
        <Block label="What the round had to work with">
          <dl className="space-y-1">
            {shows.lines.map(([label, value]) => (
              <div key={label} className="flex items-baseline justify-between gap-4">
                <dt>{label}</dt>
                <dd className="font-mono font-semibold text-ink tabular-nums">{value}</dd>
              </div>
            ))}
          </dl>
        </Block>
      ) : null}

      {shows.cost.length > 0 ? (
        <Block label="Checks the gap cost">
          <ul className="space-y-1">
            {shows.cost.map(([code, name]) => (
              <li key={code} className="flex gap-2">
                <span className="font-mono text-[11px] text-ink-faint">{code}</span>
                <span>{name}</span>
              </li>
            ))}
          </ul>
        </Block>
      ) : null}
    </section>
  )
}

/** Readings: what the rule asks, and how much of it is settled. */
function ReadingBlock({ shows }: { shows: FindingReading }) {
  return (
    <section className="space-y-3">
      <Block label="What is being read">
        {/* The schedule's own column, and on rules 24 and 26 the only thing
            separating them. */}
        {shows.document ? (
          <p className="mb-1.5 text-[11px] font-medium tracking-wide text-ink-faint uppercase">
            {shows.document}
          </p>
        ) : null}
        <p className="text-ink">{shows.asking}</p>
        <p className="mt-1 text-xs text-ink-muted">
          Put to {shows.population || 'the population'}
          {shows.feeds ? `, and feeds ${shows.feeds}` : ''}.
        </p>
        {shows.article ? (
          <p className="mt-1 text-xs text-ink-muted">
            {shows.instrument}
            {shows.instrument && shows.article ? ' · ' : ''}
            {shows.article}
          </p>
        ) : null}
      </Block>

      {shows.unavailableReason ? (
        <div className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-[12.5px] text-amber-900">
          Nothing can be read here yet: {shows.unavailableReason}
        </div>
      ) : (
        <div className="flex flex-wrap gap-3">
          <Tile label="wordings settled" value={count(shows.settled)} />
          <Tile label="still awaiting you" value={count(shows.awaiting)} />
        </div>
      )}

      {shows.answers.length > 0 ? (
        <Block label="What you can say, and what each answer does">
          <ul className="space-y-1.5">
            {shows.answers.map((answer) => (
              <li key={answer.value}>
                <span className="font-medium text-ink">{answer.label}</span>
                {answer.effect ? <span className="text-ink-muted"> — {answer.effect}</span> : null}
              </li>
            ))}
          </ul>
        </Block>
      ) : null}
    </section>
  )
}

/** Investigation: the case for it, against it, and what is left open. */
function EnquiryBlock({ shows }: { shows: FindingEnquiry }) {
  return (
    <section className="space-y-3">
      {shows.prediction ? (
        <Block label="What it predicts">
          <p>{shows.prediction}</p>
        </Block>
      ) : null}
      {shows.legs.length > 0 ? (
        <Block label="What would settle it either way">
          <ul className="space-y-1.5">
            {shows.legs.map((leg) => (
              <li key={leg.text} className="flex gap-3">
                <span className="w-16 shrink-0 text-[10px] font-bold tracking-wider text-ink-faint uppercase">
                  {leg.stance.toLowerCase()}
                </span>
                <span>{leg.text}</span>
              </li>
            ))}
          </ul>
        </Block>
      ) : null}
      {shows.stateReason ? (
        <Block label={`Where it stands · ${humanise(shows.state)}`}>
          <p>{shows.stateReason}</p>
        </Block>
      ) : null}
    </section>
  )
}

/** A limit of the file. Amber, never rose: this is not about the taxpayer. */
function LimitationBlock({ shows }: { shows: FindingLimitation }) {
  return (
    <section className="rounded-xl border border-amber-200 bg-amber-50 px-5 py-4">
      <h4 className="text-[10.5px] font-bold tracking-wider text-amber-800 uppercase">
        A property of {shows.document || 'the file'}, not of the taxpayer
      </h4>
      <p className="mt-2 text-[13px] leading-relaxed text-amber-900">{shows.consequence}</p>
      {shows.covers > 0 ? (
        <p className="mt-2 text-xs text-amber-800">
          It reaches {count(shows.covers)} row(s).{' '}
          {shows.suppresses
            ? 'Findings on those rows are withheld rather than explained: they would be correct about the export and say nothing about the taxpayer.'
            : 'The figures are carried through unchanged; this explains how to read them.'}
        </p>
      ) : null}
      {shows.qualifies.length > 0 ? (
        <p className="mt-2 text-xs text-amber-800">
          It qualifies: {shows.qualifies.join(', ')}.
        </p>
      ) : null}
    </section>
  )
}
