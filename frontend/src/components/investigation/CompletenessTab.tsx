import { useEffect, useState } from 'react'
import { investigationApi } from '../../investigation/api'
import type {
  AskedItem, AskSource, AskState, CompletenessGap, CompletenessView, DocumentKindOption,
} from '../../investigation/types'
import { StateNotice } from '../StateNotice'
import { AskedForReview } from './CompletenessAskReview'
import { ReplyLine, ReplyReview } from './CompletenessReplies'
import { Chip, EmptyState, Panel } from './primitives'

/**
 * Did we get what we asked for, and did it come back in the shape we sent it in.
 *
 * Two questions, and the screen answers both in a sentence before anything else
 * appears. Underneath them is one ledger with one row per thing asked for,
 * because those two questions are two columns of the same row: a missing
 * register and a reordered column are different problems needing different
 * actions, and a single flat list of "differences" made an auditor sort them
 * out by hand.
 *
 * Three rules the layout enforces rather than implies.
 *
 * **Each fact appears once.** A missing purchase register used to be three
 * entries - "Missing" on the ask list, "Not received" on the gap list, and an
 * absence from a wall of filenames. Here it is one row, and the filenames live
 * on the row that explains why they are there.
 *
 * **"Not checked" is an answer, and it is grey.** Shape can only be compared
 * where a blank schedule went out, which is a minority of what is asked for. A
 * blank cell for everything else reads exactly like a file that came back
 * perfect, and those are opposite answers - so the cell says which.
 *
 * **Nothing here is a finding.** A schedule two columns short is a fact about
 * the file; whether that is an export limitation, a different accounting system
 * or something worse is the audit. The chips carry no severity and no score.
 */
export function CompletenessTab({
  caseId,
  kindOptions = [],
  onDrafted,
}: {
  caseId: string
  /** For the document-kind picker on a reviewed email item. Optional so the
   *  tab still renders without it; the picker then offers no kind but typing
   *  the item's own description is unaffected. */
  kindOptions?: DocumentKindOption[]
  /** Takes the auditor to the letter this screen just drafted. */
  onDrafted?: () => void
}) {
  const [view, setView] = useState<CompletenessView | null>(null)
  const [error, setError] = useState<string | null>(null)
  /** Bumped after a confirmation, to pull the comparison forward. */
  const [reload, setReload] = useState(0)

  useEffect(() => {
    let cancelled = false
    investigationApi
      .completeness(caseId)
      .then((result) => { if (!cancelled) { setView(result); setError(null) } })
      .catch((cause: unknown) => {
        if (!cancelled) {
          setError(cause instanceof Error ? cause.message : 'Could not run the comparison.')
        }
      })
    return () => { cancelled = true }
  }, [caseId, reload])

  const refresh = () => setReload((count) => count + 1)

  if (error) return <StateNotice tone="error" title="Could not compare" message={error} />
  if (!view) {
    return (
      <StateNotice
        tone="loading"
        title="Comparing"
        message="Reading what was asked for against what came back."
      />
    )
  }

  if (view.notRun) {
    return (
      <div className="space-y-4">
        <EmptyState title="Nothing to compare against" message={view.notRun} />
        <BasisLine view={view} />
        <ReplyReview caseId={caseId} asked={[]} onChanged={refresh} />
      </div>
    )
  }

  return (
    <div className="space-y-4">
      <div className="grid gap-3 lg:grid-cols-2">
        <AnswerCard {...arrivalAnswer(view.asked, unread(view))} />
        <AnswerCard {...shapeAnswer(view.asked, view.gaps)} />
      </div>

      <BasisLine view={view} />

      <AskedForReview caseId={caseId} kindOptions={kindOptions} onConfirmed={refresh} />

      <Ledger caseId={caseId} view={view} onDrafted={onDrafted ?? refresh} />

      <ReplyReview caseId={caseId} asked={view.asked} onChanged={refresh} />

      <AlsoMentioned view={view} />

      <Folds view={view} />
    </div>
  )
}

/* ------------------------------------------------------------- the answers */

interface Answer {
  question: string
  verdict: string
  segments: { count: number; colour: string; label: string }[]
  note: string
}

const plural = (n: number, one: string, many?: string) => (n === 1 ? one : (many ?? `${one}s`))

/** Recorded messages nobody has confirmed the reading of yet.
 *
 *  This decides whether the first card may state an answer at all. An
 *  unconfirmed email may ask for four more documents; until somebody has said
 *  what it asks for, any count of what arrived is a count against the wrong
 *  list. */
function unread(view: CompletenessView): number {
  return view.basis.lettersAwaitingReview + view.basis.repliesAwaitingReview
}

/**
 * Did everything arrive.
 *
 * INCOMPLETE counts as arrived, because it did: the file is on the case and is
 * short of what was asked. Reporting it as not received would overstate the
 * gap, and it has its own answer in the second card.
 */
