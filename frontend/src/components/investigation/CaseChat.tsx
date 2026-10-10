import { useEffect, useRef, useState } from 'react'
import { investigationApi } from '../../investigation/api'
import type { ChatLookup, ChatMessage, ChatView } from '../../investigation/types'
import { CloseIcon, SparkIcon } from '../Icons'

/**
 * Asking questions about the open case, from anywhere in it.
 *
 * A panel rather than a tab, because the questions worth asking come up while
 * looking at something else: the flag you are reading, the figure you are
 * checking. Making it a destination would mean leaving the thing that prompted
 * the question.
 */
export function CaseChat({
  caseId,
  round,
  open,
  question,
  onQuestionChange,
  onClose,
}: {
  caseId: string
  round: number | null
  open: boolean
  /**
   * The composer's text, owned by the workspace.
   *
   * "Ask AI about this issue" writes a question here and opens the panel. It
   * lands in the composer rather than being sent for the auditor: they may
   * want to reword it, and a chat that asks on their behalf is a chat that put
   * words in their mouth. The workspace holds the text because the workspace
   * is where that click happens - a seed prop reconciled into local state
   * would be the same value living in two places.
   */
  question: string
  onQuestionChange: (question: string) => void
  onClose: () => void
}) {
  const [view, setView] = useState<ChatView | null>(null)
  const [asking, setAsking] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const endRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!open) return
    let cancelled = false
    investigationApi
      .chat(caseId)
      .then((value) => { if (!cancelled) setView(value) })
      .catch(() => { if (!cancelled) setError('Could not load the conversation.') })
    return () => { cancelled = true }
  }, [caseId, open])

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' })
  }, [view?.messages.length])

  async function ask(text: string) {
    const asked = text.trim()
    if (!asked || asking) return
    setAsking(true)
    setError(null)
    onQuestionChange('')
    try {
      setView(await investigationApi.askAboutCase(caseId, asked, round))
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not ask that.')
    } finally {
      setAsking(false)
    }
  }

  if (!open) return null

  const messages = view?.messages ?? []
  return (
    <aside
      aria-label="Ask about this case"
      className="fixed right-0 bottom-0 z-40 flex h-[min(70vh,640px)] w-full max-w-md flex-col
                 rounded-tl-xl border border-slate-200 bg-white shadow-2xl sm:right-6"
    >
      <header className="flex items-start justify-between gap-3 border-b border-slate-200 px-4 py-3">
        <div className="min-w-0">
          <h2 className="text-sm font-semibold text-slate-900">Ask about this case</h2>
          <p className="mt-0.5 text-xs text-slate-500">
            Answers come from this case's own data. Nothing asked here changes it.
          </p>
        </div>
        <button type="button" onClick={onClose} aria-label="Close"
                className="rounded p-1 text-slate-400 transition hover:bg-slate-100 hover:text-slate-600">
          <CloseIcon className="h-4 w-4" />
        </button>
      </header>

      <div className="flex-1 space-y-3 overflow-y-auto px-4 py-3">
        {messages.length === 0 ? (
          <p className="text-xs text-slate-500">
            Ask what this case holds, why something was flagged, or whether a figure is right.
          </p>
        ) : null}
        {messages.map((message) => (
          <Bubble key={message.id} message={message} />
        ))}
        {asking ? <Thinking /> : null}
        {error ? <p className="text-xs text-rose-600">{error}</p> : null}
        <div ref={endRef} />
      </div>

      {/* Derived from the case, not a fixed list: offering "what's missing?" on
          a case with no outstanding request teaches the auditor that the panel
          does not know anything, which is the impression worth avoiding. */}
      {view && view.suggestions.length > 0 && messages.length === 0 ? (
        <div className="flex flex-wrap gap-1.5 border-t border-slate-100 px-4 py-2.5">
          {view.suggestions.map((suggestion) => (
            <button
              key={suggestion}
              type="button"
              disabled={asking}
              onClick={() => ask(suggestion)}
              className="rounded-full border border-slate-200 px-2.5 py-1 text-[11px] text-slate-600
                         transition hover:border-brand-300 hover:bg-brand-50 hover:text-brand-700"
            >
              {suggestion}
            </button>
          ))}
        </div>
      ) : null}

      <form
        className="flex items-end gap-2 border-t border-slate-200 px-4 py-3"
        onSubmit={(event) => { event.preventDefault(); ask(question) }}
      >
        <textarea
          rows={2}
          value={question}
          disabled={asking}
          onChange={(event) => onQuestionChange(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === 'Enter' && !event.shiftKey) { event.preventDefault(); ask(question) }
          }}
          placeholder="Where does this case stand?"
          className="min-w-0 flex-1 resize-none rounded-lg border border-slate-200 px-3 py-2 text-sm
                     text-slate-900 placeholder:text-slate-400 focus:border-brand-400 focus:outline-none"
        />
        <button type="submit" className="btn-primary shrink-0" disabled={asking || !question.trim()}>
          Ask
        </button>
      </form>
    </aside>
  )
}

