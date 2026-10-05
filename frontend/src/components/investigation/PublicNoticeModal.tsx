/**
 * The notice about the taxpayer that somebody else publishes.
 *
 * At the end of the ladder - five letters out, nothing back, a decision
 * recorded on the silence - the department publishes a notice. This screen
 * assembles what that notice rests on and asks the auditor for the one part of
 * it the platform will not write.
 *
 * Two things it is careful to say out loud, because both are easy to assume
 * from a button that says "compose".
 *
 * **Nothing is published from here.** The platform has no access to any
 * publication channel and claims none. What this produces is a draft on the
 * correspondence, which the auditor edits, publishes themselves, and then comes
 * back and marks as sent - the same claim every other sent letter on the case
 * makes.
 *
 * **The accusation is the auditor's.** Everything the platform assembles is a
 * fact with a date somebody can check. What the taxpayer is *said to have
 * failed to do* is a judgement about a named company, in public, and it is not
 * derived, suggested or seeded. The box is empty and the notice will not
 * compose without it.
 */

import { useEffect, useState } from 'react'
import { investigationApi } from '../../investigation/api'
import { formatDay } from '../../lib/format'
import type { PublicNoticeProspect } from '../../investigation/types'
import { useModalDismiss } from '../../hooks/useModalDismiss'
import { StateNotice } from '../StateNotice'

/** The shape of a characterisation, with the substance blanked. */
const PLACEHOLDER = `For example:

The taxpayer has failed to provide records required for the audit of the period
stated, despite the requests and reminders listed below, and has not responded
to correspondence addressed to the officers of the company.`

