/** Loads and mutates the audit case list through the API. */

import { useCallback, useEffect, useState } from 'react'
import { api } from '../lib/api'
import type { AuditCase, NewCasePayload } from '../types'

interface UseCases {
  cases: AuditCase[]
  isLoading: boolean
  error: string | null
  reload: () => void
  createCase: (payload: NewCasePayload) => Promise<AuditCase>
  /** Swaps in an updated case, e.g. after a status transition. */
  replaceCase: (updated: AuditCase) => void
}

/**
 * @param officer Only this officer's caseload, or every case when omitted.
 */
export function useCases(officer?: string): UseCases {
  const [cases, setCases] = useState<AuditCase[]>([])
  const [isLoading, setIsLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [attempt, setAttempt] = useState(0)

  // Fetching happens in the effect but state is set only from its async
  // callbacks; a superseded attempt is discarded so reloads cannot race.
  useEffect(() => {
    let cancelled = false
    api
      .listCases(officer)
      .then((loaded) => {
        if (cancelled) return
        setCases(loaded)
        setError(null)
      })
      .catch((cause: unknown) => {
        if (cancelled) return
        setError(cause instanceof Error ? cause.message : 'Failed to load audit cases.')
      })
      .finally(() => {
        if (!cancelled) setIsLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [attempt, officer])

  const reload = useCallback(() => {
    setIsLoading(true)
    setError(null)
    setAttempt((current) => current + 1)
  }, [])

  const createCase = useCallback(async (payload: NewCasePayload) => {
    const created = await api.createCase(payload)
    // Newest first, so a freshly opened case is visible without a reload.
    setCases((current) => [created, ...current])
    return created
  }, [])

  const replaceCase = useCallback((updated: AuditCase) => {
    setCases((current) => current.map((item) => (item.id === updated.id ? updated : item)))
  }, [])

  return { cases, isLoading, error, reload, createCase, replaceCase }
}
