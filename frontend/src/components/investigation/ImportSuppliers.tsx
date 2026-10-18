/**
 * Settling which suppliers sell the taxpayer goods from abroad, a pile at a time.
 *
 * Each customs declaration is looked for among the purchases bought from these
 * suppliers and nowhere else, and no column says which they are: a supplier
 * abroad may sell services, and one at home may invoice in dollars and charge
 * VAT on every line. So a reader proposes, supplier by supplier, and nothing is
 * matched on a supplier nobody agreed.
 *
 * Thirty suppliers are not thirty questions, though. Most of a purchase
 * register is bought at home and its lines say so the same way, and an auditor
 * asked to agree them one at a time agrees the screen as it stands. So they
 * arrive in piles - suppliers whose lines state the same things and whom the
 * reader read the same way - and a pile is answered once. The piles are made on
 * the server from what the lines state; nothing here decides where a supplier
 * is, and a stated country is shown as the file states it.
 */

import { useCallback, useEffect, useMemo, useState } from 'react'
import { investigationApi } from '../../investigation/api'
import { count, sar } from '../../investigation/display'
import type { ImportSupplier, ImportSuppliersView, SupplierPile } from '../../investigation/types'
import { Chip, Notice } from './primitives'
import { Tick } from './ReadingGroups'

/** What a supplier topic reports upward: its piles, and whether it is there at all. */
export interface SupplierCounts {
  /** Whether the purchase records name any supplier. The topic is left off the
   *  desk where they do not. */
  present: boolean
  /** Whether nothing waits on it: no customs declaration is on the case, so no
   *  figure moves on what is settled here. */
  optional: boolean
  open: number
  settled: number
}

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

const lines = (n: number) => `${count(n)} line${n === 1 ? '' : 's'}`

/** A pile named by what its lines state, in the order an auditor checks them. */
function titleOf(pile: SupplierPile): string {
  const vat = pile.vat === 'ALL'
    ? 'Charged VAT on every line'
    : pile.vat === 'NONE'
      ? 'Charged no VAT on any line'
      : 'Charged VAT on some lines only'
  const more: string[] = []
  if (pile.foreignCurrencies.length > 0) {
    more.push(`in ${pile.foreignCurrencies.map((item) => item.value).join(', ')}`)
  }
  if (pile.countries.length > 0) {
    more.push(`stating ${pile.countries.map((item) => item.value).join(', ')}`)
  }
  return more.length > 0 ? `${vat}, ${more.join(', ')}` : vat
}

/** The facts the pile was made of, each one a thing its lines state. */
function factsOf(pile: SupplierPile): string[] {
  const facts = [`VAT charged on ${count(pile.charging)} of ${lines(pile.lines)}`]
  if (pile.foreignCurrencies.length > 0) {
    for (const item of pile.foreignCurrencies) facts.push(`${item.value} stated on ${lines(item.lines)}`)
  } else {
    facts.push(pile.localCurrencyLines > 0 ? 'No currency but SAR stated' : 'No currency stated')
  }
  if (pile.countries.length > 0) {
    for (const item of pile.countries) facts.push(`Country stated as ${item.value} on ${lines(item.lines)}`)
  } else {
    facts.push('No country stated')
  }
  if (pile.suppliers.length > 1) facts.push(`Largest: ${pile.largest.name}, SAR ${sar(pile.largest.net)}`)
  return facts
}

