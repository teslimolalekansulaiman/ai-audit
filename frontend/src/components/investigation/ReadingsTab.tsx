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
import { AccountRoles } from './AccountRoles'
import { ImportSuppliers } from './ImportSuppliers'
import type { ReadingQuestion, ReadingRule, ReadingsView } from '../../investigation/types'
import { StateNotice } from '../StateNotice'
import { ActivityProfilePanel } from './ActivityProfile'
import { CounterpartyIdentity } from './CounterpartyIdentity'
import { AskTaxpayer } from './AskTaxpayer'
import { ReadingGroups } from './ReadingGroups'
import { ReceiptsReview } from './ReceiptsReview'
import { WordingsPanel } from './WordingsPanel'
import { Chip, Notice } from './primitives'

/**
 * Which panel settles which question, where one has a panel of its own.
 *
 * Rule 22's deposits do: they carry accounts nobody has established and a
 * comparison that reports a band rather than a figure, none of which the
 * generic reading panel knows about. Everything else is descriptions and three
 * answers, so it goes through {@link WordingsPanel} - one screen serving rule
 * 15's purchases, rule 16's coherence, and both import regimes under rules 24
 * and 26.
 */
const PANELS: Record<
  string,
  ComponentType<{ caseId: string; onSettled?: () => void; bare?: boolean }>
> = {
  'RULE-22': ReceiptsReview,
}

/**
 * What a question shows above its populations, where it shows something.
 *
 * Both of these are the half of a rule that the readings were never going to
 * produce. Rule 16's reading says which individual lines an auditor would have
 * to ask about; what they want first is the shape of the register, because
 * twelve lines flagged out of four hundred tells nobody whether the four
 * hundred look like a retailer or a contractor. Rule 22's second question
 * groups by the party rather than by the wording, and the identity work behind
 * each - what was traced, what only resembles a customer, what the register
 * was invoiced beside what the statement received - belongs above the groups
 * rather than inside one.
 */
const CONTEXT: Record<string, ComponentType<{ caseId: string }>> = {
  'RULE-16': ActivityProfilePanel,
  'RULE-22-CP': CounterpartyIdentity,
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

  const cards = [
    ...view.rules,
    ...(view.classification ? [view.classification] : []),
    ...(view.unstatedImports ? [view.unstatedImports] : []),
  ]
  const questions = cards.flatMap((rule) => rule.questions)
  const waiting = questions.reduce((sum, question) => sum + question.awaiting, 0)
  const workable = questions.some((question) => question.available)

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
        could not classify rather than a result - and a round has to run for your decisions to
        reach the findings.
        {standing}
      </Notice>

      {/* Above the rules, because five of them wait on it: each reads the books
          by the purpose an auditor confirmed for each account, so until this is
          settled all five decline and say which accounts stopped them. Drawn by
          the same component in the same frame - it is worked exactly as they are
          - and `numbered` is false, because it is not one of them. */}
      {view.classification ? (
        <>
          <RuleCard
            key={view.classification.number}
            rule={view.classification}
            caseId={caseId}
            onSettled={settled}
            numbered={false}
          />
          <NameARoleYourself caseId={caseId} onSettled={settled} />
        </>
      ) : null}

      {/* Before the rules, for the reason the chart is: the customs
          declarations are looked for among the purchases from the suppliers
          agreed here, and until one is agreed that comparison falls back to a
          total. Draws nothing on a case whose purchase records name nobody. */}
      <ImportSuppliers caseId={caseId} onSettled={settled} />

      {view.rules.map((rule) => (
        <RuleCard key={rule.number} rule={rule} caseId={caseId} onSettled={settled} />
      ))}

      {/* After rules 24 and 26, whose questions it asks: the declarations
          their file states no VAT figure on, which neither rule can take.
          Drawn only on a case holding some, and not numbered - it is not one
          of the schedule's rules, though it cites the articles both name. */}
      {view.unstatedImports ? (
        <RuleCard
          key={view.unstatedImports.number}
          rule={view.unstatedImports}
          caseId={caseId}
          onSettled={settled}
          numbered={false}
        />
      ) : null}
    </div>
  )
}

