/**
 * Settling which suppliers sell the taxpayer goods from abroad.
 *
 * Each customs declaration is looked for among the purchases bought from these
 * suppliers and nowhere else, and no column says which they are: a supplier
 * abroad may sell services, and one at home may invoice in dollars and charge
 * VAT on every line. So each supplier is shown with what its lines state -
 * where it is, its currencies, the VAT it charged, what it sold - beside the
 * reading proposed for it, and nothing is matched on a supplier nobody agreed.
 *
 * The usual case is a proposal that is right, so accepting the screen as it
 * stands is one action; changing a supplier is choosing another answer.
 */

import { useCallback, useEffect, useMemo, useState } from 'react'
import { investigationApi } from '../../investigation/api'
import { count, sar } from '../../investigation/display'
import type { ImportSupplier, ImportSuppliersView } from '../../investigation/types'
import { Chip, Notice, Panel } from './primitives'

/** What each answer is called on this screen. */
const ANSWER_LABELS: Record<string, string> = {
  ENGAGES: 'Goods from abroad',
  NOT_ENGAGED: 'Not goods from abroad',
  UNCLEAR: 'Could not tell',
}

const AGREED_TONE = 'bg-brand-50 text-brand-700 ring-brand-200'
const PROPOSED_TONE = 'bg-sky-50 text-sky-700 ring-sky-200'
const UNREAD_TONE = 'bg-amber-50 text-amber-800 ring-amber-200'

/** "KSA on 12; UK on 1", or what was not stated. */
function counted(values: { value: string; lines: number }[], unstated: number, of: number): string {
  if (values.length === 0) return `not stated on any of its ${count(of)} line(s)`
  const said = values.map((item) => `${item.value} on ${count(item.lines)}`).join('; ')
  return unstated > 0 ? `${said}; not stated on ${count(unstated)}` : said
}

function vatSaid(supplier: ImportSupplier): string {
  const parts = [`charged on ${count(supplier.charging)} of ${count(supplier.lines)}`]
  if (supplier.rates.length > 0) {
    parts.push(supplier.rates.map((rate) => `${rate.value} of the net on ${count(rate.lines)}`).join('; '))
  }
  if (supplier.notCharging > 0) parts.push(`nil on ${count(supplier.notCharging)}`)
  if (supplier.vatUnstated > 0) parts.push(`not stated on ${count(supplier.vatUnstated)}`)
  return parts.join(', ')
}

