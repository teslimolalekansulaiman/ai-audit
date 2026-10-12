import { useEffect, useState } from 'react'
import { investigationApi } from '../../investigation/api'
import { humanise, roundPhrase, sar, sidesOf } from '../../investigation/display'
import type {
  Breakdown, HeldCause, LineComparison, MatchState, OverlapPurchase, Provisional,
  ReconPosition, Reconciliation, ReconciliationSide, ReconciliationView, Unlock,
  ImportMatching, MatchedDeclaration, MatchedPurchase, MatchingHeld,
} from '../../investigation/types'
import { AskTaxpayer } from './AskTaxpayer'
import { ChevronIcon } from '../Icons'
import { StateNotice } from '../StateNotice'
import { ExceptionLog } from './ExceptionLog'
import { Chip, Figure, Notice } from './primitives'
import { EffectiveRate, QuestionChip } from './ReconciliationFigures'
import { SplitShape } from './SplitShape'
import { Attribution, QuestionGrid, ThreeWay } from './ThreeWay'
import { Relationships } from './Relationships'

type FigureName = 'declared' | 'reconstructed' | 'explained' | 'unexplained'

/**
 * Reconciliation: what the return declares, against what the documents support.
 *
 * Ordered the way an auditor reads rather than the way the data was computed.
 * The net position comes first because it is the only figure here that is tax
 * rather than a subtotal - output overstated and input overstated by the same
 * amount is two large differences and no money, while output understated with
 * input overstated is two differences pointing the same way and is an
 * assessment. Nothing else on the screen distinguishes those two cases.
 *
 * Then each side, with the consideration and the tax on it on one panel. They
 * used to be four sibling panels, which was wrong: sales value and output VAT
 * are one reconciliation seen at two levels, and the pair says something
 * neither says alone. A base that differs while the tax agrees is a
 * classification question. A tax that differs while the base agrees is a rate
 * question. Both differing is a population question. That sentence is derived
 * in Python from which of the two differs and is printed above the figures.
 *
 * The rule exceptions sit below all of it. They are how the engine found the
 * difference; the bridges are the difference.
 */
/**
 * Two cards an auditor asked to be taken off this tab.
 *
 * Both are switches rather than deletions. Neither was wrong about its figures
 * - the net position nets correctly and the unlocks list is accurate - and the
 * objection to each was about what the screen is for rather than about whether
 * the number is right. That is the kind of decision that gets revisited, so it
 * costs one line to revisit rather than a revert.
 */
const SHOW_NET_POSITION = false
const SHOW_UNLOCKS = false

export function ReconciliationTab({
  caseId, round, view, onClassifyAccounts, onOpenQuestion, onQuestionRaised,
}: {
  caseId: string
  round: number | null
  view: ReconciliationView
  /** Where to go to settle what the trial balance accounts are for. The one
   *  blocker on this screen an auditor clears themselves, so it is the one
   *  that gets a button rather than a sentence. */
  onClassifyAccounts?: () => void
  /** Opens one Investigation question - the one a relationship's gap stands behind. */
  onOpenQuestion?: (questionId: string) => void
  /** Called once a relationship's gap is raised as a question, so the list reloads. */
  onQuestionRaised?: () => void
}) {
  const sides = view.sides ?? []

  const overview = sides.find((side) => side.side === 'OVERVIEW') ?? null
  const halves = sides.filter((side) => side.side !== 'OVERVIEW')

  /*
   * No banner of document observations here any more.
   *
   * It led this screen on the argument that a scrubbed purchase register is
   * why the input-VAT reconciliation is short of rows, and that showing a
   * difference while withholding the reason for it is the false pass the
   * engine exists to refuse. The reason is sound and the placement was not:
   * every finding on this screen already carries the limitation that explains
   * it, on the finding, through `qualifiedBy`. The banner was a second copy of
   * that sentence, hoisted above comparisons it mostly had nothing to do with,
   * and it was never chosen - it was the fallback for an observation with no
   * card, and every observation fell through to it.
   *
   * What each file *is* belongs on that file's own card. They are on the
   * validation screen now, pinned to the top of their document's section,
   * beside the checks that read it.
   */

  return (
    <div className="space-y-6">
      {sides.length === 0 ? null : (
        <div className="space-y-4">
          {/* 1 - The net tax position, withdrawn.

              It states one netted figure over the whole return, and read beside
              the sides it nets it looks like a comparison in its own right -
              which it is not. A sales difference and a purchase difference of
              the same size cancel to zero here, and the card then says the net
              tax declared is what the documents support while two populations
              underneath it disagree.

              The comparison still runs and is still stored. What is withdrawn
              is the card presenting it as an answer, and `SHOW_NET_POSITION` is
              the one line that brings it back. */}
          {SHOW_NET_POSITION && overview ? (
            <NetPosition side={overview} reading={view.netReading} caseId={caseId} round={round} />
          ) : null}

          {/* 2 and 3 - Each half of the return, same shape, so the eye
                 compares them without re-learning the screen. */}
          {halves.map((side) => (
            <Side key={side.side} caseId={caseId} round={round} side={side} />
          ))}

          {/* What this case's documents should agree with that the catalogue
              could not have written in advance - proposed, and counted once
              the auditor confirms it. */}
          <Relationships
            caseId={caseId}
            onOpenQuestion={onOpenQuestion}
            onQuestionRaised={onQuestionRaised}
          />

          {/* 4 - What one more document would open, withdrawn.

              It answers a question the auditor is not asking on this screen -
              which uploads would buy which comparisons - and it answers it at
              length, with four documents and nineteen comparison names under a
              tab whose subject is the comparisons that ran. What the screen is
              for is reading the differences in front of it.

              Withdrawn rather than deleted: `Unlocks` and the data behind it
              are intact, and `SHOW_UNLOCKS` brings it back. */}
          {SHOW_UNLOCKS ? <Unlocks unlocks={view.unlocks} /> : null}

          {/* 5 - The caveats and the rules behind the figures, kept in full
                 and folded away. */}
          <details className="overflow-hidden rounded-xl border border-slate-200 bg-slate-50/70">
            <summary className="cursor-pointer px-5 py-3.5 text-sm transition hover:bg-slate-100/70">
              <span className="font-medium text-slate-900">
                The caveats, and the rules behind these figures
              </span>
              <span className="ml-2 text-xs text-slate-500">
                {view.notices.length} standing notice(s) &middot; every cross-document check and its
                disposition
              </span>
            </summary>
            <div className="space-y-4 border-t border-slate-200 px-5 py-5">
              {view.causes.map((cause) => (
                <HeldBack key={cause.says} cause={cause} onClear={onClassifyAccounts} />
              ))}
              {view.notices.map((notice) => (
                <Notice key={notice} tone="warn">{notice}</Notice>
              ))}
              <p className="text-xs text-slate-500">
                From {roundPhrase(view.roundNumber)}. Unlike the checks below, a bridge is pinned to the
                round that built it. What an exception <em>means</em> for the audit is in
                Investigation, where the same issues carry their evidence and reasoning.
              </p>
              <ExceptionLog
                caseId={caseId}
                phase={2}
                emptyTitle="Nothing to reconcile yet"
                emptyMessage="A reconciliation needs both sides. Attach the VAT return and a register to start, then the bank statement and trial balance for the rest."
              />
            </div>
          </details>
        </div>
      )}

      {sides.length === 0 ? (
        <ExceptionLog
          caseId={caseId}
          phase={2}
          emptyTitle="Nothing to reconcile yet"
          emptyMessage="A reconciliation needs both sides. Attach the VAT return and a register to start, then the bank statement and trial balance for the rest."
        />
      ) : null}
    </div>
  )
}

