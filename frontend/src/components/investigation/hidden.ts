/**
 * Panels that are built, kept, and not currently drawn.
 *
 * Hidden rather than deleted. Deleting a panel takes its component, its
 * reasoning and its tests with it, and the decision that something is not
 * wanted on screen this month is a lighter one than that - the Overview and
 * Option B sections are hidden the same way, in `navigation.ts`, for the same
 * reason.
 *
 * Everything here still builds, still type-checks, and still renders correctly
 * the moment its flag is turned off. Nothing below the flag was changed to
 * accommodate being hidden: if a panel needed rewiring to come back, this file
 * would be a slower delete rather than a switch.
 *
 * One file rather than three comments in three components, so putting a panel
 * back is one edit in a place somebody can find.
 */
export const HIDDEN_ON_VALIDATION = {
  /**
   * "Where the money is" and "How much was looked at" - {@link
   * ../ValidationFigures}. Two bars above the findings: open exposure ranked by
   * the VAT each finding puts in question, and the share of each population the
   * checks reached.
   */
  figures: true,

  /**
   * The rose banner counting open Critical exceptions and what they are worth.
   * Drawn by `ExceptionLog` when it leads a page, so hiding it here hides it on
   * Validation only - Reconciliation draws the same banner and still does. The
   * sign-off gate it describes is untouched: a Critical left open still blocks
   * finalisation and is still recorded as carried open, whether or not a banner
   * says so first.
   */
  blockingBanner: true,
} as const

export const HIDDEN_ON_RULES = {
  /**
   * The "Create a new rule" button on All rules, which opens {@link
   * ../NewRuleModal}. Only the button is hidden: the dialog, its preview and
   * approval gate, and the list of rules already written here are untouched,
   * and a rule approved before stays in force.
   */
  createRule: true,
} as const
