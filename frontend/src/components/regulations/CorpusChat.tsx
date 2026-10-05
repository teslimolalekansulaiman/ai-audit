import { useEffect, useRef, useState } from 'react'
import { ApiError } from '../../lib/api'
import { regulationsApi } from '../../regulations/api'
import type { CorpusChat as Chat, CorpusTurn } from '../../regulations/types'
import { EmptyState, Notice, Panel } from '../investigation/primitives'

/**
 * Asking the corpus questions, in a conversation.
 *
 * The retrieval console next door already answered one question at a time, and
 * that is a different job: it exists to show which stage of retrieval put a
 * provision in front of you, with every arm's candidates and the fusion
 * arithmetic. Nobody works through "so does that apply to imports too?" on a
 * screen built to be read with a debugger open.
 *
 * Three things travel with every answer, and none of them is decoration.
 *
 * **The question the corpus was actually searched with.** A follow-up has to be
 * made standalone before anything can be retrieved for it, and a wrong answer
 * to the right question reads exactly like a right answer to the wrong one.
 * Where the platform rewrote what was typed, the rewrite is on screen.
 *
 * **Which text it was read out of.** With no case and no audit period, "the
 * regulations" means whichever version is currently in force. The same question
 * against two versions of one instrument can have two correct answers.
 *
 * **How well the corpus answered, and whether it answered at all.** Derived
 * from the retrieval record rather than from the model's opinion of itself. An
 * answer the corpus could not support says so, which is the one thing a fluent
 * paragraph from nowhere cannot.
 */

const CONFIDENCE_TONE: Record<string, string> = {
  HIGH: 'bg-brand-50 text-brand-700 ring-brand-200',
  MEDIUM: 'bg-sky-50 text-sky-700 ring-sky-200',
  LOW: 'bg-amber-50 text-amber-800 ring-amber-200',
  NONE: 'bg-slate-100 text-slate-500 ring-slate-200',
}

const CONFIDENCE_LABEL: Record<string, string> = {
  HIGH: 'Corpus answered well',
  MEDIUM: 'Corpus answered',
  LOW: 'Weakly supported',
  NONE: 'Nothing retrieved',
}

