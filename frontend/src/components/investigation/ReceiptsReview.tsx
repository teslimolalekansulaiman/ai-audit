/**
 * Settling what the money coming in actually is.
 *
 * The credit side of a bank statement holds transfers between the taxpayer's
 * own accounts, owner funding, loans, refunds, insurance proceeds and a good
 * deal else, and only payment for a supply is comparable with declared sales.
 * Until somebody has said which is which, comparing the two would treat every
 * loan as turnover — so the comparisons decline, and this is the screen that
 * lets them run.
 *
 * Three things make it a review rather than a chore. The reading is done once
 * per distinct wording, not per row, so a statement of four thousand lines is
 * usually a dozen decisions. Wordings settled on an earlier case for the same
 * taxpayer come back already agreed. And the whole page can be accepted in one
 * action, because the usual case is a reading that is right.
 *
 * What it will not do is decide anything by itself. A wording nobody has
 * agreed contributes to neither side of the comparison: it is carried as
 * unplaced, and the result becomes a range rather than a figure. That is why
 * the counts at the top are worth reading — they are the width of the answer.
 */

import { useCallback, useEffect, useMemo, useState } from 'react'
import { investigationApi } from '../../investigation/api'
import { sar } from '../../investigation/display'
import type { ReceiptsLastRead, ReceiptsView, ReceiptWording } from '../../investigation/types'
import { Chip, Notice, Panel } from './primitives'

/** What each answer means here, in the auditor's terms rather than the enum's. */
const LABELS: Record<string, string> = {
  ENGAGES: 'Payment for a supply',
  NOT_ENGAGED: 'Not a supply',
  EXCLUDED: 'Not a supply',
  UNCLEAR: 'Could not tell',
  '': 'Not read',
}

const TONES: Record<string, string> = {
  ENGAGES: 'bg-brand-50 text-brand-700 ring-brand-200',
  NOT_ENGAGED: 'bg-slate-100 text-slate-600 ring-slate-200',
  EXCLUDED: 'bg-slate-100 text-slate-600 ring-slate-200',
  UNCLEAR: 'bg-violet-50 text-violet-700 ring-violet-200',
  '': 'bg-amber-50 text-amber-800 ring-amber-200',
}

/** The two answers an auditor gives. "Could not tell" is what they leave. */
const CHOICES: { value: string; label: string }[] = [
  { value: 'ENGAGES', label: 'Payment for a supply' },
  { value: 'NOT_ENGAGED', label: 'Not a supply' },
  { value: 'UNCLEAR', label: 'Could not tell' },
]

/**
 * What rule 22 takes out, in the rule's own words, and the one it does not.
 *
 * "Calculate all bank deposits, excluding inter-account transfers, owners'
 * deposits, and financing, and compare them with VAT-return sales including
 * VAT." Three exclusions. Choosing one is choosing a deduction from the figure
 * the comparison rests on, so an auditor picks it rather than inheriting
 * whatever wording a reading happened to carry.
 *
 * The fourth is deliberately last and deliberately blunt. A refund or an
 * insurance payout is not payment for a supply, so it still comes out — but
 * the rule does not authorise that, and a list of headings that reads as four
 * equal options would hide the difference. Leaving it unfiled is also allowed,
 * and is what an auditor says when none of these describes the line.
 */
const EXCLUSIONS: { value: string; label: string; stated: boolean }[] = [
  { value: 'INTERNAL_TRANSFER', label: 'Inter-account transfer', stated: true },
  { value: 'OWNER_FUNDING', label: "Owner's deposit", stated: true },
  { value: 'FINANCING', label: 'Financing', stated: true },
  { value: 'OTHER_NON_SUPPLY', label: 'Something else, not a supply', stated: false },
]

