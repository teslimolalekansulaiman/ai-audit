import { useRef, useState, type ReactNode } from 'react'
import { investigationApi } from '../../investigation/api'
import { COLUMN_QUESTIONS, ColumnMapping } from './ColumnMapping'
import { DocumentPreviewModal } from './DocumentPreviewModal'
import { PLANNING_ROUND, humanise, roundPhrase, sar } from '../../investigation/display'
import type {
  DocumentKindOption, EarlierVersion, InvestigationSummary, LedgerTier, PackSheet, PackSlot,
  SheetDetection, SheetKindReading,
} from '../../investigation/types'
import { ApiError } from '../../lib/api'
import { CloseIcon, EyeIcon, ReplaceIcon, TrashIcon, UploadIcon } from '../Icons'
import { StateNotice } from '../StateNotice'
import { Chip, Figure } from './primitives'

/**
 * One figure column on the VAT return card: the heading and the number under it
 * share a width, so a value always sits beneath the heading that names it.
 *
 * 104px holds the widest figure a return realistically carries - twelve mono
 * digits with separators and a leading minus - and both headings above it.
 */
const RETURN_COLUMN =
  'w-[104px] text-right text-[10px] font-semibold text-slate-400 uppercase'

const STATUS_TONE: Record<string, string> = {
  NOT_UPLOADED: 'bg-slate-100 text-slate-500 ring-slate-200',
  UPLOADED: 'bg-sky-50 text-sky-700 ring-sky-200',
  PROCESSING: 'bg-violet-50 text-violet-700 ring-violet-200',
  VALIDATED: 'bg-brand-50 text-brand-700 ring-brand-200',
  ERROR: 'bg-rose-50 text-rose-700 ring-rose-200',
}

/** An assignment the sheet's own columns argue against. */
interface Challenge {
  sheetId: string
  documentKind: string
  reason: string
}

interface Props {
  caseId: string
  summary: InvestigationSummary
  //: Only to keep "Clear analysis" from firing mid-round now that this screen
  //  no longer starts one.
  isRunning: boolean
  onRefresh: () => void
  onClearAnalysis: () => void
}

