import { useEffect, useState } from 'react'
import { api } from '../lib/api'
import type { ValidationRule, ValidationRuleGroup } from '../types'
import { ChevronIcon } from './Icons'
import { StateNotice } from './StateNotice'

/**
 * What the platform checks, before any case is open.
 *
 * A reference page, not a workflow. It answers one question - "what does this
 * thing actually examine on a purchase register" - and it answers it from the
 * registries the engine runs from, so it cannot drift into describing a rule
 * that was removed or missing one that was added.
 *
 * Documents with no rule are listed and marked. That is the whole point of a
 * transparency page: a reader can only calibrate what a green screen means if
 * they can see where nothing is looking.
 */
export function ValidationRulesPage() {
  const [groups, setGroups] = useState<ValidationRuleGroup[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [open, setOpen] = useState<Set<string>>(new Set())

  useEffect(() => {
    let cancelled = false
    api.getValidationRules()
      .then((value) => {
        if (cancelled) return
        setGroups(value)
        // The first document with rules opens, so the page shows a table
        // rather than a row of closed headings.
        const first = value.find((group) => group.rules.length > 0)
        if (first) setOpen(new Set([first.documentKind]))
      })
      .catch((cause: unknown) => {
        if (!cancelled) {
          setError(cause instanceof Error ? cause.message : 'Could not load the validation rules.')
        }
      })
    return () => { cancelled = true }
  }, [])

  function toggle(key: string) {
    setOpen((current) => {
      const next = new Set(current)
      if (next.has(key)) next.delete(key)
      else next.add(key)
      return next
    })
  }

  const total = groups?.reduce((sum, group) => sum + group.rules.length, 0) ?? 0

  return (
    <div className="mx-auto w-full max-w-[1200px] px-6 py-8 lg:px-8">
      <header>
        <h1 className="text-2xl font-semibold tracking-tight text-slate-900">Validation rules</h1>
        <p className="mt-1 text-sm text-slate-500">
          The deterministic checks the platform runs, grouped by the document each one reads.
        </p>
      </header>

      <p className="mt-5 rounded-xl border border-slate-200 bg-white px-5 py-4 text-sm leading-relaxed text-slate-700">
        These are deterministic validation rules used to identify data, calculation and consistency
        issues. They do not represent audit findings. The AI Investigation uses validation results
        together with reconciliation, available evidence and applicable regulations to investigate
        potential issues and support the auditor.
      </p>

      {error ? (
        <div className="mt-5">
          <StateNotice tone="error" title="Could not load the rules" message={error} />
        </div>
      ) : null}

      {!groups && !error ? (
        <div className="mt-5">
          <StateNotice tone="loading" title="Loading" message="Fetching the rule catalogue." />
        </div>
      ) : null}

      {groups ? (
        <>
          <p className="mt-5 mb-3 text-xs leading-relaxed text-slate-500">
            {total} check(s) across {groups.filter((group) => group.rules.length > 0).length} document
            type(s). A rule comparing two documents is listed under both, and names the other.
            {' '}Rules the rulebook states carry a condition and the difference they tolerate; the
            further checks the platform runs state what they examine, and several of those measure
            something an auditor judges rather than test a threshold.
          </p>

          <div className="space-y-3">
            {groups.map((group) => (
              <DocumentGroup
                key={group.documentKind}
                group={group}
                isOpen={open.has(group.documentKind)}
                onToggle={() => toggle(group.documentKind)}
              />
            ))}
          </div>

          <p className="mt-5 text-xs leading-relaxed text-slate-500">
            Anything else an auditor attaches — contracts, export documentation, payment evidence and
            the rest — is held against the case and read by a person. No deterministic rule examines
            it, which is not the same as it having passed one.
          </p>
        </>
      ) : null}
    </div>
  )
}

function DocumentGroup({
  group, isOpen, onToggle,
}: { group: ValidationRuleGroup; isOpen: boolean; onToggle: () => void }) {
  const empty = group.rules.length === 0
  const stated = group.rules.filter((rule) => rule.expectedCondition).length

  // A group with nothing to open is not a control. Rendering it as a disabled
  // button put the one sentence that matters - that nothing checks this
  // document - inside something a keyboard user tabs straight past, and claimed
  // through aria-expanded that it expands.
  if (empty) {
    return (
      <section className="rounded-xl border border-slate-200 bg-white px-5 py-3.5 pl-12">
        <h2 className="text-sm font-semibold text-slate-900">{group.label}</h2>
        <p className="text-xs text-slate-500">
          The platform reads this document, and no deterministic rule examines it.
        </p>
      </section>
    )
  }

  return (
    <section className="overflow-hidden rounded-xl border border-slate-200 bg-white">
      <button
        type="button"
        onClick={onToggle}
        aria-expanded={isOpen}
        className="flex w-full items-center gap-3 px-5 py-3.5 text-left transition hover:bg-slate-50"
      >
        <ChevronIcon
          className={`h-4 w-4 shrink-0 text-slate-400 transition ${isOpen ? '' : '-rotate-90'}`}
        />
        <span className="min-w-0 flex-1">
          <span className="block text-sm font-semibold text-slate-900">{group.label}</span>
          <span className="block text-xs text-slate-500">
            {group.rules.length} check(s) · {stated} state a condition to meet
          </span>
        </span>
      </button>

      {isOpen ? <RuleTable rules={group.rules} /> : null}
    </section>
  )
}

function RuleTable({ rules }: { rules: ValidationRule[] }) {
  return (
    <div className="overflow-x-auto border-t border-slate-200">
      <table className="w-full min-w-[860px] text-left text-xs">
        <thead className="bg-slate-50 text-[10px] tracking-wide text-slate-500 uppercase">
          <tr>
            <th className="px-5 py-2 font-medium">Rule</th>
            <th className="px-3 py-2 font-medium">What is checked</th>
            <th className="px-3 py-2 font-medium">Expected condition</th>
            <th className="px-3 py-2 font-medium">Severity / type</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-100">
          {rules.map((rule) => (
            <tr key={rule.code} className="align-top">
              <td className="px-5 py-2.5">
                <span className="block font-mono text-[11px] font-semibold text-slate-700">
                  {rule.code}
                </span>
                {rule.name ? (
                  <span className="mt-0.5 block text-slate-700">{rule.name}</span>
                ) : null}
                {rule.alsoRequires.length > 0 ? (
                  /* "Needs" and "applies to" are different claims. A
                     reconciliation waits for both sides; a rule that merely
                     covers several documents runs over whichever are there, and
                     calling the others required would describe a check that is
                     running as one that is blocked. */
                  <span className="mt-0.5 block text-[11px] text-slate-400">
                    {rule.requiresAll ? 'also needs ' : 'also applies to '}
                    {rule.alsoRequires.join(', ')}
                  </span>
                ) : null}
              </td>
              <td className="px-3 py-2.5 text-slate-600">{rule.whatIsChecked}</td>
              <td className="px-3 py-2.5">
                {rule.expectedCondition ? (
                  <>
                    <span className="font-mono text-[11px] break-words text-slate-700">
                      {rule.expectedCondition}
                    </span>
                    {rule.tolerance ? (
                      <span className="mt-0.5 block text-[11px] text-slate-500">
                        tolerance {rule.tolerance}
                      </span>
                    ) : null}
                  </>
                ) : (
                  /* Not every check reduces to a threshold. A share of zero-VAT
                     sales worth a question has none, and writing one in to fill
                     the column would state a rule nobody wrote. */
                  <span className="text-slate-400">
                    No single threshold — the check reports what it measured
                  </span>
                )}
              </td>
              <td className="px-3 py-2.5">
                <SeverityChip severity={rule.severity} />
                {/* The rulebook's rules are categorised by the same word that
                    describes what they check, and printing it in both columns
                    made every reconciliation row say "Reconciliation" twice. */}
                {rule.category === rule.whatIsChecked ? null : (
                  <span className="mt-0.5 block text-[11px] text-slate-500">{rule.category}</span>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

const SEVERITY_TONES: Record<string, string> = {
  Critical: 'bg-rose-50 text-rose-700 ring-rose-200',
  High: 'bg-amber-50 text-amber-800 ring-amber-200',
  Medium: 'bg-sky-50 text-sky-700 ring-sky-200',
  Low: 'bg-slate-100 text-slate-600 ring-slate-200',
  Informational: 'bg-slate-100 text-slate-500 ring-slate-200',
}

function SeverityChip({ severity }: { severity: string }) {
  const tone = SEVERITY_TONES[severity] ?? SEVERITY_TONES.Low
  return (
    <span className={`inline-flex rounded px-1.5 py-0.5 text-[10px] font-medium ring-1 ${tone}`}>
      {severity}
    </span>
  )
}
