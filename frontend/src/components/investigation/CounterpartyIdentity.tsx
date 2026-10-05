/**
 * Who paid, and whether the sales register knows them.
 *
 * Rule 22's second question. It is a second question rather than a rule of its
 * own because the schedule has twenty-seven rules and all twenty-seven numbers
 * are used; being one also buys the sequencing for nothing, since a second
 * question is only put to what the first left in. An owner's deposit never
 * reaches it, and a transfer resting on the word "internal" does.
 *
 * What this panel exists to keep straight:
 *
 * **An untraced receipt is not undeclared sales.** It is a receipt that needs
 * an explanation, and financing, a refund, a reimbursement and an account
 * nobody listed are all explanations. The heading says what could not be
 * traced; the decision bar below is where an auditor asks.
 *
 * **Amounts are never netted.** What the register says a customer was invoiced
 * sits beside what the statement shows they paid, and no difference is
 * computed: one receipt settles several invoices, one invoice is paid in
 * instalments, and a figure labelled "difference" invites exactly the
 * conclusion this check refuses to draw.
 *
 * **A resemblance is a question, not an answer.** A payer whose name is close
 * to a customer's is shown as close to it, and it takes the auditor's word to
 * make the two the same party.
 *
 * **The population says what it left out.** "31 of 187 credits" means nothing
 * without "and 124 were taken out by settled readings", so both are on screen.
 */

import { useCallback, useEffect, useState } from 'react'
import { investigationApi } from '../../investigation/api'
import { sar } from '../../investigation/display'
import type { CounterpartiesView, TracedCounterparty } from '../../investigation/types'
import { Chip, Notice } from './primitives'

const STATES: Record<string, { label: string; tone: string }> = {
  UNMATCHED: {
    label: 'No customer or transaction found',
    tone: 'bg-amber-50 text-amber-800 ring-amber-200',
  },
  PARTIAL: {
    label: 'Resembles a customer, not established',
    tone: 'bg-violet-50 text-violet-700 ring-violet-200',
  },
  MATCHED: { label: 'Traced to the register', tone: 'bg-slate-100 text-slate-600 ring-slate-200' },
  NOT_READ: {
    label: 'The narrative names nobody',
    tone: 'bg-slate-100 text-slate-500 ring-slate-200',
  },
}

const RTL = /[؀-ۿݐ-ݿࢠ-ࣿﭐ-﷿ﹰ-﻿֐-׿]/

export function CounterpartyIdentity({ caseId }: { caseId: string }) {
  const [view, setView] = useState<CounterpartiesView | null>(null)
  const [error, setError] = useState<string | null>(null)

  const load = useCallback(
    () =>
      investigationApi.counterparties(caseId)
        .then((got) => { setView(got); setError(null) })
        .catch((cause: unknown) =>
          setError(cause instanceof Error ? cause.message : 'Could not load the counterparties.')),
    [caseId],
  )

  useEffect(() => { void load() }, [load])

  if (error) return <p className="text-xs text-rose-700">{error}</p>
  if (!view) return <p className="text-xs text-slate-500">Loading the counterparties…</p>
  if (!view.ran) return <p className="text-xs text-slate-500">{view.reason}</p>

  return (
    <div className="space-y-2.5">
      {/* What the question was put to, and what it was not. Carried out loud
          because a check that quietly narrowed its own population is the false
          pass the engine refuses one layer down. */}
      <Notice>{view.population.reason}</Notice>
      {view.reason ? <Notice tone="warn">{view.reason}</Notice> : null}
      {view.traced.map((party) => (
        <Party key={party.groupKey} party={party} />
      ))}
    </div>
  )
}

function Party({ party }: { party: TracedCounterparty }) {
  const [open, setOpen] = useState(false)
  const state = STATES[party.state] ?? STATES.NOT_READ
  return (
    <section className="overflow-hidden rounded-lg border border-slate-200 bg-white">
      <header className="px-4 py-2.5">
        <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
          <div className="flex min-w-0 flex-wrap items-center gap-2">
            <span
              className="text-sm font-medium text-slate-900"
              dir={RTL.test(party.name) ? 'rtl' : 'ltr'}
            >
              {party.name || 'Receipts whose narrative names no counterparty'}
            </span>
            <Chip label={state.label} tone={state.tone} />
          </div>
          <span className="text-xs whitespace-nowrap text-slate-500">
            {party.count} receipt(s) ·{' '}
            <span className="font-mono tabular-nums text-slate-700">{sar(party.received)}</span>
          </span>
        </div>

        {/* Why the answer is what it is, written in Python from what was
            looked for. Never a score: "resembles" is a question for the
            auditor and the sentence says so. */}
        <p className="mt-1 text-[11px] leading-relaxed text-slate-500">{party.basis}</p>

        {/* Side by side, never subtracted. */}
        {party.invoices > 0 ? (
          <p className="mt-1 text-[11px] text-slate-500">
            The sales register holds {party.invoices} invoice(s) to{' '}
            {party.customer || party.name} totalling{' '}
            <span className="font-mono tabular-nums">{sar(party.invoiced)}</span>. Shown beside the
            receipts and not against them - one receipt settles several invoices, and one invoice is
            paid in instalments.
          </p>
        ) : null}

        <button
          type="button"
          onClick={() => setOpen((was) => !was)}
          className="mt-1.5 text-[11px] font-medium text-brand-700 hover:text-brand-900"
        >
          {open ? 'Hide the receipts' : `Show the ${party.count} receipt(s)`}
        </button>
      </header>

      {open ? (
        <table className="w-full border-t border-slate-100 text-left text-xs">
          <thead className="bg-slate-50/70 text-[11px] text-slate-500">
            <tr>
              <th className="px-3 py-1.5 font-medium">Row</th>
              <th className="px-2 py-1.5 font-medium">Date</th>
              <th className="px-2 py-1.5 font-medium">Narrative</th>
              <th className="px-3 py-1.5 text-right font-medium">Deposit</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {party.receipts.map((receipt) => (
              <tr key={receipt.rowId || receipt.rowNumber}>
                <td className="px-3 py-1.5 align-top font-mono text-[11px]">{receipt.rowNumber}</td>
                <td className="px-2 py-1.5 align-top whitespace-nowrap">
                  {receipt.occurredOn || '-'}
                </td>
                <td
                  className="max-w-[24rem] px-2 py-1.5 align-top"
                  dir={RTL.test(receipt.described) ? 'rtl' : 'ltr'}
                >
                  {receipt.described || '-'}
                </td>
                <td className="px-3 py-1.5 text-right align-top font-mono tabular-nums">
                  {sar(receipt.amount)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : null}
    </section>
  )
}
