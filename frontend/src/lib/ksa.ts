/**
 * Validation and formatting helpers for Saudi (KSA) tax identifiers issued by
 * ZATCA (Zakat, Tax and Customs Authority).
 *
 * Structure applied here:
 *
 *   TIN  - 10 digits, leading digit `3`.
 *          The 10th digit is a check digit in ZATCA's scheme.
 *
 *   VAT  - 15 digits, composed of:
 *            [0..9]   the taxpayer's 10-digit TIN
 *            [10..12] 3-digit branch / establishment serial (e.g. `001`)
 *            [13..14] `03`, the tax-type segment for VAT
 *          Which is why every KSA VAT number both starts and ends with `3`.
 *
 * ZATCA does not publish the check-digit algorithm, so digit 10 is treated as
 * an opaque digit: we validate structure and TIN/VAT consistency only, and
 * never reject a number on a checksum we would have to guess.
 */

export const TIN_LENGTH = 10
export const VAT_LENGTH = 15

/** Leading digit assigned to KSA in the GCC numbering scheme. */
const KSA_PREFIX = '3'

/** Tax-type segment identifying VAT, occupying the final two digits. */
const VAT_TAX_TYPE_SEGMENT = '03'

const DEFAULT_BRANCH = '001'

/** Strips spaces, dashes and other separators people paste in from certificates. */
export function normaliseDigits(value: string): string {
  return value.replace(/\D/g, '')
}

/** Returns an error message, or null when the TIN is structurally valid. */
export function validateTin(raw: string): string | null {
  const tin = normaliseDigits(raw)
  if (!tin) return 'TIN is required.'
  if (tin.length !== TIN_LENGTH) {
    return `TIN must be exactly ${TIN_LENGTH} digits (got ${tin.length}).`
  }
  if (!tin.startsWith(KSA_PREFIX)) {
    return `KSA TIN must start with ${KSA_PREFIX}.`
  }
  return null
}

/**
 * Returns an error message, or null when the VAT number is structurally valid.
 * When `tin` is supplied, the first 10 digits must match it.
 */
export function validateVatNumber(raw: string, tin?: string): string | null {
  const vat = normaliseDigits(raw)
  if (!vat) return 'VAT registration number is required.'
  if (vat.length !== VAT_LENGTH) {
    return `VAT number must be exactly ${VAT_LENGTH} digits (got ${vat.length}).`
  }
  if (!vat.startsWith(KSA_PREFIX)) {
    return `KSA VAT number must start with ${KSA_PREFIX}.`
  }
  if (!vat.endsWith(VAT_TAX_TYPE_SEGMENT)) {
    return `VAT number must end with ${VAT_TAX_TYPE_SEGMENT} (the VAT tax-type segment).`
  }
  if (tin) {
    const normalisedTin = normaliseDigits(tin)
    if (normalisedTin.length === TIN_LENGTH && !vat.startsWith(normalisedTin)) {
      return 'First 10 digits of the VAT number must match the taxpayer TIN.'
    }
  }
  return null
}

/** Splits a valid VAT number into its ZATCA segments, or null if malformed. */
export function parseVatNumber(raw: string): { tin: string; branch: string; taxType: string } | null {
  const vat = normaliseDigits(raw)
  if (validateVatNumber(vat)) return null
  return {
    tin: vat.slice(0, TIN_LENGTH),
    branch: vat.slice(TIN_LENGTH, TIN_LENGTH + 3),
    taxType: vat.slice(TIN_LENGTH + 3),
  }
}

/** Builds the VAT registration number implied by a TIN and branch serial. */
export function vatNumberFromTin(tin: string, branch = DEFAULT_BRANCH): string {
  const normalisedTin = normaliseDigits(tin)
  if (normalisedTin.length !== TIN_LENGTH) return ''
  const branchSegment = normaliseDigits(branch).padStart(3, '0').slice(-3)
  return `${normalisedTin}${branchSegment}${VAT_TAX_TYPE_SEGMENT}`
}

/**
 * Generates a structurally valid demo TIN. This does not reproduce ZATCA's
 * check-digit algorithm and must not be used to mint real registrations.
 */
export function generateTin(): string {
  let tin = KSA_PREFIX
  for (let i = 1; i < TIN_LENGTH; i += 1) {
    tin += Math.floor(Math.random() * 10).toString()
  }
  return tin
}

/** Groups a VAT number as 3-4-4-4 so 15 digits stay readable in a table. */
export function formatVatNumber(raw: string): string {
  const vat = normaliseDigits(raw)
  if (vat.length !== VAT_LENGTH) return raw
  return `${vat.slice(0, 3)} ${vat.slice(3, 7)} ${vat.slice(7, 11)} ${vat.slice(11)}`
}

/** Groups a TIN as 3-3-4. */
export function formatTin(raw: string): string {
  const tin = normaliseDigits(raw)
  if (tin.length !== TIN_LENGTH) return raw
  return `${tin.slice(0, 3)} ${tin.slice(3, 6)} ${tin.slice(6)}`
}

/**
 * Accepts KSA mobile numbers as `+9665XXXXXXXX` or the local `05XXXXXXXX`.
 * Returns an error message, or null when valid.
 */
export function validateKsaPhone(raw: string): string | null {
  const digits = normaliseDigits(raw)
  if (!digits) return 'Contact phone is required.'
  if (/^9665\d{8}$/.test(digits)) return null
  if (/^05\d{8}$/.test(digits)) return null
  return 'Enter a KSA mobile number, e.g. +966 5X XXX XXXX or 05X XXX XXXX.'
}

/** Renders any accepted KSA mobile input as `+966 5X XXX XXXX`. */
export function formatKsaPhone(raw: string): string {
  const digits = normaliseDigits(raw)
  const national = digits.startsWith('966') ? digits.slice(3) : digits.replace(/^0/, '')
  if (national.length !== 9) return raw
  return `+966 ${national.slice(0, 2)} ${national.slice(2, 5)} ${national.slice(5)}`
}

export function validateEmail(raw: string): string | null {
  const email = raw.trim()
  if (!email) return 'Email is required.'
  if (!/^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(email)) return 'Enter a valid email address.'
  return null
}
