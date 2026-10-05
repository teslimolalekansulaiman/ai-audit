import { useEffect, useMemo, useRef, useState } from 'react'
import { useReference } from '../context/reference'
import { ApiError, api } from '../lib/api'
import { isValidCaseId } from '../lib/caseId'
import { isRangeValid } from '../lib/dates'
import { useModalDismiss } from '../hooks/useModalDismiss'
import {
  normaliseDigits,
  validateEmail,
  validateKsaPhone,
  validateTin,
  validateVatNumber,
  vatNumberFromTin,
} from '../lib/ksa'
import type { Auditor, AuditCase, NewCasePayload, TaxpayerSize, TeamRoster } from '../types'
import { PLACE_OF_AUDIT_LABEL, TAX_TYPE } from '../types'
import { CloseIcon, SparkIcon } from './Icons'
import { ActivityMultiSelect } from './form/ActivityMultiSelect'
import { Field, FormSection, LockedValue } from './form/Field'

interface FormState {
  name: string
  phone: string
  address: string
  activityCodes: string[]
  tin: string
  vatNumber: string
  email: string
  size: TaxpayerSize | ''
  caseId: string
  auditedBefore: 'yes' | 'no' | ''
  previousFindings: string
  creationReason: string
  createdOn: string
  taxPeriodFrom: string
  taxPeriodTo: string
  manager: string
  supervisor: string
  officer: string
}

type Errors = Partial<Record<keyof FormState, string>>

const EMPTY_FORM: FormState = {
  name: '',
  phone: '',
  address: '',
  activityCodes: [],
  tin: '',
  vatNumber: '',
  email: '',
  size: '',
  caseId: '',
  auditedBefore: '',
  previousFindings: '',
  creationReason: '',
  // Today, so the form opens ready to submit and the common case needs no
  // thought. Editable because the day a case was opened is not always the day
  // somebody typed it in - one raised on Sunday and entered on Tuesday is two
  // days old, and every clock on the case counts from here.
  createdOn: new Date().toISOString().slice(0, 10),
  taxPeriodFrom: '',
  taxPeriodTo: '',
  manager: '',
  supervisor: '',
  officer: '',
}

interface NewCaseModalProps {
  onCreate: (payload: NewCasePayload) => Promise<AuditCase>
  onClose: () => void
}