/**
 * What one more document would open, by document.
 *
 * The comparisons counted here have no row anywhere above: a comparison
 * waiting on a document the case does not hold is not a failure and not a
 * result, and giving it a row of dashes among the ones that ran is how a
 * screen teaches an auditor to stop reading it.
 */
function Unlocks({ unlocks }: { unlocks: Unlock[] }) {
  if (unlocks.length === 0) return null
  return (
    <section className="overflow-hidden rounded-xl border border-slate-200 bg-white">
      <p className="border-b border-slate-100 px-5 py-2.5 text-[11px] font-semibold tracking-wide text-slate-500 uppercase">
        What one more document would open
      </p>
      <div className="divide-y divide-slate-100">
        {unlocks.map((unlock) => (
          <div
            key={unlock.document}
            className="flex flex-wrap items-center justify-between gap-3 px-5 py-2.5"
          >
            <p className="min-w-0 text-xs text-slate-600">
              <span className="font-medium text-slate-800">{unlock.label}</span>
              <span className="text-slate-400">
                {' '}
                - opens {unlock.count} comparison{unlock.count === 1 ? '' : 's'}:{' '}
                {unlock.titles.join(' · ')}
              </span>
            </p>
          </div>
        ))}
      </div>
    </section>
  )
}

/**
 * One reason several comparisons could not be drawn, stated once.
 *
 * Grouped by cause rather than listed per comparison, for the same reason the
 * consolidation layer groups findings: six identical rows hide whatever is not
 * identical, and the auditor has one thing to do about all six.
 */
function HeldBack({ cause, onClear }: { cause: HeldCause; onClear?: () => void }) {
  return (
    <div className="rounded-lg border border-violet-200 bg-violet-50/50 px-4 py-3">
      <p className="text-xs font-semibold text-slate-900">
        {cause.titles.length} comparison{cause.titles.length === 1 ? '' : 's'} could not be drawn,
        for one reason
      </p>
      <p className="mt-0.5 text-xs leading-relaxed text-slate-700">{cause.says}</p>
      <ul className="mt-2 space-y-0.5">
        {cause.titles.map((title) => (
          <li key={title} className="text-[11px] text-slate-500">
            {title}
          </li>
        ))}
      </ul>
      {cause.clearable ? (
        <div className="mt-2 flex flex-wrap items-center gap-3">
          {onClear ? (
            <button
              type="button"
              onClick={onClear}
              className="rounded-lg px-3 py-1.5 text-xs font-semibold text-brand-700 ring-1 ring-brand-200 ring-inset transition hover:bg-brand-50"
            >
              Classify the accounts
            </button>
          ) : null}
          <span className="text-[11px] text-violet-800">
            The auditor settles this - nothing is asked of the taxpayer.
          </span>
        </div>
      ) : (
        // Never a button, and never a letter. A request sent because the
        // engine is short of an analysis arrives as a question the taxpayer
        // cannot answer, and it costs a round.
        <p className="mt-2 text-[11px] text-violet-800">
          Neither a request nor a confirmation clears this. It is ours to build.
        </p>
      )}
    </div>
  )
}

/**
 * The net position, and the sentence that says which way it points.
 *
 * Given its own shape rather than being the first of three identical panels:
 * it is the only figure on the screen that is tax rather than a subtotal, and
 * the only one an assessment is written from.
 */
function NetPosition({ side, reading, caseId, round }: {
  side: ReconciliationSide
  reading: string
  caseId: string
  round: number | null
}) {
  const gap = side.verdict.taxGap === null ? null : Number(side.verdict.taxGap)
  const settled = gap !== null && Math.abs(gap) < 1

  return (
    <section
      className={`overflow-hidden rounded-xl border bg-white ${
        settled ? 'border-slate-300' : 'border-rose-300'
      }`}
    >
      <header className="flex flex-wrap items-start justify-between gap-4 px-5 py-4">
        <div className="min-w-0">
          <p className="text-[11px] font-semibold tracking-wider text-slate-400 uppercase">
            {side.label}
          </p>
          <p className="mt-1 max-w-3xl text-base leading-snug font-semibold text-slate-900">
            {reading || side.reading}
          </p>
        </div>
        {gap === null ? null : (
          <span className="shrink-0 text-right">
            <Figure
              value={sar(String(Math.abs(gap)))}
              className={`text-xl ${settled ? 'text-slate-700' : 'text-rose-700'}`}
            />
            <span className="block text-[11px] text-slate-400">net tax difference</span>
          </span>
        )}
      </header>

      <Levels caseId={caseId} round={round} side={side} />
    </section>
  )
}

/** One half of the return: the consideration, and the tax charged on it. */
export function Side({ caseId, round, side }: {
  caseId: string
  round: number | null
  side: ReconciliationSide
}) {
  const gap = side.unexplainedVat === null ? null : Number(side.unexplainedVat)
  const settled = gap !== null && Math.abs(gap) < 1
  const isOverview = side.side === 'OVERVIEW'
  // Residuals anywhere on the side, not only the headline's. A headline that
  // agrees says nothing about the rest: case 7's purchases were headed
  // "Reconciles" twice above two reverse-charge residuals.
  const open = side.residuals ?? 0

  return (
    <section
      className={`overflow-hidden rounded-xl border ${
        isOverview ? 'border-slate-300 bg-white shadow-sm' : 'border-slate-200 bg-white'
      }`}
    >
      <header
        className={`flex flex-wrap items-start justify-between gap-3 px-5 py-4 ${
          isOverview ? 'bg-slate-50' : ''
        }`}
      >
        <div className="min-w-0">
          <h3 className={`font-semibold text-slate-900 ${isOverview ? 'text-base' : 'text-sm'}`}>
            {side.label}
          </h3>
          <p className="mt-1 max-w-3xl text-xs leading-relaxed text-slate-600">{side.reading}</p>
        </div>
        <div className="flex shrink-0 flex-wrap items-center gap-2">
          {/* A question only. That the headline reconciles is the pill
              beside it, and the two said "Reconciles" twice. */}
          {side.verdict.question === 'RECONCILED' ? null : (
            <QuestionChip question={side.verdict.question} />
          )}
          {(gap === null || settled) && open > 0 ? (
            <span className="inline-flex items-center rounded-full bg-rose-50 px-3 py-1 text-xs font-medium text-rose-700 ring-1 ring-rose-200 ring-inset">
              {open === 1 ? '1 residual to account for' : `${open} residuals to account for`}
            </span>
          ) : gap === null ? null : (
            <span
              className={`inline-flex items-center rounded-full px-3 py-1 text-xs font-medium ring-1 ring-inset ${
                settled
                  ? 'bg-brand-50 text-brand-700 ring-brand-200'
                  : 'bg-rose-50 text-rose-700 ring-rose-200'
              }`}
            >
              {/* A magnitude, the way the net position states it. Which way
                  it points is in the reading beside it and in the signed
                  figure on the level below, and "SAR -27,000.00 difference"
                  reads as a negative difference rather than as a direction. */}
              {settled ? 'Reconciles' : `SAR ${sar(Math.abs(gap ?? 0))} difference`}
            </span>
          )}
        </div>
      </header>

      {/* Two identical rates say the gap is whole transactions rather than
          mispriced tax, which is a different question to ask the taxpayer. */}
      <div className="px-5 pb-3">
        <EffectiveRate side={side} />
      </div>

      {/* Every closed loop of sources this side makes. A missing source is a
          dashed point and a dashed edge, never an absence: a comparison an
          auditor cannot see missing is a clean result they have no reason to
          doubt. The border makes two loops, imports and exports, and they are
          separate pictures rather than one picture drawn twice. */}
      {side.triangles.map((shape, index) => (
        <div key={shape.key} className="border-t border-slate-100 px-5 py-4">
          {side.triangles.length > 1 ? (
            <p className="mb-2 text-[11px] font-semibold tracking-wide text-slate-500 uppercase">
              {shape.label}
            </p>
          ) : null}
          <div className="flex flex-wrap items-start justify-between gap-6">
            <ThreeWay triangle={shape} side={side} />
            {index === 0 ? <QuestionGrid question={side.verdict.question} /> : null}
          </div>
          {/* The register against the invoices, line by line. Drawn only where
              both are attached, which is the same condition that lets the third
              edge of that loop exist at all. */}
          {shape.lines ? (
            <div className="mt-2">
              <LineComparisonPanel comparison={shape.lines} />
            </div>
          ) : null}
        </div>
      ))}

      {/* Forks, where one document divides into parts that each answer to a
          different part of another. Drawn apart from the loops above because
          the question is not "which of three sources is wrong" but "is this
          value in the right box" - and the parts adding to a fixed whole is
          what makes that question askable at all. */}
      {side.splits.map((fork) => (
        <div key={fork.key} className="border-t border-slate-100 px-5 py-4">
          <p className="mb-2 text-[11px] font-semibold tracking-wide text-slate-500 uppercase">
            {fork.label}
          </p>
          <SplitShape split={fork} />
        </div>
      ))}

      {/* What accounts for the difference, tested against the rows rather than
          asserted: one invoice and four hundred variances are the same number
          and different audits. */}
      {side.attribution ? (
        <div className="px-5 pb-4">
          <Attribution side={side} />
        </div>
      ) : null}

      <Levels caseId={caseId} round={round} side={side} />
    </section>
  )
}