function arrivalAnswer(asked: AskedItem[], unconfirmed: number): Answer {
  const here = asked.filter((i) => i.state === 'RECEIVED' || i.state === 'INCOMPLETE').length
  const missing = asked.filter((i) => i.state === 'MISSING').length
  const written = asked.filter((i) => i.state === 'ANSWERED_IN_REPLY').length
  const open = asked.filter((i) => i.state === 'NEEDS_REVIEW').length

  let verdict: string
  if (unconfirmed) {
    // Declining, rather than stating a count against a list that is still
    // incomplete. This card used to read "2 of 4 have not arrived" as fact with
    // an amber banner beside it saying nothing in the unread email counted -
    // the false pass this screen exists to prevent, printed as the headline.
    verdict = `Cannot say yet - ${unconfirmed} recorded ${plural(unconfirmed, 'message')} ${plural(unconfirmed, 'has', 'have')} not been read back to you.`
  } else if (missing) {
    verdict = `No - ${missing} of ${asked.length} ${plural(missing, 'has', 'have')} not arrived.`
  } else if (open) {
    // Not "yes". Every document arrived, and something asked for is still
    // unanswered - it just is not a document, so no file was ever going to
    // settle it. Saying yes here is the overstatement this card exists to avoid.
    verdict = `Every document asked for arrived. ${open} ${plural(open, 'ask is', 'asks are')} still open.`
  } else {
    verdict = `Yes - all ${here + written} arrived or were answered.`
  }

  const notes: string[] = []
  if (unconfirmed) {
    notes.push(
      `Confirm the reading below to include what it asks for. Against what is confirmed so far: ${here} arrived, ${missing} outstanding.`,
    )
  }
  if (written) {
    notes.push(
      `${written} ${plural(written, 'was', 'were')} asked for in words, not as a document, and ${plural(written, 'was', 'were')} answered in the taxpayer's reply.`,
    )
  }
  if (open) {
    notes.push(
      `${open} ${plural(open, 'is', 'are')} something no file would settle and nobody has answered yet.`,
    )
  }

  return {
    question: 'Did we receive everything we asked for?',
    verdict,
    segments: [
      { count: here, colour: 'bg-brand-600', label: 'Arrived' },
      { count: missing, colour: 'bg-rose-600', label: 'Outstanding' },
      { count: written, colour: 'bg-brand-200', label: 'Answered in writing' },
      { count: open, colour: 'bg-slate-300', label: 'No file settles it' },
    ].filter((segment) => segment.count > 0),
    note: notes.join(' ') || 'Every row below carries the letter it was asked on.',
  }
}

/**
 * Did the structure change.
 *
 * The denominator is what was actually compared, which is the whole point of
 * this card. A schedule that never came back cannot answer the question either
 * way and is counted out of it rather than reported as changed; everything for
 * which no blank schedule went out was never compared at all, and the note says
 * so rather than letting an empty result read as "unchanged".
 */
function shapeAnswer(asked: AskedItem[], gaps: CompletenessGap[]): Answer {
  const shapes = asked.map((item) => shapeOf(item, gaps))
  const clean = shapes.filter((s) => s.tone === 'clean').length
  const short = shapes.filter((s) => s.tone === 'short').length
  const changed = shapes.filter((s) => s.tone === 'changed').length
  const gone = shapes.filter((s) => s.tone === 'gone').length
  const unchecked = shapes.filter((s) => s.tone === 'unchecked').length

  const compared = clean + short + changed
  const differing = short + changed

  // How many of the compared rows were held to the stronger test. The rest were
  // read against the canonical fields, which is a real comparison and a weaker
  // claim, and saying so is the difference between a screen an auditor can rely
  // on and one that flatters itself.
  const onTemplate = asked.filter(
    (item, index) => item.shapeBasis === 'TEMPLATE' && shapes[index].tone !== 'unchecked',
  ).length
  const onSchema = compared + gone - onTemplate
  // "Schedules" only where every one of them was measured against a schedule
  // we sent. A file read against the analysis's columns is a document, and
  // calling it a schedule claims the comparison it did not get.
  const allOnSchedules = onSchema === 0
  const noun = (n: number) =>
    allOnSchedules ? plural(n, 'schedule', 'schedules') : plural(n, 'document', 'documents')
  // Came back as the taxpayer's own export rather than on the schedule.
  const ownLayout = asked.filter((item) =>
    gaps.some((gap) => gap.askKey === item.key && gap.code === 'OWN_LAYOUT'),
  ).length

  let verdict: string
  if (!compared && !gone) {
    verdict = 'Not checked - no blank schedule was sent.'
  } else if (!compared) {
    verdict = `Cannot say - ${plural(gone, 'the schedule we sent has', 'none of the schedules we sent has')} come back.`
  } else if (differing) {
    verdict = `Yes - ${differing} of the ${compared} ${noun(compared)} that came back changed shape.`
  } else if (allOnSchedules) {
    verdict = `No - ${compared === 1 ? 'the schedule' : `all ${compared} schedules`} came back as sent.`
  } else {
    verdict = `No - ${compared === 1 ? 'the document that came back did not' : `none of the ${compared} documents that came back`} change shape.`
  }

  const cannot: string[] = []
  if (unchecked) {
    cannot.push(
      `${unchecked} ${plural(unchecked, 'document')} that could not be read as a kind the engine has columns for`,
    )
  }
  if (gone) {
    cannot.push(`${gone} ${plural(gone, 'schedule')} that ${plural(gone, 'has', 'have')} not come back yet`)
  }

  return {
    question: 'Did the taxpayer change the structure of the documents?',
    verdict,
    segments: [
      { count: clean, colour: 'bg-brand-600', label: 'As sent' },
      { count: changed, colour: 'bg-sky-600', label: 'Changed' },
      { count: short, colour: 'bg-amber-500', label: 'Came back short' },
      { count: gone, colour: 'bg-rose-600', label: 'Not back yet' },
      { count: unchecked, colour: 'bg-slate-300', label: 'Not checked' },
    ].filter((segment) => segment.count > 0),
    note: [
      ownLayout > 0
        ? `${ownLayout === 1 ? 'One' : ownLayout} came back in the taxpayer's own layout rather than on the schedule we sent, so each of the schedule's columns was looked for by what it holds rather than by its heading.`
        : '',
      onSchema > 0
        ? `${onSchema} ${plural(onSchema, 'document was', 'documents were')} measured against the columns the analysis reads rather than against a schedule we sent - which says the file can be worked with, not that it came back as asked.`
        : '',
      cannot.length
        ? `Shape could not be checked on ${cannot.join(', and ')} - there is nothing to compare against, which is not the same as unchanged.`
        : '',
      !cannot.length && !onSchema ? 'Everything that arrived was compared against the schedule it was sent on.' : '',
    ]
      .filter(Boolean)
      .join(' '),
  }
}