/** The lead paragraph and the points, as the platform laid them out.
 *
 * The body carries one point per line behind a marker that Python writes, so
 * this needs no parser and no markdown: a line that starts with the marker is a
 * point, everything else is prose. Asking a model to lay out its own answer was
 * tried twice and produced a wall of text both times - it is holding a
 * formatting rule in mind while reasoning about an audit, and it loses.
 *
 * Real list semantics rather than indented text, so a screen reader announces
 * five findings as five findings.
 */
const POINT = '- '

function AnswerBody({ body }: { body: string }) {
  const lines = body.split('\n')
  const blocks: Array<{ kind: 'prose'; text: string } | { kind: 'points'; items: string[] }> = []
  for (const line of lines) {
    if (line.startsWith(POINT)) {
      const item = line.slice(POINT.length).trim()
      const last = blocks[blocks.length - 1]
      if (last && last.kind === 'points') last.items.push(item)
      else blocks.push({ kind: 'points', items: [item] })
      continue
    }
    if (!line.trim()) continue
    blocks.push({ kind: 'prose', text: line })
  }
  if (blocks.length === 0) return null
  return (
    <div className="space-y-2">
      {blocks.map((block, index) =>
        block.kind === 'prose' ? (
          <p key={index} className="whitespace-pre-wrap">{block.text}</p>
        ) : (
          <ul key={index} className="space-y-1">
            {block.items.map((item, position) => (
              <li key={position} className="flex gap-1.5">
                <span aria-hidden="true" className="mt-[3px] h-1 w-1 shrink-0 rounded-full bg-current opacity-40" />
                <span className="min-w-0">{item}</span>
              </li>
            ))}
          </ul>
        ),
      )}
    </div>
  )
}

/** That the panel is working, while it is.
 *
 * A question here takes tens of seconds: the platform measures a population or
 * reads a provision before it answers, and one line of grey text for the whole
 * of that is hard to tell from a panel that has stopped. This sits where the
 * answer will appear and in the shape it will take, so the wait reads as a reply
 * being written rather than as nothing happening.
 *
 * It says one thing throughout and never names a step. The request is a single
 * call from here, so "searching the regulation" would be a progress bar for work
 * nobody is tracking - and the round's progress endpoint exists precisely
 * because that is not free to know.
 */
function Thinking() {
  return (
    <div className="flex justify-start">
      <div className="max-w-[85%] rounded-lg border border-slate-200 bg-slate-50 px-3 py-2">
        <span className="flex items-center gap-1.5" role="status" aria-live="polite">
          <span className="sr-only">Working through the case data</span>
          {DOT_DELAYS.map((delay) => (
            <span
              key={delay}
              aria-hidden="true"
              className="h-1.5 w-1.5 animate-pulse rounded-full bg-slate-400"
              style={{ animationDelay: delay, animationDuration: '1.1s' }}
            />
          ))}
          <span className="ml-1 text-xs text-slate-500">Working through the case data</span>
        </span>
      </div>
    </div>
  )
}

/** Staggered, so the three read as one motion rather than three blinks. */
const DOT_DELAYS = ['0ms', '180ms', '360ms']

