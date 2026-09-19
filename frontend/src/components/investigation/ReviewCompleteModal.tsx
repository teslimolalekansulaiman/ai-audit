import { count } from '../../investigation/display'
import type { ReviewCompleted } from '../../investigation/types'
import { CheckIcon } from '../Icons'

interface Props {
  result: ReviewCompleted
  /** Where the letter is edited and sent. */
  onGoToCorrespondence: () => void
  /** Where a decided issue is written up. */
  onGoToFindings: () => void
  onClose: () => void
}

/**
 * What finishing the review actually produced, and the one place to go next.
 *
 * The review ends in one of two states and they lead to opposite screens. Where
 * asks were held on the issues, they have just been gathered into a single
 * letter and the auditor's next act is to read and send it. Where nothing was
 * asked, every issue is decided and the next act is to write the findings up.
 * Said as a line of prose under the issue list, as it used to be, both read as
 * a status message and neither took anyone anywhere - so the auditor finished
 * the review and then had to work out where the letter had gone.
 *
 * It is a modal because it is the end of a task rather than the state of one.
 * Nothing else on the screen is worth reading at that moment, and the thing
 * that is worth reading is a decision with two answers.
 */
export function ReviewCompleteModal({
  result, onGoToCorrespondence, onGoToFindings, onClose,
}: Props) {
  // The count and the letter are separate facts and can disagree: items are
  // approved onto the request whether or not a letter could be composed from
  // them. So the wording follows the count and the button follows the letter.
  const asked = result.itemsDrafted > 0
  const letter = result.correspondenceId !== null

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-ink/50 p-4 backdrop-blur-sm">
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="review-complete-title"
        className="w-full max-w-lg rounded-2xl bg-white p-6 shadow-2xl"
      >
        <div className="flex items-start gap-3">
          <span className="mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-teal-soft text-teal-ink">
            <CheckIcon className="h-5 w-5" />
          </span>
          <div className="min-w-0">
            <h2 id="review-complete-title" className="text-lg font-semibold text-ink">
              {asked ? 'Ready to write to the taxpayer' : 'Nothing to ask the taxpayer'}
            </h2>
            <p className="mt-0.5 text-sm text-ink-muted">
              {count(result.status.total)} issue(s) decided
              {result.status.confirmed > 0
                ? `, ${count(result.status.confirmed)} confirmed as findings`
                : ''}
              .
            </p>
          </div>
        </div>

        <div className="mt-4 rounded-xl border border-sand-rule bg-sand-paper px-4 py-3 text-sm text-ink-soft">
          {asked ? (
            letter ? (
              <>
                The {count(result.itemsDrafted)} ask(s) you held while working have been gathered
                into one letter, <span className="font-medium text-ink">{result.requestNumber}</span>.
                Nothing has been sent — it is waiting under Correspondence to taxpayer for you to
                read and send.
              </>
            ) : (
              <>
                The {count(result.itemsDrafted)} ask(s) you held are approved on{' '}
                <span className="font-medium text-ink">{result.requestNumber}</span>, but no letter
                was composed for them. They are under Correspondence to taxpayer.
              </>
            )
          ) : (
            <>
              Every issue is decided and none of them needs anything further from the taxpayer, so
              there is no letter to send. What is left is to write up what was confirmed.
            </>
          )}
        </div>

        <div className="mt-6 flex flex-wrap justify-end gap-2">
          <button type="button" onClick={onClose} className="btn-secondary">
            Stay on the issues
          </button>
          <button
            type="button"
            onClick={asked ? onGoToCorrespondence : onGoToFindings}
            className="btn-primary"
          >
            {asked ? 'Open the letter' : 'Go to findings and report'}
          </button>
        </div>
      </div>
    </div>
  )
}