export function CorpusChat({ documentsLoaded }: { documentsLoaded: number }) {
  const [chat, setChat] = useState<Chat | null>(null)
  const [question, setQuestion] = useState('')
  const [asking, setAsking] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const endRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    let cancelled = false
    regulationsApi
      .chat()
      .then((loaded) => {
        if (!cancelled) setChat(loaded)
      })
      .catch((cause: unknown) => {
        if (!cancelled) {
          setError(cause instanceof ApiError ? cause.message : 'Could not load the conversation.')
        }
      })
    return () => {
      cancelled = true
    }
  }, [])

  // Scrolled on every turn, including the one that arrives while the auditor is
  // reading the previous answer: an answer that lands below the fold reads as a
  // question that did nothing.
  useEffect(() => {
    endRef.current?.scrollIntoView({ block: 'end' })
  }, [chat?.messages.length, asking])

  async function ask(text: string) {
    const asked = text.trim()
    if (!asked || asking) return
    setAsking(true)
    setError(null)
    // Cleared before the call, not after it. The question is about to appear in
    // the thread, and leaving it in the box as well reads as a question that was
    // not sent.
    setQuestion('')
    try {
      const updated = await regulationsApi.askTheCorpus(asked)
      setChat((current) => ({
        messages: updated.messages,
        documentsLoaded: current?.documentsLoaded ?? 0,
        suggestions: [],
      }))
    } catch (cause) {
      // Put back, so a failed call does not lose what they typed.
      setQuestion(asked)
      setError(cause instanceof ApiError ? cause.message : 'The question could not be answered.')
    } finally {
      setAsking(false)
    }
  }

  async function clear() {
    setError(null)
    try {
      await regulationsApi.clearChat()
      setChat(await regulationsApi.chat())
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : 'The conversation could not be cleared.')
    }
  }

  const messages = chat?.messages ?? []
  const suggestions = chat?.suggestions ?? []

  return (
    <Panel
      title="Ask the regulations"
      subtitle={
        'Answers come only from the instruments loaded here, and cite the passages they rest on. '
        + 'This is what the law says - not whether any taxpayer complied with it.'
      }
      action={
        messages.length > 0 ? (
          <button type="button" onClick={() => void clear()} className="btn-secondary py-1.5 text-xs">
            Clear the conversation
          </button>
        ) : null
      }
    >
      {documentsLoaded === 0 ? (
        <Notice tone="warn">
          No regulations are loaded, so there is nothing here to answer from. Load an instrument on
          the “Load a regulation” tab and its articles become answerable here.
        </Notice>
      ) : null}

      <div className="mt-3 max-h-[min(60vh,560px)] space-y-4 overflow-y-auto pr-1">
        {messages.length === 0 && documentsLoaded > 0 ? (
          <EmptyState
            title="Nothing asked yet"
            message={
              'Ask what a provision requires, how a term is defined, or what the conditions on '
              + 'something are. Follow-ups work: the question is read against the conversation '
              + 'before the corpus is searched.'
            }
          />
        ) : null}

        {messages.map((turn) =>
          turn.role === 'auditor' ? <Asked key={turn.id} turn={turn} /> : <Answered key={turn.id} turn={turn} />,
        )}

        {asking ? (
          <p className="text-xs text-slate-500" role="status">
            Reading the regulations…
          </p>
        ) : null}
        <div ref={endRef} />
      </div>

      {error ? (
        <div className="mt-3">
          <Notice tone="warn">{error}</Notice>
        </div>
      ) : null}

      {suggestions.length > 0 && messages.length === 0 ? (
        <div className="mt-3 flex flex-wrap gap-1.5">
          {suggestions.map((suggestion) => (
            <button
              key={suggestion}
              type="button"
              disabled={asking || documentsLoaded === 0}
              onClick={() => void ask(suggestion)}
              className="rounded-full border border-slate-200 px-2.5 py-1 text-[11px] text-slate-600
                         transition hover:border-brand-300 hover:bg-brand-50 hover:text-brand-700
                         disabled:opacity-50"
            >
              {suggestion}
            </button>
          ))}
        </div>
      ) : null}

      <form
        className="mt-3 flex items-end gap-2 border-t border-slate-200 pt-3"
        onSubmit={(event) => {
          event.preventDefault()
          void ask(question)
        }}
      >
        <textarea
          rows={2}
          value={question}
          disabled={asking || documentsLoaded === 0}
          onChange={(event) => setQuestion(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === 'Enter' && !event.shiftKey) {
              event.preventDefault()
              void ask(question)
            }
          }}
          placeholder="What has to appear on a tax invoice?"
          className="min-w-0 flex-1 resize-none rounded-lg border border-slate-300 px-3 py-2 text-sm
                     text-slate-900 placeholder:text-slate-400 focus:border-brand-500
                     focus:ring-1 focus:ring-brand-500 focus:outline-none disabled:bg-slate-50"
        />
        <button
          type="submit"
          className="btn-primary shrink-0"
          disabled={asking || !question.trim() || documentsLoaded === 0}
        >
          {asking ? 'Asking…' : 'Ask'}
        </button>
      </form>
    </Panel>
  )
}

/**
 * The question, as typed - and as searched for, where those differ.
 *
 * The rewrite is shown on the auditor's own turn rather than tucked under the
 * answer, because it is a statement about their question. "What about the
 * exceptions?" becoming "what are the exceptions to the tax invoice
 * requirements" is the platform saying what it understood, and the moment to
 * disagree with it is while reading the answer, not after acting on one.
 */
function Asked({ turn }: { turn: CorpusTurn }) {
  return (
    <div className="flex justify-end">
      <div className="max-w-[85%] rounded-xl rounded-br-sm bg-brand-600 px-3 py-2">
        <p className="text-sm whitespace-pre-wrap text-white">{turn.body}</p>
        {turn.askedAs ? (
          <p className="mt-1.5 border-t border-white/25 pt-1.5 text-[11px] text-white/80">
            Searched for: {turn.askedAs}
            {turn.carried ? ` - ${turn.carried}` : ''}
          </p>
        ) : null}
      </div>
    </div>
  )
}