function Bubble({ message }: { message: ChatMessage }) {
  const mine = message.role === 'auditor'
  return (
    <div className={mine ? 'flex justify-end' : 'flex justify-start'}>
      <div
        className={`max-w-[85%] rounded-lg px-3 py-2 text-sm ${
          mine
            ? 'bg-brand-600 text-white'
            : message.unanswered
              ? 'border border-amber-200 bg-amber-50 text-amber-900'
              : 'border border-slate-200 bg-slate-50 text-slate-800'
        }`}
      >
        <AnswerBody body={message.body} />
        {/* What the answer was built from. An answer worth acting on is one the
            auditor can go and check. */}
        {message.citations.length > 0 ? (
          <p className="mt-1.5 flex flex-wrap gap-1">
            {message.citations.map((reference) => (
              <span key={reference}
                    className="rounded bg-white px-1.5 py-0.5 font-mono text-[10px] text-slate-600
                               ring-1 ring-slate-200">
                {reference}
              </span>
            ))}
          </p>
        ) : null}
        <Lookups calls={message.toolCalls} />
      </div>
    </div>
  )
}

/** What the platform went and looked at before it answered.
 *
 * Folded away, because most of the time it is the answer the auditor wants and
 * not the working. Present at all because the whole argument for measuring a
 * figure rather than asserting it is that they can check it - and a measured
 * figure that arrives looking exactly like a recalled one has given up the
 * argument. It also shows the refusals: a question the platform could not put is
 * a thinner answer than it looks, and nothing else on the screen would say so.
 */
function Lookups({ calls }: { calls: ChatLookup[] }) {
  if (calls.length === 0) return null
  const refused = calls.filter((call) => !call.ok).length
  return (
    <details className="mt-1.5">
      <summary className="cursor-pointer text-[10px] text-slate-500 hover:text-slate-700">
        Looked up {calls.length} {calls.length === 1 ? 'thing' : 'things'}
        {refused > 0 ? ` · ${refused} could not be answered` : ''}
      </summary>
      <ul className="mt-1 space-y-0.5">
        {calls.map((call, index) => (
          <li key={`${call.tool}-${index}`} className="text-[10px] leading-snug">
            <span className="font-mono text-slate-600">{LOOKUP_NAMES[call.tool] ?? call.tool}</span>
            {call.ok ? null : <span className="text-amber-700"> - {call.error}</span>}
          </li>
        ))}
      </ul>
    </details>
  )
}

/**
 * What each tool did, in an auditor's words rather than the registry's.
 *
 * A name missing here falls back to the tool's own, so adding a tool to the
 * allow-list never makes this list wrong - only less readable, which is visible
 * and fixable rather than silent.
 */
const LOOKUP_NAMES: Record<string, string> = {
  // Not a tool. The entry the chat records when the deployment declares tool
  // calling and the model refuses the request carrying it, so the answer that
  // follows is one produced without looking anything up - which the auditor
  // would otherwise have no way to tell from one where nothing needed looking up.
  tool_calling: 'Could not look anything up',
  article_coverage: 'What the sweep made of an article',
  bank_lines: 'Read bank statement lines',
  bank_movements: 'Who the money came from and went to',
  bank_pattern: 'Whether money stays in the account',
  check_arithmetic: 'Recomputed a calculation',
  invoice_sequence: 'Read how the invoices are numbered',
  measure: 'Measured a population',
  outstanding_requests: 'What is still outstanding',
  reading_answers: 'How descriptions were classified',
  regulation_search: 'Searched the regulation',
  rule_exceptions: 'What a rule found',
  sample_rows: 'Sampled rows',
  trial_balance: 'Read the trial balance accounts',
  validation_checks: 'What the validation checks found',
  vat_return_boxes: 'The VAT return boxes',
}

/** The button that opens the panel. Lives beside the tabs. */
export function CaseChatButton({ open, onToggle }: { open: boolean; onToggle: () => void }) {
  return (
    <button
      type="button"
      onClick={onToggle}
      aria-expanded={open}
      className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 px-2.5 py-1.5
                 text-xs font-medium text-slate-600 transition hover:border-brand-300
                 hover:bg-brand-50 hover:text-brand-700"
    >
      <SparkIcon className="h-3.5 w-3.5" />
      Ask about this case
    </button>
  )
}