function AnswerCard({ question, verdict, segments, note }: Answer) {
  const total = segments.reduce((sum, segment) => sum + segment.count, 0)
  return (
    <article className="flex flex-col gap-2.5 rounded-xl border border-slate-200 bg-white px-5 py-4">
      <p className="text-xs font-medium text-slate-500">{question}</p>
      <p className="text-lg leading-snug font-semibold text-balance text-slate-900">{verdict}</p>

      {total ? (
        <>
          <div className="flex h-1.5 overflow-hidden rounded-full bg-slate-200">
            {segments.map((segment) => (
              <span
                key={segment.label}
                className={segment.colour}
                style={{ width: `${(segment.count / total) * 100}%` }}
                title={`${segment.label}: ${segment.count}`}
              />
            ))}
          </div>
          <ul className="flex flex-wrap gap-x-3.5 gap-y-1 text-[11px] text-slate-500">
            {segments.map((segment) => (
              <li key={segment.label} className="flex items-center gap-1.5">
                <span className={`inline-block size-2 rounded-sm ${segment.colour}`} />
                {segment.label}{' '}
                <span className="font-mono font-semibold tabular-nums text-slate-700">
                  {segment.count}
                </span>
              </li>
            ))}
          </ul>
        </>
      ) : null}

      <p className="text-xs leading-relaxed text-slate-500">{note}</p>
    </article>
  )
}

/**
 * What the comparison could read, in one line.
 *
 * Quiet on purpose. When something is waiting on a confirmation the answer card
 * above already declines to state a figure, and the review panel below already
 * carries the action - a third alarm saying the same thing in amber was the
 * screen shouting at an auditor who had understood it the first time.
 *
 * So this stays what it is: the population the answers were read against, one
 * line, including the parts that could not be read.
 */
function BasisLine({ view }: { view: CompletenessView }) {
  const { basis } = view

  const read: string[] = []
  if (basis.lettersRecorded) {
    read.push(`${basis.lettersConfirmed} of ${basis.lettersRecorded} recorded ${plural(basis.lettersRecorded, 'email')} confirmed`)
  }
  if (basis.templatesSent) {
    read.push(`${basis.templatesRead} of ${basis.templatesSent} sent ${plural(basis.templatesSent, 'schedule')} opened`)
  }
  if (basis.requestItems) read.push(`${basis.requestItems} request items`)
  if (basis.requestItemsNotSent) {
    // Counted out of the comparison and named anyway. A drafted request is the
    // thing an auditor is most likely to send next, and a screen that omitted
    // it would be hiding work rather than declining to judge it.
    read.push(`${basis.requestItemsNotSent} more on a request not yet sent, not counted`)
  }
  if (basis.repliesRecorded) {
    read.push(`${basis.repliesConfirmed} of ${basis.repliesRecorded} ${plural(basis.repliesRecorded, 'reply', 'replies')} confirmed`)
  }
  read.push(`${basis.documentsReceived} ${plural(basis.documentsReceived, 'file')} received`)

  return (
    <p className="rounded-lg border border-slate-200 bg-white px-4 py-2.5 text-xs text-slate-500">
      <span className="font-medium text-slate-700">Read against:</span> {read.join(' · ')}.
      {basis.lettersReason || basis.repliesReason
        ? ` ${basis.lettersReason || basis.repliesReason}`
        : ''}
    </p>
  )
}

/* -------------------------------------------------------------- the ledger */