export function PublicNoticeModal({
  caseId,
  onClose,
  onDrafted,
}: {
  caseId: string
  onClose: () => void
  /**
   * The draft that was just composed, so the composer opens on it.
   *
   * The id has to travel: the composer falls back to the first pending draft,
   * and a case already carrying a reminder draft would have left the auditor
   * looking at that one, with nothing to say the notice they had just composed
   * was somewhere behind a switcher.
   */
  onDrafted: (correspondenceId: string) => void
}) {
  const [prospect, setProspect] = useState<PublicNoticeProspect | null>(null)
  const [allegation, setAllegation] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  useModalDismiss(onClose)

  useEffect(() => {
    let cancelled = false
    investigationApi
      .publicNoticeProspect(caseId)
      .then((found) => { if (!cancelled) setProspect(found) })
      .catch((cause: unknown) => {
        if (!cancelled) {
          setError(cause instanceof Error ? cause.message : 'Could not read the record.')
        }
      })
    return () => { cancelled = true }
  }, [caseId])

  async function compose() {
    setBusy(true)
    setError(null)
    try {
      const drafted = await investigationApi.draftPublicNotice(caseId, allegation)
      onDrafted(drafted.id)
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not compose the notice.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-slate-900/50 p-4 backdrop-blur-sm">
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="public-notice-title"
        className="my-8 w-full max-w-3xl overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-2xl"
      >
        <header className="border-b border-slate-200 px-6 py-5">
          <h2 id="public-notice-title" className="text-lg font-semibold text-slate-900">
            Notice for publication
          </h2>
          <p className="mt-0.5 text-sm text-slate-600">
            A statement about this taxpayer, meant to be published rather than sent to them.
          </p>
        </header>

        <div className="space-y-6 px-6 py-5">
          <p className="rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900">
            Nothing is published from here. This composes a draft on the correspondence; you
            publish it yourself and then record that you did, exactly as with every other letter
            on this case.
          </p>

          {!prospect ? (
            error ? (
              <StateNotice tone="error" title="Could not open" message={error} />
            ) : (
              <p className="text-sm text-slate-500">Reading the record…</p>
            )
          ) : (
            <>
              {prospect.available ? null : (
                <p className="rounded-lg border border-slate-200 bg-slate-50 px-4 py-3 text-sm text-slate-700">
                  {prospect.reason}
                </p>
              )}

              <Record prospect={prospect} />

              {prospect.alreadyPublished > 0 || prospect.alreadyDrafted > 0 ? (
                <p className="text-xs text-slate-500">
                  {prospect.alreadyPublished > 0
                    ? `${prospect.alreadyPublished} notice(s) already recorded as published on this case. `
                    : ''}
                  {prospect.alreadyDrafted > 0
                    ? 'A notice is already drafted and waiting in the composer; composing again replaces it.'
                    : ''}
                </p>
              ) : null}

              <label className="block">
                <span className="text-xs font-semibold tracking-wide text-slate-600 uppercase">
                  What the taxpayer is said to have failed to do{' '}
                  <span className="text-rose-700">required</span>
                </span>
                <textarea
                  id="public-notice-allegation"
                  dir="auto"
                  rows={5}
                  value={allegation}
                  onChange={(event) => setAllegation(event.target.value)}
                  placeholder={PLACEHOLDER}
                  disabled={!prospect.available}
                  className="field-input mt-1 font-mono text-sm"
                />
                <span className="mt-1 block text-xs text-slate-500">
                  Your words, reproduced in the notice without a word changed. The platform does
                  not write this sentence and does not suggest one: whether a silence amounts to
                  something worth publishing about a named company is a judgement, not a
                  calculation.
                </span>
              </label>
            </>
          )}
        </div>

        <footer className="space-y-3 border-t border-slate-200 bg-slate-50 px-6 py-4">
          {error && prospect ? <p className="text-sm text-rose-800">{error}</p> : null}
          <div className="flex flex-wrap items-center justify-end gap-2">
            <span className="mr-auto text-xs text-slate-500">
              This composes a draft. Nothing is published.
            </span>
            <button type="button" className="btn-ghost" onClick={onClose}>
              Cancel
            </button>
            <button
              type="button"
              className="btn-primary"
              disabled={busy || !prospect?.available || !allegation.trim()}
              onClick={() => void compose()}
            >
              {busy ? 'Composing…' : 'Compose the notice'}
            </button>
          </div>
        </footer>
      </div>
    </div>
  )
}

/**
 * What the notice will carry, shown before the auditor writes the one part of
 * it that is theirs.
 *
 * Not decoration. Somebody about to publish an allegation against a named
 * company should be able to see, on the same screen, exactly which letters went
 * out and on what days - because that is what the notice will state, and
 * because a record that does not support the sentence is the thing to notice
 * before it is published rather than after.
 */
function Record({ prospect }: { prospect: PublicNoticeProspect }) {
  return (
    <div className="space-y-4">
      <div>
        <p className="text-xs font-semibold tracking-wide text-slate-600 uppercase">
          What the notice will state
        </p>
        {prospect.requests.length === 0 ? (
          <p className="mt-1 text-xs text-slate-500">
            No request to the taxpayer is on the record, so there is nothing for a notice to
            describe.
          </p>
        ) : (
          <ul className="mt-2 space-y-2">
            {prospect.requests.map((item) => (
              <li key={item.requestNumber} className="rounded-lg border border-slate-200 px-4 py-3">
                <p className="text-sm text-slate-900">
                  <span className="font-mono text-xs">{item.requestNumber}</span>
                  {item.sentOn ? ` · issued ${formatDay(item.sentOn)}` : ''}
                  {item.itemsAsked
                    ? ` · ${item.itemsOutstanding} of ${item.itemsAsked} outstanding`
                    : ' · no itemised asks recorded'}
                </p>
                {item.letters.length === 0 ? (
                  <p className="mt-1 text-xs text-slate-500">
                    Nothing has gone out chasing it.
                  </p>
                ) : (
                  <ul className="mt-1 space-y-0.5 text-xs text-slate-600">
                    {item.letters.map(([name, sent]) => (
                      <li key={`${name}-${sent}`}>
                        {name}, sent {formatDay(sent)}
                      </li>
                    ))}
                  </ul>
                )}
                {item.decided ? null : (
                  <p className="mt-1 text-xs text-amber-800">
                    No decision recorded on this request.
                  </p>
                )}
              </li>
            ))}
          </ul>
        )}
      </div>

      <div>
        <p className="text-xs font-semibold tracking-wide text-slate-600 uppercase">
          What it rests on
        </p>
        {prospect.basis.length === 0 ? (
          <p className="mt-1 text-xs text-slate-500">
            No decision on an unanswered request is recorded. A notice published ahead of the
            decision that justifies it is a notice ahead of its own basis, which is why one is
            required.
          </p>
        ) : (
          <ul className="mt-1 space-y-0.5 text-xs text-slate-600">
            {prospect.basis.map((item) => (
              <li key={item.requestNumber}>
                <span className="font-mono">{item.requestNumber}</span> · decided{' '}
                {item.decidedOn ? formatDay(item.decidedOn) : 'on a date not recorded'}
                {item.decidedBy ? ` by ${item.decidedBy}` : ''}
              </li>
            ))}
          </ul>
        )}
        {prospect.undecided.length ? (
          <p className="mt-1 text-xs text-slate-500">
            {prospect.undecided.join(', ')} {prospect.undecided.length === 1 ? 'has' : 'have'} no
            decision recorded. That does not stop the notice - a live request alongside a dead one
            is ordinary - but the notice will say so.
          </p>
        ) : null}
      </div>
    </div>
  )
}
