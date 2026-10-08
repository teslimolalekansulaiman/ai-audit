import { useState } from 'react'
import { useReference } from '../../context/reference'
import { api } from '../../lib/api'
import { formatDate } from '../../lib/dates'
import { formatKsaPhone, formatTin, formatVatNumber } from '../../lib/ksa'
import type { AuditCase } from '../../types'
import { SizeBadge, StatusBadge } from '../StatusBadge'
import { ActivityMultiSelect } from '../form/ActivityMultiSelect'

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="grid grid-cols-[minmax(0,180px)_1fr] gap-4 px-5 py-3">
      <dt className="text-sm text-slate-500">{label}</dt>
      <dd className="min-w-0 text-sm text-slate-900">{children}</dd>
    </div>
  )
}

function Panel({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="overflow-hidden rounded-xl border border-slate-200 bg-white">
      <h3 className="border-b border-slate-200 bg-slate-50/70 px-5 py-3 text-sm font-semibold text-slate-900">
        {title}
      </h3>
      <dl className="divide-y divide-slate-100">{children}</dl>
    </section>
  )
}

/**
 * The taxpayer's registered activities, and the one place they can be set
 * after the case was opened.
 *
 * A case may open before the sector is known, and every reading is asked
 * against it - whether a purchase was for the business, whether a receipt was
 * for a supply it makes. Shown as plain text until the auditor chooses to
 * change it, because it is the taxpayer's registration rather than something
 * this case owns, and a change here reaches every case on the same taxpayer.
 */
function Activities({
  auditCase,
  onCaseChanged,
}: {
  auditCase: AuditCase
  onCaseChanged: (updated: AuditCase) => void
}) {
  const { activityLabel } = useReference()
  const codes = auditCase.taxpayer.activityCodes
  const [editing, setEditing] = useState(false)
  const [chosen, setChosen] = useState<string[]>(codes)
  const [saving, setSaving] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)

  async function save() {
    setSaving(true)
    setProblem(null)
    try {
      onCaseChanged(await api.setActivities(auditCase.id, chosen))
      setEditing(false)
    } catch (cause) {
      setProblem(cause instanceof Error ? cause.message : 'Could not record the activities.')
    } finally {
      setSaving(false)
    }
  }

  if (!editing) {
    return (
      <div className="flex flex-wrap items-start justify-between gap-3">
        {codes.length ? (
          <ul className="space-y-1">
            {codes.map((code) => (
              <li key={code}>{activityLabel(code)}</li>
            ))}
          </ul>
        ) : (
          <p className="text-amber-800">
            Not recorded. Every reading of a purchase or a receipt is asked against the business
            activity, so they are being asked of a business with no trade.
          </p>
        )}
        <button
          type="button"
          onClick={() => {
            setChosen(codes)
            setEditing(true)
          }}
          className="shrink-0 rounded-lg px-2.5 py-1 text-xs font-medium text-brand-700 ring-1 ring-inset ring-slate-200 transition hover:bg-slate-50"
        >
          {codes.length ? 'Change' : 'Record activity'}
        </button>
      </div>
    )
  }

  return (
    <div className="space-y-2">
      <ActivityMultiSelect id="case-details-activities" selected={chosen} onChange={setChosen} />
      <p className="text-xs text-slate-500">
        This is the taxpayer&apos;s registration, so the change applies to every case on this taxpayer.
      </p>
      {problem ? <p className="text-xs text-rose-700">{problem}</p> : null}
      <div className="flex gap-2">
        <button
          type="button"
          onClick={() => void save()}
          disabled={saving}
          className="rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-medium text-white transition hover:bg-slate-700 disabled:opacity-40"
        >
          {saving ? 'Saving…' : 'Save'}
        </button>
        <button
          type="button"
          onClick={() => setEditing(false)}
          disabled={saving}
          className="rounded-lg px-3 py-1.5 text-xs font-medium text-slate-600 ring-1 ring-inset ring-slate-200 transition hover:bg-slate-50"
        >
          Cancel
        </button>
      </div>
    </div>
  )
}

export function DetailsTab({
  auditCase,
  onCaseChanged,
}: {
  auditCase: AuditCase
  onCaseChanged: (updated: AuditCase) => void
}) {
  const { taxpayer, team } = auditCase

  return (
    <div className="space-y-5">
      <Panel title="Taxpayer information">
        <Row label="Taxpayer name">
          <span className="flex flex-wrap items-center gap-2">
            {taxpayer.name}
            <SizeBadge label={taxpayer.sizeLabel} />
          </span>
        </Row>
        <Row label="TIN">
          <span className="font-mono text-xs">{formatTin(taxpayer.tin)}</span>
        </Row>
        <Row label="VAT registration no.">
          <span className="font-mono text-xs">{formatVatNumber(taxpayer.vatNumber)}</span>
        </Row>
        <Row label="Contact phone">{formatKsaPhone(taxpayer.contactPhone)}</Row>
        <Row label="Email">{taxpayer.email}</Row>
        <Row label="Contact address">{taxpayer.contactAddress}</Row>
        <Row label="Economic activities">
          <Activities auditCase={auditCase} onCaseChanged={onCaseChanged} />
        </Row>
      </Panel>

      <Panel title="Audit case information">
        <Row label="Audit case ID">
          <span className="font-mono text-xs font-semibold text-brand-700">{auditCase.caseNumber}</span>
        </Row>
        <Row label="Status">
          <StatusBadge status={auditCase.status} label={auditCase.statusLabel} />
        </Row>
        <Row label="Audited before">
          {auditCase.auditedBefore ? 'Yes' : 'No'}
        </Row>
        {auditCase.auditedBefore ? (
          <Row label="Previous findings">{auditCase.previousFindings || '-'}</Row>
        ) : null}
        <Row label="Case creation reason">{auditCase.creationReason}</Row>
        <Row label="Tax period">
          {formatDate(auditCase.taxPeriodFrom)} - {formatDate(auditCase.taxPeriodTo)}
        </Row>
        <Row label="Tax type">{auditCase.taxType}</Row>
        <Row label="Place of audit">Desk Audit</Row>
        <Row label="Created">{formatDate(auditCase.createdAt)}</Row>
      </Panel>

      <Panel title="Assigned audit team">
        <Row label="Audit manager">{team.manager}</Row>
        <Row label="Audit supervisor">{team.supervisor}</Row>
        <Row label="Audit officer">{team.officer}</Row>
      </Panel>
    </div>
  )
}
