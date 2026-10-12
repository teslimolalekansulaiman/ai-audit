/**
 * Settling what each account in the taxpayer's books is for.
 *
 * This screen exists because a trial balance is a list of names and numbers and
 * nothing about the list says what any of it means. There is no standard chart
 * of accounts: one taxpayer's `4100 - Sales` is their trading revenue and
 * another's is a clearing account that nets to nothing. Reading the second as
 * the first puts a liability into a taxpayer's turnover and produces a figure
 * that is arithmetically perfect and about nothing.
 *
 * Three things make asking acceptable rather than tedious. A model proposes a
 * role for every account, with a reason the auditor can disagree with. Accounts
 * confirmed on an earlier case for the same taxpayer come back already filled
 * in, marked as such. And the whole chart can be accepted in one action, so the
 * usual case - a proposal that is right - costs a click rather than four hundred.
 *
 * What it will not do is settle anything by itself. Every check that reads the
 * books declines until an auditor has been through this, and says how much is
 * outstanding while it waits.
 */

import { useCallback, useEffect, useMemo, useState } from 'react'
import { investigationApi } from '../../investigation/api'
import { count, direction } from '../../investigation/display'
import type { AccountRoleRow, AccountRoleWorkView } from '../../investigation/types'
import { Chip, Notice, Panel } from './primitives'

/** Where a proposal came from, in the auditor's words rather than the enum's. */
const SOURCE_LABELS: Record<string, string> = {
  FILE: 'From the file',
  REMEMBERED: 'Confirmed before',
  MODEL: 'Proposed',
  AUDITOR: 'You set this',
  NONE: 'Nothing proposed',
}

/**
 * How strongly each source reads at a glance. A previously confirmed account is
 * the auditor's own past decision and wants a different weight from a model's
 * reading of a name - the point of showing the source at all is that they are
 * not the same evidence.
 */
const SOURCE_TONE: Record<string, string> = {
  FILE: 'bg-slate-100 text-slate-600 ring-slate-200',
  REMEMBERED: 'bg-brand-50 text-brand-700 ring-brand-200',
  MODEL: 'bg-sky-50 text-sky-700 ring-sky-200',
  AUDITOR: 'bg-brand-50 text-brand-700 ring-brand-200',
  NONE: 'bg-amber-50 text-amber-800 ring-amber-200',
}

const CONFIRMED_TONE = 'bg-brand-50 text-brand-700 ring-brand-200'
const NEUTRAL_TONE = 'bg-slate-100 text-slate-600 ring-slate-200'

/**
 * What the outstanding accounts are, rather than only how many.
 *
 * One figure could not say, and the way it could not is why this screen read as
 * the platform having forgotten something. A hundred accounts carried forward
 * from this taxpayer's last case and a hundred nobody has ever decided produce
 * the same sentence; the first is a click and the second is an afternoon.
 */
function outstandingReads(view: AccountRoleWorkView): string {
  const parts: string[] = []
  if (view.carried > 0)
    parts.push(`${count(view.carried)} carried over from an earlier case for this taxpayer`)
  if (view.proposed > 0) parts.push(`${count(view.proposed)} proposed here for the first time`)
  if (view.unproposed > 0) parts.push(`${count(view.unproposed)} with nothing proposed`)
  return parts.length > 0 ? parts.join(', ') : 'none of them proposed'
}

