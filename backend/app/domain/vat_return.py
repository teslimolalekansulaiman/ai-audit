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

#: The words a return's line uses for supplies to government bodies, as the
#: form itself writes them, in either language - including sales through the
#: government procurement platform. A line carrying them is a different
#: population from the standard-rate line beside it: the same rate, evidenced
#: by the contracts with the bodies supplied. Read from the wording rather than
#: the line's number, because the number differs between versions of the form.
GOVERNMENT_LINE_WORDINGS: tuple[str, ...] = ("government", "حكومي", "منصة اعتماد")

#: Errors up to this amount may be corrected in the next return; above it an
#: amended return is generally required. Confirm the current limit with ZATCA.
CORRECTION_LIMIT = "5000.00"

#: Wordings each box is written as on a real return, English and Arabic.
#:
#: A return is typed by whoever prepared it, so the same box arrives as
#: "Standard rate sales %15" on one workbook and "Standard rated sales" on the
#: next, and in Arabic on a return filed in Arabic. These are the forms seen
#: rather than a guess at them; matching folds and stems on top, so a variant
#: not listed here still has a chance of being recognised.
#:
#: The box number is the reliable identifier and is matched separately - it is
#: the same digit in both languages. These carry the returns that omit it.
_BOX_WORDINGS: dict[str, tuple[str, ...]] = {
    "standard_rated_sales": (
        "standard rate sales",
        "standard rated sales",
        "government supplies sales subject to vat standard rate",
        "government supplies sales",
        "المبيعات الخاضعة للنسبة الأساسية",
        "مبيعات خاضعة للضريبة بالنسبة الأساسية",
        # Sales through the government procurement platform, which the form
        # names separately and which are standard rated like any other.
        "المبيعات المتعلقة بمنصة اعتماد",
    ),
    "citizen_healthcare_education": (
        "private healthcare / education to citizens",
        "private healthcare / private education",
        "private healthcare private education",
        "الرعاية الصحية الخاصة والتعليم الخاص",
        "الرعاية الصحية الخاصة",
        # As the form words it: sales to citizens, with the two services named
        # in brackets after.
        "المبيعات للمواطنين",
    ),
    "zero_rated_domestic_sales": (
        "zero rated domestic sales",
        "zero rated sales",
        "المبيعات المحلية الخاضعة لنسبة الصفر",
        "مبيعات خاضعة لنسبة الصفر",
        # "الصفرية" rather than "نسبة الصفر", as the form writes it.
        "المبيعات المحلية الخاضعة للنسبة الصفرية",
        "المبيعات الخاضعة للنسبة الصفرية",
    ),
    "exports": (
        "exports",
        "الصادرات",
    ),
    "exempt_sales": (
        "exempt sales",
        "المبيعات المعفاة",
    ),
    "total_sales": (
        "total sales",
        "إجمالي المبيعات",
    ),
    "standard_rated_purchases": (
        "standard rated domestic purchases",
        "standard rate domestic purchase",
        "standard rated purchases",
        "المشتريات المحلية الخاضعة للنسبة الأساسية",
        # The form's own wording, which does not say "المحلية". Every word of a
        # listed wording has to appear in the label for the word match to fire,
        # so the longer form matched nothing on a return written the shorter
        # way - and a return stating SAR 400,000 of purchases read as a blank
        # box.
        "المشتريات الخاضعة للنسبة الأساسية",
    ),
    "imports_vat_at_customs": (
        "imports subject to vat paid at customs",
        "الواردات الخاضعة لضريبة القيمة المضافة المدفوعة في الجمارك",
        # "الاستيرادات" and "التي تدفع", as the form writes them.
        "الاستيرادات الخاضعة لضريبة القيمة المضافة التي تدفع في الجمارك",
    ),
    "imports_reverse_charge": (
        "imports subject to vat accounted for through reverse charge",
        "imports subject to vat accounted for through the reverse charge mechanism",
        "الواردات الخاضعة للاحتساب العكسي",
        "الاستيرادات الخاضعة لضريبة القيمة المضافة التي تطبق عليها الية الاحتساب العكسي",
    ),
    "zero_rated_purchases": (
        "zero rated purchases",
        "المشتريات الخاضعة لنسبة الصفر",
        "المشتريات الخاضعة للنسبة الصفرية",
    ),
    "exempt_purchases": (
        "exempt purchases",
        "exempted purchases",
        "المشتريات المعفاة",
    ),
    "total_purchases": (
        "total purchases",
        "إجمالي المشتريات",
    ),
    "total_vat_due": (
        "total vat due for current period",
        "total vat due for the current tax period",
        "اجمالي ضريبة القيمة المضافة المستحقة للفترة الحالية",
        # The form says "عن الفترة الضريبية الحالية". The stored wording said
        # "للفترة", which is a different word, so no label carried every word
        # of it and the box went unread.
        "اجمالي ضريبة القيمة المضافة المستحقة عن الفترة الضريبية الحالية",
    ),
    "previous_period_corrections": (
        "corrections from previous period",
        "تصحيحات من الفترات السابقة",
    ),
    "credit_carried_forward": (
        "vat credit carried forward",
        "ضريبة القيمة المضافة التي تم ترحيلها من فترات سابقة",
        "ضريبة القيمة المضافة التي تم ترحيلها من الفترات السابقة",
    ),
    "net_vat_due": (
        "net vat due (or reclaimed)",
        "net vat due or reclaimed",
        "صافي الضريبة المستحقة او المستعادة للفترة الحالية",
        # The form says "المستردة" and names no period. The stored wording said
        # "المستعادة" and required "للفترة الحالية", so neither word match nor
        # exact match could reach it.
        "صافي الضريبة المستحقة او المستردة",
        "صافي الضريبة المستحقة",
    ),
}

#: Header aliases used to recognise a box row in an uploaded workbook.
BOX_ALIASES: dict[str, tuple[str, ...]] = {
    box.key: tuple(
        dict.fromkeys((box.label.lower(), box.code, f"box {box.code}", *_BOX_WORDINGS.get(box.key, ())))
    )
    for box in VAT_BOXES
}