/**
 * A side's comparisons, with the ones that agree folded away when there are
 * enough of them to bury the ones that do not.
 *
 * The books can carry seven. Seven rows of four figures is a wall, and the two
 * that left a residual are somewhere inside it - which is the same failure the
 * consolidation layer exists to prevent one screen along. Nothing is hidden
 * that needs looking at: a residual, a held comparison and one that could not
 * be drawn all stay open, and the count of what was folded is on the control
 * that unfolds it.
 */
function Levels({ caseId, round, side }: {
  caseId: string
  round: number | null
  side: ReconciliationSide
}) {
  const [showAll, setShowAll] = useState(false)

  // An overlap is never folded away, whatever its size: the same purchase on
  // two files is the finding, and a small one is still one.
  const quiet = side.entries.filter(
    (entry) =>
      entry.unexplained !== null &&
      Math.abs(Number(entry.unexplained)) < 1 &&
      entry.status !== 'OVERLAPPING',
  )
  const fold = !showAll && side.entries.length > 3 && quiet.length > 1
  const shown = fold ? side.entries.filter((entry) => !quiet.includes(entry)) : side.entries

  return (
    <div className="divide-y divide-slate-100 border-t border-slate-200">
      {shown.map((entry) => (
        <Level key={entry.kind} caseId={caseId} round={round} entry={entry} />
      ))}
      {fold ? (
        <button
          type="button"
          onClick={() => setShowAll(true)}
          className="w-full px-5 py-2.5 text-left text-xs text-brand-700 transition hover:bg-slate-50"
        >
          Show the {quiet.length} comparisons on this side that agree
        </button>
      ) : null}
    </div>
  )
}

/** How a pairing reads at a glance. Ambiguity is the one that stops the eye. */
const PAIRING_TONE: Record<MatchState, string> = {
  AMBIGUOUS: 'bg-violet-50 text-violet-700 ring-violet-200',
  MATCHED: 'bg-amber-50 text-amber-800 ring-amber-200',
  ONLY_LEFT: 'bg-rose-50 text-rose-700 ring-rose-200',
  ONLY_RIGHT: 'bg-sky-50 text-sky-700 ring-sky-200',
}

const PAIRING_LABEL: Record<MatchState, string> = {
  AMBIGUOUS: 'Ambiguous',
  MATCHED: 'Differs',
  ONLY_LEFT: 'Booked only',
  ONLY_RIGHT: 'Cleared only',
}

/**
 * The register against the invoices, one transaction at a time.
 *
 * The legs above answer how much. This answers which, and the two fail
 * differently: two populations can agree to the riyal while describing
 * different documents, and only this says so.
 *
 * Only the pairings worth attention are listed - everything except the matched
 * lines that agreed. A screen listing two thousand agreements hides the six
 * that did not, and the six are the audit.
 */
