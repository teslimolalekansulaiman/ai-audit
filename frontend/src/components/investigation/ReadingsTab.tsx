/**
 * The rules that reach their answer by reading the file's own words.
 *
 * Several checks on this platform cannot conclude from arithmetic. Whether a
 * purchase is hospitality, whether a deposit is a transfer between the
 * taxpayer's own accounts, whether what a business buys matches what it sells -
 * none of that is in a column, and a list of keywords that pretended otherwise
 * read a register of seventy-eight Arabic descriptions and matched none of
 * them. So the reading is done, the auditor settles it, and only then does the
 * check speak.
 *
 * These decisions used to live under Received documents, beside the file
 * uploads. That is where an auditor looks for a spreadsheet, not for a
 * judgement, so sixty-seven of them went unmade on a case whose Article 50
 * check then reported that it could classify nothing - which reads as a thin
 * file rather than as work nobody was given.
 *
 * Three things every card carries, because their absence is what made the old
 * screen unusable:
 *
 * **Which rule, and which article.** Transcribed from the rule schedule, never
 * inferred. An auditor works to rule 15 and Article 50; the platform called it
 * PR-BLK and said so nowhere.
 *
 * **The rule in its own words**, and what follows where it applies. Not a
 * paraphrase: the schedule's text, so what is on the screen is what was
 * approved.
 *
 * **What each answer does.** Three buttons that say nothing about their
 * consequence are three buttons an auditor presses at random. Each one now
 * states what it produces in the check that consumes it.
 */

import { useCallback, useEffect, useState } from 'react'
import type { ComponentType } from 'react'
import { investigationApi } from '../../investigation/api'
import type { ReadingRule, ReadingsView } from '../../investigation/types'
import { StateNotice } from '../StateNotice'
import { PurchasesReview } from './PurchasesReview'
import { ReceiptsReview } from './ReceiptsReview'
import { Chip, Notice } from './primitives'

/** Which panel settles which question. Keyed on the question, not the rule
 *  number, because two rules can put the same question to two populations. */
const PANELS: Record<
  string,
  ComponentType<{ caseId: string; onSettled?: () => void; bare?: boolean }>
> = {
  'PR-BLK': PurchasesReview,
  'RULE-22': ReceiptsReview,
}

export function ReadingsTab({
  caseId,
  onRefresh,
}: {
  caseId: string
  onRefresh: () => void
}) {
  const [view, setView] = useState<ReadingsView | null>(null)
  const [error, setError] = useState<string | null>(null)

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

  if (error) return <StateNotice tone="error" title="Could not load" message={error} />
  if (!view) return <StateNotice tone="loading" title="Loading" message="Fetching the readings." />

  const waiting = view.rules.reduce((sum, rule) => sum + rule.awaiting, 0)
  const workable = view.rules.some((rule) => rule.available)

  /* Three states, not two. "Nothing outstanding" over a case with no register
     and no statement would be the same false pass the engine refuses one layer
     down: it reads as work finished when it is work nobody can start. */
  const standing = !workable
    ? ' None of these can be worked until the documents they read are attached.'
    : waiting === 0
      ? ' Every reading on this case has been agreed.'
      : waiting === 1
        ? ' One decision is outstanding.'
        : ` ${waiting} decisions are outstanding.`

  return (
    <div className="space-y-4">
      <Notice>
        These checks reach their answer by reading what the file says, so each one waits on you
        to agree the reading before it can conclude. Until you do, the check reports what it
        could not classify rather than a result — and a round has to run for your decisions to
        reach the findings.
        {standing}
      </Notice>

      {view.rules.map((rule) => (
        <RuleCard key={rule.key + rule.number} rule={rule} caseId={caseId} onSettled={settled} />
      ))}
    </div>
  )
}

function RuleCard({
  rule, caseId, onSettled,
}: {
  rule: ReadingRule
  caseId: string
  onSettled: () => void
}) {
  const Panel = PANELS[rule.key]
  return (
    <section className="rounded-xl border border-slate-200 bg-white">
      <header className="border-b border-slate-200 px-5 py-4">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-sm font-semibold text-slate-900">
                Rule {rule.number} — {rule.title}
              </span>
              {/* The provision, as the schedule records it. Absent rather than
                  guessed where nobody has recorded one. */}
              {rule.article ? (
                <Chip
                  label={`${rule.instrument}, ${rule.article}`}
                  tone="bg-steel-50 text-steel-700 ring-steel-200"
                />
              ) : null}
              {rule.awaiting > 0 ? (
                <Chip
                  label={`${rule.awaiting} awaiting you`}
                  tone="bg-violet-50 text-violet-700 ring-violet-200"
                />
              ) : null}
            </div>
            <p className="mt-1.5 max-w-3xl text-xs leading-relaxed text-slate-600">
              {rule.ruleText}
            </p>
            <p className="mt-1 max-w-3xl text-xs leading-relaxed text-slate-500">
              <span className="font-medium text-slate-600">Where it applies:</span> {rule.action}
            </p>
          </div>
        </div>

        {/* What each answer does. The old screen offered three buttons and said
            nothing about any of them, so an auditor pressing one could not know
            whether they had raised a finding or filed a note. */}
        {rule.answers.length > 0 ? (
          <dl className="mt-3 grid gap-x-6 gap-y-1 text-[11px] leading-relaxed sm:grid-cols-3">
            {rule.answers.map((answer) => (
              <div key={answer.value}>
                <dt className="font-medium text-slate-700">{answer.label}</dt>
                <dd className="text-slate-500">{answer.effect}</dd>
              </div>
            ))}
          </dl>
        ) : null}

        <p className="mt-2 text-[11px] text-slate-400">
          Read from: {rule.population} · Feeds: {rule.feeds}
        </p>
      </header>

      <div className="px-5 py-4">
        {!rule.available ? (
          <p className="text-xs text-slate-500">{rule.unavailableReason}</p>
        ) : Panel ? (
          /* bare: this card already draws the frame, names the rule and
             cites the article, so the panel's own header would say the same
             thing twice and put a card inside a card. */
          <Panel caseId={caseId} onSettled={onSettled} bare />
        ) : (
          <p className="text-xs text-slate-500">
            Nothing settles this rule on screen yet.
          </p>
        )}
      </div>
    </section>
  )
}
