import { useState } from 'react'
import { useModalDismiss } from '../hooks/useModalDismiss'
import type { Auditor } from '../types'
import { ChevronIcon } from './Icons'

/**
 * Who is looking, and therefore whose cases these are.
 *
 * The case list is one officer's caseload rather than the whole authority's, so
 * the screen has to say whose. Name and title, and the segment they work -
 * small and medium taxpayers, or large ones - because that is what decides
 * which cases can ever appear here.
 *
 * There is no sign-in behind this yet. Rather than hard-code a name and imply
 * an identity the system does not have, the box lets you change who you are and
 * says plainly that it is a stand-in. When real authentication arrives this
 * becomes a display of the session's identity and the switcher goes.
 */
export function SignedInAs({
  current,
  officers,
  onSelect,
}: {
  current: Auditor
  officers: Auditor[]
  onSelect: (officer: Auditor) => void
}) {
  const [open, setOpen] = useState(false)

  return (
    <div className="relative">
      <button
        type="button"
        onClick={() => setOpen((value) => !value)}
        aria-expanded={open}
        aria-haspopup="menu"
        className="flex items-center gap-3 rounded-xl border border-slate-200 bg-white px-3 py-2 text-left transition hover:border-slate-300 hover:shadow-sm"
      >
        <Initials name={current.name} />
        <span className="min-w-0">
          <span className="block truncate text-sm font-semibold text-slate-900">{current.name}</span>
          <span className="block truncate text-[11px] text-slate-500">
            {current.title}
            {current.caseloadLabel ? ` · ${current.caseloadLabel.toLowerCase()}` : ''}
          </span>
        </span>
        <ChevronIcon className={`h-3.5 w-3.5 shrink-0 text-slate-400 transition ${open ? '' : '-rotate-90'}`} />
      </button>

      {open ? <Switcher current={current} officers={officers} onSelect={onSelect} onClose={() => setOpen(false)} /> : null}
    </div>
  )
}

function Switcher({
  current, officers, onSelect, onClose,
}: {
  current: Auditor
  officers: Auditor[]
  onSelect: (officer: Auditor) => void
  onClose: () => void
}) {
  useModalDismiss(onClose)

  const groups = [
    { label: 'Small and medium taxpayers', people: officers.filter((o) => o.caseload === 'SMALL_MEDIUM') },
    { label: 'Large taxpayers', people: officers.filter((o) => o.caseload === 'LARGE') },
  ]

  return (
    <>
      <div className="fixed inset-0 z-30" onClick={onClose} aria-hidden="true" />
      <div
        role="menu"
        className="absolute right-0 z-40 mt-1.5 w-72 overflow-hidden rounded-xl border border-slate-200 bg-white shadow-xl"
      >
        <p className="border-b border-slate-100 px-4 py-2.5 text-[11px] leading-relaxed text-slate-500">
          Sign-in is not wired up yet. Choose who to view the workspace as — the case list shows
          only that officer's assignments.
        </p>

        {groups.map((group) => (
          <div key={group.label}>
            <p className="bg-slate-50 px-4 py-1.5 text-[10px] font-semibold tracking-wide text-slate-500 uppercase">
              {group.label}
            </p>
            <ul>
              {group.people.map((person) => (
                <li key={person.name}>
                  <button
                    type="button"
                    role="menuitem"
                    onClick={() => { onSelect(person); onClose() }}
                    className={`flex w-full items-center gap-3 px-4 py-2 text-left transition hover:bg-slate-50 ${
                      person.name === current.name ? 'bg-brand-50/60' : ''
                    }`}
                  >
                    <Initials name={person.name} />
                    <span className="min-w-0">
                      <span className="block truncate text-sm text-slate-900">{person.name}</span>
                      <span className="block truncate text-[11px] text-slate-500">{person.title}</span>
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          </div>
        ))}
      </div>
    </>
  )
}

function Initials({ name }: { name: string }) {
  const letters = name
    .split(/[\s-]+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((part) => part[0]?.toUpperCase() ?? '')
    .join('')

  return (
    <span
      aria-hidden="true"
      className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-brand-600 text-xs font-semibold text-white"
    >
      {letters}
    </span>
  )
}