export function ReceiptsReview({
  caseId,
  onSettled,
  /** Set by a host that already draws a frame and names the question - the
   *  rule card on Readings does both, and better, because it also quotes the
   *  rule and cites its article. Off by default, so the panel stands alone. */
  bare = false,
}: {
  caseId: string
  onSettled?: () => void
  bare?: boolean
}) {
  const [view, setView] = useState<ReceiptsView | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  /** Whether a reading is in flight, which is not the same as never read. */
  const [reading, setReading] = useState(false)

  const load = useCallback(
    () =>
      investigationApi.receipts(caseId)
        .then(setView)
        .catch((cause: unknown) =>
          setError(cause instanceof Error ? cause.message : 'Could not load the bank readings.'),
        ),
    [caseId],
  )

  useEffect(() => { void load() }, [load])

  // Draw first, then ask for a reading - the same split as the purchases. The
  // view used to wait on the model call, so the panel was absent for as long
  // as it took and an empty queue looked exactly like a slow one.
  useEffect(() => {
    if (view === null || view.unread === 0 || reading) return
    setReading(true)
    investigationApi.readReceipts(caseId)
      .then(setView)
      .catch(() => { /* the view carries the reason; the panel is already drawn */ })
      .finally(() => setReading(false))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [caseId, view !== null])

  const pending = useMemo(
    () => (view?.wordings ?? []).filter((row) => row.label && !row.confirmed),
    [view],
  )

  async function run(work: () => Promise<unknown>) {
    setBusy(true)
    setError(null)
    try {
      await work()
      load()
      onSettled?.()
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'That did not save.')
    } finally {
      setBusy(false)
    }
  }

  // An error is worth a line; a load in flight is not worth a heading that may
  // turn out to have nothing under it.
  if (!view) return error ? <Notice tone="warn">{error}</Notice> : null

  // Nothing to settle, so nothing to show. Not a silence: the comparisons that
  // need the credit side already say on their own screen that no statement is
  // on the case, and repeating it here as an empty panel on every case without
  // one is noise beside the questions that do need answering.
  if (view.wordings.length === 0) return null

  return (
    <Panel
      bare={bare}
      title="Money in"
      subtitle="What each deposit is, before it is compared with anything"
      action={
        pending.length > 0 ? (
          <button
            type="button"
            disabled={busy}
            onClick={() => run(() => investigationApi.confirmReceipts(caseId, pending.map((r) => r.key)))}
            className="btn-primary"
          >
            Agree all {pending.length}
          </button>
        ) : null
      }
    >
      {error ? <Notice tone="warn">{error}</Notice> : null}

      {/* The width of the answer, said before the rows. A wording nobody has
          settled is on neither side, so these two counts are what turns the
          comparison's result from a figure into a range. */}
      <div className="flex flex-wrap items-center gap-2 text-xs text-slate-500">
        <span>{view.wordings.length} distinct wording(s)</span>
        {/* One number for everything unsettled, and an account nobody has
            established counts. A wording nobody has read, one a model read and
            the auditor has not agreed, and an account that decides which side
            of the comparison a deposit falls on are three states of one thing.
            Counting only the first two put "All settled" over five unestablished
            accounts and SAR 368,543,500 that had been settled by nobody. */}
        {bare ? null : view.awaitingReview + view.unread + view.unknownAccounts.length > 0 ? (
          <Chip
            label={`${view.awaitingReview + view.unread + view.unknownAccounts.length} awaiting you`}
            tone={TONES.UNCLEAR}
          />
        ) : (
          <Chip label="All settled" tone={TONES.ENGAGES} />
        )}
        {reading ? <Chip label="reading them now" tone={TONES['']} /> : null}
      </div>

      {/* Why they are not read. "Not read" on its own covered a case nothing
          had asked about yet and one where no model exists to ask — and only
          the first of those goes away by opening this screen again. */}
      {view.unread > 0 && !reading ? <WhyUnread last={view.lastRead} /> : null}

      {view.unknownAccounts.length > 0 ? (
        <UnknownAccounts
          caseId={caseId}
          references={view.unknownAccounts}
          busy={busy}
          onAdded={() => run(async () => undefined)}
        />
      ) : null}

      <ul className="divide-y divide-slate-100">
        {view.wordings.map((row) => (
          <Wording
            key={row.key}
            row={row}
            busy={busy}
            onLabel={(label, under) =>
              run(() => investigationApi.labelReceipt(caseId, row.key, label, '', under))
            }
            onAgree={() => run(() => investigationApi.confirmReceipts(caseId, [row.key]))}
          />
        ))}
      </ul>
    </Panel>
  )
}