function LineComparisonPanel({ comparison }: { comparison: LineComparison | null }) {
  const [open, setOpen] = useState(false)
  if (!comparison) return null

  const counts: [string, number][] = [
    ['matched', comparison.matched],
    ['differing', comparison.differing],
    ['booked but not cleared', comparison.onlyLeft],
    ['cleared but not booked', comparison.onlyRight],
    ['ambiguous', comparison.ambiguous],
  ]

  return (
    <div className="mt-3 rounded-lg border border-slate-200 bg-white px-4 py-3">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h5 className="text-[11px] font-semibold tracking-wide text-slate-600 uppercase">
          Transaction by transaction
        </h5>
        <span className="text-[11px] text-slate-500">
          {counts.filter(([, n]) => n > 0).map(([label, n]) => `${n} ${label}`).join(' · ')}
        </span>
      </div>
      <p className="mt-1 max-w-3xl text-xs leading-relaxed text-slate-600">{comparison.reading}</p>

      {comparison.pairs.length > 0 ? (
        <>
          <button
            type="button"
            onClick={() => setOpen((value) => !value)}
            className="mt-2 flex items-center gap-1.5 text-xs text-brand-700 hover:underline"
          >
            <ChevronIcon className={`h-3.5 w-3.5 transition ${open ? '' : '-rotate-90'}`} />
            {open ? 'Hide' : 'Show'} the {comparison.pairs.length} that need looking at
          </button>
          {open ? (
            <div className="mt-2 overflow-x-auto rounded-lg border border-slate-200">
              <table className="w-full min-w-[560px] text-left text-xs">
                <thead className="bg-slate-50 text-[10px] tracking-wide text-slate-500 uppercase">
                  <tr>
                    <th className="px-3 py-1.5 font-medium">Reference</th>
                    <th className="px-3 py-1.5 font-medium">State</th>
                    <th className="px-3 py-1.5 font-medium">What differs</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {comparison.pairs.map((pair, index) => (
                    <tr key={`${pair.reference}-${index}`}>
                      <td className="px-3 py-1.5 align-top font-mono text-[11px] text-slate-700">
                        {pair.reference}
                        {pair.keyFields.length > 1 ? (
                          <span className="ml-1 text-[10px] text-slate-400" title="The reference alone did not identify one line; the amount separated them.">
                            +amount
                          </span>
                        ) : null}
                      </td>
                      <td className="px-3 py-1.5 align-top">
                        <Chip label={PAIRING_LABEL[pair.state]} tone={PAIRING_TONE[pair.state]} />
                      </td>
                      <td className="px-3 py-1.5 align-top text-slate-600">
                        {pair.reason ? (
                          <span className="text-violet-800">{pair.reason}</span>
                        ) : pair.differences.length > 0 ? (
                          <ul className="space-y-0.5">
                            {pair.differences.map((difference) => (
                              <li key={difference.field}>
                                {difference.label}:{' '}
                                <span className="font-mono text-[11px]">{difference.left}</span>
                                {' vs '}
                                <span className="font-mono text-[11px]">{difference.right}</span>
                              </li>
                            ))}
                          </ul>
                        ) : (
                          <span className="text-slate-400">-</span>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : null}
        </>
      ) : null}
    </div>
  )
}

/**
 * What a level measures, above its four figures.
 *
 * "Consideration" is the law's word for the money a supply is made for, and it
 * was chosen so the screen matched the wording of the return. It does not
 * survive contact with the pair it labels: an auditor reading two rows needs to
 * know at a glance which is the money and which is the tax on it, and one of
 * them being called "consideration" is exactly what stops that being obvious.
 */
const MEASURE_LABELS: Record<string, string> = {
  tax: 'VAT', base: 'Amount', movement: 'Movement',
}

/**
 * One level of a side - the amount, the VAT on it, or a movement.
 *
 * Four figures across, in the order the reconciliation is argued: what was
 * declared, what the documents reconstruct, how much of the gap has a known
 * cause, and what is left. The last is the only one that is a question.
 *
 * The third of those was missing for a long time while the grid was already
 * four columns wide, which meant the rose treatment written for the residual
 * keyed off a column that did not exist and never fired. It matters more now
 * than it did: input tax reading 484,568 declared against 480,750 rebuilt is a
 * 3,818 difference until the 30,818 of import VAT is on the screen, and then
 * it is a 27,000 question pointing the other way.
 */
/**
 * What this comparison would conclude if a round ran now.
 *
 * A confirmed reading does not reach a finding until a round runs. That is
 * right - the round is the record, and a figure nobody can point at a round for
 * is a figure nobody can cite. It also means an auditor who works through
 * sixty-seven descriptions, agrees every one and opens this screen sees the
 * numbers they saw an hour ago, with nothing saying why. The conclusion they
 * draw is that the platform discarded the work.
 *
 * So the difference is shown, and shown as what it is. Every word here works to
 * keep it from reading as a result: it says "would", it names the round as the
 * thing that has not happened yet, and it says how many decisions are behind
 * it. A provisional figure mistaken for a finding is worse than no figure,
 * because an auditor cannot cite it and nobody can reproduce it.
 */
function WouldBecome({ would }: { would: Provisional }) {
  const agreed = would.readingsSince === 1 ? '1 reading' : `${would.readingsSince} readings`
  // A comparison whose conclusion the next round would withhold is not a
  // figure to act on, so it does not get the sentence that names one. "This
  // becomes SAR 368,543,500 (not comparable)" reads as a result and is the
  // opposite of one: the figures stand and the answer turns on something
  // nobody has established, which is a different instruction to the reader.
  const withheld = would.status === 'NOT_COMPARABLE'
  return (
    <div className="border-t border-dashed border-violet-200 bg-violet-50/50 px-5 py-2.5">
      <p className="text-[11px] leading-relaxed text-violet-900">
        <span className="font-semibold">Not yet run.</span>{' '}
        You have agreed {agreed} since this round.{' '}
        {withheld ? (
          <>
            Run a round and this <span className="font-semibold">no longer concludes</span> - the
            figures stand, and the answer turns on value nobody has placed, rather than on the{' '}
            <span className="tabular-nums">{sar(would.wasUnexplained)}</span> the round recorded.
          </>
        ) : (
          <>
            Run a round and this becomes{' '}
            <span className="font-semibold tabular-nums">{sar(would.unexplained)}</span>
            {would.status !== would.wasStatus ? ` (${humanise(would.status).toLowerCase()})` : null}
            , from <span className="tabular-nums">{sar(would.wasUnexplained)}</span>.
          </>
        )}
      </p>
      <p className="mt-0.5 text-[11px] leading-relaxed text-violet-700/80">
        Nothing above has changed and nothing has been recorded - the figures on this page are
        still what the round found.
      </p>
    </div>
  )
}

function Level({ caseId, round, entry }: {
  caseId: string
  round: number | null
  entry: Reconciliation
}) {
  const [open, setOpen] = useState<FigureName | null>(null)
  const unexplained = Number(entry.unexplained ?? 0)
  // A residual the comparison does not ask about - it fell the way ordinary
  // trading makes it fall - is shown as a figure, not as a question. The note
  // under the grid says which way it fell and why that is not one.
  const notAQuestion = entry.status === 'EXPLAINED' && entry.note !== ''
  // The same purchase on more than one file. Not a residual - nothing is short
  // of anything - so the figures are named for what they are and the last one
  // is a question rather than a shortfall, in a tone that is not the residual's.
  const overlap = entry.status === 'OVERLAPPING'
  const reconciled = !overlap && (Math.abs(unexplained) < 1 || notAQuestion)

  // A comparison with no figures is not a level. It is a statement about why
  // there are no figures, and four columns of dashes would dress an absence up
  // as a result.
  if (entry.unexplained === null) return <Undrawn entry={entry} />

  // Headed by the documents where the pair is not a declaration and a
  // reconstruction: a trial balance figure headed "Declared" called the books
  // a declaration.
  const [first, second] = sidesOf(entry)
  const steps: { name: FigureName; label: string; value: string | null; source: string }[] = [
    {
      name: 'declared',
      label: overlap ? 'As filed' : first,
      value: entry.declared,
      source: entry.declaredSource,
    },
    {
      name: 'reconstructed',
      label: overlap ? 'Each purchase once' : second,
      value: entry.reconstructed,
      source: entry.reconstructedSource,
    },
    {
      name: 'explained',
      label: 'Explained',
      value: entry.explained,
      source: entry.items.length
        ? `${entry.items.length} item(s) with a known cause`
        : 'Nothing structural accounts for it',
    },
    {
      name: 'unexplained',
      // A difference the comparison does not ask about is a figure, and named
      // as one. "Unexplained - what is left to account for" above a note saying
      // it is not a question read as 184.8m to account for.
      label: overlap ? 'On more than one file' : notAQuestion ? 'Difference' : 'Unexplained',
      value: entry.unexplained,
      source: overlap
        ? 'Which of the four readings it is, is not established'
        : notAQuestion
          ? 'Not a question in this direction - see below'
          : 'What is left to account for',
    },
  ]
  const last = steps.length - 1

  return (
    <div>
      <div className="flex flex-wrap items-center gap-2 px-5 pt-3">
        <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-medium tracking-wide text-slate-600 uppercase">
          {MEASURE_LABELS[entry.measures] ?? 'Amount'}
        </span>
        <span className="text-xs font-medium text-slate-700">{entry.label}</span>
      </div>

      <div className="mt-2 grid gap-px bg-slate-100 sm:grid-cols-4">
        {steps.map((step, index) => {
          const isOpen = open === step.name
          const residual = index === last && !reconciled
          return (
            <button
              key={step.label}
              type="button"
              onClick={() => setOpen(isOpen ? null : step.name)}
              aria-expanded={isOpen}
              className={`px-5 py-3 text-left transition ${
                residual
                  ? overlap
                    ? 'bg-amber-50/60 hover:bg-amber-50'
                    : 'bg-rose-50/60 hover:bg-rose-50'
                  : 'bg-white hover:bg-slate-50'
              } ${isOpen ? 'ring-brand-400 ring-2 ring-inset' : ''}`}
            >
              <p className="flex items-center gap-1 text-[11px] tracking-wide text-slate-500 uppercase">
                {step.label}
                <ChevronIcon
                  className={`h-3 w-3 text-slate-400 transition ${isOpen ? 'rotate-90' : ''}`}
                />
              </p>
              <p className="mt-1">
                <Figure
                  value={sar(step.value)}
                  className={
                    residual
                      ? `text-base font-semibold ${overlap ? 'text-amber-800' : 'text-rose-700'}`
                      : 'text-base'
                  }
                />
              </p>
              <p className="mt-1 text-[11px] leading-snug text-slate-400">{step.source}</p>
            </button>
          )
        })}
      </div>

      {hasPosition(entry.position) ? <Position position={entry.position} /> : null}

      <ImportMatchingDetail entry={entry} />

      <Band entry={entry} />

      {notAQuestion ? (
        <p className="border-t border-slate-100 bg-slate-50/60 px-5 py-2.5 text-xs leading-relaxed text-slate-600">
          <span className="font-medium text-slate-700">Not a question in this direction.</span>{' '}
          {entry.note}
        </p>
      ) : null}

      {/* What the next round would make of it, where that differs. Above the
          guidance, because an auditor who has just agreed a pile of readings
          is looking for the effect of that, not for what the figure means. */}
      {entry.wouldBecome ? <WouldBecome would={entry.wouldBecome} /> : null}

      {/* The catalogue's reading sits behind the one figure that is a question.
          The other three are amounts; this one is the thing to do something
          about, and the moment an auditor needs to know what it means is the
          moment they are looking at it. */}
      {open === 'unexplained' ? <Guidance entry={entry} /> : null}

      {open ? (
        // Keyed so a different figure mounts a fresh panel rather than clearing
        // the previous one's state on the way in - which would flash the old
        // number under the new heading.
        <BreakdownPanel
          key={`${entry.kind}:${open}:${round ?? 'latest'}`}
          caseId={caseId}
          round={round}
          kind={entry.kind}
          figure={open}
        />
      ) : null}

      {entry.items.length > 0 ? (
        <div className="bg-slate-50/60 px-5 py-3">
          <p className="text-xs font-medium text-slate-700">
            What accounts for part of this difference
          </p>
          <ul className="mt-2 space-y-1.5">
            {entry.items.map((item, index) => (
              <li key={index} className="flex flex-wrap items-center justify-between gap-2 text-xs">
                <span className="text-slate-600">
                  <span className="rounded bg-white px-1.5 py-0.5 text-[10px] font-medium text-slate-600 ring-1 ring-slate-200 ring-inset">
                    {humanise(item.category)}
                  </span>{' '}
                  {item.label}
                </span>
                <span className="flex items-center gap-3">
                  <span className="text-[10px] text-slate-400">
                    {item.classifiedBy === 'SYSTEM_PROPOSED'
                      ? 'proposed by the engine'
                      : 'confirmed by the auditor'}
                  </span>
                  <Figure value={sar(item.amount)} className="text-xs" />
                </span>
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      {/* What the comparison read that nobody settled, where it read any.
          Beside the residual rather than on a banner of its own, because it is
          a property of this figure: move one account out of revenue and the
          difference may not be a difference. */}
      {entry.restedOn.length > 0 ? (
        <div className="mt-3 rounded-r border-l-[3px] border-slate-300 bg-slate-50 px-4 py-3">
          <p className="text-[10.5px] font-semibold tracking-wider text-slate-500 uppercase">
            What this rested on
          </p>
          {entry.restedOn.map((why, index) => (
            <p key={index} className="mt-1 text-[12px] leading-relaxed text-slate-600">
              {why}
            </p>
          ))}
          <p className="mt-2 text-[11px] leading-relaxed text-slate-500">
            Settle those and this concludes on figures you have agreed; until then the difference
            could move either way.
          </p>
        </div>
      ) : null}

      {/* A difference the file cannot close is one the taxpayer may be able to
          explain, and until now this screen could state the residual and offer
          nothing to do about it. The ask joins the case's one pending request
          rather than starting a letter of its own. Only where there is
          something to ask: a comparison that agrees, or whose difference fell
          the way it says is not a question, was offering to write to the
          taxpayer about nothing. */}
      {!reconciled ? (
        <div className="mt-3 border-t border-slate-200 pt-3">
          <AskTaxpayer
            caseId={caseId}
            /* The label alone. It used to lead with `entry.kind`, which is this
               platform's own enum - so a request about revenue in the books went
               out opening "BOOKS_REVENUE - ", a word that means nothing to the
               person being asked and tells them only that it was generated. */
            subject={entry.label}
            /* The comparison's own key, sent so the request cites the articles
               its catalogue records - and only sent, never printed. */
            checkCode={entry.kind}
            /* Which accounts the comparison was drawn from, so the request names
               them instead of leaving the taxpayer to work out which four of
               their revenue accounts this is about. */
            references={entry.references}
            /* The catalogue's own words on what would settle it - the same text
               the panel prints under "If it stays open, ask for". Without it the
               draft had the comparison's name and nothing on what to ask. */
            remediation={entry.guidance.requestIfUnresolved}
            unsettled={entry.restedOn.length > 0}
          />
        </div>
      ) : null}
    </div>
  )
}

/**
 * A comparison that has no figures, which is a different thing from a
 * comparison whose figures are zero.
 *
 * It keeps its place inside the side it belongs to rather than being moved to
 * a list of its own, because what it was going to say something about is the
 * point. The reason is stated in full: a check that did not look must never
 * read as a check that passed, and a card carrying four silent comparisons is
 * exactly how that happens.
 */
function hasPosition(position: Reconciliation['position']): position is ReconPosition {
  const rows = (position as Partial<ReconPosition>).rows
  return Array.isArray(rows) && rows.length > 0
}

/** What each source put into the reconstructed side, side by side. Never a
 *  second comparison: the four figures above are the comparison, and these
 *  only say how one of them was built. */
function Position({ position }: { position: ReconPosition }) {
  const shows = (key: 'lines' | 'base' | 'rate' | 'tax') =>
    position.rows.some((row) => row[key] !== undefined && row[key] !== '')
  const columns = (['lines', 'base', 'rate', 'tax'] as const).filter(shows)
  const purchases = position.counts === 'purchases'
  const declarations = position.counts === 'declarations'
  const headings = {
    lines: purchases ? 'Purchases' : declarations ? 'Declarations' : 'Lines',
    base: declarations ? 'Value' : 'Base',
    rate: 'Rate',
    tax: declarations ? 'VAT on them' : 'Tax',
  }
  return (
    <div className="border-t border-slate-100 px-5 py-3">
      <p className="text-xs font-medium text-slate-700">{position.title}</p>
      <div className="mt-2 overflow-x-auto">
        <table className="w-full text-xs">
          <thead>
            <tr className="text-left text-[11px] tracking-wide text-slate-500 uppercase">
              <th className="py-1 pr-3 font-normal">
                {purchases ? 'Where' : declarations ? 'How it was found' : 'Source'}
              </th>
              {columns.map((column) => (
                <th key={column} className="py-1 pr-3 text-right font-normal">
                  {headings[column]}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {position.rows.map((row, index) => (
              <tr key={index} className="border-t border-slate-100">
                <td className="py-1.5 pr-3 text-slate-700">{row.label}</td>
                {columns.map((column) => (
                  <td key={column} className="py-1.5 pr-3 text-right tabular-nums text-slate-700">
                    {column === 'base' || column === 'tax'
                      ? row[column] ? <Figure value={sar(row[column] ?? null)} className="text-xs" /> : '-'
                      : (row[column] ?? '-')}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {/* What the rows say together, where arithmetic alone says it: the box is
          one of its sources to the riyal, so the other is what it leaves out. */}
      {position.reading ? (
        <p className="mt-2 text-xs leading-relaxed text-slate-700">{position.reading}</p>
      ) : null}
      {position.purchases?.length ? (
        <OverlapPurchases purchases={position.purchases} more={position.more ?? 0} />
      ) : null}
    </div>
  )
}

/**
 * The purchases found on more than one file, largest first.
 *
 * What each file says about the purchase, side by side - the amount it states
 * and the treatment it gives - because which of the four readings an overlap
 * is turns on exactly that, and nothing here chooses one.
 */
function OverlapPurchases({ purchases, more }: { purchases: OverlapPurchase[]; more: number }) {
  return (
    <div className="mt-3">
      <p className="text-[11px] tracking-wide text-slate-500 uppercase">Largest of them</p>
      <ul className="mt-1 divide-y divide-slate-100">
        {purchases.map((purchase, index) => (
          <li key={index} className="py-2">
            <div className="flex flex-wrap items-baseline justify-between gap-2 text-xs">
              <span className="min-w-0 font-medium text-slate-700">
                {purchase.supplier || 'Supplier not named'}{' '}
                <span className="font-normal text-slate-500">{purchase.references.join(', ')}</span>
              </span>
              <span className="flex items-center gap-2">
                {purchase.treatmentsDiffer ? (
                  <span className="rounded bg-amber-50 px-1.5 py-0.5 text-[10px] font-medium text-amber-800 ring-1 ring-amber-200 ring-inset">
                    Treatments differ
                  </span>
                ) : null}
                <Figure value={sar(purchase.countedMoreThanOnce)} className="text-xs" />
              </span>
            </div>
            <ul className="mt-1 space-y-0.5 text-[11px] text-slate-500">
              {purchase.where.map((sighting, at) => (
                <li key={at} className="flex flex-wrap justify-between gap-2">
                  <span>
                    {sighting.file}: {sighting.treatment}
                  </span>
                  <span className="tabular-nums">{sar(sighting.amount)}</span>
                </li>
              ))}
            </ul>
            <p className="mt-0.5 text-[11px] text-slate-400">Matched on {purchase.matchedOn}</p>
          </li>
        ))}
      </ul>
      {more > 0 ? (
        <p className="mt-1 text-[11px] text-slate-500">
          And {more} more, counted in the rows above.
        </p>
      ) : null}
    </div>
  )
}

function Undrawn({ entry }: { entry: Reconciliation }) {
  const held = entry.status === 'NOT_COMPARABLE'
  return (
    <div className="flex flex-wrap items-start justify-between gap-3 px-5 py-3">
      <div className="min-w-0">
        <div className="flex flex-wrap items-center gap-2">
          <span
            className={`rounded px-1.5 py-0.5 text-[10px] font-medium tracking-wide uppercase ${
              held ? 'bg-violet-50 text-violet-700' : 'bg-slate-100 text-slate-500'
            }`}
          >
            {held ? 'Held' : 'Not drawn'}
          </span>
          <span className="text-xs font-medium text-slate-600">{entry.label}</span>
        </div>
        <p className="mt-1 max-w-3xl text-[11px] leading-relaxed text-slate-500">
          {entry.blockedBy || 'One side of this comparison is not stated on the documents held.'}
        </p>
        <Band entry={entry} />
        <ImportMatchingDetail entry={entry} />
      </div>
      {/* Never a request. The guide is explicit: a letter sent because the
          engine is short of an analysis arrives as a question the taxpayer
          cannot answer, and it costs a round. */}
      <span className="shrink-0 text-[11px] text-slate-400">
        No document request follows from this
      </span>
    </div>
  )
}

/**
 * What the catalogue says this comparison means, opened beside the residual.
 *
 * Fixed text, the same on every case, so it can be cited in a report and
 * argued with. It sits behind the one figure that is a question rather than in
 * a reference screen of its own: the moment an auditor needs to know what a
 * residual means is the moment they are looking at one.
 */
function Guidance({ entry }: { entry: Reconciliation }) {
  const { guidance } = entry
  const settled = Math.abs(Number(entry.unexplained ?? 0)) < 1
  if (!guidance.why && !guidance.means) return null

  return (
    <div className="border-t border-slate-200 bg-slate-50/60 px-5 py-4">
      <div className="grid gap-4 lg:grid-cols-2">
        <div className="space-y-3">
          <Prose title="Why this comparison exists" body={guidance.why} />
          <Prose
            title={settled ? 'What a match here proves' : 'What a difference here means'}
            body={guidance.means}
          />
        </div>
        {settled ? null : (
          <div className="space-y-3">
            {guidance.explains.length > 0 ? (
              <div>
                <p className="text-[11px] font-semibold tracking-wide text-slate-500 uppercase">
                  What could account for it
                </p>
                <ul className="mt-1 list-disc space-y-0.5 pl-4 text-xs text-slate-600">
                  {guidance.explains.map((line) => (
                    <li key={line}>{line}</li>
                  ))}
                </ul>
              </div>
            ) : null}
            <Prose title="Next step" body={guidance.nextStep} />
            <Prose title="If it stays open, ask for" body={guidance.requestIfUnresolved} />
          </div>
        )}
      </div>

      {guidance.legal.length > 0 ? (
        <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-slate-200 pt-3">
          <span className="text-[10px] tracking-wide text-slate-500 uppercase">Basis</span>
          {guidance.legal.map((article) => (
            <span
              key={article}
              className="rounded px-1.5 py-0.5 text-[11px] text-slate-600 ring-1 ring-slate-200 ring-inset"
            >
              {article}
            </span>
          ))}
          {/* The provisions a result may engage, never a citation on a finding
              by itself: the law does not say "reconcile document A to document
              B", and an article pinned to a numerical difference would be a
              basis nobody wrote. */}
          <span className="text-[11px] text-slate-400">
            provisions this may engage, not a basis for a finding
          </span>
        </div>
      ) : null}
    </div>
  )
}

function Prose({ title, body }: { title: string; body: string }) {
  if (!body) return null
  return (
    <div>
      <p className="text-[11px] font-semibold tracking-wide text-slate-500 uppercase">{title}</p>
      <p className="mt-0.5 text-xs leading-relaxed text-slate-600">{body}</p>
    </div>
  )
}

/**
 * What one figure is made of, fetched when an auditor opens it.
 *
 * Deliberately three different shapes, because the three figures are behind in
 * three different ways and flattening that would be the lie worth avoiding. A
 * declared figure has no transactions behind it at all - the taxpayer asserted
 * a number, and the boxes are all there is to show. A reconstructed one is a
 * population, listed largest first because that is where a difference is
 * usually found. An unexplained one is a residual: nothing is behind it, and saying so
 * plainly is more use than a list of transactions that might be the cause.
 */
function BreakdownPanel({ caseId, round, kind, figure }: {
  caseId: string
  round: number | null
  kind: string
  figure: FigureName
}) {
  const [data, setData] = useState<Breakdown | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let cancelled = false
    investigationApi
      .breakdown(caseId, kind, figure, round)
      .then((value) => { if (!cancelled) setData(value) })
      .catch((cause: unknown) => {
        if (!cancelled) setError(cause instanceof Error ? cause.message : 'Could not open this figure.')
      })
    return () => { cancelled = true }
  }, [caseId, kind, figure, round])

  if (error) return <div className="px-5 py-3"><StateNotice tone="error" title="Could not open" message={error} /></div>
  if (!data) {
    return <p className="bg-slate-50/60 px-5 py-3 text-xs text-slate-500">Opening…</p>
  }

  return (
    <div className="border-t border-slate-200 bg-slate-50/60 px-5 py-4">
      <p className="max-w-4xl text-xs leading-relaxed text-slate-600">{data.basis}</p>

      {data.boxes.length > 0 ? (
        <ul className="mt-3 space-y-1.5">
          {data.boxes.map((box) => (
            <li key={box.boxCode} className="flex flex-wrap items-center justify-between gap-2 text-xs">
              <span className="text-slate-700">
                <span className="rounded bg-white px-1.5 py-0.5 text-[10px] font-medium text-slate-600 ring-1 ring-slate-200 ring-inset">
                  Box {box.boxCode}
                </span>{' '}
                {box.label}
              </span>
              <span className="flex items-center gap-4">
                <span className="text-[11px] text-slate-500">
                  net <Figure value={sar(box.amount)} className="text-[11px]" />
                </span>
                <Figure value={sar(box.vat)} className="text-xs" />
              </span>
            </li>
          ))}
        </ul>
      ) : null}

      {data.items.length > 0 ? (
        <ul className="mt-3 space-y-1.5">
          {data.items.map((item, index) => (
            <li key={index} className="flex flex-wrap items-center justify-between gap-2 text-xs">
              <span className="text-slate-700">
                <span className="rounded bg-white px-1.5 py-0.5 text-[10px] font-medium text-slate-600 ring-1 ring-slate-200 ring-inset">
                  {humanise(item.category)}
                </span>{' '}
                {item.label}
              </span>
              <span className="flex items-center gap-3">
                <span className="text-[10px] text-slate-400">{item.source}</span>
                <Figure value={sar(item.amount)} className="text-xs" />
              </span>
            </li>
          ))}
        </ul>
      ) : null}

      {data.lines.length > 0 ? (
        <div className="mt-3 overflow-x-auto">
          <table className="w-full min-w-[46rem] text-left text-xs">
            <thead className="text-[10px] tracking-wide text-slate-500 uppercase">
              <tr className="border-b border-slate-200">
                <th className="py-1.5 pr-3 font-medium">Reference</th>
                <th className="py-1.5 pr-3 font-medium">Date</th>
                <th className="py-1.5 pr-3 font-medium">Counterparty</th>
                <th className="py-1.5 pr-3 font-medium">Description</th>
                <th className="py-1.5 pr-3 text-right font-medium">Counterpart</th>
                <th className="py-1.5 text-right font-medium">Contributes</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-200/70">
              {data.lines.map((line) => (
                <tr key={line.rowId}>
                  <td className="py-1.5 pr-3 font-medium text-slate-700">{line.reference}</td>
                  <td className="py-1.5 pr-3 text-slate-500">{line.invoiceDate || '-'}</td>
                  <td className="max-w-[12rem] truncate py-1.5 pr-3 text-slate-600">
                    {line.counterparty || '-'}
                  </td>
                  <td className="max-w-[18rem] truncate py-1.5 pr-3 text-slate-500">
                    {line.description || '-'}
                  </td>
                  <td className="py-1.5 pr-3 text-right text-slate-400">
                    <Figure value={sar(line.counterpart)} className="text-xs" />
                  </td>
                  <td className="py-1.5 text-right">
                    <Figure value={sar(line.amount)} className="text-xs" />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {data.lineCount > data.lines.length ? (
            <p className="mt-2 text-[11px] text-slate-500">
              {data.lines.length} of {data.lineCount} line(s) shown. All {data.lineCount} are in the
              total of <Figure value={sar(data.lineTotal)} className="text-[11px]" />.
            </p>
          ) : null}
        </div>
      ) : null}
    </div>
  )
}


interface BandFigures {
  established?: string
  widest?: string
  nearest?: string
  unplaced?: string
}

interface AsProposed {
  comparable?: string
  comparableLines?: string
  comparableLessDeclared?: string
  unplaced?: string
  unplacedLines?: string
  wordingsNotConfirmed?: string
}

/** What a books comparison held for want of confirmed roles would put side by
 *  side on the roles as proposed. */
interface OnProposedRoles {
  declared?: string
  reconstructed?: string
  difference?: string
  declaredSource?: string
  reconstructedSource?: string
  accounts?: { reference: string; role: string }[]
  unplaced?: string
  concludes?: boolean
}

/**
 * What could not be placed, said beside the comparison and never inside it.
 *
 * Two shapes. Where the comparison concluded, the difference shown leaves the
 * unplaced value out - counting money nobody has placed as receipts is the
 * open question, not a figure - and this says what it would be counted in.
 * Where it was held for want of settled readings, this says what the readings
 * as proposed would show, labelled as resting on readings nobody has agreed.
 */
/** How each outcome of the import matching reads at a glance. */
const FOUND_TONE: Record<string, string> = {
  NO_RECORD: 'bg-rose-50 text-rose-700 ring-rose-200',
  NOT_YET: 'bg-amber-50 text-amber-800 ring-amber-200',
  NOT_TIED: 'bg-amber-50 text-amber-800 ring-amber-200',
  BY_VALUE: 'bg-emerald-50 text-emerald-700 ring-emerald-200',
  BY_REFERENCE: 'bg-emerald-50 text-emerald-700 ring-emerald-200',
}
const FOUND_SHORT: Record<string, string> = {
  NO_RECORD: 'No purchase record',
  NOT_YET: 'Not found yet',
  NOT_TIED: 'Not tied',
  BY_VALUE: 'Same value',
  BY_REFERENCE: 'By number',
}

/**
 * The import declarations, each looked for on the purchase records, and the
 * purchases from abroad nothing tied to a declaration.
 *
 * Also the note a totals comparison carries while it stands in for this: why
 * the declarations were not looked for one by one, and what the supplier
 * readings proposed would show. Draws nothing on any other comparison.
 */
function ImportMatchingDetail({ entry }: { entry: Reconciliation }) {
  const position = entry.position as Record<string, unknown>
  const matching = (position.matching ?? null) as ImportMatching | null
  const held = (position.matchingHeld ?? null) as MatchingHeld | null
  if (held) {
    return (
      <div className="border-t border-slate-100 px-5 py-3 text-xs leading-relaxed text-slate-600">
        <p>
          <span className="font-medium text-slate-700">Not matched yet.</span> {held.says} Settle the
          suppliers under Readings and run a round.
        </p>
        {held.onProposals ? (
          <p className="mt-1 rounded border border-amber-100 bg-amber-50/50 px-3 py-2 text-amber-900">
            On the supplier readings proposed and not yet agreed: {held.onProposals.reading} It rests on
            readings nobody has agreed and concludes nothing until they are.
          </p>
        ) : null}
      </div>
    )
  }
  if (!matching) return null
  const otherWay = matching.untied.length > 0
  return (
    <div className="border-t border-slate-100 px-5 py-3">
      <p className="text-xs font-medium text-slate-700">The declarations, one by one</p>
      <ul className="mt-1 divide-y divide-slate-100">
        {matching.declarations.map((declaration) => (
          <DeclarationRow key={declaration.reference} declaration={declaration} />
        ))}
      </ul>
      {matching.moreDeclarations > 0 ? (
        <p className="mt-1 text-[11px] text-slate-500">
          And {matching.moreDeclarations} more, counted in the figures above.
        </p>
      ) : null}
      {otherWay ? (
        <div className="mt-3">
          <p className="text-xs font-medium text-slate-700">
            {matching.unrecorded
              ? 'The other way: purchases from abroad with no declaration on the case'
              : 'Purchases from abroad not tied to a declaration'}
            <span className="ml-2 font-normal text-slate-500 tabular-nums">
              SAR {sar(matching.untiedValue)}
            </span>
          </p>
          <ul className="mt-1 divide-y divide-slate-100">
            {matching.untied.map((purchase) => (
              <PurchaseLine key={`${purchase.document}:${purchase.reference}`} purchase={purchase} />
            ))}
          </ul>
          {matching.moreUntied > 0 ? (
            <p className="mt-1 text-[11px] text-slate-500">And {matching.moreUntied} more.</p>
          ) : null}
        </div>
      ) : null}
      {/* Which readings this rests on. The counts are in the sentence above. */}
      <p className="mt-2 text-[11px] leading-relaxed text-slate-500">
        Looked for among the purchases from suppliers read as selling goods from abroad, on{' '}
        {matching.basis}.
      </p>
    </div>
  )
}

function DeclarationRow({ declaration }: { declaration: MatchedDeclaration }) {
  return (
    <li className="py-2">
      <div className="flex flex-wrap items-baseline justify-between gap-2 text-xs">
        <span className="flex flex-wrap items-center gap-2 text-slate-700">
          <Chip label={FOUND_SHORT[declaration.found] ?? declaration.found} tone={FOUND_TONE[declaration.found] ?? ''} title={declaration.says} />
          <span className="font-medium">Declaration {declaration.reference}</span>
          {declaration.cleared ? <span className="text-slate-500">cleared {declaration.cleared}</span> : null}
          {declaration.origins.length > 0 ? (
            <span className="text-slate-500">from {declaration.origins.join(', ')}</span>
          ) : null}
        </span>
        <span className="text-slate-600 tabular-nums">
          SAR {sar(declaration.value)}
          {declaration.valueDerived ? ' (derived from the VAT due)' : ''}
          {declaration.vatDue !== null
            ? ` · VAT ${sar(declaration.vatDue)} ${declaration.deferred ? 'deferred' : 'paid'}`
            : ''}
        </span>
      </div>
      {declaration.purchases.length > 0 ? (
        <ul className="mt-1 space-y-0.5 pl-4">
          {declaration.purchases.map((purchase) => (
            <PurchaseLine key={`${purchase.document}:${purchase.reference}`} purchase={purchase} compact />
          ))}
        </ul>
      ) : null}
    </li>
  )
}

function PurchaseLine({ purchase, compact = false }: { purchase: MatchedPurchase; compact?: boolean }) {
  return (
    <li className={`flex flex-wrap items-baseline justify-between gap-2 text-[11px] ${compact ? '' : 'py-1.5'}`}>
      <span className="text-slate-600" dir="auto">
        {purchase.supplier || 'No supplier named'} · {purchase.reference}
        {purchase.dated ? ` · ${purchase.dated}` : ''}
        {purchase.countries.length > 0 ? ` · ${purchase.countries.join(', ')}` : ''}
        <span className="text-slate-400"> · {purchase.file}</span>
      </span>
      <span className="text-slate-600 tabular-nums">
        SAR {sar(purchase.amount)}
        {purchase.currencies.length > 0 ? ` (${purchase.currencies.join(', ')})` : ''}
      </span>
    </li>
  )
}

function Band({ entry }: { entry: Reconciliation }) {
  const position = entry.position as Record<string, unknown>
  const band = (position.band ?? null) as BandFigures | null
  const proposed = (position.asProposed ?? null) as AsProposed | null
  const roles = (position.onProposedRoles ?? null) as OnProposedRoles | null
  if (roles) return <ProposedRoles roles={roles} />
  if (band && position.matching) {
    /* The import matching's own band: what is open is declarations nobody can
       yet call found or unrecorded, and saying it as money nobody could place
       would send the auditor to the wrong screen. */
    return (
      <div className="border-t border-amber-100 bg-amber-50/50 px-5 py-2.5 text-xs leading-relaxed text-amber-900">
        SAR {sar(band.unplaced ?? null)} of the declarations is not established either way - not tied to
        a purchase, or waiting on suppliers nobody has placed - so it is not counted as unrecorded.
        Counted as unrecorded, the difference would be SAR {sar(band.widest ?? null)}.
      </div>
    )
  }
  if (!band && !proposed) return null
  return (
    <div className="border-t border-amber-100 bg-amber-50/50 px-5 py-2.5 text-xs leading-relaxed text-amber-900">
      {band?.established ? (
        <p>
          SAR {sar(band.unplaced ?? null)} of the reconstructed side cannot be placed until what it
          is has been established, so the difference above leaves it out. Counted in, it would be
          SAR {sar(band.widest ?? null)} - which would treat the unplaced money as settled.
        </p>
      ) : band ? (
        <p>
          SAR {sar(band.unplaced ?? null)} cannot be placed on either side, and the answer turns on
          it: between SAR {sar(band.nearest ?? null)} and SAR {sar(band.widest ?? null)} depending on
          where it belongs.
        </p>
      ) : null}
      {proposed ? (
        <p className={band ? 'mt-1' : ''}>
          On the readings proposed and not yet confirmed ({proposed.wordingsNotConfirmed ?? '0'}{' '}
          wording(s)): SAR {sar(proposed.comparable ?? null)} of the credits would be comparable,
          SAR {sar(proposed.comparableLessDeclared ?? null)} more than declared, and SAR{' '}
          {sar(proposed.unplaced ?? null)} would stay unplaced. Settle the readings for the
          comparison to conclude on them.
        </p>
      ) : null}
    </div>
  )
}

/**
 * A books comparison held for want of confirmed roles, drawn on the proposals.
 *
 * Said as a sentence and not as the four-figure grid a drawn comparison gets,
 * because it is not one: no account it reads has been confirmed, so nothing
 * here is a difference anybody can put to a taxpayer. It is what confirming the
 * proposals would show - which is the thing an auditor deciding whether to
 * confirm them is entitled to see.
 */
function ProposedRoles({ roles }: { roles: OnProposedRoles }) {
  const accounts = roles.accounts ?? []
  const named = accounts.map((account) => `${account.reference} as ${account.role}`).join('; ')
  const difference = Number(roles.difference ?? 0)
  return (
    <div className="mt-2 rounded border border-amber-100 bg-amber-50/50 px-3 py-2 text-xs leading-relaxed text-amber-900">
      <p>
        On the roles proposed and not yet confirmed{named ? ` - ${named} -` : ''} this comparison
        would put SAR {sar(roles.declared ?? null)} against SAR {sar(roles.reconstructed ?? null)}
        {/* A distance, so a magnitude: the two figures beside it already say
            which is the larger, and a net position is negative on both. */}
        {Math.abs(difference) < 1
          ? ', and the two agree.'
          : `, SAR ${sar(Math.abs(difference))} apart.`}{' '}
        It rests on roles nobody has confirmed and concludes nothing until they are.
      </p>
      {roles.unplaced ? (
        <p className="mt-1">
          SAR {sar(roles.unplaced)} moved on accounts no proposal places
          {roles.concludes ? '' : ', and the answer turns on where it belongs'}.
        </p>
      ) : null}
      <p className="mt-1 text-[11px] text-amber-800/80">
        {roles.declaredSource} against {roles.reconstructedSource}.
      </p>
    </div>
  )
}
