/**
 * Asking the taxpayer about the thing on screen, from wherever it is on screen.
 *
 * One control because it is one act. An auditor working through a case meets
 * the same question on every surface - a validation issue, a check that read
 * the register and reported something odd, a reading awaiting agreement, a
 * reconciliation that would not close - and the answer to all of them is
 * sometimes "ask them". It used to be answerable on one surface out of four,
 * and only for the questions the investigation had raised for itself.
 *
 * Nothing here sends anything. Every ask joins the case's one pending request
 * and waits there; they leave together as a single letter when the auditor
 * finishes the review. That is what makes this safe to put on forty cards: a
 * taxpayer gets one email asking for eleven things, not eleven emails.
 *
 * The composer was written twice before this, in `QuestionsPanel` and
 * `IssueDetailPanel`, and the two had already drifted. Lifting it is what lets
 * the other four surfaces have it without writing it a third and fourth time.
 *
 * The box opens with the question already written. It used to open empty, on a
 * card whose panel was showing the headline, a worked example, what would
 * resolve the matter and which document would answer it - so on a case with
 * forty issues an auditor composed forty requests from nothing, with the
 * material for each one directly above the cursor. The platform drafts it and
 * they edit, which is a different job and a much shorter one.
 */

import { useEffect, useState } from 'react'
import { investigationApi } from '../../investigation/api'
import type { AskDraft, AskKind, DocumentKindOption } from '../../investigation/types'

/**
 * The default for a surface that has no records to name.
 *
 * Module-level because the draft effect depends on it. A `= []` in the
 * parameter list is a new array on every render, so every keystroke anywhere on
 * the page would re-fire the effect and redraft the request - which is a model
 * call per keystroke, and one that would overwrite what the auditor was typing.
 */
const NONE: string[] = []

/** The same, for a surface whose check declares no document. */
const NOTHING_DECLARED: DocumentKindOption[] = []

