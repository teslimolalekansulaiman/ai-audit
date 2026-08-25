/** Excel evidence attached to one case. */

import { useCallback, useEffect, useState } from 'react'
import { caseApi } from '../lib/api'
import type { CaseDocument, DocumentRejection } from '../types'

interface UseCaseDocuments {
  documents: CaseDocument[]
  isLoading: boolean
  error: string | null
  isUploading: boolean
  /** Files the server refused, with the reason for each. */
  rejections: DocumentRejection[]
  upload: (files: File[]) => Promise<void>
  remove: (documentId: string) => Promise<void>
  dismissRejections: () => void
  reload: () => void
}

export function useCaseDocuments(caseId: string): UseCaseDocuments {
  const [documents, setDocuments] = useState<CaseDocument[]>([])
  const [isLoading, setIsLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [attempt, setAttempt] = useState(0)
  const [isUploading, setIsUploading] = useState(false)
  const [rejections, setRejections] = useState<DocumentRejection[]>([])

  useEffect(() => {
    let cancelled = false
    caseApi
      .listDocuments(caseId)
      .then((loaded) => {
        if (cancelled) return
        setDocuments(loaded)
        setError(null)
      })
      .catch((cause: unknown) => {
        if (cancelled) return
        setError(cause instanceof Error ? cause.message : 'Failed to load attachments.')
      })
      .finally(() => {
        if (!cancelled) setIsLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [caseId, attempt])

  const reload = useCallback(() => {
    setIsLoading(true)
    setError(null)
    setAttempt((current) => current + 1)
  }, [])

  const upload = useCallback(
    async (files: File[]) => {
      if (files.length === 0) return
      setIsUploading(true)
      setError(null)
      try {
        const result = await caseApi.uploadDocuments(caseId, files)
        // Newest first, matching the server's ordering.
        setDocuments((current) => [...result.accepted.reverse(), ...current])
        setRejections(result.rejected)
      } catch (cause) {
        setError(cause instanceof Error ? cause.message : 'Upload failed.')
      } finally {
        setIsUploading(false)
      }
    },
    [caseId],
  )

  const remove = useCallback(
    async (documentId: string) => {
      try {
        await caseApi.deleteDocument(caseId, documentId)
        setDocuments((current) => current.filter((item) => item.id !== documentId))
      } catch (cause) {
        setError(cause instanceof Error ? cause.message : 'Could not remove the attachment.')
      }
    },
    [caseId],
  )

  const dismissRejections = useCallback(() => setRejections([]), [])

  return { documents, isLoading, error, isUploading, rejections, upload, remove, dismissRejections, reload }
}