export function DataDocumentsTab({
  caseId, summary, isRunning, onRefresh, onClearAnalysis,
}: Props) {
  /** Two clicks, because this discards findings an auditor may have worked on. */
  const [confirmingClear, setConfirmingClear] = useState(false)
  /** The document open in the viewer, if any. */
  const [viewing, setViewing] = useState<string | null>(null)
  const [rejections, setRejections] = useState<{ filename: string; reason: string }[]>([])
  const [detections, setDetections] = useState<SheetDetection[]>([])
  const [busy, setBusy] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  //: An assignment the structural check objected to, awaiting a reason.
  const [challenged, setChallenged] = useState<Challenge | null>(null)
  //: What replacing or withdrawing a file did, where a round keeps the old one.
  const [notice, setNotice] = useState<string | null>(null)
  //: One picker for every Replace button, and the file it is replacing.
  const replaceInput = useRef<HTMLInputElement>(null)
  const replacing = useRef<string | null>(null)

  /** Attaches files. A null kind leaves it to the engine to work out. */
  async function upload(documentKind: string | null, files: FileList | null, key: string) {
    if (!files || files.length === 0) return
    setBusy(key)
    setError(null)
    try {
      const result = await investigationApi.uploadDocuments(caseId, documentKind, Array.from(files))
      setRejections(result.rejected)
      // Dropping on a card says what the auditor expected, so the per-sheet
      // readings are noise - except for the sheets that did not go in. Those
      // are the whole point of the drop having been checked, and leaving them
      // to be noticed further down the page is how a file ends up filed as
      // something it is not.
      setDetections(documentKind ? result.detected.filter((sheet) => !sheet.documentKind) : result.detected)
      onRefresh()
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Upload failed.')
    } finally {
      setBusy(null)
    }
  }

  /**
   * Names a sheet, which also confirms it.
   *
   * A 409 here is the structural check objecting: the sheet's own columns read
   * as something else. The auditor is shown what it found and can go ahead by
   * giving a reason, which is then part of the record.
   */
  async function assign(
    sheetId: string,
    payload: { documentKind?: string; included?: boolean; overrideReason?: string },
  ) {
    setBusy(sheetId)
    setError(null)
    try {
      await investigationApi.assignSheet(caseId, sheetId, payload)
      setDetections([])
      setChallenged(null)
      onRefresh()
    } catch (cause) {
      const message = cause instanceof Error ? cause.message : 'Could not reassign the sheet.'
      if (cause instanceof ApiError && cause.status === 409 && payload.documentKind) {
        setChallenged({ sheetId, documentKind: payload.documentKind, reason: message })
      } else {
        setError(message)
      }
    } finally {
      setBusy(null)
    }
  }

  /** Accepts the detected kind for every sheet still waiting on one. */
  async function confirmAll() {
    setBusy('confirm')
    setError(null)
    try {
      const result = await investigationApi.confirmSheets(caseId)
      setDetections([])
      if (result.needsAttention.length > 0) {
        setError(
          `${result.confirmed} confirmed. ${result.needsAttention.length} still need you to say ` +
          `what they are: ${result.needsAttention.map((sheet) => sheet.sheetName).join(', ')}.`,
        )
      }
      onRefresh()
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not confirm the worksheets.')
    } finally {
      setBusy(null)
    }
  }

  /**
   * Takes a file out of the current data. A round that read it keeps it, so
   * after a round this withdraws rather than deletes - and says so, because a
   * file gone from the card and a file gone from round 1 would be two very
   * different things to have happened.
   */
  async function detach(documentId: string) {
    setBusy(documentId)
    setError(null)
    setNotice(null)
    try {
      const result = await investigationApi.detachDocument(caseId, documentId)
      setDetections([])
      setNotice(result.keptForRounds?.length ? result.message : null)
      onRefresh()
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not detach the workbook.')
    } finally {
      setBusy(null)
    }
  }

  function pickReplacement(documentId: string) {
    replacing.current = documentId
    replaceInput.current?.click()
  }

  /**
   * Puts an updated version in the place of a file. Added beside it instead,
   * the two would be read as one population and every line counted twice.
   */
  async function replace(file: File | undefined) {
    const documentId = replacing.current
    replacing.current = null
    if (!file || !documentId) return
    setBusy(documentId)
    setError(null)
    setNotice(null)
    try {
      const result = await investigationApi.replaceDocument(caseId, documentId, file)
      setNotice(result.message)
      // Checked against what the old file was, as a drop on a card is checked:
      // the sheets that did not go in are the ones to look at.
      setDetections((result.detected ?? []).filter((sheet) => !sheet.documentKind))
      onRefresh()
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not replace the file.')
    } finally {
      setBusy(null)
    }
  }

  const hasRounds = summary.rounds.length > 0
  // The question an objection asks, under the sheet it objects to. It used to
  // sit at the top of the tab, out of sight of the sheet whose type had just
  // been chosen - so choosing a type for a held sheet looked like it did
  // nothing, and the sheet stayed held.
  const overrideFor = (sheetId: string): ReactNode =>
    challenged?.sheetId === sheetId ? (
      <OverrideRequired
        challenge={challenged}
        busy={busy === challenged.sheetId}
        onCancel={() => setChallenged(null)}
        onConfirm={(overrideReason) =>
          assign(challenged.sheetId, { documentKind: challenged.documentKind, overrideReason })
        }
      />
    ) : null
  // Kinds with nothing attached stay out of the way unless the pack pins them:
  // the three the arithmetic needs, and both directions of the customs
  // register. A slot that only appears once a file has been dropped on it is
  // one nobody knows exists.
  const slots = summary.pack.filter((slot) => slot.pinned || slot.core || slot.sheets.length > 0)
  // Everything the engine has read but nobody has yet accepted. These feed no
  // dataset, so the pack totals beside them are genuinely empty rather than low.
  const awaiting = [
    ...summary.unassigned,
    ...summary.pack.flatMap((slot) => slot.sheets.filter((sheet) => !sheet.confirmed)),
  ]

  return (
    <div className="space-y-5">
      {/* Readiness: says plainly what will and will not run, and where the
          control that runs it is.

          It used to carry that control itself, which made this the primary
          action of the tab - and the tab is now a sequence whose last step is
          settling what the file's own words mean. A run from here skipped it,
          which is the thing that made a first round report "could not
          classify" over work nobody had been given. So the button is on
          Readings, at the end, and this says so rather than leaving a panel
          that promises a run with no way to start one. */}
      <section className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-brand-200 bg-brand-50/60 px-5 py-4">
        <div className="min-w-0">
          <p className="text-sm font-semibold text-brand-800">{summary.readiness.message}</p>
          <p className="mt-1 text-xs text-brand-900/70">
            Will run: {summary.readiness.will_run.join(' · ') || 'nothing yet'}
          </p>
          {summary.readiness.will_skip.length > 0 ? (
            <p className="mt-0.5 text-xs text-slate-600">
              Will be skipped: {summary.readiness.will_skip.join(' · ')}
            </p>
          ) : null}
          <p className="mt-1.5 text-xs text-brand-900/70">
            Settle what the file says on <span className="font-semibold">Readings</span>, and run
            the investigation from the end of it.
          </p>
        </div>
        <div className="flex shrink-0 items-center gap-2">
          {/* Only once there is something to clear, and behind a confirmation:
              this throws away rounds, flags and findings, and the documents it
              keeps are the only reason it is recoverable at all. */}
          {hasRounds ? (
            confirmingClear ? (
              <span className="flex items-center gap-2 rounded-lg border border-rose-200 bg-rose-50 px-3 py-1.5">
                <span className="text-xs font-medium text-rose-800">
                  Discard {summary.rounds.length} round(s) and every finding?
                </span>
                <button
                  type="button"
                  className="rounded-md bg-rose-600 px-2.5 py-1 text-xs font-semibold text-white transition hover:bg-rose-700 disabled:opacity-60"
                  disabled={isRunning}
                  onClick={() => {
                    setConfirmingClear(false)
                    onClearAnalysis()
                  }}
                >
                  Clear it
                </button>
                <button
                  type="button"
                  className="text-xs font-medium text-slate-500 transition hover:text-slate-700"
                  onClick={() => setConfirmingClear(false)}
                >
                  Keep
                </button>
              </span>
            ) : (
              <button
                type="button"
                className="btn-ghost text-slate-500"
                disabled={isRunning}
                onClick={() => setConfirmingClear(true)}
                title="Discard the rounds and findings. The attached documents stay."
              >
                Clear analysis
              </button>
            )
          ) : null}
        </div>
      </section>

      {awaiting.length > 0 ? (
        <AwaitingConfirmation
          sheets={awaiting}
          busy={busy === 'confirm'}
          onConfirmAll={confirmAll}
        />
      ) : null}

      {/*
        Which document a sheet is, then which column is which. Two questions
        about the file itself, in the order they have to be answered, and
        neither of them guessed at - a sheet nobody has named parses into
        nothing, and a column nobody has bound is a figure read from the wrong
        place.

        What each account in the books is for used to be a third one here, and
        it is not a question about the file: a trial balance states a code and a
        name, and which of them holds the revenue is a reading of what those
        words mean. That is the same kind of question as what a purchase
        description means and what a deposit actually is, and all three are
        settled on Readings, the last section of this tab, with the rule and the
        article that ask for them. Two screens for one question is how an
        auditor comes to settle the chart in one of them and find the other
        still asking.

        What is here is what the file itself declares; what it means is a
        section of its own, and the investigation runs from the end of it.
      */}
      <ColumnMapping caseId={caseId} onSettled={onRefresh} />

      {error ? <StateNotice tone="error" title="Upload problem" message={error} /> : null}

      {rejections.length > 0 ? (
        <div className="rounded-lg border border-amber-200 bg-amber-50 px-4 py-3" role="alert">
          <div className="flex items-start justify-between gap-3">
            <div>
              <p className="text-sm font-semibold text-amber-900">
                {rejections.length} file{rejections.length === 1 ? '' : 's'} not attached
              </p>
              <ul className="mt-1.5 space-y-1">
                {rejections.map((rejection) => (
                  <li key={rejection.filename} className="text-sm text-amber-800">
                    <span className="font-medium">{rejection.filename}</span> - {rejection.reason}
                  </li>
                ))}
              </ul>
            </div>
            <button type="button" onClick={() => setRejections([])} aria-label="Dismiss"
                    className="rounded p-1 text-amber-700 transition hover:bg-amber-100">
              <CloseIcon className="h-4 w-4" />
            </button>
          </div>
        </div>
      ) : null}

      {notice ? (
        <div className="rounded-lg border border-brand-200 bg-brand-50 px-4 py-3" role="status">
          <div className="flex items-start justify-between gap-3">
            <p className="text-sm text-brand-900">{notice}</p>
            <button type="button" onClick={() => setNotice(null)} aria-label="Dismiss"
                    className="rounded p-1 text-brand-700 transition hover:bg-brand-100">
              <CloseIcon className="h-4 w-4" />
            </button>
          </div>
        </div>
      ) : null}

      <input
        ref={replaceInput}
        type="file"
        accept=".xlsx,.xlsm,.xls"
        className="hidden"
        aria-hidden="true"
        tabIndex={-1}
        onChange={(event) => { void replace(event.target.files?.[0]); event.target.value = '' }}
      />

      <section>
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h2 className="text-sm font-semibold text-slate-900">Investigation Pack</h2>
          <p className="text-xs text-slate-500">
            {countSheets(summary)} worksheet{countSheets(summary) === 1 ? '' : 's'} attached
          </p>
        </div>
        <p className="mt-1 text-sm text-slate-500">
          Attach whatever the taxpayer sent. Every sheet of every workbook is read and identified,
          and sheets of the same kind are analysed as one population - so a year can arrive as
          twelve files, or a whole pack as three tabs of one.
        </p>

        {SHOW_THE_DROP_ZONE ? (
          <DropZone
            busy={busy === 'pack'}
            onUpload={(files) => upload(null, files, 'pack')}
          />
        ) : null}

        {detections.length > 0 ? (
          <DetectionReport detections={detections} onDismiss={() => setDetections([])} />
        ) : null}

        {viewing ? (
          <DocumentPreviewModal caseId={caseId} documentId={viewing} onClose={() => setViewing(null)} />
        ) : null}

        {summary.unassigned.length > 0 ? (
          <UnassignedSheets
            sheets={summary.unassigned}
            options={summary.kindOptions}
            busy={busy}
            onAssign={assign}
            onDetach={detach}
            onReplace={pickReplacement}
            onView={setViewing}
            overrideFor={overrideFor}
          />
        ) : null}

        <div className="mt-3 grid gap-3 lg:grid-cols-3">
          {slots.map((slot) => (
            <PackCard
              key={slot.documentKind}
              slot={slot}
              options={summary.kindOptions}
              busy={busy}
              onUpload={(files) => upload(slot.documentKind, files, slot.documentKind)}
              onAssign={assign}
              onDetach={detach}
              onReplace={pickReplacement}
              onView={setViewing}
              overrideFor={overrideFor}
            />
          ))}
        </div>

        {(summary.earlierVersions ?? []).length > 0 ? (
          <EarlierVersions versions={summary.earlierVersions} onView={setViewing} />
        ) : null}
      </section>
    </div>
  )
}

