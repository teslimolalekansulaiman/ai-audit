import { useEffect, useMemo, useRef, useState } from 'react'
import { useReference } from '../../context/reference'
import type { GastatActivity } from '../../types'
import { CheckIcon, ChevronIcon, CloseIcon, SearchIcon } from '../Icons'

interface ActivityMultiSelectProps {
  id: string
  selected: string[]
  onChange: (codes: string[]) => void
  error?: string | null
}

/**
 * Searchable multi-select over the GASTAT (ISIC Rev. 4) activity list. A
 * taxpayer can carry several registered activities, so selection is additive
 * and each choice appears as a removable chip.
 */
export function ActivityMultiSelect({ id, selected, onChange, error }: ActivityMultiSelectProps) {
  const { activities, sections, activityByCode } = useReference()
  const sectionLabels = useMemo(
    () => new Map(sections.map((section) => [section.code, section.label])),
    [sections],
  )
  const [isOpen, setIsOpen] = useState(false)
  const [query, setQuery] = useState('')
  const containerRef = useRef<HTMLDivElement>(null)
  const searchRef = useRef<HTMLInputElement>(null)

  useEffect(() => {
    if (!isOpen) return
    searchRef.current?.focus()

    function onPointerDown(event: MouseEvent) {
      if (!containerRef.current?.contains(event.target as Node)) setIsOpen(false)
    }
    function onKeyDown(event: KeyboardEvent) {
      if (event.key === 'Escape') {
        event.stopPropagation()
        setIsOpen(false)
      }
    }

    document.addEventListener('mousedown', onPointerDown)
    document.addEventListener('keydown', onKeyDown, true)
    return () => {
      document.removeEventListener('mousedown', onPointerDown)
      document.removeEventListener('keydown', onKeyDown, true)
    }
  }, [isOpen])

  const grouped = useMemo(() => {
    const needle = query.trim().toLowerCase()
    const matches = needle
      ? activities.filter(
          (activity) =>
            activity.code.includes(needle) ||
            activity.label.toLowerCase().includes(needle) ||
            activity.sectionLabel.toLowerCase().includes(needle),
        )
      : activities

    const bySection = new Map<string, GastatActivity[]>()
    for (const activity of matches) {
      const bucket = bySection.get(activity.section)
      if (bucket) bucket.push(activity)
      else bySection.set(activity.section, [activity])
    }
    return [...bySection.entries()]
  }, [activities, query])

  function toggle(code: string) {
    onChange(selected.includes(code) ? selected.filter((item) => item !== code) : [...selected, code])
  }

  return (
    <div ref={containerRef} className="relative">
      <button
        type="button"
        id={id}
        onClick={() => setIsOpen((open) => !open)}
        aria-expanded={isOpen}
        aria-haspopup="listbox"
        className={`field-input flex items-center justify-between text-left ${error ? 'field-input-error' : ''}`}
      >
        <span className={selected.length ? 'text-slate-900' : 'text-slate-400'}>
          {selected.length
            ? `${selected.length} ${selected.length === 1 ? 'activity' : 'activities'} selected`
            : 'Select one or more GASTAT activities'}
        </span>
        <ChevronIcon className={`h-4 w-4 shrink-0 text-slate-400 transition ${isOpen ? 'rotate-180' : ''}`} />
      </button>

      {selected.length > 0 ? (
        <ul className="mt-2 flex flex-wrap gap-1.5">
          {selected.map((code) => {
            const activity = activityByCode(code)
            return (
              <li
                key={code}
                className="inline-flex max-w-full items-center gap-1.5 rounded-md bg-brand-50 py-1 pr-1 pl-2 text-xs font-medium text-brand-800 ring-1 ring-brand-200 ring-inset"
              >
                <span className="truncate">
                  {code} - {activity?.label ?? 'Unknown activity'}
                </span>
                <button
                  type="button"
                  onClick={() => toggle(code)}
                  aria-label={`Remove activity ${code}`}
                  className="rounded p-0.5 text-brand-700 transition hover:bg-brand-100"
                >
                  <CloseIcon className="h-3 w-3" />
                </button>
              </li>
            )
          })}
        </ul>
      ) : null}

      {isOpen ? (
        <div className="absolute z-30 mt-2 w-full overflow-hidden rounded-lg border border-slate-200 bg-white shadow-lg">
          <div className="relative border-b border-slate-100 p-2">
            <SearchIcon className="pointer-events-none absolute top-1/2 left-4 h-4 w-4 -translate-y-1/2 text-slate-400" />
            <input
              ref={searchRef}
              type="text"
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              placeholder="Search by activity name, code or sector"
              className="w-full rounded-md border border-slate-200 py-2 pr-3 pl-9 text-sm focus:border-brand-600 focus:outline-none"
            />
          </div>
          <ul role="listbox" aria-multiselectable="true" className="max-h-64 overflow-y-auto py-1">
            {grouped.length === 0 ? (
              <li className="px-3 py-6 text-center text-sm text-slate-500">No activities match "{query}".</li>
            ) : (
              grouped.map(([section, sectionActivities]) => (
                <li key={section}>
                  <p className="sticky top-0 bg-slate-50 px-3 py-1.5 text-[11px] font-semibold tracking-wide text-slate-500 uppercase">
                    {section} - {sectionLabels.get(section)}
                  </p>
                  <ul>
                    {sectionActivities.map((activity) => {
                      const isSelected = selected.includes(activity.code)
                      return (
                        <li key={activity.code}>
                          <button
                            type="button"
                            role="option"
                            aria-selected={isSelected}
                            onClick={() => toggle(activity.code)}
                            className="flex w-full items-start gap-2.5 px-3 py-2 text-left text-sm transition hover:bg-slate-50"
                          >
                            <span
                              className={`mt-0.5 flex h-4 w-4 shrink-0 items-center justify-center rounded border transition ${
                                isSelected ? 'border-brand-600 bg-brand-600 text-white' : 'border-slate-300 bg-white'
                              }`}
                            >
                              {isSelected ? <CheckIcon className="h-3 w-3" /> : null}
                            </span>
                            <span className="text-slate-700">
                              <span className="font-mono text-xs font-semibold text-slate-500">{activity.code}</span>{' '}
                              {activity.label}
                            </span>
                          </button>
                        </li>
                      )
                    })}
                  </ul>
                </li>
              ))
            )}
          </ul>
        </div>
      ) : null}
    </div>
  )
}