/**
 * The reason a wording has no reading against it.
 *
 * Three of the four things this can say are not faults, and the fourth is a
 * fault in the installation rather than in the file. What they have in common
 * is that none of them used to be said at all: the row showed "Not read" and
 * an auditor had no way to tell whether waiting would help.
 */
function WhyUnread({ last }: { last: ReceiptsLastRead | null }) {
  if (last === null) {
    return (
      <p className="text-[11px] leading-relaxed text-slate-500">
        Nothing has read these yet. Opening this panel asks for a reading, so they should fill
        in shortly — if they do not, the reason will be here.
      </p>
    )
  }
  // Only a missing model is worth an alert: every other outcome is either the
  // ordinary course or a thing the auditor has already been told about.
  const wrong = last.outcome === 'NO_MODEL' || last.outcome === 'FAILED'
  if (!last.reason) return null
  return wrong ? (
    <Notice tone="warn">{last.reason}</Notice>
  ) : (
    <p className="text-[11px] leading-relaxed text-slate-500">{last.reason}</p>
  )
}

function Wording({
  row, busy, onLabel, onAgree,
}: {
  row: ReceiptWording
  busy: boolean
  onLabel: (label: string, excludedUnder?: string) => void
  onAgree: () => void
}) {
  const isExcluded = row.label === 'NOT_ENGAGED' || row.label === 'EXCLUDED'
  return (
    <li className="py-3">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 flex-1">
          {/* Quoted as the file writes it, in whatever language it writes it. */}
          <p className="text-sm break-words text-slate-800" dir="auto">{row.wording}</p>
          <p className="mt-0.5 text-[11px] text-slate-500">
            {row.lines} credit(s) · {sar(row.amount)}
          </p>
          {row.reason ? (
            <p className="mt-1 text-[11px] leading-relaxed text-slate-500">{row.reason}</p>
          ) : null}
          {row.namesAccount ? (
            <p className="mt-1 text-[11px] leading-relaxed">
              {row.accountEstablished ? (
                <span className="text-slate-500">
                  Names account {row.namesAccount}, which is the taxpayer&rsquo;s.
                </span>
              ) : (
                /* The distinction the accounts list exists to draw. Excluding
                   this on the description alone would let anyone drop a deposit
                   out of the comparison by naming an account. */
                <span className="text-amber-800">
                  Names account {row.namesAccount}, which nobody has established as the
                  taxpayer&rsquo;s — so it is not excluded.
                </span>
              )}
            </p>
          ) : null}
        </div>

        <div className="flex shrink-0 flex-col items-end gap-1.5">
          <Chip label={LABELS[row.label] ?? row.label} tone={TONES[row.label] ?? TONES['']} />
          {row.confirmed ? (
            <span className="text-[11px] text-slate-400">Agreed</span>
          ) : (
            <button type="button" disabled={busy} onClick={onAgree} className="btn-ghost">
              Agree
            </button>
          )}
        </div>
      </div>

      <div className="mt-2 flex flex-wrap gap-1.5">
        {CHOICES.map((choice) => (
          <button
            key={choice.value}
            type="button"
            disabled={busy || row.label === choice.value}
            onClick={() => onLabel(choice.value)}
            className={`rounded-md border px-2 py-1 text-[11px] font-medium transition disabled:opacity-40 ${
              row.label === choice.value
                ? 'border-slate-300 bg-slate-100 text-slate-500'
                : 'border-slate-200 bg-white text-slate-600 hover:bg-slate-50'
            }`}
          >
            {choice.label}
          </button>
        ))}
      </div>

      {/* Which exclusion, asked only once the answer is that it is not a
          supply. Before that it is a question about a line nobody has said
          comes out, and three more buttons under every row is the clutter
          that made this screen unreadable. */}
      {isExcluded ? (
        <div className="mt-2 border-l-2 border-slate-200 pl-2.5">
          <p className="text-[11px] text-slate-500">
            Out of the comparison under —{' '}
            <span className="text-slate-400">
              rule 22 excludes inter-account transfers, owners&rsquo; deposits and financing
            </span>
          </p>
          <div className="mt-1 flex flex-wrap gap-1.5">
            {EXCLUSIONS.map((choice) => (
              <button
                key={choice.value}
                type="button"
                disabled={busy || row.excludedUnder === choice.value}
                onClick={() => onLabel(row.label, choice.value)}
                title={
                  choice.stated
                    ? 'Rule 22 states this exclusion'
                    : 'Rule 22 does not state this one — taking it out is your judgement'
                }
                className={`rounded-md border px-2 py-1 text-[11px] font-medium transition disabled:opacity-40 ${
                  row.excludedUnder === choice.value
                    ? 'border-slate-300 bg-slate-100 text-slate-500'
                    : choice.stated
                      ? 'border-slate-200 bg-white text-slate-600 hover:bg-slate-50'
                      : 'border-amber-200 bg-white text-amber-800 hover:bg-amber-50'
                }`}
              >
                {choice.label}
              </button>
            ))}
            {/* Not a missing answer. "None of these describes it" is what
                stops the list quietly absorbing whatever it has no heading
                for, which is the only way a closed list of exclusions stays
                honest about being closed. */}
            <button
              type="button"
              disabled={busy || !row.excludedUnder}
              onClick={() => onLabel(row.label, '')}
              className="rounded-md border border-dashed border-slate-200 bg-white px-2 py-1 text-[11px] font-medium text-slate-500 transition hover:bg-slate-50 disabled:opacity-40"
            >
              None of these
            </button>
          </div>
          {row.excludedUnder && !row.exclusionStated ? (
            <p className="mt-1 text-[11px] leading-relaxed text-amber-800">
              Rule 22 does not name this exclusion. The deposit still is not payment for a
              supply, so it comes out — but that is your judgement, and the comparison shows
              it apart from the three the rule states.
            </p>
          ) : null}
        </div>
      ) : null}
    </li>
  )
}