/**
 * A trial balance's pairs of columns, each named.
 *
 * A debit and a credit total mean nothing until it is said which pair they are,
 * and a trial balance may carry three: the balance the period opened on, the
 * movement in it, and the balance it closed on. The card showed one unnamed
 * pair - the closing one, where there was one - so a file with three read as a
 * single debit and credit for no stated reason. Each pair is shown with whether
 * its sides agree, which is what a trial balance is read for first.
 */
function LedgerTiers({ tiers }: { tiers: LedgerTier[] }) {
  const cents = (value: string) => Math.round(Number(value) * 100)
  const apart = tiers.filter((tier) => cents(tier.debit) !== cents(tier.credit))
  return (
    <>
      <div className="flex items-baseline justify-between gap-2 border-b border-slate-100 pb-1">
        <span className="min-w-0" aria-hidden="true" />
        <span className="flex shrink-0 items-baseline gap-3">
          <span className={RETURN_COLUMN}>Debit</span>
          <span className={RETURN_COLUMN}>Credit</span>
        </span>
      </div>
      {tiers.map((tier) => (
        <div key={tier.tier} className="flex items-baseline justify-between gap-2">
          <span className="min-w-0 text-slate-500">{tier.label}</span>
          <span className="flex shrink-0 items-baseline gap-3">
            <span className="w-[104px] text-right">
              <Figure value={sar(tier.debit)} className="text-xs" />
            </span>
            <span className="w-[104px] text-right">
              <Figure value={sar(tier.credit)} className="text-xs" />
            </span>
          </span>
        </div>
      ))}
      {apart.length === 0 ? (
        <div className="text-slate-500">Debits equal credits in each.</div>
      ) : (
        apart.map((tier) => (
          <div key={tier.tier} className="text-amber-700">
            {tier.label}: debits and credits differ by{' '}
            {sar(Math.abs(cents(tier.debit) - cents(tier.credit)) / 100)}
          </div>
        ))
      )}
    </>
  )
}

/**
 * The figures this slot has, under the names its document gives them.
 *
 * Every population has a total and most have a second one, and what the second
 * one *is* differs: a trial balance's credits, a statement's payments, a
 * register's tax. Calling them all "Value" and "VAT" put a credit total under
 * the heading VAT on one card and a debit total under Value on another.
 *
 * A figure the file never stated is not shown at all. Zero and absent produce
 * the same number and mean opposite things, and "VAT 0.00" on a register with
 * no VAT column is the false-clean statement the whole engine exists to avoid:
 * an export carries no VAT by definition, and an import register that omits the
 * column says so in missingFields.
 */
function figuresFor(slot: PackSlot): { label: string; value: string }[] {
  const pair = (first: string, second: string) =>
    [
      slot.totalAmount ? { label: first, value: slot.totalAmount } : null,
      slot.totalGross ? { label: second, value: slot.totalGross } : null,
    ].filter((entry): entry is { label: string; value: string } => entry !== null)

  switch (slot.documentKind) {
    case 'TRIAL_BALANCE':
      return pair('Debits', 'Credits')
    case 'BANK_STATEMENT':
      return pair('Money in', 'Money out')
    case 'CUSTOMS_EXPORT':
      return slot.totalAmount ? [{ label: 'Value', value: slot.totalAmount }] : []
    // Paid and expected side by side, because the gap between them is the
    // point: an extract showing nothing paid against tax the authority
    // expected read as an import carrying no VAT while only one was shown. And
    // a value the file never stated says it was worked out, as it is wherever
    // else it appears.
    case 'CUSTOMS_IMPORT':
      return [
        ...(slot.totalAmount
          ? [{
              label: slot.valueDerived ? 'Value (worked out from the expected VAT)' : 'Value',
              value: slot.totalAmount,
            }]
          : []),
        ...(slot.missingFields.includes('import_vat')
          ? []
          : [{ label: 'VAT paid', value: slot.totalVat ?? '0' }]),
        ...(slot.expectedVat !== null ? [{ label: 'VAT expected', value: slot.expectedVat }] : []),
      ]
    // The same gate as the import register above, on the column this listing
    // names. An exempt population sums to no tax either way - because the
    // column was there and empty, or because there was no column - and the
    // default pair cannot tell those apart: it shows the sum, and a zero from
    // a column nobody supplied reads as a listing confirmed to carry no tax.
    // Shown where the column was read, because a figure in it is the finding.
    case 'EXEMPT_PURCHASES':
    case 'REVERSE_CHARGE_PURCHASES':
      return [
        ...(slot.totalAmount ? [{ label: 'Value', value: slot.totalAmount }] : []),
        ...(slot.missingFields.includes('input_vat')
          ? []
          : [{ label: 'VAT', value: slot.totalVat ?? '0' }]),
      ]
    default:
      return [
        ...(slot.totalAmount ? [{ label: 'Value', value: slot.totalAmount }] : []),
        ...(slot.totalVat ? [{ label: 'VAT', value: slot.totalVat }] : []),
      ]
  }
}

/** What one row of this kind is, so a count reads as what it counts. */
function rowNoun(documentKind: string, count?: number): string {
  const noun = pluralNoun(documentKind)
  return count === 1 ? noun.replace(/s$/, '') : noun
}

function pluralNoun(documentKind: string): string {
  if (documentKind.endsWith('REGISTER')) return 'invoices'
  // The taxpayer's own trade listings are registers filtered to one direction,
  // so a line of one is an invoice, not a declaration.
  if (documentKind === 'TAXPAYER_IMPORTS' || documentKind === 'TAXPAYER_EXPORTS') return 'invoices'
  // And so is a line of the exempt listing: a purchase register with one
  // treatment kept, not a different kind of record.
  if (documentKind === 'EXEMPT_PURCHASES' || documentKind === 'REVERSE_CHARGE_PURCHASES') {
    return 'invoices'
  }
  if (documentKind === 'CUSTOMS_IMPORT' || documentKind === 'CUSTOMS_EXPORT') return 'declarations'
  if (documentKind === 'TRIAL_BALANCE') return 'accounts'
  return 'rows'
}

