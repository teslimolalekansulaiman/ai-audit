/**
 * Reference-data context and accessor hook.
 *
 * Kept apart from the provider component so this module exports no components
 * and React Fast Refresh keeps working for both files.
 */

import { createContext, use } from 'react'
import type { CaseStatus, GastatActivity, GastatSection, SizeOption, StatusOption, TeamRoster } from '../types'

export interface ReferenceData {
  sections: GastatSection[]
  activities: GastatActivity[]
  statuses: StatusOption[]
  sizes: SizeOption[]
  roster: TeamRoster
  /** `46 - Wholesale trade...`, falling back to the raw code. */
  activityLabel: (code: string) => string
  activityByCode: (code: string) => GastatActivity | undefined
  statusLabel: (status: CaseStatus) => string
}

export const ReferenceContext = createContext<ReferenceData | null>(null)

export function useReference(): ReferenceData {
  const value = use(ReferenceContext)
  if (!value) throw new Error('useReference must be used inside a ReferenceProvider')
  return value
}
