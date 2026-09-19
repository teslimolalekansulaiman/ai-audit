"""Twelve issues say what was found, in words an auditor would use.

Every heading was a category label - "Material purchase reconciliation
difference", "Zero-VAT sales require tax-treatment validation" - naming the
class of problem, or the software's next step, rather than the thing in the
file. Three of them stacked four nouns where a verb was needed, and two
asserted a conclusion the check had not reached.

The wording lives in FLAG_DEFINITIONS, but three copies of it are already in
the database and do not follow it. A flag's title is written once, when the
flag is first raised; its observation, reason and next step are rewritten into
a fresh state every round; and an evidence recommendation quotes the title into
a sentence it stores. Without this the next round would produce the new body
under the old heading, and the reference screen - which reads the definitions
directly - would disagree with every case on the system.

So the old wording is carried here in full and matched exactly. A state whose
step was overwritten when its evidence arrived, or a title an auditor's own
record has moved on from, does not match and is left alone.

Revision ID: 4b91c7d0e2a5
Revises: 7d8e21c4b6f0
"""

from alembic import op
from sqlalchemy import text

revision = "4b91c7d0e2a5"
down_revision = "7d8e21c4b6f0"
branch_labels = None
depends_on = None

#: One entry per flag, both wordings, so this migration keeps meaning what it
#: meant when it was written. Importing the definitions would make it say
#: "whatever the code says today", which is not a thing a migration can say.
_COPY: tuple[dict[str, str], ...] = (
    {
        "code": "SALES-RECON",
        "old_title": "Sales register does not reconcile to VAT Return",
        "new_title": "The sales register adds up to a different figure from the one declared on the return",
        "old_observation": "The sales value and output VAT declared on the return do not agree with the totals "
        "reconstructed from the sales register.",
        "new_observation": "The sales lines in the register were added together, and the totals do not agree with "
        "the sales value and output VAT declared on the return for the same period. The "
        "difference is larger than the rounding the comparison allows for.",
        "old_why_flagged": "Total sales and output VAT were reconstructed by summing the register and compared with "
        "the declared boxes. The remaining difference is beyond the aggregate tolerance.",
        "new_why_flagged": "The return and the register should describe the same supplies for the period, so a gap "
        "of this size means supplies are missing from one of them, they fall in different "
        "periods, or the output VAT was declared on a figure the register does not support. Until "
        "it is explained, the output tax for the period is not demonstrated.",
        "old_recommended_step": "Obtain the general ledger and trial balance to establish which figure the accounting "
        "records support, and whether the difference is timing or omission.",
        "new_recommended_step": "Obtain the general ledger and trial balance for the period. Establish which figure the "
        "accounting records support, and whether the difference is timing or something left out.",
    },
    {
        "code": "OUTPUT-VAT-CALC",
        "old_title": "Potential output VAT calculation difference",
        "new_title": "Some sales lines carry VAT that does not follow from the amount on the line",
        "old_observation": "Output VAT does not follow from the amounts it is charged on in the register.",
        "new_observation": "On lines in the sales register, the net amount and the VAT do not add up to the total "
        "shown, or the VAT charged is neither the standard rate of the net amount nor nil. The "
        "differences are larger than rounding.",
        "old_why_flagged": "Each register line was checked for base + VAT = total within the line tolerance, and "
        "against the standard rate for the period.",
        "new_why_flagged": "Each line was checked on its own figures - net plus VAT against the total, and the VAT "
        "against the rates a supply may lawfully carry. A rate between the two is as consistent "
        "with one line covering a standard-rated and a zero-rated supply as it is with an error, "
        "so what was found is VAT that is unaccounted for rather than tax that is owed. The "
        "invoice settles which it is.",
        "old_recommended_step": "Obtain the affected sales invoices to establish the amount actually charged.",
        "new_recommended_step": "Obtain the sales invoices for these lines and compare the VAT actually charged with the "
        "register.",
    },
    {
        "code": "ZERO-VAT-TREATMENT",
        "old_title": "Zero-VAT sales require tax-treatment validation",
        "new_title": "Sales were made with no VAT charged and nothing in the file establishes why",
        "old_observation": "Sales lines carry no VAT. The register has no tax-treatment field, so they cannot be "
        "classified as zero-rated, exempt, export or out of scope.",
        "new_observation": "The sales register has lines carrying a sale value and no VAT. Nothing supplied "
        "evidences how those supplies were treated - whether they are zero rated, exempt, exports "
        "or outside the scope of VAT.",
        "old_why_flagged": "Lines with VAT of zero and a non-zero base were counted and valued. No conclusion about "
        "their treatment has been drawn.",
        "new_why_flagged": "Lines with a non-zero value and no VAT were counted and valued. Each of those treatments "
        "is lawful and each has its own conditions, so the treatment of these lines is a question "
        "and not a conclusion: nothing here says VAT was due. If it was due on any of them, the "
        "output tax declared for the period is short by that much.",
        "old_recommended_step": "Obtain a sample of the underlying invoices and any export evidence to establish the "
        "treatment actually applied.",
        "new_recommended_step": "Obtain a sample of the invoices behind these lines, with any export evidence, and "
        "establish how each supply was treated.",
    },
    {
        "code": "PURCHASE-RECON",
        "old_title": "Material purchase reconciliation difference",
        "new_title": "The purchase register adds up to a different figure from the one on the return",
        "old_observation": "Declared purchases or input VAT do not agree with the purchase register after import and "
        "reverse-charge VAT have been added as reconciling items.",
        "new_observation": "The purchase lines were added together, and the totals do not agree with the purchases "
        "and input VAT declared on the return. Import VAT and reverse-charge VAT declared on the "
        "return were added in first, since neither appears as a line in the register. The "
        "difference is larger than the rounding the comparison allows for.",
        "old_why_flagged": "Purchases and input VAT were reconstructed from the register; import VAT and "
        "reverse-charge VAT declared on the return were added, since neither appears on a "
        "purchase-register line.",
        "new_why_flagged": "The input VAT on the return is what the taxpayer has deducted, and the register is meant "
        "to be the record standing behind it. Where the two do not meet, either the return claims "
        "more than the register accounts for, or the register holds purchases the return did not "
        "take up. Neither figure is demonstrated until the difference is explained.",
        "old_recommended_step": "Obtain the general ledger and, where imports are involved, the customs records.",
        "new_recommended_step": "Obtain the general ledger, and the customs records where imports are involved, then "
        "trace the difference.",
    },
    {
        "code": "INPUT-VAT-DEDUCTIBILITY",
        "old_title": "Input VAT deductibility requires confirmation",
        "new_title": "Purchases that may not be deductible, and lines whose VAT does not follow from the "
        "amount",
        "old_observation": "Purchases described in terms often associated with non-deductible input VAT, or carrying "
        "VAT that does not follow from the amount.",
        "new_observation": "The purchase register carries lines whose description points to entertainment, "
        "hospitality or similar spending, and other lines where the VAT shown does not follow "
        "from the amount charged or from any rate in use for the period. The register records "
        "nothing about whether the VAT on a line was deducted.",
        "old_why_flagged": "Descriptions were screened for entertainment and similar categories, and invoice "
        "arithmetic and rate bands were checked. The register carries no field confirming "
        "deductibility, so this is an indicator only.",
        "new_why_flagged": "Descriptions were read for the categories of spending whose input VAT the regulations "
        "block, and each line's own arithmetic and rate were checked. Input VAT on those "
        "categories is not recoverable even where the spending was for the business, so if any of "
        "these lines are what their descriptions suggest and the VAT on them was deducted, the "
        "input tax is overstated. A description is an indicator and no more; the invoice settles "
        "what was bought.",
        "old_recommended_step": "Obtain the affected purchase invoices to establish the nature of the expense.",
        "new_recommended_step": "Obtain the purchase invoices for the affected lines and establish what was bought, for "
        "whom, and what VAT was charged.",
    },
    {
        "code": "DUP-PURCHASE",
        "old_title": "Duplicate purchase invoices identified",
        "new_title": "The same invoice number, supplier and amount appear on more than one purchase line",
        "old_observation": "Purchase lines matching on invoice number, supplier and amount.",
        "new_observation": "Lines in the purchase register repeat another line's invoice number, supplier and "
        "amount, all three together.",
        "old_why_flagged": "Lines were grouped on all three keys together; matching on the invoice number alone "
        "produces false matches where numbering restarts per supplier.",
        "new_why_flagged": "Lines were grouped on all three keys at once, because the invoice number alone produces "
        "false matches where numbering restarts per supplier. If these are one invoice entered "
        "twice, its input VAT has been deducted twice and the period's deduction is overstated by "
        "that much. They may instead be two real invoices sharing a reference, or one invoice a "
        "line-level export has spread over several lines.",
        "old_recommended_step": "Obtain the underlying invoices to confirm whether input VAT was claimed twice.",
        "new_recommended_step": "Obtain the invoices behind each repeated set and establish whether they are one purchase "
        "or two.",
    },
    {
        "code": "DUP-SALES",
        "old_title": "Duplicate sales invoices identified",
        "new_title": "The same invoice number and amount appear on more than one sales line",
        "old_observation": "Sales lines matching on invoice number, customer and amount.",
        "new_observation": "Lines in the sales register repeat: the same invoice number and the same amount, and the "
        "same customer where the register names one.",
        "old_why_flagged": "Duplicated sales may indicate a register error rather than a VAT error, but they distort "
        "the reconstruction the reconciliation depends on.",
        "new_why_flagged": "Lines were grouped on those keys together. This may be a slip in how the register was "
        "put together rather than a supply declared twice, but the sales and output VAT totals "
        "are built from these lines, so a repeated line overstates any comparison that rests on "
        "them.",
        "old_recommended_step": "Confirm whether the duplicated lines are a register artefact or genuine supplies.",
        "new_recommended_step": "Establish whether the repeated lines are one supply entered twice or two separate "
        "supplies.",
    },
    {
        "code": "PERIOD-ALLOCATION",
        "old_title": "Transactions potentially reported in the incorrect period",
        "new_title": "Invoices dated outside the period appear in this period's register",
        "old_observation": "Invoices dated outside the period under audit appear in the register for it.",
        "new_observation": "The register supplied for the period under audit contains lines whose invoice dates fall "
        "before the period begins or after it ends.",
        "old_why_flagged": "Invoice dates were compared with the return period. The register carries only an invoice "
        "date, so the tax point cannot be determined from it - this may be a timing difference "
        "rather than an error.",
        "new_why_flagged": "Invoice dates were compared with the period the case is being audited for. VAT is "
        "declared one period at a time, so a supply belongs in one return and not another, and "
        "moving it across the boundary changes what was due in each. An invoice date does not on "
        "its own settle when the supply took place, so this may be a timing difference rather "
        "than an error.",
        "old_recommended_step": "Obtain the invoices and any contracts to establish the time of supply.",
        "new_recommended_step": "Obtain the invoices, and any contracts or delivery evidence, and establish when each "
        "supply took place.",
    },
    {
        "code": "PRIOR-PERIOD-ADJUSTMENT",
        "old_title": "Unusual previous-period adjustment",
        "new_title": "This return corrects an earlier period by more than may be corrected this way",
        "old_observation": "The correction claimed for a previous period exceeds the limit for correcting an error "
        "in a subsequent return.",
        "new_observation": "The return declares a correction relating to an earlier period, and the amount of that "
        "correction is above the limit for putting an error right on a later return rather than "
        "on the return it belongs to.",
        "old_why_flagged": "The declared correction was compared with the permitted limit.",
        "new_why_flagged": "The declared correction was compared with that limit. A correction of this size moves "
        "tax between two periods, so the amount due for the earlier period and the amount due for "
        "this one both turn on it being right. The return shows the figure and nothing about what "
        "it is for.",
        "old_recommended_step": "Obtain the adjustment schedule and the previous return to establish what the correction "
        "relates to and whether an amended return was required.",
        "new_recommended_step": "Obtain the adjustment schedule and the earlier return. Establish what the correction "
        "covers, and whether the earlier return should have been amended instead.",
    },
    {
        "code": "DATA-QUALITY",
        "old_title": "Register data quality limits the analysis",
        "new_title": "The registers arrived with fields missing or left blank",
        "old_observation": "Required fields are missing from the registers, which limits what can be concluded.",
        "new_observation": "Fields the checks read are absent from the registers as supplied, or are present but "
        "left empty on some lines. Those lines could not be tested.",
        "old_why_flagged": "Column mapping and per-row completeness were checked against the expected register "
        "structure.",
        "new_why_flagged": "The columns supplied were mapped against the register structure expected, and each line "
        "was counted for the fields it was missing. This is a limitation of the file rather than "
        "anything known about the taxpayer: every check that depended on those fields is untested "
        "rather than passed, and a clean result elsewhere says nothing about the lines they would "
        "have covered.",
        "old_recommended_step": "Request a complete register before drawing conclusions from the reconciliation.",
        "new_recommended_step": "Request the affected register again with those fields filled in, and treat every check "
        "that depended on them as untested until it arrives.",
    },
    {
        "code": "CREDIT-NOTES",
        "old_title": "Adjustments to earlier supplies require confirmation",
        "new_title": "Some lines reduce a supply the file does not show",
        "old_observation": "The registers carry adjustments to supplies, or negative lines the register does not "
        "explain.",
        "new_observation": "The registers carry credit notes naming invoices that are not in the file, or negative "
        "lines that name no invoice at all.",
        "old_why_flagged": "Two things are gathered here. A credit note naming an invoice that is not in the "
        "register reduces a supply this period cannot show. A negative line naming no invoice at "
        "all is most likely a credit note, but the register carries nothing to confirm it.",
        "new_why_flagged": "Two things are gathered here. A credit note reduces tax already declared, so it has to "
        "be matched to the supply it corrects and to the period that supply falls in, and where "
        "it names an invoice the file does not hold there is nothing here to match it to. A "
        "negative line naming no invoice at all is most likely a credit note, but the register "
        "carries no document type to confirm that it is one.",
        "old_recommended_step": "Obtain the credit notes to confirm the adjustment and its period.",
        "new_recommended_step": "Obtain the credit notes, and an explanation of the negative lines that name no invoice, "
        "and match each one to the supply it reduces and the period it falls in.",
    },
    {
        "code": "REFUND-POSITION",
        "old_title": "Period is a net refund position",
        "new_title": "The return shows a credit for the period rather than an amount payable",
        "old_observation": "The return claims a net refund for the period.",
        "new_observation": "Net VAT due on the return is negative, so the period ends in a credit rather than tax to "
        "pay.",
        "old_why_flagged": "Net VAT due is negative.",
        "new_why_flagged": "The net VAT declared for the period was read from the return. Where that credit is "
        "claimed as a repayment rather than carried forward, it is money leaving, and it rests on "
        "the input VAT claimed being real and properly supported: anything overstated or "
        "unsupported on the purchase side is paid out as cash rather than simply reducing what is "
        "owed.",
        "old_recommended_step": "Confirm the input VAT giving rise to the refund is properly supported.",
        "new_recommended_step": "Sample the input VAT behind the credit and confirm each item is supported - a purchase "
        "invoice, or customs documentation where the VAT was paid at import.",
    },
)