function countSheets(summary: InvestigationSummary): number {
  return summary.pack.reduce((total, slot) => total + slot.sheets.length, 0) + summary.unassigned.length
}

/**
 * Whether the drop-anything zone is on the page.
 *
 * Off: nobody was using it. Every slot below takes its own files, which is how
 * the pack is actually assembled - a trial balance goes to the trial balance
 * card - and a second way in that nobody took was a panel the eye had to skip
 * before reaching the one they wanted.
 *
 * A switch rather than a deletion because the feature is sound and the reason
 * it is off is about how this office works rather than about the code: it
 * reads any workbook, identifies each sheet on its own and refuses to guess,
 * which is the right way in for a pack that arrives as one file of twelve tabs.
 * One line turns it back on, and the tests below hold it where it is until
 * somebody does.
 */
const SHOW_THE_DROP_ZONE = false

/** The way in: any workbook, any number, nothing chosen up front. */
function DropZone({ busy, onUpload }: { busy: boolean; onUpload: (files: FileList | null) => void }) {
  const inputRef = useRef<HTMLInputElement>(null)
  const [dragging, setDragging] = useState(false)
  const depth = useRef(0)

  return (
    <div
      data-testid="pack-dropzone"
      onDragEnter={(event) => { event.preventDefault(); depth.current += 1; setDragging(true) }}
      onDragOver={(event) => event.preventDefault()}
      onDragLeave={(event) => {
        event.preventDefault()
        depth.current -= 1
        if (depth.current <= 0) { depth.current = 0; setDragging(false) }
      }}
      onDrop={(event) => {
        event.preventDefault(); depth.current = 0; setDragging(false); onUpload(event.dataTransfer.files)
      }}
      className={`mt-3 flex flex-col items-center justify-center gap-2 rounded-xl border-2 border-dashed px-6 py-7 text-center transition ${
        dragging ? 'border-brand-600 bg-brand-50' : 'border-slate-300 bg-slate-50/60'
      }`}
    >
      <UploadIcon className="h-6 w-6 text-slate-400" />
      <p className="text-sm font-medium text-slate-700">
        {busy ? 'Reading the workbooks…' : dragging ? 'Drop them here' : 'Drop Excel workbooks here'}
      </p>
      <p className="max-w-md text-xs text-slate-500">
        Any number of files, any type. Each sheet is identified on its own, and anything the engine
        cannot place is put to you rather than guessed.
      </p>
      <button type="button" className="btn-secondary mt-1" disabled={busy}
              onClick={() => inputRef.current?.click()}>
        Browse files
      </button>
      <input
        ref={inputRef}
        type="file"
        accept=".xlsx,.xlsm,.xls"
        multiple
        className="hidden"
        onChange={(event) => { onUpload(event.target.files); event.target.value = '' }}
      />
    </div>
  )
}

/** What the engine made of what was just attached, and why. */
function DetectionReport({
  detections,
  onDismiss,
}: {
  detections: SheetDetection[]
  onDismiss: () => void
}) {
  //: None of them went in, which happens when every sheet of a drop was held.
  //: "3 sheets read" over three sheets nobody filed is the reassuring version
  //: of what actually happened.
  const held = detections.filter((sheet) => !sheet.documentKind).length
  const allHeld = held === detections.length
  return (
    <div
      className={`mt-3 rounded-lg border px-4 py-3 ${
        allHeld ? 'border-amber-200 bg-amber-50/70' : 'border-slate-200 bg-white'
      }`}
    >
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0 flex-1">
          <p className={`text-sm font-semibold ${allHeld ? 'text-amber-900' : 'text-slate-900'}`}>
            {allHeld
              ? `${held} sheet${held === 1 ? '' : 's'} not filed - ${held === 1 ? 'it needs' : 'they need'} your decision`
              : `${detections.length} sheet${detections.length === 1 ? '' : 's'} read`}
          </p>
          <ul className="mt-2 space-y-1.5">
            {detections.map((entry) => (
              <li key={`${entry.filename}:${entry.sheetName}`} className="text-xs">
                <span className="font-medium text-slate-700">{entry.filename}</span>
                <span className="text-slate-400"> / {entry.sheetName}</span>
                {' → '}
                {entry.kindLabel ? (
                  <span className="font-medium text-brand-700">{entry.kindLabel}</span>
                ) : (
                  <span className="font-medium text-amber-700">needs your decision</span>
                )}
                <span className="text-slate-500"> - {entry.reason}</span>
              </li>
            ))}
          </ul>
        </div>
        <button type="button" onClick={onDismiss} aria-label="Dismiss"
                className="rounded p-1 text-slate-400 transition hover:bg-slate-100 hover:text-slate-600">
          <CloseIcon className="h-4 w-4" />
        </button>
      </div>
    </div>
  )
}

/** Sheets nothing will analyse until the auditor says what they are. */
/**
 * Every sheet the engine has read but nobody has accepted.
 *
 * Shown as one action rather than a list of decisions: a twelve-tab workbook the
 * classifier read correctly should cost one click. The sheets it could not name
 * are listed separately below, because those are the ones that actually need a
 * person and a bulk accept deliberately leaves them alone.
 */
function AwaitingConfirmation({
  sheets,
  busy,
  onConfirmAll,
}: {
  sheets: PackSheet[]
  busy: boolean
  onConfirmAll: () => void
}) {
  // A sheet held against the card it was dropped on is a disagreement between
  // the auditor and the reading, and one whose headings and rows were read as
  // two different things is a disagreement between two readings. Accepting
  // either in bulk would settle it without asking, so each is left for its
  // own decision.
  const named = sheets.filter(
    (sheet) => (sheet.documentKind ?? sheet.detectedKind) && heldChoices(sheet).length === 0,
  )
  return (
    <section className="rounded-xl border border-amber-300 bg-amber-50 px-5 py-4" role="status">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0">
          <p className="text-sm font-semibold text-amber-900">
            {sheets.length} worksheet{sheets.length === 1 ? '' : 's'} waiting for you to confirm
            {sheets.length === 1 ? ' what it is' : ' what they are'}
          </p>
          <p className="mt-1 max-w-2xl text-xs text-amber-900/80">
            What a sheet is decides which rules run against it and whether its VAT is output or
            input, so a reading is offered rather than acted on. Until you confirm, these feed no
            dataset and the analysis will not run.
          </p>
        </div>
        {named.length > 0 ? (
          <button type="button" className="btn-primary shrink-0" disabled={busy} onClick={onConfirmAll}>
            {busy ? 'Confirming…' : `Confirm ${named.length} detected`}
          </button>
        ) : null}
      </div>
    </section>
  )
}

/**
 * The structural check objected, and the auditor is being asked why.
 *
 * Not a veto. The columns are evidence, not authority - a business really can
 * invoice supplier rebates on its sales template - so the auditor goes ahead by
 * saying so, and the reason joins the case file next to the sheet.
 */
