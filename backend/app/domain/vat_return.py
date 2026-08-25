"""KSA VAT return structure.

The box layout follows the ZATCA return form: a sales section, a purchases
section, then the VAT computation. It is held as data rather than hardcoded in
rules so a box map can be corrected without touching the rule catalogue.

    Confirm this schema against the current official ZATCA form before
    production use. It is written from the published form layout, not from an
    authoritative machine-readable source.
"""

from dataclasses import dataclass
from enum import StrEnum


class BoxSection(StrEnum):
    SALES = "SALES"
    PURCHASES = "PURCHASES"
    COMPUTATION = "COMPUTATION"


@dataclass(frozen=True, slots=True)
class VatBox:
    code: str
    key: str
    label: str
    section: BoxSection
    #: Whether a VAT amount is reported against this box, not only a value.
    has_vat: bool
    #: True for boxes that are the sum of others; see TOTAL_COMPONENTS.
    is_total: bool = False
    #: Standard-rated boxes are the ones where value x rate should hold.
    standard_rated: bool = False


VAT_BOXES: tuple[VatBox, ...] = (
    VatBox("1", "standard_rated_sales", "Standard rated sales", BoxSection.SALES, True, standard_rated=True),
    VatBox(
        "2",
        "citizen_healthcare_education",
        "Private healthcare / education to citizens",
        BoxSection.SALES,
        True,
    ),
    VatBox("3", "zero_rated_domestic_sales", "Zero rated domestic sales", BoxSection.SALES, False),
    VatBox("4", "exports", "Exports", BoxSection.SALES, False),
    VatBox("5", "exempt_sales", "Exempt sales", BoxSection.SALES, False),
    VatBox("6", "total_sales", "Total sales", BoxSection.SALES, True, is_total=True),
    VatBox(
        "7",
        "standard_rated_purchases",
        "Standard rated domestic purchases",
        BoxSection.PURCHASES,
        True,
        standard_rated=True,
    ),
    VatBox(
        "8", "imports_vat_at_customs", "Imports subject to VAT paid at customs", BoxSection.PURCHASES, True
    ),
    VatBox(
        "9",
        "imports_reverse_charge",
        "Imports subject to VAT accounted for through reverse charge",
        BoxSection.PURCHASES,
        True,
    ),
    VatBox("10", "zero_rated_purchases", "Zero rated purchases", BoxSection.PURCHASES, False),
    VatBox("11", "exempt_purchases", "Exempt purchases", BoxSection.PURCHASES, False),
    VatBox("12", "total_purchases", "Total purchases", BoxSection.PURCHASES, True, is_total=True),
    VatBox("13", "total_vat_due", "Total VAT due for current period", BoxSection.COMPUTATION, False),
    VatBox(
        "14", "previous_period_corrections", "Corrections from previous period", BoxSection.COMPUTATION, False
    ),
    VatBox("15", "credit_carried_forward", "VAT credit carried forward", BoxSection.COMPUTATION, False),
    VatBox("16", "net_vat_due", "Net VAT due (or reclaimed)", BoxSection.COMPUTATION, False),
)

BOXES_BY_KEY: dict[str, VatBox] = {box.key: box for box in VAT_BOXES}
BOXES_BY_CODE: dict[str, VatBox] = {box.code: box for box in VAT_BOXES}

#: Which boxes each total is the sum of.
TOTAL_COMPONENTS: dict[str, tuple[str, ...]] = {
    "total_sales": (
        "standard_rated_sales",
        "citizen_healthcare_education",
        "zero_rated_domestic_sales",
        "exports",
        "exempt_sales",
    ),
    "total_purchases": (
        "standard_rated_purchases",
        "imports_vat_at_customs",
        "imports_reverse_charge",
        "zero_rated_purchases",
        "exempt_purchases",
    ),
}

#: Boxes whose VAT contributes to output VAT, and to input VAT.
OUTPUT_VAT_BOXES: tuple[str, ...] = ("standard_rated_sales", "citizen_healthcare_education")
INPUT_VAT_BOXES: tuple[str, ...] = (
    "standard_rated_purchases",
    "imports_vat_at_customs",
    "imports_reverse_charge",
)

#: Errors up to this amount may be corrected in the next return; above it an
#: amended return is generally required. Confirm the current limit with ZATCA.
CORRECTION_LIMIT = "5000.00"

#: Header aliases used to recognise a box row in an uploaded workbook.
BOX_ALIASES: dict[str, tuple[str, ...]] = {
    box.key: (box.label.lower(), box.code, f"box {box.code}") for box in VAT_BOXES
}
