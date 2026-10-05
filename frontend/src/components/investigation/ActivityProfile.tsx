/**
 * What a taxpayer appears to sell, and what it appears to buy.
 *
 * Rule 16's other half. The reading beside this says which individual lines an
 * auditor would have to ask about; this says what the register looks like,
 * which is what they want first - twelve lines flagged out of four hundred
 * tells nobody whether the four hundred look like a retailer or a contractor.
 *
 * Three things it is careful about, each of them a way a screen like this turns
 * into a finding it has no business making:
 *
 * **It is not a comparison.** A consultancy buys laptops and sells advice; a
 * manufacturer buys steel and sells machines; a retailer buys packaging nobody
 * is ever invoiced for. The two profiles sit side by side because a person can
 * see in a moment whether the shape is what the trade would produce. A purchase
 * description that does not appear in the sales profile was never a finding.
 *
 * **Every figure is Python's.** The model names the groups and never sees an
 * amount; the shares are summed from the rows. A percentage a model estimated
 * would be a figure nobody could check, printed beside one anybody can.
 *
 * **What could not be placed has a name and a count.** Descriptions nobody
 * could group and rows carrying no description at all are shown last and shown
 * as themselves. A profile that dropped them would report the shape of the half
 * of the register it happened to understand.
 */

import { useCallback, useEffect, useState } from 'react'
import { ApiError } from '../../lib/api'
import { investigationApi } from '../../investigation/api'
import { sar } from '../../investigation/display'
import type { ActivityProfile as Profile, ActivityProfiles } from '../../investigation/types'
import { Notice } from './primitives'

/** Whether a group name is written right to left. Read off the text itself. */
const RTL = /[؀-ۿݐ-ݿࢠ-ࣿﭐ-﷿ﹰ-﻿֐-׿]/

export function ActivityProfilePanel({ caseId }: { caseId: string }) {
  const [view, setView] = useState<ActivityProfiles | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [reading, setReading] = useState<string | null>(null)

  const load = useCallback(
    () =>
      investigationApi.activityProfile(caseId)
        .then((got) => { setView(got); setError(null) })
        .catch((cause: unknown) =>
          setError(cause instanceof Error ? cause.message : 'Could not load the profiles.')),
    [caseId],
  )

  useEffect(() => { void load() }, [load])

  /* Separate from the view, so the panel draws before a model has answered
     anything. A screen that cannot render until a classifier returns makes a
     slow reading and an empty register look identical. */
  const group = async (side: string) => {
    setReading(side)
    setError(null)
    try {
      const got = await investigationApi.readActivityProfile(caseId, side)
      setView({ sales: got.sales, purchases: got.purchases, note: got.note })
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : 'Could not group the descriptions.')
    } finally {
      setReading(null)
    }
  }

  if (error && !view) return <p className="text-xs text-rose-700">{error}</p>
  if (!view) return <p className="text-xs text-slate-500">Loading the profiles…</p>

  return (
    <div className="space-y-3">
      <div className="grid gap-3 lg:grid-cols-2">
        <Side
          title="What the taxpayer sold"
          profile={view.sales}
          busy={reading === 'SALES'}
          onRead={() => void group('SALES')}
        />
        <Side
          title="What the taxpayer bought"
          profile={view.purchases}
          busy={reading === 'PURCHASES'}
          onRead={() => void group('PURCHASES')}
        />
      </div>
      <Notice>{view.note}</Notice>
      {error ? <Notice tone="warn">{error}</Notice> : null}
    </div>
  )
}

function Side({
  title, profile, busy, onRead,
}: {
  title: string
  profile: Profile
  busy: boolean
  onRead: () => void
}) {
  /* Whether anything has actually been grouped, which is not whether there is
     anything to draw: a register nobody has read draws one slice saying so, and
     offering to "group what is new" over it would describe work nobody has
     started as work nearly done. */
  const grouped = profile.slices.some((slice) => slice.placed)
  return (
    <section className="overflow-hidden rounded-lg border border-slate-200 bg-white">
      <header className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 bg-slate-50/70 px-4 py-2.5">
        <div className="min-w-0">
          <h4 className="text-xs font-semibold text-slate-900">{title}</h4>
          {profile.lines > 0 ? (
            <p className="mt-0.5 text-[11px] text-slate-500">
              {profile.lines} line(s), {profile.wordings} description(s), {sar(profile.amount)}
            </p>
          ) : null}
        </div>
        {profile.lines > 0 ? (
          <button
            type="button"
            disabled={busy}
            onClick={onRead}
            className="rounded-md border border-slate-300 bg-white px-2.5 py-1 text-[11px] font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
          >
            {busy ? 'Grouping…' : grouped ? 'Group what is new' : 'Group the descriptions'}
          </button>
        ) : null}
      </header>

      {!profile.available ? (
        /* Why there is nothing, rather than an empty panel. A register that is
           not attached and a register nobody has grouped are different things
           to do next. */
        <p className="px-4 py-4 text-xs text-slate-500">
          {profile.reason || 'Nothing has grouped these descriptions yet.'}
        </p>
      ) : (
        <ul className="divide-y divide-slate-100">
          {profile.slices.map((slice) => (
            <li key={slice.label} className="px-4 py-2">
              <div className="flex items-baseline justify-between gap-3">
                <span
                  className={`min-w-0 truncate text-xs ${
                    slice.placed ? 'text-slate-800' : 'text-slate-500 italic'
                  }`}
                  dir={RTL.test(slice.label) ? 'rtl' : 'ltr'}
                  title={slice.label}
                >
                  {slice.label}
                </span>
                <span className="shrink-0 font-mono text-xs tabular-nums text-slate-600">
                  {slice.share.toFixed(1)}% · {sar(slice.amount)}
                </span>
              </div>
              {/* The bar is the share the row already states, drawn so a
                  reader can see the shape without reading twelve numbers.
                  Muted for the two residues, because they are what the
                  profile could not say rather than part of what it did. */}
              <div className="mt-1 h-1 w-full overflow-hidden rounded-full bg-slate-100">
                <div
                  className={`h-full rounded-full ${slice.placed ? 'bg-brand-500' : 'bg-slate-300'}`}
                  style={{ width: `${Math.min(slice.share, 100)}%` }}
                />
              </div>
              <p className="mt-0.5 text-[10px] text-slate-400">
                {slice.lines} line(s)
                {slice.wordings > 0 ? `, ${slice.wordings} description(s)` : null}
              </p>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}
