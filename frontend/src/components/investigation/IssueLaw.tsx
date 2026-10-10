/**
 * What the law says about an issue: the provision it rests on, or what the
 * search of the regulations returned for it and why none was established.
 *
 * Always shown. It used to appear only where a provision had been established
 * as the issue's basis - rare, by design - so most issues showed no article at
 * all and no reason, the same blank whether the regulations had been searched
 * and said nothing or had never been searched.
 *
 * Two things are kept apart because a tax authority has to keep them apart. A
 * provision that founds the issue was read against it and found to impose the
 * requirement it tests, or a person recorded it: that is an article the issue
 * rests on, and it goes in the issue's title. A provision the search returned
 * may be the governing one and may merely share the issue's vocabulary, so it
 * is shown for the auditor to read, labelled as what it is, and never in the
 * title.
 */

import { useState } from 'react'
import type { IssueBasis, IssueProvision } from '../../investigation/types'

const SOURCE_LABELS: Record<string, string> = {
  RETRIEVED: 'Founds this issue',
  DECLARED: 'Recorded in the rule schedule',
  AUDITOR: 'Set by an auditor',
}

/** An extract longer than this is folded to four lines until asked for. */
const FOLDED = 360

function Passage({ provision, founds }: { provision: IssueProvision; founds: boolean }) {
  const [open, setOpen] = useState(false)
  const long = provision.extract.length > FOLDED
  return (
    <article
      className={`rounded-lg border bg-white px-3 py-2.5 ${founds ? 'border-teal-200' : 'border-slate-200'}`}
    >
      <header className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5">
        <h5 className="text-xs font-semibold text-slate-900" dir="auto">
          {provision.article || 'Unnumbered passage'}
        </h5>
        {provision.title ? (
          <span className="text-[11px] text-slate-600" dir="auto">
            {provision.title}
          </span>
        ) : null}
      </header>
      {provision.document ? (
        <p className="text-[11px] text-slate-500" dir="auto">
          {provision.document}
        </p>
      ) : null}
      {provision.extract ? (
        <blockquote
          className={`mt-1.5 border-l-2 pl-2.5 text-xs leading-relaxed whitespace-pre-line text-slate-700 ${
            founds ? 'border-teal-300' : 'border-slate-200'
          } ${open || !long ? '' : 'line-clamp-4'}`}
          dir="auto"
        >
          {provision.extract}
        </blockquote>
      ) : null}
      <footer className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-0.5 text-[10px] text-slate-500">
        {/* The corpus's own identifier first: it is what an auditor quotes to
            send somebody to the passage, and it survives re-ingestion. */}
        {provision.citationId ? (
          <span className="rounded bg-slate-100 px-1 py-0.5 font-mono">{provision.citationId}</span>
        ) : null}
        {provision.effectiveFrom ? (
          <span>
            In force from {provision.effectiveFrom}
            {provision.effectiveTo ? ` to ${provision.effectiveTo}` : ''}
          </span>
        ) : null}
        {long ? (
          <button
            type="button"
            onClick={() => setOpen((value) => !value)}
            className="font-medium text-teal-700 hover:underline"
          >
            {open ? 'Show less' : 'Show the whole extract'}
          </button>
        ) : null}
      </footer>
    </article>
  )
}

export function IssueLaw({ basis }: { basis: IssueBasis | null }) {
  if (basis === null) {
    return <p className="text-slate-500">Nothing has been looked up for this issue yet.</p>
  }

  if (basis.established) {
    return (
      <div className="space-y-2">
        <p className="flex flex-wrap items-center gap-2">
          <span className="rounded-full bg-teal-50 px-2 py-0.5 text-[10px] font-semibold text-teal-800 ring-1 ring-teal-200">
            {SOURCE_LABELS[basis.source] ?? SOURCE_LABELS.RETRIEVED}
          </span>
          {/* A recorded article may come with no passage behind it - the
              schedule names it and the corpus was not asked - so the name is
              all there is to show, and it is shown. */}
          {basis.provisions.length === 0 ? (
            <span className="text-xs font-semibold text-slate-900">{basis.articles.join(', ')}</span>
          ) : null}
        </p>
        {basis.provisions.map((provision, index) => (
          <Passage key={provision.citationId || `${provision.article}-${index}`} provision={provision} founds />
        ))}
        {basis.requirement ? (
          <p className="text-xs leading-relaxed text-slate-700">
            <span className="font-medium text-slate-900">What it requires: </span>
            {basis.requirement}
          </p>
        ) : null}
        {basis.reason ? <p className="text-[11px] leading-relaxed text-slate-500">{basis.reason}</p> : null}
        {basis.retrieved.length > 0 ? (
          <details className="text-xs">
            <summary className="cursor-pointer text-[11px] font-medium text-slate-600">
              Also returned by the search ({basis.retrieved.length})
            </summary>
            <div className="mt-2 space-y-2">
              {basis.retrieved.map((provision, index) => (
                <Passage key={provision.citationId || `${provision.article}-${index}`} provision={provision} founds={false} />
              ))}
            </div>
          </details>
        ) : null}
      </div>
    )
  }

  if (basis.retrieved.length > 0) {
    return (
      <div className="space-y-2">
        <p className="flex flex-wrap items-center gap-2">
          <span className="rounded-full bg-amber-50 px-2 py-0.5 text-[10px] font-semibold text-amber-800 ring-1 ring-amber-200">
            Retrieved for this issue · not established as its basis
          </span>
        </p>
        {basis.reason ? <p className="text-[11px] leading-relaxed text-slate-600">{basis.reason}</p> : null}
        {basis.retrieved.map((provision, index) => (
          <Passage key={provision.citationId || `${provision.article}-${index}`} provision={provision} founds={false} />
        ))}
      </div>
    )
  }

  return (
    <p className="rounded-lg border border-dashed border-slate-300 bg-white px-3 py-2 text-[11px] leading-relaxed text-slate-600">
      {basis.reason || 'No provision has been looked up for this issue yet.'}
    </p>
  )
}
