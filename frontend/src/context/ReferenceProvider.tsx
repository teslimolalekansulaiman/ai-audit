/**
 * Reference data (GASTAT catalogue, workflow statuses, size options, staff
 * roster) is owned by the backend and fetched once at start-up, so the UI never
 * carries its own copy of a classification that can change.
 */

import { useCallback, useEffect, useMemo, useState, type ReactNode } from 'react'
import { api } from '../lib/api'
import { ReferenceContext, type ReferenceData } from './reference'

type LoadedData = Omit<ReferenceData, 'activityLabel' | 'activityByCode' | 'statusLabel'>

interface ReferenceProviderProps {
  children: ReactNode
  /** Rendered while the reference data loads, and on failure. */
  renderLoading: () => ReactNode
  renderError: (message: string, retry: () => void) => ReactNode
}

export function ReferenceProvider({ children, renderLoading, renderError }: ReferenceProviderProps) {
  const [data, setData] = useState<LoadedData | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [attempt, setAttempt] = useState(0)

  // State is only touched from the async callbacks, and a superseded attempt
  // is discarded, so a retry can never be overwritten by an earlier response.
  useEffect(() => {
    let cancelled = false
    Promise.all([api.getActivities(), api.getStatuses(), api.getTaxpayerSizes(), api.getTeamRoster()])
      .then(([catalogue, statuses, sizes, roster]) => {
        if (cancelled) return
        setData({ sections: catalogue.sections, activities: catalogue.activities, statuses, sizes, roster })
        setError(null)
      })
      .catch((cause: unknown) => {
        if (cancelled) return
        setError(cause instanceof Error ? cause.message : 'Failed to load reference data.')
      })
    return () => {
      cancelled = true
    }
  }, [attempt])

  const retry = useCallback(() => {
    setError(null)
    setData(null)
    setAttempt((current) => current + 1)
  }, [])

  const value = useMemo<ReferenceData | null>(() => {
    if (!data) return null
    const byCode = new Map(data.activities.map((activity) => [activity.code, activity]))
    const statusLabels = new Map(data.statuses.map((status) => [status.value, status.label]))
    return {
      ...data,
      activityByCode: (code) => byCode.get(code),
      activityLabel: (code) => {
        const activity = byCode.get(code)
        return activity ? `${activity.code} - ${activity.label}` : code
      },
      statusLabel: (status) => statusLabels.get(status) ?? status,
    }
  }, [data])

  if (error) return <>{renderError(error, retry)}</>
  if (!value) return <>{renderLoading()}</>
  return <ReferenceContext value={value}>{children}</ReferenceContext>
}