function OverrideRequired({
  challenge,
  busy,
  onCancel,
  onConfirm,
}: {
  challenge: Challenge
  busy: boolean
  onCancel: () => void
  onConfirm: (reason: string) => void
}) {
  const [reason, setReason] = useState('')
  return (
    <section className="rounded-xl border border-rose-300 bg-rose-50 px-5 py-4" role="alert">
      <div className="flex items-start justify-between gap-3">
        <p className="text-sm font-semibold text-rose-900">This sheet reads as something else</p>
        <button type="button" onClick={onCancel} aria-label="Cancel"
                className="rounded p-1 text-rose-700 transition hover:bg-rose-100">
          <CloseIcon className="h-4 w-4" />
        </button>
      </div>
      <p className="mt-1 text-xs text-rose-900/80">{challenge.reason}</p>
      <label className="mt-3 block text-xs font-medium text-rose-900" htmlFor="override-reason">
        Why should it be read as {humanise(challenge.documentKind)} anyway?
      </label>
      <textarea
        id="override-reason"
        // It appears because a type was just chosen, so the next thing typed
        // is the answer to it.
        autoFocus
        rows={2}
        value={reason}
        onChange={(event) => setReason(event.target.value)}
        placeholder="e.g. Supplier rebates are invoiced on the sales template."
        className="mt-1.5 w-full rounded-lg border border-rose-200 bg-white px-3 py-2 text-sm
                   text-slate-900 placeholder:text-slate-400 focus:border-rose-400 focus:outline-none"
      />
      <div className="mt-2 flex items-center gap-2">
        <button
          type="button"
          className="btn-primary"
          disabled={busy || reason.trim().length === 0}
          onClick={() => onConfirm(reason.trim())}
        >
          {busy ? 'Saving…' : 'Confirm anyway'}
        </button>
        <button type="button" className="btn-ghost" onClick={onCancel}>
          Leave it as it is
        </button>
      </div>
    </section>
  )
}

function UnassignedSheets({
  sheets,
  options,
  busy,
  onAssign,
  onDetach,
  onReplace,
  onView,
  overrideFor,
}: {
  sheets: PackSheet[]
  options: DocumentKindOption[]
  busy: string | null
  onAssign: (
    sheetId: string,
    payload: { documentKind?: string; included?: boolean; overrideReason?: string },
  ) => void
  onDetach: (documentId: string) => void
  onReplace: (documentId: string) => void
  onView: (documentId: string) => void
  overrideFor: (sheetId: string) => ReactNode
}) {
  const labelOf = (kind: string) => options.find((option) => option.value === kind)?.label ?? humanise(kind)
  return (
    <div className="mt-3 rounded-xl border border-amber-200 bg-amber-50/70 px-4 py-3">
      <p className="text-sm font-semibold text-amber-900">
        {sheets.length} sheet{sheets.length === 1 ? '' : 's'} waiting on you
      </p>
      <p className="mt-0.5 text-xs text-amber-800">
        Nothing is analysed until a sheet has a kind. What a sheet is decides which rules run against
        it and whether its VAT is output or input, so it is not guessed.
      </p>
      <ul className="mt-2.5 space-y-2">
        {sheets.map((sheet) => (
          <li key={sheet.id} className="rounded-lg border border-amber-200 bg-white px-3 py-2.5">
            <div className="flex flex-wrap items-start justify-between gap-2">
              <div className="min-w-0">
                <p className="truncate text-sm font-medium text-slate-900">
                  {sheet.filename}
                  <span className="font-normal text-slate-400"> / {sheet.sheetName}</span>
                </p>
                <p className="mt-0.5 text-xs text-slate-500">
                  {sheet.dataRows.toLocaleString('en-GB')} row{sheet.dataRows === 1 ? '' : 's'}
                  {sheet.detectionReason ? ` · ${sheet.detectionReason}` : ''}
                </p>
              </div>
              <div className="flex shrink-0 items-center gap-2">
                <KindPicker
                  value={sheet.documentKind}
                  options={options}
                  suggested={sheet.alternatives.map((alt) => alt.documentKind)}
                  disabled={busy === sheet.id}
                  onChange={(documentKind) => onAssign(sheet.id, { documentKind })}
                />
                {/* Leaving a sheet out is a decision too, and it is the one the
                    auditor needs for a cover note or a tab of workings. */}
                <button
                  type="button"
                  disabled={busy === sheet.id}
                  onClick={() => onAssign(sheet.id, { included: false })}
                  className="shrink-0 rounded-lg border border-slate-200 px-2 py-1 text-xs
                             text-slate-600 transition hover:bg-slate-50"
                >
                  Set aside
                </button>
                <button
                  type="button"
                  aria-label={`View ${sheet.filename}`}
                  onClick={() => onView(sheet.documentId)}
                  className="shrink-0 rounded p-1 text-slate-400 transition hover:bg-slate-100 hover:text-slate-700"
                >
                  <EyeIcon className="h-3.5 w-3.5" />
                </button>
                <button
                  type="button"
                  aria-label={`Replace ${sheet.filename} with an updated version`}
                  title="Replace with an updated version"
                  disabled={busy === sheet.documentId}
                  onClick={() => onReplace(sheet.documentId)}
                  className="rounded p-1.5 text-slate-400 transition hover:bg-brand-50 hover:text-brand-700"
                >
                  <ReplaceIcon className="h-4 w-4" />
                </button>
                <button
                  type="button"
                  aria-label={`Detach ${sheet.filename}`}
                  title="Remove. A round that read it keeps its copy."
                  disabled={busy === sheet.documentId}
                  onClick={() => onDetach(sheet.documentId)}
                  className="rounded p-1.5 text-slate-400 transition hover:bg-rose-50 hover:text-rose-600"
                >
                  <TrashIcon className="h-4 w-4" />
                </button>
              </div>
            </div>
            {/* The cells the model quoted, where it read the rows. The reason
                above says what it made of them; these are what to check. */}
            <QuotedCells reading={modelRead(sheet)} />
            {/* The question the hold is asking, as the answers it has: the card
                the file was dropped on, what its columns read as, and what the
                model read from its rows where that is something else again. */}
            {(() => {
              const choices = heldChoices(sheet)
              if (choices.length === 0) return null
              return (
                <div className="mt-2 flex flex-wrap items-center gap-2">
                  {choices.map((choice, index) => (
                    <button
                      key={choice.documentKind}
                      type="button"
                      disabled={busy === sheet.id}
                      onClick={() => onAssign(sheet.id, { documentKind: choice.documentKind })}
                      className={index === 0 ? 'btn-secondary text-xs' : 'btn-ghost text-xs'}
                    >
                      File as {labelOf(choice.documentKind)} - {choice.why}
                    </button>
                  ))}
                </div>
              )
            })()}
            {overrideFor(sheet.id) ? <div className="mt-2">{overrideFor(sheet.id)}</div> : null}
          </li>
        ))}
      </ul>
    </div>
  )
}