export function ImportSuppliers({
  caseId, onSettled, onCounts,
}: {
  caseId: string
  onSettled?: () => void
  onCounts?: (counts: SupplierCounts) => void
}) {
  const [view, setView] = useState<ImportSuppliersView | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [reading, setReading] = useState(false)
  const [said, setSaid] = useState<string | null>(null)
  /** Agreed piles opened again to answer them differently. */
  const [reopened, setReopened] = useState<Set<string>>(() => new Set())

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

  useEffect(() => {
    if (view === null) return
    const open = view.piles.filter((pile) => !pile.confirmed).length
    onCounts?.({
      present: view.total > 0,
      optional: view.declarations === 0,
      open,
      settled: view.piles.length - open,
    })
  }, [view, onCounts])

  const recorded = useCallback(
    (next: ImportSuppliersView) => {
      setView(next)
      onSettled?.()
    },
    [onSettled],
  )

  const read = useCallback(async () => {
    setReading(true)
    setError(null)
    try {
      const next = await investigationApi.readImportSuppliers(caseId)
      setView(next)
      setSaid(next.outcome?.reason ?? null)
    } catch (cause: unknown) {
      setError(cause instanceof Error ? cause.message : 'Could not read the suppliers.')
    } finally {
      setReading(false)
    }
  }, [caseId])

  const byKey = useMemo(
    () => new Map((view?.suppliers ?? []).map((supplier) => [supplier.key, supplier])),
    [view],
  )

  if (error !== null && view === null) return <Notice tone="warn">{error}</Notice>
  if (view === null) return <p className="text-xs text-slate-500">Loading the suppliers…</p>
  if (view.total === 0) return null

  const open = view.piles.filter((pile) => !pile.confirmed)
  const settled = view.piles.filter((pile) => pile.confirmed)
  const closer = view.piles.some((pile) => pile.lookCloser)
  const reopen = (key: string, again: boolean) =>
    setReopened((was) => {
      const next = new Set(was)
      if (again) next.add(key)
      else next.delete(key)
      return next
    })

  const card = (pile: SupplierPile, onCollapse?: () => void) => (
    <SupplierPileCard
      key={pile.key}
      pile={pile}
      caseId={caseId}
      answers={view.answers}
      suppliers={pile.suppliers.map((key) => byKey.get(key)).filter((found) => found !== undefined)}
      onRecorded={(next) => { recorded(next); onCollapse?.() }}
      onCollapse={onCollapse}
    />
  )

  return (
    <div className="space-y-3">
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
      {view.unread > 0 ? (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-sky-200 bg-sky-50 px-4 py-2.5">
          <p className="text-xs text-sky-900">
            {count(view.unread)} supplier(s) have not been read yet. The reader proposes an answer
            for each from what its lines state; you can also answer a pile yourself.
          </p>
          <button
            type="button"
            onClick={() => void read()}
            disabled={reading}
            className="rounded-lg border border-sky-300 bg-white px-3 py-1.5 text-xs font-semibold text-sky-800 hover:bg-sky-100 disabled:opacity-50"
          >
            {reading ? 'Reading…' : `Read ${count(view.unread)} supplier(s)`}
          </button>
        </div>
      ) : null}
      {said ? <Notice>{said}</Notice> : null}
      {error !== null ? <Notice tone="warn">{error}</Notice> : null}

      {open.map((pile) => card(pile))}

      {/* The pile that needs a closer look, said even where it is empty: an
          absence a screen does not mention reads as one nobody checked. */}
      {!closer ? (
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1 rounded-2xl border border-dashed border-slate-300 px-4 py-3.5 text-slate-500">
          <span className="text-[13px] font-semibold text-slate-600">
            Another currency or a country stated, or no VAT on a line
          </span>
          <span className="text-xs">The suppliers that need a closer look. None on this case.</span>
        </div>
      ) : null}

      {open.length === 0 ? (
        <div className="rounded-2xl border border-brand-200 bg-brand-50 px-4 py-3.5 text-sm text-brand-900">
          <span className="font-semibold">Nothing left to settle here.</span> What you agreed is
          remembered for this taxpayer&apos;s later cases.
        </div>
      ) : null}

      {settled.length > 0 ? (
        <section aria-label="Settled here" className="space-y-2 pt-1">
          <p className="text-[11px] font-semibold tracking-wider text-slate-500 uppercase">Settled here</p>
          {settled.map((pile) =>
            reopened.has(pile.key) ? (
              card(pile, () => reopen(pile.key, false))
            ) : (
              <div
                key={pile.key}
                className="flex flex-wrap items-center gap-x-3 gap-y-1 rounded-xl border border-sand-rule bg-white px-4 py-2.5"
              >
                <Tick className="h-4 w-4 shrink-0 text-brand-600" />
                <span className="text-[13px] font-semibold text-slate-900">{titleOf(pile)}</span>
                <span className="text-xs font-semibold text-brand-700">
                  {view.answers.find((answer) => answer.value === pile.label)?.label ?? 'Agreed'}
                </span>
                <span className="min-w-0 flex-1 basis-48 text-xs text-slate-500">
                  {count(pile.suppliers.length)} supplier{pile.suppliers.length === 1 ? '' : 's'} ·{' '}
                  {lines(pile.lines)}
                </span>
                <button
                  type="button"
                  onClick={() => reopen(pile.key, true)}
                  className="rounded-lg border border-sand-rule bg-white px-2.5 py-1 text-xs font-semibold text-slate-600 hover:bg-sand-paper"
                >
                  Change
                </button>
              </div>
            ),
          )}
        </section>
      ) : null}
    </div>
  )
}