_PROSE = ("observation", "why_flagged", "recommended_step")


def _rewrite(rows: tuple[dict[str, str], ...], *, was: str, now: str) -> None:
    connection = op.get_bind()
    for row in rows:
        connection.execute(
            text("UPDATE audit_flags SET title = :now_title WHERE flag_code = :code AND title = :was_title"),
            {"code": row["code"], "was_title": row[f"{was}_title"], "now_title": row[f"{now}_title"]},
        )
        for field in _PROSE:
            connection.execute(
                text(
                    f"UPDATE flag_states SET {field} = :now_value "
                    f"WHERE {field} = :was_value AND flag_id IN ("
                    "SELECT id FROM audit_flags WHERE flag_code = :code)"
                ),
                {
                    "code": row["code"],
                    "was_value": row[f"{was}_{field}"],
                    "now_value": row[f"{now}_{field}"],
                },
            )
        # The title is quoted inside stored prose - 'Settles "<title>" for the
        # transactions it covers' - so the sentence has to move with it.
        for column in ("expected_resolution", "rationale"):
            connection.execute(
                text(
                    f"UPDATE evidence_recommendations SET {column} = "
                    f"REPLACE({column}, :was_title, :now_title) "
                    f"WHERE {column} LIKE :pattern"
                ),
                {
                    "was_title": row[f"{was}_title"],
                    "now_title": row[f"{now}_title"],
                    "pattern": f"%{row[f'{was}_title']}%",
                },
            )


def upgrade() -> None:
    _rewrite(_COPY, was="old", now="new")


def downgrade() -> None:
    _rewrite(_COPY, was="new", now="old")