/** Differences that describe the shape of a file rather than its absence. */
const SHAPE_CODES = new Set([
  'COLUMNS_REMOVED', 'COLUMNS_ADDED', 'COLUMNS_REORDERED', 'SHEET_RENAMED',
  'SHEET_NOT_RETURNED', 'TEMPLATE_NOT_RETURNED', 'FIELDS_NOT_FOUND', 'SECOND_TABLE',
  'SHEET_ADDED', 'OWN_LAYOUT',
])

type ShapeTone = 'clean' | 'changed' | 'short' | 'gone' | 'unchecked' | 'none'

interface ShapeCell {
  tone: ShapeTone
  label: string
}

const GAP_LABELS: Record<string, string> = {
  NOT_RECEIVED: 'Not received',
  TEMPLATE_NOT_RETURNED: 'Not returned',
  SHEET_NOT_RETURNED: 'Sheet not returned',
  // Not "removed": a taxpayer whose own export lacks a column the schedule had
  // did not take it out of anything, and the chip sits on both cases.
  COLUMNS_REMOVED: 'Columns not returned',
  COLUMNS_ADDED: 'Columns added',
  COLUMNS_REORDERED: 'Columns reordered',
  SHEET_RENAMED: 'Sheet renamed',
  ARRIVED_UNASKED: 'Arrived unasked',
  WRONG_KIND: 'Not the document asked for',
  FIELDS_NOT_FOUND: 'Columns the analysis needs are missing',
  SECOND_TABLE: 'A second table below, not read',
  SHEET_ADDED: 'Worksheets added',
  OWN_LAYOUT: 'Their own layout',
}

const SHAPE_TONE: Record<ShapeTone, string> = {
  clean: 'bg-brand-50 text-brand-700 ring-brand-200',
  changed: 'bg-sky-50 text-sky-700 ring-sky-200',
  short: 'bg-amber-50 text-amber-800 ring-amber-200',
  gone: 'bg-rose-50 text-rose-700 ring-rose-200',
  unchecked: 'bg-slate-100 text-slate-500 ring-slate-200',
  none: '',
}

function shapeGaps(item: AskedItem, gaps: CompletenessGap[]): CompletenessGap[] {
  return gaps.filter((gap) => gap.askKey === item.key && SHAPE_CODES.has(gap.code))
}

/**
 * What the shape column says for one ask.
 *
 * The order matters. A schedule that never came back is reported as that rather
 * than as unchecked, because the reason is different and so is the action. An
 * ask nothing could be compared against is unchecked, and is never called
 * unchanged - that is the claim this column exists to stop the screen making.
 *
 * And the basis is part of the verdict. Every arrival the engine can parse has
 * its columns read, so most rows now say something; but "it still has every
 * column of the schedule we sent" and "it has the columns the analysis reads"
 * are different statements, and drawing them the same way would let the weaker
 * one be read as the stronger. Only a file measured against the schedule that
 * went out is called unchanged.
 */
function shapeOf(item: AskedItem, gaps: CompletenessGap[]): ShapeCell {
  const mine = shapeGaps(item, gaps)
  if (mine.some((gap) => gap.code === 'TEMPLATE_NOT_RETURNED')) {
    return { tone: 'gone', label: 'Not back yet' }
  }
  // A document asked for with a layout attached, and not here yet. Said in the
  // shape column too, because the card above counts it: a layout that has not
  // come back cannot answer whether the structure changed, either way.
  if (!item.arrived && item.layouts.length) {
    return { tone: 'gone', label: 'Not back yet' }
  }
  if (!item.shapeChecked) {
    return item.arrived
      ? { tone: 'unchecked', label: 'Not checked' }
      : { tone: 'none', label: '-' }
  }
  // Before the column differences, because it is the only one of them that
  // changes every figure without changing anything an auditor can see. A
  // removed column announces itself downstream - the checks that needed it
  // decline and say so - and rows nobody read announce nothing at all.
  const second = mine.find((gap) => gap.code === 'SECOND_TABLE')
  if (second) {
    return {
      tone: 'short',
      label:
        second.evidence.length > 1
          ? `${second.evidence.length} sheets hold a second table`
          : 'A second table below, not read',
    }
  }
  // Their own export rather than our schedule filled in. Its columns were
  // matched to the schedule's by what each holds, so the count is the answer:
  // how many of the schedule's columns are in it. The total is what was found
  // and what was not, each listed on its own difference.
  const own = mine.find((gap) => gap.code === 'OWN_LAYOUT')
  if (own) {
    const short = mine.find((gap) => gap.code === 'COLUMNS_REMOVED')?.evidence.length ?? 0
    const total = own.evidence.length + short
    return short
      ? { tone: 'short', label: `Own layout · ${short} of ${total} missing` }
      : { tone: 'changed', label: `Own layout · all ${total} found` }
  }
  const removed = mine.find((gap) => gap.code === 'COLUMNS_REMOVED')
  if (removed) {
    return { tone: 'short', label: `${removed.evidence.length} ${plural(removed.evidence.length, 'column')} removed` }
  }
  const unfound = mine.find((gap) => gap.code === 'FIELDS_NOT_FOUND')
  if (unfound) {
    return {
      tone: 'short',
      label: `${unfound.evidence.length} ${plural(unfound.evidence.length, 'column')} missing`,
    }
  }
  if (mine.some((gap) => gap.code === 'SHEET_NOT_RETURNED')) {
    return { tone: 'short', label: 'Sheet not returned' }
  }
  const spare = mine.find((gap) => gap.code === 'COLUMNS_ADDED')
  if (spare && item.shapeBasis !== 'TEMPLATE') {
    // Against the schema rather than a schedule, so "added" is the wrong word -
    // nothing was sent for it to have been added to. What is true is that the
    // file carries columns nobody has looked at.
    return {
      tone: 'changed',
      label: `${spare.evidence.length} ${plural(spare.evidence.length, 'column')} not read`,
    }
  }
  if (mine.length) {
    return { tone: 'changed', label: GAP_LABELS[mine[0].code] ?? 'Changed' }
  }
  // Nothing wrong with it, and which question it answered depends on what it
  // was put against.
  return item.shapeBasis === 'TEMPLATE'
    ? { tone: 'clean', label: 'Unchanged' }
    : { tone: 'clean', label: 'Has the columns needed' }
}