export function RuleCard({
  rule, caseId, onSettled, numbered = true,
}: {
  rule: ReadingRule
  caseId: string
  onSettled: () => void
  /**
   * Whether this is one of the schedule's rules, and so carries its number.
   *
   * False on the trial balance classification, which is the question five of the
   * rules stand behind and is not one of them, and on the card for imports
   * stating no VAT, which asks two rules' questions and is neither rule. The
   * schedule holds twenty-seven rules; a card headed "Rule TB" would be the
   * platform citing a rule nobody wrote, which is the one thing the
   * transcription exists to prevent.
   */
  numbered?: boolean
}) {
  const waiting = rule.questions.reduce((sum, question) => sum + question.awaiting, 0)
  /* Bumped whenever anything under this card settles, so the populations
     follow the readings.
     
     Here rather than at the call sites because the card is what holds both
     halves. Rule 22's wordings are read and agreed in a panel that is a sibling
     of the populations, not a child of them, so nothing told the populations
     anything had happened: five wordings could be read and agreed while the
     block above went on showing the snapshot taken before any of it. */
  const [reload, setReload] = useState(0)
  const recorded = useCallback(() => {
    setReload((count) => count + 1)
    onSettled()
  }, [onSettled])
  /* What a request raised from this card is about, and the article it is
     asked under. Computed once and used by both ask controls - the one over a
     population and the one at the foot of the card - so two requests about the
     same rule do not reach the taxpayer under two names.

     Never the rule's number. The card is headed "Rule 15" because that is how
     the audit's working schedule numbers it, and a request headed that way
     pointed the taxpayer at a document they have never seen in place of the
     article of the law, which they can look up. */
  const label = rule.title
  const article = rule.article ? `${rule.instrument}, ${rule.article}` : ''
  return (
    <section className="rounded-xl border border-slate-200 bg-white">
      <header className="border-b border-slate-200 px-5 py-4">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-sm font-semibold text-slate-900">
            {numbered ? `Rule ${rule.number} - ${rule.title}` : rule.title}
          </span>
          {/* The provision, as the schedule records it. Absent rather than
              guessed where nobody has recorded one. */}
          {rule.article ? (
            <Chip
              label={`${rule.instrument}, ${rule.article}`}
              tone="bg-brand-50 text-brand-700 ring-brand-200"
            />
          ) : null}
          {waiting > 0 ? (
            <Chip
              label={`${waiting} awaiting you`}
              tone="bg-violet-50 text-violet-700 ring-violet-200"
            />
          ) : null}
        </div>
        {/* What the schedule applies this rule to. First, because on two of
            these rules it is the only thing separating them: 24 and 26 state
            the same test and the same action word for word, and differ in
            whether the border collected the tax or deferred it to the return.
            Transcribed from the start and shown nowhere, so the two cards read
            as duplicates. */}
        {rule.document ? (
          <p className="mt-1.5 max-w-3xl text-[11px] font-medium tracking-wide text-slate-500 uppercase">
            {rule.document}
          </p>
        ) : null}
        <p className="mt-1.5 max-w-3xl text-xs leading-relaxed text-slate-600">{rule.ruleText}</p>
        <p className="mt-1 max-w-3xl text-xs leading-relaxed text-slate-500">
          <span className="font-medium text-slate-600">Where it applies:</span> {rule.action}
        </p>
        {/* What the reading does not cover. A card that looks settled while a
            third of its rule was never tested is the false pass one level up. */}
        {rule.caveat ? (
          <p className="mt-1.5 max-w-3xl border-l-2 border-amber-200 pl-2.5 text-[11px] leading-relaxed text-amber-800">
            {rule.caveat}
          </p>
        ) : null}
      </header>

      {/* Keyed by the question and the population, because a rule can ask one
          question of two documents. Rule 15 asks whether input tax is
          restricted of the purchase register and of the chart of accounts, and
          they are one question by design - a reading is stored per wording, so
          a description appearing in both is answered once. The key has to
          separate the two blocks even though the question does not. */}
      {rule.questions.map((question) => (
        <QuestionBlock
          key={`${question.key}:${question.population}`}
          rule={rule}
          question={question}
          caseId={caseId}
          onSettled={recorded}
          only={rule.questions.length === 1}
          reload={reload}
          ruleLabel={label}
          ruleArticle={article}
        />
      ))}

      {/* A reading the auditor cannot settle from the file is one the taxpayer
          can. The ask joins the same pending request as every other on the
          case and leaves in the one letter, so asking here costs the taxpayer
          no extra email. */}
      <div className="border-t border-slate-200 px-5 py-4">
        <AskTaxpayer
          caseId={caseId}
          subject={label}
          article={article}
          /* What the rule's own questions say would answer them, so a request
             raised here names the document instead of opening a list of
             twenty-two for the auditor to pick from. The rule's, not a
             population's: this ask is about the rule, and the ones that know
             which rows they concern sit on the groups above. */
          settledBy={rule.settledBy}
          onAsked={onSettled}
        />
      </div>
    </section>
  )
}

