import { useReference } from '../../context/reference'
import { formatDate } from '../../lib/dates'
import { formatKsaPhone, formatTin, formatVatNumber } from '../../lib/ksa'
import type { AuditCase } from '../../types'
import { SizeBadge, StatusBadge } from '../StatusBadge'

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

export function DetailsTab({ auditCase }: { auditCase: AuditCase }) {
  const { activityLabel } = useReference()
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
          <ul className="space-y-1">
            {taxpayer.activityCodes.map((code) => (
              <li key={code}>{activityLabel(code)}</li>
            ))}
          </ul>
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
