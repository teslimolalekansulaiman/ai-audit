"""What is still checked on the VAT return, and what no longer is.

The return is ZATCA's own record of what the taxpayer filed. It is the thing the
registers are measured *against*, not a document whose arithmetic is in doubt,
and six rules that re-derived its own boxes from each other have been removed:
box 6 against boxes 1 to 5, box 12 against 7 to 11, box 13 against the VAT in
those boxes, box 16 against 13, 14 and 15, and the two that recomputed standard
rated VAT from the amount at the standard rate.

Every one of them asked whether the authority's figure agreed with itself. When
it did, nine green ticks said nothing; when it did not, the finding was about
the spreadsheet somebody exported, not about the taxpayer - and it was raised
against the taxpayer all the same.

Two things did not go with them.

**Whether the upload could be read at all** is a fact about the file, and it now
reports as one. A box the mapper could not find, or one that came through
negative where a return has no negative, is a limitation of the workbook that
caveats the reconciliation reading it - see ``profile.vat_return_upload``. The
return is authoritative; the Excel file somebody exported from it is not the
return, and a missing box 6 silently attributed to the registers is exactly the
false pass the working rules exist to prevent.

**The correction limit** stayed, and is not a return check at all. Box 14
carrying more than the permitted correction asks whether the taxpayer should
have filed an amended return, which is a compliance question the return is the
evidence for rather than the subject of. It is categorised accordingly.
"""

from decimal import Decimal

from ..domain.documents import DocumentKind
from ..domain.vat_return import CORRECTION_LIMIT
from ..investigation.enums import DatasetKind, RuleCategory, RuleStatus, Severity
from .registry import ExceptionRecord, RuleContext, RuleOutcome, RuleSpec, not_run, passed, rule

RETURN = frozenset({DatasetKind.VAT_RETURN})


def _spec(code: str, name: str, severity: Severity, checked: str, **kw) -> RuleSpec:
    """Compliance, not VAT_RETURN.

    The category is what the validation screen groups by, and "VAT return
    validation" is a heading that says the authority's own figures are being
    audited. What is left here reads the return to ask a question about the
    taxpayer's behaviour.
    """
    return RuleSpec(code, name, RuleCategory.COMPLIANCE, RETURN, severity, checked, **kw)


@rule(
    _spec(
        "VR-ADJ-001",
        "Previous-period correction within the permitted limit",
        Severity.HIGH,
        f"Box 14 does not exceed SAR {Decimal(CORRECTION_LIMIT):,}, above which an amended return is "
        "generally required.",
        evidence_hints=(DocumentKind.ADJUSTMENT_SCHEDULE, DocumentKind.PREVIOUS_VAT_RETURN),
        regulatory_tags=("correction", "amended return"),
    )
)
def correction_limit(ctx: RuleContext) -> RuleOutcome:
    vat_return = ctx.vat_return()
    correction = vat_return.vat("previous_period_corrections")
    if correction is None:
        return not_run("Previous-period corrections box is not present in the return.")
    limit = Decimal(CORRECTION_LIMIT)
    metrics = {"correction": str(correction), "limit": str(limit)}
    if abs(correction) <= limit:
        return passed("Correction is within the permitted limit.", evaluated=1, **metrics)
    return RuleOutcome(
        RuleStatus.EXCEPTION,
        f"Previous-period correction of SAR {abs(correction):,} exceeds the SAR {limit:,} limit.",
        records_evaluated=1,
        exceptions=[
            ExceptionRecord(
                "Corrections from previous period",
                metrics,
                amount=correction,
                vat_impact=correction,
                dataset_id=vat_return.dataset_id,
            )
        ],
        metrics=metrics,
    )