export function AskTaxpayer({
  caseId,
  subject,
  remediation = '',
  count = 0,
  references = NONE,
  settledBy = NOTHING_DECLARED,
  unsettled = false,
  article = '',
  checkCode = '',
  kindOptions,
  onAsked,
  compact = false,
}: {
  caseId: string
  /**
   * What it is about, in words the taxpayer reads - recorded on the ask so
   * the request says what it is about.
   *
   * Never a rule. A card's own heading - "Rule 15 - ..." - names a line of the
   * audit's working schedule, which a taxpayer cannot look up; what they are
   * pointed to is `article`.
   */
  subject: string
  /**
   * The article this is asked under, where the screen holds one recorded for
   * exactly what is being asked about. Cited in the request.
   */
  article?: string
  /**
   * The check this is about, so the article recorded for it is cited where
   * the screen holds none. Sent to the server, never written into the request.
   */
  checkCode?: string
  /**
   * The rulebook's own words on what would settle it, where the surface has
   * them - the same text the panel prints under "What would resolve it".
   *
   * Passed rather than fetched because the screen is already holding it, and a
   * second round trip to read back what is on the page is latency for nothing.
   */
  remediation?: string
  /** Rows the finding reached, so the request states the size of what is asked. */
  count?: number
  /**
   * The records this is about, as the file names them - invoice numbers from a
   * register, account codes and names from a chart.
   *
   * The part a taxpayer acts on first, and the part the draft used to leave
   * out: "Revenue in the books. Please explain the position" is a question
   * somebody has to come back and ask about before they can begin answering.
   * A sample is enough; the draft names a few and says how many more.
   */
  references?: string[]
  /**
   * The documents the check itself names as what would answer this.
   *
   * The auditor used to supply this from a list of every document kind the
   * platform knows, on a request where the check behind it had already said
   * which document settles it - 92 of the 109 rules declare one, every
   * reading question declares one, and the picker showed none of them. So a
   * letter went out asking for "any supporting documentation" while the rule
   * that raised it said "the general ledger".
   *
   * Declared rather than guessed, and so passed down from the surface rather
   * than inferred here or asked of a model: which document answers a question
   * is a property of the question and is the same for every taxpayer. Empty
   * where the check declares nothing, and the picker is then exactly what it
   * was.
   */
  settledBy?: DocumentKindOption[]
  /**
   * True where the finding rested on a reading nobody has settled.
   *
   * It changes what is being asked for, which is why the surface passes it
   * rather than leaving the auditor to notice: a finding on a settled basis
   * asks the taxpayer to explain a position, and this one asks them what the
   * transactions were for - the thing nothing on the file established.
   */
  unsettled?: boolean
  /** Supplied where the screen already has them; fetched once where it does not. */
  kindOptions?: DocumentKindOption[]
  /** Called after an ask lands, for a screen that wants to refresh a count. */
  onAsked?: () => void
  /** Buttons only until one is pressed, for a card with little room. */
  compact?: boolean
}) {
  const [asking, setAsking] = useState<AskKind | null>(null)
  const [kinds, setKinds] = useState<DocumentKindOption[]>(kindOptions ?? [])
  const [question, setQuestion] = useState('')
  // Where the check named exactly one document, that is the document, and the
  // picker opens on it rather than on "Choose a document…". Where it named
  // several there is no picker at all - see `declared` below.
  const [documentKind, setDocumentKind] = useState(
    settledBy.length === 1 ? settledBy[0].value : '',
  )
  /*
   * What the check declared, as the dialog treats it.
   *
   * Three states and they behave differently, because they are different
   * amounts of knowledge. Nothing declared is the picker as it always was.
   * One is a preselection the auditor can change. Several is a request for
   * each of them: one ask per document, so what comes back can still be
   * matched against what was asked, which is the whole reason a document ask
   * carries a kind at all.
   */
  const declared = settledBy.length
  const several = declared > 1
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [asked, setAsked] = useState<string | null>(null)
  const [drafting, setDrafting] = useState(false)
  const [draft, setDraft] = useState<AskDraft | null>(null)

  // The preselection, for a surface whose check arrives after the first render.
  //
  // `useState` reads its argument once, so a card mounted before its view
  // resolved would keep the empty picker it was born with and the auditor
  // would be back to choosing. Only into an empty picker: filling one they
  // have already set would take a decision away from them, which is the
  // failure this change exists to avoid in the other direction.
  useEffect(() => {
    if (settledBy.length !== 1) return
    setDocumentKind((current) => current || settledBy[0].value)
  }, [settledBy])

  // Only where the screen did not already have them, and only once it is
  // actually needed: a document picker on a card nobody opened is a request
  // per card on a page of forty.
  useEffect(() => {
    // Not where the check named them: the list is there to be chosen from, and
    // nothing is being chosen.
    if (several || kindOptions?.length || kinds.length || asking !== 'DOCUMENT') return
    let live = true
    investigationApi
      .summary(caseId)
      .then((found) => { if (live) setKinds(found.kindOptions) })
      .catch(() => { /* the picker stays empty and says so; the ask is refused rather than mis-filed */ })
    return () => { live = false }
  }, [asking, caseId, kindOptions, kinds.length, several])

  // The question, written before the auditor starts typing.
  //
  // Fetched on opening rather than on mounting: there are forty of these on a
  // findings page and drafting every one of them would be forty model calls for
  // the one or two an auditor actually presses.
  //
  // It fills the box once and never again. A draft arriving over something
  // half-typed would delete an auditor's own words, which is the one way this
  // could be worse than the empty box it replaces - so `question` is written
  // only while it is still empty, and the draft is discarded rather than
  // applied if they got there first.
  useEffect(() => {
    if (!asking) return
    let live = true
    setDrafting(true)
    investigationApi
      .draftTheAsk(caseId, {
        askKind: asking,
        subject,
        remediation,
        count,
        references,
        documentKind: asking === 'DOCUMENT' ? documentKind || null : null,
        settledBy: settledBy.map((option) => option.value),
        unsettled,
        article,
        checkCode,
      })
      .then((written) => {
        if (!live) return
        setDraft(written)
        setQuestion((current) => (current.trim() ? current : written.question))
      })
      .catch(() => { /* the box stays empty and the auditor writes it, as before */ })
      .finally(() => { if (live) setDrafting(false) })
    return () => { live = false }
    // documentKind is deliberately absent: re-drafting when the auditor picks a
    // document would overwrite the sentence they are part-way through editing,
    // and the draft is about what was found rather than about which file holds it.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [article, asking, caseId, checkCode, count, references, remediation, settledBy, subject, unsettled])

  function open(kind: AskKind) {
    setAsked(null)
    setError(null)
    setDraft(null)
    setQuestion('')
    setAsking(asking === kind ? null : kind)
  }

  async function send() {
    setError(null)
    if (!question.trim()) { setError('Say what is being asked for.'); return }
    if (asking === 'DOCUMENT' && !several && !documentKind) {
      setError('Name the document.')
      return
    }
    setBusy(true)
    try {
      /*
       * One ask per document where the check named more than one.
       *
       * A request carries one kind because that is what the completeness pass
       * matches an arriving file against - an ask for "the ledger and the
       * invoices" filed under one of them reads as answered when half of it
       * turns up. So the auditor presses once and the case holds two, which is
       * also how the letter reads: the documents are numbered items under one
       * heading, each with the same detail line beneath it.
       *
       * Sequential rather than concurrent. They join one pending request, and
       * two creates racing to find it is how a case ends up with two.
       */
      const wanted: (string | null)[] = asking !== 'DOCUMENT'
        ? [null]
        : several
          ? settledBy.map((option) => option.value)
          : [documentKind]
      let result = null as Awaited<ReturnType<typeof investigationApi.askOnTheCase>> | null
      let landed = 0
      for (const kind of wanted) {
        try {
          result = await investigationApi.askOnTheCase(caseId, {
            askKind: asking as AskKind,
            question: question.trim(),
            documentKind: kind,
            // What was on screen when they pressed it. Without this the request
            // carries a question and no account of what raised it, and the auditor
            // reading the letter a week later cannot tell.
            rationale: `Asked about: ${subject}`,
            // The records the draft named in prose, carried on the item too,
            // so the reply has a list to be matched against.
            references,
          })
          landed += 1
        } catch (cause) {
          // Said as it happened. "The ask was not recorded" over a case now
          // holding the first of two is the auditor pressing again and the
          // taxpayer being asked for the ledger twice.
          const why = cause instanceof Error ? cause.message : 'it was refused'
          throw new Error(
            landed > 0
              ? `${landed} of ${wanted.length} were added; the rest were not - ${why}`
              : why,
          )
        }
      }
      if (!result) throw new Error('The ask was not recorded.')
      // Where, not only when. "Nothing is sent until you finish the review"
      // names an act and leaves the auditor to find the control that performs
      // it - which is on another tab, under another section, and is the one
      // thing that turns everything they have held into the letter. An auditor
      // who adds eleven asks and never finds it has done the work and sent
      // nothing.
      setAsked(
        `Added to ${result.requestNumber}. ${result.pendingItems} item(s) held. They leave `
        + 'together as one letter when you press "Review is done" on Analysis → '
        + 'Investigation; nothing is sent before that.',
      )
      setAsking(null)
      setQuestion('')
      // Back to what the check named, not to nothing: a second ask on the same
      // card is about the same check and wants the same document.
      setDocumentKind(settledBy.length === 1 ? settledBy[0].value : '')
      setDraft(null)
      onAsked?.()
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'The ask was not recorded.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className={compact ? '' : 'space-y-2'}>
      <div className="flex flex-wrap gap-2">
        <button
          type="button"
          onClick={() => open('INFORMATION')}
          className={asking === 'INFORMATION' ? 'btn-primary py-1.5 text-xs' : 'btn-secondary py-1.5 text-xs'}
        >
          Ask the taxpayer - information
        </button>
        <button
          type="button"
          onClick={() => open('DOCUMENT')}
          className={asking === 'DOCUMENT' ? 'btn-primary py-1.5 text-xs' : 'btn-secondary py-1.5 text-xs'}
        >
          Ask the taxpayer - document
        </button>
      </div>

      {asked ? (
        <p className="mt-2 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-800">
          {asked}
        </p>
      ) : null}

      {error ? (
        <p className="mt-2 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800">
          {error}
        </p>
      ) : null}

      {asking ? (
        <div className="mt-2 rounded-lg border border-slate-200 bg-white p-3">
          {/*
              Which document, answered by the check wherever the check answers it.

              It used to be the auditor's in every case: a list of twenty-two
              kinds with nothing chosen, on a request where the rule behind it
              had already declared which document settles it. Three states, and
              the difference between them is how much the check said.
            */}
          {asking === 'DOCUMENT' && several ? (
            <div className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2">
              <p className="text-[11px] font-medium text-slate-600">Which documents</p>
              <p className="mt-0.5 text-sm text-slate-800">
                {settledBy.map((option) => option.label).join(', ')}
              </p>
              <p className="mt-0.5 text-[10px] text-slate-500">
                Named by the check that raised this. Each is requested as its own item, so what
                comes back can be matched against what was asked.
              </p>
            </div>
          ) : asking === 'DOCUMENT' ? (
            <label className="block">
              <span className="text-[11px] font-medium text-slate-600">Which document</span>
              <select
                value={documentKind}
                onChange={(event) => setDocumentKind(event.target.value)}
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              >
                <option value="">
                  {kinds.length ? 'Choose a document…' : 'Loading the document list…'}
                </option>
                {kinds.map((option) => (
                  <option key={option.value} value={option.value}>{option.label}</option>
                ))}
              </select>
              {declared === 1 ? (
                <span className="mt-0.5 block text-[10px] text-slate-500">
                  Named by the check that raised this. Change it if a different document answers it.
                </span>
              ) : null}
            </label>
          ) : null}

          <label className="mt-2 block">
            <span className="flex items-baseline justify-between gap-2">
              <span className="text-[11px] font-medium text-slate-600">
                {asking === 'DOCUMENT' ? 'What is wanted, and for what period' : 'The question'}
              </span>
              {drafting ? (
                <span className="text-[10px] text-slate-400">Drafting…</span>
              ) : null}
            </span>
            <textarea
              value={question}
              onChange={(event) => setQuestion(event.target.value)}
              rows={3}
              placeholder={asking === 'DOCUMENT'
                ? 'The purchase invoices for the twenty-two lines.'
                : 'What were these purchases for?'}
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
            />
          </label>
          {/*
            Where the words came from, said plainly.

            A sentence the platform wrote and an auditor's own read identically
            once it is in the box, and the two are worth different amounts of
            checking. "Built from the rule" means the finding's own remediation
            text is behind it; an opener means the platform had nothing but the
            title on screen and this is a starting line, which is worth saying
            before somebody sends it as though it were more.
          */}
          {draft?.question ? (
            <p className="mt-1 text-[10px] text-slate-500">
              {draft.openerOnly
                ? 'An opening line only - this check carries no wording of its own, so edit before sending.'
                : 'Drafted from the check that raised this. Edit it as you like.'}
            </p>
          ) : null}

          <div className="mt-2 flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setAsking(null)}
              disabled={busy}
              className="rounded-lg px-3 py-1.5 text-xs text-slate-600 hover:bg-slate-100 disabled:opacity-50"
            >
              Cancel
            </button>
            <button
              type="button"
              onClick={() => void send()}
              disabled={busy}
              className="rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-medium text-white disabled:opacity-50"
            >
              {busy ? 'Adding…' : 'Add to the request'}
            </button>
          </div>
        </div>
      ) : null}
    </div>
  )
}