export function ImportSuppliers({ caseId, onSettled }: { caseId: string; onSettled?: () => void }) {
  const [view, setView] = useState<ImportSuppliersView | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [choices, setChoices] = useState<Record<string, string>>({})
  const [busy, setBusy] = useState<'reading' | 'saving' | null>(null)
  const [said, setSaid] = useState<string | null>(null)

  useEffect(() => {
    let cancelled = false
    investigationApi
      .importSuppliers(caseId)
      .then((value) => {
        if (!cancelled) {
          setView(value)
          setError(null)
        }
      })
      .catch((cause: unknown) => {
        if (!cancelled) setError(cause instanceof Error ? cause.message : 'Could not read the suppliers.')
      })
    return () => {
      cancelled = true
    }
  }, [caseId])

  /**
   * What accepting the screen as it stands would record: the auditor's own
   * answers, and every proposal they have not touched. Agreeing a proposal is
   * a decision, so it is sent as one.
   */
  const pending = useMemo(() => {
    const agree: string[] = []
    const answer: { key: string; label: string }[] = []
    if (view === null) return { agree, answer }
    for (const supplier of view.suppliers) {
      const proposed = supplier.reading?.label ?? ''
      const chosen = choices[supplier.key] ?? proposed
      if (!chosen) continue
      if (chosen !== proposed) answer.push({ key: supplier.key, label: chosen })
      else if (!supplier.reading?.confirmed) agree.push(supplier.key)
    }
    return { agree, answer }
  }, [view, choices])

  const read = useCallback(async () => {
    setBusy('reading')
    setError(null)
    try {
      const next = await investigationApi.readImportSuppliers(caseId)
      setView(next)
      setSaid(next.outcome?.reason ?? null)
    } catch (cause: unknown) {
      setError(cause instanceof Error ? cause.message : 'Could not read the suppliers.')
    } finally {
      setBusy(null)
    }
  }, [caseId])

  const save = useCallback(async () => {
    setBusy('saving')
    setError(null)
    try {
      let next: ImportSuppliersView | null = null
      for (const { key, label } of pending.answer) {
        next = await investigationApi.answerImportSupplier(caseId, key, label)
      }
      if (pending.agree.length > 0) {
        next = await investigationApi.confirmImportSuppliers(caseId, pending.agree)
      }
      if (next !== null) setView(next)
      setChoices({})
      setSaid(null)
      onSettled?.()
    } catch (cause: unknown) {
      setError(cause instanceof Error ? cause.message : 'Could not record the answers.')
    } finally {
      setBusy(null)
    }
  }, [caseId, pending, onSettled])

  if (error !== null && view === null) return <Notice tone="warn">{error}</Notice>
  if (view === null || view.total === 0) return null

  const outstanding = view.total - view.confirmed
  const waiting = pending.agree.length + pending.answer.length

  return (
    <Panel
      title="Which suppliers sell goods from abroad"
      subtitle={
        outstanding === 0
          ? `All ${count(view.total)} supplier(s) settled.`
          : `${count(outstanding)} of ${count(view.total)} supplier(s) still to agree - ${count(view.proposed)} proposed, ${count(view.unread)} not read.`
      }
      action={
        view.unread > 0 ? (
          <button
            type="button"
            onClick={() => void read()}
            disabled={busy !== null}
            className="rounded border border-slate-300 px-2.5 py-1 text-xs font-medium text-slate-700
                       hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {busy === 'reading' ? 'Reading…' : `Read ${count(view.unread)} supplier(s)`}
          </button>
        ) : null
      }
    >
      <div className="space-y-4 px-5 py-4">
        <p className="text-xs leading-relaxed text-slate-600">
          Each customs declaration is looked for among the purchases from the suppliers you agree
          sell the taxpayer goods from abroad, and nowhere else. No column says which they are: a
          supplier abroad may sell services, and one in the Kingdom may invoice in dollars and
          charge VAT on every line. So each is shown with what its lines state, beside what it was
          read as - nothing is matched on a supplier nobody agreed. What you agree is remembered
          for this taxpayer&apos;s later cases.
        </p>

        {view.declarations === 0 ? (
          <Notice>
            No customs declarations are on this case, so nothing is matched against these yet.
            Settling them still tells the purchase checks which lines were bought from abroad.
          </Notice>
        ) : null}
        {view.unnamedLines > 0 ? (
          <Notice tone="warn">
            {count(view.unnamedLines)} line(s) on the purchase records name no supplier, by name or
            by number. They cannot be read here, and a declaration they could be the purchase for is
            not called unrecorded while they stand.
          </Notice>
        ) : null}
        {said ? <Notice>{said}</Notice> : null}
        {error !== null ? <Notice tone="warn">{error}</Notice> : null}

        <div className="divide-y divide-slate-100 rounded border border-slate-200">
          {view.suppliers.map((supplier) => (
            <SupplierRow
              key={supplier.key}
              supplier={supplier}
              chosen={choices[supplier.key] ?? supplier.reading?.label ?? ''}
              onChoose={(label) => setChoices((current) => ({ ...current, [supplier.key]: label }))}
            />
          ))}
        </div>

        <div
          className="sticky bottom-0 -mx-5 flex items-center justify-between gap-3 border-t
                     border-slate-200 bg-white/95 px-5 py-3 backdrop-blur"
        >
          <p className="text-[11px] text-slate-500">
            {waiting === 0 ? 'Nothing left to record.' : `${count(waiting)} supplier(s) would be recorded.`}
          </p>
          <button
            type="button"
            disabled={busy !== null || waiting === 0}
            onClick={() => void save()}
            className="rounded bg-slate-900 px-3 py-1.5 text-xs font-medium text-white
                       disabled:cursor-not-allowed disabled:bg-slate-300"
          >
            {busy === 'saving'
              ? 'Recording…'
              : waiting > 1 && pending.answer.length === 0
                ? `Agree all ${count(waiting)}`
                : `Record ${count(waiting)} supplier(s)`}
          </button>
        </div>
      </div>
    </Panel>
  )
}