/** The card a held sheet was dropped on, and what it reads as instead - or null. */
function heldAgainst(sheet: PackSheet): { stated: string; suggests: string | null } | null {
  if (sheet.confirmed || !('stated' in sheet.consistency)) return null
  const { verdict, stated, suggests } = sheet.consistency
  if (verdict !== 'CONTRADICTED' && verdict !== 'UNSUPPORTED') return null
  return { stated, suggests }
}

/** The kind a model read a sheet as, where the reading counted: it survived its
 *  checks and the sheet has that kind's shape. */
function modelRead(sheet: PackSheet): SheetKindReading | null {
  const kind = sheet.reading?.kind
  if (!kind || !kind.read || !kind.kind || !kind.supported) return null
  return kind
}

/** The answers a sheet waiting on the auditor has, each with where it came
 *  from: the card it was dropped on first, then its headings, then the model. */
function heldChoices(sheet: PackSheet): { documentKind: string; why: string }[] {
  const choices: { documentKind: string; why: string }[] = []
  const add = (documentKind: string | null | undefined, why: string) => {
    if (documentKind && !choices.some((choice) => choice.documentKind === documentKind)) {
      choices.push({ documentKind, why })
    }
  }
  const against = heldAgainst(sheet)
  const read = modelRead(sheet)
  if (against !== null) {
    add(against.stated, 'where you dropped it')
    add(against.suggests, 'what its columns read as')
    add(read?.kind, 'what the model read from its rows')
  } else if (!sheet.confirmed && read?.outcome === 'DISPUTES') {
    add(sheet.detectedKind, 'what its headings read as')
    add(read.kind, 'what the model read from its rows')
  }
  return choices
}

/** The cells a reading quoted, by their position in the file. */
function QuotedCells({ reading }: { reading: SheetKindReading | null }) {
  if (reading === null || reading.evidence.length === 0) return null
  return (
    <p className="mt-1 text-[11px] text-slate-500">
      Quoted from the file:{' '}
      {reading.evidence.map((quote, index) => (
        <span key={quote.cell}>
          {index > 0 ? ', ' : ''}"<bdi>{quote.quote}</bdi>" ({quote.cell})
        </span>
      ))}
    </p>
  )
}

/** What the model read on a filed sheet, beside the sheet it is about: what
 *  the sheet was read as, which columns were placed and how each was checked,
 *  and any answer the checks refused. Nothing here was confirmed by anybody,
 *  and it says so. */
function ReadFromRows({ sheet, labelOf }: { sheet: PackSheet; labelOf: (kind: string) => string }) {
  const kind = modelRead(sheet)
  const columns = sheet.reading?.columns
  const accepted = columns?.accepted ?? []
  const rejected = columns?.rejected ?? []
  if (kind === null && accepted.length === 0 && rejected.length === 0) return null
  return (
    <div className="mt-1 space-y-0.5 text-[11px] leading-relaxed text-slate-500">
      {kind !== null && kind.kind && sheet.documentKind && kind.kind !== sheet.documentKind ? (
        // Filed as something else - by the auditor, who may. The model's
        // reading stays on the record as the second opinion it was.
        <p>
          The model read its rows as {labelOf(kind.kind)}; filed as {labelOf(sheet.documentKind)}.
          {kind.reason ? ` ${kind.reason}` : ''}
        </p>
      ) : kind !== null && kind.kind ? (
        <p>
          Read by the model as {labelOf(kind.kind)} from its rows
          {kind.evidence.length > 0 ? (
            <>
              {' '}- {kind.evidence.map((quote, index) => (
                <span key={quote.cell}>
                  {index > 0 ? ', ' : ''}"<bdi>{quote.quote}</bdi>" ({quote.cell})
                </span>
              ))}
            </>
          ) : null}
          {kind.reason ? `. ${kind.reason}` : '.'}
        </p>
      ) : null}
      {accepted.length > 0 ? (
        <p>
          Columns read by the model:{' '}
          {accepted.map((answer, index) => (
            <span key={answer.field}>
              {index > 0 ? '; ' : ''}
              {humanise(answer.field)}{' '}
              {answer.column === null ? (
                'is not in this file'
              ) : (
                <>
                  is "<bdi>{answer.header}</bdi>"{answer.basis === 'arithmetic' ? ' (the sums agree)' : ''}
                </>
              )}
            </span>
          ))}
          .{' '}
          <button
            type="button"
            onClick={showColumnQuestions}
            className="font-medium text-brand-700 hover:underline"
          >
            Check or change them
          </button>
        </p>
      ) : null}
      {rejected.length > 0 ? (
        <p className="text-amber-700">
          Not used:{' '}
          {rejected.map((answer, index) => (
            <span key={`${answer.field}-${index}`}>
              {index > 0 ? '; ' : ''}
              {humanise(answer.field)}
              {answer.column ? ` as column ${answer.column}` : ''} - {answer.why}
            </span>
          ))}
        </p>
      ) : null}
    </div>
  )
}

/** The kinds a sheet can be. Candidates the engine weighed come first. */
function KindPicker({
  value,
  options,
  suggested = [],
  compact = false,
  disabled,
  onChange,
}: {
  value: string | null
  options: DocumentKindOption[]
  suggested?: string[]
  compact?: boolean
  disabled?: boolean
  onChange: (documentKind: string) => void
}) {
  const preferred = options.filter((option) => suggested.includes(option.value))
  const rest = options.filter((option) => !suggested.includes(option.value))

  return (
    <select
      value={value ?? ''}
      disabled={disabled}
      aria-label="What this sheet is"
      onChange={(event) => { if (event.target.value) onChange(event.target.value) }}
      className={`shrink-0 rounded-md border border-slate-300 bg-white text-slate-700 shadow-sm disabled:opacity-50 ${
        compact ? 'max-w-[7.5rem] px-1 py-0.5 text-[11px]' : 'px-2 py-1.5 text-xs'
      }`}
    >
      <option value="">Choose a kind…</option>
      {preferred.length > 0 ? (
        <optgroup label="Suggested">
          {preferred.map((option) => (
            <option key={option.value} value={option.value}>{option.label}</option>
          ))}
        </optgroup>
      ) : null}
      {preferred.length > 0 ? (
        <optgroup label="All types">
          {rest.map((option) => (
            <option key={option.value} value={option.value}>{option.label}</option>
          ))}
        </optgroup>
      ) : (
        rest.map((option) => (
          <option key={option.value} value={option.value}>{option.label}</option>
        ))
      )}
    </select>
  )
}

function showColumnQuestions() {
  document.getElementById(COLUMN_QUESTIONS)?.scrollIntoView({ behavior: 'smooth' })
}

