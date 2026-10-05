/**
 * Which provision founds a check, and where that answer came from.
 *
 * An auditor reported that many of the articles on screen were the wrong ones,
 * and they were: a flag's basis used to be the top two hits of a similarity
 * search over its topic words, written straight onto the finding. Nothing had
 * read them against the check.
 *
 * So this shows two things and never one. The article, and **where it came
 * from** - because where an answer came from is what a reader needs in order to
 * judge it, and the old screen showed a retrieved guess in exactly the same
 * type as a transcribed citation.
 *
 * Four sources, and they are not interchangeable:
 *
 * `DECLARED`   somebody wrote it down in an approved document. The strongest,
 *              and not this platform's judgement at all.
 * `AUDITOR`    a person overruled what was retrieved, and signed it.
 * `RETRIEVED`  found in the corpus and read against the check by a model. Real,
 *              checkable, and weaker than the two above.
 * none         no basis established - which is a real answer and is shown as
 *              one, with the reason. A check may have no regulatory basis; it
 *              may not have one nobody chose.
 */

import { useState } from 'react'
import type { CheckBasis } from '../../investigation/types'
import { Chip } from './primitives'

/** What each source is called, and how strongly it reads. */
const SOURCES: Record<string, { label: string; tone: string; title: string }> = {
  DECLARED: {
    label: 'From the approved schedule',
    tone: 'bg-brand-50 text-brand-700 ring-brand-200',
    title: 'Transcribed from the document the audit works to. Not retrieved, and not this platform’s judgement.',
  },
  AUDITOR: {
    label: 'Established by the auditor',
    tone: 'bg-brand-50 text-brand-700 ring-brand-200',
    title: 'A person overruled what was retrieved and signed for it.',
  },
  RETRIEVED: {
    label: 'Retrieved and read against this check',
    tone: 'bg-sky-50 text-sky-700 ring-sky-200',
    title: 'Found in the loaded regulations and judged to found this check. Checkable, and weaker than a recorded citation.',
  },
  NOT_ESTABLISHED: {
    label: 'Not established',
    tone: 'bg-slate-100 text-slate-600 ring-slate-200',
    title: 'Nothing has been established as founding this check.',
  },
}

export function RegulatoryBasis({
  basis,
  compact = false,
}: {
  basis: CheckBasis
  /** One line and nothing else, for a row in a list. */
  compact?: boolean
}) {
  const [open, setOpen] = useState(false)
  const source = SOURCES[basis.source] ?? SOURCES.NOT_ESTABLISHED

  if (compact) {
    return (
      <span className="inline-flex items-center gap-1.5">
        <span
          className={`text-xs ${basis.established ? 'font-medium text-slate-800' : 'text-slate-500 italic'}`}
        >
          {basis.sentence}
        </span>
        <Chip label={source.label} tone={source.tone} title={source.title} />
      </span>
    )
  }

  return (
    <div className="rounded-lg border border-slate-200 bg-white px-4 py-3">
      <div className="flex flex-wrap items-baseline gap-x-2 gap-y-1">
        <span className="text-[11px] font-medium tracking-wide text-slate-500 uppercase">
          Regulatory basis
        </span>
        <span
          className={`text-sm ${basis.established ? 'font-medium text-slate-900' : 'text-slate-500 italic'}`}
        >
          {basis.sentence}
        </span>
        <Chip label={source.label} tone={source.tone} title={source.title} />
        {/* How well the corpus answered - never how sure anything is that the
            taxpayer broke the rule. Those are different questions and only the
            first is answered here. */}
        {basis.source === 'RETRIEVED' && basis.retrievalConfidence &&
        basis.retrievalConfidence !== 'NONE' ? (
          <Chip
            label={`Retrieval: ${basis.retrievalConfidence.toLowerCase()}`}
            tone="bg-slate-100 text-slate-600 ring-slate-200"
            title={basis.confidenceBasis}
          />
        ) : null}
      </div>

      {/* Why. On a check with no basis this is the whole content, and it is the
          part that distinguishes "the regulations do not found this" from
          "nobody has looked" - different things to do next. */}
      {basis.reason ? (
        <p className="mt-1.5 text-[11px] leading-relaxed text-slate-600">{basis.reason}</p>
      ) : null}

      {/* What the provision requires, in its own terms. Only where one founds
          the check: a requirement printed under "no basis" would read as one. */}
      {basis.established && basis.requirement ? (
        <p className="mt-1.5 border-l-2 border-brand-200 pl-2.5 text-[11px] leading-relaxed text-slate-700">
          {basis.requirement}
        </p>
      ) : null}

      {/* What retrieval had said, where a person overruled it. Both stay, so a
          reader can see that somebody disagreed and with what. */}
      {basis.source === 'AUDITOR' && basis.retrieved?.articles?.length ? (
        <p className="mt-1.5 text-[11px] leading-relaxed text-amber-800">
          Retrieval had proposed {basis.retrieved.articles.join(', ')}.
          {basis.overriddenBy ? ` Overruled by ${basis.overriddenBy}.` : null}
        </p>
      ) : null}

      {/* A model reaching for an identifier it was never given. Shown rather
          than swallowed: it is a defect worth seeing. */}
      {basis.rejectedCitations.length > 0 ? (
        <p className="mt-1.5 text-[11px] leading-relaxed text-amber-800">
          {basis.rejectedCitations.length} citation(s) were removed because they were never
          retrieved: {basis.rejectedCitations.join(', ')}.
        </p>
      ) : null}

      {basis.provisions.length > 0 ? (
        <>
          <button
            type="button"
            onClick={() => setOpen((was) => !was)}
            className="mt-1.5 text-[11px] font-medium text-brand-700 hover:text-brand-900"
          >
            {open ? 'Hide the text' : `Show the ${basis.provisions.length} provision(s)`}
          </button>
          {open ? (
            <ul className="mt-2 space-y-2 border-t border-slate-100 pt-2">
              {basis.provisions.map((provision) => (
                <li key={provision.citationId}>
                  <div className="flex flex-wrap items-baseline gap-x-2 text-[11px] text-slate-500">
                    <span className="font-medium text-slate-800">{provision.article}</span>
                    <span>{provision.document}</span>
                    {/* The identifier a reader resolves it by. A citation
                        nobody can look up is a claim, not a reference. */}
                    <span className="font-mono">{provision.citationId}</span>
                    {provision.effectiveFrom ? (
                      <span>in force from {provision.effectiveFrom}</span>
                    ) : null}
                  </div>
                  <p className="mt-0.5 text-[11px] leading-relaxed text-slate-600">
                    {provision.extract}
                  </p>
                </li>
              ))}
            </ul>
          ) : null}
        </>
      ) : null}
    </div>
  )
}