/**
 * The accounts a reading named that nobody has established.
 *
 * One question listing all of them rather than one per account: they are one
 * cause, and the taxpayer answers them together. The auditor can also settle
 * any of them here, which records it as their word rather than as the file's.
 */
function UnknownAccounts({
  caseId, references, busy, onAdded,
}: {
  caseId: string
  references: string[]
  busy: boolean
  onAdded: () => void
}) {
  const [working, setWorking] = useState('')

  async function accept(reference: string) {
    setWorking(reference)
    try {
      await investigationApi.addBankAccount(caseId, reference)
      onAdded()
    } finally {
      setWorking('')
    }
  }

  return (
    <div className="rounded-lg border border-amber-200 bg-amber-50 px-4 py-3">
      <h4 className="text-xs font-semibold text-amber-900">
        {references.length} account(s) named as internal that nobody has established
      </h4>
      <p className="mt-1 text-[11px] leading-relaxed text-amber-800">
        A deposit is only an internal transfer if it came from an account the taxpayer holds. These
        were named in the descriptions and are not on the list, so they stay in the comparison. Ask
        the taxpayer, or confirm one here if you already know it is theirs.
      </p>
      <div className="mt-2 flex flex-wrap gap-1.5">
        {references.map((reference) => (
          <button
            key={reference}
            type="button"
            disabled={busy || working === reference}
            onClick={() => accept(reference)}
            className="rounded-md border border-amber-300 bg-white px-2.5 py-1 font-mono text-[11px] text-amber-900 transition hover:bg-amber-100 disabled:opacity-40"
          >
            {reference} — confirm as theirs
          </button>
        ))}
      </div>
    </div>
  )
}