const ARRIVAL_TONE: Record<AskState, string> = {
  RECEIVED: 'bg-brand-50 text-brand-700 ring-brand-200',
  INCOMPLETE: 'bg-brand-50 text-brand-700 ring-brand-200',
  MISSING: 'bg-rose-50 text-rose-700 ring-rose-200',
  NEEDS_REVIEW: 'bg-slate-100 text-slate-600 ring-slate-200',
  ANSWERED_IN_REPLY: 'bg-brand-50 text-brand-700 ring-brand-200',
}

/** What the arrival column says. INCOMPLETE arrived - its shortfall is the
 *  other column's answer, and saying it twice is how one fact becomes two. */
const ARRIVAL_LABEL: Record<AskState, string> = {
  RECEIVED: 'Received',
  INCOMPLETE: 'Received',
  MISSING: 'Not received',
  NEEDS_REVIEW: 'Not settled by a file',
  ANSWERED_IN_REPLY: 'Answered in writing',
}

const STRIPE: Record<string, string> = {
  MISSING: 'border-l-rose-500',
  INCOMPLETE: 'border-l-amber-400',
  NEEDS_REVIEW: 'border-l-slate-200',
  RECEIVED: 'border-l-transparent',
  ANSWERED_IN_REPLY: 'border-l-transparent',
}

const needsChasing = (item: AskedItem) => item.state === 'MISSING' || item.state === 'INCOMPLETE'

/**
 * Where an ask is recorded, in a table cell rather than a sentence.
 *
 * The API's own labels read "Read from the email you sent" and "A schedule you
 * sent to be filled in" - right for a detail line and four wrapped lines in a
 * column repeated on every row. The sentence stays, in the expanded row.
 */
const SOURCE_SHORT: Record<AskSource, string> = {
  REQUEST_ITEM: 'Evidence request',
  EMAIL: 'Email',
  TEMPLATE: 'Schedule sent',
}

function Ledger({
  caseId,
  view,
  onDrafted,
}: {
  caseId: string
  view: CompletenessView
  onDrafted: () => void
}) {
  const chase = view.asked.filter(needsChasing)
  const settled = view.asked.filter(
    (item) => item.state === 'RECEIVED' || item.state === 'ANSWERED_IN_REPLY',
  )
  const open = view.asked.filter((item) => item.state === 'NEEDS_REVIEW')

  return (
    <Panel
      title="The ask ledger"
      subtitle={
        chase.length
          ? `${chase.length} of ${view.asked.length} need something from the taxpayer. Nothing here is a finding - what each one means is yours to decide.`
          : `All ${view.asked.length} arrived in the shape they were asked for.`
      }
      action={chase.length ? <FollowUpButton caseId={caseId} count={chase.length} onDrafted={onDrafted} /> : null}
    >
      {view.asked.length ? (
        <div>
          <div className="hidden grid-cols-[minmax(0,1fr)_10rem_8rem_10rem_12rem] gap-3 border-b border-slate-200 bg-slate-50/60 px-5 py-2 text-[10px] font-semibold tracking-wider text-slate-400 uppercase lg:grid">
            <span>What we asked for</span>
            <span>Asked in</span>
            <span>Arrived</span>
            <span>Came back as</span>
            <span>Shape</span>
          </div>

          {chase.length ? <Group tone="bg-rose-500" title="Needs chasing" count={chase.length} /> : null}
          {chase.map((item) => <Row key={item.key} item={item} gaps={view.gaps} />)}

          {settled.length ? (
            <Group
              tone="bg-brand-600"
              title={chase.length ? 'Nothing to chase' : 'Everything asked for'}
              count={settled.length}
            />
          ) : null}
          {settled.map((item) => <Row key={item.key} item={item} gaps={view.gaps} />)}

          {open.length ? (
            <Group tone="bg-slate-400" title="Not settled by a document" count={open.length} />
          ) : null}
          {open.map((item) => <Row key={item.key} item={item} gaps={view.gaps} />)}
        </div>
      ) : (
        <p className="px-5 py-6 text-sm text-slate-500">
          Nothing on the record names a document. The emails were recorded, and what they ask for
          has not been confirmed yet - see the line above.
        </p>
      )}
    </Panel>
  )
}