function PackCard({
  slot,
  options,
  busy,
  onUpload,
  onAssign,
  onDetach,
  onReplace,
  onView,
  overrideFor,
}: {
  slot: PackSlot
  options: DocumentKindOption[]
  busy: string | null
  onUpload: (files: FileList | null) => void
  onAssign: (
    sheetId: string,
    payload: { documentKind?: string; included?: boolean; overrideReason?: string },
  ) => void
  onDetach: (documentId: string) => void
  onReplace: (documentId: string) => void
  onView: (documentId: string) => void
  overrideFor: (sheetId: string) => ReactNode
}) {
  const inputRef = useRef<HTMLInputElement>(null)
  const [dragging, setDragging] = useState(false)
  const depth = useRef(0)
  const empty = slot.sheets.length === 0
  const labelOf = (kind: string) => options.find((option) => option.value === kind)?.label ?? humanise(kind)
  // A file that could not be read has no figures, and a zero shown for one
  // reads as a file that was read and came to nothing - the same false
  // statement a check makes when it passes without looking.
  const unread = slot.parseError !== null && !slot.invoiceCount

  return (
    <div
      data-testid={`pack-slot-${slot.documentKind}`}
      onDragEnter={(event) => { event.preventDefault(); depth.current += 1; setDragging(true) }}
      onDragOver={(event) => event.preventDefault()}
      onDragLeave={(event) => {
        event.preventDefault()
        depth.current -= 1
        if (depth.current <= 0) { depth.current = 0; setDragging(false) }
      }}
      onDrop={(event) => {
        event.preventDefault(); depth.current = 0; setDragging(false); onUpload(event.dataTransfer.files)
      }}
      className={`flex flex-col rounded-xl border bg-white p-4 transition ${
        dragging ? 'border-brand-600 bg-brand-50' : empty ? 'border-dashed border-slate-300' : 'border-slate-200'
      }`}
    >
      <div className="flex items-start justify-between gap-2">
        <h3 className="text-sm font-semibold text-slate-900">{slot.label}</h3>
        <Chip label={humanise(slot.status)} tone={STATUS_TONE[slot.status] ?? STATUS_TONE.UPLOADED} />
      </div>

      {empty ? (
        <div className="mt-4 flex flex-1 flex-col items-center justify-center gap-2 py-4 text-center">
          <UploadIcon className="h-5 w-5 text-slate-400" />
          <p className="text-xs text-slate-500">
            {dragging ? `Drop the ${slot.label} here` : `Drag the ${slot.label} here`}
          </p>
        </div>
      ) : (
        <>
          {/* Combined figures first: this is what the rules see. */}
          <dl className="mt-3 space-y-1.5 text-xs">
            {slot.periodFrom ? (
              <div className="text-slate-500">Period {slot.periodFrom} → {slot.periodTo}</div>
            ) : null}
            {slot.invoiceCount !== null && !unread ? (
              <div className="text-slate-500">
                {slot.invoiceCount.toLocaleString('en-GB')} {rowNoun(slot.documentKind, slot.invoiceCount)}
                {slot.headingRows > 0 ? ' at the lowest level of the chart' : ''}
              </div>
            ) : null}
            {/* A chart listed at every level carries its group headings as
                rows of their own. They are accounts the file lists, not lines
                it failed to read, so they are counted apart from totals and
                notes - and said to have been checked, because a heading is
                only set aside where it equals what sits under it. */}
            {slot.headingRows > 0 ? (
              <div className="text-slate-500">
                {slot.headingRows} group heading{slot.headingRows === 1 ? '' : 's'} - each equals the
                sum of the accounts under it, so it is not counted again
              </div>
            ) : null}
            {/* A return is reported by its own boxes rather than by one value
                and one tax figure: the totals and the computation beneath them
                are what an auditor reads a return for, and what a
                reconciliation is checked against. */}
            {unread ? null : slot.returnBoxes.length > 0 ? (
              <>
                {/* Two figures against every box, and until now neither said
                    which it was. The columns are fixed rather than laid out by
                    content for the same reason the headings exist: several
                    boxes carry a tax figure and no value, and in a flex row
                    that single number slid over into the other column - so the
                    heading would have named the wrong one. A box that has no
                    figure on one side now leaves that side empty. */}
                <div className="flex items-baseline justify-between gap-2 border-b border-slate-100 pb-1">
                  <span className="min-w-0" aria-hidden="true" />
                  <span className="flex shrink-0 items-baseline gap-3">
                    <span className={RETURN_COLUMN}>Applied amount</span>
                    <span className={RETURN_COLUMN}>VAT amount</span>
                  </span>
                </div>
                {slot.returnBoxes.map((box) => (
                  <div key={box.code} className="flex items-baseline justify-between gap-2">
                    <span className="min-w-0 text-slate-500" dir="auto">
                      <span className="mr-1 text-slate-400">{box.code}</span>
                      {box.label}
                    </span>
                    <span className="flex shrink-0 items-baseline gap-3">
                      <span className="w-[104px] text-right">
                        {box.amount ? <Figure value={sar(box.amount)} className="text-xs" /> : null}
                      </span>
                      <span className="w-[104px] text-right">
                        {box.vat ? <Figure value={sar(box.vat)} className="text-xs" /> : null}
                      </span>
                    </span>
                  </div>
                ))}
              </>
            ) : slot.ledgerTiers.length > 0 ? (
              <LedgerTiers tiers={slot.ledgerTiers} />
            ) : (
              <>
                {figuresFor(slot).map((figure) => (
                  <div key={figure.label} className="flex justify-between gap-2">
                    <span className="text-slate-500">{figure.label}</span>
                    <Figure value={sar(figure.value)} className="text-xs" />
                  </div>
                ))}
              </>
            )}
            {slot.skippedRows > 0 ? (
              <div className="text-slate-500">
                {slot.skippedRows} line(s) read as a total or a note, not as {rowNoun(slot.documentKind)}
              </div>
            ) : null}
            {/* Both directions of the same question, and both are about the
                file rather than the taxpayer: what the schema expected and this
                export did not carry, and what it carried that nothing reads. */}
            {slot.missingFields.length > 0 ? (
              <div className="text-amber-700">
                Not in this file: {slot.missingFields.map((field) => field.replace(/_/g, ' ')).join(', ')}
              </div>
            ) : null}
            {/* The headings below are the file's own and may run right to left,
                so each is isolated from the English around it. */}
            {slot.unmappedColumns.length > 0 ? (
              <div className="text-amber-700">
                {/* A return is a form, so what nothing reads is a line of it
                    rather than a column - a box worded in a way the vocabulary
                    does not cover, whose figure is then in no box at all. */}
                {slot.documentKind === 'VAT_RETURN' ? 'Lines' : 'Columns'} no check reads:{' '}
                {slot.unmappedColumns.map((column, index) => (
                  <span key={column}>
                    {index > 0 ? ', ' : ''}
                    <bdi>{column}</bdi>
                  </span>
                ))}
              </div>
            ) : null}
            {slot.parseError ? <div className="text-rose-600">{slot.parseError}</div> : null}
            {/* The error above and the question that clears it were two places
                on the screen with nothing joining them, and the question sits
                above the pack - where nobody reading a card looks. */}
            {slot.sheets.some((sheet) => sheet.columnsOpen) ? (
              <div>
                <button
                  type="button"
                  onClick={showColumnQuestions}
                  className="font-medium text-brand-700 hover:underline"
                >
                  Answer which column is which
                </button>
              </div>
            ) : null}
            {!slot.analysed ? (
              <div className="text-slate-500">Held on the case. No rules read this type yet.</div>
            ) : null}
          </dl>

          <ul className="mt-3 space-y-2 border-t border-slate-100 pt-2.5">
            {slot.sheets.map((sheet) => (
              <li key={sheet.id} className={sheet.confirmed ? undefined : 'opacity-70'}>
                <p className="truncate text-xs font-medium text-slate-700" title={sheet.filename}>
                  {sheet.filename}
                  {sheet.confirmed ? null : (
                    <span className="ml-1.5 rounded bg-amber-100 px-1 py-px text-[10px]
                                     font-medium text-amber-800">
                      awaiting you
                    </span>
                  )}
                  {sheet.overrideReason ? (
                    <span
                      title={sheet.overrideReason}
                      className="ml-1.5 rounded bg-slate-100 px-1 py-px text-[10px] font-medium text-slate-600"
                    >
                      overruled
                    </span>
                  ) : null}
                </p>
                <div className="mt-0.5 flex items-center gap-2">
                  <p className="min-w-0 flex-1 truncate text-[11px] text-slate-400">
                    {sheet.sheetName}
                    {sheet.parsedRows ? ` · ${sheet.parsedRows.toLocaleString('en-GB')} rows` : ''}
                    {sheet.assignedBy === 'AUDITOR_CONFIRMED' ? ' · set by you' : ''}
                  </p>
                  <KindPicker
                    value={sheet.documentKind}
                    options={options}
                    compact
                    disabled={busy === sheet.id}
                    onChange={(documentKind) => onAssign(sheet.id, { documentKind })}
                  />
                  <button
                    type="button"
                    aria-label={`View ${sheet.filename}`}
                    onClick={() => onView(sheet.documentId)}
                    className="shrink-0 rounded p-1 text-slate-400 transition hover:bg-slate-100 hover:text-slate-700"
                  >
                    <EyeIcon className="h-3.5 w-3.5" />
                  </button>
                  <button
                    type="button"
                    aria-label={`Replace ${sheet.filename} with an updated version`}
                    title="Replace with an updated version"
                    disabled={busy === sheet.documentId}
                    onClick={() => onReplace(sheet.documentId)}
                    className="shrink-0 rounded p-1 text-slate-400 transition hover:bg-brand-50 hover:text-brand-700"
                  >
                    <ReplaceIcon className="h-3.5 w-3.5" />
                  </button>
                  <button
                    type="button"
                    aria-label={`Detach ${sheet.filename}`}
                    title="Remove. A round that read it keeps its copy."
                    disabled={busy === sheet.documentId}
                    onClick={() => onDetach(sheet.documentId)}
                    className="shrink-0 rounded p-1 text-slate-400 transition hover:bg-rose-50 hover:text-rose-600"
                  >
                    <TrashIcon className="h-3.5 w-3.5" />
                  </button>
                </div>
                {(sheet.replaces ?? []).length > 0 ? (
                  <p className="mt-0.5 truncate text-[11px] text-slate-500">
                    In place of {sheet.replaces.join(', ')}, which earlier rounds keep
                  </p>
                ) : null}
                <ReadFromRows sheet={sheet} labelOf={labelOf} />
                {/* Two sheets under one kind are one population, and nothing in
                    the columns says whether that is a quarter sent a month to a
                    tab or a register with a listing beside it. Sharing no
                    treatment is what the second looks like, so it is said here,
                    on the sheet, before a round reads it as one. */}
                {sheet.treatmentsApart.length > 0 ? (
                  <p className="mt-1 text-[11px] text-amber-700">
                    Shares no treatment with the other sheets here: it carries{' '}
                    {sheet.treatmentsApart.map((treatment, index) => (
                      <span key={treatment}>
                        {index > 0 ? ', ' : ''}"<bdi>{treatment}</bdi>"
                      </span>
                    ))}
                    {sheet.treatmentsApartMore > 0 ? ` and ${sheet.treatmentsApartMore} more` : ''}. It
                    is read into one population with them; if it is a listing of its own, choose that type.
                  </p>
                ) : null}
                {overrideFor(sheet.id) ? <div className="mt-2">{overrideFor(sheet.id)}</div> : null}
              </li>
            ))}
          </ul>
        </>
      )}

      <button
        type="button"
        onClick={() => inputRef.current?.click()}
        disabled={busy === slot.documentKind}
        className="btn-secondary mt-4 w-full justify-center text-xs"
      >
        {busy === slot.documentKind
          ? 'Reading…'
          : empty
            ? `Attach ${slot.label}`
            : `Add another ${slot.label}`}
      </button>
      <input
        ref={inputRef}
        type="file"
        accept=".xlsx,.xlsm,.xls"
        multiple
        className="hidden"
        onChange={(event) => { onUpload(event.target.files); event.target.value = '' }}
      />
    </div>
  )
}

