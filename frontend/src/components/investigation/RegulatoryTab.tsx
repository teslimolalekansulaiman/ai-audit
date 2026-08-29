import { humanise } from '../../investigation/display'
import type { Citation, RegulatoryView } from '../../investigation/types'
import { Chip, EmptyState, Notice, Panel } from './primitives'

const APPLICABILITY_TONE: Record<string, string> = {
  /** Nobody has looked. Distinct from having looked and found nothing. */
  NOT_ASSESSED: 'bg-slate-100 text-slate-500 ring-slate-200',
  POTENTIALLY_APPLICABLE: 'bg-sky-50 text-sky-700 ring-sky-200',
  SUPPORTED: 'bg-brand-50 text-brand-700 ring-brand-200',
  NOT_SUPPORTED: 'bg-slate-100 text-slate-500 ring-slate-200',
  INSUFFICIENT_EVIDENCE: 'bg-amber-50 text-amber-800 ring-amber-200',
  NOT_APPLICABLE: 'bg-slate-100 text-slate-500 ring-slate-200',
}

/**
 * Where a citation came from, precisely enough to go and read it.
 *
 * The law is amended and both language texts are authoritative, so a reference
 * without its version and language is one an auditor cannot actually check.
 */
function Provenance({ citation }: { citation: Citation }) {
  const parts = [
    citation.corpusName,
    citation.corpusVersion,
    citation.language ? citation.language.toUpperCase() : '',
    citation.paragraph ? `¶ ${citation.paragraph}` : '',
  ].filter(Boolean)
  if (parts.length === 0 && !citation.citationId) return null
  return (
    <p className="mt-1 text-[10px] text-slate-400">
      {citation.citationId ? (
        <span className="mr-2 rounded bg-slate-100 px-1 py-0.5 font-mono text-slate-500">
          {citation.citationId}
        </span>
      ) : null}
      {parts.join(' · ')}
    </p>
  )
}

export function RegulatoryTab({ view }: { view: RegulatoryView }) {
  if (!view.corpusLoaded) {
    return (
      <EmptyState
        title="No regulatory corpus is loaded"
        message="Regulatory analysis is unavailable. The assistant will not cite regulations from memory — a fabricated article number is worse than none."
      />
    )
  }
  if (view.entries.length === 0) {
    return <EmptyState title="Nothing to analyse" message="Regulatory analysis appears once flags have been raised." />
  }

  return (
    <div className="space-y-4">
      <Notice tone="warn">
        Corpus in use: <span className="font-medium">{view.corpusName}</span>. Replace it with the official
        ZATCA sources before any real use — every citation below comes from this corpus and nowhere else.
      </Notice>

      {view.entries.map((entry) => (
        <Panel
          key={entry.flagCode}
          title={entry.flagTitle}
          subtitle={entry.flagCode}
          action={<Chip label={humanise(entry.applicability)} tone={APPLICABILITY_TONE[entry.applicability]} />}
        >
          <div className="grid gap-4 px-5 py-4 sm:grid-cols-2">
            <Section title="Facts established" items={entry.factsEstablished} empty="Nothing established yet." />
            <Section title="Conditions to establish" items={entry.conditions} empty="None outstanding." />
            <Section title="Evidence available" items={entry.evidenceAvailable} empty="None." />
            <Section title="Evidence missing" items={entry.evidenceMissing} empty="Nothing outstanding." />
          </div>

          {entry.citations.length > 0 ? (
            <div className="border-t border-slate-200 px-5 py-4">
              <h4 className="text-xs font-semibold tracking-wide text-slate-500 uppercase">Relevant regulation</h4>
              <ul className="mt-2 space-y-3">
                {entry.citations.map((citation, index) => (
                  <li key={index} className="rounded-lg border border-sky-200 bg-sky-50/50 px-3 py-2.5">
                    <p className="text-xs font-medium text-slate-800">{citation.article}</p>
                    <p className="mt-1 text-xs leading-relaxed text-slate-600">{citation.extract}</p>
                    <p className="mt-1.5 text-[10px] text-slate-500">
                      {citation.sourceDocument} · {citation.relevance}
                    </p>
                    <Provenance citation={citation} />
                  </li>
                ))}
              </ul>
            </div>
          ) : null}
        </Panel>
      ))}
    </div>
  )
}

function Section({ title, items, empty }: { title: string; items: string[]; empty: string }) {
  return (
    <div>
      <h4 className="text-xs font-semibold tracking-wide text-slate-500 uppercase">{title}</h4>
      <ul className="mt-1.5 space-y-1 text-xs text-slate-600">
        {items.length === 0 ? <li className="text-slate-400">{empty}</li>
          : items.map((item, index) => <li key={index}>· {item}</li>)}
      </ul>
    </div>
  )
}