function SupplierPileCard({
  pile, caseId, answers, suppliers, onRecorded, onCollapse,
}: {
  pile: SupplierPile
  caseId: string
  answers: { value: string; label: string; effect: string }[]
  suppliers: ImportSupplier[]
  onRecorded: (next: ImportSuppliersView) => void
  onCollapse?: () => void
}) {
  const [listed, setListed] = useState(false)
  const [pending, setPending] = useState<{ value: string; label: string; effect: string } | null>(null)
  const [reason, setReason] = useState('')
  const [busy, setBusy] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)

  const many = pile.suppliers.length
  const proposed = answers.find((answer) => answer.value === pile.label)
  const chip = pile.confirmed
    ? { label: 'Settled', tone: 'bg-emerald-50 text-emerald-700 ring-emerald-200' }
    : !pile.label
      ? { label: 'Not read yet', tone: 'bg-slate-100 text-slate-600 ring-slate-200' }
      : pile.label === 'UNCLEAR'
        ? { label: 'The reader could not tell', tone: 'bg-amber-50 text-amber-800 ring-amber-200' }
        : { label: `Proposed: ${(proposed?.label ?? pile.label).toLowerCase()}`, tone: 'bg-sky-50 text-sky-800 ring-sky-200' }
  const only = suppliers.length === 1 ? suppliers[0] : null

  const record = async (value: string, note = '') => {
    setBusy(value)
    setError(null)
    try {
      const next = value === pile.label && !pile.confirmed
        ? await investigationApi.confirmImportSuppliers(caseId, pile.suppliers)
        : await investigationApi.answerImportSuppliers(caseId, pile.suppliers, value, note)
      setPending(null)
      setReason('')
      onRecorded(next)
    } catch (cause: unknown) {
      setError(cause instanceof Error ? cause.message : 'Could not record the answers.')
    } finally {
      setBusy(null)
    }
  }

  return (
    <article
      className={`flex flex-col gap-3 rounded-2xl border border-sand-rule bg-white px-5 py-4 ${
        many > 1
          ? 'mr-2.5 mb-2.5 shadow-[5px_5px_0_-1px_var(--color-sand-paper),5px_5px_0_0_var(--color-sand-rule),10px_10px_0_-1px_var(--color-sand-paper),10px_10px_0_0_var(--color-sand-rule)]'
          : ''
      }`}
    >
      <div className="flex flex-wrap items-start justify-between gap-x-5 gap-y-2">
        <div className="flex min-w-0 flex-1 basis-80 flex-col gap-1.5">
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="text-base leading-snug font-semibold text-slate-900" dir="auto">
              {only ? only.name : titleOf(pile)}
            </h3>
            <Chip label={chip.label} tone={chip.tone} />
          </div>
          <p className="text-xs text-slate-500">
            {only ? `${titleOf(pile)} · ` : `${count(many)} suppliers · `}
            {lines(pile.lines)} · SAR {sar(pile.net)} net
          </p>
        </div>
        <div className="shrink-0 text-right">
          <p className="text-[11px] font-semibold tracking-wider text-slate-500 uppercase">VAT charged</p>
          <p className="mt-0.5 font-mono text-xl font-semibold text-slate-900 tabular-nums">
            SAR {sar(pile.vatCharged)}
          </p>
        </div>
      </div>

      <ul className="flex flex-wrap gap-2">
        {factsOf(pile).map((fact) => (
          <li
            key={fact}
            className="inline-flex items-center gap-1.5 rounded-xl border border-sand-rule bg-sand-paper px-3 py-1.5 text-xs text-slate-700"
            dir="auto"
          >
            <span aria-hidden className="h-1.5 w-1.5 shrink-0 rounded-full bg-slate-400" />
            {fact}
          </li>
        ))}
      </ul>

      {pile.label ? (
        only?.reading?.reason ? (
          <p className="max-w-[78ch] text-[13px] leading-relaxed text-slate-700">
            <span className="font-semibold text-slate-900">The reader: </span>
            <span dir="auto">{only.reading.reason}</span>
          </p>
        ) : (
          <p className="max-w-[78ch] text-[13px] leading-relaxed text-slate-700">
            <span className="font-semibold text-slate-900">The reader</span> proposed &ldquo;
            {proposed?.label ?? pile.label}&rdquo; for each of the {count(many)}. Each one&apos;s reason
            is with it in the list of suppliers.
          </p>
        )
      ) : null}

      <div className="flex flex-wrap gap-2">
        {answers.map((answer) => {
          const lead = answer.value === pile.label
          return (
            <button
              key={answer.value}
              type="button"
              disabled={busy !== null}
              onClick={() => (lead && !pile.confirmed ? void record(answer.value) : setPending(answer))}
              className={`flex min-h-[52px] min-w-0 flex-1 basis-[150px] flex-col items-start gap-0.5 rounded-xl px-3 py-2.5 text-left transition disabled:cursor-not-allowed disabled:opacity-60 ${
                lead
                  ? 'border border-slate-900 bg-slate-900 text-white hover:bg-slate-800'
                  : 'border border-slate-300 bg-white text-slate-900 hover:border-slate-400 hover:bg-slate-50'
              }`}
            >
              <span className="flex flex-wrap items-center gap-1.5 text-[13px] font-semibold">
                {busy === answer.value
                  ? 'Recording…'
                  : lead && many > 1 && !pile.confirmed
                    ? `Agree all ${count(many)}: ${answer.label.toLowerCase()}`
                    : answer.label}
                {lead ? (
                  <span className="rounded-full border border-white/40 bg-white/15 px-1.5 py-px text-[10px] font-semibold tracking-wide uppercase">
                    {pile.confirmed ? 'Agreed' : 'Proposed'}
                  </span>
                ) : null}
              </span>
              <span className={`text-[11px] leading-snug ${lead ? 'text-white/80' : 'text-slate-500'}`}>
                {answer.effect}
              </span>
            </button>
          )
        })}
        {many > 1 ? (
          <button
            type="button"
            onClick={() => setListed(true)}
            className="flex min-h-[52px] min-w-0 flex-1 basis-[150px] flex-col items-start gap-0.5 rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-left text-slate-900 transition hover:border-slate-400 hover:bg-slate-50"
          >
            <span className="text-[13px] font-semibold">Look at them one by one</span>
            <span className="text-[11px] leading-snug text-slate-500">
              Open the {count(many)} suppliers, largest first, and answer any of them on its own
            </span>
          </button>
        ) : null}
      </div>

      {pending ? (
        <div className="rounded-xl border border-slate-300 bg-sand-paper px-4 py-3">
          <p className="text-[13px] text-slate-900">
            Record <span className="font-semibold">&ldquo;{pending.label}&rdquo;</span> for{' '}
            {many === 1 ? 'this supplier' : `all ${count(many)} suppliers in this pile`}?
          </p>
          <p className="mt-0.5 text-xs text-slate-600">
            {pending.effect} Recorded as your answer, and remembered for this taxpayer&apos;s later
            cases.
          </p>
          <div className="mt-2 flex flex-wrap items-center gap-2">
            <input
              value={reason}
              onChange={(event) => setReason(event.target.value)}
              placeholder="Why, for the record (optional)"
              className="min-w-0 flex-1 basis-56 rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs"
            />
            <button
              type="button"
              disabled={busy !== null}
              onClick={() => void record(pending.value, reason.trim())}
              className="rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-semibold text-white hover:bg-slate-700 disabled:opacity-50"
            >
              {busy ? 'Recording…' : 'Record it'}
            </button>
            <button
              type="button"
              disabled={busy !== null}
              onClick={() => { setPending(null); setReason('') }}
              className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50"
            >
              Cancel
            </button>
          </div>
        </div>
      ) : null}
      {error !== null ? <Notice tone="warn">{error}</Notice> : null}

      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 border-t border-sand-soft pt-2.5">
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
          <button
            type="button"
            onClick={() => setListed((was) => !was)}
            aria-expanded={listed}
            className="text-xs font-semibold text-brand-700 hover:text-brand-900"
          >
            {listed ? 'Hide the suppliers' : many === 1 ? 'See what its lines say' : `See the ${count(many)} suppliers`}
          </button>
          {onCollapse ? (
            <button type="button" onClick={onCollapse} className="text-xs font-semibold text-slate-600 hover:text-slate-900">
              Fold it away
            </button>
          ) : null}
        </div>
        <span className="text-[11px] text-slate-400">Remembered for this taxpayer&apos;s later cases</span>
      </div>

      {listed ? (
        <div className="divide-y divide-sand-soft rounded-xl border border-sand-rule">
          {suppliers.map((supplier) => (
            <SupplierRow key={supplier.key} supplier={supplier} caseId={caseId} answers={answers} onRecorded={onRecorded} />
          ))}
        </div>
      ) : null}
    </article>
  )
}

