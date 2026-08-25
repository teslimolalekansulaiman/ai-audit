"""Validation for Saudi (KSA) tax identifiers issued by ZATCA.

Structure enforced here:

    TIN  - 10 digits, leading digit ``3``. The 10th digit is a check digit in
           ZATCA's scheme.

    VAT  - 15 digits, composed of:
             [0:10]  the taxpayer's 10-digit TIN
             [10:13] 3-digit branch / establishment serial (e.g. ``001``)
             [13:15] ``03``, the tax-type segment for VAT
           Which is why every KSA VAT number both starts and ends with ``3``.

ZATCA does not publish the check-digit algorithm, so digit 10 is treated as an
opaque digit: structure and TIN/VAT consistency are validated, and a number is
never rejected on a checksum we would have to guess.
"""

import re

TIN_LENGTH = 10
VAT_LENGTH = 15

#: Leading digit assigned to KSA in the GCC numbering scheme.
KSA_PREFIX = "3"

#: Tax-type segment identifying VAT, occupying the final two digits.
VAT_TAX_TYPE_SEGMENT = "03"

DEFAULT_BRANCH = "001"

_NON_DIGITS = re.compile(r"\D")


class ValidationError(ValueError):
    """Raised when an identifier does not satisfy the ZATCA structure."""


def normalise_digits(value: str) -> str:
    """Strips spaces, dashes and other separators pasted in from certificates."""
    return _NON_DIGITS.sub("", value or "")


def validate_tin(raw: str) -> str:
    """Returns the normalised TIN, or raises :class:`ValidationError`."""
    tin = normalise_digits(raw)
    if not tin:
        raise ValidationError("TIN is required.")
    if len(tin) != TIN_LENGTH:
        raise ValidationError(f"TIN must be exactly {TIN_LENGTH} digits (got {len(tin)}).")
    if not tin.startswith(KSA_PREFIX):
        raise ValidationError(f"KSA TIN must start with {KSA_PREFIX}.")
    return tin


def validate_vat_number(raw: str, tin: str | None = None) -> str:
    """Returns the normalised VAT number, or raises :class:`ValidationError`.

    When ``tin`` is supplied, the first 10 digits must match it.
    """
    vat = normalise_digits(raw)
    if not vat:
        raise ValidationError("VAT registration number is required.")
    if len(vat) != VAT_LENGTH:
        raise ValidationError(f"VAT number must be exactly {VAT_LENGTH} digits (got {len(vat)}).")
    if not vat.startswith(KSA_PREFIX):
        raise ValidationError(f"KSA VAT number must start with {KSA_PREFIX}.")
    if not vat.endswith(VAT_TAX_TYPE_SEGMENT):
        raise ValidationError(f"VAT number must end with {VAT_TAX_TYPE_SEGMENT} (the VAT tax-type segment).")
    if tin:
        normalised_tin = normalise_digits(tin)
        if len(normalised_tin) == TIN_LENGTH and not vat.startswith(normalised_tin):
            raise ValidationError("First 10 digits of the VAT number must match the taxpayer TIN.")
    return vat


def parse_vat_number(raw: str) -> dict[str, str]:
    """Splits a valid VAT number into its ZATCA segments."""
    vat = validate_vat_number(raw)
    return {
        "tin": vat[:TIN_LENGTH],
        "branch": vat[TIN_LENGTH : TIN_LENGTH + 3],
        "tax_type": vat[TIN_LENGTH + 3 :],
    }


def vat_number_from_tin(tin: str, branch: str = DEFAULT_BRANCH) -> str:
    """Builds the VAT registration number implied by a TIN and branch serial."""
    normalised_tin = validate_tin(tin)
    branch_segment = normalise_digits(branch).rjust(3, "0")[-3:]
    return f"{normalised_tin}{branch_segment}{VAT_TAX_TYPE_SEGMENT}"


def format_tin(raw: str) -> str:
    """Groups a TIN as 3-3-4."""
    tin = normalise_digits(raw)
    if len(tin) != TIN_LENGTH:
        return raw
    return f"{tin[:3]} {tin[3:6]} {tin[6:]}"


def format_vat_number(raw: str) -> str:
    """Groups a VAT number as 3-4-4-4."""
    vat = normalise_digits(raw)
    if len(vat) != VAT_LENGTH:
        return raw
    return f"{vat[:3]} {vat[3:7]} {vat[7:11]} {vat[11:]}"


def validate_ksa_phone(raw: str) -> str:
    """Accepts ``+9665XXXXXXXX`` or the local ``05XXXXXXXX``; returns E.164 form."""
    digits = normalise_digits(raw)
    if not digits:
        raise ValidationError("Contact phone is required.")
    if re.fullmatch(r"9665\d{8}", digits):
        return f"+{digits}"
    if re.fullmatch(r"05\d{8}", digits):
        return f"+966{digits[1:]}"
    raise ValidationError("Enter a KSA mobile number, e.g. +966 5X XXX XXXX or 05X XXX XXXX.")