/**
 * Files out of the current data, kept because a round read them.
 *
 * Listed so the file an earlier round read can still be found and opened: the
 * question an auditor asks of a replaced register is where it went, and the
 * answer belongs beside the file that took its place.
 */
function EarlierVersions({
  versions,
  onView,
}: {
  versions: EarlierVersion[]
  onView: (documentId: string) => void
}) {
  return (
    <div className="mt-4 rounded-xl border border-slate-200 bg-slate-50/70 px-4 py-3">
      <p className="text-sm font-semibold text-slate-800">Earlier versions</p>
      <p className="mt-0.5 text-xs text-slate-500">
        Out of the current data, so the next round does not read them. Each is kept for the rounds
        that read it, and those rounds still show it as it was.
      </p>
      <ul className="mt-2.5 space-y-2">
        {versions.map((version) => (
          <li key={version.documentId} className="flex items-center gap-2">
            <div className="min-w-0 flex-1">
              <p className="truncate text-xs font-medium text-slate-700" title={version.filename}>
                {version.filename}
              </p>
              <p className="truncate text-[11px] text-slate-500">
                {version.replacedBy ? `Replaced by ${version.replacedBy}` : 'Withdrawn'}
                {version.readAs.length > 0 ? ` · ${version.readAs.join(', ')}` : ''}
                {version.readByRounds.length > 0
                  ? ` · read by ${roundsNamed(version.readByRounds)}`
                  : ' · no round reads it now'}
              </p>
            </div>
            <button
              type="button"
              aria-label={`View ${version.filename}`}
              onClick={() => onView(version.documentId)}
              className="shrink-0 rounded p-1 text-slate-400 transition hover:bg-slate-100 hover:text-slate-700"
            >
              <EyeIcon className="h-3.5 w-3.5" />
            </button>
          </li>
        ))}
      </ul>
    </div>
  )
}

function roundsNamed(rounds: number[]): string {
  if (rounds.length === 1) return roundPhrase(rounds[0])
  if (rounds.includes(PLANNING_ROUND)) {
    const names = rounds.map(roundPhrase)
    return `${names.slice(0, -1).join(', ')} and ${names[names.length - 1]}`
  }
  return `rounds ${rounds.slice(0, -1).join(', ')} and ${rounds[rounds.length - 1]}`
}