export function NewCaseModal({ onCreate, onClose }: NewCaseModalProps) {
  const { roster, sizes } = useReference()
  const [form, setForm] = useState<FormState>(EMPTY_FORM)
  const [errors, setErrors] = useState<Errors>({})
  const [formError, setFormError] = useState<string | null>(null)
  const [isSubmitting, setIsSubmitting] = useState(false)
  const [isDrafting, setIsDrafting] = useState(false)
  /** Said plainly when the model declined or was not configured. */
  const [draftNote, setDraftNote] = useState<string | null>(null)
  const firstFieldRef = useRef<HTMLInputElement>(null)

  useModalDismiss(onClose)
  useEffect(() => {
    firstFieldRef.current?.focus()
  }, [])

  // Pre-fill the case ID from the server so the form opens ready to submit.
  // The field stays editable and Generate re-fetches the next free number.
  useEffect(() => {
    let cancelled = false
    api
      .nextCaseNumber()
      .then((caseNumber) => {
        if (!cancelled) setForm((current) => (current.caseId ? current : { ...current, caseId: caseNumber }))
      })
      .catch(() => {
        /* Leave the field empty; the server allocates one if it stays blank. */
      })
    return () => {
      cancelled = true
    }
  }, [])

  function update<K extends keyof FormState>(key: K, value: FormState[K]) {
    setForm((current) => {
      const next = { ...current, [key]: value }
      // Changing the size can change who may be assigned, so an officer chosen
      // under the old size is cleared rather than left to be refused on submit.
      if (key === 'size' && next.officer && !mayAudit(roster, next.officer, value as TaxpayerSize)) {
        next.officer = ''
      }
      return next
    })
    setErrors((current) => (current[key] ? { ...current, [key]: undefined } : current))
  }

  /** The officers who may take a taxpayer of the size chosen so far. */
  const eligibleOfficers = useMemo(
    () => (form.size ? roster.officers.filter((person) => admits(person, form.size as TaxpayerSize)) : []),
    [roster.officers, form.size],
  )

  const derivedVat = useMemo(() => vatNumberFromTin(form.tin), [form.tin])

  /**
   * Client-side checks mirror the API's rules to give immediate feedback. The
   * server remains the authority and its errors are merged in on submit.
   */
  function validate(): Errors {
    const next: Errors = {}

    if (!form.name.trim()) next.name = 'Taxpayer name is required.'
    const phoneError = validateKsaPhone(form.phone)
    if (phoneError) next.phone = phoneError
    if (!form.address.trim()) next.address = 'Contact address is required.'
    const tinError = validateTin(form.tin)
    if (tinError) next.tin = tinError
    const vatError = validateVatNumber(form.vatNumber, form.tin)
    if (vatError) next.vatNumber = vatError
    const emailError = validateEmail(form.email)
    if (emailError) next.email = emailError
    if (!form.size) next.size = 'Select the taxpayer size.'

    const caseId = form.caseId.trim().toUpperCase()
    if (caseId && !isValidCaseId(caseId)) {
      next.caseId = 'Use the format VAT-YYYY-NNNNN, e.g. VAT-2026-00011.'
    }

    if (!form.auditedBefore) next.auditedBefore = 'Select whether this taxpayer has been audited before.'
    if (form.auditedBefore === 'yes' && !form.previousFindings.trim()) {
      next.previousFindings = 'Record what the previous audit found.'
    }
    if (!form.creationReason.trim()) next.creationReason = 'Case creation reason is required.'

    if (!form.createdOn) next.createdOn = 'The date the case was opened is required.'
    else if (form.createdOn > new Date().toISOString().slice(0, 10)) {
      // The server refuses it too. A case opened tomorrow is a negative number
      // of days old, and the age calculation floors at zero - so it would read
      // as opened today and say nothing about being wrong.
      next.createdOn = 'A case cannot be opened on a date that has not arrived yet.'
    }
    if (!form.taxPeriodFrom) next.taxPeriodFrom = 'Period start is required.'
    if (!form.taxPeriodTo) next.taxPeriodTo = 'Period end is required.'
    else if (form.taxPeriodFrom && !isRangeValid(form.taxPeriodFrom, form.taxPeriodTo)) {
      next.taxPeriodTo = 'Period end must fall on or after the start date.'
    }

    if (!form.manager) next.manager = 'Audit manager is required.'
    if (!form.supervisor) next.supervisor = 'Audit supervisor is required.'
    if (!form.officer) next.officer = 'Audit officer is required.'

    return next
  }

  function focusFirstError(found: Errors) {
    const firstKey = Object.keys(found)[0]
    document.getElementById(`field-${firstKey}`)?.scrollIntoView({ behavior: 'smooth', block: 'center' })
  }

  async function handleSubmit(event: React.FormEvent) {
    event.preventDefault()
    setFormError(null)

    const found = validate()
    if (Object.keys(found).length > 0) {
      setErrors(found)
      focusFirstError(found)
      return
    }

    setIsSubmitting(true)
    try {
      await onCreate({
        caseNumber: form.caseId.trim() ? form.caseId.trim().toUpperCase() : null,
        taxpayer: {
          name: form.name.trim(),
          contactPhone: form.phone.trim(),
          contactAddress: form.address.trim(),
          activityCodes: form.activityCodes,
          tin: normaliseDigits(form.tin),
          vatNumber: normaliseDigits(form.vatNumber),
          email: form.email.trim(),
          size: form.size as TaxpayerSize,
        },
        auditedBefore: form.auditedBefore === 'yes',
        previousFindings: form.auditedBefore === 'yes' ? form.previousFindings.trim() : '',
        creationReason: form.creationReason.trim(),
        createdOn: form.createdOn,
        taxPeriodFrom: form.taxPeriodFrom,
        taxPeriodTo: form.taxPeriodTo,
        team: { manager: form.manager, supervisor: form.supervisor, officer: form.officer },
      })
      onClose()
    } catch (cause) {
      if (cause instanceof ApiError && cause.issues.length > 0) {
        const serverErrors: Errors = {}
        const unmapped: string[] = []
        for (const issue of cause.issues) {
          if (issue.field) serverErrors[issue.field as keyof FormState] = issue.message
          else unmapped.push(issue.message)
        }
        setErrors(serverErrors)
        setFormError(unmapped.join(' ') || null)
        focusFirstError(serverErrors)
      } else {
        // 409 duplicate case ID lands here, as do network failures.
        const message = cause instanceof Error ? cause.message : 'Could not create the case.'
        if (/case id/i.test(message)) setErrors({ caseId: message })
        else setFormError(message)
      }
    } finally {
      setIsSubmitting(false)
    }
  }

  async function regenerateCaseId() {
    try {
      update('caseId', await api.nextCaseNumber())
    } catch {
      setFormError('Could not fetch the next case ID.')
    }
  }

  /**
   * Fills the form from a model-written draft.
   *
   * Everything it returns stays editable, and the case ID and team are left
   * alone: those are allocated and assigned by the server, and overwriting an
   * ID already fetched would strand the number the auditor was given. A draft
   * that did not happen says so rather than leaving the form silently unchanged.
   */
  async function autoGenerateCase() {
    setIsDrafting(true)
    setDraftNote(null)
    setFormError(null)
    try {
      const draft = await api.draftCase()
      if (!draft.drafted) {
        setDraftNote(draft.reason ?? 'Nothing was drafted. Fill the form by hand.')
        return
      }
      setForm((current) => ({
        ...current,
        name: draft.name,
        address: draft.address,
        activityCodes: draft.activityCodes,
        size: draft.size,
        tin: draft.tin,
        vatNumber: draft.vatNumber,
        phone: draft.phone,
        email: draft.email,
        creationReason: draft.creationReason,
        auditedBefore: draft.auditedBefore ? 'yes' : 'no',
        previousFindings: draft.previousFindings,
      }))
      setErrors({})
      setDraftNote('Drafted by the model. Review every field before creating the case.')
    } catch {
      setFormError('Could not draft a case.')
    } finally {
      setIsDrafting(false)
    }
  }

  async function autoAssignTeam() {
    try {
      const team = await api.autoAssignTeam()
      setForm((current) => ({ ...current, ...team }))
      setErrors((current) => ({ ...current, manager: undefined, supervisor: undefined, officer: undefined }))
    } catch {
      setFormError('Could not auto-assign the audit team.')
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-slate-900/50 p-4 backdrop-blur-sm sm:p-6">
      {/* Backdrop click closes; the dialog below stops propagation. */}
      <div className="absolute inset-0" onClick={onClose} aria-hidden="true" />

      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="new-case-title"
        className="relative my-4 w-full max-w-4xl rounded-2xl bg-slate-50 shadow-2xl"
      >
        <header className="sticky top-0 z-10 flex items-center justify-between gap-4 rounded-t-2xl border-b border-slate-200 bg-white px-6 py-4">
          <div>
            <h2 id="new-case-title" className="text-lg font-semibold text-slate-900">
              Create audit case
            </h2>
            <p className="text-sm text-slate-500">
              Register a taxpayer, define the audit scope and assign the team.
            </p>
          </div>
          <div className="flex items-center gap-2">
            {/* Fills the form so an auditor can see a whole case at once. It
                writes into fields, never into the record: the auditor still
                reviews every value and presses Create. */}
            <button
              type="button"
              onClick={autoGenerateCase}
              disabled={isDrafting}
              className="btn-secondary py-1.5 text-xs disabled:opacity-60"
              title="Draft a case with the configured model"
            >
              <SparkIcon className="h-3.5 w-3.5" />
              {isDrafting ? 'Drafting...' : 'Auto-generate'}
            </button>
            <button
              type="button"
              onClick={onClose}
              aria-label="Close"
              className="rounded-lg p-2 text-slate-500 transition hover:bg-slate-100 hover:text-slate-700"
            >
              <CloseIcon />
            </button>
          </div>
        </header>

        <form onSubmit={handleSubmit} noValidate className="space-y-5 px-6 py-6">
          {draftNote ? (
            <p className="rounded-lg border border-sky-200 bg-sky-50 px-4 py-3 text-sm text-sky-800">
              {draftNote}
            </p>
          ) : null}

          {formError ? (
            <p
              role="alert"
              className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm font-medium text-rose-700"
            >
              {formError}
            </p>
          ) : null}

          {/* ---------------------------------------------------------- 1 */}
          <FormSection
            step={1}
            title="Taxpayer information"
            description="Registration and contact details as held by ZATCA."
          >
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label="Taxpayer name" htmlFor="field-name" error={errors.name} required className="sm:col-span-2">
                <input
                  ref={firstFieldRef}
                  id="field-name"
                  type="text"
                  value={form.name}
                  onChange={(event) => update('name', event.target.value)}
                  placeholder="e.g. Al Rajhi Trading Establishment"
                  className={`field-input ${errors.name ? 'field-input-error' : ''}`}
                />
              </Field>

              <Field
                label="Contact phone"
                htmlFor="field-phone"
                error={errors.phone}
                hint="KSA mobile, e.g. +966 5X XXX XXXX"
                required
              >
                <input
                  id="field-phone"
                  type="tel"
                  value={form.phone}
                  onChange={(event) => update('phone', event.target.value)}
                  placeholder="+966 5X XXX XXXX"
                  className={`field-input ${errors.phone ? 'field-input-error' : ''}`}
                />
              </Field>

              <Field label="Email" htmlFor="field-email" error={errors.email} required>
                <input
                  id="field-email"
                  type="email"
                  value={form.email}
                  onChange={(event) => update('email', event.target.value)}
                  placeholder="tax@company.com.sa"
                  className={`field-input ${errors.email ? 'field-input-error' : ''}`}
                />
              </Field>

              <Field
                label="Contact address"
                htmlFor="field-address"
                error={errors.address}
                required
                className="sm:col-span-2"
              >
                <textarea
                  id="field-address"
                  rows={2}
                  value={form.address}
                  onChange={(event) => update('address', event.target.value)}
                  placeholder="Street, district, city and postal code"
                  className={`field-input resize-y ${errors.address ? 'field-input-error' : ''}`}
                />
              </Field>

              <Field
                label="Sector / economic activities (GASTAT)"
                htmlFor="field-activityCodes"
                error={errors.activityCodes}
                hint="ISIC Rev. 4 divisions as classified by GASTAT. Optional - select all that apply."
                className="sm:col-span-2"
              >
                <ActivityMultiSelect
                  id="field-activityCodes"
                  selected={form.activityCodes}
                  onChange={(codes) => update('activityCodes', codes)}
                  error={errors.activityCodes}
                />
              </Field>

              <Field
                label="Taxpayer size"
                htmlFor="field-size"
                error={errors.size}
                hint="Enterprise size classification."
                required
              >
                <select
                  id="field-size"
                  value={form.size}
                  onChange={(event) => update('size', event.target.value as TaxpayerSize)}
                  className={`field-input ${errors.size ? 'field-input-error' : ''}`}
                >
                  <option value="">Select size</option>
                  {sizes.map((option) => (
                    <option key={option.value} value={option.value}>
                      {option.label}
                    </option>
                  ))}
                </select>
              </Field>

              <Field
                label="TIN number"
                htmlFor="field-tin"
                error={errors.tin}
                hint="10 digits, starts with 3."
                required
              >
                <input
                  id="field-tin"
                  inputMode="numeric"
                  value={form.tin}
                  onChange={(event) => update('tin', event.target.value)}
                  placeholder="3XXXXXXXXX"
                  maxLength={14}
                  className={`field-input font-mono ${errors.tin ? 'field-input-error' : ''}`}
                />
              </Field>

              <Field
                label="VAT registration number"
                htmlFor="field-vatNumber"
                error={errors.vatNumber}
                hint="15 digits: TIN + 3-digit branch + 03."
                required
                className="sm:col-span-2"
              >
                <input
                  id="field-vatNumber"
                  inputMode="numeric"
                  value={form.vatNumber}
                  onChange={(event) => update('vatNumber', event.target.value)}
                  placeholder="3XXXXXXXXX00103"
                  maxLength={20}
                  className={`field-input font-mono ${errors.vatNumber ? 'field-input-error' : ''}`}
                />
                {derivedVat && normaliseDigits(form.vatNumber) !== derivedVat ? (
                  <button type="button" onClick={() => update('vatNumber', derivedVat)} className="btn-ghost mt-1.5">
                    <SparkIcon className="h-3.5 w-3.5" />
                    Derive {derivedVat} from TIN (branch 001)
                  </button>
                ) : null}
              </Field>
            </div>
          </FormSection>

          {/* ---------------------------------------------------------- 2 */}
          <FormSection
            step={2}
            title="Audit case information"
            description="Scope, period and the reason this case was raised."
          >
            <div className="grid gap-4 sm:grid-cols-2">
              <Field
                label="Audit case ID"
                htmlFor="field-caseId"
                error={errors.caseId}
                hint="Format VAT-YYYY-NNNNN. Leave blank to let the server allocate one."
              >
                <div className="flex gap-2">
                  <input
                    id="field-caseId"
                    type="text"
                    value={form.caseId}
                    onChange={(event) => update('caseId', event.target.value)}
                    className={`field-input font-mono ${errors.caseId ? 'field-input-error' : ''}`}
                  />
                  <button
                    type="button"
                    onClick={regenerateCaseId}
                    className="btn-secondary shrink-0 px-3"
                    title="Fetch the next available case ID"
                  >
                    <SparkIcon />
                    Generate
                  </button>
                </div>
              </Field>

              <Field
                label="Has this taxpayer been audited before?"
                error={errors.auditedBefore}
                required
                htmlFor="field-auditedBefore"
              >
                <div id="field-auditedBefore" className="flex gap-2">
                  {(['yes', 'no'] as const).map((option) => (
                    <label
                      key={option}
                      className={`flex flex-1 cursor-pointer items-center justify-center gap-2 rounded-lg border px-3 py-2 text-sm font-medium transition ${
                        form.auditedBefore === option
                          ? 'border-brand-600 bg-brand-50 text-brand-800'
                          : 'border-slate-300 bg-white text-slate-600 hover:bg-slate-50'
                      }`}
                    >
                      <input
                        type="radio"
                        name="auditedBefore"
                        value={option}
                        checked={form.auditedBefore === option}
                        onChange={() => update('auditedBefore', option)}
                        className="sr-only"
                      />
                      {option === 'yes' ? 'Yes' : 'No'}
                    </label>
                  ))}
                </div>
              </Field>

              <Field
                label="What was found last time?"
                htmlFor="field-previousFindings"
                error={errors.previousFindings}
                hint={
                  form.auditedBefore === 'yes'
                    ? 'Summarise the findings and how they were settled.'
                    : 'Available once a previous audit is recorded.'
                }
                required={form.auditedBefore === 'yes'}
                className="sm:col-span-2"
              >
                <textarea
                  id="field-previousFindings"
                  rows={2}
                  disabled={form.auditedBefore !== 'yes'}
                  value={form.auditedBefore === 'yes' ? form.previousFindings : ''}
                  onChange={(event) => update('previousFindings', event.target.value)}
                  placeholder="e.g. 2023 audit: output VAT understated on intercompany supplies; assessment settled."
                  className={`field-input resize-y ${errors.previousFindings ? 'field-input-error' : ''}`}
                />
              </Field>

              <Field
                label="Case creation reason"
                htmlFor="field-creationReason"
                error={errors.creationReason}
                required
                className="sm:col-span-2"
              >
                <textarea
                  id="field-creationReason"
                  rows={2}
                  value={form.creationReason}
                  onChange={(event) => update('creationReason', event.target.value)}
                  placeholder="e.g. Risk-based selection: input VAT deduction ratio above sector benchmark."
                  className={`field-input resize-y ${errors.creationReason ? 'field-input-error' : ''}`}
                />
              </Field>

              <Field
                label="Case opened on"
                htmlFor="field-createdOn"
                error={errors.createdOn}
                hint="Today unless the case was opened earlier. Everything counts from this date."
                required
              >
                <input
                  id="field-createdOn"
                  type="date"
                  max={new Date().toISOString().slice(0, 10)}
                  value={form.createdOn}
                  onChange={(event) => update('createdOn', event.target.value)}
                  className={`field-input ${errors.createdOn ? 'field-input-error' : ''}`}
                />
              </Field>

              <Field label="Tax period from" htmlFor="field-taxPeriodFrom" error={errors.taxPeriodFrom} required>
                <input
                  id="field-taxPeriodFrom"
                  type="date"
                  value={form.taxPeriodFrom}
                  onChange={(event) => update('taxPeriodFrom', event.target.value)}
                  className={`field-input ${errors.taxPeriodFrom ? 'field-input-error' : ''}`}
                />
              </Field>

              <Field label="Tax period to" htmlFor="field-taxPeriodTo" error={errors.taxPeriodTo} required>
                <input
                  id="field-taxPeriodTo"
                  type="date"
                  value={form.taxPeriodTo}
                  onChange={(event) => update('taxPeriodTo', event.target.value)}
                  className={`field-input ${errors.taxPeriodTo ? 'field-input-error' : ''}`}
                />
              </Field>

              <Field label="Tax type">
                <LockedValue value={TAX_TYPE} note="Fixed" />
              </Field>

              <Field label="Place of audit">
                <LockedValue value={PLACE_OF_AUDIT_LABEL} note="Fixed" />
              </Field>
            </div>
          </FormSection>

          {/* ---------------------------------------------------------- 3 */}
          <FormSection
            step={3}
            title="Assigned audit team"
            description="Manager, supervisor and officer responsible for this case."
            action={
              <button type="button" onClick={autoAssignTeam} className="btn-secondary py-1.5 text-xs">
                <SparkIcon className="h-3.5 w-3.5" />
                Auto-assign team
              </button>
            }
          >
            <div className="grid gap-4 sm:grid-cols-3">
              <Field label="Audit manager" htmlFor="field-manager" error={errors.manager} required>
                <select
                  id="field-manager"
                  value={form.manager}
                  onChange={(event) => update('manager', event.target.value)}
                  className={`field-input ${errors.manager ? 'field-input-error' : ''}`}
                >
                  <option value="">Select manager</option>
                  {roster.managers.map((person) => (
                    <option key={person.name} value={person.name}>
                      {person.name}
                    </option>
                  ))}
                </select>
              </Field>

              <Field label="Audit supervisor" htmlFor="field-supervisor" error={errors.supervisor} required>
                <select
                  id="field-supervisor"
                  value={form.supervisor}
                  onChange={(event) => update('supervisor', event.target.value)}
                  className={`field-input ${errors.supervisor ? 'field-input-error' : ''}`}
                >
                  <option value="">Select supervisor</option>
                  {roster.supervisors.map((person) => (
                    <option key={person.name} value={person.name}>
                      {person.name}
                    </option>
                  ))}
                </select>
              </Field>

              {/* Only the officers who may take this taxpayer. An officer works
                  small and medium taxpayers or large ones, never both, and the
                  API refuses a crossing - so offering one here would be offering
                  a choice that cannot be saved. */}
              <Field
                label="Audit officer"
                htmlFor="field-officer"
                error={errors.officer}
                required
                hint={
                  form.size
                    ? `Officers who work ${form.size === 'LARGE' ? 'large' : 'small and medium'} taxpayers.`
                    : 'Choose the taxpayer size first - it decides who may be assigned.'
                }
              >
                <select
                  id="field-officer"
                  value={form.officer}
                  onChange={(event) => update('officer', event.target.value)}
                  disabled={!form.size}
                  className={`field-input ${errors.officer ? 'field-input-error' : ''}`}
                >
                  <option value="">Select officer</option>
                  {eligibleOfficers.map((person) => (
                    <option key={person.name} value={person.name}>
                      {person.name} - {person.title}
                    </option>
                  ))}
                </select>
              </Field>
            </div>
          </FormSection>

          <footer className="sticky bottom-0 -mx-6 -mb-6 flex flex-wrap items-center justify-between gap-3 rounded-b-2xl border-t border-slate-200 bg-white px-6 py-4">
            <p className="text-xs text-slate-500">
              The case opens at status <span className="font-medium text-slate-700">Case Opened</span>.
            </p>
            <div className="flex gap-2">
              <button type="button" onClick={onClose} className="btn-secondary" disabled={isSubmitting}>
                Cancel
              </button>
              <button type="submit" className="btn-primary" disabled={isSubmitting}>
                {isSubmitting ? 'Creating...' : 'Create case'}
              </button>
            </div>
          </footer>
        </form>
      </div>
    </div>
  )
}


/**
 * Whether an officer's segment covers this taxpayer size.
 *
 * The same partition the server applies. Duplicated here only to keep the
 * selector from offering a choice the API would refuse - the server stays the
 * authority, and a disagreement surfaces as its error on submit.
 */
function admits(person: Auditor, size: TaxpayerSize): boolean {
  if (!person.caseload) return true
  return person.caseload === 'LARGE' ? size === 'LARGE' : size !== 'LARGE'
}

function mayAudit(roster: TeamRoster, name: string, size: TaxpayerSize): boolean {
  const person = roster.officers.find((entry) => entry.name === name)
  return person ? admits(person, size) : true
}