function Answered({ turn }: { turn: CorpusTurn }) {
  return (
    <div className="rounded-xl rounded-bl-sm border border-slate-200 bg-slate-50/70 px-3 py-2.5">
      <div className="flex flex-wrap items-center gap-1.5">
        <span
          className={`inline-flex rounded-full px-2 py-0.5 text-[10px] font-medium ring-1 ring-inset
                      ${CONFIDENCE_TONE[turn.retrievalConfidence] ?? CONFIDENCE_TONE.NONE}`}
        >
          {CONFIDENCE_LABEL[turn.retrievalConfidence] ?? turn.retrievalConfidence}
        </span>
        {/* Said outright rather than left to be inferred from an empty citation
            list. "The corpus does not cover this" is a complete answer and a
            useful one; a paragraph that reads like an answer and cites nothing
            is the failure this whole layer is arranged to prevent. */}
        {!turn.answered ? (
          <span className="inline-flex rounded-full bg-amber-50 px-2 py-0.5 text-[10px] font-medium
                           text-amber-800 ring-1 ring-amber-200 ring-inset">
            Not answered from the corpus
          </span>
        ) : null}
        {turn.model ? <span className="text-[10px] text-slate-400">{turn.model}</span> : null}
      </div>

      <p className="mt-2 text-sm leading-relaxed whitespace-pre-wrap text-slate-800">{turn.body}</p>

      {/* The provision as an auditor refers to it, with the identifier under
          it. Both, because they do different jobs: "VAT Implementing
          Regulations - Article 3(1)" is what somebody reads and repeats in a
          letter, and VAT_IR_ART3_P1_AR_V2025 is what resolves to the exact
          passage in that language and that version. The identifier alone was
          what this line used to show, which asked an auditor to decode a string
          to find out which article they had just been told about. */}
      {turn.cited.length > 0 || turn.citations.length > 0 ? (
        <div className="mt-2">
          <p className="text-[10px] font-medium tracking-wide text-slate-500 uppercase">
            Provisions relied on
          </p>
          {turn.cited.length > 0 ? (
            <ul className="mt-0.5 space-y-0.5">
              {turn.cited.map((provision) => (
                <li key={provision.citationId} className="text-[11px] leading-relaxed text-slate-700">
                  {provision.reference || provision.document}
                  <span className="ml-1.5 font-mono text-[10px] text-slate-400">
                    {provision.citationId}
                  </span>
                </li>
              ))}
            </ul>
          ) : (
            /* A thread stored before the readable references were carried. The
               identifiers still resolve, so the line still works. */
            <p className="mt-0.5 font-mono text-[11px] leading-relaxed text-slate-600">
              {turn.citations.join(', ')}
            </p>
          )}
        </div>
      ) : null}

      {/* What the provision says against what the model read into it. An
          auditor citing this in a letter needs to know which half is which. */}
      {turn.statedVersusInferred.length > 0 ? (
        <div className="mt-2">
          <p className="text-[10px] font-medium tracking-wide text-slate-500 uppercase">
            Stated in the text, or read into it
          </p>
          <ul className="mt-0.5 space-y-0.5">
            {turn.statedVersusInferred.map((item, index) => (
              <li key={`${turn.id}-svi-${index}`} className="text-[11px] text-slate-600">
                <span
                  className={
                    item.basis === 'stated' ? 'font-medium text-slate-700' : 'font-medium text-amber-700'
                  }
                >
                  {item.basis === 'stated' ? 'Stated' : 'Inferred'}
                </span>
                {' - '}
                {item.point}
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      {turn.versions.length > 0 ? (
        <div className="mt-2">
          <p className="text-[10px] font-medium tracking-wide text-slate-500 uppercase">
            Read out of
          </p>
          <ul className="mt-0.5 space-y-0.5">
            {turn.versions.map((version, index) => (
              <li key={`${turn.id}-v-${index}`} className="text-[11px] text-slate-600">
                {version.title || version.document} - version {version.version} ({version.language})
                {version.uncertain ? (
                  <span className="ml-1 text-amber-700">· {version.basis}</span>
                ) : null}
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      {/* An identifier the model produced that was not retrieved is an invented
          article number. It is removed from the answer and shown here, because a
          model reaching for one is a defect worth seeing rather than an error to
          swallow quietly. */}
      {turn.rejectedCitations.length > 0 ? (
        <p className="mt-2 rounded-md border border-rose-200 bg-rose-50 px-2 py-1.5 text-[11px] text-rose-800">
          {turn.rejectedCitations.length} identifier(s) were cited that nothing retrieved, and have
          been removed: {turn.rejectedCitations.join(', ')}.
        </p>
      ) : null}

      {turn.notes.length > 0 ? (
        <ul className="mt-2 space-y-0.5">
          {turn.notes.map((note, index) => (
            <li key={`${turn.id}-n-${index}`} className="text-[11px] text-slate-500">
              {note}
            </li>
          ))}
        </ul>
      ) : null}

      {turn.retrievalBasis ? (
        <p className="mt-2 text-[11px] text-slate-500">{turn.retrievalBasis}</p>
      ) : null}
    </div>
  )
}