function SupplierRow({
  supplier,
  chosen,
  onChoose,
}: {
  supplier: ImportSupplier
  chosen: string
  onChoose: (label: string) => void
}) {
  const reading = supplier.reading
  return (
    <div className="grid gap-2 px-3 py-2.5 sm:grid-cols-[minmax(0,1fr)_13rem] sm:items-start">
      <div className="min-w-0 space-y-1">
        <p className="text-xs font-medium text-slate-800" dir="auto">
          {supplier.name}
          <span className="ml-2 font-normal text-slate-400">
            {supplier.documents.map((doc) => `${count(doc.lines)} line(s) on ${doc.label}`).join('; ')}
          </span>
        </p>
        <dl className="grid gap-x-4 gap-y-0.5 text-[11px] leading-relaxed text-slate-600 sm:grid-cols-2">
          <div>
            <dt className="inline text-slate-400">Country: </dt>
            <dd className="inline">{counted(supplier.countries, supplier.countryUnstated, supplier.lines)}</dd>
          </div>
          <div>
            <dt className="inline text-slate-400">Currency: </dt>
            <dd className="inline">{counted(supplier.currencies, supplier.currencyUnstated, supplier.lines)}</dd>
          </div>
          <div>
            <dt className="inline text-slate-400">VAT: </dt>
            <dd className="inline">{vatSaid(supplier)}</dd>
          </div>
          <div>
            <dt className="inline text-slate-400">Net: </dt>
            <dd className="inline tabular-nums">
              SAR {sar(supplier.net)}
              {supplier.taxNumbers.length > 0 ? ` · tax number ${supplier.taxNumbers.join(', ')}` : ''}
            </dd>
          </div>
        </dl>
        {supplier.descriptions.length > 0 ? (
          <p className="text-[11px] leading-relaxed text-slate-500" dir="auto">
            {supplier.descriptions
              .slice(0, 4)
              .map((item) => `“${item.value}”${item.lines > 1 ? ` ×${item.lines}` : ''}`)
              .join(' · ')}
            {supplier.descriptions.length > 4 || supplier.moreDescriptions > 0
              ? ` · and ${count(Math.max(0, supplier.descriptions.length - 4) + supplier.moreDescriptions)} more`
              : ''}
          </p>
        ) : null}
        <div className="flex flex-wrap items-center gap-1.5">
          {reading === null ? (
            <Chip label="Not read" tone={UNREAD_TONE} />
          ) : reading.confirmed ? (
            <Chip label={`Agreed: ${ANSWER_LABELS[reading.label] ?? reading.label}`} tone={AGREED_TONE} />
          ) : (
            <Chip label={`Proposed: ${ANSWER_LABELS[reading.label] ?? reading.label}`} tone={PROPOSED_TONE} />
          )}
          {reading?.reason ? (
            <span className="text-[11px] leading-relaxed text-slate-500" dir="auto">
              {reading.reason}
            </span>
          ) : null}
        </div>
      </div>
      <div>
        <select
          id={`supplier-${supplier.key}`}
          value={chosen}
          onChange={(event) => onChoose(event.target.value)}
          className="w-full rounded border border-slate-300 px-2 py-1 text-xs text-slate-800"
        >
          <option value="">Not decided</option>
          {Object.entries(ANSWER_LABELS).map(([value, label]) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </select>
      </div>
    </div>
  )
}