function Group({ tone, title, count }: { tone: string; title: string; count: number }) {
  return (
    <div className="flex items-center gap-2 border-y border-slate-200 bg-slate-50/70 px-5 py-1.5">
      <span className={`inline-block size-1.5 rounded-full ${tone}`} />
      <span className="text-[11px] font-semibold text-slate-700">{title}</span>
      <span className="font-mono text-[11px] tabular-nums text-slate-400">{count}</span>
    </div>
  )
}

function Row({ item, gaps }: { item: AskedItem; gaps: CompletenessGap[] }) {
  const [open, setOpen] = useState(false)
  const shape = shapeOf(item, gaps)
  const mine = gaps.filter((gap) => gap.askKey === item.key)

  return (
    <div className={`border-b border-slate-100 border-l-2 last:border-b-0 ${STRIPE[item.state]}`}>
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen((current) => !current)}
        className="grid w-full grid-cols-1 gap-x-3 gap-y-1.5 px-5 py-3 text-left hover:bg-slate-50/70 lg:grid-cols-[minmax(0,1fr)_10rem_8rem_10rem_12rem] lg:items-center"
      >
        <span className="min-w-0">
          <span className="block text-sm text-slate-900" dir="auto">{item.what}</span>
          {/* The kind, where one was settled. Not the source - that is its own
              column, and printing it twice is how one fact becomes two. */}
          {item.documentLabel ? (
            <span className="block text-[11px] text-slate-400">{item.documentLabel}</span>
          ) : null}
          {/* The layout it was asked in. Part of this ask, not an ask of its
              own: four documents with a layout each are four things. */}
          {item.layouts.length ? (
            <span className="mt-0.5 block text-[11px] text-slate-500">
              Layout sent:{' '}
              <span className="font-mono break-words text-slate-600">{item.layouts.join(', ')}</span>
            </span>
          ) : null}
        </span>

        <span className="min-w-0 text-xs text-slate-600">
          <span className="lg:hidden">Asked in: </span>
          <span className="line-clamp-2" dir="auto">{item.origin || SOURCE_SHORT[item.source]}</span>
          {item.origin ? (
            <span className="block text-[11px] text-slate-400">{SOURCE_SHORT[item.source]}</span>
          ) : null}
        </span>

        <span>
          <Chip label={ARRIVAL_LABEL[item.state]} tone={ARRIVAL_TONE[item.state]} />
        </span>

        <span className="min-w-0 text-xs">
          {item.answeredBy.length ? (
            item.answeredBy.map((name) => (
              <span key={name} className="block font-mono text-[11px] break-words text-slate-600">
                {name}
              </span>
            ))
          ) : (
            <span className="text-slate-400">Nothing</span>
          )}
        </span>

        <span>
          {shape.tone === 'none' ? (
            <span className="text-xs text-slate-400">-</span>
          ) : (
            <Chip label={shape.label} tone={SHAPE_TONE[shape.tone]} />
          )}
        </span>
      </button>

      {open ? (
        <div className="border-t border-dashed border-slate-200 bg-slate-50/50 px-5 py-3.5">
          <dl className="grid gap-x-4 gap-y-1.5 text-xs sm:grid-cols-[9rem_1fr]">
            <dt className="text-slate-400">Asked for on</dt>
            <dd className="text-slate-700" dir="auto">
              {item.origin || 'the record'}
              <span className="block text-slate-400">{item.sourceLabel}</span>
            </dd>

            {item.quote ? (
              <>
                <dt className="text-slate-400">Read from</dt>
                <dd>
                  <blockquote dir="auto" className="border-l-2 border-slate-200 pl-3 text-slate-500 italic">
                    {item.quote}
                  </blockquote>
                </dd>
              </>
            ) : null}

            <dt className="text-slate-400">Shape</dt>
            <dd className="text-slate-700">{shapeBasisText(item)}</dd>
          </dl>

          {mine.length ? (
            <ul className="mt-3 space-y-2">
              {mine.map((gap, index) => (
                <li key={`${gap.code}:${index}`} className="rounded-lg border border-slate-200 bg-white px-3 py-2">
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <p className="text-xs font-medium text-slate-800" dir="auto">{gap.headline}</p>
                    <Chip label={GAP_LABELS[gap.code] ?? gap.code} tone="bg-slate-100 text-slate-600 ring-slate-200" />
                  </div>
                  <p className="mt-1 text-[11px] text-slate-500" dir="auto">{gap.detail}</p>
                  {gap.code === 'OWN_LAYOUT' && gap.evidence.length ? (
                    <ColumnPairs entries={gap.evidence} />
                  ) : gap.evidence.length ? (
                    <ul className="mt-1.5 flex flex-wrap gap-1.5">
                      {gap.evidence.map((entry, position) => (
                        <li
                          key={`${entry}:${position}`}
                          dir="auto"
                          className="rounded bg-slate-50 px-1.5 py-0.5 font-mono text-[11px] text-slate-600"
                        >
                          {entry}
                        </li>
                      ))}
                    </ul>
                  ) : null}
                </li>
              ))}
            </ul>
          ) : null}

          {item.replies.length ? (
            <div className="mt-3">
              <p className="text-[11px] font-medium text-slate-500">What the taxpayer said about this</p>
              {item.replies.map((answer, index) => (
                <ReplyLine key={index} {...answer} />
              ))}
            </div>
          ) : null}
        </div>
      ) : null}
    </div>
  )
}