/** One supplier, what its lines state, and its own answer - recorded the moment it is chosen. */
function SupplierRow({
  supplier, caseId, answers, onRecorded,
}: {
  supplier: ImportSupplier
  caseId: string
  answers: { value: string; label: string; effect: string }[]
  onRecorded: (next: ImportSuppliersView) => void
}) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const reading = supplier.reading
  const named = (value: string) => answers.find((answer) => answer.value === value)?.label ?? value

  const choose = async (label: string) => {
    if (!label) return
    setBusy(true)
    setError(null)
    try {
      const next = label === reading?.label && !reading.confirmed
        ? await investigationApi.confirmImportSuppliers(caseId, [supplier.key])
        : await investigationApi.answerImportSupplier(caseId, supplier.key, label)
      onRecorded(next)
    } catch (cause: unknown) {
      setError(cause instanceof Error ? cause.message : 'Could not record the answer.')
    } finally {
      setBusy(false)
    }
  }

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
            <Chip label="Not read" tone="bg-amber-50 text-amber-800 ring-amber-200" />
          ) : reading.confirmed ? (
            <Chip label={`Agreed: ${named(reading.label)}`} tone="bg-brand-50 text-brand-700 ring-brand-200" />
          ) : (
            <Chip label={`Proposed: ${named(reading.label)}`} tone="bg-sky-50 text-sky-700 ring-sky-200" />
          )}
          {reading?.reason ? (
            <span className="text-[11px] leading-relaxed text-slate-500" dir="auto">
              {reading.reason}
            </span>
          ) : null}
        </div>
        {error !== null ? <p className="text-[11px] text-rose-700">{error}</p> : null}
      </div>
      <div>
        <label htmlFor={`supplier-${supplier.key}`} className="sr-only">
          Answer for {supplier.name}
        </label>
        <select
          id={`supplier-${supplier.key}`}
          value=""
          disabled={busy}
          onChange={(event) => void choose(event.target.value)}
          className="w-full rounded-lg border border-slate-300 bg-white px-2 py-1 text-xs text-slate-800 disabled:opacity-50"
        >
          <option value="">{busy ? 'Recording…' : reading?.confirmed ? 'Change the answer…' : 'Answer this one…'}</option>
          {answers.map((answer) => (
            <option key={answer.value} value={answer.value}>
              {answer.label}
              {answer.value === reading?.label ? (reading.confirmed ? ' (agreed)' : ' (proposed)') : ''}
            </option>
          ))}
        </select>
      </div>
    </div>
  )
}
