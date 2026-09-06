import { count, documentLabel, humanise } from '../../investigation/display'
import type { DocumentObservation } from '../../investigation/types'
import { Chip } from './primitives'

/**
 * What a document *is*, as distinct from what the rules made of it.
 *
 * A register whose supplier identifiers were replaced before it was sent fails
 * every identifier check on every row, and those findings are correct about the
 * file and worthless about the taxpayer. The engine withholds them; this is how
 * the screen says so.
 *
 * It used to be a banner across the top of the validation screen, which put a
 * fact about one register above the verdicts on all three. It now sits on the
 * card of the document it describes - but the whole reason it exists is that a
 * limitation nobody sees is indistinguishable from a clean pass, so it is
 * rendered in two registers: a chip that survives a card nobody opens, and the
 * full statement for the auditor who opens one.
 */

/**
 * The chip, for a card that has not been expanded.
 *
 * It carries the row count rather than the bare kind, because the count is the
 * claim. "Anonymised" beside "11 passed" reads as a label; "Anonymised · 918
 * rows not tested" beside "11 passed" is the sentence that stops an auditor
 * reading the passes as a statement about the register.
 */
function observationLabel(observation: DocumentObservation): string {
  if (observation.suppresses && observation.covers > 0) {
    return `${humanise(observation.kind)} · ${count(observation.covers)} rows not tested`
  }
  return humanise(observation.kind)
}

/**
 * Deliberately not the amber of a warning chip.
 *
 * The status chips beside it count what the rules found. This one says the
 * rules were reading a file that cannot answer, which is a different kind of
 * statement, and the two were a single ring shade apart.
 */
const OBSERVATION_TONE = 'bg-amber-100 text-amber-900 ring-amber-400 font-semibold'

export function ObservationChip({ observation }: { observation: DocumentObservation }) {
  return <Chip label={observationLabel(observation)} tone={OBSERVATION_TONE} />
}

/**
 * The full statement, above the verdicts it qualifies.
 *
 * Read before the rules rather than after them: saying that a register was
 * scrubbed underneath a list of identifier failures is saying it too late.
 * It carries how far the substitution reached and which checks it qualifies,
 * because a withheld check that does not report how much of the population it
 * could not assess is indistinguishable from one that looked and found nothing.
 */
export function ObservationRow({
  observation,
  document,
}: {
  observation: DocumentObservation
  /** Names the file it is about. Needed only when it stands outside its card. */
  document?: boolean
}) {
  return (
    <div className="border-b border-amber-200 bg-amber-50/60 px-5 py-3 last:border-b-0">
      <div className="flex flex-wrap items-baseline gap-2">
        <ObservationChip observation={observation} />
        {document ? (
          <span className="text-xs text-amber-900/60">{documentLabel(observation.document)}</span>
        ) : null}
      </div>
      <p className="mt-1 text-sm text-amber-950">{observation.statement}</p>
      <p className="mt-1 text-xs leading-relaxed text-amber-900/80">{observation.consequence}</p>
      {observation.suppresses && observation.covers > 0 ? (
        <p className="mt-1.5 text-xs leading-relaxed text-amber-900/80">
          Checks on that field are withheld for those rows rather than reported against the
          taxpayer. Any row that kept a real value is still tested, and{' '}
          {observation.qualifies.length > 0
            ? `${observation.qualifies.join(', ')} say how much of the population they could reach.`
            : 'the affected checks say how much of the population they could reach.'}
        </p>
      ) : null}
    </div>
  )
}

/**
 * Observations with nowhere else to go, boxed on their own.
 *
 * A section with no rule results is never rendered, so a document can be
 * attached, be observed, and have no card to put the observation on - and the
 * VAT return is exactly that case today, since no rule carries its category any
 * more. This is what stands between that and total silence.
 */
export function LooseObservations({ observations }: { observations: DocumentObservation[] }) {
  if (observations.length === 0) return null
  return (
    <div className="overflow-hidden rounded-xl border border-amber-200">
      {observations.map((observation, index) => (
        <ObservationRow key={index} observation={observation} document />
      ))}
    </div>
  )
}