/**
 * Which column of the schedule was found as which column of what came back.
 *
 * Two columns rather than "ours → theirs" in one chip: the headings are as
 * often Arabic as English, and a right-to-left heading on either side of an
 * arrow lays the pair out backwards - the arrow then points from their column
 * to ours. Each heading is isolated in its own cell and keeps its own
 * direction; the order of the pair is the table's, not the text's.
 */
function ColumnPairs({ entries }: { entries: string[] }) {
  const pairs = entries.map((entry) => {
    const [sent, ...back] = entry.split(' → ')
    return { sent, back: back.join(' → ') }
  })
  return (
    <div className="mt-2 overflow-x-auto">
      <table className="text-[11px]" dir="ltr">
        <thead>
          <tr className="text-left text-[10px] tracking-wide text-slate-400 uppercase">
            <th className="py-0.5 pr-3 font-medium">On the schedule we sent</th>
            <th className="px-1 py-0.5 font-medium" aria-hidden="true" />
            <th className="py-0.5 pl-1 font-medium">Found in what came back as</th>
          </tr>
        </thead>
        <tbody>
          {pairs.map(({ sent, back }, index) => (
            <tr key={`${sent}:${index}`} className="border-t border-slate-100">
              <td className="py-0.5 pr-3 font-mono text-slate-700">
                <bdi>{sent}</bdi>
              </td>
              <td className="px-1 py-0.5 text-slate-400" aria-hidden="true">→</td>
              <td className="py-0.5 pl-1 font-mono text-slate-700">
                <bdi>{back}</bdi>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

/**
 * What the shape column was measured against, in a sentence.
 *
 * The basis is part of the answer. This used to say "compared against the
 * blank schedule that went out" for every row that was compared at all,
 * including the ones measured only against the columns the analysis reads -
 * the weaker claim, printed as the stronger.
 */
function shapeBasisText(item: AskedItem): string {
  const layouts = item.layouts.join(', ')
  if (!item.arrived) {
    return layouts
      ? `Nothing to compare yet. It will be compared against the layout that went out with the request (${layouts}).`
      : 'Not applicable - nothing came back to compare.'
  }
  if (!item.shapeChecked) {
    return layouts
      ? `Not checked. A layout went out for this (${layouts}), and what came back could not be read as the document it is the layout of - which is not a statement that the file is unchanged.`
      : 'Not checked. No blank schedule went out for this, and the file could not be read as a kind the analysis has columns for - which is not a statement that the file is unchanged.'
  }
  if (item.shapeBasis === 'TEMPLATE') {
    return layouts
      ? `Compared against the layout that went out with the request (${layouts}), column by column.`
      : 'Compared against the blank schedule that went out.'
  }
  return 'Compared against the columns the analysis reads. No schedule went out for this, so it cannot be said to have come back as asked - only that the file can be worked with.'
}

/**
 * The chase letter, written from what the comparison actually found.
 *
 * The ledger already knows which three of eleven items have not arrived and
 * which schedule came back two columns short. Retyping that into a letter is
 * where a chase for something already received comes from. It produces a draft
 * and nothing more: the auditor edits it, approves it and sends it, on the
 * correspondence screen, as with every other letter this platform composes.
 */
function FollowUpButton({
  caseId,
  count,
  onDrafted,
}: {
  caseId: string
  count: number
  onDrafted: () => void
}) {
  const [busy, setBusy] = useState(false)
  const [done, setDone] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function draft() {
    setBusy(true); setError(null)
    try {
      await investigationApi.draftFollowUp(caseId)
      setDone(true)
      // The letter is written where every letter is written. Landing the
      // auditor on it is the whole point of the button: a draft they have to
      // go and look for is one they finish by rewriting from scratch.
      onDrafted()
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not draft the letter.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="text-right">
      <button type="button" className="btn-secondary py-1 text-xs" disabled={busy || done}
              onClick={() => void draft()}>
        {busy ? 'Drafting…' : `Ask the taxpayer for the ${count} outstanding`}
      </button>
      {error ? <p className="mt-1 text-[11px] text-rose-600">{error}</p> : null}
    </div>
  )
}

/* --------------------------------------------------------------- the folds */

/**
 * Everything that is not one of the two answers, folded away.
 *
 * It is here rather than deleted because of the rule the whole screen turns on:
 * a comparison that could read half the record finds fewer differences than one
 * that could read all of it, and a clean result means nothing without knowing
 * which. Folded, not hidden - one click, and no scrolling past it to reach the
 * answer.
 */
function Folds({ view }: { view: CompletenessView }) {
  const unasked = view.gaps.filter((gap) => gap.code === 'ARRIVED_UNASKED')
  const { basis } = view

  return (
    <div className="space-y-2">
      {unasked.length ? (
        <Fold title={`${unasked.length} ${plural(unasked.length, 'file')} arrived that ${plural(unasked.length, 'answers', 'answer')} nothing on the record`}>
          <ul className="space-y-2">
            {unasked.map((gap, index) => (
              <li key={index} className="text-xs">
                <p className="text-slate-700" dir="auto">{gap.headline}</p>
                <p className="text-slate-500" dir="auto">{gap.detail}</p>
              </li>
            ))}
          </ul>
        </Fold>
      ) : null}

      {view.unplacedReplies.length ? (
        <Fold title={`${view.unplacedReplies.length} confirmed ${plural(view.unplacedReplies.length, 'answer')} no longer matched to a row`}>
          <p className="mb-2 text-xs text-slate-500">
            You confirmed these, and the ask each pointed at has since changed - usually because the
            file arrived and its schedule folded into the document's own row. They are shown rather
            than dropped.
          </p>
          {view.unplacedReplies.map((answer, index) => <ReplyLine key={index} {...answer} />)}
        </Fold>
      ) : null}

      <Fold title="What this check could read">
        <p className="mb-3 text-xs leading-relaxed text-slate-500">
          A comparison that could read half the record finds fewer differences than one that could
          read all of it. This is that half.
        </p>
        <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
          <Count label="Emails recorded" value={basis.lettersRecorded} note={`${basis.lettersConfirmed} confirmed`} />
          <Count label="Schedules sent" value={basis.templatesSent} note={`${basis.templatesRead} opened and read`} />
          <Count label="Replies recorded" value={basis.repliesRecorded} note={`${basis.repliesConfirmed} confirmed`} />
          <Count label="Files received" value={basis.documentsReceived} note="from the taxpayer" />
        </div>
        {basis.quotesDiscarded ? (
          <p className="mt-3 text-xs text-slate-500">
            {basis.quotesDiscarded} item(s) the model returned quoted words that are not in the
            email they were read from, and were discarded rather than counted as things you asked for.
          </p>
        ) : null}
        {basis.templatesUnreadable.length ? (
          <p className="mt-2 text-xs text-amber-800">
            {basis.templatesUnreadable.length} schedule(s) could not be opened, so nothing that came
            back was compared against them: {basis.templatesUnreadable.join('; ')}.
          </p>
        ) : null}
      </Fold>

      {view.received.length ? (
        <Fold title={`${view.received.length} ${plural(view.received.length, 'file')} on the case`}>
          <ul className="flex flex-wrap gap-2">
            {view.received.map((filename) => (
              <li key={filename}>
                <Chip label={filename} tone="bg-slate-100 text-slate-700 ring-slate-200" />
              </li>
            ))}
          </ul>
        </Fold>
      ) : null}
    </div>
  )
}

/**
 * What the taxpayer told us that answers nothing we asked for.
 *
 * Open, not folded, and above the folds. A remark that the accounting system
 * changed mid-period or that a branch was sold is worth more to an auditor than
 * most of the ledger above it, and it arrived by chance rather than because
 * anybody thought to ask - which is exactly why it must not need a click.
 *
 * It settles nothing and moves nothing. There is no state on it and no action.
 */
function AlsoMentioned({ view }: { view: CompletenessView }) {
  if (view.notes.length === 0) return null
  return (
    <Panel
      title="The taxpayer also mentioned"
      subtitle="Raised in their reply, answering nothing that was asked for. Confirmed by you, and carried here because it is worth knowing."
    >
      <ul className="divide-y divide-slate-100">
        {view.notes.map((note, index) => (
          <li key={index} className="px-5 py-3">
            <p className="text-sm text-slate-900" dir="auto">{note.note}</p>
            <blockquote dir="auto" className="mt-1 border-l-2 border-slate-200 pl-3 text-xs text-slate-500 italic">
              {note.quote}
            </blockquote>
          </li>
        ))}
      </ul>
    </Panel>
  )
}

function Fold({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <details className="rounded-xl border border-slate-200 bg-white">
      <summary className="cursor-pointer px-5 py-2.5 text-xs font-medium text-slate-600">
        {title}
      </summary>
      <div className="border-t border-slate-100 px-5 py-3.5">{children}</div>
    </details>
  )
}

function Count({ label, value, note }: { label: string; value: number; note: string }) {
  return (
    <div className="rounded-lg border border-slate-200 px-3 py-2">
      <p className="text-[10px] tracking-wide text-slate-400 uppercase">{label}</p>
      <p className="mt-0.5 font-mono text-base font-semibold tabular-nums text-slate-900">{value}</p>
      <p className="text-[11px] text-slate-400">{note}</p>
    </div>
  )
}
