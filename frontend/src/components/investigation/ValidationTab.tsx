import { useState } from 'react'
import { investigationApi } from '../../investigation/api'
import { RULE_STATUS_STYLES, count, humanise, sar } from '../../investigation/display'
import type { RuleExceptionRow, RuleResult, ValidationView } from '../../investigation/types'
import { ChevronIcon } from '../Icons'
import { Chip, EmptyState, Figure } from './primitives'

export function ValidationTab({
  caseId,
  round,
  view,
}: {
  caseId: string
  round: number | null
  view: ValidationView
}) {
  const [open, setOpen] = useState<Set<string>>(new Set())

  if (view.sections.length === 0) {
    return (
      <EmptyState
        title="No analysis yet"
        message="Run the initial investigation from Data & Documents to produce validation results."
      />
    )
  }

  function toggle(key: string) {
    setOpen((current) => {
      const next = new Set(current)
      if (next.has(key)) next.delete(key)
      else next.add(key)
      return next
    })
  }

  const totals = view.totals as Record<string, number>

  return (
    <div className="space-y-4">
      <p className="text-sm text-slate-600">
        <span className="font-medium text-slate-900">{count(totals.rules_executed ?? 0)} checks executed</span>
        {' · '}{count(totals.rules_passed ?? 0)} passed{' · '}
        {count(totals.rules_warning ?? 0)} warnings{' · '}
        {count(totals.rules_exception ?? 0)} require review{' · '}
        {count(totals.rules_not_run ?? 0)} not run
      </p>

      {view.sections.map((section) => {
        const isOpen = open.has(section.key)
        return (
          <section key={section.key} className="overflow-hidden rounded-xl border border-slate-200 bg-white">
            <button
              type="button"
              onClick={() => toggle(section.key)}
              className="flex w-full items-center gap-3 px-5 py-3.5 text-left transition hover:bg-slate-50"
            >
              <ChevronIcon className={`h-4 w-4 shrink-0 text-slate-400 transition ${isOpen ? '' : '-rotate-90'}`} />
              <span className="min-w-0 flex-1">
                <span className="block text-sm font-semibold text-slate-900">{section.label}</span>
                <span className="block text-xs text-slate-500">
                  {section.available
                    ? `${count(section.recordsAnalysed)} analysed · ${section.passed} passed · ${section.warnings} warnings · ${section.exceptions} require review`
                    : `Not analysed · ${section.notRun} check(s) awaiting data`}
                </span>
              </span>
              <SeverityBar section={section} />
            </button>

            {isOpen ? (
              <div className="divide-y divide-slate-100 border-t border-slate-200">
                {section.results.map((result) => (
                  <RuleRow key={result.ruleCode} caseId={caseId} round={round} result={result} />
                ))}
              </div>
            ) : null}
          </section>
        )
      })}
    </div>
  )
}

function SeverityBar({ section }: { section: ValidationView['sections'][number] }) {
  const total = section.passed + section.warnings + section.exceptions + section.notRun || 1
  const segments = [
    { value: section.passed, className: 'bg-brand-500' },
    { value: section.warnings, className: 'bg-amber-400' },
    { value: section.exceptions, className: 'bg-rose-500' },
    { value: section.notRun, className: 'bg-slate-300' },
  ]
  return (
    <span className="hidden h-1.5 w-32 shrink-0 overflow-hidden rounded-full bg-slate-100 sm:flex">
      {segments.map((segment, index) =>
        segment.value > 0 ? (
          <span key={index} className={segment.className} style={{ width: `${(segment.value / total) * 100}%` }} />
        ) : null,
      )}
    </span>
  )
}

function RuleRow({ caseId, round, result }: { caseId: string; round: number | null; result: RuleResult }) {
  const [rows, setRows] = useState<RuleExceptionRow[] | null>(null)
  const [loading, setLoading] = useState(false)

  async function loadExceptions() {
    if (rows !== null) { setRows(null); return }
    setLoading(true)
    try {
      setRows(await investigationApi.ruleExceptions(caseId, result.ruleCode, round))
    } finally {
      setLoading(false)
    }
  }

  const tolerance = result.metrics?.tolerance

  return (
    <div className="px-5 py-3">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-mono text-[11px] font-semibold text-slate-500">{result.ruleCode}</span>
            <span className="text-sm text-slate-900">{result.ruleName}</span>
            <Chip label={humanise(result.status)} tone={RULE_STATUS_STYLES[result.status]} />
          </div>
          <p className="mt-1 text-xs text-slate-600">{result.summary || result.skippedReason}</p>
          {tolerance ? (
            <p className="mt-0.5 text-[11px] text-slate-400">Checked with tolerance ±SAR {tolerance}</p>
          ) : null}
        </div>
        <div className="flex shrink-0 items-center gap-4 text-right">
          {result.amountAffected ? (
            <span className="text-xs text-slate-500">
              Affected <Figure value={sar(result.amountAffected)} className="ml-1 text-xs text-slate-800" />
            </span>
          ) : null}
          {result.recordsAffected > 0 ? (
            <button type="button" onClick={loadExceptions} className="btn-ghost">
              {loading ? 'Loading…' : rows ? 'Hide' : `View ${count(result.recordsAffected)} exception(s)`}
            </button>
          ) : null}
        </div>
      </div>

      {rows && rows.length > 0 ? (
        <div className="mt-3 overflow-x-auto rounded-lg border border-slate-200">
          <table className="w-full min-w-[640px] text-left text-xs">
            <thead>
              <tr className="bg-slate-50 text-[11px] tracking-wide text-slate-500 uppercase">
                <th className="px-3 py-2 font-medium">Reference</th>
                {Object.keys(rows[0].computed).map((key) => (
                  <th key={key} className="px-3 py-2 font-medium">{humanise(key)}</th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {rows.slice(0, 25).map((row, index) => (
                <tr key={`${row.reference}-${index}`}>
                  <td className="px-3 py-1.5 font-mono text-[11px] text-slate-700">{row.reference}</td>
                  {Object.keys(rows[0].computed).map((key) => (
                    <td key={key} className="px-3 py-1.5 text-slate-600">{row.computed[key] ?? '—'}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
          {rows.length > 25 ? (
            <p className="border-t border-slate-100 px-3 py-2 text-[11px] text-slate-500">
              Showing 25 of {count(rows.length)} exceptions.
            </p>
          ) : null}
        </div>
      ) : null}
    </div>
  )
}