/** One question under a rule: what it asks, what each answer does, and the rows. */
function QuestionBlock({
  rule, question, caseId, onSettled, only, reload, ruleLabel, ruleArticle,
}: {
  rule: ReadingRule
  question: ReadingQuestion
  caseId: string
  onSettled: () => void
  only: boolean
  /** What a request about this rule is about, so an ask raised over one of its
   *  populations reads the same as one raised over the rule itself. */
  ruleLabel: string
  /** The article the schedule records against the rule, cited where a
   *  population has no narrower one of its own. */
  ruleArticle: string
  /** Bumped whenever anything settles, so the populations follow the readings
   *  even when the panel that produced them is a sibling rather than a child. */
  reload: number
}) {
  const Panel = PANELS[question.key]
  const Context = CONTEXT[question.key]
  return (
    <div className="border-t border-slate-100 first:border-t-0">
      <div className="px-5 pt-3">
        {/* Headed only where the rule asks more than one thing. On a rule with
            a single question the heading would repeat the card above it. */}
        {only ? null : (
          <p className="text-xs font-medium text-slate-700">{question.asking}</p>
        )}

        {/* What each answer does. The old screen offered three buttons and said
            nothing about any of them, so an auditor pressing one could not know
            whether they had raised a finding or filed a note. */}
        {question.answers.length > 0 ? (
          <dl className="mt-2 grid gap-x-6 gap-y-1 text-[11px] leading-relaxed sm:grid-cols-3">
            {question.answers.map((answer) => (
              <div key={answer.value}>
                <dt className="font-medium text-slate-700">{answer.label}</dt>
                <dd className="text-slate-500">{answer.effect}</dd>
              </div>
            ))}
          </dl>
        ) : null}

        <p className="mt-2 text-[11px] text-slate-400">
          Read from: {question.population} · Feeds: {question.feeds}
        </p>
      </div>

      <div className="space-y-4 px-5 py-4">
        {!question.available ? (
          <p className="text-xs text-slate-500">{question.unavailableReason}</p>
        ) : (
          <>
            {/* What the rule needs said before its populations mean anything.
                Rule 16's register shape; rule 22's identity work. */}
            {Context ? <Context caseId={caseId} /> : null}

            {/* The populations, and the decision over each. This is the unit a
                taxpayer is written to about; the readings below it are the
                unit a classification is settled in, and they are deliberately
                not the same thing. */}
            <ReadingGroups
              caseId={caseId}
              number={rule.number}
              question={question.key}
              ruleLabel={ruleLabel}
              ruleArticle={ruleArticle}
              settledBy={question.settledBy}
              readElsewhere={question.readElsewhere}
              reload={reload}
              onSettled={onSettled}
            />

            {/* The readings the groups were assembled from, folded away. An
                auditor arrives to decide about a population and goes to the
                wordings when they disagree with one - which is the order of
                the work, and the reverse of the order the screen had. */}
            <details className="rounded-lg border border-slate-200 bg-slate-50/50">
              <summary className="cursor-pointer px-4 py-2 text-xs font-medium text-slate-700">
                The readings these populations were assembled from
              </summary>
              <div className="border-t border-slate-200 bg-white px-4 py-3">
                {Panel ? (
                  /* bare: this card already draws the frame, names the rule
                     and cites the article, so the panel's own header would say
                     the same thing twice and put a card inside a card. */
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
          </>
        )}
      </div>
    </div>
  )
}

/**
 * The chart account by account, folded away under the card that groups it.
 *
 * The card's three answers are answers to what the model proposed - yes, no,
 * could not tell - and none of them can say "it is actually trade payables".
 * Correcting a role is a different answer to a different question: not what the
 * model was asked, but what the chart asks, and it arrives as the auditor
 * naming the role themselves. This is the only place they can.
 *
 * It lived on Received documents, two sections away, which is how one question
 * came to be asked on two screens - and only the one here told the rest of the
 * platform it had been settled, because every count of what is outstanding is
 * taken from the readings and that screen wrote only the role. An auditor could
 * settle the whole chart there and watch this card, the section chip, the tab
 * badge and the pre-flight go on asking for it.
 *
 * Folded rather than removed, and folded rather than shown. The groups above
 * are how the chart is settled and they settle all of it; this is for the
 * account they disagree with, which is rare and has to be possible at any time -
 * including on a chart that already reads as finished, because noticing that
 * "Sales" is a clearing account is exactly the kind of thing that happens
 * after the groups are confirmed.
 */
function NameARoleYourself({ caseId, onSettled }: { caseId: string; onSettled: () => void }) {
  const [open, setOpen] = useState(false)
  return (
    <div className="rounded-lg border border-slate-200 bg-white">
      <button
        type="button"
        onClick={() => setOpen((was) => !was)}
        aria-expanded={open}
        className="flex w-full items-baseline justify-between gap-3 px-4 py-2.5 text-left"
      >
        <span className="text-xs font-medium text-slate-700">
          Name a role yourself, account by account
        </span>
        <span className="text-[11px] text-slate-500">
          {open ? 'Hide' : 'The groups above settle the chart - open this to disagree with one'}
        </span>
      </button>
      {open ? (
        <div className="border-t border-slate-200">
          <AccountRoles caseId={caseId} onSettled={onSettled} />
        </div>
      ) : null}
    </div>
  )
}