export function AccountRoles({ caseId, onSettled }: { caseId: string; onSettled?: () => void }) {
  const [view, setView] = useState<AccountRoleWorkView | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [choices, setChoices] = useState<Record<string, string>>({})
  const [saving, setSaving] = useState(false)
  const [runs] = useState(0)

  useEffect(() => {
    let cancelled = false
    investigationApi
      .accountRoles(caseId)
      .then((value) => {
        if (!cancelled) {
          setView(value)
          setChoices({})
          setError(null)
        }
      })
      .catch((cause: unknown) => {
        if (!cancelled) {
          setError(cause instanceof Error ? cause.message : 'Could not read the accounts.')
        }
      })
    return () => {
      cancelled = true
    }
  }, [caseId, runs])

  /**
   * What would be sent if the auditor accepted the screen as it stands: their
   * own edits, and every proposal they have not touched. Accepting a proposal
   * is a decision, so it is sent as one.
   */
  const pending = useMemo(() => {
    if (view === null) return {}
    const out: Record<string, string> = {}
    for (const account of view.accounts) {
      const chosen = choices[account.accountCode] ?? account.proposedRole
      if (chosen && account.confirmedRole !== chosen) out[account.accountCode] = chosen
    }
    return out
  }, [view, choices])

  const save = useCallback(
    async (toSend: Record<string, string>) => {
      if (Object.keys(toSend).length === 0) return
      setSaving(true)
      setError(null)
      try {
        const next = await investigationApi.confirmAccountRoles(caseId, toSend)
        setView(next)
        setChoices({})
        onSettled?.()
      } catch (cause: unknown) {
        setError(cause instanceof Error ? cause.message : 'Could not record the roles.')
      } finally {
        setSaving(false)
      }
    },
    [caseId, onSettled],
  )

  if (error !== null && view === null) return <Notice tone="warn">{error}</Notice>
  if (view === null || view.total === 0) return null

  const settled = view.outstanding === 0
  const waiting = Object.keys(pending).length

  return (
    <Panel
      title="What each account is for"
      subtitle={
        settled
          ? `All ${count(view.total)} account(s) settled.`
          : `${count(view.outstanding)} of ${count(view.total)} account(s) still to confirm - ${outstandingReads(view)}.`
      }
    >
      <div className="space-y-4 px-5 py-4">
        <p className="text-xs leading-relaxed text-slate-600">
          Nothing that reads the books runs until these are settled. An account called
          &ldquo;Sales&rdquo; is sometimes a clearing account, and no file says which - so the
          proposals below are read from each account&apos;s code, name and figures, the return as
          filed, and the lines elsewhere on the case that use a rare word of its name, and are not
          relied on until you confirm them. What you confirm is remembered for this
          taxpayer&apos;s future cases; an account renamed under the same code comes back.
          {view.carried > 0 ? (
            <>
              {' '}
              Anything marked <span className="font-medium text-slate-700">Confirmed before</span>{' '}
              is already filled in from an earlier case - accepting the screen as it stands
              records those unchanged.
            </>
          ) : null}
        </p>

        {view.unclassified > 0 ? (
          <Notice tone="warn">
            {count(view.unclassified)} account(s) are confirmed as not classified. Figures drawn
            from the books carry that as a limitation rather than leaving it out.
          </Notice>
        ) : null}

        {error !== null ? <Notice tone="warn">{error}</Notice> : null}

        <div className="divide-y divide-slate-100 rounded border border-slate-200">
          {view.accounts.map((account) => (
            <AccountRow
              key={account.accountCode}
              account={account}
              options={view.options}
              chosen={choices[account.accountCode] ?? account.confirmedRole ?? account.proposedRole ?? ''}
              onChoose={(role) =>
                setChoices((current) => ({ ...current, [account.accountCode]: role }))
              }
            />
          ))}
        </div>

        {/*
          Sticky, because the alternative was what it used to be: one action at
          the foot of four hundred rows, so accepting a chart that was right
          meant scrolling past every row of it to reach the button - and editing
          row 387 meant scrolling the other way to save it.
        */}
        <div
          className="sticky bottom-0 -mx-5 flex items-center justify-between gap-3 border-t
                     border-slate-200 bg-white/95 px-5 py-3 backdrop-blur"
        >
          <p className="text-[11px] text-slate-500">
            {waiting === 0
              ? 'Nothing left to record.'
              : `${count(waiting)} account(s) would be recorded.`}
          </p>
          <button
            type="button"
            disabled={saving || waiting === 0}
            onClick={() => void save(pending)}
            className="rounded bg-slate-900 px-3 py-1.5 text-xs font-medium text-white
                       disabled:cursor-not-allowed disabled:bg-slate-300"
          >
            {saving
              ? 'Recording…'
              : waiting === view.outstanding && waiting > 1
                ? `Accept all ${count(waiting)} and confirm`
                : `Confirm ${count(waiting)} account(s)`}
          </button>
        </div>
      </div>
    </Panel>
  )
}

function AccountRow({
  account,
  options,
  chosen,
  onChoose,
}: {
  account: AccountRoleRow
  options: AccountRoleWorkView['options']
  chosen: string
  onChoose: (role: string) => void
}) {
  const describes = options.find((option) => option.value === chosen)?.describes ?? ''
  return (
    <div className="grid gap-2 px-3 py-2.5 sm:grid-cols-[minmax(0,1fr)_16rem] sm:items-start">
      <div className="min-w-0">
        <p className="truncate text-xs font-medium text-slate-800" dir="auto">
          <span className="mr-1.5 text-slate-400">{account.accountCode}</span>
          {account.accountName}
        </p>
        <div className="mt-1 flex flex-wrap items-center gap-1.5">
          {account.confirmedRole !== null ? (
            <Chip label="Confirmed" tone={CONFIRMED_TONE} />
          ) : (
            <Chip
              label={SOURCE_LABELS[account.proposedFrom] ?? account.proposedFrom}
              tone={SOURCE_TONE[account.proposedFrom] ?? NEUTRAL_TONE}
            />
          )}
          {account.proposedReason ? (
            <span className="text-[11px] leading-relaxed text-slate-500" dir={direction(account.proposedReason)}>
              {account.proposedReason}
            </span>
          ) : null}
        </div>
      </div>

      <div>
        <select
          value={chosen}
          onChange={(event) => onChoose(event.target.value)}
          className="w-full rounded border border-slate-300 px-2 py-1 text-xs text-slate-800"
        >
          <option value="">Not decided</option>
          {options.map((option) => (
            <option key={option.value} value={option.value}>
              {option.label}
            </option>
          ))}
        </select>
        {describes ? (
          <p className="mt-1 text-[11px] leading-relaxed text-slate-500">{describes}</p>
        ) : null}
      </div>
    </div>
  )
}
